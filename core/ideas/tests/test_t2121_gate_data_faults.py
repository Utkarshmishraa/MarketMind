"""T-2121 (P0, funnel review 28 Oct 2026, docs/reviews/2026-10-28-idea-blocking-funnel.md): about 300 of the 680
backtest HOLD verdicts of 15-28 Oct were data faults, not evidence (227 CONFIG_VERSION_MISMATCH, 70 NO_CACHE, 70
VIX_UNAVAILABLE).

Root causes (live verdicts 15-28 Oct, read through the front door):
- VIX_UNAVAILABLE (all on 15 Oct, the gate's first day): India VIX was read ONLY from the backtest's own Kite cache,
  which held no VIX yet, and a read error was swallowed into an empty list. A missing or unreadable VIX now names its
  source and why. T-3591: the nightly writer reads the backtest's own Kite cache, which the night's fetch fills (the
  idea-store fallback ran in the ideas process and is gone with it).
- NO_CACHE (15 Oct) / NO_COMPLETE_RUN (16 Oct): the gate ran before its first nightly build; CONFIG_VERSION_MISMATCH
  (22, 23, 26 Oct): fingerprinted code released after the night build or inside the session (a version change is a
  full replay, refused 08:15-15:45). Both remain possible, so every verdict now says whether it rests on a figure, on
  no evidence, or on a data fault (``evidence_state`` / ``data_faults``).

Synthetic bars and cells only (SIMULATED test data); nothing reaches Kite or any network, nothing places orders.
"""
from backtest.core import live_verdict
from ideas.ideas import backtest_gate
from shared.contracts.bar import Bar
from ideas.tests import verdict_file
from ideas.tests.test_backtest_gate import (DECISION, bundle, daily, gate_root, good_cell,  # noqa: F401
                                                   idea, live_store, published_families, regime, verdict)
from ideas.tests.verdict_file import Bars


def _vix_closes():
    return [Bar(b.ts, 12.0, 12.5, 11.5, 30.0 - n * 0.06, 0) for n, b in enumerate(daily(100, 0))]


class _UnreadableVix(Bars):
    def daily(self, symbol):
        if symbol == "INDIA VIX":
            raise OSError("SIMULATED unreadable cache")
        return super().daily(symbol)


def test_a_vix_the_backtest_cache_lacks_is_unavailable_with_its_source_named(tmp_path, gate_root):
    """T-3591: the night reads India VIX from the backtest's own Kite cache (the series the cells were built on, filled
    by the night's fetch); none there is VIX_UNAVAILABLE naming that source, a data fault, never a pass."""
    store = live_store(tmp_path / "live.sqlite3", vix=[])
    v = store.save_ideas([idea()])[0]["payload"]["backtest_gate"]
    detail = next(r["detail"] for r in v["reasons"] if r["code"] == "VIX_UNAVAILABLE")
    assert f"{live_verdict.VIX_SOURCE}: no bars" in detail
    assert v["evidence_state"] == backtest_gate.DATA_FAULT and "VIX_UNAVAILABLE" in v["data_faults"]


def test_an_unreadable_vix_cache_is_stated_never_swallowed(tmp_path, gate_root, monkeypatch):
    store = live_store(tmp_path / "live.sqlite3", verdicts=False)
    monkeypatch.setattr(verdict_file, "Bars", _UnreadableVix)
    verdict_file.publish(DECISION, store=store)
    v = store.save_ideas([idea()])[0]["payload"]["backtest_gate"]
    detail = next(r["detail"] for r in v["reasons"] if r["code"] == "VIX_UNAVAILABLE")
    assert f"{live_verdict.VIX_SOURCE}: unreadable (OSError)" in detail
    assert v["evidence_state"] == backtest_gate.DATA_FAULT and "VIX_UNAVAILABLE" in v["data_faults"]


def test_the_backtest_cache_is_the_vix_source(tmp_path, gate_root):
    store = live_store(tmp_path / "live.sqlite3")
    v = store.save_ideas([idea()])[0]["payload"]["backtest_gate"]
    assert v["regime"]["vix_source"] == live_verdict.VIX_SOURCE
    assert v["verdict"] == "ELIGIBLE" and v["evidence_state"] == backtest_gate.FIGURE


def test_every_verdict_says_whether_it_rests_on_a_figure_no_evidence_or_a_data_fault():
    assert verdict()["evidence_state"] == backtest_gate.FIGURE and verdict()["data_faults"] == []
    for bun, reg, code in ((bundle(status="NO_CACHE", run=None), regime(), "NO_CACHE"),
                           (bundle(run=None), regime(), "NO_COMPLETE_RUN"),
                           (bundle(run={"run_id": "r1", "config_version": "OLD"}), regime(), "CONFIG_VERSION_MISMATCH"),
                           (bundle(own=None), regime(market_vol="UNAVAILABLE", codes=["VIX_UNAVAILABLE"]),
                            "VIX_UNAVAILABLE")):
        v = verdict(reg=reg, bun=bun)
        assert v["evidence_state"] == backtest_gate.DATA_FAULT and code in v["data_faults"], (code, v["reasons"])
        assert v.get("expectancy") is None
    no_cell = verdict(bun=bundle(own=None))
    assert no_cell["evidence_state"] == backtest_gate.NO_EVIDENCE and no_cell["data_faults"] == []
    negative = verdict(bun=bundle(own=good_cell(expectancy=-10.0)))
    assert negative["evidence_state"] == backtest_gate.FIGURE
    error = backtest_gate.error_verdict({"kind": "OPTION"}, {"event_id": "e"}, RuntimeError("x"))
    assert error["evidence_state"] == backtest_gate.DATA_FAULT and error["data_faults"] == ["EVALUATION_ERROR"]


# ── T-2121 labels: a data-fault verdict says "Backtest not available", never a strategy result ───────────────────
# Live 29 Oct (Desk monitor, 18:37 IST): 112 of 112 verdicts were DATA_FAULT (cache built for the previous build), yet
# 97 held cards read "Backtest loses: -Rs 634/lot after costs" (the previous build's figure) and the advisory line of a
# new card read "no figure yet (INTRADAY_BREAKOUT is UNPROVEN ...)". The cards below copy those live shapes (SIMULATED).

import pytest  # noqa: E402

from ideas.ideas import desk_action, plain_facts  # noqa: E402
from ideas.tests.test_t2111_desk_action import take_card  # noqa: E402

OLDER = {"config_version": "b7a6a1a128cc", "as_of": "2026-10-28", "label": "previous build b7a6a1a128cc (as of 2026-10-28)",
         "expectancy": -634.02, "n": 114, "t1_rate": 0.386, "break_even_t1_rate": 0.5377, "stressed_expectancy": -810.25}
MISMATCH = {"verdict": "HOLD", "code": "UNPROVEN_FAMILY", "expectancy": None, "config_version": "20a15a3c6553",
            "reason": "INTRADAY_BREAKOUT is UNPROVEN (class S5_ORB); previous build ...",
            "reasons": [{"code": "UNPROVEN_FAMILY", "detail": "INTRADAY_BREAKOUT is UNPROVEN (class S5_ORB)"},
                        {"code": "CONFIG_VERSION_MISMATCH", "detail": "cache b7a6a1a128cc vs live 20a15a3c6553"}],
            "evidence_state": "DATA_FAULT", "data_faults": ["CONFIG_VERSION_MISMATCH"], "older_version": dict(OLDER)}
OLD_HOLD = {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "mode": "enforce_negative",
            "figures": {k: v for k, v in OLDER.items() if k != "label"},
            "older_version": {"config_version": "b7a6a1a128cc", "as_of": "2026-10-28", "label": OLDER["label"]},
            "reason": "backtest expectancy after costs -634 rupees per lot is negative (n 114); previous build ..."}
STALE_WORDS = "the backtest results were built for an older code version (the previous build's results stay in use, labelled; they are rebuilt by hand or at the next scheduled slot)"


@pytest.fixture(autouse=True)
def _paper_switch_off(monkeypatch):
    monkeypatch.delenv("OPTION_PAPER_ONLY", raising=False)


def _held_card():
    card = take_card(status="HELD_BACKTEST", payload__backtest_gate=dict(MISMATCH))
    card["payload"]["backtest_hold"] = dict(OLD_HOLD)
    return card


def test_a_card_held_on_a_previous_builds_figure_says_not_available_never_loses():
    """Old code: "Backtest loses: -Rs 634/lot after costs", as if the running code had measured it."""
    out = desk_action.verdict(_held_card(), "held")
    assert out["desk_action"] == "WATCH"
    reason = out["watch_reason"]
    assert reason.startswith(f"Backtest not available: {STALE_WORDS}") and "loses" not in reason
    assert "previous build b7a6a1a128cc (as of 2026-10-28): −₹634 / lot after costs, 114 past trades" in reason
    assert reason.endswith("not a result of the running code)")


def test_the_advisory_line_of_a_data_fault_card_names_the_fault_not_the_first_strategy_reason():
    """Old code: "Backtest: no figure yet (INTRADAY_BREAKOUT is UNPROVEN ...)"; the fault was not named."""
    out = desk_action.verdict(take_card(payload__backtest_gate=dict(MISMATCH)), "items")
    assert out["desk_action"] == "TAKE"                       # D-011: advisory, never a block
    line = out["backtest_advisory"]
    assert line["tone"] == "warn" and "UNPROVEN" not in line["text"]
    assert line["text"] == (f"Backtest not available: {STALE_WORDS} (previous build b7a6a1a128cc (as of 2026-10-28): "
                            "−₹634 / lot after costs, 114 past trades; not a result of the running code)"
                            " — advisory, not a block")


@pytest.mark.parametrize("code", sorted(backtest_gate.DATA_FAULT_CODES))
def test_every_data_fault_has_plain_words_and_never_passes(code):
    """Old code: 10 of the 17 fault codes (18 since T-2270) had no plain words, so the card showed the raw code or another reason."""
    assert backtest_gate.FAULT_TEXT.get(code), code
    gate = {"verdict": "HOLD", "code": "UNPROVEN_FAMILY",
            "reasons": [{"code": "UNPROVEN_FAMILY", "detail": "x"}, {"code": code, "detail": "y"}],
            "older_version": {**OLDER, "expectancy": 900.0}}   # even a positive older figure releases nothing
    passes, words = desk_action.backtest_figure(take_card(payload__backtest_gate=gate))
    assert passes is False and words.startswith(f"Backtest not available: {backtest_gate.FAULT_TEXT[code]}")
    assert code not in words


def test_no_evidence_is_not_a_data_fault_and_a_figure_with_a_faulty_input_carries_a_note():
    no_cell = {"verdict": "HOLD", "code": "UNPROVEN_FAMILY", "evidence_state": "NO_EVIDENCE", "data_faults": [],
               "reasons": [{"code": "UNPROVEN_FAMILY", "detail": "x"}, {"code": "NO_CELL", "detail": "no cell"}]}
    line = desk_action.verdict(take_card(payload__backtest_gate=no_cell), "items")["backtest_advisory"]
    assert line["text"] == ("Backtest: no past evidence (no regime-matched backtest cell (own or peer))"
                            " — advisory, not a block")
    stale = {"verdict": "HOLD", "code": "REGIME_STALE", "expectancy": 120.0, "data_faults": ["REGIME_STALE"]}
    line = desk_action.verdict(take_card(payload__backtest_gate=stale), "items")["backtest_advisory"]
    assert line["tone"] == "good" and f"data note: {backtest_gate.FAULT_TEXT['REGIME_STALE']}" in line["text"]


def test_the_held_card_facts_say_not_available_in_amber_for_a_previous_builds_figure():
    """Old code: RED "Backtest: this setup lost money - 114 past trades, -Rs 634 each on average"."""
    line = backtest_gate.hold_plain_line(OLD_HOLD)
    assert line.startswith("Backtest not available:") and "lost money" not in line
    answer = plain_facts.q_made_money({"payload": {"backtest_hold": dict(OLD_HOLD)}}, {})
    assert answer["colour"] == plain_facts.AMBER and answer["answer_text"] == line
    current = {**OLD_HOLD, "older_version": None}
    assert backtest_gate.hold_plain_line(current).startswith("Backtest: this setup lost money - 114 past trades")


# ── T-2270: a symbol's OWN stale daily bars are not NIFTY's stale bars ────────────────────────────────────────────

def _regime_for(nifty_end, own_end):
    from backtest.selection import load_config as selection_config
    from ideas.tests.test_backtest_gate import DECISION, LIBRARY
    return live_verdict.regime_for(DECISION, daily(20000, -5, end=nifty_end), _vix_closes(), daily(500, -1, end=own_end),
                                    "PE", selection_config(), LIBRARY, "INTRADAY_BREAKDOWN")


def test_a_symbols_own_stale_daily_bars_get_their_own_code_and_words_never_a_pass():
    """Old code: own bars ending a session early raised REGIME_STALE, so the card blamed the market (NIFTY) regime."""
    from datetime import date
    fresh, early = date(2026, 9, 30), date(2026, 9, 29)
    assert _regime_for(fresh, fresh)["codes"] == []
    own = _regime_for(fresh, early)
    assert own["codes"] == ["OWN_BARS_STALE"], own["codes"]
    assert _regime_for(early, fresh)["codes"] == ["REGIME_STALE"]           # the NIFTY case is unchanged
    assert set(_regime_for(early, early)["codes"]) == {"REGIME_STALE", "OWN_BARS_STALE"}
    v = verdict(reg=regime(codes=own["codes"]))
    assert v["verdict"] != "ELIGIBLE" and "OWN_BARS_STALE" in v["data_faults"]   # fail-closed
    gate = {**v, "expectancy": None}
    passes, words = desk_action.backtest_figure(take_card(payload__backtest_gate=gate))
    assert passes is False
    assert words.startswith("Backtest not available: this symbol's own daily prices are out of date"), words
    assert "NIFTY" not in words and "market cell" not in words and "OWN_BARS_STALE" not in words
