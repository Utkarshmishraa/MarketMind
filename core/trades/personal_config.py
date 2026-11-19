"""The trades service's personal-trades settings and session helpers (PersonalConfig, the tracker's schedule, market_open,
the IST session day, position keys). Moved out of personal_trades.py unchanged (owner 9 Nov 2026, Trades rebuild)."""
from __future__ import annotations

import copy
import json
import logging
import math
import os
import shared.session
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from shared.contracts.kite_names import index_spot_name
from shared.contracts.kite_session import PRIMARY_ACCOUNT, account_of_key
from shared.contracts.session_date import IST
from trades import account_reads, fills_basis, plan_restart, signal_levels, stop_read, target_extension
from trades.personal_rules import _parse
from shared.contracts.numeric import parse_number
from typing import Any
from urllib.parse import quote, urlparse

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
# T-2139: core's (trailed) stop crossed while YOUR stop (plan / GTT) is the one in force: a labelled notice, never critical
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
log = logging.getLogger("trades.personal_trades")   # the tracker's one logger, whichever of its modules logs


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
    # seen, whether core linked it to an idea (the Orchestrator worker links within ~30 s of the fill); a linked leg then
    # switches to that idea's plan before any alert fired on the rule levels
    plan_recheck_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_PLAN_RECHECK_SECONDS", 30))
    plan_link_window_seconds: float = field(
        default_factory=lambda: _float_env("PERSONAL_PLAN_LINK_WINDOW_SECONDS", 300))
    sync_min_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_SYNC_MIN_SECONDS", 10))
    # T-2258 (live 29 Oct: /personal/positions p95 401 ms, 172 of 188 reads in 15 min from other services): the
    # positions answer is built at most once per this many seconds per filter and shared by every reader of that
    # window (its as_of says when it was built). T-3833: browser reads share it too, never a body older than the
    # window. Default = one Tracker poll (poll_seconds); 0 = off.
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


def collector_resting(now: datetime, cfg: PersonalConfig, reader: str = "trades.live_ticks") -> bool:
    """T-3475: shared.collector_state.resting on the Tracker's calendar: the rest cycle has stopped the collector for
    the night, so no reader here calls it. False when the calendar cannot be read (fail toward trying, as before).
    T-3520: ``reader`` names the caller (the tick stream, the order-update stream, the underlying /indicators read)."""
    from shared import collector_state
    sched = tracker_schedule(cfg)
    return sched is not None and collector_state.resting(now, reader=reader, schedule=sched)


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


def contract_expired(pos: dict, now: datetime, cfg: PersonalConfig) -> dict | None:
    """T-3398 (live 12 Nov 2026 19:30, account B: SENSEX 12 Nov 82600 CE at 0.05, still in Kite's positions on the
    expiry evening, read "no stop" / "Set a stop"): the contract of a leg Kite still lists has EXPIRED once its expiry
    day's F&O trading has ended. The end is the session owner's (shared.session ``contract_close_time`` on the
    Tracker's calendar, the F&O continuous end: the later of the two ends on an index expiry day), never a clock rule of
    its own; an expiry before today is expired whatever the schedule says. An expiry today with no readable schedule is
    not called expired (the leg reads as before). Then nothing can trade it: it is settled at its last price (an option
    worth nothing settles at 0), its P&L is final and no stop or target applies. None: not expired (or no expiry)."""
    raw = pos.get("expiry")
    try:
        expiry = date.fromisoformat(str(raw)[:10]) if raw else None
    except ValueError:
        expiry = None
    today = now.astimezone(IST).date()
    if expiry is None or expiry > today:
        return None
    sched = tracker_schedule(cfg)
    try:
        ends = sched.contract_close_time(expiry, expiry, index=False, any_day=True) if sched is not None else None
    except Exception:  # noqa: BLE001 - no era covers the day: an expiry today stays open, an earlier one is expired
        ends = None
    ended_at = datetime.combine(expiry, ends, IST) if ends is not None else None
    if expiry == today and (ended_at is None or now < ended_at):
        return None
    try:   # T-3518: the end of the expiry day's last trading phase (the underlying's close is final from then)
        day_end = sched.day_bar_end(expiry, any_day=True) if sched is not None else None
    except Exception:  # noqa: BLE001 - no era covers the day: the close time is unknown
        day_end = None
    price = parse_number(pos.get("ltp"))
    settled = f"settled at {price:,.2f}" if price is not None else "settled at the exchange's price (no last price read)"
    return {"expiry": expiry.isoformat(), "ended_at": ended_at.isoformat() if ended_at else None,
            "day_end": datetime.combine(expiry, day_end, IST).isoformat() if day_end is not None else None,
            "settle_price": price, "text": f"Expired {expiry.day} {expiry:%b}: {settled}; P&L final, no stop or target"}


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
    # Permit only the exact internal core service origins used by Tracker.
    docker_service = (
        os.getenv("MARKETMIND_DOCKER_NETWORK", "").strip() == "1"
        and parsed.scheme == "http"
        and (parsed.hostname, parsed.port) in {("broker", 8000), ("ideas", 8001), ("collector", 8005), ("market-data", 8004)}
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
    overnight quantity the quantity held now was opened today: not carried.

    T-4013: the broker's read passes Kite's ``buy_quantity`` / ``sell_quantity`` of the net row, never the day fields
    (broker_positions.normalise_position), so live this rule always answered "carried". On a net row the overnight
    quantity sits on its own side (live 19 Nov 2026, Account B: overnight 195, buy_quantity 1040 = 195 + the day's 845
    bought, sell_quantity 780 = the day's sales; quantity = buy_quantity - sell_quantity), so the other side is the
    day's exits. Without either field: carried as before."""
    overnight = int(parse_number(row.get("overnight_quantity")) or 0)
    if not overnight:
        return False
    exit_side = row.get("day_sell_quantity") if overnight > 0 else row.get("day_buy_quantity")
    if parse_number(exit_side) is None:
        exit_side = row.get("sell_quantity") if overnight > 0 else row.get("buy_quantity")
    if parse_number(exit_side) is None:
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
        qty, price = parse_number(row.get("qty")), parse_number(row.get("price"))
        if not qty or price is None:
            return None
        take = min(qty, left)
        value, left = value + take * price, left - take
    return round(value / added, 4) if added and left <= 1e-9 else None


def position_key(row: dict) -> str:
    """One position per (account, contract, product). T-3311: the primary account keeps the key it always had
    (exchange|symbol|product), so stored rows and ids are unchanged; another account's row (``account_id`` set by its
    read) is prefixed with its id, so two accounts holding the same contract are two positions, never one mixed one."""
    key = f"{row.get('exchange')}|{row.get('tradingsymbol')}|{row.get('product')}"
    account = row.get("account_id")
    return key if not account or account == PRIMARY_ACCOUNT else f"{account}|{key}"


def tracked_tag(key: str | None) -> dict | None:
    """T-3391 (owner 12 Nov 2026): the label of a TRACKED account's leg (registry id, label, role; never a key or
    token), None for a leg of the main book or on a one-account machine (nothing is labelled then, as before). An
    account no longer registered reads as tracked: it is never part of the book."""
    from shared.contracts.kite_session import ACCOUNTS, BOOK, TRACKED
    if len(ACCOUNTS) < 2:
        return None
    account = account_of_key(key or "")
    row = next((a for a in ACCOUNTS if a.id == account), None)
    if row is not None and row.role == BOOK:
        return None
    return {"id": account, "label": row.label if row else account, "role": TRACKED}


def stable_id(key: str, opened_day: str) -> str:
    return sha256(f"{SOURCE}|{key}|{opened_day}".encode()).hexdigest()[:12]


def broker_gtt_for(position: dict, snapshot: dict) -> dict:
    """Broker triggers are display evidence, never core risk levels or fills."""
    result = {"status": snapshot.get("status", "UNAVAILABLE"), "as_of": snapshot.get("as_of"), "triggers": []}
    quantity = parse_number(position.get("quantity"))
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
                 and (parse_number(leg.get("quantity")) or 0) > 0 and (parse_number(leg.get("trigger")) or 0) > 0
                 and (parse_number(leg.get("price")) or 0) > 0]
        paired = item.get("type") == "two-leg" and len(valid) == len(legs) == 2
        average = parse_number(position.get("average_price"))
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
