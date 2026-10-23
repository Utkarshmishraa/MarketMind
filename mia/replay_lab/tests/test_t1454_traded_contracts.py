"""T-1454: the owner's own traded contracts are archived every session. The contracts come from the Trade Tracker's
read API (closed legs of the day + open positions), a contract outside the universe (not already archived by
minute_history / session_options) gets its 1-minute bars fetched and stored, one already archived is skipped, and the
job is registered after session_options and before kite_archive. SYNTHETIC fixtures; no Kite or tracker call."""
from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import yaml

from batch_scheduler.jobs import load_settings
from replay_lab.tools import fetch_traded_contracts as tool

MIA = Path(__file__).resolve().parents[2]
SESSION = date(2026, 10, 23)
CANDLES = [[f"2026-10-23T09:{15 + i}:00+0530", 5, 5.2, 4.9, 5.1, 100] for i in range(3)]


class Client:
    def __init__(self):
        self.tokens = []

    async def get(self, url, headers=None, params=None):
        self.tokens.append(int(url.split("/historical/")[1].split("/")[0]))
        return httpx.Response(200, json={"provider": "KITE", "candles": CANDLES}, request=httpx.Request("GET", url))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


TRADES = {"items": [
    # a stock option off the index chain window and not an idea contract: outside the archived universe
    {"tradingsymbol": "DIXON26OCT15000CE", "instrument_token": 111, "kind": "OPTION", "exchange": "NFO",
     "exit_at": "2026-10-23T05:00:00+00:00"},
    {"tradingsymbol": "NIFTY26OCTFUT", "instrument_token": 222, "kind": "FUTURE", "exchange": "NFO",
     "exit_at": "2026-10-23T06:00:00+00:00"},
    {"tradingsymbol": "ALREADY26OCT100PE", "instrument_token": 333, "kind": "OPTION", "exchange": "NFO",
     "exit_at": "2026-10-23T06:00:00+00:00"}]}
POSITIONS = {"items": [
    {"tradingsymbol": "TATAELXSI", "instrument_token": 444, "kind": "EQUITY", "exchange": "NSE", "status": "OPEN",
     "opened_at": "2026-10-23T04:00:00+00:00"},
    {"tradingsymbol": "LATER26NOV50CE", "instrument_token": 555, "kind": "OPTION", "status": "OPEN",
     "opened_at": "2026-10-26T04:00:00+00:00"},                                   # opened after the session: not traded
    {"tradingsymbol": "OLD26OCT10CE", "instrument_token": 666, "kind": "OPTION", "status": "CLOSED",
     "closed_at": "2026-10-22T05:00:00+00:00"}]}                                  # closed the day before


def _reader(trades=TRADES, positions=POSITIONS, why=None):
    async def read(url, session):
        assert session == SESSION
        return (None, None, why) if why else (trades, positions, None)
    return read


def _run(tmp_path, monkeypatch, reader):
    monkeypatch.setattr(tool, "OPTIONS_OUT", tmp_path / "options_minute")
    monkeypatch.setattr(tool, "STOCKS_OUT", tmp_path / "minute")
    client = Client()
    summary = asyncio.run(tool.main(SESSION, "http://127.0.0.1:8002", client_factory=lambda: client, reader=reader))
    return summary, client


def test_a_traded_contract_outside_the_universe_is_archived(tmp_path, monkeypatch):
    covered = tmp_path / "options_minute" / "ALREADY26OCT100PE.json"   # session_options already holds this one
    covered.parent.mkdir(parents=True)
    covered.write_text(json.dumps({"candles": [["2026-10-23T09:15:00+0530", 1, 1, 1, 1, 1]]}), encoding="utf-8")
    summary, client = _run(tmp_path, monkeypatch, _reader())
    assert summary["contracts"] == 4 and summary["written"] == 3 and summary["already"] == 1
    assert sorted(client.tokens) == [111, 222, 444]                   # nothing re-fetched, nothing from other days
    option = json.loads((tmp_path / "options_minute" / "DIXON26OCT15000CE.json").read_text(encoding="utf-8"))
    assert option["kind"] == "OPTION" and option["instrument_token"] == 111 and len(option["candles"]) == 3
    assert json.loads((tmp_path / "options_minute" / "NIFTY26OCTFUT.json").read_text())["kind"] == "FUTURE"
    assert json.loads((tmp_path / "minute" / "TATAELXSI.json").read_text())["kind"] == "STOCK"
    assert tool.verdict(summary)[0] == 0
    again, client = _run(tmp_path, monkeypatch, _reader())             # a rerun asks Kite for nothing
    assert again["already"] == 4 and client.tokens == []


def test_code_review_7_a_position_held_through_the_session_and_closed_later_is_archived():
    """Code review 23 Oct #7: open on the session day, CLOSED now with closed_at after it (catch-up or --force-session
    for an earlier day): matched neither branch, so its expiring option bars were never archived."""
    positions = {"items": [
        {"tradingsymbol": "CARRY26OCT200CE", "instrument_token": 777, "kind": "OPTION", "status": "CLOSED",
         "opened_at": "2026-10-22T04:00:00+00:00", "closed_at": "2026-10-26T05:00:00+00:00"},   # held over the 23rd
        {"tradingsymbol": "AFTER26OCT300CE", "instrument_token": 888, "kind": "OPTION", "status": "CLOSED",
         "opened_at": "2026-10-26T04:00:00+00:00", "closed_at": "2026-10-26T05:00:00+00:00"},   # only after it
        {"tradingsymbol": "BEFORE26OCT400CE", "instrument_token": 999, "kind": "OPTION", "status": "CLOSED",
         "opened_at": "2026-10-20T04:00:00+00:00", "closed_at": "2026-10-22T05:00:00+00:00"}]}  # only before it
    assert set(tool.traded_contracts(SESSION, {"items": []}, positions)) == {"CARRY26OCT200CE"}


def test_no_trade_is_a_success_and_an_unreadable_tracker_fails(tmp_path, monkeypatch):
    none, _ = _run(tmp_path, monkeypatch, _reader(trades={"items": []}, positions={"items": []}))
    assert none["contracts"] == 0 and tool.verdict(none) == (0, "no contracts traded this session")
    down, client = _run(tmp_path, monkeypatch, _reader(why="Trade Tracker historical read failed (ConnectError)"))
    assert client.tokens == [] and tool.verdict(down)[0] == 1          # an unknown day is never a quiet success


def test_the_job_is_declared_after_the_minute_archives_and_before_the_kite_archive():
    jobs = {j.name: j for j in load_settings(MIA / "config" / "batches.yaml").jobs}
    names = list(jobs)
    assert names.index("minute_history") < names.index("session_options") < names.index("traded_contracts") \
        < names.index("kite_archive")
    job = jobs["traded_contracts"]
    assert job.module == "replay_lab.tools.fetch_traded_contracts" and job.require_output and job.kite_heavy
    assert jobs["kite_archive"].require_output and jobs["session_options"].require_output
    registry = yaml.safe_load((MIA / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    declared = next(e for e in registry["settings"] if e.get("id") == "ops.batch_jobs")["default"]
    assert "traded_contracts" in [j["name"] for j in declared]


class TrackerClient:
    """The Tracker's two read endpoints; ``status`` for both."""

    def __init__(self, status=200):
        self.status, self.urls = status, []

    async def get(self, url, params=None):
        self.urls.append((url, params))
        body = TRADES if url.endswith("/personal/trades") else POSITIONS
        return httpx.Response(self.status, json=body, request=httpx.Request("GET", url))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def test_the_tracker_is_read_through_its_http_read_api_only():
    client = TrackerClient()
    trades, positions, why = asyncio.run(tool.read_tracker("http://trades:8002/", SESSION, lambda: client))
    assert why is None and trades == TRADES and positions == POSITIONS
    assert client.urls == [("http://trades:8002/api/tracker/personal/trades", {"from": "2026-10-23", "to": "2026-10-23"}),
                           ("http://trades:8002/api/tracker/personal/positions", {"status": "all"})]
    down = asyncio.run(tool.read_tracker("http://trades:8002", SESSION, lambda: TrackerClient(503)))
    assert down[:2] == (None, None) and "HTTPStatusError" in down[2]
    assert asyncio.run(tool.read_tracker(None, SESSION))[2] == "Trade Tracker URL not configured"
