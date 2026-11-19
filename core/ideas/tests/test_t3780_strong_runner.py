"""T-3780 (owner 7 Nov 2026: "capture big runners and never filter a strong runner off the watchlist: flag it"): a name
whose day move is in the day's top 5 % of the ranked names stays on Tomorrow's watchlist with a labelled flag, whatever
would have removed it (the top_n cap, the market's side in "drop" mode, no listing reason scored).

Old behaviour: the cap and the market filter cut a strong runner like any other name; it was simply not on the list.
Fixed SIMULATED day bars (test_t2771 fixtures), the real session calendar; no Kite."""
from __future__ import annotations

from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_read as twr
from ideas.tests.test_t2771_tomorrow_watchlist import FLAT, MOVER, NIFTY, PARAMS, SESSION, _bars

# 18 fillers that moved a little (each its own move, none a runner), two strong scorers and one runner: 22 ranked names
# with NIFTY, so the top 5 % is floor(22 x 0.05) = 1 name: the runner
FILLERS = {f"F{i:02d}": _bars(FLAT, last=(100.0, 101.0, 99.0, 100.0 + 0.01 * (i + 1), 1_000_000.0)) for i in range(18)}
RUNNER_DOWN = _bars(FLAT, last=(100.0, 100.5, 91.5, 92.0, 1_000_000.0))   # down 8 %, closed off the low


def _universe(**extra):
    return {**FILLERS, "MOVER": MOVER, "MOVER2": MOVER, "NIFTY_50": NIFTY, **extra}


def test_strong_runners_are_the_days_top_moves_and_none_in_a_handful():
    moves = tw.day_moves(_universe(RUNNER=RUNNER_DOWN), SESSION)
    assert len(moves) == 22 and tw.strong_runners(moves) == {"RUNNER"}
    assert tw.strong_runners({"A": 9.0, "B": 1.0, "C": -0.5}) == set()   # 5 % of three names is no name
    assert tw.strong_runners({"A": 0.0, **{f"Z{i}": 0.0 for i in range(30)}}) == set()   # nothing moved: no runner


def test_a_runner_cut_by_the_cap_stays_on_the_list_flagged():
    cfg = tw.Settings(top_n=2)
    out = tw.rank(_universe(RUNNER=RUNNER_DOWN), SESSION, events_by_name={}, params=PARAMS, cfg=cfg, market_mode=None)
    names = [p["symbol"] for p in out["picks"]]
    assert names[:2] == ["MOVER", "MOVER2"] and names[2] == "RUNNER"   # the list's own picks keep their places
    runner = out["picks"][2]
    assert runner["rank"] == 3 and runner["strong_runner"]["filtered_by"] == "outside the top 2"
    assert runner["strong_runner"]["move_pct"] == -8.0
    assert "strong runner: down 8.0% today, in the top 5% of the day's moves; kept on the list although outside the top 2" \
        in runner["reasons"]
    assert twr.plain_pick(runner)["runner"] == ("Strong runner: down 8.0% today, top 5% of the day's moves; "
                                                "kept although outside the top 2")
    assert all("strong_runner" not in p for p in out["picks"][:2])


def test_a_runner_the_list_kept_anyway_is_flagged_with_no_filter():
    out = tw.rank(_universe(RUNNER=RUNNER_DOWN), SESSION, events_by_name={}, params=PARAMS, cfg=tw.Settings(top_n=12),
                  market_mode=None)
    runner = next(p for p in out["picks"] if p["symbol"] == "RUNNER")
    assert runner["strong_runner"]["filtered_by"] is None
    assert twr.plain_pick(runner)["runner"] == "Strong runner: down 8.0% today, top 5% of the day's moves"


def test_a_runner_against_the_market_is_not_dropped():
    up = _bars([24000.0] * 30, last=(24000.0, 24250.0, 23990.0, 24240.0, 1.0))   # NIFTY up 1 %: a market with a side
    out = tw.rank(_universe(RUNNER=RUNNER_DOWN, NIFTY_50=up), SESSION, events_by_name={}, params=PARAMS,
                  cfg=tw.Settings(top_n=12), market_mode="drop")
    runner = next(p for p in out["picks"] if p["symbol"] == "RUNNER")
    assert runner["against_market"] and runner["strong_runner"]["filtered_by"] == "against the market's side today"


def test_without_a_cut_runner_the_lists_own_picks_are_unchanged():
    cfg = tw.Settings(top_n=2)
    out = tw.rank(_universe(), SESSION, events_by_name={}, params=PARAMS, cfg=cfg, market_mode=None)
    # the day's top mover (MOVER, +4 %, ties by key) is already on the list: flagged, nothing added
    assert [p["symbol"] for p in out["picks"]] == ["MOVER", "MOVER2"]
    assert out["picks"][0]["strong_runner"]["filtered_by"] is None and "strong_runner" not in out["picks"][1]
    assert twr.plain_pick(out["picks"][1])["runner"] == ""


def test_t4086_candidates_count_scored_names_not_an_unscored_runner_kept_by_the_flag(monkeypatch):
    """T-4086 (5): 'candidates' is the number of names that scored a listing reason. An unscored strong runner is kept on
    the list by its flag only (keep=True gives it a score-0 pick), so it is not a candidate: the old count included it.
    A runner's own move normally scores (it beats NIFTY), so its listing reasons are zeroed here to reach the case."""
    real = tw.score_close

    def unscored_runner(key, *a, **k):
        pick = real(key, *a, **k)
        if key == "RUNNER":
            pick["score"], pick["reasons"] = 0.0, []
        return pick

    base = tw.rank(_universe(), SESSION, events_by_name={}, params=PARAMS, cfg=tw.Settings(top_n=12), market_mode=None)
    monkeypatch.setattr(tw, "score_close", unscored_runner)
    out = tw.rank(_universe(RUNNER=RUNNER_DOWN), SESSION, events_by_name={}, params=PARAMS, cfg=tw.Settings(top_n=12),
                  market_mode=None)
    runner = next(p for p in out["picks"] if p["symbol"] == "RUNNER")
    assert runner["score"] <= 0 and runner["strong_runner"]["filtered_by"] == "no listing reason scored"
    assert out["candidates"] == base["candidates"]   # old: one more
    assert out["candidates"] == sum(1 for p in out["picks"] if p["score"] > 0)
