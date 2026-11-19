"""T-3857 (owner decision 19 Nov 2026: "spread quotes across both Kite keys"): with two keys logged in, every quote read and
every urgent / normal history read goes on the key with the most free budget in its family, each key through its OWN
limiter budget (https://kite.trade/docs/connect/v3/exceptions/: quote 1 req/s, historical 3 req/s per key, retrieved
2026-10-23); a read answered 429 is sent once more on the other key, never more; one key logged in = the fixed routing of
before. Fails on the old code: every quote read went on the book's key (Account B) while A's quote budget sat idle.
Mocked transport, fake limiter budgets, fake keys; no Kite, no real credentials."""
from __future__ import annotations

import asyncio

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import CALLER, KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

try:
    from .test_t3391_two_keys import OK, RATE, REJECTED, Kite, Reply
except ImportError:                                                     # pragma: no cover
    from test_t3391_two_keys import OK, RATE, REJECTED, Kite, Reply

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
HISTORY = "/instruments/historical/{}/minute"


@pytest.fixture
def two(monkeypatch, tmp_path):
    """Two logged-in fake keys. ``queue`` = each key's queued seconds per family in a fake limiter: a grant adds one
    slot's spacing to the key it was granted on (the limiter's slot file), ``rest_left`` reads it."""
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))
    held = {"primary": ("keyA", "tokA"), "second": ("keyB", "tokB")}

    def creds(account=None):
        return held.get(account or "primary", (None, None))
    monkeypatch.setattr(kite_mod, "read_session_credentials", creds)
    queue: dict[tuple[str, str], float] = {}
    granted: list[tuple[str, str]] = []

    async def acquire(family, account=None):
        key = (account or "primary", family)
        granted.append(key)
        queue[key] = queue.get(key, 0.0) + kite_limiter.interval(family)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    real_rest_left = kite_limiter.rest_left       # a 429 rest still lives in the key's slot file (T-3441)

    choosing = {"now": False}
    real_choice = KiteClient._by_free_budget

    def choice(self, *args):                      # the fake queue is what the CHOICE sees; the wait for a rest sees only
        choosing["now"] = True                    # the real 429 rest in the slot file (the fake never sleeps)
        try:
            return real_choice(self, *args)
        finally:
            choosing["now"] = False

    def rest_left(family, account=None, now=None):
        return (queue.get((account or "primary", family), 0.0) if choosing["now"] else 0.0) + real_rest_left(family, account, now)
    monkeypatch.setattr(KiteClient, "_by_free_budget", choice)
    monkeypatch.setattr(kite_limiter, "rest_left", rest_left)
    return held, queue, granted, tmp_path


def read(client, path="/quote", caller="ideas", n=1):
    async def go():
        CALLER.set(caller)
        return [await client._get(path) for _ in range(n)]
    return asyncio.run(go())


def test_quotes_split_across_both_keys_each_within_its_own_budget(two):
    _, queue, granted, tmp = two
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    read(client, n=10)
    assert kite.seen.count("tokA") == kite.seen.count("tokB") == 5          # old code: all 10 on B's key
    assert granted.count(("primary", "quote")) == granted.count(("second", "quote")) == 5   # each key its OWN budget
    assert kite.seen[0] == "tokB"                                           # level keys: the lane's own order first
    assert client.read_spread_by_account == {"second": 5, "primary": 5}
    from market_data.api import kite_keys_status
    status = kite_keys_status(client)
    assert status["read_spread"]["reads_by_account"] == {"second": 5, "primary": 5}
    rows = {r["account"]: r for r in status["accounts"]}
    assert rows["primary"]["spread_reads"] == rows["second"]["spread_reads"] == 5


def test_the_key_with_more_free_budget_takes_the_read_and_load_levels_out(two):
    _, queue, _, tmp = two
    queue[("second", "quote")] = 4.0                                        # B's quote budget already queued 4 s
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    read(client, n=6)
    step = kite_limiter.interval("quote")
    assert kite.seen[:2] == ["tokA", "tokA"]                                # A is free: it takes the reads first
    assert abs(queue[("primary", "quote")] - queue[("second", "quote")]) <= step + 1e-9   # until the two queues are level
    assert "tokB" in kite.seen                                              # and then B takes its share


def test_one_urgent_read_picks_by_the_quote_budget_not_the_history_budget(two):
    _, queue, _, tmp = two
    queue[("second", "historical")] = 9.0                                   # B's HISTORY is busy: no bearing on a quote
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    read(client, "/quote/ltp", "signal-engine")
    assert kite.seen == ["tokB"]
    read(client, HISTORY.format(1), "signal-engine")                        # but a history read goes to A's free budget
    assert kite.seen == ["tokB", "tokA"]


def test_a_candle_read_keeps_its_instrument_on_one_key_while_another_instrument_takes_the_other(two):
    _, _, _, tmp = two
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    read(client, HISTORY.format(11), "orchestrator", n=3)                    # one instrument: same key every time
    assert len(set(kite.seen)) == 1
    first = kite.seen[0]
    read(client, HISTORY.format(22), "orchestrator")                         # the next instrument: the freer key
    assert kite.seen[-1] != first


def test_a_failing_key_is_skipped_and_never_asked_again(two):
    _, _, _, tmp = two
    kite = Kite({"tokB": REJECTED})
    client = KiteClient(tmp, client=kite)
    assert read(client, n=6) == [{"ok": True}] * 6
    assert kite.seen.count("tokB") == 1                                      # the rejected token is sent once, not again
    assert kite.seen.count("tokA") == 6
    assert client.spills == {"session_ended": 1}


def test_a_429_is_retried_once_on_the_other_key_and_the_first_key_rests(two):
    _, _, _, tmp = two
    kite = Kite({"tokB": [Reply(429, RATE._body, {"Retry-After": "30"})]})
    client = KiteClient(tmp, client=kite)
    assert read(client) == [{"ok": True}]                                   # old code: RATE_LIMITED on B's key
    assert kite.seen == ["tokB", "tokA"]
    assert client.rate_limited_by_account == {"second": 1} and client.took_over_by_account == {"primary": 1}
    read(client, n=3)                                                       # B rests 30 s: its reads go on A, no storm
    assert kite.seen == ["tokB", "tokA", "tokA", "tokA", "tokA"]
    assert kite_limiter.events_last_hour("second")["http_429"] == 1


def test_two_429s_never_become_a_storm(two):
    _, _, _, tmp = two
    kite = Kite({"tokB": [Reply(429, RATE._body, {"Retry-After": "30"})], "tokA": [RATE, RATE, RATE]})
    client = KiteClient(tmp, client=kite)
    with pytest.raises(KiteError) as refused:
        read(client)
    assert refused.value.status == "RATE_LIMITED"
    assert kite.seen == ["tokB", "tokA"]                                    # exactly one retry


def test_a_resting_other_key_leaves_the_labelled_429_answer_with_no_second_call(two):
    _, _, _, tmp = two
    kite_limiter.rest_after_429("quote", Reply(429, RATE._body, {"Retry-After": "30"}), "primary")
    kite = Kite({"tokB": [RATE]})
    # A rests 30 s so the read is placed on B first; the free-budget order is B (no rest), A (resting)
    client = KiteClient(tmp, client=kite)
    with pytest.raises(KiteError) as refused:
        read(client)
    assert refused.value.status == "RATE_LIMITED" and kite.seen == ["tokB"]  # A's rest is past the wait limit: no call


def test_one_key_logged_in_is_exactly_the_old_routing_and_a_429_is_not_retried(two):
    held, _, granted, tmp = two
    held["second"] = (None, None)
    kite = Kite({"tokA": [OK, OK, OK, OK, RATE]})
    client = KiteClient(tmp, client=kite)
    assert read(client, "/quote", n=4) == [{"ok": True}] * 4
    with pytest.raises(KiteError) as refused:
        read(client)
    assert refused.value.status == "RATE_LIMITED" and kite.seen == ["tokA"] * 5      # one call, no retry elsewhere
    assert set(granted) == {("primary", "quote")} and client.read_spread_by_account == {}
    assert client.took_over_by_account == {}


def test_the_switch_off_is_the_fixed_routing_book_first_and_a_429_never_moves(two):
    _, _, _, tmp = two
    kite = Kite({"tokB": [OK, OK, OK, OK, RATE]})
    client = KiteClient(tmp, client=kite)
    client.read_spread = {**client.read_spread, "enabled": False}
    read(client, n=4)
    with pytest.raises(KiteError):
        read(client)
    assert kite.seen == ["tokB"] * 5 and client.read_spread_by_account == {}


def test_account_reads_and_bulk_history_keep_their_own_rules(two):
    _, _, _, tmp = two
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    read(client, "/user/margins", n=4)                                      # account reads: the book's key alone
    assert kite.seen == ["tokB"] * 4 and client.read_spread_by_account == {}
    read(client, HISTORY.format(5), "backtest", n=2)                        # bulk history: the D2 rotation, not this
    assert client.read_spread_by_account == {} and client.bulk_spread_by_account


def test_the_shipped_setting_is_valid_and_a_bad_block_is_refused(tmp_path):
    shipped = kite_mod.load_read_spread()
    assert shipped["enabled"] is True and set(shipped["families"]) == {"quote", "historical"}
    assert 0 <= shipped["sticky_slack_seconds"] <= 60
    path = tmp_path / "k.yaml"
    for bad in ("{}", "read_spread: {enabled: yes-please, families: [quote], sticky_slack_seconds: 2}",
                "read_spread: {enabled: true, families: [], sticky_slack_seconds: 2}",
                "read_spread: {enabled: true, families: [other], sticky_slack_seconds: 2}",
                "read_spread: {enabled: true, families: [quote], sticky_slack_seconds: -1}"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            kite_mod.load_read_spread(path)
