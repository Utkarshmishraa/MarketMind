"""T-3011: the premium model's forward test in backtest.tools.iv_benchmark (--t3011 fit | score) on fixed data, fixed
clock, and the committed pre-registrations of T-3011, T-3014 and T-3017.

Before this change the study could not freeze a fit before its score sessions existed, read the score once, refuse a
copy that does not reach the last session, or price a drift per side. Each test fails on that tool.
"""
import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from backtest.core import engine, holdout_once
from backtest.tests.test_t2998_premium_model_study import CALLS, DAY, NEXT, SIGMA, _ctx, _market, _row
from backtest.tools import iv_benchmark as ib
from ideas.ideas.series import IST

STUDIES = Path(ib.__file__).resolve().parents[1] / "studies"
DIGEST = "test"


@pytest.fixture
def short_window(monkeypatch, tmp_path):
    """DAY is the fit part and NEXT the whole score window; a pre-registration of the test's own."""
    prereg = tmp_path / "prereg.json"
    prereg.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ib, "T3011_FIT_END", DAY)
    monkeypatch.setattr(ib, "T3011_SCORE_END", NEXT)
    monkeypatch.setattr(ib, "T3011_MIN_SESSIONS", 1)
    monkeypatch.setattr(ib, "t3011_sessions", lambda: [NEXT])
    return prereg, holdout_once.digest(prereg)


def test_the_real_calendar_ends_the_score_window_on_23_nov_not_the_24_nov_holiday():
    got = ib.t3011_sessions()
    assert len(got) == 13 and got[0] == date(2026, 11, 5) and got[-1] == date(2026, 11, 23)
    assert date(2026, 11, 8) in got and date(2026, 11, 10) not in got and date(2026, 11, 24) not in got


def test_the_tool_holds_the_digest_of_the_committed_preregistration():
    assert holdout_once.digest(ib.T3011_PREREG) == ib.T3011_DIGEST
    other = ib.T3011_PREREG.parent / "t3014_stock_option_slippage_preregistration.json"
    with pytest.raises(SystemExit, match="not the committed"):
        ib._prereg_checked(other)


def test_the_fit_is_frozen_once_and_drops_every_later_bar_first(short_window, tmp_path):
    prereg, digest = short_window
    # the market is at the model's IV on DAY and 1.5 x on NEXT: a term learnt from NEXT would be visible
    flat = {c: [b if b.session == DAY else s for b, s in zip(_market(c, 1.0), _market(c, 1.5))] for c in CALLS}
    got = ib.t3011_fit(_ctx(flat), tmp_path, prereg, digest)
    assert got["last_session_read"] == DAY.isoformat() and got["points"] == 35
    assert got["terms"]["SHORT_DATED"]["STOCK"]["d"]["14-29"] == pytest.approx(0.0, abs=1e-3)
    assert json.loads((tmp_path / ib.T3011_FIT_FILE).read_text(encoding="utf-8"))["terms"] == got["terms"]
    with pytest.raises(SystemExit, match="frozen once"):
        ib.t3011_fit(_ctx(flat), tmp_path, prereg, digest)


def test_the_drift_per_side_prices_each_side_with_its_own_term():
    params = {"INTRADAY_DRIFT_BY_SIDE": {"STOCK|CE": {"h": {"15": 0.0, "75": -0.1}}, "STOCK|PE": {"h": {}}}}
    vol = ib.candidate_vol("INTRADAY_DRIFT_BY_SIDE", params, 0.2, CALLS[2], DAY, "STOCK", "XYZ")
    open_at = datetime.combine(DAY, time(9, 15), IST)
    assert vol.at(open_at + timedelta(minutes=75))(1000.0) == pytest.approx(0.2 * math.exp(-0.1))
    put = engine.Contract("XYZPE", 9, "XYZ", CALLS[2].expiry, 1000.0, "PE", 100)
    assert ib.candidate_vol("INTRADAY_DRIFT_BY_SIDE", params, 0.2, put, DAY, "STOCK", "XYZ") == 0.2   # no term: the base
    assert "INTRADAY_DRIFT_BY_SIDE" in ib.fit_candidates([], DAY, ib.T3011_SET)[0]


def _score_setup(tmp_path, prereg, digest):
    options = {c: _market(c) for c in CALLS}
    ctx = _ctx(options)
    ib.t3011_fit(ctx, tmp_path, prereg, digest)
    otm = CALLS[-1]
    return ctx, [_row(ctx, options[otm], DAY, otm), _row(ctx, options[otm], NEXT, otm)]


def test_the_score_reads_the_window_once_with_the_rule_and_the_labels(short_window, tmp_path):
    prereg, digest = short_window
    ctx, rows = _score_setup(tmp_path, prereg, digest)
    got = ib.t3011_score(rows, ctx, tmp_path, prereg, digest)
    assert set(got["verdict"]) == set(ib.STUDY_SETS[ib.T3011_SET])
    side = got["verdict"][ib.T3011_EXPLORATORY]
    assert side["recommended"] is False and side["failed"][0].startswith("EXPLORATORY")   # never adoptable from this run
    assert "report_only" in got["verdict"][ib.T3011_CANDIDATE] and "report_only" not in side
    assert got["snapshot"]["refit_matches_frozen"] == dict.fromkeys(ib.T3011_FROZEN, True)
    # the only recorded ATM IV of NEXT comes from DAY: NEXT is priced on it; DAY has no earlier session: the fallback
    assert got["snapshot"]["level_source"] == {"FIT|LEVEL=VIX_FALLBACK": 35, "SCORE|LEVEL=PREV_ATM": 35}
    assert got["trades"]["groups"]["SCORE|LEVEL=PREV_ATM"]["n"] == 1
    assert (tmp_path / "t3011_score.txt").read_text(encoding="utf-8").startswith("T-3011 forward test")
    with pytest.raises(SystemExit, match="already spent"):
        ib.t3011_score(rows, ctx, tmp_path, prereg, digest)


def test_a_copy_short_of_the_last_session_is_refused_and_nothing_is_spent(short_window, tmp_path):
    prereg, digest = short_window
    ctx, rows = _score_setup(tmp_path, prereg, digest)
    with pytest.raises(SystemExit, match="no trade of the last score session"):
        ib.t3011_score(rows[:1], ctx, tmp_path, prereg, digest)
    assert not holdout_once.marker(prereg, tmp_path).exists()
    assert "no recorded option snapshot" in ib.t3011_refusal({DAY}, {NEXT})


def test_too_few_score_sessions_with_a_trade_are_refused(monkeypatch):
    days = [date(2026, 11, 5) + timedelta(days=i) for i in range(3)]
    monkeypatch.setattr(ib, "t3011_sessions", lambda: days)
    assert "only 2 score sessions" in ib.t3011_refusal(set(days), set(days[1:]))
    assert ib.t3011_refusal(set(days), set(days)) == "only 3 score sessions hold a trade, below 8"


def test_a_changed_base_model_or_a_missing_fit_is_refused(short_window, tmp_path):
    prereg, digest = short_window
    ctx, rows = _score_setup(tmp_path, prereg, digest)
    ctx.model = {**ctx.model, "iv_floor": 0.2}
    with pytest.raises(SystemExit, match="base model differs"):
        ib.t3011_score(rows, ctx, tmp_path, prereg, digest)
    with pytest.raises(SystemExit, match="run --t3011 fit first"):
        ib.t3011_score(rows, ctx, tmp_path / "empty", prereg, digest)


def test_the_gap_shrink_p_is_small_only_when_the_candidate_clearly_shrinks_the_gap():
    days = [f"d{i}" for i in range(10)]
    base = {d: [100.0 + i, 90.0] for i, d in enumerate(days)}
    assert ib.abs_gap_shrink_p(base, {d: [5.0, -5.0] for d in days}) < 0.01
    assert ib.abs_gap_shrink_p(base, base) == 1.0
    assert ib.abs_gap_shrink_p({}, {}) == 1.0


@pytest.mark.parametrize("name, ticket", [("t3011_premium_forward", "T-3011"), ("t3014_stock_option_slippage", "T-3014"),
                                          ("t3017_family_haircut", "T-3017")])
def test_every_preregistration_is_committed_with_its_trial_rows(name, ticket):
    from backtest import trial_ledger
    body = json.loads((STUDIES / f"{name}_preregistration.json").read_text(encoding="utf-8"))
    assert body["id"].startswith(ticket) and body["if_it_passes"].startswith("A ")
    assert "owner" in body["if_it_passes"]
    assert any(r.get("ticket") == ticket for r in trial_ledger.read_rows(trial_ledger.STUDY_REGISTER))


def test_the_haircut_preregistration_keeps_its_prior_out_of_the_evidence():
    body = json.loads((STUDIES / "t3017_family_haircut_preregistration.json").read_text(encoding="utf-8"))
    assert "excluded" in body["prior_not_evidence"]["rule"] and "on or after 2026-11-05" in body["data"]
    assert "VOID" in body["base"] and "lower_below_pool" in body["acceptance_bar"]


def test_the_command_line_fit_needs_no_trades_and_the_score_does(monkeypatch, tmp_path, capsys):
    got = {}
    monkeypatch.setattr(ib, "Cache", lambda root, config: None)
    monkeypatch.setattr(ib.engine, "Context", lambda config, cache: "ctx")
    monkeypatch.setattr(ib, "t3011_fit", lambda ctx, out: got.update(fit=out) or dict.fromkeys(
        ("fit_end", "last_session_read", "fit_points", "points"), 1))
    out = tmp_path / "study" / "t3011.json"
    assert ib.main(["--t3011", "fit", "--root", str(tmp_path), "--out", str(out)]) == 0
    assert got["fit"] == out.parent
    with pytest.raises(SystemExit):
        ib.main(["--t3011", "score", "--root", str(tmp_path), "--out", str(out)])
    capsys.readouterr()
