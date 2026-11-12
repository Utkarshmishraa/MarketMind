"""T-3393 (owner 12 Nov 2026): the backtest's futures day history of EXPIRED contracts, from Kite's continuous series.

Old code: the night fetch had no futures kind (``fetch --only futures_continuous`` did nothing) and Kite's instrument
list holds live contracts only, so a backtest had no futures history before the live contracts. Now each F&O
underlying's continuous day series (asked with the nearest live future's token, ``continuous=true`` through
market-data's bulk lane) is stored under its own kind, backtest/futures_continuous/<NAME>/, with the KITE_CONTINUOUS
label (live token, roll basis, docs source), read by ``Cache.continuous_futures`` and never merged into the spot or
per-contract day series.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data with a fixed clock); no Kite, no
network, no orders."""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import date, datetime

from ideas.ideas.series import IST
from backtest.core import load_config
from backtest.core import data as bt_data
from shared.contracts import kite_history

NOW = datetime(2026, 11, 13, 1, 30, tzinfo=IST)         # Fri night: Thu 12 Nov day bars are final
LIVE, NEXT, EXPIRED = 111, 222, 99                       # SIMULATED tokens


def day_row(day: str, close: float = 100.0) -> list:
    return [f"{day}T00:00:00+0530", close, close + 2, close - 2, close, 1000, 5000]


class Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


class Market:
    """market-data in small: the NSE and NFO instrument lists and a SIMULATED continuous day series."""

    def __init__(self, label: bool = True, closes: dict | None = None):
        self.asked: list[tuple[str, dict]] = []
        self.label, self.closes = label, closes or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if url.endswith("/api/market/instruments/NSE"):
            return Answer({"provider": "KITE", "exchange": "NSE", "instruments": []})
        if url.endswith("/api/market/instruments/NFO"):
            return Answer({"provider": "KITE", "exchange": "NFO", "instruments": [
                {"instrument_token": str(EXPIRED), "tradingsymbol": "NIFTY26OCTFUT", "name": "NIFTY",
                 "segment": "NFO-FUT", "instrument_type": "FUT", "expiry": "2026-10-27"},
                {"instrument_token": str(NEXT), "tradingsymbol": "NIFTY26DECFUT", "name": "NIFTY",
                 "segment": "NFO-FUT", "instrument_type": "FUT", "expiry": "2026-12-29"},
                {"instrument_token": str(LIVE), "tradingsymbol": "NIFTY26NOVFUT", "name": "NIFTY",
                 "segment": "NFO-FUT", "instrument_type": "FUT", "expiry": "2026-11-24"},
                {"instrument_token": "5", "tradingsymbol": "NIFTY26NOV24000CE", "name": "NIFTY",
                 "segment": "NFO-OPT", "instrument_type": "CE", "expiry": "2026-11-17"}]})
        self.asked.append((url, dict(params or {}), headers))
        rows = [day_row("2019-01-31", 10830.0), day_row("2026-11-05", self.closes.get("2026-11-05", 24100.0)),
                day_row("2026-11-12", 24150.0)]
        body = {"provider": "KITE", "candles": rows}
        if self.label:
            body.update(kite_history.continuous_label(LIVE))
        return Answer(body)


def config() -> dict:
    out = copy.deepcopy(load_config())
    out["data"]["storage"] = "gzip_yearly"
    out["fetch"].update({"rate_limit_per_second": 1000, "retries": 0,
                         "futures_continuous": {"enabled": True, "days": 3800, "chunk_days": 1900}})
    return out


def store(tmp_path):
    rows = [{"tradingsymbol": "NIFTY26NOV24000CE", "instrument_token": 5, "name": "NIFTY", "expiry": "2026-11-17",
             "strike": 24000.0, "option_type": "CE", "lot_size": 75}]
    (tmp_path / "catalogue").mkdir(parents=True, exist_ok=True)
    (tmp_path / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")


def run(tmp_path, market):
    return asyncio.run(bt_data.fetch(config(), tmp_path, symbols=["NIFTY"], only=["futures_continuous"],
                                     now=lambda: NOW, client_factory=lambda: market))


def test_the_nearest_live_future_is_the_token_kite_is_asked_with():
    rows = [{"segment": "NFO-FUT", "instrument_type": "FUT", "name": "NIFTY", "expiry": e, "instrument_token": t,
             "tradingsymbol": s} for e, t, s in (("2026-10-27", 1, "OCT"), ("2026-12-29", 2, "DEC"),
                                                 ("2026-11-24", 3, "NOV"))]
    assert bt_data.live_futures(rows, date(2026, 11, 13)) == {
        "NIFTY": {"token": 3, "tradingsymbol": "NOV", "expiry": date(2026, 11, 24)}}


def test_fetch_stores_the_continuous_series_apart_and_labelled(tmp_path):
    store(tmp_path)
    market = Market()
    result = run(tmp_path, market)
    assert result["written"].get("futures_continuous") == 1, result          # old code: kind ignored, nothing written
    url, params, headers = market.asked[0]
    assert url.endswith(f"/api/market/historical/{LIVE}/day") and params["continuous"] == "true"
    assert headers == {"X-MarketMind-Caller": "backtest"}                      # kite_limits.yaml lanes: bulk
    assert len(market.asked) == 2                                              # 3800 days in 1900-day windows
    cache = bt_data.Cache(tmp_path, config())
    series = cache.continuous_futures("NIFTY", adjusted=False)            # T-3423: raw only on request, labelled
    assert [b.close for b in series["bars"]] == [10830.0, 24100.0, 24150.0]
    assert series["provenance"]["label"] == "KITE_CONTINUOUS raw: carry-cost reads only"
    assert cache.continuous_futures("NIFTY")["bars"] == []               # no NIFTY 50 cash bars: adjusted read fails closed
    meta = series["provenance"]
    assert meta["series"] == "KITE_CONTINUOUS" and meta["live_token"] == LIVE
    assert meta["live_tradingsymbol"] == "NIFTY26NOVFUT" and meta["roll_basis"].startswith("UNDOCUMENTED")
    assert meta["source"]["retrieved"] == "2026-11-12" and meta["to"] == bt_data.coverage_end(NOW, "day").isoformat()
    assert cache.candles("day", "NIFTY") == [] and not (cache.own / "day").exists()   # never mixed into day bars


def test_a_complete_series_is_not_asked_again_and_a_restitch_is_recorded(tmp_path):
    store(tmp_path)
    run(tmp_path, Market())
    again = Market()
    assert run(tmp_path, again)["skipped"]["futures_continuous"] == 1 and again.asked == []
    meta_path = bt_data.Cache(tmp_path, config()).partition_dir("futures_continuous", "NIFTY") / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["to"] = "2026-11-10T15:30:00+05:30"                                   # one night behind
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    later = Market(closes={"2026-11-05": 24600.0})
    assert run(tmp_path, later)["written"]["futures_continuous"] == 1
    assert len(later.asked) == 1 and later.asked[0][1]["from"].startswith("2026-11-03")   # stored end - 7 days
    stored = json.loads(meta_path.read_text(encoding="utf-8"))
    assert stored["restitched"]["closes"] == 1 and "24100->24600" in stored["restitched"]["sample"][0]


def test_an_unlabelled_answer_is_refused_and_nothing_is_stored(tmp_path):
    store(tmp_path)
    result = run(tmp_path, Market(label=False))
    assert result["failed"]["futures_continuous"] == 1
    assert bt_data.Cache(tmp_path, config()).continuous_futures("NIFTY") == {"bars": [], "provenance": None,
                                                                              "refused": []}
