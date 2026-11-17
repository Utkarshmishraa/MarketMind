"""T-1187: the in-app notification kinds of the target spec (MASTER-SPEC 7.6) and the alert kinds the one alert service
raises for each, with the producer that reports the fact. ideas/tests/test_t1187_notification_kinds.py drives
every producer and fails when a spec kind has no producer or a producer raises a kind missing here. In-app only:
nothing here sends a message outside the app (Telegram forwarding stays OFF)."""
from __future__ import annotations

from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number

SPEC_7_6 = {
    "new_status": {"kinds": ("IDEA", "NEW_IDEA", "ACTIVATED", "PERSONAL_OPENED"),
                   "producer": "idea engine entry rows / Tracker personal events -> inbox -> facts.from_inbox"},
    "material_change": {"kinds": ("TRAIL_MOVED", "STOP_TRAILED", "STOP_TO_COST", "USER_STOP_MOVED", "EARLY_EXIT_WARNING",
                                  # T-2792: a held trade's levels followed (or refused) the latest signal plan
                                  "LEVELS_UPDATED", "SIGNAL_STOP_NOT_APPLIED"),
                        "producer": "idea lifecycle / Tracker / early exit -> inbox -> facts.from_inbox"},
    "target_approaching": {"kinds": ("TARGET_APPROACHING",), "producer": "Desk check facts.derived (monitor worker)"},
    "target_reached": {"kinds": ("TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "TARGET_HIT"),
                       "producer": "idea lifecycle / Tracker -> inbox -> facts.from_inbox"},
    "stop_approaching": {"kinds": ("STOP_APPROACHING", "STOP_NEAR"),
                         "producer": "Desk check facts.derived / Tracker STOP_NEAR -> facts.from_inbox"},
    "stop_triggered": {"kinds": tuple(sorted(STOP_HIT_KINDS)),
                       "producer": "idea lifecycle / Tracker -> inbox -> facts.from_inbox"},
    "signal_invalidation": {"kinds": ("SIGNAL_INVALIDATED",),
                            "producer": "idea lifecycle IDEA_CANCELLED reason UNDERLYING_INVALIDATION -> facts.from_inbox"},
    "data_stale": {"kinds": ("QUOTE_STALE", "WATCH_LOST"),
                   "producer": "Desk check facts.derived / Tracker WATCH_LOST -> facts.from_inbox"},
    "monitoring_failure": {"kinds": ("MONITORING_FAILED",),
                           "producer": "monitor worker pass -> service.report_monitoring_in"},
    # T-1335 (owner 22 Oct 2026: watch hard-to-exit contracts for liquidity): not a MASTER-SPEC 7.6 row; listed so every
    # kind the service raises has its producer here
    # Owner 7 Nov 2026: not a MASTER-SPEC 7.6 row; a held leg's dip to its 20 EMA, then each change of the AI's read
    "pullback_read": {"kinds": ("PULLBACK_READ", "PULLBACK_HOLDING", "PULLBACK_FAILING", "PULLBACK_UNCLEAR"),
                      "producer": "Tracker trades/pullback_read.py -> inbox -> facts.from_inbox"},
    "liquidity_change": {"kinds": ("LIQUIDITY_WORSENED",),
                         "producer": "liquidity watch facts.liquidity_watch (monitor worker) -> service.report_liquidity_in"},
    # T-1041 (approve-to-track AT-7): not a MASTER-SPEC 7.6 row; a quiet ACTION when a tracked idea's buy is linked
    # T-2001: a buy of a held-by-backtest or thin-when-shown idea is one CRITICAL ENTRY_AGAINST_EVIDENCE instead
    "entry_detected": {"kinds": ("ENTRY_DETECTED", "ENTRY_AGAINST_EVIDENCE"),
                       "producer": "IdeaStore link to ENTERED -> service.report_entry_detected_in"},
    # T-1040 (approve-to-track AT-6): not a MASTER-SPEC 7.6 row; one CRITICAL re-fire for a tracked trade still open
    # N minutes after its plan ended
    # T-2111 (owner 28 Oct: "a card moves to Ready to take only when it qualifies, with its own sound"): not a MASTER-SPEC
    # 7.6 row; one ACTION per idea and session when its Desk row becomes TAKE. T-3549: only after the lifecycle's
    # confirmation step (ideas/alerts/lifecycle.py); every later change is an update, never a removal
    "ready_to_take": {"kinds": ("READY_TO_TAKE",),
                      "producer": "monitor worker pass (ideas/monitor_cards._desk_actions, desk_action.py) -> service.lifecycle_in"},
    # T-2126 (owner 28 Oct: service down = a critical alert): not a MASTER-SPEC 7.6 row; one CRITICAL alert per watchdog
    # incident (service unhealthy / down / restarted / restart failed / budget used, collector stream down in session)
    "service_failure": {"kinds": ("SERVICE_DOWN",),
                        "producer": "host watchdog service-alerts.json -> alerts/ops_facts.report_from_watchdog (monitor worker)"},
    # T-3190: not a MASTER-SPEC 7.6 row; one ACTION alert per session whose live capture lost data (was a SERVICE_DOWN):
    # which symbols, how many minutes, whether tonight's archive read repairs it; never a restart
    "capture_loss": {"kinds": ("CAPTURE_LOSS",),
                     "producer": "reconcile/capture-<session>.json -> alerts/ops_facts.report_capture_in (monitor worker)"},
    # T-3110 (owner 6 Nov 2026): not a MASTER-SPEC 7.6 row; an event a data-safety rule keeps from being an entry says why
    # T-3353: not a MASTER-SPEC 7.6 row; one ACTION alert per outage of the external backup drive
    "backup_drive": {"kinds": ("BACKUP_DRIVE_MISSING",),
                     "producer": "host watchdog storage.json external_drive -> alerts/backup_drive.report_drive_in (monitor worker)"},
    # T-3738: not a MASTER-SPEC 7.6 row; one silent alert per official news source and session with no good read in
    # session (shared.session decides when)
    "news_source_silent": {"kinds": ("NEWS_SOURCE_SILENT",),
                           "producer": "ai GET /v1/news/sources -> alerts/news_sources.report_sources_in (monitor worker, background)"},
    "not_offered": {"kinds": ("NOT_OFFERED",), "producer": "IdeaStore._not_offered -> inbox -> facts.from_inbox (INFO, no sound)"},
    # T-3612 (owner 14 Nov 2026): not a MASTER-SPEC 7.6 row; one INFO alert per index, template and session: a ready
    # multi-leg setup in plain words, labelled with its research grade (NOT CERTIFIED); never takeable, never an order
    "strategy_idea": {"kinds": ("STRATEGY_IDEA",),
                      "producer": "option lane close (ideas/ideas/strategy_ideas/live.py) -> strategy_ideas.post.report_in"},
    "plan_exit_overdue": {"kinds": ("PLAN_EXIT_OVERDUE",),
                          "producer": "monitor worker pass (ideas/monitor.report_overdue) -> service.report_plan_exit_overdue_in"},
}


def spec_kind_of(alert_kind: str) -> str | None:
    kind = str(alert_kind or "").upper()
    if target_number(kind) is not None:   # T-2921: an extended target hit (TARGET_4_HIT and up) is a target reached
        return "target_reached"
    return next((name for name, row in SPEC_7_6.items() if kind in row["kinds"]), None)
