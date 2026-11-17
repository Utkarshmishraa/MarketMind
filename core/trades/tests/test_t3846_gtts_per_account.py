"""T-3846 (17 Nov 2026): broker GTT triggers were read only from Account A and matched to BOTH accounts' legs by symbol,
so B's own triggers were never read and an A trigger on a contract B also holds showed as B's broker stop. Now each read
account's GTTs are read on its own (``?account=``) and matched to that account's legs only. Mocked server, fixed clock;
no Kite."""
from __future__ import annotations

import httpx
import pytest

from shared.contracts import kite_session
from trades.tests.test_t3313_kite_accounts import Accounts, at, poll, row

ROLES = (kite_session.KiteAccount("primary", "Account A", "tracked"),
         kite_session.KiteAccount("second", "Account B (main)", "book"))
SYMBOL = "SBIN26NOVFUT"


def gtt(trigger: float) -> dict:
    return {"id": int(trigger), "status": "active", "type": "single", "exchange": "NFO", "tradingsymbol": SYMBOL,
            "instrument_token": 7,
            "legs": [{"trigger": trigger, "price": trigger - 1, "exchange": "NFO", "tradingsymbol": SYMBOL,
                      "transaction_type": "SELL", "product": "NRML", "quantity": 750}]}


class GttAccounts(Accounts):
    def __init__(self):
        super().__init__()
        self.gtts = {"primary": [gtt(780.0)], "second": []}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/kite/gtts":
            account = request.url.params.get("account") or "primary"
            self.calls.append((request.method, request.url.path, account))
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": "2026-11-12T04:30:00+00:00",
                                             "items": self.gtts[account]})
        return super().handler(request)


@pytest.fixture
def two(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    from trades.personal_trades import PersonalConfig, PersonalTracker
    from trades.storage import TradeRepository
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = GttAccounts()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def gtt_of(tracker, account: str) -> dict:
    with tracker.repo.connect() as conn:
        rows = tracker._open_rows(conn)
    key = f"{account}|NFO|{SYMBOL}|NRML" if account != "primary" else f"NFO|{SYMBOL}|NRML"
    return rows[key]["broker_gtt"]


def test_t3846_an_account_a_trigger_is_never_shown_on_account_bs_leg(two):
    tracker, upstream = two
    upstream.books = {"primary": [row(symbol=SYMBOL)], "second": [row(symbol=SYMBOL)]}
    poll(tracker, upstream, at(10, 0))
    assert [t["trigger"] for t in gtt_of(tracker, "primary")["triggers"]] == [780.0]
    assert gtt_of(tracker, "second")["triggers"] == []                    # old code: A's 780 trigger on B's leg
    assert sorted(a for _, p, a in upstream.calls if p == "/kite/gtts") == ["primary", "second"]


def test_t3846_account_bs_own_trigger_is_read_on_its_own_and_attached_to_its_leg(two):
    tracker, upstream = two
    upstream.books = {"primary": [], "second": [row(symbol=SYMBOL)]}
    upstream.gtts = {"primary": [], "second": [gtt(775.0)]}
    poll(tracker, upstream, at(10, 0))
    assert [t["trigger"] for t in gtt_of(tracker, "second")["triggers"]] == [775.0]   # old code: never read


def test_t3846_an_account_not_read_this_pass_has_its_triggers_unread_never_anothers(two):
    tracker, upstream = two
    upstream.books = {"primary": [row(symbol=SYMBOL)], "second": [row(symbol=SYMBOL)]}
    upstream.down = {"second"}
    poll(tracker, upstream, at(10, 0))
    assert [a for _, p, a in upstream.calls if p == "/kite/gtts"] == ["primary"]
