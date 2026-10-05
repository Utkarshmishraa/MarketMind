"""Personal trades (source PERSONAL): track the user's own broker positions against MIA rule levels.

Evidence and decision support only. The Tracker reads positions from Athena (`GET /broker/kite/positions`,
which itself only reads Kite), asks the Orchestrator for MIA rule levels (`POST /api/orchestrator/levels`), and
records events. It never places, modifies or cancels anything, never approves anything and makes no trading
decision: every event goes to the Orchestrator approval inbox as category PERSONAL_TRADE. Personal trades are
stored in their own tables and are NOT part of `risk_day` (MIA's own risk-day state reads `tracked_setups` only).

Fail-safe: a failed or partial position read never closes a position and never emits an event. Raw broker
bodies are never stored or logged; only the normalised fields below are kept.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query

IST = timezone(timedelta(hours=5, minutes=30))
SOURCE = "PERSONAL"
CATEGORY = "PERSONAL_TRADE"
PREFIX = "Your position (personal trade) — MIA rule levels, decision support only, no orders placed"
EVENT_TYPES = ("PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT", "TARGET_n_HIT", "TRAIL_MOVED", "PERSONAL_CLOSED")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS personal_positions (
    id TEXT PRIMARY KEY, position_key TEXT NOT NULL, status TEXT NOT NULL,
    opened_at TEXT, first_seen TEXT NOT NULL, closed_at TEXT, updated_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_personal_open ON personal_positions(status, position_key);
CREATE TABLE IF NOT EXISTS personal_events (
    event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, type TEXT NOT NULL, at TEXT NOT NULL,
    payload TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_personal_events ON personal_events(position_id, at);
"""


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
    enabled: bool = field(default_factory=lambda: _env("PERSONAL_TRADES_ENABLED", "true").lower() in {"1", "true", "yes"})
    poll_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_POLL_SECONDS", 60))
    # Outside the session positions and levels still load (user, 5 Oct: a carried position must show before the
    # open); price alerts (stop/target/trail) only run in session hours, so a stale close never raises one.
    offhours_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_OFFHOURS_SECONDS", 900))
    athena_base: str = field(default_factory=lambda: _env("ATHENA_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/"))
    orchestrator_base: str = field(default_factory=lambda: _env("ORCHESTRATOR_API_BASE_URL",
                                                                "http://127.0.0.1:8001").rstrip("/"))
    inbox_path: str = field(default_factory=lambda: _env("PERSONAL_TRADES_INBOX_PATH",
                                                         "/api/orchestrator/inbox/personal-events"))
    stop_near_pct_of_risk: float = field(default_factory=lambda: _float_env("PERSONAL_STOP_NEAR_PCT_OF_RISK", 25))
    # Session study 2026-10-05 (31 LIMIT_STOP_ADVISED for 20 positions): a position is advised once; averaging or a
    # partial fill re-advises only when the limit stop moves by at least this % of the per-trade limit's distance
    # from the average price (limit / quantity).
    limit_readvise_pct_of_risk: float = field(
        default_factory=lambda: _float_env("PERSONAL_LIMIT_READVISE_PCT_OF_RISK", 25))
    levels_retry_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_LEVELS_RETRY_SECONDS", 300))
    sync_min_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_SYNC_MIN_SECONDS", 10))
    http_timeout: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_HTTP_TIMEOUT_SECONDS", 10))
    session_open: str = field(default_factory=lambda: _env("PERSONAL_SESSION_OPEN_IST", "09:15"))
    session_close: str = field(default_factory=lambda: _env("PERSONAL_SESSION_CLOSE_IST", "15:30"))
    calendar_path: Path = field(default_factory=lambda: Path(_env(
        "MARKET_CALENDAR_PATH", str(Path(__file__).resolve().parents[1] / "config" / "market_calendar.json"))))


def market_open(now: datetime, cfg: PersonalConfig) -> tuple[bool, str]:
    """NSE session from config/market_calendar.json (same file as Orchestrator's MarketSessionEngine).
    An unverified calendar year counts as closed (fail-safe)."""
    try:
        calendar = json.loads(cfg.calendar_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "CALENDAR_UNAVAILABLE"
    local = now.astimezone(IST)
    day = local.date().isoformat()
    if calendar.get("year") != local.year or not calendar.get("sources"):
        return False, "CALENDAR_UNVERIFIED"
    if local.weekday() >= 5 or day in calendar.get("holidays", []) or \
            day in calendar.get("special_sessions_pending_times", []):
        return False, "MARKET_CLOSED_TODAY"
    if not time.fromisoformat(cfg.session_open) <= local.time() <= time.fromisoformat(cfg.session_close):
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


POSITION_FILTERS = ("all", "open", "closed")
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
    """T-229 §2.7: server-side port of athena/app/client/lib/personal-trades.js positionAdvice (same rules, same
    words; parity: trade_tracker/tests/test_position_verdict.py runs the cases of tests/position-advice.test.js).
    HOLD / TIGHTEN / BOOK / EXIT is advice on the user's own position. None without LTP, entry or stop: never invented.
    The per-trade limit comes from risk.yaml through the Orchestrator levels payload (p["risk"])."""
    lv = p.get("levels") or {}
    ltp, entry, stop, trail = _num(p.get("ltp")), _num(p.get("avg_price")), _num(lv.get("stop")), _num(lv.get("trailing_stop"))
    if ltp is None or stop is None or entry is None:
        return None
    qty = _num(p.get("quantity"))
    short = (qty is not None and qty < 0) or stop > entry
    s = -1 if short else 1
    targets = [t for t in (_num(v) for v in (lv.get("targets") if isinstance(lv.get("targets"), list) else [])) if t is not None]
    risk = p.get("risk") or {}
    limit = _num(risk.get("per_trade_limit"))
    units = None if qty is None else abs(qty)
    active = trail if trail is not None and s * (trail - stop) > 0 else stop
    if s * (ltp - active) <= 0:
        kind = "trailing stop" if trail is not None and active == trail else "stop"
        return {"action": "EXIT", "tone": "bad", "stop": active,
                "headline": f"Exit — LTP {_fmt_price(ltp)} is at or through the {kind} {_fmt_price(active)}"}
    if limit is not None and units:
        open_loss = s * (entry - ltp) * units
        if open_loss >= limit:
            return {"action": "EXIT", "tone": "bad", "stop": active,
                    "headline": f"Exit — open loss {_fmt_rupees(-open_loss)} is beyond the per-trade limit "
                                f"{_fmt_rupees(limit, signed=False)}"}
    reached = sum(1 for t in targets if s * (ltp - t) >= 0)
    if targets and reached == len(targets):
        return {"action": "EXIT", "tone": "good", "stop": active,
                "headline": f"Book the rest — every target reached (T{len(targets)} {_fmt_price(targets[-1])})"}
    if reached > 0:
        keep = trail if trail is not None else entry
        return {"action": "BOOK", "tone": "good", "stop": keep,
                "headline": f"Book part at T{reached}; keep the rest with stop {_fmt_price(keep)}"
                            f"{' (entry)' if trail is None else ' (trailing)'} · next T{reached + 1} "
                            f"{_fmt_price(targets[reached])}"}
    if limit is not None and units and risk.get("within_limit") is False:
        limit_stop = entry - s * (limit / units)
        if s * (limit_stop - active) > 0:
            return {"action": "TIGHTEN", "tone": "warn", "stop": limit_stop,
                    "headline": f"Hold with a tighter stop {_fmt_price(limit_stop)} — the rule stop "
                                f"{_fmt_price(active)} risks {_fmt_rupees(_num(risk.get('rupees_to_stop')), signed=False)}, "
                                f"above the {_fmt_rupees(limit, signed=False)} limit"
                                + (f" · T1 {_fmt_price(targets[0])}" if targets else "")}
    return {"action": "HOLD", "tone": None, "stop": active,
            "headline": f"Hold — stop {_fmt_price(active)}" + (f" · T1 {_fmt_price(targets[0])}" if targets else "")}


def _local(base: str) -> None:
    parsed = urlparse(base)
    if parsed.hostname not in LOCAL_HOSTS or parsed.scheme not in {"http", "https"}:
        raise ValueError("Personal trades use configured local MIA services only")


def position_key(row: dict) -> str:
    return f"{row.get('exchange')}|{row.get('tradingsymbol')}|{row.get('product')}"


def stable_id(key: str, opened_day: str) -> str:
    return sha256(f"{SOURCE}|{key}|{opened_day}".encode()).hexdigest()[:16]


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


class PersonalTracker:
    def __init__(self, repo, cfg: PersonalConfig | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.repo, self.cfg, self.transport = repo, cfg or PersonalConfig(), transport
        self.state: dict[str, Any] = {"last_sync_at": None, "last_sync_status": None, "last_error": None,
                                      "market": None}
        self._lock = asyncio.Lock()
        self._ready = False
        self._last_manual: float | None = None

    # ── storage (Tracker DB through TradeRepository.connect: WAL + busy_timeout) ──
    def initialize(self) -> None:
        if not self._ready:
            with self.repo.connect() as conn:
                conn.executescript(_SCHEMA)
            self._ready = True

    def _open_rows(self, conn) -> dict[str, dict]:
        rows = conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchall()
        return {p["position_key"]: p for p in (json.loads(r["payload"]) for r in rows)}

    def _save(self, conn, pos: dict, now: datetime) -> None:
        conn.execute("INSERT OR REPLACE INTO personal_positions (id, position_key, status, opened_at, first_seen,"
                     " closed_at, updated_at, payload) VALUES (?,?,?,?,?,?,?,?)",
                     (pos["id"], pos["position_key"], pos["status"], pos.get("opened_at"), pos["first_seen"],
                      pos.get("closed_at"), _iso(now), json.dumps(pos, sort_keys=True, allow_nan=False)))

    def _emit(self, conn, pos: dict, type_: str, discriminator: str, price: float | None, now: datetime,
              text: str) -> bool:
        """Insert once; an existing event_id means it was already raised (dedupe across polls and restarts)."""
        event_id = sha256(f"{pos['id']}|{type_}|{discriminator}".encode()).hexdigest()[:24]
        levels = pos.get("levels") or {}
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
                   "levels": {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation", "method",
                                                         "label", "config_version")},
                   "current_stop": pos.get("current_stop"),
                   "message": f"{PREFIX}. {text}"}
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

    # ── upstream HTTP (local MIA services only) ──
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.cfg.http_timeout, transport=self.transport)

    async def _fetch_positions(self, client: httpx.AsyncClient) -> dict:
        _local(self.cfg.athena_base)
        response = await client.get(self.cfg.athena_base + "/broker/kite/positions")
        if response.status_code != 200:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise RuntimeError(f"Athena positions HTTP {response.status_code}: {detail or 'unavailable'}")
        body = response.json()
        if body.get("status") != "AVAILABLE" or not isinstance(body.get("open"), list) \
                or not isinstance(body.get("net"), list):
            raise RuntimeError("Athena positions body incomplete")
        return body

    async def _levels(self, client: httpx.AsyncClient, pos: dict, trail_state: dict | None = None) -> dict:
        _local(self.cfg.orchestrator_base)
        request = {"kind": pos.get("kind"), "tradingsymbol": pos["tradingsymbol"], "underlying": pos.get("underlying"),
                   "side": pos.get("side"), "entry_price": pos.get("avg_price"), "quantity": pos.get("quantity"),
                   "lot_size": pos.get("lot_size"), "opened_at": pos.get("opened_at"), "expiry": pos.get("expiry"),
                   "strike": pos.get("strike"), "option_type": pos.get("option_type"),
                   "instrument_token": pos.get("instrument_token")}
        if trail_state:
            request["trail_state"] = trail_state
        try:
            response = await client.post(self.cfg.orchestrator_base + "/api/orchestrator/levels", json=request)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reasons": [f"Orchestrator levels unreachable ({type(exc).__name__})"]}
        return body if isinstance(body, dict) else {"status": "UNAVAILABLE", "reasons": ["invalid levels body"]}

    # ── one poll ──
    async def sync_once(self, now: datetime | None = None, price_alerts: bool | None = None) -> dict:
        async with self._lock:
            self.initialize()
            now = now or datetime.now(timezone.utc)
            if price_alerts is None:
                price_alerts = market_open(now, self.cfg)[0]
            async with self._client() as client:
                try:
                    body = await self._fetch_positions(client)
                except Exception as exc:  # fail-safe: nothing closes, nothing is emitted
                    self.state.update(last_sync_at=_iso(now), last_sync_status="DEGRADED", last_error=str(exc)[:300])
                    log.warning("personal_positions_unavailable error=%s", type(exc).__name__)
                    return dict(self.state)
                summary = await self._apply(client, body, now, price_alerts)
            self.state.update(last_sync_at=_iso(now), last_sync_status="OK", last_error=None, **summary)
            await self.deliver_pending()
            return dict(self.state)

    def _from_row(self, row: dict) -> dict:
        quantity = row.get("quantity")
        return {"tradingsymbol": row.get("tradingsymbol"), "exchange": row.get("exchange"),
                "instrument_token": row.get("instrument_token"), "kind": row.get("kind"),
                "underlying": row.get("underlying"), "expiry": row.get("expiry"), "strike": row.get("strike"),
                "option_type": row.get("option_type"), "product": row.get("product"), "quantity": quantity,
                "display_name": row.get("display_name"),
                "lot_size": row.get("lot_size"), "lots": row.get("lots"), "avg_price": _num(row.get("average_price")),
                "ltp": _num(row.get("last_price")), "pnl": _num(row.get("pnl")),
                "side": "BUY" if (quantity or 0) > 0 else "SELL"}

    async def _apply(self, client: httpx.AsyncClient, body: dict, now: datetime, price_alerts: bool = True) -> dict:
        opened = closed = 0
        current = {position_key(r): r for r in body["open"] if r.get("quantity")}
        net = {position_key(r): r for r in body["net"]}
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        # Closed: stored OPEN positions missing from a successful read, or whose side flipped.
        for key, pos in stored.items():
            row = current.get(key)
            if row is not None and (row["quantity"] > 0) == (pos["side"] == "BUY"):
                continue
            self._close(pos, net.get(key), now)
            closed += 1
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        for key, row in current.items():
            pos = stored.get(key)
            fresh = self._from_row(row)
            if pos is None:
                first_day = now.astimezone(IST).date().isoformat()
                carried = (row.get("overnight_quantity") or 0) != 0
                pos = {"id": self._new_id(key, first_day), "position_key": key, "source": SOURCE, "status": "OPEN",
                       "first_seen": _iso(now), "opened_at": None if carried else _iso(now),
                       "opened_at_basis": "CARRIED_FROM_EARLIER_SESSION" if carried else "FIRST_SEEN_BY_TRACKER",
                       "levels": None, "levels_at_entry": None, "levels_requested_at": None, "events_seen": [],
                       "targets_hit": 0, "peak": None, "trail_state": None, "current_stop": None, **fresh}
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                    self._emit(conn, pos, "PERSONAL_OPENED", "", pos["ltp"], now,
                               f"{pos['tradingsymbol']} {pos['side']} {abs(pos['quantity'] or 0)} at avg "
                               f"{pos['avg_price']} is now tracked.")
                opened += 1
            else:
                entry_changed = fresh["avg_price"] != pos.get("avg_price") or fresh["quantity"] != pos.get("quantity")
                pos.update(fresh)
                if entry_changed and pos.get("levels"):
                    pos["levels_requested_at"] = None  # position changed: ask again
            await self._ensure_levels(client, pos, now)
            if price_alerts:
                await self._check(client, pos, now)
            else:
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
        return {"open_positions": len(current), "opened": opened, "closed": closed}

    async def _ensure_levels(self, client, pos: dict, now: datetime) -> None:
        asked = _parse(pos.get("levels_requested_at"))
        have = (pos.get("levels") or {}).get("status") == "AVAILABLE"
        if asked and (have or (now - asked).total_seconds() < self.cfg.levels_retry_seconds):
            return
        levels = await self._levels(client, pos)
        pos["levels_requested_at"] = _iso(now)
        if levels.get("status") == "AVAILABLE":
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
        levels, ltp = pos.get("levels") or {}, pos.get("ltp")
        stop, targets = pos.get("current_stop"), levels.get("targets") or []
        entry, initial = pos.get("avg_price"), levels.get("stop")
        if levels.get("status") != "AVAILABLE" or ltp is None or stop is None or entry is None or initial is None:
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        sign = 1 if pos["side"] == "BUY" else -1
        risk = abs(entry - initial)
        name = pos["tradingsymbol"]
        with self.repo.connect() as conn:
            stop_hit = any(e == "STOP_HIT" for e in pos.get("events_seen", []))
            for n, target in enumerate(targets, start=1):
                if n > pos.get("targets_hit", 0) and sign * (ltp - target) >= 0 and not stop_hit:
                    pos["targets_hit"] = n
                    if self._emit(conn, pos, f"TARGET_{n}_HIT", str(target), ltp, now,
                                  f"{name} traded {ltp} — MIA rule target {n} ({target}) reached."):
                        pos["events_seen"].append(f"TARGET_{n}_HIT")
            if not stop_hit and sign * (ltp - stop) <= 0:
                if self._emit(conn, pos, "STOP_HIT", "", ltp, now,
                              f"{name} traded {ltp} — at or through the MIA rule stop {stop}."):
                    pos["events_seen"].append("STOP_HIT")
                stop_hit = True
            elif not stop_hit and risk > 0 and sign * (ltp - stop) <= risk * self.cfg.stop_near_pct_of_risk / 100:
                self._emit(conn, pos, "STOP_NEAR", str(stop), ltp, now,
                           f"{name} at {ltp} is near the MIA rule stop {stop} "
                           f"(within {self.cfg.stop_near_pct_of_risk:g}% of the initial risk).")
            if not stop_hit:
                self._limit_check(conn, pos, levels, ltp, entry, stop, sign, now)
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
            if moved.get("moved") and new_stop is not None and new_stop > stop:
                pos["current_stop"], pos["trail_state"] = new_stop, moved.get("state")
                pos["levels"]["trailing"] = moved
                self._emit(conn, pos, "TRAIL_MOVED", str(new_stop), ltp, now,
                           f"{name}: MIA trailing rule moves the stop from {stop} to {new_stop} (peak {peak}).")
            self._save(conn, pos, now)

    def _limit_check(self, conn, pos: dict, levels: dict, ltp: float, entry: float, stop: float, sign: int,
                     now: datetime) -> None:
        """T-226 (user, 5 Oct: "stoploss and targets — or tell directly to exit"): when the rule stop risks more than
        the per-trade rupee limit (risk.yaml, reported by the Orchestrator with the levels), advise once the stop
        that keeps the loss inside the limit (LIMIT_STOP_ADVISED), and say EXIT once LTP reaches it
        (LIMIT_LOSS_EXIT). Same rule as the card's verdict (lib/personal-trades.js positionAdvice). No orders.
        Re-advised only when the limit stop moves materially (cfg.limit_readvise_pct_of_risk); one EXIT per advice."""
        limit = _num((levels.get("risk") or {}).get("per_trade_limit"))
        units = abs(_num(pos.get("quantity")) or 0)
        if not limit or not units:
            return
        limit_stop = round(entry - sign * limit / units, 2)
        if sign * (limit_stop - stop) <= 0:
            return  # the rule (or trailed) stop already keeps the loss inside the limit
        name = pos["tradingsymbol"]
        advised = _num(pos.get("limit_advised_stop"))
        count = int(pos.get("limit_advisories") or 0)
        material = abs(limit / units) * self.cfg.limit_readvise_pct_of_risk / 100
        if advised is None or abs(limit_stop - advised) >= material:
            # Once per position, again only after a material change (averaging / partial fill). The discriminator
            # is the advisory number, so a restart or a poll never repeats one.
            if self._emit(conn, pos, "LIMIT_STOP_ADVISED", f"advice-{count + 1}", ltp, now,
                          f"{name}: the MIA rule stop {stop} risks more than the per-trade limit Rs {limit:,.0f}; "
                          f"a stop at {limit_stop} keeps the loss inside it."):
                count += 1
            pos["limit_advised_stop"], pos["limit_advisories"] = limit_stop, count
        if sign * (ltp - limit_stop) <= 0:
            self._emit(conn, pos, "LIMIT_LOSS_EXIT", f"advice-{max(count, 1)}", ltp, now,
                       f"EXIT {name}: LTP {ltp} reached {limit_stop}, the loss is at the per-trade limit "
                       f"Rs {limit:,.0f}.")

    def _close(self, pos: dict, net_row: dict | None, now: datetime) -> None:
        exit_price, basis = None, None
        if net_row:
            avg = _num(net_row.get("sell_price") if pos["side"] == "BUY" else net_row.get("buy_price"))
            if avg:
                exit_price, basis = avg, "KITE_DAY_AVERAGE_EXIT"
            pos["broker_realised"] = _num(net_row.get("realised"))
        if exit_price is None and pos.get("ltp") is not None:
            exit_price, basis = pos["ltp"], "LAST_POLLED_LTP"
        pos.update(status="CLOSED", closed_at=_iso(now), exit_price=exit_price, exit_price_basis=basis)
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
                                                 json=json.loads(row["payload"]))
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

    async def worker(self) -> None:
        while True:
            try:
                now = datetime.now(timezone.utc)
                is_open, reason = market_open(now, self.cfg)
                self.state["market"] = reason
                if self.cfg.enabled and is_open:
                    await self.sync_once(now, price_alerts=True)
                elif self.cfg.enabled:
                    last = _parse(self.state.get("last_sync_at"))
                    if last is None or (now - last).total_seconds() >= self.cfg.offhours_seconds:
                        await self.sync_once(now, price_alerts=False)
                    else:
                        await self.deliver_pending()
            except Exception as exc:
                log.warning("personal_trades_worker_failed error=%s", type(exc).__name__)
            await asyncio.sleep(max(self.cfg.poll_seconds, 5))

    # ── read models ──
    def positions(self, now: datetime | None = None, status: str = "all") -> dict:
        """OPEN positions plus today's CLOSED ones. ``status`` (T-229): all (default, unchanged), open or closed."""
        if status not in POSITION_FILTERS:
            raise ValueError(f"status must be one of {', '.join(POSITION_FILTERS)}")
        self.initialize()
        now = now or datetime.now(timezone.utc)
        today = now.astimezone(IST).date().isoformat()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN' OR "
                                "substr(closed_at,1,10) >= ? ORDER BY first_seen", (
                                    (now.astimezone(IST).date() - timedelta(days=1)).isoformat(),)).fetchall()
        items = []
        for pos in (json.loads(r["payload"]) for r in rows):
            if pos["status"] == "CLOSED" and _parse(pos["closed_at"]).astimezone(IST).date().isoformat() != today:
                continue
            if status != "all" and pos["status"] != status.upper():
                continue
            items.append(self._view(pos))
        return {"as_of": _iso(now), "source": SOURCE, "items": items, "sync": dict(self.state), "filter": status,
                "label": "Your positions (personal trades) — MIA rule levels, decision support only, no orders placed"}

    def _view(self, pos: dict) -> dict:
        levels = pos.get("levels") or {}
        risk = levels.get("risk") or {}
        entry, ltp = pos.get("avg_price"), pos.get("ltp")
        sign = 1 if pos.get("side") == "BUY" else -1
        view = {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"], "exchange": pos["exchange"],
                "display_name": pos.get("display_name"),
                "instrument_token": pos.get("instrument_token"), "kind": pos.get("kind"),
                "underlying": pos.get("underlying"), "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                "option_type": pos.get("option_type"), "product": pos.get("product"), "side": pos.get("side"),
                "quantity": pos.get("quantity"), "lots": pos.get("lots"), "lot_size": pos.get("lot_size"),
                "avg_price": entry, "ltp": ltp, "pnl": pos.get("pnl"),
                "pnl_pct": round(sign * (ltp - entry) / entry * 100, 2) if entry and ltp is not None else None,
                "opened_at": pos.get("opened_at"), "opened_at_basis": pos.get("opened_at_basis"),
                "status": pos["status"], "closed_at": pos.get("closed_at"), "exit_price": pos.get("exit_price"),
                "levels": {"status": levels.get("status"), "stop": levels.get("stop"), "targets": levels.get("targets") or [],
                           "trailing_stop": pos.get("current_stop") if pos.get("current_stop") != levels.get("stop") else None,
                           "current_stop": pos.get("current_stop"),
                           "underlying_invalidation": levels.get("underlying_invalidation"),
                           "method": levels.get("method"), "label": levels.get("label"),
                           "config_version": levels.get("config_version"), "reasons": levels.get("reasons") or []},
                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "per_trade_limit": risk.get("per_trade_limit"),
                         "within_limit": risk.get("within_limit"), "reward_risk_t1": risk.get("reward_risk_t1")},
                "events": [{"type": e["event_type"], "at": e["event_timestamp"], "price": e["price"],
                            "message": e["message"]} for e in self.events_for(pos["id"])]}
        view["first_seen"] = pos.get("first_seen")
        # T-229 §2.7: the advisory verdict, computed once here so every UI shows the same words (no orders)
        view["verdict"] = verdict_for(view) if view["status"] == "OPEN" else None
        return view

    def closed_trades(self, start: date, end: date) -> dict:
        from replay_lab.outcomes import costs_for, load_costs
        self.initialize()
        try:
            costs_cfg = load_costs()
        except (OSError, ValueError):
            costs_cfg = None
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions WHERE status='CLOSED'").fetchall()
        items = []
        for pos in (json.loads(r["payload"]) for r in rows):
            closed = _parse(pos["closed_at"]).astimezone(IST)
            if not start <= closed.date() <= end:
                continue
            items.append(self._closed_view(pos, costs_cfg, costs_for))
        items.sort(key=lambda i: i["exit_at"])
        return {"from": start.isoformat(), "to": end.isoformat(), "source": SOURCE, "items": items,
                "costs_config_version": (costs_cfg or {}).get("config_version"),
                "limitations": ["Exit price is Kite's day-average exit when available, else the last polled LTP.",
                                "Net P&L uses config/costs.yaml, which covers bought options only; other kinds "
                                "report gross only.",
                                "Positions closed while the Tracker was not polling close at the next successful "
                                "read."]}

    def _closed_view(self, pos: dict, costs_cfg, costs_for) -> dict:
        sign = 1 if pos.get("side") == "BUY" else -1
        entry, exit_ = pos.get("avg_price"), pos.get("exit_price")
        quantity = abs(pos.get("quantity") or 0) or None
        gross = round(sign * (exit_ - entry) * quantity, 2) if None not in (entry, exit_, quantity) else None
        net, costs, net_reason = None, None, None
        lot = pos.get("lot_size")
        if gross is None:
            net_reason = "entry, exit or quantity unknown"
        elif pos.get("kind") != "OPTION" or pos.get("side") != "BUY":
            net_reason = "costs.yaml covers bought options only"
        elif not lot or quantity % lot or costs_cfg is None:
            net_reason = "lot size or costs config unavailable"
        else:
            costs = costs_for(entry, exit_, int(lot), quantity // int(lot), costs_cfg)
            net = round(gross - costs["total"], 2)
        at_entry = pos.get("levels_at_entry") or {}
        stop = at_entry.get("stop")
        r_multiple = (round(sign * (exit_ - entry) / abs(entry - stop), 2)
                      if None not in (entry, exit_, stop) and entry != stop else None)
        opened, closed = _parse(pos.get("opened_at")), _parse(pos.get("closed_at"))
        types = [e["event_type"] for e in self.events_for(pos["id"])]
        first = next((t for t in types if t in {"TARGET_1_HIT", "STOP_HIT"}), None)
        outcome = ("T1_BEFORE_STOP" if first == "TARGET_1_HIT" else "STOP_FIRST" if first == "STOP_HIT"
                   else "NEITHER" if at_entry else "NO_LEVELS")
        return {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"], "kind": pos.get("kind"),
                "underlying": pos.get("underlying"), "side": pos.get("side"), "product": pos.get("product"),
                "entry_at": pos.get("opened_at"), "entry_at_basis": pos.get("opened_at_basis"), "entry_price": entry,
                "exit_at": pos.get("closed_at"), "exit_price": exit_, "exit_price_basis": pos.get("exit_price_basis"),
                "quantity": quantity, "lot_size": lot, "gross_pnl": gross, "costs": costs, "net_pnl": net,
                "net_pnl_reason": net_reason, "broker_realised": pos.get("broker_realised"),
                "r_multiple": r_multiple,
                "hold_minutes": round((closed - opened).total_seconds() / 60, 1) if opened and closed else None,
                "outcome": outcome, "levels_at_entry": at_entry or None, "events": types}


def personal_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/tracker/personal/positions")
    async def personal_positions(status: str = Query(default="all", pattern="^(open|closed|all)$"),
                                 open_only: bool = False) -> dict[str, Any]:
        """T-229: ``status=open|closed|all`` (default all, as before) or ``open_only=true`` (= status=open)."""
        return await asyncio.to_thread(tracker.positions, None, "open" if open_only else status)

    @router.get("/api/tracker/personal/trades")
    async def personal_trades(from_: date = Query(alias="from"), to: date = Query()) -> dict[str, Any]:
        if to < from_:
            raise HTTPException(422, "'to' is before 'from'")
        return await asyncio.to_thread(tracker.closed_trades, from_, to)

    @router.post("/api/tracker/personal/sync")
    async def personal_sync() -> dict[str, Any]:
        """Force one read (cross-site guard applies; rate-limited by PERSONAL_SYNC_MIN_SECONDS)."""
        import time as _time
        now = _time.monotonic()
        if tracker._last_manual is not None and now - tracker._last_manual < tracker.cfg.sync_min_seconds:
            raise HTTPException(429, "Sync requested too soon; try again shortly")
        tracker._last_manual = now
        return await tracker.sync_once()

    return router
