"""T-566 (review 17 Oct): the desk's own /monitor read (view=desk) under 0.4 MB with ~60 pending entry cards.

Root cause: after T-602 left each card's evidence out of view=desk, the body was still 0.43 MB on a copy of the 16 Oct
live inbox (61 entry ideas + 39 watch rows pending, the 9 Oct 14:50 shape): every row carried fields no desk reader
uses: the level-calculation inputs and an evidence copy of entry / stop / targets in payload.detail (~640 B per card),
the server's approval texts `override` / `why` (~430 B), the gate's config stamp and lists of failed / unavailable
check names, a `passed` flag on every check, and the event check's coverage table and its copies of its own detail
text (~1 KB per card; the case file shows its flag / state / detail line). view=desk now leaves them out
(ideas/router.py DESK_LIST_TRIM); the default body and GET /api/ideas/inbox/{event_id} keep them. A contract
test pins every field the desk reads.

Every row and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from ideas.ideas import monitor_shared
from ideas.ideas import read_views
from ideas.tests.test_monitor_links import at, contract
from ideas.tests.test_t566_inbox_diet import gate_record
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

MONITOR = "/api/ideas/monitor"
INBOX = "/api/ideas/inbox"
ENTRY_ROWS, WATCH_ROWS = 61, 39
DASHBOARD = Path(__file__).resolve().parents[2] / "web" / "lib" / "desk-logic"
REACT_DESK = Path(__file__).resolve().parents[2] / "web" / "components" / "desk"
# the scripts that read view=desk queue rows: the shared Desk modules and the React Desk (T-1645: desk-v2.js and
# desk-live-prices.js went with the old Desk; T-3266: desk-view.js and desk-watch.js too, and the Desk page itself reads
# its own prepared view, not view=desk rows)
DESK_READERS = tuple(DASHBOARD / n for n in ("alerts-fx.js",)) + tuple(sorted(REACT_DESK.glob("*.js*")))   # T-3266: the row model is gone


def detail_block(n: int) -> dict:
    """payload.detail with the live shape of an option idea (16 Oct): levels, reasons, the level inputs, the evidence
    copy. SIMULATED values."""
    return {"condition": "at", "cycle": 1, "horizon": "OPTION", "score": None, "stop": 8.0, "targets": [11.0, 12.0, 13.0],
            "underlying_invalidation": 1129.75,
            "reasons": ["SIMULATED below previous-day low 1,115.70",
                        "Stock options are physically settled. Avoid carrying through E-4 (SIMULATED reason text).",
                        "SIMULATED entry at the 5-minute breakout close with a volume surge (IV 29%)"],
            "evidence": {"entry": 10.0, "lot_size": 100, "reward_risk_t1": 0.5, "risk_per_lot": 200.0,
                         "risk_points": 2.0, "stop": 8.0, "targets": [11.0, 12.0, 13.0], "underlying_price": 1115.3},
            "level_inputs": {"at": at("10:00").isoformat(), "atr": 32.8520746348178, "entry": 10.0,
                             "entry_basis": "5-minute breakout close with a volume surge", "entry_rule": "last_5m_high",
                             "expiry": "2026-10-27", "expiry_at": "2026-10-27T15:30:00+05:30", "iv": 0.2871,
                             "min_risk_pct": 12.0, "option_type": "CE", "risk_free_rate": 0.052, "spot": 1115.3,
                             "spot_source": "underlying close at posting", "stop_atr": 0.44, "strike": 1100.0 + n,
                             "target_atr": [0.28, 0.52, 0.76], "tick": 0.05, "version": 1, "years": 0.03019406392694064},
            "short_rule": "SIMULATED short rule"}


def seed_desk(store, entry: int = ENTRY_ROWS, watch: int = WATCH_ROWS) -> tuple[list[str], list[str]]:
    entry_ids, watch_ids = [], []
    for n in range(entry + watch):
        is_watch = n >= entry
        event_id = f"desk{n:04d}"
        sym = f"X26OCT{100 + n}CE"
        payload = {"idea_id": f"idea{n:04d}", "event_type": "WATCHLIST" if is_watch else "IDEA", "kind": "OPTION",
                   "mode": "ALERT", "side": "BUY", "symbol": "X", "price": None if is_watch else 10.0,
                   "contract": contract(sym, 1000 + n), "backtest_gate": gate_record(event_id),
                   "detail": ({"level": 1871.1, "spot": 1881.6, "reasons": ["SIMULATED above previous-day high"]}
                              if is_watch else detail_block(n))}
        store.inbox.accept(event_id=event_id, source="IDEAS", category="WATCHLIST" if is_watch else "OPTION_IDEA",
                           title=f"{'WATCHLIST' if is_watch else 'IDEA'} · {sym} (SIMULATED)",
                           message="SIMULATED option idea: buy above 10.00, stop 8.00, targets 11 / 12 / 13. " * 8,
                           payload=payload, symbol="X", event_at=at("10:00").isoformat())
        (watch_ids if is_watch else entry_ids).append(event_id)
    return entry_ids, watch_ids


def _entry_rows(body: dict) -> list[dict]:
    return body["queue"]["items"] + body["queue"]["blocked"] + body["queue"]["held"]


def joined(body: dict) -> dict:
    """T-2128: the body with body.shared put back into every card, as desk-rows.js joinSharedFacts does (the reader
    contract of ideas/ideas/monitor_shared.py), so field assertions read each card whole."""
    body = copy.deepcopy(body)
    shared = body.pop("shared", None) or {}
    for lane in monitor_shared.QUEUE_LANES:
        for row in body["queue"].get(lane) or []:
            for fact in (shared.get("facts") or {}).values():
                block = row
                for part in fact["path"]:
                    block = block.get(part) if isinstance(block, dict) else None
                if isinstance(block, dict) and fact["key"] not in block:
                    block[fact["key"]] = copy.deepcopy(fact["value"])
            ev = row.get("event_check")
            if isinstance(ev, dict) and isinstance(ev.get("events"), list):
                ev["events"] = [shared["events"][i] for i in ev["events"]]
            if isinstance(row.get("backtest_advisory"), str):   # D-013: a backtest verdict, sent once
                row["backtest_advisory"] = copy.deepcopy(shared["advisories"][row["backtest_advisory"]])
            gate = row.get("risk_gate")   # T-3115: a gate check's words, sent once
            if isinstance(gate, dict) and isinstance(gate.get("checks"), list):
                gate["checks"] = [{**(shared.get("checks") or {}).get(ch["name"], {}), **ch} for ch in gate["checks"]]
    return body


def test_desk_monitor_with_60_pending_cards_is_under_the_budget(realistic):  # noqa: F811
    """Old code: view=desk ~0.43 MB here (live copy of 16 Oct: 0.43 MB); the budget is 0.4 MB."""
    c, store = realistic
    entry_ids, watch_ids = seed_desk(store)
    desk = c.get(MONITOR, params={"view": "desk"})
    assert desk.status_code == 200, desk.text
    body = desk.json()
    assert sorted(r["event_id"] for r in _entry_rows(body)) == sorted(entry_ids)
    assert sorted(r["event_id"] for r in body["queue"]["watch"]) == sorted(watch_ids)
    print(f"T-566 view=desk {len(desk.content)} B")
    assert len(desk.content) < 400_000, len(desk.content)
    trimmed = set(body["detail"]["trimmed"])
    assert trimmed == {f"{w}.{k}" for w, ks in read_views.DESK_LIST_TRIM.items() for k in ks}
    for row in _entry_rows(body) + body["queue"]["watch"]:
        assert not {"level_inputs", "evidence", "short_rule"} & set(row["payload"]["detail"])
        assert not {"override", "why"} & set(row["approval"])
        assert not {"config_source", "hard_failures", "unavailable"} & set(row["risk_gate"])
        assert all("passed" not in ch for ch in row["risk_gate"]["checks"])
        if "event_check" in row:
            assert not {"coverage", "unavailable", "notes", "checklist_item", "symbol"} & set(row["event_check"])
    # nothing is lost: the default body and the case-file detail read keep every trimmed field
    full = {r["event_id"]: r for r in _entry_rows(c.get(MONITOR).json())}
    one = entry_ids[0]
    assert full[one]["payload"]["detail"]["level_inputs"]["strike"] == 1100.0
    item = c.get(f"{INBOX}/{one}", params={"mode": "live"}).json()["item"]
    assert item["payload"]["detail"]["level_inputs"]["strike"] == 1100.0 and item["payload"]["detail"]["evidence"]
    assert "override" in item["approval"]
    assert all("passed" in ch for ch in item["risk_gate"]["checks"])


def test_view_desk_rows_keep_every_field_the_desk_reads(realistic):  # noqa: F811
    """Contract: the fields desk-model / desk-view / desk-format / alerts-fx read from a queue row are all present."""
    c, store = realistic
    entry_ids, watch_ids = seed_desk(store, entry=3, watch=2)
    body = joined(c.get(MONITOR, params={"view": "desk"}).json())
    full = {r["event_id"]: r for r in (_entry_rows(joined(c.get(MONITOR).json())))}
    rows = _entry_rows(body)
    assert len(rows) == 3
    for row in rows:
        old = full[row["event_id"]]
        for k in ("event_id", "status", "category", "event_at", "received_at", "title", "symbol", "segment", "test",
                  "contract_state", "reward_risk", "rr_used", "rr_basis", "decided_at", "decision_note", "provenance"):
            assert k in row and row[k] == old[k], k
        assert "decision_snapshot" not in row                            # T-3153: no desk reader (guarded below)
        assert row.get("blocked_by") == old.get("blocked_by")            # present only on a blocked card
        pay = row["payload"]
        for k in ("event_type", "symbol", "price", "side", "kind", "mode", "idea_id", "contract", "backtest_gate"):
            assert pay[k] == old["payload"][k], k                       # levelsOfItem, ideaSideOf, held gate
        for k in ("tradingsymbol", "lot_size", "display_name", "label", "expiry", "option_type", "strike", "exchange",
                  "instrument_token", "underlying"):
            assert k in pay["contract"], k                               # displayName, lotOf, the live-price key
        for k in ("stop", "targets", "reasons", "horizon", "condition", "underlying_invalidation", "score", "cycle"):
            assert pay["detail"][k] == old["payload"]["detail"][k], k    # ticket levels, basis line, horizon, entry line
        gate = row["risk_gate"]
        for k in ("verdict", "reasons", "checks"):
            assert k in gate, k                                          # gateVerdict, BLOCK reason, rulesFromItems
        assert [ch["name"] for ch in gate["checks"]] == [ch["name"] for ch in old["risk_gate"]["checks"]]
        for ch, was in zip(gate["checks"], old["risk_gate"]["checks"]):
            for k in ("name", "status", "label", "value", "limit", "unit", "reason", "basis", "basis_label",
                      "non_blocking"):
                assert ch.get(k) == was.get(k), (ch["name"], k)          # step 3 lines, CHASE limit, last entry time
        assert row["approval"]["state"] == old["approval"]["state"]
        assert row["approval"]["never"] == old["approval"]["never"]      # isNotice
        assert row["liquidity"] == old["liquidity"]                      # premiumFacts, liquidityFacts
        assert row["vix"] == old["vix"]                                  # the India VIX line
        for k in ("flag", "state", "detail", "information_only", "gate", "window", "events"):
            assert row["event_check"][k] == old["event_check"][k], k     # the Events line
        # T-2128: the shared VIX / limits / events read back equal the case-file detail read, which carries them whole
        item = c.get(f"{INBOX}/{row['event_id']}", params={"mode": "live"}).json()["item"]
        assert row["vix"] == item["vix"] and row["vix"]["state"]
        assert row["liquidity"]["limits"] == item["liquidity"]["limits"]
        assert row["event_check"]["events"] == item["event_check"]["events"]
    for row in body["queue"]["watch"]:
        assert {"event_id", "category", "event_at", "symbol", "message", "payload", "risk_gate"} <= set(row)
        assert row["payload"]["detail"]["level"] == 1871.1 and row["payload"]["event_type"] == "WATCHLIST"


def test_no_desk_reader_uses_a_trimmed_field():
    """If a desk script starts reading a trimmed field, this fails: take it out of DESK_LIST_TRIM first."""
    patterns = [r"\blevel_inputs\b", r"\bshort_rule\b", r"detail\??\.evidence\b", r"approval\??\.(override|why)\b",
                r"\bconfig_source\b", r"\bhard_failures\b", r"risk_gate\??\.unavailable\b", r"\.passed\b",
                r"\bchecklist_item\b", r"(event_check|\bev)\??\.(coverage|unavailable|notes|symbol)\b",
                r"\bmin_override_chars\b", r"risk_gate\??\.event_type\b",   # T-3115
                r"\bdecision_snapshot\b",   # T-3153
                r"\[['\"](level_inputs|short_rule|override|why|config_source|hard_failures|passed)['\"]\]"]
    for name in DESK_READERS:
        text = name.read_text(encoding="utf-8")
        for pattern in patterns:
            hit = re.search(pattern, text)
            assert hit is None, f"{name.name} reads {hit.group(0)!r}"
    assert set(read_views.DESK_LIST_TRIM) == {"row", "payload.detail", "approval", "risk_gate", "risk_gate.checks",
                                                 "event_check"}


def test_desk_trim_is_a_copy_and_leaves_other_fields_alone():
    row = {"event_id": "e1", "message": "m", "payload": {"price": 1.0, "detail": {"stop": 1, "level_inputs": {"a": 1}}},
           "approval": {"state": "OK", "never": [], "override": ["y"]},
           "risk_gate": {"verdict": "PASS", "reasons": [], "unavailable": [], "hard_failures": [], "config_source": {},
                         "checks": [{"name": "c", "status": "PASS", "passed": True, "limit": 2}]}}
    before = json.dumps(row, sort_keys=True)
    out = read_views.desk_trim(row)
    assert json.dumps(row, sort_keys=True) == before                     # the shared default body is untouched
    assert out == {"event_id": "e1", "message": "m", "payload": {"price": 1.0, "detail": {"stop": 1}},
                   "approval": {"state": "OK", "never": []},
                   "risk_gate": {"verdict": "PASS", "reasons": [], "checks": [{"name": "c", "status": "PASS", "limit": 2}]}}
    assert read_views.desk_trim({"event_id": "e2"}) == {"event_id": "e2"}
    ev = {"flag": None, "state": "OK", "detail": "d", "coverage": [], "unavailable": [], "notes": [], "checklist_item": {}}
    assert read_views.desk_trim({"event_check": ev})["event_check"] == {"flag": None, "state": "OK", "detail": "d"}


# T-3115: a real day reaches about 184 open idea alerts (T-3092 lists every one). Stated budgets for that day, 60 cards plus
# 180 alerts: view=desk under 450,000 B (the 400,000 B of the 60-card body plus 120 more alerts, about 330 B each, measured
# 437,467 B); view=alerts, the rail's poll on every page, under 100,000 B (measured 91,151 B).
OPEN_ALERTS, DESK_180_BUDGET, ALERTS_180_BUDGET = 180, 450_000, 100_000


def _idea_alerts(body: dict) -> list[dict]:
    return [a for a in body["alerts"] if a.get("idea_id")]


def test_180_open_idea_alerts_stay_under_their_budgets(realistic):  # noqa: F811
    c, store = realistic
    entry_ids, _ = seed_desk(store)
    for n in range(OPEN_ALERTS - len(entry_ids)):   # the day's other ideas: card gone, alert still open
        event_id = f"gone{n:04d}"
        sym = f"Y26OCT{100 + n}CE"
        store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"IDEA · {sym} (SIMULATED)",
                           message="SIMULATED", symbol="Y", event_at=at("10:00").isoformat(),
                           payload={"idea_id": event_id, "event_type": "IDEA", "kind": "OPTION", "mode": "ALERT",
                                    "side": "BUY", "symbol": "Y", "price": 10.0, "contract": contract(sym, 5000 + n),
                                    "detail": {"stop": 8.0, "targets": [11.0]}})
        store.inbox.lapse(event_id, "SIMULATED: past its window")
    desk = c.get(MONITOR, params={"view": "desk"})
    assert len(_idea_alerts(desk.json())) == OPEN_ALERTS
    print(f"T-3115 180 alerts: view=desk {len(desk.content)} B")
    assert len(desk.content) < DESK_180_BUDGET, len(desk.content)
    rail = c.get(MONITOR, params={"view": "alerts"})
    assert len(_idea_alerts(rail.json())) == OPEN_ALERTS
    print(f"T-3115 180 alerts: view=alerts {len(rail.content)} B")
    assert len(rail.content) < ALERTS_180_BUDGET, len(rail.content)


def test_an_idea_alert_row_keeps_what_its_readers_use_and_no_stored_copy(realistic):  # noqa: F811
    """T-3115. Old: every idea row carried alert_detail and the service's bookkeeping, about 1.15 KB a row."""
    c, store = realistic
    seed_desk(store, entry=2, watch=0)
    rows = _idea_alerts(c.get(MONITOR).json())
    assert len(rows) == 2
    for row in rows:
        assert {"event_id", "event_type", "event_at", "alert_key", "idea_id", "tradingsymbol", "verification", "tier",
                "card"} <= set(row)
        assert not {"alert_detail", "alert_id", "fire_no", "data_as_of", "data_age_s", "data_source", "expires_at", "acked",
                    "alert_state", "status", "kind", "segment", "position_id", "fired_at", "title", "category"} & set(row)
        assert row["verification"]["text"]            # stamped from the stored detail before it left the row
    for view in ("desk", "alerts"):                   # the rail reads either: its levels and focus need the card
        alerts = _idea_alerts(c.get(MONITOR, params={"view": view}).json())
        assert {a["alert_key"] for a in alerts} == {a["alert_key"] for a in rows}
        assert all(a["card"]["event_id"] for a in alerts)


def test_another_alert_row_keeps_its_detail():
    """T-3115: serviceAlertText reads alert_detail of a service kind (SIGNAL_INVALIDATED, LIQUIDITY_*, MONITORING_FAILED)."""
    from ideas.alerts import feed
    row = {"status": "ALERT_ONLY", "kind": "MONITORING_FAILED", "event_id": "m", "alert_detail": {"causes": ["PASS_FAILED"]}}
    assert feed.trim_idea_rows([row]) == [row]


def test_a_gate_checks_words_are_sent_once_and_a_check_keeps_its_own():
    """T-3115: the module rule of monitor_shared for label / unit."""
    def check(name, **more):
        return {"name": name, "status": "PASS", **more}
    words = {"label": "Bid-ask spread", "unit": "percent"}
    body = {"queue": {"items": [{"risk_gate": {"checks": [check("spread", **words)]}},
                                {"risk_gate": {"checks": [check("spread", **words)]}},
                                {"risk_gate": {"checks": [check("spread", label="Own words", unit="percent")]}},
                                {"risk_gate": {"checks": [check("spread", label="Bid-ask spread")]}}]}}
    out = monitor_shared.share(copy.deepcopy(body))
    assert out["shared"]["checks"] == {"spread": words}
    rows = [r["risk_gate"]["checks"][0] for r in out["queue"]["items"]]
    assert rows[0] == check("spread")
    assert rows[2] == check("spread", label="Own words")
    assert rows[3] == check("spread", unit=None)      # had no unit: never borrows one
    back = joined(out)["queue"]["items"]
    assert back[0]["risk_gate"]["checks"][0] == check("spread", **words)
    assert back[2]["risk_gate"]["checks"][0] == check("spread", label="Own words", unit="percent")
