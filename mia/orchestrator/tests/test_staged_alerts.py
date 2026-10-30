from datetime import date, datetime, time, timedelta

from orchestrator.ideas.messages import render
from orchestrator.ideas.options import Contract
from orchestrator.ideas.policy import apply_staged_budget
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.staged import index_levels, nice_premium, simulate_staged, staged_defaults
from orchestrator.tests.test_ideas_engine import PARAMS, ctx

DAY = date(2026, 9, 30)
PREV = ctx(session=date(2026, 9, 29), high=100.0, low=90.0, close=98.0, atr=4.0)
CONTRACTS = [Contract(f"X26OCT{k}CE", k, "X", date(2026, 10, 27), float(k), "CE", 100) for k in (95, 100, 105, 110)]


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def minute_bars(path: dict[str, float], start="09:15", end="15:29", volume=1000) -> list[Bar]:
    """Piecewise-constant closes from `path` (time → close); highs/lows hug the close."""
    bars, price, clock = [], None, at(start)
    while clock <= at(end):
        price = path.get(clock.astimezone(IST).strftime("%H:%M"), price)
        bars.append(Bar(clock, price, price + 0.02, price - 0.02, price, volume))
        clock += timedelta(minutes=1)
    return bars


def scenario(option_path: dict[str, float]) -> list:
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6})
    premium = minute_bars(option_path)
    params = {**staged_defaults(), "loss_filters": {"mode": "off"}}   # the lifecycle alone (T-1006 filters: own test)
    return simulate_staged("X", PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [], params)


def test_watch_idea_activation_and_ladder():
    ideas = scenario({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.6, "11:00": 7.5})
    idea = ideas[0]
    kinds = [(e.type, e.at.astimezone(IST).strftime("%H:%M"), e.price) for e in idea.events]
    assert kinds[0] == ("WATCHLIST", "09:56", 5.0)
    assert kinds[1][0] == "IDEA" and kinds[1][1] == "10:06" and kinds[1][2] == 5.1
    assert kinds[2] == ("ACTIVATED", "10:21", 5.1)
    assert idea.contract["strike"] == 105.0 and idea.contract["option_type"] == "CE"
    assert any(t.startswith("TARGET_1") for t, _, _ in kinds)
    text = render(idea, idea.events[1], test=True)
    assert "only if the premium trades above ₹5.10 (stop-limit: trigger ₹5.10, limit slightly above" in text and "Wait for ENTRY" in text   # T-363 wording; 2026-10-07 review item 2
    assert "(limit)" not in text and "LIMIT order" not in text and "Carrying overnight is your own choice" in text   # review items 2 and 4
    assert "RULE-MATCH (unproven)" in text and "Potential returns" not in text and "Education, not advice" in text


def test_untraded_idea_expires_at_cutoff():
    ideas = scenario({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6})
    assert [e.type for e in ideas[0].events] == ["WATCHLIST", "IDEA", "IDEA_EXPIRED"]
    assert ideas[0].events[-1].at == at("15:00")


def test_no_watch_without_a_held_break():
    spot = minute_bars({"09:15": 99.0, "10:00": 100.5, "10:05": 99.5, "10:20": 100.5, "10:30": 99.0})
    assert simulate_staged("X", PREV, spot, CONTRACTS, lambda c: [], staged_defaults()) == []


def test_watchlist_event_keeps_unknown_option_price_null():
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6})
    ideas = simulate_staged("X", PREV, spot, CONTRACTS, lambda c: [], staged_defaults())

    watchlist = next(event for event in ideas[0].events if event.type == "WATCHLIST")
    assert watchlist.price is None


def test_nice_premium_rounds_stop_down_beyond_the_minimum_risk_floor():
    entry = 49.99
    stop_floor = entry * (1 - 0.12)

    stop = nice_premium(stop_floor, round_down=True)

    assert stop <= stop_floor
    assert (entry - stop) / entry >= 0.12


def test_budget_spreads_windows_and_sectors():
    ideas = []
    for symbol in ("A", "B", "C"):
        for idea in scenario({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:20": 5.6}):
            idea.symbol = symbol
            ideas.append(idea)
    limited = {**PARAMS, "notifications": {**PARAMS["notifications"], "fno_count_limits": True}}   # the old limits
    apply_staged_budget(ideas, limited, {"A": "Auto", "B": "Auto", "C": "Banks"})
    notified = [i.symbol for i in ideas if i.events[0].event_id not in i.silent_events]
    assert notified == ["A"]


def test_index_plan_matches_published_levels():
    prev = ctx(high=22753.25, low=22569.65, close=22716.2, atr=208.63)
    opening = [Bar(at("09:15"), 22665, 22702, 22659.8, 22700, 0)]
    plan = index_levels("NIFTY", prev, opening, staged_defaults())
    assert plan["upside"] == [22807, 22853, 22941] and plan["bearish_below"] == 22659.8


def test_index_plan_names_the_ce_and_pe_to_watch():
    """User 5 Oct: the levels card did not say which CE or PE it referred to."""
    from orchestrator.ideas.messages import render_index_levels
    prev = ctx(high=22753.25, low=22569.65, close=22716.2, atr=208.63)
    opening = [Bar(at("09:15"), 22665, 22702, 22659.8, 22700, 0)]
    chain = [Contract(f"NIFTY26O06{k}{t}", k, "NIFTY", date(2026, 10, 6), float(k), t, 75)
             for k in (22500, 22600, 22700, 22800) for t in ("CE", "PE")]
    plan = index_levels("NIFTY", prev, opening, staged_defaults(), chain, date(2026, 9, 30))
    assert plan["contracts"]["CE"]["label"] == "NIFTY 6th w OCT 22700 CE"
    assert plan["contracts"]["PE"]["label"] == "NIFTY 6th w OCT 22700 PE"
    text = render_index_levels(plan, at("09:30"))
    assert "watch NIFTY 6th w OCT 22700 CE (lot 75)" in text and "watch NIFTY 6th w OCT 22700 PE" in text
    assert "contracts" not in index_levels("NIFTY", prev, opening, staged_defaults())
