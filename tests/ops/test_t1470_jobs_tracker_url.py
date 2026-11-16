"""T-1470: the jobs container reaches the Trade Tracker over the backend network.

Without TRADE_TRACKER_URL the nightly alert_review fell back to http://127.0.0.1:8002, which inside the jobs container
is the container itself, so it read no trades. The guard is generic: any batch module that reads TRADE_TRACKER_URL
needs the jobs service to set it to the Tracker's internal URL, the same one the other services use.
"""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
BATCHES = ROOT / "core" / "config" / "batches.yaml"
TRACKER_INTERNAL_URL = "http://trades:8002"


def _services():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def _batch_modules_reading_tracker_url():
    batches = yaml.safe_load(BATCHES.read_text(encoding="utf-8"))
    entries = batches["jobs"]
    found = []
    for entry in entries or []:
        module = entry.get("module") if isinstance(entry, dict) else None
        if not module:
            continue
        source = ROOT / "core" / Path(*module.split("."))
        source = source.with_suffix(".py") if source.with_suffix(".py").is_file() else source / "__main__.py"
        # T-2838: the URL is read through the one rule (shared.contracts.trades_client, URL_ENV = TRADE_TRACKER_URL)
        text = source.read_text(encoding="utf-8") if source.is_file() else ""
        if "TRADE_TRACKER_URL" in text or "trades_client" in text:
            found.append(module)
    return found


def test_alert_review_is_a_batch_that_reads_the_tracker_url():
    # keeps the generic guard below honest: if the scan finds nothing, it guards nothing
    assert "ideas.alert_review" in _batch_modules_reading_tracker_url()


def test_jobs_service_sets_the_internal_tracker_url():
    jobs = _services()["jobs"]
    assert jobs["environment"].get("TRADE_TRACKER_URL") == TRACKER_INTERNAL_URL, _batch_modules_reading_tracker_url()
    assert "backend" in jobs["networks"]


def test_every_service_that_sets_the_tracker_url_uses_the_same_internal_address():
    services = _services()
    urls = {name: svc.get("environment", {}).get("TRADE_TRACKER_URL") for name, svc in services.items()}
    assert {name: url for name, url in urls.items() if url and url != TRACKER_INTERNAL_URL} == {}
    assert "127.0.0.1" not in str(services["jobs"]["environment"].get("TRADE_TRACKER_URL"))
