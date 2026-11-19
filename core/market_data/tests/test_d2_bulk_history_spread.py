"""Owner decision D2 (14 Nov 2026, "use both keys and make it 2x faster"): bulk-lane history reads go round-robin across
every logged-in Kite key, each key through its OWN limiter budget (the two keys are two separate Zerodha accounts, each
with its own documented 3 req/s, https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-11-14).

* two keys: bulk history reads alternate, and each key's rate stays within its own target (the real kite_limiter,
  per-key slot files, a fake clock);
* a 429 benches that key out of the bulk rotation for the configured cool-down, logged once; the read itself still
  fails RATE_LIMITED and is never re-sent on the other key;
* one key logged in, the switch off, or the urgent / normal lanes: the fixed routing of before;
* the job (near_atm_band) asks several contracts at once and its last line says how many keys served it.
Fails on the code before D2: every bulk read went on the tracked key alone.
Mocked transport and sessions; no Kite, no real credentials."""
from __future__ import annotations

import asyncio
import json
import logging
import time

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import CALLER, SERVED, KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B", "book"))
HISTORY = "/instruments/historical/1/minute"


class Reply:
    def __init__(self, status: int, body: dict, headers: dict | None = None):
        self.status_code, self._body, self.headers, self.text = status, body, headers or {}, "x"

    def json(self):
        return self._body


OK = Reply(200, {"status": "success", "data": {"candles": []}})
RATE = Reply(429, {"status": "error", "error_type": "NetworkException", "message": "Too many requests"})
REJECTED = Reply(403, {"status": "error", "error_type": "TokenException", "message": "SIMULATED: bad token"})


class Kite:
    def __init__(self, answers: dict | None = None):
        self.answers, self.seen = answers or {}, []

    async def get(self, url, params=None, headers=None):
        token = headers["Authorization"].rsplit(":", 1)[1]
        self.seen.append(token)
        await asyncio.sleep(0)
        answer = self.answers.get(token, OK)
        return answer.pop(0) if isinstance(answer, list) else answer


@pytest.fixture
def keys(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))
    held = {"primary": ("keyA", "tokA"), "second": ("keyB", "tokB")}

    def creds(account=None):
        return held.get(account or "primary", (None, None))
    monkeypatch.setattr(kite_mod, "read_session_credentials", creds)
    granted = []

    async def acquire(family, account=None):
        granted.append(account or "primary")
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    return held, granted, tmp_path


def reads(client, n, path=HISTORY, caller="replay-lab"):
    async def go():
        CALLER.set(caller)
        out = []
        for _ in range(n):
            try:
                out.append(await client._get(path))
            except KiteError as exc:
                out.append(exc)
        return out
    return asyncio.run(go())


def test_two_keys_bulk_history_reads_alternate(keys):
    _, granted, tmp = keys
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    reads(client, 6)
    assert kite.seen == ["tokA", "tokB"] * 3                       # the tracked key first, then in turn
    assert granted == ["primary", "second"] * 3                    # each read through its own key's budget
    assert client.bulk_spread_by_account == {"primary": 3, "second": 3}


def test_each_key_stays_within_its_own_historical_target(keys, monkeypatch, tmp_path):
    """The real shared limiter with a fake clock: 40 bulk reads over two keys take half the time of one key, and the
    calls granted on each key are never closer than that key's own spacing (1 / target)."""
    clock = 1_000_000.0                              # a fixed fake clock: every grant time is now + the slot's wait
    grants: dict[str, list[float]] = {}

    async def acquire(family, account=None):     # kite_limiter.reserve: the per-key slot file the real acquire spends
        wait = kite_limiter.reserve(family, now=lambda: clock, account=account)
        grants.setdefault(account or "primary", []).append(clock + wait)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    client = KiteClient(tmp_path, client=Kite())
    reads(client, 40)
    step = kite_limiter.interval("historical")
    assert set(grants) == {"primary", "second"} and len(grants["primary"]) == len(grants["second"]) == 20
    for times in grants.values():
        gaps = [b - a for a, b in zip(times, times[1:])]
        assert min(gaps) >= step - 1e-9                            # never above the key's own target
    span = max(max(t) for t in grants.values()) - min(min(t) for t in grants.values())
    assert span <= 20 * step                                        # 40 reads in the time one key needs for 20


def test_a_429_benches_the_key_out_of_the_bulk_rotation_logged_once(keys, monkeypatch, caplog):
    _, _, tmp = keys
    kite = Kite({"tokA": [RATE, RATE, OK, OK]})
    client = KiteClient(tmp, client=kite)
    monkeypatch.setattr(client, "_rest", _no_rest)                 # Kite's own short rest of the key is T-3441's test
    with caplog.at_level(logging.INFO, logger="market_data.kite"):
        first = reads(client, 1)[0]
        assert isinstance(first, KiteError) and first.status == "RATE_LIMITED"
        assert kite.seen == ["tokA"]                                # the read was NOT re-sent on the other key
        bench_until = client._bulk_benched["primary"]
        assert bench_until - time.monotonic() > client.bulk_spread["bench_seconds_after_429"] - 5
        reads(client, 4)
        assert kite.seen == ["tokA"] + ["tokB"] * 4                 # A benched: every bulk read on B
        assert client.bulk_spread_by_account == {"primary": 1, "second": 4}
        client._bulk_benched["primary"] = time.monotonic() - 1      # the cool-down is over
        kite.answers["tokA"] = OK
        reads(client, 2)
    assert "primary" not in client._bulk_benched
    assert sorted(kite.seen[-2:]) == ["tokA", "tokB"]               # A rejoined the rotation after the cool-down
    benched = [r for r in caplog.records if "out of the bulk history rotation" in r.getMessage()]
    assert len(benched) == 1 and "tokA" not in caplog.text and "keyA" not in caplog.text


async def _no_rest(family, account):
    return None


def test_a_session_end_still_hands_the_read_on(keys):
    _, _, tmp = keys
    kite = Kite({"tokA": REJECTED})
    client = KiteClient(tmp, client=kite)
    out = reads(client, 3)
    assert all(not isinstance(r, KiteError) for r in out)
    assert kite.seen == ["tokA", "tokB", "tokB", "tokB"]            # rejected once, then B serves; never sent again
    assert client.spills == {"session_ended": 1}


def test_one_key_logged_in_is_unchanged(keys):
    held, granted, tmp = keys
    held["second"] = (None, None)
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    reads(client, 4)
    assert kite.seen == ["tokA"] * 4 and granted == ["primary"] * 4 and client.bulk_spread_by_account == {}


@pytest.mark.parametrize("caller", ["signal-engine", "ideas"])     # urgent, normal
def test_urgent_and_normal_lanes_are_never_spread(keys, caller):
    _, _, tmp = keys
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    reads(client, 4, caller=caller)
    assert kite.seen == ["tokB"] * 4                                # the book's key, as before
    assert client.bulk_spread_by_account == {}


def test_bulk_quotes_are_not_in_the_bulk_history_rotation(keys):
    """Bulk QUOTES are not this rotation (T-3857, 19 Nov 2026: quotes go on the key with the most free budget, own test
    file test_t3857_read_spread.py): the bulk history counters stay empty. Account reads never move."""
    _, _, tmp = keys
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    reads(client, 3, path="/quote")
    assert kite.seen == ["tokA", "tokB", "tokA"] and client.bulk_spread_by_account == {}
    reads(client, 2, path="/user/margins")
    assert kite.seen[3:] == ["tokB", "tokB"]                        # account reads: the book's key alone


def test_the_switch_off_keeps_the_fixed_bulk_routing(keys, monkeypatch):
    _, _, tmp = keys
    kite = Kite()
    client = KiteClient(tmp, client=kite)
    client.bulk_spread = {**client.bulk_spread, "enabled": False}
    reads(client, 4)
    assert kite.seen == ["tokA"] * 4


def test_the_shipped_switch_is_on_and_a_bad_block_is_an_error(tmp_path):
    shipped = kite_mod.load_bulk_spread()
    assert shipped["enabled"] is True and 0 < shipped["bench_seconds_after_429"] <= 3600
    path = tmp_path / "k.yaml"
    for bad in ("{}", "bulk_spread: {enabled: yes-please, bench_seconds_after_429: 300}",
                "bulk_spread: {enabled: true, bench_seconds_after_429: 0}",
                "bulk_spread: {enabled: true}"):
        path.write_text(bad)
        with pytest.raises(ValueError):
            kite_mod.load_bulk_spread(path)


def test_the_served_ids_reach_the_history_answer(keys):
    _, _, tmp = keys
    client = KiteClient(tmp, client=Kite())

    async def go():
        CALLER.set("replay-lab")
        served: list[str] = []
        SERVED.set(served)
        await client._get(HISTORY)
        await client._get(HISTORY)
        return served
    assert asyncio.run(go()) == ["primary", "second"]               # account ids only, never a key or token


def test_near_atm_band_asks_at_once_and_says_how_many_keys_served(tmp_path):
    from backtest.tools import fetch_watch_band as band
    todo = {f"X{i}CE": {"contract": {"tradingsymbol": f"X{i}CE", "instrument_token": i, "expiry": "2026-11-26"},
                        "sessions": ["2026-11-13"]} for i in range(6)}
    state = {"now": 0, "most": 0}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            import httpx
            state["now"] += 1
            state["most"] = max(state["most"], state["now"])
            await asyncio.sleep(0)
            state["now"] -= 1
            token = int(url.rsplit("/", 2)[-2])
            body = {"provider": "KITE", "candles": [["2026-11-13T09:15:00+0530", 1, 1, 1, 1, 1]],
                    "kite_accounts": ["primary" if token % 2 else "second"]}
            return httpx.Response(200, request=httpx.Request("GET", url), content=json.dumps(body))
    served: list[str] = []
    tally = asyncio.run(band.fetch_all(todo, tmp_path, client_factory=Client, workers=4, served=served))
    assert tally == {"written": 6, "empty": 0, "failed": 0} and state["most"] > 1
    assert band.keys_served(served) == "served by 2 Kite keys (primary 3, second 3)"
    assert band.keys_served([]) == "served by 0 Kite keys (no Kite read)"


def test_near_atm_band_cap_doubled_with_the_two_keys():
    from pathlib import Path
    from jobs.jobs import load_settings
    jobs = {j.name: j for j in load_settings(Path(kite_limiter.__file__).parent / "config" / "batches.yaml").jobs}
    args = list(jobs["near_atm_band"].args)
    assert args[args.index("--max-requests") + 1] == "12000" and args[args.index("--workers") + 1] == "4"
    assert jobs["near_atm_band"].timeout_seconds >= 12000 / 2.0     # one key at its 2.0/s target still finishes
