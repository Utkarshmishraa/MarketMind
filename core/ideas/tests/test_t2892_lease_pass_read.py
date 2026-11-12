"""T-2892: LeasePass._lease_read leases an option read's contract only under the pick-lease conditions; never raises."""
import asyncio
from types import SimpleNamespace

from ideas.ideas import lease_pass as lp


class Leases:
    def __init__(self):
        self.calls = []

    async def lease_read(self, client, token, symbol, limit):
        self.calls.append((token, symbol, limit))
        return True


def _pass(limit=120, engine=True, client=True, names=None):
    p = SimpleNamespace(_read_lease_max=limit, engine_bars=object() if engine else None,
                        manager=SimpleNamespace(client=object() if client else None),
                        token_names=names if names is not None else {7: "NIFTY26NOV25500CE"}, stream_leases=Leases())
    return p


def run(p, token=7):
    return asyncio.run(lp.LeasePass._lease_read(p, token))


def test_reads_lease_their_contract(monkeypatch):
    monkeypatch.setattr(lp.ports, "bars", lambda: None)
    p = _pass()
    assert run(p) is True and p.stream_leases.calls == [(7, "NIFTY26NOV25500CE", 120)]


def test_switch_off_engine_down_or_unknown_token_takes_no_lease(monkeypatch):
    monkeypatch.setattr(lp.ports, "bars", lambda: None)
    for p in (_pass(limit=0), _pass(engine=False), _pass(client=False), _pass(names={})):
        assert run(p) is False and p.stream_leases.calls == []


def test_sandbox_run_takes_no_lease(monkeypatch):
    monkeypatch.setattr(lp.ports, "bars", lambda: object())
    p = _pass()
    assert run(p) is False and p.stream_leases.calls == []
