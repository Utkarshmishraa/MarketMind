"""T-3313 (owner 12 Nov 2026): the Tracker works with ANY one Kite key and tracks a further registered account apart.

* the primary key swapped to another Zerodha login: the old login's open legs are never closed, updated or mixed by the
  new login's reads (they wait for their own login), and the new login's legs are tracked;
* a second account: its rows and fills build its own legs (the same contract in both accounts is two legs), a failed
  read of it never closes its legs, and the day net is per account plus a clearly labelled total (never double counted).
Mocked server, fixed clock; no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from shared.contracts import kite_session
from trades import fills_basis, personal_views, view_parts
from trades.personal_config import position_key
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import Upstream, run

TWO = (kite_session.KiteAccount("primary", "Account A"), kite_session.KiteAccount("second", "Account B"))
DAY = datetime(2026, 11, 12, tzinfo=IST)


def at(h, m, s=0):
    return DAY.replace(hour=h, minute=m, second=s)


def row(symbol="SBIN26NOVFUT", qty=750, avg=800.0, ltp=810.0):
    return {"tradingsymbol": symbol, "exchange": "NFO", "instrument_token": 7, "product": "NRML", "quantity": qty,
            "overnight_quantity": 0, "average_price": avg, "last_price": ltp, "kind": "FUTURE", "underlying": "SBIN",
            "expiry": "2026-11-25", "lot_size": 750, "lots": 1, "buy_price": avg, "close_price": 805.0}


class Accounts(Upstream):
    """The server with one book per account (``?account=``) and each login's one-way mark."""

    def __init__(self):
        super().__init__()
        self.books = {"primary": [], "second": []}
        self.marks = {"primary": "aaaaaaaaaaaa", "second": "bbbbbbbbbbbb"}
        self.down: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/kite/positions":
            account = request.url.params.get("account") or "primary"
            self.calls.append((request.method, request.url.path, account))
            if account in self.down:
                return httpx.Response(503, json={"detail": "Kite session not valid on this machine today (T-207)"})
            rows = self.books[account]
            as_of = (self.clock or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": as_of, "open": [r for r in rows if r["quantity"]],
                                             "net": rows, "day": [], "user_mark": self.marks[account]})
        if request.url.path == "/kite/trade-journal":
            return httpx.Response(404)   # no fills: the legs are Kite-figure legs, enough for the account rules here
        return super().handler(request)


@pytest.fixture
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Accounts()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


@pytest.fixture
def two(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    monkeypatch.setattr(personal_views, "ACCOUNTS", TWO)


def poll(tracker, upstream, when):
    upstream.clock = when
    return run(tracker.sync_once(when, price_alerts=False))


def open_legs(tracker, when):
    return {(i.get("account") or {}).get("id", "primary") + "|" + i["tradingsymbol"]: i
            for i in tracker.positions(when, "open")["items"]}


def test_t3313_contract_keys_of_a_further_account_match_its_position_keys():
    fill = {"exchange": "NFO", "symbol": "SBIN26NOVFUT", "product": "NRML"}
    assert fills_basis.contract_key(fill) == position_key({**fill, "tradingsymbol": fill["symbol"]})   # one account
    assert fills_basis.contract_key({**fill, "account_id": "second"}) == "second|NFO|SBIN26NOVFUT|NRML"
    assert fills_basis.contract_key({**fill, "account_id": "primary"}) == "NFO|SBIN26NOVFUT|NRML"


def test_t3313_one_account_reads_only_the_primary_book(tracker):
    tracker, upstream = tracker
    upstream.books["primary"] = [row()]
    poll(tracker, upstream, at(10, 0))
    assert [a for _, p, a in upstream.calls if p == "/kite/positions"] == ["primary"]
    legs = open_legs(tracker, at(10, 0, 5))
    assert list(legs) == ["primary|SBIN26NOVFUT"] and "account" not in legs["primary|SBIN26NOVFUT"]
    assert "kite_accounts" not in tracker.state


def test_t3313_the_same_contract_in_two_accounts_is_two_legs_and_the_day_adds_up(tracker, two):
    tracker, upstream = tracker
    upstream.books = {"primary": [row(qty=750, avg=800.0, ltp=810.0)], "second": [row(qty=1500, avg=790.0, ltp=810.0)]}
    poll(tracker, upstream, at(10, 0))
    poll(tracker, upstream, at(10, 1))   # read twice: still two legs, never counted twice
    body = tracker.positions(at(10, 1, 5), "open")
    legs = {i["account"]["id"] + "|" + i["tradingsymbol"]: i for i in body["items"]}
    assert set(legs) == {"primary|SBIN26NOVFUT", "second|SBIN26NOVFUT"}
    assert legs["second|SBIN26NOVFUT"]["account"] == {"id": "second", "label": "Account B"}
    assert legs["primary|SBIN26NOVFUT"]["account"] == {"id": "primary", "label": "Account A"}
    assert abs(legs["second|SBIN26NOVFUT"]["quantity"]) == 1500     # its own quantity, never mixed
    net = body["day"]["day_net"]
    rows = {a["account"]: a for a in net["accounts"]}
    assert net["scope"] == "ALL_ACCOUNTS" and net["scope_label"] == "All accounts (Account A + Account B)"
    if net["value"] is not None:
        assert round(rows["primary"]["value"] + rows["second"]["value"], 2) == net["value"]
    totals = view_parts.totals(body, [])["today"]
    assert totals["scope"].startswith("All accounts") and [a["label"] for a in totals["accounts"]] == ["Account A",
                                                                                                        "Account B"]


def test_t3313_a_failed_read_of_the_second_account_never_closes_its_legs(tracker, two):
    tracker, upstream = tracker
    upstream.books = {"primary": [row()], "second": [row(symbol="TCS26NOVFUT")]}
    poll(tracker, upstream, at(10, 0))
    upstream.down = {"second"}
    for n in range(1, 8):
        poll(tracker, upstream, at(10, n))
    legs = open_legs(tracker, at(10, 9))
    assert "second|TCS26NOVFUT" in legs                               # waits for its own read
    assert tracker.state["kite_accounts"]["failed"] == {"second": "HTTP 503"}
    upstream.down, upstream.books["second"] = set(), []                        # read again: now really gone
    for n in range(10, 18):
        poll(tracker, upstream, at(10, n))
    assert "second|TCS26NOVFUT" not in open_legs(tracker, at(10, 19))


def test_t3313_the_primary_key_swapped_to_another_login_leaves_the_old_legs_alone(tracker):
    """Account A alone, then account B alone as THE one key, then A again: each login's legs are its own."""
    tracker, upstream = tracker
    upstream.books["primary"] = [row(symbol="INFY26NOVFUT")]
    poll(tracker, upstream, at(10, 0))
    assert list(open_legs(tracker, at(10, 0, 5))) == ["primary|INFY26NOVFUT"]
    upstream.marks["primary"], upstream.books["primary"] = "cccccccccccc", [row(symbol="TCS26NOVFUT")]
    for n in range(1, 8):   # the other login's reads: never "INFY no longer in the account"
        poll(tracker, upstream, at(10, n))
    legs = open_legs(tracker, at(10, 9))
    assert set(legs) == {"primary|INFY26NOVFUT", "primary|TCS26NOVFUT"}
    assert tracker.state.get("parked_legs") == 1
    upstream.marks["primary"], upstream.books["primary"] = "aaaaaaaaaaaa", []   # back on A, INFY now really closed
    for n in range(10, 18):
        poll(tracker, upstream, at(10, n))
    assert "primary|INFY26NOVFUT" not in open_legs(tracker, at(10, 19))
    assert "primary|TCS26NOVFUT" in open_legs(tracker, at(10, 19))       # B's leg waits for B's login


def test_t3313_a_read_with_no_login_mark_is_treated_as_before(tracker):
    tracker, upstream = tracker
    upstream.books["primary"] = [row()]
    upstream.marks["primary"] = None
    poll(tracker, upstream, at(10, 0))
    upstream.books["primary"] = []
    for n in range(1, 8):
        poll(tracker, upstream, at(10, n))
    assert open_legs(tracker, at(10, 9)) == {}                               # closed after the confirming reads


def test_t3313_parked_rule_is_pure():
    from trades.personal_legs import LegsMixin
    stored = {"NFO|X|NRML": {"kite_user": "aaa"}, "second|NFO|X|NRML": {"kite_user": "bbb"}, "NFO|Y|NRML": {}}
    assert LegsMixin._parked(stored, {}) == {"second|NFO|X|NRML"}                         # its account not read
    assert LegsMixin._parked(stored, {"accounts_read": ["primary", "second"],
                                      "user_marks": {"primary": "zzz", "second": "bbb"}}) == {"NFO|X|NRML"}
    assert LegsMixin._parked(stored, {"accounts_read": ["primary", "second"], "user_marks": {}}) == set()


def test_t3313_review_a_second_account_whose_fills_fail_is_not_read_this_pass():
    """Review 12 Nov: B's positions read but its trade journal failed is unknown, never "no fills": B is left out of
    the pass (its legs wait), while the primary's fills and legs are built as usual."""
    body = {"accounts_read": ["primary", "second"],
            "net": [{"tradingsymbol": "SBIN26NOVFUT"}, {"tradingsymbol": "TCS26NOVFUT", "account_id": "second"}],
            "open": [{"tradingsymbol": "TCS26NOVFUT", "account_id": "second"}], "day": []}
    from trades.personal_sync import _drop_accounts_without_fills
    _drop_accounts_without_fills(body, {"primary"})
    assert body["accounts_read"] == ["primary"]
    assert [r["tradingsymbol"] for r in body["net"]] == ["SBIN26NOVFUT"] and body["open"] == []
    kept = {"accounts_read": ["primary", "second"], "net": [{"tradingsymbol": "X", "account_id": "second"}],
            "open": [], "day": []}
    _drop_accounts_without_fills(kept, {"primary", "second"})
    assert kept["accounts_read"] == ["primary", "second"] and len(kept["net"]) == 1
