"""T-3391 (owner 12 Nov 2026 18:30): two Kite accounts by role (the second account, the mother's, is the main BOOK; the
primary account, the owner's, is TRACKED) and market data runs on whichever key is logged in.

* the registry: a role apart from the id, exactly one book; one account = the primary is the book (today's behaviour);
* either key alone runs every market-data read; with both, the book's key first and the bulk lane the tracked key first;
* no spill-over (committee review 13 Nov 2026, Kite Connect terms 2(a)/(b)): a read whose key is busy or answered 429
  stays on that key (the key rests, the read fails labelled RATE_LIMITED or waits a short rest); only a key whose
  session ended (403 TokenException) hands its reads to the other logged-in key; a rejected key never blocks the other;
* account reads (profile, margins) stay on the book's key alone, never another person's book.
Mocked transport, fake limiter; no Kite, no real credentials."""
from __future__ import annotations

import asyncio
import time

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import CALLER, KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Owner", "tracked"), KiteAccount("second", "Mother", "book"))


class Reply:
    def __init__(self, status: int, body: dict, headers: dict | None = None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.text = "x"

    def json(self):
        return self._body


OK = Reply(200, {"status": "success", "data": {"ok": True}})
RATE = Reply(429, {"status": "error", "error_type": "NetworkException", "message": "Too many requests"})
REJECTED = Reply(403, {"status": "error", "error_type": "TokenException", "message": "SIMULATED: bad token"})


class Kite:
    """Answers per token (a list is popped in order); records which key each call used and the calls in flight."""

    def __init__(self, answers: dict | None = None):
        self.answers, self.seen, self.in_flight, self.most_in_flight = answers or {}, [], 0, 0

    async def get(self, url, params=None, headers=None):
        token = headers["Authorization"].rsplit(":", 1)[1]
        self.seen.append(token)
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        await asyncio.sleep(0)
        self.in_flight -= 1
        answer = self.answers.get(token, OK)
        return answer.pop(0) if isinstance(answer, list) else answer


@pytest.fixture
def keys(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))   # T-3441: the key rests live here
    held = {"primary": ("keyO", "tokO"), "second": ("keyM", "tokM")}

    def creds(account=None):
        return held.get(account or "primary", (None, None))
    monkeypatch.setattr(kite_mod, "read_session_credentials", creds)
    from market_data import api as api_mod
    monkeypatch.setattr(api_mod, "read_session_credentials", creds)
    granted = []

    async def acquire(family, account=None):
        granted.append(account or "primary")
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    return held, granted, tmp_path


def read(client, path="/quote", caller="ideas"):
    async def go():
        CALLER.set(caller)
        return await client._get(path)
    return asyncio.run(go())


def test_t3391_roles_are_apart_from_the_id_and_exactly_one_is_the_book(tmp_path):
    # the registry as shipped (owner 12 Nov 2026): account B the book, account A (primary, its history rows) tracked
    assert kite_session.load_accounts() == (KiteAccount("primary", "Account A", "tracked"),
                                            KiteAccount("second", "Account B (main)", "book"))
    one = (KiteAccount("primary", "Account A", "book"),)                    # one account: today's behaviour
    assert kite_session.key_order(accounts=one) == kite_session.key_order("bulk", accounts=one) == ("primary",)
    path = tmp_path / "k.yaml"
    path.write_text("accounts:\n  - {id: primary, label: Owner, role: tracked}\n  - {id: second, label: Mother, role: book}\n")
    assert kite_session.load_accounts(path) == ROLES
    path.write_text("accounts:\n  - {id: primary, label: A}\n  - {id: second, label: B}\n")      # T-3313's two rows
    assert [a.role for a in kite_session.load_accounts(path)] == ["book", "tracked"]
    for bad in ("accounts:\n  - {id: primary, label: A, role: book}\n  - {id: second, label: B, role: book}\n",
                "accounts:\n  - {id: primary, label: A, role: owner}\n",
                "accounts:\n  - {id: primary, label: A, role: tracked}\n"):                        # no book at all
        path.write_text(bad)
        with pytest.raises(ValueError):
            kite_session.load_accounts(path)


def test_t3391_key_order_book_first_bulk_tracked_first(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    assert kite_session.key_order() == kite_session.key_order("urgent") == ("second", "primary")
    assert kite_session.key_order("bulk") == ("primary", "second")
    assert kite_session.book_account().id == "second"


def test_t3391_another_accounts_session_sits_beside_the_primary_file(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    primary = tmp_path / "session.env"
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(primary))
    monkeypatch.delenv("SERVER_KITE_ENV_FILE_SECOND", raising=False)
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert kite_session.session_file("second") == tmp_path / "session.second.env"
    assert kite_session.sibling_session_file(tmp_path / ".env.local", "second").name == ".env.second.local"
    assert kite_session.active_session_credentials() == (None, None)
    (tmp_path / "session.second.env").write_text("ZERODHA_API_KEY=keyM\nZERODHA_ACCESS_TOKEN=tokM\n")
    assert kite_session.active_session_credentials() == ("keyM", "tokM")     # only the book's key is logged in
    primary.write_text("ZERODHA_API_KEY=keyO\nZERODHA_ACCESS_TOKEN=tokO\n")
    assert [r[0] for r in kite_session.logged_in_keys("bulk")] == ["primary", "second"]
    (tmp_path / "session.second.env").unlink()
    assert kite_session.active_session_credentials() == ("keyO", "tokO")     # only the tracked key: it runs it all


@pytest.mark.parametrize("alone", ["primary", "second"])
def test_t3391_either_key_alone_runs_every_market_data_read(keys, alone):
    held, granted, tmp = keys
    token = held[alone][1]
    held["second" if alone == "primary" else "primary"] = (None, None)    # the other key is not logged in
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    for path, caller in (("/quote", "ideas"), ("/instruments/historical/1/minute", "backtest"),
                         ("/instruments/historical/1/minute", "signal-engine")):
        assert read(client, path, caller) == {"ok": True}
    assert set(kite.seen) == {token} and set(granted) == {alone}


def test_t3391_both_keys_book_first_and_bulk_on_the_tracked_key(keys):
    _, granted, tmp = keys
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    read(client, "/quote", "signal-engine")
    read(client, "/instruments/historical/1/minute", "backtest")          # bulk lane
    assert kite.seen == ["tokM", "tokO"] and granted == ["second", "primary"]
    assert client.calls_by_account == {"second": 1, "primary": 1}


def test_review_a_busy_key_keeps_its_reads(keys, monkeypatch):
    """Committee review 13 Nov 2026 (action 10): a key whose budget is queued up keeps its reads (they wait for its
    slots); old code: the read moved to the other key (spills["budget"])."""
    _, granted, tmp = keys
    # the book's quote budget queued up for 10 s (the old spill read this estimate; nothing may act on it now)
    monkeypatch.setattr(kite_limiter, "wait_estimate", lambda family, account=None, now=None:
                        10.0 if account == "second" else 0.0, raising=False)
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    client.read_spread = {**client.read_spread, "enabled": False}   # T-3857 (19 Nov 2026): with the spread on, a quote
    for _ in range(5):                                              # goes on the freer key (test_t3857_read_spread.py)
        read(client, "/quote")
    assert kite.seen == ["tokM"] * 5 and granted == ["second"] * 5 and client.spills == {"session_ended": 0}


def test_review_a_429_rests_the_key_and_fails_labelled_never_moves(keys, monkeypatch):
    """Committee review 13 Nov 2026 (action 10, Kite terms 2(a)/(b); owner decision D2 pending): on a 429 the read is not
    re-sent on the other key; it fails RATE_LIMITED, the key rests (Retry-After), and a later read on that key waits a
    short rest or fails labelled at once without a Kite call. Old code: the read went on the other key."""
    _, _, tmp = keys
    slept = []

    real_sleep = asyncio.sleep

    async def sleep(seconds):                                               # a short rest is waited, not slept here
        if seconds:
            slept.append(seconds)
        await real_sleep(0)
    monkeypatch.setattr(kite_mod.asyncio, "sleep", sleep)
    kite = Kite({"tokM": [Reply(429, RATE._body, {"Retry-After": "30"}), Reply(429, RATE._body), OK]})
    client = KiteClient(tmp, client=kite)
    client.read_spread = {**client.read_spread, "enabled": False}   # T-3857 (19 Nov 2026): the spread retries a quote 429
    with pytest.raises(KiteError) as first:                         # once on the other key; off = this fixed rule
        read(client, "/quote")
    assert first.value.status == "RATE_LIMITED" and first.value.retry_after == 30.0
    assert "not moved to another key" in str(first.value)
    assert kite.seen == ["tokM"] and client.rate_limited_by_account == {"second": 1}
    with pytest.raises(KiteError) as resting:                               # 30 s rest: refused at once, no Kite call
        read(client, "/quote")
    assert resting.value.status == "RATE_LIMITED" and kite.seen == ["tokM"] and slept == []
    slot = kite_limiter._state_file("quote", "second")                     # T-3441: the key's shared rest
    assert float(slot.read_text()) >= time.time() + 25
    slot.write_text(repr(time.time() - 1))                                  # the rest is over: the key is asked again
    asked = time.time()
    with pytest.raises(KiteError) as second:
        read(client, "/quote")                                              # a second 429, no Retry-After: 3 s rest
    assert second.value.retry_after == kite_limiter.RATE_LIMIT_COOL_S
    assert float(slot.read_text()) >= asked + kite_limiter.RATE_LIMIT_COOL_S
    slot.write_text(repr(time.time() + 4.0))                                # a short rest (within RATE_LIMIT_WAIT_MAX_S)
    assert read(client, "/quote") == {"ok": True}                           # waits the short rest, on the same key
    assert len(slept) == 1 and 3.0 < slept[0] <= 4.0 and kite.seen == ["tokM", "tokM", "tokM"]
    assert "tokO" not in kite.seen and client.spills == {"session_ended": 0}


def test_review_the_market_data_api_answers_a_429_labelled_with_its_rest():
    from market_data.api import _STATUS_HTTP, _error_headers
    assert _STATUS_HTTP["RATE_LIMITED"] == 503 and _error_headers("RATE_LIMITED", 29.6) == {"Retry-After": "30"}


def test_t3391_a_rejected_key_never_blocks_the_other(keys):
    _, _, tmp = keys
    kite = Kite({"tokM": REJECTED})
    client = KiteClient(tmp, client=kite)
    assert read(client, "/quote") == {"ok": True}                           # the read itself moved to the other key
    assert read(client, "/quote") == {"ok": True}
    assert kite.seen == ["tokM", "tokO", "tokO"]                            # the rejected token is not sent again
    assert client.spills == {"session_ended": 1} and client.spills_by_account == {"second": {"session_ended": 1}}


def test_t3391_account_reads_stay_on_the_books_key(keys):
    held, _, tmp = keys
    kite = Kite({"tokM": RATE})
    client = KiteClient(tmp, client=kite)
    with pytest.raises(KiteError):
        read(client, "/user/margins")                                       # never another person's margins
    assert kite.seen == ["tokM"]
    held["second"] = (None, None)                                           # the book logged out: as before T-3391,
    assert read(client, "/user/profile") == {"ok": True}                    # the one logged-in key answers
    assert kite.seen == ["tokM", "tokO"]


def test_t3391_health_names_the_key_market_data_runs_on(keys):
    from market_data.api import kite_keys_status
    held, _, tmp = keys
    held["second"] = (None, None)
    status = kite_keys_status(KiteClient(tmp, client=Kite()))
    assert status["running_on"] == "Owner"
    mother = next(r for r in status["accounts"] if r["account"] == "second")
    assert mother["logged_in"] is False and "share of the Kite request budget is missing" in mother["note"]
    assert "tokO" not in str(status) and "keyO" not in str(status)


def test_t3391_shipped_registry_with_b_not_logged_in_runs_on_a_exactly_as_today(monkeypatch, tmp_path):
    """Owner 12 Nov 2026: B (the book) registered but not logged in. Every read, account reads included, goes on A's
    key through A's own budget (acquire with no account: the primary file names) and A's queues, as before T-3391."""
    monkeypatch.setattr(kite_session, "ACCOUNTS", kite_session.load_accounts())   # the registry as shipped
    asked = []

    def creds(*args, **kwargs):
        asked.append(kwargs.get("account"))
        return ("keyA", "tokA") if not kwargs else (None, None)               # B has no session file yet
    monkeypatch.setattr(kite_mod, "read_session_credentials", creds)
    granted = []

    async def acquire(*args, **kwargs):
        granted.append((args, kwargs))
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    kite = Kite()
    client = KiteClient(tmp_path, client=kite)
    for path, caller in (("/quote", "ideas"), ("/instruments/historical/1/minute", "backtest"),
                         ("/user/margins", "ideas")):
        assert read(client, path, caller) == {"ok": True}
    assert set(kite.seen) == {"tokA"} and client.spills == {"session_ended": 0}
    assert granted == [(("quote",), {}), (("historical",), {}), (("other",), {})]   # A's budget, the old call shape
    assert set(client._gates) == {"quote", "historical", "other"}               # A's queues keep their old names
