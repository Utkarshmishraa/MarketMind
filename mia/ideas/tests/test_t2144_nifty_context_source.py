"""T-2144 (owner 29 Oct 2026): the NIFTY market context is recorded from data the system already owns (Kite NIFTY
5-minute bars through the one bar path, the live regime classifier, market-data's spot and chain), not by the retired
decision engine. SIMULATED bars, a fixed clock, a temporary database."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas import bar_source
from ideas import clock as clk
from ideas import nifty_context as nc
from ideas import nifty_context_source as ncs
from ideas.candles import Candle
from ideas.market_client import ProviderError
from ideas.contracts import DataStatus
from ideas.session import MarketSession
from ideas.storage import Repository

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
NOW = datetime(2026, 10, 14, 11, 2, tzinfo=IST).astimezone(UTC)   # a Wednesday inside the index session


def _bars(end: datetime, count: int, start_price: float = 25000.0, step: float = 2.0) -> list[Candle]:
    """``count`` closed 5m bars ending at the last 5-minute boundary before ``end``, rising by ``step`` each."""
    last_close = end - timedelta(minutes=end.minute % 5, seconds=end.second, microseconds=end.microsecond)
    out = []
    for i in range(count):
        close_time = last_close - timedelta(minutes=5 * (count - 1 - i))
        price = start_price + step * i
        out.append(Candle(open_time=close_time - timedelta(minutes=5), close_time=close_time, open=price - 1,
                          high=price + 3, low=price - 3, close=price, volume=0, is_closed=True, interval="5m"))
    return out


class _Market:
    client = None

    def __init__(self, spot=25480.0, spot_at=None, chain_error=False):
        self.spot, self.spot_at, self.chain_error = spot, spot_at, chain_error

    async def fetch_kite_indices(self):
        return {"indices": [{"symbol": "NIFTY", "last": self.spot, "timestamp": (self.spot_at or NOW).isoformat()}]}

    async def fetch_insight_options(self, *, symbol):
        if self.chain_error:
            raise ProviderError("Insight data service (Kite) is unreachable", DataStatus.DISCONNECTED)
        return {"timestamp": NOW.isoformat(), "expiry": "2026-10-20", "atm_strike": 25500, "strikes": []}


@pytest.fixture
def fixed_clock():
    with clk.use(clk.ManualClock(NOW)) as clock:
        yield clock


def _source(tmp_path, monkeypatch, bars, market=None, published=None):
    async def read_candles(token, interval, start, end, **kw):
        return [b for b in bars if start <= b.open_time and b.close_time <= end]
    monkeypatch.setattr(bar_source, "read_candles", read_candles)
    repo = Repository(tmp_path / "decisions.db")
    repo.initialize()
    source = ncs.NiftyContextSource(SimpleSettings(), repo, market or _Market(),
                                    publish=(published.append if published is not None else None))
    return source, repo


class SimpleSettings:
    freshness_seconds = 60


# ── pure parts ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_summary_takes_the_bias_from_the_live_regime_and_says_what_is_not_available():
    up = nc.summary(close=25100.0, regime={"regime": "TRENDING_BULLISH", "confidence": "STRONG"}, support=25050.0,
                    resistance=25200.0)
    assert up["bias"] == "BULLISH" and up["text"] == "Trend up, next resistance 25,200.00"
    assert up["regime"] == "TRENDING_BULLISH" and up["regime_confidence"] == "STRONG"
    # the retired engine's fields: named, never estimated
    assert set(up["not_available"]) == {"strength", "forecast", "regime_15m", "trend_60m", "breadth"}
    assert not {"strength", "forecast_state", "regime_15m", "trend_60m", "breadth"} & set(up)
    assert nc.summary(close=1.0, regime={"regime": "BREAKDOWN_FORMING"}, support=0.5, resistance=None)["bias"] == "BEARISH"
    for label in ("RANGE_BOUND", "HIGH_VOLATILITY", "UNCERTAIN", None):   # no direction: never guessed
        assert nc.summary(close=1.0, regime={"regime": label}, support=None, resistance=None)["bias"] == "NEUTRAL"


def test_nearest_levels_are_the_cards_own_levels_around_the_close():
    levels = {"previous_day": {"high": 25300.0, "low": 24900.0, "close": 25050.0},
              "opening_range": {"high": 25150.0, "low": 25020.0}, "day_open": 25080.0}
    assert ncs.nearest_levels(levels, 25100.0) == (25080.0, 25150.0)
    assert ncs.nearest_levels({"previous_day": None, "opening_range": None, "day_open": None}, 25100.0) == (None, None)


def test_spot_observation_reads_nifty_from_the_index_strip():
    rows = {"indices": [{"symbol": "BANKNIFTY", "last": 1.0}, {"symbol": "NIFTY", "last": 25480.5, "timestamp": "t"}]}
    assert ncs.spot_observation(rows) == (25480.5, "t")
    assert ncs.spot_observation({"indices": []}) == (None, None) and ncs.spot_observation(None) == (None, None)


# ── the producer ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_refresh_records_the_context_and_the_live_regime(tmp_path, monkeypatch, fixed_clock):
    published: list = []
    source, repo = _source(tmp_path, monkeypatch, _bars(NOW, 400), published=published)
    context = asyncio.run(source.refresh())
    assert context["kind"] == nc.KIND and context["information_only"] is True and context["entry_alerts"] is False
    assert context["as_of"] == NOW.isoformat()
    assert context["summary"]["bias"] == "BULLISH"            # 400 rising bars: the classifier says up
    assert context["source"]["state"] == "SINGLE_SOURCE" and "Kite" in context["source"]["label"]
    names = {c["name"] for c in context["integrity"]["checks"]}
    assert {"SPOT_FRESH", "CANDLE_CONTINUITY", "OPTION_QUOTE_FRESH"} <= names
    levels = context["levels"]
    assert levels["previous_day"]["date"] == "2026-10-13" and levels["opening_range"]["complete"] is True
    assert levels["nearest_support"] is not None and levels["nearest_support"] < context["summary"]["close"]
    # recorded once: the card, the desk watch and the paper replay read it back; the regime snapshot too
    assert repo.latest_nifty_context() == json.loads(json.dumps(context))
    assert repo.nifty_contexts_for_date("2026-10-14") == [repo.latest_nifty_context()]
    regime = repo.latest_regime_snapshot("NIFTY")
    assert regime["regime"] == context["summary"]["regime"] and regime["breadth_signal"] == "UNAVAILABLE"
    assert published == [context]


def test_a_failed_bar_read_records_nothing(tmp_path, monkeypatch, fixed_clock):
    source, repo = _source(tmp_path, monkeypatch, [])

    async def broken(*a, **kw):
        raise RuntimeError("history down")
    monkeypatch.setattr(bar_source, "read_candles", broken)
    with pytest.raises(RuntimeError):
        asyncio.run(source.refresh())
    assert repo.latest_nifty_context() is None and repo.latest_regime_snapshot("NIFTY") is None


def test_too_few_bars_record_nothing(tmp_path, monkeypatch, fixed_clock):
    source, repo = _source(tmp_path, monkeypatch, _bars(NOW, 3))
    assert asyncio.run(source.refresh()) is None
    assert repo.latest_nifty_context() is None


def test_an_unreachable_chain_is_an_unavailable_check_not_a_failure(tmp_path, monkeypatch, fixed_clock):
    source, repo = _source(tmp_path, monkeypatch, _bars(NOW, 400), market=_Market(chain_error=True))
    context = asyncio.run(source.refresh())
    checks = {c["name"]: c for c in context["integrity"]["checks"]}
    assert checks["OPTION_QUOTE_FRESH"]["status"] != "PASS"
    assert context["integrity"]["status"] != "PASS"            # the card's labels fail closed on it
    assert repo.latest_nifty_context() is not None


def test_loop_is_time_aware_nothing_outside_the_session(tmp_path, monkeypatch, fixed_clock):
    monkeypatch.setenv("NIFTY_CONTEXT_ENABLED", "true")
    source, repo = _source(tmp_path, monkeypatch, _bars(NOW, 400))

    class Closed:
        def current_session(self, now):
            return MarketSession.POST_MARKET
    source.sessions = Closed()
    naps: list = []

    async def sleep(seconds):
        naps.append(seconds)
        if len(naps) >= 2:
            raise asyncio.CancelledError
    source.sleep = sleep
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(source.loop())
    assert naps == [source.idle_poll, source.idle_poll]
    assert "POST_MARKET" in source.state["idle_reason"] and repo.latest_nifty_context() is None


def test_loop_refreshes_in_session_and_then_runs_the_config_snapshot_check(tmp_path, monkeypatch, fixed_clock):
    """T-289 ADR-11: the config snapshot check rode on the retired decision cycle; it now follows each refresh."""
    monkeypatch.setenv("NIFTY_CONTEXT_ENABLED", "true")
    checks: list = []

    async def after():
        checks.append(clk.now())
    source, repo = _source(tmp_path, monkeypatch, _bars(NOW, 400))
    source.after_refresh = after

    class Open:
        def current_session(self, now):
            return MarketSession.ACTIVE

        def session_open_time(self, day, any_day=False):
            return datetime(2026, 10, 14, 9, 15, tzinfo=IST).astimezone(UTC)

        def is_market_open_today(self, day):
            return False   # no gap refill in this test

    source.sessions = Open()
    naps: list = []

    async def sleep(seconds):
        naps.append(seconds)
        raise asyncio.CancelledError
    source.sleep = sleep
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(source.loop())
    assert repo.latest_nifty_context() is not None and checks == [NOW]
    assert source.state["runs"] == 1 and source.state["last_error"] is None and naps == [source.interval]


def test_interval_follows_the_session():
    source = ncs.NiftyContextSource(SimpleSettings(), None, None)
    assert source.interval_for(MarketSession.ACTIVE) == source.interval
    assert source.interval_for(MarketSession.PRE_MARKET) == source.preopen_interval
    for idle in (MarketSession.CLOSING_AUCTION, MarketSession.POST_MARKET, MarketSession.CLOSED, MarketSession.HOLIDAY):
        assert source.interval_for(idle) is None


# ── storage: the recorded contexts and the history the retired engine recorded ──────────────────────────────────────

def test_contexts_recorded_inside_old_decisions_are_adopted_once(tmp_path):
    repo = Repository(tmp_path / "decisions.db")
    repo.initialize()
    old = {"kind": nc.KIND, "as_of": "2026-10-13T04:00:00+00:00", "summary": {"bias": "BEARISH"}}
    late = {"kind": nc.KIND, "as_of": "2026-10-13T19:00:00+00:00", "summary": {"bias": "BULLISH"}}   # 00:30 IST 14 Oct
    with repo.connect() as conn:
        for i, ctx in enumerate((old, late, None)):
            payload = {"decision_id": f"d{i}", "nifty_context": ctx} if ctx else {"decision_id": f"d{i}"}
            conn.execute("INSERT INTO decisions VALUES (?, ?, 'NIFTY', 'CONTEXT', 0, 'HIGH', ?)",
                         (f"d{i}", f"2026-10-13T0{i}:00:00+00:00", json.dumps(payload)))
    Repository(tmp_path / "decisions.db").initialize()            # the next start adopts them
    assert repo.nifty_contexts_for_date("2026-10-13") == [old]
    assert repo.nifty_contexts_for_date("2026-10-14") == [late]   # the session is the IST date
    repo.save_nifty_context({**late, "as_of": "2026-10-14T05:00:00+00:00"})
    Repository(tmp_path / "decisions.db").initialize()            # only while the table is empty: never twice
    assert len(repo.recent_nifty_contexts(10)) == 3
    assert repo.recent_nifty_contexts(1)[0]["as_of"] == "2026-10-14T05:00:00+00:00"


def test_the_context_source_has_no_alert_path():
    """U5 (user 8 Oct 2026), moved from the retired pipeline's guard: the NIFTY context is information only."""
    import inspect
    import io
    import tokenize
    for module in (ncs, nc):
        tokens = tokenize.generate_tokens(io.StringIO(inspect.getsource(module)).readline)
        source = " ".join(t.string for t in tokens if t.type not in (tokenize.COMMENT, tokenize.STRING))
        for word in ("ALERT_CE", "ALERT_PE", "trade_setup", "place_order", "modify_order", "cancel_order", "alert_raised"):
            assert word not in source, (module.__name__, word)


def test_retired_engine_modules_are_gone():
    import importlib.util
    if importlib.util.find_spec("orchestrator") is None:   # T-2508: the service folder is ideas; no parent, no module
        return
    for name in ("engine", "pipeline", "direction", "forecast", "replay", "decision_scheduler", "providers", "risk",
                 "levels", "breadth", "adapters"):
        spec = importlib.util.find_spec(f"orchestrator.{name}")
        assert spec is None or spec.origin is None, name   # a leftover __pycache__ folder is not code


def test_paper_replay_and_desk_watch_read_the_recorded_contexts(tmp_path):
    from datetime import date

    from ideas import paper_replay
    from ideas.desk_watch_router import _History
    repo = Repository(tmp_path / "decisions.db")
    repo.initialize()
    first = {"kind": nc.KIND, "as_of": "2026-10-14T04:00:00+00:00", "summary": {"bias": "BEARISH"}}
    second = {"kind": nc.KIND, "as_of": "2026-10-14T04:05:00+00:00", "summary": {"bias": "BULLISH"}}
    repo.save_nifty_context(second)
    repo.save_nifty_context(first)
    timeline, status = paper_replay.context_timeline(tmp_path / "decisions.db")(date(2026, 10, 14))
    assert status == "OK" and [c for _, c in timeline] == [first, second]
    assert paper_replay.context_timeline(tmp_path / "decisions.db")(date(2026, 10, 15))[1].startswith("UNAVAILABLE")
    assert sorted(c["as_of"] for c in _History().update(repo, date(2026, 10, 14))) == [first["as_of"], second["as_of"]]
