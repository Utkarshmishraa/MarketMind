"""Signal engine gateway endpoints (R-084 / T-244 / T-245; design docs/designs/T-240-signal-engine.md section 4).

The Market Minds signal engine (a separate process, :8005) POSTs each TRIGGERED signal here. This module never
imports the engine's packages: the contract is HTTP + JSON. Nothing here forwards a notification or touches an
order API. Behaviour:

* ``gateway.mode: observe`` (default, user decision): the signal is recorded and shown, NO inbox item. A dry run still
  records what *would* have happened (``would_be``) so the user can judge before enabling submit. T-3021 (owner 5-6 Nov
  2026, no shadow mode; T-2953 verified only alert): a 44 EMA signal the checks accept is also stored as a PAPER idea
  (notify off, reason paper_trial: visible as Being tested on paper, no inbox card, no alert), so the paper ledger and
  the proof rule can read it. A research strategy stays on the observed board only. T-3074: those paper ideas are capped
  per session and per symbol (ideas.yaml monitoring.engine_paper; a capped signal is recorded and counted, no idea), and
  the entry quote is one no-wait read after the write lock is released (a miss stays MODELLED, labelled).
* T-3144 (OWNER DECISION 6 Nov 2026, docs/DECISIONS.md): a My strategy signal (ideas/my_strategies.py) comes in-process only
  (``router.accept_my_strategy``; the POST refuses it), through these same checks, contract, levels and risk gate, on its own
  candle length, entry window and age limit, outside the engine's idea budget. Accepted, it is a normal alert and card of its own
  family with the owner's plain line, whatever ``gateway.mode``: the owner's decision overrides certified first for these only.
  It never reads Ready through this route: only the one proof rule says that. Switched off in the file: recorded, no idea.
* ``gateway.mode: submit``: the existing machinery names the contract and levels (``options.choose_contract`` /
  ``premium_levels``), the static risk gate is consulted, and an idea of family ``INTRADAY_44EMA_PULLBACK``
  (status UNPROVEN) enters the approval inbox via ``IdeaStore.save_ideas``. Telegram forwarding is untouched.
* Fail closed: REPLAY / wrong schema / non-loopback / browser requests are refused; either side saying "observe"
  wins; stale, out-of-window, banned, contract-less or risk-gate-failing signals are ``blocked`` with the reason.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import quote

import httpx
import yaml
from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator

import shared.session
from config_cache import load_yaml
from shared.contracts.kite_names import INDEX_ROOT_ALIASES, INDEX_SPOT_NAMES, index_root

from ideas.ideas import ban_gate, my_strategies, paper_trials
from ideas.ideas.lifecycle import HOLD_TO_NEXT_OPEN, HOLD_UNTIL, open_idea, stable_id
from ideas.ideas.options import choose_contract, premium_at, premium_levels
from ideas.ideas.series import IST
from ideas.ideas.simulate import contract_payload
from ideas.http_perf import off_loop_json

FAMILY = "INTRADAY_44EMA_PULLBACK"
# strategy_lab research strategies: recorded and shown on the observed board only, never an inbox item.
RESEARCH_FAMILIES = ("S01_ORB", "S02_TREND_PULLBACK", "S03_VOL_COMPRESSION")
_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup
UNPROVEN_LINE = "UNPROVEN: rules not validated on this system (T-246 report pending)"
ENTRY_QUOTE_TIMEOUT_S = 1.0   # T-3074: bound on the one no-wait read of a paper idea's entry (its stream read gives up at 0.5 s)
PAPER_CAPPED = "PAPER_CAPPED"   # T-3074: the reason mark of a signal the paper cap kept from becoming an idea
PAPER_LINE = ("PAPER: being tested on paper (T-3021): never alerts, never Ready to take; judged by the owner's proof rule "
              "after 30 paper ideas")
CONFIG_ENV = "MIA_SIGNAL_ENGINE_CONFIG"
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "signal_engine.yaml"
ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
RATE_ENV = "SIGNAL_POST_RATE_PER_MIN"
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
# T-905 / SSOT-02: derived from the one index-name home (the engine sends "NIFTY FIN SERVICE" since T-896; the old
# two-index copy routed FINNIFTY signals to the wrong root and missed the catalogue)
INDEX_ROOTS = INDEX_ROOT_ALIASES
INDEX_LABELS = INDEX_SPOT_NAMES
_HHMM = re.compile(r"^\d\d:\d\d$")
_SYMBOL = re.compile(r"[A-Z0-9&-]{1,40}")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS engine_signals (
  signal_id TEXT PRIMARY KEY, session TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  bar_open TEXT NOT NULL, received_at TEXT NOT NULL, status TEXT NOT NULL, reason TEXT, idea_id TEXT,
  would_be_json TEXT, payload_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS engine_signals_session ON engine_signals(session, bar_open);
-- T-2125: the observed-signals reads (WHERE status='observed', all sessions) scanned every received signal
CREATE INDEX IF NOT EXISTS engine_signals_status ON engine_signals(status, session);
"""


class ConditionIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(default="", max_length=300)
    ok: bool | None = None
    value: float | None = None
    threshold: float | None = None

    @field_validator("value", "threshold")
    @classmethod
    def finite(cls, v):
        if v is not None and not math.isfinite(v):
            raise ValueError("must be finite")
        return v


class BarIn(BaseModel):
    tf: Literal["5m", "15m", "30m", "45m", "60m"]   # T-3144: a My strategy's candle; the engine sends 5m
    ts_open: datetime
    o: float
    h: float
    l: float
    c: float
    v: float = 0
    source: str = Field(default="TICKS", max_length=32)


class SignalIn(BaseModel):
    schema_version: Literal[1]
    source: Literal["SIGNAL_ENGINE", "MY_STRATEGY"]
    mode: str = Field(max_length=16)
    signal_id: str = Field(min_length=8, max_length=64, pattern=r"^[0-9a-f]+$")
    family: str = Field(pattern=r"^(INTRADAY_44EMA_PULLBACK|S01_ORB|S02_TREND_PULLBACK|S03_VOL_COMPRESSION|MY_[A-Z0-9_]{1,40})$")
    family_status: str = Field(default="UNPROVEN", max_length=16)
    calibrated: bool = False
    symbol: str = Field(min_length=1, max_length=40)
    underlying_label: str | None = Field(default=None, max_length=60)
    token: int | None = None
    side: Literal["CE", "PE"]
    session: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    trigger_bar: BarIn
    trigger_close: float
    invalidation: float
    target_level: float | None = None   # T-3144: a My strategy's own target on the underlying
    pdc: float | None = None
    conditions: list[ConditionIn] = Field(min_length=1, max_length=24)
    config_hash: str = Field(default="", max_length=64)
    engine_version: str = Field(default="", max_length=32)
    gateway_mode: str = Field(default="observe", max_length=16)
    data_quality: dict = Field(default_factory=dict)

    @field_validator("trigger_close", "invalidation")
    @classmethod
    def positive_finite(cls, v):
        if not math.isfinite(v) or v <= 0:
            raise ValueError("must be a positive finite price")
        return v

    @property
    def mine(self) -> bool:
        return my_strategies.is_mine(self.family)

    @property
    def bar_close(self) -> datetime:
        """The trigger candle's close, IST."""
        return self.trigger_bar.ts_open.astimezone(IST) + timedelta(minutes=int(self.trigger_bar.tf[:-1]))


def _hhmm(text: str) -> dtime:
    h, m = text.split(":")
    return dtime(int(h), int(m))


def engine_settings(path: Path | None = None) -> dict:
    """The few engine settings the Orchestrator needs, read straight from signal_engine.yaml (no import of the
    engine package). Unreadable or malformed file -> mode 'observe' with ``error`` set (fail closed)."""
    src = Path(path or os.environ.get(CONFIG_ENV) or DEFAULT_CONFIG)
    try:
        raw = load_yaml(src) or {}   # T-1515: parsed once per file content (the Observed board reads it per view)
        gateway, window = raw["gateway"], raw["rules"]["window"]
        start, end = str(window["start"]), str(window["end"])
        if not (_HHMM.match(start) and _HHMM.match(end)):
            raise ValueError("window must be HH:MM")
        mode = gateway["mode"] if gateway["mode"] in ("observe", "submit") else "observe"
        if path is None:   # runtime only: a machine-local override outside git (signal_mode.py); explicit paths are tests/tools
            from signal_mode import resolve_mode
            mode = resolve_mode(mode)
        return {"mode": mode, "max_ideas": int(gateway["max_ideas_per_session"]),
                "max_age_min": float(gateway["max_signal_age_min"]),
                "window": (_hhmm(start), _hhmm(end)), "error": None}
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        return {"mode": "observe", "max_ideas": 0, "max_age_min": 5.0, "window": (dtime(9, 30), dtime(14, 30)),
                "error": f"{type(exc).__name__}: {exc}"[:200]}


class RateLimiter:
    """Sliding one-minute window; the engine posts a handful of signals a day, so a burst is a bug or an attack."""

    def __init__(self, per_minute: int):
        self.per_minute, self.hits, self.lock = per_minute, deque(), threading.Lock()

    def allow(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self.lock:
            while self.hits and now - self.hits[0] > 60:
                self.hits.popleft()
            if len(self.hits) >= self.per_minute:
                return False
            self.hits.append(now)
            return True


def root_for(symbol: str, label: str | None) -> str:
    """The F&O underlying root used by the instrument catalogue (indices in any alias form: NIFTY, "NIFTY BANK",
    "NIFTY FIN SERVICE" -> FINNIFTY ...; shared.contracts.kite_names)."""
    for candidate in (label, symbol):
        root = index_root(candidate) if candidate else None
        if root:
            return root
    return symbol.strip().upper()


def condition_lines(signal: SignalIn) -> list[str]:
    lines = []
    for c in signal.conditions:
        mark = "✓" if c.ok else "?" if c.ok is None else "✗"
        lines.append(f"{mark} {c.label or c.id}")
    return lines


def wrong_side_invalidation(signal: SignalIn) -> str | None:
    """Audit Q-005: a CE (long underlying) signal's invalidation must sit BELOW the trigger close and a PE (short) one
    ABOVE it. Otherwise ``premium_levels`` silently replaces the mapped stop with the min-risk floor (its ``min()``),
    hiding a broken signal behind a plausible-looking stop. Returns the block reason, or None when the side is right."""
    close, inv = signal.trigger_close, signal.invalidation
    if signal.side == "CE" and inv >= close:
        return f"WRONG_SIDE_INVALIDATION: CE invalidation {inv:g} is not below trigger close {close:g}"
    if signal.side == "PE" and inv <= close:
        return f"WRONG_SIDE_INVALIDATION: PE invalidation {inv:g} is not above trigger close {close:g}"
    return None


def failed_data_quality(signal: SignalIn) -> str | None:
    """T-432 (ML Q-005): the engine's own data-quality report (state.py: gap_open, warm, prefilter) is checked, not just
    carried. A payload that REPORTS a failed check is blocked with the reason; keys the engine did not send are not
    guessed (an older engine without the field is judged by the other gateway checks)."""
    dq = signal.data_quality or {}
    failed = []
    # Fail closed on odd values: only an explicit False gap / True warm / True passed counts as clean.
    if "gap_open" in dq and dq["gap_open"] not in (False, None):
        failed.append("data gap open on the underlying")
    if "warm" in dq and dq["warm"] is not True:
        failed.append("indicators not warm")
    pf = dq.get("prefilter")
    if isinstance(pf, dict) and pf.get("enabled") not in (False, None) and pf.get("passed") is not True:
        failed.append("prefilter not passed")
    return f"DATA_QUALITY_FAILED: {'; '.join(failed)}" if failed else None


def build_reasons(signal: SignalIn, root: str) -> list[str]:
    side_word = "below" if signal.side == "CE" else "above"
    return ([UNPROVEN_LINE] + condition_lines(signal)
            + [f"rule stop on the underlying: {root} {side_word} {signal.invalidation:,.2f}",
               f"engine config {signal.config_hash or 'unknown'} · signal {signal.signal_id}"])


# Blocks caused by a lookup that may succeed a minute later (M-006); every other block is a final verdict.
# BAN_LIST_UNKNOWN: the day's ban list may be loaded later (Retry NSE fetch / manual load).
TRANSIENT_BLOCKS = ("NO_PREMIUM", "NO_CONTRACT", "STALE_PREMIUM", "EVALUATION_ERROR", "BAN_LIST_UNKNOWN")


def evaluation_error(exc: BaseException, limit: int = 200) -> str:
    """T-3251: the block reason of a failed evaluation: the exception's type AND its short message (one line, at most
    ``limit`` characters), so the record says why (a replay's 'DATA_GAP: no recorded 1-minute bars for <contract>' was
    only 'DataGap')."""
    text = " ".join(str(exc).split())[:limit]
    return f"EVALUATION_ERROR: {type(exc).__name__}" + (f": {text}" if text else "")


# T-3252: an NFO option tradingsymbol a block reason names ("NO_PREMIUM: no 1-minute premium for NIFTY26N1025500CE")
OPTION_SYMBOL = re.compile(r"\b([A-Z][A-Z0-9&-]*\d(?:CE|PE))\b")


def session_signal_contracts(store, session: str) -> list[str]:
    """T-3252: every option tradingsymbol the session's engine signals named (any status, blocked included): the
    contract a block reason or would-be reason names. The router's own read of its table (``store.connect()``,
    SELECT only); [] when the store has no engine_signals table yet. The idea contracts come from the idea store."""
    with store.connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='engine_signals'").fetchone():
            return []
        rows = conn.execute("SELECT reason, would_be_json FROM engine_signals WHERE session=?", (session,)).fetchall()
    found: set[str] = set()
    for reason, would_be in rows:
        found.update(OPTION_SYMBOL.findall(str(reason or "")))
        found.update(OPTION_SYMBOL.findall(str(would_be or "")))
    return sorted(found)


def paper_limits(params: dict | None) -> tuple[int, int]:
    """T-3074: (per session, per symbol) of the 44 EMA paper ideas, ideas.yaml ``monitoring.engine_paper``. Unreadable: no
    paper idea (fails closed; the signal is still recorded and shown)."""
    try:
        block = params["monitoring"]["engine_paper"]
        return int(block["max_per_session"]), int(block["max_per_symbol"])
    except (KeyError, TypeError, ValueError):
        return 0, 0


async def read_entry_quote(contract: dict) -> None:
    """T-3021: one quote read at the entry: the read tapes what it gets (liquidity T-827), and the paper ledger counts an
    option idea as live-data evidence only with a recorded quote within a minute of its entry (TAPE), else MODELLED
    (provenance.record_label), which never proves a type. T-3074: the no-wait read (liquidity NO_WAIT_MS, the strike
    probe's path): the stream, the cache, else one background batch that tapes the quote when it lands; nothing waits."""
    from ideas.ideas import liquidity
    await liquidity.prefetch_contract_quotes([contract], background=True)


def build_router(config, service, live, *, now: Callable[[], datetime] | None = None,
                 catalogue: Callable | None = None, premium: Callable | None = None,
                 settings_path: Path | None = None, engine_url: str | None = None,
                 loopback_only: bool = True, rate_per_minute: int | None = None,
                 submit_allowed: Callable[[str], tuple[bool, str]] | None = None,
                 entry_quote: Callable | None = None) -> APIRouter:
    """``service``: IdeasService (catalogue, history, ban list, session engine); ``live``: the LIVE IdeaStore.
    The keyword hooks exist for tests (clock, instrument catalogue, option premium) and default to the real ones."""
    router = APIRouter()
    clock = now or (lambda: datetime.now(timezone.utc))
    try:
        per_minute = int(rate_per_minute if rate_per_minute is not None else os.environ.get(RATE_ENV, "60"))
    except ValueError:
        per_minute = 60
    limiter = RateLimiter(max(1, per_minute))
    state = {"ready": False}
    write_lock = asyncio.Lock()
    if submit_allowed is None:
        from ideas.backtest_summary import family_submit_allowed as submit_allowed
    family_check = submit_allowed

    def ensure() -> None:
        if not state["ready"]:
            with live.connect() as conn:
                conn.executescript(_SCHEMA)
                columns = {row[1] for row in conn.execute("PRAGMA table_info(engine_signals)")}
                for name in ("code_commit", "config_id", "data_source"):   # T-365: stamped on receipt
                    if name not in columns:
                        conn.execute(f"ALTER TABLE engine_signals ADD COLUMN {name} TEXT")
            state["ready"] = True

    async def default_catalogue():
        return await service.catalogue()

    async def default_premium(contract, at: datetime):
        """Latest closed 1-minute option bar at or before ``at`` -> (price, bar_close_time) or None."""
        start = shared.session.fetch_start(at.astimezone(IST).date())     # T-492: open from the schedule
        bars = await service._history(contract.instrument_token, "1m", start, at, True)
        closed = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
        return (closed[-1].close, closed[-1].ts + timedelta(minutes=1)) if closed else None

    get_catalogue = catalogue or default_catalogue
    get_premium = premium or default_premium
    get_entry_quote = entry_quote or read_entry_quote

    def error(status: int, reason: str, body_status: str = "refused") -> JSONResponse:
        return JSONResponse(status_code=status, content={"status": body_status, "reason": reason, "idea_id": None})

    def is_loopback(request: Request) -> bool:
        host = request.client.host if request.client else ""
        return host in LOOPBACK

    def is_browser(request: Request) -> bool:
        h = request.headers
        return bool(h.get("origin")) or any(h.get(k) for k in ("sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest"))

    def record(signal: SignalIn, status: str, reason: str, idea_id: str | None, would_be: dict | None, raw: dict) -> bool:
        from shared.observability import provenance
        from ideas import clock as clk
        prov = provenance.stamp("SIGNAL_ENGINE")   # T-365: the Orchestrator code/config that judged this signal
        provenance.record(live.connect, now=clk.now())   # once per process: the config behind config_id stays resolvable
        try:
            with live.connect() as conn:
                conn.execute(
                    "INSERT INTO engine_signals (signal_id, session, symbol, side, bar_open, received_at, status, reason,"
                    " idea_id, would_be_json, payload_json, code_commit, config_id, data_source)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (signal.signal_id, signal.session, signal.symbol, signal.side, signal.trigger_bar.ts_open.isoformat(),
                     clock().isoformat(), status, reason[:400], idea_id,
                     json.dumps(would_be, separators=(",", ":")) if would_be else None,
                     json.dumps(raw, separators=(",", ":"), default=str), prov["code_commit"], prov["config_id"],
                     prov["data_source"]))
            return True
        except Exception as exc:     # PRIMARY KEY race: a concurrent identical POST won; that is a duplicate
            if "UNIQUE" in str(exc).upper() or "PRIMARY" in str(exc).upper():
                return False
            raise

    def forget_blocked(signal_id: str) -> None:
        with live.connect() as conn:
            conn.execute("DELETE FROM engine_signals WHERE signal_id=? AND status='blocked'", (signal_id,))

    def existing(signal_id: str):
        with live.connect() as conn:
            return conn.execute("SELECT status, reason, idea_id FROM engine_signals WHERE signal_id=?",
                                (signal_id,)).fetchone()

    def accepted_today(session: str) -> int:
        with live.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM engine_signals WHERE session=? AND status='accepted'",
                                (session,)).fetchone()[0]

    def paper_ideas_today(session: str, symbol: str) -> tuple[int, int]:
        """T-3074: the session's recorded paper ideas, all and of this symbol (only a paper idea is observed with an idea)."""
        with live.connect() as conn:
            row = conn.execute("SELECT COUNT(*), COALESCE(SUM(symbol=?), 0) FROM engine_signals"
                               " WHERE session=? AND status='observed' AND idea_id IS NOT NULL",
                               (symbol, session)).fetchone()
        return row[0], row[1]

    async def paper_cap_reason(signal: SignalIn) -> str | None:
        """T-3074: why this accepted signal gets no paper idea, or None. Called under the write lock: the count stays exact."""
        per_session, per_symbol = paper_limits(service.params() if hasattr(service, "params") else None)
        in_session, of_symbol = await asyncio.to_thread(paper_ideas_today, signal.session, signal.symbol)
        if in_session >= per_session:
            return f"{PAPER_CAPPED}: {in_session} paper ideas this session (limit {per_session})"
        if of_symbol >= per_symbol:
            return f"{PAPER_CAPPED}: {of_symbol} {signal.symbol} paper ideas this session (limit {per_symbol})"
        return None

    async def read_paper_entry_quote(signal_id: str, contract: dict) -> None:
        """T-3074: outside the write lock and bounded. A miss leaves the idea MODELLED, labelled; it never fails the signal."""
        try:
            await asyncio.wait_for(get_entry_quote(contract), ENTRY_QUOTE_TIMEOUT_S)
        except Exception:   # the idea and the signal are stored; what failed is logged
            _log.warning("signal_paper_idea_failed signal_id=%s saved=True", signal_id, exc_info=True)

    async def gate_reason(signal: SignalIn, root: str, cfg: dict, at_now: datetime) -> str | None:
        """Why this signal is blocked before any price is read (the checks in verdict order), or None."""
        wrong = wrong_side_invalidation(signal) or failed_data_quality(signal)
        if wrong:
            return wrong
        bar_close = signal.bar_close
        age = (at_now - bar_close).total_seconds() / 60
        if signal.mine:
            mine = my_strategies.load()
            strategy = mine.by_family(signal.family)
            if strategy is None or not mine.enabled or not strategy.enabled:
                return f"SWITCHED_OFF: {signal.family} is off in my_strategies.yaml"
            limit = mine.max_signal_age_min
            window = my_strategies.entry_window(mine, service.params(), bar_close.date(), strategy)
            if window is None:   # an unverified day fails closed (shared.session)
                return f"WINDOW: {bar_close.date()} has no verified session or plan exit"
            if not (window[0] < bar_close <= window[1]) or signal.session != bar_close.date().isoformat():
                return (f"WINDOW: candle close {bar_close:%H:%M} is outside {window[0]:%H:%M}-{window[1]:%H:%M} IST "
                        f"({mine.entry_until_minutes_before_exit:g} min before the plan exit)")
            # T-3165: one position at a time: if the trend still agrees after the exit, the next candle's signal buys a new contract
            if strategy.holds_overnight and await asyncio.to_thread(live.family_holds, signal.family, root):
                return f"HELD: {signal.family} still holds its open idea on {root}"
        else:
            limit = cfg["max_age_min"]
            start, end = cfg["window"]
        if age > limit or age < -1:
            return f"STALE: signal bar closed {age:.1f} min ago (limit {limit:g})"
        if not signal.mine and (not (start <= bar_close.time() <= end) or signal.session != bar_close.date().isoformat()):
            return f"WINDOW: bar close {bar_close:%H:%M} is outside {start:%H:%M}-{end:%H:%M} IST"
        if signal.session != at_now.astimezone(IST).date().isoformat():
            return "WINDOW: signal is not from today's session"
        # T-564: every SQLite read here runs in a worker thread (POST /signals ran them on the event loop)
        if not signal.mine and await asyncio.to_thread(accepted_today, signal.session) >= cfg["max_ideas"]:
            return f"BUDGET: {cfg['max_ideas']} engine ideas already accepted this session"
        # F&O ban (stock derivatives only; indices have no MWPL, see ideas/ban_gate.py): fail closed when unknown.
        ban = await asyncio.to_thread(ban_gate.status, getattr(service, "ban_list", None), at_now.astimezone(IST).date())
        if ban is not None and str(root).upper() not in ban_gate.index_underlyings():
            if root in ban["symbols"]:
                return f"BAN_LIST: {root} is in the F&O ban list" + (f" ({ban['label']})" if ban.get("label") else "")
            if not ban["loaded"]:
                return f"BAN_LIST_UNKNOWN: {ban_gate.unknown_reason(ban['date'])} ({root} stock option)"
        return None

    async def read_pricing(signal: SignalIn, root: str, at_now: datetime) -> tuple:
        """-> (contract, priced, failure). The catalogue and the premium's history call can take seconds, so this runs
        before the write lock (T-3076). A failure is carried to evaluate, which turns it into the transient block."""
        try:
            params = service.params() if hasattr(service, "params") else {}
            _tokens, contracts = await get_catalogue()
            session_date = datetime.fromisoformat(signal.session).date()
            held = my_strategies.load().by_family(signal.family) if signal.mine else None   # T-3168: its tested expiry
            contract = choose_contract(my_strategies.contracts_for(held, contracts.get(root, []), session_date),
                                       signal.trigger_close, signal.side, session_date, params)
            if contract is not None and signal.mine:   # T-3200: when the alert filter is on, it reads this contract's quote: ask before the lock
                from ideas.alerts import service as alert_service
                if (alert_service.inbox_tiers() or {}).get("alert_filter"):
                    await read_paper_entry_quote(signal.signal_id, contract_payload(contract))
            return contract, (await get_premium(contract, at_now) if contract is not None else None), None
        except Exception as exc:
            return None, None, exc

    async def pricing_before_lock(signal: SignalIn, cfg: dict, at_now: datetime) -> tuple | None:
        """T-3076: the pricing of a signal that may still become an idea, None for one the lock will settle without it
        (a duplicate, a signal already blocked). A failed check here is judged and recorded under the lock."""
        root = root_for(signal.symbol, signal.underlying_label)
        try:
            prior = await asyncio.to_thread(existing, signal.signal_id)
            settled = prior is not None and not (prior["status"] == "blocked"
                                                 and str(prior["reason"]).startswith(TRANSIENT_BLOCKS))
            if settled or await gate_reason(signal, root, cfg, at_now):
                return None
        except Exception:
            _log.warning("signal_precheck_failed signal_id=%s", signal.signal_id, exc_info=True)
            return None
        return await read_pricing(signal, root, at_now)

    async def evaluate(signal: SignalIn, cfg: dict, at_now: datetime, pricing: tuple | None):
        """-> (status, reason, idea_or_None). status is 'accepted' (an idea is ready to save) or 'blocked'. Runs under the
        write lock: the budget is counted here, the price comes from ``pricing`` read before it."""
        root = root_for(signal.symbol, signal.underlying_label)
        blocked = await gate_reason(signal, root, cfg, at_now)
        if blocked:
            return "blocked", blocked, None
        # None only when the checks changed between the two looks (a ban list that loaded meanwhile): a rare short hold.
        contract, priced, failure = pricing or await read_pricing(signal, root, at_now)
        if failure is not None:
            raise failure
        bar_close = signal.bar_close
        params = service.params() if hasattr(service, "params") else {}
        session_date = datetime.fromisoformat(signal.session).date()
        if contract is None:
            return "blocked", f"NO_CONTRACT: no eligible {root} {signal.side} contract", None
        if priced is None:
            return "blocked", f"NO_PREMIUM: no 1-minute premium for {contract.tradingsymbol}", None
        entry, priced_at = priced
        if (at_now - priced_at).total_seconds() / 60 > (my_strategies.load().max_signal_age_min if signal.mine else cfg["max_age_min"]):
            return "blocked", f"STALE_PREMIUM: last {contract.tradingsymbol} premium is older than the signal limit", None
        held = my_strategies.load().by_family(signal.family) if signal.mine else None
        levels = premium_levels(entry, signal.trigger_close, signal.invalidation, contract, bar_close, params,
                                far_backstop=bool(held and held.holds_overnight))   # T-3199
        if levels is None:
            return "blocked", f"LEVELS: premium levels unavailable for {contract.tradingsymbol}", None
        family = signal.family if signal.mine else FAMILY
        targets = list(levels.targets)
        if signal.mine and signal.target_level:   # T-3144: the setup's own target, mapped to the premium as the stop is
            own = premium_at(signal.target_level, contract, bar_close, levels.implied_vol, params)
            if own is not None and own > levels.entry:
                targets = [own]
        idea = open_idea(
            idea_id=stable_id(family, root, signal.side, signal.session, signal.trigger_bar.ts_open.isoformat()),
            kind="OPTION", symbol=root, side="BUY", family=family, horizon="OPTION", entry=levels.entry,
            entry_at=bar_close, stop=levels.stop, targets=targets,
            reasons=build_reasons(signal, root) + [f"IV {levels.implied_vol * 100:.0f}%, delta {levels.delta}"],
            opened_session=session_date, contract=contract_payload(contract),
            underlying_invalidation=signal.invalidation)
        from ideas.ideas.evidence import entry_evidence
        first = idea.events[0].detail
        first["evidence"] = entry_evidence(entry=levels.entry, stop=levels.stop, targets=targets,
                                           lot_size=contract.lot_size, underlying_price=signal.trigger_close)
        first["engine_signal"] = {"signal_id": signal.signal_id, "config_hash": signal.config_hash,
                                  "family_status": "UNPROVEN", "calibrated": False,
                                  "conditions": [c.model_dump() for c in signal.conditions]}
        if signal.mine:   # T-3144: the owner's plain line first, the setup's name and evidence on the card and the alert
            mine = my_strategies.load()
            detail = my_strategies.detail_of(mine.by_family(signal.family), mine.line)
            first[my_strategies.DETAIL_KEY] = detail
            held = mine.by_family(signal.family)
            if held.holds_to_next_open:   # T-3164
                idea.exit_state[HOLD_TO_NEXT_OPEN] = True
            elif held.hold_sessions:      # T-3165
                idea.exit_state[HOLD_UNTIL] = held.exit_session(session_date).isoformat()
            idea.reasons[0] = detail["line"]
            idea.reasons.insert(1, f"{my_strategies.NAME_LINE}{detail['name']}. {mine.by_family(signal.family).evidence}")
        # Static risk gate (T-181/T-198) before the inbox: a BLOCK is shown here with its reasons, no inbox row.
        from ideas.ideas import risk_gate
        gate_config, _ = await asyncio.to_thread(risk_gate.load_config)
        verdict = risk_gate.evaluate({"idea_id": idea.idea_id, "event_type": "NEW_IDEA", "kind": "OPTION",
                                      "entry": levels.entry, "stop": levels.stop, "targets": targets,
                                      "contract": idea.contract, "at": bar_close.isoformat()}, {}, gate_config)
        if verdict.get("verdict") == "BLOCK":
            return "blocked", "RISK_GATE: " + "; ".join(verdict.get("reasons") or ["blocked"]), None
        return "accepted", f"{contract.label} @ {levels.entry:g}", idea

    async def handle(raw: dict) -> JSONResponse:
        try:
            signal = SignalIn.model_validate(raw)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first.get("loc", ()))
            return error(422, f"invalid payload at {where}: {first.get('msg')}")
        if signal.mode != "LIVE":
            return error(422, f"mode {signal.mode!r} refused: only LIVE signals enter the live store")
        if getattr(live, "mode", None) != "LIVE":
            return error(422, "the live store is not in LIVE mode")
        await asyncio.to_thread(ensure)
        response, quote_contract = await decide(signal, raw)
        if quote_contract is not None:   # T-3074: the lock is free again, so a slow read never holds the next signal
            await read_paper_entry_quote(signal.signal_id, quote_contract)
        return response

    async def decide(signal: SignalIn, raw: dict) -> tuple[JSONResponse, dict | None]:
        """One signal under the write lock -> (the answer, the contract of a new paper idea whose entry quote to read)."""
        cfg = engine_settings(settings_path)
        at_now = clock()
        pricing = await pricing_before_lock(signal, cfg, at_now)   # T-3076: a slow read never holds the next signal
        async with write_lock:       # one signal at a time: budget counting and idempotency stay exact
            prior = await asyncio.to_thread(existing, signal.signal_id)
            if prior is not None and prior["status"] == "blocked" and str(prior["reason"]).startswith(TRANSIENT_BLOCKS):
                # T-374 (M-006): a transient dependency failure (premium/contract lookup, evaluation error) is not a
                # permanent verdict: the engine's own STALE bound is the only expiry, so the same signal is re-evaluated.
                await asyncio.to_thread(forget_blocked, signal.signal_id)
                prior = None
            if prior is not None:
                return JSONResponse({"status": "duplicate", "idea_id": prior["idea_id"],
                                     "reason": f"already {prior['status']}", "previous_status": prior["status"]}), None
            # T-3144: a My strategy is the owner's own decision, whatever the engine's mode (docs/DECISIONS.md)
            observe = not signal.mine and (cfg["mode"] != "submit" or signal.gateway_mode != "submit"
                                           or signal.family in RESEARCH_FAMILIES)       # research is never submitted
            refused = None
            if not observe and not signal.mine:   # T-1776: submit (yaml or machine override) also needs a certified, owner-approved family
                ok, why_not = await asyncio.to_thread(family_check, signal.family)
                if not ok:
                    observe, refused = True, f"SUBMIT_REFUSED: {why_not}; recorded and shown only, no inbox item"
                    _log.warning("signal_submit_refused family=%s reason=%s", signal.family, why_not)
            try:
                status, reason, idea = await evaluate(signal, cfg, at_now, pricing)
            except Exception as exc:     # an unexpected failure must never create an idea
                status, reason, idea = "blocked", evaluation_error(exc), None
            would_be = {"status": status, "reason": reason}
            if observe:
                why = ("research strategy (SHADOW): recorded and shown only, no inbox item"
                       if signal.family in RESEARCH_FAMILIES else "observe mode: recorded and shown only, no inbox item")
                if refused:
                    why = refused
                if cfg["error"]:
                    why = "CONFIG_UNREADABLE: observing (fail closed)"
                paper_id = None
                if idea is not None and signal.family == FAMILY and not cfg["error"]:
                    capped = await paper_cap_reason(signal)
                    if capped:   # T-3074: recorded and counted as before, no idea, no quote
                        why = f"{why}; {capped}"
                        _log.info("signal_paper_capped signal_id=%s reason=%s", signal.signal_id, capped)
                    else:
                        # T-3021: the idea first, then the marker (T-374). It never alerts: no inbox row, no slot, no arbiter.
                        idea.notify = False
                        idea.silent_reasons["*"] = paper_trials.silent_reason(FAMILY)
                        idea.reasons.insert(0, PAPER_LINE)
                        try:
                            await asyncio.to_thread(live.save_ideas, [idea], None, None, at_now)
                            paper_id = idea.idea_id
                        except Exception:   # the signal is still recorded and shown; what failed is logged
                            _log.warning("signal_paper_idea_failed signal_id=%s saved=False", signal.signal_id, exc_info=True)
                await asyncio.to_thread(record, signal, "observed", why, paper_id, would_be, raw)
                return (JSONResponse({"status": "observed", "idea_id": paper_id, "reason": why, "would_be": would_be}),
                        idea.contract if paper_id else None)
            if idea is None:
                await asyncio.to_thread(record, signal, "blocked", reason, None, None, raw)
                return JSONResponse({"status": "blocked", "idea_id": None, "reason": reason}), None
            # T-374 (M-006): the idea is written FIRST (an idempotent upsert by idea_id) and the engine_signals marker
            # second, so a crash between the two leaves a retryable signal, never an "accepted" row without an idea.
            await asyncio.to_thread(live.save_ideas, [idea], None, None, at_now)
            if not await asyncio.to_thread(record, signal, "accepted", reason, idea.idea_id, None, raw):
                return JSONResponse({"status": "duplicate", "idea_id": idea.idea_id, "reason": "concurrent duplicate"}), None
            # T-3144: the entry's real quote, read when the lock is free: the forward record counts only a recorded fill
            return (JSONResponse({"status": "accepted", "idea_id": idea.idea_id, "reason": reason}),
                    idea.contract if signal.mine else None)

    @router.post("/api/ideas/signals")
    @router.post("/api/ideas/signals/intraday")
    async def post_signal(request: Request, body: dict = Body(...)):
        # T-1110 (owner approved 22 Oct 12:30; live: engine_signals 0 rows, every delivery REFUSED): under Docker the
        # signal engine posts from the live-signals container, never loopback. A caller holding the machine's service
        # token (T-1190) is the engine on the backend network; anything else still needs loopback.
        from shared.observability.service_token import token_ok
        if loopback_only and not is_loopback(request) and not token_ok("POST", request.headers):
            return error(403, "signals are accepted from the loopback interface or with the service token only")
        if is_browser(request):
            return error(403, "browser requests are not accepted on the signal gateway")
        if str(body.get("source")) == my_strategies.SOURCE or my_strategies.is_mine(body.get("family")):
            return error(403, "a My strategy signal comes from the ideas service's own pass only")
        if not limiter.allow():
            return error(429, "rate limit exceeded", "refused")
        return await handle(body)

    def today_rows(session: str) -> list[dict]:
        with live.connect() as conn:
            rows = conn.execute("SELECT * FROM engine_signals WHERE session=? ORDER BY bar_open, signal_id",
                                (session,)).fetchall()
        out = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            out.append({"signal_id": row["signal_id"], "session": row["session"], "symbol": row["symbol"],
                        "side": row["side"], "bar_open": row["bar_open"], "received_at": row["received_at"],
                        "status": row["status"], "reason": row["reason"], "idea_id": row["idea_id"],
                        "would_be": json.loads(row["would_be_json"]) if row["would_be_json"] else None,
                        "trigger_close": payload.get("trigger_close"), "invalidation": payload.get("invalidation"),
                        "pdc": payload.get("pdc"), "conditions": payload.get("conditions") or [],
                        "config_hash": payload.get("config_hash"), "family": payload.get("family") or FAMILY, "family_status": "UNPROVEN",
                        "code_commit": row["code_commit"] if "code_commit" in row.keys() else None,
                        "config_id": row["config_id"] if "config_id" in row.keys() else None,
                        "calibrated": False})
        return out

    @router.get("/api/ideas/signals")
    async def get_signals(session: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        await asyncio.to_thread(ensure)
        day = session or clock().astimezone(IST).date().isoformat()
        cfg = engine_settings(settings_path)
        rows = await asyncio.to_thread(today_rows, day)
        counts = {"observed": 0, "accepted": 0, "blocked": 0, "paper_capped": 0}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            counts["paper_capped"] += PAPER_CAPPED in (r["reason"] or "")   # T-3074: also counted as observed
        return {"session": day, "mode": cfg["mode"], "family": FAMILY, "family_status": "UNPROVEN", "calibrated": False,
                "counts": counts, "signals": rows,
                "notice": "UNPROVEN · UNCALIBRATED rules, not validated on this system. Decision support only."}

    @router.get("/api/ideas/signal-engine")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def collector(session: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """The only thing the dashboard calls: engine /health (2 s timeout) plus today's signals."""
        base = (engine_url or os.environ.get(ENGINE_URL_ENV) or "http://127.0.0.1:8005").rstrip("/")
        from ideas.loopback_url import service_client, within

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(2.0) as client:
                reply = await client.get(f"{base}/health")
                reply.raise_for_status()
                return reply.json()
        try:
            health = await within(call(), 2.0)
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            health = {"status": "DISABLED", "reason": "ENGINE_UNREACHABLE"}
        listing = await get_signals(session)
        return {"health": health, "signals": listing}

    def engine_base() -> str:
        return (engine_url or os.environ.get(ENGINE_URL_ENV) or "http://127.0.0.1:8005").rstrip("/")

    async def engine_get(path: str):
        """Loopback GET to the engine (R-088 scanner / indicators). -> (status, json) or None when :8005 is down or unreadable."""
        from ideas.loopback_url import service_client, within

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(3.0) as client:
                reply = await client.get(f"{engine_base()}{path}")
                return reply.status_code, reply.json()
        try:
            return await within(call(), 3.0)
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            return None

    @router.get("/api/ideas/scanner")
    async def scanner_proxy():
        """Display-only scanner lists from the engine. Engine down -> 200 with a stale-shaped body and engine: UNREACHABLE."""
        got = await engine_get("/scanner")
        if got is None or got[0] != 200 or not isinstance(got[1], dict):
            return JSONResponse(status_code=200, content={
                "engine": "UNREACHABLE", "stale": True, "reason": "ENGINE_UNREACHABLE", "mode": "observe",
                "session_open": False, "as_of": clock().astimezone(IST).replace(microsecond=0).isoformat(),
                "thresholds": {}, "universe": 0, "ticking": 0, "context": [],
                "counts": {"rising": 0, "falling": 0, "flat": 0, "breakout": 0, "breakdown": 0},
                "rising": [], "falling": [], "breakouts": [], "breakdowns": []})
        return got[1]

    @router.get("/api/ideas/indicators/{symbol}")
    async def indicators_proxy(symbol: str):
        sym = symbol.strip().upper()
        if not _SYMBOL.fullmatch(sym):
            return JSONResponse(status_code=422, content={"error": "INVALID_SYMBOL", "detail": "symbol must match [A-Z0-9&-]{1,40}"})
        got = await engine_get(f"/indicators/{quote(sym, safe='')}")
        if got is None or not isinstance(got[1], dict):
            return JSONResponse(status_code=502, content={"engine": "UNREACHABLE", "symbol": sym, "reason": "ENGINE_UNREACHABLE"})
        return JSONResponse(status_code=got[0] if got[0] in (200, 404, 422) else 502, content=got[1])

    async def accept_my_strategy(raw: dict) -> dict:
        """T-3144: one signal of IdeasService's My strategy pass through this route -> {status, idea_id, reason}."""
        return json.loads((await handle(raw)).body)

    router.accept_my_strategy = accept_my_strategy
    router.ensure_schema = ensure   # T-948: api.py's startup creates engine_signals, so a first GET finds it made
    return router
