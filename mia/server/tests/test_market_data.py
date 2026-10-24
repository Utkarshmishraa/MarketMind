import sys
from pathlib import Path
from datetime import date, timedelta

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.services.market_data import symbols, yf_client  # noqa: E402
from src.services import data_fetcher, market_data_service  # noqa: E402
import pandas as pd  # noqa: E402


class _FakeSearch:
    """Stand-in for yfinance.Search returning a fixed quote list."""

    def __init__(self, quotes):
        self._quotes = quotes

    def __call__(self, query, max_results=10, news_count=0):
        self.quotes = self._quotes
        return self


class _FakeYF:
    def __init__(self, quotes):
        self.Search = _FakeSearch(quotes)


class _FakeTicker:
    def __init__(self, info=None, history_df=None):
        self._info = info or {}
        self._history_df = history_df

    @property
    def info(self):
        return self._info

    def history(self, **_kwargs):
        return self._history_df


# --- symbol canonicalization -------------------------------------------------

def test_clean_ticker_normalises():
    assert symbols.clean_ticker("  reliance power ltd. ") == "RELIANCE POWER LTD"
    assert symbols.clean_ticker("tatapower.") == "TATAPOWER"


def test_base_symbol_strips_exchange():
    assert symbols.base_symbol("TATAPOWER.NS") == "TATAPOWER"
    assert symbols.base_symbol("HAL.BO") == "HAL"


def test_is_ticker_shaped():
    assert symbols.is_ticker_shaped("TATAPOWER") is True
    assert symbols.is_ticker_shaped("M&M") is True
    assert symbols.is_ticker_shaped("RELIANCE POWER LTD") is False


def test_resolve_symbol_prefers_nse():
    yf = _FakeYF([
        {"symbol": "TATAPOWER.BO"},
        {"symbol": "TATAPOWER.NS"},
    ])
    assert symbols.resolve_symbol("TATA POWER", yf) == "TATAPOWER.NS"


def test_has_exact_match_gates_false_positive():
    # HLV must NOT match HLVLTD.NS
    yf = _FakeYF([{"symbol": "HLVLTD.NS"}])
    assert symbols.has_exact_match("HLV", yf) is False
    # exact ticker present -> match
    yf2 = _FakeYF([{"symbol": "HAL.NS"}])
    assert symbols.has_exact_match("HAL", yf2) is True


def test_resolve_name_to_bare_caches(monkeypatch):
    symbols._NAME_CACHE.clear()
    calls = {"n": 0}

    def fake_resolve(query, yf, *, exact=False):
        calls["n"] += 1
        return "ETERNAL.NS"

    monkeypatch.setattr(symbols, "resolve_symbol", fake_resolve)
    yf = _FakeYF([])
    assert symbols.resolve_name_to_bare("ZOMATO LTD", yf) == "ETERNAL"
    assert symbols.resolve_name_to_bare("ZOMATO LTD", yf) == "ETERNAL"
    assert calls["n"] == 1  # second call served from cache


def test_resolve_name_to_bare_caches_negative(monkeypatch):
    symbols._NAME_CACHE.clear()
    monkeypatch.setattr(symbols, "resolve_symbol", lambda *a, **k: "")
    yf = _FakeYF([])
    assert symbols.resolve_name_to_bare("NONEXISTENT CO", yf) is None
    assert symbols._NAME_CACHE["NONEXISTENT CO"] == ""


def test_active_levels_reclassify_broken_resistance_into_support():
    highs = pd.Series([80.0, 90.0, 99.75, 105.0, 112.0])
    lows = pd.Series([72.0, 76.0, 82.5, 88.0, 95.0])

    support, resistance = market_data_service._resolve_active_levels(
        price=104.21,
        level_slice_high=highs,
        level_slice_low=lows,
    )

    assert support == 99.75
    assert resistance == 105.0


# --- yfinance access wrappers ------------------------------------------------

def test_quiet_info_returns_dict():
    ticker = _FakeTicker(info={"regularMarketPrice": 100})
    assert yf_client.quiet_info(ticker) == {"regularMarketPrice": 100}


def test_quiet_info_falsy_returns_empty():
    assert yf_client.quiet_info(_FakeTicker(info=None)) == {}


def test_suppress_yf_output_restores_logger_level():
    import logging

    logger = logging.getLogger("yfinance")
    logger.setLevel(logging.INFO)
    with yf_client.suppress_yf_output():
        assert logger.level > logging.CRITICAL
    assert logger.level == logging.INFO


def _sample_candles(days: int = 40, start: date | None = None) -> list[dict]:
    start = start or date(2025, 1, 1)
    candles = []
    for i in range(days):
        close = 100 + i
        candles.append(
            {
                "date": (start + timedelta(days=i)).isoformat(),
                "open": close - 1,
                "high": close + 1,
                "low": close - 2,
                "close": close,
                "volume": 1000 + i * 10,
            }
        )
    return candles


def test_fetch_candles_prefers_kite_when_configured(monkeypatch):
    order: list[str] = []

    monkeypatch.setattr(data_fetcher, "_has_kite_credentials", lambda: True)
    monkeypatch.setattr(data_fetcher, "_load_cached", lambda _symbol: [])
    monkeypatch.setattr(data_fetcher, "_is_fresh", lambda _candles: False)
    monkeypatch.setattr(data_fetcher, "_is_nodata_cached", lambda _symbol: False)
    monkeypatch.setattr(data_fetcher, "_save_candles", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(data_fetcher, "_merge", lambda existing, fresh: fresh)

    def _record(name, result):
        def _inner(symbol, start=None, end=None, **kwargs):
            order.append(name)
            return result
        return _inner

    monkeypatch.setattr(data_fetcher, "_fetch_kite", _record("kite", _sample_candles()))
    monkeypatch.setattr(data_fetcher, "_fetch_nse", _record("nse", []))
    monkeypatch.setattr(data_fetcher, "_fetch_yahoo", _record("yahoo", []))
    monkeypatch.setattr(data_fetcher, "_fetch_stooq", _record("stooq", []))
    monkeypatch.setattr(data_fetcher, "_fetch_bse", _record("bse", []))

    candles = data_fetcher.fetch_candles("RELIANCE")

    assert len(candles) == 40
    assert order == ["kite"]


def test_fetch_candles_uses_incremental_window_for_stale_cache(monkeypatch):
    # Start existing data BEFORE the lookback floor to prevent the backfill path.
    existing = _sample_candles(
        days=30, start=data_fetcher._today() - timedelta(days=data_fetcher._FETCH_PERIOD_DAYS + 20)
    )
    captured: dict[str, date] = {}

    monkeypatch.setattr(data_fetcher, "_has_kite_credentials", lambda: False)
    monkeypatch.setattr(data_fetcher, "_load_cached", lambda _symbol: existing)
    monkeypatch.setattr(data_fetcher, "_is_fresh", lambda _candles: False)
    monkeypatch.setattr(data_fetcher, "_is_nodata_cached", lambda _symbol: False)
    monkeypatch.setattr(data_fetcher, "_save_candles", lambda *_args, **_kwargs: None)

    def _merge(existing_rows, fresh_rows):
        return existing_rows + fresh_rows

    monkeypatch.setattr(data_fetcher, "_merge", _merge)

    def _fetch_nse(symbol, days=365, start=None, end=None):
        captured["start"] = start
        captured["end"] = end
        return _sample_candles(days=8, start=start)

    monkeypatch.setattr(data_fetcher, "_fetch_nse", _fetch_nse)
    monkeypatch.setattr(data_fetcher, "_fetch_yahoo", lambda *args, **kwargs: [])
    monkeypatch.setattr(data_fetcher, "_fetch_stooq", lambda *args, **kwargs: [])
    monkeypatch.setattr(data_fetcher, "_fetch_bse", lambda *args, **kwargs: [])
    monkeypatch.setattr(data_fetcher, "_fetch_kite", lambda *args, **kwargs: [])

    result = data_fetcher.fetch_candles("SBIN")

    last_cached = date.fromisoformat(existing[-1]["date"])
    assert captured["start"] == last_cached - timedelta(days=data_fetcher._INCREMENTAL_REFRESH_DAYS)
    assert captured["end"] == data_fetcher._today()
    assert result
    assert result[0]["date"] == existing[0]["date"]


def test_default_candle_history_covers_five_calendar_years():
    assert data_fetcher._FETCH_PERIOD_DAYS == 1825


def test_short_existing_cache_requests_five_year_backfill():
    existing = _sample_candles(days=30, start=data_fetcher._today() - timedelta(days=365))

    start, end = data_fetcher._history_window(existing)

    assert start == data_fetcher._today() - timedelta(days=1825)
    assert end == data_fetcher._today()


def test_old_backfill_marker_does_not_suppress_larger_history_window(monkeypatch, tmp_path):
    monkeypatch.setattr(data_fetcher, "_CANDLE_DIR", tmp_path)
    marker = tmp_path / "candles_TEST_backfill.json"
    marker.write_text(
        '{"symbol":"TEST","checked":"%s","lookbackDays":760}' % data_fetcher._today().isoformat(),
        encoding="utf-8",
    )

    assert data_fetcher._backfill_recently_attempted("TEST") is False


def test_fetch_candles_uses_recent_stale_cache_when_sources_are_temporarily_offline(monkeypatch, caplog):
    existing = _sample_candles(days=1, start=data_fetcher._today() - timedelta(days=3))
    monkeypatch.setattr(data_fetcher, "_load_cached", lambda _symbol: existing)
    monkeypatch.setattr(data_fetcher, "_is_nodata_cached", lambda _symbol: False)
    monkeypatch.setattr(data_fetcher, "_source_chain", lambda: (lambda *_args, **_kwargs: [],))
    monkeypatch.setattr(data_fetcher, "_mark_backfill_attempted", lambda _symbol: None)

    with caplog.at_level("INFO"):
        result = data_fetcher.fetch_candles("RECENT")

    assert result == existing
    assert "using 3-day-old cache" in caplog.text


def test_fetch_candles_withholds_expired_cache_when_sources_are_offline(monkeypatch, caplog):
    existing = _sample_candles(days=1, start=data_fetcher._today() - timedelta(days=16))
    monkeypatch.setattr(data_fetcher, "_load_cached", lambda _symbol: existing)
    monkeypatch.setattr(data_fetcher, "_is_nodata_cached", lambda _symbol: False)
    monkeypatch.setattr(data_fetcher, "_source_chain", lambda: (lambda *_args, **_kwargs: [],))
    monkeypatch.setattr(data_fetcher, "_mark_backfill_attempted", lambda _symbol: None)

    with caplog.at_level("WARNING"):
        result = data_fetcher.fetch_candles("EXPIRED")

    assert result == []
    assert "withholding cache" in caplog.text
    assert "age=16 days" in caplog.text


def test_resolve_bse_scrip_code_accepts_numeric_symbol():
    assert data_fetcher._resolve_bse_scrip_code("500325", {}) == "500325"


def test_analyze_ticker_uses_cached_multi_source_candles(monkeypatch):
    monkeypatch.setattr(market_data_service, "_cache_get", lambda _key: None)
    monkeypatch.setattr(market_data_service, "_cache_set", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(data_fetcher, "fetch_candles", lambda _symbol: _sample_candles(days=90))
    monkeypatch.setattr(market_data_service, "derive_signal_from_technicals", lambda **kw: ("BUY", 0.91))

    result = market_data_service.analyze_ticker("RELIANCE")

    assert result["symbol"] == "RELIANCE"
    assert result["dataPoints"] == 90
    assert result["signal"]
    assert "indicators" in result


def test_analyze_ticker_rejects_intraday_breakout_without_close_confirmation(monkeypatch):
    candles = _sample_candles(days=90)
    candles[-2]["open"] = 187
    candles[-2]["high"] = 190
    candles[-2]["low"] = 186
    candles[-2]["close"] = 189
    candles[-1]["open"] = 188
    candles[-1]["high"] = 191
    candles[-1]["low"] = 186
    candles[-1]["close"] = 189
    candles[-1]["volume"] = 5000

    monkeypatch.setattr(market_data_service, "_cache_get", lambda _key: None)
    monkeypatch.setattr(market_data_service, "_cache_set", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(data_fetcher, "fetch_candles", lambda _symbol: candles)
    monkeypatch.setattr(market_data_service, "derive_signal_from_technicals", lambda **kw: ("BREAKOUT", 0.86))

    result = market_data_service.analyze_ticker("RELIANCE")

    assert result["signal"] == "WATCH"
    assert result["breakoutContext"]["failedIntradayBreakout"] is True
    assert result["breakoutContext"]["closeConfirmed"] is False


def test_analyze_ticker_logs_internal_error_without_exposing_it(monkeypatch, caplog):
    monkeypatch.setattr(market_data_service, "_cache_get", lambda _key: None)
    monkeypatch.setattr(
        market_data_service,
        "_dataframe_from_candles",
        lambda _candles: (_ for _ in ()).throw(TypeError("private provider detail")),
    )
    monkeypatch.setattr(data_fetcher, "fetch_candles", lambda _symbol: [])

    with caplog.at_level("ERROR"):
        result = market_data_service.analyze_ticker("RELIANCE")

    assert result == {"symbol": "RELIANCE", "error": "analysis_unavailable"}
    assert "private provider detail" in caplog.text


def test_derive_signal_respects_runtime_weight_overrides():
    signal, _confidence = market_data_service.derive_signal_from_technicals(
        price=100.0,
        rsi=50.0,
        macd_hist=0.1,
        sma20=99.0,
        sma50=99.0,
        sma200=99.0,
        bb_upper=110.0,
        bb_lower=90.0,
        support=0.0,
        resistance=0.0,
        vol_ratio=1.0,
        pct_change=0.0,
        params={
            "macd_positive_weight": 0.05,
            "sma200_trend_weight": 0.05,
            "sma50_trend_weight": 0.05,
            "sma20_trend_weight": 0.05,
            "buy_score_threshold": 0.5,
            "buy_watch_score_threshold": 0.2,
        },
    )

    assert signal == "WATCH"


def test_strong_actionable_signal_confidence_can_reach_alert_gate():
    signal, confidence = market_data_service.derive_signal_from_technicals(
        price=100.0,
        rsi=35.0,
        macd_hist=0.1,
        sma20=99.0,
        sma50=95.0,
        sma200=90.0,
        bb_upper=110.0,
        bb_lower=90.0,
        support=0.0,
        resistance=0.0,
        vol_ratio=1.0,
        pct_change=0.0,
        params={"breakout_score_threshold": 1.6},
    )

    assert signal == "BUY"
    assert confidence >= 0.70  # new confidence range is [0.60, 0.95]; this score maps to ~72%


def test_entry_signal_is_blocked_during_large_adverse_day_with_sell_crossovers():
    signal, confidence, context = market_data_service._finalize_entry_signal(
        "BUY",
        0.82,
        pct_change=-10.0,
        trend="SIDEWAYS",
        macd_hist=-90.0,
        fresh_crossovers=[
            {"signal": "SELL", "strategyId": "macd"},
            {"signal": "SELL", "strategyId": "supertrend"},
        ],
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
    )

    assert signal == "WATCH"
    assert confidence == 0.60
    assert context["status"] == "blocked"
    assert "adverse_day_move" in context["reasons"]
    assert "multiple_fresh_sell_crossovers" in context["reasons"]


def test_entry_signal_waits_when_sideways_momentum_is_negative():
    signal, confidence, context = market_data_service._finalize_entry_signal(
        "BUY",
        0.82,
        pct_change=0.2,
        trend="SIDEWAYS",
        macd_hist=-15.0,
        fresh_crossovers=[],
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
    )

    assert signal == "BUY WATCH"
    assert confidence == 0.72
    assert context["status"] == "waiting_confirmation"
    assert context["reasons"] == ["momentum_not_confirmed"]


def test_entry_signal_blocks_when_risk_reward_is_poor_and_resistance_is_too_close():
    signal, confidence, context = market_data_service._finalize_entry_signal(
        "BUY",
        0.88,
        pct_change=1.2,
        trend="BULLISH",
        macd_hist=0.8,
        fresh_crossovers=[],
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
        price=100.0,
        rsi=58.0,
        vol_ratio=1.6,
        support=99.0,
        resistance=100.4,
        breakout_context={},
    )

    assert signal == "WATCH"
    assert confidence == 0.60
    assert context["status"] == "blocked"
    assert "poor_risk_reward" in context["reasons"]
    assert "resistance_too_close" in context["reasons"]
    assert context["riskReward"] == 0.4
    assert context["resistanceGapPct"] == 0.4


def test_entry_signal_waits_when_buy_setup_is_extended_but_not_exceptional():
    signal, confidence, context = market_data_service._finalize_entry_signal(
        "BUY",
        0.89,
        pct_change=6.5,
        trend="BULLISH",
        macd_hist=0.9,
        fresh_crossovers=[],
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
        price=100.0,
        rsi=78.0,
        vol_ratio=1.8,
        support=96.0,
        resistance=112.0,
        breakout_context={},
    )

    assert signal == "BUY WATCH"
    assert confidence == 0.72
    assert context["status"] == "waiting_confirmation"
    assert "extended_intraday_move" in context["reasons"]
    assert "rsi_near_overextended" in context["reasons"]


def test_entry_signal_allows_exceptional_breakout_to_pass_despite_extension():
    signal, confidence, context = market_data_service._finalize_entry_signal(
        "BREAKOUT",
        0.91,
        pct_change=9.5,
        trend="BULLISH",
        macd_hist=1.1,
        fresh_crossovers=[],
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
        price=100.0,
        rsi=82.0,
        vol_ratio=3.8,
        support=95.0,
        resistance=0.0,
        breakout_context={
            "closeConfirmed": True,
            "multiTimeframeConfirmed": True,
            "qualityScore": 0.9,
        },
    )

    assert signal == "BREAKOUT"
    assert confidence == 0.91
    assert context["status"] == "confirmed"
    assert context["isExceptionalBreakout"] is True
    assert context["reasons"] == []


def test_confidence_penalty_reduces_overextended_buy_signal():
    adjusted, reasons, penalty = market_data_service._apply_entry_confidence_penalty(
        "BUY",
        0.93,
        price=100.0,
        support=89.0,
        high52=101.0,
        rsi=86.0,
        pct_change=16.0,
        vol_ratio=1.6,
        breakout_context={},
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
    )

    assert adjusted < 0.80
    assert penalty > 0
    assert "rsi_overextended" in reasons
    assert "late_chase_move" in reasons
    assert "far_from_support" in reasons
    assert "near_52w_high" in reasons


def test_confidence_penalty_relaxes_for_exceptional_breakout():
    normal_adjusted, _, _ = market_data_service._apply_entry_confidence_penalty(
        "BREAKOUT",
        0.94,
        price=100.0,
        support=94.0,
        high52=101.0,
        rsi=86.0,
        pct_change=16.0,
        vol_ratio=2.0,
        breakout_context={"closeConfirmed": True, "multiTimeframeConfirmed": True, "qualityScore": 0.9},
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
    )
    exceptional_adjusted, reasons, penalty = market_data_service._apply_entry_confidence_penalty(
        "BREAKOUT",
        0.94,
        price=100.0,
        support=94.0,
        high52=101.0,
        rsi=86.0,
        pct_change=16.0,
        vol_ratio=3.8,
        breakout_context={"closeConfirmed": True, "multiTimeframeConfirmed": True, "qualityScore": 0.9},
        runtime_params=dict(market_data_service.DEFAULT_RUNTIME_PARAMS),
    )

    assert exceptional_adjusted > normal_adjusted
    assert penalty > 0
    assert "rsi_overextended" in reasons


# ── _actionable_confidence multi-factor spread ─────────────────────────────────

def test_actionable_confidence_produces_wider_spread_than_score_alone():
    """
    With multi-factor bonuses, two BUY signals at the same total score but
    different component profiles must produce meaningfully different confidence
    values (≥ 0.04 apart), breaking the historical cluster at ~80% or ~87%.
    """
    from src.services.market_data_service import _actionable_confidence

    # Shared parameters: both signals barely exceed the BUY threshold
    entry, escalation = 0.30, 0.60
    score = 0.35  # progress ≈ 0.17 → base ≈ 0.64

    # Low-quality setup: low volume, mixed trend, MACD negative
    weak_components = [
        {"factor": "RSI", "rawScore": 0.05},
        {"factor": "MACD momentum", "rawScore": -0.30},
        {"factor": "SMA 200 trend", "rawScore": 0.20},
        {"factor": "SMA 50 trend", "rawScore": 0.20},
        {"factor": "SMA 20 trend", "rawScore": 0.20},
        {"factor": "Trend alignment", "rawScore": -0.25},
        {"factor": "Bollinger position", "rawScore": 0.0},
        {"factor": "Support proximity", "rawScore": 0.0},
        {"factor": "Resistance proximity", "rawScore": 0.0},
        {"factor": "Volume confirmation", "rawScore": -0.32},  # low volume
    ]

    # High-quality setup: strong breakout volume, full trend alignment, MACD positive
    strong_components = [
        {"factor": "RSI", "rawScore": 0.10},
        {"factor": "MACD momentum", "rawScore": 0.30},
        {"factor": "SMA 200 trend", "rawScore": 0.20},
        {"factor": "SMA 50 trend", "rawScore": 0.20},
        {"factor": "SMA 20 trend", "rawScore": 0.20},
        {"factor": "Trend alignment", "rawScore": 0.20},       # full stack
        {"factor": "Bollinger position", "rawScore": 0.20},
        {"factor": "Support proximity", "rawScore": 0.0},
        {"factor": "Resistance proximity", "rawScore": 0.0},
        {"factor": "Volume confirmation", "rawScore": 0.60},   # strong volume
    ]

    conf_weak = _actionable_confidence(score, entry, escalation, weak_components)
    conf_strong = _actionable_confidence(score, entry, escalation, strong_components)

    assert conf_strong > conf_weak, "Strong setup must have higher confidence"
    assert (conf_strong - conf_weak) >= 0.04, (
        f"Spread too narrow: strong={conf_strong:.3f}, weak={conf_weak:.3f}"
    )
    assert 0.30 <= conf_weak <= 0.95
    assert 0.30 <= conf_strong <= 0.95


def test_actionable_confidence_without_components_matches_base():
    """When no components are supplied, behaviour is backward-compatible."""
    from src.services.market_data_service import _actionable_confidence

    entry, escalation = 0.30, 0.60
    score = 0.45
    progress = (score - entry) / (escalation - entry)
    expected_base = min(0.95, 0.60 + progress * 0.22)
    assert _actionable_confidence(score, entry, escalation) == expected_base
