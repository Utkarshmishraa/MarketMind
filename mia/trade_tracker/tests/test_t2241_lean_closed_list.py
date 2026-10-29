"""T-2241: the Trades page's closed-trades read is a lean list (`view=list`: each leg's list facts, the review as its
checks' id / status, each check label once), the whole leg (execution facts, fills, full review) is the per-trade read
GET /api/tracker/personal/trades/{id}, and both answer 304 to an unchanged re-read (ETag). Live 29 Oct: 140 legs were
1.14 MB / 87 KB gzip, re-read every 30 s in session.

Fail on the code before T-2241: `view=list` was ignored (whole legs, ~8 KB each here, execution included), there was no
per-trade route (404) and no ETag (a re-read with If-None-Match was a 200 with the whole body)."""
from __future__ import annotations

import asyncio
import json
from datetime import date

from fastapi.testclient import TestClient

from trade_tracker.personal_trades import LIST_FIELDS
from trade_tracker.tests.test_t977_order_history import DAY, _store_leg, ist, world  # noqa: F401 (fixture)

# a list row (one leg, its review checks as id / status) stays under this; the whole leg was ~8 KB
ROW_BUDGET_BYTES = 1000
# the fields the Trades list, its chips, the closed summary, the KPIs, the quick view and Performance read on a closed
# row (mia/web/components/personal: rowView, rowChip, matchesFilter, closedSummary, rBuckets, ruleAdherence, quickContract)
SCREEN_FIELDS = {"id", "tradingsymbol", "name", "kind", "underlying", "side", "product", "entry_at", "exit_at",
                 "option_type", "expiry", "strike", "exchange", "r_multiple", "r_net", "stop", "net_since_entry",
                 "gross_since_entry", "gross_since_entry_reason", "charges_since_entry_reason", "review", "rev"}
DETAIL_ONLY = {"execution", "fills", "levels_at_entry", "costs", "charges_since_entry_parts", "exit_slip"}


def _recorded(world):  # noqa: F811
    repo, fake, recorder, tracker = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    fake.after_close = True
    asyncio.run(recorder.poll_once(ist("16:05:00")))
    _store_leg(tracker)
    return repo, tracker


def test_list_view_sends_the_list_facts_under_a_per_row_budget(world):  # noqa: F811
    _, tracker = _recorded(world)
    full = tracker.closed_trades(DAY, DAY)
    lean = tracker.closed_trades(DAY, DAY, "list")
    [row] = lean["items"]
    assert lean["view"] == "list" and row["view"] == "list"
    assert SCREEN_FIELDS <= set(row) and not DETAIL_ONLY & set(row)
    assert set(row) == set(LIST_FIELDS) | {"review", "view"}
    assert all(set(c) == {"id", "status"} for c in row["review"]["checks"])
    assert row["review"]["verdict"] == full["items"][0]["review"]["verdict"]
    assert lean["check_labels"] == {c["id"]: c["label"] for c in full["items"][0]["review"]["checks"]}
    assert len(json.dumps(row)) <= ROW_BUDGET_BYTES < len(json.dumps(full["items"][0]))
    assert lean["execution_summary"] == full["execution_summary"]   # the range's exit-wait line stays on the list
    for k in SCREEN_FIELDS - {"review"}:
        assert row[k] == full["items"][0][k], k


def test_detail_read_is_the_whole_leg_with_its_execution_facts(world):  # noqa: F811
    _, tracker = _recorded(world)
    full = tracker.closed_trades(DAY, DAY)["items"][0]
    body = tracker.closed_trade("iex")
    assert body["item"] == full and body["item"]["execution"]["status"] == "AVAILABLE"
    assert body["item"]["rev"] == tracker.closed_trades(DAY, DAY, "list")["items"][0]["rev"]
    assert tracker.closed_trade("nope") is None


def test_unchanged_reads_answer_304(world, monkeypatch):  # noqa: F811
    repo, _ = _recorded(world)
    for name in ("SERVER_API_BASE_URL", "ORCHESTRATOR_API_BASE_URL", "SIGNAL_ENGINE_URL"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    from trade_tracker.api import create_app
    client = TestClient(create_app(repo))   # no lifespan: no worker writes between the reads
    url = "/api/tracker/personal/trades?from=2026-10-16&to=2026-10-16&view=list"
    first = client.get(url)
    assert first.status_code == 200 and first.headers["etag"] and first.json()["items"][0]["view"] == "list"
    again = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == first.headers["etag"]
    assert client.get(url, headers={"If-None-Match": '"trades-list-other"'}).status_code == 200
    one = client.get("/api/tracker/personal/trades/iex")
    assert one.status_code == 200 and one.json()["item"]["execution"]["status"] == "AVAILABLE"
    assert client.get("/api/tracker/personal/trades/iex", headers={"If-None-Match": one.headers["etag"]}).status_code == 304
    assert client.get("/api/tracker/personal/trades/nope").status_code == 404
    # the default (server-side readers: risk budget, day review, traded-contracts archive) stays the whole leg
    whole = client.get("/api/tracker/personal/trades?from=2026-10-16&to=2026-10-16").json()
    assert whole["items"][0]["execution"]["status"] == "AVAILABLE"
    assert client.get("/api/tracker/personal/trades?from=2026-10-16&to=2026-10-16&view=x").status_code == 422
    assert date.fromisoformat(whole["from"]) == DAY


def test_unchanged_store_is_not_rebuilt_and_a_write_rebuilds(world, monkeypatch):  # noqa: F811
    """The repeat read of the closed list (30 s poll) answers from the kept bytes while the closed-trades store is
    unchanged; any write to it (an event row here) rebuilds. Fails on the code that rebuilt on every read."""
    repo, tracker = _recorded(world)
    builds = []
    real = tracker._closed_trades
    monkeypatch.setattr(tracker, "_closed_trades", lambda s, e: builds.append(1) or real(s, e))
    first = tracker.closed_trades_wire(DAY, DAY, "list")
    again = tracker.closed_trades_wire(DAY, DAY, "list")
    assert again == first and len(builds) == 1
    tracker.closed_trades_wire(DAY, DAY, "full")
    assert len(builds) == 2   # another view is its own entry
    with repo.connect() as conn:
        conn.execute("INSERT INTO personal_events (event_id, position_id, type, at, payload) VALUES (?,?,?,?,?)",
                     ("e-t2241", "iex", "NOTE", "2026-10-16T10:00:00+05:30", json.dumps({"event_type": "NOTE"})))
    tracker.closed_trades_wire(DAY, DAY, "list")
    assert len(builds) == 3
