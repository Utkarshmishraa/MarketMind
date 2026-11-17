"""T-3844 (17 Nov 2026, P0): Trades reads every registered Kite account on its own read, the main book's first. With
Account A's read failing the main account B is still read and applied (it was never read before: the pass gave up on
A's failure), and the reverse; the account not read keeps its stored legs and the Trades sync line names it in plain
words. Mocked server, fixed clock; no Kite."""
from __future__ import annotations

import httpx
import pytest

from shared.contracts import kite_session
from trades import view_parts
from trades.tests.test_t3313_kite_accounts import Accounts, at, poll, row, tracker  # noqa: F401 - fixture

ROLES = (kite_session.KiteAccount("primary", "Account A", "tracked"),
         kite_session.KiteAccount("second", "Account B (main)", "book"))


class LoginAccounts(Accounts):
    """An account in ``down`` answers the broker's Kite-login 503 (X-MarketMind-Unavailable: kite-login); every
    trade-journal read is recorded with its account."""

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/kite/positions":
            account = request.url.params.get("account") or "primary"
            if account in self.down:
                self.calls.append((request.method, request.url.path, account))
                return httpx.Response(503, json={"detail": "Kite login needed"},
                                      headers={kite_session.UNAVAILABLE_HEADER: kite_session.KITE_LOGIN_TAG})
        if request.url.path == "/kite/trade-journal":
            self.calls.append((request.method, request.url.path, request.url.params.get("account") or "primary"))
        return super().handler(request)


@pytest.fixture
def two(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    from trades.personal_trades import PersonalConfig, PersonalTracker
    from trades.storage import TradeRepository
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = LoginAccounts()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def symbols(tracker, when):
    return {i["tradingsymbol"] for i in tracker.positions(when, "open")["items"]}


def test_t3844_account_a_down_still_reads_and_applies_the_main_account_b(two):
    tracker, upstream = two
    upstream.books = {"primary": [row(symbol="INFY26NOVFUT")], "second": [row(symbol="TCS26NOVFUT")]}
    poll(tracker, upstream, at(10, 0))
    assert symbols(tracker, at(10, 0, 5)) == {"INFY26NOVFUT", "TCS26NOVFUT"}
    upstream.down = {"primary"}
    upstream.books["second"] = [row(symbol="TCS26NOVFUT"), row(symbol="SBIN26NOVFUT")]   # B opens a new leg
    state = poll(tracker, upstream, at(10, 1))
    assert state["last_sync_status"] == "OK"
    assert tracker.kite_read["body"]["accounts_read"] == ["second"]
    assert tracker.state["kite_accounts"]["failed"] == {"primary": "not logged in to Kite"}
    assert "SBIN26NOVFUT" in symbols(tracker, at(10, 1, 5))                     # B's new leg is applied
    for n in range(2, 9):                                                    # A's legs wait for A's own read
        poll(tracker, upstream, at(10, n))
    assert "INFY26NOVFUT" in symbols(tracker, at(10, 9))
    # the journal of the read account is read on its own (B leads the fills now); A's is not asked
    journal = [a for _, p, a in upstream.calls if p == "/kite/trade-journal"]
    assert "second" in journal
    line = view_parts.sync_line(tracker.positions(at(10, 9), "open"))
    assert line["word"] == "partly read" and line["help"] == "Account A not read: not logged in to Kite."
    assert line["accounts_not_read"] == ["primary"]


def test_t3844_account_b_down_still_reads_account_a_and_keeps_b_legs(two):
    tracker, upstream = two
    upstream.books = {"primary": [row(symbol="INFY26NOVFUT")], "second": [row(symbol="TCS26NOVFUT")]}
    poll(tracker, upstream, at(10, 0))
    upstream.down = {"second"}
    upstream.books["primary"] = [row(symbol="INFY26NOVFUT"), row(symbol="HDFC26NOVFUT")]
    for n in range(1, 9):
        poll(tracker, upstream, at(10, n))
    assert symbols(tracker, at(10, 9)) == {"INFY26NOVFUT", "HDFC26NOVFUT", "TCS26NOVFUT"}   # B's leg never closed
    assert tracker.kite_read["body"]["accounts_read"] == ["primary"]
    line = view_parts.sync_line(tracker.positions(at(10, 9), "open"))
    assert line["help"] == "Account B (main) not read: not logged in to Kite."
    upstream.down = set()                                                    # B back: read and listed again
    poll(tracker, upstream, at(10, 10))
    assert tracker.kite_read["body"]["accounts_read"] == ["second", "primary"]   # the book's first
    assert view_parts.sync_line(tracker.positions(at(10, 10, 5), "open"))["word"] == "ok"


def test_t3844_both_accounts_down_is_a_failed_read_that_closes_nothing(two):
    tracker, upstream = two
    upstream.books = {"primary": [row(symbol="INFY26NOVFUT")], "second": [row(symbol="TCS26NOVFUT")]}
    poll(tracker, upstream, at(10, 0))
    upstream.down = {"primary", "second"}
    for n in range(1, 9):
        state = poll(tracker, upstream, at(10, n))
    assert state["last_sync_status"] == "DEGRADED"
    assert symbols(tracker, at(10, 9)) == {"INFY26NOVFUT", "TCS26NOVFUT"}
    assert tracker.state["kite_accounts"]["failed"] == {"primary": "not logged in to Kite",
                                                         "second": "not logged in to Kite"}
