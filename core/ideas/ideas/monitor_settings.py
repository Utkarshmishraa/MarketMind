"""The /monitor read model's registered settings (split from ideas.ideas.monitor, T-4133): the stage order of queue
events, the reuse and freshness bounds of the feed and quality reads, the pass counts that raise a monitoring alert and
its causes, and the held-quote budget. core/config/settings_registry.yaml names them in this file; monitor_build,
monitor_cards and monitor_positions read them from here. DTO role: named values only; no I/O."""
from __future__ import annotations

# T-1356 (live 22 Oct 14:55: 11 ideas listed in both watch and blocked; 19 of 24 "To decide" cards were APPROACHING
# notices): the queue lanes held one card per inbox EVENT, so one idea showed in several lanes at once. The stage each
# queue event stands for in an idea's own lifecycle (watch -> approaching -> entry -> activated); one card per idea is kept
# on its latest stage (a tie goes to the newer event) and the other events become that card's history. Ordering only.
EVENT_STAGE = {"WATCHLIST": 0, "APPROACHING": 1, "IDEA": 2, "NEW_IDEA": 3, "ACTIVATED": 3}


# T-1316 (live 22 Oct: build.finish 1.03 s p50 under load; it re-ran ~9 inbox selects per GET): the alerts feed and the
# alert statistics read the same inbox rows and idea links on every /monitor build. Those reads are kept until a change
# hint says the inbox, an alert or a link changed (the one change bus, T-586), and for at most FEED_REUSE_MAX_SECONDS (a
# write that announces nothing). Only the stored rows are reused: everything that depends on the clock (alert service
# expiry and data age, the rolling alert load, the quiet window) is still computed on every build, so each body is
# identical to one built from fresh reads. A store without a change bus (tests, replay) reads fresh every build.
FEED_REUSE_MAX_SECONDS = 30.0
QUALITY_TTL_SECONDS = 30.0


# review A F-19: a confirmed "ready" alert that could not be sent (lifecycle_in SEND_FAILED), or a lifecycle pass that
# failed, on this many worker passes in a row is a monitoring alert (READY_SEND_CAUSE), not only a log line. An
# engineering count (one pass may be a passing store lock), not a market value
SEND_FAILED_PASSES = 2
READY_SEND_CAUSE = "READY_ALERT_NOT_SENT"


# review A F-12: the options alert lane failed on this many one-minute closes in a row (option_lane.live.LiveLane sets
# store.option_lane_failed_closes; 0 after a close that finished): the monitoring alert, cleared by a finished close
LANE_FAILED_CLOSES = 2
LANE_FAILED_CAUSE = "OPTION_LANE_FAILED"
LANE_STALLED_CAUSE = "OPTION_LANE_STALLED"   # store.option_lane_stalled: a lane run past live.STALL_S
HELD_QUOTE_BUDGET_S = 0.8  # the held cards' display-quote read never holds a Desk build longer (the no-wait read is ms)
