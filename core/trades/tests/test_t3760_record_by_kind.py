"""T-3760: your record per kind of trade, ONE shared read (core/trades/record_by_kind.py, GET
/api/trades/personal/record). Fixed fake closed legs (two accounts), a fixed clock and a fixed session open; no Kite, no
network. Old code: there was no record per kind at all (the module, the route and record_for did not exist).

Checked: each leg's six facts (index or stock, call / put / future / shares, bought or sold, entry band from the day's
open, days to expiry, hold length incl. overnight); the figures are the Tracker's nets after charges (the settlement
charge too); a kind under the reporting minimum never carries a win rate or an interval and says so; from the minimum
the rate carries its interval; record_for falls back to the nearest wider kind, named as wider; each account is its own
record, named; the read is rebuilt only when the closed trades change; the route answers 422 for an unknown kind."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session
from shared.session import IST
from trades import record_by_kind as rk

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)
SETTINGS = {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 200, "bootstrap_seed": 293}
TWO = (kite_session.KiteAccount("primary", "Account A", "tracked"),
       kite_session.KiteAccount("second", "Account B (main)", "book"))


def open_at(day: date) -> datetime | None:
    """A fixed 09:15 IST open on every weekday; no session at the weekend (the band is then unknown)."""
    return None if day.weekday() >= 5 else datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)


def leg(i: int, *, net: float | None = 100.0, day: str = "2026-11-10", at: str = "13:30", hold: float = 20.0,
        kind: str = "OPTION", option: str | None = "CE", underlying: str = "NIFTY", side: str = "BUY",
        expiry: str | None = "2026-11-11", account: str = "second", **extra) -> dict:
    entered = datetime.fromisoformat(f"{day}T{at}:00+05:30")
    exited = entered + timedelta(minutes=hold)
    symbol = f"{underlying}{i}"
    return {"id": f"L{i}", "tradingsymbol": symbol, "underlying": underlying, "kind": kind, "option_type": option,
            "side": side, "expiry": expiry, "entry_at": entered.isoformat(), "exit_at": exited.isoformat(),
            "hold_minutes": hold, "net_pnl": net, "net_since_entry": net,
            "position_key": f"{account}|NFO|{symbol}|NRML", **extra}


def test_each_leg_states_its_six_facts():
    call = rk.kind_of(leg(1), open_at)
    assert call == {"instrument": "index", "contract": "call", "direction": "bought", "entry": "late",
                    "expiry": "under_4", "hold": "under_30m"}
    put = rk.kind_of(leg(2, option="PE", underlying="RELIANCE", side="SELL", at="09:40", hold=45,
                         expiry="2026-11-20"), open_at)
    assert put == {"instrument": "stock", "contract": "put", "direction": "sold", "entry": "first_hour",
                   "expiry": "4_to_10", "hold": "30m_to_2h"}
    fut = rk.kind_of(leg(3, kind="FUTURE", option=None, underlying="BANKNIFTY", at="11:00", hold=200,
                         expiry="2026-11-25"), open_at)
    assert (fut["instrument"], fut["contract"], fut["entry"], fut["expiry"], fut["hold"]) == \
        ("index", "future", "midday", "over_10", "2h_plus")
    shares = rk.kind_of(leg(4, kind="EQUITY", option=None, underlying="", expiry=None, tradingsymbol="INFY"), open_at)
    assert (shares["instrument"], shares["contract"], shares["expiry"]) == ("stock", "shares", None)
    assert rk.kind_of(leg(5, carried=True), open_at)["hold"] == "overnight"
    assert rk.kind_of(leg(6, day="2026-11-14"), open_at)["entry"] is None   # no session that day: unknown, not guessed


def test_the_figures_are_the_trackers_nets_after_charges_and_a_small_kind_shows_no_rate():
    legs = [leg(1, net=500.0), leg(2, net=-300.0), leg(3, net=None),
            # a leg held into expiry: its settlement charge is off its net (net_after_settlement), never net_pnl
            leg(4, net=900.0, expiry_settlement={"state": "SETTLED", "charges": 40.0}, net_after_settlement=860.0)]
    record = rk.group_legs(legs, NOW, SETTINGS, open_at)
    everything = record["groups"][""]
    assert (everything["trades"], everything["n"], everything["unknown_net"]) == (4, 3, 1)
    assert (everything["wins"], everything["losses"], everything["net_total"]) == (2, 1, 1060.0)
    assert everything["avg_net"] == round(1060 / 3, 2) and everything["median_net"] == 500.0
    assert everything["worst_loss"] == -300.0 and everything["avg_hold_min"] == 20.0
    assert everything["as_of"] == NOW.isoformat() and everything["last_exit_at"]
    assert not everything["enough"]
    for key in ("win_rate", "win_rate_interval", "avg_net_interval"):
        assert key not in everything                       # under 30 trades: never a rate or an interval
    assert everything["note"] == "Not enough trades yet to read a rate (3 of 30 trades)."
    assert record["label"].startswith("Your own record") and "Not advice and not a prediction" in record["label"]


def test_from_the_minimum_the_rate_carries_its_interval():
    legs = [leg(i, net=200.0 if i % 3 else -100.0) for i in range(30)]
    record = rk.group_legs(legs, NOW, SETTINGS, open_at)
    assert "avg_net_interval" not in record["groups"][""]      # an interval is drawn only for a kind that is read
    group = rk.record_for(record, "instrument=index,contract=call")["record"]
    assert group["enough"] and group["n"] == 30 and group["wins"] == 20
    assert group["win_rate"] == round(20 / 30, 4)
    lo, hi = group["win_rate_interval"]
    assert lo < group["win_rate"] < hi
    lo, hi = group["avg_net_interval"]
    assert lo <= group["avg_net"] <= hi
    assert "note" not in group


def test_record_for_names_the_nearest_wider_kind_when_this_kind_is_small():
    legs = [leg(i, hold=20) for i in range(28)] + [leg(100 + i, hold=60) for i in range(4)]
    record = rk.group_legs(legs, NOW, SETTINGS, open_at)
    small = rk.record_for(record, "hold=30m_to_2h,contract=call,instrument=index")   # any order, partial
    assert small["kind"] == "instrument=index,contract=call,hold=30m_to_2h"
    assert small["record"]["n"] == 4 and "win_rate" not in small["record"]
    assert small["wider"]["kind"] == "instrument=index,contract=call" and small["wider"]["n"] == 32
    assert small["wider"]["win_rate"] == 1.0 and "wider kind" in small["wider_note"]
    assert small["words"] == "Index calls · held 30 min to 2 h"
    big = rk.record_for(record, {"instrument": "index"})
    assert big["record"]["enough"] and big["wider"] is None
    assert rk.record_for(record, "contract=put")["record"] is None           # no put was traded
    with pytest.raises(ValueError):
        rk.parse_kind("contract=straddle")
    with pytest.raises(ValueError):
        rk.parse_kind("mood=good")


class Tracker:
    def __init__(self, items):
        self.items, self.marker, self.reads = items, 1, 0

    def _closed_marker(self):
        return self.marker

    def closed_trades(self, start, end):
        self.reads += 1
        return {"items": self.items}


def test_each_account_is_its_own_record_and_the_read_is_kept_until_trades_change(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    monkeypatch.setattr(rk.shared.session, "session_open_at", open_at)
    tracker = Tracker([leg(1, net=100.0, account="second"), leg(2, net=-50.0, account="second"),
                       leg(3, net=700.0, account="primary")])
    read = rk.RecordByKind(tracker, clock=lambda: NOW, settings=lambda: SETTINGS)
    body = read.served(("primary", "second"))
    a, b = body["accounts"]
    assert a["account"]["label"] == "Account A" and b["account"]["label"] == "Account B (main)"
    assert (a["trades"], b["trades"]) == (1, 2)                              # never one mixed record
    assert b["rows"][0]["words"] == "All your closed trades" and b["rows"][0]["net_total"] == 50.0
    base = b["rows"][1]
    assert base["words"] == "Index calls bought" and {p["by"] for p in base["parts"]} == {"entry", "expiry", "hold"}
    assert any(p["words"] == "entered from 13:00" for p in base["parts"])     # the band in clock time from the open
    assert body["label"] == rk.LABEL and body["as_of"] == NOW.isoformat()
    read.served(("second",), "instrument=index")
    assert tracker.reads == 1 and read.builds == 1                           # kept: the closed trades did not change
    tracker.marker = 2
    one = read.served(("second",), "instrument=index")
    assert tracker.reads == 2 and one["accounts"][0]["kind"]["record"]["n"] == 2


def test_the_route_serves_the_record_and_refuses_an_unknown_kind(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    monkeypatch.setattr(rk.shared.session, "session_open_at", open_at)
    app = FastAPI()
    read = rk.RecordByKind(Tracker([leg(1), leg(2, account="primary")]), clock=lambda: NOW, settings=lambda: SETTINGS)
    app.include_router(rk.record_router(read))
    client = TestClient(app)
    both = client.get(rk.RECORD_PATH, params={"account": "both"}).json()
    assert [blk["account"]["letter"] for blk in both["accounts"]] == ["a", "b"] and both["min_n"] == 30
    one = client.get(rk.RECORD_PATH, params={"kind": "contract=call,entry=late"}).json()
    assert one["accounts"][0]["account"]["id"] == "second" and one["accounts"][0]["kind"]["record"]["n"] == 1
    assert client.get(rk.RECORD_PATH, params={"kind": "contract=straddle"}).status_code == 422


def test_the_minimum_is_the_reporting_minimum_of_validation_yaml(tmp_path):
    assert rk.reporting()["min_n"] == 30
    (tmp_path / "validation.yaml").write_text("reporting:\n  min_n: 50\n", encoding="utf-8")
    with pytest.raises(ValueError):                       # no guessed minimum: the read says it could not be built
        rk.reporting(tmp_path)
    (tmp_path / "validation.yaml").write_text("reporting:\n  min_n: 50\n  ci_level: 0.9\n  bootstrap_samples: 100\n"
                                              "  bootstrap_seed: 1\n", encoding="utf-8")
    assert rk.reporting(tmp_path)["min_n"] == 50
    with pytest.raises(OSError):
        rk.reporting(tmp_path / "none")
