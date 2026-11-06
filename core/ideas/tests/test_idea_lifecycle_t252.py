"""T-252 / WS-C: one idea = one lifecycle (ADR-10, FT-08), evidence fields, the /ideas read path, the index plan
(FT-06) and the approval-time quote. Family names here are arbitrary on purpose: nothing may assume a fixed list."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas import clock as clk
from ideas.ideas.evidence import compute_outcome, entry_evidence
from ideas.ideas.lifecycle import Idea
from ideas.ideas.series import IST, Bar
from ideas.ideas.store import DOUBLE_LIFECYCLE, IdeaStore, second_lifecycle_start

DAY = date(2026, 10, 6)
CONTRACT = {"tradingsymbol": "X26OCT105CE", "instrument_token": 9, "underlying": "X", "expiry": "2026-10-27",
            "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO", "label": "X OCT 105 CE",
            "strike_display": "105", "expiry_display": "27 Oct 2026"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hm, "%H:%M").time(), IST)


@pytest.fixture(autouse=True)
def session_clock():
    """T-921: these LIVE stores decide at a fixed instant of DAY's session (just after the last bar used here), never
    at the wall clock the suite happens to run at (the engine path reads time only through ideas.clock)."""
    with clk.use(clk.ManualClock(at("11:05"))) as clock:
        yield clock


def make(idea_id: str, steps: list[tuple], status: str, family: str = "STAGED_BREAKOUT", notify: bool = True) -> Idea:
    """steps: (event type, 'HH:MM', price, detail dict)."""
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="X", side="BUY", family=family, horizon="OPTION", entry=5.1,
                entry_at=at("10:00"), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["test"], opened_session=DAY,
                contract=dict(CONTRACT), status=status, notify=notify)
    for kind, hm, price, detail in steps:
        idea.emit(kind, at(hm), price, **detail)
    return idea


LEVELS = dict(stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["test"])
WATCH = ("WATCHLIST", "10:00", 5.0, dict(level=100.0, spot=101.0))
IDEA = ("IDEA", "10:06", 5.1, dict(LEVELS, condition="above"))
ACTIVATED = ("ACTIVATED", "10:20", 5.1, dict(LEVELS))
T1 = ("TARGET_1_HIT", "10:30", 6.0, dict(final=False, new_stop=5.1, return_pct=17.6))
STOP = ("STOP_HIT", "10:40", 4.2, dict(return_pct=-17.6, targets_hit=0))


def store(tmp_path, name="ideas.sqlite3", mode="LIVE") -> IdeaStore:
    s = IdeaStore(tmp_path / name, mode)
    s.initialize()
    return s


def stored_types(s: IdeaStore, idea_id: str) -> list[str]:
    return [e["type"] for e in s.idea(idea_id)["events"]]


# ── FT-08: one idea = one lifecycle ──────────────────────────────────────────────────────────────────────────

def test_a_terminal_idea_is_frozen_a_later_trigger_cannot_re_arm_it(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [WATCH, IDEA, ACTIVATED, STOP], "CLOSED")])
    first = dict(s.last_save)
    # a later pass derives a different story for the same id (UNITDSPR / OIL on 5 Oct): watched again and re-activated
    s.save_ideas([make("A", [WATCH, IDEA, ACTIVATED, STOP, WATCH, IDEA, ACTIVATED], "ACTIVE")])
    # T-921: a failure names what each save did, so a recurrence carries its own evidence
    why = f"first save {first}; second save {s.last_save}"
    assert stored_types(s, "A") == ["WATCHLIST", "IDEA", "ACTIVATED", "STOP_HIT"], why
    assert s.idea("A")["status"] == "CLOSED" and s.last_save["terminal"] == 1, why


def test_a_history_that_disagrees_with_the_record_is_not_written(tmp_path):
    # Non-staged families: the record stays as recorded (no withdrawal machinery).
    s = store(tmp_path)
    s.save_ideas([make("B", [WATCH, IDEA], "PENDING", family="OTHER")])
    s.save_ideas([make("B", [IDEA, ACTIVATED], "ACTIVE", family="OTHER")])
    assert stored_types(s, "B") == ["WATCHLIST", "IDEA"] and s.idea("B")["status"] == "PENDING"
    assert s.last_save["conflicts"] == ["B"]


def test_a_staged_history_that_disagrees_is_withdrawn_and_the_new_derivation_is_saved(tmp_path):
    # T-361 (H-002, superseding the keep-as-recorded rule for staged ideas): the recorded history is never rewritten
    # (append-only), it is WITHDRAWN with a reason; this pass's derivation is saved under the successor id.
    from ideas.ideas.store import successor_id
    s = store(tmp_path)
    s.save_ideas([make("B", [WATCH, IDEA], "PENDING")])
    s.save_ideas([make("B", [IDEA, ACTIVATED], "ACTIVE")])   # different first event: a re-simulation that disagrees
    assert stored_types(s, "B") == ["WATCHLIST", "IDEA", "IDEA_WITHDRAWN"] and s.idea("B")["status"] == "WITHDRAWN"
    assert s.last_save["conflicts"] == ["B"]
    assert stored_types(s, successor_id("B")) == ["IDEA", "ACTIVATED"]


def test_a_pass_that_has_seen_fewer_events_changes_nothing(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("C", [WATCH, IDEA, ACTIVATED], "ACTIVE")])
    s.save_ideas([make("C", [WATCH, IDEA], "PENDING")])
    assert stored_types(s, "C") == ["WATCHLIST", "IDEA", "ACTIVATED"] and s.idea("C")["status"] == "ACTIVE"
    assert s.last_save["behind"] == 1


def test_an_extension_appends_and_a_restart_pass_is_idempotent(tmp_path):
    s = store(tmp_path)
    first = s.save_ideas([make("D", [WATCH, IDEA], "PENDING")])
    # T-2402 (by design): the WATCHLIST heads-up first seen together with its later IDEA, past the entry-age limit, is
    # stored as evidence and never routed; only the IDEA reaches the inbox
    assert [i["category"] for i in first] == ["OPTION_IDEA"] and s.last_save["late_notices_superseded"] == 1
    more = [make("D", [WATCH, IDEA, ACTIVATED, T1], "ACTIVE")]
    assert len(s.save_ideas(more)) == 2
    again = s.save_ideas([make("D", [WATCH, IDEA, ACTIVATED, T1], "ACTIVE")])   # the service restarted: same pass again
    assert again == [] and stored_types(s, "D") == ["WATCHLIST", "IDEA", "ACTIVATED", "TARGET_1_HIT"]
    with s.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM notification_inbox").fetchone()[0] == 3


def test_the_unchanged_idea_row_is_not_rewritten_by_a_repeat_pass(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("E", [WATCH, IDEA], "PENDING")], detected_at=datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc))
    with s.connect() as conn:
        before = conn.execute("SELECT updated_at FROM ideas WHERE idea_id='E'").fetchone()[0]
    s.save_ideas([make("E", [WATCH, IDEA], "PENDING")], detected_at=datetime(2026, 10, 6, 5, 5, tzinfo=timezone.utc))
    with s.connect() as conn:
        assert conn.execute("SELECT updated_at FROM ideas WHERE idea_id='E'").fetchone()[0] == before


def test_a_family_added_later_follows_the_same_lifecycle_rules(tmp_path):
    """INTRADAY_44EMA_PULLBACK (UNPROVEN) arrives from another engine: no family list may be assumed."""
    s = store(tmp_path)
    family = "INTRADAY_44EMA_PULLBACK"
    s.save_ideas([make("F", [("NEW_IDEA", "10:00", 5.1, dict(LEVELS, horizon="OPTION", underlying_invalidation=98.0, score=None)), STOP], "CLOSED", family=family)])
    s.save_ideas([make("F", [("NEW_IDEA", "10:00", 5.1, dict(LEVELS, horizon="OPTION", underlying_invalidation=98.0, score=None)), STOP, ("NEW_IDEA", "11:00", 5.2, dict(LEVELS, horizon="OPTION", underlying_invalidation=98.0, score=None))],
                       "ACTIVE", family=family)])
    assert stored_types(s, "F") == ["NEW_IDEA", "STOP_HIT"] and s.idea("F")["family"] == family
    assert s.idea("F")["status"] == "CLOSED"


def test_the_commit_path_treats_an_unknown_family_as_any_other(tmp_path, monkeypatch):
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, symbols=3, watch=1, monkeypatch=monkeypatch)
    idea = make("G", [("NEW_IDEA", "10:00", 5.1, dict(LEVELS, horizon="OPTION", underlying_invalidation=98.0, score=None))], "ACTIVE", family="SOME_NEW_ENGINE_FAMILY")   # T-3021: the 44 EMA family is paper only now
    created = asyncio.run(service._commit([idea], [], at("10:01").astimezone(timezone.utc), service.params(), {},
                                          lambda i: ([], 1)))
    assert created == 1 and service.store.idea("G")["family"] == "SOME_NEW_ENGINE_FAMILY"


def test_second_lifecycle_detection():
    seq = lambda *kinds: [(k, "id", False) for k in kinds]   # noqa: E731
    assert second_lifecycle_start(seq("WATCHLIST", "IDEA", "ACTIVATED", "TARGET_1_HIT", "STOP_HIT")) is None
    assert second_lifecycle_start(seq("WATCHLIST", "IDEA", "ACTIVATED", "STOP_HIT", "WATCHLIST")) == 4
    assert second_lifecycle_start(seq("IDEA", "ACTIVATED", "TARGET_1_HIT", "WATCHLIST", "IDEA", "ACTIVATED")) == 3
    assert second_lifecycle_start(seq("IDEA", "IDEA_EXPIRED", "ACTIVATED")) == 2
    assert second_lifecycle_start(seq("NEW_IDEA", "STOP_TRAILED", "STOP_HIT")) is None


def test_migration_flags_double_lifecycles_once_and_deletes_nothing(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("OK", [WATCH, IDEA, ACTIVATED, T1], "ACTIVE")])
    legacy = make("DBL", [WATCH, IDEA, ACTIVATED, T1], "ACTIVE")
    s.save_ideas([legacy])
    with s.connect() as conn:   # what the old engine wrote: the second story appended to the same idea id
        for n, (kind, hm) in enumerate([("WATCHLIST", "10:50"), ("IDEA", "10:57"), ("ACTIVATED", "11:01")]):
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                         " VALUES (?,?,?,?,?,?,?,?)", (f"legacy{n}", "DBL", "LIVE", kind, at(hm).isoformat(), 5.0,
                                                       "{}", "m"))
        conn.execute("DELETE FROM idea_annotations")
        before = conn.execute("SELECT COUNT(*) FROM idea_events").fetchone()[0]
    s.initialize()
    s.initialize()   # idempotent
    with s.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT idea_id, kind, note FROM idea_annotations")]
        assert conn.execute("SELECT COUNT(*) FROM idea_events").fetchone()[0] == before
    assert [r["idea_id"] for r in rows] == ["DBL"] and rows[0]["kind"] == DOUBLE_LIFECYCLE
    assert "legacy0" in rows[0]["note"]
    assert s.idea("DBL")["lifecycle_flags"][0]["kind"] == DOUBLE_LIFECYCLE and "lifecycle_flags" not in s.idea("OK")


# ── evidence ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_entry_evidence_has_risk_per_lot_reward_risk_and_underlying():
    e = entry_evidence(entry=5.1, stop=4.2, targets=[6.0, 6.5, 7.2], lot_size=100, underlying_price=101.3)
    assert e["risk_per_lot"] == 90.0 and e["reward_risk_t1"] == 1.0 and e["underlying_price"] == 101.3


def test_every_new_event_stores_bar_time_and_detected_at_and_the_entry_carries_evidence(tmp_path):
    s = store(tmp_path)
    detected = datetime(2026, 10, 6, 4, 51, 30, tzinfo=timezone.utc)   # 10:21:30 IST
    steps = [WATCH, IDEA, ("ACTIVATED", "10:20", 5.1, dict(LEVELS, evidence=entry_evidence(
        entry=5.1, stop=4.2, targets=[6.0, 6.5, 7.2], lot_size=100, underlying_price=101.3)))]
    s.save_ideas([make("H", steps, "ACTIVE")], detected_at=detected)
    events = {e["type"]: e for e in s.idea("H")["events"]}
    act = events["ACTIVATED"]
    assert act["bar_time"] == at("10:20").isoformat() and act["detected_at"] == detected.isoformat()
    assert act["detail"]["evidence"]["risk_per_lot"] == 90.0
    assert "regime" in act["detail"]["evidence"] and "risk_gate_at_entry" in act["detail"]["evidence"]
    assert s.last_save["latencies"][-1]["seconds"] == 90.0 or any(x["seconds"] == 90.0
                                                                   for x in s.last_save["latencies"])


def minute_bars(path: dict[str, tuple[float, float]]) -> list[Bar]:
    return [Bar(at(hm), lo, hi, lo, hi, 100) for hm, (lo, hi) in path.items()]


def test_outcome_first_t1_minutes_and_mae_mfe_from_stored_bars():
    idea = {"idea_id": "H", "targets": [6.0, 6.5, 7.2], "status": "ACTIVE", "leg_entry": 5.1, "entry": 5.1,
            "exit_state": {"initial_stop": 4.2}}
    events = [{"type": "ACTIVATED", "at": at("10:20").isoformat(), "price": 5.1, "detail": {"stop": 4.2}},
              {"type": "TARGET_1_HIT", "at": at("10:30").isoformat(), "price": 6.0, "detail": {"final": False}}]
    bars = minute_bars({"10:20": (4.95, 5.2), "10:25": (5.0, 5.9), "10:29": (5.4, 6.1)})
    row = compute_outcome(idea, events, bars, 1)
    assert row["first_outcome"] == "T1" and row["minutes_to_outcome"] == 10.0
    assert row["mfe_r"] == round((6.1 - 5.1) / 0.9, 3) and row["mae_r"] == round((5.1 - 4.95) / 0.9, 3)
    assert row["closed"] is False
    stop = compute_outcome(idea, [events[0], {"type": "STOP_HIT", "at": at("10:40").isoformat(), "price": 4.2,
                                              "detail": {}}], bars, 1)
    assert stop["first_outcome"] == "STOP" and stop["closed"] is True
    assert compute_outcome(idea, [], bars, 1) is None


def test_t558_outcome_records_the_actual_exit_reason_and_the_t1_counterfactual(tmp_path, monkeypatch):
    idea = {"idea_id": "H", "targets": [6.0, 6.5, 7.2], "status": "CLOSED", "leg_entry": 5.1, "entry": 5.1,
            "exit_state": {"initial_stop": 4.2}, "kind": "OPTION", "side": "BUY"}
    events = [{"type": "ACTIVATED", "at": at("10:20").isoformat(), "price": 5.1, "detail": {"stop": 4.2}},
              {"type": "TARGET_1_HIT", "at": at("10:30").isoformat(), "price": 6.0, "detail": {"final": False}},
              {"type": "TRAILING_STOP_HIT", "at": at("11:00").isoformat(), "price": 5.1, "detail": {"targets_hit": 1}}]
    row = compute_outcome(idea, events, [], 1)
    assert row["first_outcome"] == "T1" and row["closed"] is True
    assert row["realised_r"] == 0.0 and row["exit_type"] == "TRAILING_STOP_HIT"
    assert row["exit_reason"] == "trailed at cost after T1" and row["counterfactual_t1_exit_r"] == 1.0
    gap = compute_outcome(idea, events[:2] + [{**events[2], "price": 4.9}], [], 1)
    assert gap["realised_r"] == round(-0.2 / 0.9, 3) and "below cost after T1" in gap["exit_reason"]
    stop = compute_outcome(idea, [events[0], {"type": "STOP_HIT", "at": at("10:40").isoformat(), "price": 4.2,
                                              "detail": {}}], [], 1)
    assert stop["realised_r"] == -1.0 and stop["counterfactual_t1_exit_r"] == -1.0 and stop["exit_reason"] == "stop"
    # the store keeps the new fields (migrated columns)
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, symbols=3, watch=1, monkeypatch=monkeypatch)
    act = ("ACTIVATED", "10:20", 5.1, dict(LEVELS))
    closed = make("I", [WATCH, IDEA, act, T1, ("TRAILING_STOP_HIT", "11:00", 5.1, dict(targets_hit=1, return_pct=0.0))],
                  "CLOSED")
    service.store.save_ideas([closed])
    service._record_outcomes([closed], lambda _i: ([], 1))
    stored = service.store.outcomes()[0]
    assert stored["realised_r"] == 0.0 and stored["exit_reason"] == "trailed at cost after T1"
    assert stored["counterfactual_t1_exit_r"] == 1.0 and stored["exit_type"] == "TRAILING_STOP_HIT"


def test_outcome_rows_are_recorded_from_the_stored_idea_and_a_closed_row_never_changes(tmp_path, monkeypatch):
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, symbols=3, watch=1, monkeypatch=monkeypatch)
    act = ("ACTIVATED", "10:20", 5.1, dict(LEVELS, evidence=entry_evidence(
        entry=5.1, stop=4.2, targets=[6.0, 6.5, 7.2], lot_size=100, underlying_price=101.3)))
    idea = make("I", [WATCH, IDEA, act, T1], "ACTIVE")
    bars = minute_bars({"10:20": (4.95, 5.2), "10:29": (5.4, 6.1)})
    service.store.save_ideas([idea])
    service._record_outcomes([idea], lambda _i: (bars, 1))
    row = service.store.outcomes(DAY.isoformat())[0]
    assert row["first_outcome"] == "T1" and row["risk_per_lot"] == 90.0 and row["reward_risk_t1"] == 1.0
    assert row["underlying_price"] == 101.3 and row["entry_detected_at"] and row["mfe_r"] > 1
    closed = make("I", [WATCH, IDEA, act, T1, ("TARGET_2_HIT", "10:50", 6.5, dict(final=False, new_stop=5.1, return_pct=27.0)),
                        ("TARGET_3_HIT", "11:00", 7.2, dict(final=True, return_pct=41.0))], "CLOSED")
    service.store.save_ideas([closed])
    service._record_outcomes([closed], lambda _i: (bars, 1))
    first = service.store.outcomes()[0]
    assert first["closed"] == 1
    service._record_outcomes([closed], lambda _i: ([], 1))      # a closed row never changes again
    assert service.store.outcomes()[0] == first


# ── /ideas read path ─────────────────────────────────────────────────────────────────────────────────────────

def many(s: IdeaStore, n: int) -> None:
    ideas = []
    for i in range(n):
        steps = [WATCH, IDEA, ACTIVATED, T1]
        ideas.append(make(f"R{i:03d}", steps, "ACTIVE"))
    s.save_ideas(ideas)


def test_the_ideas_read_path_has_no_per_idea_queries(tmp_path):
    s = store(tmp_path)
    many(s, 60)
    statements: list[str] = []
    original = s.connect

    from contextlib import contextmanager

    @contextmanager
    def traced():
        with original() as conn:
            conn.set_trace_callback(statements.append)
            yield conn
    s.ideas(limit=60)   # T-2300: table / column facts are read once per schema version (SchemaCache), then reused
    s.connect = traced
    items = s.ideas(limit=60)
    assert len(items) == 60 and all(len(i["events"]) == 4 for i in items)
    selects = [q for q in statements if q.lstrip().upper().startswith("SELECT")]
    assert len(selects) <= 7, len(selects)   # was 1 + 60 + PRAGMA per call; T-1353: +1 per 500-id chunk (conflicts)


def test_ideas_pagination_and_event_modes(tmp_path):
    s = store(tmp_path)
    many(s, 30)
    page1, page2 = s.ideas(limit=10), s.ideas(limit=10, offset=10)
    assert len({i["idea_id"] for i in page1 + page2}) == 20
    full, compact, none = (s.ideas(limit=30, events=m) for m in ("full", "compact", "none"))
    size = lambda items: len(json.dumps(items))   # noqa: E731
    assert size(compact) < 0.8 * size(full) and all("events" not in i for i in none)
    first = compact[0]["events"]
    assert "message" in first[-1] and "message" not in first[1] and "reasons" not in first[2]["detail"]
    assert s.idea("R007")["events"][0]["message"] and s.idea("nope") is None


# ── FT-06 index plan ─────────────────────────────────────────────────────────────────────────────────────────

def test_index_plan_names_contracts_or_says_why():
    from ideas.ideas.options import Contract
    from ideas.ideas.staged import index_levels, staged_defaults
    from ideas.tests.test_ideas_engine import ctx
    prev = ctx(high=22753.25, low=22569.65, close=22716.2, atr=208.63)
    opening = [Bar(at("09:15"), 22665, 22702, 22659.8, 22700, 0)]
    params = staged_defaults()
    none = index_levels("NIFTY", prev, opening, params)
    assert "contracts" not in none and "catalogue" in none["contract_reasons"]["CE"]
    ce_only = [Contract(f"N{k}CE", k, "NIFTY", date(2026, 10, 27), float(k), "CE", 75) for k in (22500, 22700)]
    plan = index_levels("NIFTY", prev, opening, params, ce_only, DAY)
    assert plan["contracts"]["CE"]["strike"] == 22700.0 and "PE" not in plan["contracts"]
    assert "no PE contract" in plan["contract_reasons"]["PE"] and "CE" not in plan["contract_reasons"]
    near = [Contract(f"N{k}PE", k, "NIFTY", DAY + timedelta(days=1), float(k), "PE", 75) for k in (22500, 22700)]
    assert "trading sessions to expiry" in index_levels("NIFTY", prev, opening, params, near, DAY)["contract_reasons"]["PE"]




def test_t1293_two_derivations_do_not_replace_each_other_on_every_pass(tmp_path):
    # live 22 Oct COFORGE26NOV2000CE: a live pass (IDEA at 10:02) and a restart re-scan (IDEA + ACTIVATED at 09:45)
    # withdrew each other's idea 4 times in 15 minutes, each time with new IDEA / ACTIVATED alerts.
    from ideas.ideas.store import successor_id
    s = store(tmp_path)
    first = make("F", [WATCH, IDEA], "PENDING")
    second = make("F", [IDEA, ACTIVATED], "ACTIVE")
    s.save_ideas([first])
    s.save_ideas([second])                       # the one allowed replacement (T-361)
    assert s.idea("F")["status"] == "WITHDRAWN" and stored_types(s, successor_id("F")) == ["IDEA", "ACTIVATED"]
    for _ in range(3):                           # the derivations keep alternating
        s.save_ideas([make("F", [WATCH, IDEA], "PENDING")])
        s.save_ideas([make("F", [IDEA, ACTIVATED], "ACTIVE")])
    assert s.idea(successor_id("F"))["status"] == "ACTIVE"   # the alerted successor stays
    assert s.idea(successor_id(successor_id("F"))) is None    # no third idea for the same setup
    with s.connect() as conn:
        withdrawals = conn.execute("SELECT COUNT(*) FROM idea_events WHERE type='IDEA_WITHDRAWN'").fetchone()[0]
    assert withdrawals == 1
