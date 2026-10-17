"""T-927 (17 Oct, coordinator): the desk's idea list, GET /api/orchestrator/ideas?mode=live&limit=400&notified_only=true.

Root cause: measured live 17 Oct at 2.2 s and up to 1.08 MB. With notified_only the handler read the newest 5000 ideas
with their events, filtered them in Python and only then applied the limit; 79% of the body was the events arrays
(every event's detail and notification text). Now the notified filter is part of the SQL query (store.ideas
notified_only: LIMIT / OFFSET count notified ideas only) and the notified list carries the event fields the desk
readers use (router.desk_events: id, type, time, price; the opening event's detail; an APPROACHING event's level /
spot / distance_atr). The same list with events=full keeps every event's detail and text.

Every idea, event and price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings

URL = "/api/orchestrator/ideas"
DAY = date(2026, 10, 16)
NOTIFIED, SILENT = 400, 120
BUDGET = 800_000   # bytes for 400 notified ideas with six events each (old shape here: 1.86 MB, now ~0.74 MB)


def detail(n: int, kind: str) -> dict:
    """An event detail with the live shape of 16 Oct (levels, reasons, evidence, the level inputs, a gate record)."""
    base = {"stop": 8.0, "targets": [11.0, 12.0, 13.0], "condition": "at", "cycle": 1, "horizon": "OPTION",
            "reasons": [f"SIMULATED reason {k} for idea {n}: above the previous-day high with a volume surge" for k in range(3)],
            "evidence": {"entry": 10.0, "lot_size": 100, "reward_risk_t1": 0.5, "risk_per_lot": 200.0,
                         "risk_points": 2.0, "stop": 8.0, "targets": [11.0, 12.0, 13.0], "underlying_price": 1115.3},
            "level_inputs": {"atr": 32.85, "entry": 10.0, "entry_rule": "last_5m_high", "iv": 0.2871, "spot": 1115.3,
                             "stop_atr": 0.44, "strike": 1100.0 + n, "target_atr": [0.28, 0.52, 0.76], "tick": 0.05},
            "backtest_gate": {"mode": "shadow", "verdict": "PASS", "reasons": ["SIMULATED gate record"] * 4,
                              "family": "STAGED_BREAKOUT", "layers": {"MODELLED|5minute": {"n": 40, "t1_rate": 0.4}}}}
    if kind == "APPROACHING":
        base.update(level=1120.0, spot=1116.5, distance_atr=0.11)
    return base


def seed(db) -> tuple[list[str], list[str]]:
    store = IdeaStore(db, "LIVE")
    store.initialize()
    notified, silent = [], []
    start = datetime.combine(DAY, datetime.min.time(), IST) + timedelta(hours=9, minutes=20)
    with store.connect() as conn:
        for n in range(NOTIFIED + SILENT):
            idea_id = f"idea{n:04d}"
            quiet = n >= NOTIFIED                  # the newest ideas are the silent ones (they used to fill the 5000)
            at = start + timedelta(seconds=30 * n)
            types = ["IDEA", "APPROACHING", "ACTIVATED", "STOP_TRAILED", "STOP_TRAILED", "TARGET_1_HIT"]
            ids = [f"{idea_id}-e{k}" for k in range(len(types))]
            contract = {"tradingsymbol": f"X26OCT{1100 + n}CE", "instrument_token": 9000 + n, "underlying": "X",
                        "expiry": "2026-10-27", "strike": 1100.0 + n, "option_type": "CE", "lot_size": 100,
                        "exchange": "NFO", "label": f"X 27 OCT {1100 + n} CE", "name": "X"}
            payload = {"idea_id": idea_id, "kind": "OPTION", "symbol": "X", "side": "BUY", "family": "STAGED_BREAKOUT",
                       "horizon": "OPTION", "entry": 10.0, "entry_at": at.isoformat(), "stop": 8.0,
                       "targets": [11.0, 12.0, 13.0], "reasons": ["SIMULATED"], "opened_session": DAY.isoformat(),
                       "contract": contract, "status": "ACTIVE", "notify": not quiet,
                       "silent_events": ids if quiet else ids[3:]}
            conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                         " entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (idea_id, "LIVE", "OPTION", "X", "BUY", "STAGED_BREAKOUT", "OPTION", "ACTIVE", DAY.isoformat(),
                          at.isoformat(), at.isoformat(), json.dumps(payload)))
            for k, (event_id, kind) in enumerate(zip(ids, types)):
                conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                             " VALUES (?,?,?,?,?,?,?,?)",
                             (event_id, idea_id, "LIVE", kind, (at + timedelta(minutes=k)).isoformat(), 10.0 + k * 0.1,
                              json.dumps(detail(n, kind)), f"SIMULATED {kind} notification text for {idea_id}. " * 6))
            (silent if quiet else notified).append(idea_id)
    return notified, silent


def test_the_notified_filter_runs_in_the_query_before_the_limit(tmp_path, monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    notified, silent = seed(db)
    store = IdeaStore(db, "LIVE")
    got = store.ideas(limit=50, notified_only=True, events="none")     # old code: no such filter (TypeError)
    assert [i["idea_id"] for i in got] == list(reversed(notified))[:50]
    assert [i["idea_id"] for i in store.ideas(limit=10, offset=50, notified_only=True, events="none")] == \
        list(reversed(notified))[50:60]
    calls = []
    real = IdeaStore.ideas

    def spy(self, *a, **k):
        calls.append(k)
        return real(self, *a, **k)
    monkeypatch.setattr(IdeaStore, "ideas", spy)
    with TestClient(create_app(make_settings(db, insight=False))) as client:
        body = client.get(URL, params={"mode": "live", "limit": 50, "notified_only": "true"}).json()
    assert [i["idea_id"] for i in body["items"]] == list(reversed(notified))[:50]   # the silent newest are skipped
    reads = [k for k in calls if k.get("notified_only")]
    assert reads and all(k["limit"] == 50 for k in reads), calls        # old code: limit=5000, filtered afterwards


def test_the_desk_idea_list_is_desk_sized_and_keeps_every_field_the_desk_reads(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    notified, _ = seed(db)
    with TestClient(create_app(make_settings(db, insight=False))) as client:
        desk = client.get(URL, params={"mode": "live", "limit": 400, "notified_only": "true"})
        full = [i for offset in (0, 500) for i in client.get(URL, params={"mode": "live", "limit": 500,
                                                                            "offset": offset}).json()["items"]]
        wide = client.get(URL, params={"mode": "live", "limit": 5, "notified_only": "true", "events": "full"}).json()
    assert desk.status_code == 200, desk.text
    body = desk.json()
    print(f"T-927 /ideas desk list {len(desk.content)} B for {len(body['items'])} ideas")
    assert len(body["items"]) == NOTIFIED
    assert len(desk.content) < BUDGET, len(desk.content)                # old code: 1.86 MB here
    by_id = {i["idea_id"]: i for i in full}   # the list without notified_only: its shape is unchanged
    assert len(by_id) == NOTIFIED + SILENT
    for idea in body["items"]:
        ref = by_id[idea["idea_id"]]
        for key in set(ref) - {"events"}:                                # every idea-level field is kept as it was
            assert idea[key] == ref[key], (idea["idea_id"], key)
        assert [(e["event_id"], e["type"], e["at"], e["price"]) for e in idea["events"]] == \
            [(e["event_id"], e["type"], e["at"], e["price"]) for e in ref["events"]]
        opening = ref["events"][0]["detail"]                                 # desk-format / ideas-view read these
        assert idea["events"][0]["detail"] == {k: opening[k] for k in ("stop", "targets", "reasons")}
        approach = next(e for e in idea["events"] if e["type"] == "APPROACHING")
        assert approach["detail"] == {"level": 1120.0, "spot": 1116.5, "distance_atr": 0.11}   # desk-model lastApproach
        assert all("message" not in e for e in idea["events"])
        assert idea["approval"] == ref["approval"] and idea["contract_state"] == ref["contract_state"]
    # events=full on the same list keeps every event's detail and text
    assert [i["idea_id"] for i in wide["items"]] == list(reversed(notified))[:5]
    assert all(e.get("detail") and e.get("message") for i in wide["items"] for e in i["events"])
