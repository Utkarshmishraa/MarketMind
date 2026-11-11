"""T-3175 / T-3292 (perf probe 7-11 Nov: GET /inbox?view=history 0.6-1.8 s, 1.2 s after a restart; timed 11 Nov
off-market: the read after a quiet minute 1,169 ms with annotate 1,057 ms, the next ones 10-25 ms).

Root cause: the history body was kept for at most READ_REVALIDATE_SECONDS past its build, so a reader that came back
after a quiet minute (the probe, the Charts Finished lane now and then; the Desk no longer polls it) waited for a cold
build, and that build also read the card readiness facts and the news label, which the history view drops.

Now the history body is served at once whatever its age while ONE build replaces it behind the read (its data changes
still rebuild: a change hint it reads is built while the read waits, as before), and its build reads neither fact.
Counted builds on fixed SIMULATED rows; no timing asserts, no Kite, no network."""
from __future__ import annotations

from ideas import news_in_play
from ideas.ideas import card_readiness
from ideas.ideas.router import card_annotation, shared as router_shared
from ideas.inbox import Inbox
from ideas.tests.test_t1963_kept_lists import _Held
from ideas.tests.test_t566_inbox_diet import client, seed  # noqa: F401  (pytest fixture)

INBOX = "/api/ideas/inbox"
HISTORY = {"mode": "live", "limit": 200, "view": "history"}


def test_history_after_two_quiet_hours_is_answered_at_once_and_rebuilt_behind(client, monkeypatch):  # noqa: F811
    c, store = client
    seed(store, lapsed=3, pending=4)
    held = _Held(monkeypatch, Inbox, "items")
    now = {"t": 1000.0}
    monkeypatch.setattr(router_shared, "kept_clock", lambda: now["t"])
    first = c.get(INBOX, params=HISTORY)
    assert first.status_code == 200 and held.calls == 1
    c.app.state.decision_events.change("monitor_changed", ["live:all"])   # a write the history view does not read
    now["t"] += 2 * 3600                       # the next probe, two hours later (old code: a build while it waited)
    held.release.clear()
    held.started.clear()
    again = c.get(INBOX, params=HISTORY)
    assert again.status_code == 200 and again.content == first.content
    assert held.started.wait(timeout=10)       # the one build behind the read ...
    assert held.calls == 2 and not held.finished.is_set()   # ... had not finished when the read was answered
    held.release.set()
    assert held.finished.wait(timeout=10)
    # a change the view reads is still built while the read waits
    c.app.state.decision_events.change("inbox_changed", ["sim0001"])
    assert c.get(INBOX, params=HISTORY).status_code == 200 and held.calls == 3 and held.finished.is_set()


def test_the_default_list_past_its_window_still_waits_for_its_build(client, monkeypatch):  # noqa: F811
    c, store = client
    seed(store, lapsed=3, pending=4)
    held = _Held(monkeypatch, Inbox, "items")
    now = {"t": 1000.0}
    monkeypatch.setattr(router_shared, "kept_clock", lambda: now["t"])
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200 and held.calls == 1
    c.app.state.decision_events.change("monitor_changed", ["live:all"])
    now["t"] += 2 * 3600
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200
    assert held.calls == 2 and held.finished.is_set()


def test_the_history_build_reads_no_readiness_fact_and_no_news_label(client, monkeypatch):  # noqa: F811
    c, store = client
    seed(store, lapsed=5, pending=6, rejected=2)
    calls = {"readiness": 0, "news": 0}
    real_records = card_readiness.type_records

    def counted_records(*a, **k):   # read once per readiness pass (card_annotation.mark_readiness)
        calls["readiness"] += 1
        return real_records(*a, **k)

    async def counted_mark(items):
        calls["news"] += 1
    monkeypatch.setattr(card_readiness, "type_records", counted_records)
    monkeypatch.setattr(news_in_play, "mark", counted_mark)
    history = c.get(INBOX, params=HISTORY)
    assert history.status_code == 200
    assert calls == {"readiness": 0, "news": 0}, calls   # old code: one of each per build
    for row in history.json()["items"]:
        assert "readiness_now" not in row and news_in_play.KEY not in row
        if (row.get("payload") or {}).get("event_type") == "IDEA":   # the closed-trade review's rule limits stay
            assert {ch["name"] for ch in row["risk_gate"]["checks"]} == set(card_annotation.LIGHT_RULE_CHECKS)
    assert c.get(INBOX, params={"mode": "live", "limit": 200}).status_code == 200   # the default list keeps both
    assert calls["readiness"] >= 1 and calls["news"] >= 1
