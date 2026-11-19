"""T-1830 prep: while MIA_KITE_GATEWAY_READS is off, the Server samples the gateway account reads beside its direct
reads and records equal / different counts with field NAMES only. Old behaviour: no comparison existed, so the switch
could never be proven. SIMULATED account data only; nothing reaches Kite."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from shared.contracts import gateway_reads
from src.services import broker_positions as bp
from src.services import gateway_shadow as gs
from src.services import market_state_service as mss

IST = ZoneInfo("Asia/Kolkata")
HOLD = [{"exchange": "NSE", "tradingsymbol": "SIMA", "quantity": 10, "average_price": 101.5, "last_price": 110.0},
        {"exchange": "NSE", "tradingsymbol": "SIMB", "quantity": 5, "average_price": 55.0, "last_price": 60.0}]
MARGINS = {"available": {"cash": 777123.45, "live_balance": 700000.0}, "net": 650000.0}
SECRET_VALUES = ("SIMA", "SIMB", "777123.45", "101.5", "650000")


def _reads(overrides=None):
    data = {"holdings": HOLD, "trades": [{"trade_id": "T1", "quantity": 1}], "orders": [{"order_id": "O1", "status": "COMPLETE"}],
            "margins": MARGINS}
    data.update(overrides or {})
    return lambda name: data[name]


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv(gateway_reads.SWITCH, raising=False)
    monkeypatch.delenv(gs.SHADOW_SWITCH, raising=False)
    monkeypatch.setattr(mss, "kite_credentials_available", lambda: True)


def test_switch_rules():
    assert gs.shadow_on({}) is True                                   # default on while the gateway switch is off
    assert gs.shadow_on({gs.SHADOW_SWITCH: "0"}) is False
    assert gs.shadow_on({gateway_reads.SWITCH: "1"}) is False         # nothing to compare once switched
    assert gs.SAMPLE_SECONDS == 900


def test_equal_reads_and_price_moves_are_not_differences():
    moved = [dict(HOLD[0], last_price=111.0), HOLD[1]]
    got = gs.compare("holdings", HOLD, moved)
    assert got["result"] == "EQUAL" and got["price_moving_fields"] == ["last_price"] and got["direct_count"] == 2


def test_field_and_row_differences_are_named_without_values(tmp_path):
    gateway = _reads({"holdings": [dict(HOLD[0], quantity=9)], "margins": {"available": {"cash": 1.0, "live_balance": 7.0}}})
    row = gs.sample(_reads(), gateway, datetime(2026, 10, 26, 10, 0, tzinfo=IST))
    h, m = row["reads"]["holdings"], row["reads"]["margins"]
    assert h["result"] == "DIFFERENT" and h["fields_differing"] == ["quantity"] and h["unpaired_rows"] == 1
    assert m["fields_differing"] == ["available.cash", "net" + gs.MISSING]
    assert m["price_moving_fields"] == ["available.live_balance"]
    assert row["reads"]["trades"]["result"] == "EQUAL"
    report = gs.record(tmp_path, "2026-10-26", row)
    text = (tmp_path / "2026-10-26.json").read_text()
    assert report["verdict"] == "DIFFERENT" and report["totals"]["holdings"]["fields_differing"] == {"quantity": 1}
    assert not any(v in text for v in SECRET_VALUES)                  # counts and field names only


def test_logged_out_is_skipped_and_gateway_errors_are_counted(tmp_path):
    def logged_out(name):
        raise bp.KiteSessionInvalid()
    assert gs.sample(logged_out, _reads(), datetime(2026, 10, 26, 10, 0, tzinfo=IST))["status"] == "SKIPPED_LOGGED_OUT"

    class Down(Exception):
        status = "DISCONNECTED"

    def gateway_down(name):
        raise Down()
    row = gs.sample(_reads(), gateway_down, datetime(2026, 10, 26, 10, 0, tzinfo=IST))
    assert row["reads"]["orders"] == {"result": "GATEWAY_ERROR", "error_class": "Down", "status": "DISCONNECTED"}
    assert gs.record(tmp_path, "2026-10-26", row)["verdict"] == "DIFFERENT"


def test_a_mismatch_is_read_again_and_only_a_lasting_one_is_different(tmp_path):
    """Old behaviour: one pair per read, so a fill landing between the direct and the gateway read made the whole
    session DIFFERENT. Now a DIFFERENT read is re-read once; both compares are kept."""
    calls = {"trades": 0, "orders": 0}
    lasting = [{"order_id": "O1", "status": "OPEN"}]

    def gateway(name):
        if name in calls:
            calls[name] += 1
            if name == "trades" and calls[name] == 1:       # the race: one more fill seen by the first gateway read
                return [{"trade_id": "T1", "quantity": 1}, {"trade_id": "T2", "quantity": 1}]
            if name == "orders":
                return lasting                               # a real difference: still there on the re-read
        return _reads()(name)
    row = gs.sample(_reads(), gateway, datetime(2026, 10, 26, 9, 15, 20, tzinfo=IST))
    trades, orders = row["reads"]["trades"], row["reads"]["orders"]
    assert calls == {"trades": 2, "orders": 2}
    assert trades["result"] == "EQUAL" and trades["settled_on_reread"] is True
    assert trades["first_read"]["result"] == "DIFFERENT" and trades["first_read"]["unpaired_rows"] == 1
    assert trades["reread"]["result"] == "EQUAL"
    assert orders["result"] == "DIFFERENT" and orders["settled_on_reread"] is False
    assert orders["first_read"]["fields_differing"] == orders["reread"]["fields_differing"] == ["status"]
    assert row["reads"]["holdings"]["result"] == "EQUAL" and "reread" not in row["reads"]["holdings"]
    report = gs.record(tmp_path, "2026-10-26", row)
    assert report["totals"]["trades"] == {"equal": 1, "different": 0, "errors": 0, "settled_on_reread": 1,
                                          "fields_differing": {}}
    assert report["totals"]["orders"]["different"] == 1 and report["verdict"] == "DIFFERENT"


def test_a_failed_reread_keeps_the_first_difference():
    def gateway(name):
        if name == "margins" and gateway.n:
            raise TimeoutError()
        gateway.n += name == "margins"
        return {"available": {"cash": 1.0}} if name == "margins" else _reads()(name)
    gateway.n = 0
    got = gs.sample(_reads(), gateway, datetime(2026, 10, 26, 10, 0, tzinfo=IST))["reads"]["margins"]
    assert got["result"] == "DIFFERENT" and got["reread"] == {"result": "REREAD_ERROR", "error_class": "TimeoutError"}


def test_cadence_every_15_minutes_in_session_once_after_close_nothing_off_market(tmp_path, monkeypatch):
    phase = {"v": "session"}
    monkeypatch.setattr(mss, "scan_phase", lambda now=None: phase["v"])
    calls = []

    def direct(name):
        calls.append(name)
        return _reads()(name)
    state: dict = {}
    at = datetime(2026, 10, 26, 10, 0, tzinfo=IST)
    kw = {"direct_read": direct, "gateway_read": _reads(), "out": tmp_path}
    assert gs.run_once(state, at, 0.0, **kw) is not None
    assert gs.run_once(state, at, 899.0, **kw) is None                # inside 15 min: no second Kite read
    assert gs.run_once(state, at, 900.0, **kw) is not None
    phase["v"] = "post_close"
    assert gs.run_once(state, at, 960.0, **kw)["samples"][-1]["after_close"] is True
    assert gs.run_once(state, at, 2000.0, **kw) is None               # once after the close
    phase["v"] = "idle"
    assert gs.run_once({}, at, 0.0, **kw) is None
    assert len(calls) == 3 * len(gs.NAMES)
    report = json.loads((tmp_path / "2026-10-26.json").read_text())
    assert report["verdict"] == "EQUAL" and report["totals"]["margins"]["equal"] == 3


def test_t2057_an_empty_kite_list_stays_a_list_on_the_direct_read(monkeypatch):
    """Live 26 Oct 09:15:20 IST, before the first fill: Kite answered data [] for trades and orders; the direct read
    turned it into {} (``data or {}``), the gateway kept [], and the shadow recorded '(value)' DIFFERENT. Old code: {}."""
    import httpx
    bodies = {"/trades": {"status": "success", "data": []}, "/user/profile": {"status": "success"}}
    monkeypatch.setattr(bp, "_get", lambda client, path, headers, account=None: httpx.Response(200, json=bodies[path]))
    assert bp._get_json(None, "/trades", {}) == []
    assert bp._get_json(None, "/user/profile", {}) == {}                # a missing data is still {}
    direct = lambda name: bp._get_json(None, "/trades", {})              # noqa: E731
    got = gs.compare("trades", direct("trades"), [])
    assert got["result"] == "EQUAL" and got["direct_count"] == 0 and got["gateway_count"] == 0


def test_t3870_a_failed_sample_says_what_and_where_in_the_debug_detail():
    """17 Nov 2026 08:02: 'Kite gateway shadow failed (error class AttributeError)' and nothing to find it by."""
    try:
        {}.nothing_here   # noqa: B018
    except AttributeError as exc:
        text = gs.failure_detail(exc)
    assert text.startswith("AttributeError: 'dict' object has no attribute 'nothing_here' at test_t1830_gateway_shadow.py:")


def test_t3870_a_start_up_state_samples_without_an_attribute_error(tmp_path, monkeypatch):
    """The loop's first run_once has only its lock in the state; nothing in a sample may need anything else."""
    monkeypatch.setattr(mss, "scan_phase", lambda now=None: "session")
    state = {"lock": object()}
    out = gs.run_once(state, datetime(2026, 11, 17, 8, 2, tzinfo=IST), 1000.0, direct_read=_reads(), gateway_read=_reads(),
                      out=tmp_path)
    assert out["verdict"] == "EQUAL" and state["last"] == 1000.0


def test_never_samples_while_the_gateway_switch_is_on(tmp_path, monkeypatch):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    monkeypatch.setattr(mss, "scan_phase", lambda now=None: "session")
    assert gs.run_once({}, datetime(2026, 10, 26, 10, 0, tzinfo=IST), 0.0, direct_read=_reads(),
                       gateway_read=_reads(), out=tmp_path) is None
    assert not list(tmp_path.iterdir())
