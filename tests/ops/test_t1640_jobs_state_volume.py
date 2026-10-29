"""T-1640 (from T-1567, each service writes only its own store): the jobs-owned volume jobs-state.

The jobs batches wrote into the decisions volume (paper-ledger side file, batch scheduler state, market events, budget
reports) and the market-data volume (the nightly archive). Now jobs is the only read-write user of jobs-state; decisions
and market-data mount it read-only and find each file by the same variable as the writer (one compose anchor per
path); jobs mounts the decisions store read-only. The one-time copy of the old files is batch_scheduler/store_move.py
(its tests: mia/batch_scheduler/tests/test_t1640_store_move.py)."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_TEXT = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load(COMPOSE_TEXT)
SERVICES = COMPOSE["services"]
TARGET = "/var/lib/mia/jobs"


def _mounts(service: str) -> dict:
    return {m["target"]: m for m in SERVICES[service].get("volumes") or []}


def test_jobs_is_the_only_read_write_user_of_its_volume():
    users = {name: m for name in SERVICES for m in SERVICES[name].get("volumes") or [] if m.get("source") == "jobs-state"}
    assert set(users) == {"jobs", "decisions", "market-data"}
    for name, mount in users.items():
        assert mount["target"] == TARGET and mount["volume"] == {"nocopy": True}, name
        assert bool(mount.get("read_only")) is (name != "jobs"), name
    owners = yaml.safe_load((ROOT / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))["store_mounts"]
    assert owners["owners"]["jobs-state"] == "jobs"
    volumes = {v["key"]: v for v in json.loads((ROOT / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]}
    assert volumes["jobs-state"]["owner"] == "10001:10001" and volumes["jobs-state"].get("copy", True)   # backed up


def test_jobs_only_reads_the_decisions_store():
    jobs = _mounts("jobs")
    for target in ("/var/lib/mia/orchestrator", "/opt/mia/orchestrator/data"):
        assert jobs[target]["source"] == "orchestrator-state" and jobs[target]["read_only"] is True, target
    owners = yaml.safe_load((ROOT / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))["store_mounts"]
    assert not [e for e in owners["exceptions"] if e["service"] == "jobs" and e["store"] == "orchestrator-state"]


def test_every_moved_file_has_one_place_shared_by_its_writer_and_readers():
    env = {name: SERVICES[name]["environment"] for name in ("jobs", "decisions", "market-data")}
    readers = {"MIA_PAPER_LEDGER_DB": "decisions", "BATCH_SCHEDULER_STATE": "decisions", "MARKET_EVENTS_DIR": "decisions",
               "MIA_ARCHIVE_DIR": "market-data"}
    for variable, reader in readers.items():
        value = env["jobs"][variable]
        assert value.startswith(TARGET + "/"), variable
        assert env[reader][variable] == value, (variable, reader)
        assert COMPOSE_TEXT.count(value) == 1, variable   # written once: the anchor both services use
    assert env["jobs"]["MIA_JOBS_STATE_DIR"] == TARGET
    assert env["jobs"]["MIA_BUDGET_REPORT_DIR"].startswith(TARGET + "/")
    for service in ("decisions", "market-data"):   # nothing a reader writes points into the read-only volume
        assert "MIA_JOBS_STATE_DIR" not in env[service] and "MIA_BUDGET_REPORT_DIR" not in env[service], service


def test_the_storage_page_finds_the_moved_stores_in_the_jobs_volume():
    stores = {s["id"]: s for s in json.loads((ROOT / "mia" / "config" / "storage_stores.json").read_text(encoding="utf-8"))["stores"]}
    for store in ("paper-ledger", "job-history", "market-events", "market-data-archive"):
        assert stores[store]["volume"] == "jobs-state", store
    assert "archive/**" not in stores["instruments"]["paths"]
