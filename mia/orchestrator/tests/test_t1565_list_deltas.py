"""T-1565: the Desk's list reads (ideas, inbox, session outcomes) answer deltas against a cursor.

Root cause (data-architecture review 24 Oct 2026, step 5): after every idea or inbox change each screen re-read the whole
0.8-1 MB list, although a change touches a few rows. Now every 200 of these reads names its cursor (X-Delta-Cursor), a
read with `since=<cursor>` gets only the changed rows, the ids that left and the new row order, an unknown cursor gets the
whole body (the client reloads in full), and the browser's merge (desk-poll.js mergeDelta, run here through node) of the
previous body with the delta equals the full read.

Every row is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import http_perf
from orchestrator.tests.test_t566_inbox_diet import client, seed  # noqa: F401  (fixture)

INBOX = "/api/orchestrator/inbox"
DESK_POLL = Path(__file__).resolve().parents[2] / "web" / "lib" / "desk-logic" / "desk-poll.js"
NODE = shutil.which("node") or ("/opt/node/bin/node" if Path("/opt/node/bin/node").exists() else None)


def js_merge(previous: dict, answer: dict) -> dict:
    """The browser's merge, exactly: desk-poll.js mergeDelta(previous, answer)."""
    if NODE is None:
        pytest.skip("node is not installed here (the release gate has it)")
    script = ("const p=require(process.argv[1]);let s='';process.stdin.on('data',c=>s+=c).on('end',()=>{"
              "const a=JSON.parse(s);process.stdout.write(JSON.stringify(p.mergeDelta(a.previous,a.answer)));});")
    out = subprocess.run([NODE, "-e", script, str(DESK_POLL)], input=json.dumps({"previous": previous, "answer": answer}),
                         capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


def without_instant(body: dict) -> dict:
    """What a delta promises to reproduce: everything but the read-instant fields the ETag also leaves out."""
    return json.loads(http_perf._canonical(body))


def rows_app(rows: list[dict], extra: dict) -> TestClient:
    """A list read with the real middleware in front: GET /list -> {as_of, items, **extra}."""
    app = FastAPI()

    @app.get("/api/list")
    def read(limit: int = 100):
        extra["n"] = extra.get("n", 0) + 1
        return {"as_of": f"t{extra['n']}", "count": len(rows), "items": rows[:limit]}
    return TestClient(http_perf.JsonETag(app, versioned={"/api/list": "list"}, deltas={"/api/list": "id"}))


def test_a_read_since_its_cursor_gets_only_the_changed_rows_and_merges_to_the_full_read():
    """Old code: `since` was ignored and every read was the whole list (no X-Delta-Cursor)."""
    rows = [{"id": f"r{n}", "status": "PENDING", "quote_display": {"ltp": 10 + n, "age_s": 1.0}} for n in range(50)]
    c = rows_app(rows, {})
    first = c.get("/api/list", params={"limit": 40})
    cursor = first.headers["x-delta-cursor"]
    assert cursor and first.headers["etag"] == f'"{cursor}"'
    rows[3]["status"] = "LAPSED"                                        # a changed row
    rows[7]["quote_display"]["age_s"] = 9.0                             # an age alone is no change (the ETag rule)
    rows.insert(0, {"id": "new", "status": "PENDING"})                  # a new row pushes r39 out of the first 40
    answer = c.get("/api/list", params={"limit": 40, "since": cursor})
    body = answer.json()
    assert answer.status_code == 200 and "delta" in body and "items" not in body
    d = body["delta"]
    assert d["base"] == cursor and d["cursor"] == answer.headers["x-delta-cursor"] != cursor
    assert sorted(r["id"] for r in d["changed"]) == ["new", "r3"]
    assert d["removed"] == ["r39"] and d["order"][0] == "new" and len(d["order"]) == 40
    assert len(answer.content) < len(first.content) / 5
    full = c.get("/api/list", params={"limit": 40}).json()
    assert without_instant(js_merge(first.json(), body)) == without_instant(full)
    assert answer.headers["etag"] == c.get("/api/list", params={"limit": 40}).headers["etag"]   # one tag, either shape


def test_an_unknown_cursor_gets_the_whole_body_and_an_unchanged_one_a_304():
    rows = [{"id": f"r{n}", "v": n} for n in range(5)]
    c = rows_app(rows, {})
    first = c.get("/api/list")
    lost = c.get("/api/list", params={"since": "list-deadbeef"})            # a restart / an expired cursor
    assert lost.status_code == 200 and "delta" not in lost.json() and len(lost.json()["items"]) == 5
    same = c.get("/api/list", params={"since": first.headers["x-delta-cursor"]}, headers={"If-None-Match": first.headers["etag"]})
    assert same.status_code == 304 and same.content == b""


def test_duplicate_or_missing_row_ids_never_offer_a_delta():
    c = rows_app([{"id": "a"}, {"id": "a"}], {})
    assert "x-delta-cursor" not in c.get("/api/list").headers
    c = rows_app([{"id": "a"}, {"other": 1}], {})
    assert "x-delta-cursor" not in c.get("/api/list").headers


def test_the_cursor_survives_a_few_changes():
    rows = [{"id": f"r{n}", "v": 0} for n in range(4)]
    c = rows_app(rows, {})
    cursor = c.get("/api/list").headers["x-delta-cursor"]
    for n in range(http_perf.DELTA_KEEP - 1):                          # other tabs / reads moved the list on
        rows[n % 4]["v"] += 1
        c.get("/api/list")
    d = c.get("/api/list", params={"since": cursor}).json()["delta"]
    assert d["base"] == cursor and {r["id"] for r in d["changed"]} == {"r0", "r1", "r2", "r3"}


def test_the_live_inbox_list_answers_a_delta_after_a_write(client):  # noqa: F811
    c, store = client
    seed(store, lapsed=6, pending=4)
    params = {"mode": "live", "limit": 200}
    first = c.get(INBOX, params=params)
    cursor = first.headers["x-delta-cursor"]
    store.inbox.lapse("sim0007", "SIMULATED lapse")                    # a committed write
    c.app.state.decision_events.change("inbox_changed", ["sim0007"])   # the app's own store announces it (perf sweep)
    answer = c.get(INBOX, params={**params, "since": cursor})
    d = answer.json()["delta"]
    assert d["id"] == "event_id" and [r["event_id"] for r in d["changed"]] == ["sim0007"] and d["removed"] == []
    full = c.get(INBOX, params=params).json()
    assert without_instant(js_merge(first.json(), answer.json())) == without_instant(full)
    assert {"counts", "pending_by_segment", "mode"} <= set(answer.json())   # the top-level fields come whole


def test_the_three_list_reads_are_delta_reads():
    assert http_perf.DELTA_READS == {"/api/orchestrator/ideas": "idea_id", "/api/orchestrator/inbox": "event_id",
                                     "/api/orchestrator/session-outcomes": "idea_id"}
    assert set(http_perf.DELTA_READS) <= set(http_perf.VERSIONED_READS)
    assert http_perf.split_since(b"mode=live&since=abc&limit=4") == (b"mode=live&limit=4", "abc")


def test_one_canonical_pass_gives_the_same_etag_and_row_hashes_as_hashing_each_separately():
    """T-1515 (gate aaab946c, /inbox p95 536 ms): the read ETag and the row hashes each serialised every row (two full
    canonical passes over a 0.8 MB body). Now one pass; the ETag and every row hash are byte for byte the old ones,
    so a browser's kept ETag and delta cursor stay valid across the release."""
    import hashlib
    rows = [{"event_id": f"e{n}", "status": "PENDING", "zeta": [n, {"b": 1, "a": "ü"}], "as_of": "kept in a row",
             "quote_display": {"ltp": 10.5 + n, "age_s": n, "cache_age_s": 2, "read": "HIT", "state": "FRESH"}}
            for n in range(30)]
    body = json.dumps({"mode": "LIVE", "as_of": "2026-10-24T10:00:00+05:30", "items": rows, "counts": {"B": 1, "A": 2},
                       "quote_display": {"age_s": 3, "ltp": 1}}).encode("utf-8")
    etag, parsed, index = http_perf._read_answer("inbox", body, "event_id")
    old = json.loads(body)
    assert etag == f'"inbox-{hashlib.blake2b(http_perf._canonical(old), digest_size=12).hexdigest()}"'
    assert index["order"] == [r["event_id"] for r in rows] and parsed == old
    assert index["hashes"] == {r["event_id"]: hashlib.blake2b(http_perf._canonical(r, False), digest_size=12).hexdigest()
                               for r in rows}


def test_json_body_writes_the_bytes_fastapi_writes():
    """T-1515: json_body skips jsonable_encoder for a plain-JSON body (~25 ms on the inbox) with the same bytes, and
    still encodes what json cannot write as is."""
    from datetime import datetime, timezone

    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    plain = {"items": [{"a": 1.5, "b": None, "c": [True, "ü", (1, 2)], 3: "int key"}], "text": "x y"}
    assert http_perf.json_body(plain).body == JSONResponse(jsonable_encoder(plain)).body
    rich = {"at": datetime(2026, 10, 24, tzinfo=timezone.utc), "tags": {"a"}}
    assert http_perf.json_body(rich).body == JSONResponse(jsonable_encoder(rich)).body
    with pytest.raises(ValueError):
        http_perf.json_body({"x": float("nan")})
