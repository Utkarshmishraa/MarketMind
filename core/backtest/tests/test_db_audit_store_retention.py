"""DB audit 17 Nov 2026: retention RULES for the old gate-store config versions and the migration backups, behind a
verified external-drive copy (owner rule 6 Nov 2026), run by the after-close job run_retention.

Fails on the old code: there is no rule (backtest.sandbox.store_retention does not exist), so the 50 gate versions and
every migration copy stay for good. SIMULATED rows and files, a fixed clock, no Kite, no network."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

from backtest.core.gate_store import GateStore
from backtest.sandbox import run_retention as rr
from backtest.sandbox import store_retention as sr
from backtest.tests.test_t3112_run_retention import mirror

NOW = datetime(2026, 11, 17, 18, 0, tzinfo=timezone.utc)
ON = {"gate_versions": {"enabled": True, "keep_newest": 2},
      "migration_backups": {"enabled": True, "keep_newest": 2, "keep_days": 14},
      "one_off_folders": {"enabled": False, "folders": []},
      "compaction": {"min_free_mb": 200, "min_free_ratio": 0.2}}


def _gate(tmp_path):
    store = GateStore(tmp_path / "backtest" / "gate.sqlite3")
    store.initialize()
    with store.connect() as conn:
        for i in range(1, 7):   # v1 oldest .. v6 newest
            version = f"v{i}"
            conn.execute("INSERT INTO runs (run_id, started_at, finished_at, config_version, status) VALUES (?,?,?,?,?)",
                         (f"r{i}", f"2026-11-0{i}T10:00:00", f"2026-11-0{i}T11:00:00", version, "COMPLETE"))
            for sym in ("AAA", "BBB"):
                conn.execute("INSERT INTO cells (scope, symbol, family, side, regime_key, layer, config_version, n, "
                             "run_id, generated_at) VALUES ('SYMBOL',?,'FAM','LONG','ALL','MODELLED',?,10,?,?)",
                             (sym, version, f"r{i}", "2026-11-01"))
            conn.execute("INSERT INTO sample_trades VALUES (?, 'FAM', 'LONG', 'best', 1, '{}', ?)", (version, f"r{i}"))
        conn.execute("INSERT INTO certifications (family, side, market_regime, layer, config_version, evaluated_at) "
                     "VALUES ('FAM','LONG','ALL','MODELLED','v2','2026-11-02')")      # a certified result names v2
    return store


def _versions(store):
    with store.connect() as conn:
        return sorted(r[0] for r in conn.execute("SELECT DISTINCT config_version FROM cells"))


def test_the_gate_rule_keeps_the_newest_the_current_and_every_named_version(tmp_path):
    store = _gate(tmp_path)
    with store.connect() as conn:
        order, keep = sr.gate_plan(conn, 2, current="v3")
    assert order == ["v6", "v5", "v4", "v3", "v2", "v1"]
    assert keep == {"v6", "v5", "v3", "v2"}                  # newest 2, the current one, the certified one


def test_old_versions_leave_only_behind_a_verified_external_copy(tmp_path):
    store = _gate(tmp_path)
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    first = sr.night(NOW, outbox=outbox, settings=ON, store_path=store.path, current="v6", roots=[])
    assert {r["version"]: r["action"] for r in first["gate_versions"]} == {"v4": "packed", "v3": "packed", "v1": "packed"}
    assert _versions(store) == ["v1", "v2", "v3", "v4", "v5", "v6"]          # nothing removed without the copy
    again = sr.night(NOW, outbox=outbox, settings=ON, store_path=store.path, current="v6", roots=[])
    assert {r["action"] for r in again["gate_versions"]} == {"waiting"}
    mirror(outbox / "gate-versions=v4")
    mirror(outbox / "gate-versions=v1")
    with store.connect() as conn:                                            # v1 changed after it was copied
        conn.execute("UPDATE cells SET n = 11 WHERE config_version = 'v1' AND symbol = 'AAA'")
    third = sr.night(NOW, outbox=outbox, settings=ON, store_path=store.path, current="v6", roots=[])
    rows = {r["version"]: r for r in third["gate_versions"]}
    assert rows["v4"]["action"] == "removed" and rows["v4"]["rows"] == 3 and not (outbox / "gate-versions=v4").exists()
    assert rows["v1"]["action"] == "kept" and rows["v3"]["action"] == "waiting"
    assert _versions(store) == ["v1", "v2", "v3", "v5", "v6"]
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM sample_trades WHERE config_version='v4'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 6             # every run row stays
    assert third["compaction"]["ok"] is True                                 # the compaction step ran after the removal


def _copy(folder, name, days_old):
    path = folder / name
    path.write_bytes(name.encode() * 50)
    stamp = (NOW - timedelta(days=days_old)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_migration_copies_keep_the_newest_and_the_young_and_leave_behind_the_copy(tmp_path):
    root = tmp_path / "jobs-state"
    folder = root / "backups"
    folder.mkdir(parents=True)
    copies = [_copy(folder, f"paper.sqlite3.v{v}.2026{v:02d}.bak", d) for v, d in ((1, 60), (2, 40), (3, 30), (4, 20))]
    young = [_copy(folder, f"jobs.sqlite3.v{v}.2026{v:02d}.bak", d) for v, d in ((1, 10), (2, 5), (3, 1))]
    assert sr.backup_candidates(copies, 2, 14, NOW) == [copies[1], copies[0]]           # never the newest two
    assert sr.backup_candidates(young, 2, 14, NOW) == []                                # younger than 14 days
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    first = sr.night(NOW, outbox=outbox, settings={**ON, "gate_versions": {"enabled": False, "keep_newest": 2}},
                     roots=[root])
    assert [r["action"] for r in first["migration_backups"]] == ["packed", "packed"]
    assert all(p.exists() for p in copies)
    for pkg in outbox.glob("migration-backup=*"):
        mirror(pkg)
    second = sr.night(NOW, outbox=outbox, settings={**ON, "gate_versions": {"enabled": False, "keep_newest": 2}},
                      roots=[root])
    assert [r["action"] for r in second["migration_backups"]] == ["removed", "removed"]
    assert [p.exists() for p in copies] == [False, False, True, True] and all(p.exists() for p in young)


def test_the_committed_rules_gate_versions_wait_for_the_owner_the_unused_copies_and_folders_are_on(tmp_path):
    """Owner order 9 Dec 2026 ("clean up and remove what is not used or required"): the upgrade copies and the unread
    replay-check folder are removed by the committed settings; the gate versions stay off until the owner says yes.
    Old: migration_backups was off and replay-check had no rule at all."""
    settings = sr.load_settings()
    assert settings["gate_versions"]["enabled"] is False
    assert settings["migration_backups"]["enabled"] is True
    assert settings["one_off_folders"] == {"enabled": True, "folders": ["replay-check"]}
    store = _gate(tmp_path)
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    out = sr.night(NOW, outbox=outbox, store_path=store.path, current="v6", roots=[tmp_path])
    assert out["gate_versions"] == [] and out["migration_backups"] == [] and len(out["notes"]) == 1
    assert list(outbox.iterdir()) == [] and _versions(store) == ["v1", "v2", "v3", "v4", "v5", "v6"]


def test_an_unread_one_off_folder_is_packed_whole_and_removed_only_behind_the_external_copy(tmp_path):
    root = tmp_path / "jobs-state"
    folder = root / "replay-check"
    (folder / "2026-11-05").mkdir(parents=True)
    (folder / "2026-11-05" / "events.jsonl").write_bytes(b"e" * 200)
    (folder / "report.json").write_bytes(b"r" * 100)
    (root / "orchestrator-paper-ledger.sqlite3").write_bytes(b"ledger")             # a neighbour is never touched
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    settings = {**ON, "gate_versions": {"enabled": False, "keep_newest": 2}, "one_off_folders": {"enabled": True, "folders": ["replay-check"]}}
    first = sr.night(NOW, outbox=outbox, settings=settings, roots=[root])
    assert [r["action"] for r in first["one_off_folders"]] == ["packed"] and folder.is_dir()
    assert sorted(p.name for p in (outbox / "one-off=replay-check" / "files").iterdir()) == ["2026-11-05", "report.json.gz"]
    assert [r["action"] for r in sr.night(NOW, outbox=outbox, settings=settings, roots=[root])["one_off_folders"]] == ["waiting"]
    mirror(outbox / "one-off=replay-check")
    third = sr.night(NOW, outbox=outbox, settings=settings, roots=[root])
    assert [(r["action"], r["files"]) for r in third["one_off_folders"]] == [("removed", 2)]
    assert not folder.exists() and (root / "orchestrator-paper-ledger.sqlite3").is_file()


@pytest.mark.parametrize("bad", [{"enabled": "yes"}, {"folders": ["../jobs-state"]}, {"folders": ["a/b"]}])
def test_a_bad_one_off_setting_stops_the_rule(tmp_path, bad):
    import yaml
    data = sr.load_settings()
    data["one_off_folders"] = {**data["one_off_folders"], **bad}
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError):
        sr.load_settings(path)


def test_run_retention_runs_the_store_rules_in_the_same_night(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(sr, "night", lambda now, outbox: seen.append(outbox) or {"notes": ["off"]})
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    result = rr.night(NOW, runs=tmp_path / "none", requests=tmp_path / "none", setup_runs_dir=tmp_path / "none",
                      outbox=outbox, days=[])
    assert seen == [outbox] and result["stores"] == {"notes": ["off"]}


@pytest.mark.parametrize("bad", [{"keep_newest": 0}, {"enabled": "yes"}])
def test_a_bad_setting_stops_the_rule(tmp_path, bad):
    import yaml
    data = sr.load_settings()
    data["gate_versions"] = {**data["gate_versions"], **bad}
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError):
        sr.load_settings(path)
