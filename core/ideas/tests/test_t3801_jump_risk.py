"""T-3801 (owner 17 Nov 2026: "jump risk ... page is empty"): the jump-risk job, its store, its read and the research
tabs' job status. Day bars are written and read through the real ideas day store (IdeaStore.upsert_daily_bars /
daily_bars), the run through the real store writer, on a fixed clock. Fails on the old code: no job, store or read
existed, and Research > Jump risk said only "Being built"."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

import numpy as np
import pytest

from ideas.clock import IST
from ideas.ideas.store import IdeaStore
from ideas.jump_risk import job as jjob
from ideas.jump_risk import router as jrouter
from ideas.jump_risk.store import JumpRiskStore
from ideas.research_job_status import job_status
from shared.contracts import scheduler_view
from shared.contracts.bar import Bar

NOW = datetime(2026, 11, 17, 16, 30, tzinfo=IST)
CFG = {"enabled": True, "window_sessions": 250, "min_returns": 120, "jump_k_sd": 4.0, "rv_sessions": 20,
       "model_fit_symbols": ["NIFTY"], "model_bootstrap": 4}
LAST = (date(2025, 9, 1) + timedelta(days=299)).isoformat()
SPLIT = {"RELIANCE": {(date(2025, 9, 1) + timedelta(days=150)).isoformat(): "NSE adjusted its F&O contracts that day"}}
FIRST = date(2025, 9, 1)


def series(n: int, seed: int, jump_at: int | None = None, gap: float = 0.92) -> list[Bar]:
    g = np.random.default_rng(seed)
    out, close = [], 100.0
    for i in range(n):
        open_ = close * (gap if i == jump_at else math.exp(g.normal(0, 0.002)))
        close = open_ * math.exp(g.normal(0, 0.008))
        at = datetime.combine(FIRST + timedelta(days=i), time(0, 0), IST)
        out.append(Bar(at, open_, max(open_, close), min(open_, close), close, 1000))
    return out


@pytest.fixture
def ideas_store(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    last = FIRST + timedelta(days=299)
    store.upsert_daily_bars("NIFTY_50", series(300, 1, jump_at=280))      # an index, one 8 % gap down
    store.upsert_daily_bars("RELIANCE", series(300, 2, jump_at=150, gap=0.97))
    store.upsert_daily_bars("TINY", series(60, 3)[:-1] + [series(300, 3)[-1]])   # an F&O stock with too few bars
    store.upsert_daily_bars("NOTFNO", series(300, 4))                      # stored but not an F&O name
    assert store.last_daily_session("NIFTY_50") == last
    import ideas.tomorrow_watchlist as tw
    monkeypatch.setattr(tw, "fno_names", lambda: {"RELIANCE", "TINY"})
    return store


def run_job(ideas_store, tmp_path) -> JumpRiskStore:
    out = JumpRiskStore(tmp_path / "jump_risk.sqlite3")
    result = jjob.run("2026-11-17", NOW, ideas_store, CFG, out, bars_of=lambda k: (ideas_store.daily_bars(k), "ideas day store"),
                      left_out_of=lambda sym, seg: SPLIT.get(sym, {}))
    assert result == {"state": "OK", "session": LAST, "names": 3, "measured": 2, "not_enough": 1}
    return out


def test_the_job_measures_each_index_and_fno_stock_and_stores_one_run(ideas_store, tmp_path):
    stored = run_job(ideas_store, tmp_path).latest()
    rows = {r["symbol"]: r for r in stored["rows"]}
    assert set(rows) == {"NIFTY", "RELIANCE", "TINY"}                     # NOTFNO left out, the index under its root
    assert rows["NIFTY"]["segment"] == "INDEX" and rows["RELIANCE"]["segment"] == "STOCK"
    assert rows["NIFTY"]["measured"]["worst_gap_on"] == (FIRST + timedelta(days=280)).isoformat()
    assert rows["TINY"]["measured"]["state"] == "NOT ENOUGH DATA"
    assert rows["NIFTY"]["model"]["label"] == "MODELLED" and rows["NIFTY"]["model"]["shown"] is False   # short sample
    assert rows["RELIANCE"]["model"] is None                                # fitted only where the review found it stable
    # the run is stamped with the session it measured, and says so when another was asked for
    assert stored["run"]["session"] == LAST and stored["run"]["settings"]["window_sessions"] == 250
    assert any("Asked for the session of 2026-11-17" in n for n in stored["run"]["notes"])
    assert not any("F&O list could not be read" in n for n in stored["run"]["notes"])
    # RELIANCE's 3 % step on a day NSE adjusted its contracts is left out of every figure, with the reason
    split_day = list(SPLIT["RELIANCE"])[0]
    assert rows["RELIANCE"]["measured"]["left_out"] == [{"day": split_day, "why": "NSE adjusted its F&O contracts that day"}]
    assert rows["RELIANCE"]["measured"]["worst_gap_on"] != split_day


def test_the_read_ranks_the_largest_jump_share_first_and_not_enough_data_last(ideas_store, tmp_path):
    out = run_job(ideas_store, tmp_path)
    body = jrouter.read(JumpRiskStore(out.path, read_only=True), {"job": "jump_risk"})
    assert body["state"] == "OK" and body["label"] == "INFORMATION ONLY"
    assert [r["symbol"] for r in body["rows"]] == ["NIFTY", "RELIANCE", "TINY"]
    assert body["job"]["name"] == "Jump-risk job" and "_" not in body["fills"]


def test_a_second_run_replaces_the_rows(ideas_store, tmp_path):
    out = run_job(ideas_store, tmp_path)
    out.put_run(session="2026-11-18", built_at=NOW.isoformat(), rows=[], settings={}, notes=[])
    assert out.latest()["rows"] == [] and out.latest()["run"]["session"] == "2026-11-18"


def test_no_store_or_no_run_is_an_honest_empty_state_with_the_job(tmp_path):
    status = {"job": "jump_risk", "last_session": None, "next_run_at": "2026-11-17T16:00+05:30"}
    missing = jrouter.read(JumpRiskStore(tmp_path / "x" / "jump_risk.sqlite3", read_only=True), status)
    assert missing["state"] == "EMPTY" and "has not run on this machine" in missing["reason"]
    assert missing["job"]["next_run_at"] == "2026-11-17T16:00+05:30"
    empty = JumpRiskStore(tmp_path / "e.sqlite3")
    with empty.connect():
        pass
    assert jrouter.read(JumpRiskStore(empty.path, read_only=True), status)["reason"] == "No jump-risk run is stored yet."


def test_an_unreadable_fno_list_measures_every_stored_name_and_says_so(ideas_store, tmp_path, monkeypatch):
    import ideas.tomorrow_watchlist as tw
    monkeypatch.setattr(tw, "fno_names", lambda: None)
    out = JumpRiskStore(tmp_path / "j.sqlite3")
    got = jjob.run(LAST, NOW, ideas_store, CFG, out, bars_of=lambda k: (ideas_store.daily_bars(k), "ideas day store"),
                   left_out_of=lambda sym, seg: {})
    assert got["names"] == 4 and any("F&O list could not be read" in n for n in out.latest()["run"]["notes"])


def test_split_days_come_from_nse_s_own_adjustment_record(monkeypatch):
    from backtest.core import nse_adjustments
    monkeypatch.setattr(nse_adjustments, "confirmed_days", lambda symbol: [date(2026, 3, 2)] if symbol == "ABC" else [])
    assert jjob.adjustment_days("ABC", "STOCK") == {"2026-03-02": jjob.SPLIT_WHY}
    assert jjob.adjustment_days("NIFTY", "INDEX") == {}


def test_the_job_with_no_stored_day_bars_stores_nothing(tmp_path):
    out = JumpRiskStore(tmp_path / "j.sqlite3")
    empty = IdeaStore(tmp_path / "i.sqlite3", "LIVE")
    empty.initialize()
    assert jjob.run("2026-11-17", NOW, empty, CFG, out) == {"state": "NO_BARS", "names": 0}
    assert not out.exists()


def test_the_config_needs_every_value(tmp_path):
    bad = tmp_path / "j.yaml"
    bad.write_text("jump_risk: {enabled: true, window_sessions: 500}\n", encoding="utf-8")
    with pytest.raises(jjob.ConfigError):
        jjob.load_config(bad)
    assert jjob.load_config()["model_fit_symbols"] == ["NIFTY"]


def test_index_keys_read_the_long_store_under_their_spot_name():
    assert jjob.long_name("NIFTY_50") == "NIFTY 50" and jjob.long_name("BANKNIFTY") == "NIFTY BANK"
    assert jjob.long_name("RELIANCE") == "RELIANCE"


class FakeView:
    def __init__(self, days, state_file):
        self.days, self.state_file = days, state_file

    def day_state(self, d):
        return self.days.get(d, {}).get("trading_day")

    def hold(self, d):
        row = self.days.get(d)
        return (time(8, 15), time(16, 0)) if row and row.get("trading_day") else None


def test_job_status_says_when_it_last_ran_and_when_it_runs_next(tmp_path):
    today, tomorrow = NOW.date(), NOW.date() + timedelta(days=1)
    view = FakeView({today: {"trading_day": True}, tomorrow: {"trading_day": True}}, tmp_path / "state.json")
    state = {"jobs": {"jump_risk": {"2026-11-16": {"status": "SUCCESS", "finished_at": "2026-11-16T11:00:00+00:00",
                                                   "result": "Jump risk 2026-11-16: 3 names"}}}}
    got = job_status("jump_risk", NOW, read_view=lambda now: view, load_state=lambda p: state)
    assert (got["last_session"], got["last_status"], got["last_result"]) == ("2026-11-16", "SUCCESS", "Jump risk 2026-11-16: 3 names")
    assert got["next_run_at"] == f"{tomorrow.isoformat()}T16:00+05:30"     # today's 16:00 start has passed at 16:30
    early = job_status("jump_risk", NOW.replace(hour=9), read_view=lambda now: view, load_state=lambda p: state)
    assert early["next_run_at"] == f"{today.isoformat()}T16:00+05:30"
    never = job_status("other", NOW, read_view=lambda now: view, load_state=lambda p: state)
    assert never["last_session"] is None


def test_job_status_without_a_scheduler_view_still_answers(tmp_path, monkeypatch):
    def no_view(now):
        raise scheduler_view.SchedulerViewError("NO_VIEW")
    monkeypatch.setattr(scheduler_view, "state_path", lambda config=None: tmp_path / "state.json")
    got = job_status("jump_risk", NOW, read_view=no_view, load_state=lambda p: {"jobs": {}})
    assert got["next_run_at"] is None and got["last_session"] is None
