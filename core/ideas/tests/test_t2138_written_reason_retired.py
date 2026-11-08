"""T-2138 (after T-2127: the approve route is TAKE-only): the written-reason approval leftovers are deleted, not kept.

Retired: Inbox.decide ``also_from`` (the HELD_BACKTEST release), the approval snapshot's ``released_from``, the approve
body's ``override_reason``, liquidity.thin_only reading the approval OVERRIDE state (it reads desk_action), and the
Desk's "Monitor anyway (write a reason)" action and reason box. (Owner 9 Nov 2026: the adopt-after-entry
route and its ``override_reason`` are deleted too: nothing called "Track with this plan" any more.) Old rows that stored ``released_from`` keep it
unread; nothing new writes it. Every check fails on the code before T-2138.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from ideas.ideas import liquidity
from ideas.ideas.router import inbox_decisions, links
from ideas.inbox import Inbox

MIA = Path(__file__).resolve().parents[2]


def test_inbox_decide_admits_no_second_source_status():
    assert "also_from" not in inspect.signature(Inbox.decide).parameters


def test_approve_body_has_no_written_reason_and_the_snapshot_no_release():
    # owner 5 Nov 2026 (Desk simplified): the approve route and its Decision body are retired altogether
    assert not hasattr(inbox_decisions, "Decision")
    assert "override_reason" not in Path(inbox_decisions.__file__).read_text(encoding="utf-8")
    assert not hasattr(links, "LinkAdopt")   # owner 9 Nov 2026: "Track with this plan" is deleted with its route
    source = "".join(p.read_text(encoding="utf-8") for p in Path(inbox_decisions.__file__).parent.glob("*.py"))
    assert "also_from" not in source and "released_from" not in source


def test_thin_only_never_reads_the_approval_state():
    source = inspect.getsource(liquidity.thin_only)
    assert 'item.get("approval")' not in source and '"OVERRIDE"' not in source
    assert "desk_action.verdict" in source


def test_desk_has_no_written_reason_approve_action():
    web = MIA / "web"
    model = (web / "lib/desk-logic/desk-model.js").read_text(encoding="utf-8")
    steps = (web / "components/desk/StepActions.jsx").read_text(encoding="utf-8")
    hooks = (web / "components/desk/useDeskActions.js").read_text(encoding="utf-8")
    assert "approval.mode === 'override'" not in model and "Monitor anyway" not in model
    assert "case 'override'" not in steps and "Override reason" not in steps
    assert "{note: '', override_reason" not in hooks and "act.id === 'override'" not in hooks
