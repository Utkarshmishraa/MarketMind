"""T-3658 (live 16 Nov 2026): the worker pass, the only build that drives the alert lifecycle, annotated no row, so
every options lane row read "no live quote" (desk_action._lane_live needs this pass's item["liquidity"]), its held
alert never confirmed and lapsed 30 min later as "Ended". The pending lane rows now get the Desk's card annotation."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

from ideas.clock import IST
from ideas.ideas import early_exit as ee
from ideas.ideas import journal

NOW = datetime(2026, 11, 16, 10, 47, 13, tzinfo=IST)


def _rows():
    lane = {"event_id": "e-lane", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA",
            "payload": {"idea_id": "d136d2c503152a53", "event_type": "NEW_IDEA", "option_lane": {"check": "passed"}}}
    other = {"event_id": "e-other", "status": "PENDING_APPROVAL", "category": "STOCK_IDEA",
             "payload": {"idea_id": "x1", "event_type": "NEW_IDEA"}}
    lapsed = {"event_id": "e-old", "status": "LAPSED", "category": "OPTION_IDEA",
              "payload": {"idea_id": "x2", "option_lane": {"check": "passed"}}}
    return lane, other, lapsed


def _run(monkeypatch, annotator):
    monkeypatch.setattr(journal, "_annotator", {"fn": annotator})
    lane, other, lapsed = _rows()

    async def build(store, tracker_url, catalogue, annotate, segment, now, **kwargs):
        assert now == NOW
        await annotate([lane, other, lapsed])   # build_monitor's worker pass: annotate(state["pending"])
        return {"active": []}
    asyncio.run(ee.run_once(SimpleNamespace(mode="LIVE"), None, now=NOW, build=build))
    return lane, other, lapsed


def test_worker_pass_quotes_pending_lane_rows(monkeypatch):
    """Old code: no_annotation, so the lane row had no liquidity and stayed WATCH no_price all session."""
    seen = []

    async def annotator(items):
        seen.append([i["event_id"] for i in items])
        for i in items:
            i["liquidity"] = {"verdict": "OK"}
    lane, other, lapsed = _run(monkeypatch, annotator)
    assert seen == [["e-lane"]]
    assert lane["liquidity"] == {"verdict": "OK"}
    assert "liquidity" not in other and "liquidity" not in lapsed


def test_annotation_failure_fails_closed(monkeypatch):
    async def annotator(items):
        raise RuntimeError("quote service down")
    lane, _other, _lapsed = _run(monkeypatch, annotator)
    assert "liquidity" not in lane   # no quote: the Desk keeps it WATCH, never TAKE
