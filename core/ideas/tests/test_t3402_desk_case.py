"""T-3402 (owner 12 Nov 2026, 20:10: "clicking a desk card is not showing any details of the stock: why it was fired,
what levels to watch"): every live Desk row carries its case (ideas/desk_view_case.py): why it fired (the rule and the
trigger in plain words), the levels to watch (entry, stop, targets, the trigger and the invalidation on the underlying)
and its chart, for every row kind: a My strategy option idea, a watch-list options-lane idea, a stock setup, a paper
trial, an approved idea waiting, an index level, a watch-list pick today, the next session's pick and a provisional one.

Fails on the old code: no row carried a case (ideas/desk_view_case.py did not exist); the page showed a pick's one word
("CE, bullish") and nothing on why an idea fired or where it is invalidated on the underlying.
Every value is SIMULATED (shaped on the 12 Nov live records); no Kite, no network, no orders."""
from __future__ import annotations

import copy

from ideas import desk_view, desk_view_case
from ideas.tests.test_t3266_desk_view import CODE, idea, monitor_result, strings
import pytest

@pytest.fixture(autouse=True)
def _holding_config(monkeypatch):
    """The mechanics of the holds, on the file as it was while they were on (the shipped one lifts them, owner 11 Dec 2026)."""
    from pathlib import Path
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(Path(__file__).parent / "fixtures" / "family_standing_holds.yaml"))

OPTION_MINE = {"stop": 960.9, "targets": [1368.6, 1470.55, 1639.7], "underlying_invalidation": 28570.19,
               "my_strategy": {"name": "DEMA 10/20 cross, 15 min breakdown", "family": "MY_DEMA_10_20_15_BREAKDOWN"},
               "option_lane": {"source_words": "My strategy", "level": None, "bar_close_at": "2026-11-12T15:00:00+05:30",
                               "audit": {"scenario": {"name": "Range (the live sideways rule)"}}}}
OPTION_WATCH = {"stop": 89.1, "targets": [126.9, 140.0], "underlying_invalidation": 2930.5,
                "option_lane": {"source_words": "Watchlist", "level": 2962.3, "bar_close_at": "2026-11-12T12:15:00+05:30",
                                "audit": {"scenario": {"name": "Bullish trend continuation (the live uptrend rule)"}}}}
STOCK = {"stop": 1047.25, "targets": [1108.15], "trigger_level": 1079.03,
         "reasons": ["20-session high 1,077.95 breakout", "volume 2.1x of 20-session average", "RSI 71",
                     "entry = close of the trigger bar 1,081.10; trigger level 1,079.03"],
         "confirmation": {"entry_trigger": "Entry trigger: entry at 1081.1 on the 13:00 bar (breakout)",
                          "summary": "2 of 4 groups confirm (Direction, Volatility)"}}


def _idea(eid, sym, detail, *, kind="OPTION", option_type="CE", price=120.5, **extra):
    item = idea(eid, sym, "10:15", kind=kind, **extra)
    item["payload"]["detail"] = copy.deepcopy(detail)
    item["payload"]["price"] = price
    if kind == "OPTION":
        item["payload"]["contract"].update({"option_type": option_type, "exchange": "NFO", "strike": 28000.0,
                                            "expiry": "2026-11-23"})
    return item


def _body(items, watch=None):
    queue = {"items": items, "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": []}
    return desk_view.build(monitor_result(queue=queue), {"version": "m1"}, watch=watch)


def _case(body, key):
    return next(r for r in body["rows"] if r["key"] == key)["case"]


def _levels(case):
    return {lv["key"]: lv for lv in case["levels"]}


def test_my_strategy_option_idea_says_its_rule_trigger_and_underlying_invalidation():
    case = _case(_body([_idea("M1", "POWERINDIA", OPTION_MINE, option_type="PE", price=1164.75)]), "idea:M1")
    assert case["why"][0] == "Rule: My strategy · DEMA 10/20 cross, 15 min breakdown"
    assert case["why"][1] == "Trigger: the 15:00 candle close of POWERINDIA"
    lv = _levels(case)
    assert [lv[k]["value"] for k in ("entry", "stop", "t1", "t2", "t3")] == ["1,164.75", "960.90", "1,368.60", "1,470.55", "1,639.70"]
    assert lv["stop"]["sub"] == "premium"
    # a PE buy needs POWERINDIA down: it is cancelled above its invalidation
    assert lv["invalidation"]["name"] == "Invalidation (POWERINDIA)" and lv["invalidation"]["value"] == "28,570.19"
    assert lv["invalidation"]["sub"] == "POWERINDIA above this cancels the setup"
    assert case["chart"]["symbol"] == "POWERINDIA" and case["chart"]["optionType"] == "PE"
    assert case["chart"]["at"] == "2026-11-09T10:15:00+05:30" and case["chart"]["stop"] == 960.9


def test_watch_list_option_idea_names_the_level_its_candle_closed_past():
    case = _case(_body([_idea("W1", "ENRIN", OPTION_WATCH, price=108.0)]), "idea:W1")
    assert case["why"][:2] == ["Rule: Watchlist · Bullish trend continuation (the live uptrend rule)",
                               "Trigger: ENRIN closed above 2,962.30 on the 12:15 candle"]
    lv = _levels(case)
    assert lv["trigger"]["value"] == "2,962.30" and lv["trigger"]["name"] == "Trigger (ENRIN)"
    assert lv["invalidation"]["sub"] == "ENRIN below this cancels the setup"


def test_stock_setup_says_its_breakout_trigger_and_confirmations():
    case = _case(_body([_idea("S1", "SBIN", STOCK, kind="EQUITY", price=1081.1)]), "idea:S1")
    assert case["why"] == ["Rule: 20-session high 1,077.95 breakout",
                           "Trigger: entry at 1081.1 on the 13:00 bar (breakout); trigger level 1,079.03",
                           "volume 2.1x of 20-session average", "RSI 71",
                           "Confirmations: 2 of 4 groups confirm (Direction, Volatility)"]
    lv = _levels(case)
    assert [lv[k]["value"] for k in ("entry", "stop", "t1", "trigger")] == ["1,081.10", "1,047.25", "1,108.15", "1,079.03"]
    assert "invalidation" not in lv and lv["entry"]["sub"] == ""   # a stock's stop is on the stock itself
    assert case["chart"]["symbol"] == "SBIN" and case["chart"]["contract"] is None


def test_paper_trial_and_watch_ideas_carry_the_same_case():
    paper = _idea("P1", "GRASIM", OPTION_MINE, option_type="PE", action="WATCH",
                  paper_only={"reason": "Paper trial: the family is not certified yet"})
    row = next(r for r in _body([paper])["rows"] if r["key"] == "idea:P1")
    assert row["status"] == "Paper" and row["case"]["why"][0].startswith("Rule: My strategy")
    assert _levels(row["case"])["invalidation"]["value"] == "28,570.19"


def test_index_levels_and_watch_list_picks_say_what_they_alert_on():
    live = {"session_today": True, "picks": {"KALYANKJIL": {"call": "CE, bullish", "price": 705.0, "grade": "Not tested",
                                                             "triggers": [{"level": 717.0, "side": "CE", "state": "open"}]}}}
    body = _body([], watch={"levels": {"NIFTY": (25384.8, 25142.95)}, "live": live})
    nifty = _case(body, "level:NIFTY")
    # T-4171: the index by its card's own name (was the raw root: 'a MIDCPNIFTY candle' under 'Midcap NIFTY')
    assert nifty["why"][0] == "A call (CE) alert can fire when a NIFTY 50 candle closes above 25,384.80, the last session's high, unless NIFTY trends down."
    assert [lv["value"] for lv in nifty["levels"]] == ["25,384.80", "25,142.95"] and nifty["chart"] == {"symbol": "NIFTY"}
    pick = _case(body, "pick:KALYANKJIL")
    assert pick["why"] == ["Setup: CE, bullish", "KALYANKJIL closing above 717.00 is paper only: no CE alert.",
                           desk_view_case.UNTESTED_LINE]
    assert _levels(pick)["level1"]["value"] == "717.00" and _levels(pick)["now"]["value"] == "705.00"


def test_next_session_and_provisional_picks_carry_their_case():
    live = {"state": "WAITING", "target_session": "2026-11-13", "picks": {"PAYTM": {"call": "PE, bearish", "grade": "B",
                                                                                     "triggers": [{"level": 1210.0}]}},
            "next": {"title": "Provisional for Fri", "overnight": "Overnight gap risk",
                     "picks": {"DLF": {"call": "CE, bullish", "hold": "Hold 2 days", "triggers": [{"level": 770.0}]}}}}
    body = _body([], watch={"levels": {}, "live": live})
    nxt = _case(body, "pick:PAYTM")
    assert nxt["why"][1] == "PAYTM closing below 1,210.00 is paper only: no PE alert." and "Waits for Fri 13 Nov open" in nxt["why"]
    prov = _case(body, "next:DLF")
    assert "Hold 2 days" in prov["why"] and "Overnight gap risk" in prov["why"]
    assert _levels(prov)["level1"]["name"] == "CE above"


def test_approved_waiting_idea_has_a_case_and_no_case_word_is_an_internal_code():
    body = _body([_idea("M1", "POWERINDIA", OPTION_MINE, option_type="PE"), _idea("S1", "SBIN", STOCK, kind="EQUITY")])
    waiting = _case(body, "waiting:L1")
    assert waiting["why"] and waiting["chart"] == {"symbol": "HDFCBANK"}
    cases = [r["case"] for r in body["rows"] if "case" in r]
    assert len(cases) == len([r for r in body["rows"] if r["kind"] in ("idea", "waiting", "level", "pick")])
    assert not [s for s in strings(cases) if CODE.search(s)]
