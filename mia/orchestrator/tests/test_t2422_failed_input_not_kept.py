"""T-2422: an answer built from a failed input is that read's answer only - the kept-answers helper never keeps it, and
card_facts names the underlyings whose indicator read failed in the list build's context (T-1964's rule under the
kept inbox list of the 30 Oct read sweep)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from orchestrator.ideas import card_risk
from orchestrator.read_flights import KeptAnswers


def test_an_answer_built_on_a_failed_input_is_not_kept():
    clock = {"t": 0.0}
    kept = KeptAnswers(lambda: clock["t"], 30.0, 30.0, keepable=lambda a: not a["failed"])
    builds = []

    async def build_failed():
        builds.append("x")
        return {"failed": True}

    async def run():
        await kept.read("q", "h", "s", build_failed)
        how, _ = await kept.read("q", "h", "s", build_failed)
        return how
    assert asyncio.run(run()) == "built" and len(builds) == 2          # asked again, never served kept

    async def build_ok():
        builds.append("ok")
        return {"failed": False}

    async def run_ok():
        await kept.read("k", "h", "s", build_ok)
        how, _ = await kept.read("k", "h", "s", build_ok)
        return how
    assert asyncio.run(run_ok()) == "kept"


def test_card_facts_names_a_failed_indicator_read(monkeypatch):
    async def down(symbol, timeout=3.0):
        return None
    monkeypatch.setattr(card_risk, "indicators", down)
    monkeypatch.setattr(card_risk, "_REUSED", {}, raising=False)
    monkeypatch.setattr(card_risk, "_REFRESHING", {}, raising=False)

    async def run():
        token = card_risk.FAILED_INPUTS.set([])
        try:
            await card_risk.card_facts(None, subject={"contract": {"underlying": "NIFTY"}}, idea={"symbol": "NIFTY"},
                                       budget={}, cfg={}, og_cfg=None, day=None, positions=None, positions_reason=None,
                                       sizing=None, now=datetime(2026, 10, 30, 5, 0, tzinfo=timezone.utc))
            return list(card_risk.FAILED_INPUTS.get())
        finally:
            card_risk.FAILED_INPUTS.reset(token)
    assert asyncio.run(run()) == ["NIFTY"]
    assert card_risk.FAILED_INPUTS.get() is None   # outside a list build nothing is collected
