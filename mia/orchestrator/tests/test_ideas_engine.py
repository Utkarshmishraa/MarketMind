from datetime import date, datetime, timedelta, time
from pathlib import Path

import pytest

from orchestrator.ideas.equity import DailyContext, EquitySetup, find_trigger
from orchestrator.ideas.lifecycle import open_idea, step_equity, step_option
from orchestrator.ideas.messages import TEST_LABEL, render
from orchestrator.ideas.options import Contract, choose_contract, find_intraday_signal, premium_levels, round_premium
from orchestrator.ideas.staged import STOCK_OPTION_CARRY_NOTICE, _approaching_only, expiry_eligible
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.inbox import Inbox

PARAMS = load_params()


def ctx(**overrides) -> DailyContext:
    base = dict(symbol="TEST", session=date(2026, 9, 30), open=100, high=102, low=98, close=101, volume=1000,
                ema9=101.5, ema20=100, ema50=95, ema200=80, rsi=60, atr=4, macd_hist=-1, volume_ratio=2.0,
                avg_volume20=1000, turnover_cr=50, hh20=103, hh50=110, hh252=120, ll20=90, ll50=85, low3=97,
                high3=103, ret20=0.05, sessions=300)
    base.update(overrides)
    return DailyContext(**base)


def bar(minute: int, o, h, l, c, v, day=date(2026, 10, 1), span=5) -> Bar:
    start = datetime.combine(day, time(9, 15), IST) + timedelta(minutes=minute * span)
    return Bar(start, o, h, l, c, v)


def test_premium_levels_reproduce_reference_option_idea():
    contract = Contract("APLAPOLLO26OCT2140PE", 1, "APLAPOLLO", date(2026, 10, 27), 2140.0, "PE", 350)
    at = datetime(2026, 10, 1, 10, 50, tzinfo=IST)
    levels = premium_levels(51.0, 2159.9, 2181.6, contract, at, PARAMS)
    # T-875: premiums sit on the exchange tick (Rs 0.05), not a 0.5 / 1 'published premium' ladder; the stop rounds down
    assert (levels.stop, levels.targets, levels.potential_return_pct) == (42.05, (59.95, 64.45, 71.85), 40.9)
    assert round_premium(64.5) == 64.5 and round_premium(4.33) == 4.35 and round_premium(42.37, round_down=True) == 42.35


def test_contract_choice_is_first_out_of_the_money_on_nearest_eligible_expiry():
    chain = [Contract(f"X{k}{t}{e}", k, "X", e, k, t, 1) for e in (date(2026, 10, 6), date(2026, 10, 27))
             for k in (2120.0, 2140.0, 2160.0, 2180.0) for t in ("CE", "PE")]
    pe = choose_contract(chain, 2159.9, "PE", date(2026, 10, 1), PARAMS)
    ce = choose_contract(chain, 2159.9, "CE", date(2026, 10, 1), PARAMS)
    assert (pe.strike, pe.expiry, ce.strike) == (2140.0, date(2026, 10, 27), 2160.0)


def test_stock_staged_contracts_use_the_trading_session_floor():
    # T-1592 floor 3 sessions. The NSE holiday on 20 Oct makes 21 Oct five calendar days from 16 Oct while only two
    # sessions remain (19, 21): refused; 22 Oct has three sessions (19, 21, 22): kept.
    e3 = Contract("X26OCT100CE", 1, "X", date(2026, 10, 22), 100.0, "CE", 1)
    e2 = Contract("X26OCT100CE", 2, "X", date(2026, 10, 21), 100.0, "CE", 1)
    entry_day = date(2026, 10, 16)
    eligible, minimum = expiry_eligible([e3, e2], "CE", entry_day, PARAMS["staged"], False)

    assert minimum == 3
    assert [contract.expiry for contract in eligible] == [date(2026, 10, 22)]
    assert "exit_days_before_expiry" not in PARAMS["options"]   # T-1610: retired (same-day exit in expiry week)


def test_stock_option_approaching_notice_explains_physical_settlement_carry_risk():
    contract = Contract("X26OCT102CE", 1, "X", date(2026, 10, 26), 102.0, "CE", 1)
    approach = (datetime(2026, 10, 16, 10, 0, tzinfo=IST), 101.0, 0.2, 1.4)
    ideas = _approaching_only("X", "CE", ctx(), date(2026, 10, 16), approach, [contract], PARAMS["staged"], False,
                              clock_at=approach[0])

    assert len(ideas) == 1
    assert STOCK_OPTION_CARRY_NOTICE in ideas[0].reasons


def test_intraday_signal_uses_only_bars_up_to_the_trigger():
    prev = ctx(close=2190, ema9=2191, macd_hist=-7, low=2181.6, high=2224)
    bars = [bar(0, 2187, 2196, 2180, 2194, 20000)] + [bar(i, 2178, 2180, 2163, 2172, 5000) for i in range(1, 6)]
    bars += [bar(6, 2172, 2175, 2168, 2170, 4000), bar(7, 2170, 2171, 2154, 2159, 20000),
             bar(8, 2159, 2160, 2150, 2152, 9000)]
    # T-876: the volume surge is time-of-day relative volume; three earlier sessions of 5,000 per 5-minute bar
    from orchestrator.ideas.rvol import profile_for
    history = [bar(i, 2170, 2171, 2169, 2170, 5000, day=d) for d in (date(2026, 9, 28), date(2026, 9, 29),
                                                                       date(2026, 9, 30)) for i in range(12)]
    profile = profile_for(history, date(2026, 10, 1), PARAMS)
    signal = find_intraday_signal(prev, bars, PARAMS, profile=profile)
    assert signal.side == "PE" and signal.bar == bars[7] and signal.invalidation == 2181.6
    later = bars + [bar(9, 2152, 2300, 2100, 2290, 90000)]
    assert find_intraday_signal(prev, later, PARAMS, profile=profile).bar == bars[7]
    assert find_intraday_signal(prev, bars[:7], PARAMS, profile=profile) is None


def setup(side="BUY", trigger=103.0, **overrides) -> EquitySetup:
    return EquitySetup("TEST", side, "BREAKOUT", date(2026, 9, 30), trigger, 0.5, 70.0, ("r",), ctx(**overrides))


def test_trigger_entry_rules():
    crossing = [bar(0, 101, 102, 100, 101.5, 400, span=15), bar(1, 101.5, 104, 101, 103.8, 400, span=15)]
    hit = find_trigger(setup(), crossing, PARAMS, 15)
    # T-361 (H-003): the entry is the close of the bar the alert is first visible on (103.8), not the level 103.1
    assert hit.entry == pytest.approx(103.8) and hit.bar == crossing[1] and hit.level == pytest.approx(103.1)
    gap = [bar(0, 106, 107, 105.5, 106.5, 2000, span=15)]
    assert find_trigger(setup(), gap, PARAMS, 15) == "GAP_SKIPPED"
    thin = [bar(0, 101, 104, 100, 103.5, 1, span=15)]
    assert find_trigger(setup(volume_ratio=0.5), thin, PARAMS, 15) is None


def option_idea():
    return open_idea(idea_id="o1", kind="OPTION", symbol="X", side="BUY", family="F", horizon="OPTION", entry=51.0,
                     entry_at=datetime(2026, 10, 1, 10, 50, tzinfo=IST), stop=42.0, targets=[60.0, 65.0, 72.0],
                     reasons=["r"], opened_session=date(2026, 10, 1),
                     contract={"label": "X 27 OCT 2140 PE", "tradingsymbol": "X26OCT2140PE", "expiry_display": "27 Oct 2026",
                               "strike_display": "2140", "option_type": "PE", "lot_size": 350, "instrument_token": 1},
                     underlying_invalidation=2181.6)


def test_option_ladder_trails_stop_and_messages_carry_identity():
    idea = option_idea()
    step_option(idea, bar(20, 52, 61, 50, 60, 1), 5, PARAMS)
    assert idea.stop == 51.0
    events = step_option(idea, bar(21, 60, 66, 59, 65, 1), 5, PARAMS)
    assert [e.type for e in events] == ["TARGET_2_HIT"] and idea.stop == 60.0
    text = render(idea, events[0], test=True)
    assert text.startswith(TEST_LABEL) and "Stop moved by the engine to ₹60 (Target 1)" in text and "book" not in text.lower() and "X 27 OCT 2140 PE" in text
    assert step_option(idea, bar(22, 64, 64, 59, 60, 1), 5, PARAMS)[0].type == "TRAILING_STOP_HIT"


def test_ambiguous_bar_assumes_stop_first():
    idea = option_idea()
    assert step_option(idea, bar(20, 50, 61, 41, 55, 1), 5, PARAMS)[0].type == "STOP_HIT"
    assert idea.ambiguous_bars == 1


def equity_idea():
    return open_idea(idea_id="e1", kind="EQUITY", symbol="M", side="BUY", family="PULLBACK", horizon="FLASH",
                     entry=346.85, entry_at=datetime(2026, 9, 23, 15, 0, tzinfo=IST), stop=326.2, targets=[357.15],
                     reasons=["r"], opened_session=date(2026, 9, 23))


def test_flash_stop_converts_with_loss_recorded_only_when_trend_and_book_allow():
    prev = ctx(close=342.75, ema20=329.5, ema50=310.1, ema200=251.7, ll20=301.1, hh50=350.95, hh252=350.95, atr=13.85)
    # user 8 Oct 2026: the shipped config closes at the flash stop (convert_on_flash_stop false); conversion stays
    # available behind the switch, tested here explicitly
    closed = equity_idea()
    assert step_equity(closed, bar(5, 330, 331, 324, 325, 1, day=date(2026, 9, 30), span=15), 15, prev, PARAMS)[0].type == "STOP_HIT"
    on = dict(PARAMS, equity=dict(PARAMS["equity"], convert_on_flash_stop=True))
    idea = equity_idea()
    event = step_equity(idea, bar(5, 330, 331, 324, 325, 1, day=date(2026, 9, 30), span=15), 15, prev, on)[0]
    assert event.type == "CONVERTED" and idea.horizon == "SHORT_TERM"
    assert event.detail["new_target"] == 355.8 and event.detail["flash_leg_return_pct"] == -5.95
    assert idea.realised_legs[0]["return_pct"] == -5.95
    text = render(idea, event)   # 2026-10-07 desk review item 4: the converted card never invites holding as if intraday
    assert "whether to hold" not in text and "POSITIONAL" in text and "do not carry it overnight" in text
    blocked = equity_idea()
    final = step_equity(blocked, bar(5, 330, 331, 324, 325, 1, day=date(2026, 9, 30), span=15), 15, prev, on,
                        can_convert=False)[0]
    assert final.type == "STOP_HIT" and blocked.status == "CLOSED"


def test_new_idea_message_keeps_original_levels_after_conversion():
    prev = ctx(close=342.75, ema20=329.5, ema50=310.1, ema200=251.7, ll20=301.1, hh50=350.95, hh252=350.95, atr=13.85)
    idea = equity_idea()
    step_equity(idea, bar(5, 330, 331, 324, 325, 1, day=date(2026, 9, 30), span=15), 15, prev, PARAMS)
    text = render(idea, idea.events[0])
    assert "Flash Trade (POSITIONAL 0-10 days, NOT intraday)" in text   # 2026-10-07 review item 4 label and "₹357.15" in text


def test_review_reports_excursions_and_avoidable_failure_flags():
    from orchestrator.ideas.review import review_idea
    # This test is about the review, not exit management: the fixed-ladder lifecycle (trailing off).
    PARAMS = {**globals()["PARAMS"], "exits": {**(globals()["PARAMS"].get("exits") or {}), "trailing": {"mode": "off"}}}
    idea = option_idea()
    bars = [bar(20, 52, 58, 50, 57, 1), bar(21, 57, 59, 43, 47, 1), bar(22, 47, 47, 41, 43, 1),
            bar(23, 43, 70, 43, 69, 1)]
    for b in bars[:3]:
        step_option(idea, b, 5, PARAMS)
    from dataclasses import asdict
    payload = asdict(idea)
    payload["entry_at"] = idea.entry_at.isoformat()
    payload["events"] = [{"type": e.type, "at": e.at.isoformat(), "price": e.price, "detail": e.detail}
                         for e in idea.events]
    review = review_idea(payload, bars, 5)
    assert review["outcome"] == "STOP_HIT" and review["max_favourable_excursion_pct"] == 15.69
    assert review["max_adverse_excursion_pct"] == -17.65
    assert any(f.startswith("STOPPED_BY_WICK") for f in review["flags"])
    assert any(f.startswith("TARGET_REACHED_AFTER_EXIT") for f in review["flags"])
    winner = option_idea()
    win_bars = [bar(20, 52, 58, 47, 57, 1), bar(21, 57, 90, 56, 88, 1)]
    for b in win_bars:
        step_option(winner, b, 5, PARAMS)
    payload = asdict(winner)
    payload["entry_at"] = winner.entry_at.isoformat()
    payload["events"] = [{"type": e.type, "at": e.at.isoformat(), "price": e.price, "detail": e.detail}
                         for e in winner.events]
    won = review_idea(payload, win_bars, 5)
    assert won["outcome"] == "TARGET_3_HIT" and won["max_favourable_excursion_pct"] == 41.18
    assert won["max_adverse_excursion_pct"] == -7.84


def test_inbox_is_idempotent_and_test_items_never_forward(tmp_path: Path):
    live = Inbox(tmp_path / "live.db")
    live.initialize()
    item = dict(event_id="e1", source="IDEAS", category="STOCK_IDEA", title="t", message="m", payload={"a": 1})
    assert live.accept(**item)["status"] == "PENDING_APPROVAL"
    assert live.accept(**item)["event_id"] == "e1"
    with pytest.raises(ValueError):
        live.accept(**{**item, "payload": {"a": 2}})
    approved = live.decide("e1", True)
    assert approved["status"] == "APPROVED" and "forward_status" not in approved   # T-1183
    with pytest.raises(ValueError):
        live.decide("e1", False)
    test = Inbox(tmp_path / "replay.db", test=True)
    test.initialize()
    test.accept(**item)
    assert test.decide("e1", True)["status"] == "APPROVED"


def test_test_mode_switch(tmp_path: Path, monkeypatch):
    from orchestrator import test_mode

    class Closed:
        def current_session(self, now):
            from orchestrator.session import MarketSession
            return MarketSession.CLOSED

    class Live(Closed):
        def current_session(self, now):
            from orchestrator.session import MarketSession
            return MarketSession.ACTIVE

    settings = tmp_path / "settings.yaml"
    settings.write_text("test_mode:\n  enabled: true\n", encoding="utf-8")
    assert test_mode.status(path=settings, session_engine=Closed())["active"] is True
    assert test_mode.status(path=settings, session_engine=Live())["reason"] == "MARKET_SESSION_LIVE"
    monkeypatch.setenv("MIA_TEST_MODE", "0")
    assert test_mode.status(path=settings, session_engine=Closed())["reason"] == "FORCED_OFF_BY_ENVIRONMENT"
    monkeypatch.delenv("MIA_TEST_MODE")
    settings.write_text("test_mode:\n  enabled: false\n", encoding="utf-8")
    assert test_mode.status(path=settings, session_engine=Closed())["active"] is False


def test_horizon_labels_say_intraday_or_positional():   # 2026-10-07 desk review item 4 (labels only)
    from orchestrator.ideas.lifecycle import HORIZONS
    # user 8 Oct 2026: carry allowed (D-001 note): the option horizon names the overnight risk instead of forbidding carry
    assert "carried overnight" in HORIZONS["OPTION"] and "no overnight carry" not in HORIZONS["OPTION"]
    assert all("POSITIONAL" in HORIZONS[k] and "NOT intraday" in HORIZONS[k] for k in ("FLASH", "SHORT_TERM"))
    assert "expiry week" not in HORIZONS["OPTION"]


def test_ft53_no_new_stock_trigger_after_the_15_00_bar():
    """FT-53 (user decision 9 Oct 2026): a break on a bar closing after 15:00 IST waits for the next session."""
    from datetime import datetime, timedelta
    from orchestrator.ideas import equity
    from orchestrator.ideas.series import IST, Bar
    import yaml
    from pathlib import Path
    params = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "ideas.yaml").read_text(encoding="utf-8"))
    assert params["equity"]["last_trigger_ist"] == "CM_CAS.close"   # T-873 / T-874: the sourced 15:15 (CAS era)
    ctx = type("C", (), {"atr": 10.0, "volume_ratio": 2.0, "avg_volume20": None})()
    setup = type("S", (), {"side": "BUY", "trigger": 100.0, "family": "PULLBACK", "context": ctx})()
    day = datetime(2026, 10, 9, 9, 15, tzinfo=IST)
    quiet = [Bar(day + timedelta(minutes=15 * i), 95, 96, 94, 95, 1000) for i in range(24)]   # 09:15 .. 14:45 opens
    late = Bar(datetime(2026, 10, 9, 15, 15, tzinfo=IST), 99, 103, 99, 102, 1000)              # closes 15:30
    assert equity.find_trigger(setup, quiet + [late], params, 15) is None
    early = Bar(datetime(2026, 10, 9, 14, 45, tzinfo=IST), 99, 103, 99, 102, 1000)             # closes 15:00: allowed
    assert equity.find_trigger(setup, quiet[:22] + [early], params, 15) is not None
