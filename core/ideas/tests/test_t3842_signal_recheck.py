"""T-3842 (owner 17 Nov 2026, live: a MIDCPNIFTY call read "Ready again / Ready since 10:23" for an hour while the index
fell and the premium sat 5-8 % under the alert price): a sent options-lane alert's OWN signal is re-checked on closed
candles, turns No longer takeable through the one lifecycle with the reason and its numbers, never flaps at the line,
fails closed when the re-check stopped; a Ready card under its alert price says so; the row says when it was checked.

Old code: the Desk re-judged a lane row only on its option quote (desk_action._lane_live); option_lane.signal_hold,
fire.level_points and my_strategies.signal_points did not exist, the alert line never said "under the alert price" and
the Ready line had no check time. Fixed clock, mocked bars; no I/O but the session calendar file."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from ideas.alerts import lifecycle
from ideas.ideas import desk_action, my_strategies
from ideas.ideas.option_lane import fire, signal_hold
from shared.contracts.bar import Bar
from shared.session import IST

OPEN = datetime(2026, 11, 17, 9, 15, tzinfo=IST)   # a Tuesday session
CFG = {"level_breakout": {"exit_closes": 2, "ready_margin_pct": 0.05},
       "ema_cross": {"exit_closes": 1, "ready_margin_pct": 0.02}}


def t(hh: int, mm: int) -> datetime:
    return datetime(2026, 11, 17, hh, mm, tzinfo=IST)


def minute_bars(closes_by_5m: list[float], start: datetime = OPEN) -> list[Bar]:
    """1-minute bars, five per value: each 5-minute candle closes at its value."""
    out = []
    for i, close in enumerate(closes_by_5m):
        for k in range(5):
            ts = start + timedelta(minutes=5 * i + k)
            out.append(Bar(ts, close, close + 1, close - 1, close, 100))
    return out


@pytest.fixture(autouse=True)
def _empty_holds():
    signal_hold.HOLDS.clear()
    yield
    signal_hold.HOLDS.clear()


def point(at: datetime, gap: float, ref: float = 14350.0) -> dict:
    return {"at": at, "gap": gap, "ref": ref, "words": f"signal gone at {at:%H:%M}"}


# ── the one hysteresis rule ────────────────────────────────────────────────────────────────────────────────────

def test_a_level_fails_only_after_two_closes_back_through_it():
    one = signal_hold.walk([point(t(10, 25), 5), point(t(10, 30), -2)], 2, 0.05)
    assert one["holds"] is True   # a single close back is not enough
    two = signal_hold.walk([point(t(10, 25), 5), point(t(10, 30), -2), point(t(10, 35), -1)], 2, 0.05)
    assert two["holds"] is False and two["failed"]["at"] == t(10, 35)
    assert two["reason"] == "signal gone at 10:35 (2 candles in a row)"


def test_no_flapping_at_the_boundary():
    """Back through the line, then a close only just beyond it: still failed (needs 0.05 % of 14,350 = 7.2 clear)."""
    pts = [point(t(10, 25), -1), point(t(10, 30), -1), point(t(10, 35), 3), point(t(10, 40), -0.5), point(t(10, 45), 5)]
    assert signal_hold.walk(pts, 2, 0.05)["holds"] is False
    clear = signal_hold.walk([*pts, point(t(10, 50), 8)], 2, 0.05)
    assert clear["holds"] is True and clear["failed"] is None   # clearly back: the signal holds again


def test_a_dip_between_holding_closes_restarts_the_count():
    pts = [point(t(10, 25), -1), point(t(10, 30), 1), point(t(10, 35), -1)]
    assert signal_hold.walk(pts, 2, 0.05)["holds"] is True


# ── each signal kind, in its own module ────────────────────────────────────────────────────────────────────────

def test_level_points_side_signed_on_closed_candles_after_the_signal():
    # 09:15..: 5-minute closes; the CE fired on the 10:15 close above 14,350
    closes = [14300] * 11 + [14360, 14376, 14349, 14340, 14345]
    bars = minute_bars(closes)
    at = t(10, 35)
    pts = fire.level_points(bars, 14350.0, "CE", "MIDCPNIFTY", 5, OPEN, at, t(10, 15))
    assert [p["at"] for p in pts] == [t(10, 20), t(10, 25), t(10, 30), t(10, 35)]   # closed candles after its own
    assert [round(p["gap"], 2) for p in pts] == [26, -1, -10, -5]
    assert pts[2]["words"] == "signal gone: MIDCPNIFTY closed 14,340.00 at 10:30, back under the 14,350.00 it broke"
    assert fire.level_points(bars, 14350.0, "CE", "MIDCPNIFTY", 5, OPEN, t(10, 34), t(10, 15))[-1]["at"] == t(10, 30)
    put = fire.level_points(bars, 14350.0, "PE", "MIDCPNIFTY", 5, OPEN, at, t(10, 15))
    assert [round(p["gap"], 2) for p in put] == [-26, 1, 10, 5]   # a put holds below its level
    assert "back over the 14,350.00" in put[0]["words"]


def _strategy(side: str = "breakout"):
    return my_strategies._strategy({
        "id": "t3842-test", "name": "Test cross", "status": "live", "evidence": "test",
        "settings": {"timeframe_minutes": 5, "ema": {"fast": 2, "slow": 3}, "volume": {"enabled": False},
                     "supertrend": {"require_green": False},
                     "extras": {"direction": {"enabled": True, "side": side}}}})


def test_ema_points_read_the_fast_average_back_across_the_slow():
    closes = [100, 100, 100, 100, 104, 108, 112, 109, 104, 100]   # cross up at 09:40, rolls over after 09:50
    bars = minute_bars(closes)
    pts = my_strategies.signal_points(_strategy(), bars, t(10, 5), t(9, 40))
    assert pts and pts[0]["at"] == t(9, 45)
    assert pts[1]["gap"] > 0 and pts[-1]["gap"] < 0
    assert pts[-1]["words"].startswith("signal gone: EMA 2 ") and "back under EMA 3" in pts[-1]["words"]
    assert pts[-1]["words"].endswith("at the 10:05 close")
    held = signal_hold.walk(pts, 1, 0.02)
    assert held["holds"] is False and held["failed"]["gap"] < 0
    short = my_strategies.signal_points(_strategy("breakdown"), bars, t(10, 5), t(9, 40))
    assert short[-1]["gap"] == pytest.approx(-pts[-1]["gap"]) and "back over" in short[-1]["words"]


def test_ema_points_of_a_rising_series_hold():
    bars = minute_bars([100, 100, 100, 101, 103, 105, 107, 109, 111, 113])
    pts = my_strategies.signal_points(_strategy(), bars, t(10, 5), t(9, 35))
    assert pts and all(p["gap"] > 0 for p in pts)
    assert signal_hold.walk(pts, 1, 0.02)["holds"] is True


def test_a_setup_with_no_intraday_average_is_not_rechecked():
    from dataclasses import replace
    s = _strategy()
    off = replace(s, config={**s.config, "ema": {**s.config["ema"], "mode": "off"}})
    assert my_strategies.signal_points(off, minute_bars([100] * 10), t(10, 5), t(9, 40)) is None


# ── the Desk's one rule and the one lifecycle ──────────────────────────────────────────────────────────────────

def lane_item(source: str = "my_strategy", level=None, fired: datetime = t(10, 15)) -> tuple[dict, dict]:
    facts = {"source": source, "level": level, "check": "passed", "state": "ALERTED", "words": "Alerted",
             "label": "MIDCPNIFTY 14375 CE", "window_end": t(15, 15).isoformat(), "fired_at": fired.isoformat(),
             "bar_close_at": t(10, 15).isoformat()}
    return {"payload": {"idea_id": "IDEA-MID", "kind": "OPTION", "option_lane": facts}}, facts


def _quote_passes(monkeypatch, live_lane: bool = True):
    monkeypatch.setattr(desk_action, "_lane_live", lambda item: None)   # the four quote checks pass this pass
    if live_lane:   # the live lane of this process re-checks this session (refresh's marker)
        signal_hold.HOLDS[signal_hold.RUN_KEY] = {"session": "2026-11-17", "checked_at": t(10, 15).isoformat()}


def test_a_failed_signal_is_watch_with_its_reason(monkeypatch):
    _quote_passes(monkeypatch)
    item, facts = lane_item()
    signal_hold.HOLDS["IDEA-MID"] = {"session": "2026-11-17", "kind": "ema_cross", "state": "FAILED",
                                     "reason": "signal gone: EMA 9 14,311.8 back under EMA 20 14,315.0 at the 10:45 close",
                                     "since": t(10, 45).isoformat(), "checked_at": t(10, 46).isoformat()}
    out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(10, 46, ))
    assert out["desk_action"] == desk_action.WATCH and group == "signal_failed"
    assert out["watch_reason"].startswith("signal gone: EMA 9 14,311.8")
    assert not desk_action.data_fault(item, group)   # the setup failed: No longer takeable, not Data unavailable


def test_a_holding_signal_stays_ready(monkeypatch):
    _quote_passes(monkeypatch)
    item, facts = lane_item()
    signal_hold.HOLDS["IDEA-MID"] = {"session": "2026-11-17", "kind": "ema_cross", "state": "HOLDS", "reason": "",
                                     "since": None, "checked_at": t(11, 16).isoformat()}
    out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(11, 17))
    assert out["desk_action"] == desk_action.TAKE and group == "take"


def test_the_recheck_fails_closed(monkeypatch):
    _quote_passes(monkeypatch)
    item, facts = lane_item()
    out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(10, 16))
    assert out["desk_action"] == desk_action.TAKE   # just decided: the trigger itself holds until the first refresh
    out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(10, 25))
    assert out["desk_action"] == desk_action.WATCH and group == "signal_unchecked" and desk_action.data_fault(item, group)
    signal_hold.HOLDS["IDEA-MID"] = {"session": "2026-11-17", "kind": "ema_cross", "state": "HOLDS", "reason": "",
                                     "since": None, "checked_at": t(10, 30).isoformat()}
    out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(10, 40))   # the refresh stopped
    assert group == "signal_unchecked" and "not re-checked since 10:30" in out["watch_reason"]


def test_with_no_live_lane_rechecking_in_this_process_the_quote_checks_decide(monkeypatch):
    """A replay or test lane never re-checks: its rows are judged as before (the live service always has its lane)."""
    _quote_passes(monkeypatch, live_lane=False)
    item, facts = lane_item()
    out, _ = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(11, 0))
    assert out["desk_action"] == desk_action.TAKE


def test_a_scenario_row_with_no_signal_kind_is_judged_on_its_quote_alone(monkeypatch):
    _quote_passes(monkeypatch)
    item, facts = lane_item(source="scenario")
    out, _ = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(11, 0))
    assert out["desk_action"] == desk_action.TAKE


def test_replayed_session_turns_the_sent_alert_no_longer_takeable_once(monkeypatch):
    """A sent level alert (CE above 14,350) on the index's 5-minute closes: the lane refreshes every close, the Desk
    judges every pass, the one lifecycle step turns it once, with the reason and time, and it never flaps back."""
    _quote_passes(monkeypatch, live_lane=False)
    closes = [14300] * 11 + [14360, 14376, 14349, 14352, 14340, 14338, 14351, 14349]
    bars = minute_bars(closes)
    item, facts = lane_item(source="index", level=14350.0)
    rows = [{"idea_id": "IDEA-MID", "source": "index", "family": "OPTION_LANE_INDEX", "symbol": "MIDCPNIFTY",
             "side": "CE", "level": 14350.0, "bar_close_at": t(10, 15).isoformat()}]

    async def read(token, interval, since):
        return [b for b in bars if b.ts >= since]
    deps = SimpleNamespace(params={"option_lane": {"signal_recheck": CFG}},
                           recorder=SimpleNamespace(signal_rows=lambda day: rows), index_tokens={"MIDCPNIFTY": 7},
                           tokens={}, bars=read, schedule=None)
    win = SimpleNamespace(opened=OPEN)
    track = {**lifecycle.new_track(lifecycle.Observation("IDEA-MID", True), "2026-11-17", "NEW_IDEA"),
             "state": lifecycle.READY, "sent_at": t(10, 16).isoformat(), "first_sent_at": t(10, 16).isoformat()}
    cfg = {**lifecycle.SAFE}
    said = []
    at = t(10, 16)
    while at <= t(10, 51):
        asyncio.run(signal_hold._refresh(at, deps, signal_hold.HOLDS, at.date(), win, {"pick_candle_minutes": 5}, None))
        out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", at + timedelta(seconds=20))
        obs = lifecycle.Observation("IDEA-MID", out["desk_action"] == desk_action.TAKE,
                                    out.get("why_take") or out.get("watch_reason") or "", group,
                                    data=out["desk_action"] != desk_action.TAKE and desk_action.data_fault(item, group))
        track, moves = lifecycle.step(track, obs, at + timedelta(seconds=20), cfg, "2026-11-17", "NEW_IDEA")
        said += moves
        at += timedelta(minutes=1)
    assert [m["state"] for m in said] == [lifecycle.NO_LONGER_TAKEABLE]   # once; 14,351 at 10:50 is not clear of it
    # reopened 19 Nov 2026: from the first closed MINUTE back under the level (was 10:40, after two 5-minute candles)
    assert said[0]["words"] == ("Was ready at 10:16. No longer takeable since 10:21: signal gone: MIDCPNIFTY closed"
                                " 14,349.00 at 10:21, back under the 14,350.00 it broke")
    assert signal_hold.HOLDS["IDEA-MID"]["state"] == "FAILED"


def _one_minute(closes: list[float], start: datetime) -> list[Bar]:
    return [Bar(start + timedelta(minutes=i), c, c + 1, c - 1, c, 100) for i, c in enumerate(closes)]


def _recheck(bars: list[Bar], at: datetime, side: str = "PE", level: float = 25141.80) -> dict:
    rows = [{"idea_id": "IDEA-N", "source": "index", "family": "OPTION_LANE_INDEX", "symbol": "NIFTY", "side": side,
             "level": level, "bar_close_at": datetime(2026, 11, 17, 9, 35, tzinfo=IST).isoformat()}]

    async def read(token, interval, since):
        return [b for b in bars if b.ts >= since]
    deps = SimpleNamespace(params={"option_lane": {"signal_recheck": CFG}}, recorder=SimpleNamespace(signal_rows=lambda day: rows),
                           index_tokens={"NIFTY": 1}, tokens={}, bars=read, schedule=None)
    asyncio.run(signal_hold._refresh(at, deps, signal_hold.HOLDS, at.date(), SimpleNamespace(opened=OPEN),
                                     {"pick_candle_minutes": 5}, None))
    return signal_hold.HOLDS["IDEA-N"]


def test_a_put_leaves_ready_on_the_first_closed_minute_back_over_its_cancel_level(monkeypatch):
    """Live 19 Nov 2026, 'Buy NIFTY 1st w DEC 25100 PE' (cancelled if NIFTY above 25,141.80): NIFTY's minutes closed over
    the level from 09:38 and the card read Ready at 09:40 and 09:41; the reason came at 09:45. Old code waited for two
    5-minute closes (09:40 and 09:45): at 09:39 and 09:41 the re-check still said the signal holds."""
    _quote_passes(monkeypatch, live_lane=False)
    # 09:15-09:34 above, the 09:30 candle closes 25,120 (the put's signal), 09:35-09:37 under, from 09:38 back over
    bars = _one_minute([25180.0] * 15 + [25120.0] * 5 + [25118.0, 25125.0, 25130.0] + [25150.2, 25152.0, 25149.0, 25155.0], OPEN)
    assert _recheck(bars, t(9, 38))["state"] == "HOLDS"   # the 09:37 minute closed under: still its signal
    hit = _recheck(bars, t(9, 39))
    assert hit["state"] == "FAILED" and hit["since"] == t(9, 39).isoformat()
    assert hit["reason"] == "signal gone: NIFTY closed 25,150.20 at 09:39, back over the 25,141.80 it broke"
    item, facts = lane_item(source="index", level=25141.80, fired=t(9, 35))
    item["payload"]["idea_id"] = "IDEA-N"
    out, group = desk_action.lane_verdict(item, facts, "PENDING_APPROVAL", t(9, 39) + timedelta(seconds=20))
    assert out["desk_action"] == desk_action.WATCH and group == "signal_failed"   # one refresh, with the reason
    assert out["watch_reason"] == hit["reason"]


def test_a_minute_only_just_back_does_not_flap_it_ready_and_a_clear_minute_does():
    # over the level at 09:38, a hair under at 09:39 (within 0.05 % = 12.6 points), clearly under at 09:40
    bars = _one_minute([25180.0] * 15 + [25120.0] * 5 + [25118.0, 25125.0, 25130.0] + [25150.2, 25140.0, 25125.0], OPEN)
    assert _recheck(bars, t(9, 40))["state"] == "FAILED"   # 25,140.00 is under the level but not clear of it
    assert _recheck(bars, t(9, 41))["state"] == "HOLDS"    # 25,125.00 is: the signal holds again


def test_a_wick_through_the_level_with_the_minute_closing_back_keeps_it():
    bars = _one_minute([25180.0] * 15 + [25120.0] * 5 + [25118.0, 25125.0], OPEN)
    bars.append(Bar(t(9, 37), 25125.0, 25149.0, 25120.0, 25128.0, 100))   # high over the level, close under it
    assert _recheck(bars, t(9, 38))["state"] == "HOLDS"


def test_refresh_marks_an_unreadable_signal_unknown():
    rows = [{"idea_id": "IDEA-X", "source": "my_strategy", "family": "MY_GONE", "symbol": "MIDCPNIFTY", "side": "CE",
             "level": None, "bar_close_at": t(10, 15).isoformat()}]

    async def read(token, interval, since):
        return []
    deps = SimpleNamespace(params={"option_lane": {"signal_recheck": CFG}},
                           recorder=SimpleNamespace(signal_rows=lambda day: rows), index_tokens={"MIDCPNIFTY": 7},
                           tokens={}, bars=read, schedule=None)
    mine = SimpleNamespace(by_family=lambda family: None, warm_days=21)
    asyncio.run(signal_hold._refresh(t(10, 20), deps, signal_hold.HOLDS, t(10, 20).date(), SimpleNamespace(opened=OPEN),
                                     {"pick_candle_minutes": 5}, mine))
    hit = signal_hold.HOLDS["IDEA-X"]
    assert hit["state"] == "UNKNOWN" and "no longer in the setups file" in hit["reason"]


def test_settings_are_required_and_in_range():
    assert signal_hold.settings({"option_lane": {"signal_recheck": CFG}}) == CFG
    for bad in ({}, {"level_breakout": CFG["level_breakout"]},
                {**CFG, "ema_cross": {"exit_closes": 0, "ready_margin_pct": 0.02}},
                {**CFG, "level_breakout": {"exit_closes": 1.5, "ready_margin_pct": 0.05}}):
        with pytest.raises(signal_hold.SignalRecheckError):
            signal_hold.settings({"option_lane": {"signal_recheck": bad}})


def test_the_committed_settings_are_valid():
    from shared.contracts.ideas_params import load_params
    assert set(signal_hold.settings(load_params())) == {"level_breakout", "ema_cross"}


# ── the card's words ───────────────────────────────────────────────────────────────────────────────────────────

def option_row(side: str = "BUY", bid: float = 126.45, ask: float = 126.55) -> dict:
    return {"payload": {"kind": "OPTION", "side": side, "price": 134.80}, "liquidity": {"verdict": "OK", "bid": bid, "ask": ask}}


def test_a_ready_card_under_its_alert_price_says_so():
    from ideas import desk_view_facts
    lv = {"entry": 134.80}
    assert desk_view_facts.alert_vs_now(option_row(), lv, ready=True) == \
        "Ready · 6.1 % under the alert price: alert 134.80, now 126.55"
    assert desk_view_facts.alert_vs_now(option_row(), lv) == "Alert 134.80, now 126.55 (-6.1%)"   # not Ready: as before
    up = option_row(bid=139.9, ask=140.0)
    assert desk_view_facts.alert_vs_now(up, lv, ready=True) == "Alert 134.80, now 140.00 (+3.9%)"   # in its favour
    sell = option_row("SELL", bid=140.0, ask=140.2)   # a seller is hurt by a higher premium
    assert desk_view_facts.alert_vs_now(sell, lv, ready=True) == \
        "Ready · 3.9 % over the alert price: alert 134.80, now 140.00"


def test_the_ready_line_says_when_it_was_last_checked():
    from ideas import desk_view_facts
    item = {"desk_action": desk_action.TAKE, "ready_since": t(10, 23).isoformat(), "checked_at": t(11, 17).isoformat(),
            "payload": {"kind": "OPTION"}}
    lines = desk_view_facts.extras(item, "index_option", True, t(11, 17).isoformat(), lambda x, *a: x)["lines"]
    assert lines[0] == "Ready since 10:23 · checked 11:17"
    assert all(len(x) < 100 for x in lines)


def test_stamp_carries_the_check_time_on_a_take_row(monkeypatch):
    monkeypatch.setattr(desk_action, "_judge", lambda item, lane, costs=None: ({"desk_action": desk_action.TAKE}, "take"))
    monkeypatch.setattr(desk_action.clk, "now", lambda *a: t(11, 17))
    monkeypatch.setattr("ideas.risk_budget.load_costs", lambda: {})
    row = {"payload": {"idea_id": "I1"}}
    desk_action.stamp({"items": [row]})
    assert row["checked_at"] == t(11, 17).isoformat()


def test_refresh_never_raises_and_leaves_rows_unchecked(monkeypatch):
    """A pass that fails (here: the lane settings unreadable) is logged; the Desk then says not re-checked."""
    deps = SimpleNamespace(params={}, schedule=None, mine=None)
    assert asyncio.run(signal_hold.refresh(t(10, 20), deps, signal_hold.HOLDS)) == 0
    assert signal_hold.RUN_KEY not in signal_hold.HOLDS
