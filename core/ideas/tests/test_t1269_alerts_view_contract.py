"""T-1269 contract: GET /api/ideas/monitor?view=alerts carries the ROWS the app shell's global alerts evaluate.

Codex found (22 Oct) that the T-1267 view=alerts body held only counts and ids, while the shell's evaluate() /
criticalAlertKeys() / bannerItems() (core/web/components/alerts-global/model.js, through the Desk's alerts-fx.js classify,
plan, newIdeaIds, newIdeaSound) read alert, derived, position and queue ROWS. Old code: `alerts` was a summary object,
`active` and `alerts_derived` were missing, `queue.items` was a list of ids. Now: the full body's key names, rows trimmed to
the fields the shell reads. The full view is unchanged. Every row here is SIMULATED."""
from __future__ import annotations

import copy
import json

from ideas.ideas import read_views

FULL = {
    "mode": "LIVE", "as_of": "2026-10-22T04:40:00+00:00",
    "alerts": [{"event_id": "e1", "alert_key": "e1", "alert_id": 7, "category": "PERSONAL_TRADE", "status": "ALERT_ONLY",
                "event_at": "2026-10-22T10:05:00+05:30", "title": "STOP_HIT · X", "symbol": "NIFTY", "segment": "FNO",
                "event_type": "STOP_HIT", "position_id": "p1", "idea_id": None, "tradingsymbol": "NIFTY26OCT22800PE",
                "name": "NIFTY 22800 PE", "tier": "critical", "held_idea": True, "data_age_seconds": 2.0}],
    "alerts_derived": [{"alert_key": "d:p1:STALE", "kind": "QUOTE_STALE", "position_id": "p1", "title": "NIFTY 22800 PE",
                        "tradingsymbol": "NIFTY26OCT22800PE", "detail": {"quote_age_seconds": 400, "level": None,
                                                                          "evidence": {"big": "x" * 500}}}],
    "active": [{"key": "p1", "position_id": "p1", "name": "NIFTY 22800 PE", "tradingsymbol": "NIFTY26OCT22800PE",
                "ltp": 101.5, "avg_price": 110.0, "side": "BUY", "stop": 95.0, "current_stop": 99.0, "targets": [130.0],
                "closing": False, "quote_stale": True, "quote_age_seconds": 400, "pnl": -8.5, "risk_now": {"stop": 99.0},
                "link": {"link_id": "l1", "idea_id": "i1", "basis": "AUTO"}, "idea": {"big": "x" * 500},
                "evidence": {"version": 1, "state": "SUPPORTED", "reason": "matches the alert", "association": "INFERRED",
                             "idea_id": "i1", "checks": {"direction": True}, "inputs_hash": "h" * 64},
                "hint": {"idea_ids": ["i1"], "note": "x" * 200},
                "alerts": [{"type": "STOP_TRAILED", "at": "2026-10-22T09:50:00+05:30",
                            "detail": {"previous_stop": 95.0, "new_stop": 99.0, "note": "x" * 200}},
                           {"type": "TARGET_1_HIT", "at": "2026-10-22T09:40:00+05:30"}]}],
    "closed_today": {"count": 1, "items": [{"key": "p0", "pnl": 120.0}]},
    "queue": {"items": [{"event_id": "q1", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "test": False,
                         "payload": {"event_type": "IDEA", "side": "BUY", "underlying": "NIFTY", "detail": {"big": "x"},
                                     "contract": {"tradingsymbol": "NIFTY26OCT22900CE", "option_type": "CE",
                                                  "underlying": "NIFTY", "lot_size": 65}},
                         "risk_gate": {"verdict": "PASS", "checks": [{"name": "x"}]},
                         "liquidity": {"verdict": "OK", "spread_pct": 1.2}}],
              "blocked": [{"event_id": "b1"}], "held": [], "watch": [{"event_id": "w1"}],
              "counts": {"blocked": 1}},
    "alerts_policy": {"enabled": True, "quiet_from": "2026-10-22T09:15:00+05:30", "quiet_until": "2026-10-22T09:20:00+05:30"},
    "alert_stats": {"flood": True, "fired_today": 40},
    "counts": {"active": 1}, "config": {"x": 1}, "waiting": [{"key": "l2"}],
}


def test_alerts_view_carries_the_rows_the_shell_evaluates():
    view = read_views.alerts_view(copy.deepcopy(FULL))
    assert set(view) == {"mode", "as_of", "view", "alerts", "alerts_derived", "active", "queue", "alerts_policy",
                         "alert_stats", "needs_you"}   # T-3825: what needs you now (ideas/alerts/needs_you.py)
    # old code: view["alerts"] was {"count": ..., "newest_unacknowledged": ...} and active / alerts_derived were missing
    assert view["alerts"] == [{"event_id": "e1", "alert_key": "e1", "event_type": "STOP_HIT", "tier": "critical",
                               "category": "PERSONAL_TRADE", "event_at": "2026-10-22T10:05:00+05:30",
                               "position_id": "p1", "idea_id": None, "name": "NIFTY 22800 PE",
                               "tradingsymbol": "NIFTY26OCT22800PE", "symbol": "NIFTY", "title": "STOP_HIT · X"}]
    assert view["alerts_derived"] == [{"alert_key": "d:p1:STALE", "kind": "QUOTE_STALE", "position_id": "p1",
                                       "title": "NIFTY 22800 PE", "tradingsymbol": "NIFTY26OCT22800PE",
                                       "detail": {"quote_age_seconds": 400, "level": None}}]
    row = view["active"][0]
    assert row == {"position_id": "p1", "key": "p1", "name": "NIFTY 22800 PE", "tradingsymbol": "NIFTY26OCT22800PE",
                   "current_stop": 99.0, "stop": 95.0, "ltp": 101.5, "closing": False, "quote_stale": True,
                   "quote_age_seconds": 400, "avg_price": 110.0, "side": "BUY", "targets": [130.0],
                   "link": {"idea_id": "i1"},
                   # T-2513: the Trades evidence chip and the hinted idea of "Track with this plan" (state, reason, ids)
                   "evidence": {"state": "SUPPORTED", "reason": "matches the alert"}, "hint": {"idea_ids": ["i1"]},
                   "alerts": [{"type": "STOP_TRAILED", "at": "2026-10-22T09:50:00+05:30",
                               "detail": {"previous_stop": 95.0, "new_stop": 99.0}}]}   # trail events only
    assert view["queue"]["items"] == [{"event_id": "q1", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA",
                                       "test": False,
                                       "payload": {"event_type": "IDEA", "side": "BUY", "underlying": "NIFTY",
                                                   "contract": {"tradingsymbol": "NIFTY26OCT22900CE",
                                                                "option_type": "CE", "underlying": "NIFTY"}},
                                       "risk_gate": {"verdict": "PASS"}, "liquidity": {"verdict": "OK"}}]
    assert set(view["queue"]) == {"items"}   # owner 22 Oct 2026: no watch-only lane (THIN cards are entries)
    assert view["alerts_policy"] == FULL["alerts_policy"] and view["alert_stats"] == {"flood": True}
    assert len(json.dumps(view)) < len(json.dumps(FULL)) / 2


def test_unreadable_service_and_tracker_stay_null_so_the_shell_falls_back_as_on_the_full_body():
    view = read_views.alerts_view({**copy.deepcopy(FULL), "alerts_derived": None, "active": None, "alert_stats": None})
    assert view["alerts_derived"] is None and view["active"] is None and view["alert_stats"] == {"flood": False}


def test_full_view_is_unchanged():
    body, etag, _idle = read_views.render_monitor(copy.deepcopy(FULL), None)
    assert json.loads(body) == FULL and etag.startswith('"full-')
    alerts_body, alerts_etag, _ = read_views.render_monitor(copy.deepcopy(FULL), "alerts")
    assert alerts_etag.startswith('"alerts-') and json.loads(alerts_body)["view"] == "alerts"


def test_alerts_etag_ignores_fields_the_shell_does_not_read():
    _, etag, _ = read_views.render_monitor(copy.deepcopy(FULL), "alerts")
    other = copy.deepcopy(FULL)
    other["active"][0]["pnl"] = -20.0                       # P&L moved: not read by the shell
    other["closed_today"]["count"] = 2
    other["queue"]["items"][0]["liquidity"]["spread_pct"] = 3.0
    assert read_views.render_monitor(other, "alerts")[1] == etag
    other["active"][0]["ltp"] = 100.0                       # the banner's LTP: read, so a new body
    assert read_views.render_monitor(other, "alerts")[1] != etag
