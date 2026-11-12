"""T-3391 (live 12 Nov 2026 evening): a further Kite account that logs in after the quiet spell's final fill capture
(or is present when the broker restarts off-market) must have its fills captured on the next loop step, not at the next
session open. Before the fix its stored journal answered NOT_CAPTURED_YET all evening, the Tracker treated the account
as not read and dropped it (Account B's 2 open positions never showed). Fixed clock, stubbed capture; no network."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.services import kite_auth_service as kas  # noqa: E402
from src.services import market_state_service as ms  # noqa: E402
from src.services import trade_journal as journal  # noqa: E402

IST = ms._schedule_module().IST


def _loop(monkeypatch, logged_in: dict):
    """run_once on a fixed clock (Fri 23 Oct 2026 19:05 IST, after the bars are final) with two accounts; capture is
    a stub that records which account it read and, like the real one, remembers that account's last status."""
    clock = {"now": datetime(2026, 10, 23, 19, 5, tzinfo=IST)}
    calls: list[str] = []
    monkeypatch.setattr(journal, "_now", lambda: clock["now"])
    monkeypatch.setattr(journal, "_changed_until", 0.0)
    monkeypatch.setattr(journal, "_last_by_account", {})
    monkeypatch.setattr(kas, "other_accounts", lambda: ("second",))
    monkeypatch.setattr(kas, "credentials", lambda account=None: ("k", "t") if logged_in.get(account) else ("", ""))

    def capture(account=None):
        calls.append(account or "primary")
        if account:
            journal._last_of(account).update(account="hashB", status="AVAILABLE")
        return {"status": "AVAILABLE"}
    monkeypatch.setattr(journal, "capture", capture)
    return clock, calls


def test_t3391_second_account_logged_in_after_the_final_run_is_captured_on_the_next_step(monkeypatch):
    logged_in = {"second": False}
    clock, calls = _loop(monkeypatch, logged_in)
    wait, final_done = journal.run_once(None)          # the quiet spell's one final run: B not logged in yet
    assert calls == ["primary"] and final_done is not None
    logged_in["second"] = True                         # the owner logs in Account B at 19:20
    clock["now"] += timedelta(minutes=15)
    journal.run_once(final_done)
    assert calls == ["primary", "second"]              # old code: nothing until the next session open
    clock["now"] += timedelta(minutes=30)
    journal.run_once(final_done)
    assert calls == ["primary", "second"]              # captured once: no Kite read on every step off-market


def test_t3391_not_captured_further_account_wakes_the_capture_loop(monkeypatch):
    monkeypatch.setattr(journal, "_last_by_account", {})
    monkeypatch.setattr(kas, "known_account", lambda account: account)
    journal._wake.clear()
    answer = journal.stored("2026-10-23", account="second")
    assert answer["status"] == "NOT_CAPTURED_YET"
    assert journal._wake.is_set()                      # the loop reads it now instead of sleeping up to 30 minutes
    journal._wake.clear()
