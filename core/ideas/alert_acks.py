"""T-283 / D-25: server-side alert acknowledge and snooze (04-ui-ux 6.4). Display and bookkeeping state only: an
acknowledgement hides nothing from the feed, approves nothing, sends nothing and places no order.

* Append-only: every ack and every snooze is one row (an event with a timestamp, review evidence R-082). The current state
  of an alert key is derived from its rows; nothing is updated or deleted.
* The same on the phone and the desktop and across a reload: the dashboard reads GET /alerts/acks.
* A CRITICAL alert (stop hit / exit / daily limit on a held position: alerts.yaml tiers.critical.events) can be
  acknowledged but never snoozed; the server refuses it even if a client mislabels the tier.
* T-2130: the list without keys (GET /alerts/acks) holds the last two sessions' acks (``ack_window_start``) and every ack
  of an alert that is still open; it used to return every row ever written.
* T-366 (audit X4a): an ACKNOWLEDGEMENT never expires: the state of an alert key is looked up by key with no age limit
  (the old 36-hour window let a Friday acknowledgement lapse so the alert re-escalated on Monday). ``ALERT_ACK_LOOKBACK_HOURS``
  now bounds only the optional ``events`` listing and snoozes.
* A snooze expires on its own (``snooze_until``); the allowed lengths come from ALERT_SNOOZE_MINUTES (default 5,15).
* T-911: every ack / snooze row is written by the one alert service (ideas/alerts/service.record_ack), keyed by
  the alert's ``alert_key`` when the key names an alert (its id, ``id#n``, or an old per-event key); an ACK covers the
  alert's current firing only (a re-fire after its cooldown needs a new acknowledgement).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

DEFAULT_SNOOZE_MINUTES = (5, 15)
DEFAULT_LOOKBACK_HOURS = 36
MAX_FIELD = 200
MAX_DISMISS = 200   # T-2037: alert ids per dismiss request (one section's "Clear all")
_log = logging.getLogger(__name__)


class AckError(ValueError):
    """Bad request (HTTP 400)."""


class CriticalSnoozeRefused(AckError):
    """A CRITICAL alert cannot be snoozed (HTTP 409)."""


def snooze_minutes() -> tuple[int, ...]:
    raw = os.getenv("ALERT_SNOOZE_MINUTES", "")
    try:
        values = tuple(sorted({int(p) for p in raw.replace(" ", "").split(",") if p}))
    except ValueError:
        values = ()
    return tuple(v for v in values if 0 < v <= 240) or DEFAULT_SNOOZE_MINUTES


SESSION_END = "session_end"   # T-2037: snooze "until the session ends" (the end comes from core/shared/session.py)


def session_end_at(now: datetime) -> datetime | None:
    """T-2037: the end of today's trading session (shared.session trading_window: continuous trading or the closing
    auction, whichever ends last) while it is still ahead; None off-market, after the end, or on a day the schedule
    cannot verify (fail closed: no open-ended snooze)."""
    import shared.session
    schedule = shared.session.load()
    day = now.astimezone(shared.session.IST).date()
    if schedule.is_trading_day(day) is not True:
        return None
    window = schedule.trading_window(day)
    end = schedule.at(day, window[1]) if window else None
    return end.astimezone(timezone.utc) if end is not None and end > now else None


ACK_WINDOW_SESSIONS = 2   # T-2130: the unkeyed list holds the acks of the last started session and the one before
ACK_WINDOW_MAX_DAYS = 14  # how far back the window looks for those sessions (a long holiday spell, an unverified year)


def ack_window_start(now: datetime) -> datetime:
    """T-2130: where the unkeyed ack list starts: 00:00 IST of the trading day before the last session that has opened
    (shared.session). A Friday acknowledgement is still listed all of Monday; an older one is listed while its alert is
    still open (``AlertAcks.current``) and is always found by key. A day the schedule cannot verify does not count as a
    session, so the window only grows (never more than ACK_WINDOW_MAX_DAYS)."""
    import shared.session
    schedule = shared.session.load()
    today = now.astimezone(shared.session.IST).date()
    found: list = []
    for back in range(ACK_WINDOW_MAX_DAYS + 1):
        day = today - timedelta(days=back)
        if schedule.is_trading_day(day) is not True:
            continue
        window = schedule.trading_window(day)
        opened = schedule.at(day, window[0]) if window else None
        if opened is not None and opened <= now:
            found.append(day)
            if len(found) == ACK_WINDOW_SESSIONS:
                break
    first = found[-1] if len(found) == ACK_WINDOW_SESSIONS else today - timedelta(days=ACK_WINDOW_MAX_DAYS)
    return datetime(first.year, first.month, first.day, tzinfo=shared.session.IST).astimezone(timezone.utc)


def lookback_hours() -> int:
    try:
        return max(1, min(int(os.getenv("ALERT_ACK_LOOKBACK_HOURS", DEFAULT_LOOKBACK_HOURS)), 24 * 14))
    except ValueError:
        return DEFAULT_LOOKBACK_HOURS


def _critical_events() -> frozenset[str] | None:
    """The CRITICAL tier from config/alerts.yaml; None when it cannot be read. T-905 / SSOT-04: the old fallback was a
    stale literal ({STOP_HIT, LIMIT_LOSS_EXIT, EXIT, DAILY_LIMIT_HIT}: two retired types, and no TRAILING_STOP_HIT,
    PLAN_EXIT_REACHED, TIME_EXIT or EXPIRY_EXIT), so those exits could be snoozed. None now means EVERY type is treated
    as critical (fail closed: an ack still works, a snooze is refused, nothing is hidden)."""
    try:
        from ideas.alert_budget import load_config
        cfg = load_config()   # T-2132: a system event (SERVICE_DOWN) is critical too: never snoozable
        return frozenset(cfg["critical_events"] | cfg["system_events"])
    except Exception:   # noqa: BLE001 - any unreadable tier config fails closed in is_critical
        return None


def _clean(value: Any, name: str, required: bool = False, default: str = "") -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        if required:
            raise AckError(f"{name} is required")
        return default
    if len(text) > MAX_FIELD:
        raise AckError(f"{name} is too long")
    return text


class AlertAcks:
    change_bus = None   # T-586: ideas.events.DecisionEvents; an ack/snooze publishes alert_acked after COMMIT

    def __init__(self, repo, clock=None, critical_events=None):
        self.repo = repo
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._critical = frozenset(e.upper() for e in critical_events) if critical_events is not None else None
        self._ready = False

    def ensure(self) -> None:
        """Idempotent migration; creates bookkeeping only, never touches decisions or evidence."""
        if self._ready:
            return
        with self.repo.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS alert_acks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_key TEXT NOT NULL,
                symbol TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL CHECK (action IN ('ACK','SNOOZE')),
                acked_at TEXT NOT NULL,
                snooze_until TEXT,
                by TEXT NOT NULL DEFAULT 'operator',
                source TEXT NOT NULL DEFAULT 'dashboard')""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_alert_acks_key ON alert_acks(alert_key, id)")
            # T-2130: the unkeyed list reads a time window (ack_window_start / the snooze lookback), not the whole table
            c.execute("CREATE INDEX IF NOT EXISTS idx_alert_acks_at ON alert_acks(acked_at)")
        self._ready = True

    def is_critical(self, kind: str, tier: str | None) -> bool:
        events = self._critical if self._critical is not None else _critical_events()
        if events is None:   # T-905: tier config unreadable -> every type is critical (fail closed)
            return True
        return str(tier or "").lower() == "critical" or str(kind or "").upper() in events

    def _insert(self, key, symbol, kind, action, until, by, source, client_ref=None) -> dict:
        """T-911: written by the one alert service (ideas/alerts/service.record_ack): the row is keyed by the alert
        id when the key names an alert (its id, its ``id#n`` key or an old per-event key), so the desk, alerts-fx and the
        app shell acknowledge the same alert."""
        from ideas.alerts import service as alert_service
        self.ensure()
        now = self._clock().astimezone(timezone.utc)
        with self.repo.connect() as c:
            row = alert_service.record_ack(c, key, action, symbol=symbol, kind=kind, by=by, source=source,
                                           until=until, now=now, client_ref=client_ref)
        if row.get("replayed"):   # T-3503: a retry of a click already recorded: nothing new to announce or log
            return row
        alert_service.announce(self.change_bus, "alert_acked", [row["alert_key"], key], action=action)
        # T-1188 (spec 16): one INFO line per Desk acknowledge / snooze; never who did it beyond the symbol.
        _log.info("desk_action item=%s action=%s symbol=%s kind=%s until=%s source=%s", "_".join(str(key).split()),
                  action, "_".join((symbol or "-").split()), "_".join((kind or "-").split()),
                  until.isoformat(timespec="minutes") if until else "-", "_".join((source or "-").split()))
        return row

    def ack(self, key, symbol="", kind="", by="", source="", tier=None, client_ref=None) -> dict:
        return self._insert(_clean(key, "key", True), _clean(symbol, "symbol"), _clean(kind, "kind"), "ACK", None,
                            _clean(by, "by", default="operator"), _clean(source, "source", default="dashboard"),
                            _clean(client_ref, "client_ref") or None)

    def snooze(self, key, minutes, symbol="", kind="", by="", source="", tier=None, client_ref=None) -> dict:
        key, kind = _clean(key, "key", True), _clean(kind, "kind")
        if self.is_critical(kind, tier) or self._critical_alert(key):
            raise CriticalSnoozeRefused("a CRITICAL alert can be acknowledged but never snoozed")
        now = self._clock().astimezone(timezone.utc)
        if minutes == SESSION_END:   # T-2037: until today's session end (the session owner, never a fixed time)
            until = session_end_at(now)
            if until is None:
                raise AckError("no session is open now: snooze for minutes instead")
        else:
            try:
                minutes = int(minutes)
            except (TypeError, ValueError):
                raise AckError(f"minutes must be a whole number or '{SESSION_END}'") from None
            if minutes not in snooze_minutes():
                raise AckError(f"minutes must be one of {list(snooze_minutes())} or '{SESSION_END}'")
            until = now + timedelta(minutes=minutes)
        return self._insert(key, _clean(symbol, "symbol"), kind, "SNOOZE", until, _clean(by, "by", default="operator"),
                            _clean(source, "source", default="dashboard"), _clean(client_ref, "client_ref") or None)

    def dismiss(self, alert_ids, by="", source="") -> dict:
        """T-2037: clear alerts from the live list (history keeps them with who and when; never a delete). A critical
        alert on a position is acknowledged instead. Bookkeeping only: nothing is approved, sent or ordered."""
        from ideas.alerts import service as alert_service
        if not isinstance(alert_ids, (list, tuple)) or not alert_ids:
            raise AckError("alert_ids must be a non-empty list")
        if len(alert_ids) > MAX_DISMISS:
            raise AckError(f"at most {MAX_DISMISS} alerts per request")
        keys = [_clean(k, "alert_id", True) for k in alert_ids]
        by, source = _clean(by, "by", default="operator"), _clean(source, "source", default="dashboard")
        self.ensure()
        now = self._clock().astimezone(timezone.utc)
        with self.repo.connect() as c:
            out = alert_service.dismiss(c, keys, by=by, source=source, now=now)
        # the alert list changed (dismissed rows leave the feed); an acknowledgement instead is an ack
        for type_, ids, action in (("alert_raised", out["dismissed"], "DISMISS"), ("alert_acked", out["acked"], "ACK")):
            if ids:
                alert_service.announce(self.change_bus, type_, ids, action=action)
        return out

    def _critical_alert(self, key: str) -> bool:
        """T-911: the alert the key names is CRITICAL in the alert service (whatever kind the client sent)."""
        from ideas.alerts import service as alert_service
        with self.repo.connect() as c:
            return alert_service.is_critical_alert(c, key)

    def current(self, events: bool = False, limit: int = 500, keys: list[str] | None = None) -> dict:
        from ideas.alerts import service as alert_service
        self.ensure()
        now = self._clock().astimezone(timezone.utc)
        since = (now - timedelta(hours=lookback_hours())).isoformat()
        wanted = sorted({str(k) for k in keys or [] if str(k)})[:500]
        with self.repo.connect() as c:
            if wanted:   # by key: every row of those keys and of the alerts they name, however old (T-911)
                rows = alert_service.ack_rows_for(c, wanted)
                names = alert_service.key_names(c, wanted)
                listed = [{**r, "alert_key": k} for k in wanted for r in rows if r["alert_key"] in names[k]]
            else:
                # T-2130: this read returned every acknowledgement ever written (the table). It now holds the window
                # (acks since ack_window_start, snoozes since the lookback) plus every ack of the alerts still open,
                # however old, so an open alert's acknowledgement never lapses (T-366); by key stays unbounded.
                start = min(ack_window_start(now), now - timedelta(hours=lookback_hours())).isoformat()
                # no ORDER BY in SQL (sorted by id below): with it the planner walks the whole table in id order
                rows = [dict(r) for r in c.execute("SELECT * FROM alert_acks WHERE acked_at >= ? AND (action='ACK' OR"
                                                   " acked_at >= ?)", (start, since))]
                open_ids = alert_service.open_ids(c, now)   # T-2931: ids only, no row decoded
                seen = {r["id"] for r in rows}
                rows += [r for r in alert_service.ack_rows_for(c, open_ids) if r["id"] not in seen
                         and (r["action"] == "ACK" or r["acked_at"] >= since)] if open_ids else []
                rows.sort(key=lambda r: r["id"])
                # T-911: an acknowledgement stored under another key of the same alert (an old per-event key, or the
                # first firing's id) is also listed under the alert's current key, the one the desk and alerts-fx use
                mapped = alert_service.resolve_keys(c, {r["alert_key"] for r in rows}) if rows else {}
                current = alert_service.current_keys(c, set(mapped.values()))
                aliases = {k: current[a] for k, a in mapped.items() if current.get(a, k) != k}
                listed = rows + [{**r, "alert_key": aliases[r["alert_key"]]} for r in rows if r["alert_key"] in aliases]
            listed.sort(key=lambda r: r["id"])
            # T-911: for a key that names an alert, the service decides (an ACK before a later re-fire does not count)
            truth = alert_service.ack_state(c, sorted({r["alert_key"] for r in listed} | set(wanted)), rows)
        state: dict[str, dict] = {}
        for r in listed:
            if wanted and r["alert_key"] not in wanted:
                continue
            s = state.setdefault(r["alert_key"], {"key": r["alert_key"], "symbol": r["symbol"], "kind": r["kind"], "acked": False,
                                                   "acked_at": None, "snoozed": False, "snooze_until": None, "by": r["by"], "source": r["source"]})
            if r["action"] == "ACK":
                s.update(acked=True, acked_at=r["acked_at"], by=r["by"], source=r["source"])
            elif r["snooze_until"]:
                s.update(snooze_until=r["snooze_until"], by=r["by"], source=r["source"])
        for key, t in truth.items():
            if key in state:
                state[key].update(alert_id=t["alert_id"], acked=t["acked"], acked_at=t["acked_at"])
                if t["severity"] == "critical":
                    state[key]["snooze_until"] = None   # never snoozed (the server refuses it; T-911 by the alert's tier)
        for s in state.values():
            s["snoozed"] = bool(s["snooze_until"] and s["snooze_until"] > now.isoformat() and not self.is_critical(s["kind"], None))
            if not s["snoozed"]:
                s["snooze_until"] = None   # expired on its own
        end = session_end_at(now)   # T-2037: offered as "until the session ends" only while a session is ahead
        out = {"as_of": now.isoformat(), "snooze_minutes": list(snooze_minutes()),
               "snooze_session_end": end.isoformat() if end else None, "acks": list(state.values())}
        if events:
            out["events"] = [r for r in rows if r["acked_at"] >= since][-max(1, min(limit, 2000)):]
        return out
