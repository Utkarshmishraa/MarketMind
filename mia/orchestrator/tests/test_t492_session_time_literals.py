"""T-492 / G7 (time-awareness audit F6, 24 Oct 2026): exchange session times and trading-day rules come from the one
session owner, ``mia/market_schedule.py`` (config/session_schedule.yaml + config/market_calendar.json; IST via
orchestrator.clock), never a literal or a rule of a service's own (CLAUDE.md "Every process is time-aware").

This is a RATCHET over the whole product (all of mia including the web app, aiad, deploy, scripts; Python, YAML, conf,
shell, PowerShell, JS/TS; tests, fixtures, docs and the schedule's own files excluded). Every hit that exists today is
listed in ALLOWED with its count and the owner that removes it; a new hit, or a count that grows, fails, and a count
that shrinks must be lowered here (so the list only ever shrinks). Never raise a count or add a file to pass: move the
time to the schedule (``resolve_time`` anchors such as "CM_CAS.open+30m", ``window``, ``quiet_since``,
``bars_final_at``, ``is_trading_day`` / ``may_be_session``) or give a reasoned, ticketed exception.

What counts (F6: the old scan saw only quoted 09:00/08/15/30 and 15:15-15:40 and ``time(9|15, ...)`` in 8 folders):
  QUOTED   "HH:MM" / 'HH:MM' with an hour of 08-16 (YAML / conf / shell / PowerShell also unquoted, comments stripped)
  TIME     time(H, M) / dtime(H, M) / datetime.time(H, M) with H in 8-16, e.g. time(9, 45), time(11, 0), time(14, 30)
  ARITH    H * 60 + M minute arithmetic with H in 8-16, e.g. 9 * 60 + 15, 15 * 60 + 30
  TUPLE    (H, M) pairs with H in 8, 9 or 15, e.g. (9, 16), ((8, 30), (15, 45))
  HOUR     replace(hour=H) / .hour < H / .hour >= H clock rules with H in 8-16 (midnight / 06:00 resets are not)
  WEEKDAY  weekday() < 5 style trading-day rules (or getDay() in JS) outside market_schedule

Owner groups (docs/designs/time-awareness-audit.md, batch 3, in parallel): G0 market_schedule / session.py, G1 server Kite account loops, G2 server market
data, G3 insight_data, G4 signal_engine, G5 trade_tracker, G6 orchestrator outbound workers, G7 orchestrator ideas /
context / plan / labels, G8 batch scheduler and night jobs, G9 deploy / freeze / AIAD, G10 web. KEEP = a reasoned
exception that stays (a policy literal, a Kite fact or a formatter), reviewed by the lead.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCAN = ["mia", "aiad", "deploy", "scripts"]
# the session owner and its data, generated or vendored trees, tests and fixtures
# settings_registry.yaml documents every value where it lives (its own guard: test_settings_registry.py) and
# rule_changelog.yaml is history; neither decides anything at run time
SKIP_FILES = {"mia/market_schedule.py", "mia/config/session_schedule.yaml", "mia/config/market_calendar.json",
              "mia/config/settings_registry.yaml", "mia/config/rule_changelog.yaml",
              "mia/orchestrator/tests/test_t492_session_time_literals.py"}
SKIP_DIRS = {"node_modules", ".next", ".venv", "venv", "__pycache__", "tests", "test", "e2e", "__tests__", "fixtures",
             "coverage", "playwright-report", "test-results", "dist", "build", ".git", "evidence", "reports", "docs"}
CODE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
CONFIG = {".yaml", ".yml", ".conf", ".sh", ".ps1", ".psm1", ".cmd", ".toml", ".ini", ".env"}

H = r"(?:0?8|0?9|1[0-6])"
QUOTED = re.compile(r"""["']""" + H + r""":[0-5]\d(?::[0-5]\d)?["']""")
BARE = re.compile(r"(?<![\d:.T/-])" + H + r":[0-5]\d(?![\d:])")
TIME = re.compile(r"time\(\s*" + H + r"\s*,\s*\d{1,2}\s*[,)]")
ARITH = re.compile(r"(?<![\w.])" + H + r"\s*\*\s*60\s*\+\s*\d{1,2}\b")
TUPLE = re.compile(r"(?<![\w])\(\s*(?:0?8|0?9|15)\s*,\s*[0-5]?\d\s*\)")
HOUR = re.compile(r"replace\(\s*hour\s*=\s*" + H + r"(?!\d)|\.hour\s*(?:<|<=|>|>=)\s*" + H + r"(?!\d)")
WEEKDAY = re.compile(r"\.(?:iso)?weekday\(\)\s*(?:<|<=|>|>=|==|!=|not in|in)\s*|(?<!\w)get(?:UTC)?Day\(\)")
_COMMENT = re.compile(r"<#.*?#>|(?:^|\s)(?:#|//|REM\s)[^\r\n]*", re.S | re.M)


def _test_file(name: str) -> bool:
    return (name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
            or re.search(r"\.(?:test|spec)\.[cm]?[jt]sx?$", name) is not None)


def hits(rel: str, text: str) -> int:
    ext = Path(rel).suffix.lower()
    n = 0
    if ext in CONFIG:
        text = _COMMENT.sub("", text)
        n += len(BARE.findall(text))
    else:
        n += len(QUOTED.findall(text))
    n += len(TIME.findall(text)) + len(ARITH.findall(text)) + len(HOUR.findall(text)) + len(WEEKDAY.findall(text))
    n += len([m for m in TUPLE.finditer(text) if not text[max(0, m.start() - 4):m.start()].endswith("time")])
    return n


def literal_counts() -> dict[str, int]:
    out = {}
    for top in SCAN:
        for folder, dirs, files in os.walk(ROOT / top):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in files:
                path = Path(folder) / name
                rel = path.relative_to(ROOT).as_posix()
                if rel in SKIP_FILES or _test_file(name) or path.suffix.lower() not in CODE | CONFIG:
                    continue
                n = hits(rel, path.read_text(encoding="utf-8", errors="replace"))
                if n:
                    out[rel] = n
    return out


# path (from the repository root) -> (count today, 'OWNER: reason'); generated from literal_counts() on 24 Oct 2026
ALLOWED: dict[str, tuple[int, str]] = {
    "aiad/src/aiad/core/warm.py": (1, "G9: AIAD keep-alive weekday() < 5 fallback (audit #22, G9 item 4)"),
    "deploy/docker/DataVolumes.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/DeployEvidence.ps1": (1, "G9: printed 15:45 freeze end (audit G9 item 1)"),
    "deploy/docker/Install-DailyCleanup.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/Install-ImageScan.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/Install-MorningCheck.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/MarketHoursHold.ps1": (2, "G9: own hold window 08:45-15:45 defaults (audit #19)"),
    "deploy/docker/Mirror-Archive.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/Nightly-Snapshot.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/Snapshot-Retention.ps1": (1, "G9: Windows task times, hold windows and freeze copies (audit G9 items 1-3)"),
    "deploy/docker/watchdog.py": (1, "G9: weekday fallback (audit G9 item 4, watchdog.py:1127)"),
    "deploy/ops.conf": (2, "G9: FREEZE_START / FREEZE_END (audit #19, G9 item 1)"),
    "mia/batch_scheduler/jobs.py": (4, "G8: live_window_start 09:15 / night blackout 08:45-15:45 defaults (audit G8 items 1, 5)"),
    "mia/batch_scheduler/loop.py": (1, "G8: weekday() < 5 loop day rule (audit #20, G8 item 2)"),
    "mia/config/alerts.yaml": (2, "KEEP: daily summary from 15:45 and watchlist show_from 08:00 display policy times"),
    "mia/config/backtest.yaml": (2, "G8: backtest blackout 08:45-15:45 (audit G8 item 5)"),
    "mia/config/batches.yaml": (12, "G8: batch slots, day / retry hold, ban-list slots, recorder window (audit G8 item 3)"),
    "mia/config/broker_rules.yaml": (3, "KEEP: Zerodha MIS square-off times (broker facts, cited in the file)"),
    "mia/config/family_basis.yaml": (1, "KEEP: basis text naming the 09:30 plan"),
    "mia/config/ideas.yaml": (3, "KEEP: staged earliest / latest_watch / idea_expiry are policy literals calibrated on regular sessions; a special session does not run the lane (staged.special_session_skip)"),
    "mia/config/market_events.yaml": (2, "G8: ban-list evening cutoff 16:00 and decision time 10:00 (audit G8 item 7)"),
    "mia/config/picks.yaml": (6, "G6: picks rescore times (policy literals; audit G6 item 4 reschedules picks)"),
    "mia/config/research_strategies.yaml": (10, "G8: research strategy entry / exit windows (offline studies)"),
    "mia/config/signal_engine.yaml": (4, "G4: watch_from / idle_after / rules.window (audit G4 item 2)"),
    "mia/config/signal_variants.yaml": (2, "G4: replay variant time_exit / window_end (research variants of the engine rules)"),
    "mia/config/user_rules.yaml": (3, "KEEP: user rule active_hours end 14:45 (the user's own rule, already anchored at the open)"),
    "mia/data_quality/validate.py": (3, "G8: SESSION_OPEN time(9, 15) / 9 * 60 + 15 (audit G8 item 6)"),
    "mia/insight_data/history_days.py": (1, "G3: SESSION_OPEN (9, 15) grid (audit G3 item 7, after F5 evidence)"),
    "mia/insight_data/kite.py": (1, "G3: INSTRUMENTS_READY 08:35 (Kite instrument dump; audit G3 item 1)"),
    "mia/insight_data/options.py": (1, "G3: time(15, 30) expiry fallback fails open (audit G3 item 6: return None)"),
    "mia/market_events/ban_retry.py": (2, "G8: 16:00 evening cutoff (audit G8 item 7)"),
    "mia/orchestrator/ban_list.py": (3, "G8: ban-list evening cutoff 16:00 default (audit G8 item 7: anchor)"),
    "mia/orchestrator/ban_list_router.py": (1, "G8: ban-list evening cutoff 16:00 default (audit G8 item 7)"),
    "mia/orchestrator/bar_source.py": (1, "G4: 09:15 bucket anchor; changes only with the F5 Kite anchor evidence"),
    "mia/orchestrator/desk_watch.py": (1, "KEEP: watchlist show_from 08:00 display default (alerts.yaml watchlist.show_from), a display policy, not a session time"),
    "mia/orchestrator/ideas/barcache.py": (1, "G4: 09:15 bucket anchor of the idea bar cache; changes only with the F5 Kite anchor evidence"),
    "mia/orchestrator/ideas/index_plan.py": (1, "G7: PLAN_AT 09:30 = open + MIN_OPENING_BARS; a special session skips the staged lane (staged.special_session_skip), replay_lab/staged_replay.py reads PLAN_AT (G8 file)"),
    "mia/orchestrator/ideas/messages.py": (1, "KEEP: 12-hour am/pm formatter (t.hour < 12), not a session time"),
    "mia/orchestrator/instruments.py": (1, "G6: KITE_FACTS_READY 08:35 (Kite instrument dump time; audit G6 item 3)"),
    "mia/orchestrator/observed_signals.py": (1, "G4: DEFAULT_EXIT 14:30 mirrors signal_engine.yaml rules.window.end (audit G4 item 2 moves the window to anchors)"),
    "mia/orchestrator/replay_check.py": (2, "G9: own change-freeze copy (08:15, 15:45); one freeze rule (audit G9 item 1)"),
    "mia/orchestrator/risk.py": (1, "KEEP: comment naming a removed '14:45' default"),
    "mia/orchestrator/session.py": (2, "G0: _EXPIRY_CAUTION_END time(11, 0) (= open + 105 min) and the 09:15 open fallback (audit G7 item 5, session.py is G0's)"),
    "mia/orchestrator/signal_router.py": (2, "G4: observe window 09:30-14:30 fallback of signal_engine.yaml rules.window (audit G4 item 2, coordinate with G7)"),
    "mia/orchestrator/storage_view.py": (2, "G9: safety copy window 10:00-16:00 display default (audit consolidated list)"),
    "mia/replay_lab/backtest/data.py": (1, "G8: blackout_weekdays rule (audit G8 item 5)"),
    "mia/replay_lab/backtest/engine.py": (2, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/backtest/stale_check.py": (2, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/replay_ideas.py": (4, "G8: replay cut-offs time(9, 15) (audit G8 item 5 / F5)"),
    "mia/replay_lab/sandbox/run_day.py": (4, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/staged_replay.py": (9, "G8: replay cut-offs time(9, 15), calibration grid and recorded reference alert times"),
    "mia/replay_lab/studies/opening_window_study.py": (1, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/tools/exit_experiments.py": (2, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/tools/live_session_recorder.py": (1, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/tools/locate_alerts.py": (13, "KEEP: recorded reference alert times (30 Sep / 1 Oct 2026 data)"),
    "mia/replay_lab/tools/scoreboard.py": (2, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/tools/stage3_compare.py": (2, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/tools/target_exit_study.py": (9, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/replay_lab/tools/user_conditions_study.py": (2, "G8: offline replay / study defaults (audit G8; replay_lab is research, review with G8)"),
    "mia/server/src/controllers/session_controller.py": (1, "G2: SESSION_RECORDER_STOP_IST 15:35 default (audit G2 item 6)"),
    "mia/server/src/services/chart_history_service.py": (1, "G2: opening range (9 * 60 + 15) * 60 (audit G2 item 5)"),
    "mia/server/src/services/market_state_service.py": (1, "G2: pre-open label dtime(9, 0) (audit G2 item 7)"),
    "mia/signal_engine/bars.py": (2, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/signal_engine/outcomes.py": (1, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/signal_engine/replay_report.py": (5, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/signal_engine/scanner.py": (1, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/signal_engine/service.py": (3, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/signal_engine/validation.py": (1, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/signal_engine/variants.py": (1, "G4: fixed 09:15 anchor / 09:30 ORB / 14:30 window / (9, 16) rewarm / weekday expiry (audit #24, G4 items 2-3)"),
    "mia/strategy_lab/strategies.py": (1, "G8: first bar must be the 09:15 bar (F5 anchor)"),
    "mia/strategy_lab/user_replay.py": (2, "G8: own FREEZE (08:15, 15:45) (audit G8 item 7 -> the one freeze rule)"),
    "mia/trade_tracker/analytics.py": (1, "G5: late_day after 14:45 analytics bucket (policy literal, review with G5)"),
    "mia/web/app/ui-fixture/fixture.js": (2, "KEEP: fixed fixture data for the UI fixture page (not a rule)"),
    "mia/web/components/backtesting/MyStrategies.jsx": (3, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/components/chart/display.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/components/dashboard/schedule.js": (2, "KEEP: the web's reader of the server's session_days (getUTCDay of an ISO date; audit 'already correct')"),
    "mia/web/components/market-insight/OiAnalyticsTab.jsx": (12, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/components/market-insight/Questions.jsx": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/components/market-insight/model.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/components/personal/model.js": (3, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/components/shell/Strip.jsx": (1, "KEEP: clock format example in a comment"),
    "mia/web/components/ui/KpiStrip.tsx": (1, "KEEP: format example in a comment"),
    "mia/web/components/ui/StateLine.tsx": (1, "KEEP: format example in a comment"),
    "mia/web/lib/ban-list.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/lib/chart-history.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/lib/desk-logic/desk-ai.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/lib/desk-logic/desk-model.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/lib/desk-logic/desk-review.js": (1, "G10: web clock literal or own day rule (audit #10 / G10 items 3-4)"),
    "mia/web/lib/ist-format.js": (3, "KEEP: format examples in comments of the one IST formatter"),
    "mia/web/lib/trading-window.js": (1, "KEEP: comment naming the removed literals (the reader is schedule-driven, audit 'already correct')"),
    "scripts/dev-replay-day.ps1": (2, "G9: replay day start / end defaults 09:15 / 15:45"),
    "scripts/hotfix-check.sh": (2, "G9: printed 15:45 freeze end (audit G9 item 1)"),
    "scripts/market_hours_guard.py": (1, "G9: own weekday + holiday rule (audit #19)"),
    "scripts/mm.ps1": (2, "G9: printed 15:45 freeze end (audit G9 item 1)"),
    "scripts/mm_policy.py": (1, "G9: own is_trading_day weekday rule (audit G9 item 1)"),
    "scripts/t1023_calibration_study.py": (3, "G8: offline calibration study session bounds"),
}


def test_no_new_session_time_literal_or_day_rule():
    found = literal_counts()
    new = {p: n for p, n in found.items() if p not in ALLOWED}
    grown = {p: (n, ALLOWED[p][0]) for p, n in found.items() if p in ALLOWED and n > ALLOWED[p][0]}
    assert not new, f"session times / day rules must come from market_schedule (config/session_schedule.yaml): {new}"
    assert not grown, f"literal count grew (found, allowed): {grown}; move the time to the schedule"


def test_the_ratchet_only_shrinks():
    found = literal_counts()
    gone = [p for p in ALLOWED if p not in found]
    shrunk = {p: (found[p], ALLOWED[p][0]) for p in ALLOWED if p in found and found[p] < ALLOWED[p][0]}
    assert not gone, f"literals removed: delete these ALLOWED entries {gone}"
    assert not shrunk, f"literal count shrank (found, allowed): {shrunk}; lower ALLOWED to lock the removal in"


def test_every_allowance_names_its_owner_and_reason():
    owners = ("G0", "G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10", "KEEP")
    bad = {p: r for p, (_, r) in ALLOWED.items() if not r.split(":", 1)[0] in owners or len(r.split(":", 1)[-1].strip()) < 10}
    assert not bad, f"each ALLOWED entry needs an owner group and a reason: {bad}"


def test_the_scan_sees_the_f6_forms():
    """F6: each form the old scan missed is seen (a regression test for the ratchet itself)."""
    for snippet in ('PLAN_AT = time(9, 45)', 'x = time(11, 0)', 'if t >= time(14, 30):', 'KITE = dtime(8, 35)',
                    'cut = "16:00"', 'm = 9 * 60 + 15', 'open_ = (9, 16)', 'RETRY = ((8, 30), (15, 45))',
                    'ts.replace(hour=9, minute=15)', 'if day.weekday() < 5:', 'if (d.getDay() === 0) {',
                    'while ([0, 6].includes(d.getUTCDay())) d = next(d);'):
        assert hits("mia/x.py" if "getDay" not in snippet else "mia/web/x.js", snippet) >= 1, snippet
    assert hits("mia/config/x.yaml", 'earliest: "09:45"   # 09:15 + 30') == 1      # the comment is not counted
    assert hits("deploy/docker/ops.conf", "FREEZE_START=08:15") == 1
    assert hits("mia/x.py", 'stamp = "2026-10-24T09:15:00"; n = time(3, 0)') == 0  # not a session time
