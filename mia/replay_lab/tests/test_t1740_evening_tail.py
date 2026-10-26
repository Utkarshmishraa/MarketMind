"""T-1740 (owner 24 Oct 2026: "after market at 5 max"; docs/designs/backtest-data-freshness.md P3).

Before: the backtest's own Kite cache took session D only at 01:30 the next night, on a token that can expire or a
stack that can restart (Fri 23 Oct: the night fetch failed, 534 of 762 5-minute series stayed at Thu 22 Oct). And the
fetch recorded its clock as the coverage end: a run between the 15:45 blackout end and the 16:05 day-bar finality
sealed a day bar that was not final yet. Now:

- every fetch records coverage only up to bar finality (data.coverage_end, market_schedule.bars_final_at);
- the evening ``backtest_tail`` job (fetch --tail) runs once D's day bars are final, forward from each series' coverage
  only, stops at its finish time (17:00), and records D as provisional so the night fetch re-reads it.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data); no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import copy
import json
from argparse import Namespace
from datetime import date, datetime, timedelta

import market_schedule
from batch_scheduler import result as job_result
from batch_scheduler.jobs import load_settings
from orchestrator.ideas.series import IST
from replay_lab.backtest import cli, load_config
from replay_lab.backtest import data as bt_data

THU, FRI, MON = date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 26)


def ist(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


# ── coverage never passes bar finality ──────────────────────────────────────────────────────────────────────────

def test_a_day_bar_fetched_before_its_finality_is_not_recorded_as_covered():
    # CAS era: CM post-close ends 16:00, + the 300 s settle = 16:05 IST (market_schedule.bars_final_at, day bars)
    assert market_schedule.bars_final_at(ist(FRI, 15, 50), day_bars=True) == ist(FRI, 16, 5)
    assert bt_data.coverage_end(ist(FRI, 15, 50), "day") == ist(FRI, 9, 15)      # re-read the whole session next run
    assert bt_data.coverage_end(ist(FRI, 16, 5), "day") == ist(FRI, 16, 5)
    # intraday bars are final at the F&O close + the settle (15:45): a 15:50 fetch seals them
    assert bt_data.coverage_end(ist(FRI, 15, 50), "5minute") == ist(FRI, 15, 50)
    assert bt_data.coverage_end(ist(FRI, 11, 0), "minute") == ist(FRI, 9, 15)     # session open: prices move
    assert bt_data.coverage_end(ist(date(2026, 10, 24), 1, 30), "day") == ist(date(2026, 10, 24), 1, 30)
    # the evening tail records its session as provisional (the night fetch re-reads it)
    assert bt_data.coverage_end(ist(FRI, 16, 30), "day", FRI) == ist(FRI, 9, 15)


# ── when the tail may run ───────────────────────────────────────────────────────────────────────────────────────

def test_the_tail_runs_only_between_day_bar_finality_and_its_finish_time():
    stop = bt_data.finish_time(FRI, "17:00")
    assert stop == ist(FRI, 17, 0)
    assert bt_data.tail_decision(FRI, ist(FRI, 16, 0), stop)["state"] == "NOT_FINAL"
    assert "16:05 IST" in bt_data.tail_decision(FRI, ist(FRI, 16, 0), stop)["detail"]
    assert bt_data.tail_decision(FRI, ist(FRI, 12, 0), stop)["state"] == "NOT_FINAL"   # market open
    run = bt_data.tail_decision(FRI, ist(FRI, 16, 5), stop)
    assert run == {"state": "RUN", "stop_at": stop}
    assert bt_data.tail_decision(FRI, ist(FRI, 17, 0), stop)["state"] == "TOO_LATE"
    assert bt_data.tail_decision(FRI, ist(date(2026, 10, 24), 1, 30), stop)["state"] == "TOO_LATE"
    # the finish time may also be a schedule anchor (settings, never a clock literal in the code)
    assert bt_data.finish_time(FRI, "CM_NONCAS.close+90m") == ist(FRI, 17, 0)


def _args(**kw):
    return Namespace(**{"tail": True, "session": FRI.isoformat(), "finish_by": "17:00", **kw})


def test_the_cli_defers_before_finality_and_is_done_after_the_finish_time(tmp_path, monkeypatch):
    out = tmp_path / "result.json"
    monkeypatch.setenv(job_result.ENV, str(out))
    assert cli._tail_start(_args(), now=ist(FRI, 16, 0)) == 0
    assert job_result.judge(job_result.read(out), True)[0] == "DEFERRED"            # the next batch pass tries again
    assert cli._tail_start(_args(), now=ist(FRI, 17, 5)) == 0
    verdict, why = job_result.judge(job_result.read(out), True)
    assert verdict == "OK" and "night fetch" in why                                 # not a failure, nothing re-run
    assert cli._tail_start(_args(), now=ist(FRI, 16, 10)) == {"tail": FRI, "stop_at": ist(FRI, 17, 0)}
    assert cli._tail_start(_args(finish_by=None), now=ist(FRI, 16, 10)) == 2       # configuration error
    assert cli._tail_start(Namespace(tail=False)) == {}


# ── the tail fetch itself ───────────────────────────────────────────────────────────────────────────────────────

class Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


class Market:
    """market-data in small: the instrument list, and one day candle per requested session."""

    def __init__(self, clock=None):
        self.windows, self.clock = [], clock

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if self.clock is not None:
            self.clock[0] += timedelta(minutes=1)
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


def test_the_tail_requests_only_forward_and_the_night_re_reads_the_session(tmp_path):
    root, cache = _root(tmp_path)
    market = Market()
    result = _fetch(root, ist(FRI, 16, 10), market, tail=FRI, stop_at=ist(FRI, 17, 0))
    assert result["status"] == "COMPLETE" and result["mode"] == "TAIL"
    # forward only: one window per covered series, from its coverage end; no backfill for BBB, nothing for CCC
    assert sorted((t, a) for t, a, _ in market.windows) == [("10", ist(FRI, 1, 30)), ("11", ist(FRI, 1, 30))]
    assert result["skipped"]["day"] == 1
    # Fri's day bar is on disk (the 02:00 run uses it), but its coverage is provisional: the session's open
    assert cache.candles("day", "AAA")[-1][0].startswith(FRI.isoformat())
    assert datetime.fromisoformat(cache.own_meta("day", "AAA")["to"]) == ist(FRI, 9, 15)
    night = Market()
    result = _fetch(root, ist(date(2026, 10, 24), 1, 30), night)
    aaa = [(a, b) for t, a, b in night.windows if t == "10"]
    assert aaa == [(ist(FRI, 9, 15), ist(date(2026, 10, 24), 1, 30))]               # Fri read again at night
    assert any(t == "11" and b <= ist(FRI, 1, 30) - timedelta(days=30) for t, _, b in night.windows)   # backfill
    assert datetime.fromisoformat(cache.own_meta("day", "AAA")["to"]) == ist(date(2026, 10, 24), 1, 30)


def test_the_tail_stops_at_its_finish_time(tmp_path):
    root, _ = _root(tmp_path)
    clock = [ist(FRI, 16, 58)]
    market = Market(clock)
    result = asyncio.run(bt_data.fetch(_config(), root, now=lambda: clock[0], client_factory=lambda: market,
                                       session=FRI.isoformat(), tail=FRI, stop_at=ist(FRI, 17, 0)))
    assert result["status"] == "STOPPED" and "finish time 17:00 IST" in result["detail"]
    assert len(market.windows) == 1                                                # the next one would pass 17:00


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


def test_t2059_the_tail_result_measures_the_backlog_not_its_own_provisional_session(tmp_path, monkeypatch):
    """Live 26 Oct 16:42 IST: a complete tail reported 'backfill 0% of 1744 series complete' (the 01:30 night fetch
    had said 68.8%): progress was measured at the clock while the tail records its session only to the open. Old
    code: AAA (covered through the tail) counted as incomplete, 0 of 3."""
    root, _ = _root(tmp_path)
    summary = _fetch(root, ist(FRI, 16, 10), Market(), tail=FRI, stop_at=ist(FRI, 17, 0))
    out = tmp_path / "result.json"
    monkeypatch.setenv(job_result.ENV, str(out))
    monkeypatch.setattr(cli, "_root", lambda config: root)
    args = Namespace(tail=True, session=FRI.isoformat(), symbols=None, only=None, budget_minutes=None)
    assert cli._report_fetch(summary, _config(), args) == 0
    progress = summary["progress"]
    # AAA: covered to the tail's provisional open = complete; BBB: its 400-day backfill gap remains; CCC: nothing
    assert (progress["series_total"], progress["series_complete"]) == (3, 1)
    detail = job_result.read(out)["detail"]
    assert "33.3% of 3 series complete" in detail and "2026-10-23 provisional" in detail


# ── the batch job ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_evening_tail_job_is_due_at_day_bar_finality_and_stops_at_17():
    settings = load_settings()
    jobs = {j.name: j for j in settings.jobs}
    tail = jobs["backtest_tail"]
    assert tail.module == "replay_lab.backtest.cli" and tail.kite_heavy and tail.require_output
    assert tail.argv(FRI) == ["fetch", "--tail", "--session", "2026-10-23", "--finish-by", "17:00"]
    assert not tail.night_hold and tail.depends_on == ("market-data",)
    # T-2063: due at the chain start, and the chain waits until the schedule says the day bars are final (CAS era
    # 16:05), not a guessed clock time
    from batch_scheduler.jobs import not_before_at
    assert not_before_at(settings, tail, FRI)[0] == market_schedule.bars_final_at(ist(FRI, 16, 30), day_bars=True)
    names = list(jobs)
    # G8 item 4: first of the evening Kite fetches (listed after them it reached 17:00 having fetched nothing)
    assert names.index("backtest_tail") < names.index("minute_history") < names.index("session_options") \
        < names.index("backtest_fetch")
    import yaml
    from pathlib import Path
    registry = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "settings_registry.yaml")
                              .read_text(encoding="utf-8"))
    declared = next(e for e in registry["settings"] if e.get("id") == "ops.batch_jobs")["default"]
    entry = next(j for j in declared if j["name"] == "backtest_tail")
    assert entry["args"] == ["fetch", "--tail", "--session", "{session}", "--finish-by", "17:00"]
