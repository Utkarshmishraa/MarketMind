"""T-3144 (OWNER DECISION 6 Nov 2026): the owner's named setups as live alerts, not proven and saying so.

Old code: no such setups; the gateway took a 5-minute 44 EMA signal only, and a family needed certification before it could alert.
Fixed clock and mocked bars; nothing reads the network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from ideas.ideas import card_readiness, my_strategies as my
from ideas.ideas.lifecycle import HOLD_TO_NEXT_OPEN
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.signal_router import SignalIn
from ideas.tests.test_signal_router import Harness, cfg_file, no_gate_block  # noqa: F401 - fixtures

DAY = date(2026, 11, 3)        # a normal Tuesday session
MUHURAT = date(2026, 11, 8)    # Sun 8 Nov 2026: continuous from 14:20 (NSE/FAOP/76940)
LINE = "My strategy, not proven: its grade says what the evidence found"
OWN_METHOD = ("late-day-index-calls", "strong-running-trend")
REAL = Path(__file__).resolve().parents[2] / "config" / "my_strategies.yaml"
FIRST_FIVE = ["stock-breakout-ema-45", "stock-breakdown-ema-30", "other-index-breakdown-dema-45",
              "banknifty-breakdown-dema-15", "index-breakout-ema-45"]


def at(day: date, hhmm: str) -> datetime:
    h, m = hhmm.split(":")
    return datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=IST)


def strategy_raw(family="MY_TEST", name="Test cross", enabled=True, direction="breakout", universe="all", config=None, **over) -> dict:
    extras = {"direction": {"enabled": True, "side": direction}}
    if universe != "all":
        extras["who"] = {"enabled": True, "kind": universe}
    settings = {"timeframe_minutes": 15, "ema": {"average": "EMA", "fast": 3, "slow": 5, "cross_within_bars": 1},
                "volume": {"enabled": False}, "supertrend": {"require_green": False}, **(config or {}), "extras": extras}
    return {"id": family[3:].lower(), "name": name, "status": "live" if enabled else "research",
            "evidence": "Did not beat the luck test.", "backtest": {"net_r": 0.1, "trades": 10, "win_pct": 50}, "settings": settings, **over}


def settings(tmp_path, *strategies, **over) -> my.Settings:
    data = {"schema_version": 1, "enabled": True, "line": LINE, "index_roots": ["NIFTY", "BANKNIFTY"], "max_signal_age_min": 15,
            "run_minutes_after_close": 4, "entry_until_minutes_before_exit": 5, "warm_days": 21, "min_minute_share": 0.5, "stop_atr": 1.0,
            "strategies": list(strategies or (strategy_raw(),)), **over}
    path = tmp_path / "my_strategies.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return my.load(path)


def history(direction: int = -1, sessions: int = 8) -> list[Bar]:
    """Closed 15-minute bars drifting ``direction``, so the fast line sits on the far side of the slow one at today's open."""
    out, price = [], 1000.0
    day = date(2026, 10, 20)
    made = 0
    while made < sessions:
        if day.weekday() < 5:
            made += 1
            for k in range(25):
                ts = at(day, "09:15") + timedelta(minutes=15 * k)
                out.append(Bar(ts, price, price + 2, price - 2, price + direction * 0.5, 1000))
                price += direction * 0.5
        day += timedelta(days=1)
    return out


def minutes(day: date, start: str, count: int, price: float, step: float, volume: float = 100) -> list[Bar]:
    return [Bar(at(day, start) + timedelta(minutes=i), price + i * step, price + i * step + 1, price + i * step - 1,
                price + (i + 1) * step, volume) for i in range(count)]


def cross_row(symbol="AAA", is_index=False, day=DAY, start="09:15", count=15, step=8.0) -> my.Row:
    """History falling, then a sharp rise today: EMA 3 crosses above EMA 5 on today's first closed candle."""
    old = history(-1)
    return my.Row(symbol, is_index, my.series_of(old, minutes(day, start, count, old[-1].close, step), day), "2026-11-24", 1)


# ── config ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_file_is_valid_and_the_owner_five_come_first_each_saying_it_did_not_beat_luck():
    loaded = my.load(REAL)
    assert loaded.problems == () and loaded.enabled and loaded.line == LINE
    assert [s.id for s in loaded.strategies[:5]] == FIRST_FIVE
    assert len(loaded.strategies) == 22   # owner 12 Nov: dema-10-20-60-breakout off live (research); T-3165: eight rows of the owner's index rule; T-3176: two of the held-back line; owner 7 Nov: two stock holds
    assert {"index-ema-9-20-45-breakout", "index-ema-9-20-45-breakdown"} <= {s.id for s in loaded.strategies}
    assert all("holds overnight" in by_id.live_note for by_id in loaded.strategies if by_id.id in ("late-day-index-calls", "strong-running-trend"))
    for s in loaded.strategies:
        assert s.family.startswith("MY_") and s.config["calibration"] == "UNCALIBRATED"
        assert ("luck" in s.evidence or s.id in OWN_METHOD)
    by = {s.id: s for s in loaded.strategies}
    one = by["stock-breakout-ema-45"].config
    assert (one["timeframe_minutes"], one["ema"]["average"], one["ema"]["fast"], one["ema"]["slow"]) == (45, "DEMA", 9, 20)
    assert one["ema"]["only_that_candle"] is True
    assert one["extras"]["adx"]["min"] == 25.0 and one["volume"]["min_ratio"] == 1.5
    assert one["extras"]["days_to_expiry"]["enabled"] is False   # owner 6 Nov: off live, stated on the alert
    assert by["stock-breakout-ema-45"].live_note == "Without the expiry filter"
    assert by["stock-breakdown-ema-30"].stop_atr == 0.75 and by["stock-breakdown-ema-30"].target_atr == 3.0
    assert by["stock-breakout-ema-45"].target_atr is None and by["banknifty-breakdown-dema-15"].watchlist == frozenset({"BANKNIFTY"})
    assert "KOTAKBANK" in by["stock-breakout-ema-45"].watchlist and "SENSEX" in by["other-index-breakdown-dema-45"].watchlist   # owner 13 Nov 2026
    two = by["stock-breakdown-ema-30"].config
    assert two["ema"]["slow"] == 17 and two["extras"]["adx"]["rising"] and two["extras"]["gap"]["side"] == "with"
    assert by["banknifty-breakdown-dema-15"].universe == "BANKNIFTY"
    assert by["index-breakout-ema-45"].config["supertrend"]["settings"] == [[7, 3], [10, 3]]


def test_a_value_comes_from_the_file_so_a_change_needs_no_code(tmp_path):
    raw = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    raw["strategies"][0]["settings"]["extras"]["adx"]["min"] = 31.0
    path = tmp_path / "tuned.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert my.load(path).strategies[0].config["extras"]["adx"]["min"] == 31.0


def test_a_bad_setup_is_left_out_alone_and_a_bad_file_turns_everything_off(tmp_path):
    bad = strategy_raw(family="MY_BAD", config={"timeframe_minutes": 7})
    loaded = settings(tmp_path, bad, strategy_raw(family="MY_GOOD"))
    assert [s.family for s in loaded.strategies] == ["MY_GOOD"] and "timeframe_minutes" in loaded.problems[0]
    broken = tmp_path / "broken.yaml"
    broken.write_text("enabled: [", encoding="utf-8")
    assert my.load(broken).live() == () and my.load(broken).problems


# ── the candle ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_cross_on_a_closed_candle_is_a_signal_once_and_mirror_direction_gives_no_signal(tmp_path):
    loaded = settings(tmp_path)
    seen: dict = {}
    signals, stats = my.scan(loaded, [cross_row()], None, at(DAY, "09:31"), seen)
    assert len(signals) == 1 and stats["signals"] == 1
    s = signals[0]
    assert s["side"] == "CE" and s["family"] == "MY_TEST" and s["trigger_bar"]["tf"] == "15m"
    assert s["trigger_bar"]["ts_open"] == at(DAY, "09:15").isoformat()
    assert s["invalidation"] < s["trigger_close"]   # a bullish stop is below the close
    assert SignalIn.model_validate(s).bar_close == at(DAY, "09:30")
    assert my.scan(loaded, [cross_row()], None, at(DAY, "09:32"), seen)[0] == []   # judged once per candle
    bearish = settings(tmp_path, strategy_raw(direction="breakdown"))
    assert my.scan(bearish, [cross_row()], None, at(DAY, "09:31"), {})[0] == []


def test_the_mirror_a_bearish_cross_buys_a_put_with_its_stop_above(tmp_path):
    old = history(+1)
    today = minutes(DAY, "09:15", 15, old[-1].close, -8.0)
    row = my.Row("AAA", False, my.series_of(old, today, DAY), "2026-11-24", 1)
    signals, _ = my.scan(settings(tmp_path, strategy_raw(direction="breakdown")), [row], None, at(DAY, "09:31"), {})
    assert len(signals) == 1 and signals[0]["side"] == "PE" and signals[0]["invalidation"] > signals[0]["trigger_close"]


def test_a_candle_not_closed_is_never_read_nor_is_a_later_bar(tmp_path):
    loaded = settings(tmp_path)
    # 14 of the 15 minutes held at 09:30:05: the series lags, so the candle does not count as closed for it
    assert my.scan(loaded, [cross_row(count=14)], None, at(DAY, "09:31"), {})[0] == []
    # a poisoned bar after the candle's close changes nothing: the verdict reads closed candles at the close only
    plain, _ = my.scan(loaded, [cross_row(count=15)], None, at(DAY, "09:31"), {})
    old = history(-1)
    today = minutes(DAY, "09:15", 15, old[-1].close, 8.0) + [Bar(at(DAY, "09:30"), 1, 99999, 0.5, 99999, 9e9)]
    poisoned, _ = my.scan(loaded, [my.Row("AAA", False, my.series_of(old, today, DAY), "2026-11-24", 1)], None, at(DAY, "09:31"), {})
    assert [s["trigger_close"] for s in poisoned] == [s["trigger_close"] for s in plain]


def test_a_muhurat_candle_is_anchored_on_the_real_open(tmp_path):
    assert my.latest_close(45, at(MUHURAT, "15:04")) is None
    assert my.latest_close(45, at(MUHURAT, "15:05")) == at(MUHURAT, "15:05")
    assert my.latest_close(15, at(MUHURAT, "14:36")) == at(MUHURAT, "14:35")
    assert my.latest_close(45, at(DAY, "10:00")) == at(DAY, "10:00")
    loaded = settings(tmp_path)
    signals, _ = my.scan(loaded, [cross_row(day=MUHURAT, start="14:20")], None, at(MUHURAT, "14:36"), {})
    assert len(signals) == 1 and signals[0]["trigger_bar"]["ts_open"] == at(MUHURAT, "14:20").isoformat()


def test_a_closed_muhurat_session_warms_the_next_day_on_its_own_open():
    bars = [Bar(at(MUHURAT, "14:15"), 10, 11, 9, 10, 5), Bar(at(MUHURAT, "14:30"), 10, 11, 9, 10, 5)]
    moved = my.series_of(bars, [], date(2026, 11, 9))
    assert [b.ts for b in moved] == [at(MUHURAT, "14:20"), at(MUHURAT, "14:30")]


def test_the_entry_window_reads_the_session_owner(tmp_path):
    from shared.contracts.ideas_params import load_params
    loaded = settings(tmp_path)
    window = my.entry_window(loaded, load_params(), MUHURAT)
    assert window[0] == at(MUHURAT, "14:20") and window[0] < at(MUHURAT, "15:05") <= window[1]   # the Muhurat 45-minute candle counts
    assert my.entry_window(loaded, load_params(), date(2026, 11, 7)) is None   # a Saturday: no session, fails closed


def test_an_index_needs_no_volume_and_a_stock_does(tmp_path):
    raw = strategy_raw(config={"volume": {"enabled": True, "min_ratio": 1.5}})
    loaded = settings(tmp_path, raw)
    index_row = my.Row("NIFTY", True, [Bar(b.ts, b.open, b.high, b.low, b.close, 0) for b in cross_row().bars], "2026-11-10", 2)
    assert len(my.scan(loaded, [index_row], None, at(DAY, "09:31"), {})[0]) == 1
    stock_row = my.Row("AAA", False, index_row.bars, "2026-11-24", 3)
    signals, stats = my.scan(loaded, [stock_row], None, at(DAY, "09:31"), {})
    assert signals == [] and stats["no_data"] == 1   # no volume is no data for a stock, never a pass


def test_a_universe_keeps_a_setup_to_its_group(tmp_path):
    loaded = settings(tmp_path, strategy_raw(universe="BANKNIFTY"))
    rows = [cross_row("AAA"), cross_row("BANKNIFTY", True)]
    assert [s["symbol"] for s in my.scan(loaded, rows, None, at(DAY, "09:31"), {})[0]] == ["BANKNIFTY"]


def test_a_watchlist_keeps_a_setup_to_its_names_and_an_empty_one_fires_nothing(tmp_path):
    rows = [cross_row("AAA"), cross_row("BBB")]
    listed = settings(tmp_path, strategy_raw(watchlist=["bbb"]))
    assert [s["symbol"] for s in my.scan(listed, rows, None, at(DAY, "09:31"), {})[0]] == ["BBB"]
    empty = settings(tmp_path, strategy_raw(watchlist=[]))
    assert my.scan(empty, rows, None, at(DAY, "09:31"), {})[0] == []


def test_a_setting_off_live_is_stated_on_the_alert_and_the_tested_settings_stay(tmp_path):
    raw = strategy_raw(live_settings={"extras": {"days_to_expiry": {"enabled": False}}}, live_note="Without the expiry filter, not as tested")
    raw["settings"]["extras"]["days_to_expiry"] = {"enabled": True, "min": 2, "max": 3}
    one = settings(tmp_path, raw).strategies[0]
    assert one.config["extras"]["days_to_expiry"]["enabled"] is False and raw["settings"]["extras"]["days_to_expiry"]["enabled"] is True
    lines = my.alert_lines(my.detail_of(one, LINE))
    assert lines == [LINE, "Strategy: Test cross", "Without the expiry filter, not as tested"]


def test_a_research_row_never_runs_live_and_a_live_row_needs_a_direction(tmp_path):
    raw = strategy_raw()
    del raw["settings"]["extras"]["direction"]
    loaded = settings(tmp_path, strategy_raw(family="MY_OFF", enabled=False), raw)
    assert loaded.strategies == () and "direction" in loaded.problems[0]


# ── gaps and failures ───────────────────────────────────────────────────────────────────────────────────────────
def test_a_data_gap_in_the_candle_is_marked_and_the_next_candle_is_judged_as_normal(tmp_path):
    old = history(-1)
    today = [b for b in minutes(DAY, "09:15", 15, old[-1].close, 8.0) if b.ts.minute >= 26 or b.ts.minute == 15]
    row = my.Row("AAA", False, my.series_of(old, today, DAY), "2026-11-24", 1)
    signals, _ = my.scan(settings(tmp_path), [row], None, at(DAY, "09:31"), {})
    assert len(signals) == 1 and signals[0]["data_quality"]["gap_open"] is True


def test_a_running_trend_says_it_once_a_day(tmp_path):
    raw = strategy_raw(config={"ema": {"average": "EMA", "fast": 3, "slow": 5, "cross_within_bars": 20}})
    loaded = settings(tmp_path, raw)
    seen: dict = {}
    first, _ = my.scan(loaded, [cross_row(count=15)], None, at(DAY, "09:31"), seen)
    again, _ = my.scan(loaded, [cross_row(count=30)], None, at(DAY, "09:46"), seen)
    assert len(first) == 1 and len(again) == 1 and first[0]["signal_id"] == again[0]["signal_id"]   # the route's id repeats: a duplicate
    cross = at(DAY, "09:15")
    assert my.signal_id("MY_TEST", "AAA", "CE", cross, DAY) != my.signal_id("MY_TEST", "AAA", "CE", cross, date(2026, 11, 4))


def test_a_running_trend_setup_gives_its_signal_from_the_candle_the_trend_began_once_a_day(tmp_path):
    """Mode running has no crossover to count from (17 Nov 2026: the one research setup on it raised KeyError 'candles_since_cross'
    on every candle that qualified, so its research run counted nothing): its start is the candle the trend began on."""
    raw = strategy_raw(config={"ema": {"average": "EMA", "fast": 3, "slow": 5, "mode": "running", "min_age_bars": 1}})
    loaded = settings(tmp_path, raw)
    seen: dict = {}
    first, a = my.scan(loaded, [cross_row(count=30)], None, at(DAY, "09:46"), seen)
    again, b = my.scan(loaded, [cross_row(count=45)], None, at(DAY, "10:01"), seen)
    assert a["failed"] == 0 and b["failed"] == 0
    assert len(first) == 1 and len(again) == 1 and first[0]["signal_id"] == again[0]["signal_id"]


def test_a_series_without_bars_today_is_counted_and_never_read_as_today(tmp_path):
    row = my.Row("AAA", False, history(-1), "2026-11-24", 1)
    signals, stats = my.scan(settings(tmp_path), [row], None, at(DAY, "09:31"), {})
    assert signals == [] and stats["no_bars_today"] == 1


def test_a_failed_evaluation_never_blocks_the_pass_and_is_logged(tmp_path, monkeypatch, caplog):
    from shared.contracts import setup_evaluator as af
    real = af.evaluate_idea

    def flaky(idea, *a, **k):
        if idea.symbol == "BAD":
            raise ZeroDivisionError("boom")
        return real(idea, *a, **k)
    monkeypatch.setattr(af, "evaluate_idea", flaky)
    with caplog.at_level("WARNING"):
        signals, stats = my.scan(settings(tmp_path), [cross_row("BAD"), cross_row("GOOD")], None, at(DAY, "09:31"), {})
    assert [s["symbol"] for s in signals] == ["GOOD"] and stats["failed"] == 1
    assert any("my_strategy_evaluation_failed" in r.getMessage() and "BAD" in r.getMessage() for r in caplog.records)


def test_the_off_switch_silences_that_setup_only_and_the_top_switch_all(tmp_path):
    loaded = settings(tmp_path, strategy_raw(family="MY_OFF", enabled=False), strategy_raw(family="MY_ON"))
    assert [s["family"] for s in my.scan(loaded, [cross_row()], None, at(DAY, "09:31"), {})[0]] == ["MY_ON"]
    off = settings(tmp_path, strategy_raw(family="MY_ON"), enabled=False)
    assert my.scan(off, [cross_row()], None, at(DAY, "09:31"), {})[0] == [] and not my.due(off, at(DAY, "09:31"))


def test_due_is_only_just_after_a_candle_closes(tmp_path):
    loaded = settings(tmp_path)
    assert my.due(loaded, at(DAY, "09:31")) and not my.due(loaded, at(DAY, "09:40")) and not my.due(loaded, at(DAY, "09:20"))


# ── the route ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def mine(tmp_path, monkeypatch):
    path = tmp_path / "my.yaml"
    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    data["strategies"] = [strategy_raw()]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv(my.CONFIG_ENV, str(path))
    return path


def route_signal(close: datetime = None, **over) -> dict:
    close = close or at(date(2026, 10, 6), "10:30")
    opened = close - timedelta(minutes=15)
    body = {"schema_version": 1, "source": my.SOURCE, "mode": "LIVE", "signal_id": "ab" * 16, "family": "MY_TEST", "symbol": "NIFTY",
            "side": "CE", "session": close.date().isoformat(),
            "trigger_bar": {"tf": "15m", "ts_open": opened.isoformat(), "o": 24500.0, "h": 24560.0, "l": 24490.0, "c": 24557.3, "v": 0},
            "trigger_close": 24557.3, "invalidation": 24488.1, "conditions": [{"id": "ema_cross", "ok": True}],
            "gateway_mode": "submit", "data_quality": {"gap_open": False, "warm": True}}
    return {**body, **over}


def make(tmp_path, cfg_file, monkeypatch, clock):  # noqa: F811
    """The signal gateway as api.py builds it."""
    from shared.contracts.ideas_params import load_params
    from ideas.tests.test_signal_router import FakeService
    monkeypatch.setattr(FakeService, "params", lambda self: load_params())
    return Harness(tmp_path, cfg_file("observe"), clock=clock)


def test_a_setups_atr_multiples_set_the_signal(tmp_path):
    loaded = settings(tmp_path, strategy_raw(exit_plan={"stop_atr": 0.75, "target_atr": 3.0}))
    one = my.scan(loaded, [cross_row()], None, at(DAY, "09:31"), {})[0][0]
    plain = my.scan(settings(tmp_path, strategy_raw()), [cross_row()], None, at(DAY, "09:31"), {})[0][0]
    close = one["trigger_close"]
    assert abs((close - one["invalidation"]) / (close - plain["invalidation"]) - 0.75) < 1e-3   # the file's stop_atr is 1.0
    assert abs((one["target_level"] - close) / (close - one["invalidation"]) - 4.0) < 1e-2 and "target_level" not in plain


def test_it_never_reads_ready_the_one_proof_rule_decides_and_it_has_no_backtest():
    records = {("MY_TEST", "BUY", "OPTION"): {"n": 500, "mean_net_rupees": 900.0, "mean_net_r": 0.5,
                                              "sessions": {f"2026-10-{d:02d}": [900.0] * 25 for d in range(1, 21)}}}
    cfg = {"type_proof_min_ideas": 30, "type_proof_min_mean_net_rupees": 0, "type_proof_min_sessions": 10,
           "type_proof_max_session_share": 0.5, "type_proof_ci_level": 0.9, "type_proof_bootstrap_samples": 50,
           "type_proof_bootstrap_seed": 1}
    verdict = card_readiness.type_proof(("MY_TEST", "BUY", "OPTION"), records, [], cfg)
    assert verdict["proven"] is False


def test_a_post_can_never_claim_to_be_a_my_strategy(tmp_path, cfg_file, no_gate_block, mine, monkeypatch):  # noqa: F811
    h = make(tmp_path, cfg_file, monkeypatch, at(date(2026, 10, 6), "10:31"))
    assert h.post(route_signal()).status_code == 403
    assert h.live.ideas(limit=5) == []


# ── forward results and the owner's read ────────────────────────────────────────────────────────────────────────
def ledger_row(net_r, rupees, session="2026-11-09", fill="TAPE", **over) -> dict:
    return {"family": "MY_TEST", "provenance": "LIVE", "session": session, "kind": "OPTION", "side": "BUY", "status": "CLOSED",
            "net_r": net_r, "net_rupees_1_lot": rupees, "entry_fill_basis": fill, "entry_fill": 100.0, "exit_fill": 110.0,
            "exit_fill_basis": "TAPE", "cost_basis": "costs.yaml quoted entry", "basis": "PAPER", "gross_r": net_r, **over}


def test_forward_results_count_recorded_fills_and_keep_the_rest_apart():
    rows = [ledger_row(0.5, 500), ledger_row(-1.0, -800, session="2026-11-10"),
            ledger_row(None, None, status="OPEN"), ledger_row(0.5, 500, family="STAGED_BREAKOUT")]
    result = my.forward_results(rows)
    assert set(result) == {"MY_TEST"}
    one = result["MY_TEST"]
    assert one["trades"] + one["unpriced"] == 3 and one["sessions"] <= 2


def test_forward_results_carry_the_profit_factor_after_costs():
    """Research page verdict table: gross winning R over gross losing R; None with no losing trade."""
    rows = [ledger_row(1.5, 900), ledger_row(-1.0, -800, session="2026-11-10"), ledger_row(0.5, 300, session="2026-11-11")]
    assert my.forward_results(rows)["MY_TEST"]["profit_factor"] == 2.0
    assert my.forward_results([ledger_row(0.5, 500)])["MY_TEST"]["profit_factor"] is None


def test_a_viewer_gets_no_my_strategies_read(tmp_path, mine):
    """T-3273: the prepared Backtest view's My strategies tab (ideas/backtest_view.py) is the owner's only."""
    import httpx
    from fastapi import FastAPI

    from ideas.backtest_view import build_router
    from ideas.ideas.store import IdeaStore
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    app = FastAPI()
    app.include_router(build_router(tmp_path / "o.sqlite3", live))

    async def get(headers):
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://x") as c:
            return await c.get("/api/ideas/backtest/view/my-strategies", headers=headers)
    assert asyncio.run(get({})).status_code == 403
    body = asyncio.run(get({"x-marketmind-owner-read": "1"})).json()["my_strategies"]
    assert body["line"] == LINE and body["strategies"][0]["family"] == "MY_TEST" and body["strategies"][0]["forward"] is None

def _led(family, sym, net_r, rupees, **over):
    return ledger_row(net_r, rupees, family=family, session="2026-11-09", tradingsymbol=sym, symbol=sym[:3], idea_id=f"{family}:{sym}",
                      entry_fill=100.0, exit_fill=110.0, entry_at="t", exit_at="u", **over)


def test_the_day_has_three_sides_and_says_what_each_caught():
    from ideas import my_strategies_day as d
    rows = [_led("MY_TEST", "AAACE", 0.5, 500), _led("MY_TEST", "BBBPE", -1.0, -900),
            _led("STAGED_BREAKOUT", "AAACE", 0.3, 300), _led("STAGED_BREAKOUT", "CCCCE", 0.2, 200)]
    owner = [d.owner_trade({"tradingsymbol": "AAACE", "entry_price": 101.5, "exit_price": 108.0, "net_pnl": 700, "side": "BUY"}),
             d.owner_trade({"tradingsymbol": "ZZZCE", "entry_price": 50.0, "exit_price": 40.0, "net_pnl": -300})]
    out = d.compare("2026-11-09", rows, owner, {"MY_TEST": "Test cross", "MY_IDLE": "Idle"})
    assert out["sides"]["my_strategies"]["trades"] == 2 and out["sides"]["my_strategies"]["win_pct"] == 50.0
    assert out["sides"]["system"]["net_rupees_1_lot"] == 500 and out["sides"]["system"]["label"] == out["sides"]["my_strategies"]["label"]
    assert out["sides"]["owner"]["net_rupees"] == 400 and "Real fills" in out["sides"]["owner"]["label"]
    one = next(s for s in out["strategies"] if s["family"] == "MY_TEST")
    assert one["taken"] == 1 and one["missed"] == 1
    taken = next(s for s in one["signals"] if s["taken"])
    assert taken["owner"][0]["entry_diff"] == 1.5 and taken["owner"][0]["exit_diff"] == -2.0
    assert next(s for s in out["strategies"] if s["family"] == "MY_IDLE")["trades"] == 0
    assert out["overlap"]["all_three"] == ["AAACE"]
    assert out["caught_only_by"] == {"my_strategies": ["BBBPE"], "system": ["CCCCE"], "owner": ["ZZZCE"]}
    assert [t["tradingsymbol"] for t in out["owner_not_signalled"]] == ["ZZZCE"]


def test_the_day_is_stored_per_session_and_an_unknown_tracker_is_said_not_guessed(tmp_path):
    from ideas import my_strategies_day as d
    from ideas.paper_ledger import PaperLedger
    ledger = PaperLedger(tmp_path / "ledger.sqlite3")
    with ledger.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS placeholder (a)")
    assert d.read_day(ledger)["session"] is None
    body = d.compare("2026-11-09", [_led("MY_TEST", "AAACE", 0.5, 500)], None, {"MY_TEST": "T"}, "Trade Tracker unreachable")
    assert body["sides"]["owner"] is None and body["tracker_reason"] == "Trade Tracker unreachable"
    d.write_day(ledger, "2026-11-09", body, at(date(2026, 11, 9), "16:30"))
    got = d.read_day(ledger)
    assert got["session"] == "2026-11-09" and got["sessions"] == ["2026-11-09"] and got["strategies"][0]["signals"][0]["taken"] is False


def test_the_front_door_refuses_it_to_a_viewer():
    import json
    import re
    root = Path(__file__).resolve().parents[2]
    private = json.loads((root / "web" / "lib" / "front-door-routes.json").read_text(encoding="utf-8"))["private"]
    assert any(re.search(r["pattern"], "/api/ideas/backtest/view/my-strategies") for r in private["refused"])


def test_no_order_call_in_the_module():
    source = Path(my.__file__).read_text(encoding="utf-8")
    for word in ("place_order", "modify_order", "cancel_order"):
        assert word not in source




# ── T-3164: the late-day plan holds to the next open ──────────────────────


def test_the_owners_two_method_rows_are_the_ones_held_to_the_next_open():
    rows = {s.id: s for s in my.load(REAL).strategies}
    assert [k for k, s in rows.items() if s.enabled and s.holds_to_next_open] == ["late-day-index-calls", "strong-running-trend"]   # owner_method_study: only next open paid
    assert "next session's open" in rows["late-day-index-calls"].live_note


def test_a_live_row_can_only_follow_a_plan_the_live_engine_knows(tmp_path):
    raw = strategy_raw(config={"hold": {"horizon": "next_close"}})
    with pytest.raises(ValueError, match="same_day or next_open"):
        my._strategy(raw)


def test_a_held_card_is_not_held_back_as_near_the_plan_exit():
    from ideas.ideas import card_readiness as cr
    item = {"payload": {"event_type": "IDEA", "idea_id": "x"}}
    cfg = {"params": {}}
    assert cr.annotate(item, {"exit_state": {HOLD_TO_NEXT_OPEN: True}}, at(DAY, "15:12"), cfg, "near").get("near_plan_exit") is None
    assert cr.annotate(item, {"exit_state": {}}, at(DAY, "15:12"), cfg, "near").get("near_plan_exit") == "near"


# ── T-3168: the contract behind the tested result goes live
def test_the_late_day_setup_keeps_to_contracts_15_days_out_and_others_to_the_routes_choice():
    from types import SimpleNamespace as C
    loaded = {s.id: s for s in my.load(REAL).strategies}
    day = date(2026, 11, 9)
    book = [C(expiry=date(2026, 11, 10)), C(expiry=date(2026, 11, 17)), C(expiry=date(2026, 11, 24)), C(expiry=date(2026, 12, 29))]
    assert [c.expiry for c in my.contracts_for(loaded["late-day-index-calls"], book, day)] == [date(2026, 11, 24), date(2026, 12, 29)]
    assert [c.expiry for c in my.contracts_for(loaded["strong-running-trend"], book, day)] == [date(2026, 11, 24), date(2026, 12, 29)]   # the same "far" contract
    assert my.contracts_for(loaded["ema-9-20-45-breakout"], book, day) == book
    assert my.contracts_for(None, book, day) == book


def test_a_bad_expiry_floor_is_refused():
    with pytest.raises(ValueError, match="min_days_to_expiry"):
        my._strategy(strategy_raw(min_days_to_expiry=0))


