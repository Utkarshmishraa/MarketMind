"""T-190 per-trade historical backtest: blackout/rate limit, layers kept apart, statistics, lookup, risk gate."""
import asyncio
import copy
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ideas.ideas import risk_gate

from shared.contracts import risk_rules
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.core import load_config
from backtest.core import data as bt_data
from backtest.core import engine, lookup, stats

CONFIG = load_config()
RISK, RISK_VERSION = risk_rules.load_config()


def ist(*args):
    return datetime(*args, tzinfo=IST)


# ── config: nothing hardcoded ────────────────────────────────────────────────────────────────────────────────

def test_config_carries_blackout_rate_limit_and_periods():
    fetch = CONFIG["fetch"]
    assert fetch["blackout_ist"] == {"start": "CM_CAS.open-30m", "end": "FO.close+5m"}   # G8: 08:45-15:45 today
    assert 0 < fetch["rate_limit_per_second"] < 3          # below Kite's 3 requests/second
    # T-225 (R-071): 10 years of 5-minute bars, 2 years of 1-minute bars (D7 recommendation)
    assert fetch["intervals"]["5minute"]["days"] == 3650 and fetch["intervals"]["minute"]["days"] == 730
    assert fetch["intervals"]["5minute"]["chunk_days"] <= 100 and fetch["intervals"]["minute"]["chunk_days"] <= 60
    gate = RISK["idea_gate"]
    assert "historical_expectancy" in gate["checks"]["OPTION"]
    # T-775 (owner, 15 Oct): backtest_gate is non-holding (advisory, D-011), so the expectancy check is shown but non-blocking; it is
    # blocking only together with backtest_gate enforce (design 3.5).
    assert ("historical_expectancy" in gate["non_blocking_checks"]) == (RISK["backtest_gate"]["mode"] != "enforce")
    assert gate["min_backtest_trades"] > 0 and "min_backtest_expectancy_rupees" in gate


# ── blackout and pacing ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("moment,blocked", [
    (ist(2026, 10, 5, 8, 44), False), (ist(2026, 10, 5, 8, 45), True), (ist(2026, 10, 5, 12, 0), True),
    (ist(2026, 10, 5, 15, 44), True), (ist(2026, 10, 5, 15, 45), False), (ist(2026, 10, 3, 10, 0), False),
    # G8 #5: the trading-day answer, not a weekday list: Tue 20 Oct 2026 is an NSE holiday (no blackout; old: held),
    # Muhurat Sun 8 Nov 2026 trades 14:20-15:40 (blackout 13:50-15:45; old: none on a Sunday), and a weekday of a
    # year without a verified holiday list is UNKNOWN (held: fail closed)
    (ist(2026, 10, 20, 10, 0), False), (ist(2026, 11, 8, 14, 30), True), (ist(2026, 11, 8, 13, 49), False),
    (ist(2026, 11, 8, 13, 50), True), (ist(2027, 1, 4, 10, 0), True)])
def test_blackout_window(moment, blocked):
    assert bt_data.in_blackout(moment, CONFIG) is blocked


FREEZE_ANCHORS = ("CM_CAS.open-60m", "FO.close+5m")   # deploy/ops.conf FREEZE_START / FREEZE_END


@pytest.fixture
def freeze_anchors(monkeypatch):
    # T-3482: the change-freeze window comes from ops.conf only when the checkout has scripts/ + deploy/; a core-only
    # copy (or a container without MIA_FREEZE_*) holds the whole trading day (fail safe), so the pacer tests pin the
    # anchors the deploy passes instead of depending on which files the test checkout holds
    monkeypatch.setenv("MIA_FREEZE_START", FREEZE_ANCHORS[0])
    monkeypatch.setenv("MIA_FREEZE_END", FREEZE_ANCHORS[1])


def test_pacer_refuses_inside_blackout(freeze_anchors):
    pacer = bt_data.Pacer(CONFIG, now=lambda: ist(2026, 10, 5, 9, 0))
    with pytest.raises(bt_data.BlackoutReached):
        asyncio.run(pacer.wait())


def test_pacer_spaces_requests_by_the_configured_rate(freeze_anchors):
    config = {**CONFIG, "fetch": {**CONFIG["fetch"], "rate_limit_per_second": 20}}
    pacer = bt_data.Pacer(config, now=lambda: ist(2026, 10, 5, 3, 0))

    async def three():
        loop = asyncio.get_running_loop()
        start = loop.time()
        for _ in range(3):
            await pacer.wait()
        return loop.time() - start
    assert asyncio.run(three()) >= 2 / 20 * 0.9 and pacer.requests == 3


def test_fetch_inside_blackout_makes_no_request(tmp_path):
    def boom():
        raise AssertionError("no client may be created inside the blackout")
    result = asyncio.run(bt_data.fetch(CONFIG, tmp_path, now=lambda: ist(2026, 10, 5, 10, 0), client_factory=boom))
    assert result["status"] == "BLACKOUT" and result["requests"] == 0


class FakeResponse:
    def __init__(self, status, body=None, text=""):
        self.status_code, self._body, self.text = status, body, text

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeClient:
    def __init__(self, clock, step):
        self.calls, self.clock, self.step = [], clock, step

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        self.calls.append((url, params))
        self.clock[0] += self.step
        if url.endswith("/api/market/instruments/NSE"):
            return FakeResponse(200, {"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": "11", "tradingsymbol": "AAA", "segment": "NSE"},
                {"instrument_token": "22", "tradingsymbol": "BBB", "segment": "NSE"}]})
        start = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        return FakeResponse(200, {"provider": "KITE", "candles": [[start.strftime("%Y-%m-%dT09:15:00+0530"), 1, 2, 0.5, 1.5, 10]]})


class Settings:
    zerodha_api_key, zerodha_access_token, zerodha_api_base_url = "k", "t", "https://kite.invalid"


def _catalogue(root: Path, names=("AAA", "BBB")):
    rows = [{"tradingsymbol": f"{n}26OCT100CE", "instrument_token": i + 1, "name": n, "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 50} for i, n in enumerate(names)]
    (root / "catalogue").mkdir(parents=True)
    (root / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")


def test_fetch_stops_at_the_blackout_and_resumes(tmp_path, monkeypatch):
    # T-3225 follow-up: a fetch also refuses in the change freeze (08:15 on); this test's window is the blackout's
    # own start, so the freeze is set after it (test_t3225_minute_span_fetch.py tests the freeze)
    monkeypatch.setenv("MIA_FREEZE_START", "09:00")
    monkeypatch.setenv("MIA_FREEZE_END", "15:45")
    _catalogue(tmp_path)
    # Legacy one-file-per-symbol storage (the gzip_yearly path has its own test in test_backtest_gate_cache.py).
    config = {**CONFIG, "data": {**CONFIG["data"], "storage": "json"},
              "fetch": {**CONFIG["fetch"], "rate_limit_per_second": 1000, "order": ["day"],
                        "intervals": {"day": {"days": 30, "chunk_days": 1900}}}}
    # Starts 08:44:58 IST; every request advances the clock 1 s, so the blackout begins mid-run.
    clock = [ist(2026, 10, 5, 8, 44, 58).timestamp()]
    now = lambda: datetime.fromtimestamp(clock[0], timezone.utc)
    client = FakeClient(clock, 1)
    result = asyncio.run(bt_data.fetch(config, tmp_path, now=now, client_factory=lambda: client, settings=Settings()))
    assert result["status"] == "STOPPED" and "blackout" in result["detail"]
    written = list((tmp_path / "backtest" / "day").glob("*.json"))
    assert [p.name for p in written] == ["AAA.json"]          # first symbol complete, second not started
    assert not list((tmp_path / "backtest" / "day").glob("*.tmp"))
    # Evening re-run: AAA is already covered, only BBB is fetched.
    clock[0] = ist(2026, 10, 5, 16, 0).timestamp()
    client2 = FakeClient(clock, 1)
    result = asyncio.run(bt_data.fetch(config, tmp_path, now=now, client_factory=lambda: client2, settings=Settings()))
    assert result["status"] == "COMPLETE" and result["written"]["day"] == 2  # AAA tail + BBB
    assert "Authorization" not in json.dumps(result) and "token" not in json.dumps(result).lower().replace("instrument_token", "")


def test_missing_spans():
    start, end = ist(2026, 1, 1), ist(2026, 3, 1)
    assert bt_data.missing_spans({}, start, end) == [(start, end)]
    meta = {"from": ist(2026, 2, 1).isoformat(), "to": ist(2026, 2, 15).isoformat()}
    assert bt_data.missing_spans(meta, start, end) == [(start, ist(2026, 2, 1)), (ist(2026, 2, 15), end)]


# ── modelled premiums and contracts ──────────────────────────────────────────────────────────────────────────

def test_expiry_calendar_moves_to_tuesday_in_september_2025():
    model = CONFIG["engine"]["modelled"]
    assert engine.modelled_expiries("RELIANCE", date(2025, 7, 1), model)[0] == date(2025, 7, 31)   # Thursday
    assert engine.modelled_expiries("RELIANCE", date(2026, 10, 5), model)[0] == date(2026, 10, 27)  # Tuesday
    weekly = engine.modelled_expiries("NIFTY", date(2026, 10, 5), model)
    # T-377: Tuesday 20 Oct 2026 is an exchange holiday, so that expiry moves to Monday 19 Oct (previous trading day)
    assert weekly[0] == date(2026, 10, 6) and all(d.weekday() == 1 or d in (date(2026, 10, 19), date(2026, 11, 9), date(2026, 11, 23)) for d in weekly)
    assert date(2026, 10, 20) not in weekly


def test_t601_same_month_weeklies_have_distinct_names_and_expiry_pricing():
    model = CONFIG["engine"]["modelled"]
    session = date(2026, 10, 5)
    weeklies = [expiry for expiry in engine.modelled_expiries("NIFTY", session, model)
                if expiry.year == 2026 and expiry.month == 10][:2]
    assert weeklies == [date(2026, 10, 6), date(2026, 10, 13)]

    contracts = engine.modelled_contracts("NIFTY", session, 25000, 50, model, engine.lot_reader("NIFTY", session, model, 25))
    pair = [contract for contract in contracts if contract.expiry in weeklies and contract.strike == 25000
            and contract.option_type == "CE"]
    assert len(pair) == 2
    assert len({contract.tradingsymbol for contract in pair}) == 2

    bar = Bar(ist(2026, 10, 5, 10, 0), 25000, 25010, 24990, 25000, 1)
    premiums = {contract.expiry: engine.premium_bars([bar], contract, 0.3, 0.065, 5)[0].close
                for contract in pair}
    assert premiums[weeklies[0]] < premiums[weeklies[1]]


def test_t601_modelled_index_replay_does_not_require_historical_nfo_catalogue(monkeypatch):
    session = date(2026, 10, 5)
    bar = Bar(ist(2026, 10, 5, 9, 15), 25000, 25010, 24990, 25000, 100)
    daily = [
        Bar(ist(2026, 9, 1) + timedelta(days=offset), 24900, 25000, 24800, 24950, 1)
        for offset in range(30)
    ]
    prior = daily[-1].session
    current_contract = Contract("NIFTY26OCT25000CE", 7, "NIFTY", date(2026, 10, 27), 25000, "CE", 65)

    class CacheWithoutArchivedCatalogues:
        def bars(self, interval, symbol):
            return [bar] if interval == "5minute" else []

        def daily(self, symbol):
            return daily

        def contracts(self):
            # Today's catalogue is used only for the documented current-lot rupee scale.
            return {"NIFTY": [current_contract]}

    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, rows: [SimpleNamespace(session=prior, atr=100)])
    monkeypatch.setattr(engine, "realised_vol", lambda rows, model: 0.25)
    monkeypatch.setattr(engine, "modelled_expiries", lambda *args, **kwargs: [date(2026, 10, 13)])
    ctx = SimpleNamespace(
        history_from=date(2018, 1, 1),   # owner 13 Nov 2026: backtest.yaml history_from
        cache=CacheWithoutArchivedCatalogues(),
        model=CONFIG["engine"]["modelled"],
        config={},
        families=set(),
        horizon=1,
        costs={},
        labelling={},
        lots=1,
        rate=0.065,
        params={},
    )

    assert engine.modelled_trades(ctx, "NIFTY", "5minute", lambda _: None) == []


def test_premium_bars_follow_the_underlying_extremes():
    bar = Bar(ist(2026, 10, 1, 10, 0), 100, 103, 98, 101, 5)
    ce = Contract("X~MODEL", 1, "X", date(2026, 10, 27), 102, "CE", 50)
    pe = Contract("Y~MODEL", 2, "X", date(2026, 10, 27), 98, "PE", 50)
    c = engine.premium_bars([bar], ce, 0.3, 0.065, 5)[0]
    p = engine.premium_bars([bar], pe, 0.3, 0.065, 5)[0]
    assert c.low <= c.open <= c.high and c.low <= c.close <= c.high
    assert p.low <= p.open <= p.high and p.high > p.close  # PE high comes from the underlying low


def test_realised_vol_proxy_is_clipped():
    model = CONFIG["engine"]["modelled"]
    flat = [Bar(ist(2026, 9, 1) + timedelta(days=i), 100, 100, 100, 100, 1) for i in range(30)]
    assert engine.realised_vol(flat, model) == model["iv_floor"]
    assert engine.realised_vol(flat[:3], model) is None


def test_resample_and_coarse_bar_timing():
    minutes = [Bar(ist(2026, 10, 1, 9, 15) + timedelta(minutes=i), 100 + i, 101 + i, 99 + i, 100.5 + i, 1)
               for i in range(10)]
    five = engine.resample(minutes, 5)
    assert [b.ts.time().isoformat() for b in five] == ["09:15:00", "09:20:00"]
    assert five[0].high == 105 and five[0].low == 99 and five[0].volume == 5


# ── statistics: layers never mixed, holdout separate ─────────────────────────────────────────────────────────

def trade(session, net, outcome="T1_BEFORE_STOP", layer="MODELLED", interval="5minute", symbol="AAA", t1=12.0):
    return {"layer": layer, "interval": interval, "symbol": symbol, "family": "STAGED_BREAKOUT", "side": "CE",
            "session": session, "entry_at": f"{session}T10:00:00+05:30", "outcome": outcome, "net_rupees": net,
            "time_to_t1_minutes": t1 if outcome == "T1_BEFORE_STOP" else None, "ambiguous": False,
            "regime": "TREND_UP", "contract": "AAA~MODEL"}


def test_summary_numbers():
    rows = [trade("2026-01-01", 100), trade("2026-01-01", -300, "STOP_FIRST"), trade("2026-01-02", 50, "NEITHER"),
            trade("2026-01-03", 200), trade("2026-01-04", -100, "STOP_FIRST")]
    s = stats.summarise(rows)
    assert s["n"] == 5 and s["t1_before_stop"] == 2 and s["stop_first"] == 2 and s["neither"] == 1
    assert s["t1_rate"] == 0.4 and s["expectancy_rupees"] == -10 and s["total_rupees"] == -50
    assert s["worst_trade_rupees"] == -300 and s["worst_day_rupees"] == -200 and s["worst_day"] == "2026-01-01"
    assert s["max_drawdown_rupees"] == 300 and s["avg_time_to_t1_minutes"] == 12.0 and s["sessions"] == 4


def test_build_keeps_layers_apart_and_splits_holdout():
    rows = [trade(f"2026-11-{d:02d}", 10 * d) for d in range(1, 9)]
    rows += [trade("2026-11-03", -999, "STOP_FIRST", layer="REAL_OPTION", interval="minute")]
    out = stats.build(rows, CONFIG, holdout_fraction=0.25)
    assert set(out["layers"]) == {"MODELLED|5minute", "REAL_OPTION|minute"}
    m = out["symbols"]["AAA"]["STAGED_BREAKOUT|CE"]["MODELLED|5minute"]
    assert m["development"]["n"] == 4 and m["holdout"]["n"] == 2
    assert m["holdout"]["from"] == "2026-11-07"                       # post-calibration 25 %, after embargo
    real = out["symbols"]["AAA"]["STAGED_BREAKOUT|CE"]["REAL_OPTION|minute"]
    # One session remains development; never pooled with MODELLED.
    assert real["development"]["n"] == 1 and real["holdout"]["n"] == 0 and real["development"]["worst_trade_rupees"] == -999
    assert out["universe"]["STAGED_BREAKOUT|CE"]["MODELLED|5minute"]["development"]["worst_trade_rupees"] == 10
    assert out["regime"]["STAGED_BREAKOUT|CE"]["TREND_UP"]["MODELLED|5minute"]["development"]["n"] == 4


# ── lookup ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_lookup_unavailable_and_ok(tmp_path):
    path = tmp_path / "stats.json"
    missing = lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION", config=CONFIG, stats_path=path)
    assert missing["status"] == "UNAVAILABLE" and "no backtest statistics" in missing["reason"]
    assert lookup.backtest_for("AAA", "EQUITY_BREAKOUT", "CE", "EQUITY", config=CONFIG)["status"] == "UNAVAILABLE"
    rows = [trade(f"2026-11-{d:02d}", 10 * d) for d in range(1, 9)] + [trade("2026-11-02", 5, layer="REAL_OPTION",
                                                                              interval="minute", symbol="BBB")]
    stats.write(stats.build(rows, CONFIG, holdout_fraction=0.25), path)
    got = lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION", config=CONFIG, stats_path=path)
    assert got["status"] == "OK" and got["primary"] == "MODELLED|5minute"
    assert got["layers"]["MODELLED|5minute"]["symbol"]["development"]["n"] == 4
    assert got["layers"]["REAL_OPTION|minute"]["symbol"]["development"] is None   # AAA has no real-option trades
    assert got["layers"]["REAL_OPTION|minute"]["universe"]["development"]["n"] == 1
    path.write_text("{not json", encoding="utf-8")
    broken = lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION", config=CONFIG, stats_path=path)
    assert broken["status"] == "UNAVAILABLE"                                       # never raises


# ── risk gate: advisory, never blocks ────────────────────────────────────────────────────────────────────────

def gate_item():
    return {"event_id": "i1-ACTIVATED", "event_at": "2026-10-01T10:30:00+05:30", "category": "OPTION_IDEA",
            "payload": {"idea_id": "i1", "event_type": "ACTIVATED", "price": 10.0, "kind": "OPTION",
                        "detail": {"stop": 9.0, "targets": [11.6, 13.0]},
                        "contract": {"lot_size": 100, "option_type": "CE", "underlying": "TESTSTOCK",
                                     "expiry": "2026-10-27"}}}   # T-362: a contract without an expiry is UNAVAILABLE


def backtest(n, expectancy, layer="MODELLED|5minute"):
    dev = {"n": n, "expectancy_rupees": expectancy, "t1_rate": 0.5, "from": "2025-01-01", "to": "2026-06-01"}
    return {"status": "OK", "primary": layer, "layers": {layer: {"symbol": {"development": dev, "holdout": None}}}}


# The enforce-era policy (backtest_gate enforce, historical_expectancy blocking), kept explicit so its fail-closed
# behaviour stays tested while the committed policy is advisory (D-011).
ENFORCE_RISK = copy.deepcopy(RISK)
ENFORCE_RISK["backtest_gate"]["mode"] = "enforce"
ENFORCE_RISK["idea_gate"]["non_blocking_checks"] = [
    c for c in RISK["idea_gate"]["non_blocking_checks"] if c != "historical_expectancy"]


def evaluate(bt, risk=None):
    context = {"day_ideas": [], "day_state": {"daily_loss_rupees": 0.0, "source": "test"},
               "ban": {"date": "2026-10-01", "loaded": True, "symbols": set()},
               "config_version": RISK_VERSION, "backtest": bt}
    result = risk_gate.evaluate(gate_item(), context, risk or RISK)
    return result, {c["name"]: c for c in result["checks"]}["historical_expectancy"]


def test_historical_expectancy_never_decides_the_verdict_even_under_the_enforce_policy():
    """D-013 (owner 12 Nov 2026: no alert blocked for backtest reasons): the evidence check is still computed and shown,
    but it is information only in code, even when the config drops it from non_blocking_checks. Old code: a losing or
    missing backtest made the verdict BLOCK / UNAVAILABLE."""
    minimum = RISK["idea_gate"]["min_backtest_trades"]
    result, check = evaluate(backtest(minimum, 250.0), ENFORCE_RISK)
    assert check["status"] == "PASS" and check["value"] == 250.0
    for bt, status in ((backtest(minimum, -400.0), "FAIL"), (backtest(minimum - 1, -400.0), "UNAVAILABLE"),
                       (None, "UNAVAILABLE")):
        result, check = evaluate(bt, ENFORCE_RISK)
        assert check["status"] == status and check["non_blocking"] is True
        assert "historical_expectancy" not in result["unavailable"] and "historical_expectancy" not in result["hard_failures"]
        assert not any(r.startswith("Backtest expectancy") for r in result["reasons"])


def test_historical_expectancy_is_shown_but_not_blocking_under_the_advisory_policy():
    """T-775: a losing or missing backtest is visible on the card but never decides the verdict."""
    advisory = copy.deepcopy(ENFORCE_RISK)
    advisory["backtest_gate"]["mode"] = "advisory"
    advisory["idea_gate"]["non_blocking_checks"] = ["historical_expectancy", *ENFORCE_RISK["idea_gate"]["non_blocking_checks"]]
    minimum = RISK["idea_gate"]["min_backtest_trades"]
    result, check = evaluate(backtest(minimum, -400.0), advisory)
    assert check["status"] == "FAIL" and check.get("non_blocking") is True
    assert "historical_expectancy" not in (result.get("unavailable") or [])


def test_historical_expectancy_prefers_real_option_when_it_has_enough_trades():
    minimum = RISK["idea_gate"]["min_backtest_trades"]
    bt = backtest(minimum, -10.0, "MODELLED|5minute")
    bt["layers"]["REAL_OPTION|minute"] = {"symbol": {"development": {"n": minimum, "expectancy_rupees": 99.0,
                                                                     "t1_rate": 0.6, "from": "a", "to": "b"}}}
    _, check = evaluate(bt)
    assert check["status"] == "PASS" and "REAL_OPTION" in check["reason"]


# ── inbox: item["backtest"] attached, read-only, never breaks the inbox ──────────────────────────────────────

def test_inbox_items_carry_the_backtest(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from ideas.api import create_app
    from ideas.ideas.store import IdeaStore
    from ideas.tests.test_ideas_engine import option_idea
    from ideas.tests.test_runtime import make_settings
    from ideas.tests.test_backtest_gate_advisory import committed_gate_mode

    committed_gate_mode(monkeypatch, "advisory")   # T-2077: no gate cache; enforce_negative would hold the card
    root = tmp_path / "data"
    rows = [dict(trade(f"2026-11-{d:02d}", 10 * d, symbol="X"), family="F", side="PE") for d in range(1, 9)]
    stats.write(stats.build(rows, CONFIG, holdout_fraction=0.25), root / "backtest" / "stats.json")
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))
    lookup.write_view()                               # T-3004: the jobs loop writes the view the ideas service reads
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.save_ideas([option_idea()])                 # symbol X, family F, PE contract
    with TestClient(create_app(settings)) as client:
        # T-566: the row is LAPSED (old event), so the list carries the light shape; view=full has the block
        item = client.get("/api/ideas/inbox", params={"view": "full"}).json()["items"][0]
        assert item["backtest"]["status"] == "OK" and item["backtest"]["primary"] == "MODELLED|5minute"
        assert item["backtest"]["layers"]["MODELLED|5minute"]["symbol"]["development"]["n"] == 4
        checks = {c["name"]: c for c in item["risk_gate"]["checks"]}
        assert checks["historical_expectancy"]["status"] == "UNAVAILABLE"   # 4 trades < min_backtest_trades
        # T-362: not PASS (Insight is down: no live quote, fail closed), and never because of the advisory backtest
        assert item["risk_gate"]["verdict"] in ("BLOCK", "UNAVAILABLE")
        # blocking (listed as unavailable) only under the enforce policy; shown but non-blocking in advisory
        blocking = "historical_expectancy" not in RISK["idea_gate"]["non_blocking_checks"]
        assert ("historical_expectancy" in item["risk_gate"]["unavailable"]) == blocking

        def broken(*_, **__):
            raise RuntimeError("boom")
        from shared.contracts import backtest_lookup
        monkeypatch.setattr(backtest_lookup, "read", broken)
        from ideas.ideas.router import shared as router_shared
        monkeypatch.setattr(router_shared, "kept_clock", lambda: float("inf"))   # past the kept-list window
        response = client.get("/api/ideas/inbox", params={"view": "full"})
        assert response.status_code == 200 and response.json()["items"][0]["backtest"]["status"] == "UNAVAILABLE"
