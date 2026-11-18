"""T-4117: the guarded Drishti client. A fake Drishti (httpx.MockTransport) and a fixed clock: no network, 0 credits.

Every safety property the v2 POC had, each tested here: priced before sending, atomic reservations across threads and
processes (only one of two workers gets the last credits), run budget, daily cap and the 700 reserve floor, the live
balance first and the lower of the two balances, warnings at 200 and 250 spent, no retries, the append-only ledger,
reconcile against Drishti's ledger, the answer cache, redaction of secret-named fields, the `to` date and free routes
that no credit limit stops.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from aiad.providers.drishti import client as dc
from aiad.providers.drishti import contracts, costs, reconcile, reserve, settings, store

T0 = datetime(2026, 11, 19, 4, 0, tzinfo=UTC)
SRC = Path(__file__).resolve().parents[1] / "src"
KEY = "dk_live_example_key_0123456789"


class Clock:
    def __init__(self, at: datetime = T0) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def fake(seen: list, *, balance: float = 1000.0, fail: Exception | None = None, status: int = 200,
         ledger_rows: list | None = None) -> httpx.Client:
    """A fake Drishti: usage answers `balance`, the ledger route `ledger_rows`, every other route one row (or `fail`)."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == dc.USAGE:
            return httpx.Response(200, json={"data": {"balance": balance}})
        if request.url.path == reconcile.LEDGER:
            return httpx.Response(200, json={"data": ledger_rows or []})
        if fail is not None:
            raise fail
        return httpx.Response(status, json={"data": [{"id": "a1"}], "has_next": False})

    return httpx.Client(base_url=dc.BASE, transport=httpx.MockTransport(handler))


def make(path: Path, http: httpx.Client, *, run=100.0, daily=1000.0, floor=0.0, clock=None, pace=None):
    budget = dc.Budget(run_credits=run, daily_credits=daily, reserve_floor=floor, ticket="T-4117")
    return dc.DrishtiClient(budget, http=http, db=path, clock=clock or Clock(), pace=pace)


def billable(seen):
    return [r for r in seen if r.url.path not in (dc.USAGE, reconcile.LEDGER)]


# ---- priced before it is sent -------------------------------------------------------------------------------------

def test_every_call_is_priced_from_the_published_table_before_it_is_sent(tmp_path):
    seen: list = []
    c = make(tmp_path / "d.sqlite3", fake(seen))
    c.open_balance()
    assert costs.estimate("/v1/news") == 1 and costs.estimate("/v1/alerts") == 5
    assert costs.estimate("/v1/announcements", {"limit": 10, "detailed": True}) == 20
    with pytest.raises(dc.Refused, match="no published credit cost"):
        c.get("/v1/unknown-product", purpose="t")
    with pytest.raises(dc.Refused, match="explicit limit"):
        c.get("/v1/announcements", purpose="t")          # per item without a limit cannot be bounded
    with pytest.raises(dc.Refused, match="detail route"):
        c.get("/v1/earnings/detail", {"symbol": "INFY"}, purpose="t")
    assert billable(seen) == []


def test_without_the_live_balance_nothing_billable_is_sent_but_free_routes_are(tmp_path):
    seen: list = []
    c = make(tmp_path / "d.sqlite3", fake(seen), run=0, daily=0)   # every credit limit at zero
    with pytest.raises(dc.Refused, match="balance has not been read"):
        make(tmp_path / "d.sqlite3", fake(seen)).get("/v1/news", {"page": 1}, purpose="t")
    assert billable(seen) == []
    c.get("/v1/earnings/upcoming", purpose="free")   # free: no credit limit ever stops it
    assert c.provider_balance("free") == 1000.0
    assert [r.url.path for r in seen] == ["/v1/earnings/upcoming", dc.USAGE]


def test_the_balance_read_first_uses_the_lower_of_drishti_and_our_ledger(tmp_path):
    path, seen = tmp_path / "d.sqlite3", []
    c = make(path, fake(seen, balance=990.0))
    assert c.open_balance() == 990.0                       # nothing in our ledger yet: Drishti is lower
    c.get("/v1/alerts", purpose="t")                       # 5 by our ledger
    for page in range(2, 10):
        c.get("/v1/alerts", {"page": page}, purpose="t")   # 45 by our ledger
    later = make(path, fake([], balance=999.0))            # Drishti behind (says 999), our ledger says 1000 - 45
    assert later.open_balance() == 955.0


def test_the_reserve_floor_of_700_keeps_the_first_phase_at_300(tmp_path, monkeypatch):
    for name in ("AIAD_DRISHTI_RESERVE_CREDITS", "AIAD_DRISHTI_GRANT_CREDITS", "AIAD_DRISHTI_DAILY_CREDITS"):
        monkeypatch.delenv(name, raising=False)
    assert (settings.grant(), settings.reserve_floor(), settings.daily_cap()) == (1000.0, 700.0, 300.0)
    seen: list = []
    c = make(tmp_path / "d.sqlite3", fake(seen, balance=705.0), floor=settings.reserve_floor())
    c.open_balance()
    c.get("/v1/alerts", purpose="t")                       # 705 -> 700: allowed
    with pytest.raises(dc.Refused, match="below the reserve of 700"):
        c.get("/v1/news", purpose="t")                     # one more credit would cross the floor
    assert len(billable(seen)) == 1


def test_run_budget_and_daily_cap_refuse_before_sending(tmp_path):
    path, seen = tmp_path / "d.sqlite3", []
    c = make(path, fake(seen), run=6, daily=8)
    c.open_balance()
    c.get("/v1/alerts", purpose="t")
    with pytest.raises(dc.Refused, match="this run has 1 left of its 6"):
        c.get("/v1/alerts", {"page": 2}, purpose="t")
    other = make(path, fake(seen), run=100, daily=8)       # another run the same UTC day
    other.open_balance()
    with pytest.raises(dc.Refused, match="today's cap of 8"):
        other.get("/v1/alerts", {"page": 3}, purpose="t")
    assert len(billable(seen)) == 1


def test_warnings_at_200_and_250_spent(tmp_path, caplog, monkeypatch):
    monkeypatch.delenv("AIAD_DRISHTI_WARN_SPENT", raising=False)
    c = make(tmp_path / "d.sqlite3", fake([], balance=801.0))
    c.open_balance()
    assert c.warn_spent() == []                            # 199 spent
    c.get("/v1/news", purpose="t")
    assert c.warn_spent() == [200.0]
    c.balance = 751.0
    with caplog.at_level(logging.WARNING, logger="aiad.providers.drishti.client"):
        assert c.warn_spent() == [200.0, 250.0]
    assert "drishti_credit_warning" in caplog.text and "warning_level=250" in caplog.text


# ---- atomic reservations ------------------------------------------------------------------------------------------

def test_two_threads_race_for_the_last_credits_and_only_one_sends(tmp_path):
    """T-4135: each claimant asks a DIFFERENT page (same 5 credits), so the answer cache can never serve the later one.
    Under load one thread used to finish before the other began; the repeat then came from the cache at 0 credits
    (nothing sent) and read as a second "sent". The winner's request is held inside the fake Drishti until the other
    claimant has been refused, so the refusal always meets the winner's OPEN reservation: real overlap, no timing."""
    path, seen, out = tmp_path / "d.sqlite3", [], {}
    store.connect(path).close()
    barrier, refused = threading.Barrier(2), threading.Event()

    def held(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert refused.wait(60), "the other claimant was never refused while this one held its reservation"
        return httpx.Response(200, json={"data": [{"id": "a1"}]})

    def go(page: int) -> None:
        c = make(path, httpx.Client(base_url=dc.BASE, transport=httpx.MockTransport(held)), floor=700)
        c.balance, c.balance_row = 705.0, 0
        barrier.wait()
        try:
            c.get("/v1/alerts", {"page": page}, purpose="race")
            out[page] = "sent"
        except dc.Refused as exc:
            out[page] = str(exc)
            refused.set()
        finally:
            c.close()

    threads = [threading.Thread(target=go, args=(page,)) for page in (1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not any(t.is_alive() for t in threads)
    results = sorted(out.values())
    assert len(seen) == 1 and results[-1] == "sent", out
    assert "below the reserve of 700" in results[0], out
    con = store.connect(path)
    assert con.execute("SELECT COUNT(*) FROM credit_ledger WHERE endpoint = '/v1/alerts'").fetchone()[0] == 1
    assert con.execute("SELECT status FROM credit_reservations").fetchall() == [("settled",)]


WORKER = """
import json, sys
import httpx
from aiad.providers.drishti import client as dc
sent = []
def handler(request):
    sent.append(request.url.path)
    print("holding", flush=True)   # inside the request: this worker's reservation is open
    sys.stdin.readline()           # held until the parent has seen the other worker refused
    return httpx.Response(200, json={"data": [{"id": "a1"}]})
http = httpx.Client(base_url=dc.BASE, transport=httpx.MockTransport(handler))
c = dc.DrishtiClient(dc.Budget(100, 1000, 700, "T-4117"), http=http, db=__import__("pathlib").Path(sys.argv[1]))
c.balance, c.balance_row = 705.0, 0
print("ready", flush=True)
sys.stdin.readline()   # both workers start together
try:
    c.get("/v1/alerts", {"page": int(sys.argv[2])}, purpose="race")
    print(json.dumps(["sent", len(sent)]), flush=True)
except dc.Refused as exc:
    print(json.dumps(["refused", str(exc), len(sent)]), flush=True)
"""


def test_two_processes_race_for_the_last_credits_and_only_one_sends(tmp_path):
    """T-4135: two processes, each asking a different page (the cache cannot answer either), started together. After
    "go" each prints one line: the winner "holding" from inside its request (its reservation open), the loser its
    refusal. The winner is let go only after the loser's line, so the loser always met the open reservation."""
    path = tmp_path / "d.sqlite3"
    store.connect(path).close()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(SRC), os.environ.get("PYTHONPATH", "")])}
    procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(path), str(page)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True, env=env) for page in (1, 2)]
    try:
        for p in procs:
            assert p.stdout.readline().strip() == "ready"
        for p in procs:
            p.stdin.write("go\n")
            p.stdin.flush()
        first = [p.stdout.readline().strip() for p in procs]   # one line each, in whichever order they ran
        assert sorted(first)[-1] == "holding" and sorted(first)[0].startswith("["), first   # never two holding
        loser = json.loads(sorted(first)[0])
        winner = procs[first.index("holding")]
        winner.stdin.write("release\n")
        winner.stdin.flush()
        won = json.loads(winner.communicate(timeout=120)[0].strip().splitlines()[-1])
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
    assert (loser[0], won) == ("refused", ["sent", 1]), (loser, won)
    assert "below the reserve of 700" in loser[1] and loser[2] == 0
    con = store.connect(path)
    assert con.execute("SELECT COUNT(*) FROM credit_ledger WHERE endpoint = '/v1/alerts'").fetchone()[0] == 1
    assert con.execute("SELECT status FROM credit_reservations").fetchall() == [("settled",)]


def test_an_open_reservation_of_another_worker_counts(tmp_path):
    path = tmp_path / "d.sqlite3"
    other = store.connect(path)
    limits = reserve.Limits("other-run", 100, 1000, 0, 1000.0, 0)
    assert reserve.reserve(other, request_id="r1", route="/v1/alerts", params={}, est=5, limits=limits, now=T0) is None
    seen: list = []
    c = make(path, fake(seen), daily=9)
    c.open_balance()
    with pytest.raises(dc.Refused, match="today's cap of 9"):
        c.get("/v1/alerts", purpose="t")
    assert billable(seen) == []


# ---- sent once, ledger, cache, redaction ---------------------------------------------------------------------------

def test_no_retries_a_lost_answer_stays_unresolved_and_counted(tmp_path):
    path, seen = tmp_path / "d.sqlite3", []
    c = make(path, fake(seen, fail=httpx.ReadTimeout("no answer")))
    c.open_balance()
    with pytest.raises(dc.Failed, match="UNRESOLVED at 5 credits"):
        c.get("/v1/alerts", purpose="t")
    assert len(billable(seen)) == 1                        # sent once, never again
    assert c.con.execute("SELECT status FROM credit_reservations").fetchall() == [("unresolved",)]
    later = make(path, fake(seen), daily=9)                # the unknown 5 are never assumed free
    later.open_balance()
    with pytest.raises(dc.Refused, match="today's cap of 9"):
        later.get("/v1/alerts", {"page": 2}, purpose="t")
    failing = make(tmp_path / "e.sqlite3", fake(seen, status=500))
    failing.open_balance()
    with pytest.raises(dc.Failed, match="HTTP 500"):
        failing.get("/v1/news", purpose="t")
    assert len(billable(seen)) == 2                        # the failed one too: sent once, recorded, not retried


def test_the_ledger_is_append_only_and_a_reservation_only_moves_forward(tmp_path):
    c = make(tmp_path / "d.sqlite3", fake([]))
    c.open_balance()
    c.get("/v1/alerts", purpose="t")
    with pytest.raises(Exception, match="only moves forward"):
        c.con.execute("UPDATE credit_reservations SET status = 'reserved'")
    with pytest.raises(Exception, match="never deleted"):
        c.con.execute("DELETE FROM credit_reservations")
    with pytest.raises(Exception, match="append-only"):
        c.con.execute("UPDATE credit_ledger SET actual_credits = 1")
    with pytest.raises(Exception, match="append-only"):
        c.con.execute("DELETE FROM credit_ledger")


def test_a_repeat_comes_from_the_cache_and_costs_0(tmp_path):
    seen: list = []
    c = make(tmp_path / "d.sqlite3", fake(seen))
    c.open_balance()
    first = c.get("/v1/news", {"page": 1, "symbols": ["INFY"]}, purpose="t")
    again = c.get("/v1/news", {"symbols": ["INFY"], "page": 1}, purpose="t")
    assert first == again and len(billable(seen)) == 1
    rows = c.con.execute("SELECT estimated_credits, from_cache, outcome FROM credit_ledger WHERE endpoint = '/v1/news'"
                         " ORDER BY id").fetchall()
    assert rows == [(1.0, 0, "answered"), (0.0, 1, "cache")]


def test_secret_named_fields_and_our_key_are_redacted_before_storing_or_returning(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"data": [{"entry_type": "debit", "api_key": KEY, "note": f"key {KEY} used",
                                                   "nested": {"X-Api-Key": KEY, "token": "t0k"}}]})

    http = httpx.Client(base_url=dc.BASE, transport=httpx.MockTransport(handler))
    c = dc.DrishtiClient(dc.Budget(0, 0, 0, "T-4117"), http=http, db=tmp_path / "d.sqlite3", clock=Clock(), key=KEY)
    body = c.get(reconcile.LEDGER, {"limit": 200}, purpose="t")
    row = body["data"][0]
    assert row["api_key"] == dc.HIDDEN and row["nested"] == {"X-Api-Key": dc.HIDDEN, "token": dc.HIDDEN}
    assert KEY not in row["note"]
    stored = c.con.execute("SELECT body FROM answers").fetchone()[0]
    ledger = json.dumps(c.con.execute("SELECT * FROM credit_ledger").fetchall())
    assert KEY not in stored and "t0k" not in stored and KEY not in ledger


def test_the_key_comes_only_from_the_env_file_and_none_means_nothing_is_sent(tmp_path, monkeypatch):
    env = tmp_path / "server.env"
    env.write_text("OTHER=1\nexport DRISHTI_API_KEY='abc123'\n", encoding="utf-8")
    monkeypatch.setenv("DRISHTI_API_KEY", "from-the-environment")
    monkeypatch.delenv(settings.KEY_FILE_ENV, raising=False)
    assert settings.api_key() is None                      # never read from the process environment
    monkeypatch.setenv(settings.KEY_FILE_ENV, str(env))
    assert settings.api_key() == "abc123"
    monkeypatch.setenv(settings.KEY_FILE_ENV, str(tmp_path / "missing.env"))
    c = dc.DrishtiClient(dc.Budget(10, 10, 0, "t"), db=tmp_path / "d.sqlite3")
    assert c.http is None
    with pytest.raises(dc.Refused, match="no Drishti key"):
        c.get("/v1/account/usage", purpose="t")


def test_the_to_date_is_the_day_after_the_last_wanted_day():
    assert contracts.to_param(date(2026, 11, 19)) == "2026-11-20"
    assert contracts.to_param(date(2026, 12, 31)) == "2027-01-01"


# ---- reconcile ------------------------------------------------------------------------------------------------------

def _unresolved(tmp_path, clock):
    c = make(tmp_path / "d.sqlite3", fake([], fail=httpx.ConnectError("reset")), clock=clock)
    c.open_balance()
    with pytest.raises(dc.Failed):
        c.get("/v1/alerts", purpose="t")
    return c


def _debit(rid, at, amount=-5, route="alerts"):
    return {"entry_type": "debit", "amount": amount, "balance_after": 995, "request_id": rid, "route_id": route,
            "created_at": at.isoformat().replace("+00:00", "Z"), "api_key": KEY}


def test_reconcile_matches_our_request_id_first(tmp_path):
    clock = Clock()
    c = _unresolved(tmp_path, clock)
    rid = c.con.execute("SELECT request_id FROM credit_reservations").fetchone()[0]
    c.http = fake([], ledger_rows=[_debit("other", T0), _debit(rid, T0 + timedelta(seconds=2), -4)])
    clock.at = T0 + timedelta(minutes=1)
    [m] = reconcile.run(c)
    assert (m.outcome, m.actual) == ("matched", 4.0)
    assert c.con.execute("SELECT status, actual_credits FROM credit_reservations").fetchall() == [("reconciled", 4.0)]
    assert c.con.execute("SELECT outcome FROM credit_ledger WHERE purpose = 'reconcile'").fetchall() == [("reconciled",)]


def test_reconcile_by_route_and_time_and_no_debit_after_the_window(tmp_path):
    clock = Clock()
    c = _unresolved(tmp_path, clock)
    c.http = fake([], ledger_rows=[_debit("drishti-1", T0 + timedelta(seconds=3))])
    clock.at = T0 + timedelta(minutes=2)
    [m] = reconcile.run(c)
    assert (m.outcome, m.actual) == ("matched", 5.0)
    (tmp_path / "x").mkdir()
    d = _unresolved(tmp_path / "x", clock)
    d.http = fake([], ledger_rows=[])
    clock.at = clock.at + timedelta(minutes=1)
    assert [m.outcome for m in reconcile.run(d)] == ["unresolved"]   # the window has not settled yet
    clock.at = clock.at + timedelta(minutes=10)
    assert [(m.outcome, m.actual) for m in reconcile.run(d)] == [("no debit", 0.0)]


def test_finish_reconciles_and_records_the_real_debit_after_the_run(tmp_path):
    seen: list = []
    c = make(tmp_path / "d.sqlite3", fake(seen, balance=1000.0))
    c.open_balance()
    c.get("/v1/news", purpose="t")
    c.http = fake(seen, balance=999.0)
    out = reconcile.finish(c)
    assert out["real"] == 1.0 and out["estimated"] == 1.0 and out["problems"] == []
    row = c.con.execute("SELECT balance_before, balance_after, actual_credits FROM credit_ledger"
                        " WHERE purpose = 'reconcile'").fetchone()
    assert row == (1000.0, 999.0, 1.0)
