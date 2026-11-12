"""T-3407: a name whose history Kite does not serve ends the capture recovery as a named gap, not a forever-DEFERRED job.

Live 12 Nov 2026: capture_recover for 8, 9 and 11 Nov ended "PARTLY: 0 Kite reads, not_recovered NIFTYFPI" on every pass
(attempts 22): NIFTYFPI is an F&O root (the NIFTY FPI 150 index, NSE index token 418825) with no NSE stock, so the forced
nightly read found no instrument and asked Kite nothing, and the job reported it waiting again. On the old code the forced read
returns no per-name answer, the name stays not_recovered and the job reports deferred.
SIMULATED catalogue and history reads (no market-data), a fixed clock."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime

import pytest

import shared.session
from backtest.tools import capture_recover as job
from backtest.tools import fetch_minute_history as archive

IST = shared.session.IST
SESSION = "2026-11-08"
EVENING = datetime(2026, 11, 12, 20, 45, tzinfo=IST)
# the 12 Nov NSE dump as it is: the index under its own name, no NIFTYFPI stock
CATALOGUE = [{"tradingsymbol": "SBIN", "instrument_token": 779521, "segment": "NSE"},
             {"tradingsymbol": "NIFTY FPI 150", "instrument_token": 418825, "segment": "INDICES"}]


def capture(data, absent) -> None:
    body = {"session": SESSION, "verdict": "LOSS", "plain": "Data lost on Sun 8 Nov: 1 stocks not stored.",
            "indices": {"absent": [], "lost": {}}, "stocks": {"absent": absent, "lost": {}},
            "stream_only": {"absent": [], "in_outage": []}}
    (data / "reconcile").mkdir(parents=True, exist_ok=True)
    (data / "reconcile" / f"capture-{SESSION}.json").write_text(json.dumps(body), encoding="utf-8")


def saved(data) -> dict:
    return json.loads((data / "reconcile" / f"capture-{SESSION}.json").read_text(encoding="utf-8"))


@pytest.fixture
def kite(monkeypatch):
    """The forced nightly read against a simulated catalogue; records every history read it would make."""
    reads: list[str] = []
    catalogue = {"rows": CATALOGUE}

    async def fake_instruments(_client, _exchange):
        return catalogue["rows"]

    async def fake_minutes(_client, _settings, symbol, *_a, **_k):
        reads.append(symbol)
        return [], None
    monkeypatch.setattr(archive, "instruments", fake_instruments)
    monkeypatch.setattr(archive, "read_stock_minutes", fake_minutes)
    monkeypatch.setattr(archive, "option_underlyings", lambda: set())
    monkeypatch.setattr(archive, "SECTOR_INDICES", ())
    return reads, catalogue


def nightly(out):
    async def run(first, last, days, *, client_factory=None, force=frozenset()):
        return await archive.main(first, last, days, client_factory=lambda: _NoClient(), out=out, force=force)
    return run


class _NoClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False


def test_kite_answers_it_has_no_such_instrument_and_reads_nothing(tmp_path, kite):
    reads, _ = kite
    out = asyncio.run(archive.main(date(2026, 11, 8), date(2026, 11, 8), 5, client_factory=_NoClient,
                                   out=tmp_path, force=frozenset({"NIFTYFPI"})))
    assert out["forced"] == {"NIFTYFPI": archive.NOT_IN_KITE} and reads == []


def test_an_empty_catalogue_answer_is_never_taken_as_a_gap(tmp_path, kite):
    _, catalogue = kite
    catalogue["rows"] = []
    out = asyncio.run(archive.main(date(2026, 11, 8), date(2026, 11, 8), 5, client_factory=_NoClient,
                                   out=tmp_path, force=frozenset({"NIFTYFPI"})))
    assert out["forced"] == {"NIFTYFPI": "FAILED"}


def test_a_forced_name_the_catalogue_holds_is_read(tmp_path, kite):
    reads, _ = kite
    out = asyncio.run(archive.main(date(2026, 11, 8), date(2026, 11, 8), 5, client_factory=_NoClient,
                                   out=tmp_path, force=frozenset({"SBIN"})))
    assert reads == ["SBIN"] and out["forced"] == {"SBIN": "READ"}


def test_the_recovery_ends_done_with_the_named_gap(tmp_path, kite):
    capture(tmp_path, ["NIFTYFPI"])
    out = asyncio.run(job.recover(tmp_path, SESSION, clock=lambda: EVENING,
                                  nightly=nightly(tmp_path / "minute_history")))
    assert out["state"] == job.KITE_GAP and out["not_recovered"] == []       # old code: PARTLY, ["NIFTYFPI"]
    assert "Kite's NSE instrument list" in out["gaps"]["NIFTYFPI"]
    after = saved(tmp_path)
    assert after["recovery"]["gaps"] == out["gaps"] and "NIFTYFPI" in after["plain"]
    assert "cannot be recovered" in after["plain"]


def test_a_read_that_did_not_answer_is_still_asked_again(tmp_path):
    capture(tmp_path, ["TCS"])

    async def failed(*_a, **_k):
        return {"forced": {"TCS": "FAILED"}}
    out = asyncio.run(job.recover(tmp_path, SESSION, clock=lambda: EVENING, nightly=failed))
    assert out["state"] == job.PARTLY and out["not_recovered"] == ["TCS"] and out["gaps"] == {}


def test_the_alert_says_it_cannot_be_repaired_and_names_it():
    from ideas.alerts.ops_facts import _repair
    tonight, line = _repair({"state": "KITE_GAP", "gaps": {"NIFTYFPI": "not in Kite's NSE instrument list"}})
    assert tonight is False and "NIFTYFPI" in line and "Cannot be repaired" in line
