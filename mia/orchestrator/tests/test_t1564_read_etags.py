"""T-1564 (server half): strong ETags on the Desk's 60 s list reads (ideas, inbox, alerts history, session outcomes).

Root cause (data-architecture review 24 Oct 2026): the list reads had a weak ETag that hashed the whole body, and each
body restates its read instant (session outcomes' top-level `as_of`, the inbox rows' display-quote ages), so the tag
changed on every read and an unchanged list was never a 304 (live: inbox 798 KB and session outcomes 999 KB re-sent
every minute per tab). Now the tag leaves those read-instant fields out, a repeat naming it is a 304, any write is a
200, and inside the revalidation window an unchanged store answers 304 before the handler runs.

Every row is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json

import pytest

from orchestrator import http_perf
from orchestrator.tests.test_t566_inbox_diet import client, seed  # noqa: F401  (fixture)

IDEAS = "/api/orchestrator/ideas"
INBOX = "/api/orchestrator/inbox"
OUTCOMES = "/api/orchestrator/session-outcomes"
ALERTS = "/api/orchestrator/alerts/history"
READS = [(IDEAS, {"mode": "live", "limit": 400}), (INBOX, {"mode": "live", "limit": 200}),
         (OUTCOMES, {"date": "2026-10-06"}), (ALERTS, {"date": "2026-10-06"})]


@pytest.mark.parametrize("path,params", READS)
def test_a_repeat_with_the_tag_is_304_and_a_write_makes_it_200(client, path, params):  # noqa: F811
    """Old code: session outcomes answered 200 to its own tag (its as_of moved); every tag was weak."""
    c, store = client
    seed(store, lapsed=5, pending=5)
    first = c.get(path, params=params)
    assert first.status_code == 200, first.text
    tag = first.headers["etag"]
    assert not tag.startswith("W/") and tag.startswith('"'), tag      # strong, named after the read
    again = c.get(path, params=params, headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.content == b""
    assert again.headers["etag"] == tag
    seed_more(store)                                                  # a committed write by another connection
    c.app.state.decision_events.change("inbox_changed", ["sim-new"])  # the app's own store announces it (perf sweep)
    changed = c.get(path, params=params, headers={"If-None-Match": tag})
    if path == INBOX:                                                 # the inbox lists the new row: a new body
        assert changed.status_code == 200 and changed.headers["etag"] != tag
        assert any(r["event_id"] == "sim-new" for r in changed.json()["items"])
    else:                                                             # no row of these reads changed: still 304
        assert changed.status_code == 304
    assert c.get(path, params=params).status_code == 200              # no validator: always the body


def seed_more(store):
    payload = {"idea_id": "idea-new", "event_type": "IDEA", "kind": "OPTION", "mode": "ALERT", "side": "BUY",
               "symbol": "X", "price": 10.0, "detail": {"stop": 8.0, "targets": [11.0]}}
    store.inbox.accept(event_id="sim-new", source="IDEAS", category="OPTION_IDEA", title="IDEA · NEW (SIMULATED)",
                       message="SIMULATED", payload=payload, symbol="X", event_at="2026-10-06T04:35:00+00:00")


def test_the_fast_path_answers_304_without_running_the_handler(client, monkeypatch):  # noqa: F811
    c, store = client
    seed(store, lapsed=3, pending=3)
    first = c.get(INBOX, params={"mode": "live", "limit": 200})
    tag = first.headers["etag"]
    calls = {"n": 0}
    from orchestrator.ideas import router as ideas_router
    real_encode = ideas_router.json_off_loop

    async def counting(content):   # the inbox list handler's last step: it ran
        calls["n"] += 1
        return await real_encode(content)
    monkeypatch.setattr(ideas_router, "json_off_loop", counting)
    assert c.get(INBOX, params={"mode": "live", "limit": 200}, headers={"If-None-Match": tag}).status_code == 304
    assert calls["n"] == 0, "an unchanged store inside the window never re-reads the list"
    store.inbox.lapse("sim0003", "SIMULATED lapse")                   # a write by another connection: the version moves
    c.app.state.decision_events.change("inbox_changed", ["sim0003"])  # the app's own store announces it (perf sweep)
    moved = c.get(INBOX, params={"mode": "live", "limit": 200}, headers={"If-None-Match": tag})
    assert calls["n"] == 1 and moved.status_code == 200
    tag = moved.headers["etag"]
    assert c.get(INBOX, params={"mode": "live", "limit": 200}, headers={"If-None-Match": tag}).status_code == 304
    assert calls["n"] == 1
    monkeypatch.setattr(http_perf, "READ_REVALIDATE_SECONDS", 0.0)   # past the window: the handler runs, the hash decides
    assert c.get(INBOX, params={"mode": "live", "limit": 200}, headers={"If-None-Match": tag}).status_code == 304
    assert calls["n"] == 1   # perf sweep 30 Oct: the handler ran and answered its kept list body (same version)


def test_the_tag_ignores_only_the_read_instant():
    base = {"as_of": "2026-10-23T23:53:19+05:30", "items": [{"event_id": "e1", "as_of": "kept",
            "quote_display": {"state": "LIVE", "ltp": 41.2, "as_of": "2026-10-23T09:59:40+00:00", "age_s": 20.0,
                              "cache_age_s": 1.5, "read": "CACHE"}}]}
    later = json.loads(json.dumps(base))
    later["as_of"] = "2026-10-23T23:53:21+05:30"
    later["items"][0]["quote_display"].update(age_s=22.1, cache_age_s=3.6, read="STALE_CACHE")
    tag = http_perf.read_etag("inbox", json.dumps(base).encode())
    assert http_perf.read_etag("inbox", json.dumps(later).encode()) == tag
    for change in (("state", "STALE"), ("ltp", 41.3), ("as_of", "2026-10-23T09:59:50+00:00")):
        moved = json.loads(json.dumps(base))
        moved["items"][0]["quote_display"][change[0]] = change[1]
        assert http_perf.read_etag("inbox", json.dumps(moved).encode()) != tag, change
    nested = json.loads(json.dumps(base))
    nested["items"][0]["as_of"] = "changed"                          # only the TOP-level as_of is the read instant
    assert http_perf.read_etag("inbox", json.dumps(nested).encode()) != tag
