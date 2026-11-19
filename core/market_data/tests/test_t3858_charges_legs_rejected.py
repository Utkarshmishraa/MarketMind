"""T-3858 (live 17 Nov 2026 04:38-06:59 IST, Kite logged out before the morning login: about 50 'kite_charges_legs
status=SESSION_INVALID' warnings in bursts of 6-7, one per strategy of each trades strategy-workbench rebuild).

Root cause: a token Kite rejected is re-tried once the recheck window (REJECTED_TOKEN_RECHECK_S) has passed, but the
"is it rejected" check and the re-try were not one step: every read that arrived while the first re-try was still on
its way to Kite also sent the dead token (one Kite call per leg set of the rebuild), and each one logged its own
warning. Now ONE read re-tries a rejected token; every other read of that key keeps the at-once "Kite login needed"
answer (the legs route: kite_state SESSION_INVALID with the MODELLED charges) until the re-try is answered, and the
state is logged once. A re-try that got no answer is not one (the next read re-tries); a rejected key never holds the
other logged-in key's reads. Fails on the old code: 7 concurrent leg sets = 7 Kite calls and 7 warnings.
SIMULATED Kite, a fixed monotonic clock; no Kite, no real credentials."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

import kite_limiter
from market_data import kite as kite_module
from market_data import kite_charges as kc
from market_data.kite import KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
DAY = date(2026, 11, 17)
REJECTED = {"status": "error", "error_type": "TokenException", "message": "SIMULATED: bad token"}


def leg_set(i: int) -> list[dict]:
    return kc.legs_of([f"NFO:NIFTY26NOV{24000 + 100 * i}CE:BUY:75:NRML:120.5"], DAY)


class Kite:
    """SIMULATED Kite: a call of a dead token is answered 403 TokenException (after ``release`` when one is set, so
    calls can overlap); any other token is answered 200. ``fail`` raises a network error instead."""

    def __init__(self, dead=("tokB",)):
        self.dead, self.sent, self.release, self.arrived, self.fail = set(dead), [], None, asyncio.Event(), False

    async def _answer(self, headers, data):
        token = headers["Authorization"].rsplit(":", 1)[1]
        self.sent.append(token)
        self.arrived.set()
        if self.fail:
            raise httpx.ConnectError("SIMULATED: no route")
        if token not in self.dead:
            return httpx.Response(200, json={"status": "success", "data": data})
        if self.release is not None:
            await self.release.wait()
        return httpx.Response(403, json=REJECTED)

    async def get(self, url, params=None, headers=None):
        return await self._answer(headers, {"NSE:INDIA VIX": {"last_price": 12.0}})

    async def post(self, url, json=None, headers=None):
        return await self._answer(headers, [])


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))
    held = {"second": ("keyB", "tokB")}                    # the main book's key only, as before the morning login
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda account=None: held.get(account or "primary",
                                                                                               (None, None)))

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    clock = [1000.0]                                       # the Kite client's monotonic clock, moved by the test
    monkeypatch.setattr(kite_module, "time", SimpleNamespace(monotonic=lambda: clock[0], time=time.time,
                                                             perf_counter=time.perf_counter))
    kc.clear_cache()
    yield held, clock, tmp_path
    kc.clear_cache()


async def settle(tasks: list, done: int) -> None:
    """Run the event loop until ``done`` of the tasks have finished (old code: they never do; fail, never hang)."""
    async def spin():
        while sum(t.done() for t in tasks) < done:
            await asyncio.sleep(0)
    await asyncio.wait_for(spin(), 5)


def warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == kc.__name__ and r.levelno >= logging.WARNING]


def test_charges_legs_rejected_token_reaches_kite_once_for_every_leg_set_of_a_rebuild(env, caplog):
    caplog.set_level(logging.DEBUG)
    _, clock, tmp_path = env

    async def run():
        kite = Kite()
        client = KiteClient(tmp_path, client=kite)
        first = await kc.legs_report(client, leg_set(0))            # Kite rejects the token
        assert first["kite_state"] == kc.SESSION_INVALID and kite.sent == ["tokB"]
        within = await kc.legs_report(client, leg_set(1))           # inside the window: no Kite call (as before)
        assert within["kite_state"] == kc.SESSION_INVALID and kite.sent == ["tokB"]
        clock[0] += kite_module.REJECTED_TOKEN_RECHECK_S + 1        # the window has passed; the workbench rebuilds:
        kite.release, kite.arrived = asyncio.Event(), asyncio.Event()
        tasks = [asyncio.create_task(kc.legs_report(client, leg_set(10 + i))) for i in range(7)]
        await asyncio.wait_for(kite.arrived.wait(), 5)              # the one re-try is on its way to Kite
        await settle(tasks, 6)                                      # the other six were answered without Kite
        assert len(kite.sent) == 2                                  # old code: 8 (every leg set sent the dead token)
        kite.release.set()
        bodies = await asyncio.gather(*tasks)
        after = await kc.legs_report(client, leg_set(30))           # the re-try's 403 started a new window: no call
        return kite, client, bodies + [after]
    kite, client, bodies = asyncio.run(run())
    assert len(kite.sent) == 2
    assert all(b["kite_state"] == kc.SESSION_INVALID and b["source"] == kc.MODEL_SOURCE for b in bodies)
    assert all(b["summary"]["model_total"] > 0 for b in bodies)     # the modelled charges, labelled: never a 0
    assert client.rejected_skips == 8                               # 1 inside the window + 6 of the rebuild + 1 after
    assert warnings(caplog) == ["kite_charges_legs status=SESSION_INVALID"]   # one state, said once (old: 10 warnings)


def test_charges_legs_rejected_retry_without_an_answer_is_not_a_retry_and_a_login_is_tried_at_once(env):
    held, clock, tmp_path = env

    async def run():
        kite = Kite()
        client = KiteClient(tmp_path, client=kite)
        await kc.legs_report(client, leg_set(0))
        clock[0] += kite_module.REJECTED_TOKEN_RECHECK_S + 1
        kite.fail = True                                            # the re-try does not reach Kite
        lost = await kc.legs_report(client, leg_set(1))
        assert lost["kite_state"] == kc.UNAVAILABLE and len(kite.sent) == 2
        kite.fail = False
        again = await kc.legs_report(client, leg_set(2))            # so the next read re-tries (never held 5 minutes)
        assert again["kite_state"] == kc.SESSION_INVALID and len(kite.sent) == 3
        held["second"] = ("keyB", "tokB2")                          # the owner logs in: a new token is tried at once
        fresh = await kc.legs_report(client, leg_set(3))
        return kite, fresh
    kite, fresh = asyncio.run(run())
    assert kite.sent[-1] == "tokB2" and fresh["kite_state"] == kc.OK


def test_charges_legs_rejected_key_never_holds_the_other_logged_in_keys_reads(env):
    """Both keys logged in, the main book's session ended: while its one re-try is on its way, every other market read
    goes to Account A's key at once (never 'Kite login needed' while a key is logged in)."""
    held, clock, tmp_path = env
    held["primary"] = ("keyA", "tokA")

    async def quote(client):
        try:
            return await client._get("/quote/ltp", {"i": "NSE:INDIA VIX"})   # one plain market read (both keys may serve it)
        except KiteError as error:
            return error.status

    async def run():
        kite = Kite()
        client = KiteClient(tmp_path, client=kite)
        assert await quote(client) not in ("TOKEN_EXPIRED",)        # B rejected, the read moved to A
        assert kite.sent == ["tokB", "tokA"]
        clock[0] += kite_module.REJECTED_TOKEN_RECHECK_S + 1
        kite.release, kite.arrived = asyncio.Event(), asyncio.Event()
        tasks = [asyncio.create_task(quote(client)) for _ in range(5)]
        await asyncio.wait_for(kite.arrived.wait(), 5)
        await settle(tasks, 4)
        sent_before = list(kite.sent)
        kite.release.set()
        return kite, sent_before, await asyncio.gather(*tasks)
    kite, sent_before, answers = asyncio.run(run())
    assert sent_before.count("tokB") == 2                           # the first rejection + ONE re-try (old: 6)
    assert "TOKEN_EXPIRED" not in answers and all(isinstance(a, dict) for a in answers)
    assert kite.sent.count("tokB") == 2 and kite.sent.count("tokA") == 6
