"""T-483 (D-004): every event calendar entry names an https primary source; the loader reads them all."""
from pathlib import Path

import yaml

from market_contracts.option_facts import load_events

PATH = Path(__file__).resolve().parents[2] / "config" / "event_calendar.yaml"


def test_every_entry_has_an_https_source_and_loads():
    raw = yaml.safe_load(PATH.read_text(encoding="utf-8"))["events"]
    assert raw, "the calendar holds the RBI MPC decision days"
    assert all(str(e["source"]).startswith("https://") for e in raw)
    loaded = load_events(PATH)
    assert len(loaded) == len(raw) and all(e["kind"] in {"RBI_POLICY", "BUDGET", "RESULTS", "OTHER"} for e in loaded)
