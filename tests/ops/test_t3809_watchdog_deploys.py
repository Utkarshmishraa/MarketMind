"""T-3809 (System page 17 Nov 2026: "app restarts 9, service restarts 25" for 16 Nov, all of them deploys, yet the page
could not say so: the deploy record is written on the host and no service can read it). The host watchdog copies the
record's newest rows into its folder (deploys.json, read-only in the decisions service); no paths, rewritten only when
the record changed. Fails on the old code: no deploys_step, no file."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wd = _load("t3809_watchdog", ROOT / "deploy" / "docker" / "watchdog.py")

LOG = "\n".join([
    "2026-11-16T01:12:06.0161174+05:30\tc5e600161\tall\tDEPLOYED, smoke passed (Run-Docker exit 0)\tD:\\MarketMind\\local-data\\deploy-smoke\\x\tdeploy/gate\tD:\\gate.log",
    "2026-11-16T09:16:51.6008088+05:30\tcd89f0672\tweb\tDEPLOYED, smoke passed (Run-Docker exit 0)\td:/x\thotfix\td:/y",
    "2026-11-17T05:25:54.8306530+05:30\t7687faaf473b6288b6b188e555f582eb18a2b886\tjobs\tNOT DEPLOYED (Run-Docker exit 1): image missing\t\tdeploy/gate",
    "2026-11-17T06:45:08.0740639+05:30\td1f2acbf\tall\tROLLBACK after 2bb37494 (smoke exit 0, Run-Docker exit 0)\tD:\\x\tauto-rollback",
    "not a row",
])


def test_deploys_step_copies_the_record_without_paths_and_only_when_changed(tmp_path):
    log = tmp_path / "deploy-log.tsv"
    log.write_text(LOG, encoding="utf-8")
    state = tmp_path / "watchdog"
    assert wd.deploys_step(state, log=log) == {"written": True, "rows": 4}
    body = json.loads((state / wd.DEPLOYS_FILE).read_text(encoding="utf-8"))
    assert [(r["target"], r["lane"], r["reached"], r["rollback"]) for r in body["rows"]] == [
        ("all", "deploy/gate", True, False), ("web", "hotfix", True, False), ("jobs", "deploy/gate", False, False),
        ("all", "auto-rollback", True, True)]
    assert body["rows"][2]["sha"] == "7687faaf4" and "MarketMind" not in json.dumps(body)
    assert wd.deploys_step(state, log=log) == {"written": False, "why": "unchanged"}
    assert wd.deploys_step(state, log=tmp_path / "absent.tsv")["written"] is False
    assert wd.deploys_step(tmp_path / "dry", log=log, dry_run=True) == {"written": False, "rows": 4}
    assert not (tmp_path / "dry").exists()


def test_the_decisions_service_reads_the_file_the_watchdog_writes():
    text = (ROOT / "core" / "ideas" / "reliability_day.py").read_text(encoding="utf-8")
    assert f'DEPLOYS_FILE = "{wd.DEPLOYS_FILE}"' in text
