"""T-1389 (Test a day 4/8): bars and quotes ports of the ideas engine.

Live: nothing installed, the engine's bar and quote reads take their old paths. Replay (replay_lab.sandbox.ports): the
recorded day's 1-minute bars (Kite candle JSON or the engine's Parquet) and the quote tape, read on the clock seam with
no look-ahead (no bar closing, no quote received or stamped, after the clock), and a contract with nothing recorded
is a DATA_GAP, never a price. Fixture data only (SIMULATED recorded day), fixed clock."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from orchestrator import bar_source, clock as clk
from orchestrator.candles import KiteHistoryError
from orchestrator.ideas import liquidity, ports
from orchestrator.ideas import service as service_module
from orchestrator.ideas.barcache import BarCache
from orchestrator.ideas.service import IdeasService
from orchestrator.ideas.pacing import PassTuning
from quote_tape import TapeReplay
from replay_lab.sandbox.ports import RecordedBars, ReplayBars, ReplayQuotes

IST = clk.IST
SESSION = date(2026, 10, 22)
TOKEN, OPT_TOKEN, UNRECORDED = 408065, 12345678, 999
CONTRACT = "INFY26OCT1500CE"
LIMITS = {"max_bid_ask_spread_percent": 5.0, "min_option_volume": 1, "min_option_oi": 1}


def at(hhmm: str, second: int = 0) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(2026, 10, 22, h, m, second, tzinfo=IST)


def kite_rows(first: str, minutes: int, price: float = 1500.0) -> list[list]:
    start, out = at(first), []
    for i in range(minutes):
        ts = (start + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530")
        p = price + i
        out.append([ts, p, p + 0.5, p - 0.5, p + 0.25, 1000 + i])
    return out


@pytest.fixture
def recorded(tmp_path):
    """SIMULATED recorded day: INFY 1m bars 09:15-09:44 (minute_history), the option's 1m bars 09:15-09:29
    (options_minute), a previous-day file of a day bar, and a quote tape for the option."""
    for folder, name, rows in (("minute_history/minute", "INFY", kite_rows("09:15", 30)),
                               ("universe/options_minute", CONTRACT, kite_rows("09:15", 15, 20.0))):
        path = tmp_path / folder / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        prev = [["2026-10-21T15:29:00+0530", 1, 1, 1, 1, 1]]   # an earlier session: closed before the clock (T-1390)
        later = [["2026-10-23T09:15:00+0530", 9, 9, 9, 9, 9]]  # a later session in the same file: never served
        path.write_text(json.dumps({"candles": prev + rows + later}), encoding="utf-8")
    tape = tmp_path / "live_sessions" / SESSION.isoformat() / "desk_quotes.ndjson"
    tape.parent.mkdir(parents=True)
    lines = []
    for received, stamp, ltp in (("09:20:05", "09:20:04", 21.5), ("09:21:05", "09:21:04", 22.5),
                                 ("09:22:05", "09:22:30", 23.5)):   # the last one is stamped after it was received
        h, m, s = (int(x) for x in received.split(":"))
        sh, sm, ss = (int(x) for x in stamp.split(":"))
        lines.append(json.dumps({"r": datetime(2026, 10, 22, h, m, s, tzinfo=IST).isoformat(), "q": quote_body(
            datetime(2026, 10, 22, sh, sm, ss, tzinfo=IST).isoformat(), ltp)}))
    tape.write_text("\n".join(lines) + "\n", encoding="utf-8")
    bars = ReplayBars(RecordedBars(tmp_path, SESSION), {TOKEN: "INFY", OPT_TOKEN: CONTRACT, 777: "NOTRECORDED"})
    return bars, ReplayQuotes(TapeReplay([tape]), bars)


def quote_body(ts: str, ltp: float) -> dict:
    return {"source": "KITE_WS_LIVE", "provider": "KITE", "timestamp": ts, "tradingsymbol": CONTRACT,
            "underlying": "INFY", "strike": 1500.0, "option_type": "CE", "expiry": "2026-10-27", "lot_size": 400,
            "leg": {"strikePrice": 1500.0, "tradingsymbol": CONTRACT, "bidprice": ltp - 0.1, "askPrice": ltp + 0.1,
                    "lastPrice": ltp, "totalTradedVolume": 400_000, "openInterest": 800_000}}


@pytest.fixture
def manual(monkeypatch):
    clock = clk.ManualClock(at("09:20", 30))
    monkeypatch.setattr(clk, "_current", clock)
    return clock


def run(coro):
    return asyncio.run(coro)


def test_data_ports_live_default_is_nothing_installed():
    assert ports.bars() is None and ports.quotes() is None


def test_data_ports_live_history_path_unchanged(monkeypatch):
    """No port: _history still goes through bar_source.read_candles with the engine reader and the limited history."""
    seen = []

    async def read_candles(token, interval, start, end, *, history, engine, client, caller):
        seen.append((token, interval, engine, client))
        return []
    monkeypatch.setattr(bar_source, "read_candles", read_candles)
    service = IdeasService.__new__(IdeasService)
    service.engine_bars, service.manager = "ENGINE", type("M", (), {"client": "CLIENT"})()
    assert run(service._history(TOKEN, "1m", at("09:15"), at("09:20"))) == []
    assert seen == [(TOKEN, "1m", "ENGINE", "CLIENT")]


def test_data_ports_replay_bars_never_after_the_clock(recorded, manual):
    bars, _ = recorded
    one = run(bars.candles(TOKEN, "1m", at("09:00"), at("15:30")))
    assert [c.open_time.astimezone(IST).strftime("%H:%M") for c in one] == ["09:15", "09:16", "09:17", "09:18", "09:19"]
    five = run(bars.candles(TOKEN, "5m", at("09:00"), at("15:30")))
    assert [c.open_time.astimezone(IST).strftime("%H:%M") for c in five] == ["09:15"]
    assert five[0].high == max(c.high for c in one) and five[0].close == one[-1].close   # resampled from the 1m bars
    for step in range(0, 40 * 60, 37):                    # every clock position: nothing after it, nothing missing
        now = manual.set(max(manual.now(), at("09:20", 30) + timedelta(seconds=step)))
        for interval in ("1m", "5m", "15m"):
            got = run(bars.candles(TOKEN, interval, at("09:15"), at("15:30")))
            assert all(c.is_closed and c.close_time <= now for c in got), (interval, now)
        got_1m = run(bars.candles(TOKEN, "1m", at("09:15"), at("15:30")))
        expected = [c for c in bars.recorded.minute("INFY") if c.close_time <= now and c.open_time >= at("09:15")]
        assert got_1m == expected
    days = {c.open_time.astimezone(IST).date() for c in bars.recorded.minute("INFY")}
    assert days == {SESSION - timedelta(days=1), SESSION}   # T-1390: the lookback is served, a later session never


def test_data_ports_replay_bars_window_is_by_open_time(recorded, manual):
    bars, _ = recorded
    manual.set(at("09:40"))
    got = run(bars.candles(TOKEN, "1m", at("09:30"), at("09:32")))
    assert [c.open_time.astimezone(IST).strftime("%H:%M") for c in got] == ["09:30", "09:31", "09:32"]


def test_data_ports_unrecorded_contract_is_a_data_gap(recorded, manual):
    bars, _ = recorded
    for token in (UNRECORDED, 777):
        with pytest.raises(ports.DataGap) as gap:
            run(bars.candles(token, "1m", at("09:15"), at("09:20")))
        assert isinstance(gap.value, KiteHistoryError) and str(gap.value).startswith("DATA_GAP")
    assert set(bars.gaps) == {f"token:{UNRECORDED}", "1m:NOTRECORDED"}


def test_data_ports_replay_quotes_never_after_the_clock(recorded, manual):
    _, quotes = recorded
    early = run(quotes.option_quotes([CONTRACT], {}))
    quote, reason = early[CONTRACT]
    assert reason is None and quote["leg"]["lastPrice"] == 21.5 and quote["source"] == "KITE_WS_LIVE"
    assert quote["replay"]["session"] == SESSION.isoformat()
    manual.set(at("09:21", 4))                              # 09:21:05 not received yet
    assert run(quotes.option_quotes([CONTRACT], {}))[CONTRACT][0]["leg"]["lastPrice"] == 21.5
    manual.set(at("09:21", 5))
    assert run(quotes.option_quotes([CONTRACT], {}))[CONTRACT][0]["leg"]["lastPrice"] == 22.5
    manual.set(at("09:22", 10))                             # received 09:22:05 but stamped 09:22:30: not yet
    quote, reason = run(quotes.option_quotes([CONTRACT], {}))[CONTRACT]
    assert quote is None and reason.startswith("DATA_GAP") and "stamped after" in reason


def test_data_ports_quote_before_the_first_one_and_never_quoted_are_gaps(recorded, monkeypatch):
    _, quotes = recorded
    monkeypatch.setattr(clk, "_current", clk.ManualClock(at("09:20")))
    answers = run(quotes.option_quotes([CONTRACT, "INFY26OCT1600CE"], {}))
    assert answers[CONTRACT][0] is None and answers[CONTRACT][1].startswith("DATA_GAP: no recorded quote")
    assert answers["INFY26OCT1600CE"] == (None, "DATA_GAP: INFY26OCT1600CE was never quoted on the recorded tape")


def test_data_ports_liquidity_gate_reads_the_port_and_never_the_network(recorded, manual, monkeypatch):
    _, quotes = recorded

    async def no_network(*args, **kwargs):
        raise AssertionError("a live quote source was called during a replay")
    monkeypatch.setattr(liquidity, "_load_batch", no_network)
    monkeypatch.setattr(liquidity, "_get_json", no_network)
    from orchestrator.ideas import ws_quotes
    monkeypatch.setattr(ws_quotes, "fetch", no_network)
    contract = {"tradingsymbol": CONTRACT, "underlying": "INFY", "strike": 1500.0, "option_type": "CE",
                "expiry": "2026-10-27", "lot_size": 400, "instrument_token": OPT_TOKEN}
    unseen = {**contract, "tradingsymbol": "INFY26OCT1600CE", "strike": 1600.0}
    liquidity.reset_quote_state()

    async def read():
        snapshot = await liquidity.prefetch_contract_quotes([contract, unseen])
        return (snapshot, await liquidity.option_quote("INFY", contract, LIMITS),
                await liquidity.option_quote("INFY", unseen, LIMITS))
    try:
        with ports.use(quotes=quotes):
            snapshot, judged, missing = run(read())
    finally:
        for symbol in (CONTRACT, "INFY26OCT1600CE"):
            liquidity.CACHE.pop(liquidity._quote_key(symbol), None)
            liquidity.CACHE.pop(liquidity._live_key(symbol), None)
    assert snapshot[CONTRACT][1] is None, snapshot
    assert snapshot[CONTRACT][0]["leg"]["lastPrice"] == 21.5
    assert judged["verdict"] == liquidity.OK and judged["ltp"] == 21.5     # judged as live judged the recorded quote
    assert missing["verdict"] == liquidity.NO_QUOTE and "DATA_GAP" in "; ".join(missing["reasons"])


def test_data_ports_service_history_reads_the_port_and_skips_a_gap(recorded, manual):
    bars, _ = recorded
    service = IdeasService.__new__(IdeasService)
    service.cache, service.tuning = BarCache(), PassTuning()
    service.token_names = {}
    with ports.use(bars=bars):
        got = run(service._history(TOKEN, "1m", at("09:15"), at("09:30")))
        assert [b.ts.astimezone(IST).strftime("%H:%M") for b in got] == ["09:15", "09:16", "09:17", "09:18", "09:19"]
        done = run(service._prefetch([(TOKEN, "1m", at("09:15")), (UNRECORDED, "1m", at("09:15"))], manual.now(),
                                     urgent=True))
    assert done == [True, False]                     # the gap is skipped (cache kept, symbol skipped), never priced
    assert [b.close for b in service.cache.bars(TOKEN, "1m", at("09:15"))] == [b.close for b in got]


def test_data_ports_quote_screen_reads_the_port(recorded, manual, monkeypatch):
    bars, quotes = recorded

    async def no_kite(*args, **kwargs):
        raise AssertionError("the live quote screen was called during a replay")
    monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", no_kite)

    class NoCredentials:
        def zerodha_credentials(self):
            raise AssertionError("credentials were read during a replay")
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.manager, service.settings = PassTuning(quote_screen=True), NoCredentials(), None
    prev = type("Prev", (), {"high": 1510.0, "low": 1400.0, "atr": 10.0})()

    async def warm(symbols, today):
        return None
    monkeypatch.setattr(service, "_warm_prev", warm)
    monkeypatch.setattr(service, "_prev_context", lambda symbol, today: prev)
    with ports.use(bars=bars, quotes=quotes):
        distances = run(service._hot_symbols(SESSION, [("INFY", TOKEN, "CE"), ("TCS", 1, "CE")]))
    last_close = bars.recorded.minute("INFY")[5].close    # 09:19 bar (after the 21 Oct one), the last closed by 09:20:30
    assert distances["INFY"] == pytest.approx((1510.0 - last_close) / 10.0)
    assert distances["TCS"] is None and "NSE:TCS" in quotes.gaps


def test_data_ports_use_restores_live():
    with ports.use(bars="B", quotes="Q"):
        assert ports.bars() == "B" and ports.quotes() == "Q"
    assert ports.bars() is None and ports.quotes() is None
