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
from fastapi import APIRouter, Body, HTTPException, Query

import market_schedule
from trade_tracker import fills_basis

IST = timezone(timedelta(hours=5, minutes=30))
SOURCE = "PERSONAL"
CATEGORY = "PERSONAL_TRADE"
PREFIX = "Your position (personal trade) — MIA rule levels, decision support only, no orders placed"
# R-083 / T-253: LIMIT_STOP_ADVISED and LIMIT_LOSS_EXIT are retired (the rupee budget is sizing information, never a
# stop). They are no longer produced; stored events keep their type and the UI labels them "retired rule".
EVENT_TYPES = ("PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT", "TARGET_n_HIT", "TRAIL_MOVED", "PERSONAL_CLOSED",
               "DAILY_LIMIT_REACHED")
RETIRED_EVENT_TYPES = ("LIMIT_STOP_ADVISED", "LIMIT_LOSS_EXIT")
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
    enabled: bool = field(default_factory=lambda: _env("PERSONAL_TRADES_ENABLED", "true").lower() in {"1", "true", "yes"})
    # T-374 (M-013): stop/target breach latency budget = poll (10 s) + quote age (Athena stamps the fetch, so about 0) +
    # inbox/dashboard poll (15 s) = about 25 s worst case, was 60 + 180 + 15 s.
    poll_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_POLL_SECONDS", 10))
    # Outside the session positions and levels still load (user, 5 Oct: a carried position must show before the
    # open); price alerts (stop/target/trail) only run in session hours, so a stale close never raises one.
    offhours_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_OFFHOURS_SECONDS", 900))
    athena_base: str = field(default_factory=lambda: _env("ATHENA_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/"))
    orchestrator_base: str = field(default_factory=lambda: _env("ORCHESTRATOR_API_BASE_URL",
                                                                "http://127.0.0.1:8001").rstrip("/"))
    inbox_path: str = field(default_factory=lambda: _env("PERSONAL_TRADES_INBOX_PATH",
                                                         "/api/orchestrator/inbox/personal-events"))
    stop_near_pct_of_risk: float = field(default_factory=lambda: _float_env("PERSONAL_STOP_NEAR_PCT_OF_RISK", 25))
    # T-253: price alerts need a quote at most this old, taken inside the session (no alert from a stale or
    # off-session price). The positions read carries one timestamp (Athena's fetch time of last_price).
    quote_max_age_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_QUOTE_MAX_AGE_SECONDS", 30))
    # Standard circuit-breaker convention (trading-domain decision 2): ONE information alert when the day's realised
    # loss reaches the configured daily limit (T-362 / D-006: the OPTIONAL advisory guardrails.yaml daily_loss_rupees,
    # via the levels payload; no limit and no alert while the guardrails are off). Switchable.
    daily_limit_alert: bool = field(
        default_factory=lambda: _env("PERSONAL_DAILY_LIMIT_ALERT", "true").lower() in {"1", "true", "yes"})
    levels_retry_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_LEVELS_RETRY_SECONDS", 300))
    sync_min_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_SYNC_MIN_SECONDS", 10))
    http_timeout: float = field(default_factory=lambda: _float_env("PERSONAL_TRADES_HTTP_TIMEOUT_SECONDS", 10))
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
    """R-083: the per-trade budget as SIZE information only (never a stop or an exit instruction).
    risk_at_stop = held quantity x |average - rule stop|; lots_that_fit = floor(budget / one-lot risk);
    OVER_BUDGET when more lots are held than fit, SKIP_SIZE when even one lot exceeds the budget."""
    lv, risk = p.get("levels") or {}, p.get("risk") or {}
    budget, stop, avg = _num(risk.get("per_trade_limit")), _num(lv.get("stop")), _num(p.get("avg_price"))
    qty = abs(_num(p.get("quantity")) or 0) or None
    lot = _num(p.get("lot_size")) or (1.0 if p.get("kind") == "EQUITY" else None)
    out = {"budget": budget, "risk_at_stop": None, "one_lot_risk": None, "lots_that_fit": None, "flag": None,
           "text": None}
    if None in (stop, avg, qty, lot):
        return out
    per_unit = abs(avg - stop)
    out["risk_at_stop"] = round(per_unit * qty, 2)
    out["one_lot_risk"] = round(per_unit * lot, 2)
    if budget is None or out["one_lot_risk"] <= 0:
        return out
    fit = int(budget // out["one_lot_risk"])
    out["lots_that_fit"] = fit
    if fit < 1:
        out["flag"], out["text"] = "SKIP_SIZE", "skip: one lot exceeds the budget"
    elif qty > fit * lot:
        out["flag"], out["text"] = "OVER_BUDGET", f"over budget: {fit} lots fit"
    return out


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
        self._quote_at: datetime | None = None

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
                   # T-253: alert latency = quote time vs emitted time (the positions read carries one timestamp,
                   # Athena's fetch time of last_price; the Kite quote itself has none).
                   "quote_at": _iso(self._quote_at), "emitted_at": _iso(now),
                   "latency_seconds": round((now - self._quote_at).total_seconds(), 1) if self._quote_at else None,
                   "leg_no": pos.get("leg_no"),
                   "levels": {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation", "method",
                                                         "label", "config_version")},
                   "current_stop": pos.get("current_stop"),
                   "provenance": _provenance(),   # T-365: code commit + effective config id that raised it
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
                   "side": pos.get("side"), "entry_price": pos.get("anchor_entry") or pos.get("avg_price"),
                   "quantity": pos.get("quantity"), "lot_size": pos.get("lot_size"), "opened_at": pos.get("opened_at"), "expiry": pos.get("expiry"),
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
                fills = await self._fetch_fills(client)
                quote_at = _parse(body.get("as_of"))
                self._quote_at = quote_at
                summary = await self._apply(client, body, now, price_alerts, fills, quote_at)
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
                "avg_basis": "KITE_NET_AVERAGE", "ltp": _num(row.get("last_price")),
                "side": "BUY" if (quantity or 0) > 0 else "SELL"}

    # ── fills basis (T-253): legs, averages and P&L come from fills, never from Kite's day-average price ──
    async def _fetch_fills(self, client: httpx.AsyncClient) -> list[dict] | None:
        """Today's executed fills from Athena's read-only trade journal. None when unavailable or unusable: the
        Tracker then keeps Kite's position figures and every fills-derived number is unknown (never 0)."""
        try:
            _local(self.cfg.athena_base)
            response = await client.get(self.cfg.athena_base + "/broker/kite/trade-journal")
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
            flat = None if row.get("quantity") else _num(row.get("realised"))
            price, basis = fills_basis.carry_price(overnight, _num(row.get("average_price")), by_key.get(key, []), flat)
            carries[key] = {"quantity": overnight, "price": price, "basis": basis}
        legs = fills_basis.build_legs(fills, carries)
        for key in list(legs):
            row = net.get(key)
            held = 0
            if legs[key] and legs[key][-1]["status"] == "OPEN":
                last = legs[key][-1]
                held = last["open_quantity"] * (1 if last["side"] == "BUY" else -1)
            if row is None or (row.get("quantity") or 0) != held:
                del legs[key]   # fills and Kite disagree: no fills-based figures for this contract
        return legs

    def _overlay_leg(self, pos: dict, leg: dict | None, ltp: float | None) -> None:
        """Set the per-leg figures from the single fills computation (or leave Kite's, flagged, when no leg)."""
        sign = 1 if pos.get("side") == "BUY" else -1
        qty = abs(pos.get("quantity") or 0)
        if leg is not None:
            pnl = fills_basis.leg_pnl(leg, ltp)
            pos.update(leg_no=leg["leg_no"], avg_price=leg["open_avg"], avg_basis=fills_basis.BASIS,
                       entry_price=leg["entry_avg"], max_quantity=leg["max_quantity"], realised=pnl["realised"],
                       unrealised=pnl["unrealised"], carry_basis=leg.get("carry_basis"),
                       leg_fills=leg["fills"], pnl_basis=fills_basis.BASIS)
            if pos.get("anchor_entry") is None:
                pos["anchor_entry"] = leg["first_entry_price"]
        else:
            avg = pos.get("avg_price")
            # Fills missing or disagreeing with Kite's net quantity: Kite's blended average can be wrong for a
            # re-entered contract (the 5 Oct fault), so no P&L is computed from it. Unknown stays unknown ("—");
            # the average is kept only as the stop/level anchor (review 5 Oct, trade analysis F2).
            pos.update(realised=None, pnl_basis="KITE_NET_AVERAGE_NO_FILLS", unrealised=None)
            if pos.get("anchor_entry") is None:
                pos["anchor_entry"] = avg
        pos["pnl"] = pos.get("unrealised")   # open P&L = (LTP - average) x quantity, the one formula
        pos["leg_pnl"] = (None if pos.get("realised") is None or pos.get("unrealised") is None
                          else round(pos["realised"] + pos["unrealised"], 2))

    def _records_today(self, conn, today: str) -> list[dict]:
        floor = (datetime.fromisoformat(today) - timedelta(days=2)).date().isoformat()
        rows = conn.execute("SELECT payload FROM personal_positions WHERE substr(first_seen,1,10) >= ?",
                            (floor,)).fetchall()
        out = []
        for payload in (json.loads(r["payload"]) for r in rows):
            day = payload.get("session_date") or _parse(payload["first_seen"]).astimezone(IST).date().isoformat()
            if day == today:
                out.append(payload)
        return out

    def _backfill_closed(self, legs: dict[str, list[dict]], net: dict, now: datetime, today: str) -> None:
        """Completed legs of today that have no record yet (first run mid-day, a missed poll): stored silently
        with correct per-leg figures; no alert is raised for history."""
        with self.repo.connect() as conn:
            records = self._records_today(conn, today)
        known = {(r["position_key"], r["leg_no"]) for r in records if r.get("leg_no")}
        legacy = {r["position_key"] for r in records if not r.get("leg_no")}
        for key, key_legs in legs.items():
            if key in legacy or key not in net:
                continue
            for leg in key_legs:
                if leg["status"] != "CLOSED" or (key, leg["leg_no"]) in known:
                    continue
                pos = self._leg_record(key, leg, net[key], now, today)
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
        pos.update(status="CLOSED", closed_at=leg["exit_at"] or _iso(now), exit_price=leg["exit_avg"],
                   exit_price_basis="FILLS_AVERAGE_EXIT", realised=leg["realised"], unrealised=0.0, pnl=0.0,
                   leg_pnl=leg["realised"], avg_price=leg["entry_avg"], entry_price=leg["entry_avg"],
                   closed_quantity=leg["opened_qty"], max_quantity=leg["max_quantity"], leg_no=leg["leg_no"],
                   quantity=sign * leg["opened_qty"], avg_basis=fills_basis.BASIS, pnl_basis=fills_basis.BASIS,
                   leg_fills=leg["fills"], carry_basis=leg.get("carry_basis"),
                   # charges inputs (6 Oct): each executed order's value and the leg's buy/sell turnover
                   order_values=leg.get("order_values"), buy_value=leg.get("buy_value"),
                   sell_value=leg.get("sell_value"))
        if pos.get("anchor_entry") is None:
            pos["anchor_entry"] = leg["first_entry_price"]

    async def _apply(self, client: httpx.AsyncClient, body: dict, now: datetime, price_alerts: bool = True,
                     fills: list[dict] | None = None, quote_at: datetime | None = None) -> dict:
        opened = closed = 0
        today = now.astimezone(IST).date().isoformat()
        current = {position_key(r): r for r in body["open"] if r.get("quantity")}
        net = {position_key(r): r for r in body["net"]}
        legs = self._legs(body, fills, now)
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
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
            self._close(pos, leg, now)
            closed += 1
        if legs:
            self._backfill_closed(legs, net, now, today)
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        for key, row in current.items():
            pos = stored.get(key)
            fresh = self._from_row(row)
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
                self._overlay_leg(pos, leg, fresh["ltp"])
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                    self._emit(conn, pos, "PERSONAL_OPENED", "", pos["ltp"], now,
                               f"{pos['tradingsymbol']} {pos['side']} {abs(pos['quantity'] or 0)} at avg "
                               f"{pos['avg_price']} is now tracked.")
                opened += 1
            else:
                # Adding or reducing size changes the average and quantity only; the levels stay anchored to the
                # leg's first entry (T-253, trade-analysis F5): no re-request, no moved stop or target.
                pos.update(fresh)
                self._overlay_leg(pos, leg, fresh["ltp"])
            await self._ensure_levels(client, pos, now)
            if price_alerts and self._quote_ok(quote_at, now):
                await self._check(client, pos, now)
            else:
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
        self._daily_limit_check(now, today)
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

    async def _ensure_levels(self, client, pos: dict, now: datetime) -> None:
        asked = _parse(pos.get("levels_requested_at"))
        have = (pos.get("levels") or {}).get("status") == "AVAILABLE"
        if asked and (have or (now - asked).total_seconds() < self.cfg.levels_retry_seconds):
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
        trail are ever alerted (R-083)."""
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
                           f"{name}: MIA trailing rule moves the stop from {stop} to {new_stop} (peak {peak}).")
            self._save(conn, pos, now)

    def _daily_limit_check(self, now: datetime, today: str) -> None:
        """DAILY_LIMIT_REACHED: ONE information alert when the day's realised loss reaches the configured daily
        limit. Standard circuit-breaker convention (docs/reviews/2026-10/05-trading-domain.md decision 2): it states
        the fact; it is not an order and blocks nothing. Switchable: PERSONAL_DAILY_LIMIT_ALERT (default on)."""
        if not self.cfg.daily_limit_alert:
            return
        with self.repo.connect() as conn:
            records = self._records_today(conn, today)
        limit = next((v for v in (_num(((r.get("levels") or {}).get("risk") or {}).get("daily_limit"))
                                  for r in records) if v), None)
        day = fills_basis.day_summary(records, today)
        if not limit or day["realised"] is None or day["realised"] > -limit:
            return
        pseudo = {"id": f"DAY-{today}", "tradingsymbol": "ACCOUNT", "exchange": "ALL", "kind": None, "levels": {}}
        with self.repo.connect() as conn:
            self._emit(conn, pseudo, "DAILY_LIMIT_REACHED", today, None, now,
                       f"Realised loss for the day has reached the daily limit of Rs {limit:,.0f} "
                       f"(information only; nothing is blocked and no order is placed).")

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
                       realised=None, unrealised=0.0, pnl=None, leg_pnl=None, pnl_basis="UNKNOWN_NO_FILLS")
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
        items = []
        for pos in (json.loads(r["payload"]) for r in rows):
            if pos["status"] == "CLOSED" and _parse(pos["closed_at"]).astimezone(IST).date().isoformat() != today:
                continue
            if status != "all" and pos["status"] != status.upper():
                continue
            items.append(self._view(pos))
        return {"as_of": _iso(now), "source": SOURCE, "items": items, "sync": dict(self.state), "filter": status,
                "day": self._day(records, today),
                "label": "Your positions (personal trades) — MIA rule levels, decision support only, no orders placed"}

    def _day(self, records: list[dict], today: str) -> dict:
        """THE day summary (fills_basis.day_summary) over today's leg records; entries vs the configured limit is
        information only. Costs come from costs.yaml for bought options (None when any closed leg has none)."""
        limit = next((v for v in (_num(((r.get("levels") or {}).get("risk") or {}).get("max_trades_per_day"))
                                  for r in records) if v), None)
        costs_cfg = self._costs_cfg()
        items = []
        for r in records:
            ch = fills_basis.leg_charges(r, costs_cfg) if r.get("status") == "CLOSED" else None
            items.append({**r, "costs": ch.get("total") if ch else None, "charges": ch})
        return fills_basis.day_summary(items, today, int(limit) if limit else None)

    @staticmethod
    def _costs_cfg():
        try:
            from replay_lab.outcomes import load_costs
            return load_costs()
        except Exception:   # costs are optional: unknown stays unknown
            return None

    @staticmethod
    def _leg_costs(pos: dict, costs_cfg) -> float | None:
        """Charges of a closed leg (fills_basis.leg_charges: per executed order, no modelled slippage)."""
        return fills_basis.leg_charges(pos, costs_cfg).get("total")

    def _view(self, pos: dict) -> dict:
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
                "quantity": pos.get("quantity"), "lots": pos.get("lots"), "lot_size": pos.get("lot_size"),
                "leg_no": pos.get("leg_no"), "max_quantity": pos.get("max_quantity"),
                "avg_price": entry, "avg_basis": pos.get("avg_basis"), "entry_price": pos.get("entry_price"),
                "anchor_entry": pos.get("anchor_entry"), "ltp": ltp,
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
                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "per_trade_limit": risk.get("per_trade_limit"),
                         "within_limit": risk.get("within_limit"), "reward_risk_t1": risk.get("reward_risk_t1")},
                "events": [{"type": e["event_type"], "at": e["event_timestamp"], "price": e["price"],
                            "message": e["message"], "latency_seconds": e.get("latency_seconds"),
                            "retired": e["event_type"] in RETIRED_EVENT_TYPES,
                            "retired_label": "retired rule" if e["event_type"] in RETIRED_EVENT_TYPES else None}
                           for e in self.events_for(pos["id"])]}
        view["user_plan"] = pos.get("user_plan")
        view["first_seen"] = pos.get("first_seen")
        view["anchor_entry"] = pos.get("anchor_entry")
        # R-083: ONE verdict (HOLD / BOOK / EXIT) from the technical stop, trail and targets only; the clients
        # render it. Sizing (budget vs risk at the rule stop) is separate information, never a stop.
        view["verdict"] = verdict_for({**view, "levels": view["levels"]}) if is_open else None
        view["sizing"] = sizing_for({**view, "risk": {"per_trade_limit": risk.get("per_trade_limit")}}) if is_open else None
        return view

    def set_plan(self, position_id: str, stop: float, targets: list[float] | None = None,
                 now: datetime | None = None) -> dict:
        """The user's OWN stop (and optional targets) for an OPEN position (6 Oct: "no stop set" must be fixable in
        the UI). Recorded with its time; used only for the trade's R-multiple and outcome after it closes. It is not
        the MIA rule stop, raises no alert and changes no verdict; it can only be set while the position is open
        (never after the outcome is known)."""
        self.initialize()
        now = now or datetime.now(timezone.utc)
        stop = _num(stop)
        if stop is None or stop <= 0:
            raise ValueError("stop must be a positive price")
        clean = [t for t in (_num(v) for v in (targets or [])) if t is not None and t > 0][:3]
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_positions WHERE id=?", (position_id,)).fetchone()
            if row is None:
                raise LookupError("position not found")
            pos = json.loads(row["payload"])
            if pos.get("status") != "OPEN":
                raise ValueError("a stop can only be recorded while the position is open")
            entry = _num(pos.get("anchor_entry")) or _num(pos.get("avg_price"))
            buy = pos.get("side") == "BUY"
            if entry is not None and ((buy and stop >= entry) or (not buy and stop <= entry)):
                raise ValueError(f"stop must be {'below' if buy else 'above'} the entry {entry:g} to define the risk")
            pos["user_plan"] = {"stop": stop, "targets": clean, "set_at": _iso(now), "entry_at_set": entry,
                                "source": "USER"}
            self._save(conn, pos, now)
        return {"id": position_id, "user_plan": pos["user_plan"]}

    def closed_trades(self, start: date, end: date) -> dict:
        self.initialize()
        costs_cfg = self._costs_cfg()
        costs_for = None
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
                "limitations": ["Per-leg entry, exit and P&L come from the day's fills (FIFO, "
                                f"{fills_basis.BASIS}); Kite's day-average price is never used.",
                                "A closed leg without fills has an unknown P&L (null), never 0.",
                                "Net = gross - charges from config/costs.yaml (brokerage per executed order, STT, "
                                "exchange, SEBI, stamp, GST); no slippage is added to real fills. Options exercise "
                                "STT at expiry is not modelled.",
                                "Outcome NO_STOP_RECORDED: no stop was recorded for the leg (the MIA rule levels "
                                "were unavailable or the leg opened and closed between two reads), so R is unknown."]}

    def _closed_view(self, pos: dict, costs_cfg, costs_for) -> dict:
        sign = 1 if pos.get("side") == "BUY" else -1
        entry, exit_ = pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price"), \
            pos.get("exit_price")
        quantity = abs(pos.get("closed_quantity") or pos.get("quantity") or 0) or None
        gross = pos.get("realised")   # the single fills-based figure; never recomputed from averages here
        lot = pos.get("lot_size")
        charges = fills_basis.leg_charges(pos, costs_cfg)
        costs = charges if charges.get("total") is not None else None
        net = round(gross - charges["total"], 2) if costs is not None and gross is not None else None
        net_reason = None if net is not None else charges.get("reason")
        at_entry = pos.get("levels_at_entry") or {}
        stop, stop_source = at_entry.get("stop"), "MIA_RULE" if at_entry.get("stop") is not None else None
        user_plan = pos.get("user_plan") or {}
        if stop is None and _num(user_plan.get("stop")) is not None:   # the user's own recorded stop
            stop, stop_source = user_plan["stop"], "USER"
        anchor = pos.get("anchor_entry") or entry
        r_multiple = (round(sign * (exit_ - anchor) / abs(anchor - stop), 2)
                      if None not in (anchor, exit_, stop) and anchor != stop else None)
        opened, closed = _parse(pos.get("opened_at")), _parse(pos.get("closed_at"))
        types = [e["event_type"] for e in self.events_for(pos["id"])]
        first = next((t for t in types if t in {"TARGET_1_HIT", "STOP_HIT"}), None)
        # 6 Oct ("outcome is coming as no levels"): the old NO_LEVELS hid WHY. A leg has a stop only when the MIA rule
        # levels were AVAILABLE while it was open; a leg that opened and closed between two reads (backfilled from
        # fills) or whose levels request failed has none. Nothing is invented after the fact.
        has_stop = _num(stop) is not None
        outcome = ("T1_BEFORE_STOP" if first == "TARGET_1_HIT" else "STOP_FIRST" if first == "STOP_HIT"
                   else "NEITHER" if has_stop else "NO_STOP_RECORDED")
        levels = pos.get("levels") or {}
        no_stop_reason = None if has_stop else (
            "opened and closed between two Tracker reads: no levels were requested" if not pos.get("levels_requested_at")
            else "; ".join(str(r) for r in (levels.get("reasons") or [])[:2]) or "MIA rule levels were unavailable")
        return {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"],
                "name": pos.get("display_name") or pos["tradingsymbol"], "kind": pos.get("kind"),
                "underlying": pos.get("underlying"), "side": pos.get("side"), "product": pos.get("product"),
                "leg_no": pos.get("leg_no"),
                "entry_at": pos.get("opened_at"), "entry_at_basis": pos.get("opened_at_basis"), "entry_price": entry,
                "exit_at": pos.get("closed_at"), "exit_price": exit_, "exit_price_basis": pos.get("exit_price_basis"),
                "quantity": quantity, "lot_size": lot, "gross_pnl": gross, "costs": costs, "net_pnl": net,
                "net_pnl_reason": net_reason, "pnl_basis": pos.get("pnl_basis"),
                "r_multiple": r_multiple,
                "hold_minutes": round((closed - opened).total_seconds() / 60, 1) if opened and closed else None,
                "outcome": outcome, "no_stop_reason": no_stop_reason, "stop": stop, "stop_source": stop_source,
                "user_plan": user_plan or None,
                "levels_at_entry": at_entry or None, "events": types,
                "opened_at_utc": pos.get("opened_at"), "lots": (quantity // int(lot)) if lot and quantity and not quantity % int(lot) else None,
                "option_type": pos.get("option_type"), "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                "exchange": pos.get("exchange"), "max_quantity": pos.get("max_quantity"),
                "carried": bool(pos.get("carried"))}


def personal_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/tracker/personal/positions")
    async def personal_positions(status: str = Query(default="open", pattern="^(open|closed|all)$"),
                                 open_only: bool = False) -> dict[str, Any]:
        """``status=open`` (default, T-253: live views show open positions only) | closed | all, or
        ``open_only=true`` (= status=open). The ``day`` block is the single source of the day's numbers."""
        return await asyncio.to_thread(tracker.positions, None, "open" if open_only else status)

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
        """Record the user's own stop (+ optional targets) for an OPEN position (for R and outcome only)."""
        try:
            return await asyncio.to_thread(tracker.set_plan, position_id, body.get("stop"), body.get("targets"))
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

    return router
