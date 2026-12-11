"""T-946 (owner 22 Oct 2026: "move live data to Docker volumes tonight with a consistent copy, an hourly safety copy and
an after-close copy to D:"). T-841 measured the D: bind mount 100-200x slower per SQLite commit than a named volume,
with locks Windows/WSL processes cannot see. These checks keep the one volume list (deploy/docker/data-volumes.json),
compose, both runners and the copy jobs in agreement, and test the copy/verify logic on fixture databases. The
PowerShell behaviour (market-hours refusals with a fixed clock) is tested on Windows by
deploy/docker/tests/Test-VolumeMigrationHold.ps1; this checks the wiring on any platform."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
COMPOSE = yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))
SPEC = json.loads((DOCKER / "data-volumes.json").read_text(encoding="utf-8"))
VOLUMES = {v["key"]: v for v in SPEC["volumes"]}
KEPT = {b["host_dir"] for b in SPEC["kept_binds"]}
DATA_ROOT = "${MARKETMIND_DATA_ROOT:?Run Run-Docker.ps1 first}/"
# T-2358: the one bind outside the data root (the checkout's docs folder, read-only, for the live board); its rule is
# in tests/ops/test_docker_compose_contract.py
BOARD_BIND = "${MARKETMIND_BOARD_DIR:?Run Run-Docker.ps1 first}"
DEPLOY_LOG_BIND = "${MARKETMIND_DEPLOY_LOG_DIR:?Run Run-Docker.ps1 first}"   # T-2589: the host deploy evidence folder, read-only
RESEARCH_REGISTRY_BIND = "${MARKETMIND_RESEARCH_REGISTRY_DIR:?Run Run-Docker.ps1 first}"   # MVP 028: the host research registry, read-only
MODEL_EVAL_BIND = "${MARKETMIND_MODEL_EVAL_DIR:?Run Run-Docker.ps1 first}"   # T-3650: the host fine-tune round results, read-only
CHECKOUT_BINDS = {BOARD_BIND, DEPLOY_LOG_BIND, RESEARCH_REGISTRY_BIND, MODEL_EVAL_BIND}
PS_RUNNER = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")


def _code(name: str) -> str:
    text = (DOCKER / name).read_text(encoding="utf-8-sig")
    return text.split("#>", 1)[1] if "#>" in text else text


def _tool():
    spec = importlib.util.spec_from_file_location("t946_volume_copy", DOCKER / "volume_copy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _owner() -> str:
    return f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "0:0"


def _mounts():
    for name, service in COMPOSE["services"].items():
        for mount in service.get("volumes", []):
            yield name, mount


# ── compose = the one list ────────────────────────────────────────────────────────────────────────────────────────────
def test_compose_declares_one_prefixed_named_volume_per_listed_key():
    declared = COMPOSE["volumes"]
    assert set(declared) == set(VOLUMES)
    for key, body in declared.items():
        assert body == {"name": "${MARKETMIND_NAME_PREFIX:-marketmind-prod}-" + key}, key   # prod and dev never share one
        assert not body.get("external")


def test_every_hot_path_is_a_nocopy_volume_and_binds_are_only_the_kept_list():
    used = set()
    for name, mount in _mounts():
        if mount["type"] == "volume":
            assert mount["source"] in VOLUMES, (name, mount)
            assert mount["volume"] == {"nocopy": True}, (name, mount["target"])   # image content never lands in a volume
            used.add(mount["source"])
        else:
            assert mount["type"] == "bind", (name, mount)
            if mount["source"] in CHECKOUT_BINDS:
                continue
            host = mount["source"].removeprefix(DATA_ROOT)
            assert mount["source"].startswith(DATA_ROOT) and host in KEPT, (name, host)
            assert host not in {v["host_dir"] for v in SPEC["volumes"]} or host == "server-state", (name, host)
    assert used == set(VOLUMES)


def test_the_kite_env_file_stays_on_its_d_bind_outside_the_server_data_volume():
    server = COMPOSE["services"]["broker"]
    mounts = {m["target"]: m for m in server["volumes"]}
    assert server["environment"]["SERVER_KITE_ENV_FILE"] == "/var/lib/core/server-kite/.env.local"
    kite = mounts["/var/lib/core/server-kite"]
    assert kite["type"] == "bind" and kite["source"] == DATA_ROOT + "server-state" and not kite.get("read_only")
    assert mounts["/opt/core/server/data"]["type"] == "volume" and mounts["/opt/core/server/data"]["source"] == "server-state"
    assert ".env.local" in VOLUMES["server-state"]["exclude"] and ".kite-env-*" in VOLUMES["server-state"]["exclude"]
    others = [n for n, m in _mounts() if m["type"] == "bind" and m["source"].endswith("/server-state") and n != "broker"]
    assert others == []   # no other service ever sees the Kite env folder


def test_host_written_folders_stay_binds_laid_over_the_volume():
    ideas = {m["target"]: m for m in COMPOSE["services"]["ideas"]["volumes"]}
    morning = ideas["/var/lib/core/orchestrator/morning-check"]
    assert morning["type"] == "bind" and morning["source"].endswith("/orchestrator-state/morning-check") and morning["read_only"]
    assert COMPOSE["services"]["ideas"]["environment"]["MARKETMIND_VERIFY_DIR"] == "/var/lib/core/orchestrator/morning-check"
    assert "morning-check" in VOLUMES["orchestrator-state"]["exclude"]
    assert ideas["/var/lib/core/watchdog"]["type"] == "bind" and ideas["/var/lib/core/watchdog"]["read_only"]
    day_logs = ideas["/var/lib/core/day-logs"]   # T-3477: written on the host by log_copy.py, never by a container
    assert day_logs["type"] == "bind" and day_logs["source"].endswith("/logs") and day_logs["read_only"] is True
    jobs = {m["target"]: m for m in COMPOSE["services"]["jobs"]["volumes"]}
    assert jobs["/var/lib/core/archive-outbox"]["type"] == "bind"   # Mirror-Archive.ps1 reads it on the host
    assert jobs["/var/lib/core/tracker-ro"]["type"] == "volume" and jobs["/var/lib/core/tracker-ro"]["read_only"] is True


def test_secrets_are_never_volumes_or_copied():
    for _name, mount in _mounts():
        if mount["target"] in ("/run/marketmind", "/run/ai"):
            assert mount["type"] == "bind", mount
    session = VOLUMES["kite-session-state"]
    assert session["copy"] is False and session["exclude"] == ["session.env"]
    for _name, mount in _mounts():
        if mount["target"] == "/var/lib/core/insight-session":
            assert mount["type"] == "volume" and mount["source"] == "kite-session-state"
    tool = _tool()
    for name in (".env.local", "session.env", "client-token", "session_token", "service-token", "telemetry-token", ".kite-env-x.tmp", "a.pem"):
        assert tool.is_secret(name), name


# ── both runners in sync ─────────────────────────────────────────────────────────────────────────────────────────────
def _bind_dirs() -> set[str]:
    return {m["source"].removeprefix(DATA_ROOT) for _n, m in _mounts() if m["type"] == "bind" and m["source"] not in CHECKOUT_BINDS}


def test_windows_runner_creates_exactly_the_bind_folders_and_prepares_the_volumes():
    block = PS_RUNNER[PS_RUNNER.index("$requiredDataDirs = @("):]
    block = block[:block.index(")")]
    listed = {d.replace("\\", "/") for d in re.findall(r"'([^']+)'", block)}
    assert listed == _bind_dirs()
    assert ". (Join-Path $PSScriptRoot 'DataVolumes.ps1')" in PS_RUNNER
    up = PS_RUNNER[PS_RUNNER.index("'up' {"):PS_RUNNER.index("'down' {")]
    assert "Initialize-MmDataVolumes -Prefix $env:MARKETMIND_NAME_PREFIX" in up
    assert up.index("Initialize-MmDataVolumes") < up.index("$dockerArgs += Get-MmUpArgs -Service $Service -WholeSet")   # T-2508


def test_initialize_refuses_to_start_an_unmigrated_machine_and_sets_owners():
    code = _code("DataVolumes.ps1")
    init = code[code.index("function Initialize-MmDataVolumes"):code.index("function Get-MmVolumeTool")]
    assert "Test-MmHostFolderHasData" in init and "throw \"T-946: these volumes are empty while their D: folders hold data" in init
    assert init.index("throw \"T-946: these volumes are empty") < init.index("docker volume create")   # refuse first
    assert "com.docker.compose.project=$Project" in init and "com.docker.compose.volume=$($v.Key)" in init
    assert "chown $($v.Owner)" in init
    # T-4337: the broker-written D: bind folders are handed back to uid 10001 on every up, same mode, not recursive
    assert "'server-state', 'server-candles/config', 'server-candles/tickers'" in init
    assert "chown 10001:10001 /b/" in init and "chmod 775 /b/" in init and "chown -R" not in init and "chmod 777" not in init
    # a failed or partial migration can never be started: the marker says 'verified' only after every volume verified
    assert "$markerState -ne 'verified'" in init
    migrate = _code("Migrate-ToVolumes.ps1")
    assert migrate.index("state = 'copying'") < migrate.index("python /tool/volume_copy.py")
    assert migrate.index("python /tool/volume_copy.py") < migrate.index("state = 'verified'")
    assert "if ($allOk -and -not $DryRun) {" in migrate[migrate.index("python /tool/volume_copy.py"):migrate.index("state = 'verified'")]
    assert "volume rm" not in code and "down -v" not in code and "--volumes" not in code


def test_snapshot_reads_the_volumes_and_the_host_written_morning_check():
    action = PS_RUNNER.split("if ($Action -eq 'snapshot')", 1)[1].split("if ($Action -eq 'aiad-token')", 1)[0]
    assert "Get-MmDataVolumes -Prefix $env:MARKETMIND_NAME_PREFIX | Where-Object { $_.Copy }" in action
    assert '"$($v.Name):/data/$($v.HostDir)"' in action
    assert "orchestrator-state/morning-check:/data/orchestrator-state/morning-check:ro" in action
    assert action.index("$volumeMounts") < action.index("data_backup.snapshot")


# ── migration script ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_migration_refuses_in_the_change_freeze_before_touching_docker():
    code = _code("Migrate-ToVolumes.ps1")
    hold = code.index("$hold = Get-ChangeFreezeHold -Now $Now -CalendarFile $CalendarFile")   # T-1521: ops.conf window
    assert "if ($hold.Held -and -not $DryRun)" in code and code.index("if ($hold.Held -and -not $DryRun)") > hold
    first_docker = code.index("& docker")
    assert hold < first_docker and code.index("exit 3") < first_docker
    assert (DOCKER / "tests" / "Test-VolumeMigrationHold.ps1").is_file()


def test_migration_refuses_non_empty_targets_before_stopping_and_never_writes_d():
    code = _code("Migrate-ToVolumes.ps1")
    refuse = code.index("if ($full -and -not $ForceRecopy -and -not $DryRun)")
    assert refuse < code.index("& docker stop")
    assert '"$(ConvertTo-MmDockerPath $src):/src:ro"' in code   # the D: folder is mounted read-only
    for word in ("Remove-Item", "Rename-Item", "Move-Item", "robocopy", "volume rm", "compose up", "& docker start"):
        assert word not in code, word   # the D: folders are never changed; nothing is started
    assert "Get-MmVolumeTool -RepoRoot $repoRoot -Ref $Ref" in code               # the committed tool, never the tree
    assert "if ($UseWorkingTreeTool -and -not $DryRun) { throw" in code
    assert code.index("Enter-RunDockerLock") < code.index("& docker stop")
    assert "watchdog\\maintenance" in code


# ── copy / verify logic on fixture databases ─────────────────────────────────────────────────────────────────────────
def _db(path: Path, rows: int, wal: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, x TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS u (id INTEGER PRIMARY KEY)")
    conn.executemany("INSERT INTO t (x) VALUES (?)", [("r",)] * rows)
    conn.commit()
    conn.close()


def _source(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    _db(src / "orchestrator.sqlite3", 50)
    _db(src / "backups" / "old.sqlite3.bak", 5, wal=False)
    (src / "settings_snapshot.json").write_text('{"a": 1}')
    (src / "logs").mkdir()
    (src / ".env.local").write_text("ZERODHA_API_KEY=not-real\n")
    (src / "morning-check").mkdir()
    (src / "morning-check" / "go-no-go-latest.json").write_text("{}")
    return src


def test_migrate_copies_verifies_and_leaves_secrets_and_excludes_on_the_source(tmp_path):
    tool = _tool()
    src, dest = _source(tmp_path), tmp_path / "dest"
    dest.mkdir()
    code, report = tool.migrate(src, dest, exclude=["morning-check"], owner=_owner())
    assert code == 0 and report["ok"], report
    v = report["verify"]
    assert v["databases"] == 2 and v["rows"] == 55 and v["problems"] == []
    assert (dest / "orchestrator.sqlite3").is_file() and (dest / "logs").is_dir()
    assert not (dest / ".env.local").exists() and not (dest / "morning-check").exists()
    assert {".env.local", "morning-check/"} <= set(report["plan"]["left_on_source"])
    conn = sqlite3.connect(dest / "orchestrator.sqlite3")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"   # migrated databases keep WAL
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 50
    conn.close()
    assert (src / ".env.local").read_text() == "ZERODHA_API_KEY=not-real\n"   # source untouched


def test_migrate_refuses_a_target_that_holds_data_unless_force_recopy(tmp_path):
    tool = _tool()
    src, dest = _source(tmp_path), tmp_path / "dest"
    dest.mkdir()
    (dest / "keep.txt").write_text("already here")
    code, report = tool.migrate(src, dest, dry_run=False, owner=_owner())
    assert code == 3 and "already holds 1 entries" in report["refused"]
    assert sorted(p.name for p in dest.iterdir()) == ["keep.txt"]           # nothing copied
    code, report = tool.migrate(src, dest, dry_run=True, owner=_owner())
    assert code == 3                                                          # the dry run reports the same refusal
    code, report = tool.migrate(src, dest, exclude=["morning-check"], owner=_owner(), force_recopy=True)
    assert code == 0 and not (dest / "keep.txt").exists() and report["verify"]["ok"]


def test_dry_run_writes_nothing(tmp_path):
    tool = _tool()
    src, dest = _source(tmp_path), tmp_path / "dest"
    dest.mkdir()
    code, report = tool.migrate(src, dest, exclude=["morning-check"], dry_run=True)
    assert code == 0 and report["dry_run"] and list(dest.iterdir()) == []
    assert sorted(report["plan"]["databases"]) == ["backups/old.sqlite3.bak", "orchestrator.sqlite3"]


def test_verify_catches_row_count_size_and_missing_differences(tmp_path):
    tool = _tool()
    src, dest = _source(tmp_path), tmp_path / "dest"
    tool.copy_tree(src, dest, exclude=["morning-check"])
    assert tool.verify_tree(src, dest, exclude=["morning-check"])["ok"]
    conn = sqlite3.connect(dest / "orchestrator.sqlite3")
    conn.execute("DELETE FROM t WHERE id <= 3")
    conn.commit()
    conn.close()
    (dest / "settings_snapshot.json").write_text('{"a": 12345}')
    (dest / "backups" / "old.sqlite3.bak").unlink()
    result = tool.verify_tree(src, dest, exclude=["morning-check"])
    joined = "\n".join(result["problems"])
    assert not result["ok"]
    assert "orchestrator.sqlite3: row counts differ" in joined and "'t': [50, 47]" in joined
    assert "settings_snapshot.json: size" in joined and "backups/old.sqlite3.bak: missing in the target" in joined


def test_verify_reports_a_corrupt_target(tmp_path):
    tool = _tool()
    src = tmp_path / "src"
    _db(src / "a.sqlite3", 2000, wal=False)
    dest = tmp_path / "dest"
    tool.copy_tree(src, dest)
    data = bytearray((dest / "a.sqlite3").read_bytes())
    page = int.from_bytes(data[16:18], "big")
    data[page] = 0x07   # page 2 (table t's root): an invalid b-tree page type
    (dest / "a.sqlite3").write_bytes(bytes(data))
    try:
        result = tool.verify_tree(src, dest)
        assert not result["ok"]
    except sqlite3.DatabaseError:
        pass   # "malformed" raised while reading is a failed verification too: never reported ok


def test_quiescent_staging_copies_the_database_with_its_wal(tmp_path):
    tool = _tool()
    src = tmp_path / "src"
    src.mkdir()
    db = src / "live.sqlite3"
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    writer.executemany("INSERT INTO t DEFAULT VALUES", [()] * 30)
    writer.commit()                                   # the rows are only in the -wal (no checkpoint)
    staged = tool.stage_quiescent(db, tmp_path / "stage" / "live.sqlite3")
    writer.close()
    assert Path(str(staged) + "-wal").exists()
    out = tmp_path / "out.sqlite3"
    tool.backup_sqlite(staged, out, keep_wal=False)
    assert sqlite3.connect(out).execute("SELECT COUNT(*) FROM t").fetchone()[0] == 30


# ── hourly safety copy ───────────────────────────────────────────────────────────────────────────────────────────────
def _volumes(tmp_path: Path) -> Path:
    root = tmp_path / "v"
    _db(root / "orchestrator-state" / "orchestrator.sqlite3", 10)
    _db(root / "orchestrator-state" / "orchestrator-observability.sqlite3", 10)
    _db(root / "orchestrator-state" / "backups" / "x.sqlite3.bak", 1, wal=False)
    _db(root / "tracker-state" / "tracker.sqlite3", 4)
    tape = root / "replay-data" / "live_sessions" / "2026-10-22"
    tape.mkdir(parents=True)
    (tape / "option_quotes.ndjson").write_bytes(b'{"a":1}\n{"a":2}\n{"a":')   # a writer mid-line
    (tape / "session_log.lock").write_text("")
    (root / "replay-data" / "catalogue").mkdir()
    (root / "replay-data" / "catalogue" / "big.parquet").write_bytes(b"x" * 10)   # not a live path: not copied hourly
    (root / "aiad-state").mkdir()
    (root / "aiad-state" / "session_token").write_text("secret")
    return root


def test_safety_copy_takes_databases_and_todays_live_files_append_safe(tmp_path):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    now = datetime(2026, 10, 22, 6, 0, tzinfo=timezone.utc)   # 11:30 IST
    code, report = tool.safety(root, dest, keep=3, since=0, now=now)
    assert code == 0 and report["ok"], report
    out = dest / "20261022-1130"
    assert (out / "COMPLETE").is_file() and (out / "report.json").is_file()
    assert (out / "orchestrator-state" / "orchestrator.sqlite3").is_file()
    assert (out / "tracker-state" / "tracker.sqlite3").is_file()
    assert not (out / "orchestrator-state" / "orchestrator-observability.sqlite3").exists()   # default exclude
    assert not (out / "orchestrator-state" / "backups").exists()
    assert (out / "replay-data" / "live_sessions" / "2026-10-22" / "option_quotes.ndjson").read_bytes() == b'{"a":1}\n{"a":2}\n'
    assert not (out / "replay-data" / "live_sessions" / "2026-10-22" / "session_log.lock").exists()
    assert not (out / "replay-data" / "catalogue").exists()
    assert not (out / "aiad-state" / "session_token").exists()
    copy = sqlite3.connect(out / "orchestrator-state" / "orchestrator.sqlite3")
    assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"   # one self-contained file
    assert copy.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 10


def test_safety_copy_skips_live_files_older_than_today_and_keeps_the_newest_three(tmp_path):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    future = 4_000_000_000.0
    code, report = tool.safety(root, dest, since=future, now=datetime(2026, 10, 22, 3, 30, tzinfo=timezone.utc))
    assert code == 0 and report["volumes"]["replay-data"]["live_files"] == 0
    for minute in (30, 31, 32, 33, 34):
        code, report = tool.safety(root, dest, keep=3, since=0, now=datetime(2026, 10, 22, 4, minute, tzinfo=timezone.utc))
        assert code == 0
    (dest / "notes").mkdir()                       # a folder that is not a stamp is never touched
    tool.prune(dest, 3)
    assert sorted(p.name for p in dest.iterdir()) == ["20261022-1002", "20261022-1003", "20261022-1004", "notes"]
    code, report = tool.safety(root, dest, now=datetime(2026, 10, 22, 4, 34, tzinfo=timezone.utc))
    assert code == 3 and "exists" in report["refused"]                     # never overwrites a copy


def test_safety_copy_runs_at_low_priority_with_one_step_backups():
    text = (DOCKER / "volume_copy.py").read_text(encoding="utf-8")
    assert "os.nice(19)" in text and '"ionice", "-c", "3"' in text
    assert "source.backup(target, pages=-1)" in text          # one step: a stepwise copy restarts on every commit
    main = text[text.index("def main("):]
    assert main.index("low_priority()") < main.index("safety(Path(args.root)")


# ── the scheduled jobs and their windows ─────────────────────────────────────────────────────────────────────────────
def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def test_safety_copy_runs_only_inside_the_session_window():
    assert SPEC["safety"]["window_ist"] == ["09:00", "16:00"] and SPEC["safety"]["interval_minutes"] == 60
    assert SPEC["safety"]["keep"] == 1
    code = _code("Volume-Copy.ps1")
    safety = code[code.index("if ($Mode -eq 'safety') {"):code.index("} else {")]
    assert "-Start $settings.Safety.window_ist[0] -End $settings.Safety.window_ist[1]" in safety
    assert "if (-not $window.Held -and -not $Force) { exit 0 }" in safety
    assert code.index("exit 0 }") < code.index("& docker")
    assert "\"$($v.Name):/v/$($v.Key):ro\"" in code             # live volumes read-only
    assert "--cpus 1" in code


def test_after_close_copy_runs_only_after_the_close_and_raises_incidents():
    assert all(_minutes(t) >= _minutes("15:45") for t in SPEC["after_close"]["times_ist"])
    # owner 24 Oct ("one backup copy"): once a day at 16:10, two days kept; the 04:30 nightly snapshot stays
    assert SPEC["after_close"]["times_ist"] == ["16:10"]
    assert SPEC["after_close"]["keep_days"] == 1 and SPEC["after_close"]["folder"] == "local-data\\volume-backup"
    code = _code("Volume-Copy.ps1")
    assert "$freeze = Get-ChangeFreezeHold -Now $Now -CalendarFile $CalendarFile" in code   # T-1521: ops.conf window
    assert "if ($freeze.Held -and -not $Force)" in code and code.index("exit 3") < code.index("& docker")
    assert "data_backup.snapshot" in code and "'verify', '--backup'" in code
    # T-3084 (12 Nov 2026): the copy only reads the volumes (its own docker run, no compose change): no Run-Docker lock,
    # so a deploy never waits behind it (it held the lock 36 min on 12 Nov and a trades deploy gave up)
    assert "Enter-RunDockerLock" not in code and "Enter-MmExternalCopyLock -Action 'after-close-copy'" in code
    assert "watchdog\\incidents.jsonl" in code and "source = 'volume-copy'" in code
    # the day's earlier copy is replaced only after the new one verified; only day-named folders are pruned
    assert code.index("Set-Content -LiteralPath (Join-Path $partial 'COMPLETE')") < code.index("Rename-Item -LiteralPath $final")
    assert "-match '^\\d{4}-\\d{2}-\\d{2}$'" in code


def test_installer_schedules_both_copies_without_elevation():
    code = _code("Install-VolumeCopies.ps1")
    assert "-Mode $($t.Mode)" in code and "'MarketMind safety copy'" in code and "'MarketMind after-close copy'" in code
    assert "-RepetitionInterval (New-TimeSpan -Minutes ([int]$settings.Safety.interval_minutes))" in code
    assert "$settings.AfterClose.times_ist | ForEach-Object { New-ScheduledTaskTrigger -Daily -At (ConvertTo-HostTriggerTime -Clock $_) }" in code
    assert "MultipleInstances IgnoreNew" in code
    assert "RunLevel Highest" not in code and "-User SYSTEM" not in code


def test_the_hold_rule_keeps_its_default_window_for_the_old_callers():
    code = _code("MarketHoursHold.ps1")
    # G9: 08:45-15:45 on a regular day as schedule anchors, decided by the one hold rule (market_hours_guard.py --json)
    assert "[string]$Start = 'CM_CAS.open-30m'" in code and "[string]$End = 'FO.close+5m'" in code
    assert "Invoke-MmHoldRule -Now $Now -CalendarFile $CalendarFile -Start $Start -End $End" in code


def test_docs_name_the_commands_and_where_data_lives():
    commands = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    ops = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    for want in ("Migrate-ToVolumes.ps1 -DryRun", "Migrate-ToVolumes.ps1", "Volume-Copy.ps1 -Mode safety",
                 "Volume-Copy.ps1 -Mode after-close", "Install-VolumeCopies.ps1"):
        assert want in commands, want
    assert "rollback" in commands.lower() and "marketmind-prod-safety" in commands
    assert "data-volumes.json" in ops and "marketmind-prod-orchestrator-state" in ops
