"""T-2940 / T-2925 (5 Nov: the Ideas list p95 745 ms; its build's `rows` step 300 ms alone off-market, 600 ms with
events=full; the monitor reads today's ideas the same way).

Root cause: every compact read (store.ideas events="compact") decoded every stored event of every idea (~5 MB of detail
JSON for the Desk's 400 ideas) only to drop most of it again, although an idea's events are append-only. Now compact
reads keep each idea's compact events with the stamp of its stored events and decode again only the ideas whose stamp
moved (a new event, a voided one, a provenance stamp). The answer is unchanged. Fails on the old code: the decode count
of a second read equals the first. SIMULATED ideas, no network."""
from __future__ import annotations

import json

from ideas.ideas import store_reads as store_mod
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t236_session_outcomes import ACT, DAY, STOP, T1, WATCH, at, make, store

ISO = DAY.isoformat()


class Counting:
    """json for the store module, counting the event-detail decodes."""
    def __init__(self):
        self.loads_calls = 0

    def loads(self, text, *a, **k):
        self.loads_calls += 1
        return json.loads(text, *a, **k)

    def __getattr__(self, name):
        return getattr(json, name)


def fresh(s) -> list[dict]:
    """The same read from a new store (nothing kept): the old code's answer."""
    return IdeaStore(s.database_path, s.mode).ideas(limit=100, session=ISO, events="compact")


def test_a_second_compact_read_decodes_only_the_ideas_that_changed_and_answers_the_same(tmp_path, monkeypatch):
    s = store(tmp_path)
    ideas = [make(f"I{n}", [WATCH, ACT, T1], "ACTIVE") for n in range(20)]
    s.save_ideas(ideas)
    counting = Counting()
    monkeypatch.setattr(store_mod, "json", counting)
    first = s.ideas(limit=100, session=ISO, events="compact")
    cold = counting.loads_calls
    assert first == fresh(s)
    counting.loads_calls = 0
    again = s.ideas(limit=100, session=ISO, events="compact")
    assert again == first
    # payloads, the events and the one stamp step; again: payloads and the stamp step only (old code: 80 again)
    assert cold == 20 + 20 * 3 + 1 and counting.loads_calls == 20 + 1

    # a caller may trim its copy: the kept events are not changed by it
    again[0]["events"][0]["detail"].clear()
    again[0]["events"].pop()
    assert s.ideas(limit=100, session=ISO, events="compact") == first

    # one idea gains an event: that idea is read again, the answer equals a fresh read
    idea = ideas[3]
    idea.emit("TIME_EXIT", at("15:15"), 5.0, return_pct=-2.0)
    s.save_ideas([idea])
    counting.loads_calls = 0
    changed = s.ideas(limit=100, session=ISO, events="compact")
    assert counting.loads_calls == 20 + 4 + 1   # the payloads, the changed idea's 4 events, the stamp step (old: 81)
    assert changed == fresh(s) and changed != first


def test_a_voided_or_restamped_event_is_read_again(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("V1", [WATCH, ACT, T1], "ACTIVE"), make("V2", [WATCH, ACT], "ACTIVE")])
    before = s.ideas(limit=100, session=ISO, events="compact")
    with s.connect() as conn:
        event_id = conn.execute("SELECT event_id FROM idea_events WHERE idea_id='V1' ORDER BY at DESC").fetchone()[0]
        conn.execute("UPDATE idea_events SET void_reason='test void' WHERE event_id=?", (event_id,))
    voided = s.ideas(limit=100, session=ISO, events="compact")
    assert voided == fresh(s) and voided != before
    with s.connect() as conn:
        conn.execute("UPDATE idea_events SET provenance='REPLAYED_INTO_LIVE' WHERE idea_id='V2'")
    stamped = s.ideas(limit=100, session=ISO, events="compact")
    assert stamped == fresh(s)
    assert {e.get("provenance") for e in next(i for i in stamped if i["idea_id"] == "V2")["events"]} == {"REPLAYED_INTO_LIVE"}


def test_full_and_void_reads_are_never_served_from_the_kept_compact_events(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("F1", [WATCH, ACT, T1], "ACTIVE")])
    s.ideas(limit=100, session=ISO, events="compact")
    full = s.ideas(limit=100, session=ISO, events="full")
    assert len(full[0]["events"]) == 3 and all("message" in e for e in full[0]["events"])
    assert s.ideas(limit=100, session=ISO, events="full", include_void=True) == \
        IdeaStore(s.database_path, s.mode).ideas(limit=100, session=ISO, events="full", include_void=True)
    assert len(s._events_memo) == 1


def test_the_kept_events_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod, "EVENTS_MEMO_MAX", 5)
    s = store(tmp_path)
    s.save_ideas([make(f"B{n}", [WATCH, ACT], "ACTIVE") for n in range(12)])
    got = s.ideas(limit=100, session=ISO, events="compact")
    assert len(got) == 12 and got == fresh(s) and len(s._events_memo) == 5
    assert s.ideas(limit=100, session=ISO, events="compact") == got
