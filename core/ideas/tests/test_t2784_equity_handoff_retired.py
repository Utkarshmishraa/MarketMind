"""T-2784 (owner 5 Nov Desk simplification: approve is gone): the equity hand-off loop (approved stock ideas posted to
the Tracker's /api/trades/equity-ideas) had nothing left to deliver, since only the deleted approve route wrote
equity_handoffs. Retired: the supervised loop, the store reads and the table definition are deleted. Fails on the old
code: the loop ran every 5 s and the store still had both methods."""
from __future__ import annotations

from ideas.ideas import monitor
from ideas.ideas.store import IdeaStore


def test_the_equity_hand_off_is_gone(tmp_path):
    assert not hasattr(IdeaStore, "pending_equity_handoffs") and not hasattr(IdeaStore, "accept_equity_handoff")
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='equity_handoffs'").fetchone() is None


def test_the_approval_link_writer_is_gone():
    """T-2784 (12 Nov): monitor.create_link_on_approval had no caller once the approve route was deleted (5 Nov), so it
    is deleted. Kept on purpose: the Desk's "I took this" / Skip (owner 11 Nov) and "Track with this plan" (owner
    9 Nov) with their routes, since an unlinked manual link still waits for entry. Fails on the old code."""
    assert not hasattr(monitor, "create_link_on_approval")
