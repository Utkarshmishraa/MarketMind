"""T-2756: a monthly NSE F&O list and a survivors-only liquidity universe for 1 Oct 2025 to 13 Oct 2026. On fixture files and
a fixed clock; no market data, no Kite, no orders."""
from __future__ import annotations

import gzip
import json
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest.core import FO_LIST_MONTHLY, STORED_DAILY_SURVIVORS, certify, data, engine, stats, stored_universe
from backtest.tools import cm_bhavcopy as cm
from backtest.tools import fo_monthly_list as tool

COLUMNS = ["TradDt", "FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp"]


def _bhavcopy(folder: Path, day: str, stocks: list[str], index: str = "NIFTY") -> Path:
    rows = [",".join(COLUMNS), f"{day},IDO,{index},{day},100,CE"]
    rows += [f"{day},{'STF' if k % 2 else 'STO'},{s},{day},100,CE" for k, s in enumerate(stocks)]
    path = folder / f"BhavCopy_NSE_FO_0_0_0_{day.replace('-', '')}_F_0000.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(path.name[:-4], "\n".join(rows) + "\n")
    return path


def list_without_history(path: Path) -> Path:
    """T-3455: the list file without its dated history, so engine.fo_member reads the dated lists (the path of a file built before the
    history existed). These sparse monthly fixture files leave every join and exit bracketed in the history (no answer there)."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.pop("history", None)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.fixture
def listed(tmp_path, monkeypatch):
    """Three monthly files through the real tool: JOINER joins with the Nov list, EXITED leaves with the Dec list."""
    folder = tmp_path / "inbox"
    folder.mkdir()
    _bhavcopy(folder, "2025-10-01", ["EXITED", "STAYS", "TATAMOTORS"])
    _bhavcopy(folder, "2025-11-03", ["EXITED", "JOINER", "STAYS", "TMPV"])
    _bhavcopy(folder, "2025-12-01", ["JOINER", "STAYS", "TMPV"])
    out = tmp_path / "fo_list_monthly.json"
    assert tool.main(["--dir", str(folder), "--out", str(out)]) == 0
    monkeypatch.setattr(data, "_FO_LISTS", {})
    return list_without_history(out)


def _ctx(out: Path | None, snapshots=None, until="2026-10-13", missing="exclude"):
    spec = {"missing_history": missing, "index_since": {"NIFTY": {"from": "2001-06-04"}}}
    if out is not None:
        spec["monthly_list"] = {"file": str(out), "until": until}
    snapshots = snapshots or {}

    class Cache:
        def contracts(self, as_of=None):
            return snapshots if as_of is not None and as_of.date() >= date(2026, 10, 14) else {}

    return SimpleNamespace(model={"fo_membership": spec}, cache=Cache())


def test_the_tool_keeps_stock_symbols_only_with_its_source(listed):
    payload = json.loads(listed.read_text(encoding="utf-8"))
    assert payload["lists"]["2025-10-01"] == ["EXITED", "STAYS", "TATAMOTORS"]   # sorted, no index, no prices
    assert payload["basis"] == FO_LIST_MONTHLY and payload["retrieved"] == "2026-11-06"
    assert "nseindia.com" in payload["source"]["url"] and "month" in payload["label"]
    for source in payload["rule_sources"] + [r["source"] for r in payload["renames"]]:
        assert source["url"].startswith("https://") and source["title"] and source["retrieved"]


def test_a_file_that_is_not_a_clean_list_is_refused(tmp_path):
    with pytest.raises(ValueError, match="one trade date"):
        tool.stock_list([{"TradDt": "2025-10-01", "FinInstrmTp": "STF", "TckrSymb": "A"},
                         {"TradDt": "2025-10-02", "FinInstrmTp": "STF", "TckrSymb": "B"}])
    with pytest.raises(ValueError, match="not NSE symbols"):
        tool.stock_list([{"TradDt": "2025-10-01", "FinInstrmTp": "STF", "TckrSymb": "=cmd()"}])


def test_no_look_ahead_a_joiner_counts_only_from_the_list_that_shows_it(listed):
    ctx = _ctx(listed)
    assert engine.fo_member(ctx, "JOINER", date(2025, 10, 31)) == (False, FO_LIST_MONTHLY)   # the Nov list is not read yet
    assert engine.fo_member(ctx, "JOINER", date(2025, 11, 3)) == (True, FO_LIST_MONTHLY)
    assert engine.fo_member(ctx, "JOINER", date(2025, 11, 20)) == (True, FO_LIST_MONTHLY)


def test_an_exit_stays_until_the_next_list_says_otherwise(listed):
    ctx = _ctx(listed)
    assert engine.fo_member(ctx, "EXITED", date(2025, 11, 28)) == (True, FO_LIST_MONTHLY)    # the month-off the label states
    assert engine.fo_member(ctx, "EXITED", date(2025, 12, 1)) == (False, FO_LIST_MONTHLY)


def test_before_the_first_list_stays_not_evaluated(listed):
    assert engine.fo_member(_ctx(listed), "STAYS", date(2025, 9, 30)) == (None, None)
    assert engine.fo_member(_ctx(listed), "STAYS", date(2025, 10, 1)) == (True, FO_LIST_MONTHLY)


def test_after_the_lists_range_it_never_stands_in_for_a_missing_snapshot(listed):
    assert engine.fo_member(_ctx(listed, until="2025-12-31"), "STAYS", date(2026, 1, 1)) == (None, None)


def test_the_snapshot_wins_from_14_oct_2026(listed):
    ctx = _ctx(listed, snapshots={"STAYS": []})
    assert engine.fo_member(ctx, "STAYS", date(2026, 10, 14)) == (True, engine.FO_SNAPSHOT)
    assert engine.fo_member(ctx, "JOINER", date(2026, 10, 14)) == (False, engine.FO_SNAPSHOT)   # on the list, not in the snapshot
    assert engine.fo_member(ctx, "JOINER", date(2026, 10, 13)) == (True, FO_LIST_MONTHLY)


def test_a_renamed_stock_is_a_member_under_todays_name_on_older_lists(listed):
    assert engine.fo_member(_ctx(listed), "TMPV", date(2025, 10, 10)) == (True, FO_LIST_MONTHLY)   # NSE/FAOP/70882
    assert engine.fo_member(_ctx(listed), "TATAMOTORS", date(2025, 10, 10)) == (False, FO_LIST_MONTHLY)


def test_an_unreadable_list_fails_closed(tmp_path):
    assert engine.fo_member(_ctx(tmp_path / "missing.json"), "STAYS", date(2025, 11, 3)) == (None, None)


def test_the_committed_list_is_the_config_files_list_with_its_citations():
    from backtest.core import load_config
    spec = engine.modelled_settings(load_config())["fo_membership"]["monthly_list"]
    assert spec["until"] == "2026-10-13"
    fo_list = data.fo_monthly_list(spec)
    # T-3524 / T-3562: every daily NSE F&O file from 1 Jun 2016, a list kept only on a day whose stocks changed
    assert fo_list.days[0] == date(2016, 6, 1) and len(fo_list.days) == 108
    assert fo_list.in_force(date(2016, 5, 31)) is None
    assert "RELIANCE" in fo_list.in_force(date(2026, 1, 15)) and "NIFTY" not in fo_list.in_force(date(2026, 1, 15))
    assert "LTM" in fo_list.in_force(date(2025, 10, 1)) and "LTIM" not in fo_list.in_force(date(2025, 10, 1))
    assert "ICICILIFE" in fo_list.in_force(date(2025, 10, 1))
    # the daily files date SWIGGY's entry to 31 Dec 2025 (the monthly sample could only say "by 1 Jan 2026")
    assert "SWIGGY" not in fo_list.in_force(date(2025, 12, 30)) and "SWIGGY" in fo_list.in_force(date(2025, 12, 31))


def test_a_list_member_that_left_the_catalogue_is_counted_not_dropped(listed, monkeypatch):
    today = SimpleNamespace(contracts=lambda as_of=None: {} if as_of else {"STAYS": [], "TMPV": [], "JOINER": []},
                            _paths=lambda kind, symbol: [])   # EXITED: no bars held (T-3127: its real reason)
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), model=_ctx(listed, until="2025-11-04").model, cache=today)
    monkeypatch.setattr(data, "Sessions", lambda: SimpleNamespace(   # T-3806: the span rule lives in data.fo_list_span
        between=lambda a, b: [date(2025, 10, 1), date(2025, 11, 3), date(2025, 11, 4)]))
    gaps: dict = {}
    engine.record_unreplayed_fo_members(ctx, ["STAYS", "TMPV", "JOINER"], gaps)
    rows = {r["symbol"]: r for r in gaps.values()}
    assert set(rows) == {"EXITED"} and rows["EXITED"]["sessions"] == 3
    assert rows["EXITED"]["reason_code"] == engine.FO_MEMBER_NO_BARS


# ---- the stored-daily universe

def _bar(day: date, close: float = 100.0, volume: float = 600_000.0):     # Rs 6 crore a day
    return SimpleNamespace(session=day, close=close, volume=volume)


def _weekdays(start: date, n: int) -> list[date]:
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


CFG = {"from": "2025-10-01", "until": "2025-10-15", "lookback_days": 60, "file": "catalogue/stored_daily_universe.json.gz"}
DAYS = _weekdays(date(2025, 8, 18), 50)   # 18 Aug 2025 on, past the window's end


def _universe(bars: dict[str, list]) -> data.LiquidityUniverse:
    return data.LiquidityUniverse(stored_universe.build(bars.items(), CFG, 50, 5))


LIQUID = [_bar(d, 100.0, 600_000.0) for d in DAYS]                         # Rs 6 crore a day


def test_the_house_rule_as_of_each_open_from_earlier_sessions_only():
    # RAMP: Rs 1 crore a day, Rs 60 crore from 7 Oct: the mean is 3.95 crore after one big day and 6.9 after two
    ramp = [_bar(d, 100.0, 6_000_000.0 if d >= date(2025, 10, 7) else 100_000.0) for d in DAYS]
    u = _universe({"LIQUID": LIQUID, "RAMP": ramp, "CHEAP": [_bar(d, 40.0, 2_000_000.0) for d in DAYS],
                   "THIN": [_bar(d, 100.0, 100_000.0) for d in DAYS]})
    assert u.defined(date(2025, 10, 1)) and u.member("LIQUID", date(2025, 10, 1))
    assert not u.member("CHEAP", date(2025, 10, 1)) and not u.member("THIN", date(2025, 10, 15))
    # a day's own turnover never lifts the stock at that day's open: only earlier sessions count
    assert not u.member("RAMP", date(2025, 10, 7)) and not u.member("RAMP", date(2025, 10, 8))
    assert u.member("RAMP", date(2025, 10, 9))


def test_it_covers_only_its_range_and_never_reads_a_later_bar():
    u = _universe({"LIQUID": LIQUID})
    assert not u.defined(date(2025, 9, 30)) and not u.defined(date(2025, 10, 16))      # look-back days are not sessions
    assert u.days[-1] == date(2025, 10, 15)
    # a stock that only trades after the range changes nothing
    later = _universe({"LIQUID": LIQUID, "LATE": [_bar(d) for d in DAYS if d > date(2025, 10, 15)]})
    assert later.runs == u.runs and later.digest == u.digest


def test_the_file_is_rewritten_only_when_a_membership_changes(tmp_path):
    path = tmp_path / "catalogue" / "stored.json.gz"
    first = stored_universe.build([("LIQUID", LIQUID)], CFG, 50, 5)
    assert stored_universe.write_if_changed(first, path) is True
    stamp = path.stat().st_mtime_ns
    readjusted = stored_universe.build([("LIQUID", [_bar(b.session, 100.5, b.volume) for b in LIQUID])], CFG, 50, 5)
    assert stored_universe.write_if_changed(readjusted, path) is False and path.stat().st_mtime_ns == stamp
    changed = stored_universe.build([("LIQUID", LIQUID), ("MORE", LIQUID)], CFG, 50, 5)
    assert stored_universe.write_if_changed(changed, path) is True
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        assert json.load(handle)["basis"] == STORED_DAILY_SURVIVORS


def test_ensure_builds_from_the_held_daily_bars_and_a_read_only_root_fails_closed(tmp_path):
    cache = SimpleNamespace(root=tmp_path, daily=lambda s: LIQUID)
    ctx = SimpleNamespace(config={"engine": {"equity": {"stored_universe": CFG}}}, cache=cache,
                          params={"universe": {"min_price": 50, "min_avg_turnover_cr": 5}})
    assert "rebuilt" in stored_universe.ensure(ctx, ["LIQUID"])
    assert data.stored_universe(tmp_path, ctx.config).member("LIQUID", date(2025, 10, 1))
    assert "kept" in stored_universe.ensure(ctx, ["LIQUID"], only_if_missing=True)
    blocked = tmp_path / "file"
    blocked.write_text("x")
    ctx.cache = SimpleNamespace(root=blocked, daily=lambda s: LIQUID)
    assert "NOT written" in stored_universe.ensure(ctx, ["LIQUID"])


def _equity_ctx(monkeypatch, tmp_path, session_days, universe: dict, *, cm_universe=None, total_market=None):
    path = tmp_path / "catalogue" / "stored_daily_universe.json.gz"
    if universe:
        stored_universe.write_if_changed(stored_universe.build(universe.items(), CFG, 50, 5), path)
    bars = [SimpleNamespace(session=d, at=d, open=1, high=1, low=1, close=1, volume=1) for d in session_days]

    class Cache:
        root = tmp_path

        def bars(self, kind, symbol):
            return bars if kind == "15minute" else []

        def evening_bars(self, interval, symbol):
            return []

        def daily(self, symbol):
            return LIQUID

    eligible: list = []
    monkeypatch.setattr(engine, "intraday_bars", lambda cache, source, symbol, coarse=None: (bars, {}))
    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 1})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "by_session", lambda b: {x.session: [x] for x in b})
    monkeypatch.setattr(engine, "total_market_symbols", lambda root, config, as_of: list(total_market or []))
    monkeypatch.setattr(engine, "liquidity_universe", lambda root, config: cm_universe)
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    ideas_out: list = []

    def simulate(*a, eligible_sessions, allow_sell):
        eligible.append(eligible_sessions)
        return ideas_out.pop() if ideas_out else []

    monkeypatch.setattr(engine, "simulate_equity", simulate)
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={"engine": {"equity": {"stored_universe": CFG}}}, horizon=1, params={},
                          families={"BREAKOUT"}, members_memo={}, costs={}, labelling={},
                          equity={"source_interval": "15minute", "bar_minutes": 1, "universe": "total_market",
                                  "notional_rupees": 100000, "min_daily_sessions": 10})
    return ctx, eligible, ideas_out


def test_a_stored_universe_member_is_replayed_and_a_non_member_is_not(monkeypatch, tmp_path):
    days = [date(2025, 10, 1), date(2025, 10, 2)]
    ctx, eligible, _ = _equity_ctx(monkeypatch, tmp_path, days, {"LIQUID": LIQUID})
    gaps: dict = {}
    engine.equity_trades(ctx, "LIQUID", lambda s: None, [], gaps)
    assert eligible[-1] == set(days)
    engine.equity_trades(ctx, "OTHER", lambda s: None, [], gaps)
    assert eligible[-1] == set()
    assert not any(r["reason_code"] == engine.NO_POINT_IN_TIME_UNIVERSE for r in gaps.values())


def test_a_session_before_the_range_stays_not_evaluated(monkeypatch, tmp_path):
    days = [date(2025, 9, 30), date(2025, 10, 1)]
    ctx, eligible, _ = _equity_ctx(monkeypatch, tmp_path, days, {"LIQUID": LIQUID})
    gaps: dict = {}
    engine.equity_trades(ctx, "LIQUID", lambda s: None, [], gaps)
    assert eligible[-1] == {date(2025, 10, 1)}
    assert [(r["reason_code"], r["sessions"]) for r in gaps.values() if r["reason_code"] == engine.NO_POINT_IN_TIME_UNIVERSE] \
        == [(engine.NO_POINT_IN_TIME_UNIVERSE, 1)]


def test_a_member_without_replay_bars_is_counted_not_evaluated(monkeypatch, tmp_path):
    days = [date(2025, 10, 1)]                                                  # bars for one member session only
    ctx, eligible, _ = _equity_ctx(monkeypatch, tmp_path, days, {"LIQUID": LIQUID})
    gaps: dict = {}
    engine.equity_trades(ctx, "LIQUID", lambda s: None, [], gaps)
    held = [r for r in gaps.values() if r["reason_code"] == engine.NO_REPLAY_BARS]
    assert len(held) == 1 and held[0]["sessions"] == 10                         # 2-15 Oct 2025, weekdays
    monkeypatch.setattr(engine, "intraday_bars", lambda cache, source, symbol, coarse=None: ([], {}))
    none: dict = {}
    assert engine.equity_trades(ctx, "LIQUID", lambda s: None, [], none) == []
    assert [r["sessions"] for r in none.values() if r["reason_code"] == engine.NO_REPLAY_BARS] == [11]


def test_the_stronger_sources_win_over_the_stored_universe(monkeypatch, tmp_path):
    day = date(2025, 10, 1)
    ctx, eligible, _ = _equity_ctx(monkeypatch, tmp_path, [day], {"LIQUID": LIQUID}, total_market=["ELSE"])
    engine.equity_trades(ctx, "LIQUID", lambda s: None, [], {})
    assert eligible[-1] == set()                                                # snapshot says no
    cm_says = SimpleNamespace(defined=lambda d: True, member=lambda s, d: False)
    ctx, eligible, _ = _equity_ctx(monkeypatch, tmp_path, [day], {"LIQUID": LIQUID}, cm_universe=cm_says)
    engine.equity_trades(ctx, "LIQUID", lambda s: None, [], {})
    assert eligible[-1] == set()


def test_the_incremental_digest_changes_with_the_stocks_own_membership_only():
    a = _universe({"LIQUID": LIQUID})
    b = _universe({"LIQUID": LIQUID, "MORE": LIQUID})
    after = date(2099, 1, 1)
    assert a.as_of("MORE", after) != b.as_of("MORE", after)     # MORE's replay read a different universe: recomputed
    assert a.as_of("LIQUID", after) == b.as_of("LIQUID", after)  # the rebuild changed nothing LIQUID read: it resumes
    last_member_day = b.as_of("MORE", after)[1][-1]
    cut = date.fromisoformat(last_member_day)
    assert last_member_day not in b.as_of("MORE", cut)[1]       # a session at or after the resume point never counts


def test_the_cm_tool_and_the_stored_build_share_one_rule():
    assert cm.TURNOVER_SESSIONS == stored_universe.TURNOVER_SESSIONS
    assert cm.liquidity_runs is stored_universe.liquidity_runs


def test_a_stock_idea_open_across_a_past_special_session_closes_at_its_own_session_end():
    from ideas.ideas.simulate import session_close_at
    assert session_close_at(date(2025, 10, 21)).strftime("%H:%M") == "14:45"     # Muhurat, row states no official close
    assert session_close_at(date(2026, 2, 1)).strftime("%H:%M") == "15:30"       # Budget Sunday
    assert session_close_at(date(2025, 10, 20)).strftime("%H:%M") == "15:30"     # a regular day is unchanged
    assert session_close_at(date(2026, 11, 8)).strftime("%H:%M") == "15:35"      # a stated time wins


# ---- certification honesty

def _trade(session: str, basis=None, net=100.0) -> dict:
    return {"session": session, "family": "BREAKOUT", "side": "BUY", "layer": "EQUITY", "interval": "15minute",
            "market_regime": "TREND", "regime_key": "UP|LOW|WITH", "outcome": "T1", "net_rupees": net, "universe_basis": basis}


def test_certifying_rows_leave_out_only_the_survivors():
    rows = [_trade("2026-01-01", STORED_DAILY_SURVIVORS), _trade("2026-10-20", "NIFTY_TOTAL_MARKET_SNAPSHOT"), _trade("2026-01-02")]
    assert [t["session"] for t in stats.certifying_rows(rows)] == ["2026-10-20", "2026-01-02"]


def _certify(trades):
    library = {"families": {"BREAKOUT": {"status": "PUBLISHED_PRIOR", "class": "C"}},
               "classes": {"C": {"status": "PUBLISHED_PRIOR", "eligible_regimes": ["TREND"]}}}
    gate = {"min_trades": 1, "layers": {"EQUITY": "EQUITY|15minute"}}
    validation = {"split": {"holdout_fraction": 0.25, "calibration_sessions": []}, "minimum_sample": {"holdout_trades": 1},
                  "backtest_gate": {"fdr_q": 0.1}, "labelling": {"certify_exit": "t1_or_stop"}}
    return certify.certify(trades, gate, {}, validation, library, "v", lambda key: None)


def test_a_survivors_only_cell_never_reaches_the_holdout_and_is_no_trial():
    sessions = [d.isoformat() for d in _weekdays(date(2025, 10, 1), 60)]
    out = _certify([_trade(s, STORED_DAILY_SURVIVORS) for s in sessions])
    cell = out["cells"][0]
    assert cell["status"] == certify.SURVIVORS_ONLY and "certification" in cell["note"]
    assert out["records"] == [] and out["run_trials"] == 0


def test_a_mixed_cell_is_judged_without_its_survivor_trades():
    sessions = [d.isoformat() for d in _weekdays(date(2025, 10, 1), 60)]
    trades = [_trade(s, STORED_DAILY_SURVIVORS) for s in sessions] + [_trade(sessions[-1], "NIFTY_TOTAL_MARKET_SNAPSHOT")]
    cell = _certify(trades)["cells"][0]
    assert cell["survivors_excluded"] == 60 and cell["status"] != certify.CERTIFIED
    assert cell["development"]["n"] == 0                                        # the survivors did not fill development


def test_the_basis_counts_stand_apart():
    rows = [_trade("2026-01-01", STORED_DAILY_SURVIVORS), {"fo_membership_basis": FO_LIST_MONTHLY}, {"fo_membership_basis": FO_LIST_MONTHLY},
            {"session": "x"}]
    assert stats.evidence_basis_counts(rows) == {FO_LIST_MONTHLY: 2, STORED_DAILY_SURVIVORS: 1}


def test_the_words_beside_a_recent_only_figure_carry_the_label():
    from ideas.ideas.type_lifecycle import RECENT_ONLY, backtest_evidence, recent_words
    assert recent_words({"basis": None}) == ""
    assert recent_words({"basis": RECENT_ONLY, "evidence_basis": {"NFO_CATALOGUE_SNAPSHOT": 3}}) == " (recent sessions only)"
    words = recent_words({"basis": RECENT_ONLY, "evidence_basis": {FO_LIST_MONTHLY: 2_000, STORED_DAILY_SURVIVORS: 40}})
    assert "2,000 on a monthly F&O list" in words and "up to a month off" in words and "never certifies" in words
    row = {"family": "BREAKOUT", "side": "BUY", "basis": RECENT_ONLY, "trades": 42, "sessions": 40, "enough": True,
           "expectancy_rs": 5.0, "certification": "NOT_CERTIFIED", "evidence_basis": {STORED_DAILY_SURVIVORS: 40}}
    ev = backtest_evidence(("EQUITY", "BUY", "BREAKOUT"), [row])
    assert ev is None or (ev["evidence_basis"] == {STORED_DAILY_SURVIVORS: 40} and ev["certified"] is False)


def test_the_configured_range_ends_the_day_before_the_first_snapshots():
    from backtest.core import load_config
    config = load_config()
    spec = config["engine"]["equity"]["stored_universe"]
    assert (spec["from"], spec["until"]) == ("2025-10-01", "2026-10-13")
    assert engine.modelled_settings(config)["fo_membership"]["monthly_list"]["until"] == spec["until"]


def test_a_stored_survivor_trade_carries_its_label(monkeypatch, tmp_path):
    day = date(2025, 10, 1)
    ctx, _, ideas_out = _equity_ctx(monkeypatch, tmp_path, [day], {"LIQUID": LIQUID})
    at = datetime(2025, 10, 1, 10, 0, tzinfo=engine.IST)
    ideas_out.append([SimpleNamespace(family="BREAKOUT", targets=[110.0], opened_session=day, horizon="FLASH", entry=100.0,
                                      side="BUY", stop=95.0, entry_at=at)])
    monkeypatch.setattr(engine, "time_limit_sessions", lambda horizon, params: 1)
    monkeypatch.setattr(engine, "horizon_sessions", lambda sessions, session, span: [session])
    monkeypatch.setattr(engine, "bar_fill", lambda filled, window: {})
    monkeypatch.setattr(engine, "_horizon_fields", lambda window, span: {})
    monkeypatch.setattr(engine, "label_equity", lambda *a, **k: {
        "entry": 100.0, "slippage_rupees": 0, "outcome": "T1", "net_rupees": 1.0, "gross_rupees": 1.0, "cost_rupees": 0,
        "time_to_t1_minutes": 5, "ambiguous": False, "cost_basis": "x"})
    trades = engine.equity_trades(ctx, "LIQUID", lambda s: None, [], {})
    assert [t["universe_basis"] for t in trades] == [STORED_DAILY_SURVIVORS]
