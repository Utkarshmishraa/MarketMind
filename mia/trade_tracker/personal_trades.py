"""Personal trades (source PERSONAL): track the user's own broker positions against MIA rule levels.

Evidence and decision support only. The Tracker reads positions from the server (`GET /broker/kite/positions`,
which itself only reads Kite), asks the Orchestrator for MIA rule levels (`POST /api/orchestrator/levels`), and
records events. It never places, modifies or cancels anything, never approves anything and makes no trading
decision: every event goes to the Orchestrator approval inbox as category PERSONAL_TRADE. Personal trades are
stored in their own tables and are NOT part of `risk_day` (MIA's own risk-day state reads `tracked_setups` only).

Fail-safe: a failed or partial position read never closes a position and never emits a price event; while positions
are open it raises ONE WATCH_LOST fact per confirmed outage (T-400, review should-fix 12: money at risk with no
watcher; T-408: never for a planned update or the warm-up after a restart). Raw
broker bodies are never stored or logged; only the normalised fields below are kept.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from market_observability.incidents import IncidentLog
from market_observability.service_token import service_headers   # T-1190
from fastapi import APIRouter, Body, HTTPException, Query

import market_schedule
from market_contracts.event_kinds import STOP_HIT_KINDS
from market_contracts.kite_names import index_spot_name   # T-850: NIFTY -> "NIFTY 50" for the underlying spot
from market_contracts.session_date import IST   # the one IST (was a second copy here)
from trade_tracker import account_reads, fills_basis, trade_advice
from trade_tracker.live_ticks import LivePriceMixin   # 8 Oct 2026: live position prices from the Kite stream

SOURCE = "PERSONAL"
CATEGORY = "PERSONAL_TRADE"
# T-1185: the fill facts of a leg view (what was filled and what it made); none of them may depend on an advisory level
FACT_KEYS = ("quantity", "lots", "avg_price", "avg_basis", "entry_price", "ltp", "opened_at", "closed_at", "exit_price",
             "exit_price_basis", "pnl", "realised", "unrealised", "leg_pnl", "pnl_basis", "pnl_pct", "pnl_since_entry",
             "pnl_today", "realised_today", "unrealised_today", "gross_since_entry", "charges_since_entry",
             "net_since_entry", "net_today", "charges_today")
PREFIX = "Your position (personal trade) — MIA rule levels, decision support only, no orders placed"
def _signal_engine_symbol(symbol: str) -> str:
    """Translate Kite's option-underlying aliases to the Signal Engine's index names (T-850: one shared map)."""
    return index_spot_name(symbol) or symbol.strip()


# R-083 / T-253: LIMIT_STOP_ADVISED and LIMIT_LOSS_EXIT are retired (the rupee budget is sizing information, never a
# stop). They are no longer produced; stored events keep their type and the UI labels them "retired rule".
EVENT_TYPES = ("PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT", "TRAILING_STOP_HIT", "TARGET_n_HIT", "TRAIL_MOVED",
               "PERSONAL_CLOSED", "POSITION_ADDED", "PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED", "USER_STOP_MOVED", "WATCH_LOST")
# T-905 / SSOT-04: retired types (LIMIT_STOP_ADVISED, LIMIT_LOSS_EXIT, and the DAILY_LIMIT_* / DAILY_BUDGET_* types of
# the removed personal limits, T-400 / T-887) have ONE home, config/alerts.yaml `retired.events`, read through
# market_contracts.alert_types (was LEGACY_EVENT_TYPES + RETIRED_EVENT_TYPES here and a different copy on the Desk).


def retired_event_types() -> frozenset[str]:
    """The retired alert types (stored events keep their type; the UI labels them "retired rule"). Display only: an
    unreadable alerts.yaml labels nothing retired and is logged, it never hides an event."""
    from market_contracts.alert_types import AlertTypesError, retired_alert_types
    try:
        return retired_alert_types()
    except AlertTypesError as exc:
        log.warning("retired alert types unavailable (events shown without the retired label): %s", exc)
        return frozenset()
# T-400 alert classes (design 7): only STOP_HIT and PLAN_EXIT_REACHED interrupt (CRITICAL).
ALERT_CLASS = {"STOP_HIT": "CRITICAL", "TRAILING_STOP_HIT": "CRITICAL", "PLAN_EXIT_REACHED": "CRITICAL",
               "STOP_NEAR": "ACTION", "PLAN_EXIT_NEAR": "ACTION",
               "POSITION_ADDED": "INFO", "USER_STOP_MOVED": "INFO", "WATCH_LOST": "ACTION"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
log = logging.getLogger(__name__)

# T-1115: a stop exit of a leg. TRAILING_STOP_HIT = the stop that was hit had been moved by the MIA trailing rule
# (TRAIL_MOVED), the same kind the idea engine raises for a trailed idea stop (ideas/lifecycle.py), so the alert is
# labelled "Trailing stop reached" and carries the trail history; STOP_HIT = the rule stop as first set. The one set of
# both kinds is market_contracts.event_kinds.STOP_HIT_KINDS (T-1530).

# T-1338: levels that are an idea's plan (Orchestrator levels.apply_plan), not rule levels computed from the fill
PLAN_BASES = ("APPROVED_PLAN", "ALERTED_IDEA_PLAN")


def _provenance() -> dict:
    """T-365: {code_commit, config_id} of this process (the shared, stdlib-only stamp module; never raises)."""
    try:
        from orchestrator.provenance import stamp
        return {k: v for k, v in stamp("TRACKER").items() if k != "data_source"}
    except Exception:  # noqa: BLE001 - a stamp must never stop tracking
        return {"code_commit": "unknown", "config_id": "unknown"}


def _env(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def _float_env(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass
class PersonalConfig:
    """Every interval, window and threshold comes from the environment (defaults documented in PERSONAL_TRADES.md)."""
    # T-374 (M-013): stop/target breach latency budget = poll + quote age (the server stamps the fetch, so about 0) +
    # inbox/dashboard poll (15 s). Live 8 Oct 2026 ("UI shows my trades late"): a 10 s poll put a fill on screen 0-10 s
    # late before any UI poll (p50 5.8 s, max 10.7 s for exits). 3 s = one Kite /portfolio/positions read per 3 s, 0.33
    # req/s against the documented 10 req/s "other endpoints" limit (https://kite.trade/docs/connect/v3/exceptions/,
    # read 8 Oct 2026), spaced by the shared kite_limiter. Floor POLL_FLOOR_SECONDS.
    poll_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_POLL_SECONDS", 3))
    # Outside the session positions and levels still load (user, 5 Oct: a carried position must show before the
    # open); price alerts (stop/target/trail) only run in session hours, so a stale close never raises one.
    offhours_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_OFFHOURS_SECONDS", 900))
    server_base: str = field(default_factory=lambda: _env("SERVER_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/"))
    orchestrator_base: str = field(default_factory=lambda: _env("ORCHESTRATOR_API_BASE_URL",
                                                                "http://127.0.0.1:8001").rstrip("/"))
    inbox_path: str = field(default_factory=lambda: _env("PERSONAL_TRADES_INBOX_PATH",
                                                         "/api/orchestrator/inbox/personal-events"))
    # T-400 (design H1, review M2): STOP_NEAR is one ATR of the setup timeframe from the stop, in the SAME units (the
    # underlying ATR against the underlying distance). The underlying LTP and ATR come from the signal engine
    # (`/indicators/{symbol}`, loopback). PERSONAL_STOP_NEAR_PCT_OF_RISK (25 % of the initial risk) is removed.
    signal_engine_base: str = field(default_factory=lambda: _env("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005").rstrip("/"))
    # T-887: no 1R or daily budget is read from the Orchestrator any more (PERSONAL_BUDGET_REFRESH_SECONDS is gone).
    # T-253: price alerts need a quote at most this old, taken inside the session (no alert from a stale or
    # off-session price). The positions read carries one timestamp (the server's fetch time of last_price).
    quote_max_age_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_QUOTE_MAX_AGE_SECONDS", 30))
    # T-1828 (T-1185 slice 3): the advisory levels are stored only in personal_trade_advice, not in the payload too.
    # Default off (owner: a data-path change ships switched off until proven live).
    advice_table_only: bool = field(
        default_factory=lambda: _env("PERSONAL_ADVICE_TABLE_ONLY", "false").lower() in {"1", "true", "yes"})
    # T-887 (owner 16 Oct 2026: no personal rules): the DAILY_BUDGET_LOW / DAILY_BUDGET_USED alerts and their switch
    # PERSONAL_DAILY_LIMIT_ALERT are removed with the personal daily budget (T-882).
    levels_retry_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_LEVELS_RETRY_SECONDS", 300))
    # T-1338: a new leg tracked on rule levels asks again this often, for plan_link_window_seconds after it was first
    # seen, whether MIA linked it to an idea (the Orchestrator worker links within ~30 s of the fill); a linked leg then
    # switches to that idea's plan before any alert fired on the rule levels
    plan_recheck_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_PLAN_RECHECK_SECONDS", 30))
    plan_link_window_seconds: float = field(
        default_factory=lambda: _float_env("PERSONAL_PLAN_LINK_WINDOW_SECONDS", 300))
    sync_min_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_SYNC_MIN_SECONDS", 10))
    http_timeout: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_HTTP_TIMEOUT_SECONDS", 10))
    # T-408 (live 8 Oct 2026: WATCH_LOST at 12:44:34, 12:58:10 and 12:58:31 IST, each a `marketmind update` restart):
    # the update restarts the server and the Tracker together, so the new Tracker's first poll (and the old one's last poll
    # while systemd stopped the server) got ConnectError and raised WATCH_LOST on the FIRST failed read. These are
    # operational timings, not market numbers:
    # - while the update's maintenance flag (scripts/marketmind.sh $MAINT) exists and is fresh, no WATCH_LOST;
    # - no WATCH_LOST in the warm-up after the Tracker starts, until its first successful read (or the grace ends);
    # - an outage must last `watch_lost_after_seconds` over at least `watch_lost_min_failures` failed reads.
    # A real outage (Kite session invalid, the server down) still raises ONE WATCH_LOST once these hold.
    maintenance_flag: Path = field(default_factory=lambda: Path(_env("MARKETMIND_MAINTENANCE_FLAG",
                                                                     "/var/lib/marketmind/maintenance")))
    # A flag older than this is ignored (a forgotten manual `marketmind maintenance on` never silences alerts long).
    maintenance_max_age_seconds: float = field(
        default_factory=lambda: _float_env("PERSONAL_MAINTENANCE_MAX_AGE_SECONDS", 900))
    watch_lost_startup_grace_seconds: float = field(
        default_factory=lambda: _float_env("PERSONAL_WATCH_LOST_STARTUP_GRACE_SECONDS", 120))
    watch_lost_after_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_WATCH_LOST_AFTER_SECONDS", 30))
    watch_lost_min_failures: float = field(default_factory=lambda: _float_env("PERSONAL_WATCH_LOST_MIN_FAILURES", 2))
    # T-408: a stored OPEN position missing from a successful read is closed only when the fills confirm the close or
    # this many consecutive successful reads (counted afresh after start and after any failed read) show it gone.
    close_confirm_reads: float = field(default_factory=lambda: _float_env("PERSONAL_CLOSE_CONFIRM_READS", 2))
    # T-360: empty = from config/session_schedule.yaml for the day (CAS era 09:15-15:40: F&O trades to 15:40); an
    # explicit env value is an operator override.
    session_open: str = field(default_factory=lambda: _env("PERSONAL_SESSION_OPEN_IST", ""))
    session_close: str = field(default_factory=lambda: _env("PERSONAL_SESSION_CLOSE_IST", ""))
    calendar_path: Path = field(default_factory=lambda: Path(_env(
        "MARKET_CALENDAR_PATH", str(Path(__file__).resolve().parents[1] / "config" / "market_calendar.json"))))


def session_bounds(cfg: PersonalConfig, day: date) -> tuple[time, time] | None:
    """Fill/quote window of ``day``: the schedule's trading window (T-360) unless the env overrides set one."""
    window = market_schedule.load().trading_window(day)
    if window is None:
        return None
    start = time.fromisoformat(cfg.session_open) if cfg.session_open else window[0]
    end = time.fromisoformat(cfg.session_close) if cfg.session_close else window[1]
    return start, end


_SCHEDULES: dict[str, tuple] = {}   # calendar path -> (file stamp, base schedule, schedule on that calendar)


def tracker_schedule(cfg: PersonalConfig) -> market_schedule.Schedule | None:
    """The session schedule on the Tracker's holiday calendar (``cfg.calendar_path``), parsed once per file version.

    Time-awareness audit G5 #12: ``market_open`` runs on every price read (the Trades page asks every second) and every
    worker pass, and re-read and re-parsed market_calendar.json each time. Now the parsed schedule is kept until the
    calendar's (mtime, size) or the default schedule (market_schedule.load, itself cached by mtime) changes.
    None: the calendar cannot be read (the callers fail closed)."""
    base = market_schedule.load()
    try:
        st = cfg.calendar_path.stat()
    except OSError:
        return None
    key, stamp = str(cfg.calendar_path), (st.st_mtime_ns, st.st_size)
    hit = _SCHEDULES.get(key)
    if hit is not None and hit[0] == stamp and hit[1] is base:
        return hit[2]
    try:
        calendar = json.loads(cfg.calendar_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sched = base.with_calendar(calendar)
    if len(_SCHEDULES) >= 8:
        _SCHEDULES.clear()
    _SCHEDULES[key] = (stamp, base, sched)
    return sched


def quiet_since(now: datetime, cfg: PersonalConfig) -> datetime | None:
    """market_schedule.quiet_since on the Tracker's calendar: the F&O close that began the current quiet spell (no
    price can move until the next pre-open); None while prices can move or the day is not verified (fail closed)."""
    sched = tracker_schedule(cfg)
    return market_schedule.quiet_since(now, sched) if sched is not None else None


def _closed_words(session: str) -> str:
    """T-2113: "Closed · 28 Oct", the one off-market label of a session's day net."""
    return f"Closed · {date.fromisoformat(session).strftime('%d %b').lstrip('0')}"


def positions_final_at(now: datetime, cfg: PersonalConfig) -> datetime | None:
    """When the account's positions stopped changing in this quiet spell: the end of that day's last trading phase
    (the CM post-close session) plus the bar settle (market_schedule.bars_final_at, day bars). None: prices can move
    or the day is not verified."""
    sched = tracker_schedule(cfg)
    return market_schedule.bars_final_at(now, sched, day_bars=True) if sched is not None else None


def market_open(now: datetime, cfg: PersonalConfig) -> tuple[bool, str]:
    """NSE session: market_schedule's one trading-day answer (T-956) on config/market_calendar.json (the same reader
    as the Orchestrator). An UNKNOWN day (no verified calendar year) counts as closed (fail-safe)."""
    sched = tracker_schedule(cfg)
    if sched is None:
        return False, "CALENDAR_UNAVAILABLE"
    local = now.astimezone(IST)
    state = sched.day_state(local.date())
    if state == market_schedule.UNKNOWN:
        return False, "CALENDAR_UNVERIFIED"
    if state != market_schedule.OPEN:
        return False, "MARKET_CLOSED_TODAY"
    bounds = session_bounds(cfg, local.date())
    if bounds is None:
        return False, "SCHEDULE_UNVERIFIED"
    if not bounds[0] <= local.time() <= bounds[1]:
        return False, "OUTSIDE_SESSION_HOURS"
    return True, "OPEN"


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def lots_of(quantity, lot_size, fallback=None):
    """Lots = |quantity| / lot_size of THIS record (a closed leg's quantity is the leg's opened quantity). The server's
    `lots` is the live net quantity of the row last read, so a leg scaled out to 1 lot before its last exit kept
    `lots: 1` with quantity 260 / lot 65 (live 8 Oct 2026). Not a whole number of lots, or unknown -> `fallback`."""
    qty, lot = _num(quantity), _num(lot_size)
    if not qty or not lot or lot <= 0:
        return fallback
    n = abs(qty) / lot
    return int(n) if n == int(n) else fallback


POSITION_FILTERS = ("all", "open", "closed")
POLL_FLOOR_SECONDS = 2.0   # never read Kite positions faster than this, whatever the environment says
# Time-awareness audit G5 #12: a failed account read while the market is quiet waits offhours_seconds x 2^(failures-1),
# at most this many times offhours_seconds (900 s x 16 = 4 h), so a logged-out weekend is a few reads, not 96 a day.
# A load control, not a market number.
OFFHOURS_BACKOFF_MAX = 16


def _superseded_carry_close(pos: dict, today: str, carried_today: set) -> bool:
    """An earlier session's record closed today with no fills while today's session holds a carried leg of the same
    contract: the first sync of the day closed it by mistake (T-405) and the carried leg is the real one. It is left
    out of today's view and day budget so the same position is never counted twice or blocks the budget as unknown."""
    if pos.get("status") != "CLOSED" or pos.get("pnl_basis") != "UNKNOWN_NO_FILLS":
        return False
    if pos.get("carried_into") == today:   # T-405: this record IS today's carried leg (closed in place), not a copy
        return False
    if pos.get("position_key") not in carried_today:
        return False
    session = pos.get("session_date") or _parse(pos["first_seen"]).astimezone(IST).date().isoformat()
    return session < today
_MINUS = "−"


def _indian(value: float, digits: int = 2) -> str:
    """en-IN grouping like the browser's toLocaleString('en-IN'): 1,23,456.78."""
    text = f"{abs(value):.{digits}f}"
    whole, _, frac = text.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return whole + (f".{frac}" if frac else "")


def _fmt_price(value: float | None) -> str:
    return _indian(value) if value is not None else "—"


def _fmt_rupees(value: float | None, signed: bool = True) -> str:
    if value is None:
        return "—"
    sign = ("+" if value > 0 else _MINUS if value < 0 else "") if signed else (_MINUS if value < 0 else "")
    return f"{sign}₹{_indian(abs(value))}"


def verdict_for(p: dict) -> dict | None:
    """THE verdict (R-083, T-253): HOLD / BOOK / EXIT from the technical rule stop, its trail and the targets ONLY,
    one implementation, server side; the clients render it and compute nothing. No TIGHTEN, no limit stop.

    Levels stay anchored to the leg's first entry: adding size changes the average and the quantity but never moves
    the stop or the targets (trade-analysis conclusion 8); only the rule's own trail raises the stop, and it never
    moves away from price. T1 on a single lot cannot be part-booked, so it is "T1 reached: trail stop at <level>"
    (the lifecycle rule moves the stop to entry at T1, or to the trail when one exists); BOOK is offered only with
    two or more lots. None without LTP, entry or stop: never invented. Sizing is separate (sizing_for)."""
    lv = p.get("levels") or {}
    ltp, entry, stop, trail = _num(p.get("ltp")), _num(p.get("anchor_entry")), _num(lv.get("stop")),         _num(lv.get("trailing_stop"))
    if entry is None:
        entry = _num(p.get("avg_price"))
    if ltp is None or stop is None or entry is None:
        return None
    qty = _num(p.get("quantity"))
    short = (qty is not None and qty < 0) or stop > entry
    s = -1 if short else 1
    targets = [t for t in (_num(v) for v in (lv.get("targets") if isinstance(lv.get("targets"), list) else [])) if t is not None]
    lots = _num(p.get("lots"))
    active = trail if trail is not None and s * (trail - stop) > 0 else stop
    if s * (ltp - active) <= 0:
        kind = "trailing stop" if trail is not None and active == trail else "stop"
        return {"action": "EXIT", "tone": "bad", "stop": active, "reason": "STOP",
                "headline": f"Exit — LTP {_fmt_price(ltp)} is at or through the {kind} {_fmt_price(active)}"}
    reached = sum(1 for t in targets if s * (ltp - t) >= 0)
    if targets and reached == len(targets):
        return {"action": "EXIT", "tone": "good", "stop": active, "reason": "ALL_TARGETS",
                "headline": f"Exit — every target reached (T{len(targets)} {_fmt_price(targets[-1])})"}
    if reached > 0:
        keep = active if s * (active - entry) >= 0 else entry   # the lifecycle rule: T1 moves the stop to entry
        keep = trail if trail is not None and s * (trail - keep) > 0 else keep
        nxt = f" · next T{reached + 1} {_fmt_price(targets[reached])}"
        if lots is None or lots < 2:
            return {"action": "HOLD", "tone": "good", "stop": keep, "reason": "TARGET_REACHED_SINGLE_LOT",
                    "headline": f"T{reached} reached: trail stop at {_fmt_price(keep)}{nxt}"}
        return {"action": "BOOK", "tone": "good", "stop": keep, "reason": "TARGET_REACHED",
                "headline": f"Book part at T{reached}; keep the rest with stop {_fmt_price(keep)}{nxt}"}
    return {"action": "HOLD", "tone": None, "stop": active, "reason": "WITHIN_RULES",
            "headline": f"Hold — stop {_fmt_price(active)}" + (f" · T1 {_fmt_price(targets[0])}" if targets else "")}


def sizing_for(p: dict) -> dict:
    """R-083: the held size as FACTS only (never a stop, an exit instruction or a judgement): risk_at_stop = held
    quantity x |average - rule stop| and one_lot_risk = one lot x the same distance, gross. T-887 (owner 16 Oct 2026: no
    personal rules): no 1R, lot count or OVER_BUDGET / SKIP_SIZE flag exists; any `risk.one_r` a caller passes is ignored.
    Unknown stop, average, quantity or lot size -> None (never a guess)."""
    lv = p.get("levels") or {}
    stop, avg = _num(lv.get("stop")), _num(p.get("avg_price"))
    qty = abs(_num(p.get("quantity")) or 0) or None
    lot = _num(p.get("lot_size")) or (1.0 if p.get("kind") == "EQUITY" else None)
    if None in (stop, avg, qty, lot):
        return {"risk_at_stop": None, "one_lot_risk": None}
    per_unit = abs(avg - stop)
    return {"risk_at_stop": round(per_unit * qty, 2), "one_lot_risk": round(per_unit * lot, 2)}


_CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


def advisory_limits(config_dir: Path | None = None) -> dict:
    """The personal-rule values the advisory list checks (read only; never a gate, D-006): risk.yaml
    entry.last_new_entry_time_ist, early_exit.yaml time_stop.last_exit_ist (plan exit) and guardrails.yaml
    trades_per_day (with its `enabled` flag; checked as information even when the guardrail cards are off). A file that
    cannot be read leaves its value None, and its rule is simply not checked."""
    import yaml
    base = config_dir or _CONFIG_DIR

    def read(name: str) -> dict:
        try:
            data = yaml.safe_load((base / name).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, yaml.YAMLError):
            return {}

    def hhmm(value) -> str | None:
        """'HH:MM', or (T-873 / T-874) a session-schedule anchor such as 'INDEX.close' kept as given and resolved per
        trade day by resolve_limit."""
        if isinstance(value, str) and len(value) == 5 and value[2] == ":":
            return value
        return value if isinstance(value, str) and "." in value else None

    risk, early, guard = read("risk.yaml"), read("early_exit.yaml"), read("guardrails.yaml")
    per_day = guard.get("trades_per_day")
    chase = (risk.get("entry") or {}).get("max_premium_chase_percent")
    # T-1525: the closed-trade rule review reads the same files: the chase limit (T-2122: the null opening window is
    # deleted; the entry window starts at the open). The session open is a market fact: closed_rule_review reads
    # it from market_schedule (batch 2 review, 24 Oct: it was risk.yaml idea_gate.market_open_ist, a second owner)
    return {"last_entry": hhmm((risk.get("entry") or {}).get("last_new_entry_time_ist")),
            "plan_exit": hhmm((early.get("time_stop") or {}).get("last_exit_ist")),
            "chase_pct": float(chase) if isinstance(chase, (int, float)) and not isinstance(chase, bool) else None,
            "trades_per_day": per_day if isinstance(per_day, int) and not isinstance(per_day, bool) else None,
            "guardrails_enabled": guard.get("enabled") is True}


def resolve_limit(value, day) -> str | None:
    """T-873 / T-874: 'HH:MM' as is; a session-schedule anchor ('INDEX.close') resolved for ``day`` (None if unknown)."""
    if not value or (len(str(value)) == 5 and str(value)[2] == ":"):
        return value or None
    if day is None:
        return None
    try:
        resolved = market_schedule.resolve_time(value, day)
    except Exception:  # noqa: BLE001 - an unreadable anchor: the rule is simply not checked
        return None
    return resolved.strftime("%H:%M") if resolved else None


def advisory_rules(p: dict, sizing: dict | None, limits: dict, *, entries_today: int | None,
                   after_close: bool) -> list[dict]:
    """Rules an OPEN leg broke (live 8 Oct: a 15:15 entry still showed "WITHIN_RULES"). ADVISORY ONLY (D-006): never
    blocks, never changes HOLD / BOOK / EXIT; listed so the UI can show them. Each item: {rule, text, source}.
    T-887: no rule is checked against a 1R (the personal 1R is removed, T-882); `sizing` is accepted and not judged."""
    out = []
    opened = _parse(p.get("opened_at")) if p.get("opened_at_basis") == "FIRST_FILL" else None
    at = opened.astimezone(IST).strftime("%H:%M") if opened else None
    day = opened.astimezone(IST).date() if opened else None
    last_entry = resolve_limit(limits.get("last_entry"), day)
    # T-874: the last entry is the end of continuous trading ([open, close)): an entry AT the boundary is outside it
    if at and last_entry and at >= last_entry:
        plan = resolve_limit(limits.get("plan_exit"), day)
        tail = f", at or after the plan exit {plan}" if plan and at >= plan else ""
        out.append({"rule": "late_entry", "text": f"entry {at} at or after the last entry time {last_entry}{tail}",
                    "source": "risk.yaml entry.last_new_entry_time_ist"})
    limit = limits.get("trades_per_day")
    if limit and entries_today is not None and entries_today > limit:
        out.append({"rule": "trades_today_over_limit", "text": f"{entries_today} entries today, limit {limit}"
                    + ("" if limits.get("guardrails_enabled") else " (guardrail cards are off; shown as information)"),
                    "source": "guardrails.yaml trades_per_day"})
    if str(p.get("product") or "").upper() == "NRML" and (p.get("carried") or after_close):
        out.append({"rule": "carried_overnight_nrml",
                    "text": "NRML position held past the session close: overnight gap risk; MIA rules are intraday",
                    "source": "MIA rules are intraday only by default"})   # D-001
    return out


# ── T-1525: the closed-trade rule review (KEPT / BROKEN), built once here; the Desk and Trades render review.checks ──
REVIEW_BASIS = ("your fills, the stop recorded at entry and the risk / exit-time settings (risk.yaml, early_exit.yaml); "
                "advisory, never a gate (D-006)")


# ── T-2031: THE anchor entry of a leg (the price its MIA rule levels are computed from), set in this one place ──
ANCHOR_FILLS = "LEG_FIRST_FILL"                  # the first fill of THIS leg (fills_basis first_entry_price)
ANCHOR_KITE = "KITE_AVERAGE_NO_EXIT_TODAY"       # Kite's net average, only while the contract had no exit today
ANCHOR_WAIT_REASON = ("waiting for this leg's own fills: Kite's average price of this contract includes legs already "
                      "closed today, so no MIA rule levels are asked for yet")
ANCHOR_FIX_REASON = ("the levels were computed from Kite's average price of the contract, which included legs closed "
                     "earlier today, not this leg's own entry")


def set_leg_anchor(pos: dict, leg: dict | None, *, exits_today: int | None = None,
                   now: datetime | None = None) -> bool:
    """Set ``anchor_entry`` of a leg from that leg's own fills, never from an earlier closed leg (T-2031, live 26 Oct:
    NIFTY26OCT22700PE leg 4 bought at 79.20 was anchored at Kite's blended 181.58 and got a stop of 149.80).

    * a fills leg: its first fill (kept once set from fills). A non-first leg anchored on Kite's average (a re-opened
      contract seen before its fills arrived, or a row stored before this rule) is corrected; levels computed from the
      wrong anchor are moved to ``levels_wrong_anchor`` and cleared, so an open leg asks for its own levels again.
    * no fills leg: Kite's net average only when the contract had no exit today (``exits_today`` = Kite's sold
      quantity for a long, bought for a short); otherwise no anchor (fail closed: no levels) until the fills arrive.
    Returns True when an anchor was corrected."""
    old = _num(pos.get("anchor_entry"))
    if leg is not None:
        first = _num(leg.get("first_entry_price"))
        if first is None:
            return False
        if old is None or old == first:
            pos.update(anchor_entry=first, anchor_basis=ANCHOR_FILLS, anchor_reason=None)
            return False
        if pos.get("anchor_basis") == ANCHOR_FILLS or int(leg.get("leg_no") or 1) <= 1:
            return False   # anchored to this leg's fills already / a first leg's Kite average is its own average
        pos["anchor_corrected"] = {"from": old, "to": first, "at": _iso(now) if now else None,
                                   "reason": ANCHOR_FIX_REASON}
        pos.update(anchor_entry=first, anchor_basis=ANCHOR_FILLS, anchor_reason=None)
        if pos.get("levels") or pos.get("levels_at_entry"):
            pos["levels_wrong_anchor"] = {"anchor_entry": old, "levels_at_entry": pos.get("levels_at_entry"),
                                          "stop": (pos.get("levels") or {}).get("stop"),
                                          "current_stop": pos.get("current_stop")}
            pos.update(levels=None, levels_at_entry=None, levels_requested_at=None, current_stop=None,
                       trail_state=None, targets_hit=0, peak=None, events_seen=[])
        return True
    if old is not None:
        return False
    if exits_today:
        pos.update(anchor_entry=None, anchor_basis=None, anchor_reason=ANCHOR_WAIT_REASON)
        return False
    avg = _num(pos.get("avg_price"))
    pos.update(anchor_entry=avg, anchor_basis=ANCHOR_KITE if avg is not None else None,
               anchor_reason=None if avg is not None else "no entry price for this leg yet")
    return False


def exits_today_of(row: dict | None, side: str | None) -> int | None:
    """Kite's quantity on the exit side of a contract today (sold for a long, bought for a short); None = not sent."""
    if not row:
        return None
    value = row.get("sell_quantity") if side == "BUY" else row.get("buy_quantity")
    return abs(int(value)) if isinstance(value, (int, float)) else None


def stop_side_problem(side: str | None, entry, stop) -> str | None:
    """A stop must sit on the loss side of the entry (below it for a long, above it for a short). The plain reason when
    it does not, so no wrong stop is ever shown or alerted (T-2031, fail closed); None when it is fine or unknown."""
    entry, stop = _num(entry), _num(stop)
    if entry is None or stop is None:
        return None
    long = side != "SELL"
    if (entry - stop if long else stop - entry) > 0:
        return None
    return (f"the MIA rule stop {stop:g} is {'at or above' if long else 'at or below'} the entry {entry:g} of this "
            f"{'long' if long else 'short'} leg (a stop must be {'below' if long else 'above'} the entry): no stop shown")


def entry_stop_problem(pos: dict) -> str | None:
    """Why the MIA rule stop recorded at entry is not this leg's own stop (anchor corrected from another leg's price,
    or a stop on the wrong side of the leg's own entry); None when it is valid or there is none."""
    at_entry = pos.get("levels_at_entry") or {}
    if _num(at_entry.get("stop")) is None:
        return ANCHOR_FIX_REASON if pos.get("anchor_corrected") and pos.get("levels_wrong_anchor") else None
    entry = pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price")
    return stop_side_problem(pos.get("side"), entry, at_entry.get("stop"))


def entry_stop_of(pos: dict) -> tuple[float | None, str | None, str | None]:
    """The stop trade R is measured from: the MIA rule stop recorded at entry, else the user's own stop as FIRST
    recorded (trader review, T-400). Returns (stop, source MIA_RULE | USER_AT_ENTRY, recorded at). T-2031: a MIA rule
    stop that is not this leg's own (``entry_stop_problem``) is never used."""
    at_entry = pos.get("levels_at_entry") or {}
    if _num(at_entry.get("stop")) is not None and entry_stop_problem(pos) is None:
        return _num(at_entry.get("stop")), "MIA_RULE", pos.get("opened_at")
    plan = pos.get("user_plan") or {}
    first = _num(plan.get("initial_stop"))
    if first is None:
        first = _num(plan.get("stop"))
    return (first, "USER_AT_ENTRY", plan.get("initial_set_at") or plan.get("set_at")) if first is not None \
        else (None, None, None)


def no_stop_reason_of(pos: dict) -> str:
    """Why a leg has no stop (6 Oct: the old NO_LEVELS hid WHY): it opened and closed between two reads, or its MIA rule
    levels request failed. Nothing is invented after the fact. T-2031: a stop that was not this leg's own says why."""
    problem = entry_stop_problem(pos)
    if problem:
        return problem
    if not pos.get("levels_requested_at"):
        return "opened and closed between two Tracker reads: no levels were requested"
    return "; ".join(str(r) for r in ((pos.get("levels") or {}).get("reasons") or [])[:2]) or "MIA rule levels were unavailable"


def closed_trade_risk(pos: dict) -> tuple[float | None, float | None]:
    """(entry anchor, trade risk in rupees) of a closed leg. T-512 (re-review D-01): the leg's own average entry (FIFO
    entry average), never the first lot's price, so the sign of R always matches the rupee result; risk =
    |anchor - stop recorded at entry| x closed quantity."""
    entry = _num(pos.get("entry_price")) if pos.get("entry_price") is not None else _num(pos.get("avg_price"))
    anchor = entry if entry is not None else _num(pos.get("anchor_entry"))
    stop = entry_stop_of(pos)[0]
    quantity = abs(pos.get("closed_quantity") or pos.get("quantity") or 0) or None
    risk = abs(anchor - stop) * quantity if None not in (anchor, stop, quantity) and anchor != stop else None
    return anchor, risk


R_BASIS = "R-multiple of the trade's own risk |average entry - stop recorded at entry|"


def closed_r(pos: dict, net: float | None) -> dict:
    """T-1813: THE trade R of a closed leg (gross from the exit price, net from the contract's net), the stop it is
    measured from and the risk per unit, so every reader (closed-trades analytics, positions, the Desk's Review card via
    /personal/closed) shows one figure and no reader keeps a stop rule of its own."""
    sign = 1 if pos.get("side") == "BUY" else -1
    exit_ = pos.get("exit_price")
    stop, stop_source, _ = entry_stop_of(pos)
    anchor, trade_risk = closed_trade_risk(pos)
    per_unit = abs(anchor - stop) if None not in (anchor, stop) and anchor != stop else None
    r_multiple = round(sign * (exit_ - anchor) / per_unit, 2) if per_unit and exit_ is not None else None
    return {"r_multiple": r_multiple, "r_gross": r_multiple,
            "r_net": round(net / trade_risk, 2) if net is not None and trade_risk else None,
            "r_basis": R_BASIS, "r_stop": stop, "r_stop_source": stop_source, "r_anchor": anchor,
            "risk_per_unit": per_unit, "trade_risk": trade_risk}


def exit_slip(pos: dict, event_types, quantity, trade_risk) -> dict | None:
    """How far a closed leg's exit went past the stop in force (only after a stop event): points, rupees and the share
    of the trade's OWN risk (T-887: no R against a personal 1R). None when the exit was not past the stop."""
    sign = 1 if pos.get("side") == "BUY" else -1
    exit_ = _num(pos.get("exit_price"))
    plan = pos.get("user_plan") or {}
    # T-2031: the MIA stop in force derives from the stop recorded at entry; when that was not this leg's own, only the
    # user's own stop can be judged
    mia_stop = None if entry_stop_problem(pos) else pos.get("current_stop")
    last_stop = _num(mia_stop) if mia_stop is not None else _num(plan.get("stop"))
    if None in (last_stop, exit_, quantity) or sign * (exit_ - last_stop) >= 0 or not STOP_HIT_KINDS & set(event_types):
        return None
    slip_rs = round(abs(last_stop - exit_) * quantity, 2)
    return {"points": round(abs(last_stop - exit_), 2), "rupees": slip_rs, "stop": last_stop,
            "of_trade_risk": round(slip_rs / trade_risk, 3) if trade_risk else None,
            "text": f"Exit {exit_:g} was {abs(last_stop - exit_):.2f} beyond the stop {last_stop:g}: "
                    f"{_fmt_rupees(slip_rs, signed=False)} slip"
                    + (f" ({slip_rs / trade_risk:.2f} of the trade's risk)" if trade_risk else "")}


def _ist(value) -> datetime | None:
    """An ISO time in IST; None when absent or not a time (an unreadable stamp leaves its check UNAVAILABLE)."""
    try:
        parsed = _parse(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return parsed.astimezone(IST) if parsed else None


def closed_rule_review(pos: dict, *, event_types, idea_linked: bool, limits: dict, slip: dict | None) -> dict:
    """The rule checks of ONE closed leg, from its fills, the stop recorded at entry and the settings only. Each check
    {id, label, status KEPT | BROKEN | N/A | UNAVAILABLE, detail}; `broken` names the broken ids, `verdict` is
    RULES_BROKEN / PARTLY_CHECKED / RULES_KEPT and `learn` names only the broken rules and their cost. Advisory only."""
    checks: list[dict] = []
    stop, source, stop_at = entry_stop_of(pos)
    opened, closed = _ist(pos.get("opened_at")), _ist(pos.get("closed_at"))
    entry_hm = opened.strftime("%H:%M") if opened else None
    exit_hm = closed.strftime("%H:%M") if closed else None
    # 1 stop recorded at entry
    problem = entry_stop_problem(pos)
    if stop is None and problem:   # T-2031: the system's levels were not this leg's own: not the trader's rule break
        checks.append({"id": "stop", "label": "Stop recorded at entry", "status": "UNAVAILABLE",
                       "detail": f"no valid MIA rule stop for this leg: {problem}"})
    elif stop is None:
        checks.append({"id": "stop", "label": "Stop recorded at entry", "status": "BROKEN",
                       "detail": f"no stop recorded: {no_stop_reason_of(pos)}; trade R is unknown"})
    else:
        when = _ist(stop_at)
        late = source == "USER_AT_ENTRY" and when and opened and when > opened
        checks.append({"id": "stop", "label": "Stop recorded at entry", "status": "KEPT",
                       "detail": (f"your stop {_fmt_price(stop)}, first recorded {when.strftime('%H:%M')} "
                                  f"({round((when - opened).total_seconds() / 60)} min after the entry {entry_hm})") if late
                       else f"{'MIA rule stop' if source == 'MIA_RULE' else 'your stop'} {_fmt_price(stop)}"})
    # 2 entry inside the window [open + opening minutes, last entry) (T-874: an entry AT the last entry is outside)
    day = opened.date() if opened else None
    opens_at = market_schedule.session_open_at(day) if day else None   # the continuous-session open of that day's era
    market_open = opens_at.strftime("%H:%M") if opens_at else None
    last_entry = resolve_limit(limits.get("last_entry"), day)
    if pos.get("carried") or pos.get("carried_into") or pos.get("opened_at_basis") == "CARRIED_FROM_EARLIER_SESSION":
        checks.append({"id": "window", "label": "Entry inside the entry window", "status": "N/A",
                       "detail": "carried from an earlier session"})
    elif not market_open or not last_entry:
        checks.append({"id": "window", "label": "Entry inside the entry window", "status": "UNAVAILABLE",
                       "detail": "the entry window (the session schedule's market open and risk.yaml's last new entry "
                                 "time) is not readable"})
    elif entry_hm is None:
        checks.append({"id": "window", "label": "Entry inside the entry window", "status": "UNAVAILABLE",
                       "detail": "entry time unknown"})
    else:
        h, m = (int(x) for x in market_open.split(":"))
        start = f"{h:02d}:{m:02d}"
        ok = start <= entry_hm < last_entry
        checks.append({"id": "window", "label": f"Entry inside {start}–{last_entry}", "status": "KEPT" if ok else "BROKEN",
                       "detail": f"entry {entry_hm} (risk.yaml last_new_entry_time_ist: the spot freezes at {last_entry})"})
    # 3 chase limit: needs the alert's entry, which the Orchestrator holds (never stored with the leg)
    chase = limits.get("chase_pct")
    label = f"Fill within the chase limit {chase:g}%" if chase is not None else "Fill within the chase limit"
    checks.append({"id": "chase", "label": label, "status": "UNAVAILABLE" if idea_linked else "N/A",
                   "detail": "the linked idea's entry is not stored with the leg (the Orchestrator's chase check on the "
                             "open row is the measured one)" if idea_linked else "personal trade, no MIA alert linked"})
    # 4 exit at or before the stop
    if stop is None:
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "N/A", "detail": "no stop recorded"})
    elif slip:
        tr = f" = {slip['of_trade_risk']:.2f} trade R" if slip.get("of_trade_risk") is not None else ""
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "BROKEN", "slip": slip,
                       "detail": f"exit {_fmt_price(_num(pos.get('exit_price')))} was {slip['points']:.2f} pts past the stop "
                                 f"{_fmt_price(slip['stop'])}: {_fmt_rupees(slip['rupees'], signed=False)}{tr}"})
    else:
        checks.append({"id": "exitStop", "label": "Exit at or before the stop", "status": "KEPT",
                       "detail": "stop reached; exit not past it" if STOP_HIT_KINDS & set(event_types) else "stop not reached"})
    # 5 exit before the plan time; an overnight hold is shown, not judged
    plan = resolve_limit(limits.get("plan_exit"), closed.date() if closed else None)
    if not plan:
        checks.append({"id": "plan", "label": "Exit before the plan time", "status": "UNAVAILABLE",
                       "detail": "the plan exit time (early_exit.yaml time_stop.last_exit_ist) is not readable"})
    elif opened and closed and opened.date() != closed.date():
        checks.append({"id": "plan", "label": f"Exit before the plan time {plan}", "status": "N/A",
                       "detail": f"held overnight ({pos.get('product') or 'product unknown'}: shown, not judged)"})
    elif exit_hm is None:
        checks.append({"id": "plan", "label": f"Exit before the plan time {plan}", "status": "UNAVAILABLE",
                       "detail": "exit time unknown"})
    else:
        checks.append({"id": "plan", "label": f"Exit before the plan time {plan}",
                       "status": "KEPT" if exit_hm <= plan else "BROKEN", "detail": f"exit {exit_hm} (early_exit.yaml)"})
    # 6 size
    checks.append({"id": "size", "label": "Size within the lots the cash allowed", "status": "UNAVAILABLE",
                   "detail": "sizing at entry is not stored with a closed leg"})
    broken = [c for c in checks if c["status"] == "BROKEN"]
    unchecked = [c for c in checks if c["status"] == "UNAVAILABLE"]

    def lesson(c: dict) -> str:
        if c["id"] == "exitStop":
            s = c["slip"]
            tr = f" ({s['of_trade_risk']:.2f} trade R)" if s.get("of_trade_risk") is not None else ""
            return (f"Exit past the stop cost {_fmt_rupees(s['rupees'], signed=False)}{tr}: exit with a limit order when "
                    "the stop is reached.")
        return {"stop": "No stop was recorded, so neither risk nor trade R could be measured: record a stop when you enter.",
                "window": f"Entry outside the entry window ({c['detail']}).",
                "plan": f"Exit after the plan time ({c['detail']})."}.get(c["id"], c["label"])
    return {"checks": checks, "broken": [c["id"] for c in broken],
            "verdict": "RULES_BROKEN" if broken else "PARTLY_CHECKED" if unchecked else "RULES_KEPT",
            "learn": " ".join(lesson(c) for c in broken) if broken else "Nothing broken.",
            "basis": REVIEW_BASIS}


GIVE_BACK_BASIS = ("today's CLOSED legs only, in exit order (FIFO from fills), net of charges (costs.yaml, per executed "
                   "order); the running total starts at 0 before the first exit; partial exits of open legs and open "
                   "P&L are not included (open P&L is shown separately)")


def peak_give_back(items: list[dict]) -> dict:
    """User decision 8 Oct 2026 (second risk opinion, docs/reviews/2026-10/risk-second-opinion-2026-10-08.md: a fact,
    no threshold, D-006): the day's highest running realised net and how much of it has been given back since.
    `items` are today's leg records with `status`, `realised` (gross FIFO), `costs` (charges of a closed leg) and
    `closed_at`. Unknown realised or charges on any closed leg make every figure None with the reason (never a partial
    figure presented as the day's). T-887: rupees and percent of the peak only, no R against a personal 1R."""
    out = {"peak_realised_net": None, "peak_realised_net_at": None, "realised_net_closed": None,
           "given_back_from_peak": None, "given_back_pct_of_peak": None, "entries_since_peak": None,
           "give_back_basis": GIVE_BACK_BASIS, "give_back_reason": None}
    closed = [i for i in items if i.get("status") == "CLOSED"]
    if any(_num(i.get("realised")) is None for i in closed):
        out["give_back_reason"] = "a closed leg has no fills (realised unknown)"
        return out
    if any(_num(i.get("costs")) is None for i in closed):
        out["give_back_reason"] = "charges unknown for a closed leg (costs.yaml unreadable or leg incomplete)"
        return out
    if any(_parse(i.get("closed_at")) is None for i in closed):
        out["give_back_reason"] = "a closed leg has no close time"
        return out
    running, peak, peak_at = 0.0, 0.0, None
    for leg in sorted(closed, key=lambda i: _parse(i["closed_at"])):
        running += float(leg["realised"]) - float(leg["costs"])
        if running > peak + 1e-9:
            peak, peak_at = running, leg["closed_at"]
    given = round(peak - running, 2)
    peak_time = _parse(peak_at) if peak_at else None
    # T-993 (1): the trades opened after the day's best point (a carried-in leg is not an entry of today)
    since = (sum(1 for i in items if not i.get("carried") and (_opened(i) or peak_time) > peak_time)
             if peak_time else None)
    out.update(peak_realised_net=round(peak, 2), peak_realised_net_at=_iso(peak_time),
               realised_net_closed=round(running, 2), given_back_from_peak=given,
               given_back_pct_of_peak=round(given / peak * 100, 1) if peak > 0 else None, entries_since_peak=since)
    return out


def _opened(rec: dict) -> datetime | None:
    return _parse(rec.get("opened_at")) or _parse(rec.get("first_seen"))


def _net(rec: dict) -> float | None:
    """A CLOSED leg's net (realised - charges); None when either is unknown."""
    realised, costs = _num(rec.get("realised")), _num(rec.get("costs"))
    return None if realised is None or costs is None else realised - costs


# T-993 (owner 17 Oct, T-981: quick re-entries lose): the "just exited" card's window. A display window for a fact
# about his own trades, never a gate or a limit (D-006); the owner named 5 minutes.
REENTRY_WINDOW_MINUTES = 5
REENTRY_BASIS = ("your stored legs: a re-entry is a leg opened within the window after another leg's exit on the same "
                 "session day (any contract); won = closed with net > 0 after charges (costs.yaml); open re-entries "
                 "are not counted and legs with unknown P&L are left out and counted")
GAVE_BACK_DAYS_SHOWN = 30   # T-993 (7): the most recent session days in the per-day gave-back record (display)


def reentry_record(records_by_day: dict[str, list[dict]], window_minutes: int = REENTRY_WINDOW_MINUTES) -> dict | None:
    """T-993 (2): his own re-entry record, e.g. "re-entries within 5 min of an exit: 1 of 7 won". A fact about his
    trades, never advice or a block (D-006). None when no closed re-entry has a known net (omitted, never guessed)."""
    window = timedelta(minutes=window_minutes)
    n = won = unknown = 0
    days: list[str] = []
    for day, recs in records_by_day.items():
        exits = [at for at in (_parse(r.get("closed_at")) for r in recs if r.get("status") == "CLOSED") if at]
        for rec in recs:
            opened = _opened(rec)
            if opened is None or rec.get("status") != "CLOSED" \
                    or not any(timedelta(0) <= opened - at <= window for at in exits):
                continue
            net = _net(rec)
            if net is None:
                unknown += 1
                continue
            n, won = n + 1, won + (net > 0)
            if day not in days:
                days.append(day)
    if not n:
        return None
    text = (f"re-entries within {window_minutes} min of an exit: {won} of {n} won"
            + (f" ({unknown} with unknown P&L left out)" if unknown else ""))
    return {"window_minutes": window_minutes, "reentries": n, "won": won, "unknown": unknown, "days": sorted(days),
            "text": text, "basis": REENTRY_BASIS}


def gave_back_days(records_by_day: dict[str, list[dict]], limit: int = GAVE_BACK_DAYS_SHOWN) -> list[dict]:
    """T-993 (7): per session day, the day's best running realised net and how much was given back by the close of
    the last leg (``peak_give_back`` on that day's legs), newest first, so any future threshold comes from his own
    history. A day with an unknown figure keeps its reason."""
    out = []
    for day in sorted(records_by_day, reverse=True)[:limit]:
        fact = peak_give_back(records_by_day[day])
        out.append({"day": day, "peak": fact["peak_realised_net"], "peak_at": fact["peak_realised_net_at"],
                    "end": fact["realised_net_closed"], "given_back": fact["given_back_from_peak"],
                    "given_back_pct": fact["given_back_pct_of_peak"], "reason": fact["give_back_reason"]})
    return out


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _day_range(days: list[str]) -> str:
    if not days:
        return ""
    a, b = date.fromisoformat(min(days)), date.fromisoformat(max(days))
    if a == b:
        return f"{a.day} {a:%b}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}-{b.day} {b:%b}"
    return f"{a.day} {a:%b} - {b.day} {b:%b}"


ENTRIES_HISTORY_BASIS = ("your stored legs, per session day in entry order (first fill; carried-in legs are entries of "
                         "the day they opened); closed legs only, net of charges (costs.yaml); legs without fills or "
                         "charges are left out and counted")


def entries_history(records_by_day: dict[str, list[dict]], limit: int) -> dict | None:
    """Own-data fact for the advisory trade-count flag: the total net result of the entries numbered limit+1 and later
    on each stored day. `records_by_day`: session day -> that day's entry records (carried-in duplicates excluded),
    each with `opened_at`/`first_seen`, `status`, `realised` and `costs`. None when no closed leg past the limit has a
    known net (the number is then omitted, never guessed)."""
    total, legs, unknown, days = 0.0, 0, 0, []
    for day, recs in records_by_day.items():
        ordered = sorted(recs, key=lambda r: (_parse(r.get("opened_at")) or _parse(r.get("first_seen"))
                                              or datetime.max.replace(tzinfo=timezone.utc)))
        late = [r for r in ordered[limit:] if r.get("status") == "CLOSED"]
        known = [r for r in late if _num(r.get("realised")) is not None and _num(r.get("costs")) is not None]
        unknown += len(late) - len(known)
        if known:
            days.append(day)
            legs += len(known)
            total += sum(float(r["realised"]) - float(r["costs"]) for r in known)
    if not legs:
        return None
    total = round(total, 2)
    span = _day_range(days)
    text = (f"trades {limit + 1}+ {'lost' if total < 0 else 'made'} {_fmt_rupees(abs(total), signed=False)} in total "
            f"on {span}" + (f" ({unknown} leg{'s' if unknown != 1 else ''} with unknown P&L left out)" if unknown else ""))
    return {"from_trade": limit + 1, "total_net": total, "legs": legs, "legs_unknown": unknown, "days": sorted(days),
            "span": span, "text": text, "basis": ENTRIES_HISTORY_BASIS}


def entries_advisory(entries_today: int | None, limit: int | None, history: dict | None,
                     guardrails_enabled: bool) -> dict:
    """ADVISORY trade-count flag (D-006; user 8 Oct 2026: from the 10th entry). Information only: never a block."""
    out = {"limit": limit, "entries_today": entries_today, "reached": False, "text": None, "history": history,
           "guardrails_enabled": guardrails_enabled, "source": "guardrails.yaml trades_per_day",
           "basis": "entry = a leg opened today (first fill); legs carried in from an earlier day are not entries",
           "label": None}
    if not limit or entries_today is None:
        return out
    out["label"] = f"{entries_today} of {limit} entries today (advisory)"
    if entries_today >= limit:
        out["reached"] = True
        out["text"] = (f"{_ordinal(entries_today)} entry today — your advisory limit is {limit}"
                       + (f"; {history['text']}" if history else "") + ". Information only: nothing is blocked.")
    return out


LEVEL_RULE = ("One stop per position, by precedence (owner 26 Oct, T-2003): your own plan stop, else your broker GTT stop, "
              "else MIA's rule stop (with its trail); `in_force` names the one in force and its source. MIA's own levels "
              "stay beside it for reference")
STOP_PRECEDENCE = ("USER_PLAN", "BROKER_GTT", "MIA_RULE")
STOP_SOURCE_LABEL = {"USER_PLAN": "your plan stop", "BROKER_GTT": "your broker GTT stop", "MIA_RULE": "MIA rule stop"}


def _gtt_level(pos: dict, label: str) -> float | None:
    """The one broker GTT trigger of ``label`` that covers the whole open quantity; two DIFFERENT covering triggers
    give no single level (code review 23 Oct #8: two equal ones, a duplicate left by a modify, are one level)."""
    broker = pos.get("broker_gtt") or {}
    triggers = (broker.get("triggers") or []) if broker.get("status") == "AVAILABLE" else []
    values = {_num(t.get("trigger")) for t in triggers if t.get("label") == label and t.get("covers_position")}
    values.discard(None)
    return values.pop() if len(values) == 1 else None


def stop_in_force(pos: dict) -> dict:
    """T-2003 (26 Oct: the open NIFTY 22700PE showed 133.4 on the Tracker, 89.6 as the GTT risk stop and "no plan" on
    the monitor): THE stop of an open leg, read by the Tracker (risk, day facts), the monitor and the Desk through
    ``level_sources.in_force`` / ``risk_now``. Precedence (owner): the owner's own plan stop > the broker GTT stop
    (covering the whole quantity) > MIA's rule stop with its trail. {stop, source, label}; all None when none exists."""
    levels = pos.get("levels") or {}
    rule = _num(pos.get("current_stop")) if levels.get("status") == "AVAILABLE" or levels.get("status") is None else None
    found = {"USER_PLAN": _num((pos.get("user_plan") or {}).get("stop")), "BROKER_GTT": _gtt_level(pos, "STOP_TRIGGER"),
             "MIA_RULE": rule}
    source = next((s for s in STOP_PRECEDENCE if found[s] is not None), None)
    return {"stop": found[source] if source else None, "source": source,
            "label": STOP_SOURCE_LABEL.get(source) if source else None}


def level_sources(pos: dict) -> dict:
    """T-1311 (owner 22 Oct: "system should keep its own sl and mine for reference"; "sl should stay unified across"):
    the ONE level block of an open leg, read by every view (Desk row, Trades, /chart, alerts). ``mia`` is the SL and
    targets (MIA_RULE: the rule or adopted-plan levels, the trailed stop as current_stop); ``yours`` is the owner's own
    broker GTT triggers and own stop with their source and time. Before, the Desk row mixed them (SL = MIA 4.05, T1 =
    GTT 11.00) and the Orchestrator monitor's current_stop was the risk stop (the farther of MIA / own / GTT stop)."""
    levels = pos.get("levels") or {}
    available = levels.get("status") == "AVAILABLE"
    initial, current = (_num(levels.get("stop")), _num(pos.get("current_stop"))) if available else (None, None)
    broker = pos.get("broker_gtt") or {}
    user = pos.get("user_plan") or {}
    return {"rule": LEVEL_RULE, "in_force": stop_in_force(pos),
            "mia": {"source": "MIA_RULE", "status": levels.get("status"), "basis": levels.get("basis"),
                    "method": levels.get("method"), "stop": current, "initial_stop": initial,
                    "trailed": None not in (current, initial) and current != initial,
                    "targets": list(levels.get("targets") or []) if available else []},
            "yours": {"source": "BROKER_GTT", "gtt_status": broker.get("status"), "gtt_as_of": broker.get("as_of"),
                      "gtt_stop": _gtt_level(pos, "STOP_TRIGGER"), "gtt_target": _gtt_level(pos, "TARGET_TRIGGER"),
                      "own_stop": _num(user.get("stop")), "own_stop_source": "USER_PLAN" if _num(user.get("stop")) is not None else None}}


OWN_PLAN_SOURCE_MAX = 40   # characters of the owner's "where the idea came from" label (display only)


def _plan_exit_at(value: str, now: datetime) -> str:
    """T-1906: the owner's plan exit 'HH:MM' (IST, today) as an ISO time; inside today's trading window from
    config/session_schedule.yaml and still ahead. ValueError (422) otherwise; a day with no schedule row refuses."""
    try:
        hm = time.fromisoformat(str(value).strip())
    except ValueError:
        raise ValueError("exit time must be HH:MM (IST)") from None
    day = now.astimezone(IST).date()
    window = market_schedule.load().trading_window(day)
    if window is None:
        raise ValueError(f"no trading session schedule for {day}: a plan exit time cannot be checked")
    if not window[0] <= hm.replace(second=0, microsecond=0) <= window[1]:
        raise ValueError(f"exit time must be inside today's session {window[0]:%H:%M}-{window[1]:%H:%M} IST")
    at = datetime.combine(day, hm.replace(second=0, microsecond=0), IST)
    if at <= now:
        raise ValueError(f"exit time {at:%H:%M} has already passed")
    return at.isoformat()


def _plan_source(value) -> str | None:
    """T-1906: the owner's label for where an own trade came from ("Liquide", "my own idea"); trimmed, bounded."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    if len(text) > OWN_PLAN_SOURCE_MAX:
        raise ValueError(f"source must be at most {OWN_PLAN_SOURCE_MAX} characters")
    return text or None


def own_plan(pos: dict) -> dict | None:
    """T-1906: the owner's own plan when it drives this position's alerts: a recorded stop on a leg that has no
    MarketMind idea plan behind it (levels basis not APPROVED_PLAN / ALERTED_IDEA_PLAN). A linked idea keeps its plan."""
    plan = pos.get("user_plan") or {}
    if _num(plan.get("stop")) is None or (pos.get("levels") or {}).get("basis") in PLAN_BASES:
        return None
    return plan


def _local(base: str) -> None:
    parsed = urlparse(base)
    if parsed.hostname in LOCAL_HOSTS and parsed.scheme in {"http", "https"}:
        return
    # In Docker, service DNS is private to the un-published backend network.
    # Permit only the exact internal MIA service origins used by Tracker.
    docker_service = (
        os.getenv("MARKETMIND_DOCKER_NETWORK", "").strip() == "1"
        and parsed.scheme == "http"
        and (parsed.hostname, parsed.port) in {("server", 8000), ("decisions", 8001), ("live-signals", 8005)}
        and not parsed.username
        and not parsed.password
        and parsed.path in ("", "/")
        and not parsed.query
        and not parsed.fragment
    )
    if not docker_service:
        raise ValueError("Personal trades use configured local MIA services only")


def position_key(row: dict) -> str:
    return f"{row.get('exchange')}|{row.get('tradingsymbol')}|{row.get('product')}"


def stable_id(key: str, opened_day: str) -> str:
    return sha256(f"{SOURCE}|{key}|{opened_day}".encode()).hexdigest()[:16]


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def broker_gtt_for(position: dict, snapshot: dict) -> dict:
    """Broker triggers are display evidence, never MIA risk levels or fills."""
    result = {"status": snapshot.get("status", "UNAVAILABLE"), "as_of": snapshot.get("as_of"), "triggers": []}
    quantity = _num(position.get("quantity"))
    if result["status"] != "AVAILABLE" or not quantity:
        return result
    for item in snapshot.get("items", []):
        if item.get("status") != "active" or any(item.get(k) != position.get(k) for k in ("exchange", "tradingsymbol")):
            continue
        if item.get("instrument_token") is not None and position.get("instrument_token") is not None and item["instrument_token"] != position["instrument_token"]:
            continue
        legs = item.get("legs") or []
        valid = [leg for leg in legs if all(leg.get(k) == position.get(k) for k in ("exchange", "tradingsymbol", "product"))
                 and leg.get("transaction_type") == ("SELL" if quantity > 0 else "BUY")
                 and (_num(leg.get("quantity")) or 0) > 0 and (_num(leg.get("trigger")) or 0) > 0
                 and (_num(leg.get("price")) or 0) > 0]
        paired = item.get("type") == "two-leg" and len(valid) == len(legs) == 2
        average = _num(position.get("average_price"))
        ordered = sorted(valid, key=lambda leg: leg["trigger"], reverse=quantity < 0)
        for index, leg in enumerate(ordered):
            label = "STOP_TRIGGER" if paired and index == 0 else "TARGET_TRIGGER" if paired else "EXIT_TRIGGER"
            if not paired and average is not None and average > 0:
                direction = (1 if quantity > 0 else -1) * (leg["trigger"] - average)
                label = "STOP_TRIGGER" if direction < 0 else "TARGET_TRIGGER" if direction > 0 else "EXIT_TRIGGER"
            result["triggers"].append({"id": item.get("id"), "trigger": leg["trigger"], "price": leg["price"],
                                       "quantity": leg["quantity"], "covers_position": leg["quantity"] >= abs(quantity),
                                       "label": label, "role_basis": "OCO_EXIT_PAIR" if paired else "CURRENT_POSITION_AVERAGE" if label != "EXIT_TRIGGER" else "UNCLASSIFIED_EXIT"})
    if not result["triggers"]:
        result["status"] = "NO_MATCHING_ACTIVE_EXIT"
    return result


def positions_signature(body: dict) -> tuple:
    """T-1556: what a fill changes in a positions read (net, bought and sold quantity per contract). A change no order
    update announced puts the Tracker back on today's cadence for a burst and re-reads fills and GTTs at once."""
    return tuple(sorted((str(r.get("exchange")), str(r.get("tradingsymbol")), str(r.get("product")),
                         r.get("quantity"), r.get("buy_quantity"), r.get("sell_quantity"))
                        for r in body.get("net") or [] if isinstance(r, dict)))


class PersonalTracker(LivePriceMixin):
    def __init__(self, repo, cfg: PersonalConfig | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 reads_cfg: "account_reads.AccountReadsConfig | None" = None):
        self.repo, self.cfg, self.transport = repo, cfg or PersonalConfig(), transport
        # T-1556: which account reads a pass makes (config/tracker.yaml `tracker.account_reads`, default poll = today)
        self.reads_cfg = reads_cfg or account_reads.load_config(
            quote_max_age_seconds=self.cfg.quote_max_age_seconds)
        self.reads = account_reads.AccountReadSchedule(self.reads_cfg)
        self.order_feed: account_reads.OrderUpdateFeed | None = None
        self.on_order_update: list = []   # extra listeners (the order-book recorder's "read now")
        self._account_wake = asyncio.Event()
        self._last_gtts: dict | None = None
        self._last_fills: list[dict] | None = None
        self._positions_sig: tuple | None = None
        self._last_positions_read: float | None = None   # monotonic; POLL_FLOOR_SECONDS spacing holds for events too
        self.state: dict[str, Any] = {"last_sync_at": None, "last_sync_status": None, "last_error": None,
                                      "market": None}
        self._lock = asyncio.Lock()
        self._ready = False
        self._last_manual: float | None = None
        # T-914: a pending "read now" request (the server after a Kite login) and when the last one was accepted.
        self._sync_requested = False
        self._last_request: float | None = None
        self._quote_at: datetime | None = None
        # T-408: warm-up, outage and missing-position state of THIS process (lost on restart by design: a restarted
        # Tracker starts in warm-up and counts reads afresh).
        self._started_at: datetime | None = None
        self._had_ok = False
        self._outage: dict[str, Any] | None = None
        # T-1467: a failing positions read is ONE warning per outage and one recovery line, not one per poll
        self._read_incident = IncidentLog(log, "personal_positions_unavailable")
        # Time-awareness audit G5 #12: failed off-hours account reads in a row (the back-off while the market is quiet)
        self._offhours_failures = 0
        self._missing: dict[str, int] = {}
        self.beat: Any = lambda: None   # T-261: the Tracker's supervisor heartbeat, called once per worker pass
        self.report: Any = lambda error=None: None   # T-1002: the supervisor's pass report (raised errors only)

    # ── storage (Tracker DB through TradeRepository.connect: WAL + busy_timeout) ──
    def initialize(self) -> None:
        if not self._ready:
            from trade_tracker.personal_migrations import ensure_personal_schema
            ensure_personal_schema(self.repo.database_path)
            self._ready = True

    def _open_rows(self, conn) -> dict[str, dict]:
        rows = conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchall()
        return {p["position_key"]: p for p in trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])}

    def _save(self, conn, pos: dict, now: datetime) -> None:
        conn.execute("INSERT OR REPLACE INTO personal_positions (id, position_key, status, opened_at, first_seen,"
                     " closed_at, updated_at, payload) VALUES (?,?,?,?,?,?,?,?)",
                     (pos["id"], pos["position_key"], pos["status"], pos.get("opened_at"), pos["first_seen"],
                      pos.get("closed_at"), _iso(now),
                      json.dumps(trade_advice.payload_of(pos, self.cfg.advice_table_only), sort_keys=True,
                                 allow_nan=False)))
        trade_advice.record(conn, pos, _iso(now))   # T-1185: the advice, versioned apart from the fill facts
        carry_day = pos.get("carry_day") or {}
        session = carry_day.get("day")
        if session:
            today = self._today(pos, session)
            facts = {"carry": {k: carry_day.get(k) for k in
                               ("quantity", "carry_price", "prev_close", "prev_close_source", "closed_quantity",
                                "reason")},
                     "carry_in": pos.get("carry_in"), "pnl_today": today["pnl_today"],
                     "pnl_today_basis": today["pnl_today_basis"], "pnl_today_reason": today["pnl_today_reason"],
                     "realised_today": today["realised_today"], "unrealised_today": today["unrealised_today"]}
            conn.execute("INSERT INTO personal_carry_outcomes(position_id, session, facts_json, updated_at) "
                         "VALUES (?,?,?,?) ON CONFLICT(position_id, session) DO UPDATE SET "
                         "facts_json=excluded.facts_json, updated_at=excluded.updated_at",
                         (pos["id"], session, json.dumps(facts, sort_keys=True, allow_nan=False), _iso(now)))

    def _emit(self, conn, pos: dict, type_: str, discriminator: str, price: float | None, now: datetime,
              text: str, extra: dict | None = None) -> bool:
        """Insert once; an existing event_id means it was already raised (dedupe across polls and restarts).
        ``extra``: event-specific payload keys (T-1115: a trail move's previous / new stop, a trailed stop's history)."""
        event_id = sha256(f"{pos['id']}|{type_}|{discriminator}".encode()).hexdigest()[:24]
        levels = pos.get("levels") or {}
        quote_at, quote_basis = self._price_time(pos)   # a live tick's Kite time, else the server's REST fetch time
        payload = {"event_id": event_id, "category": CATEGORY, "source": SOURCE, "mode": "PERSONAL",
                   "event_type": type_, "position_id": pos["id"], "tradingsymbol": pos["tradingsymbol"],
                   "exchange": pos["exchange"], "underlying": pos.get("underlying"), "kind": pos.get("kind"),
                   "side": pos.get("side"), "quantity": pos.get("quantity"), "price": price,
                   # T-218: the inbox card needs the contract and the average price (not the current premium).
                   "avg_price": pos.get("avg_price"),
                   "contract": {"tradingsymbol": pos["tradingsymbol"], "exchange": pos["exchange"],
                                "underlying": pos.get("underlying"), "option_type": pos.get("option_type"),
                                "strike": pos.get("strike"), "expiry": pos.get("expiry"),
                                "lot_size": pos.get("lot_size"),
                                "label": pos.get("display_name") or pos["tradingsymbol"]}
                   if pos.get("kind") in ("OPTION", "FUTURE") else None,
                   "event_timestamp": _iso(now),
                   # T-253: alert latency = quote time vs emitted time (the positions read carries one timestamp,
                   # The server's fetch time of last_price; the Kite quote itself has none).
                   "quote_at": _iso(quote_at), "emitted_at": _iso(now), "quote_basis": quote_basis,
                   "price_source": pos.get("price_source"),
                   "latency_seconds": round((now - quote_at).total_seconds(), 1) if quote_at else None,
                   "leg_no": pos.get("leg_no"),
                   "levels": {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation", "method",
                                                         "label", "config_version")},
                   "current_stop": pos.get("current_stop"),
                   "provenance": _provenance(),   # T-365: code commit + effective config id that raised it
                   "message": f"{PREFIX}. {text}", **(extra or {})}
        cursor = conn.execute("INSERT OR IGNORE INTO personal_events (event_id, position_id, type, at, payload)"
                              " VALUES (?,?,?,?,?)", (event_id, pos["id"], type_, _iso(now),
                                                      json.dumps(payload, sort_keys=True, allow_nan=False)))
        return cursor.rowcount == 1

    def _new_id(self, key: str, first_day: str) -> str:
        """Stable id from tradingsymbol+exchange+product+opened date; a re-open the same day gets #2, #3..."""
        with self.repo.connect() as conn:
            for n in range(1, 1000):
                candidate = stable_id(key, first_day if n == 1 else f"{first_day}#{n}")
                if not conn.execute("SELECT 1 FROM personal_positions WHERE id=?", (candidate,)).fetchone():
                    return candidate
        raise RuntimeError("too many re-opened positions for one key and day")

    def events_for(self, position_id: str) -> list[dict]:
        self.initialize()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_events WHERE position_id=? ORDER BY at, rowid",
                                (position_id,)).fetchall()
        return [json.loads(r["payload"]) for r in rows]

    def carry_outcomes_for(self, position_id: str) -> list[dict]:
        self.initialize()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT session, facts_json, updated_at FROM personal_carry_outcomes "
                                "WHERE position_id=? ORDER BY session", (position_id,)).fetchall()
        return [{"session": row["session"], "facts": json.loads(row["facts_json"]),
                 "updated_at": row["updated_at"]} for row in rows]

    def idea_link_for(self, position_id: str) -> dict | None:
        self.initialize()
        with self.repo.connect() as conn:
            row = conn.execute("SELECT event_id, action, idea_id, recorded_at "
                               "FROM personal_idea_link_events WHERE position_id=? "
                               "ORDER BY rowid DESC LIMIT 1", (position_id,)).fetchone()
        if row is None or row["action"] == "UNLINK":
            return None
        return {"event_id": row["event_id"], "idea_id": row["idea_id"], "recorded_at": row["recorded_at"]}

    def record_idea_link(self, position_id: str, body: dict) -> dict | None:
        """Record the user's explicit personal-trade link to an idea; this is annotation only."""
        action = str(body.get("action") or "").upper()
        if action not in ("LINK", "UNLINK"):
            raise ValueError("action must be LINK or UNLINK")
        idea_id = str(body.get("idea_id") or "").strip() or None
        if action == "LINK" and (not idea_id or len(idea_id) > 120):
            raise ValueError("idea_id is required for a link and must be at most 120 characters")
        if action == "UNLINK":
            idea_id = None
        self.initialize()
        with self.repo.connect() as conn:
            if not conn.execute("SELECT 1 FROM personal_positions WHERE id=?", (position_id,)).fetchone():
                raise LookupError("personal trade not found")
            conn.execute("INSERT INTO personal_idea_link_events(event_id, position_id, action, idea_id, "
                         "recorded_at) VALUES (?,?,?,?,?)",
                         (uuid.uuid4().hex, position_id, action, idea_id, _iso(datetime.now(timezone.utc))))
        return self.idea_link_for(position_id)

    # ── upstream HTTP (local MIA services only) ──
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.cfg.http_timeout, transport=self.transport)

    async def _fetch_positions(self, client: httpx.AsyncClient) -> dict:
        _local(self.cfg.server_base)
        response = await client.get(self.cfg.server_base + "/broker/kite/positions")
        if response.status_code != 200:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise RuntimeError(f"MarketMind server positions HTTP {response.status_code}: {detail or 'unavailable'}")
        body = response.json()
        if body.get("status") != "AVAILABLE" or not isinstance(body.get("open"), list) \
                or not isinstance(body.get("net"), list):
            raise RuntimeError("MarketMind server positions body incomplete")
        return body

    async def _underlying(self, client: httpx.AsyncClient, symbol: str | None, now: datetime) -> dict:
        """Underlying LTP and ATR(14) per timeframe from the signal engine (loopback).

        Unknown or stale quotes carry a reason and no price/as-of/source, so callers cannot mistake an old spot for
        a current one.
        """
        def unavailable(reason: str) -> dict:
            return {"ltp": None, "as_of": None, "source": None, "reason": reason, "atr": {}}

        if not symbol:
            return unavailable("underlying symbol is unavailable")
        try:
            _local(self.cfg.signal_engine_base)
            signal_symbol = _signal_engine_symbol(symbol)
            response = await client.get(f"{self.cfg.signal_engine_base}/indicators/{quote(signal_symbol, safe='')}")
        except (httpx.HTTPError, ValueError) as exc:
            return unavailable(f"Signal Engine request failed ({type(exc).__name__})")
        if response.status_code != 200:
            try:
                error = (response.json() or {}).get("error")
            except (ValueError, AttributeError):
                error = None
            why = {"UNKNOWN_SYMBOL": f": {signal_symbol} is not in its universe",
                   "INVALID_SYMBOL": f": it refused the name {signal_symbol}"}.get(error, "")
            return unavailable(f"Signal Engine returned HTTP {response.status_code}{why}")
        try:
            body = response.json()
        except ValueError:
            return unavailable("Signal Engine returned invalid JSON")
        if not isinstance(body, dict):
            return unavailable("Signal Engine response is not an object")
        # T-1319: the price's own tick time when the engine sends it (`as_of` is the response time, so a frozen feed
        # looked fresh: live 22 Oct, NIFTY 22,750.90 after its ticks stopped at 11:21 -> false STOP_HIT on two PEs)
        price_block = body.get("price") if isinstance(body.get("price"), dict) else {}
        stamp = price_block["ltp_at"] if "ltp_at" in price_block else body.get("as_of")
        as_of = _parse(stamp) if isinstance(stamp, str) else None
        if as_of is None:
            return unavailable("Signal Engine quote timestamp is unavailable")
        age = abs((now - as_of).total_seconds())
        if age > self.cfg.quote_max_age_seconds:
            return unavailable(f"Signal Engine quote is stale ({age:.1f}s old)")
        ltp = _num((body.get("price") or {}).get("ltp"))
        if ltp is None or ltp <= 0:
            return unavailable("Signal Engine underlying LTP is missing or not positive")
        tfs = body.get("tf") if isinstance(body.get("tf"), dict) else {}
        return {"ltp": ltp, "as_of": body.get("as_of"), "source": "SIGNAL_ENGINE", "reason": None,
                "atr": {tf: _num((v or {}).get("atr14")) for tf, v in tfs.items() if isinstance(v, dict)},
                # T-2005: the last CLOSED bar's close per timeframe (the engine's indicators are closed-bar values)
                "close": {tf: _num((v or {}).get("close")) for tf, v in tfs.items() if isinstance(v, dict)}}

    async def _levels(self, client: httpx.AsyncClient, pos: dict, trail_state: dict | None = None,
                      plan_check: bool = False) -> dict:
        _local(self.cfg.orchestrator_base)
        request = {"kind": pos.get("kind"), "tradingsymbol": pos["tradingsymbol"], "underlying": pos.get("underlying"),
                   "side": pos.get("side"), "entry_price": pos.get("anchor_entry"),   # T-2031: this leg's own
                   "quantity": pos.get("quantity"), "lot_size": pos.get("lot_size"), "opened_at": pos.get("opened_at"), "expiry": pos.get("expiry"),
                   "strike": pos.get("strike"), "option_type": pos.get("option_type"),
                   "instrument_token": pos.get("instrument_token"),
                   "position_id": pos.get("id")}   # AT-1: the Orchestrator returns the approved plan for a linked trade
        if trail_state:
            request["trail_state"] = trail_state
        if plan_check:   # T-1338: only "is this leg linked to an idea plan now?" (NO_PLAN when not)
            request["plan_check"] = True
        try:
            response = await client.post(self.cfg.orchestrator_base + "/api/orchestrator/levels", json=request,
                                         headers=service_headers())   # T-1190
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reasons": [f"Orchestrator levels unreachable ({type(exc).__name__})"]}
        if not isinstance(body, dict):
            return {"status": "UNAVAILABLE", "reasons": ["invalid levels body"]}
        problem = stop_side_problem(pos.get("side"), request["entry_price"], body.get("stop"))             if body.get("status") == "AVAILABLE" else None
        if problem:   # T-2031: a stop on the wrong side of this leg's entry is never stored, shown or alerted
            return {"status": "UNAVAILABLE", "reasons": [problem],
                    "rejected": {"stop": body.get("stop"), "entry_price": request["entry_price"],
                                 "method": body.get("method")}}
        return body

    # ── one poll ──
    async def _fetch_gtts(self, client) -> dict:
        _local(self.cfg.server_base)
        try:
            response = await client.get(self.cfg.server_base + "/broker/kite/gtts")
            response.raise_for_status()
            body = response.json()
            if isinstance(body, dict) and body.get("status") == "AVAILABLE" and isinstance(body.get("items"), list):
                return body
        except (httpx.HTTPError, ValueError):
            pass
        return {"status": "UNAVAILABLE", "items": [], "as_of": None}

    async def sync_once(self, now: datetime | None = None, price_alerts: bool | None = None,
                        reads: frozenset[str] | None = None) -> dict:
        """One REST pass. ``reads`` (T-1556): the account reads due (account_reads.AccountReadSchedule); positions are
        always read; GTTs / fills not due are the last good snapshot. None = every read (today's design)."""
        import time as _time
        reads = account_reads.ALL_READS if reads is None else reads
        self.initialize()
        now = now or datetime.now(timezone.utc)
        if self._started_at is None:
            self._started_at = now   # T-408: the first poll of this process starts the warm-up
        if price_alerts is None:
            price_alerts = market_open(now, self.cfg)[0]
        # Live prices (8 Oct 2026): the Kite positions read, the fills and the budget are fetched OUTSIDE the lock, so
        # a stop/target check on a live tick never waits behind this REST round trip; only the state change is locked.
        # A read that finishes after a newer one was applied is dropped (never applies an older snapshot last).
        self._fetch_seq = seq = getattr(self, "_fetch_seq", 0) + 1
        body = error = fills = None
        async with self._client() as client:
            self._last_positions_read = _time.monotonic()
            try:
                body = await self._fetch_positions(client)
            except Exception as exc:  # noqa: BLE001 - handled under the lock below
                error = exc
            self.reads.note_read(account_reads.POSITIONS, error is None)
            if error is None:
                sig = positions_signature(body)
                if self._positions_sig is not None and sig != self._positions_sig and reads != account_reads.ALL_READS:
                    # a fill no order update announced (a missed postback): read everything now and for a burst
                    reads = account_reads.ALL_READS
                    self.reads.note_event(True, "positions changed without an order update")
                self._positions_sig = sig
                if account_reads.GTTS in reads or self._last_gtts is None:
                    snapshot = await self._fetch_gtts(client)
                    ok = snapshot.get("status") == "AVAILABLE"
                    self.reads.note_read(account_reads.GTTS, ok)
                    if ok:
                        self._last_gtts = snapshot
                else:
                    snapshot = self._last_gtts
                for row in body.get("open", []):
                    row["broker_gtt"] = broker_gtt_for(row, snapshot)
                if account_reads.FILLS in reads or self._last_fills is None:
                    fills = await self._fetch_fills(client)
                    self.reads.note_read(account_reads.FILLS, fills is not None)
                    self._last_fills = fills
                else:
                    fills = copy.deepcopy(self._last_fills)   # the stored copy never changes with a pass
        async with self._lock:
            if seq < getattr(self, "_applied_seq", 0):
                return dict(self.state)
            self._applied_seq = seq
            async with self._client() as client:
                if error is not None:  # fail-safe: nothing closes; only the WATCH_LOST fact below
                    exc = error
                    self.state.update(last_sync_at=_iso(now), last_sync_status="DEGRADED", last_error=str(exc)[:300])
                    # T-1467 (live 23 Oct 12:25-12:31 IST: 21 warnings in six minutes while the Docker host stalled):
                    # the first failure warns with what happens next; repeats are counted; the next good read logs
                    # personal_positions_unavailable_recovered with the count and the outage length
                    next_try = (max(self.cfg.poll_seconds, POLL_FLOOR_SECONDS) if price_alerts
                                else self._offhours_wait(now, failures=self._offhours_failures + 1))
                    self._read_incident.failed("", type(exc).__name__, next_try_s=f"{next_try:g}",
                                               kept="last_good_positions")
                    self._missing.clear()   # T-408: missing-position reads are counted afresh after a failed read
                    if self._watch_lost_due(now):
                        self._watch_lost(now, exc)
                    await self.deliver_pending()
                    return dict(self.state)
                self._had_ok, self._outage = True, None
                self._read_incident.recovered("")
                self.state["watch_lost_suppressed"] = None
                quote_at = _parse(body.get("as_of"))
                self._quote_at = quote_at
                summary = await self._apply(client, body, now, price_alerts, fills, quote_at)
            self.state.update(last_sync_at=_iso(now), last_sync_status="OK", last_error=None,
                              last_ok_sync_at=_iso(now), **summary)   # T-261: age of the last successful read
            if not price_alerts:
                self._keep_day_net(now)   # T-2113: the read after the close keeps the session's closing day net
            await self.deliver_pending()
            return dict(self.state)

    def _from_row(self, row: dict) -> dict:
        quantity = row.get("quantity")
        return {"tradingsymbol": row.get("tradingsymbol"), "exchange": row.get("exchange"),
                "instrument_token": row.get("instrument_token"), "kind": row.get("kind"),
                "underlying": row.get("underlying"), "expiry": row.get("expiry"), "strike": row.get("strike"),
                "option_type": row.get("option_type"), "product": row.get("product"), "quantity": quantity,
                "display_name": row.get("display_name"), "broker_gtt": row.get("broker_gtt"),
                "lot_size": row.get("lot_size"), "lots": row.get("lots"), "avg_price": _num(row.get("average_price")),
                "avg_basis": "KITE_NET_AVERAGE", "ltp": _num(row.get("last_price")),
                "side": "BUY" if (quantity or 0) > 0 else "SELL"}

    # ── fills basis (T-253): legs, averages and P&L come from fills, never from Kite's day-average price ──
    async def _fetch_fills(self, client: httpx.AsyncClient) -> list[dict] | None:
        """Today's executed fills from the server's read-only trade journal. None when unavailable or unusable: the
        Tracker then keeps Kite's position figures and every fills-derived number is unknown (never 0)."""
        try:
            _local(self.cfg.server_base)
            response = await client.get(self.cfg.server_base + "/broker/kite/trade-journal")
            if response.status_code != 200:
                return None
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if not isinstance(body, dict) or body.get("status") != "AVAILABLE" or not isinstance(body.get("items"), list):
            return None
        fills = [fills_basis.parse_fill(r) for r in body["items"]]
        return None if any(f is None for f in fills) else fills

    def _legs(self, body: dict, fills: list[dict] | None, now: datetime) -> dict[str, list[dict]] | None:
        """Legs per contract for today. A contract whose fills do not add up to Kite's net quantity is left out
        (its figures fall back to Kite's and the leg figures are unknown)."""
        if fills is None:
            return None
        today = now.astimezone(IST).date().isoformat()
        fills = [f for f in fills if _parse(f["at"]).astimezone(IST).date().isoformat() == today]
        net = {position_key(r): r for r in body["net"]}
        by_key: dict[str, list[dict]] = {}
        for fill in fills:
            by_key.setdefault(fills_basis.contract_key(fill), []).append(fill)
        carries = {}
        for key, row in net.items():
            overnight = row.get("overnight_quantity") or 0
            if not overnight:
                continue
            # flat contract: Kite's `pnl` is the whole-contract result; its `realised` is 0.0 on flat NFO rows
            # (live, 8 Oct 2026), so it is never used here (fills_basis.carry_price)
            flat = None if row.get("quantity") else _num(row.get("pnl"))
            price, basis = fills_basis.carry_price(overnight, _num(row.get("average_price")), by_key.get(key, []), flat)
            # T-539: Kite's close_price (previous session close) marks the carried quantity for TODAY's P&L
            carries[key] = {"quantity": overnight, "price": price, "basis": basis,
                            "prev_close": _num(row.get("close_price"))}
        legs = fills_basis.build_legs(fills, carries)
        # A broker product conversion changes the current holding's product, not its executed fills.
        # Move only one unambiguous OPEN leg; never net unrelated product histories together.
        for source_key in list(legs):
            source = net.get(source_key)
            source_legs = legs[source_key]
            if not source or source.get("product") not in {"MIS", "NRML"} or source.get("quantity") != 0 \
                    or source.get("overnight_quantity") or not source_legs:
                continue
            leg = source_legs[-1]
            if leg["status"] != "OPEN" or leg.get("carried"):
                continue
            held = leg["open_quantity"] * (1 if leg["side"] == "BUY" else -1)
            active = [(key, row) for key, row in net.items()
                      if row.get("exchange") == source.get("exchange")
                      and row.get("tradingsymbol") == source.get("tradingsymbol") and row.get("quantity")]
            if len(active) != 1:
                continue
            target_key, target = active[0]
            if target_key in legs or target_key in by_key or target.get("product") not in {"MIS", "NRML"} \
                    or target.get("product") == source.get("product") or target.get("overnight_quantity") \
                    or target.get("quantity") != held:
                continue
            if source.get("instrument_token") is not None and target.get("instrument_token") is not None \
                    and source["instrument_token"] != target["instrument_token"]:
                continue
            source_legs.pop()
            leg["product_reconciliation"] = {"from_key": source_key, "from_leg_no": leg["leg_no"],
                "from_product": source["product"], "to_product": target["product"],
                "basis": "BROKER_NET_POSITION_AND_EXECUTED_FILLS", "observed_at": _iso(now)}
            leg["key"], leg["leg_no"] = target_key, 1
            legs[target_key] = [leg]
        # A converted holding may have closed before this poll: an unmatched entry
        # in one product and exit in the other, with both broker positions flat.
        for source_key in list(legs):
            source, source_legs = net.get(source_key), legs[source_key]
            if not source or source.get("quantity") != 0 or source.get("overnight_quantity") or not source_legs:
                continue
            entry = source_legs[-1]
            if entry["status"] != "OPEN" or entry.get("carried") or entry.get("closed_qty"):
                continue
            candidates = [(key, row) for key, row in net.items()
                          if row.get("exchange") == source.get("exchange")
                          and row.get("tradingsymbol") == source.get("tradingsymbol") and key != source_key]
            if len(candidates) != 1 or source.get("product") not in {"MIS", "NRML"}:
                continue
            target_key, target = candidates[0]
            if target.get("product") not in {"MIS", "NRML"} or target.get("quantity") != 0 \
                    or target.get("overnight_quantity") or not legs.get(target_key):
                continue
            exit_leg = legs[target_key][-1]
            if exit_leg["status"] != "OPEN" or exit_leg.get("carried") or exit_leg.get("closed_qty") \
                    or entry["side"] == exit_leg["side"] or entry["open_quantity"] != exit_leg["open_quantity"] \
                    or entry["entry_at"] >= exit_leg["entry_at"]:
                continue
            ids = {row["trade_id"] for row in entry.get("fill_list", []) + exit_leg.get("fill_list", [])}
            selected = [dict(fill, product=target["product"]) for fill in fills if fill["trade_id"] in ids]
            rebuilt = fills_basis.build_legs(selected)
            completed = rebuilt.get(target_key) or []
            if len(completed) != 1 or completed[0]["status"] != "CLOSED":
                continue
            replacement = completed[0]
            replacement["leg_no"] = exit_leg["leg_no"]
            replacement["product_reconciliation"] = {"from_key": source_key, "from_leg_no": entry["leg_no"],
                "from_product": source["product"], "to_product": target["product"],
                "basis": "BROKER_NET_POSITION_AND_EXECUTED_FILLS", "observed_at": _iso(now)}
            source_legs.pop()
            legs[target_key][-1] = replacement
        for key in list(legs):
            row = net.get(key)
            held = 0
            if legs[key] and legs[key][-1]["status"] == "OPEN":
                last = legs[key][-1]
                held = last["open_quantity"] * (1 if last["side"] == "BUY" else -1)
            if row is None or (row.get("quantity") or 0) != held:
                del legs[key]   # fills and Kite disagree: no fills-based figures for this contract
                continue
            carry = carries.get(key)
            if carry and legs[key] and legs[key][0]["carried"]:
                legs[key][0].update(carry_quantity=abs(int(carry["quantity"])), carry_price=carry["price"],
                                    carry_prev_close=carry["prev_close"])
        return legs

    @staticmethod
    def _set_carry_day(pos: dict, leg: dict | None, now: datetime) -> None:
        """T-539: what today's P&L of a carried leg needs (fills_basis.today_figures): carried quantity, its carry
        (entry) price, the previous session close and how much of the carried quantity is closed (FIFO: first). The
        close is kept from the first read of the session that had one and not re-read mid-day. No leg / not carried:
        nothing is set (a leg opened today has today = since entry)."""
        if not leg or not leg.get("carried"):
            return
        today = now.astimezone(IST).date().isoformat()
        old = pos.get("carry_day") or {}
        close = _num(leg.get("carry_prev_close"))
        if old.get("day") == today and _num(old.get("prev_close")) is not None:
            close = _num(old["prev_close"])
        qty = int(leg.get("carry_quantity") or 0)
        pos["carry_day"] = {"day": today, "quantity": qty, "carry_price": _num(leg.get("carry_price")),
                            "prev_close": close,
                            "prev_close_source": fills_basis.PREV_CLOSE_SOURCE if close is not None else None,
                            "closed_quantity": min(qty, int(leg.get("closed_qty") or 0)),
                            "reason": None if close is not None else "Kite close_price missing for this contract"}

    def _overlay_leg(self, pos: dict, leg: dict | None, ltp: float | None, now: datetime | None = None,
                     row: dict | None = None) -> None:
        """Set the per-leg figures from the single fills computation (or leave Kite's, flagged, when no leg). The
        anchor entry comes from ``set_leg_anchor`` only (T-2031); ``row`` is the Kite row (its exit quantity today)."""
        sign = 1 if pos.get("side") == "BUY" else -1
        qty = abs(pos.get("quantity") or 0)
        if leg is not None and now is not None:
            self._set_carry_day(pos, leg, now)
        if leg is not None:
            pnl = fills_basis.leg_pnl(leg, ltp)
            pos["product_reconciliation"] = leg.get("product_reconciliation")
            pos.update(leg_no=leg["leg_no"], avg_price=leg["open_avg"], avg_basis=fills_basis.BASIS,
                       entry_price=leg["entry_avg"], max_quantity=leg["max_quantity"], realised=pnl["realised"],
                       unrealised=pnl["unrealised"], carry_basis=leg.get("carry_basis"),
                       leg_fills=leg["fills"], pnl_basis=fills_basis.BASIS,
                       entry_order_values=leg.get("entry_order_values"),
                       entry_value_today=leg.get("entry_value_today"),
                       exit_order_values=leg.get("exit_order_values"), exit_value=leg.get("exit_value"),
                       fill_list=leg.get("fill_list"))
        else:
            # Fills missing or disagreeing with Kite's net quantity: Kite's blended average can be wrong for a
            # re-entered contract (the 5 Oct fault), so no P&L is computed from it. Unknown stays unknown ("—");
            # the average is the level anchor only while the contract had no exit today (T-2031, set_leg_anchor).
            pos.update(realised=None, pnl_basis="KITE_NET_AVERAGE_NO_FILLS", unrealised=None,
                       entry_order_values=None, entry_value_today=None, exit_order_values=None, exit_value=None,
                       fill_list=None)
        set_leg_anchor(pos, leg, exits_today=exits_today_of(row, pos.get("side")), now=now)
        pos["pnl"] = pos.get("unrealised")   # open P&L = (LTP - average) x quantity, the one formula
        pos["leg_pnl"] = (None if pos.get("realised") is None or pos.get("unrealised") is None
                          else round(pos["realised"] + pos["unrealised"], 2))

    @staticmethod
    def _session_day(pos: dict) -> str:
        return pos.get("session_date") or _parse(pos["first_seen"]).astimezone(IST).date().isoformat()

    @staticmethod
    def _carried_on(pos: dict, today: str) -> bool:
        """The leg is a carried leg of `today`: recorded as carried (opened before today's first read), or an earlier
        session's record that Kite's overnight quantity showed was carried into today (T-405, `carried_into`)."""
        return bool(pos.get("carried")) or pos.get("carried_into") == today

    def _records_today(self, conn, today: str) -> list[dict]:
        """Today's leg records: the records of today's session, plus an earlier session's record carried into today
        (marked `carried_into` = today from Kite's overnight quantity at the first read, T-405: one record per carried
        leg). An earlier session's OPEN record that Kite did not show as carried (a stale row) is NOT a leg of today,
        so it can never blank today's figures. SUPERSEDED records (audited repair T-407) are never counted."""
        floor = (datetime.fromisoformat(today) - timedelta(days=2)).date().isoformat()
        # T-2130: the raw ISO text against the date (substr(x,1,10) >= 'YYYY-MM-DD' is exactly x >= 'YYYY-MM-DD'), so
        # each OR term has its index (migration 5, idx_personal_open) instead of substr() hiding the columns: no scan
        rows = conn.execute("SELECT payload FROM personal_positions WHERE first_seen >= ? "
                            "OR status='OPEN' OR closed_at >= ?", (floor, floor)).fetchall()
        out = []
        for payload in trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows]):
            if payload.get("status") not in ("OPEN", "CLOSED"):
                continue
            day = self._session_day(payload)
            if day == today or (day < today and payload.get("carried_into") == today):
                out.append(payload)
        return out

    def _mark_carried_in(self, stored: dict[str, dict], net: dict, now: datetime, today: str) -> None:
        """T-405: an earlier session's OPEN record whose contract Kite shows with an overnight quantity on the same
        side IS today's carried leg. Today's fills number the carried quantity as leg 1 (fills_basis.build_legs), so
        the record takes leg number 1 here, silently (no alert), instead of being closed and reopened at the first
        sync under a renumbered leg (false PERSONAL_CLOSED, duplicate record: 22550 CE and TATASTEEL, 8 Oct). The
        earlier leg number, the session and the realised figure booked before today are kept in `carry_in`."""
        for key, pos in stored.items():
            if pos.get("carried_into") == today or self._session_day(pos) >= today:
                continue
            row = net.get(key) or {}
            overnight = int(_num(row.get("overnight_quantity")) or 0)
            if not overnight or (overnight > 0) != (pos.get("side") == "BUY"):
                continue
            prior = pos.get("carry_in") or {}
            before = prior.get("realised_before", 0.0) if prior else 0.0
            booked = _num(pos.get("realised"))
            pos["carry_in"] = {
                "day": today, "from_session": self._session_day(pos), "from_leg_no": pos.get("leg_no"),
                "overnight_quantity": overnight, "basis": "KITE_OVERNIGHT_QUANTITY",
                # realised by this leg in earlier sessions (partial exits); today's `realised` is today's part only
                "realised_before": None if before is None or booked is None else round(before + booked, 2)}
            pos.update(carried_into=today, leg_no=1)
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    def _backfill_closed(self, legs: dict[str, list[dict]], net: dict, now: datetime, today: str) -> None:
        """Completed legs of today that have no record yet (first run mid-day, a missed poll): stored silently
        with correct per-leg figures; no alert is raised for history."""
        with self.repo.connect() as conn:
            records = self._records_today(conn, today)
        self._reconcile_observed_records(records, legs, now)
        self._repair_closed(records, legs, now)
        known = {(r["position_key"], r["leg_no"]) for r in records if r.get("leg_no") and r.get("status") != "SUPERSEDED"}
        legacy = {r["position_key"] for r in records if not r.get("leg_no") and r.get("status") != "SUPERSEDED"}
        for key, key_legs in legs.items():
            if key in legacy or key not in net:
                continue
            for leg in key_legs:
                if leg["status"] != "CLOSED" or (key, leg["leg_no"]) in known:
                    continue
                pos = self._leg_record(key, leg, net[key], now, today)
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)

    def _reconcile_observed_records(self, records: list[dict], legs: dict, now: datetime) -> None:
        """Repair only unknown poll-based closes corroborated by complete matching fills.

        Exact side, quantity, average and observed holding interval must identify one
        executed leg. Earlier, ambiguous and carried records remain unknown. Preserve
        the previous state in an audit; never alter the original broker fill ledger.
        """
        executed = [(key, leg) for key, rows in legs.items() for leg in rows if not leg.get("carried")]
        canonical = {(p.get("position_key"), p.get("leg_no")) for p in records
                     if p.get("status") == "CLOSED" and p.get("pnl_basis") == fills_basis.BASIS}
        for pos in sorted(records, key=lambda p: str(p.get("first_seen") or "")):
            if pos.get("status") != "CLOSED" or pos.get("pnl_basis") != "UNKNOWN_NO_FILLS" or pos.get("carried") or pos.get("carried_into"):
                continue
            seen, closed = _parse(pos.get("first_seen")), _parse(pos.get("closed_at"))
            if seen is None or closed is None or closed < seen:
                continue
            candidates = []
            for key, leg in executed:
                conversion = leg.get("product_reconciliation") or {}
                prior_product = pos.get("position_key") == conversion.get("from_key")
                if pos.get("position_key") != key and not prior_product:
                    continue
                number = conversion.get("from_leg_no") if prior_product else leg["leg_no"]
                if pos.get("leg_no") is not None and pos["leg_no"] != number:
                    continue
                entry = _parse(leg.get("entry_at"))
                end = _parse(leg.get("exit_at")) if leg["status"] == "CLOSED" else now
                if entry is None or end is None or not entry <= seen <= end or closed > now:
                    continue
                if pos.get("side") != leg["side"] or abs(_num(pos.get("quantity")) or 0) != leg["opened_qty"] \
                        or _num(pos.get("avg_price")) != leg["entry_avg"]:
                    continue
                premature_poll_close = leg["status"] == "CLOSED" and closed < end
                candidates.append((key, leg, prior_product, premature_poll_close))
            if len(candidates) != 1:
                continue
            key, leg, prior_product, premature_poll_close = candidates[0]
            previous = {field: pos.get(field) for field in ("status", "closed_at", "pnl_basis", "leg_no", "realised", "exit_price")}
            if prior_product or premature_poll_close or leg["status"] == "OPEN" or (key, leg["leg_no"]) in canonical:
                pos["status"] = "SUPERSEDED"
            else:
                self._close_fields(pos, leg, now)
                canonical.add((key, leg["leg_no"]))
            pos.setdefault("repair_history", []).append({"type": "BROKER_EXECUTION_RECONCILIATION",
                "at": _iso(now), "position_key": key, "leg_no": leg["leg_no"],
                "basis": "BROKER_NET_POSITION_AND_EXECUTED_FILLS", "previous": previous})
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    def _repair_closed(self, records: list[dict], legs: dict[str, list[dict]], now: datetime) -> None:
        """Today's CLOSED leg records whose figures were not computable from fills when they closed, recomputed once
        the fills agree with Kite (stored silently; no alert is raised again).

        Live 8 Oct 2026: The server caches the trade journal for 15 s (services/trade_journal.capture) while the Tracker
        polls positions every 10 s, so a leg that went flat was often seen flat BEFORE its exit fill was in the
        journal; it closed with realised unknown (UNKNOWN_NO_FILLS) and stayed unknown all day, which made the daily
        budget and lots-by-risk UNAVAILABLE. Also repaired: carried legs priced on the retired Kite-`realised` basis
        (a false 0). Only a fills leg with the SAME leg number, side and carried flag is used; nothing is guessed."""
        for pos in records:
            if pos.get("status") != "CLOSED" or not pos.get("leg_no"):
                continue
            # a record carried into today (T-405) is today's carried leg 1 although it was an entry of its own session
            carried = bool(pos.get("carried")) or bool(pos.get("carried_into"))
            # T-539: a carried leg closed before the day basis was kept gets only its carry_day (today's P&L input)
            day_only = carried and "carry_day" not in pos
            if pos.get("pnl_basis") != "UNKNOWN_NO_FILLS" \
                    and pos.get("carry_basis") not in fills_basis.RETIRED_CARRY_BASES and not day_only:
                continue
            leg = next((l for l in (legs.get(pos.get("position_key")) or [])
                        if l["leg_no"] == pos["leg_no"] and l["status"] == "CLOSED" and l["side"] == pos.get("side")
                        and bool(l["carried"]) == carried), None)
            if leg is None:
                continue
            if pos.get("pnl_basis") != "UNKNOWN_NO_FILLS" \
                    and pos.get("carry_basis") not in fills_basis.RETIRED_CARRY_BASES:
                self._set_carry_day(pos, leg, now)
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                continue
            previous = {"pnl_basis": pos.get("pnl_basis"), "carry_basis": pos.get("carry_basis"),
                        "realised": pos.get("realised"), "exit_price": pos.get("exit_price"),
                        "exit_price_basis": pos.get("exit_price_basis"), "closed_at": pos.get("closed_at")}
            self._close_fields(pos, leg, now)
            pos["repaired"] = {"at": _iso(now), "from": previous,
                               "reason": "fills arrived after the close was seen" if previous["pnl_basis"]
                               == "UNKNOWN_NO_FILLS" else "carry price re-derived from Kite pnl (realised basis retired)"}
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    def _leg_record(self, key: str, leg: dict, row: dict, now: datetime, today: str) -> dict:
        carried = bool(leg["carried"])
        pos = {"id": self._new_id(key, today), "position_key": key, "source": SOURCE, "status": "CLOSED",
               "first_seen": _iso(now), "session_date": today, "carried": carried,
               "opened_at": leg["entry_at"],
               "opened_at_basis": "CARRIED_FROM_EARLIER_SESSION" if carried else "FIRST_FILL",
               "levels": None, "levels_at_entry": None, "levels_requested_at": None, "events_seen": [],
               "targets_hit": 0, "peak": None, "trail_state": None, "current_stop": None, "anchor_entry": None,
               **self._from_row(row)}
        pos["side"] = leg["side"]
        pos["quantity"] = (1 if leg["side"] == "BUY" else -1) * leg["opened_qty"]
        self._close_fields(pos, leg, now)
        return pos

    @staticmethod
    def _close_fields(pos: dict, leg: dict, now: datetime) -> None:
        sign = 1 if pos["side"] == "BUY" else -1
        pos["product_reconciliation"] = leg.get("product_reconciliation")
        pos.update(status="CLOSED", closed_at=leg["exit_at"] or _iso(now), exit_price=leg["exit_avg"],
                   exit_price_basis="FILLS_AVERAGE_EXIT", realised=leg["realised"], unrealised=0.0, pnl=0.0,
                   leg_pnl=leg["realised"], avg_price=leg["entry_avg"], entry_price=leg["entry_avg"],
                   closed_quantity=leg["opened_qty"], max_quantity=leg["max_quantity"], leg_no=leg["leg_no"],
                   quantity=sign * leg["opened_qty"], avg_basis=fills_basis.BASIS, pnl_basis=fills_basis.BASIS,
                   lots=lots_of(leg["opened_qty"], pos.get("lot_size")),
                   leg_fills=leg["fills"], carry_basis=leg.get("carry_basis"),
                   # charges inputs (6 Oct): each executed order's value and the leg's buy/sell turnover
                   order_values=leg.get("order_values"), buy_value=leg.get("buy_value"),
                   sell_value=leg.get("sell_value"), fill_list=leg.get("fill_list"))
        PersonalTracker._set_carry_day(pos, leg, now)
        set_leg_anchor(pos, leg, now=now)

    async def _apply(self, client: httpx.AsyncClient, body: dict, now: datetime, price_alerts: bool = True,
                     fills: list[dict] | None = None, quote_at: datetime | None = None) -> dict:
        opened = closed = 0
        today = now.astimezone(IST).date().isoformat()
        current = {position_key(r): r for r in body["open"] if r.get("quantity")}
        net = {position_key(r): r for r in body["net"]}
        legs = self._legs(body, fills, now)
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        self._mark_carried_in(stored, net, now, today)
        for key in [k for k in self._missing if k in current or k not in stored]:
            del self._missing[key]
        # Closed: stored OPEN positions missing from a successful read, whose side flipped, or whose leg ended
        # (a re-entry in the same contract is a NEW leg: close the old one, open the next).
        for key, pos in stored.items():
            row, key_legs = current.get(key), (legs or {}).get(key)
            alive = row is not None and (row["quantity"] > 0) == (pos["side"] == "BUY")
            leg = None
            if key_legs:
                last = key_legs[-1]
                if alive and last["status"] == "OPEN" and pos.get("leg_no") in (None, last["leg_no"]):
                    continue
                leg = next((l for l in key_legs if l["leg_no"] == pos.get("leg_no") and l["status"] == "CLOSED"), None)
                if leg is None and pos.get("leg_no") is None:
                    leg = next((l for l in reversed(key_legs) if l["status"] == "CLOSED"), None)
            elif alive:
                continue
            if leg is None and row is None and key not in net:
                # T-408: absent from the read altogether (Kite keeps a position closed today in `net` with quantity
                # 0, so a flat row is a real close) and no fills leg confirms a close: an empty read right after a
                # restart looks the same, so close only after N consecutive successful reads show it gone.
                seen = self._missing.get(key, 0) + 1
                if seen < max(1, int(self.cfg.close_confirm_reads)):
                    self._missing[key] = seen
                    continue
            self._missing.pop(key, None)
            self._close(pos, leg, now)
            closed += 1
        if legs:
            self._backfill_closed(legs, net, now, today)
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        for key, row in current.items():
            pos = stored.get(key)
            fresh = self._from_row(row)
            self._live_overlay(fresh, now, quote_at)   # a live Kite tick, when there is one, is the price (8 Oct)
            key_legs = (legs or {}).get(key)
            leg = key_legs[-1] if key_legs and key_legs[-1]["status"] == "OPEN" else None
            if pos is None:
                carried = bool(leg["carried"]) if leg else (row.get("overnight_quantity") or 0) != 0
                opened_at = (leg["entry_at"] if leg else _iso(now)) if not carried else None
                pos = {"id": self._new_id(key, today), "position_key": key, "source": SOURCE, "status": "OPEN",
                       "first_seen": _iso(now), "session_date": today, "carried": carried, "opened_at": opened_at,
                       "opened_at_basis": "CARRIED_FROM_EARLIER_SESSION" if carried
                       else ("FIRST_FILL" if leg else "FIRST_SEEN_BY_TRACKER"),
                       "levels": None, "levels_at_entry": None, "levels_requested_at": None, "events_seen": [],
                       "targets_hit": 0, "peak": None, "trail_state": None, "current_stop": None,
                       "anchor_entry": None, **fresh}
                self._overlay_leg(pos, leg, fresh["ltp"], now, row)
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                    self._emit(conn, pos, "PERSONAL_OPENED", "", pos["ltp"], now,
                               f"{pos['tradingsymbol']} {pos['side']} {abs(pos['quantity'] or 0)} at avg "
                               f"{pos['avg_price']} is now tracked.")
                opened += 1
            else:
                # Adding or reducing size changes the average and quantity only; the levels stay anchored to the
                # leg's first entry (T-253, trade-analysis F5): no re-request, no moved stop or target.
                old_qty, old_avg = abs(pos.get("quantity") or 0), _num(pos.get("avg_price"))
                pos.update(fresh)
                self._overlay_leg(pos, leg, fresh["ltp"], now, row)
                self._position_added(pos, old_qty, old_avg, now)
            await self._ensure_levels(client, pos, now)
            if pos.get("kind") == "OPTION":
                pos["underlying_quote"] = await self._underlying(client, pos.get("underlying"), now)
            if price_alerts and self._quote_ok(quote_at, now):
                await self._check(client, pos, now)
                self._time_check(pos, now)
            else:
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
        return {"open_positions": len(current), "opened": opened, "closed": closed}

    def _quote_ok(self, quote_at: datetime | None, now: datetime) -> bool:
        """No alert from a stale, undated or off-session quote (T-253)."""
        if quote_at is None:
            return False
        if abs((now - quote_at).total_seconds()) > self.cfg.quote_max_age_seconds:
            return False
        local = quote_at.astimezone(IST)
        bounds = session_bounds(self.cfg, local.date())
        return bounds is not None and bounds[0] <= local.time() <= bounds[1]

    def _plan_recheck_due(self, pos: dict, now: datetime, asked: datetime) -> bool:
        """T-1338: a young open leg still on rule levels (no idea plan), untouched by any alert, target, trail or own
        stop, asks again every plan_recheck_seconds within plan_link_window_seconds of first being seen."""
        levels = pos.get("levels") or {}
        first = _parse(pos.get("first_seen"))
        return (levels.get("status") == "AVAILABLE" and levels.get("basis") not in PLAN_BASES
                and pos.get("status") == "OPEN" and first is not None
                and (now - first).total_seconds() <= self.cfg.plan_link_window_seconds
                and (now - asked).total_seconds() >= self.cfg.plan_recheck_seconds
                and not pos.get("targets_hit") and not STOP_HIT_KINDS & set(pos.get("events_seen") or [])
                and pos.get("current_stop") == levels.get("stop") and not pos.get("user_plan"))

    async def _ensure_levels(self, client, pos: dict, now: datetime) -> None:
        asked = _parse(pos.get("levels_requested_at"))
        have = (pos.get("levels") or {}).get("status") == "AVAILABLE"
        if asked and have and self._plan_recheck_due(pos, now, asked):
            levels = await self._levels(client, pos, plan_check=True)
            pos["levels_requested_at"] = _iso(now)
            if levels.get("status") == "AVAILABLE" and levels.get("basis") in PLAN_BASES:
                # the leg is linked to an idea now: track it on that idea's plan (the rule levels are kept for audit)
                pos["levels_before_plan"] = {k: (pos.get("levels") or {}).get(k)
                                             for k in ("stop", "targets", "method", "basis", "config_version")}
                levels = {**levels, "provenance": _provenance()}
                pos["levels"] = levels
                pos["current_stop"] = levels.get("stop")
                pos["trail_state"] = (levels.get("trailing") or {}).get("state")
                pos["levels_at_entry"] = {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation",
                                                                     "method", "config_version", "entry_price")}
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        if asked and (have or (now - asked).total_seconds() < self.cfg.levels_retry_seconds):
            return
        if _num(pos.get("anchor_entry")) is None and not have:
            # T-2031: no entry price of this leg's own yet (a re-opened contract before its fills arrive): no levels
            pos["levels"] = {"status": "UNAVAILABLE", "reasons": [pos.get("anchor_reason") or "no entry price for this leg yet"]}
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        levels = await self._levels(client, pos)
        pos["levels_requested_at"] = _iso(now)
        if levels.get("status") == "AVAILABLE":
            levels = {**levels, "provenance": _provenance()}   # T-365 (additive)
            pos["levels"] = levels
            pos["current_stop"] = levels.get("stop")
            pos["trail_state"] = (levels.get("trailing") or {}).get("state")
            if pos.get("levels_at_entry") is None:
                pos["levels_at_entry"] = {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation",
                                                                      "method", "config_version", "entry_price")}
        elif not have:
            pos["levels"] = levels
        with self.repo.connect() as conn:
            self._save(conn, pos, now)

    async def _check(self, client, pos: dict, now: datetime) -> None:
        """STOP_HIT / STOP_NEAR / TARGET_n_HIT / TRAIL_MOVED against the leg's own anchor entry and current stop.
        Each at most once per leg per level (event_id = leg id + type + level). Only the technical rule stop and its
        trail are ever alerted (R-083). T-400: STOP_HIT also fires when the underlying invalidation breaks first
        (should-fix 4; the premium check keeps working after 15:15 when spot-based checks are UNAVAILABLE); STOP_NEAR
        is one ATR of the setup timeframe from the stop in the same units (review M2), never a percent of the risk.
        T-1906: an own trade with the owner's plan is checked against that plan instead (``_check_own_plan``)."""
        if own_plan(pos) is not None:
            self._check_own_plan(pos, now)
            return
        levels, ltp = pos.get("levels") or {}, pos.get("ltp")
        stop, targets = pos.get("current_stop"), levels.get("targets") or []
        entry, initial = pos.get("anchor_entry"), levels.get("stop")
        if levels.get("status") != "AVAILABLE" or ltp is None or stop is None or entry is None or initial is None:
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        sign = 1 if pos["side"] == "BUY" else -1
        risk = abs(entry - initial)
        name = pos["tradingsymbol"]
        near = await self._stop_near_inputs(client, pos, now)
        with self.repo.connect() as conn:
            stop_hit = any(e in STOP_HIT_KINDS for e in pos.get("events_seen", []))
            for n, target in enumerate(targets, start=1):
                if n > pos.get("targets_hit", 0) and sign * (ltp - target) >= 0 and not stop_hit:
                    pos["targets_hit"] = n
                    if self._emit(conn, pos, f"TARGET_{n}_HIT", str(target), ltp, now,
                                  f"{name} traded {ltp} — MIA rule target {n} ({target}) reached."):
                        pos["events_seen"].append(f"TARGET_{n}_HIT")
            loss = self._loss_text(pos, stop)
            if not stop_hit and sign * (ltp - stop) <= 0:
                trail = self._trail_detail(conn, pos, initial, stop)
                if trail:   # T-1115: the stop hit is the trailed one: say so and show where it came from
                    kind, what = "TRAILING_STOP_HIT", f"the MIA trailing stop {stop} ({trail['text']})"
                else:
                    kind, what = "STOP_HIT", f"the MIA rule stop {stop}"
                if self._emit(conn, pos, kind, "", ltp, now,
                              f"{name} traded {ltp} — at or through {what}.{loss} No SL-M on "
                              f"options: exit with a limit order.", {"detail": {"trail": trail}} if trail else None):
                    pos["events_seen"].append(kind)
                stop_hit = True
            elif not stop_hit and near and near.get("broken"):
                if self._emit(conn, pos, "STOP_HIT", "INVALIDATION", ltp, now,
                              f"{name}: {near['symbol']} closed a {near['timeframe']} bar at {near['bar_close']:,.2f}, "
                              f"through the underlying invalidation {near['level']:,.2f}, before the premium stop "
                              f"{stop}.{loss} No SL-M on options: exit with a limit order."):
                    pos["events_seen"].append("STOP_HIT")
                stop_hit = True
            elif not stop_hit and near and near.get("touched"):
                self._emit(conn, pos, "STOP_NEAR", f"{near['path']}|{near['level']}", ltp, now,
                           f"{name}: {near['symbol']} {near['spot']:,.2f} touched the invalidation "
                           f"{near['level']:,.2f}; no {near['timeframe']} bar has closed through it and the premium "
                           f"{ltp} is above the stop {stop}. Watch it: a close through is your stop.{loss}")
            elif not stop_hit and near and near.get("near"):
                self._emit(conn, pos, "STOP_NEAR", f"{near['path']}|{near['level']}", ltp, now,
                           f"{name}: {near['symbol']} {near['spot']:,.2f} is {near['distance']:g} pts "
                           f"({near['distance_atr']:.1f} ATR {near['timeframe']}) from the invalidation "
                           f"{near['level']:,.2f}: one average bar from your stop.{loss}")
            self._save(conn, pos, now)
        trailing = levels.get("trailing") or {}
        if stop_hit or pos.get("kind") != "OPTION" or pos["side"] != "BUY" or trailing.get("mode") != "apply":
            return
        state = dict(pos.get("trail_state") or {})
        peak = max(_num(state.get("peak")) or entry, ltp)
        step = _num(trailing.get("step_r"))
        base = _num(state.get("trail_level")) or entry
        if step is None or peak <= (_num(pos.get("peak")) or entry) or peak < base + step * risk:
            pos["peak"] = max(_num(pos.get("peak")) or entry, peak)
            return
        pos["peak"] = peak
        answer = await self._levels(client, pos, {**state, "peak": peak, "stop": stop,
                                                  "targets_hit": pos.get("targets_hit", 0)})
        moved = (answer.get("trailing") or {}) if answer.get("status") == "AVAILABLE" else {}
        new_stop = _num(moved.get("trailing_stop"))
        with self.repo.connect() as conn:
            if moved.get("moved") and new_stop is not None and new_stop > stop:   # never away from price
                pos["current_stop"], pos["trail_state"] = new_stop, moved.get("state")
                pos["levels"]["trailing"] = moved
                self._emit(conn, pos, "TRAIL_MOVED", str(new_stop), ltp, now,
                           f"{name}: MIA trailing rule moves the stop from {stop} to {new_stop} (peak {peak}).",
                           {"previous_stop": stop, "new_stop": new_stop, "peak": peak})
            self._save(conn, pos, now)

    @staticmethod
    def _trail_detail(conn, pos: dict, initial, stop) -> dict | None:
        """T-1115: the trail behind a stop that is no longer the rule stop as first set: the initial stop, the stop now
        and each TRAIL_MOVED of the leg (time, from, to, peak; an event stored before T-1115 has no previous / new stop
        and reads them from its stored current_stop). None when the stop was never trailed (the plain STOP_HIT)."""
        if _num(stop) is None or _num(initial) is None or _num(stop) == _num(initial):
            return None
        rows = conn.execute("SELECT at, payload FROM personal_events WHERE position_id=? AND type='TRAIL_MOVED' "
                            "ORDER BY at, rowid", (pos["id"],)).fetchall()
        history, previous = [], _num(initial)
        for row in rows:
            payload = json.loads(row["payload"])
            to = _num(payload["new_stop"] if payload.get("new_stop") is not None else payload.get("current_stop"))
            start = _num(payload["previous_stop"]) if payload.get("previous_stop") is not None else previous
            history.append({"at": row["at"], "from": start, "to": to, "peak": _num(payload.get("peak"))})
            previous = to if to is not None else previous
        moved_at = _parse(history[-1]["at"]) if history else None
        text = f"trailed from {_num(initial):g}" + (
            f", last moved at {moved_at.astimezone(IST):%H:%M} IST" if moved_at else "")
        return {"initial_stop": _num(initial), "stop": _num(stop), "moves": len(history), "history": history,
                "text": text}

    @staticmethod
    def _rb_cfg() -> dict:
        try:
            from orchestrator import risk_budget
            return risk_budget.load_config()
        except Exception:  # noqa: BLE001 - unknown config: the ATR checks are UNAVAILABLE
            return {}

    async def _stop_near_inputs(self, client, pos: dict, now: datetime) -> dict | None:
        """Path (a) of review M2 for a held option: the underlying invalidation in underlying points against the
        underlying's ATR(14) on the setup timeframe, while the stop is still the plan's (not trailed). Path (b)
        (premium bars' ATR) is not available to the Tracker, so a trailed or user stop gives no STOP_NEAR (UNAVAILABLE),
        never a percent-of-risk guess. None when any input is unknown or the index spot is frozen (RV-003)."""
        levels = pos.get("levels") or {}
        level, initial = _num(levels.get("underlying_invalidation")), _num(levels.get("stop"))
        if pos.get("kind") != "OPTION" or pos.get("side") != "BUY" or level is None:
            return None
        if _num(pos.get("current_stop")) != initial:
            return None   # the stop was trailed: it is a premium level now (path b), not the invalidation
        cfg = self._rb_cfg()
        timeframe = levels.get("setup_timeframe") or (cfg.get("stop_check") or {}).get("personal_setup_timeframe")
        from orchestrator import stop_check
        if not timeframe or stop_check.index_frozen(pos.get("underlying"), now):
            return None
        data = pos.get("underlying_quote")
        if data is None:   # older stored rows / direct callers; keep the same read-only quote source
            data = await self._underlying(client, pos.get("underlying"), now)
        if not data or data.get("ltp") is None:
            return None
        atr = (data.get("atr") or {}).get(str(timeframe))
        k = _num((cfg.get("stop_check") or {}).get("atr_multiple"))
        if atr is None or atr <= 0 or k is None:
            return None
        direction = 1 if pos.get("option_type") == "CE" else -1   # long CE: the invalidation is below the spot
        spot = data["ltp"]
        distance = round(direction * (spot - level), 2)
        entry_spot = _num((levels.get("inputs") or {}).get("spot"))
        initial_distance = None if entry_spot is None else direction * (entry_spot - level)
        suppressed = initial_distance is not None and initial_distance < k * atr   # the card said TOO_TIGHT
        # T-2005 (26 Oct IREDA 105CE: a critical STOP_HIT on a 0.02-point LTP touch of the invalidation while the
        # premium 1.55 was far above its stop 1.23): the invalidation is BROKEN only when a closed bar of the setup
        # timeframe closes through it, the rule the idea engine exits on (lifecycle.manage_exits "exits at a bar
        # close": underlying.close beyond underlying_invalidation; config/ideas.yaml exits.underlying_invalidation).
        # A last-trade touch without that close is a warning (STOP_NEAR), never the critical stop hit.
        close = _num((data.get("close") or {}).get(str(timeframe)))
        broken = close is not None and direction * (close - level) <= 0
        return {"path": "UNDERLYING", "symbol": pos.get("underlying"), "spot": spot, "level": level,
                "timeframe": timeframe, "atr": atr, "distance": distance, "distance_atr": distance / atr,
                "bar_close": close, "broken": broken, "touched": distance <= 0 and not broken,
                "near": 0 < distance <= k * atr and not suppressed, "suppressed": suppressed}

    def _costs(self):
        return self._costs_cfg()

    def _risk_inputs(self, pos: dict, costs_cfg, day_basis: bool = False, today: str | None = None) -> dict:
        """The per-leg inputs of the daily budget (orchestrator/daily_budget.py, review M1).
        T-539 (user 9 Oct): `day_basis` = TODAY's basis, as the day totals: a carried quantity counts from the previous
        session close (realised, and the open leg's average entry to the stop), and a carried leg's charges are only
        today's orders. Unknown previous close -> realised_gross / avg_entry None with `realised_reason` (the budget
        is then UNAVAILABLE and never alerts). Without `day_basis` (stop-loss text, risk_now): since entry."""
        name = pos.get("display_name") or pos.get("tradingsymbol")
        realised = _num(pos.get("realised"))
        extra: dict = {}
        carried = self._carried_on(pos, today) if today else bool(pos.get("carried"))
        if day_basis:
            tf = self._today(pos, today)
            extra = {"realised_gross_since_entry": realised, "realised_basis": tf["pnl_today_basis"],
                     # only a TODAY-basis gap (close / carry price); no fills keeps the budget's own "no fills" reason
                     "realised_reason": tf["pnl_today_reason"]
                     if tf["realised_today"] is None and realised is not None else None}
            realised = tf["realised_today"]
        if pos.get("status") == "CLOSED":
            # T-620: a closed leg's figures are the contract's (one builder): day basis = pnl_today / charges_today /
            # net_today, else since entry. `realised_gross` / `charges` are aliases of those fields.
            c = self._contract(pos, costs_cfg, carried)
            if day_basis:
                realised, charges, charges_reason = c["pnl_today"], c["charges_today"], c["charges_today_reason"]
                extra.update(charges_scope=c["charges_today_scope"],
                             charges_scope_reason=c.get("charges_today_scope_reason"),
                             net_today=c["net_today"], net_today_reason=c["net_today_reason"])
            else:
                realised, charges = c["gross_since_entry"], c["charges_since_entry"]
                charges_reason = c["charges_since_entry_reason"]
            extra.update({k: c[k] for k in ("gross_since_entry", "charges_since_entry", "charges_since_entry_reason",
                                            "net_since_entry", "net_since_entry_reason", "pnl_contract")})
            return {"status": "CLOSED", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                    "realised_gross": realised, "charges": charges,
                    # additive (8 Oct): where the charges figure comes from, for the Review card's label
                    "charges_basis": c["charges_since_entry_basis"], "charges_reason": charges_reason,
                    "charges_source": "MIA estimate: config/costs.yaml rates (zerodha.com/charges) on the leg's "
                                      "order values; not the broker contract note", **extra}
        force = stop_in_force(pos)   # T-2003: the one stop (owner plan > broker GTT > MIA rule)
        stop, source = force["stop"], force["source"]
        paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                            _num(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                            _num(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                            exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))
        open_qty = abs(pos.get("quantity") or 0) or None
        avg = _num(pos.get("avg_price"))
        if day_basis and carried:
            avg = self._open_avg_today(pos, avg, open_qty)
        return {"status": "OPEN", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                "exchange": pos.get("exchange"), "tradingsymbol": pos.get("tradingsymbol"),
                "product": pos.get("product"), "realised_gross": realised,
                "entry_charges": paid["entry"], "partial_exit_charges": paid["partial_exit"],
                "avg_entry": avg, "open_quantity": open_qty,
                "current_stop": stop, "stop_source": source, **extra}

    @staticmethod
    def _open_avg_today(pos: dict, avg: float | None, open_qty: int | None) -> float | None:
        """T-539: average of the open lots with the carried lots still open priced at the previous close instead of the
        carry price (FIFO: the carried lot is the oldest). None when the close or carry price is unknown."""
        cd = pos.get("carry_day") or {}
        price, close = _num(cd.get("carry_price")), _num(cd.get("prev_close"))
        if avg is None or not open_qty or price is None or close is None:
            return None
        carry_open = max(0, int(cd.get("quantity") or 0) - int(cd.get("closed_quantity") or 0))
        return round(avg - min(carry_open, open_qty) * (price - close) / open_qty, 4)

    def _loss_text(self, pos: dict, stop: float | None) -> str:
        """' Loss if the stop fills now: Rs x.' from the average entry with all charges (review M1); '' when unknown.
        T-887: rupees only (no R against a personal 1R)."""
        from orchestrator import daily_budget
        inputs = self._risk_inputs({**pos, "current_stop": stop, "user_plan": None}, self._costs())
        # T-2004 (26 Oct NIFTY 22600CE leg 3: the message named the trailing stop 150.6 but said Rs 7,009.76, the loss
        # at the broker GTT stop 120, the farther stop the risk read then picked): the loss is at THIS stop only
        inputs["current_stop"] = _num(stop)
        at = daily_budget.leg_at_stop(inputs, self._costs())
        if at["pnl_at_stop"] is None:
            return ""
        loss = -at["pnl_at_stop"]
        word = "Loss" if loss >= 0 else "Result"
        return f" {word} if the stop fills now: {_fmt_rupees(abs(loss), signed=False)} net of charges and slippage."

    def _day_budget(self, records: list[dict], today: str | None = None) -> dict:
        """The day's FACTS (T-887: no personal daily budget, 1R or remaining) on TODAY's basis (T-539, user 9 Oct):
        realised net, open risk at the current stops and the worst-case day (`used`). A carried quantity counts from the
        previous session close and a carried leg's charges are today's orders only. An unknown previous close leaves
        realised_net / used None with the reason. The key stays `budget` in the day block (clients read it)."""
        from orchestrator import daily_budget
        costs_cfg = self._costs()
        legs = [self._risk_inputs(r, costs_cfg, day_basis=True, today=today) for r in records]
        out = daily_budget.day_facts(legs, costs_cfg)
        day_reasons = [f"{leg.get('name')}: {leg['realised_reason']}" for leg in legs if leg.get("realised_reason")]
        if day_reasons and out["unavailable"].get("used"):
            out["unavailable"]["used"] = "today's P&L unknown on " + "; ".join(day_reasons[:3])
        scopes = {leg.get("charges_scope") for leg in legs if leg.get("charges_scope")}
        out["realised_basis"] = ("TODAY: legs opened today since entry; a carried quantity from the previous session "
                                 "close (Kite close_price), net of charges")
        out["charges_scope"] = (
            "today's orders only (a carried lot's earlier-session order is not counted)"
            if fills_basis.CHARGES_INCL_CARRY not in scopes else
            "today's orders, except a carried leg without stored fills: its charges include the carried lot's "
            "earlier-session order")
        return out

    def _check_own_plan(self, pos: dict, now: datetime) -> None:
        """T-1906 (T-1035 slice 2): the owner's own trade with his plan gets the lifecycle alerts of a MarketMind
        trade on HIS levels: TARGET_n_HIT for each of his targets, then STOP_HIT at or through his stop, each once per
        plan (state in ``user_plan.alerts``; the event discriminator names the plan level). The MIA rule levels stay
        reference only. No STOP_NEAR: the near check is one ATR of the rule's underlying invalidation, which an own
        stop does not have (UNAVAILABLE, as for a user stop before)."""
        plan, ltp = pos["user_plan"], _num(pos.get("ltp"))
        stop = _num(plan.get("stop"))
        if ltp is None or stop is None:
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        sign = 1 if pos["side"] == "BUY" else -1
        hits = plan.setdefault("alerts", {"targets_hit": 0, "stop_hit": False})
        name = pos.get("display_name") or pos["tradingsymbol"]
        src = f" (your plan, from {plan['idea_source']})" if plan.get("idea_source") else " (your plan)"
        seen = pos.setdefault("events_seen", [])
        with self.repo.connect() as conn:
            for n, target in enumerate(plan.get("targets") or [], start=1):
                if n > int(hits.get("targets_hit") or 0) and not hits.get("stop_hit") and sign * (ltp - target) >= 0:
                    hits["targets_hit"] = n
                    if self._emit(conn, pos, f"TARGET_{n}_HIT", f"USER_PLAN|{target}", ltp, now,
                                  f"{name} traded {ltp} — your target {n} ({target}) reached{src}.",
                                  {"plan_basis": "USER_PLAN"}):
                        seen.append(f"TARGET_{n}_HIT")
            if not hits.get("stop_hit") and sign * (ltp - stop) <= 0:
                hits["stop_hit"] = True
                if self._emit(conn, pos, "STOP_HIT", f"USER_PLAN|{stop}", ltp, now,
                              f"{name} traded {ltp} — at or through your stop {stop}{src}.{self._loss_text(pos, stop)} "
                              f"No SL-M on options: exit with a limit order.", {"plan_basis": "USER_PLAN"}):
                    seen.append("STOP_HIT")
            self._save(conn, pos, now)

    def _time_check(self, pos: dict, now: datetime) -> None:
        """T-400 H6 / H7 (D-001): PLAN_EXIT_NEAR (ACTION) time_stop.minutes_before the plan exit and PLAN_EXIT_REACHED
        (CRITICAL) at the plan exit while the leg is open, once each per leg. Times from early_exit.yaml (plan exit,
        policy) and broker_rules.yaml (Zerodha MIS square-off, MIS only). Unknown times never fire."""
        if pos.get("status") != "OPEN" or not pos.get("quantity"):
            return
        facts = self._time_facts(pos, now)
        # T-2100: a carried plan (NRML / CNC, expiry after today) has no rule plan exit (time_facts.plan_exit_applies,
        # option_guide.plan_exit_rule): minutes_to_plan_exit is None, so only the owner's own exit time can fire
        minutes, before = facts.get("minutes_to_plan_exit"), _num(facts.get("minutes_before"))
        at = (facts.get("plan_exit_at") or "")[11:16]
        whose, key = "Plan exit", at
        own_exit = _parse((own_plan(pos) or {}).get("exit_at"))
        if own_exit is not None:   # T-1906: the owner's own exit time replaces the rule plan exit on his own trade
            minutes = math.ceil((own_exit - now).total_seconds() / 60)
            at = own_exit.astimezone(IST).isoformat()[11:16]
            whose, key = "Your plan exit", f"USER_PLAN|{at}"
        if minutes is None or before is None:
            return
        name = pos.get("display_name") or pos["tradingsymbol"]
        if facts.get("mis_applies"):
            charge = facts.get("auto_square_off_charge") or {}
            tail = (f" Zerodha squares off MIS F&O at {facts.get('mis_square_off_at')}"
                    + (f" (Rs {charge['rupees_per_order']:g} + {charge['gst_pct']:g} % GST per order)."
                       if _num(charge.get("rupees_per_order")) is not None and _num(charge.get("gst_pct")) is not None
                       else "."))
        elif facts.get("mis_applies") is False:
            tail = f" {pos.get('product')}: not auto squared off; overnight carry (MIA rules are intraday only by default)."   # D-001
        else:
            tail = " Product unknown: the MIS square-off time applies to MIS positions only."
        with self.repo.connect() as conn:
            if minutes <= 0:
                self._emit(conn, pos, "PLAN_EXIT_REACHED", key, pos.get("ltp"), now,
                           f"{at} {whose.lower()} reached on {name}, still open.{tail}")
            elif minutes <= before:
                self._emit(conn, pos, "PLAN_EXIT_NEAR", key, pos.get("ltp"), now,
                           f"{whose} {at} in {minutes} min on {name}.{tail}")

    _tf_cfg: dict | None = None
    _adv_limits: dict | None = None   # advisory_limits() (config read once per process)

    def _time_facts(self, pos: dict, now: datetime) -> dict:
        try:
            from orchestrator import option_guide
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_guide.load_config()
            cfg = PersonalTracker._tf_cfg
            expiry = None
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            facts = option_guide.time_facts(expiry=expiry, now=now, cfg=cfg, product=pos.get("product"),
                                            **self._greek_inputs(pos))
            facts["minutes_before"] = (cfg.get("time_stop") or {}).get("minutes_before")
            return facts
        except Exception:  # noqa: BLE001 - unknown times never raise an alert
            return {}

    def _profit_steps(self, pos: dict, costs_cfg, now: datetime) -> dict | None:
        """T-2101: the premium (exact) and the approximate underlying spot at which one lot reaches T1-T3 and the
        option_guide.yaml rupee steps (option_guide.profit_steps, the one builder). None when it cannot be built."""
        try:
            from orchestrator import option_guide
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_guide.load_config()
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            g = self._greek_inputs(pos)
            return option_guide.profit_steps(
                avg=_num(pos.get("avg_price")), lot=g["lot"], ltp=g["premium"],
                targets=(pos.get("levels") or {}).get("targets") or [], costs=costs_cfg or {},
                cfg=PersonalTracker._tf_cfg, now=now, side=pos.get("side"), option_type=g["side"], strike=g["strike"],
                expiry=expiry, spot=g["spot"], iv_pct=g["iv_pct"], symbol=pos.get("underlying"),
                exchange=pos.get("exchange"), tick=_num(pos.get("tick_size")))
        except Exception:  # noqa: BLE001 - information only: a failed build leaves the card without steps
            log.warning("profit_steps_failed id=%s", pos.get("id"), exc_info=True)
            return None

    @staticmethod
    def _greek_inputs(pos: dict) -> dict:
        """T-2100: the leg's own inputs for option_guide's MODELLED Greeks (time_facts, profit_steps): the contract, the
        underlying spot now (the Tracker's underlying quote; the spot at entry when there is none), the entry implied
        volatility the rule levels were priced with (levels.inputs.implied_vol, a fraction) and the levels' horizon.
        Missing values stay None: option_guide then says the Greeks are UNAVAILABLE, never a guess."""
        levels = pos.get("levels") or {}
        inputs = levels.get("inputs") or {}
        vol = _num(inputs.get("implied_vol"))
        spot = _num((pos.get("underlying_quote") or {}).get("ltp")) or _num(inputs.get("spot"))
        return {"horizon": levels.get("horizon"), "tradingsymbol": pos.get("tradingsymbol"),
                "underlying": pos.get("underlying"), "strike": _num(pos.get("strike")),
                "side": pos.get("option_type") if pos.get("option_type") in ("CE", "PE") else None,
                "spot": spot, "iv_pct": vol * 100.0 if vol else None, "premium": _num(pos.get("ltp")),
                "lot": _num(pos.get("lot_size"))}

    def _maintenance(self, now: datetime) -> str | None:
        """T-408: the planned-update flag written by `marketmind update/restart` ($MAINT in scripts/marketmind.sh),
        when it exists and is fresh; None otherwise (missing, unreadable or older than the max age)."""
        path = self.cfg.maintenance_flag
        try:
            age = now.timestamp() - path.stat().st_mtime
            if age > self.cfg.maintenance_max_age_seconds:
                return None
            return path.read_text(encoding="utf-8", errors="replace").strip()[:80] or "maintenance"
        except OSError:
            return None

    def _watch_lost_due(self, now: datetime) -> bool:
        """T-408: count this failed read into the current outage and say whether WATCH_LOST is due now. Not during a
        planned update, not in the warm-up before the first successful read, and only once the outage has lasted
        `watch_lost_after_seconds` over `watch_lost_min_failures` reads; then once per outage."""
        planned = self._maintenance(now)
        if planned:
            self._outage = None   # a planned restart is not an outage; one that outlasts the flag starts afresh
            self.state["watch_lost_suppressed"] = f"planned maintenance ({planned})"
            return False
        outage = self._outage
        if outage is None:
            outage = self._outage = {"since": now, "failures": 0, "alerted": False}
        outage["failures"] += 1
        if outage["alerted"]:
            return False
        started = self._started_at or now
        if not self._had_ok and (now - started).total_seconds() < self.cfg.watch_lost_startup_grace_seconds:
            self.state["watch_lost_suppressed"] = "Tracker warming up (no successful positions read yet)"
            return False
        if outage["failures"] < max(1, int(self.cfg.watch_lost_min_failures)) \
                or (now - outage["since"]).total_seconds() < self.cfg.watch_lost_after_seconds:
            self.state["watch_lost_suppressed"] = "positions read failing; outage not yet confirmed"
            return False
        outage["alerted"] = True
        self.state["watch_lost_suppressed"] = None
        return True

    def _watch_lost(self, now: datetime, exc: Exception) -> None:
        """Review should-fix 12: the positions read failed (for example the Kite session is invalid) while positions
        are open: money at risk with no watcher. ONE action event per outage; nothing is closed or invented."""
        with self.repo.connect() as conn:
            held = len(self._open_rows(conn))
        if not held:
            return
        pseudo = {"id": f"DAY-{now.astimezone(IST).date().isoformat()}", "tradingsymbol": "ACCOUNT", "exchange": "ALL",
                  "kind": None, "levels": {}}
        reason = "Kite session not valid" if "SESSION" in str(exc).upper() or "T-207" in str(exc) else "positions unreadable"
        with self.repo.connect() as conn:
            self._emit(conn, pseudo, "WATCH_LOST", _iso(now) or "", None, now,
                       f"Your {held} open position{'s are' if held != 1 else ' is'} NOT being watched: {reason} "
                       f"(MarketMind server positions read failed). Stops, targets and the daily budget cannot be checked until it "
                       f"recovers. Information only; nothing is closed and no order is placed.")

    def _position_added(self, pos: dict, old_qty: float, old_avg: float | None, now: datetime) -> None:
        """T-400 H5: quantity raised on an open leg (INFO fact, once per new quantity)."""
        new_qty = abs(pos.get("quantity") or 0)
        if not old_qty or new_qty <= old_qty:
            return
        lot = _num(pos.get("lot_size")) or 1.0
        added = new_qty - old_qty
        new_avg = _num(pos.get("avg_price"))
        price = (new_avg * new_qty - old_avg * old_qty) / added if new_avg is not None and old_avg is not None else None
        entry, initial = _num(pos.get("anchor_entry")), _num((pos.get("levels") or {}).get("stop"))
        side = 1 if pos.get("side") == "BUY" else -1
        r_at_add = (round(side * (price - entry) / abs(entry - initial), 2)
                    if None not in (price, entry, initial) and entry != initial else None)
        lots_added = added / lot
        stop = stop_in_force(pos)["stop"]
        loss = self._loss_text(pos, stop).replace(" Loss if the stop fills now:", " Open risk now")
        text = (f"Added {lots_added:g} lot{'s' if lots_added != 1 else ''}"
                + (f" at {price:,.2f}" if price is not None else "")
                + (f" (R-multiple {r_at_add:+.2f} at the add)" if r_at_add is not None else "")
                + f". Now {new_qty / lot:g} lots.{loss}")
        with self.repo.connect() as conn:
            self._emit(conn, pos, "POSITION_ADDED", str(int(new_qty)), price, now, text)

    def _close(self, pos: dict, leg: dict | None, now: datetime) -> None:
        """Close from the leg's fills (exit average, realised, close time = last fill). Without a leg the exit is
        the last polled LTP (approximate) and the realised figure is unknown; Kite's day-average price is never
        used (T-253, trade-analysis F2)."""
        if leg is not None:
            self._close_fields(pos, leg, now)
            exit_price, basis = leg["exit_avg"], "FILLS_AVERAGE_EXIT"
        else:
            exit_price = pos.get("ltp")
            basis = "LAST_POLLED_LTP" if exit_price is not None else None
            pos.update(status="CLOSED", closed_at=_iso(now), exit_price=exit_price, exit_price_basis=basis,
                       realised=None, unrealised=0.0, pnl=None, leg_pnl=None, pnl_basis="UNKNOWN_NO_FILLS",
                       fill_list=None)
        with self.repo.connect() as conn:
            self._save(conn, pos, now)
            self._emit(conn, pos, "PERSONAL_CLOSED", "", exit_price, now,
                       f"{pos['tradingsymbol']} is no longer open in the account (exit ~{exit_price}, "
                       f"{basis or 'exit price unknown'}).")

    async def deliver_pending(self) -> int:
        """POST undelivered events to the Orchestrator approval inbox; marked delivered only when accepted."""
        if not self.cfg.inbox_path:
            return 0
        _local(self.cfg.orchestrator_base)
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT event_id, payload FROM personal_events WHERE delivered=0 ORDER BY at, rowid"
                                ).fetchall()
        sent = 0
        async with self._client() as client:
            for row in rows:
                # An outage (no response, 5xx, 408, 429) ends this round and retries later. A rejection of this one
                # event (another 4xx, or a reply that is not "accepted") marks it delivered=2 (rejected, kept in the
                # table) and moves on, so one bad event never blocks later alerts (same rule as T-222's outbox).
                try:
                    response = await client.post(self.cfg.orchestrator_base + self.cfg.inbox_path,
                                                 json=json.loads(row["payload"]),
                                                 headers=service_headers())   # T-1190
                except httpx.HTTPError:
                    break
                if response.status_code >= 500 or response.status_code in (408, 429):
                    break
                try:
                    accepted = response.status_code < 400 and response.json().get("status") == "accepted"
                except ValueError:
                    accepted = False
                with self.repo.connect() as conn:
                    conn.execute("UPDATE personal_events SET delivered=? WHERE event_id=?",
                                 (1 if accepted else 2, row["event_id"]))
                sent += 1 if accepted else 0
        return sent

    def request_sync(self) -> dict:
        """T-914 (owner 17 Oct 2026: the Trades page said "Kite has not completed a successful positions read" for six
        minutes after an 11:02 login, until the off-hours timer's next read at 11:08): ask the worker for one positions
        read on its next pass (at most `poll_seconds`, 3 s, away) instead of waiting up to `offhours_seconds`.

        Design: The server pushes a body-less "read now" after a new Kite token is saved, and the read itself stays in this
        worker, so the Tracker remains the only positions reader (R-110) and every Kite call still goes through the server
        and its shared kite_limiter. Chosen over the Tracker polling the server's /broker/kite/status for connectedSince,
        which would add a status read every 3 s (and a live Kite profile check whenever its 5 min cache expires).
        Debounced by PERSONAL_SYNC_MIN_SECONDS: repeated logins inside that window add no read."""
        import time as _time
        now = _time.monotonic()
        if self._last_request is not None and now - self._last_request < self.cfg.sync_min_seconds:
            return {"status": "DEBOUNCED", "retry_after_seconds": round(self.cfg.sync_min_seconds - (now - self._last_request), 1)}
        self._last_request, self._sync_requested = now, True
        log.info("personal_sync_requested")
        return {"status": "QUEUED"}

    # ── T-1556: event-driven account reads ──
    def stream_healthy(self) -> bool:
        feed = self.order_feed
        return feed is not None and feed.healthy()

    def prices_need_rest(self, now: datetime) -> bool:
        """An open position whose price is not a fresh live tick: its price is the REST positions snapshot, so
        positions are read every pass exactly as today (never an older price than today's design allows)."""
        self.initialize()
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        return any(self.live_tick(p.get("instrument_token"), now) is None for p in stored.values())

    async def note_order_updates(self, updates: list[dict]) -> None:
        """Order updates from the passthrough: a read starts at once (the worker wakes) and today's cadence holds for
        the burst; the order-book recorder is woken too. Heartbeats (no update) only refresh the stream's health."""
        if not updates:
            return
        self.reads.note_event(any(u.get("fill") for u in updates))
        self._account_wake.set()
        for listener in self.on_order_update:
            listener()

    async def order_updates_worker(self) -> None:
        """The order-update stream reader (mode events only; in mode poll it only beats). Not required for readiness:
        while it is down the schedule reads at today's cadence."""
        beat = getattr(self, "orders_beat", None) or (lambda: None)
        if not self.reads_cfg.events:
            while True:
                beat()
                await asyncio.sleep(30)
        if self.order_feed is None:
            self.order_feed = account_reads.OrderUpdateFeed(self.cfg.signal_engine_base, self.reads_cfg)

        async def beats() -> None:
            while True:
                beat()
                await asyncio.sleep(5)
        task = asyncio.create_task(beats())
        try:
            await self.order_feed.run(self.note_order_updates, on_down=self._account_wake.set)
        finally:
            task.cancel()

    async def local_pass(self, now: datetime) -> int:
        """A pass without an account read (mode events, positions not due): every open position is checked on its
        fresh live tick with a fresh underlying quote, levels and plan-exit times, exactly what the REST pass does
        per position, minus the Kite read. A position without a fresh tick is skipped here; the schedule reads
        positions on the next pass for it (prices_need_rest)."""
        self.initialize()
        checked = 0
        async with self._lock:
            with self.repo.connect() as conn:
                stored = self._open_rows(conn)
            async with self._client() as client:
                for pos in stored.values():
                    tick = self.live_tick(pos.get("instrument_token"), now)
                    if tick is None:
                        continue
                    self._set_price(pos, tick)
                    await self._ensure_levels(client, pos, now)
                    if pos.get("kind") == "OPTION":
                        pos["underlying_quote"] = await self._underlying(client, pos.get("underlying"), now)
                    if self._quote_ok(tick.at, now):
                        await self._check(client, pos, now)
                        self._time_check(pos, now)
                    else:
                        with self.repo.connect() as conn:
                            self._save(conn, pos, now)
                    checked += 1
            self.state["account_reads"] = self.reads.state()
        await self.deliver_pending()
        return checked

    async def _wait_next(self) -> None:
        """Mode poll: today's sleep. Mode events: the same pass length, cut short by an order update (the read then
        starts at once, never sooner than POLL_FLOOR_SECONDS after the last positions read)."""
        import time as _time
        period = max(self.cfg.poll_seconds, POLL_FLOOR_SECONDS)
        if not self.reads_cfg.events:
            await asyncio.sleep(period)
            return
        await account_reads.sleep_or_wake(self._account_wake, period)
        last = self._last_positions_read
        if last is not None:
            gap = POLL_FLOOR_SECONDS - (_time.monotonic() - last)
            if gap > 0:
                await asyncio.sleep(gap)

    async def session_pass(self, now: datetime, requested: bool = False) -> dict:
        """One in-session pass: the reads the schedule says are due (all of them in mode poll), else a local pass."""
        reads = self.reads.due(self.stream_healthy(), self.reads_cfg.events and self.prices_need_rest(now),
                               requested)
        if reads:
            result = await self.sync_once(now, price_alerts=True, reads=reads)
        else:
            await self.local_pass(now)
            result = dict(self.state)
        self.state["account_reads"] = {**self.reads.state(), "stream": None if self.order_feed is None
                                       else self.order_feed.state()}
        return result

    def _offhours_wait(self, now: datetime, failures: int | None = None) -> float:
        """Seconds between off-hours reads: offhours_seconds; while the market is quiet each failed read in a row
        doubles it (at most OFFHOURS_BACKOFF_MAX times), so a logged-out night is not a Kite call every 15 min."""
        n = self._offhours_failures if failures is None else failures
        if n <= 0 or quiet_since(now, self.cfg) is None:
            return float(self.cfg.offhours_seconds)
        return float(self.cfg.offhours_seconds) * min(2 ** (n - 1), OFFHOURS_BACKOFF_MAX)

    def offhours_due(self, now: datetime, requested: bool = False) -> tuple[bool, str]:
        """Time-awareness audit G5 #12: whether an off-hours account read (positions, GTTs, fills) is due, and why.

        Before: every offhours_seconds (900 s) all night, weekend and holiday: ~12 account calls an hour, ~290 per
        weekend day, and a logged-out night retried every 15 min. Now (market_schedule's quiet rule):
        * a request (Kite login, "read now") or the first read of this process: due;
        * once a read SUCCEEDED at or after the positions became final (``positions_final_at``: CM post-close end +
          settle), nothing can change until the next pre-open: no read. The last positions stay, their price labelled
          "market closed" (live_ticks.position_price);
        * otherwise (F&O close to final, before the pre-open, an unverified day): every offhours_seconds, backed off
          after failures while the market is quiet (``_offhours_wait``)."""
        if requested:
            return True, "read requested"
        last = _parse(self.state.get("last_sync_at"))
        if last is None:
            return True, "first read of this process"
        final = positions_final_at(now, self.cfg)
        ok = _parse(self.state.get("last_ok_sync_at"))
        if final is not None and ok is not None and ok >= final:
            return False, "market closed: positions read after the close; next read at the pre-open"
        wait = self._offhours_wait(now)
        if (now - last).total_seconds() >= wait:
            return True, f"off-hours read (every {wait:g} s)"
        return False, f"waiting {wait:g} s between off-hours reads ({self._offhours_failures} failed in a row)"

    async def offhours_pass(self, now: datetime, requested: bool = False) -> bool:
        """One worker pass outside the session: the account read when ``offhours_due``, else only the outbox. True when
        it read."""
        due, why = self.offhours_due(now, requested)
        self.state["offhours"] = why
        if not due:
            await self.deliver_pending()
            return False
        result = await self.sync_once(now, price_alerts=False)
        self._offhours_failures = 0 if result.get("last_sync_status") == "OK" else self._offhours_failures + 1
        return True

    async def worker(self) -> None:
        while True:
            self.beat()
            try:
                now = datetime.now(timezone.utc)
                is_open, reason = market_open(now, self.cfg)
                self.state["market"] = reason
                requested, self._sync_requested = self._sync_requested, False   # T-914: a "read now" request
                if is_open:
                    await self.session_pass(now, requested)
                else:
                    await self.offhours_pass(now, requested)
                self.report(None)
            except Exception as exc:
                log.warning("personal_trades_worker_failed error=%s", type(exc).__name__,
                            extra={"error_class": type(exc).__name__})
                self.report(exc)
            await self._wait_next()

    # ── read models ──
    def positions(self, now: datetime | None = None, status: str = "open") -> dict:
        """Live views default to OPEN positions (T-253). ``status``: open (default), closed (today's closed legs) or
        all. The ``day`` block is the one set of day numbers every UI shows (same source as every leg row)."""
        if status not in POSITION_FILTERS:
            raise ValueError(f"status must be one of {', '.join(POSITION_FILTERS)}")
        self.initialize()
        now = now or datetime.now(timezone.utc)
        today = now.astimezone(IST).date().isoformat()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN' OR "
                                "substr(closed_at,1,10) >= ? ORDER BY first_seen", (
                                    (now.astimezone(IST).date() - timedelta(days=1)).isoformat(),)).fetchall()
            records = self._records_today(conn, today)
            payloads = trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])
        carried_today = {r["position_key"] for r in records if r.get("carried")}
        day = self._day(records, today)
        entries_today = _num(day.get("entries_today"))
        items, superseded, open_now = [], [], []
        for pos in payloads:
            if pos["status"] == "CLOSED" and _parse(pos["closed_at"]).astimezone(IST).date().isoformat() != today:
                continue
            if pos["status"] not in ("OPEN", "CLOSED"):   # SUPERSEDED by the audited repair (T-407): kept, not shown
                continue
            if _superseded_carry_close(pos, today, carried_today):
                superseded.append(pos["id"])
                continue
            if pos["status"] == "OPEN":
                open_now.append(pos)
            if status != "all" and pos["status"] != status.upper():
                continue
            if pos.get("carried_into") == today:
                pos = {**pos, "carried": True}   # an earlier session's leg carried into today (T-405)
            items.append(self._view(pos, now=now, entries_today=entries_today))
        # T-2113: the day's open figures at the same price the rows show (position_price), not the stored sync price
        priced = [self._at_price(p, now) for p in open_now]
        open_now = [p for p, _ in priced]
        self._open_figures(day, open_now, today)
        day["day_net"] = self._served_day_net(self._day_net(records, priced, today, now), today, now)
        return {"as_of": _iso(now), "source": SOURCE, "items": items, "sync": dict(self.state), "filter": status,
                "superseded": superseded,
                "day": day, "quote": self.quote_state(now),
                "label": "Your positions (personal trades) — MIA rule levels, decision support only, no orders placed"}

    def _at_price(self, pos: dict, now: datetime) -> tuple[dict, dict]:
        """An OPEN leg re-marked at THE price every row shows (position_price, T-1327) and that price block."""
        price = self.position_price(pos, now)
        un = self._unrealised(pos, price["ltp"]) if price["ltp"] is not None else None
        if un is not None and price["ltp"] != pos.get("ltp"):
            pos = {**pos, "ltp": price["ltp"], "unrealised": un, "pnl": un}
        return pos, price

    def _day_net(self, records: list[dict], priced: list[tuple[dict, dict]], today: str, now: datetime) -> dict:
        """T-2113: THE day net (fills_basis.day_net) with its source and as-of time; every screen reads this block.
        Closed legs of today: the contract's pnl_today - charges_today. Open legs: today's realised + open P&L at the
        row price - the charges of today's executed orders. An open record of an earlier session that was not carried
        into today adds only its open P&L (its orders and realised part belong to its own day). The figure is as
        current as its oldest price; in the session a price or a positions read older than the quote age is STALE;
        before the first positions read of the IST day there is no figure for that day (never yesterday's legs)."""
        costs_cfg = self._costs_cfg()
        legs = []
        for r in records:
            if r.get("status") != "CLOSED":
                continue
            c = self._contract(r, costs_cfg, self._carried_on(r, today))
            legs.append({"name": r.get("display_name") or r.get("tradingsymbol"), "status": "CLOSED",
                         "realised_today": c["pnl_today"], "unrealised_today": 0.0,
                         "charges_today": c["charges_today"], "reason": c["net_today_reason"]})
        for pos, _ in priced:
            tf = self._today(pos, today)
            of_today = self._session_day(pos) == today or self._carried_on(pos, today)
            paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                                _num(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                                _num(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                                exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))
            charges = (None if paid["entry"] is None or paid["partial_exit"] is None
                       else round(paid["entry"] + paid["partial_exit"], 2)) if of_today else 0.0
            legs.append({"name": pos.get("display_name") or pos.get("tradingsymbol"), "status": "OPEN",
                         "realised_today": tf["realised_today"] if of_today else 0.0,
                         "unrealised_today": tf["unrealised_today"], "charges_today": charges,
                         "reason": tf["pnl_today_reason"] or paid["reason"]})
        out = {"date": today, **fills_basis.day_net(legs)}
        last_ok = _parse(self.state.get("last_ok_sync_at"))
        times = [_parse(price.get("price_at")) for _, price in priced]
        out["as_of"] = (_iso(min(times)) if priced and all(times) else _iso(last_ok))
        open_, market = market_open(now, self.cfg)
        stale_legs = [pos.get("display_name") or pos.get("tradingsymbol") for pos, price in priced if price["stale"]]
        read_old = last_ok is None or (now - last_ok).total_seconds() > self.cfg.quote_max_age_seconds
        if last_ok is None or last_ok.astimezone(IST).date().isoformat() != today:
            when = last_ok.astimezone(IST).strftime("%d %b %H:%M IST") if last_ok else "never"
            out.update(value=None, stale=True, state="NO_READ_TODAY",
                       reason=f"no positions read yet on {today} (last read {when}): today's net starts at the first "
                              "read", label=f"no read yet today · last read {when}")
        elif open_ and (stale_legs or read_old):
            out.update(stale=True, state="STALE", label=(
                f"stale · price older than {self.cfg.quote_max_age_seconds:g} s on {', '.join(stale_legs[:3])}"
                if stale_legs else f"stale · last positions read older than {self.cfg.quote_max_age_seconds:g} s"))
        elif open_:
            out.update(stale=False, state="LIVE", label="live")
        else:
            at = _parse(out["as_of"])
            out.update(stale=False, state="MARKET_CLOSED" if market in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY")
                       else "SESSION_UNKNOWN",
                       label=f"{_closed_words(today)} · last price "
                             f"{at.astimezone(IST).strftime('%H:%M') if at else 'time unknown'}"
                       if market in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY")
                       else f"market session unknown ({market})")
        if out["legs"] == 0 and out["value"] is not None:
            out["label"] = f"no trades today · {out['label']}"   # ₹0 is the day, said as such (never "not available")
        return out

    def _served_day_net(self, live: dict, today: str, now: datetime) -> dict:
        """T-2113 (live 29 Oct 03:20, 776ac4f2: "My day, net: Not available" on every screen): off-market the day net
        is the one the LAST SESSION closed with, labelled "Closed · <date>". The session comes from market_schedule
        (``quiet_since``: the F&O close that began the quiet spell), never the calendar date: after midnight, on a
        weekend or a holiday the calendar day has no session, and a read made then (a process start at 02:56 IST)
        rebuilt the 29th from no fills, so the recomputed figure was unknown. The kept figure is the one the read
        after that session's close computed (``_keep_day_net``). While prices can move (``quiet_since`` None) and on
        the evening of the session itself the live figure is served. No kept figure: unknown with the reason."""
        quiet = quiet_since(now, self.cfg)
        session = quiet.astimezone(IST).date().isoformat() if quiet is not None else None
        if session is None or session == today:
            return live
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_day_net WHERE session=?", (session,)).fetchone()
        if row is not None:
            kept = json.loads(row["payload"])
            words = _closed_words(session)
            return {**kept, "date": session, "session": session, "state": "MARKET_CLOSED", "stale": False,
                    "label": f"{words} · no trades" if kept.get("legs") == 0 and kept.get("value") is not None
                    else words, "kept": True}
        return {**live, "date": session, "session": session, "value": None, "stale": True, "state": "NOT_KEPT",
                "kept": False, "label": f"{_closed_words(session)} · day net not kept",
                "reason": f"no day net kept for the {session} session (no positions read succeeded after its close)"}

    def _keep_day_net(self, now: datetime) -> None:
        """T-2113: keep the day net of a read made after the session's close on that session's own IST day (the
        off-hours read once the positions are final), so the night, weekend and holidays serve it. A known figure is
        never replaced by an unknown one (a later failed fills read)."""
        quiet = quiet_since(now, self.cfg)
        today = now.astimezone(IST).date().isoformat()
        if quiet is None or quiet.astimezone(IST).date().isoformat() != today:
            return
        net = self.positions(now, "open")["day"]["day_net"]
        if net.get("date") != today:
            return
        with self.repo.connect() as conn:
            old = conn.execute("SELECT payload FROM personal_day_net WHERE session=?", (today,)).fetchone()
            if net.get("value") is None and old is not None and json.loads(old["payload"]).get("value") is not None:
                return
            conn.execute("INSERT INTO personal_day_net(session, payload, kept_at) VALUES (?,?,?) ON CONFLICT(session) "
                         "DO UPDATE SET payload=excluded.payload, kept_at=excluded.kept_at",
                         (today, json.dumps(net, sort_keys=True, allow_nan=False), _iso(now)))

    @classmethod
    def _today(cls, pos: dict, today: str | None) -> dict:
        """T-539: today's figures of one leg record (fills_basis.today_figures); carried = carried into `today`."""
        carried = cls._carried_on(pos, today) if today else bool(pos.get("carried"))
        return fills_basis.today_figures(pos.get("side"), pos.get("status"), _num(pos.get("realised")),
                                         _num(pos.get("unrealised")), carried, pos.get("carry_day"))

    @classmethod
    def _open_figures(cls, day: dict, open_now: list[dict], today: str | None = None) -> None:
        """Rehearsal 9 Oct: the day block's open count and open P&L are the OPEN legs this same read lists (the header
        said "0 open, ₹0.00" while the list showed one open leg: an earlier session's OPEN record not yet marked as
        carried into today). Open figures are a "now" fact, so they follow the listed rows; an unknown leg P&L makes
        the total unknown (None), never 0. Realised / entries stay today's session records.
        T-539: `unrealised` / `total` are TODAY's (a carried quantity marked from the previous close, Kite's day view);
        the since-entry open figure stays in `unrealised_since_entry` / `total_since_entry`."""
        un = [cls._today(p, today)["unrealised_today"] for p in open_now]
        unreal = None if any(u is None for u in un) else round(sum(un), 2)
        un_entry = [_num(p.get("unrealised")) for p in open_now]
        unreal_entry = None if any(u is None for u in un_entry) else round(sum(un_entry), 2)
        day["open_legs"] = len(open_now)
        day["unrealised"] = unreal
        day["total"] = None if day.get("realised") is None or unreal is None else round(day["realised"] + unreal, 2)
        day["unrealised_since_entry"] = unreal_entry
        entry_r = day.get("realised_since_entry")
        day["total_since_entry"] = None if entry_r is None or unreal_entry is None else round(entry_r + unreal_entry, 2)
        day["open_basis"] = "the OPEN legs listed by this read (fills basis); unknown leg P&L = unknown total"

    def _day(self, records: list[dict], today: str) -> dict:
        """THE day summary (fills_basis.day_summary) over today's leg records; entries vs the configured limit is
        information only. Costs come from costs.yaml for bought options (None when any closed leg has none)."""
        limit = next((v for v in (_num(((r.get("levels") or {}).get("risk") or {}).get("max_trades_per_day"))
                                  for r in records) if v), None)
        costs_cfg = self._costs_cfg()
        items, since_entry = [], []
        for r in records:
            # T-539: the day block is TODAY's: a carried leg's charges are today's orders only
            # T-620: a closed leg's charges are the contract's charges_today (one builder, incl. a square-off charge)
            c = self._contract(r, costs_cfg, self._carried_on(r, today)) if r.get("status") == "CLOSED" else None
            ch = ({**(c["charges_today_parts"] or {}), "total": c["charges_today"], "reason": c["charges_today_reason"]}
                  if c else None)
            # a leg carried into today is not an entry of today (T-405), whatever its own session recorded
            # T-539: day figures are TODAY's (carried quantity marked from the previous close, Kite's day view)
            tf = self._today(r, today)
            since_entry.append(_num(r.get("realised")))
            items.append({**r, "carried": self._carried_on(r, today), "costs": c["charges_today"] if c else None,
                          "charges": ch, "realised": tf["realised_today"], "unrealised": tf["unrealised_today"],
                          "pnl_today_reason": tf["pnl_today_reason"]})
        out = fills_basis.day_summary(items, today, int(limit) if limit else None)
        out["realised_since_entry"] = None if any(v is None for v in since_entry) else round(sum(since_entry), 2)
        reasons = sorted({i["pnl_today_reason"] for i in items if i.get("pnl_today_reason")})
        out.update(pnl_day_basis="TODAY: legs opened today since entry; carried quantity from the previous session "
                                 "close (Kite close_price), as Kite's day / M2M view",
                   pnl_day_reason="; ".join(reasons) or None)
        out["budget"] = self._day_budget(records, today)
        losses = [_parse(r.get("closed_at")) for r in records if r.get("status") == "CLOSED"
                  and _num(r.get("realised")) is not None and r["realised"] < 0 and r.get("closed_at")]
        last = max(losses) if losses else None
        out["last_loss_closed_at"] = _iso(last)
        now = datetime.now(timezone.utc)
        out["minutes_since_last_loss"] = round((now - last).total_seconds() / 60, 1) if last else None
        # T-993 (2): the last exit of the day, for the "just exited" card (shown for REENTRY_WINDOW_MINUTES)
        exits = [at for at in (_parse(r.get("closed_at")) for r in records if r.get("status") == "CLOSED") if at]
        last_exit = max(exits) if exits else None
        out["last_exit_closed_at"] = _iso(last_exit)
        out["minutes_since_last_exit"] = round((now - last_exit).total_seconds() / 60, 1) if last_exit else None
        # user 8 Oct 2026 (second risk opinion): give-back from today's peak (rupees, % of the peak) + the trade count
        out.update(peak_give_back(items))
        if PersonalTracker._adv_limits is None:
            PersonalTracker._adv_limits = advisory_limits()
        adv = PersonalTracker._adv_limits
        per_day = adv.get("trades_per_day")
        by_day = self._history_by_day(costs_cfg)
        history = entries_history(by_day, per_day) if per_day and by_day is not None else None
        out["entries_advisory"] = entries_advisory(out.get("entries_today"), per_day, history,
                                                   bool(adv.get("guardrails_enabled")))
        # T-993 (2, 7): facts about his own history (advisory only, D-006): re-entry record, per-day gave-back
        out["reentry_record"] = reentry_record(by_day) if by_day is not None else None
        out["gave_back_days"] = gave_back_days(by_day) if by_day is not None else None
        return out

    _hist_cache: tuple | None = None

    def _history_by_day(self, costs_cfg) -> dict[str, list[dict]] | None:
        """Every stored session's legs (session day -> legs with their since-entry charges), for the own-history facts
        (entries_history, reentry_record, gave_back_days). Read-only; cached until a stored leg changes; None when the
        store cannot be read (the facts are then omitted)."""
        try:
            with self.repo.connect() as conn:
                stamp = conn.execute("SELECT COUNT(*), MAX(updated_at) FROM personal_positions").fetchone()
                key = tuple(stamp)
                if self._hist_cache and self._hist_cache[0] == key:
                    return self._hist_cache[1]
                rows = trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in
                                                   conn.execute("SELECT payload FROM personal_positions").fetchall()])
        except Exception:   # noqa: BLE001 - an own-data hint; unknown means it is omitted
            return None
        by_day: dict[str, list[dict]] = {}
        for pos in rows:
            if pos.get("status") not in ("OPEN", "CLOSED") or pos.get("carried"):
                continue
            # T-620: a closed leg's charges are the contract's charges_since_entry (one builder)
            ch = (self._contract(pos, costs_cfg, False)["charges_since_entry"]
                  if pos["status"] == "CLOSED" and costs_cfg is not None else None)
            by_day.setdefault(self._session_day(pos), []).append({**pos, "costs": ch})
        self._hist_cache = (key, by_day)
        return by_day

    @staticmethod
    def _costs_cfg():
        try:
            from replay_lab.outcomes import load_costs
            return load_costs()
        except Exception:   # costs are optional: unknown stays unknown
            return None


    def quote_state(self, now: datetime) -> dict:
        """Age of the last price read, said honestly: outside the session (after the close, a weekend or holiday) an
        old price is "market closed · last price at close", not STALE; STALE only while the session is open."""
        open_, why = market_open(now, self.cfg)
        q = self._quote_at
        age = round((now - q).total_seconds(), 1) if q else None
        closed = why in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY")
        if not open_:
            state = "MARKET_CLOSED" if closed else "SESSION_UNKNOWN"
            label = ("market closed · last price at close" if closed else
                     f"market session unknown ({why}) · last price read "
                     f"{q.astimezone(IST).strftime('%H:%M') if q else '—'}")
        elif age is None or age > self.cfg.quote_max_age_seconds:
            state, label = "STALE", f"price older than {self.cfg.quote_max_age_seconds:g} s"
        else:
            state, label = "LIVE", "live"
        base = {"as_of": _iso(q), "age_seconds": age, "state": state, "label": label, "market": why,
                "max_age_seconds": self.cfg.quote_max_age_seconds}
        return {**base, **self.live_quote(now, base)}   # 8 Oct: source KITE_WS (live) or KITE_REST (delayed)

    def _view(self, pos: dict, now: datetime | None = None, entries_today: float | None = None) -> dict:
        price = None
        if pos["status"] == "OPEN":   # T-1327: the one price (and its age) the 1 s price feed serves, never a second
            price = self.position_price(pos, now or datetime.now(timezone.utc))
            if price["ltp"] is not None and price["ltp"] != pos.get("ltp"):
                un = self._unrealised(pos, price["ltp"])
                pos = {**pos, "ltp": price["ltp"], **({"pnl": un, "unrealised": un, "leg_pnl": None if pos.get(
                    "realised") is None else round(pos["realised"] + un, 2)} if un is not None else {})}
        levels = pos.get("levels") or {}
        risk = levels.get("risk") or {}
        entry, ltp = pos.get("avg_price"), pos.get("ltp")
        sign = 1 if pos.get("side") == "BUY" else -1
        is_open = pos["status"] == "OPEN"
        view = {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"], "exchange": pos["exchange"],
                # one name everywhere: Zerodha display name for reading, raw tradingsymbol for copy
                "name": pos.get("display_name") or pos["tradingsymbol"], "display_name": pos.get("display_name"),
                "instrument_token": pos.get("instrument_token"), "kind": pos.get("kind"),
                "underlying": pos.get("underlying"), "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                "option_type": pos.get("option_type"), "product": pos.get("product"), "side": pos.get("side"),
                "quantity": pos.get("quantity"), "lot_size": pos.get("lot_size"),
                "lots": lots_of(pos.get("quantity"), pos.get("lot_size"), None if pos["status"] != "OPEN" else pos.get("lots")),
                "leg_no": pos.get("leg_no"), "max_quantity": pos.get("max_quantity"),
                "avg_price": entry, "avg_basis": pos.get("avg_basis"), "entry_price": pos.get("entry_price"),
                "anchor_entry": pos.get("anchor_entry"), "ltp": ltp, "broker_gtt": pos.get("broker_gtt"),
                "product_reconciliation": pos.get("product_reconciliation"),
                # open P&L = (LTP - average) x quantity on the fills basis; leg_pnl adds the realised part
                "pnl": pos.get("pnl") if is_open else pos.get("realised"), "realised": pos.get("realised"),
                "unrealised": pos.get("unrealised") if is_open else 0.0, "leg_pnl": pos.get("leg_pnl"),
                "pnl_basis": pos.get("pnl_basis"),
                "pnl_pct": round(sign * (ltp - entry) / entry * 100, 2) if is_open and entry and ltp is not None
                else (round(sign * (pos["exit_price"] - entry) / entry * 100, 2)
                      if not is_open and entry and pos.get("exit_price") is not None else None),
                "opened_at": pos.get("opened_at"), "opened_at_basis": pos.get("opened_at_basis"),
                "status": pos["status"], "closed_at": pos.get("closed_at"), "exit_price": pos.get("exit_price"),
                "exit_price_basis": pos.get("exit_price_basis"),
                "levels": {"status": levels.get("status"), "stop": levels.get("stop"), "targets": levels.get("targets") or [],
                           "trailing_stop": pos.get("current_stop") if pos.get("current_stop") != levels.get("stop") else None,
                           "current_stop": pos.get("current_stop"),
                           "underlying_invalidation": levels.get("underlying_invalidation"),
                           "method": levels.get("method"), "label": levels.get("label"),
                           "config_version": levels.get("config_version"), "reasons": levels.get("reasons") or []},
                # T-1322: MIA's entry checks (e.g. risk_reward FAIL) for the weak-entry chip and the evening review
                # T-1522: reward_risk on the gate's basis (rr_used names the target), from the one helper
                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "reward_risk": risk.get("reward_risk"),
                         "rr_used": risk.get("rr_used"),
                         "checks": [dict(c) for c in risk.get("checks") or [] if isinstance(c, dict)]},
                "events": [{"type": e["event_type"], "at": e["event_timestamp"], "price": e["price"],
                            "message": e["message"], "latency_seconds": e.get("latency_seconds"),
                            "retired": e["event_type"] in retired,
                            "retired_label": "retired rule" if e["event_type"] in retired else None}
                           for retired in (retired_event_types(),) for e in self.events_for(pos["id"])],
                "carry_outcomes": self.carry_outcomes_for(pos["id"]),
                "idea_link": self.idea_link_for(pos["id"])}
        view["user_plan"] = pos.get("user_plan")
        view["level_sources"] = level_sources(pos) if is_open else None   # T-1311: one level source, MIA vs yours
        view["price_source"], view["price_at"] = pos.get("price_source"), pos.get("price_at")   # live tick vs REST
        if price is not None:   # T-1327: the price block every reader shows: source, its own time, age, label
            view["price"] = price
            view["price_source"], view["price_at"] = price["source"], price["price_at"]
        view["first_seen"] = pos.get("first_seen")
        view["anchor_entry"] = pos.get("anchor_entry")
        if pos.get("kind") == "OPTION":
            quote = pos.get("underlying_quote") or {}
            view.update(underlying_ltp=quote.get("ltp"), underlying_as_of=quote.get("as_of"),
                        underlying_source=quote.get("source"),
                        underlying_reason=quote.get("reason") or
                        (None if quote.get("ltp") is not None else "Signal Engine quote has not been captured"))
        # R-083: ONE verdict (HOLD / BOOK / EXIT) from the technical stop, trail and targets only; the clients
        # render it. Sizing (risk at the rule stop, facts only, T-887) is separate information, never a stop.
        view["verdict"] = verdict_for({**view, "levels": view["levels"]}) if is_open else None
        view["sizing"] = sizing_for(view) if is_open else None
        if view["verdict"] is not None:
            at = (now or datetime.now(timezone.utc)).astimezone(IST)
            bounds = session_bounds(self.cfg, at.date())
            if PersonalTracker._adv_limits is None:
                PersonalTracker._adv_limits = advisory_limits()
            broken = advisory_rules(pos, view["sizing"], PersonalTracker._adv_limits,
                                    entries_today=int(entries_today) if entries_today is not None else None,
                                    after_close=bounds is None or at.time() > bounds[1])
            view["verdict"] = {**view["verdict"], "rules_broken": broken,
                               "rules_basis": "advisory rules: they never block and never change the action"}   # D-006
            if broken and view["verdict"]["reason"] == "WITHIN_RULES":
                view["verdict"]["reason"] = "RULES_BROKEN_ADVISORY"
        costs_cfg = self._costs()
        # T-539: risk_inputs feed the daily budget (Tracker day block and Orchestrator /risk-day): TODAY's basis.
        # risk_now (the position's own risk and R) stays on the since-entry basis.
        view["risk_inputs"] = self._risk_inputs(pos, costs_cfg, day_basis=True)
        view["risk_now"] = self._risk_now(pos, self._risk_inputs(pos, costs_cfg), costs_cfg) if is_open else None
        view["time_facts"] = self._time_facts(pos, datetime.now(timezone.utc)) if is_open else None
        view["profit_steps"] = (self._profit_steps(pos, costs_cfg, datetime.now(timezone.utc))
                                if is_open and pos.get("kind") == "OPTION" else None)
        view.update(self._fills_view(pos))
        # T-620: THE per-leg P&L contract (fills_basis.pnl_contract); pnl_since_entry / pnl_today below are aliases
        contract = self._contract(pos, costs_cfg, bool(pos.get("carried")))
        view.update(contract)
        view.update(self._pnl_bases(pos, contract))
        if not is_open:
            src = fills_basis.exit_source(pos.get("fill_list"), pos.get("product"))
            view.update(exit_source=src["source"], exit_source_reason=src["reason"],
                        exit_source_basis=src.get("basis"))
            # T-1813: the one trade R of the closed leg (closed_r); the Desk's Review card reads it, never recomputes
            r = closed_r(pos, contract.get("net_since_entry"))
            view.update({k: v for k, v in r.items() if k != "trade_risk"})
            # T-1525: the rule review rides on every closed record (the Desk's monitor and Review read this view)
            types = [e["type"] for e in view["events"]]
            view["review"] = self.rule_review(pos, types, exit_slip(
                pos, types, abs(pos.get("closed_quantity") or pos.get("quantity") or 0) or None, r["trade_risk"]),
                view["idea_link"])
        # T-1185: the same answer split in two: what was filled and what the leg made (never from a level), and MIA's
        # advice (levels, trailed stop, your plan). The flat fields above stay for every existing reader.
        view["facts"] = {k: view.get(k) for k in FACT_KEYS if k in view}
        view["advice"] = trade_advice.advice_of(pos)
        return view

    def rule_review(self, pos: dict, event_types, slip: dict | None, idea_link: dict | None) -> dict:
        """T-1525: the closed leg's rule review (closed_rule_review), the one builder every reader renders."""
        if PersonalTracker._adv_limits is None:
            PersonalTracker._adv_limits = advisory_limits()
        return closed_rule_review(pos, event_types=event_types, idea_linked=idea_link is not None,
                                  limits=PersonalTracker._adv_limits, slip=slip)

    @classmethod
    def _contract(cls, pos: dict, costs_cfg, carried: bool) -> dict:
        """T-620: the leg's P&L contract (gross / charges / net since entry and today), the one builder."""
        return fills_basis.pnl_contract(pos, costs_cfg, carried, cls._square_off_charge_cfg())

    @classmethod
    def _pnl_bases(cls, pos: dict, contract: dict | None = None) -> dict:
        """T-539: the leg's two P&L figures, each with its basis. `pnl_since_entry` = realised + unrealised on the
        FIFO fills basis from the leg's entry (the existing pnl / realised / leg_pnl fields, unchanged); `pnl_today` =
        today's P&L with a carried quantity marked from the previous session close (Kite's day / M2M view). The
        carried quantity was bought in an earlier session, so its fill is not in today's fill list (Kite /trades is
        today only); `carry` names its quantity, carry price and the previous close instead.
        T-620: `pnl_since_entry` is an alias of the contract's gross_since_entry (one figure, one builder)."""
        if contract is None:
            contract = fills_basis.pnl_contract(pos, None, bool(pos.get("carried")))
        since = contract["gross_since_entry"]
        today = cls._today(pos, None)
        cd = pos.get("carry_day") or None
        return {"carried": bool(pos.get("carried")),
                "pnl_since_entry": since, "pnl_since_entry_basis": fills_basis.PNL_SINCE_ENTRY_BASIS,
                "pnl_today": today["pnl_today"], "pnl_today_basis": today["pnl_today_basis"],
                "pnl_today_reason": today["pnl_today_reason"], "realised_today": today["realised_today"],
                "unrealised_today": today["unrealised_today"],
                "carry": None if not cd else {k: cd.get(k) for k in ("quantity", "carry_price", "prev_close",
                                                                     "prev_close_source", "closed_quantity", "day")}}

    @staticmethod
    def _fills_view(pos: dict) -> dict:
        """T-391.BE1: the leg's Kite fills (time, side, qty, price, trade id, order id, OPEN/CLOSE effect) and their
        count, from the same fills the leg figures are built from. Older records have none: null + reason."""
        rows = pos.get("fill_list")
        if not isinstance(rows, list):
            return {"fills": None, "fill_count": None, "fills_reason":
                    "fills not stored for this leg (no fills read, or recorded before T-391.BE1)"}
        return {"fills": [{k: f.get(k) for k in ("time", "side", "qty", "price", "trade_id", "order_id", "effect")}
                          for f in rows], "fill_count": len(rows), "fills_reason": None,
                "fills_basis": "KITE_FILLS_TRADE_JOURNAL"}

    @staticmethod
    def _square_off_charge_cfg() -> dict | None:
        """zerodha.auto_square_off_charge from config/broker_rules.yaml (verified from Zerodha support, dated there)."""
        try:
            from orchestrator import option_guide
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_guide.load_config()
            return ((PersonalTracker._tf_cfg.get("broker_rules") or {}).get("zerodha") or {}).get("auto_square_off_charge")
        except Exception:  # noqa: BLE001 - unknown stays unknown
            return None

    def _risk_now(self, pos: dict, inputs: dict, costs_cfg) -> dict:
        """Design 9.2 for an open leg: risk at the current stop (from the average entry, all charges and the exit
        slippage, review M1) in rupees (T-887: no R against a personal 1R), the trade's own R-multiple now and the stop
        used. Unknown -> null + reason."""
        from orchestrator import daily_budget
        at = daily_budget.leg_at_stop(inputs, costs_cfg)
        # T-512 (re-review D-01): trade R is measured from the AVERAGE entry of the quantity held (the same FIFO
        # average the P&L uses), against the stop recorded at entry (T-391 MF2). The first lot's price (anchor_entry)
        # overstated R after lots were added and could give R the opposite sign to the rupee result.
        entry, ltp = _num(pos.get("avg_price")), _num(pos.get("ltp"))
        if entry is None:
            entry = _num(pos.get("anchor_entry"))
        initial = _num(((pos.get("levels_at_entry") or {}).get("stop")))
        if initial is None:
            initial = _num((pos.get("user_plan") or {}).get("initial_stop") or (pos.get("user_plan") or {}).get("stop"))
        side = 1 if pos.get("side") == "BUY" else -1
        risk = None if at["pnl_at_stop"] is None else round(-at["pnl_at_stop"], 2)
        return {"stop": inputs.get("current_stop"), "stop_source": inputs.get("stop_source"),
                "risk_at_stop": risk,
                # T-2050: the result at THE stop in force before charges (directional, any segment); a gain when a
                # trailed stop is past the entry. Known while a charge is not (then risk_at_stop is None + reason)
                "gross_at_stop": at["gross_at_stop"],
                "exit_charges": at["exit_charges"], "exit_slippage": at["exit_slippage"],
                "entry_charges": at["entry_charges"],
                "r_multiple_now": (round(side * (ltp - entry) / abs(entry - initial), 2)
                                   if None not in (ltp, entry, initial) and entry != initial else None),
                "r_multiple_basis": "the trade's own risk: average entry of the quantity held to the stop recorded at entry",
                "reason": at["reason"] if risk is None else None,
                "text": ("risk not known: no stop set" if inputs.get("current_stop") is None else None)}   # T-1728: plain words

    def set_plan(self, position_id: str, stop: float, targets: list[float] | None = None,
                 now: datetime | None = None, exit_at: str | None = None, source: str | None = None) -> dict:
        """The user's OWN plan for an OPEN position (6 Oct: "no stop set" must be fixable in the UI): stop, optional
        targets, and (T-1906, T-1035 slice 2) an optional plan exit time ``exit_at`` ('HH:MM' IST, today, inside the
        trading window of config/session_schedule.yaml) and ``source`` (where the idea came from, e.g. "Liquide";
        typed by the owner and labelled as his). Recorded with its time; R and the outcome use the stop recorded first.
        On an own trade (no MarketMind idea plan behind it) the plan drives the lifecycle alerts: your stop, your
        targets and your exit time (``_check_own_plan`` / ``_time_check``). It changes no verdict and can only be set
        while the position is open (never after the outcome is known). A later call without exit_at / source keeps
        the ones recorded before."""
        self.initialize()
        now = now or datetime.now(timezone.utc)
        stop = _num(stop)
        if stop is None or stop <= 0:
            raise ValueError("stop must be a positive price")
        clean = [t for t in (_num(v) for v in (targets or [])) if t is not None and t > 0][:3]
        exit_iso = _plan_exit_at(exit_at, now) if exit_at not in (None, "") else None
        source = _plan_source(source)
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_positions WHERE id=?", (position_id,)).fetchone()
            if row is None:
                raise LookupError("position not found")
            pos = trade_advice.hydrate(conn, [json.loads(row["payload"])])[0]
            if pos.get("status") != "OPEN":
                raise ValueError("a stop can only be recorded while the position is open")
            entry = _num(pos.get("anchor_entry")) or _num(pos.get("avg_price"))
            buy = pos.get("side") == "BUY"
            if entry is not None and ((buy and stop >= entry) or (not buy and stop <= entry)):
                raise ValueError(f"stop must be {'below' if buy else 'above'} the entry {entry:g} to define the risk")
            prior = pos.get("user_plan") or {}
            # Trader review (T-400): R is measured against the stop recorded FIRST (at entry, or the first time the user
            # recorded one), never the latest; the current stop is a separate field and every move is an event.
            initial = _num(prior.get("initial_stop")) if prior else None
            if initial is None:
                initial = _num(prior.get("stop")) if prior else None
            first = initial is None
            moves = list(prior.get("moves") or [])
            if not first and _num(prior.get("stop")) != stop:
                moves.append({"from": prior.get("stop"), "to": stop, "at": _iso(now)})
            pos["user_plan"] = {"stop": stop, "targets": clean, "set_at": _iso(now), "entry_at_set": entry,
                                "source": "USER", "initial_stop": stop if first else initial,
                                "initial_set_at": _iso(now) if first else prior.get("initial_set_at") or prior.get("set_at"),
                                "moves": moves,
                                "exit_at": exit_iso or prior.get("exit_at"),
                                "idea_source": source or prior.get("idea_source"),
                                "alerts": prior.get("alerts") or {"targets_hit": 0, "stop_hit": False}}
            if not first and _num(prior.get("stop")) != stop:
                self._emit(conn, pos, "USER_STOP_MOVED", f"{len(moves)}|{stop}", stop, now,
                           f"{pos['tradingsymbol']}: your stop moved from {prior.get('stop')} to {stop} "
                           f"(R stays measured from the stop recorded first, {initial}).")
            self._save(conn, pos, now)
        return {"id": position_id, "user_plan": pos["user_plan"]}

    def closed_trades(self, start: date, end: date) -> dict:
        self.initialize()
        costs_cfg = self._costs_cfg()
        costs_for = None
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions WHERE status='CLOSED'").fetchall()
            records = trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])
        # T-405 (legacy rows written before the fix and not yet repaired, T-407): an earlier session's record closed
        # with no fills on the day a carried leg record of that day exists is the same position; listing both counted
        # it twice. It is left out exactly as in the positions view (_superseded_carry_close).
        carried_by_day: dict[str, set] = {}
        for pos in records:
            if pos.get("carried"):
                carried_by_day.setdefault(self._session_day(pos), set()).add(pos.get("position_key"))
        items, superseded = [], []
        for pos in records:
            closed = _parse(pos["closed_at"]).astimezone(IST)
            if not start <= closed.date() <= end:
                continue
            day = closed.date().isoformat()
            if _superseded_carry_close(pos, day, carried_by_day.get(day, set())):
                superseded.append(pos["id"])
                continue
            items.append(self._closed_view(pos, costs_cfg, costs_for))
        items.sort(key=lambda i: i["exit_at"])
        # T-977: execution facts of each leg from the recorded orders (read only) and the period's exit-wait pattern
        from trade_tracker import order_history
        with self.repo.connect() as conn:
            orders = order_history.load_orders(conn, {i["tradingsymbol"] for i in items})
        thin_limit = order_history.thin_lots_limit()
        for item in items:
            item["execution"] = order_history.execution(item, orders, thin_limit)
        return {"from": start.isoformat(), "to": end.isoformat(), "source": SOURCE, "items": items,
                "execution_summary": order_history.summary(items),
                "superseded": superseded,
                "costs_config_version": (costs_cfg or {}).get("config_version"),
                "limitations": ["Per-leg entry, exit and P&L come from the day's fills (FIFO, "
                                f"{fills_basis.BASIS}); Kite's day-average price is never used.",
                                "A closed leg without fills has an unknown P&L (null), never 0.",
                                "Net = gross - charges from config/costs.yaml (brokerage per executed order, STT, "
                                "exchange, SEBI, stamp, GST); no slippage is added to real fills. Options exercise "
                                "STT at expiry is not modelled.",
                                "Outcome NO_STOP_RECORDED: no stop was recorded for the leg (the MIA rule levels "
                                "were unavailable or the leg opened and closed between two reads), so R is unknown."]}

    def _closed_view(self, pos: dict, costs_cfg, costs_for) -> dict:
        entry, exit_ = pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price"), \
            pos.get("exit_price")
        quantity = abs(pos.get("closed_quantity") or pos.get("quantity") or 0) or None
        lot = pos.get("lot_size")
        # T-620: gross / charges / net are THE per-leg contract (fills_basis.pnl_contract); gross_pnl, costs, net_pnl
        # and square_off_charge below are aliases of it, never a second calculation. The contract's gross includes a
        # carried leg's earlier-session realised part (T-405) and its charges include a broker exit's square-off
        # charge (T-391.BE3), exactly as this view computed them before.
        carried = bool(pos.get("carried")) or bool(pos.get("carried_into"))
        contract = self._contract(pos, costs_cfg, carried)
        gross, net = contract["gross_since_entry"], contract["net_since_entry"]
        net_reason = contract["net_since_entry_reason"]
        charges = fills_basis.leg_charges(pos, costs_cfg)
        costs = charges if charges.get("total") is not None else None
        src = fills_basis.exit_source(pos.get("fill_list"), pos.get("product"))
        rms = contract["square_off_charge"]
        at_entry = pos.get("levels_at_entry") or {}
        stop, stop_source, _ = entry_stop_of(pos)   # T-1525: the one entry-stop rule (also the review's)
        user_plan = pos.get("user_plan") or {}
        r = closed_r(pos, net)
        trade_risk = r["trade_risk"]
        types = [e["event_type"] for e in self.events_for(pos["id"])]
        slip = exit_slip(pos, types, quantity, trade_risk)
        opened, closed = _parse(pos.get("opened_at")), _parse(pos.get("closed_at"))
        first = next((t for t in types if t in {"TARGET_1_HIT", *STOP_HIT_KINDS}), None)
        # 6 Oct ("outcome is coming as no levels"): the old NO_LEVELS hid WHY. A leg has a stop only when the MIA rule
        # levels were AVAILABLE while it was open; a leg that opened and closed between two reads (backfilled from
        # fills) or whose levels request failed has none. Nothing is invented after the fact.
        has_stop = _num(stop) is not None
        outcome = ("T1_BEFORE_STOP" if first == "TARGET_1_HIT" else "STOP_FIRST" if first in STOP_HIT_KINDS
                   else "NEITHER" if has_stop else "NO_STOP_RECORDED")
        no_stop_reason = None if has_stop else no_stop_reason_of(pos)
        return {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"],
                "name": pos.get("display_name") or pos["tradingsymbol"], "kind": pos.get("kind"),
                # T-1454: the contract's Kite token, so the after-close archive can fetch the bars of what was traded
                "instrument_token": pos.get("instrument_token"),
                "underlying": pos.get("underlying"), "side": pos.get("side"), "product": pos.get("product"),
                "leg_no": pos.get("leg_no"),
                "entry_at": pos.get("opened_at"), "entry_at_basis": pos.get("opened_at_basis"), "entry_price": entry,
                "exit_at": pos.get("closed_at"), "exit_price": exit_, "exit_price_basis": pos.get("exit_price_basis"),
                "quantity": quantity, "lot_size": lot, "gross_pnl": gross, "costs": costs, "net_pnl": net,
                "net_pnl_reason": net_reason, "pnl_basis": pos.get("pnl_basis"),
                **{k: r[k] for k in ("r_multiple", "r_gross", "r_net", "r_basis")},
                "exit_slip": slip, "review": self.rule_review(pos, types, slip, self.idea_link_for(pos["id"])),
                "user_stop_moves": (user_plan.get("moves") or []) if user_plan else [],
                "hold_minutes": round((closed - opened).total_seconds() / 60, 1) if opened and closed else None,
                "outcome": outcome, "no_stop_reason": no_stop_reason, "stop": stop, "stop_source": stop_source,
                "user_plan": user_plan or None,
                "levels_at_entry": at_entry or None, "events": types,
                # T-913: which of `events` are retired types (config/alerts.yaml retired.events, the one list), so the
                # UI labels them "retired rule" without a copy of the list of its own
                "retired_events": sorted(set(types) & retired_event_types()),
                "opened_at_utc": pos.get("opened_at"), "lots": (quantity // int(lot)) if lot and quantity and not quantity % int(lot) else None,
                "option_type": pos.get("option_type"), "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                "exchange": pos.get("exchange"), "max_quantity": pos.get("max_quantity"),
                "carried": carried,
                "exit_source": src["source"], "exit_source_reason": src["reason"],
                "exit_source_basis": src.get("basis"),
                # T-539 / T-620: the contract (pnl_today = the leg's P&L on its exit day, carried quantity from the
                # previous close; charges_today / net_today on that day) incl. square_off_charge
                **contract,
                **self._fills_view(pos)}


def personal_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/tracker/personal/positions")
    async def personal_positions(status: str = Query(default="open", pattern="^(open|closed|all)$"),
                                 open_only: bool = False) -> dict[str, Any]:
        """``status=open`` (default, T-253: live views show open positions only) | closed | all, or
        ``open_only=true`` (= status=open). The ``day`` block is the single source of the day's numbers."""
        return await asyncio.to_thread(tracker.positions, None, "open" if open_only else status)

    @router.get("/api/tracker/personal/prices")
    async def personal_prices() -> dict[str, Any]:
        """Open positions' live price (Kite stream) or the delayed REST snapshot, its age, P&L at that price and the
        alert sequence. Small and cheap: the UI reads it every second while a position is open (8 Oct 2026)."""
        return await asyncio.to_thread(tracker.live_prices)

    @router.get("/api/tracker/personal/day")
    async def personal_day() -> dict[str, Any]:
        """The one day summary (trades = completed legs, realised, unrealised, total, entries vs limit)."""
        body = await asyncio.to_thread(tracker.positions, None, "open")
        return {"as_of": body["as_of"], "source": SOURCE, **body["day"]}

    @router.get("/api/tracker/personal/trades")
    async def personal_trades(from_: date = Query(alias="from"), to: date = Query()) -> dict[str, Any]:
        if to < from_:
            raise HTTPException(422, "'to' is before 'from'")
        return await asyncio.to_thread(tracker.closed_trades, from_, to)

    @router.post("/api/tracker/personal/positions/{position_id}/plan")
    async def personal_plan(position_id: str, body: dict = Body(...)) -> dict[str, Any]:
        """Record the user's own plan for an OPEN position: stop, optional targets, exit_at ('HH:MM' IST), source.
        On an own trade it drives the stop / target / plan-exit alerts (T-1906)."""
        try:
            return await asyncio.to_thread(tracker.set_plan, position_id, body.get("stop"), body.get("targets"),
                                           None, body.get("exit_at"), body.get("source"))
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/api/tracker/personal/positions/{position_id}/idea-link")
    async def personal_idea_link(position_id: str, body: dict = Body(...)) -> dict[str, Any]:
        """Store or remove the user's annotation linking a personal position to an idea; no trade action occurs."""
        try:
            return await asyncio.to_thread(tracker.record_idea_link, position_id, body)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/api/tracker/personal/sync")
    async def personal_sync() -> dict[str, Any]:
        """Force one read (cross-site guard applies; rate-limited by PERSONAL_SYNC_MIN_SECONDS)."""
        import time as _time
        now = _time.monotonic()
        if tracker._last_manual is not None and now - tracker._last_manual < tracker.cfg.sync_min_seconds:
            raise HTTPException(429, "Sync requested too soon; try again shortly")
        tracker._last_manual = now
        return await tracker.sync_once()

    @router.post("/api/tracker/personal/sync-request", status_code=202)
    async def personal_sync_request() -> dict[str, Any]:
        """T-914: The server calls this right after a new Kite token is saved. Returns at once; the worker reads on its next
        pass (cross-site guard applies; debounced by PERSONAL_SYNC_MIN_SECONDS; no body, no credentials)."""
        return tracker.request_sync()

    return router
