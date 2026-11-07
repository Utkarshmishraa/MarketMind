"""T-3225 follow-up (owner 8 Nov 2026): NIFTY 50 1-minute bars for Jan 2020 - Oct 2024 in the store the research tools
read (backtest.core.data.Cache "minute", data/backtest/minute/NIFTY_50/).

The owner ran ``backtest.tools.fetch_history 'NIFTY 50' --minute-days 1756`` and got ``NameError: name 'settings' is
not defined`` (a dead parameter threaded through _catalogue / resolve / fetch_interval that main never defined); that
tool also writes history/<SYMBOL>_<interval>.json, not the Cache's own yearly store, and rewrote every interval. Now:
``backtest.core.cli fetch --symbols "NIFTY 50" --only minute --from 2020-01-01`` asks the T-2797 own-store fetch for
the span (only the sessions the store has not asked, windows under the Kite cap, resumable), and every Kite fetch
refuses in the change freeze (shared.session.change_freeze), not only in its blackout. fetch_history runs again and
fetches only ``--intervals``.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data with a fixed clock); no Kite, no
network, no orders."""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import date, datetime, timedelta

import shared.session
from shared.contracts import kite_history
from ideas.ideas.series import IST
from backtest.core import load_config
from backtest.core import cli as bt_cli
from backtest.core import data as bt_data
from backtest.tools import fetch_history

SYMBOL, TOKEN = "NIFTY 50", 256265
NOW = datetime(2024, 11, 5, 1, 30, tzinfo=IST)          # Tue night: Mon 4 Nov minute bars are final
SINCE = date(2024, 1, 1)
HELD = (date(2024, 10, 22), date(2024, 11, 4))          # what the store held before (the night fetch's span)


def sessions(first: date, last: date) -> list[date]:
    schedule = shared.session.load()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)
            if schedule.may_be_session(first + timedelta(days=i))]


def minute_row(day: date) -> list:
    return [f"{day.isoformat()}T09:15:00+0530", 100.0, 100.0, 100.0, 100.0, 0]


class Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


class Market:
    """market-data in small: the NSE instrument list and one SIMULATED 1-minute bar per session asked."""

    def __init__(self):
        self.windows: list[tuple[datetime, datetime]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if url.endswith("/api/market/instruments/NSE"):
            return Answer({"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": str(TOKEN), "tradingsymbol": SYMBOL, "segment": "INDICES"}]})
        assert url.endswith(f"/historical/{TOKEN}/minute"), url
        lo = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        hi = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        self.windows.append((lo, hi))
        return Answer({"provider": "KITE", "candles": [minute_row(d) for d in sessions(lo.date(), hi.date())]})


def config() -> dict:
    out = copy.deepcopy(load_config())
    out["data"]["storage"] = "gzip_yearly"
    out["fetch"].update({"rate_limit_per_second": 1000, "order": ["minute"], "retries": 0,
                         "universes": {"minute": ["fo"]},
                         "intervals": {"minute": {"days": 14, "chunk_days": 55}}})
    return out


def store(tmp_path):
    rows = [{"tradingsymbol": "NIFTY24NOV24000CE", "instrument_token": 1, "name": "NIFTY", "expiry": "2024-11-28",
             "strike": 24000.0, "option_type": "CE", "lot_size": 25}]
    (tmp_path / "catalogue").mkdir(parents=True)
    (tmp_path / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    cache = bt_data.Cache(tmp_path, config())
    held = sessions(*HELD)
    bt_data.write_partitioned(cache.partition_dir("minute", SYMBOL), [minute_row(d) for d in held],
                              {"asked": [[held[0].isoformat(), held[-1].isoformat()]], "held_to": held[-1].isoformat()})
    return cache


def run(tmp_path, market, clock=lambda: NOW, since=SINCE):
    return asyncio.run(bt_data.fetch(config(), tmp_path, symbols=[SYMBOL], only=["minute"], now=clock,
                                     client_factory=lambda: market, since=since))


def asked_days(market: Market) -> set[date]:
    return {d for lo, hi in market.windows for d in sessions(lo.date(), hi.date())}


def test_from_fills_the_minute_store_over_the_span_and_keeps_what_it_held(tmp_path):
    """Old code: fetch() had no span (only ``days`` back from now), so the store could not reach 2020."""
    cache = store(tmp_path)
    market = Market()
    result = run(tmp_path, market)
    assert result["status"] == "COMPLETE" and result["written"]["minute"] == 1
    span = sessions(SINCE, HELD[0] - timedelta(days=1))
    assert asked_days(market) == set(span)                                   # never a session already asked
    assert market.windows[0][0] == shared.session.fetch_start(span[0])
    cap = bt_data.chunk_cap("minute", config()["fetch"]["intervals"]["minute"])
    assert cap < kite_history.HISTORY_MAX_DAYS["minute"]
    assert all((hi - lo).days < cap for lo, hi in market.windows)
    held = {r[0][:10] for r in bt_data._partition_rows(cache.partition_dir("minute", SYMBOL))}
    assert held == {d.isoformat() for d in span + sessions(*HELD)}
    meta = cache.own_meta("minute", SYMBOL)
    assert meta["asked"] == [[span[0].isoformat(), sessions(*HELD)[-1].isoformat()]]
    assert {b.session for b in bt_data.Cache(tmp_path, config()).bars("minute", SYMBOL)} >= set(span)
    again = Market()
    assert run(tmp_path, again)["skipped"]["minute"] == 1 and again.windows == []


def test_a_span_stopped_by_the_blackout_resumes_with_only_the_rest(tmp_path):
    cache = store(tmp_path)
    calls = {"n": 0}

    def clock():   # start, catalogue, 3 windows; then the Pacer check falls in the blackout (Tue 09:00 IST)
        calls["n"] += 1
        return NOW if calls["n"] < 6 else datetime(2024, 11, 5, 9, 0, tzinfo=IST)

    first = Market()
    stopped = run(tmp_path, first, clock=clock)
    assert stopped["status"] == "STOPPED" and len(first.windows) == 3
    done = asked_days(first)
    span = set(sessions(SINCE, HELD[0] - timedelta(days=1)))
    assert bt_data._in_ranges(cache.own_meta("minute", SYMBOL)["asked"], sorted(span)) == done
    rest = Market()
    assert run(tmp_path, rest)["status"] == "COMPLETE"
    assert asked_days(rest) == span - done


def test_the_fetch_refuses_in_the_change_freeze(tmp_path, monkeypatch):
    """Old code refused only in the fetch blackout (from 08:45 on a session day): at 08:20, inside the change freeze
    (08:15-15:45, deploy/ops.conf), it asked Kite."""
    monkeypatch.setenv("MIA_FREEZE_START", "08:15")
    monkeypatch.setenv("MIA_FREEZE_END", "15:45")
    store(tmp_path)
    moment = datetime(2024, 11, 5, 8, 20, tzinfo=IST)
    assert not bt_data.in_blackout(moment, config())
    market = Market()
    result = run(tmp_path, market, clock=lambda: moment)
    assert result["status"] == "BLACKOUT" and result["requests"] == 0 and "change freeze" in result["detail"]
    assert market.windows == []


def test_plan_and_cli_take_the_span(tmp_path, monkeypatch, capsys):
    store(tmp_path)
    span = sessions(SINCE, HELD[0] - timedelta(days=1))
    cap = bt_data.chunk_cap("minute", config()["fetch"]["intervals"]["minute"])
    result = bt_data.plan(config(), tmp_path, now=NOW, symbols=[SYMBOL], only=["minute"], since=SINCE)
    (row,) = result["rows"]
    assert row["requests"] == len(bt_data.request_windows(span, cap)) and result["network"].startswith("none")
    seen = {}
    monkeypatch.setattr(bt_cli, "load_config", config)
    monkeypatch.setattr(bt_cli, "_root", lambda cfg: tmp_path)
    monkeypatch.setattr(bt_data, "plan", lambda *a, **k: seen.update(k) or result)
    assert bt_cli.main(["fetch", "--symbols", SYMBOL, "--only", "minute", "--from", "2020-01-01", "--plan"]) == 0
    assert seen["since"] == date(2020, 1, 1) and seen["only"] == ["minute"]


def test_fetch_history_runs_and_fetches_only_the_asked_intervals(tmp_path, monkeypatch):
    """Old code: NameError: name 'settings' is not defined (main passed an undefined name), and every interval's file
    was rewritten whatever was wanted."""
    asked: list[str] = []

    async def instruments(client, exchange):
        return [{"instrument_token": TOKEN, "tradingsymbol": SYMBOL, "name": SYMBOL, "exchange": "NSE",
                 "segment": "INDICES", "instrument_type": "EQ", "expiry": "", "strike": 0, "lot_size": 1,
                 "tick_size": 0.05}]

    async def historical(client, token, interval, start, end, oi=False):
        asked.append(interval)
        return [[start.isoformat(), 1, 1, 1, 1, 0]]

    async def no_sleep(_):
        return None

    monkeypatch.setattr(fetch_history, "instruments", instruments)
    monkeypatch.setattr(fetch_history, "historical", historical)
    monkeypatch.setattr(fetch_history, "HISTORY_DIR", tmp_path)
    monkeypatch.setattr(fetch_history.asyncio, "sleep", no_sleep)
    asyncio.run(fetch_history.main([SYMBOL], "2024-10-21", minute_days=120, intervals=["minute"]))
    assert set(asked) == {"minute"} and len(asked) == 2                     # 120 days in 60-day windows
    assert [p.name for p in tmp_path.iterdir()] == ["NIFTY_50_minute.json"]
    assert fetch_history.wanted_intervals(fetch_history.EQUITY_INTERVALS, None, 0) == fetch_history.EQUITY_INTERVALS
