"""T-3408 (owner 12 Nov 2026 21:00, two Kite keys): the live view of each key's own budget.

* the shared limiter counts each key's use apart (the primary account keeps its old files) and gives every key's row:
  requests in the last minute per class against Kite's limit per minute (quote 60, history 180, other 600), the reads
  moved away from it and the HTTP 429 answers, counted across processes in the shared folder;
* market-data notes a spill and a 429 on the key they happened to, and /health ``kite_keys`` carries each key's use;
* the top-level status is the worst key's (old code: the primary key's alone, so a busy book key read "OK").
Mocked transport, temp limiter folder; no Kite, no real credentials."""
from __future__ import annotations

import asyncio
import time

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import CALLER, KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

try:
    from .test_t3391_two_keys import OK, RATE, Kite
except ImportError:                                                     # pragma: no cover
    from test_t3391_two_keys import OK, RATE, Kite

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))


@pytest.fixture
def shared_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "limiter"))
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    return tmp_path


def test_t3408_each_key_has_its_own_row_against_kites_limit_per_minute(shared_dir):
    now = time.time()
    minute = int(now // 60) * 60
    kite_limiter.state_dir().mkdir(parents=True)
    for _ in range(58):                                                     # B's quotes: 58 in the last minute
        kite_limiter._record(kite_limiter._usage_file("quote", account="second"), minute - 30, 0.0)
    for _ in range(6):
        kite_limiter._record(kite_limiter._usage_file("historical"), minute - 30, 0.0)   # A's history
    kite_limiter.note_event("moved_away", "second", now)
    kite_limiter.note_event("http_429", "second", now)
    kite_limiter.note_event("http_429", "second", now - 2 * 3600)            # older than an hour: not counted
    usage = kite_limiter.usage_by_key(now)
    rows = {r["account"]: r for r in usage["keys"]}
    b, a = rows["second"], rows["primary"]
    assert b["families"]["quote"]["requests_last_minute"] == 58 and b["families"]["quote"]["limit_per_minute"] == 60
    assert b["status"] == "AT_LIMIT" and (b["moved_away_last_hour"], b["http_429_last_hour"]) == (1, 1)
    assert a["families"]["historical"]["requests_last_minute"] == 6 and a["families"]["historical"]["limit_per_minute"] == 180
    assert a["status"] == "OK" and (a["moved_away_last_hour"], a["http_429_last_hour"]) == (0, 0)
    assert usage["families"]["quote"]["last_minute"]["requests"] == 0       # the top level stays the primary key's
    assert usage["status"] == "AT_LIMIT"                                    # old code: A's "OK" while B was at its limit
    with pytest.raises(ValueError):
        kite_limiter.note_event("something", "second", now)


def test_t3408_market_data_notes_spills_and_429s_on_the_key_and_health_shows_each_keys_use(shared_dir, monkeypatch):
    held = {"primary": ("keyA", "tokA"), "second": ("keyB", "tokB")}

    def creds(account=None):
        return held.get(account or "primary", (None, None))
    monkeypatch.setattr(kite_mod, "read_session_credentials", creds)
    from market_data import api as api_mod
    monkeypatch.setattr(api_mod, "read_session_credentials", creds)

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    kite = Kite({"tokB": [RATE, OK]})
    client = KiteClient(shared_dir, client=kite)
    client.read_spread = {**client.read_spread, "enabled": False}          # T-3857 (19 Nov 2026) moves a quote 429 to the
                                                                            # other key; with the switch off it never does

    async def go():
        CALLER.set("ideas")
        return await client._get("/quote")
    with pytest.raises(KiteError) as refused:                              # committee review 13 Nov 2026: B answered
        asyncio.run(go())                                                   # 429, the read is NOT moved to A
    assert refused.value.status == "RATE_LIMITED" and kite.seen == ["tokB"]
    assert client.rate_limited_by_account == {"second": 1}
    assert client.spills_by_account == {}
    events = kite_limiter.events_last_hour("second")
    assert events == {"moved_away": 0, "http_429": 1}
    usage = api_mod._limiter_usage(client)
    status = api_mod.kite_keys_status(client, usage)
    b = next(r for r in status["accounts"] if r["account"] == "second")
    assert b["http_429"] == 1 and b["moved_away"] == {"session_ended": 0} and set(b["use"]) == {"quote", "historical", "other"}
    row = next(r for r in usage["keys"] if r["account"] == "second")
    assert row["logged_in"] is True and row["http_429"] == 1 and row["http_429_last_hour"] == 1
    assert "tokA" not in str(usage) + str(status) and "keyB" not in str(usage) + str(status)
