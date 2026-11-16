"""T-3252: the after-close job fetches the 1-minute bars of every option contract the session's engine signals (any
status, blocked included) and ideas named, skipping those already stored for the day, into universe/options_minute
labelled FETCHED_AFTER_SESSION; registered in the after-close chain after traded_contracts and before kite_archive.
Before T-3252 no job read engine_signals: a contract named only by a blocked signal was never archived (6 Nov: 110 of
166 My strategy signals blocked in the replay). SYNTHETIC fixtures; a fake Kite client, no network."""
from __future__ import annotations

import asyncio
import gzip
import json
from datetime import date
from pathlib import Path

import httpx
import yaml

from jobs.jobs import load_settings
from backtest.tools import fetch_signal_contracts as tool
from ideas.ideas.store import IdeaStore
from ideas.signal_router import _SCHEMA as SIGNAL_SCHEMA

CORE = Path(__file__).resolve().parents[2]
SESSION = date(2026, 11, 6)
CANDLES = [[f"2026-11-06T09:{15 + i}:00+0530", 5, 5.2, 4.9, 5.1, 100] for i in range(3)]
TOKENS = {"NIFTY26N1025500CE": 101, "BANKNIFTY26NOV52000PE": 202, "STORED26NOV100CE": 303, "OTHERDAY26NOV10CE": 404}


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


def _signal(conn, sid, session, status, reason, would_be=None):
    conn.execute("INSERT INTO engine_signals (signal_id, session, symbol, side, bar_open, received_at, status, reason,"
                 " idea_id, would_be_json, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, session, "NIFTY", "CE", f"{session}T09:30:00+05:30", f"{session}T09:45:00+05:30", status,
                  reason, None, json.dumps(would_be) if would_be else None, "{}"))


def _day(tmp_path: Path) -> tuple[Path, Path, Path]:
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.executescript(SIGNAL_SCHEMA)
        _signal(conn, "a", "2026-11-06", "blocked", "NO_PREMIUM: no 1-minute premium for NIFTY26N1025500CE")
        _signal(conn, "b", "2026-11-06", "blocked", "EVALUATION_ERROR: DataGap: DATA_GAP: no recorded 1-minute bars "
                                                    "for BANKNIFTY26NOV52000PE on 2026-11-06")
        _signal(conn, "c", "2026-11-06", "observed", "observe mode",
                {"status": "blocked", "reason": "STALE_PREMIUM: last STORED26NOV100CE premium is older"})
        _signal(conn, "d", "2026-11-06", "blocked", "BAN_LIST: SAIL is in the F&O ban list")   # names no contract
        _signal(conn, "e", "2026-11-05", "blocked", "NO_PREMIUM: no 1-minute premium for OTHERDAY26NOV10CE")
    out = tmp_path / "options_minute"
    out.mkdir()
    (out / "STORED26NOV100CE.json").write_text(json.dumps({"candles": [["2026-11-06T09:15:00+0530", 1, 1, 1, 1, 1]]}),
                                               encoding="utf-8")
    state = tmp_path / "insight"
    state.mkdir()
    lines = ["instrument_token,tradingsymbol,name,expiry,strike,instrument_type"]
    lines += [f"{tok},{name},X,2026-11-10,1,CE" for name, tok in TOKENS.items()]
    with gzip.open(state / "instruments-NFO-2026-11-06.csv.gz", "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return db, out, state


def test_the_job_selects_exactly_the_days_named_contracts_not_yet_stored(tmp_path):
    db, out, state = _day(tmp_path)
    named = tool.named_contracts(db, SESSION)
    assert set(named) == {"NIFTY26N1025500CE", "BANKNIFTY26NOV52000PE", "STORED26NOV100CE"}   # not the 5 Nov one
    todo, counts = tool.select(SESSION, named, out, tool.instrument_tokens(SESSION, set(named), state))
    assert [(n, c["instrument_token"]) for n, c in todo] == [("BANKNIFTY26NOV52000PE", 202), ("NIFTY26N1025500CE", 101)]
    assert counts == {"contracts": 3, "already": 1, "no_token": 0, "expired": 0}


def test_the_job_fetches_them_once_labelled_after_the_session(tmp_path):
    db, out, state = _day(tmp_path)
    client = Client()
    summary = asyncio.run(tool.main(SESSION, db, client_factory=lambda: client, out=out, state=state, today=SESSION))
    assert sorted(client.tokens) == [101, 202]
    assert summary["written"] == 2 and summary["already"] == 1 and tool.verdict(summary)[0] == 0
    stored = json.loads((out / "NIFTY26N1025500CE.json").read_text(encoding="utf-8"))
    assert stored["capture"] == "FETCHED_AFTER_SESSION" and stored["source"] == "KITE_HISTORICAL"
    assert len(stored["candles"]) == 3
    client = Client()
    rerun = asyncio.run(tool.main(SESSION, db, client_factory=lambda: client, out=out, state=state, today=SESSION))
    assert client.tokens == [] and rerun["already"] == 3                # a rerun asks Kite for nothing


def test_no_named_contract_is_a_success(tmp_path):
    summary = asyncio.run(tool.main(SESSION, tmp_path / "missing.sqlite3", out=tmp_path / "o", state=tmp_path))
    assert summary["contracts"] == 0 and tool.verdict(summary)[0] == 0


def test_the_job_is_in_the_after_close_chain_after_traded_contracts_and_before_the_archive():
    jobs = {j.name: j for j in load_settings(CORE / "config" / "batches.yaml").jobs}
    names = list(jobs)
    assert names.index("session_options") < names.index("traded_contracts") < names.index("signal_contracts") \
        < names.index("kite_archive")
    job = jobs["signal_contracts"]
    assert job.module == "backtest.tools.fetch_signal_contracts" and job.require_output and job.kite_heavy
    registry = yaml.safe_load((CORE / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    declared = next(e for e in registry["settings"] if e.get("id") == "ops.batch_jobs")["default"]
    assert "signal_contracts" in [j["name"] for j in declared]


def test_a_contract_expired_before_today_is_never_asked_for_and_is_not_a_failure(tmp_path):
    # 8 Nov 2026: a catch-up run of 19 Oct asked Kite for BIOCON26OCT345PE (expired 28 Oct) three times and FAILED the
    # job; Kite serves history only for unexpired contracts, so an expired contract is counted 'expired', not failed.
    db, out, state = _day(tmp_path)
    client = Client()
    summary = asyncio.run(tool.main(SESSION, db, client_factory=lambda: client, out=out, state=state, today=date(2026, 11, 20)))
    assert client.tokens == [] and summary["expired"] == 2 and summary["failed"] == 0
    code, line = tool.verdict(summary)
    assert code == 0 and "2 expired before today" in line
