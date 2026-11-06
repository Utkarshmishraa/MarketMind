"""T-1339 (RECURRING of T-1294): history-conflict ping-pong under new idea ids (live 22 Oct PRESTIGE NOV 1400 PE:
six successor ids, each with IDEA / ACTIVATED shown, entries 150-230 min after their bar).

Root cause: (1) IdeasService._commit re-keyed fresh staged ideas past WITHDRAWN ids BEFORE IdeaStore.save_ideas, so
the store never saw the WITHDRAWN row, ``chained`` stayed False and the T-1293 rule (replace a setup once) never held;
(2) a pass without the time-of-day volume profile (empty bar cache after a restart) derived the setup differently and
that incomplete derivation withdrew the stored one; (3) LATE was a label only, so a 150-minute-old entry reached the
owner as a fresh, approvable entry. Expected values come from the scenario, not from the code under test.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas.ideas import service as service_module
from ideas.ideas import entries as entries_module
from ideas.ideas import pacing as pacing_module
from ideas.ideas.lifecycle import Idea
from ideas.ideas.messages import DERIVATION_KEY, LATE_DETAIL_KEY, MISSED_DETAIL_KEY
from ideas.ideas.series import IST
from ideas.ideas.entries import label_late_entries
from ideas.ideas.store import IdeaStore, successor_id
from ideas.tests.fake_kite import SESSION, at_ist, build_service
from ideas.tests.test_backtest_gate_enforce import committed_gate_mode

UTC = timezone.utc
CONTRACT = {"tradingsymbol": "S00026OCT100PE", "instrument_token": 1100120, "underlying": "S000",
            "expiry": "2026-10-27", "strike": 100.0, "option_type": "PE", "lot_size": 100, "exchange": "NFO",
            "label": "S000 OCT 100 PE", "strike_display": "100", "expiry_display": "27 Oct 2026"}
LEVELS = dict(stop=40.0, targets=[60.0, 65.0, 70.0], reasons=["test"], underlying_invalidation=101.0)
BASE = "t1339-prestige-cycle1"


@pytest.fixture(autouse=True)
def _chain_rules_only(monkeypatch, request):
    """These scenarios test the successor chain on times chosen under the 15-min entry-age limit, with no NIFTY bars:
    the T-2692 5-min limit and the T-2689 market-now hold (test_t2689_card_readiness) are pinned off here, so each
    test still judges only the chain. The config-reading test below reads the real files."""
    if request.node.name == "test_t1339_max_entry_age_reads_config_and_fails_closed_to_the_default":
        return
    from ideas.ideas import params as params_module
    real = params_module.load_params

    def pinned(path=None):
        out = real(path) if path is not None else real()
        out["monitoring"] = {**out.get("monitoring", {}), "max_entry_age_minutes": 15}
        out["market_now"] = {**out.get("market_now", {}), "enabled": False}
        return out
    monkeypatch.setattr(params_module, "load_params", pinned)
    monkeypatch.setattr(service_module, "load_params", pinned)


def staged(steps, status: str, profile: str | None = None, idea_id: str = BASE) -> Idea:
    """steps: (type, 'HH:MM', price, extra detail). ``profile`` stamps the derivation like simulate_staged."""
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="S000", side="BUY", family="STAGED_BREAKDOWN",
                horizon="OPTION", entry=51.7, entry_at=at_ist(SESSION, steps[0][1]), stop=40.0,
                targets=[60.0, 65.0, 70.0], reasons=["test"], opened_session=SESSION, contract=dict(CONTRACT),
                status=status)
    for kind, hm, price, detail in steps:
        extra = {DERIVATION_KEY: {"rvol_profile": profile}} if profile else {}
        idea.emit(kind, at_ist(SESSION, hm), price, **detail, **extra)
    return idea


# derivation B: immediate "at" entry on the 10:15 5-minute breakout close (needs the volume profile)
def derivation_b(profile=None):
    return staged([("IDEA", "10:15", 51.7, dict(LEVELS, condition="at")), ("ACTIVATED", "10:15", 51.7, dict(LEVELS))],
                  "ACTIVE", profile)


# derivation A: watchlist, then "above the last 5m premium high" (what a pass without the profile derives)
def derivation_a(profile=None):
    return staged([("WATCHLIST", "09:50", 50.0, dict(level=100.0, spot=99.5)),
                   ("IDEA", "10:16", 53.4, dict(LEVELS, condition="above")),
                   ("ACTIVATED", "10:20", 53.4, dict(LEVELS))], "ACTIVE", profile)


def _service(tmp_path, monkeypatch, now: datetime):
    service, _, _ = build_service(tmp_path, symbols=2, watch=1, monkeypatch=monkeypatch)
    service.clock = lambda: now
    return service


def _commit(service, staged_ideas, now):
    return asyncio.run(service._commit([], staged_ideas, now, service.params(), {}, lambda i: ([], 1)))


def _chain_rows(store: IdeaStore) -> dict[str, str]:
    with store.connect() as conn:
        return {r["idea_id"]: r["status"] for r in conn.execute("SELECT idea_id, status FROM ideas WHERE symbol='S000'")}


def test_t1339_history_conflict_through_commit_replaces_a_setup_once(tmp_path, monkeypatch):
    # unmarked derivations (as stored before T-1339): B stored, then the passes alternate A, B, A, B
    now = at_ist(SESSION, "10:21").astimezone(UTC)
    service = _service(tmp_path, monkeypatch, now)
    _commit(service, [derivation_b()], now)
    for build in (derivation_a, derivation_b, derivation_a, derivation_b):
        _commit(service, [build()], now)
    rows = _chain_rows(service.store)
    first = successor_id(BASE)
    # the one allowed replacement, then the stored successor is kept (old code: a new id on every pass)
    assert rows == {BASE: "WITHDRAWN", first: "ACTIVE"}, rows
    assert successor_id(first) not in rows
    assert service.store.last_save.get("conflicts_kept") == [first]


def test_t1339_history_conflict_a_pass_without_profile_never_withdraws_a_profiled_idea(tmp_path, monkeypatch):
    now = at_ist(SESSION, "10:21").astimezone(UTC)
    service = _service(tmp_path, monkeypatch, now)
    _commit(service, [derivation_b("present")], now)
    _commit(service, [derivation_a("absent")], now)       # restart: empty bar cache, no volume profile
    assert _chain_rows(service.store) == {BASE: "ACTIVE"}
    assert service.store.last_save.get("conflicts_unknown") == [BASE]
    # a pass WITH the profile that disagrees still replaces the stored idea once (T-361 unchanged)
    _commit(service, [derivation_a("present")], now)
    assert _chain_rows(service.store) == {BASE: "WITHDRAWN", successor_id(BASE): "ACTIVE"}


def test_t1339_history_conflict_successor_of_a_shown_entry_is_one_levels_corrected_notice(tmp_path, monkeypatch):
    now = at_ist(SESSION, "10:21").astimezone(UTC)
    service = _service(tmp_path, monkeypatch, now)
    _commit(service, [derivation_b()], now)
    _commit(service, [derivation_a()], now)                 # the one replacement: the successor of a shown entry
    with service.store.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT title, status, payload_json FROM notification_inbox"
                                              " WHERE payload_json LIKE ?", (f'%{successor_id(BASE)}%',))]
    titles = [r["title"] for r in rows]
    assert sum(t.startswith("LEVELS CORRECTED") for t in titles) == 1, titles
    assert not any(t.startswith(("IDEA", "ACTIVATED")) for t in titles), titles
    assert all(r["status"] != "PENDING_APPROVAL" for r in rows if not r["title"].startswith("WATCHLIST"))
    notice = next(r for r in rows if r["title"].startswith("LEVELS CORRECTED"))
    assert notice["status"] == "ALERT_ONLY" and BASE in notice["payload_json"]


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
    now = at_ist(SESSION, "12:30").astimezone(UTC)
    service = _service(tmp_path, monkeypatch, now)
    old = _option_entry(at_ist(SESSION, "10:00"), "t1339-old")          # 150 min after its bar
    fresh = _option_entry(at_ist(SESSION, "12:29"), "t1339-fresh")      # 60 s: unchanged
    asyncio.run(service._commit([old, fresh], [], now, service.params(), {}, lambda i: ([], 1)))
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

class SurgeKite:
    """Wraps the fake Kite: S000 (token 1) sits at 100 until 10:15, then closes at 101.6 (prior-day high 101.0) with a
    20x volume surge in the 10:15-10:20 bucket, so the immediate "at" entry exists only when the time-of-day volume
    profile (7 days of 5-minute bars) is known; without it the same bars give the watchlist path."""

    def __init__(self, kite):
        self.kite = kite
        original = kite.bars

        def bars(token, interval, start, end):
            out = original(token, interval, start, end)
            if token != 1:
                return out
            fixed = []
            for b in out:
                if b.ts.astimezone(IST).date() == SESSION and b.ts >= at_ist(SESSION, "10:15"):
                    surge = 20 if b.ts < at_ist(SESSION, "10:20") else 1
                    b = b.__class__(b.ts, 101.6, 101.63, 101.57, 101.6, b.volume * surge)
                fixed.append(b)
            return fixed
        kite.bars = bars


def test_t1339_history_conflict_cold_then_warm_cache_gives_one_idea(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=3, watch=1, scale=100.0, monkeypatch=monkeypatch)
    SurgeKite(kite)
    kite.breakout, kite.prices = {1}, {"S000": 101.6}
    service.tuning = pacing_module.PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    service.ban_list = None
    # the lifecycle alone: the fake NIFTY is flat, so the loss filters would keep this idea out of the inbox at posting
    # (alert review 6 Nov, finding 2; their own test is test_alert_review_first_sight)
    monkeypatch.setattr(service_module.loss_filters, "settings", lambda params: {})
    clock = {"now": at_ist(SESSION, "10:31").astimezone(UTC)}
    service.clock = lambda: clock["now"]
    five_start = service_module.five_minute_start(SESSION)

    def profile_requests():
        return [r for r in kite.requests if r[0] == 1 and r[1] == "5m" and r[2] <= five_start]

    async def passes():
        await service.fast_pass(clock["now"])            # cold cache: right after a restart
        first = len(profile_requests())
        # the slow option lane warms the same series (as it did live once the idea went ACTIVE)
        await service._prefetch([(1, "5m", five_start)], clock["now"], False, None)
        clock["now"] = at_ist(SESSION, "10:33").astimezone(UTC)
        await service.fast_pass(clock["now"])
        return first
    first = asyncio.run(passes())
    assert first == 1 and len(profile_requests()) == 1   # one 7-day request for the day, none per pass
    with service.store.connect() as conn:
        rows = {r["idea_id"]: r["status"] for r in conn.execute(
            "SELECT idea_id, status FROM ideas WHERE symbol='S000' AND family='STAGED_BREAKOUT'")}
        shown = conn.execute("SELECT COUNT(*) FROM idea_notify_log WHERE shown=1 AND type='IDEA'").fetchone()[0]
    assert len(rows) == 1 and "WITHDRAWN" not in rows.values(), rows   # old code: withdrawn + successor
    assert shown == 1
    idea = service.store.idea(next(iter(rows)))
    assert idea["events"][0]["type"] == "IDEA" and idea["events"][0]["detail"][DERIVATION_KEY]["rvol_profile"] == "present"
