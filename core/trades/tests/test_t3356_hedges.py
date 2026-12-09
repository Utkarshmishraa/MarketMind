"""T-3356 (P0, board review 12 Nov 2026, trader-workflow-sebi F1): a long future with a protective long put is one
position. Live 12 Nov 13:11 IST: NIFTY JAN FUT long (+17,875) with NIFTY JAN 25000 PE long (-6,503, "Exit — LTP 383.55
is at or through the trailing stop 501.90"); BANKNIFTY JAN FUT long (+71,652) with BANKNIFTY JAN 60000 PE long (-23,584,
"Exit — LTP 852.00 is at or through the stop 1,441.55"); each put's file held 4 stop hits + 2-3 plan restarts.
Fails on the old code: no hedge awareness existed (each put said EXIT, its stop events fired, no pair figures).
Every value is SIMULATED (shaped on the live read); no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

import pytest

from trades import hedges, personal_levels, view_parts
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository


def _fut(pid, root, qty, avg, ltp, stop, side="BUY"):
    return {"id": pid, "status": "OPEN", "kind": "FUTURE", "underlying": root, "tradingsymbol": f"{root}26JANFUT",
            "name": f"{root} JAN FUT", "side": side, "quantity": qty if side == "BUY" else -qty, "avg_price": avg,
            "ltp": ltp, "pnl": round((1 if side == "BUY" else -1) * qty * (ltp - avg), 2), "levels": {"stop": stop},
            "verdict": {"action": "HOLD", "reason": "WITHIN_RULES", "stop": stop, "headline": f"Hold — stop {stop}"}}


def _opt(pid, root, strike, kind, qty, avg, ltp, stop):
    return {"id": pid, "status": "OPEN", "kind": "OPTION", "underlying": root, "tradingsymbol": f"{root}26JAN{strike}{kind}",
            "name": f"{root} JAN {strike} {kind}", "side": "BUY", "quantity": qty, "avg_price": avg, "ltp": ltp,
            "strike": strike, "option_type": kind, "pnl": round(qty * (ltp - avg), 2), "levels": {"stop": stop},
            "verdict": {"action": "EXIT", "tone": "bad", "reason": "STOP", "stop": stop,
                        "headline": f"Exit — LTP {ltp} is at or through the stop {stop}"}}


def _book():
    return [_fut("nf", "NIFTY", 75, 25900.0, 26138.33, 25500.0),
            _opt("npe", "NIFTY", 25000, "PE", 75, 470.26, 383.55, 501.90),
            _fut("bf", "BANKNIFTY", 35, 57000.0, 59047.2, 56000.0),
            _opt("bpe", "BANKNIFTY", 60000, "PE", 35, 1526.4, 852.0, 1441.55)]


def test_a_future_with_its_put_is_one_group_with_net_pnl_and_no_exit_on_the_put():
    items = _book()
    groups = {g["underlying"]: g for g in hedges.annotate(items)}
    assert set(groups) == {"NIFTY", "BANKNIFTY"}
    bank = groups["BANKNIFTY"]
    by_id = {i["id"]: i for i in items}
    assert bank["legs"] == ["bf", "bpe"] and bank["direction"] == "LONG"
    assert bank["pnl"] == round(by_id["bf"]["pnl"] + by_id["bpe"]["pnl"], 2) and bank["pnl"] > 40000   # +48k, not -23.6k
    for put in ("npe", "bpe"):
        v = by_id[put]["verdict"]
        assert v["action"] != "EXIT" and v["reason"] == hedges.HEDGE_LEG and "Exit" not in v["headline"]
        assert v["leg_verdict"]["action"] == "EXIT"                 # the leg's own rule verdict kept by name
        assert by_id[put]["hedge"]["role"] == hedges.PROTECTION
    assert by_id["bpe"]["verdict"]["stop"] == 56000.0              # the pair's stop: the future's
    assert by_id["bf"]["hedge"]["role"] == hedges.BASE and by_id["bf"]["verdict"]["action"] == "HOLD"


def test_the_pair_worst_cases_at_the_stop_and_held_to_expiry():
    nifty = next(g for g in hedges.annotate(_book()) if g["underlying"] == "NIFTY")
    assert nifty["stop"] == 25500.0
    # at 25,500: the future -30,000; the put worth its intrinsic 0 there: 75 x (0 - 470.26)
    assert nifty["at_stop"] == round(75 * (25500 - 25900) + 75 * (0 - 470.26), 2)
    # held to expiry the lowest point is the strike: the future to 25,000, the put worth nothing
    assert nifty["floor"] == round(75 * (25000 - 25900) - 75 * 470.26, 2)
    # below the strike the put covers the future: no lower loss than the floor
    assert hedges._total([_book()[0], _book()[1]], 20000.0) == nifty["floor"]


def test_the_pair_break_even_cover_and_premium_in_one_look():
    """Owner 12 Nov 2026: a hedge read in one combined way. Fails on the old group (no such figures)."""
    nifty = next(g for g in hedges.annotate(_book()) if g["underlying"] == "NIFTY")
    assert nifty["breakeven"] == round(25900.0 + 470.26, 2)        # the future's price plus the put paid, per unit
    assert nifty["covered_at"] == 25000 and nifty["covered_side"] == "below"
    assert nifty["premium_paid"] == round(75 * 470.26, 2) and nifty["protection_now"] == round(75 * 383.55, 2)
    assert nifty["base_now"] == 26138.33 and nifty["base_qty"] == 75
    # the pair's price together: future + put, entry and now; (now - entry) x 75 is the pair's P&L
    assert nifty["pair_entry"] == round(25900.0 + 470.26, 2) and nifty["pair_now"] == round(26138.33 + 383.55, 2)
    assert round((nifty["pair_now"] - nifty["pair_entry"]) * 75, 2) == nifty["pnl"]
    assert hedges._total([_book()[0], _book()[1]], nifty["breakeven"]) == 0.0   # the pair is flat there
    short = [_fut("sf", "NIFTY", 75, 26000.0, 25900.0, 26300.0, side="SELL"),
             _opt("ce", "NIFTY", 26500, "CE", 75, 200.0, 150.0, 120.0)]
    [g] = hedges.annotate(short)
    assert g["pair_entry"] == 25800.0 and g["pair_now"] == 25750.0   # short future - call: entry 26000-200, now 25900-150
    assert g["breakeven"] == 25800.0 and g["covered_at"] == 26500 and g["covered_side"] == "above"


def test_the_group_carries_the_markets_name_not_hedged_pair():
    """Owner 17 Nov 2026: 'hedged pair' is not the market's name. A long base with a bought put is a protective put, a short
    base with a bought call a protective call (Options Industry Council, 'Protective Put (Married Put)': 'adding a long put
    position to a long stock position', optionseducation.org, read 17 Nov 2026)."""
    long = {g["underlying"]: g for g in hedges.annotate(_book())}["NIFTY"]
    assert long["label"] == "NIFTY protective put" and long["headline"].startswith("Protective put: net ")
    assert long["like"].startswith("behaves like a bought call")
    short = hedges.annotate([_fut("sf", "NIFTY", 75, 26000.0, 25900.0, 26400.0, side="SELL"),
                             _opt("sce", "NIFTY", 26500, "CE", 75, 200.0, 150.0, 120.0)])[0]
    assert short["label"] == "NIFTY protective call" and short["headline"].startswith("Protective call: net ")
    assert short["like"].startswith("behaves like a bought put")
    assert "hedged pair" not in json.dumps([long, short]).lower()


def test_a_short_future_with_a_long_call_is_a_hedge_and_partial_or_wrong_side_is_not():
    short = [_fut("sf", "NIFTY", 75, 26000.0, 25900.0, 26300.0, side="SELL"),
             _opt("ce", "NIFTY", 26500, "CE", 75, 200.0, 150.0, 120.0)]
    [g] = hedges.annotate(short)
    assert g["direction"] == "SHORT" and g["stop"] == 26300.0 and short[1]["verdict"]["reason"] == hedges.HEDGE_LEG
    partial = [_fut("f", "NIFTY", 150, 25900.0, 26000.0, 25500.0), _opt("p", "NIFTY", 25000, "PE", 75, 400.0, 380.0, 300.0)]
    assert hedges.annotate(partial) == [] and partial[1]["verdict"]["action"] == "EXIT"   # half covered: judged alone
    calls = [_fut("f", "NIFTY", 75, 25900.0, 26000.0, 25500.0), _opt("c", "NIFTY", 26500, "CE", 75, 100.0, 90.0, 70.0)]
    assert hedges.annotate(calls) == []                           # a call on a long future is not protection
    other = [_fut("f", "NIFTY", 75, 25900.0, 26000.0, 25500.0), _opt("p", "BANKNIFTY", 60000, "PE", 75, 400.0, 380.0, 300.0)]
    assert hedges.annotate(other) == []


def test_the_trades_row_of_the_put_says_protection_with_the_pair_stop():
    items = _book()
    hedges.annotate(items)
    row = view_parts.open_row(next(i for i in items if i["id"] == "bpe"))
    assert row["word"] == "protection" and row["stop"] == 56000.0 and row["stop_of"] == "pair"
    assert row["risk"] is None and "Protection for Bank NIFTY Jan future" in row["help"]   # T-4309: the one contract style
    assert view_parts.open_row(next(i for i in items if i["id"] == "bf"))["word"] == "hold"


# ── the monitor: no stop event on a protection leg ──
DAY = (2026, 10, 6)   # a Tuesday session in config/session_schedule.yaml


def at(hm: str) -> datetime:
    h, m = map(int, hm.split(":"))
    return datetime(*DAY, h, m, tzinfo=IST)


def _leg(pid, key, **over):
    base = {"id": pid, "position_key": key, "status": "OPEN", "first_seen": at("10:00").isoformat(), "exchange": "NFO",
            "product": "NRML", "underlying": "NIFTY", "lot_size": 75, "quantity": 75, "side": "BUY"}
    return {**base, **over}


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    put = _leg("pe", "NFO|NIFTY26JAN25000PE|NRML", tradingsymbol="NIFTY26JAN25000PE", kind="OPTION",
               option_type="PE", strike=25000, anchor_entry=470.0, avg_price=470.0, ltp=470.0,
               levels={"status": "AVAILABLE", "basis": "RULE_LEVELS", "stop": 400.0, "targets": [600.0]},
               current_stop=400.0, events_seen=[])
    with t.repo.connect() as conn:
        t._save(conn, put, at("10:00"))
    t.set_plan("pe", 400.0, [600.0], at("10:05"))   # a stop of the owner's own on the put (no network read needed)
    return t


def _check(t, ltp, hm):
    with t.repo.connect() as conn:
        pos = json.loads(conn.execute("SELECT payload FROM personal_positions WHERE id='pe'").fetchone()["payload"])
    pos["ltp"] = ltp
    asyncio.run(t._check(None, pos, at(hm)))
    return [e["event_type"] for e in t.events_for("pe")]


def test_a_put_protecting_a_held_future_raises_no_stop_event(tracker):
    fut = _leg("fut", "NFO|NIFTY26JANFUT|NRML", tradingsymbol="NIFTY26JANFUT", kind="FUTURE", avg_price=25900.0,
               anchor_entry=25900.0, ltp=26100.0, levels=None, events_seen=[])
    with tracker.repo.connect() as conn:
        tracker._save(conn, fut, at("10:00"))
    assert isinstance(tracker, personal_levels.LevelsMixin)   # the stop checks live in trades.personal_levels
    assert _check(tracker, 380.0, "10:30") == []          # through its premium stop 400: no STOP_HIT (the pair holds)
    assert _check(tracker, 360.0, "10:31") == []


def test_the_same_put_alone_still_raises_its_stop(tracker):
    assert "STOP_HIT" in _check(tracker, 380.0, "10:30")   # no future held: the put is a trade of its own
