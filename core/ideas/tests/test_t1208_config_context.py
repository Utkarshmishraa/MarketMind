"""T-1208: the web's one config/context read. Values come from the services' own readers (shared.session for the
schedule and anchors, config_cache YAML, the market-context card's reader); a missing file is null + a named problem;
the endpoint is a read-only GET; the client test fixture is this payload, regenerated, never hand-edited."""
from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session as ms
from ideas import config_context as cc

CONFIG = Path(cc.__file__).resolve().parents[1] / "config"
DAY = date(2026, 10, 23)


def _cfg(name: str) -> dict:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


def test_payload_carries_the_config_files_values():
    body = cc.build_context(today=DAY, loaded_at="t")
    risk, early, broker, ideas = _cfg("risk.yaml"), _cfg("early_exit.yaml"), _cfg("broker_rules.yaml"), _cfg("ideas.yaml")
    sched = ms.load(CONFIG / "session_schedule.yaml", CONFIG / "market_calendar.json")
    assert body["schema"] == "mm.config_context.v1" and body["problems"] == []
    assert body["schedule"]["eras"] == ms.parse_yaml_subset((CONFIG / "session_schedule.yaml").read_text(encoding="utf-8"))["eras"]
    assert body["schedule"]["session_days"]["days"] == sched.session_days()["days"]
    assert body["calendar"] == json.loads((CONFIG / "market_calendar.json").read_text(encoding="utf-8"))
    assert body["rules"] == {"lastEntry": risk["entry"]["last_new_entry_time_ist"]}   # T-2122: no openingMinutes
    assert body["staleSeconds"] == ideas["monitoring"]["quote_stale_seconds"]
    facts = body["facts"]
    # anchors are resolved in the day's era by the schedule's own resolver
    assert facts["planExit"] == ms.resolve_time(early["time_stop"]["last_exit_ist"], DAY, sched).strftime("%H:%M")
    assert facts["lastEntry"] == ms.resolve_time(risk["entry"]["last_new_entry_time_ist"], DAY, sched).strftime("%H:%M")
    assert facts["marketOpen"] == ms.resolve_time(risk["idea_gate"]["market_open_ist"], DAY, sched).strftime("%H:%M")
    assert facts["misFo"] == broker["zerodha"]["mis_square_off_ist"]["fo"]
    assert facts["squareOffCharge"] == broker["zerodha"]["auto_square_off_charge"]["rupees_per_order"]
    assert facts["banExempt"] == [str(s) for s in risk["idea_gate"]["ban_exempt_underlyings"]]
    assert facts["minDaysToExpiry"] == risk["option_quality"]["min_days_to_expiry"]
    assert facts["banSlots"] == sorted(_cfg("batches.yaml")["loop"]["ban_list_slots_ist"])
    assert facts["banEveningCutoff"] == _cfg("market_events.yaml")["sources"]["nse_fo_ban"]["evening_cutoff_ist"]
    insight = body["insight"]
    assert insight["stale_after_seconds"] == _cfg("market_context.yaml")["stale_after_seconds"]
    assert insight["option_quality"]["min_option_oi"] == risk["option_quality"]["min_option_oi"]
    era = sched.era_for(DAY)
    assert insight["schedule"]["era"] == era.id
    assert insight["schedule"]["index_frozen"] == ms.era_json(era)["segments"]["INDEX"]["frozen"]
    # T-1652: the Insight counts sessions from the reader's day answers (Muhurat Sun 8 Nov is a session, 20 Oct a holiday)
    assert insight["session_days"] == sched.session_days()["days"]
    assert insight["session_days"]["2026-11-08"] == "OPEN" and insight["session_days"]["2026-10-20"] == "HOLIDAY"
    assert insight["problems"] == []


def test_a_missing_file_is_null_and_named(tmp_path: Path):
    folder = tmp_path / "config"
    shutil.copytree(CONFIG, folder)
    (folder / "risk.yaml").unlink()
    (folder / "early_exit.yaml").write_text("time_stop: [unclosed\n", encoding="utf-8")
    body = cc.build_context(folder, today=DAY, loaded_at="t")
    assert "risk.yaml not found" in body["problems"]
    assert any(p.startswith("early_exit.yaml unreadable") for p in body["problems"])
    assert body["facts"]["banExempt"] is None and body["facts"]["planExit"] is None and body["rules"]["lastEntry"] is None
    assert body["insight"]["option_quality"]["max_bid_ask_spread_percent"] is None
    assert "risk.yaml not found" in body["insight"]["problems"]
    assert "option_quality not readable in risk.yaml" in body["insight"]["problems"]
    assert body["facts"]["misFo"] is not None   # the other files still answer


def test_indices_are_the_instruments_index_rows_with_their_recorded_state():
    """Owner 16 Nov 2026: the Option chain page offers every index the app follows (instruments.yaml segment INDEX rows,
    in file order); ``recorded`` is the chain builder's rule (kite_names.chain_root, T-3662: every index row naming an F&O
    root, so SENSEX on BFO too). Fails on the old payload: no indices."""
    body = cc.build_context(today=DAY, loaded_at="t")
    rows = [r for r in _cfg("instruments.yaml")["instruments"] if str(r.get("segment")).upper() == "INDEX"]
    assert [i["symbol"] for i in body["indices"]] == [r["instrument_id"] for r in rows]
    assert {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"} <= {i["symbol"] for i in body["indices"]}
    by = {i["symbol"]: i for i in body["indices"]}
    assert all(by[r["instrument_id"]]["recorded"] is True for r in rows)
    assert by["SENSEX"] == {"symbol": "SENSEX", "label": "BSE SENSEX", "exchange": "BSE", "recorded": True}


def test_indices_unreadable_is_null():
    assert cc._indices(None) is None and cc._indices({"instruments": "x"}) is None
    rows = [{"instrument_id": "X", "segment": "EQUITY"}, {"instrument_id": "y", "segment": "INDEX"}]
    assert cc._indices({"instruments": rows}) == [{"symbol": "Y", "label": "Y", "exchange": None, "recorded": False}]


def test_endpoint_is_a_read_only_get():
    app = FastAPI()
    app.include_router(cc.router())
    client = TestClient(app)
    res = client.get(cc.PATH)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert res.json()["schema"] == cc.SCHEMA and res.json()["day"]
    assert client.post(cc.PATH).status_code == 405


def test_client_fixture_is_this_payload():
    """core/web/tests/fixtures/config-context.json feeds the client unit tests and the e2e mocks; after a config edit run
    `python -m ideas.config_context write` (from core/)."""
    assert cc.FIXTURE.read_text(encoding="utf-8") == cc.fixture_text(), "fixture stale: python -m ideas.config_context write"


@pytest.mark.parametrize("anchor,expected", [("INDEX.close", "15:15"), ("09:20", "09:20"), ("nonsense", None), (None, None)])
def test_clock(anchor, expected):
    sched = ms.load(CONFIG / "session_schedule.yaml", CONFIG / "market_calendar.json")
    assert cc._clock(anchor, DAY, sched) == expected
