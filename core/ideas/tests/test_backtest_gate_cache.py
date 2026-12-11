"""T-225 Batch 1: strategy library, dated expiries, gzip cache, fetch plan, regime cells, as-of statistics, gate cache.

Synthetic bars only; nothing here reaches Kite or any network, and nothing gates a live idea (that is Batch 2).
"""
import asyncio
import copy
import json
import shutil
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

import shared.session
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.core import load_config
from backtest.core import data as bt_data
from backtest.core import engine, gate_store, stats
from backtest.selection import load_config as selection_config
from backtest.selection.regime import atr_percentile, own_trend_sign
from shared.contracts.daily_trend import before

CONFIG = load_config()
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def ist(*args):
    return datetime(*args, tzinfo=IST)


# ── library and config ───────────────────────────────────────────────────────────────────────────────────────

def test_strategy_library_has_evidence_status_and_maps_every_engine_family():
    library = gate_store.load_strategies()
    for name, spec in library["classes"].items():
        assert spec["status"] in gate_store.STATUSES, name
        assert spec["status"] == "UNPROVEN" or spec["evidence"], name
        assert "eligible_regimes" in spec
    families = library["families"]
    # T-3021/T-3070: the 44 EMA and trial families are paper-only research rows, outside the strategy library until the
    # owner-review path exists (ticketed), as tests/ops/architecture/test_t2990_one_family_registry.py NOT_GATED expects
    paper_only = {"INTRADAY_44EMA_PULLBACK", "TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30"}
    assert set(CONFIG["engine"]["families"]) - paper_only <= set(families)
    assert families["STAGED_BREAKOUT"]["status"] == families["STAGED_BREAKDOWN"]["status"] == "UNPROVEN"  # D2
    assert "S6_INTRADAY_MOMENTUM" not in library["classes"]                                                 # D-17 (user, 9 Oct 2026): removed
    assert families["INTRADAY_BREAKOUT"]["class"] == "S5_ORB"


def test_library_refuses_a_proven_family_on_an_unproven_class(tmp_path):
    raw = yaml.safe_load((CONFIG_DIR / "strategies.yaml").read_text(encoding="utf-8"))
    raw["families"]["STAGED_BREAKOUT"]["status"] = "PUBLISHED_PRIOR"
    path = tmp_path / "strategies.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        gate_store.load_strategies(path)


def test_ten_year_history_and_gate_cache_settings_come_from_config():
    fetch, gate = CONFIG["fetch"], CONFIG["gate_cache"]
    assert fetch["intervals"]["5minute"]["days"] >= 3650 and fetch["intervals"]["day"]["days"] >= 3650
    assert fetch["vix"] is True and fetch["vix_symbol"] == "INDIA VIX" and "vix" in fetch["universes"]["day"]
    assert CONFIG["data"]["storage"] == "gzip_yearly"
    assert gate["fold_unit"] == "month" and gate["bootstrap"]["samples"] > 0 and gate["cost_stress_multiplier"] > 1
    costs = yaml.safe_load((CONFIG_DIR / "costs.yaml").read_text(encoding="utf-8"))
    assert {"equity_intraday", "equity_delivery"} <= set(costs)


def test_gate_config_version_tracks_the_library_not_unrelated_keys(tmp_path):
    for name in ("ideas.yaml", "strategies.yaml", "costs.yaml", "validation.yaml", "risk.yaml", "backtest.yaml"):
        shutil.copy(CONFIG_DIR / name, tmp_path / name)
    base = gate_store.gate_config_version(tmp_path)
    assert base == gate_store.gate_config_version(CONFIG_DIR)
    backtest = yaml.safe_load((tmp_path / "backtest.yaml").read_text(encoding="utf-8"))
    backtest["lookup"]["cache_seconds"] = 999
    (tmp_path / "backtest.yaml").write_text(yaml.safe_dump(backtest), encoding="utf-8")
    assert gate_store.gate_config_version(tmp_path) == base
    with open(tmp_path / "strategies.yaml", "a", encoding="utf-8") as handle:
        handle.write("\n# changed\n")
    assert gate_store.gate_config_version(tmp_path) == base   # T-2641: a comment is not a library change
    with open(tmp_path / "strategies.yaml", "a", encoding="utf-8") as handle:
        handle.write("\nsynthetic_library_revision: 1\n")
    assert gate_store.gate_config_version(tmp_path) != base


# ── dated expiry calendar ────────────────────────────────────────────────────────────────────────────────────

def test_nifty_2018_is_monthly_only_and_weeklies_follow_dated_ranges():
    model = CONFIG["engine"]["modelled"]
    for expiry in engine.modelled_expiries("NIFTY", date(2018, 6, 4), model):
        assert expiry == engine.last_weekday(expiry.year, expiry.month, 3)       # last Thursday only
    assert engine.modelled_expiries("NIFTY", date(2020, 6, 1), model)[0] == date(2020, 6, 4)       # weekly Thu
    assert engine.modelled_expiries("BANKNIFTY", date(2023, 6, 5), model)[0] == date(2023, 6, 8)   # weekly then
    assert engine.modelled_expiries("BANKNIFTY", date(2025, 1, 6), model)[0] == date(2025, 1, 30)  # SEBI Nov 2024
    legacy = {k: v for k, v in model.items() if k != "weekly_expiries"} | {"weekly_expiry_underlyings": ["NIFTY"]}
    assert engine.modelled_expiries("NIFTY", date(2018, 6, 4), legacy)[0] == date(2018, 6, 7)


# ── gzip storage, resumable chunks, plan ─────────────────────────────────────────────────────────────────────

def candle(day: date, price: float = 100.0) -> list:
    return [f"{day.isoformat()}T00:00:00+0530", price, price + 1, price - 1, price, 1000]


def test_gzip_yearly_round_trip_merges_with_legacy_and_existing_caches(tmp_path):
    cache = bt_data.Cache(tmp_path, CONFIG)
    rows = [candle(date(2024, 12, 30)), candle(date(2024, 12, 31)), candle(date(2025, 1, 1))]
    meta = {"symbol": "AAA", "from": ist(2024, 12, 1).isoformat(), "to": ist(2025, 1, 2).isoformat()}
    bt_data.write_partitioned(cache.partition_dir("day", "AAA"), rows, meta)
    bt_data.write_partitioned(cache.partition_dir("day", "AAA"), [candle(date(2025, 1, 1), 105.0)], meta)
    names = sorted(p.name for p in cache.partition_dir("day", "AAA").iterdir())
    assert names == ["2024.json.gz", "2025.json.gz", "meta.json"]
    existing = tmp_path / "universe" / "day" / "AAA.json"
    existing.parent.mkdir(parents=True)
    existing.write_text(json.dumps({"candles": [candle(date(2024, 12, 27)), candle(date(2024, 12, 30), 50.0)]}))
    merged = cache.candles("day", "AAA")
    assert [r[0][:10] for r in merged] == ["2024-12-27", "2024-12-30", "2024-12-31", "2025-01-01"]
    assert merged[1][4] == 100.0 and merged[-1][4] == 105.0      # own (newest) copy wins on duplicates
    assert cache.own_meta("day", "AAA")["from"] == meta["from"]
    assert not list(cache.partition_dir("day", "AAA").glob("*.tmp"))


class ChunkClient:
    def __init__(self, clock):
        self.clock, self.windows = clock, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        self.clock[0] += 1
        if url.endswith("/api/market/instruments/NSE"):
            return Response(200, {"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": "11", "tradingsymbol": "AAA", "segment": "NSE"}]})
        start = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        end = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        self.windows.append((start, end))
        return Response(200, {"provider": "KITE", "candles": [candle(start.date())]})


class Response:
    def __init__(self, status, body=None, text=""):
        self.status_code, self._body, self.text = status, body, text

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class Settings:
    zerodha_api_key, zerodha_access_token, zerodha_api_base_url = "k", "t", "https://kite.invalid"


def _nfo_catalogue(root: Path, names=("AAA",)):
    rows = [{"tradingsymbol": f"{n}26OCT100CE", "instrument_token": i + 1, "name": n, "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 50} for i, n in enumerate(names)]
    (root / "catalogue").mkdir(parents=True, exist_ok=True)
    (root / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")


def test_gzip_fetch_resumes_mid_symbol_with_contiguous_coverage(tmp_path, monkeypatch):
    # T-3225 follow-up: a fetch also refuses in the change freeze (08:15 on); this test stops at the blackout's own
    # start, so the freeze is set after it (test_t3225_minute_span_fetch.py tests the freeze)
    monkeypatch.setenv("MM_FREEZE_START", "09:00")
    monkeypatch.setenv("MM_FREEZE_END", "15:45")
    _nfo_catalogue(tmp_path)
    config = {**CONFIG, "fetch": {**CONFIG["fetch"], "rate_limit_per_second": 1000, "order": ["day"],
                                  "backfill": {"enabled": False},   # T-3806: the backfill lane has its own tests (test_t3806_*)
                                  "universes": {"day": ["fo"]},
                                  "intervals": {"day": {"days": 400, "chunk_days": 100}}}}
    clock = [ist(2026, 10, 5, 8, 44, 57).timestamp()]      # instruments + 2 chunks, then the blackout starts
    now = lambda: datetime.fromtimestamp(clock[0], timezone.utc)
    first = ChunkClient(clock)
    result = asyncio.run(bt_data.fetch(config, tmp_path, now=now, client_factory=lambda: first, settings=Settings()))
    assert result["status"] == "STOPPED"
    cache = bt_data.Cache(tmp_path, config)
    meta = cache.own_meta("day", "AAA")
    # T-2797: coverage = the sessions of the two windows written (oldest first), nothing more
    sessions = bt_data.Sessions()
    days_of = lambda windows: {d for lo, hi in windows for d in sessions.between(lo.date(), hi.date())}
    window = sessions.between(date(2025, 9, 1), date(2026, 10, 5))
    assert len(first.windows) == 2 and first.windows[0][1] < first.windows[1][0]
    assert bt_data._in_ranges(meta["asked"], window) == days_of(first.windows)
    # meta "from" is the first asked SESSION's open (bt_data._record); since 16 Nov 2026 day requests run in whole days
    # (midnight to 23:59:59, bt_data.request_spans), so it is the open of the first request's day, not its edge
    first_open = shared.session.fetch_start(first.windows[0][0].date())
    assert first.windows[0][0] == datetime.combine(first_open.date(), datetime.min.time(), IST)
    assert datetime.fromisoformat(meta["from"]) == first_open
    assert len(cache.candles("day", "AAA")) == 2
    clock[0] = ist(2026, 10, 5, 16, 0).timestamp()
    second = ChunkClient(clock)
    result = asyncio.run(bt_data.fetch(config, tmp_path, now=now, client_factory=lambda: second, settings=Settings()))
    assert result["status"] == "COMPLETE" and result["written"]["day"] == 1
    meta = cache.own_meta("day", "AAA")
    assert datetime.fromisoformat(meta["from"]) == first_open                    # the resume keeps the same start
    # T-1740: at 16:00 the day bar of 5 Oct is not final yet (CM post-close to 16:00 + 300 s settle): coverage stops
    # at that session's open, so the next run re-reads the day (it used to be sealed at 16:00)
    assert datetime.fromisoformat(meta["to"]) == ist(2026, 10, 5, 9, 15)
    assert bt_data._in_ranges(meta["asked"], window) == set(window) - {date(2026, 10, 5)}
    # nothing fetched twice but the re-adjust overlap before the newest stored session of the first run (T-2798)
    held_to = max(lo.date() for lo, _ in first.windows)
    twice = days_of(first.windows) & days_of(second.windows)
    assert twice and all(held_to - timedelta(days=7) <= d < held_to for d in twice)


def test_plan_counts_requests_time_and_disk_without_any_request(tmp_path):
    _nfo_catalogue(tmp_path, ("AAA", "NIFTY"))
    (tmp_path / "catalogue" / "nifty_total_market.json").write_text(
        json.dumps({"rows": [{"symbol": "CCC", "industry": "Bank"}, {"symbol": "AAA", "industry": "Bank"}]}))
    config = {**CONFIG, "fetch": {**CONFIG["fetch"], "order": ["day", "5minute"],
                                  "backfill": {"enabled": False},   # T-3806: the backfill lane has its own tests (test_t3806_*)
                                  "universes": {"day": ["fo", "total_market", "vix"], "5minute": ["fo"]},
                                  "intervals": {"day": {"days": 400, "chunk_days": 100},
                                                "5minute": {"days": 200, "chunk_days": 95}}}}
    now = ist(2026, 10, 5, 17, 0)
    result = bt_data.plan(config, tmp_path, now=now)
    day, five = result["rows"]
    sessions = bt_data.Sessions()
    windows = lambda days, kind: len(bt_data.request_windows(
        sessions.between((now - timedelta(days=days)).date(), now.date()), bt_data.chunk_cap(kind, {"chunk_days": 100
                                                                                                   if kind == "day"
                                                                                                   else 95})))
    assert day["symbols"] == 4                        # AAA, NIFTY 50, CCC, INDIA VIX (AAA once)
    assert day["requests"] == 4 * windows(400, "day") and five["symbols"] == 2
    assert five["requests"] == 2 * windows(200, "5minute")
    total = day["requests"] + five["requests"]
    assert result["requests"] == total and result["kite_seconds"] == round(total / config["fetch"]["rate_limit_per_second"])
    assert result["bytes"] > 0 and result["network"].startswith("none")
    text = bt_data.format_plan(result)
    assert "no request made" in text and "5minute" in text
    # T-2797: a record that claims coverage the store does not hold is not complete
    meta = {"from": ist(2025, 1, 1).isoformat(), "to": now.isoformat()}
    directory = bt_data.Cache(tmp_path, config).partition_dir("5minute", "AAA")
    bt_data.write_partitioned(directory, [], meta)
    again = bt_data.plan(config, tmp_path, now=now)
    assert again["rows"][1]["requests"] == five["requests"] and again["rows"][1]["already_complete"] == 0
    # a store that holds every session needs no request
    held = [[f"{d.isoformat()}T09:15:00+0530", 1, 1, 1, 1, 1] for d in sessions.between(date(2025, 1, 1), now.date())]
    bt_data.write_partitioned(directory, held, meta)
    complete = bt_data.plan(config, tmp_path, now=now)
    assert complete["rows"][1]["requests"] == windows(200, "5minute") and complete["rows"][1]["already_complete"] == 1


# ── regime cells: as of the previous close, no leakage ───────────────────────────────────────────────────────

def _series(n: int, start: date, price: float, step: float) -> list[list]:
    rows, day = [], start
    while len(rows) < n:
        if day.weekday() < 5:
            p = price + step * len(rows) + (3 if len(rows) % 7 == 0 else 0)
            rows.append([f"{day.isoformat()}T00:00:00+0530", p, p + 2 + len(rows) % 3, p - 2, p + 0.5, 1000 + len(rows)])
        day += timedelta(days=1)
    return rows


def _write_daily(root: Path, symbol: str, rows: list[list]) -> None:
    path = root / "universe" / "day" / f"{symbol}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"candles": rows}), encoding="utf-8")


def _regime_root(root: Path) -> dict[str, list[list]]:
    series = {"NIFTY 50": _series(320, date(2025, 1, 1), 20000, 15), "INDIA VIX": _series(320, date(2025, 1, 1), 13, 0.01),
              "AAA": _series(320, date(2025, 1, 1), 500, -0.8)}
    for symbol, rows in series.items():
        _write_daily(root, symbol, rows)
    (root / "catalogue").mkdir(parents=True, exist_ok=True)
    (root / "catalogue" / "nifty_total_market.json").write_text(json.dumps({"rows": [{"symbol": "AAA", "industry": "Bank"}]}))
    return series


def _annotate(root: Path, trade: dict) -> dict:
    ctx = engine.Context(CONFIG, bt_data.Cache(root, CONFIG))
    return engine.RegimeContext(ctx).annotate(dict(trade))


def test_regime_label_ignores_the_sessions_own_and_later_bars(tmp_path):
    series = _regime_root(tmp_path)
    session = series["AAA"][262][0][:10]          # previous bar is not one of the synthetic +3 jump bars
    trade = {"symbol": "AAA", "side": "CE", "session": session}
    first = _annotate(tmp_path, trade)
    assert first["market_trend"] == "TREND_UP" and first["market_vol"] in {"HIGH_VOL", "NORMAL_VOL"}
    assert first["alignment"] == "AGAINST" and first["regime_key"].endswith("|AGAINST")   # CE against a falling stock
    assert first["sector"] == "Bank" and first["vol_bucket"] in {"VOL1", "VOL2", "VOL3"}
    for symbol, rows in series.items():   # rewrite the session's own bar and everything after it
        _write_daily(tmp_path, symbol, [r if r[0][:10] < session else [r[0], 1, 1e6, 0.5, 9e5, 1] for r in rows])
    second = _annotate(tmp_path, trade)
    keys = ("market_trend", "market_vol", "alignment", "regime_key", "atr_percentile", "vol_bucket")
    assert {k: first[k] for k in keys} == {k: second[k] for k in keys}


def test_regime_helpers_match_the_live_prefix_functions(tmp_path):
    series = _regime_root(tmp_path)
    ctx = engine.Context(CONFIG, bt_data.Cache(tmp_path, CONFIG))
    regimes = engine.RegimeContext(ctx)
    daily = ctx.cache.daily("AAA")
    atr_cfg = CONFIG["gate_cache"]["atr"]
    sel = selection_config()
    for i in (5, 49, 50, 120, 300):
        session = date.fromisoformat(series["AAA"][i][0][:10])
        sign, pct = regimes.symbol_state("AAA", session)
        prefix = before(daily, session)
        assert (sign if sign is not None else 0) == own_trend_sign(prefix, sel)
        assert pct == atr_percentile(prefix, atr_cfg["percentile_lookback"], atr_cfg["period"])


def test_missing_vix_is_unavailable_never_guessed(tmp_path):
    series = _regime_root(tmp_path)
    (tmp_path / "universe" / "day" / "INDIA VIX.json").unlink()
    out = _annotate(tmp_path, {"symbol": "AAA", "side": "PE", "session": series["AAA"][200][0][:10]})
    assert out["market_vol"] == "UNAVAILABLE" and "UNAVAILABLE" in out["regime_key"]


# ── statistics: as of, bootstrap, stress, folds, peers ───────────────────────────────────────────────────────

def tr(symbol, session, net, outcome="T1_BEFORE_STOP", horizon_end=None, sector="Bank", **extra):
    return {"layer": "MODELLED", "interval": "5minute", "symbol": symbol, "family": "INTRADAY_BREAKOUT", "side": "CE",
            "session": session, "entry_at": f"{session}T10:00:00+05:30", "outcome": outcome, "net_rupees": net,
            "horizon_end": horizon_end or session, "horizon_complete": True, "regime_key": "TREND_UP|NORMAL_VOL|ALIGNED",
            "slippage_rupees": 20.0, "risk_rupees": 1000.0, "reward_rupees": 720.0, "cost_rupees": 100.0,
            "sector": sector, "vol_bucket": "VOL2",
            # T-2421: the cells judge the managed exit (labelling.certify_exit); same figures here
            "managed_exit": {"outcome": outcome, "net_rupees": net, "cost_rupees": 100.0}, **extra}


ALL_SESSIONS = {**CONFIG, "gate_cache": {**CONFIG["gate_cache"], "development_only": False}}


def _cell(result, symbol="AAA"):
    return next(c for c in result["cells"] if c["symbol"] == symbol)


def test_a_future_trade_never_counts():
    trades = [tr("AAA", "2026-11-05", 100.0, horizon_end="2026-11-06"),
              tr("AAA", "2026-11-10", -500.0, "STOP_FIRST", horizon_end="2026-11-11"),
              tr("AAA", "2026-11-12", -900.0, "STOP_FIRST", horizon_end="2026-11-13"),
              {**tr("AAA", "2026-11-02", -700.0, "STOP_FIRST"), "horizon_complete": False}]
    # Filler sessions create enough history for an uncontaminated development sample; they have no regime evidence.
    trades += [tr("AAA", f"2026-11-{day:02d}", 1.0, regime_key=None) for day in (3, 4, 6, 7, 8, 9)]
    out = stats.gate_cells(trades, ALL_SESSIONS, as_of="2026-11-10", holdout_fraction=0.25, calibration=[],
                           min_train=1)
    assert _cell(out)["n"] == 1 and _cell(out)["expectancy"] == 100.0
    for t in trades[1:3]:                                             # rewrite the future: nothing changes
        t["net_rupees"] = t["managed_exit"]["net_rupees"] = 10 ** 6
    again = stats.gate_cells(trades, ALL_SESSIONS, as_of="2026-11-10", holdout_fraction=0.25, calibration=[],
                             min_train=1)
    assert again["cells"] == out["cells"]
    assert stats.known_as_of(trades[0], date(2026, 11, 10)) and not stats.known_as_of(trades[1], date(2026, 11, 10))


def test_bootstrap_is_seeded_and_order_independent():
    rows = [tr("AAA", f"2026-02-{d:02d}", float(v)) for d, v in zip(range(2, 27), [120, -300, 80, 60, -40] * 5)]
    a = stats.bootstrap(rows, 500, 0.9, 225, "AAA|X")
    b = stats.bootstrap(list(reversed(rows)), 500, 0.9, 225, "AAA|X")
    assert a == b and a["ci_low"] <= sum(r["net_rupees"] for r in rows) / len(rows) <= a["ci_high"]
    assert 0.0 <= a["p_value"] <= 1.0
    assert stats.bootstrap(rows, 500, 0.9, 226, "AAA|X") != a


def test_cell_stress_break_even_folds_and_peer_shrinkage():
    trades = []
    for i, symbol in enumerate(["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]):
        for month in ("01", "02", "03", "04"):
            trades.append(tr(symbol, f"2026-{month}-{10 + i:02d}", 200.0 if symbol != "AAA" else -100.0,
                             "T1_BEFORE_STOP" if symbol != "AAA" else "STOP_FIRST"))
    out = stats.gate_cells(trades, ALL_SESSIONS, holdout_fraction=0.25, calibration=[], min_train=6)
    assert out["folds"] == ["2026-03"]
    aaa = _cell(out)
    k = CONFIG["gate_cache"]["peer"]["shrinkage_k"]
    sector = next(c for c in out["cells"] if c["symbol"] == "SECTOR:Bank")
    assert sector["symbols"] == 6 and aaa["peer_source"].startswith("PEER:sector=Bank")
    assert aaa["shrunk_expectancy"] == round((aaa["n"] * aaa["expectancy"] + k * sector["expectancy"]) / (aaa["n"] + k), 2)
    stress = CONFIG["gate_cache"]["cost_stress_multiplier"]
    assert aaa["stressed_expectancy"] == round(-100.0 - (stress - 1) * 20.0, 2)
    assert aaa["break_even_t1_rate"] == round((1 + 0.1) / (1 + 0.72), 4)
    assert aaa["wf_folds"] == 1 and aaa["wf_positive_share"] == 0.0
    assert {c["scope"] for c in out["cells"]} == {"SYMBOL", "SECTOR", "BUCKET", "UNIVERSE"}
    assert out["trials"] == 6


def test_cells_use_development_sessions_only():
    trades = [tr("AAA", f"2026-03-{d:02d}", 100.0) for d in range(2, 10)]
    out = stats.gate_cells(trades, CONFIG, holdout_fraction=0.25, calibration=[], min_train=1)
    assert _cell(out)["n"] == 4 and out["holdout_sessions"] == 2 and out["embargo"]["sessions"] == 2


# ── equity labelling ─────────────────────────────────────────────────────────────────────────────────────────

def test_short_equity_trade_is_labelled_on_mirrored_prices_with_intraday_costs():
    costs = engine.load_costs()
    bars = [Bar(ist(2026, 3, 2, 10, 0), 100, 100.5, 98.5, 99, 1000), Bar(ist(2026, 3, 2, 10, 15), 99, 99.2, 96.5, 97, 1)]
    out = engine.label_equity("SELL", 100.0, 102.0, 97.0, 100, bars, ist(2026, 3, 2, 10, 0), costs,
                              {"ambiguous_bar_rule": "stop_first"}, 15)
    assert out["outcome"] == "T1_BEFORE_STOP" and out["exit_price"] == 97.0 and out["gross_rupees"] == 300.0
    assert out["cost_basis"] == "equity_intraday" and out["net_rupees"] == round(300.0 - out["cost_rupees"], 2)
    stopped = engine.label_equity("SELL", 100.0, 102.0, 97.0, 100, [Bar(ist(2026, 3, 2, 10, 15), 100, 102.5, 99.5, 102, 1)],
                                  ist(2026, 3, 2, 10, 0), costs, {"ambiguous_bar_rule": "stop_first"}, 15)
    assert stopped["outcome"] == "STOP_FIRST" and stopped["gross_rupees"] == -200.0


def test_overnight_long_equity_pays_delivery_costs():
    costs = engine.load_costs()
    bars = [Bar(ist(2026, 3, 2, 15, 0), 100, 101, 99.5, 100.5, 1), Bar(ist(2026, 3, 3, 9, 15), 101, 104, 100.8, 103, 1)]
    out = engine.label_equity("BUY", 100.0, 98.0, 103.0, 10, bars, ist(2026, 3, 2, 15, 0), costs,
                              {"ambiguous_bar_rule": "stop_first"}, 15)
    assert out["outcome"] == "T1_BEFORE_STOP" and out["cost_basis"] == "equity_delivery"
    from option_charges import tariff_round_trip
    delivery = tariff_round_trip(100.0, 103.0, 10, "BUY", costs["equity_delivery"], "equity_delivery")
    intraday = tariff_round_trip(100.0, 103.0, 10, "BUY", costs["equity_intraday"], "equity_intraday")
    assert delivery["stt"] > intraday["stt"] and delivery["dp"] > 0 and out["cost_rupees"] == delivery["total"]


# ── gate store ───────────────────────────────────────────────────────────────────────────────────────────────

def _cells():
    trades = [tr("AAA", f"2026-03-{d:02d}", 100.0 * (-1) ** d) for d in range(2, 12)]
    return stats.gate_cells(trades, ALL_SESSIONS, holdout_fraction=0.25, calibration=[], min_train=1)


def test_gate_store_pragmas_atomic_runs_and_read_only_lookup(tmp_path):
    path = tmp_path / "backtest" / "gate.sqlite3"
    store = gate_store.GateStore(path)
    store.initialize()
    assert store.pragmas() == {"journal_mode": "wal", "busy_timeout": 30000}
    result = _cells()
    run_id = store.begin_run("v1")
    store.finish_run(run_id, "v1", result["cells"], [{"session": "2026-03-02", "nifty_trend": "TREND_UP",
                                                      "vix_state": "NORMAL_VOL", "breadth": 0.6}], result["trials"])
    row = store.cell("AAA", "INTRADAY_BREAKOUT", "CE", "TREND_UP|NORMAL_VOL|ALIGNED", "MODELLED|5minute", "v1")
    assert row["n"] == 8 and row["scope"] == "SYMBOL" and row["run_id"] == run_id
    assert store.latest_run()["status"] == "COMPLETE" and store.regime("2026-03-02")["breadth"] == 0.6
    # a failing write leaves the previous cells untouched and marks the run FAILED
    bad = store.begin_run("v1")
    with pytest.raises(sqlite3.IntegrityError):
        store.finish_run(bad, "v1", result["cells"] + [{"scope": "SYMBOL", "symbol": "ZZZ"}], [], 1)
    assert len(store.cells("v1")) == len(result["cells"])
    assert store.latest_run(None)["status"] == "FAILED"
    reader = gate_store.GateStore(path, read_only=True)
    assert reader.pragmas()["busy_timeout"] == 30000
    assert reader.cell("AAA", "INTRADAY_BREAKOUT", "CE", "TREND_UP|NORMAL_VOL|ALIGNED", "MODELLED|5minute", "v1")
    with pytest.raises(sqlite3.OperationalError):
        with reader.connect() as conn:
            conn.execute("DELETE FROM cells")
    with pytest.raises(sqlite3.OperationalError):
        gate_store.GateStore(tmp_path / "missing.sqlite3", read_only=True).pragmas()
    assert not (tmp_path / "missing.sqlite3").exists()


def test_run_gate_writes_the_cache_from_synthetic_trades(tmp_path, monkeypatch):
    from backtest.core import cli
    class Quiet:  # never reach the live Operations collector, never replace pytest's log handlers
        def close(self):
            pass
    import shared.observability.client as telemetry
    monkeypatch.setattr(telemetry, "configure", lambda service, sink=None: Quiet())
    trades = [tr("AAA", f"2026-03-{d:02d}", 100.0) for d in range(2, 12)]
    text = cli.write_gate_cache(trades, [], CONFIG, tmp_path)
    store = gate_store.GateStore(gate_store.store_path(tmp_path, CONFIG), read_only=True)
    run = store.latest_run()
    assert run["config_version"] == gate_store.gate_config_version() and run["cells"] == len(store.cells())
    # T-3805: the cell rows carry their figures, never a blanket library status (every cell read [UNPROVEN]); each
    # family's grade is the Research page's, in the run's grade table
    cells = [x for x in text.splitlines() if x.startswith("    INTRADAY_BREAKOUT")]
    assert "gate cache" in text and cells and all(" n=" in x and " exp " in x for x in cells)
    assert "UNPROVEN" not in text and "PUBLISHED_PRIOR" not in text


def test_no_order_calls_in_the_backtest_package():
    package = Path(engine.__file__).parent
    for path in list(package.glob("*.py")) + [CONFIG_DIR / "strategies.yaml"]:
        text = path.read_text(encoding="utf-8")
        for name in ("place_order", "modify_order", "cancel_order"):
            assert name not in text, (path, name)


def test_costs_yaml_6_oct_changes_and_futures_block_is_data_only():
    """T-349: equity intraday NSE charge 0.00307, futures block added; nothing consumes `futures` yet."""
    costs = yaml.safe_load((CONFIG_DIR / "costs.yaml").read_text(encoding="utf-8"))
    assert costs["as_of"] == "2026-10-09" and costs["equity_intraday"]["nse_txn_pct"] == 0.00307
    assert costs["equity_delivery"]["nse_txn_pct"] == 0.00307 and costs["exchange"]["ipft_rupees_per_crore"] == 0.01
    assert costs["futures"] == {
        "brokerage": {"pct_per_order": 0.03, "cap_rupees_per_order": 20, "orders_per_round_trip": 2},
        "stt_sell_pct": 0.05, "nse_txn_pct": 0.00183, "sebi_rupees_per_crore": 10, "stamp_buy_pct": 0.002,
        "ipft_rupees_per_crore": 0.01, "gst_pct": 18}
    from option_charges import load_costs
    assert load_costs()["futures"]["stt_sell_pct"] == 0.05
