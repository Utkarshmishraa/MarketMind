"""Owner 9 Dec 2026 ("too many ideas, most hit the stop; fewer, better"): only a family with an edge raises a live idea, a daily cap
of live ideas, and the tightened lane settings. Fixed inputs, no clock, no network. Fails on the code before: no edge_hold, no
LaneDeps.edge_gate, no notifications.max_live_per_day, sideways and downtrend alerted, 15 minutes to the close."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from ideas import family_standing as fs
from ideas.ideas import policy
from ideas.ideas.option_lane import fire, qualify, record, runner, watch
from ideas.tests.test_index_expansion_lane import _at, _deps, store  # noqa: F401
from shared.contracts.ideas_params import load_params

AT = _at(10, 35, 2)


# -- the one rule ----------------------------------------------------------------------------------------------------------
def test_a_graded_edge_may_be_live_and_an_ungraded_family_is_held():
    cfg = fs.Config()
    assert fs.edge_hold(cfg, "MY_INDEX_BREAKOUT_EMA_45", "Small edge") is None
    assert fs.edge_hold(cfg, "MY_X", "Proven") is None
    assert fs.edge_hold(cfg, "STAGED_BREAKOUT", "Not graded") == fs.NO_EDGE_WORDS
    assert fs.edge_hold(cfg, "MY_X", "No edge yet") == fs.NO_EDGE_WORDS
    assert fs.edge_hold(cfg, "BREAKOUT", "") == fs.NO_EDGE_WORDS


def test_an_owner_listed_family_may_be_live_and_the_switch_lifts_the_rule():
    assert fs.edge_hold(fs.Config(edge_families={"FOO": "measured"}), "FOO", "Not graded") is None
    assert fs.edge_hold(fs.Config(edge_on=False), "FOO", "Not graded") is None


def test_an_unreadable_config_holds_every_family(tmp_path):
    cfg = fs.load(tmp_path / "missing.yaml")
    assert cfg.problems and fs.edge_hold(cfg, "MY_X", "Proven") is not None


def test_a_file_without_the_block_holds_by_default(tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("schema_version: 1\n", encoding="utf-8")
    assert fs.edge_hold(fs.load(path), "MY_X", "Not graded") == fs.NO_EDGE_WORDS


def test_the_shipped_file_lets_only_a_proven_or_listed_family_alert():
    cfg = fs.load()
    assert not cfg.problems and cfg.edge_on and cfg.edge_grades == {"Proven"} and cfg.edge_families == {}
    assert cfg.edge_symbols == {}   # no symbol-only listing since the study of 11 Dec 2026 (no edge on options)


# -- the idea engine: edge rule and the daily cap -------------------------------------------------------------------------
def _idea(n, family="BREAKOUT", kind="EQUITY", score=1.0):
    return SimpleNamespace(entry_at=datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc) + timedelta(minutes=n), score=score, symbol=f"S{n:02d}",
                           opened_session="2026-12-09", family=family, kind=kind, side="BUY", notify=True, silent_reasons={})


def test_the_engine_raises_at_most_the_daily_cap_and_says_why():
    params = load_params()
    cap = params["notifications"]["max_live_per_day"] = 10   # the cap itself; none is shipped (owner 11 Dec 2026)
    ideas = [_idea(i) for i in range(cap + 4)]
    policy.apply_notification_budget(ideas, params)
    assert [i.notify for i in ideas] == [True] * cap + [False] * 4
    assert ideas[-1].silent_reasons["*"]["reason"] == "daily_live_limit" and "limit of 10 live ideas" in ideas[-1].silent_reasons["*"]["why"]


def test_the_engine_holds_a_family_without_an_edge_and_it_takes_no_slot():
    params = load_params()
    ideas = [_idea(0, family="PULLBACK"), _idea(1, family="GRADED")]
    gate = lambda family, grade: None if family == "GRADED" else fs.NO_EDGE_WORDS   # noqa: E731
    policy.apply_notification_budget(ideas, params, gate)
    assert ideas[0].notify is False and ideas[0].silent_reasons["*"]["reason"] == "no_edge"
    assert ideas[1].notify is True


def test_a_bad_cap_is_an_error_not_no_cap():
    params = {"notifications": {"max_live_per_day": 0}}
    with pytest.raises(ValueError):
        policy.live_cap_per_day(params)


# -- the options lane ------------------------------------------------------------------------------------------------------
def _result(results):
    (result,) = [r for r in results if r.source == watch.INDEX_EXPANSION]
    return result


def test_the_lane_turns_a_family_without_an_edge_to_paper(store):
    deps = _deps(store, AT, {}, mode=watch.ALERT_MODE)
    deps.edge_gate = lambda family, grade: fs.NO_EDGE_WORDS
    result = _result(asyncio.run(runner.run_bar_close(AT, deps)))
    assert result.state == record.PAPER
    assert record.StoreRecorder(store).alerted(AT.date()) == 0


def test_the_lane_still_alerts_a_family_with_an_edge(store):
    deps = _deps(store, AT, {}, mode=watch.ALERT_MODE)
    deps.edge_gate = lambda family, grade: None
    assert _result(asyncio.run(runner.run_bar_close(AT, deps))).state == record.ALERTED


# -- the shipped settings --------------------------------------------------------------------------------------------------
def test_the_shipped_lane_settings_carry_no_count_limit():
    params = load_params()
    lane = params["option_lane"]
    s = qualify.settings(params)
    assert all(s["by_regime"][r] is not None for r in ("uptrend", "sideways", "downtrend"))   # owner 9 Dec 2026: no alert is blocked for backtest reasons; the edge gate decides
    assert s["max_alerts_per_session"] is None and params["notifications"]["max_live_per_day"] is None
    assert lane["min_minutes_left"] == 15
    assert "sideways" in qualify.OFF_WORDS


def test_a_screen_gets_the_plain_reason_a_family_is_held_to_paper():
    cfg = fs.Config()
    marks = {"MY_LOST": {"source": fs.OWNER}, "MY_DEMOTED": {"source": fs.AUTO}}
    assert fs.paper_reason(cfg, marks, "MY_LOST", "Proven") == fs.PAPER_WORDS[fs.OWNER]
    assert fs.paper_reason(cfg, marks, "MY_DEMOTED", "Small edge") == fs.PAPER_WORDS[fs.AUTO]
    assert fs.paper_reason(cfg, marks, "MY_OTHER", "No edge yet") == fs.NO_EDGE_WORDS
    assert fs.paper_reason(cfg, marks, "MY_OTHER", "Small edge") is None


def test_a_setup_that_lost_on_the_option_is_never_live():
    """Owner 11 Dec 2026: a good grade of the index move does not outweigh a loss on the option itself."""
    from ideas import family_standing as fs
    losing = ("MY_INDEX_BREAKOUT_EMA_45", "MY_OTHER_INDEX_BREAKDOWN_DEMA_45")
    for family in losing:
        assert fs.option_result(family) < 0
        assert fs.edge_gate(family, "Small edge") == fs.OPTION_LOSS_WORDS
        assert fs.paper_reason(fs.load(), {}, family, "Proven") == fs.OPTION_LOSS_WORDS
    assert fs.option_result("MY_BANKNIFTY_BREAKDOWN_DEMA_15") > 0
    assert fs.option_result("INTRADAY_BREAKOUT") is None


@pytest.fixture()
def staged_on_indexes(tmp_path, monkeypatch):
    """A symbol-only listing, as the mechanics' own config (none is shipped)."""
    path = tmp_path / "standing.yaml"
    path.write_text("live_edge:\n  enabled: true\n  grades: [Proven]\n  families:\n    - family: STAGED_BREAKOUT\n"
                    "      symbols: [NIFTY, BANKNIFTY, SENSEX]\n      basis: test\n", encoding="utf-8")
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(path))


def test_a_screen_promises_no_level_alert_with_no_family_listed():
    from ideas import family_standing as fs
    assert not fs.level_alerts("NIFTY", "CE") and not fs.level_alerts("ITC", "CE")


def test_a_screen_promises_a_level_alert_only_where_one_can_come(staged_on_indexes):
    from ideas import family_standing as fs
    assert fs.level_alerts("NIFTY", "CE") and fs.level_alerts("SENSEX", "CE")
    assert not fs.level_alerts("NIFTY", "PE") and not fs.level_alerts("MIDCPNIFTY", "CE") and not fs.level_alerts("ITC", "CE")


def test_a_family_cleared_on_some_symbols_is_live_there_only(staged_on_indexes):
    """A family listed for some symbols alerts there only; the others stay paper."""
    from types import SimpleNamespace as NS
    from ideas import family_standing as fs
    from ideas.ideas.option_lane import paper
    ds = [NS(state="ALERTED", trigger=NS(family="STAGED_BREAKOUT", grade="", root=s)) for s in ("NIFTY", "RELIANCE", "MIDCPNIFTY")]
    assert paper.without_edge(ds, fs.edge_gate) == {("STAGED_BREAKOUT", "RELIANCE"), ("STAGED_BREAKOUT", "MIDCPNIFTY")}
    assert fs.edge_gate("STAGED_BREAKOUT", "") == fs.NO_EDGE_WORDS


def test_a_condition_setup_is_live_only_in_the_market_it_was_measured_in():
    """Owner 11 Dec 2026: what works in a market condition may alert in that condition; unknown stays on paper."""
    cfg = fs.load()
    assert set(cfg.edge_markets) == {"MY_LATE_DAY_INDEX_CALLS", "MY_BANKNIFTY_BREAKDOWN_DEMA_15", "MY_INDEX_EMA_9_20_45_BREAKOUT"}
    assert fs.edge_hold(cfg, "MY_LATE_DAY_INDEX_CALLS", "Small edge", market="up") is None
    assert "only in a market" in fs.edge_hold(cfg, "MY_LATE_DAY_INDEX_CALLS", "Small edge", market="down")
    assert fs.edge_hold(cfg, "MY_INDEX_EMA_9_20_45_BREAKOUT", "Small edge", market="down") is None
    assert "only in a market" in fs.edge_hold(cfg, "MY_INDEX_EMA_9_20_45_BREAKOUT", "Small edge", market="up")
    # the option loss still wins over a condition listing
    assert fs.edge_hold(cfg, "MY_LATE_DAY_INDEX_CALLS", "Small edge", -0.1, market="up") == fs.OPTION_LOSS_WORDS


def test_an_unreadable_market_keeps_a_condition_setup_on_paper(monkeypatch):
    monkeypatch.setattr(fs, "market_today", lambda today=None: None)
    assert "not known" in fs.edge_hold(fs.load(), "MY_LATE_DAY_INDEX_CALLS", "Small edge")

