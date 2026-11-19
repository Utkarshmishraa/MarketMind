"""T-3772 (Roadmap Phase 1, design V-18): the carry check of every open position, built once a session at the carry time.

The carry time is ONE config value, ``tracker.carry_check.at`` in config/tracker.yaml: a shared.session anchor
('CM_CAS.close-30m': 14:45 while the cash continuous session ends at 15:15), resolved per day by the one session owner
(core/shared/session.py), never a clock literal here. On a trading day, from that time until the F&O close, the trades
service builds one read per open position (any segment: option bought or sold, future, share) and stores it in the
Tracker database (``carry_reads``); outside that window the last stored read is served, labelled with its time.

Each read states facts and the owner's own rule; it decides nothing (no "carry or close" line, no advice, no order, no
approval; D-006). Every part carries its as-of time and says "not measured" where it is:

* gap: the position's value change, price only, for a move of the underlying by its MEASURED typical overnight gap
  (the median of |open / previous close - 1| over the last ``sessions`` consecutive completed sessions of market-data's
  recorded day bars, the window of risk_budget.yaml exposure.correlation_sessions); fewer sessions recorded = not
  measured, never a house number. In rupees both ways and as a share of the position's value now (strategy_math);
* events: the scheduled events from now to the next session's open, from the ideas event read (GET
  /api/ideas/event-risk through trades.strategy_workbench.ideas_event_risk; trades never imports ideas); a failed read
  says so, never "no event";
* theta: for an option, the modelled value change from now to the next open, price and IV unchanged (Black-Scholes-
  Merton at the IV solved from the option's own price, trading-minute clock, the calendar clock beside it); a future or
  a share has no time decay; no IV = not measured;
* hold: the owner's own hold rule (owner 7 Nov 2026: a monthly option 2-3 days, a NIFTY weekly at most 2 days; its one
  home is config/tomorrow_watchlist.yaml provisional.hold_rule), the day of the hold today and what is left of it.
  Labelled the owner's rule, advisory, never a gate (D-006); a carried position is never called a broken rule.
"""
from __future__ import annotations

import json
import logging
import statistics
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from config_cache import load_yaml
from shared.contracts import option_facts as of
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index
from shared.contracts.kite_session import account_meta
from shared.contracts.money import rupees
import shared.session as session
from shared.session import IST
from trades.at_open import underlying_name
from trades.day_range import recorded_day_rows
from trades.personal_config import contract_expired
from trades.portfolio_risk import CLOSES_CALENDAR_DAYS, spot_of, to_leg

log = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
MEASURED, MODELLED, NOT_MEASURED, NOT_APPLICABLE, UNAVAILABLE = (
    "MEASURED", "MODELLED", "NOT_MEASURED", "NOT_APPLICABLE", "UNAVAILABLE")
LABEL = ("Carry check: facts and your own hold rule for tonight. Information only: it decides nothing, never blocks "
         "and places no order")
GAP_BASIS = ("the median of |open / previous close - 1| over the last {n} consecutive sessions of market-data's "
             "recorded day bars ({first} to {last}); the position's value change at that move, price only (time decay "
             "is the decay line)")
THETA_BASIS = ("MODELLED: Black-Scholes-Merton at the implied volatility solved from the option's own price, the "
               "underlying and the IV unchanged; trading-minute clock (decay only in trading minutes), the calendar "
               "clock beside it")
HOLD_SOURCE = "config/tomorrow_watchlist.yaml provisional.hold_rule (your words, 7 Nov 2026)"


# ── settings ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def carry_at(config_dir: Path | None = None) -> str:
    """config/tracker.yaml tracker.carry_check.at: a shared.session anchor or 'HH:MM'. Raises ValueError otherwise."""
    raw = ((load_yaml((config_dir or CONFIG_DIR) / "tracker.yaml") or {}).get("tracker") or {}).get("carry_check") or {}
    value = raw.get("at")
    if not isinstance(value, str) or not (session.is_anchor(value) or _hhmm(value)):
        raise ValueError(f"config/tracker.yaml tracker.carry_check.at must be a session anchor or HH:MM, got {value!r}")
    return value


def _hhmm(text: str) -> bool:
    try:
        datetime.strptime(text.strip(), "%H:%M")
        return True
    except ValueError:
        return False


def hold_rule(config_dir: Path | None = None) -> dict:
    """The owner's hold rule from its one home: {monthly_sessions: [low, high], weekly_max_sessions, weekly_roots}."""
    data = load_yaml((config_dir or CONFIG_DIR) / "tomorrow_watchlist.yaml") or {}
    rule = (((data.get("tomorrow_watchlist") or {}).get("provisional") or {}).get("hold_rule")) or {}
    low, high = (int(v) for v in rule["monthly_sessions"])
    return {"monthly_sessions": [low, high], "weekly_max_sessions": int(rule["weekly_max_sessions"]),
            "weekly_roots": [str(r).upper() for r in rule.get("weekly_roots") or []]}


def window_sessions(config_dir: Path | None = None) -> int:
    """risk_budget.yaml exposure.correlation_sessions: the one recent-sessions window of the trades risk reads."""
    data = load_yaml((config_dir or CONFIG_DIR) / "risk_budget.yaml") or {}
    return int((((data.get("risk_budget") or {}).get("exposure") or {}).get("correlation_sessions")) or 0)


# ── the time rule ─────────────────────────────────────────────────────────────────────────────────────────────────────
def carry_moment(day: date, at: str, schedule) -> datetime | None:
    """The carry time of ``day`` (IST), or None when ``day`` is not a verified trading day."""
    if schedule.is_trading_day(day) is not True:
        return None
    t = session.resolve_time(at, day, schedule)
    return datetime.combine(day, t, IST) if t is not None else None


def due_session(now: datetime, at: str, schedule) -> date | None:
    """Today's session when ``now`` is at or after its carry time and before its F&O close; else None (the last stored
    read is served)."""
    local = now.astimezone(IST)
    day = local.date()
    moment = carry_moment(day, at, schedule)
    close = schedule.close_time(day, "FO")
    if moment is None or close is None:
        return None
    return day if moment <= local < datetime.combine(day, close, IST) else None


def next_open(now: datetime, schedule) -> datetime | None:
    """The next session's F&O open after ``now``'s session (shared.session.next_session)."""
    day = session.next_session(now.astimezone(IST).date(), schedule=schedule)
    return session.session_open_at(day, "FO", schedule)


# ── the measured gap ──────────────────────────────────────────────────────────────────────────────────────────────────
def _day_of(value) -> date | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when.astimezone(IST).date() if when.tzinfo else when.date()


def typical_gap(rows, today: date, sessions: int, schedule) -> dict:
    """{state MEASURED | NOT_MEASURED, pct, n, first, last, reason}: the median absolute overnight gap (%) over the last
    ``sessions`` completed sessions before ``today`` whose previous session is recorded too (a missing day is never
    bridged). Fewer than ``sessions`` such gaps: NOT_MEASURED with the count, never a number."""
    if sessions <= 0:
        return {"state": NOT_MEASURED, "pct": None, "n": 0, "reason": "no recent-sessions window is configured"}
    bars: dict[date, tuple[float, float]] = {}
    for row in rows or []:
        try:
            day, opened, close = _day_of(row[0]), float(row[1]), float(row[4])
        except (TypeError, ValueError, IndexError):
            continue
        if day is not None and day < today and opened > 0 and close > 0:
            bars[day] = (opened, close)
    days = sorted(bars)
    gaps = []
    for prev, day in zip(days, days[1:]):
        if session.previous_session(day, schedule=schedule) == prev:
            gaps.append((day, abs(bars[day][0] / bars[prev][1] - 1) * 100.0))
    gaps = gaps[-sessions:]
    if len(gaps) < sessions:
        return {"state": NOT_MEASURED, "pct": None, "n": len(gaps),
                "reason": f"only {len(gaps)} of the {sessions} sessions needed are recorded"}
    return {"state": MEASURED, "pct": round(statistics.median(g for _, g in gaps), 3), "n": len(gaps),
            "first": gaps[0][0].isoformat(), "last": gaps[-1][0].isoformat(), "reason": None}


# ── one position ──────────────────────────────────────────────────────────────────────────────────────────────────────
def gap_part(leg, quote, kind: str, root: str, gap: dict, now: datetime, *, cfg: dict, schedule) -> dict:
    as_of = now.isoformat()
    if gap.get("state") != MEASURED:
        return {"state": NOT_MEASURED, "as_of": as_of, "gap_pct": None,
                "text": f"Gap risk tonight: not measured ({gap.get('reason') or 'no measured gap'})"}
    g = float(gap["pct"])
    if leg is None or quote is None:
        return {"state": NOT_MEASURED, "as_of": as_of, "gap_pct": g,
                "text": f"Gap risk tonight: not measured (no price of {root} or of the position)"}
    got = sm.stress([leg], quote, now, index=is_index(root), underlying_kind=kind, moves_pct=[g, -g],
                    iv_shifts_points=[], gaps_pct=[], schedule=schedule, cfg=cfg)
    if got.get("unavailable"):
        return {"state": NOT_MEASURED, "as_of": as_of, "gap_pct": g,
                "text": f"Gap risk tonight: not measured ({next(iter(got['unavailable'].values()))})"}
    by = {round(r["move_pct"], 6): r["change"] for r in got["grid"] if not r["iv_shift_points"]}
    up, down = by.get(round(g, 6)), by.get(round(-g, 6))
    value = abs(float(got.get("model_value_now") or 0.0))
    share = (lambda c: None if c is None or not value else round(100.0 * c / value, 1))
    basis = GAP_BASIS.format(n=gap["n"], first=gap["first"], last=gap["last"])
    text = (f"Gap risk tonight: {root} moving its typical overnight gap of {g:g}% = {rupees(up, signed=True)} up, "
            f"{rupees(down, signed=True)} down ({_pct(share(up))} / {_pct(share(down))} of the position's "
            f"{rupees(value, signed=False)} now)")
    return {"state": MEASURED, "as_of": as_of, "gap_pct": g, "up": up, "down": down, "value_now": round(value, 2),
            "up_share_pct": share(up), "down_share_pct": share(down), "quality": got.get("quality"), "basis": basis,
            "text": text}


def _pct(value: float | None) -> str:
    return "share not known" if value is None else f"{value:+g}%"


def theta_part(leg, quote, kind: str, root: str, now: datetime, opens_at: datetime | None, *, cfg: dict,
               schedule) -> dict:
    as_of = now.isoformat()
    if leg is not None and leg.kind in sm.LINEAR_KINDS:
        return {"state": NOT_APPLICABLE, "as_of": as_of,
                "text": "Time decay to the next open: none (a future or a share has no time value)"}
    if leg is None or quote is None:
        return {"state": NOT_MEASURED, "as_of": as_of,
                "text": f"Time decay to the next open: not measured (no price of {root} or of the option)"}
    if opens_at is None:
        return {"state": NOT_MEASURED, "as_of": as_of,
                "text": "Time decay to the next open: not measured (the next session's open is not in the schedule)"}
    index = is_index(root)
    marked = sm.mark([leg], quote, now, index=index, underlying_kind=kind, schedule=schedule, cfg=cfg)
    row = marked["legs"][0] if marked.get("legs") else {}
    iv, years = row.get("iv"), row.get("years")
    if iv is None or years is None:
        why = row.get("iv_reason") or (marked.get("incomplete") or {}).get("underlying") or "no implied volatility"
        return {"state": NOT_MEASURED, "as_of": as_of, "text": f"Time decay to the next open: not measured ({why})"}
    r, q = marked["inputs"]["rate"], marked["inputs"]["dividend_yield"]
    spot = float(quote.price)

    def change(later: float | None) -> float | None:
        if later is None:
            return None
        return round(leg.signed_quantity * (sm.bsm_price(spot, leg.strike, max(0.0, later), iv, r, q, leg.kind)
                                            - sm.bsm_price(spot, leg.strike, years, iv, r, q, leg.kind)), 2)

    trading = change(of.trading_clock_years_at(now, opens_at, leg.expiry, schedule.closed_days(), schedule, index=index))
    calendar = change(of.years_between(opens_at, leg.expiry, schedule, index=index))
    shown = trading if trading is not None else calendar
    clock = "trading-minute clock" if trading is not None else "calendar clock (trading clock unavailable)"
    text = (f"Time decay to the next open: {rupees(shown, signed=True)} ({clock}; calendar clock "
            f"{rupees(calendar, signed=True)}), MODELLED")
    return {"state": MODELLED, "as_of": as_of, "trading_clock": trading, "calendar_clock": calendar,
            "iv_pct": round(iv * 100.0, 2), "until": opens_at.isoformat(), "basis": THETA_BASIS, "text": text}


def _event_moment(e: dict) -> tuple[datetime | None, bool]:
    """(moment, timed): an event with its release time, else its day's start (untimed)."""
    try:
        day = date.fromisoformat(str(e.get("date"))[:10])
    except ValueError:
        return None, False
    try:
        t = datetime.strptime(str(e.get("time"))[:5], "%H:%M").time() if e.get("time") else None
    except ValueError:
        t = None
    return datetime.combine(day, t or datetime.min.time(), IST), t is not None


def events_part(inputs: dict | None, root: str, now: datetime, opens_at: datetime | None) -> dict:
    as_of = now.isoformat()
    if opens_at is None:
        return {"state": UNAVAILABLE, "as_of": as_of, "events": [],
                "text": "Events before the next open: not known (the next session's open is not in the schedule)"}
    mine = ((inputs or {}).get("symbols") or {}).get(root) if inputs is not None else None
    if not mine or mine.get("state") not in ("OK", "PARTIAL"):
        why = (mine or {}).get("reason") or (inputs or {}).get("reason") or "the event read was not available"
        return {"state": UNAVAILABLE, "as_of": as_of, "events": [], "text": f"Events before the next open: not read ({why})"}
    local, found = now.astimezone(IST), []
    for e in mine.get("scheduled") or []:
        moment, timed = _event_moment(e)
        if moment is None:
            continue
        inside = local < moment < opens_at if timed else local.date() <= moment.date() <= opens_at.date()
        if not inside:
            continue
        name = str(e.get("label") or e.get("title") or e.get("kind") or "event").split(" (")[0]
        when = f"{moment:%d %b %H:%M} IST" if timed else f"{moment:%d %b}, time not given"
        found.append({"name": name, "date": moment.date().isoformat(), "time": e.get("time"), "line": f"{name} {when}"})
    unread = list(mine.get("unread") or [])
    tail = f" (partly read: {'; '.join(map(str, unread))})" if unread else ""
    if not found:
        return {"state": MEASURED, "as_of": as_of, "events": [],
                "text": f"Events before the next open: none listed for {root}{tail}"}
    return {"state": MEASURED, "as_of": as_of, "events": found,
            "text": f"Events before the next open: {'; '.join(f['line'] for f in found)}{tail}"}


def hold_part(pos: dict, root: str, now: datetime, rule: dict, schedule) -> dict:
    """The owner's own hold rule for this contract, the day of the hold today and what is left of it (advisory)."""
    as_of = now.isoformat()
    base = {"as_of": as_of, "owner_rule": True, "advisory": True, "source": HOLD_SOURCE}
    if str(pos.get("kind") or "").upper() != "OPTION":
        return {**base, "state": NOT_APPLICABLE,
                "text": "Your hold rule: it covers options only (a monthly option 2-3 days, a weekly at most 2)"}
    style = of.expiry_kind(pos.get("tradingsymbol"), pos.get("underlying"))
    low, high = rule["monthly_sessions"]
    if style == "MONTHLY":
        span, words = (low, high), f"a monthly option {low}-{high} days" if low != high else f"a monthly option {low} days"
    elif style == "WEEKLY" and root in rule["weekly_roots"]:
        days = rule["weekly_max_sessions"]
        span, words = (1, days), f"a {root} weekly option at most {days} day{'' if days == 1 else 's'}"
    elif style == "WEEKLY":
        return {**base, "state": NOT_APPLICABLE,
                "text": f"Your hold rule names {', '.join(rule['weekly_roots'])} weekly options and monthly options; "
                        f"it does not cover a {root} weekly"}
    else:
        return {**base, "state": NOT_MEASURED,
                "text": "Your hold rule: not known for this contract (weekly or monthly could not be read)"}
    opened = pos.get("opened_at") or pos.get("first_seen")
    try:
        entry = session.session_of(datetime.fromisoformat(str(opened).replace("Z", "+00:00")), schedule) if opened else None
    except ValueError:
        entry = None
    today = now.astimezone(IST).date()
    if entry is None:
        return {**base, "state": NOT_MEASURED, "span": list(span),
                "text": f"Your rule (advisory): {words}. The day of the hold is not known (no entry time)"}
    day_n = session.sessions_between(entry, today, schedule=schedule) + 1
    left = max(0, span[1] - day_n)
    if day_n < span[1]:
        where = f"today is day {day_n}; up to {left} more day{'' if left == 1 else 's'} within it"
    elif day_n == span[1]:
        where = f"today is day {day_n}, the last day of it"
    else:
        where = f"today is day {day_n}"
    return {**base, "state": MEASURED, "span": list(span), "day": day_n, "days_left": left,
            "entry_session": entry.isoformat(), "text": f"Your rule (advisory): {words}; {where}"}


def position_read(pos: dict, now: datetime, *, gap: dict, events: dict | None, rule: dict, opens_at: datetime | None,
                  cfg: dict, schedule) -> dict:
    """One open position's carry read (pure: every input is passed in)."""
    root = underlying_name(pos)
    leg, why = to_leg(pos)
    quote, kind, _source = spot_of([pos])   # the one rule of the underlying's price (portfolio risk)
    product = str(pos.get("product") or "").upper() or None
    read = {"position_id": str(pos.get("id")), "name": pos.get("display_name") or pos.get("tradingsymbol"),
            "underlying": root, "product": product, "account": account_meta(pos.get("account_id") or "primary"),
            "as_of": now.isoformat(), "session": now.astimezone(IST).date().isoformat(),
            "next_open": opens_at.isoformat() if opens_at else None, "label": LABEL}
    if product == "MIS":
        read["intraday"] = True
        read["text"] = "Intraday product (MIS): the broker squares it off before the close; it is not carried"
        return read
    if leg is None and why:
        read["leg_reason"] = why
    read["gap"] = gap_part(leg, quote, kind, root, gap, now, cfg=cfg, schedule=schedule)
    read["events"] = events_part(events, root, now, opens_at)
    read["theta"] = theta_part(leg, quote, kind, root, now, opens_at, cfg=cfg, schedule=schedule)
    read["hold"] = hold_part(pos, root, now, rule, schedule)
    return read


# ── the store (carry_reads, trades.migrations 18) and the engine ──────────────────────────────────────────────────────
class CarryCheck:
    """Builds the session's carry reads (in a background thread, at or after the carry time, before the F&O close) and
    serves each open position's newest stored read. A position is built once a session: one opened after the carry
    time gets its read on the next tick; a stored read is never rebuilt. ``events`` = trades.strategy_workbench
    .ideas_event_risk in the service; ``day_rows`` = (root, today) -> market-data's recorded day candles. A failed build
    is logged and tried again after ``RETRY_SECONDS``."""

    RETRY_SECONDS = 60.0   # technical bound: a failed build (a read down) is not retried on every view build

    def __init__(self, tracker, *, events: Callable[..., dict] | None = None,
                 day_rows: Callable[[str, date], list | None] | None = None, schedule_of: Callable[[], Any] | None = None,
                 on_built: Callable[[], None] | None = None, config_dir: Path | None = None,
                 monotonic: Callable[[], float] = time.monotonic):
        self.tracker, self.events, self.on_built = tracker, events, on_built
        self.day_rows = day_rows or _market_data_day_rows
        self.schedule_of = schedule_of or session.load
        self.config_dir = config_dir
        self.monotonic = monotonic
        self._running = False
        self._failed_at: float | None = None
        self._lock = threading.Lock()

    def _repo(self):
        return self.tracker.repo

    def _held(self, now: datetime) -> list[dict]:
        return [p for p in self.tracker._stored_open().values()
                if p.get("quantity") and contract_expired(p, now, self.tracker.cfg) is None]

    def missing(self, day: date, ids: list[str]) -> list[str]:
        """The ids without a stored read for ``day``."""
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        with self._repo().connect() as conn:
            done = {r["position_id"] for r in conn.execute(
                f"SELECT position_id FROM carry_reads WHERE session=? AND position_id IN ({marks})",
                [day.isoformat(), *ids]).fetchall()}
        return [i for i in ids if i not in done]

    def tick(self, now: datetime, *, background: bool = True) -> bool:
        """Start a build when one is due: today's carry window is open and an open position has no read for today.
        True when a build was started."""
        try:
            schedule = self.schedule_of()
            day = due_session(now, carry_at(self.config_dir), schedule)
        except Exception:  # noqa: BLE001 - a bad setting or schedule is logged; the last read stays served
            log.warning("carry_check_setting_unreadable", exc_info=True)
            return False
        if day is None:
            return False
        if self._failed_at is not None and self.monotonic() - self._failed_at < self.RETRY_SECONDS:
            return False
        with self._lock:
            if self._running:
                return False
            self._running = True
        try:
            todo = self.missing(day, [str(p.get("id")) for p in self._held(now)])
        except Exception:  # noqa: BLE001
            todo = []
            log.warning("carry_check_store_unreadable", exc_info=True)
        if not todo:
            with self._lock:
                self._running = False
            return False
        if not background:
            self._run(now, schedule, todo)
            return True
        threading.Thread(target=self._run, args=(now, schedule, todo), name="carry-check", daemon=True).start()
        return True

    def _run(self, now: datetime, schedule, only: list[str]) -> None:
        try:
            self.build(now, schedule, only=only)
            self._failed_at = None
            if self.on_built is not None:
                self.on_built()
        except Exception:  # noqa: BLE001 - tried again after RETRY_SECONDS
            self._failed_at = self.monotonic()
            log.warning("carry_check_build_failed", exc_info=True)
        finally:
            with self._lock:
                self._running = False

    def build(self, now: datetime, schedule, *, only: list[str] | None = None) -> list[dict]:
        """Build and store the reads of the open positions (``only``: these ids); returns them."""
        positions = [p for p in self._held(now) if only is None or str(p.get("id")) in only]
        today = now.astimezone(IST).date()
        opens_at = next_open(now, schedule)
        rule = hold_rule(self.config_dir)
        sessions = window_sessions(self.config_dir)
        cfg = sm.load_config()
        roots = sorted({underlying_name(p) for p in positions} - {""})
        gaps = {root: typical_gap(self.day_rows(root, today), today, sessions, schedule) for root in roots}
        events = None
        if self.events is not None and roots and opens_at is not None:
            events = self.events(roots, opens_at.astimezone(IST).date(), now, now)
        unknown = {"state": NOT_MEASURED, "reason": "the underlying is not known"}
        reads = [position_read(p, now, gap=gaps.get(underlying_name(p)) or unknown, events=events, rule=rule,
                               opens_at=opens_at, cfg=cfg, schedule=schedule) for p in positions]
        built_at = now.astimezone(timezone.utc).isoformat()
        with self._repo().connect() as conn:
            for read in reads:
                conn.execute("INSERT OR IGNORE INTO carry_reads(session, position_id, account_id, built_at, payload) "
                             "VALUES (?,?,?,?,?)", (today.isoformat(), read["position_id"], read["account"]["id"],
                                                    built_at, json.dumps(read, sort_keys=True, allow_nan=False)))
        log.info("carry_check_built session=%s positions=%s", today.isoformat(), len(reads))
        return reads

    def latest(self, ids: list[str], now: datetime) -> dict[str, dict]:
        """Each position's newest stored read, marked ``current`` (today's session) or labelled as the last one."""
        if not ids:
            return {}
        today = now.astimezone(IST).date().isoformat()
        marks = ",".join("?" * len(ids))
        with self._repo().connect() as conn:
            rows = conn.execute(f"SELECT session, position_id, payload FROM carry_reads WHERE position_id IN ({marks}) "
                                "ORDER BY session", [str(i) for i in ids]).fetchall()
        out = {}
        for row in rows:
            read = json.loads(row["payload"])
            read["current"] = row["session"] == today
            if isinstance(read.get("events"), dict):
                read["events"] = still_ahead(read["events"], now)
            out[row["position_id"]] = read
        return out


def still_ahead(part: dict, now: datetime) -> dict:
    """T-3811 (live 19 Nov 08:26: the carry check of 18 Nov still listed "US EIA Weekly Petroleum Status Report", due
    18 Nov 21:00, as an event before the next open, while Portfolio risk said "NIFTY: No scheduled event"): a stored
    read is served with the events that are still ahead. ONE rule with Portfolio risk
    (shared.contracts.event_risk.context): an event counts until its own day has ended (IST). The ones that have
    passed are counted (``passed``) and the text says so, so the card and Portfolio risk never disagree. Pure."""
    listed = part.get("events") or []
    today = now.astimezone(IST).date().isoformat()
    ahead = [e for e in listed if str(e.get("date") or "9999") >= today]
    if len(ahead) == len(listed):
        return part
    gone = len(listed) - len(ahead)
    was = f"{gone} listed at the read {'has' if gone == 1 else 'have'} passed"
    text = (f"Events before the next open: {'; '.join(e['line'] for e in ahead)} ({was})" if ahead
            else f"Events before the next open: none still ahead ({was})")
    return {**part, "events": ahead, "passed": gone, "text": text}


def _market_data_day_rows(root: str, today: date) -> list | None:
    with httpx.Client(timeout=httpx.Timeout(5.0, connect=1.0)) as client:
        return recorded_day_rows(client, root, today, CLOSES_CALENDAR_DAYS)
