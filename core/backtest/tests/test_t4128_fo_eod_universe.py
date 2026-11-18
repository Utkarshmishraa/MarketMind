"""T-4128: the equity backtest universe of each session is that day's F&O-eligible set from the NSE F&O bhavcopy store
(stock futures listed that day), names since removed included; eligible names without candle data are counted."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from backtest.core import engine, fo_eligibility
from backtest.tools.fo_bhavcopy import SCHEMA
from shared.observability.sqlite_pool import pooled_connection

D1, D2, D3 = date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)
FILE = "catalogue/fo_eod_eligibility.json.gz"
EQUITY_CFG = {"universe": fo_eligibility.UNIVERSE, "fo_eligibility": {"file": FILE, "store": "fo_eod/fo_eod.sqlite3"}}


def _store(root, rows, days):
    path = root / "fo_eod" / "fo_eod.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with pooled_connection(path, busy_ms=5000, foreign_keys=False) as conn:
        conn.executescript(SCHEMA)
        for day in days:
            conn.execute("INSERT INTO fo_files VALUES (?, 'f', 'h', 'LEGACY', 1, 0, 0, 'now')", (day.isoformat(),))
        for day, symbol, instrument in rows:
            conn.execute("INSERT INTO fo_eod (trade_date, symbol, instrument, expiry, strike, option_type, close, "
                         "contracts, source_format) VALUES (?, ?, ?, '2024-01-25', ?, ?, 1, 1, 'LEGACY')",
                         (day.isoformat(), symbol, instrument, 0 if instrument == "FUTSTK" else 100,
                          "XX" if instrument == "FUTSTK" else "CE"))
        conn.commit()
    return path


ROWS = [(D1, "STAYS", "FUTSTK"), (D2, "STAYS", "FUTSTK"), (D3, "STAYS", "FUTSTK"),
        (D1, "REMOVED", "FUTSTK"),                                  # dropped from F&O after day 1
        (D1, "OPTONLY", "OPTSTK"), (D2, "OPTONLY", "OPTSTK"),       # options without stock futures: never eligible
        (D1, "OLDNAME", "FUTSTK"), (D2, "NEWNAME", "FUTSTK"),       # renamed by NSE circular
        (D2, "NOBARS", "FUTSTK")]


def _ctx(root, fo_list=None):
    return SimpleNamespace(config={"engine": {"equity": EQUITY_CFG}}, cache=SimpleNamespace(root=root),
                           model={}, history_from=D1, equity=dict(EQUITY_CFG))


def test_eligibility_is_the_days_own_stock_futures_set_with_removed_names_and_renames(tmp_path):
    _store(tmp_path, ROWS, [D1, D2, D3])
    days, pairs = fo_eligibility.read_store(tmp_path / "fo_eod" / "fo_eod.sqlite3")
    elig = fo_eligibility.FoEligibility(fo_eligibility.build(days, pairs, {"OLDNAME": "NEWNAME"}))
    assert elig.members(D1) == {"STAYS", "REMOVED", "NEWNAME"}       # today's list would not hold REMOVED
    assert elig.members(D2) == {"STAYS", "NEWNAME", "NOBARS"}
    assert elig.members(D3) == {"STAYS"}
    assert elig.defined(D1) and not elig.defined(date(2024, 1, 4))   # a day without a loaded file: not defined
    assert not elig.member("OPTONLY", D1)


def test_ensure_builds_once_keeps_an_unchanged_store_and_fails_closed_without_one(tmp_path):
    ctx = _ctx(tmp_path)
    assert "no fo_eod store" in fo_eligibility.ensure(ctx)
    assert fo_eligibility.universe(tmp_path, ctx.config) is None
    _store(tmp_path, ROWS, [D1, D2, D3])
    assert fo_eligibility.ensure(ctx).startswith("F&O eligibility: built, 5 stocks")
    assert fo_eligibility.ensure(ctx) == "F&O eligibility: kept (store unchanged)"
    got = fo_eligibility.universe(tmp_path, ctx.config)
    assert isinstance(got, fo_eligibility.FoEligibility) and got.member("REMOVED", D1)


def _equity(monkeypatch, tmp_path, session_days):
    bars = [SimpleNamespace(session=d, at=d, open=1, high=1, low=1, close=1, volume=1) for d in session_days]
    daily = [SimpleNamespace(session=d, close=1, volume=1) for d in [D1, D2, D3]]
    eligible: list = []
    monkeypatch.setattr(engine, "intraday_bars", lambda cache, source, symbol, coarse=None: (bars, {}))
    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 1})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "by_session", lambda b: {x.session: [x] for x in b})
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)

    def simulate(*a, eligible_sessions, allow_sell):
        eligible.append(eligible_sessions)
        return []

    monkeypatch.setattr(engine, "simulate_equity", simulate)
    cache = SimpleNamespace(root=tmp_path, daily=lambda symbol: daily)
    ctx = SimpleNamespace(history_from=D1, cache=cache, config={"engine": {"equity": EQUITY_CFG}}, model={},
                          params={}, families={"BREAKOUT"}, members_memo={}, costs={}, labelling={},
                          equity={**EQUITY_CFG, "source_interval": "15minute", "bar_minutes": 1,
                                  "notional_rupees": 100000, "min_daily_sessions": 1})
    fo_eligibility.ensure(ctx)
    return ctx, eligible


def test_each_session_replays_only_that_days_eligible_set(monkeypatch, tmp_path):
    _store(tmp_path, ROWS, [D1, D2])                                  # day 3 has no loaded file
    ctx, eligible = _equity(monkeypatch, tmp_path, [D1, D2, D3])
    gaps: dict = {}
    engine.equity_trades(ctx, "REMOVED", lambda s: None, [], gaps)
    assert eligible[-1] == {D1}                                       # old code: every session (today's list)
    engine.equity_trades(ctx, "STAYS", lambda s: None, [], gaps)
    assert eligible[-1] == {D1, D2}
    undefined = [r for r in gaps.values() if r["reason_code"] == engine.NO_POINT_IN_TIME_UNIVERSE]
    assert {r["symbol"] for r in undefined} == {"REMOVED", "STAYS"} and all(r["sessions"] == 1 for r in undefined)


def test_an_eligible_session_without_bars_is_counted_not_dropped(monkeypatch, tmp_path):
    _store(tmp_path, ROWS, [D1, D2, D3])
    ctx, _ = _equity(monkeypatch, tmp_path, [D1])                     # bars on day 1 only
    gaps: dict = {}
    engine.equity_trades(ctx, "STAYS", lambda s: None, [], gaps)
    held = [r for r in gaps.values() if r["reason_code"] == engine.NO_REPLAY_BARS]
    assert len(held) == 1 and held[0]["sessions"] == 2


def test_the_universe_lists_every_eligible_name_and_counts_those_without_candles(monkeypatch, tmp_path):
    _store(tmp_path, ROWS, [D1, D2, D3])
    ctx, _ = _equity(monkeypatch, tmp_path, [D1])
    monkeypatch.setattr(engine, "_has_daily", lambda cache, s: s != "NOBARS")
    stocks = engine.equity_universe(ctx)
    assert stocks == ["NEWNAME", "OLDNAME", "REMOVED", "STAYS"]       # no renames file in this ctx; no OPTONLY
    gaps: dict = {}
    counts = engine.record_fo_universe_excluded(ctx, stocks, gaps)
    assert counts["excluded_no_bars"] == 1 and counts["excluded"] == ["NOBARS"]
    assert counts["eligible"] == counts["replayed"] + 1 and counts["basis"] == fo_eligibility.FO_EOD_FUTURES
    assert [(r["symbol"], r["reason_code"], r["sessions"]) for r in gaps.values()] == [
        ("NOBARS", engine.NO_REPLAY_BARS, 1)]


def test_the_committed_config_selects_the_fo_eod_universe():
    from backtest.core import load_config
    equity = load_config()["engine"]["equity"]
    assert equity["universe"] == fo_eligibility.UNIVERSE and equity["fo_eligibility"]["file"] == FILE


def test_the_coverage_report_names_the_fo_eod_universe(tmp_path):
    from backtest.tools import coverage_report
    _store(tmp_path, ROWS, [D1, D2, D3])
    ctx = _ctx(tmp_path)
    fo_eligibility.ensure(ctx)
    got = coverage_report.point_in_time(tmp_path, ctx.config)["fo_eod_eligibility"]
    assert got["basis"] == fo_eligibility.FO_EOD_FUTURES and got["stocks"] == 5 and got["selected"] is True
    assert (got["first"], got["last"]) == ("2024-01-01", "2024-01-03")
