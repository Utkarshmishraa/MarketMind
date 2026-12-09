"""T-1516 System > Storage, the measuring half: core/data_backup/storage_survey.py (fixture volume folders and a fixture
SQLite: days covered, retention values, a missing store, a failed store, secrets skipped) and the watchdog's storage_step
(backup results incl. a failed copy, daily growth history, read-only mounts, no survey inside the freeze)."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ss = _load("t1516_survey", ROOT / "core" / "data_backup" / "storage_survey.py")
wd = _load("t1516_watchdog", ROOT / "deploy" / "docker" / "watchdog.py")
NOW = datetime(2026, 10, 23, 17, 0, tzinfo=timezone.utc)   # 22:30 IST, Friday 23 Oct 2026

CATALOGUE = {"stores": [
    {"id": "ideas", "name": "Decisions", "volume": "orchestrator-state", "paths": ["main.sqlite3"],
     "dates": {"kind": "sqlite", "file": "main.sqlite3", "table": "ideas", "column": "created_at"},
     "retention": {"kept": "forever", "why": "no rule deletes ideas"}},
    {"id": "broken", "name": "Broken", "volume": "orchestrator-state", "paths": ["main.sqlite3"],
     "dates": {"kind": "sqlite", "file": "main.sqlite3", "table": "no_such_table", "column": "x"},
     "retention": {"kept": "forever", "why": "-"}},
    {"id": "tapes", "name": "Quote tapes", "volume": "replay-data", "paths": ["live_sessions/**"],
     "dates": {"kind": "names"}, "retention": {"kept": "forever", "why": "never pruned"}},
    {"id": "spool", "name": "Tick spool", "volume": "replay-data", "paths": ["spool/**"], "dates": {"kind": "names"},
     "retention": {"config": "signal_engine.yaml", "key": "data.spool_keep_days", "unit": "days",
                   "rule": "days older than {value} days are removed"}},
    {"id": "history", "name": "Minute history", "volume": "replay-data", "paths": ["minute_history/**"],
     "dates": {"kind": "content"}, "retention": {"kept": "forever", "why": "merged"}},
    {"id": "news", "name": "AI news", "volume": "aiad-state", "paths": ["news.sqlite3"], "dates": {"kind": "none"},
     "retention": {"env": "AI_NEWS_RETENTION_DAYS", "default": 30, "unit": "days", "rule": "kept {value} days"}},
    {"id": "server", "name": "Server files", "volume": "server-state", "paths": ["**"], "dates": {"kind": "mtime"},
     "retention": {"env": "SNAP_DAYS", "default": 0, "zero": "kept forever", "rule": "{value} days"}},
]}


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
    root, config = tmp_path / "v", tmp_path / "config"
    orch = root / "orchestrator-state"
    orch.mkdir(parents=True)
    conn = sqlite3.connect(orch / "main.sqlite3")
    conn.execute("CREATE TABLE ideas (id INTEGER PRIMARY KEY, created_at TEXT)")
    # 14 Oct 21:02 UTC is 15 Oct IST: the first day held is the IST day
    conn.executemany("INSERT INTO ideas (created_at) VALUES (?)",
                     [("2026-10-14T21:02:53+00:00",), ("2026-10-20T05:00:00+00:00",), ("2026-10-23T09:44:53+00:00",)])
    conn.commit()
    conn.close()
    replay = root / "replay-data"
    for day, size in (("2026-10-19", 300), ("2026-10-21", 500), ("2026-10-23", 700)):
        (replay / "live_sessions" / day).mkdir(parents=True)
        (replay / "live_sessions" / day / "option_quotes.ndjson").write_bytes(b"x" * size)
    for day in ("2026-10-16", "2026-10-22", "2026-10-23"):
        (replay / "spool" / day).mkdir(parents=True)
        (replay / "spool" / day / "part.bin").write_bytes(b"s" * 10)
    (replay / "minute_history" / "minute").mkdir(parents=True)
    (replay / "minute_history" / "minute" / "ABB.json").write_text(
        '{"symbol": "ABB", "from": "2026-08-31", "validated_at": "2026-10-23T16:20:11+05:30", "candles": [["2026-08-31T09:15:00+0530", 1]'
        + ", [1]" * 200 + ', ["2026-10-23T15:14:00+0530", 2]], "expiry": "2026-11-27"}', encoding="utf-8")
    server = root / "server-state"
    server.mkdir()
    (server / "notes.txt").write_text("n", encoding="utf-8")
    (server / ".env.local").write_text("FIXTURE_VALUE=never-read", encoding="utf-8")
    config.mkdir()
    (config / "signal_engine.yaml").write_text("data:\n  spool_keep_days: 3\n", encoding="utf-8")
    return root, config


def _by_id(body: dict) -> dict:
    return {s["id"]: s for s in body["stores"]}


def test_storage_view_survey_days_sizes_retention_and_failures(tmp_path):
    root, config = _fixture(tmp_path)
    body = ss.survey(root, CATALOGUE, config, now=NOW)
    stores = _by_id(body)
    dec = stores["ideas"]
    assert (dec["state"], dec["first_day"], dec["last_day"], dec["span_days"]) == ("ok", "2026-10-15", "2026-10-23", 9)
    assert dec["retention"]["forever"] and dec["retention"]["text"].startswith("kept forever")
    # one store's failure is that store's row with a reason, never the survey
    assert stores["broken"]["state"] == "failed" and "no_such_table" in stores["broken"]["reason"]
    tapes = stores["tapes"]
    assert (tapes["bytes"], tapes["files"], tapes["days_with_data"]) == (1500, 3, 3)
    assert tapes["recent_bytes_by_day"] == {"2026-10-19": 300, "2026-10-21": 500, "2026-10-23": 700}
    spool = stores["spool"]
    assert spool["retention"]["value"] == 3 and spool["retention"]["text"] == "days older than 3 days are removed"
    assert spool["retention"]["setting"] == "signal_engine.yaml data.spool_keep_days" and spool["span_days"] == 8
    # candle stamps, not the file's expiry (a future date is never "held")
    assert (stores["history"]["first_day"], stores["history"]["last_day"]) == ("2026-08-31", "2026-10-23")
    news = stores["news"]
    assert news["state"] == "missing" and "aiad-state" in news["reason"]
    assert news["retention"]["text"] == "kept 30 days (code default)"
    server = stores["server"]
    assert server["files"] == 1 and server["retention"]["forever"]           # the secret file is never listed
    assert body["volumes"]["aiad-state"] == {"state": "missing"} and body["disk"]["free_bytes"] > 0
    assert "never-read" not in json.dumps(body) and ".env" not in json.dumps(body)


def test_storage_view_survey_store_with_nothing_on_disk_is_missing(tmp_path):
    root, config = _fixture(tmp_path)
    catalogue = {"stores": [{"id": "x", "name": "X", "volume": "replay-data", "paths": ["nothing/**"],
                             "dates": {"kind": "names"}, "retention": {"kept": "forever", "why": "-"}}]}
    row = ss.survey(root, catalogue, config, now=NOW)["stores"][0]
    assert row["state"] == "missing" and "nothing/**" in row["reason"]
    # T-3809 (17 Nov: "Raw capture spool: days unknown"): a store empty by design between sessions is empty, not missing
    catalogue["stores"][0]["empty_ok"] = "empty between sessions"
    row = ss.survey(root, catalogue, config, now=NOW)["stores"][0]
    assert (row["state"], row["bytes"], row["files"], row["reason"]) == ("ok", 0, 0, "empty between sessions")
    # the real registry says so for the raw capture spool
    real = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))
    assert next(s for s in real["stores"] if s["id"] == "raw-spool")["empty_ok"].startswith("empty between sessions")


def test_t3809_dated_days_listed_and_an_undated_store_says_why(tmp_path):
    root, config = _fixture(tmp_path)
    stores = _by_id(ss.survey(root, CATALOGUE, config, now=NOW))
    assert stores["tapes"]["dated_days"] == ["2026-10-19", "2026-10-21", "2026-10-23"]
    catalogue = {"stores": [{"id": "u", "name": "U", "volume": "replay-data", "paths": ["live_sessions/**"],
                             "dates": {"kind": "none"}, "retention": {"kept": "forever", "why": "-"}}]}
    row = ss.survey(root, catalogue, config, now=NOW)["stores"][0]
    assert row["reason"].startswith("not dated: its files carry no day")


def test_storage_view_survey_opens_databases_read_only(tmp_path):
    root, config = _fixture(tmp_path)
    db = root / "orchestrator-state" / "main.sqlite3"
    before = db.read_bytes()
    ss.survey(root, CATALOGUE, config, now=NOW)
    assert db.read_bytes() == before
    assert not (root / "orchestrator-state" / "main.sqlite3-wal").exists()


def test_storage_view_cli_prints_one_json(tmp_path, capsys):
    root, config = _fixture(tmp_path)
    cat = tmp_path / "cat.json"
    cat.write_text(json.dumps(CATALOGUE), encoding="utf-8")
    assert ss.main(["--root", str(root), "--catalogue", str(cat), "--config-dir", str(config)]) == 0
    body = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert body["schema"] == "mm.storage_survey.v1" and len(body["stores"]) == len(CATALOGUE["stores"])


def test_storage_view_real_catalogue_names_known_volumes():
    cat = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))
    keys = {v["key"] for v in json.loads((ROOT / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]}
    ids = [s["id"] for s in cat["stores"]]
    assert len(ids) == len(set(ids))
    for store in cat["stores"]:
        vols = store["volume"] if isinstance(store["volume"], list) else [store["volume"]]
        assert set(vols) <= keys, store["id"]
        assert store["dates"]["kind"] in ss.DATES_FROM and store.get("holds") and store.get("retention")
        ret = store["retention"]
        assert ret.get("kept") == "forever" and ret.get("why") or ret.get("config") and ret.get("key") or ret.get("env")
        if ret.get("config"):   # the named setting exists in core/config
            text = (ROOT / "core" / "config" / ret["config"]).read_text(encoding="utf-8")
            assert ret["key"].split(".")[-1] + ":" in text, store["id"]


KEEP = {"decisions", "evidence", "operations-log", "operations-archive", "paper-ledger", "job-history", "market-events",
        "trades", "option-chain", "instruments", "market-data-archive", "quote-tapes", "live-ticks", "raw-capture",
        "raw-spool", "capture-coverage", "live-bars", "engine-signals", "option-minute-bars", "day-checks",
        "server-news", "session-exports", "ai-news", "ai-knowledge", "ai-app"}
REFETCHABLE = {"history-days-cache", "minute-history", "stock-candles", "backtest-cache", "chart-candles", "fo-eod"}
TRANSIENT = {"replay-check", "upgrade-copies", "tick-spool"}


def test_t_storage_order_9_dec_every_store_is_keep_refetchable_or_transient_and_only_keep_is_backed_up():
    """Owner order 9 Dec 2026: only what cannot be fetched again is stored long term. Old: no store had a class, the
    candle caches, the 5.9 GB F&O end-of-day store and the upgrade copies were 'kept forever' and in every backup."""
    cat = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in cat["stores"]}
    assert set(by_id) == KEEP | REFETCHABLE | TRANSIENT
    for sid, store in by_id.items():
        want = "keep" if sid in KEEP else "refetchable" if sid in REFETCHABLE else "transient"
        assert store["class"] == want, sid
    for sid in REFETCHABLE:   # a refetchable store names its source and is in no backup (the Kite candles also in no archive)
        store = by_id[sid]
        assert store["refetch"].strip() and (sid == "fo-eod" or "https://kite.trade/docs/connect/v3/historical/" in store["refetch"]
                                              and "retrieved 9 Dec 2026" in store["refetch"]), sid
        # chart-candles is 0.19 GB on the server-candles volume, whose folder is not its key (the snapshot cannot name it)
        assert sid == "chart-candles" or store["snapshot"]["excluded"] is True, sid
    for sid in KEEP:      # what Kite cannot give back is never left out of a backup (the raw originals reach E: by the archive)
        assert not by_id[sid].get("snapshot", {}).get("excluded") or sid == "raw-capture", sid
    # a transient store has a rule that removes it, with a setting that exists
    for sid in TRANSIENT:
        ret = by_id[sid]["retention"]
        assert ret.get("config") and not ret.get("kept"), sid
    assert by_id["upgrade-copies"]["retention"]["key"] == "migration_backups.keep_days"
    assert by_id["replay-check"]["retention"]["key"] == "one_off_folders.enabled"


def test_t_storage_order_9_dec_the_survey_carries_the_class_and_the_spool_keeps_one_day(tmp_path):
    cat = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))
    store = next(s for s in cat["stores"] if s["id"] == "tick-spool")
    row = ss.measure_store(store, tmp_path, {"replay-data": []}, ROOT / "core" / "config", "2026-12-09")
    assert row["class"] == "transient" and row["retention"]["value"] == 1     # was 3 days: the raw capture holds the packets
    import yaml
    off = yaml.safe_load((ROOT / "core" / "config" / "storage_retention.yaml").read_text(encoding="utf-8"))
    assert off["migration_backups"]["enabled"] is True and off["one_off_folders"]["folders"] == ["replay-check"]


def _jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_storage_view_backups_last_result_failed_copy_and_paths_hidden(tmp_path):
    copies, nightly = tmp_path / "copies.jsonl", tmp_path / "nightly.jsonl"
    _jsonl(copies, [
        {"at": "2026-10-22T15:00:02Z", "mode": "after-close", "ok": True, "seconds": 1900, "detail": "D:\\MarketMind\\local-data\\volume-backup\\2026-10-22 : 8 volumes", "day": "2026-10-22", "files": 23000},
        {"at": "2026-10-23T09:30:01Z", "mode": "safety", "ok": True, "seconds": 15, "detail": "ok", "databases": 13},
        {"at": "2026-10-23T15:00:02Z", "mode": "after-close", "ok": False, "seconds": 40, "detail": "after-close snapshot of marketmind-prod-replay-data failed: disk full; kept at D:\\MarketMind\\local-data\\volume-backup\\2026-10-23.partial"},
    ])
    _jsonl(nightly, [{"at": "2026-10-22T23:00:01Z", "seconds": 1309, "ok": True, "snapshot": "20261023-043003", "exit": 0},
                     {"at": "2026-10-22T23:21:50Z", "event": "mirror", "exit": 0, "detail": "External drive E: not connected: 2 day(s) waiting."}])
    rows = ss.backups(copies, nightly)
    after = rows["after_close"]
    assert (after["state"], after["ok"], after["last_ok_at"]) == ("failed", False, "2026-10-22T15:00:02Z")
    assert "disk full" in after["detail"] and "D:\\" not in after["detail"] and "the backup folder" in after["detail"]
    assert rows["safety"]["state"] == "ok" and rows["nightly"]["snapshot"] == "20261023-043003"
    assert rows["external"]["state"] == "waiting"
    assert ss.backups(tmp_path / "none.jsonl", tmp_path / "none2.jsonl")["after_close"]["state"] == "none"


def test_a_failed_external_step_is_its_own_row_and_never_fails_the_backup(tmp_path):
    # 16 Nov 2026: the after-close copy was complete on D: but its external copy's rename failed; the page said
    # "After-close copy: Failed". Now the D: backup and the external step are separate rows with separate states.
    copies, nightly = tmp_path / "copies.jsonl", tmp_path / "nightly.jsonl"
    _jsonl(copies, [
        {"at": "2026-11-16T13:40:02Z", "mode": "after-close", "ok": True, "detail": "D:\\x\\2026-11-16 : 9 volumes", "day": "2026-11-16"},
        {"at": "2026-11-16T13:41:00Z", "mode": "external-copy", "ok": False, "state": "failed", "exit": 1, "day": "2026-11-16",
         "detail": "Rename-Item : Cannot create a file when that file already exists.",
         "rerun": "powershell -NoProfile -ExecutionPolicy Bypass -File deploy\\docker\\Copy-BackupToDrive.ps1 -Kind volume-backup"},
    ])
    _jsonl(nightly, [{"at": "2026-11-15T23:00:02Z", "ok": True, "snapshot": "20261116-043003", "exit": 0},
                     {"at": "2026-11-15T23:26:20Z", "event": "mirror", "exit": 0, "detail": "2 day(s) copied and verified"}])
    rows = ss.backups(copies, nightly)
    assert rows["after_close"]["state"] == "ok" and rows["after_close"]["day"] == "2026-11-16"
    ext = rows["external"]
    assert ext["state"] == "failed" and "copy of the after-close backup failed" in ext["detail"]
    assert "Cannot create a file" in ext["detail"] and "Copy-BackupToDrive.ps1" in ext["detail"]
    assert {s["name"]: s["state"] for s in ext["steps"]} == {"copy of the after-close backup": "failed", "market-data archive copy": "ok"}
    # the recheck after the repair appends a true row: the newest row of that step decides
    _jsonl(copies, [json.loads(line) for line in copies.read_text(encoding="utf-8").splitlines()] + [
        {"at": "2026-11-16T17:00:00Z", "mode": "external-copy", "ok": True, "state": "ok", "day": "2026-11-16", "recheck": True,
         "detail": "recheck: a verified copy of 2026-11-16 is on the external drive"}])
    assert ss.backups(copies, nightly)["external"]["state"] == "ok"


def test_t3809_external_steps_are_shown_for_the_newest_nightly_run(tmp_path):
    # 17 Nov 2026 (System page "External drive copy: Failed"): the 16 Nov run's restore check and archive copy could not
    # start (0xC0000142); the 17 Nov run was still on its way to them (snapshot 04:30-06:44, copy to 07:17, drill running),
    # yet the page showed the 16 Nov failures as today's. Old code: state "failed".
    copies, nightly = tmp_path / "copies.jsonl", tmp_path / "nightly.jsonl"
    _jsonl(copies, [{"at": "2026-11-16T16:39:49Z", "mode": "external-copy", "ok": True, "state": "ok", "day": "2026-11-16"}])
    _jsonl(nightly, [
        {"at": "2026-11-14T01:00:00Z", "event": "external_drill", "exit": 0, "detail": "restore drill passed"},
        {"at": "2026-11-15T23:00:02Z", "ok": False, "snapshot": "20261116-043003", "exit": 1},
        {"at": "2026-11-15T23:26:20Z", "event": "external_drill", "exit": -1073741502, "detail": ""},
        {"at": "2026-11-15T23:26:20Z", "event": "mirror", "exit": -1073741502, "detail": ""},
        {"at": "2026-11-16T23:00:02Z", "ok": True, "snapshot": "20261117-043010", "exit": 0},
        {"at": "2026-11-17T01:14:37Z", "event": "external_copy", "exit": 0, "detail": "Copied and verified"},
    ])
    during = datetime(2026, 11, 17, 3, 0, tzinfo=timezone.utc)   # 08:30 IST, the drill still running
    ext = ss.backups(copies, nightly, now=during)["external"]
    assert ext["state"] == "running", ext
    assert "has not reached it yet" in ext["detail"] and "17 Nov 04:30" in ext["detail"]
    assert "previous result (16 Nov 04:56) was failed" in ext["detail"]
    assert {s["name"]: s["state"] for s in ext["steps"]}["market-data archive copy"] == "running"
    # the task's time is over and the steps never wrote a row: that run did not reach them (a fault of THAT run)
    late = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)
    ext = ss.backups(copies, nightly, now=late)["external"]
    assert ext["state"] == "failed" and "did not run in the nightly run that started 17 Nov 04:30 IST" in ext["detail"]
    # a step held at the market-hours hold waits for the next night (never failed)
    _jsonl(nightly, [json.loads(line) for line in nightly.read_text(encoding="utf-8").splitlines()] + [
        {"at": "2026-11-17T01:47:52Z", "event": "mirror", "exit": 0, "detail": "1 day(s) copied and verified"},
        {"at": "2026-11-17T01:47:53Z", "event": "external_drill", "exit": None, "state": "waiting",
         "detail": "python.exe was stopped when the market-hours hold began (08:45 IST); it runs again the next night"}])
    ext = ss.backups(copies, nightly, now=late)["external"]
    assert ext["state"] == "waiting" and "market-hours hold" in ext["detail"]
    # review S2: the same step waiting a second night is act now (failed), as is a copy with no good result for 48 h
    _jsonl(nightly, [json.loads(line) for line in nightly.read_text(encoding="utf-8").splitlines()] + [
        {"at": "2026-11-17T23:00:02Z", "ok": True, "snapshot": "20261118-043000", "exit": 0},
        {"at": "2026-11-18T01:47:53Z", "event": "external_drill", "exit": None, "state": "waiting", "detail": "not started: 60 min left"}])
    ext = ss.backups(copies, nightly, now=datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc))["external"]
    # review 17 Nov (2nd): the drill waits by design most weekday nights: two nights waiting is not an alert, only its
    # age (10 days since its last good result) is
    assert {s["name"]: s["state"] for s in ext["steps"]}["restore check of the copies on the drive"] == "waiting"
    ext = ss.backups(copies, nightly, now=datetime(2026, 11, 24, 3, 0, tzinfo=timezone.utc))["external"]
    assert ext["state"] == "failed" and "restore check of the copies on the drive has not succeeded" in ext["detail"]
    # the drive left unplugged is never good: its drill escalates by age too (old code: "waiting" for ever)
    unplugged = [{"at": "2026-11-01T01:00:00Z", "event": "external_drill", "exit": 0, "detail": "restore drill passed"},
                 {"at": "2026-11-17T23:00:02Z", "ok": True, "snapshot": "c", "exit": 0},
                 {"at": "2026-11-18T01:00:00Z", "event": "external_drill", "exit": 0, "detail": "not run: E:\\MarketMind-Backups is not connected"}]
    _jsonl(nightly, unplugged)
    ext = ss.backups(copies, nightly, now=datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc))["external"]
    assert ext["state"] == "failed" and "restore check of the copies on the drive has not succeeded" in ext["detail"]
    # a drill that is not due is a good night
    _jsonl(nightly, unplugged[:2] + [{"at": "2026-11-18T01:00:00Z", "event": "external_drill", "exit": 0,
                                      "detail": "not run: the last drill passed on 2026-11-16; the next one is due after 7 days"}])
    assert {s["name"]: s["state"] for s in ss.backups(copies, nightly, now=datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc))["external"]["steps"]}[
        "restore check of the copies on the drive"] == "ok"
    # the archive copy waiting two nights in a row is act now
    twice = [{"at": "2026-11-16T01:00:00Z", "event": "mirror", "exit": 0, "detail": "copied"},
             {"at": "2026-11-16T23:00:02Z", "ok": True, "snapshot": "d", "exit": 0},
             {"at": "2026-11-17T01:00:00Z", "event": "mirror", "exit": None, "state": "waiting", "detail": "not run: hold"},
             {"at": "2026-11-17T23:00:02Z", "ok": True, "snapshot": "e", "exit": 0},
             {"at": "2026-11-18T01:00:00Z", "event": "mirror", "exit": None, "state": "waiting", "detail": "not run: hold"}]
    _jsonl(nightly, twice)
    ext = ss.backups(copies, nightly, now=datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc))["external"]
    assert ext["state"] == "failed" and "market-data archive copy waited two nights in a row" in ext["detail"]
    lone = [{"at": "2026-11-14T23:00:02Z", "ok": True, "snapshot": "a", "exit": 0},
            {"at": "2026-11-15T01:00:00Z", "event": "mirror", "exit": 0, "detail": "copied"},
            {"at": "2026-11-17T23:00:02Z", "ok": True, "snapshot": "b", "exit": 0},
            {"at": "2026-11-18T01:00:00Z", "event": "mirror", "exit": None, "state": "waiting", "detail": "not run: hold"}]
    _jsonl(nightly, lone)
    ext = ss.backups(copies, nightly, now=datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc))["external"]
    assert ext["state"] == "failed" and "market-data archive copy has not succeeded" in ext["detail"] and "limit 48 h" in ext["detail"]


def test_storage_view_history_one_sample_per_day():
    s1 = {"day": "2026-10-22", "measured_at": "x", "stores": [{"id": "a", "state": "ok", "bytes": 100}]}
    s2 = {"day": "2026-10-23", "measured_at": "y", "stores": [{"id": "a", "state": "ok", "bytes": 160},
                                                            {"id": "b", "state": "failed"}]}
    s3 = {"day": "2026-10-23", "measured_at": "z", "stores": [{"id": "a", "state": "ok", "bytes": 170}]}
    hist = ss.merge_history(ss.merge_history(ss.merge_history([], s1), s2), s3)
    assert hist == [{"day": "2026-10-22", "at": "x", "stores": {"a": 100}}, {"day": "2026-10-23", "at": "z", "stores": {"a": 170}}]
    assert len(ss.merge_history([{"day": f"2026-09-{d:02d}", "stores": {}} for d in range(1, 30)], None)) == ss.HISTORY_KEEP


class _Docker:
    def __init__(self, body: dict | None, code: int = 0):
        self.calls, self.body, self.code = [], body, code

    def __call__(self, *args, timeout=None):
        self.calls.append(args)
        if args[0] == "inspect":
            return subprocess.CompletedProcess(args, 0, "marketmind/ideas:prod\n", "")
        return subprocess.CompletedProcess(args, self.code, "progress\n" + (json.dumps(self.body) if self.body else ""), "boom")


def _volumes(tmp_path: Path) -> Path:
    path = tmp_path / "data-volumes.json"
    path.write_text(json.dumps({"volumes": [{"key": "orchestrator-state"}, {"key": "replay-data"}, {"key": "client-cache", "copy": False}],
                                "safety": {"keep": 3}, "after_close": {"keep_days": 5}}), encoding="utf-8")
    return path


def test_storage_view_watchdog_step_mounts_read_only_and_writes_the_file(tmp_path):
    data_root = tmp_path / "local-data" / "docker"
    _jsonl(tmp_path / "local-data" / "volume-backup" / "copies.jsonl",
           [{"at": "2026-10-23T10:40:02Z", "mode": "after-close", "ok": True, "detail": "ok", "day": "2026-10-23"}])
    survey = {"schema": "mm.storage_survey.v1", "measured_at": NOW.isoformat(), "day": "2026-10-23",
              "stores": [{"id": "a", "state": "ok", "bytes": 5}], "volumes": {}, "disk": None}
    docker = _Docker(survey)
    note = wd.storage_step(data_root, wd.POLICY.load_conf(), NOW, dry_run=False, docker=docker, survey_mod=ss,
                           schedule_fn=wd._load_schedule, volumes_file=_volumes(tmp_path))
    assert note == {"surveyed": True, "error": None}
    run = next(c for c in docker.calls if c[0] == "run")
    mounts = [run[i + 1] for i, a in enumerate(run) if a == "-v"]
    assert mounts == ["marketmind-prod-orchestrator-state:/v/orchestrator-state:ro", "marketmind-prod-replay-data:/v/replay-data:ro"]
    assert "--network" in run and "none" in run and "data_backup.storage_survey" in run
    body = json.loads((data_root / "watchdog" / "storage.json").read_text(encoding="utf-8"))
    assert body["survey"]["stores"][0]["bytes"] == 5 and body["backups"]["after_close"]["state"] == "ok"
    assert body["policy"]["after_close_keep_days"] == 5 and body["history"][0]["stores"] == {"a": 5}
    # not due again for six hours: the next run refreshes the backups only and keeps the survey
    docker2 = _Docker(survey)
    wd.storage_step(data_root, wd.POLICY.load_conf(), NOW, dry_run=False, docker=docker2, survey_mod=ss, schedule_fn=wd._load_schedule,
                    volumes_file=_volumes(tmp_path))
    assert docker2.calls == [] and json.loads((data_root / "watchdog" / "storage.json").read_text())["survey"] == survey


def test_storage_view_watchdog_step_failure_kept_and_freeze_skips(tmp_path):
    data_root = tmp_path / "local-data" / "docker"
    docker = _Docker(None, code=1)
    note = wd.storage_step(data_root, wd.POLICY.load_conf(), NOW, dry_run=False, docker=docker, survey_mod=ss, schedule_fn=wd._load_schedule,
                           volumes_file=_volumes(tmp_path))
    assert note["surveyed"] is False and "exit 1" in note["error"]
    body = json.loads((data_root / "watchdog" / "storage.json").read_text(encoding="utf-8"))
    assert body["survey"] is None and "exit 1" in body["survey_error"]
    # inside the freeze on a trading day no container is started (10:00 IST Friday 23 Oct)
    session = datetime(2026, 10, 23, 4, 30, tzinfo=timezone.utc)
    docker3 = _Docker({"stores": []})
    wd.storage_step(tmp_path / "other" / "docker", wd.POLICY.load_conf(), session, dry_run=False, docker=docker3, survey_mod=ss,
                    schedule_fn=wd._load_schedule, volumes_file=_volumes(tmp_path))
    assert docker3.calls == []
    conf = wd.POLICY.load_conf()   # T-1521: the window comes from deploy/ops.conf; a conf without one holds the whole day
    real = wd._load_schedule
    assert wd.freeze_now(session, conf, real)["held"] and not wd.freeze_now(NOW, conf, real)["held"]
    assert wd.freeze_now(NOW, {}, real)["held"]
    assert wd.freeze_now(NOW, conf, lambda: None)["held"]   # G9: no reader: every weekday is held whole (fail safe)


def test_t2781_the_news_retention_said_on_the_storage_page_is_the_news_code_default():
    """T-2781 (5 Nov): the storage page said news is kept 30 days while aiad.news.contracts keeps 90 by default."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    stores = json.loads((root / "core/config/storage_stores.json").read_text(encoding="utf-8"))
    news = next(s for s in stores["stores"] if s["id"] == "ai-news")
    code = (root / "ai/src/aiad/news/contracts.py").read_text(encoding="utf-8")
    default = int(re.search(r"^RETENTION_DAYS_DEFAULT = (\d+)", code, re.M).group(1))
    assert news["retention"]["default"] == default


COMPACT_SPEC = {"day": "Saturday", "time_ist": "10:00", "every_days": 7, "retry_minutes": 60}


def test_t3086_disk_files_from_the_cleanup_record_and_the_compact_files(tmp_path):
    """T-3086: the disk file's size, data and slack come from the newest cleanup.jsonl record that has them; the last
    compact from compact-disks-last.txt; the last try from the task's UTF-16 log (PowerShell *>>), host paths hidden."""
    log = tmp_path / "cleanup.jsonl"
    _jsonl(log, [{"at": "2026-11-11T23:30:00+05:30", "docker": {"vhdx_gb": 70.0, "held_gb": 50.0, "vhdx_slack_gb": 20.0}},
                 {"at": "2026-11-12T07:51:36+05:30", "docker": {"build_cache_gb": 14.77, "images_gb": 12.05, "volumes_gb": 30.16,
                                                                 "held_gb": 56.98, "vhdx_gb": 74.16, "vhdx_slack_gb": 17.18}},
                 {"at": "2026-11-12T09:00:00+05:30", "docker": None}])   # a run without docker keeps the last measurement
    last = tmp_path / "compact-disks-last.txt"
    last.write_text("2026-11-07T05:12:00.0000000Z\r\n", encoding="ascii")
    task_log = tmp_path / "compact-disks.log"
    task_log.write_bytes("﻿D:\\DockerDesktop\\x.vhdx : 74.2 GB\r\nRefused: 8 container(s) still run.\r\n".encode("utf-16-le"))
    out = ss.disk_files(log, last, task_log, COMPACT_SPEC)
    docker = out["files"][0]
    assert (docker["state"], docker["measured_at"], docker["file_gb"], docker["data_gb"], docker["slack_gb"]) == \
        ("ok", "2026-11-12T07:51:36+05:30", 74.16, 56.98, 17.18)
    compact = out["compact"]
    assert compact["last_ok_at"] == "2026-11-07T05:12:00+00:00" and compact["every_days"] == 7
    assert compact["last_attempt"] == "Refused: 8 container(s) still run." and compact["last_attempt_at"]
    none = ss.disk_files(tmp_path / "no.jsonl", tmp_path / "no.txt", tmp_path / "no.log", None)
    assert none["files"][0]["state"] == "none" and none["files"][0]["file_gb"] is None
    assert none["compact"] == {"last_ok_at": None, "last_attempt_at": None, "last_attempt": None, "every_days": None,
                               "day": None, "time_ist": None, "retry_minutes": None}


def test_t3086_watchdog_writes_the_disk_files_into_storage_json(tmp_path):
    data_root = tmp_path / "local-data" / "docker"
    _jsonl(tmp_path / "local-data" / "cleanup" / "cleanup.jsonl",
           [{"at": "2026-10-23T22:00:00+05:30", "docker": {"vhdx_gb": 61.9, "held_gb": 22.7, "vhdx_slack_gb": 39.2}}])
    (tmp_path / "local-data" / "compact-disks-last.txt").write_text("2026-10-17T05:00:00Z", encoding="ascii")
    volumes = _volumes(tmp_path)
    spec = json.loads(volumes.read_text(encoding="utf-8"))
    volumes.write_text(json.dumps({**spec, "compact": COMPACT_SPEC}), encoding="utf-8")
    session = datetime(2026, 10, 23, 4, 30, tzinfo=timezone.utc)   # inside the freeze: no survey, the host facts still
    wd.storage_step(data_root, wd.POLICY.load_conf(), session, dry_run=False, docker=_Docker(None), survey_mod=ss,
                    schedule_fn=wd._load_schedule, volumes_file=volumes)
    body = json.loads((data_root / "watchdog" / "storage.json").read_text(encoding="utf-8"))
    assert body["disk_files"]["files"][0]["file_gb"] == 61.9 and body["disk_files"]["files"][0]["slack_gb"] == 39.2
    assert body["disk_files"]["compact"]["last_ok_at"] == "2026-10-17T05:00:00+00:00"
    assert body["disk_files"]["compact"]["day"] == "Saturday" and body["disk_files"]["compact"]["last_attempt"] is None


def test_t3340_wsl_disk_file_from_the_same_cleanup_record(tmp_path):
    """T-3340: Ubuntu's ext4.vhdx against the data in it comes from the same cleanup.jsonl record (key "wsl"), newest
    record that has it; a record without it never blanks the last measurement, and no record means no size."""
    log = tmp_path / "cleanup.jsonl"
    _jsonl(log, [{"at": "2026-11-12T23:30:00+05:30", "docker": {"vhdx_gb": 85.87, "held_gb": 57.66, "vhdx_slack_gb": 28.21},
                  "wsl": {"vhdx_gb": 72.04, "held_gb": 16.31, "vhdx_slack_gb": 55.73}},
                 {"at": "2026-11-13T07:51:00+05:30", "docker": {"vhdx_gb": 86.0, "held_gb": 58.0, "vhdx_slack_gb": 28.0}}])
    docker, wsl = ss.disk_files(log, tmp_path / "no.txt", tmp_path / "no.log", None)["files"]
    assert docker["measured_at"] == "2026-11-13T07:51:00+05:30" and docker["file_gb"] == 86.0
    assert (wsl["id"], wsl["name"], wsl["state"], wsl["measured_at"], wsl["file_gb"], wsl["data_gb"], wsl["slack_gb"]) == \
        ("wsl", "WSL Ubuntu disk file", "ok", "2026-11-12T23:30:00+05:30", 72.04, 16.31, 55.73)
    none = ss.disk_files(tmp_path / "no.jsonl", tmp_path / "no.txt", tmp_path / "no.log", None)["files"][1]
    assert none["state"] == "none" and none["file_gb"] is None and none["data_gb"] is None


def test_t3340_the_cleanup_records_the_wsl_disk_file_read_only():
    """T-3340: Daily-Cleanup.ps1 records Get-MmWslDiskFootprint under "wsl" in the one cleanup record, measured only:
    the file size from the host, the used bytes from df inside the distro (no compaction, no shutdown)."""
    script = (ROOT / "deploy" / "docker" / "Daily-Cleanup.ps1").read_text(encoding="utf-8-sig")
    assert "$wsl = Get-MmWslDiskFootprint" in script and "wsl = $wsl;" in script
    helper = (ROOT / "deploy" / "docker" / "DockerFootprint.ps1").read_text(encoding="utf-8-sig")
    body = helper[helper.index("function Get-MmWslDiskFootprint"):]
    assert "df -B1 --output=used /" in body
    for forbidden in ("Optimize-VHD", "diskpart", "--shutdown", "--terminate", "fstrim", "Remove-Item"):
        assert forbidden not in body, forbidden


def test_t2972_operations_log_retention_is_read_as_whole_utc_days():
    """T-2972: the Operations log is pruned by whole UTC days (shared.observability.archive), so its registry row says
    so and the survey passes it on; every other store keeps the IST-day default."""
    stores = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))["stores"]
    spec = next(s for s in stores if s["id"] == "operations-log")["retention"]
    assert ss.retention(spec, None)["day_basis"] == "utc"
    assert ss.retention({"kept": "forever"}, None)["day_basis"] == "ist"


# ── T-3889: storage.json carries the host drive's own free space (D:), its folders and their trend ────────────────────
GIB = 2 ** 30


class _Usage:
    def __init__(self, free, total):
        self.free, self.total = free, total


SIZES = [{"day": "2026-10-10", "total": 1 * GIB, "folders": {"old": 1}},          # outside the 7-day window
         {"day": "2026-10-16", "total": 10 * GIB, "folders": {"a": 1}},
         {"day": "2026-10-20", "total": 13 * GIB},
         {"day": "2026-10-23", "total": 17 * GIB, "folders": {"server-state": 9 * 10**9, "ai": 3 * 10**9}}]


def test_t3889_size_trend_is_bytes_per_day_inside_the_window_never_a_guess():
    assert wd.size_trend(SIZES) == {"bytes_per_day": GIB, "days": 7, "samples": 3}   # (17 - 10) GB over 7 days
    assert wd.size_trend(SIZES[-1:])["bytes_per_day"] is None
    assert wd.size_trend([]) == {"bytes_per_day": None, "days": 0, "samples": 0}
    shrink = [{"day": "2026-10-22", "total": 5 * GIB}, {"day": "2026-10-23", "total": 3 * GIB}]
    assert wd.size_trend(shrink)["bytes_per_day"] == -2 * GIB                          # a clean-up is not hidden


def test_t3889_host_drive_facts_are_the_drive_not_the_vm():
    facts = wd.host_drive_facts(_Usage(109 * GIB, 476 * GIB), "D:\\", SIZES, NOW)
    assert facts == {"drive": "D:", "free_bytes": 109 * GIB, "total_bytes": 476 * GIB, "measured_at": NOW.isoformat(),
                     "folders": {"server-state": 9 * 10**9, "ai": 3 * 10**9}, "folders_day": "2026-10-23",
                     "folders_growth_bytes_per_day": GIB, "folders_trend_days": 7}
    assert wd.host_drive_facts(_Usage(1, 2), "", [], NOW)["folders"] == {}


def test_t3889_storage_step_writes_host_drive_from_the_local_data_drive(tmp_path, monkeypatch):
    data_root = tmp_path / "local-data" / "docker"
    seen = []

    def usage(path):
        seen.append(Path(path))
        return _Usage(109 * GIB, 476 * GIB)
    monkeypatch.setattr(wd.shutil, "disk_usage", usage)
    wd.storage_step(data_root, wd.POLICY.load_conf(), NOW, dry_run=False, allow_survey=False, survey_mod=ss,
                    schedule_fn=wd._load_schedule, volumes_file=_volumes(tmp_path), sizes=SIZES)
    body = json.loads((data_root / "watchdog" / "storage.json").read_text(encoding="utf-8"))
    assert tmp_path / "local-data" in seen
    assert body["host_drive"]["free_bytes"] == 109 * GIB and body["host_drive"]["folders_growth_bytes_per_day"] == GIB


def test_t3789_a_waiting_safety_copy_reads_waiting_and_a_never_good_restore_check_is_not_failed_on_its_first_night(tmp_path):
    # 19 Nov 2026 (System > Health 11:20 IST "Backups 2 of 4 OK"). (1) The 11:00 safety copy waited for a database a
    # service had in use (row state "waiting", ok null): old code read every ok-not-true row as "failed". (2) The external
    # row read "failed" at 06:52 while the copies on E: were good: the restore check had never had a good result, which
    # the old rule counted as infinitely old; it now counts from its first try (14 Nov) against its 10 day limit.
    copies, nightly = tmp_path / "copies.jsonl", tmp_path / "nightly.jsonl"
    _jsonl(copies, [
        {"at": "2026-11-19T04:30:02Z", "mode": "safety", "ok": True, "seconds": 651, "detail": "ok", "databases": 110},
        {"at": "2026-11-19T05:30:02Z", "mode": "safety", "ok": None, "state": "waiting", "seconds": 90,
         "detail": "waiting, not failed: aiad-state/news.sqlite3 was in use by a service each time the copy tried"},
        {"at": "2026-11-18T12:26:06Z", "mode": "external-copy", "ok": True, "state": "ok", "day": "2026-11-18"}])
    _jsonl(nightly, [
        {"at": "2026-11-14T00:09:16Z", "event": "external_drill", "exit": 0, "detail": "not run: E:\\MarketMind-Backups is not connected"},
        {"at": "2026-11-18T23:00:02Z", "ok": True, "snapshot": "20261119-043008", "exit": 0},
        {"at": "2026-11-19T00:55:19Z", "event": "external_copy", "exit": 0, "detail": "Copied and verified"},
        {"at": "2026-11-19T01:16:26Z", "event": "mirror", "exit": 0, "detail": "copied"},
        {"at": "2026-11-19T01:22:27Z", "event": "external_drill", "exit": None, "state": "waiting",
         "detail": "not started: 113 min left before the market-hours hold and it needs about 180 min"}])
    now = datetime(2026, 11, 19, 6, 10, tzinfo=timezone.utc)
    rows = ss.backups(copies, nightly, now=now)
    assert rows["safety"]["state"] == "waiting" and rows["safety"]["last_ok_at"] == "2026-11-19T04:30:02Z"
    assert "was in use by a service" in rows["safety"]["detail"]
    assert rows["external"]["state"] == "waiting", rows["external"]          # old code: "failed ... has not succeeded"
    # ten days after its first try it is a failure to act on, and it says since when
    late = ss.backups(copies, nightly, now=datetime(2026, 11, 25, 6, 10, tzinfo=timezone.utc))["external"]
    assert late["state"] == "failed" and "no good result recorded since its first try on 14 Nov" in late["detail"]
