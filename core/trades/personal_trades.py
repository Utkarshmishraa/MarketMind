"""Personal trades (source PERSONAL): track the user's own broker positions against MIA rule levels.

Evidence and decision support only. The Tracker reads positions from the server (`GET /kite/positions`,
which itself only reads Kite), asks the Orchestrator for MIA rule levels (`POST /api/ideas/levels`), and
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
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from shared.observability.incidents import IncidentLog
from shared.observability.service_token import service_headers   # T-1190
from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

import shared.session
from shared.contracts import market_data_client
from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number
from shared.contracts.money import rupees   # T-2976: the one money formatter
from shared.contracts.kite_names import index_spot_name   # T-850: NIFTY -> "NIFTY 50" for the underlying spot
from shared.contracts.session_date import IST   # the one IST (was a second copy here)
from trades import account_reads, at_line, delivery, fills_basis, holdings_sale_repair, idea_match, keep_gains, plan_restart, position_state, signal_levels, stop_read, target_extension, trade_advice
from trades.pullback_read import PullbackWatch
from trades.live_ticks import REST_SOURCE, LivePriceMixin, _int, price_time_words, session_close_words   # 8 Oct 2026: live position prices from the Kite stream
from trades.personal_rules import (
    PLAN_BASES, _fmt_rupees, _iso, _num, _parse, _plan_exit_at, _plan_source, _superseded_carry_close,
    advisory_limits, advisory_rules, position_facts, closed_r, closed_rule_review, entries_advisory, entries_history, entry_stop_of,
    OPENED, event_level, exit_slip, exits_today_of, level_sources, opened_event_view, opened_text, lots_of,
    no_stop_reason_of, own_plan, set_leg_anchor, sizing_for,
    recorded_hits, stop_in_force, stop_side_problem, verdict_for,
)

SOURCE = "PERSONAL"
CATEGORY = "PERSONAL_TRADE"
# T-1185: the fill facts of a leg view (what was filled and what it made); none of them may depend on an advisory level
FACT_KEYS = ("quantity", "lots", "avg_price", "avg_basis", "entry_price", "ltp", "opened_at", "closed_at", "exit_price",
             "exit_price_basis", "pnl", "realised", "unrealised", "leg_pnl", "pnl_basis", "pnl_pct", "pnl_since_entry",
             "pnl_today", "realised_today", "unrealised_today", "gross_since_entry", "charges_since_entry",
             "net_since_entry", "net_today", "charges_today")
PREFIX = "Your position (personal trade) — rule levels, decision support only, no orders placed"
def _signal_engine_symbol(symbol: str) -> str:
    """Translate Kite's option-underlying aliases to the Signal Engine's index names (T-850: one shared map)."""
    return index_spot_name(symbol) or symbol.strip()


# R-083 / T-253: LIMIT_STOP_ADVISED and LIMIT_LOSS_EXIT are retired (the rupee budget is sizing information, never a
# stop). They are no longer produced; stored events keep their type and the UI labels them "retired rule".
EVENT_TYPES = ("PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT", "TRAILING_STOP_HIT", "TARGET_n_HIT", "TRAIL_MOVED",
               "PERSONAL_CLOSED", "POSITION_ADDED", "PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED", "USER_STOP_MOVED", "WATCH_LOST",
               "MIA_STOP_REACHED", signal_levels.LEVELS_UPDATED, signal_levels.SIGNAL_STOP_NOT_APPLIED,
               target_extension.TARGETS_EXTENDED, plan_restart.PLAN_RESTARTED, stop_read.STOP_PRICE_DOUBT)
# T-905 / SSOT-04: retired types (LIMIT_STOP_ADVISED, LIMIT_LOSS_EXIT, and the DAILY_LIMIT_* / DAILY_BUDGET_* types of
# the removed personal limits, T-400 / T-887) have ONE home, config/alerts.yaml `retired.events`, read through
# shared.contracts.alert_types (was LEGACY_EVENT_TYPES + RETIRED_EVENT_TYPES here and a different copy on the Desk).


def retired_event_types() -> frozenset[str]:
    """The retired alert types (stored events keep their type; the UI labels them "retired rule"). Display only: an
    unreadable alerts.yaml labels nothing retired and is logged, it never hides an event."""
    from shared.contracts.alert_types import AlertTypesError, retired_alert_types
    try:
        return retired_alert_types()
    except AlertTypesError as exc:
        log.warning("retired alert types unavailable (events shown without the retired label): %s", exc)
        return frozenset()
# T-400 alert classes (design 7): only STOP_HIT and PLAN_EXIT_REACHED interrupt (CRITICAL).
# T-2139: MIA's (trailed) stop crossed while YOUR stop (plan / GTT) is the one in force: a labelled notice, never critical
# (no alerts.yaml tier: the alert service files it as INFO, no sound)
MIA_STOP_REACHED = "MIA_STOP_REACHED"
ALERT_CLASS = {"STOP_HIT": "CRITICAL", "TRAILING_STOP_HIT": "CRITICAL", "PLAN_EXIT_REACHED": "CRITICAL",
               "STOP_NEAR": "ACTION", "PLAN_EXIT_NEAR": "ACTION",
               "POSITION_ADDED": "INFO", "USER_STOP_MOVED": "INFO", "WATCH_LOST": "ACTION", MIA_STOP_REACHED: "INFO",
               signal_levels.LEVELS_UPDATED: "INFO", signal_levels.SIGNAL_STOP_NOT_APPLIED: "INFO",   # T-2792
               target_extension.TARGETS_EXTENDED: "INFO",
               stop_read.STOP_PRICE_DOUBT: "ACTION",   # T-3194: a price through the stop that is not believed
               plan_restart.PLAN_RESTARTED: "INFO"}   # owner 5 Nov 2026 13:45: the rule plan restarted (held past its stop)   # owner 5 Nov 2026: the plan extended after the last target
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
log = logging.getLogger(__name__)


def _provenance() -> dict:
    """T-365: {code_commit, config_id} of this process (the shared, stdlib-only stamp module; never raises)."""
    try:
        from shared.observability.provenance import stamp
        return {k: v for k, v in stamp("TRACKER").items() if k != "data_source"}
    except Exception:  # noqa: BLE001 - a stamp must never stop tracking
        return {"code_commit": "unknown", "config_id": "unknown"}


def _monotonic() -> float:
    import time as _time
    return _time.monotonic()


def _env(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def _float_env(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass
class PersonalConfig:
    """Every interval, window and threshold comes from the environment (the defaults below are the documentation)."""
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
                                                         "/api/ideas/inbox/personal-events"))
    # T-400 (design H1, review M2): STOP_NEAR is one ATR of the setup timeframe from the stop, in the SAME units (the
    # underlying ATR against the underlying distance). The underlying LTP and ATR come from the signal engine
    # (`/indicators/{symbol}`, loopback). PERSONAL_STOP_NEAR_PCT_OF_RISK (25 % of the initial risk) is removed.
    signal_engine_base: str = field(default_factory=lambda: _env("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005").rstrip("/"))
    # T-887: no 1R or daily budget is read from the Orchestrator any more (PERSONAL_BUDGET_REFRESH_SECONDS is gone).
    # T-253: price alerts need a quote at most this old, taken inside the session (no alert from a stale or
    # off-session price). The positions read carries one timestamp (the server's fetch time of last_price).
    # T-1930: one source, config/tracker.yaml (environment override), no default of its own here.
    quote_max_age_seconds: float = field(default_factory=lambda: account_reads.personal_quote_max_age_seconds())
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
    # T-2258 (live 29 Oct: /personal/positions p95 401 ms, 172 of 188 reads in 15 min from other services): the
    # positions answer other MIA services read is built at most once per this many seconds per filter and shared by
    # every service reader of that window (its as_of says when it was built); browser reads are built per request.
    # Default = one Tracker poll (poll_seconds); 0 = off.
    positions_shared_seconds: float = field(
        default_factory=lambda: _float_env("PERSONAL_POSITIONS_SHARED_SECONDS", 3))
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
    window = shared.session.load().trading_window(day)
    if window is None:
        return None
    start = time.fromisoformat(cfg.session_open) if cfg.session_open else window[0]
    end = time.fromisoformat(cfg.session_close) if cfg.session_close else window[1]
    return start, end


_SCHEDULES: dict[str, tuple] = {}   # calendar path -> (file stamp, base schedule, schedule on that calendar)


def tracker_schedule(cfg: PersonalConfig) -> shared.session.Schedule | None:
    """The session schedule on the Tracker's holiday calendar (``cfg.calendar_path``), parsed once per file version.

    Time-awareness audit G5 #12: ``market_open`` runs on every price read (the Trades page asks every second) and every
    worker pass, and re-read and re-parsed market_calendar.json each time. Now the parsed schedule is kept until the
    calendar's (mtime, size) or the default schedule (shared.session.load, itself cached by mtime) changes.
    None: the calendar cannot be read (the callers fail closed)."""
    base = shared.session.load()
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
    """shared.session.quiet_since on the Tracker's calendar: the F&O close that began the current quiet spell (no
    price can move until the next pre-open); None while prices can move or the day is not verified (fail closed)."""
    sched = tracker_schedule(cfg)
    return shared.session.quiet_since(now, sched) if sched is not None else None


def quote_quiet_since(now: datetime, cfg: PersonalConfig) -> datetime | None:
    """T-2665 (live 2 Nov: 451 HTTP 503 from ideas, 09:00-09:15 IST): the quote monitor's hold. quiet_since, and also
    the pre-open of a trading day (before the CM continuous open, shared.session.session_open_at): the ideas quote routes
    answer only in an active session, so a pre-open read is a 503 that marks the item DATA_DEGRADED every 2 s. In the
    pre-open the hold is ``now`` (no quote read, the last observation stands); None while quotes are served."""
    quiet = quiet_since(now, cfg)
    if quiet is not None:
        return quiet
    sched = tracker_schedule(cfg)
    if sched is None:
        return None
    opens = shared.session.session_open_at(now.astimezone(IST).date(), "CM_CAS", sched)
    return now if opens is not None and now < opens else None


def session_day(at: datetime, cfg: PersonalConfig) -> str:
    """T-2158: the trading session (ISO date) an instant belongs to, shared.session.session_of on the Tracker's
    calendar: a fill at 10:54 IST is that day's, a read at 00:20 / 06:30 IST is the previous session's. An unverified
    day (session_of None) keeps the IST calendar date, the date Kite files the order book under (no session is guessed)."""
    sched = tracker_schedule(cfg)
    found = shared.session.session_of(at, sched) if sched is not None else None
    return (found or at.astimezone(IST).date()).isoformat()


def _bar_closed_since(opened_at: Any, timeframe: str, bar_at: Any, now: datetime) -> bool:
    """T-2663: has a bar of ``timeframe`` ("5m", "15m", "60m") closed at or after ``opened_at``? With the engine's bar
    open time (``bar_at``): that bar's end >= the open. Without it: the first bar end of the day's grid
    (shared.session.grid_open) at or after the open has passed. An unknown open or timeframe is False (fails closed:
    no invalidation stop hit on a bar that may predate the position; the premium stop still alerts)."""
    try:
        opened = _parse(opened_at) if isinstance(opened_at, str) else opened_at
        started = _parse(bar_at) if isinstance(bar_at, str) else None
        minutes = int(str(timeframe).rstrip("m"))
    except ValueError:
        return False
    if not isinstance(opened, datetime) or opened.tzinfo is None or minutes <= 0:
        return False
    if started is not None and started.tzinfo is None:
        started = None
    step = timedelta(minutes=minutes)
    if started is not None:
        return started + step >= opened
    local = opened.astimezone(IST)
    try:
        anchor = datetime.combine(local.date(), shared.session.grid_open(local.date()), IST)
    except ValueError:
        return False
    first_end = anchor + step if local <= anchor else anchor + step * math.ceil((local - anchor) / step)
    return now >= first_end


def _closed_words(session: str) -> str:
    """T-2113: "Closed · 28 Oct", the one off-market label of a session's day net."""
    return f"Closed · {date.fromisoformat(session).strftime('%d %b').lstrip('0')}"


def price_session(now: datetime, today: str, cfg: PersonalConfig) -> str:
    """T-2854 (live 5 Nov before the open: "Closed · 5 Nov", tooltip "prices: Thu 5 Nov close" before 5 Nov traded):
    the session whose close the off-market prices are. Before ``today``'s continuous open (pre-open included) that is
    the previous session (shared.session.previous_session); from the open on it is ``today``. A day with no session
    (holiday, weekend) or no readable schedule: the previous session before it, else ``today`` as before."""
    sched = tracker_schedule(cfg)
    if sched is None:
        return today
    day = date.fromisoformat(today)
    try:
        opens = shared.session.session_open_at(day, "FO", sched)
    except Exception:  # noqa: BLE001 - no era for the day: the label keeps the calendar date
        opens = None
    if opens is not None and now.astimezone(IST) >= opens:
        return today
    return shared.session.previous_session(day, schedule=sched).isoformat()


def positions_final_at(now: datetime, cfg: PersonalConfig) -> datetime | None:
    """When the account's positions stopped changing in this quiet spell: the end of that day's last trading phase
    (the CM post-close session) plus the bar settle (shared.session.bars_final_at, day bars). None: prices can move
    or the day is not verified."""
    sched = tracker_schedule(cfg)
    return shared.session.bars_final_at(now, sched, day_bars=True) if sched is not None else None


def market_open(now: datetime, cfg: PersonalConfig) -> tuple[bool, str]:
    """NSE session: shared.session's one trading-day answer (T-956) on config/market_calendar.json (the same reader
    as the Orchestrator). An UNKNOWN day (no verified calendar year) counts as closed (fail-safe)."""
    sched = tracker_schedule(cfg)
    if sched is None:
        return False, "CALENDAR_UNAVAILABLE"
    local = now.astimezone(IST)
    state = sched.day_state(local.date())
    if state == shared.session.UNKNOWN:
        return False, "CALENDAR_UNVERIFIED"
    if state != shared.session.OPEN:
        return False, "MARKET_CLOSED_TODAY"
    bounds = session_bounds(cfg, local.date())
    if bounds is None:
        return False, "SCHEDULE_UNVERIFIED"
    if not bounds[0] <= local.time() <= bounds[1]:
        return False, "OUTSIDE_SESSION_HOURS"
    return True, "OPEN"


# T-2804: why a leg's fills table is empty, in plain words (shown on the page as "Not available: ...")
FILLS_EARLIER_SESSION = ("bought in an earlier session: Kite lists only today's trades and the server's stored fills "
                         "do not show this trade's entry, so its entry is your Kite average price (an estimate)")
FILLS_NOT_READ_YET = ("your Kite trades have not listed this trade's fills yet; its figures are estimated from your "
                      "average entry until the next read has them")
FILLS_NOT_KEPT = "this trade's record keeps its totals but not each fill (recorded before fills were kept)"

POSITION_FILTERS = ("all", "open", "closed")
POLL_FLOOR_SECONDS = 2.0   # never read Kite positions faster than this, whatever the environment says
# Time-awareness audit G5 #12: a failed account read while the market is quiet waits offhours_seconds x 2^(failures-1),
# at most this many times offhours_seconds (900 s x 16 = 4 h), so a logged-out weekend is a few reads, not 96 a day.
# A load control, not a market number.
OFFHOURS_BACKOFF_MAX = 16


def _local(base: str) -> None:
    parsed = urlparse(base)
    if parsed.hostname in LOCAL_HOSTS and parsed.scheme in {"http", "https"}:
        return
    # In Docker, service DNS is private to the un-published backend network.
    # Permit only the exact internal MIA service origins used by Tracker.
    docker_service = (
        os.getenv("MARKETMIND_DOCKER_NETWORK", "").strip() == "1"
        and parsed.scheme == "http"
        and (parsed.hostname, parsed.port) in {("broker", 8000), ("ideas", 8001), ("collector", 8005)}
        and not parsed.username
        and not parsed.password
        and parsed.path in ("", "/")
        and not parsed.query
        and not parsed.fragment
    )
    if not docker_service:
        raise ValueError("Personal trades use configured local MarketMind services only")


# T-2844 (live 5 Nov: close_kind null on BANKNIFTY 55700 CE, NIFTY 24400 PE and M&M 3000 CE, all closed today): how a
# leg ended, beside T-2389's SOLD_FROM_HOLDINGS. EXIT_FILLS: closed by its own exit fills (the exit is their average);
# NOT_IN_ACCOUNT: gone from the account's reads with no exit fill read (the exit is the last polled price).
EXIT_FILLS, NOT_IN_ACCOUNT = "EXIT_FILLS", "NOT_IN_ACCOUNT"


def carry_still_open(row: dict) -> bool:
    """T-2810: does a Kite net row still hold part of its overnight quantity (a carried leg), for a record made before
    the contract's fills are known? Kite Connect positions (https://kite.trade/docs/connect/v3/portfolio/, retrieved
    5 Nov 2026): ``overnight_quantity`` "Quantity held previously and carried forward over night" stays on the row all
    day, while ``day_sell_quantity`` / ``day_buy_quantity`` are the quantity "sold off from" / "bought and added to the
    position during the day". FIFO (fills_basis) closes the carried lot first, so once the day's exit side reaches the
    overnight quantity the quantity held now was opened today: not carried. Without the day fields: carried as before."""
    overnight = int(_num(row.get("overnight_quantity")) or 0)
    if not overnight:
        return False
    exit_side = row.get("day_sell_quantity") if overnight > 0 else row.get("day_buy_quantity")
    if _num(exit_side) is None:
        return True
    return abs(int(exit_side)) < abs(overnight)


def close_kind_of(pos: dict) -> str | None:
    """The stored close kind, else (a record closed before T-2844) the one its exit basis says; None while open."""
    if pos.get("close_kind"):
        return pos["close_kind"]
    if pos.get("status") != "CLOSED":
        return None
    return {"FILLS_AVERAGE_EXIT": EXIT_FILLS, "LAST_POLLED_LTP": NOT_IN_ACCOUNT}.get(pos.get("exit_price_basis"),
                                                                                   NOT_IN_ACCOUNT)


def add_price(fill_list: list[dict] | None, side: str | None, added: float) -> float | None:
    """T-2844: the average price of an add from its own fills: the leg's latest entry fills (effect OPEN, the leg's
    side) that make up the added quantity. None when the fills do not cover it."""
    want = side if side in ("BUY", "SELL") else None
    left, value = float(added), 0.0
    for row in reversed(fill_list or []):
        if left <= 0:
            break
        if row.get("effect") != "OPEN" or row.get("side") != want or row.get("carried"):
            continue
        qty, price = _num(row.get("qty")), _num(row.get("price"))
        if not qty or price is None:
            return None
        take = min(qty, left)
        value, left = value + take * price, left - take
    return round(value / added, 4) if added and left <= 1e-9 else None


def position_key(row: dict) -> str:
    return f"{row.get('exchange')}|{row.get('tradingsymbol')}|{row.get('product')}"


def stable_id(key: str, opened_day: str) -> str:
    return sha256(f"{SOURCE}|{key}|{opened_day}".encode()).hexdigest()[:12]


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
        self.pullback = PullbackWatch(self)   # owner 7 Nov: the pullback read (trades/pullback_read.py)
        # T-1556: which account reads a pass makes (config/tracker.yaml `tracker.account_reads`, default poll = today)
        self.reads_cfg = reads_cfg or account_reads.load_config(
            quote_max_age_seconds=self.cfg.quote_max_age_seconds)
        self.reads = account_reads.AccountReadSchedule(self.reads_cfg)
        self.order_feed: account_reads.OrderUpdateFeed | None = None
        self.on_order_update: list = []   # extra listeners (the order-book recorder's "read now")
        self._account_wake = asyncio.Event()
        self._last_gtts: dict | None = None
        self._last_fills: list[dict] | None = None
        self._last_fills_day: str | None = None   # T-2809: the broker session those fills were asked for
        self._positions_sig: tuple | None = None
        self._last_positions_read: float | None = None   # monotonic; POLL_FLOOR_SECONDS spacing holds for events too
        self.state: dict[str, Any] = {"last_sync_at": None, "last_sync_status": None, "last_error": None,
                                      "market": None}
        self._lock = asyncio.Lock()
        self._ready = False
        self._closed_wire: dict[tuple, tuple] = {}   # T-2241: (days, view) -> (change marker, bytes, ETag)
        # T-2258: the positions answer shared by other services' reads: filter -> (built at, bytes) / the build running
        self._shared_positions: dict[str, tuple[float, bytes]] = {}
        self._shared_builds: dict[str, asyncio.Future] = {}
        self._monotonic = _monotonic
        # T-2389: (contract key, quantity sold from holdings) -> (monotonic at, holding carry) of the holdings read
        self._holding_carry_cache: dict[tuple[str, int], tuple[float, dict]] = {}
        # T-2809: per read day, the server's stored fills of earlier sessions and each carried contract's entry fills
        self._carry_entry_cache: dict[str, Any] = {}
        self._last_manual: float | None = None
        # T-914: a pending "read now" request (the server after a Kite login) and when the last one was accepted.
        self._sync_requested = False
        self._last_request: float | None = None
        self._quote_at: datetime | None = None
        self._line_cache: dict = {}   # T-3194: (underlying token, timeframe) -> (closed-bar stamp, closed bars)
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
        self._idea_days_failed: dict[str, float] = {}   # T-2512: IST day -> monotonic time its ideas read failed
        self.beat: Any = lambda: None   # T-261: the Tracker's supervisor heartbeat, called once per worker pass
        self.report: Any = lambda error=None: None   # T-1002: the supervisor's pass report (raised errors only)

    # ── storage (Tracker DB through TradeRepository.connect: WAL + busy_timeout) ──
    def initialize(self) -> None:
        if not self._ready:
            from trades.personal_migrations import ensure_personal_schema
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
        # T-3194: every event is stored (the position's History); only a change of the position's state is delivered
        level = (extra or {}).get("stop_in_force") if type_ == "STOP_NEAR" else event_level(payload)
        if level is None and type_ in STOP_HIT_KINDS:
            level = pos.get("current_stop")
        sounds, why, memory = position_state.decide(pos.get("alert_memory"), type_, level, position_state.day_of(now),
                                                    quiet=bool((extra or {}).get("quiet")),
                                                    deeper=bool((extra or {}).get("deeper")),
                                                    cfg=position_state.load_config())
        line = position_state.state_line(pos)
        payload.update(alert={"sounds": sounds, "why": why}, state_line=line)
        if sounds and (type_ in STOP_HIT_KINDS or target_number(type_) is not None):
            payload["message"] = f"{payload['message']} Now: {line}."
        cursor = conn.execute("INSERT OR IGNORE INTO personal_events (event_id, position_id, type, at, payload, delivered)"
                              " VALUES (?,?,?,?,?,?)", (event_id, pos["id"], type_, _iso(now),
                                                        json.dumps(payload, sort_keys=True, allow_nan=False),
                                                        0 if sounds else position_state.FOLDED))
        if cursor.rowcount == 1:
            pos["alert_memory"] = memory
        return cursor.rowcount == 1

    def _new_id(self, key: str, first_day: str) -> str:
        """Stable id from tradingsymbol+exchange+product+opened date; a re-open the same day gets #2, #3..."""
        with self.repo.connect() as conn:
            for n in range(1, 1000):
                candidate = stable_id(key, first_day if n == 1 else f"{first_day}#{n}")
                if not conn.execute("SELECT 1 FROM personal_positions WHERE id=?", (candidate,)).fetchone():
                    return candidate
        raise RuntimeError("too many re-opened positions for one key and day")

    @staticmethod
    def _in_chunks(conn, sql: str, ids) -> list:
        """``sql`` (with one ``{marks}`` placeholder list) run over the ids in chunks of 500 (SQLite's variable cap)."""
        ids = sorted({str(i) for i in ids if i})
        rows: list = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            rows.extend(conn.execute(sql.format(marks=",".join("?" * len(chunk))), chunk).fetchall())
        return rows

    @classmethod
    def _events_by_id(cls, conn, ids) -> dict[str, list[dict]]:
        """T-2683: the stored events of these legs, each leg's in (at, rowid) order: one query instead of one per leg."""
        out: dict[str, list[dict]] = {}
        for row in cls._in_chunks(conn, "SELECT position_id, payload FROM personal_events WHERE position_id IN "
                                        "({marks}) ORDER BY at, rowid", ids):
            out.setdefault(row["position_id"], []).append(json.loads(row["payload"]))
        return out

    @classmethod
    def _idea_links_by_id(cls, conn, ids) -> dict[str, dict | None]:
        """T-2683: each leg's newest idea-link event as ``idea_link_for`` answers it (None after an UNLINK)."""
        newest: dict[str, Any] = {}
        for row in cls._in_chunks(conn, "SELECT position_id, event_id, action, idea_id, recorded_at FROM "
                                        "personal_idea_link_events WHERE position_id IN ({marks}) ORDER BY rowid", ids):
            newest[row["position_id"]] = row
        return {pid: None if row["action"] == "UNLINK" else
                {"event_id": row["event_id"], "idea_id": row["idea_id"], "recorded_at": row["recorded_at"]}
                for pid, row in newest.items()}

    def events_for(self, position_id: str) -> list[dict]:
        self.initialize()
        with self.repo.connect() as conn:
            return self._events_by_id(conn, [position_id]).get(position_id, [])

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
            return self._idea_links_by_id(conn, [position_id]).get(position_id)

    @staticmethod
    def _idea_of(user: dict | None, match: dict | None) -> dict | None:
        """The one rule of ``trade_idea`` over the owner's link and the recorded match."""
        if user is not None:
            same = match is not None and match.get("idea_id") == user.get("idea_id")
            return {"idea_id": user.get("idea_id"), "basis": "USER_LINK",
                    "idea_entry": match.get("idea_entry") if same else None}
        if match is not None and match.get("state") == idea_match.IDEA and match.get("idea_id"):
            return {"idea_id": match["idea_id"], "basis": match.get("basis"), "idea_entry": match.get("idea_entry")}
        return None

    def trade_idea(self, position_id: str) -> dict | None:
        """T-2928 / T-2929: the idea this leg came from: the owner's own link (``idea_link_for``), else the recorded
        idea match (trades/idea_match.py: the ideas service's link, kept after the idea ended, or the rule).
        {"idea_id", "basis", "idea_entry"} or None (an own call, or not matched yet)."""
        user = self.idea_link_for(position_id)
        with self.repo.connect() as conn:
            match = idea_match.matches_for(conn, [position_id]).get(position_id)
        return self._idea_of(user, match)

    def _closed_lookups(self, ids) -> dict:
        """T-2683 (live 2 Nov: the closed-trades rebuild 318-432 ms p95, ~4 SQLite connections per leg): every closed
        leg's events, idea link and idea match in ONE connection, a few chunked queries."""
        ids = list(ids)
        with self.repo.connect() as conn:
            return {"events": self._events_by_id(conn, ids), "links": self._idea_links_by_id(conn, ids),
                    "matches": idea_match.matches_for(conn, ids)}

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
            idea_match.forget(conn, position_id)   # T-2512: the owner's link is recorded on the leg at the next pass
        self._shared_positions.clear()   # T-2258: the new link is in the next service read
        return self.idea_link_for(position_id)

    async def match_ideas(self, now: datetime) -> int:
        """T-2512: record the idea each leg came from (trades/idea_match.py: the rule, the window, the backfill). Every
        leg without a recorded match, at most idea_match.MAX_DAYS_PER_PASS IST days of ideas reads per pass; a day whose
        read failed writes nothing and is retried after RETRY_SECONDS. Returns the legs recorded."""
        self.initialize()
        with self.repo.connect() as conn:
            legs = idea_match.unmatched(conn)
        if not legs:
            return 0
        window = idea_match.load_window()
        retry = self._idea_days_failed
        mono = self._monotonic()
        wanted: list[str] = []
        for leg in legs:
            for day in idea_match.days_for(leg, window):
                if day not in wanted and mono - retry.get(day, -1e18) >= idea_match.RETRY_SECONDS:
                    wanted.append(day)
        ideas: dict[str, list[dict]] = {}
        if wanted:
            _local(self.cfg.orchestrator_base)
            async with self._client() as client:
                for day in sorted(wanted)[:idea_match.MAX_DAYS_PER_PASS]:
                    try:
                        ideas[day] = await idea_match.shown_ideas(client, self.cfg.orchestrator_base, day,
                                                                  service_headers())
                        retry.pop(day, None)
                    except (httpx.HTTPError, ValueError) as exc:
                        retry[day] = mono
                        log.warning("personal_idea_match_read_failed day=%s error=%s", day, type(exc).__name__)
        recorded = 0
        with self.repo.connect() as conn:
            for leg in legs:
                days = idea_match.days_for(leg, window)
                if days and not all(d in ideas for d in days):
                    continue   # its ideas are not all read yet: never an "Own call" from a missing read
                found, basis = idea_match.decide(leg, [i for d in days for i in ideas[d]], window)
                recorded += idea_match.record(conn, leg["id"], found, basis, window, now, recheck=leg["_recheck"])
        if recorded:
            log.info("personal_idea_match_recorded legs=%s", recorded)
        return recorded

    # ── upstream HTTP (local MIA services only) ──
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.cfg.http_timeout, transport=self.transport)

    async def _fetch_positions(self, client: httpx.AsyncClient) -> dict:
        _local(self.cfg.server_base)
        response = await client.get(self.cfg.server_base + "/kite/positions")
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
            return unavailable(f"data collector request failed ({type(exc).__name__})")
        if response.status_code != 200:
            try:
                error = (response.json() or {}).get("error")
            except (ValueError, AttributeError):
                error = None
            why = {"UNKNOWN_SYMBOL": f": {signal_symbol} is not in its universe",
                   "INVALID_SYMBOL": f": it refused the name {signal_symbol}"}.get(error, "")
            return unavailable(f"data collector returned HTTP {response.status_code}{why}")
        try:
            body = response.json()
        except ValueError:
            return unavailable("data collector returned invalid JSON")
        if not isinstance(body, dict):
            return unavailable("data collector response is not an object")
        # T-1319: the price's own tick time when the engine sends it (`as_of` is the response time, so a frozen feed
        # looked fresh: live 22 Oct, NIFTY 22,750.90 after its ticks stopped at 11:21 -> false STOP_HIT on two PEs)
        price_block = body.get("price") if isinstance(body.get("price"), dict) else {}
        stamp = price_block["ltp_at"] if "ltp_at" in price_block else body.get("as_of")
        as_of = _parse(stamp) if isinstance(stamp, str) else None
        if as_of is None:
            return unavailable("data collector quote timestamp is unavailable")
        age = abs((now - as_of).total_seconds())
        if age > self.cfg.quote_max_age_seconds:
            return unavailable(f"data collector quote is stale ({age:.1f}s old)")
        ltp = _num((body.get("price") or {}).get("ltp"))
        if ltp is None or ltp <= 0:
            return unavailable("data collector underlying LTP is missing or not positive")
        tfs = body.get("tf") if isinstance(body.get("tf"), dict) else {}
        return {"ltp": ltp, "as_of": body.get("as_of"), "source": "SIGNAL_ENGINE", "reason": None,
                "token": body.get("instrument_token"),   # T-3194: the underlying's closed bars (the at-the-line fact)
                "price_at": as_of.isoformat(),   # T-2844: the price's own time, re-checked whenever the quote is used
                "atr": {tf: _num((v or {}).get("atr14")) for tf, v in tfs.items() if isinstance(v, dict)},
                # T-2005: the last CLOSED bar's close per timeframe (the engine's indicators are closed-bar values)
                "close": {tf: _num((v or {}).get("close")) for tf, v in tfs.items() if isinstance(v, dict)},
                # T-2663: that bar's open time when the engine sends it (absent from older engines)
                "bar_at": {tf: v.get("bar_at") for tf, v in tfs.items() if isinstance(v, dict) and v.get("bar_at")}}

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
            response = await client.post(self.cfg.orchestrator_base + "/api/ideas/levels", json=request,
                                         headers=service_headers())   # T-1190
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reasons": [f"ideas service levels unreachable ({type(exc).__name__})"]}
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
            response = await client.get(self.cfg.server_base + "/kite/gtts")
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
                body["holding_carries"] = await self._holding_carries(client, body)   # T-2389
                journal_day = self._journal_day(body, now)   # T-2809: the broker session, not the calendar day
                if account_reads.FILLS in reads or self._last_fills is None or journal_day != self._last_fills_day:
                    fills = await self._fetch_fills(client, journal_day, now)
                    self.reads.note_read(account_reads.FILLS, fills is not None)
                    self._last_fills, self._last_fills_day = fills, journal_day
                else:
                    fills = copy.deepcopy(self._last_fills)   # the stored copy never changes with a pass
        async with self._lock:
            if seq < getattr(self, "_applied_seq", 0):
                return dict(self.state)
            self._applied_seq = seq
            async with self._client() as client:
                await self._repair_stored_sales(client, now)   # T-2389: a stored, closed CNC "short" (any read)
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

    HOLDINGS_RETRY_SECONDS = 60.0   # an unpriced holdings sale re-reads holdings at most this often (a load bound)

    async def _holding_carries(self, client: httpx.AsyncClient, body: dict) -> dict[str, dict]:
        """T-2389: per contract key, the delivery quantity sold from holdings priced at the holding's average
        (delivery.holding_carry). The server's holdings read (GET /zerodha/holdings) is made only when a row sold
        from holdings, and a priced answer is kept for the process (a holding's average does not change with a sale);
        an unpriced one is asked again after HOLDINGS_RETRY_SECONDS."""
        wanted = {position_key(r): r for r in body.get("net") or [] if delivery.sold_from_holdings(r)}
        if not wanted:
            return {}
        cache = self._holding_carry_cache
        clock = self._monotonic()
        out, missing = {}, {}
        for key, row in wanted.items():
            kept = cache.get((key, delivery.sold_from_holdings(row)))
            if kept and (kept[1]["price"] is not None or clock - kept[0] < self.HOLDINGS_RETRY_SECONDS):
                out[key] = kept[1]
            else:
                missing[key] = row
        if missing:
            holdings, error = await self._read_holdings(client)
            for key, row in missing.items():
                carry = delivery.holding_carry(row, holdings, error)
                cache[(key, carry["quantity"])] = (clock, carry)
                out[key] = carry
        return out

    async def _read_holdings(self, client: httpx.AsyncClient) -> tuple[list[dict] | None, str | None]:
        """(the server's holdings rows, None) or (None, why the read failed): GET /zerodha/holdings, read-only."""
        try:
            _local(self.cfg.server_base)
            response = await client.get(self.cfg.server_base + delivery.HOLDINGS_PATH)
            holdings = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as exc:
            return None, type(exc).__name__
        if not isinstance(holdings, list):
            return None, f"HTTP {response.status_code}"
        return holdings, None

    STORED_SALE_LOOKBACK_DAYS = 10   # calendar days of closed records searched for a stored sale (a load bound)

    async def _repair_stored_sales(self, client: httpx.AsyncClient, now: datetime) -> int:
        """T-2389 follow-up (live 30 Oct 16:13: JPL de2f56b38fe9 stayed a closed CNC "short", review RULES_BROKEN): a
        delivery (CNC) sale from holdings that the Tracker stored as a short AND already closed before T-2389 (the
        in-place conversion in ``_apply`` sees stored OPEN records only) becomes the closed "sold from holdings" leg by
        the same rule (holdings_sale_repair.sale_leg: the record's session fills from the server's store, entry = the
        holding's average from the server's holdings read), in place, audited in ``repair_history``; no alert. Runs at
        every account read, in or out of session, so no manual database command is needed. Idempotent: a converted
        record has its close kind and is never a candidate again; one that cannot be converted (the holding is no
        longer listed after settlement, the fills do not match) is marked ``holdings_sale_repair`` NOT_REPAIRABLE with
        the reason (the manual path, python -m trades.holdings_sale_repair, takes the owner's average). A failed
        read is retried at the next read. Returns the number converted."""
        floor = (now.astimezone(IST).date() - timedelta(days=self.STORED_SALE_LOOKBACK_DAYS)).isoformat()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions WHERE status='CLOSED' AND closed_at >= ?",
                                (floor,)).fetchall()
            found = [p for p in trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])
                     if holdings_sale_repair.not_a_stored_sale(p) is None and not p.get("holdings_sale_repair")]
        if not found:
            return 0
        holdings, error = await self._read_holdings(client)
        if error:
            return 0
        converted = 0
        for pos in found:
            session = self._session_day(pos)
            row = {"kind": pos.get("kind"), "product": pos.get("product"), "tradingsymbol": pos.get("tradingsymbol"),
                   "exchange": pos.get("exchange"), "overnight_quantity": abs(int(pos.get("quantity") or 0)),
                   "quantity": 0}
            carry = delivery.holding_carry(row, holdings)
            leg, reason = None, carry["reason"]
            if carry["price"] is not None:
                fills = await self._stored_fills(client, session)
                if fills is None:
                    continue   # the store could not be read: asked again at the next read
                if any(f is None for f in fills):
                    reason = f"a stored fill of {session} is unusable"
                else:
                    leg, reason = holdings_sale_repair.sale_leg(
                        pos, fills, {**carry["holding"], "source": "SERVER_HOLDINGS_READ"})
            if leg is None:
                pos["holdings_sale_repair"] = {"at": _iso(now), "status": "NOT_REPAIRABLE", "reason": reason,
                                               "ticket": "T-2389"}
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                continue
            self._as_holdings_sale(pos, leg, now, "a delivery (CNC) sale from holdings was stored as a short and "
                                                  "closed before T-2389")
            converted += 1
        return converted

    async def _stored_fills(self, client: httpx.AsyncClient, session: str) -> list[dict | None] | None:
        """The server's stored broker fills of ``session`` (read-only GET /kite/trade-journal?session_date=),
        parsed (fills_basis.parse_fill: an unusable fill is None); None when the store could not be read."""
        body = await self._stored_journal(client, session)
        return None if body is None else [fills_basis.parse_fill(r) for r in body["items"]]

    async def booked_fills(self, now: datetime) -> dict | None:
        """T-3089: every fill the server's store holds up to ``now``, for the calendar's booked P&L: {"fills", "unusable"
        (per session, fills that cannot be parsed)}. The sessions come from the store's own list; earlier sessions are
        read once per read day (``_session_fills``), today's at each read. None when the store cannot be read."""
        today = now.astimezone(IST).date().isoformat()
        fills, unusable = [], {}
        async with self._client() as client:
            body = await self._stored_journal(client, today)
            if body is None:
                return None
            listed = {s for s in body.get("available_sessions") or [] if isinstance(s, str) and s < today}
            for session in sorted(listed):
                parsed = await self._session_fills(client, session, today)
                if parsed is None:
                    return None
                fills += [f for f in parsed if f is not None]
                unusable[session] = sum(1 for f in parsed if f is None)
        parsed = [fills_basis.parse_fill(r) for r in body["items"]]
        return {"fills": fills + [f for f in parsed if f is not None],
                "unusable": {**unusable, today: sum(1 for f in parsed if f is None)}}

    def booked_days(self, stored: dict) -> dict[str, dict]:
        """T-3089: fills_basis.booked_by_day over ``booked_fills``, with what only the leg records know: each contract's
        kind (for the charges) and the quantity and price Kite carried into a day (``carry_day``). SUPERSEDED records
        (audited repair T-407) say nothing."""
        self.initialize()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions").fetchall()
        kinds: dict[str, str] = {}
        evidence: dict[str, list[tuple]] = {}
        for pos in (json.loads(r["payload"]) for r in rows):
            key = pos.get("position_key")
            if not key or pos.get("status") == "SUPERSEDED":
                continue
            kinds[key] = pos.get("kind") or kinds.get(key)
            carry = pos.get("carry_day") or {}
            quantity = abs(int(_num(carry.get("quantity")) or 0))
            if carry.get("day") and quantity:
                signed = quantity if pos.get("side") == "BUY" else -quantity
                evidence.setdefault(key, []).append((carry["day"], signed, _num(carry.get("carry_price"))))
        return fills_basis.booked_by_day(stored["fills"], lambda at: session_day(_parse(at), self.cfg), kinds,
                                         self._costs_cfg(), self._square_off_charge_cfg(), evidence, stored["unusable"])

    async def _stored_journal(self, client: httpx.AsyncClient, session: str) -> dict | None:
        """The server's stored journal of ``session``; None when the store could not be read."""
        try:
            _local(self.cfg.server_base)
            response = await client.get(self.cfg.server_base + "/kite/trade-journal",
                                        params={"session_date": session})
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
        # T-2809: only a stored answer is an answer (NOT_CAPTURED_YET after a server restart lists no items, which is
        # "no data yet", never "no fills")
        if not isinstance(body, dict) or not isinstance(body.get("items"), list) \
                or body.get("status") not in ("AVAILABLE", "NO_CAPTURED_HISTORY"):
            return None
        return body

    async def _carried_entries(self, client: httpx.AsyncClient, net: dict, today: str) -> dict[str, dict]:
        """T-2809: per contract Kite carried overnight (not a delivery: T-2389), the carried quantity's own entry fills
        from the server's stored broker fills of the sessions before ``today`` (fills_basis.carried_entries), so a
        carried leg's P&L, charges and risk are fills-based instead of "your Kite average (an estimate)". Kite's GET
        /trades lists only the day's trades (https://kite.trade/docs/connect/v3/orders/, retrieved 2026-11-05); the
        broker service's capture keeps every session's fills, read here through its existing read-only route GET
        /kite/trade-journal?session_date= (``_stored_fills``), session by session backwards (shared.session on the
        Tracker calendar) until the fills prove where the leg started, at most CARRY_REPAIR_MAX_SESSIONS. Earlier
        sessions do not change: the store reads and answers are kept for the read day; an unreadable store is asked
        again at the next read. {key: carried_entries result} (a result without ``lots`` carries the reason)."""
        wanted = {key: int(_num(row.get("overnight_quantity")) or 0) for key, row in net.items()
                  if not delivery.is_delivery(row) and int(_num(row.get("overnight_quantity")) or 0)}
        if not wanted:
            return {}
        sched = tracker_schedule(self.cfg)
        if sched is None:
            return {}
        found_by = self._carry_cache(today)["found"]
        out = {}
        for key, overnight in wanted.items():
            found = found_by.get((key, overnight))
            if found is None:
                found = await self._entries_from_store(client, key, overnight, today, sched)
                if found is None:
                    continue   # the store could not be read: the estimate stays, asked again at the next read
                found_by[(key, overnight)] = found
            out[key] = found
        return out

    def _carry_cache(self, today: str) -> dict:
        """T-2809: the earlier sessions' stored fills and carried-entry answers of the read day ``today`` (cleared
        when the day changes): an earlier session's fills do not change, so each is read once a day per process."""
        cache = self._carry_entry_cache
        if cache.get("day") != today:
            cache.clear()
            cache.update(day=today, sessions={}, found={})
        return cache

    async def _session_fills(self, client: httpx.AsyncClient, session: str, today: str) -> list[dict | None] | None:
        """One earlier session's stored fills of that session (``_stored_fills``), kept for the read day ``today``;
        None (not kept) when the store could not be read. Shared by the carried entries and the carry-in repair."""
        store = self._carry_cache(today)["sessions"]
        if session not in store:
            parsed = await self._stored_fills(client, session)
            if parsed is None:
                return None
            store[session] = [f for f in parsed if f is None or session_day(_parse(f["at"]), self.cfg) == session]
        return store[session]

    async def _entries_from_store(self, client: httpx.AsyncClient, key: str, overnight: int, today: str,
                                  sched: shared.session.Schedule) -> dict | None:
        sessions: list[tuple[str, list]] = []
        day, found = date.fromisoformat(today), {"reason": "no earlier session"}
        for _ in range(self.CARRY_REPAIR_MAX_SESSIONS):
            day = shared.session.previous_session(day, schedule=sched)
            fills = await self._session_fills(client, day.isoformat(), today)
            if fills is None:
                return None
            sessions.append((day.isoformat(), fills))
            found = fills_basis.carried_entries(sessions, key, overnight)
            if not found.get("more"):
                return found
        return found

    def _from_row(self, row: dict) -> dict:
        quantity = delivery.trade_quantity(row)   # T-2389: a delivery row's holdings part is not a trade
        return {"tradingsymbol": row.get("tradingsymbol"), "exchange": row.get("exchange"),
                "instrument_token": row.get("instrument_token"), "kind": row.get("kind"),
                "underlying": row.get("underlying"), "expiry": row.get("expiry"), "strike": row.get("strike"),
                "option_type": row.get("option_type"), "product": row.get("product"), "quantity": quantity,
                "display_name": row.get("display_name"), "broker_gtt": row.get("broker_gtt"),
                "lot_size": row.get("lot_size"), "lots": row.get("lots"), "avg_price": _num(row.get("average_price")),
                "avg_basis": "KITE_NET_AVERAGE", "ltp": _num(row.get("last_price")),
                # T-2844: Kite's previous-session close; a REST last_price equal to it is no trade of today yet
                "close_price": _num(row.get("close_price")),
                "side": "BUY" if (quantity or 0) > 0 else "SELL"}

    # ── fills basis (T-253): legs, averages and P&L come from fills, never from Kite's day-average price ──
    def _journal_day(self, body: dict, now: datetime) -> str:
        """T-2809: the broker session whose fills the positions read ``body`` describes, asked of the trade journal.
        The journal read without a date is the server's CALENDAR day, so after midnight IST it was the new day's empty
        journal while Kite still lists the previous session's book (Kite's docs give no reset time; observed ~06:00-
        08:00 IST). The same rule as ``_read_day`` with no fills: the session ``now`` belongs to (shared.session on
        the Tracker calendar: 00:30 / 07:45 IST -> the previous session), moved to the next session once Kite shows an
        open leg of that session as carried overnight (its book was reset)."""
        net = {position_key(r): r for r in body.get("net") or []}
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        return self._read_day(None, net, stored, now)

    async def _fetch_fills(self, client: httpx.AsyncClient, session: str, now: datetime) -> list[dict] | None:
        """The executed fills of the broker ``session`` (``_journal_day``) from the server's read-only trade journal
        (GET /kite/trade-journal?session_date=). None when unavailable or unusable: the Tracker then keeps Kite's
        position figures and every fills-derived number is unknown (never 0). A session after the server's calendar
        day (Kite's book reset on a weekend morning for the next session) has no fills yet: [] without a call. An
        earlier session the server captured during or after it but holds no fills of (NO_CAPTURED_HISTORY) had none."""
        if session > now.astimezone(IST).date().isoformat():
            return []
        try:
            _local(self.cfg.server_base)
            response = await client.get(self.cfg.server_base + "/kite/trade-journal", params={"session_date": session})
            if response.status_code != 200:
                return None
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            return None
        captured = _parse(body.get("captured_at")) if isinstance(body.get("captured_at"), str) else None
        empty_ok = (body.get("status") == "NO_CAPTURED_HISTORY" and not body["items"] and captured is not None
                    and session_day(captured, self.cfg) >= session)
        if body.get("status") != "AVAILABLE" and not empty_ok:
            return None
        fills = [fills_basis.parse_fill(r) for r in body["items"]]
        return None if any(f is None for f in fills) else fills

    def _read_day(self, fills: list[dict] | None, net: dict, stored: dict[str, dict], now: datetime) -> str:
        """T-2158: the broker day a positions + fills read describes (the session of its fills, legs and records).

        Kite Connect serves the account as one day's book: GET /trades is "all executed trades for the day", the order
        book "only lives for a day in the system", positions `day` is "a snapshot of the buying and selling activity
        for that particular day" and `overnight_quantity` the "quantity held previously and carried forward over
        night" (https://kite.trade/docs/connect/v3/orders/ and https://kite.trade/docs/connect/v3/portfolio/,
        retrieved 2026-10-29). The docs give NO time at which the day's book resets, so no clock is assumed: between a
        session's close and the reset Kite still serves that session's fills (live 29 Oct 02:56 IST). The day is
        therefore read from the data: the session (shared.session) of the newest fill; with no fills, the session
        ``now`` belongs to (00:20 / 06:30 IST -> the previous session), moved to the next session once Kite shows an
        open leg of that session as carried overnight (its book was reset). Never the calendar date (the old filter
        dropped every fill after midnight IST, so each open leg's P&L was unknown until the next session)."""
        if fills:
            return max(session_day(_parse(f["at"]), self.cfg) for f in fills)
        day = session_day(now, self.cfg)
        # T-2812: a record of ``day`` already marked carried into a LATER session (``_mark_carried_in`` at the first
        # read after the reset) still proves the reset; only a record carried INTO ``day`` itself is not a sign
        # (old: every marked record was skipped, so from the second read after the reset the day fell back to the
        # session that ended and its carried legs lost their entry fills until the open; live 5 Nov 07:45 IST)
        rolled = any(self._session_day(pos) == day and (net.get(key) or {}).get("overnight_quantity")
                     and ((pos.get("carried_into") or "") > day
                          or (not pos.get("carried") and not pos.get("carried_into")))
                     for key, pos in stored.items())
        if not rolled:
            return day
        sched = tracker_schedule(self.cfg)
        return shared.session.next_session(date.fromisoformat(day), schedule=sched).isoformat() if sched else day

    def _legs(self, body: dict, fills: list[dict] | None, now: datetime, day: str,
              entries: dict[str, dict] | None = None) -> dict[str, list[dict]] | None:
        """Legs per contract of the broker ``day`` (``_read_day``). A contract whose fills do not add up to Kite's net
        quantity is left out (its figures fall back to Kite's and the leg figures are unknown). T-2809: a carried
        quantity whose own entry fills the server's store holds (``entries``, ``_carried_entries``) is seeded with
        those fills (FIFO, priced per fill, listed with their session) instead of a carry price derived from Kite's
        net average."""
        if fills is None:
            return None
        fills = [f for f in fills if session_day(_parse(f["at"]), self.cfg) == day]
        net = {position_key(r): r for r in body["net"]}
        by_key: dict[str, list[dict]] = {}
        for fill in fills:
            by_key.setdefault(fills_basis.contract_key(fill), []).append(fill)
        carries = {}
        held_carries = body.get("holding_carries") or {}
        for key, row in net.items():
            if delivery.is_delivery(row):
                # T-2389: a delivery's overnight quantity is the account's holding, not a carried trade; only the
                # quantity sold from holdings today is a carried lot, priced at the holding's average
                hold = held_carries.get(key)
                if hold:
                    carries[key] = {"quantity": hold["quantity"], "price": hold["price"], "basis": hold["basis"],
                                    "prev_close": _num(row.get("close_price")), "from_holdings": True,
                                    "holding": hold["holding"], "holding_reason": hold["reason"]}
                continue
            overnight = row.get("overnight_quantity") or 0
            if not overnight:
                continue
            # flat contract: Kite's `pnl` is the whole-contract result; its `realised` is 0.0 on flat NFO rows
            # (live, 8 Oct 2026), so it is never used here (fills_basis.carry_price)
            flat = None if row.get("quantity") else _num(row.get("pnl"))
            found = (entries or {}).get(key) or {}
            if found.get("lots"):   # T-2809: the carried quantity's own entry fills (server's stored fills)
                price, basis = found["price"], fills_basis.STORED_CARRY_BASIS
            else:
                price, basis = fills_basis.carry_price(overnight, _num(row.get("average_price")), by_key.get(key, []),
                                                       flat)
            # T-539: Kite's close_price (previous session close) marks the carried quantity for TODAY's P&L
            carries[key] = {"quantity": overnight, "price": price, "basis": basis,
                            "prev_close": _num(row.get("close_price"))}
            if found.get("lots"):
                carries[key].update(lots=found["lots"], first_entry_price=found["first_entry_price"])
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
            if row is None or delivery.trade_quantity(row) != held:   # T-2389: a delivery's trade part only
                del legs[key]   # fills and Kite disagree: no fills-based figures for this contract
                continue
            for leg in legs[key]:
                leg["session"] = day   # T-2158: the broker day of the leg's fills (its carry day, never the clock's)
            carry = carries.get(key)
            if carry and legs[key] and legs[key][0]["carried"]:
                legs[key][0].update(carry_quantity=abs(int(carry["quantity"])), carry_price=carry["price"],
                                    carry_prev_close=carry["prev_close"],
                                    carry_entries_reason=None if carry.get("lots") or carry.get("from_holdings")
                                    else ((entries or {}).get(key) or {}).get("reason"))
                if carry.get("from_holdings"):   # T-2389: the shares sold from holdings, entry = the holding's average
                    legs[key][0].update(close_kind=delivery.SOLD_FROM_HOLDINGS, holding=carry["holding"],
                                        holding_reason=carry["holding_reason"])
        return legs

    @staticmethod
    def _set_carry_day(pos: dict, leg: dict | None, now: datetime) -> None:
        """T-539: what today's P&L of a carried leg needs (fills_basis.today_figures): carried quantity, its carry
        (entry) price, the previous session close and how much of the carried quantity is closed (FIFO: first). The
        close is kept from the first read of the session that had one and not re-read mid-day. No leg / not carried:
        nothing is set (a leg opened today has today = since entry)."""
        if not leg or not leg.get("carried"):
            return
        today = leg.get("session") or now.astimezone(IST).date().isoformat()
        old = pos.get("carry_day") or {}
        close = _num(leg.get("carry_prev_close"))
        if old.get("day") == today and _num(old.get("prev_close")) is not None:
            close = _num(old["prev_close"])
        qty = int(leg.get("carry_quantity") or 0)
        # T-2810: the carried quantity's own entry lots (T-2809), oldest first, so today's P&L of a partly closed
        # carried leg prices the closed and the open carried units lot by lot (fills_basis.carry_costs)
        lots = [{"qty": lot["qty"], "price": lot["price"]} for lot in fills_basis.lots_from_rows(leg.get("fill_list") or [])]
        pos["carry_day"] = {"day": today, "quantity": qty, "carry_price": _num(leg.get("carry_price")),
                            "lots": lots if sum(lot["qty"] for lot in lots) == abs(qty) and lots else None,
                            "prev_close": close,
                            "prev_close_source": fills_basis.PREV_CLOSE_SOURCE if close is not None else None,
                            "closed_quantity": min(qty, int(leg.get("closed_qty") or 0)),
                            "reason": None if close is not None else "Kite close_price missing for this contract"}

    def _overlay_leg(self, pos: dict, leg: dict | None, ltp: float | None, now: datetime | None = None,
                     row: dict | None = None, day: str | None = None) -> None:
        """Set the per-leg figures from the single fills computation (or leave Kite's, flagged, when no leg). The
        anchor entry comes from ``set_leg_anchor`` only (T-2031); ``row`` is the Kite row (its exit quantity today).
        T-2804: a read with no fills leg for the contract (journal not captured yet, or after midnight the new calendar
        day's empty journal) no longer wipes the fills an earlier read of the same session ``day`` stored: the leg is
        rebuilt from them while they still add up to Kite's held quantity (fills_basis.leg_from_stored)."""
        if leg is None and row is not None and day is not None:
            leg = fills_basis.leg_from_stored(pos, delivery.trade_quantity(row), day)
        pos["fills_source"] = None if leg is None else leg.get("fills_source")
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
            if leg.get("fills_source") != fills_basis.STORED_FILLS_SOURCE:   # a rebuild keeps the last read's reason
                pos["carry_entries_reason"] = leg.get("carry_entries_reason")   # T-2809
            # T-2168: the realised figure a fills read gave for its session, kept apart from `realised` (which a later
            # no-fills read sets to unknown): what the carry-in takes as booked in that session (_booked_in)
            pos["session_realised"] = {"session": leg.get("session"), "realised": pnl["realised"],
                                       "open_quantity": leg["open_quantity"], "at": _iso(now) if now else None}
            if not leg.get("carried"):
                self._correct_false_carry(pos, now, leg)
        else:
            # Fills missing or disagreeing with Kite's net quantity: Kite's blended average can be wrong for a
            # re-entered contract (the 5 Oct fault), so no fills-basis P&L is computed from it (pnl / unrealised stay
            # unknown); the P&L contract labels an ESTIMATE from it instead (fills_basis.open_estimate, owner 5 Nov).
            # The average is the level anchor only while the contract had no exit today (T-2031, set_leg_anchor).
            pos.update(realised=None, pnl_basis=fills_basis.NO_FILLS_BASIS, unrealised=None,
                       entry_order_values=None, entry_value_today=None, exit_order_values=None, exit_value=None,
                       fill_list=None)
        set_leg_anchor(pos, leg, exits_today=exits_today_of(row, pos.get("side")), now=now)
        pos["pnl"] = pos.get("unrealised")   # open P&L = (LTP - average) x quantity, the one formula
        pos["leg_pnl"] = (None if pos.get("realised") is None or pos.get("unrealised") is None
                          else round(pos["realised"] + pos["unrealised"], 2))

    @staticmethod
    def _session_day(pos: dict) -> str:
        return pos.get("session_date") or _parse(pos["first_seen"]).astimezone(IST).date().isoformat()

    @classmethod
    def _correct_false_carry(cls, pos: dict, now: datetime | None, leg: dict | None = None) -> bool:
        """T-2810 (NIFTY 24500 CE, 4 Nov): a record first seen before its fills took ``carried`` from Kite's overnight
        quantity, which stays on the row all day, so a contract carried in, closed flat and opened again that session
        was stored carried and the T-2168 carry-in repair later refused it. A fills read of the record's own session
        proves otherwise: its OPEN leg is not the carried one (``leg``), or (no leg at hand) the record kept a leg
        number above 1 from such a read (the carried quantity is always leg 1). Then the record is an entry of that
        session: carried False, opened at its first fill, the correction kept in ``carry_corrected``. True when
        corrected."""
        if not pos.get("carried"):
            return False
        session = cls._session_day(pos)
        if leg is not None:
            proven = leg.get("session") == session and not leg.get("carried")
        else:
            proven = (int(_num(pos.get("leg_no")) or 0) > 1 and pos.get("pnl_basis") == fills_basis.BASIS
                      and (pos.get("session_realised") or {}).get("session") == session)
        if not proven:
            return False
        rows = [r for r in (leg or {}).get("fill_list") or pos.get("fill_list") or [] if not r.get("carried")]
        opened = (leg or {}).get("entry_at") or (min(str(r["time"]) for r in rows if r.get("time")) if rows else None)
        pos.update(carried=False, opened_at=opened, opened_at_basis="FIRST_FILL" if opened else "FIRST_SEEN_BY_TRACKER",
                   carry_day=None,
                   carry_corrected={"at": _iso(now) if now else None, "session": session, "ticket": "T-2810",
                                    "reason": "a fills read of its session shows the open leg was opened that session "
                                              "after the carried quantity went flat"})
        return True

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
            if self._correct_false_carry(pos, now):   # T-2810: before its own-session leg number is replaced by 1
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
            row = net.get(key) or {}
            overnight = int(_num(row.get("overnight_quantity")) or 0)
            if not overnight or (overnight > 0) != (pos.get("side") == "BUY") or delivery.is_delivery(row):
                continue   # T-2389: a delivery's overnight quantity is a holding (_move_to_holdings), not a carry
            prior = pos.get("carry_in") or {}
            before = prior.get("realised_before", 0.0) if prior else 0.0
            booked = self._booked_in(pos, prior.get("day") or self._session_day(pos), overnight)
            pos["carry_in"] = {
                "day": today, "from_session": self._session_day(pos), "from_leg_no": pos.get("leg_no"),
                "overnight_quantity": overnight, "basis": "KITE_OVERNIGHT_QUANTITY",
                # realised by this leg in earlier sessions (partial exits); today's `realised` is today's part only
                "realised_before": None if before is None or booked is None else round(before + booked, 2)}
            pos.update(carried_into=today, leg_no=1)
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    @staticmethod
    def _booked_in(pos: dict, session: str, overnight: int) -> float | None:
        """T-2168 (RELIANCE 1200 CE, 29 Oct): the realised part a leg booked in ``session``, from the last FILLS read of
        that session (``session_realised``), never from ``realised`` a later no-fills read set to unknown (the pre-T-2158
        overnight reads wrote None at 00:00-06:55, and the 06:55 carry-in copied it). Unknown (None) when that read was of
        another session or held another quantity than Kite carried overnight (an exit after it is not in it). A record
        stored before T-2168 has no session figure: its ``realised`` is used, as before."""
        known = pos.get("session_realised")
        if known is None:
            return _num(pos.get("realised"))
        if known.get("session") != session or int(_num(known.get("open_quantity")) or 0) != abs(int(overnight)):
            return None
        return _num(known.get("realised"))

    CARRY_REPAIR_MAX_SESSIONS = 10   # sessions of stored fills one carry-in repair reads (a load bound, not a market rule)

    async def _repair_carry_in(self, client: httpx.AsyncClient, stored: dict[str, dict], now: datetime,
                               today: str) -> None:
        """T-2168 (b): a leg carried into ``today`` whose realised part from earlier sessions is unknown gets it from
        the server's stored broker fills of those sessions (read-only GET /kite/trade-journal?session_date=),
        FIFO from the leg's first fill (fills_basis.build_legs), once, audited in ``repair_history`` (the T-407 way:
        the previous value is kept; nothing is hand-edited). Only when the fills identify the leg: one OPEN leg on the
        record's side whose open quantity is Kite's overnight quantity and which started in the record's session at or
        before the Tracker first saw it. Otherwise the figure stays unknown and ``realised_before_repair`` says why. A
        failed read is retried at the next sync."""
        for key, pos in stored.items():
            carry = pos.get("carry_in") or {}
            if pos.get("carried_into") != today or carry.get("day") != today \
                    or carry.get("realised_before") is not None or carry.get("realised_before_repair"):
                continue
            found = await self._realised_from_store(client, key, pos, carry, today)
            if found is None:
                continue
            if found.get("realised_before") is None:
                carry["realised_before_repair"] = {"at": _iso(now), "status": "NOT_REPAIRABLE",
                                                   "reason": found["reason"], "ticket": "T-2168"}
            else:
                value = found["realised_before"]
                pos.setdefault("repair_history", []).append({
                    "type": "CARRY_IN_REALISED_BEFORE", "at": _iso(now), "ticket": "T-2168",
                    "sessions": found["sessions"], "basis": "FILLS_FIFO_V1 on the server's stored broker fills",
                    "previous": {"realised_before": carry.get("realised_before")}, "realised_before": value})
                carry.update(realised_before=value, realised_before_basis="STORED_SESSION_FILLS_FIFO_V1",
                             realised_before_repair={"at": _iso(now), "status": "REPAIRED", "ticket": "T-2168"})
            pos["carry_in"] = carry
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    async def _realised_from_store(self, client: httpx.AsyncClient, key: str, pos: dict, carry: dict,
                                   today: str) -> dict | None:
        """{realised_before, sessions} or {realised_before: None, reason}; None when the store could not be read."""
        def unknown(reason: str) -> dict:
            return {"realised_before": None, "reason": reason}

        first = carry.get("from_session") or self._session_day(pos)
        if pos.get("carried"):
            return unknown("the leg was already carried into its first session: its entry is not in the stored fills")
        sched = tracker_schedule(self.cfg)
        if sched is None:
            return unknown("no trading calendar to list the sessions the leg was held")
        sessions, day = [], date.fromisoformat(first)
        while day.isoformat() < today:
            if len(sessions) >= self.CARRY_REPAIR_MAX_SESSIONS:
                return unknown(f"the leg was held more than {self.CARRY_REPAIR_MAX_SESSIONS} sessions")
            sessions.append(day.isoformat())
            day = shared.session.next_session(day, schedule=sched)
        if not sessions:
            return unknown("no earlier session")
        fills: list[dict] = []
        for session in sessions:
            parsed = await self._session_fills(client, session, today)   # T-2809: one read per session and day
            if parsed is None:
                return None
            if any(f is None for f in parsed):
                return unknown(f"a stored fill of {session} is unusable")
            mine = [f for f in parsed if fills_basis.contract_key(f) == key]
            if session == first and not mine:
                return unknown(f"the server's store has no fills of this contract for {session}")
            fills += mine
        legs = fills_basis.build_legs(fills).get(key) or []
        leg = legs[-1] if legs else None
        seen = _parse(pos.get("first_seen"))
        entry = _parse(leg.get("entry_at")) if leg else None
        if leg is None or leg["status"] != "OPEN" or leg["side"] != pos.get("side") \
                or leg["open_quantity"] != abs(int(_num(carry.get("overnight_quantity")) or 0)) \
                or entry is None or seen is None or entry > seen or session_day(entry, self.cfg) != first \
                or not leg.get("realised_known"):
            return unknown("the stored fills do not match this leg (side, carried quantity or entry)")
        return {"realised_before": leg["realised"], "sessions": sessions}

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
                   sell_value=leg.get("sell_value"), fill_list=leg.get("fill_list"),
                   close_kind=leg.get("close_kind") or EXIT_FILLS)
        if leg.get("close_kind") == delivery.SOLD_FROM_HOLDINGS:
            # T-2389: shares sold from the account's holdings: bought in an earlier session (entry = the holding's
            # average from the server's holdings read), closed by today's sell fills; never an open short
            pos.update(close_kind=delivery.SOLD_FROM_HOLDINGS, holding=leg.get("holding"), carried=True,
                       holding_reason=leg.get("holding_reason"),
                       opened_at=None, opened_at_basis="HOLDING_BOUGHT_EARLIER", entry_price_basis=leg.get("carry_basis"))
        PersonalTracker._set_carry_day(pos, leg, now)
        set_leg_anchor(pos, leg, now=now)

    def _as_holdings_sale(self, pos: dict, leg: dict, now: datetime, reason: str) -> None:
        """T-2389: a stored delivery record that read a sale from holdings as an open short becomes that closed sale,
        in place (one record), audited in ``repair_history`` with the fields it had; no alert (nothing was traded now)."""
        previous = {k: pos.get(k) for k in ("status", "side", "quantity", "avg_price", "entry_price", "exit_price",
                                             "realised", "pnl_basis", "closed_at", "leg_no", "carried")}
        pos["side"] = leg["side"]
        self._close_fields(pos, leg, now)
        pos.setdefault("repair_history", []).append({"type": "DELIVERY_SALE_FROM_HOLDINGS", "at": _iso(now),
                                                     "ticket": "T-2389", "reason": reason, "previous": previous})
        with self.repo.connect() as conn:
            self._save(conn, pos, now)

    def _move_to_holdings(self, pos: dict, row: dict | None, now: datetime, today: str) -> None:
        """T-2389: a delivery bought in an earlier session and still held is the account's holding now (Kite moves it
        to holdings): the record leaves the trade lists with status MOVED_TO_HOLDINGS, no exit price, no P&L of its own
        (the Holdings view carries the shares) and no close alert."""
        pos.update(status=delivery.MOVED_TO_HOLDINGS, closed_at=_iso(now),
                   moved_to_holdings={"at": _iso(now), "session": today, "quantity": abs(pos.get("quantity") or 0),
                                      "average_price": _num(pos.get("avg_price")),
                                      "overnight_quantity": (row or {}).get("overnight_quantity"),
                                      "basis": "Kite CNC: a delivery still held after its session is a holding "
                                               "(kite.trade/docs/connect/v3/orders product CNC, retrieved 2026-10-30)"})
        with self.repo.connect() as conn:
            self._save(conn, pos, now)

    async def _apply(self, client: httpx.AsyncClient, body: dict, now: datetime, price_alerts: bool = True,
                     fills: list[dict] | None = None, quote_at: datetime | None = None) -> dict:
        opened = closed = 0
        # T-2389: a row is a trade by its trade quantity (a delivery's holdings part is not: delivery.trade_quantity)
        current = {position_key(r): r for r in body["open"] if delivery.trade_quantity(r)}
        net = {position_key(r): r for r in body["net"]}
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        today = self._read_day(fills, net, stored, now)   # T-2158: the broker day of this read, never the calendar's
        entries = await self._carried_entries(client, net, today) if fills is not None else {}   # T-2809
        legs = self._legs(body, fills, now, today, entries)
        self._mark_carried_in(stored, net, now, today)
        await self._repair_carry_in(client, stored, now, today)
        for key in [k for k in self._missing if k in current or k not in stored]:
            del self._missing[key]
        # Closed: stored OPEN positions missing from a successful read, whose side flipped, or whose leg ended
        # (a re-entry in the same contract is a NEW leg: close the old one, open the next).
        for key, pos in stored.items():
            row, key_legs = current.get(key), (legs or {}).get(key)
            alive = row is not None and (delivery.trade_quantity(row) > 0) == (pos["side"] == "BUY")
            leg = None
            if key_legs:
                last = key_legs[-1]
                if alive and last["status"] == "OPEN" and pos.get("leg_no") in (None, last["leg_no"]):
                    continue
                # a closed leg on the record's own side only (T-2389: a stored delivery "short" is not the closed
                # holdings sale of the same leg number)
                leg = next((l for l in key_legs if l["leg_no"] == pos.get("leg_no") and l["status"] == "CLOSED"
                            and l["side"] == pos.get("side")), None)
                if leg is None and pos.get("leg_no") is None:
                    leg = next((l for l in reversed(key_legs) if l["status"] == "CLOSED"
                                and l["side"] == pos.get("side")), None)
                sale = next((l for l in key_legs if l.get("close_kind") == delivery.SOLD_FROM_HOLDINGS), None)
                if leg is None and sale is not None and delivery.is_delivery(pos) and pos.get("side") == "SELL":
                    self._as_holdings_sale(pos, sale, now, "a delivery (CNC) sale was stored as an open short "
                                                          "before T-2389")
                    closed += 1
                    continue
            elif alive:
                continue
            # T-2389: a delivery bought in an earlier session and no longer a trade quantity is the account's holding
            # now (Kite moves it to holdings): no exit, no made-up exit price. An absent row waits for the same
            # confirming reads as any close (T-408); a sale of it seen in today's fills closes it as usual (leg).
            if leg is None and delivery.is_delivery(pos) and pos.get("side") == "BUY"                     and self._session_day(pos) < today and (key in net or self._missing.get(key, 0) + 1 >= max(
                        1, int(self.cfg.close_confirm_reads))):
                self._missing.pop(key, None)
                self._move_to_holdings(pos, net.get(key), now, today)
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
                carried = bool(leg["carried"]) if leg else carry_still_open(row)   # T-2810
                opened_at = (leg["entry_at"] if leg else _iso(now)) if not carried else None
                pos = {"id": self._new_id(key, today), "position_key": key, "source": SOURCE, "status": "OPEN",
                       "first_seen": _iso(now), "session_date": today, "carried": carried, "opened_at": opened_at,
                       "opened_at_basis": "CARRIED_FROM_EARLIER_SESSION" if carried
                       else ("FIRST_FILL" if leg else "FIRST_SEEN_BY_TRACKER"),
                       "levels": None, "levels_at_entry": None, "levels_requested_at": None, "events_seen": [],
                       "targets_hit": 0, "peak": None, "trail_state": None, "current_stop": None,
                       "anchor_entry": None, **fresh}
                self._overlay_leg(pos, leg, fresh["ltp"], now, row, today)
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                    exits = exits_today_of(row, pos.get("side"))   # T-2794: a blended Kite average is said as one
                    self._emit(conn, pos, OPENED, "", pos["ltp"], now, opened_text(pos, exits),
                               {"avg_basis": pos.get("avg_basis"), "exits_today": exits})
                opened += 1
            else:
                # Adding or reducing size changes the average and quantity only (T-253, trade-analysis F5): no
                # re-request, no moved stop or target. T-2792: the levels follow the latest signal (_follow_signal).
                old_qty = abs(pos.get("quantity") or 0)
                pos.update(fresh)
                self._overlay_leg(pos, leg, fresh["ltp"], now, row, today)
                self._position_added(pos, old_qty, now)
            await self._ensure_levels(client, pos, now)
            await self._follow_signal(client, pos, now)   # T-2792: the latest signal plan of the contract
            if pos.get("kind") == "OPTION":
                pos["underlying_quote"] = await self._underlying(client, pos.get("underlying"), now)
            if price_alerts and self._quote_ok(quote_at, now):
                await self._check(client, pos, now)
                self._time_check(pos, now)
            else:
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
        return {"open_positions": len(current), "opened": opened, "closed": closed, "book_day": today}

    def _quote_ok(self, quote_at: datetime | None, now: datetime) -> bool:
        """No alert from a stale, undated or off-session quote (T-253)."""
        if quote_at is None:
            return False
        if abs((now - quote_at).total_seconds()) > self.cfg.quote_max_age_seconds:
            return False
        local = quote_at.astimezone(IST)
        bounds = session_bounds(self.cfg, local.date())
        return bounds is not None and bounds[0] <= local.time() <= bounds[1]

    def _price_today(self, at: datetime | None, now: datetime) -> bool:
        """T-2844: a price a price alert may use: its own time is known, within the stale limit of ``now`` and at or
        after TODAY's session open (a pre-open or previous-session price never raises a price alert)."""
        opened = self._session_open_at(now)
        return at is not None and opened is not None and at >= opened and self._quote_ok(at, now)

    def _underlying_fresh(self, data: dict | None, now: datetime) -> bool:
        """T-2844: an underlying quote is used only while its own price time is fresh for ``now`` and of today's
        session (a quote stored by an earlier pass, e.g. the pre-open read, is read again, never reused)."""
        return bool(data) and data.get("ltp") is not None and self._price_today(_parse(data.get("price_at")), now)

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

    async def _signal_plan(self, client, pos: dict) -> dict:
        """T-2792: the ideas service's latest ACTIVE signal plan for this leg's contract and side (read-only)."""
        _local(self.cfg.orchestrator_base)
        try:
            response = await client.get(self.cfg.orchestrator_base + "/api/ideas/signal-plan", headers=service_headers(),
                                        params={"tradingsymbol": pos["tradingsymbol"], "side": pos.get("side") or ""})
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reasons": [f"ideas signal plan unreachable ({type(exc).__name__})"]}
        if not isinstance(body, dict) or body.get("status") not in ("ACTIVE", "NO_SIGNAL", "UNAVAILABLE"):
            return {"status": "UNAVAILABLE", "reasons": ["invalid signal plan body"]}
        if body["status"] == "ACTIVE" and (_num(body.get("stop")) is None or not body.get("targets")
                                           or any(_num(t) is None for t in body["targets"])):
            return {"status": "UNAVAILABLE", "reasons": ["signal plan without a usable stop and targets"]}
        return body

    async def _follow_signal(self, client, pos: dict, now: datetime) -> None:
        """T-2792 (owner 5 Nov 2026 06:35): a held leg follows the latest MarketMind signal levels of its contract
        (trades.signal_levels: targets follow, a stop only tightens, your own plan / GTT stop wins, no signal keeps the
        levels). Asked every plan_recheck_seconds; an unreachable ideas service changes nothing."""
        why = signal_levels.skip_reason(pos)
        if why == "your plan":
            pos["levels_source"] = signal_levels.own_plan_source()
        if why:
            return
        asked = _parse(pos.get("signal_checked_at"))
        if asked is not None and (now - asked).total_seconds() < self.cfg.plan_recheck_seconds:
            return
        plan = await self._signal_plan(client, pos)
        pos["signal_checked_at"] = _iso(now)
        if plan.get("status") == "UNAVAILABLE":
            return
        previous = pos.get("levels_source")
        if plan["status"] == "NO_SIGNAL":
            pos["levels_source"] = signal_levels.ended_source(previous, now)
            return
        plan = {**plan, "stop": float(plan["stop"]), "targets": [float(t) for t in plan["targets"]]}
        key = signal_levels.plan_key(plan)
        if (previous or {}).get("kind") == "SIGNAL" and previous.get("key") == key and not previous.get("ended_at"):
            return   # the same plan version as last time: nothing new
        out = signal_levels.follow(pos, plan, now)
        if "targets" in out["changes"]:
            # owner 5 Nov 2026: signal targets replace any extended ones (target_extension)
            pos["levels"] = {**{k: v for k, v in (pos.get("levels") or {}).items() if k != "extended"},
                             "targets": out["changes"]["targets"]}
            # T-2957: the targets reached are counted on the new plan (a kept T6 count read 'every target reached')
            hit = signal_levels.targets_still_hit(pos.get("targets_hit"), out["changes"]["targets"], pos["side"],
                                                  _num(pos.get("peak")))
            pos["targets_hit"] = hit
            if isinstance(pos.get("trail_state"), dict) and int(pos["trail_state"].get("targets_hit") or 0) > hit:
                pos["trail_state"] = {**pos["trail_state"], "targets_hit": hit}
        if "current_stop" in out["changes"]:
            pos["current_stop"] = out["changes"]["current_stop"]
        pos["levels_source"] = out["source"]
        with self.repo.connect() as conn:
            if out["event"] is not None:
                kind, text, extra = out["event"]
                self._emit(conn, pos, kind, key, pos.get("ltp"), now, text, extra)
            self._save(conn, pos, now)

    async def _check(self, client, pos: dict, now: datetime) -> None:
        """The price checks of one leg (``_check_levels``), after restarting the rule plan of a leg held past its rule
        stop hit (owner 5 Nov 2026 13:45, ``plan_restart``): one PLAN_RESTARTED event with the restarted plan's stop
        (after the ladder / trail of this check) and next target."""
        restart = self._restart_plan(pos, now)
        await self._check_levels(client, pos, now)
        if restart is not None:
            text, _summary, extra = plan_restart.event(pos, restart, now)
            with self.repo.connect() as conn:
                self._emit(conn, pos, plan_restart.PLAN_RESTARTED, f"R{len(pos.get('plan_restarts') or [])}",
                           pos.get("ltp"), now, text, extra)
                self._save(conn, pos, now)

    def _restart_plan(self, pos: dict, now: datetime) -> dict | None:
        """Owner 5 Nov 2026 13:45: a leg still open after its rule stop was recorded hit restarts the rule plan once per
        hit (``plan_restart.due``): the hit leaves the plan state (events_seen), the restart is recorded on the leg."""
        seen = pos.get("events_seen") or []
        if not STOP_HIT_KINDS & set(seen) or own_plan(pos) is not None or not self._premium_today(pos, now):
            return None
        kinds = sorted(STOP_HIT_KINDS)
        with self.repo.connect() as conn:
            row = conn.execute(f"SELECT at, type, payload FROM personal_events WHERE position_id=? AND type IN "
                               f"({','.join('?' * len(kinds))}) ORDER BY at DESC, rowid DESC LIMIT 1",
                               (pos["id"], *kinds)).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload"])
        hit = {"type": row["type"], "at": row["at"], "level": event_level(payload),
               "stop_source": payload.get("stop_source")}
        if not plan_restart.due(pos, hit, now, plan_restart.load_config()):
            return None
        restart = plan_restart.record(pos, hit, now)
        pos["events_seen"] = [e for e in seen if e not in STOP_HIT_KINDS]
        pos["plan_restarts"] = [*(pos.get("plan_restarts") or []), restart]
        return restart

    @staticmethod
    def _plan_key(pos: dict, key: str) -> str:
        """A stop event of a restarted plan is its own event (event ids are leg + type + key)."""
        n = len(pos.get("plan_restarts") or [])
        return f"R{n}|{key}" if n else key

    async def _check_levels(self, client, pos: dict, now: datetime) -> None:
        """STOP_HIT / STOP_NEAR / TARGET_n_HIT / TRAIL_MOVED against the leg's own anchor entry and current stop.
        Each at most once per leg per level (event_id = leg id + type + level). The stop alerted is the stop in force
        (T-2139: your plan / GTT when in force, else MIA's rule stop and its trail; never a rupee budget, R-083).
        T-400: STOP_HIT also fires when the underlying invalidation breaks first (should-fix 4; the premium check keeps working after 15:15 when spot-based checks are UNAVAILABLE); STOP_NEAR
        is one ATR of the setup timeframe from the stop in the same units (review M2), never a percent of the risk.
        T-1906: an own trade with the owner's plan is checked against that plan instead (``_check_own_plan``).
        T-2844: no price alert at all from a premium that is not a trade of today's session (``_premium_today``)."""
        if not self._premium_today(pos, now):
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        if own_plan(pos) is not None:
            self._check_own_plan(pos, now)
            return
        levels, ltp = pos.get("levels") or {}, pos.get("ltp")
        mia_stop, targets = pos.get("current_stop"), levels.get("targets") or []
        entry, initial = pos.get("anchor_entry"), levels.get("stop")
        mia_ok = levels.get("status") == "AVAILABLE" and None not in (mia_stop, entry, initial)
        # T-2139 (lead 29 Oct, industry practice: the stop that fires is the one the trader runs): the critical stop
        # alert is on the stop IN FORCE (level_sources.in_force, T-2050: your plan > your broker GTT > MIA's rule
        # stop with its trail). When yours is in force, MIA's (trailed) stop is reference only: crossing it while yours
        # holds is one informational MIA_STOP_REACHED notice, never a critical STOP_HIT.
        force = stop_in_force(pos)
        yours = force["source"] in ("USER_PLAN", "BROKER_GTT") and force["stop"] is not None
        if ltp is None or not (mia_ok or yours):
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        stop = force["stop"] if yours else mia_stop
        sign = 1 if pos["side"] == "BUY" else -1   # directional: long stops sit below the price, short stops above
        name = pos["tradingsymbol"]
        near = await self._stop_near_inputs(client, pos, now) if mia_ok else None
        already_hit = any(e in STOP_HIT_KINDS for e in pos.get("events_seen", []))
        read = await self._read_stop(client, pos, stop, sign, now) if not already_hit else stop_read.Read()
        deeper = await self._read_deeper(client, pos, sign, now) if already_hit else None
        warned = bool(near and not already_hit and (near.get("broken") or near.get("touched") or near.get("near")))
        line = await self._at_line(client, pos, now) if read.hit or warned or deeper else None
        line_extra = {"at_the_line": line} if line else {}
        line_words = f" {line['text']}" if line else ""
        with self.repo.connect() as conn:
            stop_hit = already_hit
            if deeper:
                self._emit(conn, pos, deeper["kind"], self._plan_key(pos, f"DEEPER|{deeper['level']}"), ltp, now,
                           f"{name} traded {ltp}, further past the stop {deeper['level']} already reported today, read on "
                           f"{deeper['basis']}.{self._loss_text(pos, deeper['level'])}{line_words} No SL-M on options: "
                           "exit with a limit order.", {"level": deeper["level"], "deeper": True, **line_extra})
            self._record_target_hits(conn, pos, targets if mia_ok else [], ltp, now, stop_hit)
            # owner 5 Nov 2026 13:05: every target reached -> the plan extends (target_extension; T4... recorded
            # reached like any target when the price is already beyond them, so the ladder below moves the stop)
            ext = target_extension.extend(pos, ltp, now, self._extend_cfg()) if mia_ok and not stop_hit else None
            if ext is not None:
                pos["levels"] = levels = {**levels, "targets": ext["targets"], "extended": ext["extended"]}
                targets = ext["targets"]
                self._emit(conn, pos, target_extension.TARGETS_EXTENDED, ext["key"], ltp, now, ext["text"],
                           ext["extra"])
                self._record_target_hits(conn, pos, targets, ltp, now, stop_hit)
            loss = self._loss_text(pos, stop)
            self._emit_doubt(conn, pos, read, stop, ltp, now)
            if not stop_hit and read.hit:
                trail = None if yours else self._trail_detail(conn, pos, initial, stop)
                if yours:
                    kind, what, key = "STOP_HIT", f"{force['label']} {stop}", self._plan_key(pos, f"{force['source']}|{stop}")
                elif trail:   # T-1115: the stop hit is the trailed one: say so and show where it came from
                    kind, what, key = ("TRAILING_STOP_HIT", f"the rule trailing stop {stop} ({trail['text']})",
                                     self._plan_key(pos, ""))
                else:
                    kind, what, key = "STOP_HIT", f"the rule stop {stop}", self._plan_key(pos, "")
                extra = {"stop_source": force["source"], "level": stop, "price_read": {"basis": read.basis, **read.facts},
                         **line_extra}
                if trail:
                    extra["detail"] = {"trail": trail}
                if self._emit(conn, pos, kind, key, ltp, now,
                              f"{name} traded {ltp} — at or through {what}, read on {read.basis}.{loss}{line_words} "
                              f"No SL-M on options: exit with a limit order.", extra):
                    pos["events_seen"].append(kind)
                stop_read.clear(pos)
                stop_hit = True
            elif not stop_hit and yours and mia_ok and sign * (ltp - mia_stop) <= 0:
                trail = self._trail_detail(conn, pos, initial, mia_stop)
                what = f"rule trail {mia_stop} crossed" if trail else f"rule stop {mia_stop} crossed"
                self._emit(conn, pos, MIA_STOP_REACHED, str(mia_stop), ltp, now,
                           f"{name} traded {ltp} — {what}; {force['label']} {stop} is the stop in force and still "
                           f"holds. Information only: the rule level is a reference, not your stop.",
                           {"stop_source": force["source"], "stop_in_force": stop, "mia_stop": mia_stop,
                            "detail": {"trail": trail} if trail else None})
            elif not stop_hit and yours and near and near.get("broken"):
                self._emit(conn, pos, MIA_STOP_REACHED, f"INVALIDATION|{near['level']}", ltp, now,
                           f"{name}: {near['symbol']} closed a {near['timeframe']} bar at {near['bar_close']:,.2f}, "
                           f"through the rule stop on the underlying {near['level']:,.2f}; {force['label']} {stop} is "
                           f"the stop in force and still holds. Information only: the rule level is a reference.",
                           {"stop_source": force["source"], "stop_in_force": stop})
            elif not stop_hit and near and near.get("broken"):
                if self._emit(conn, pos, "STOP_HIT", self._plan_key(pos, "INVALIDATION"), ltp, now,
                              f"{name}: {near['symbol']} closed a {near['timeframe']} bar at {near['bar_close']:,.2f}, "
                              f"through the rule stop on the underlying {near['level']:,.2f}, before the premium stop "
                              f"{stop}.{loss}{line_words} No SL-M on options: exit with a limit order.", line_extra or None):
                    pos["events_seen"].append("STOP_HIT")
                stop_hit = True
            # T-2183 (lead 29 Oct, same rule as T-2139: the warning is about the stop the trader runs): STOP_NEAR
            # (ACTION) is about the stop IN FORCE and names its source. The underlying invalidation is MIA's level,
            # so it warns only while MIA's rule stop is the stop in force. With your plan / GTT stop in force, a
            # touch of MIA's invalidation is the informational MIA_STOP_REACHED notice (no tier, no sound), and
            # nearing it is no alert at all (nearing your own stop is the alert service's STOP_APPROACHING on the
            # stop in force, T-2050).
            elif not stop_hit and yours and near and near.get("touched"):
                self._emit(conn, pos, MIA_STOP_REACHED, f"INVALIDATION_TOUCH|{near['level']}", ltp, now,
                           f"{name}: {near['symbol']} {near['spot']:,.2f} touched the rule stop on the underlying "
                           f"{near['level']:,.2f} (no {near['timeframe']} bar has closed through it); "
                           f"{force['label']} {stop} is the stop in force and still holds. Information only: "
                           f"the rule level is a reference, not your stop.",
                           {"stop_source": force["source"], "stop_in_force": stop})
            elif not stop_hit and not yours and near and near.get("touched"):
                self._emit(conn, pos, "STOP_NEAR", self._plan_key(pos, f"{near['path']}|{near['level']}"), ltp, now,
                           f"{name}: {near['symbol']} {near['spot']:,.2f} touched the rule stop on the underlying "
                           f"{near['level']:,.2f}; no {near['timeframe']} bar has closed through it and the premium "
                           f"{ltp} is {'above' if sign > 0 else 'below'} the stop in force, the rule stop "
                           f"{stop}. Watch it: a close through is the rule stop.{loss}{line_words}",
                           {"stop_source": force["source"] or "MIA_RULE", "stop_in_force": stop, **line_extra})
            elif not stop_hit and not yours and near and near.get("near"):
                self._emit(conn, pos, "STOP_NEAR", self._plan_key(pos, f"{near['path']}|{near['level']}"), ltp, now,
                           f"{name}: {near['symbol']} {near['spot']:,.2f} is {near['distance']:g} pts "
                           f"({near['distance_atr']:.1f} ATR {near['timeframe']}) from the rule stop on the underlying "
                           f"{near['level']:,.2f}: one average bar from the stop in force, the rule stop "
                           f"{stop}.{loss}{line_words}",
                           {"stop_source": force["source"] or "MIA_RULE", "stop_in_force": stop, **line_extra})
            self._save(conn, pos, now)
        trailing = levels.get("trailing") or {}
        if stop_hit or not mia_ok or pos.get("kind") != "OPTION" or pos["side"] != "BUY" \
                or trailing.get("mode") != "apply":
            return
        stop, risk = mia_stop, abs(entry - initial)   # MIA's own trail moves MIA's stop only
        state = dict(pos.get("trail_state") or {})
        peak = max(_num(state.get("peak")) or entry, ltp)
        step = _num(trailing.get("step_r"))
        base = _num(state.get("trail_level")) or entry
        # T-2844: a target reached since the last trail answer is a rung of the target ladder (levels.trailing_step):
        # asked even when the peak is not one trail step beyond the last trail level
        ladder_due = int(pos.get("targets_hit") or 0) > int(state.get("targets_hit") or 0)
        # T-3034 (live 6 Nov M&M 3150 CE: bought at 62 at 09:15:14, first read 76.9 one second later moved the stop from
        # 40.7 to 60.9, the print 60.85 eight seconds later raised TRAILING_STOP_HIT; the premium then ran to 158): the
        # price of the read that first finds a leg starts no trail. The stop stays and the best price starts from the
        # entry; from the next read the rule runs as always. A target reached on that read still moves the stop to its
        # ladder rung (T-2844): only ``first_read`` changes, never a stop already moved.
        first_read = _num(pos.get("peak")) is None and _num(state.get("peak")) is None
        if first_read and not ladder_due:
            pos["peak"] = entry
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        if step is None or (not ladder_due and (peak <= (_num(pos.get("peak")) or entry)
                                                or peak < base + step * risk)):
            pos["peak"] = max(_num(pos.get("peak")) or entry, peak)
            return
        pos["peak"] = peak
        # owner 5 Nov 2026: the trail is measured on the levels this leg is tracked on (its stop at entry and its
        # targets, the table's), never on levels the ideas service recomputes at the moment of the trail call
        # T-2793: the targets the last answer covered, so a target reached since restarts the trail from it (the idea
        # engine's rule, lifecycle.step_option); a state stored before T-2793 counts as answered up to now
        answered = int(state["targets_hit"]) if _num(state.get("targets_hit")) is not None \
            else int(pos.get("targets_hit") or 0)
        answer = await self._levels(client, pos, {**state, "peak": peak, "stop": stop,
                                                  "targets_hit": pos.get("targets_hit", 0), "targets_answered": answered,
                                                  "initial_stop": initial, "targets": list(targets)})
        moved = (answer.get("trailing") or {}) if answer.get("status") == "AVAILABLE" else {}
        new_stop = _num(moved.get("trailing_stop"))
        with self.repo.connect() as conn:
            if moved.get("moved") and new_stop is not None and new_stop > stop:   # never away from price
                # the targets this answer was asked with are answered (ladder_due below)
                pos["current_stop"] = new_stop
                pos["trail_state"] = {**(moved.get("state") or {}), "targets_hit": pos.get("targets_hit", 0)}
                pos["levels"]["trailing"] = moved
                self._emit(conn, pos, "TRAIL_MOVED", str(new_stop), ltp, now,
                           f"{name}: the trailing rule moves the stop from {stop} to {new_stop} (peak {peak}).",
                           {"previous_stop": stop, "new_stop": new_stop, "peak": peak, "level": new_stop})
            elif moved:   # answered, no move: these targets are asked about once (ladder_due), not on every tick
                # T-2793: a restarted trail keeps its new base (the target) although the stop did not move
                restarted = {"trail_level": (moved.get("state") or {}).get("trail_level")} \
                    if moved.get("trail_restarted_at_target") else {}
                pos["trail_state"] = {**state, **restarted, "targets_hit": pos.get("targets_hit", 0)}
            self._save(conn, pos, now)

    async def _read_stop(self, client, pos: dict, stop: float, sign: int, now: datetime) -> stop_read.Read:
        """T-3194: is the leg's price through ``stop`` a price to believe (trades/stop_read.py)? One option quote when a
        REST read disagrees with the stream's last trade (at most once per quote_retry_seconds). Time of the opening wait:
        the Tracker's session open (shared.session)."""
        cfg = stop_read.load_config()
        opens = stop_read.opening_end(self._session_open_at(now), cfg)
        read = stop_read.judge(pos, stop, sign, now, cfg, opens)
        if not read.ask_quote:
            return read
        book = await self._stop_quote(client, pos)
        return stop_read.judge(pos, stop, sign, now, cfg, opens, book) if book is not None else read

    async def _read_deeper(self, client, pos: dict, sign: int, now: datetime) -> dict | None:
        """T-3194: a leg past a stop already reported today, a believable price ``exits.position_alerts.deeper_r`` R further
        past it: one more stop alert for that level, so a folded re-hit is never silence on a real fall."""
        found = position_state.deeper_level(pos, sign, position_state.load_config(), position_state.day_of(now))
        ltp = _num(pos.get("ltp"))
        if found is None or ltp is None or sign * (ltp - found[0]) > 0:
            return None
        read = await self._read_stop(client, pos, found[0], sign, now)
        if not read.hit:
            return None
        kinds = [e for e in pos.get("events_seen") or [] if e in STOP_HIT_KINDS]
        return {"kind": kinds[-1] if kinds else "STOP_HIT", "level": found[1], "basis": read.basis}

    async def _at_line(self, client, pos: dict, now: datetime) -> dict | None:
        """T-3194: the at-the-line fact of a stop event (trades/at_line.py), or None. Closed bars of the underlying from
        market-data, kept per closed bar, each read bounded: it never holds a stop alert up for long."""
        cfg = at_line.load_config()
        if cfg is None or not pos.get("underlying"):
            return None
        data = pos.get("underlying_quote")
        if not self._underlying_fresh(data, now):
            data = await self._underlying(client, pos.get("underlying"), now)
        token = _int((data or {}).get("token"))
        if token is None or (data or {}).get("ltp") is None:
            return None
        series = {tf: await self._line_bars(client, token, tf, now, cfg) for tf in at_line.TIMEFRAMES}
        return at_line.fact(pos.get("underlying"), data["ltp"], at_line.direction_of(pos), series, cfg)

    async def _line_bars(self, client, token: int, tf: str, now: datetime, cfg: dict) -> list[tuple[float, float, float]]:
        interval, minutes = at_line.TIMEFRAMES[tf]
        stamp = int(now.timestamp()) // (minutes * 60)
        key = (token, tf)
        kept = self._line_cache.get(key)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        local = now.astimezone(IST)
        start = local - timedelta(days=cfg[f"history_days_{tf.replace('m', '')}m"])
        params = {"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": local.strftime("%Y-%m-%d %H:%M:%S")}
        bars: list[tuple[float, float, float]] = []
        try:
            response = await client.get(market_data_client.historical_url(token, interval), params=params,
                                        headers={**service_headers(), "X-MarketMind-Caller": "trades"},   # T-1313
                                        timeout=cfg["read_timeout_seconds"])
            response.raise_for_status()
            for row in response.json().get("candles") or []:
                opened = _parse(row[0]) if isinstance(row[0], str) else None
                if opened is not None and opened + timedelta(minutes=minutes) <= now:   # closed bars only
                    bars.append((float(row[2]), float(row[3]), float(row[4])))
        except (httpx.HTTPError, ValueError, TypeError, IndexError, AttributeError) as exc:
            log.warning("personal_at_line_bars_failed token=%s tf=%s error=%s", token, tf, type(exc).__name__)
            bars = []
        self._line_cache[key] = (stamp, bars)
        return bars

    async def _stop_quote(self, client, pos: dict) -> dict | None:
        """One option quote {bid, ask, at} of the leg's contract from market-data; None when there is no answer."""
        if pos.get("kind") != "OPTION":
            return None
        path = f"{market_data_client.base_url()}/api/market/option-quote/{quote(str(pos['tradingsymbol']), safe='')}"
        try:
            response = await client.get(path, headers=service_headers())
            response.raise_for_status()
            return stop_read.quote_body(response.json())
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("personal_stop_quote_failed symbol=%s error=%s", pos.get("tradingsymbol"), type(exc).__name__)
            return None

    def _emit_doubt(self, conn, pos: dict, read: stop_read.Read, stop: float, ltp: float, now: datetime) -> None:
        """T-3194: "price not believable", once per leg and stop level (the opening wait's note is History only)."""
        if not read.doubt:
            return
        name = pos.get("display_name") or pos["tradingsymbol"]
        word = "Read again" if read.quiet else "Price not believable"
        if not read.quiet:
            pos["stop_doubt"] = {"at": _iso(now), "level": stop}
        key = self._plan_key(pos, f"{'OPENING' if read.quiet else 'DOUBT'}|{stop}")
        self._emit(conn, pos, stop_read.STOP_PRICE_DOUBT, key, ltp, now,
                   f"{name}: {word}: {read.doubt} The stop is not reported and is still being read. Check it on Kite.",
                   {"level": stop, "price_read": read.facts, "quiet": read.quiet})

    def _record_target_hits(self, conn, pos: dict, targets: list, ltp: float, now: datetime, stop_hit: bool) -> None:
        """TARGET_n_HIT once per target the price is at or beyond (in order), never after the stop was hit."""
        levels = pos.get("levels") or {}
        sign = 1 if pos["side"] == "BUY" else -1
        for n, target in enumerate(targets, start=1):
            if n > pos.get("targets_hit", 0) and sign * (ltp - target) >= 0 and not stop_hit:
                pos["targets_hit"] = n
                extended = target_extension.is_extended(levels, n)
                if self._emit(conn, pos, f"TARGET_{n}_HIT", str(target), ltp, now,
                              f"{pos['tradingsymbol']} traded {ltp} — rule target {n} ({target}"
                              f"{', extended' if extended else ''}) reached.",
                              {"level": target, "plan_basis": levels.get("basis") or "RULE_LEVELS",
                               **({"extended": True} if extended else {})}):
                    pos["events_seen"].append(f"TARGET_{n}_HIT")

    @staticmethod
    def _extend_cfg() -> dict | None:
        return target_extension.load_config()

    @staticmethod
    def _trail_detail(conn, pos: dict, initial, stop) -> dict | None:
        """T-1115: the trail behind a stop that is no longer the rule stop as first set: the initial stop, the stop now
        and each TRAIL_MOVED of the leg (time, from, to, peak; an event stored before T-1115 has no previous / new stop
        and reads them from its stored current_stop). None when the stop was never trailed (the plain STOP_HIT)."""
        if _num(stop) is None or _num(initial) is None or _num(stop) == _num(initial):
            return None
        rows = conn.execute("SELECT at, type, payload FROM personal_events WHERE position_id=? AND type IN (?, ?) "
                            "ORDER BY at, rowid", (pos["id"], "TRAIL_MOVED", signal_levels.LEVELS_UPDATED)).fetchall()
        history, previous = [], _num(initial)
        for row in rows:
            payload = json.loads(row["payload"])
            if row["type"] == signal_levels.LEVELS_UPDATED and payload.get("new_stop") is None:
                continue   # T-2792: a signal update that moved only the targets is no stop move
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
            from shared.contracts import risk_config
            return risk_config.load_config()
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
        from shared.contracts import stop_check
        if not timeframe or stop_check.index_frozen(pos.get("underlying"), now):
            return None
        # T-2844 (live 5 Nov 09:15:00: "BANKNIFTY 55,381.65 touched the invalidation 55,536.32" while BANKNIFTY opened
        # near 57,100): the tick path checked on the quote STORED by an earlier pass, never re-checked for its age.
        # The quote is used only while its own price time is fresh and of today's session; else it is read again now.
        data = pos.get("underlying_quote")
        if not self._underlying_fresh(data, now):
            data = await self._underlying(client, pos.get("underlying"), now)
            pos["underlying_quote"] = data
        if not self._underlying_fresh(data, now):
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
        # T-2663 (2 Nov NTPC 322.5CE: STOP_HIT at the open instant 09:17:36, "closed a 5m bar at 315.55" = the previous
        # session's last bar, before today's first 5m bar had closed; premium 7.20 far above the stop 4.95): only a bar
        # that closed at or after the position opened can break its invalidation.
        if close is not None and not _bar_closed_since(pos.get("opened_at"), str(timeframe),
                                                       (data.get("bar_at") or {}).get(str(timeframe)), now):
            close = None
        broken = close is not None and direction * (close - level) <= 0
        return {"path": "UNDERLYING", "symbol": pos.get("underlying"), "spot": spot, "level": level,
                "timeframe": timeframe, "atr": atr, "distance": distance, "distance_atr": distance / atr,
                "bar_close": close, "broken": broken, "touched": distance <= 0 and not broken,
                "near": 0 < distance <= k * atr and not suppressed, "suppressed": suppressed}

    def _costs(self):
        return self._costs_cfg()

    def _risk_inputs(self, pos: dict, costs_cfg, day_basis: bool = False, today: str | None = None) -> dict:
        """The per-leg inputs of the daily budget (shared/contracts/daily_budget.py, review M1).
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
                    "charges_source": "Estimate: config/costs.yaml rates (zerodha.com/charges) on the leg's "
                                      "order values; not the broker contract note", **extra}
        force = stop_in_force(pos)   # T-2003: the one stop (owner plan > broker GTT > MIA rule)
        stop, source = force["stop"], force["source"]
        open_qty = abs(pos.get("quantity") or 0) or None
        avg = _num(pos.get("avg_price"))
        # owner 5 Nov 2026: since entry (risk_now), a leg whose fills were never stored has its entry charges ESTIMATED
        # from the average entry x quantity (labelled); the day basis keeps "unknown" (today's orders are not known)
        estimate = round(avg * open_qty, 2) if not day_basis and avg and open_qty else None
        paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                            _num(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                            _num(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                            exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"),
                                            estimate_value=estimate)
        if day_basis:
            # owner 5 Nov 2026 (live: top bar "4 open · risk not known" while every leg's risk_now had its risk): the
            # open risk at the stops is measured as risk_now is (since entry, estimated entry charges when no fills
            # are stored), so the day block and /risk-day sum the same per-leg figure; the day basis above stays for
            # the worst-case day (`used`)
            since = self._risk_inputs(pos, costs_cfg)
            extra["since_entry"] = {k: since[k] for k in ("avg_entry", "entry_charges", "entry_charges_basis",
                                                          "entry_charges_reason")}
        if day_basis and carried:
            avg = self._open_avg_today(pos, avg, open_qty)
        return {"status": "OPEN", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                "exchange": pos.get("exchange"), "tradingsymbol": pos.get("tradingsymbol"),
                "product": pos.get("product"), "realised_gross": realised,
                "entry_charges": paid["entry"], "partial_exit_charges": paid["partial_exit"],
                "entry_charges_basis": paid["entry_basis"],
                "entry_charges_reason": paid["reason"] if paid["entry_basis"] == "ESTIMATE" else None,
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
        closed = min(int(cd.get("quantity") or 0), int(cd.get("closed_quantity") or 0))
        carry_open = max(0, int(cd.get("quantity") or 0) - closed)
        if carry_open > open_qty:
            return round(avg - open_qty * (price - close) / open_qty, 4)
        _, open_cost = fills_basis.carry_costs(cd, closed)   # T-2810: the open carried lots at their own prices
        return round(avg - (open_cost - carry_open * close) / open_qty, 4)

    def _loss_text(self, pos: dict, stop: float | None) -> str:
        """' Loss if the stop fills now: Rs x.' from the average entry with all charges (review M1); '' when unknown.
        T-887: rupees only (no R against a personal 1R)."""
        from shared.contracts import daily_budget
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
        from shared.contracts import daily_budget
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
        cfg = stop_read.load_config()
        read = stop_read.Read() if hits.get("stop_hit") else stop_read.judge(
            pos, stop, sign, now, cfg, stop_read.opening_end(self._session_open_at(now), cfg))
        name = pos.get("display_name") or pos["tradingsymbol"]
        src = f" (your plan, from {plan['idea_source']})" if plan.get("idea_source") else " (your plan)"
        seen = pos.setdefault("events_seen", [])
        with self.repo.connect() as conn:
            for n, target in enumerate(plan.get("targets") or [], start=1):
                if n > int(hits.get("targets_hit") or 0) and not hits.get("stop_hit") and sign * (ltp - target) >= 0:
                    hits["targets_hit"] = n
                    if self._emit(conn, pos, f"TARGET_{n}_HIT", f"USER_PLAN|{target}", ltp, now,
                                  f"{name} traded {ltp} — your target {n} ({target}) reached{src}.",
                                  {"plan_basis": "USER_PLAN", "level": target}):
                        seen.append(f"TARGET_{n}_HIT")
            self._emit_doubt(conn, pos, read, stop, ltp, now)
            if not hits.get("stop_hit") and read.hit:
                hits["stop_hit"] = True
                if self._emit(conn, pos, "STOP_HIT", f"USER_PLAN|{stop}", ltp, now,
                              f"{name} traded {ltp} — at or through your stop {stop}{src}, read on {read.basis}."
                              f"{self._loss_text(pos, stop)} No SL-M on options: exit with a limit order.",
                              {"plan_basis": "USER_PLAN", "level": stop, "price_read": {"basis": read.basis, **read.facts}}):
                    seen.append("STOP_HIT")
                stop_read.clear(pos)
            self._save(conn, pos, now)

    def _time_check(self, pos: dict, now: datetime) -> None:
        """T-400 H6 / H7 (D-001): PLAN_EXIT_NEAR (ACTION) time_stop.minutes_before the plan exit and PLAN_EXIT_REACHED
        (CRITICAL) at the plan exit while the leg is open, once each per leg. Times from early_exit.yaml (plan exit,
        policy) and broker_rules.yaml (Zerodha MIS square-off, MIS only). Unknown times never fire."""
        if pos.get("status") != "OPEN" or not pos.get("quantity"):
            return
        facts = self._time_facts(pos, now)
        # T-2100: a carried plan (NRML / CNC, expiry after today) has no rule plan exit (time_facts.plan_exit_applies,
        # option_facts.plan_exit_rule): minutes_to_plan_exit is None, so only the owner's own exit time can fire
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
                    + (f" ({rupees(charge['rupees_per_order'])} + {charge['gst_pct']:g} % GST per order)."
                       if _num(charge.get("rupees_per_order")) is not None and _num(charge.get("gst_pct")) is not None
                       else "."))
        elif facts.get("mis_applies") is False:
            tail = f" {pos.get('product')}: not auto squared off; overnight carry (the rules are intraday only by default)."   # D-001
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
            from shared.contracts import option_facts
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_facts.load_config()
            cfg = PersonalTracker._tf_cfg
            expiry = None
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            facts = option_facts.time_facts(expiry=expiry, now=now, cfg=cfg, product=pos.get("product"),
                                            **self._greek_inputs(pos))
            facts["minutes_before"] = (cfg.get("time_stop") or {}).get("minutes_before")
            return facts
        except Exception:  # noqa: BLE001 - unknown times never raise an alert
            return {}

    def _profit_steps(self, pos: dict, costs_cfg, now: datetime) -> dict | None:
        """T-2101: the premium (exact) and the approximate underlying spot at which one lot reaches T1-T3 and the
        option_guide.yaml rupee steps (option_facts.profit_steps, the one builder). None when it cannot be built."""
        try:
            from shared.contracts import option_facts
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_facts.load_config()
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            g = self._greek_inputs(pos)
            return option_facts.profit_steps(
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

    def _position_added(self, pos: dict, old_qty: float, now: datetime) -> None:
        """T-400 H5: quantity raised on an open leg (INFO fact, once per new quantity).
        T-2844 (live 5 Nov 11:03 NIFTY 24500 CE: "Added 1 lot at 125.48 ... Open risk now ₹3,923.60"; the add filled at
        239.85 and the open risk at the stop was ₹11,358.76): the positions read showed the new quantity before the
        trade journal held the add's fill, so the average was Kite's net average (102.66, blended over the lots sold
        today) and the add price was worked back from two different averages. The fact now waits until the leg is on
        the fills basis (``add_pending``), its price is the add's own fills and its open risk is risk_now's figure."""
        new_qty = abs(pos.get("quantity") or 0)
        pending = pos.get("add_pending") or {}
        base = int(pending.get("from_qty") or 0) or int(old_qty or 0)
        if not base or new_qty <= base:
            pos.pop("add_pending", None)
            return
        if pos.get("avg_basis") != fills_basis.BASIS:
            pos["add_pending"] = {"from_qty": base}   # the add's fills are not read yet
            return
        pos.pop("add_pending", None)
        lot = _num(pos.get("lot_size")) or 1.0
        added = new_qty - base
        price = add_price(pos.get("fill_list"), pos.get("side"), added)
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
        costs = self._costs()
        open_risk = self._risk_now(pos, self._risk_inputs(pos, costs), costs)["risk_at_stop"]
        with self.repo.connect() as conn:
            self._emit(conn, pos, "POSITION_ADDED", str(int(new_qty)), price, now, text,
                       {"add_price": price, "added_quantity": added, "open_risk_at_stop": open_risk,
                        "stop_in_force": stop})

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
                       close_kind=NOT_IN_ACCOUNT, realised=None, unrealised=0.0, pnl=None, leg_pnl=None,
                       pnl_basis="UNKNOWN_NO_FILLS", fill_list=None)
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
        and its shared kite_limiter. Chosen over the Tracker polling the server's /kite/status for connectedSince,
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
        weekend day, and a logged-out night retried every 15 min. Now (shared.session's quiet rule):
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
                    await self.record_day_best(now)   # T-993: the day's best point, each in-session pass
                    self.pullback.tick(now)           # owner 7 Nov: the pullback read, on its own task, never waits
                else:
                    await self.offhours_pass(now, requested)
                await self.match_ideas(now)   # T-2512: new legs at once, past legs once (the backfill)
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
        live_net = self._day_net(records, priced, today, now)
        day["day_net"] = self._served_day_net(live_net, today, now)
        day["kite_book"] = self._kite_book(live_net, priced, today, now)
        day["view"] = self._view_day(priced, today, now)
        day.update(self._keep_gains(day["day_net"], records, now))
        # T-2764: each open leg's expected change at the GIFT NIFTY implied open (market-data's ONE estimate; RESEARCH)
        expected = self._at_open(items, now, {p["id"]: ((p.get("levels") or {}).get("inputs") or {}).get("implied_vol")
                                              for p in open_now}) if status != "closed" else None
        return {"as_of": _iso(now), "source": SOURCE, "items": items, "sync": dict(self.state), "filter": status,
                "superseded": superseded, "at_open": expected,
                "day": day, "quote": self.quote_state(now),
                "label": "Your positions (personal trades) — rule levels, decision support only, no orders placed"}

    _at_open_reader = None    # T-2764: market-data's GIFT NIFTY estimate reader (one per process, cached 60 s)
    _at_open_spots = None     # market-data's off-market underlying prices (at_open.SpotReader, cached 60 s)

    def _at_open(self, items: list[dict], now: datetime, vols: dict) -> dict | None:
        """T-2764: the expected-open block and each open leg's ``at_open`` (trades.at_open); None when it cannot be built
        (information only: a failure never fails the positions read)."""
        try:
            from trades import at_open
            if PersonalTracker._at_open_reader is None:
                PersonalTracker._at_open_reader = at_open.EstimateReader()
                PersonalTracker._at_open_spots = at_open.SpotReader()
            estimate = PersonalTracker._at_open_reader.get()
            # off-market the collector has no underlying LTP: market-data's last close / last price stands in (labelled)
            wanted = at_open.needed_spots(items)
            spots = PersonalTracker._at_open_spots.get(wanted) if wanted else {}
            # owner 5 Nov 2026: the underlying level at each level of the Targets & stop table (same inputs)
            at_open.attach_underlying_at(items, now, vols, spots)
            block = at_open.attach(items, estimate, now, vols, spots)
            # T-3217: the GIFT NIFTY read of the next open per leg (with / against), its held-back record and time
            from trades import gift_read
            block["gift_read"] = gift_read.attach(items, estimate, now)
            return block
        except Exception:  # noqa: BLE001 - logged; the rows stay without the line
            log.warning("at_open_failed", exc_info=True)
            return None

    async def shared_positions(self, status: str = "open") -> bytes:
        """T-2258: ``positions(status)`` as JSON bytes for the other MIA services' reads: built at most once per
        ``positions_shared_seconds`` per filter, and readers arriving while it is built wait for that one build. The
        body is exactly the per-request one of its build time (its as_of says when); browser reads never come here."""
        window = self.cfg.positions_shared_seconds
        kept = self._shared_positions.get(status)
        if kept is not None and self._monotonic() - kept[0] < window:
            return kept[1]
        running = self._shared_builds.get(status)
        if running is None or running.done() or running.get_loop() is not asyncio.get_running_loop():
            running = self._shared_builds[status] = asyncio.ensure_future(self._build_shared(status))
        return await asyncio.shield(running)

    async def _build_shared(self, status: str) -> bytes:
        started = self._monotonic()
        body = await asyncio.to_thread(self.positions, None, status)
        raw = json_bytes(body)
        self._shared_positions[status] = (started, raw)
        return raw

    def _at_price(self, pos: dict, now: datetime) -> tuple[dict, dict]:
        """An OPEN leg re-marked at THE price every row shows (position_price, T-1327) and that price block."""
        price = self.position_price(pos, now)
        un = self._unrealised(pos, price["ltp"]) if price["ltp"] is not None else None
        if price["ltp"] is not None and price["ltp"] != pos.get("ltp"):
            # a leg without stored fills has no fills-basis P&L but its contract estimate is at this price too
            pos = {**pos, "ltp": price["ltp"], **({"unrealised": un, "pnl": un} if un is not None else {})}
        return pos, price

    def _day_net(self, records: list[dict], priced: list[tuple[dict, dict]], today: str, now: datetime) -> dict:
        """T-2113: THE day net (fills_basis.day_net, DAY_NET_V2) with its source and as-of time; every screen reads
        this block. Headline = Kite positions P&L: every leg closed today or open now adds its gross_since_entry (the
        contract's realised + open P&L at the row price, from the leg's own entry), minus today's charges (closed legs:
        charges_today; open legs: the charges of today's executed orders; an open record of an earlier session not
        carried into today: none). The M2M move (pnl_today: a carried lot from the previous close) is reported apart
        in ``m2m``; an open record not carried into today adds only its open P&L there. The figure is as
        current as its oldest price; in the session a price or a positions read older than the quote age is STALE;
        before the first positions read of the IST day there is no figure for that day (never yesterday's legs)."""
        costs_cfg = self._costs_cfg()
        legs = []
        for r in records:
            if r.get("status") != "CLOSED":
                continue
            c = self._contract(r, costs_cfg, self._carried_on(r, today))
            legs.append({"name": r.get("display_name") or r.get("tradingsymbol"), "status": "CLOSED",
                         "book_gross": c["book_gross"], "book_reason": c["gross_since_entry_reason"],
                         "realised_today": c["pnl_today"], "unrealised_today": 0.0, "reason": c["pnl_today_reason"],
                         "charges_today": c["charges_today"], "charges_reason": c["charges_today_reason"]})
        for pos, _ in priced:
            tf = self._today(pos, today)
            # V2 (owner 29 Oct): the headline is the leg's P&L from its own entry (Kite positions P&L), T-3177: on Kite's book
            since = self._contract(pos, costs_cfg, self._carried_on(pos, today))
            of_today = self._session_day(pos) == today or self._carried_on(pos, today)
            paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                                _num(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                                _num(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                                exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))
            charges = (None if paid["entry"] is None or paid["partial_exit"] is None
                       else round(paid["entry"] + paid["partial_exit"], 2)) if of_today else 0.0
            legs.append({"name": pos.get("display_name") or pos.get("tradingsymbol"), "status": "OPEN",
                         "book_gross": since["book_gross"], "open_pnl": since["open_pnl"],
                         "book_reason": since["gross_since_entry_reason"],
                         "realised_today": tf["realised_today"] if of_today else 0.0,
                         "unrealised_today": tf["unrealised_today"], "reason": tf["pnl_today_reason"],
                         "charges_today": charges, "charges_reason": paid["reason"]})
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
        elif market in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY"):
            # T-2791 (5 Nov: "Closed · 4 Nov · last price 02:56"): the label is the closed session only; the prices'
            # basis is that session's close, and their time is said for what it is ("read 02:56" for a REST snapshot,
            # "traded 15:29" for a stream tick), in the tooltip only (owner 5 Nov: a card shows a time only when stale)
            closed = price_session(now, today, self.cfg)   # T-2854: before the open, the previous session's close
            out.update(stale=False, state="MARKET_CLOSED", label=_closed_words(closed), **self._price_words(priced, closed))
        else:
            out.update(stale=False, state="SESSION_UNKNOWN", label=f"market session unknown ({market})")
        if out["legs"] == 0 and out["value"] is not None:
            out["label"] = f"no trades today · {out['label']}"   # ₹0 is the day, said as such (never "not available")
        return out

    @staticmethod
    def _price_words(priced: list[tuple[dict, dict]], session: str) -> dict:
        """T-2791: the off-market prices' basis ("Fri 6 Nov close") and what their time is ("read Sat 01:32")."""
        oldest = min(((_parse(p.get("price_at")), p.get("source")) for _, p in priced if p.get("price_at")),
                     default=(None, None), key=lambda t: t[0])
        return {"price_basis": session_close_words(session),
                "price_time": price_time_words(session, *oldest) if priced else None}

    def _view_day(self, priced: list[tuple[dict, dict]], today: str, now: datetime) -> dict:
        """T-3177 (owner 7 Nov: "Trades · Today" over Friday's figures): the session the page's figures belong to
        (price_session: shared.session), its words for the header, and off-market where the prices come from. The
        tracker's calendar says it; a screen never works it out from a clock of its own."""
        session = price_session(now, today, self.cfg)
        day = date.fromisoformat(session)
        open_, _ = market_open(now, self.cfg)
        return {"session": session, "is_today": session == today, "words": f"{day:%a} {day.day} {day:%b}",
                **({} if open_ else self._price_words(priced, session))}

    def _kite_book(self, live: dict, priced: list[tuple[dict, dict]], today: str, now: datetime) -> dict:
        """T-3177: what Kite's positions book should total on the last read's broker day (``_read_day``, kept by
        ``_apply``), for the check against Kite: on Friday night that is Friday's sales + open lots; once Kite's read shows
        the reset the next session's (no sales yet). ``live``: the day net of ``today``, used when the book is on it."""
        book_day = self.state.get("book_day") or session_day(now, self.cfg)
        net = live
        if book_day != today:
            with self.repo.connect() as conn:
                net = self._day_net(self._records_today(conn, book_day), priced, book_day, now)
        return {"session": book_day, "gross": net.get("gross"), "booked": net.get("closed_gross"),
                "open": net.get("open_gross"), "reason": net.get("reason")}

    def _served_day_net(self, live: dict, today: str, now: datetime) -> dict:
        """T-2113 (live 29 Oct 03:20, 776ac4f2: "My day, net: Not available" on every screen): off-market the day net
        is the one the LAST SESSION closed with, labelled "Closed · <date>". The session comes from shared.session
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
            if kept.get("version") != fills_basis.DAY_NET_VERSION:   # a row kept before V2 stays as it was, said so
                words = f"{words} · older basis: move from the previous close"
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
        self.note_day_net(net, now, close=True)   # T-993: the session's close and the amount given back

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
        if PersonalTracker._adv_limits is None:
            PersonalTracker._adv_limits = advisory_limits()
        adv = PersonalTracker._adv_limits
        per_day = adv.get("trades_per_day")
        by_day = self._history_by_day(costs_cfg)
        history = entries_history(by_day, per_day) if per_day and by_day is not None else None
        out["entries_advisory"] = entries_advisory(out.get("entries_today"), per_day, history,
                                                   bool(adv.get("guardrails_enabled")))
        return out

    def _keep_gains(self, day_net: dict, records: list[dict], now: datetime) -> dict:
        """T-993 (owner 17 Oct; T-981): the keep-the-gains facts served with the day summary, all about his own trades
        and advisory only (D-006): ``kept_today`` (the session's recorded best point of THE day net, the share of it in
        hand now, trades opened since), ``after_exit`` (the last exit today and his re-entry record on the same
        underlying, for the Desk's after-exit card) and ``gave_back_sessions`` (best, close and given back per session,
        for Trades > History > Performance). ``now`` is the read's clock; the session comes from shared.session."""
        if PersonalTracker._adv_limits is None:
            PersonalTracker._adv_limits = advisory_limits()
        adv = PersonalTracker._adv_limits
        current = session_day(now, self.cfg)
        session = day_net.get("date") or current
        by_day = self._history_by_day(self._costs_cfg())
        window, lookback = adv.get("after_exit_minutes"), adv.get("reentry_lookback_days")
        with self.repo.connect() as conn:
            row = keep_gains.best_row(conn, session)
            # only a session whose prices can still move is "still running": off-market (a weekend read belongs to the
            # last session) that session is finished and its close is listed
            sessions = keep_gains.gave_back_sessions(conn, current if positions_final_at(now, self.cfg) is None else None)
        record = (keep_gains.reentry_record(by_day, date.fromisoformat(current), window, int(lookback))
                  if by_day is not None and window and lookback else None)
        today_legs = None if by_day is None else by_day.get(session, [])
        kept = keep_gains.kept_today(row, day_net, today_legs)
        # T-2691: the advisory lines Trades shows (only while the owner's advisory warnings are on, guardrails.yaml)
        lines = (keep_gains.advisories(kept, today_legs, adv.get("giveback_advisory_pct"),
                                       adv.get("cooldown_after_loss_minutes"))
                 if adv.get("guardrails_enabled") else [])
        return {"kept_today": kept, "after_exit": keep_gains.after_exit(records, now, window, record),
                "gave_back_sessions": sessions, "keep_advisories": lines}

    def note_day_net(self, day_net: dict, now: datetime, close: bool = False) -> dict | None:
        """T-993: record the session's running best of THE day net (keep_gains.record_best). In the session only a LIVE
        figure of the current session (shared.session) counts; ``close`` = the read after the close, whose figure is the
        session's close. A kept (earlier session's) or unknown figure is never recorded."""
        session = session_day(now, self.cfg)
        value = _num(day_net.get("value"))
        if value is None or day_net.get("kept") or day_net.get("date") != session:
            return None
        if not close and day_net.get("state") != "LIVE":
            return None
        with self.repo.connect() as conn:
            return keep_gains.record_best(conn, session, value, now, close=close)

    async def record_day_best(self, now: datetime) -> dict | None:
        """T-993: one worker pass's best-point sample, from the shared positions build (the day net other services
        read; no second build of the day net)."""
        if not market_open(now, self.cfg)[0]:
            return None
        body = json.loads(await self.shared_positions("open"))
        return self.note_day_net((body.get("day") or {}).get("day_net") or {}, now)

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
            from option_charges import load_costs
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
                # T-2389: SOLD_FROM_HOLDINGS = shares sold from the account's holdings (entry = the holding's average)
                "close_kind": close_kind_of(pos), "holding": pos.get("holding"),
                "holding_reason": pos.get("holding_reason"),
                "levels": {"status": levels.get("status"), "stop": levels.get("stop"), "targets": levels.get("targets") or [],
                           "trailing_stop": pos.get("current_stop") if pos.get("current_stop") != levels.get("stop") else None,
                           "current_stop": pos.get("current_stop"),
                           "underlying_invalidation": levels.get("underlying_invalidation"),
                           "method": levels.get("method"), "label": levels.get("label"),
                           "config_version": levels.get("config_version"), "reasons": levels.get("reasons") or [],
                           # T-2792: where the levels come from now ("from the 10:42 signal", "set at entry; ...")
                           "source": pos.get("levels_source"),
                           # owner 5 Nov 2026: the targets from extended.from_n on are the rule's extension
                           "extended": levels.get("extended")},
                # T-1322: MIA's entry checks (e.g. risk_reward FAIL) for the weak-entry chip and the evening review
                # T-1522: reward_risk on the gate's basis (rr_used names the target), from the one helper
                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "reward_risk": risk.get("reward_risk"),
                         "rr_used": risk.get("rr_used"),
                         "checks": [dict(c) for c in risk.get("checks") or [] if isinstance(c, dict)]},
                # owner 5 Nov 2026: `price` is what traded when the event fired; `level` is the level the event is
                # about (the target reached, the stop moved TO, the stop hit), as the levels were at that moment
                "events": [{"type": e["event_type"], "at": e["event_timestamp"], "price": e["price"],
                            "traded": e["price"], "level": event_level(e),
                            "message": e["message"], "latency_seconds": e.get("latency_seconds"),
                            "summary": e.get("summary"),   # T-2792: "Targets updated 10:45 · T2 627.90 → 640.10"
                            "retired": e["event_type"] in retired,
                            "retired_label": "retired rule" if e["event_type"] in retired else None,
                            # T-2794: the opened event says the entry the page uses (the average now), labelled
                            **(opened_event_view(e, {"avg_price": entry, "side": pos.get("side"),
                                                     "quantity": pos.get("quantity")})
                               if e["event_type"] == OPENED else {})}
                           for retired in (retired_event_types(),) for e in self.events_for(pos["id"])],
                "carry_outcomes": self.carry_outcomes_for(pos["id"]),
                "idea_link": self.idea_link_for(pos["id"])}
        view["user_plan"] = pos.get("user_plan")
        # owner 5 Nov 2026: the levels reached so far (with time and traded price) for the Targets & stop table
        view["level_hits"] = recorded_hits(view["events"])
        view["level_sources"] = level_sources(pos)   # T-1311: one level source, MIA vs yours (T-1529: closed legs too)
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
                        (None if quote.get("ltp") is not None else "data collector quote has not been captured"))
        # R-083: ONE verdict (HOLD / BOOK / EXIT) from the technical stop, trail and targets only; the clients
        # render it. Sizing (risk at the rule stop, facts only, T-887) is separate information, never a stop.
        view["verdict"] = verdict_for({**view, "levels": view["levels"]}) if is_open else None
        view["sizing"] = sizing_for(view) if is_open else None
        view["state_line"] = position_state.state_line({**pos, **{k: view[k] for k in ("unrealised", "realised") if k in view}}) if is_open else None   # T-3194
        if view["verdict"] is not None:
            at = (now or datetime.now(timezone.utc)).astimezone(IST)
            bounds = session_bounds(self.cfg, at.date())
            if PersonalTracker._adv_limits is None:
                PersonalTracker._adv_limits = advisory_limits()
            after_close = bounds is None or at.time() > bounds[1]
            broken = advisory_rules(pos, view["sizing"], PersonalTracker._adv_limits,
                                    entries_today=int(entries_today) if entries_today is not None else None,
                                    after_close=after_close)
            view["verdict"] = {**view["verdict"], "rules_broken": broken, "facts": position_facts(pos, after_close),
                               "rules_basis": "advisory rules: they never block and never change the action"}   # D-006
            if broken and view["verdict"]["reason"] == "WITHIN_RULES":
                view["verdict"]["reason"] = "RULES_BROKEN_ADVISORY"
        costs_cfg = self._costs()
        # T-539: risk_inputs feed the daily budget (Tracker day block and Orchestrator /risk-day): TODAY's basis.
        # risk_now (the position's own risk and R) stays on the since-entry basis.
        view["risk_inputs"] = self._risk_inputs(pos, costs_cfg, day_basis=True)
        view["risk_now"] = self._risk_now(pos, self._risk_inputs(pos, costs_cfg), costs_cfg) if is_open else None
        if is_open:
            # T-2844 (live 5 Nov NIFTY 24500 CE after an add: risk.rupees_to_stop 9,555 = the ideas service's figure at
            # ENTRY for 390 at 79.75 to 55.25, beside risk_now 11,358.76): an open leg says ONE open risk, risk_now's
            # (average entry of the quantity held, fills FIFO, to the stop in force); the entry figure is kept by name
            view["risk"] = {**view["risk"], "rupees_to_stop": view["risk_now"]["risk_at_stop"],
                            "rupees_to_stop_basis": "RISK_NOW", "rupees_to_stop_at_entry": risk.get("rupees_to_stop")}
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
                self.trade_idea(pos["id"]))   # T-2929: the owner's link, else the recorded idea match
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
                                  limits=PersonalTracker._adv_limits, slip=slip,
                                  idea_entry=(idea_link or {}).get("idea_entry"))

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
        count, from the same fills the leg figures are built from. Older records have none: null + reason.
        T-2804: the reason in plain words, and a leg bought in an earlier session says why its entry fill cannot be
        listed: Kite's GET /trades is "all executed trades for the day" (https://kite.trade/docs/connect/v3/orders/,
        retrieved 2026-11-05), so its entry is Kite's average price, labelled an estimate.
        T-2809: a carried leg lists its own entry fills from the server's stored fills (rows with ``carried`` and their
        ``session``); only when the store does not hold them is the entry the estimate, said with the store's reason."""
        rows = pos.get("fill_list")
        carried = bool(pos.get("carried")) or bool(pos.get("carried_into"))
        earlier = FILLS_EARLIER_SESSION + (f" ({pos['carry_entries_reason']})" if pos.get("carry_entries_reason")
                                           else "")
        if not isinstance(rows, list):
            reason = (FILLS_NOT_KEPT if pos.get("status") != "OPEN" else
                      earlier if carried else FILLS_NOT_READ_YET)
            return {"fills": None, "fill_count": None, "fills_reason": reason}
        if carried and not rows and pos.get("status") == "OPEN":
            return {"fills": None, "fill_count": 0, "fills_reason": earlier}
        return {"fills": [{**{k: f.get(k) for k in ("time", "side", "qty", "price", "trade_id", "order_id", "effect")},
                           **({"session": f.get("session"), "carried": True} if f.get("carried") else {})}
                          for f in rows], "fill_count": len(rows), "fills_reason": None,
                "fills_basis": "KITE_FILLS_TRADE_JOURNAL"}

    @staticmethod
    def _square_off_charge_cfg() -> dict | None:
        """zerodha.auto_square_off_charge from config/broker_rules.yaml (verified from Zerodha support, dated there)."""
        try:
            from shared.contracts import option_facts
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_facts.load_config()
            return ((PersonalTracker._tf_cfg.get("broker_rules") or {}).get("zerodha") or {}).get("auto_square_off_charge")
        except Exception:  # noqa: BLE001 - unknown stays unknown
            return None

    def _risk_now(self, pos: dict, inputs: dict, costs_cfg) -> dict:
        """Design 9.2 for an open leg: risk at the current stop (from the average entry, all charges and the exit
        slippage, review M1) in rupees (T-887: no R against a personal 1R), the trade's own R-multiple now and the stop
        used. Unknown -> null + reason."""
        from shared.contracts import daily_budget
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
        self._shared_positions.clear()   # T-2258: a plan the user just set is in the next service read
        return {"id": position_id, "user_plan": pos["user_plan"]}

    def closed_trades(self, start: date, end: date, view: str = "full") -> dict:
        """The closed legs of [start, end] (IST exit day). ``view="list"`` (T-2241, the Trades page) sends each leg's
        list facts only (``list_item``) with its ``rev``; the whole leg (execution, fills, full review, levels, charge
        parts) is the per-trade read ``closed_trade``. The default stays the whole leg for the server-side readers."""
        body = self._closed_trades(start, end)
        if view == "list":
            body["check_labels"] = check_labels(body["items"])
            body["items"] = [list_item(i) for i in body["items"]]
            body["view"] = "list"
        return body

    def _closed_marker(self) -> tuple:
        """T-2241: a cheap change marker of everything the closed-trades read is built from (closed positions, their
        versioned advice, events, idea links and the recorded orders): row counts and newest rowid / stamp, a few
        indexed aggregates. Any write to those stores moves it, so a kept answer is never served stale."""
        self.initialize()
        queries = ("SELECT COUNT(*), MAX(updated_at) FROM personal_positions WHERE status='CLOSED'",
                   "SELECT COUNT(*), MAX(rowid) FROM personal_trade_advice",
                   "SELECT COUNT(*), MAX(rowid) FROM personal_events",
                   "SELECT COUNT(*), MAX(rowid) FROM personal_idea_link_events",
                   "SELECT COUNT(*), MAX(rowid) FROM broker_orders",
                   "SELECT COUNT(*), MAX(rowid) FROM broker_order_events")
        out = []
        with self.repo.connect() as conn:
            for q in queries:
                try:
                    out.append(tuple(conn.execute(q).fetchone()))
                except sqlite3.OperationalError:   # a table not made yet (before its migration): no rows
                    out.append(())
        return tuple(out)

    def closed_trades_wire(self, start: date, end: date, view: str = "full") -> tuple[bytes, str]:
        """T-2241: ``closed_trades`` as (bytes, ETag), kept per (days, view) while the store's change marker is the
        same, so an unchanged re-read neither rebuilds the answer nor re-serialises it."""
        key = (start, end, view)
        marker = self._closed_marker()
        kept = self._closed_wire.get(key)
        if kept is not None and kept[0] == marker:
            return kept[1], kept[2]
        raw, etag = wire_of(self.closed_trades(start, end, view), f"trades-{view}")
        if len(self._closed_wire) >= 16:
            self._closed_wire.clear()
        self._closed_wire[key] = (marker, raw, etag)
        return raw, etag

    def closed_trade(self, position_id: str) -> dict | None:
        """T-2241: ONE closed leg exactly as the full closed-trades read builds it (execution facts included), with its
        ``rev``; None when no closed record has this id."""
        self.initialize()
        costs_cfg = self._costs_cfg()
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_positions WHERE id=? AND status='CLOSED'",
                               (position_id,)).fetchone()
            if row is None:
                return None
            pos = trade_advice.hydrate(conn, [json.loads(row["payload"])])[0]
        item = self._closed_view(pos, costs_cfg, None)
        from trades import order_history
        with self.repo.connect() as conn:
            orders = order_history.load_orders(conn, {item["tradingsymbol"]})
        item["execution"] = order_history.execution(item, orders, order_history.thin_lots_limit())
        item["rev"] = leg_rev(item)
        return {"source": SOURCE, "view": "detail", "item": item,
                "costs_config_version": (costs_cfg or {}).get("config_version")}

    def _closed_trades(self, start: date, end: date) -> dict:
        self.initialize()
        costs_cfg = self._costs_cfg()
        costs_for = None
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions WHERE status='CLOSED'").fetchall()
        records = [json.loads(r["payload"]) for r in rows]
        # T-405 (legacy rows written before the fix and not yet repaired, T-407): an earlier session's record closed
        # with no fills on the day a carried leg record of that day exists is the same position; listing both counted
        # it twice. It is left out exactly as in the positions view (_superseded_carry_close).
        carried_by_day: dict[str, set] = {}
        for pos in records:
            if pos.get("carried"):
                carried_by_day.setdefault(self._session_day(pos), set()).add(pos.get("position_key"))
        # T-2683: only the range's legs are hydrated and looked up (the carried set above needs payload keys only)
        in_range = [(pos, closed) for pos in records
                    if start <= (closed := _parse(pos["closed_at"]).astimezone(IST).date()) <= end]
        with self.repo.connect() as conn:
            trade_advice.hydrate(conn, [pos for pos, _ in in_range])
        lookups = self._closed_lookups([pos["id"] for pos, _ in in_range])
        items, superseded = [], []
        for pos, closed in in_range:
            day = closed.isoformat()
            if _superseded_carry_close(pos, day, carried_by_day.get(day, set())):
                superseded.append(pos["id"])
                continue
            items.append(self._closed_view(pos, costs_cfg, costs_for, lookups))
        items.sort(key=lambda i: i["exit_at"])
        # T-977: execution facts of each leg from the recorded orders (read only) and the period's exit-wait pattern
        from trades import order_history
        with self.repo.connect() as conn:
            orders = order_history.load_orders(conn, {i["tradingsymbol"] for i in items})
        thin_limit = order_history.thin_lots_limit()
        for item in items:
            item["execution"] = order_history.execution(item, orders, thin_limit)
            item["rev"] = leg_rev(item)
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
                                "Outcome NO_STOP_RECORDED: no stop was recorded for the leg (the rule levels "
                                "were unavailable or the leg opened and closed between two reads), so R is unknown."]}

    def _closed_view(self, pos: dict, costs_cfg, costs_for, lookups: dict | None = None) -> dict:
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
        pre = lookups if lookups is not None else self._closed_lookups([pos["id"]])
        types = [e["event_type"] for e in pre["events"].get(pos["id"], [])]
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
                # T-2928: the idea the leg came from (the owner's link, else its recorded match), kept after close
                "idea_link": (idea := self._idea_of(pre["links"].get(pos["id"]), pre["matches"].get(pos["id"]))),
                "exit_slip": slip, "review": self.rule_review(pos, types, slip, idea),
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
                "carried": carried, "close_kind": close_kind_of(pos), "holding": pos.get("holding"),   # T-2389
                "exit_source": src["source"], "exit_source_reason": src["reason"],
                "exit_source_basis": src.get("basis"),
                # T-539 / T-620: the contract (pnl_today = the leg's P&L on its exit day, carried quantity from the
                # previous close; charges_today / net_today on that day) incl. square_off_charge
                **contract,
                **self._fills_view(pos)}


# T-2241 (live 29 Oct: the 30-day closed-trades read was 1.14 MB / 87 KB gzip for 140 legs, re-read every 30 s in
# session; execution facts alone 430 KB): the Trades list reads `view=list` = these list facts of each leg (the row,
# its chips, the closed summary, the KPIs' rule counts, the contract quick view and Performance's R buckets and rule
# adherence, core/web/components/personal), the review as its verdict and checks' id / status (each check's label once,
# in the body's `check_labels`). Everything else (execution, fills, the review's details and lesson, levels at entry,
# charges and their parts, today's contract, every basis text, events) is in the per-trade read
# GET /api/trades/personal/closed/{id}. `rev` = the hash of the whole leg: the web re-reads a trade's file only when it
# changed. Acceptance: 140 legs <= 15 KB gzip.
LIST_FIELDS = (
    "id", "source", "tradingsymbol", "name", "kind", "underlying", "side", "product", "entry_at", "exit_at",
    "option_type", "expiry", "strike", "exchange", "carried", "close_kind", "r_multiple", "r_net", "stop", "stop_source",
    "gross_since_entry", "gross_since_entry_reason", "net_since_entry", "net_since_entry_reason",
    "charges_since_entry_reason", "rev")
LIST_CHECK_KEYS = ("id", "status")


def check_labels(items: list[dict]) -> dict[str, str]:
    """T-2241: each review check's label from the first leg (exit order) that has it: what Performance's rule adherence
    names a check by (it keeps the first label per check)."""
    out: dict[str, str] = {}
    for item in items:
        for c in ((item.get("review") or {}).get("checks") or []) if isinstance(item.get("review"), dict) else []:
            if isinstance(c, dict) and c.get("id") and c.get("label") is not None:
                out.setdefault(str(c["id"]), c["label"])
    return out


def leg_rev(item: dict) -> str:
    """T-2241: a short hash of the whole closed-leg view (sorted keys), the same in the list and the per-trade read."""
    return sha256(json.dumps(item, sort_keys=True, default=str).encode()).hexdigest()[:12]


def list_item(item: dict) -> dict:
    """T-2241: one closed leg's list facts (LIST_FIELDS) with the review cut to its verdict and checks' id / status."""
    out = {k: item.get(k) for k in LIST_FIELDS}
    review = item.get("review")
    if isinstance(review, dict):
        out["review"] = {"verdict": review.get("verdict"),
                         "checks": [{k: c.get(k) for k in LIST_CHECK_KEYS} for c in review.get("checks") or []
                                    if isinstance(c, dict)]}
    else:
        out["review"] = review
    out["view"] = "list"
    return out


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison: any listed tag (or *) equal to ``etag`` ignoring the W/ prefix."""
    if not if_none_match:
        return False
    want = etag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == want for t in if_none_match.split(","))


def wire_of(body: dict, name: str) -> tuple[bytes, str]:
    """T-2241: the body's bytes and its strong ETag over them."""
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()
    return raw, f'"{name}-{sha256(raw).hexdigest()[:24]}"'


def conditional_wire(request: Request, raw: bytes, etag: str) -> Response:
    """T-2241: the bytes with their ETag, or 304 with no body when If-None-Match names it (an unchanged closed-trades
    list re-read every 30 s in session then costs ~200 bytes instead of the whole list).
    ``Cache-Control: no-cache``: the browser may keep it but must ask again each time."""
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)


def conditional_json(request: Request, body: dict, name: str) -> Response:
    return conditional_wire(request, *wire_of(body, name))


def json_bytes(body: dict) -> bytes:
    """T-2258: the exact bytes FastAPI sends for a dict answer (jsonable_encoder + JSONResponse), so a kept answer is
    byte-for-byte the one a per-request build sends."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    return JSONResponse(jsonable_encoder(body)).body


SHARED_CALLERS_EXCLUDED = frozenset({"browser", "web-server", "other"})


def service_reader(request: Request) -> bool:
    """T-2258: another MIA service's read (a Python HTTP client or an explicit X-MarketMind-Caller tag), by the one
    caller rule of the request log (shared.observability.client.caller_class)."""
    from shared.observability.client import caller_class
    return caller_class(request.headers.get("x-marketmind-caller"),
                        request.headers.get("user-agent")) not in SHARED_CALLERS_EXCLUDED


def personal_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/personal/positions")
    async def personal_positions(request: Request, status: str = Query(default="open", pattern="^(open|closed|all)$"),
                                 open_only: bool = False) -> Any:
        """``status=open`` (default, T-253: live views show open positions only) | closed | all, or
        ``open_only=true`` (= status=open). The ``day`` block is the single source of the day's numbers.
        T-2258: other services' reads share one build per ``PERSONAL_POSITIONS_SHARED_SECONDS``; a browser read is
        built for it."""
        status = "open" if open_only else status
        if tracker.cfg.positions_shared_seconds > 0 and service_reader(request):
            return Response(content=await tracker.shared_positions(status), media_type="application/json")
        return await asyncio.to_thread(tracker.positions, None, status)

    @router.get("/api/trades/personal/prices")
    async def personal_prices() -> dict[str, Any]:
        """Open positions' live price (Kite stream) or the delayed REST snapshot, its age, P&L at that price and the
        alert sequence. Small and cheap: the UI reads it every second while a position is open (8 Oct 2026)."""
        return await asyncio.to_thread(tracker.live_prices)

    @router.get("/api/trades/personal/day")
    async def personal_day() -> dict[str, Any]:
        """The one day summary (trades = completed legs, realised, unrealised, total, entries vs limit)."""
        body = await asyncio.to_thread(tracker.positions, None, "open")
        return {"as_of": body["as_of"], "source": SOURCE, **body["day"]}

    @router.get("/api/trades/personal/closed")
    async def personal_trades(request: Request, from_: date = Query(alias="from"), to: date = Query(),
                              view: str = Query(default="full", pattern="^(full|list)$")) -> Response:
        """Closed legs of the range; ``view=list`` (T-2241, the Trades page) = each leg's list facts only, the whole
        leg is GET /api/trades/personal/closed/{id}. ETag / 304 on both."""
        if to < from_:
            raise HTTPException(422, "'to' is before 'from'")
        raw, etag = await asyncio.to_thread(tracker.closed_trades_wire, from_, to, view)
        return conditional_wire(request, raw, etag)

    @router.get("/api/trades/personal/closed/{position_id}")
    async def personal_trade(request: Request, position_id: str) -> Response:
        """T-2241: one closed leg's whole file (execution facts, fills, full review, levels at entry, charge parts)."""
        body = await asyncio.to_thread(tracker.closed_trade, position_id)
        if body is None:
            raise HTTPException(404, "closed trade not found")
        return conditional_json(request, body, "trade")

    @router.post("/api/trades/personal/positions/{position_id}/plan")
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

    @router.post("/api/trades/personal/positions/{position_id}/idea-link")
    async def personal_idea_link(position_id: str, body: dict = Body(...)) -> dict[str, Any]:
        """Store or remove the user's annotation linking a personal position to an idea; no trade action occurs."""
        try:
            return await asyncio.to_thread(tracker.record_idea_link, position_id, body)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/api/trades/personal/sync")
    async def personal_sync() -> dict[str, Any]:
        """Force one read (cross-site guard applies; rate-limited by PERSONAL_SYNC_MIN_SECONDS)."""
        import time as _time
        now = _time.monotonic()
        if tracker._last_manual is not None and now - tracker._last_manual < tracker.cfg.sync_min_seconds:
            raise HTTPException(429, "Sync requested too soon; try again shortly")
        tracker._last_manual = now
        return await tracker.sync_once()

    @router.post("/api/trades/personal/sync-request", status_code=202)
    async def personal_sync_request() -> dict[str, Any]:
        """T-914: The server calls this right after a new Kite token is saved. Returns at once; the worker reads on its next
        pass (cross-site guard applies; debounced by PERSONAL_SYNC_MIN_SECONDS; no body, no credentials)."""
        return tracker.request_sync()

    return router
