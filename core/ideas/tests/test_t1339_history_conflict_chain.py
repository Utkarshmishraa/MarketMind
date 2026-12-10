"""T-1339: LATE was a label only, so a 150-minute-old entry reached the owner as a fresh, approvable entry (live 22 Oct
PRESTIGE NOV 1400 PE). An entry older than the max entry age is a missed information row, never an entry. Expected
values come from the scenario, not from the code under test.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from ideas.ideas import service as service_module
from ideas.ideas import entries as entries_module
from ideas.ideas.lifecycle import Idea
from ideas.ideas.messages import LATE_DETAIL_KEY, MISSED_DETAIL_KEY
from ideas.ideas.entries import label_late_entries
from ideas.ideas.store import IdeaStore
from ideas.tests.fake_kite import SESSION, at_ist, build_service
from ideas.tests.test_backtest_gate_advisory import committed_gate_mode

UTC = timezone.utc
CONTRACT = {"tradingsymbol": "S00026OCT100PE", "instrument_token": 1100120, "underlying": "S000",
            "expiry": "2026-10-27", "strike": 100.0, "option_type": "PE", "lot_size": 100, "exchange": "NFO",
            "label": "S000 OCT 100 PE", "strike_display": "100", "expiry_display": "27 Oct 2026"}
LEVELS = dict(stop=40.0, targets=[60.0, 65.0, 70.0], reasons=["test"], underlying_invalidation=101.0)
BASE = "t1339-prestige-cycle1"


def _service(tmp_path, monkeypatch, now: datetime):
    service, _, _ = build_service(tmp_path, symbols=2, watch=1, monkeypatch=monkeypatch)
    service.clock = lambda: now
    return service


def _chain_rows(store: IdeaStore) -> dict[str, str]:
    with store.connect() as conn:
        return {r["idea_id"]: r["status"] for r in conn.execute("SELECT idea_id, status FROM ideas WHERE symbol='S000'")}


def _option_entry(close: datetime, idea_id: str = "t1339-old") -> Idea:
    idea = Idea(idea_id, "OPTION", "S001", "BUY", "INTRADAY_BREAKOUT", "OPTION", 4.2, close, 3.4, [4.8, 5.4],
                ["test"], close.date(), contract={"tradingsymbol": "S00126OCT100CE", "label": "S001 100 CE",
                                                   "option_type": "CE", "expiry_display": "27 Oct",
                                                   "strike_display": "100", "lot_size": 100,
                                                   "instrument_token": 100220})
    idea.emit("NEW_IDEA", close, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["test"],
              underlying_invalidation=99.0)
    return idea


def test_t1339_an_entry_older_than_max_age_is_a_missed_info_row_not_an_entry(tmp_path, monkeypatch):
    committed_gate_mode(monkeypatch, "advisory")   # T-2077: no gate cache here; enforce_negative would hold the fresh card
    from ideas import family_standing   # owner 9 Dec 2026: live needs an edge; this test is about something else
    monkeypatch.setattr(family_standing, "load", lambda *a, **k: family_standing.Config(edge_on=False))
    now = at_ist(SESSION, "12:30").astimezone(UTC)
    service = _service(tmp_path, monkeypatch, now)
    old = _option_entry(at_ist(SESSION, "10:00"), "t1339-old")          # 150 min after its bar
    fresh = _option_entry(at_ist(SESSION, "12:29"), "t1339-fresh")      # 60 s: unchanged
    asyncio.run(service._commit([old, fresh], now, service.params(), lambda i: ([], 1)))
    with service.store.connect() as conn:
        rows = {r["event_id"]: dict(r) for r in conn.execute("SELECT event_id, title, status FROM notification_inbox")}
    old_row, fresh_row = rows[old.events[0].event_id], rows[fresh.events[0].event_id]
    assert old_row["status"] == "ALERT_ONLY" and old_row["title"].startswith("NEW IDEA") and "LATE" in old_row["title"], old_row   # T-3110
    assert fresh_row["status"] == "PENDING_APPROVAL" and "LATE" not in fresh_row["title"]
    stored = service.store.idea("t1339-old")["events"][0]
    assert stored["type"] == "NEW_IDEA" and MISSED_DETAIL_KEY in stored["detail"]      # kept as evidence
    assert stored["detail"][MISSED_DETAIL_KEY]["message"].startswith("Late by 150 min.")


def test_t1339_late_band_and_unreadable_times():
    detected = at_ist(SESSION, "11:00")
    late = _option_entry(detected - timedelta(minutes=10), "late")      # 90 s .. 15 min: LATE only
    naive = _option_entry(detected, "naive")
    naive.events[0] = naive.events[0].__class__(naive.events[0].event_id, "naive", "NEW_IDEA",
                                                datetime(2026, 10, 6, 10, 0), 4.2, {})   # no zone: unreadable
    rows = label_late_entries([late, naive], set(), detected, 90.0, 900.0, lambda idea: 5.1)
    assert LATE_DETAIL_KEY in late.events[0].detail and MISSED_DETAIL_KEY not in late.events[0].detail
    assert MISSED_DETAIL_KEY in naive.events[0].detail                 # unreadable counts as too old
    assert {r["idea_id"]: r["missed"] for r in rows} == {"late": False, "naive": True}
    assert "now ₹5.10" in naive.events[0].detail[MISSED_DETAIL_KEY]["message"]


def test_t1339_max_entry_age_reads_config_and_fails_closed_to_the_default():
    assert entries_module.max_entry_age_s({"monitoring": {"max_entry_age_minutes": 15}}) == 900
    # T-2692 (2 Nov 2026): the limit and its registry default are 5 min (was 15)
    assert entries_module.max_entry_age_s({"monitoring": {"max_entry_age_minutes": "x"}}) == 300
    assert entries_module.max_entry_age_s({}) == 300
    assert entries_module.max_entry_age_s(service_module.load_params()) == 300   # config/ideas.yaml


# ── part 3: the same input on a cold and a warm bar cache (PRESTIGE-like bars through the real fast pass) ─────────


