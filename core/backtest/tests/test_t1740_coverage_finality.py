"""T-1740 (docs/designs/backtest-data-freshness.md P3): every backtest fetch records coverage only up to bar finality
(data.coverage_end, shared.session.bars_final_at). Before, a run between the 15:45 blackout end and the 16:05 day-bar
finality sealed a day bar that was not final yet.

T-2071 (29 Oct 2026): the evening ``backtest_tail`` job (``fetch --tail``) is retired; the after-close chain's
``backtest_fetch`` takes the session the same evening.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data); no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import date, datetime, timedelta

import shared.session
from jobs.jobs import load_settings
from shared.session import IST
from backtest.core import cli, load_config
from backtest.core import data as bt_data

THU, FRI, MON = date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 26)


def ist(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


# ── coverage never passes bar finality ──────────────────────────────────────────────────────────────────────────

def test_a_day_bar_fetched_before_its_finality_is_not_recorded_as_covered():
    # CAS era: CM post-close ends 16:00, + the 300 s settle = 16:05 IST (shared.session.bars_final_at, day bars)
    assert shared.session.bars_final_at(ist(FRI, 15, 50), day_bars=True) == ist(FRI, 16, 5)
    assert bt_data.coverage_end(ist(FRI, 15, 50), "day") == ist(FRI, 9, 15)      # re-read the whole session next run
    assert bt_data.coverage_end(ist(FRI, 16, 5), "day") == ist(FRI, 16, 5)
    # intraday bars are final at the F&O close + the settle (15:45): a 15:50 fetch seals them
    assert bt_data.coverage_end(ist(FRI, 15, 50), "5minute") == ist(FRI, 15, 50)
    assert bt_data.coverage_end(ist(FRI, 11, 0), "minute") == ist(FRI, 9, 15)     # session open: prices move
    assert bt_data.coverage_end(ist(date(2026, 10, 24), 1, 30), "day") == ist(date(2026, 10, 24), 1, 30)


# ── the fetch itself ────────────────────────────────────────────────────────────────────────────────────────────

class Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


class Market:
    """market-data in small: the instrument list, and one day candle per requested session."""

    def __init__(self):
        self.windows = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if url.endswith("/api/market/instruments/NSE"):
            return Answer({"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": str(10 + i), "tradingsymbol": s, "segment": "NSE"}
                for i, s in enumerate(("AAA", "BBB", "CCC"))]})
        start = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        end = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        self.windows.append((url.split("/historical/")[1].split("/")[0], start, end))
        return Answer({"provider": "KITE", "candles": [[f"{end.date()}T00:00:00+0530", 1, 2, 0.5, 1.5, 10]]})


def _config() -> dict:
    config = copy.deepcopy(load_config())
    config["data"]["storage"] = "gzip_yearly"
    config["fetch"].update({"rate_limit_per_second": 1000, "order": ["day"], "retries": 0,
                            "universes": {"day": ["fo"]}, "intervals": {"day": {"days": 400, "chunk_days": 100}}})
    config["fetch"]["backfill"] = {"enabled": False}   # T-3806: the backfill lane has its own tests (test_t3806_*)
    return config


def _root(tmp_path):
    rows = [{"tradingsymbol": f"{n}26OCT100CE", "instrument_token": i + 1, "name": n, "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 50} for i, n in enumerate(("AAA", "BBB", "CCC"))]
    (tmp_path / "catalogue").mkdir(parents=True)
    (tmp_path / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    cache = bt_data.Cache(tmp_path, _config())
    # AAA covered through Thu's night fetch; BBB covered too but with a backfill gap before its start; CCC nothing
    night = ist(FRI, 1, 30).isoformat()
    bt_data.write_partitioned(cache.partition_dir("day", "AAA"), [],
                              {"from": (ist(FRI, 1, 30) - timedelta(days=500)).isoformat(), "to": night})
    bt_data.write_partitioned(cache.partition_dir("day", "BBB"), [],
                              {"from": (ist(FRI, 1, 30) - timedelta(days=30)).isoformat(), "to": night})
    return tmp_path, cache


def _fetch(root, now, client, **kw):
    return asyncio.run(bt_data.fetch(_config(), root, now=lambda: now, client_factory=lambda: client,
                                     session=FRI.isoformat(), **kw))


def test_t2058_a_symbol_kite_does_not_list_is_named_never_a_silent_failure(tmp_path, capsys):
    """Live 26 Oct: every run counted 16 'failed' per interval with no log line: NSE index lists carry DUMMY* test
    symbols, REITs and renamed names that Kite's instrument list does not have. Old code: failed 1, no name."""
    root, _ = _root(tmp_path)
    path = root / "catalogue" / "nfo_options.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    rows.append(dict(rows[0], tradingsymbol="DUMMYHEG26OCT100CE", instrument_token=99, name="DUMMYHEG"))
    path.write_text(json.dumps({"rows": rows}), encoding="utf-8")
    result = _fetch(root, ist(date(2026, 10, 24), 1, 30), Market())
    assert result["status"] == "COMPLETE" and result["failed"]["day"] == 0
    assert result["not_listed"] == {"day": ["DUMMYHEG"]} and result["written"]["day"] == 3
    assert "1 not in Kite's instrument list (DUMMYHEG)" in capsys.readouterr().out


# ── T-2071: one backtest fetch in the chain ─────────────────────────────────────────────────────────────────────────

def test_t2071_the_evening_tail_is_retired_and_backtest_fetch_takes_the_session():
    """Old: backtest_tail (fetch --tail, 16:05-17:00) and backtest_fetch both fetched the session in the same chain."""
    import pytest
    settings = load_settings()
    fetches = [j for j in settings.jobs if j.module == "backtest.core.cli" and (j.argv(FRI) or [""])[0] == "fetch"]
    assert [j.name for j in fetches] == ["backtest_fetch"]
    assert fetches[0].argv(FRI) == ["fetch", "--budget-minutes", "75", "--session", "2026-10-23"]
    assert not hasattr(cli, "_tail_start") and not hasattr(bt_data, "tail_decision")
    with pytest.raises(SystemExit):
        cli.main(["fetch", "--tail", "--session", "2026-10-23", "--finish-by", "17:00"])
