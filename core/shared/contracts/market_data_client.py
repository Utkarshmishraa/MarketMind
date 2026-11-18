"""Read-only client helpers for core consumers of the shared Insight market-data API."""
from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import time
from datetime import datetime
from typing import Any

_log = logging.getLogger("history_reads")   # routed to the central Operations collector by shared.observability

# T-2643: the ONE rule for where market-data answers (every service's copy of this env read is deleted; guard
# tests/ops/architecture/test_t2643_market_data_url_one_rule.py). Read on every call, so a test's setenv counts.
BASE_URL_ENV = "INSIGHT_DATA_BASE_URL"
DEFAULT_URL = "http://127.0.0.1:8004"


def base_url() -> str:
    """market-data's base URL: ``INSIGHT_DATA_BASE_URL`` (blanks and a trailing slash removed), else :8004.

    An env value set to blanks gives "" (a caller that validates the host, e.g. ideas' loopback guard, then uses its
    default), exactly as each copy did."""
    return os.getenv(BASE_URL_ENV, DEFAULT_URL).strip().rstrip("/")


def instruments_url(exchange: str) -> str:
    """T-2643: the one URL of market-data's Kite instrument list for ``exchange`` (broker, ideas and research read it)."""
    return f"{base_url()}/api/market/instruments/{exchange.upper()}"


def instrument_rows(payload: Any, exchange: str) -> list[dict]:
    """T-2643: the one check of an instrument-list body: market-data's Kite list of exactly ``exchange``, rows a list.
    Raises ValueError otherwise (each caller maps it to its own error)."""
    if (not isinstance(payload, dict) or payload.get("provider") != "KITE"
            or payload.get("exchange") != exchange.upper() or not isinstance(payload.get("instruments"), list)):
        raise ValueError("Insight data returned an invalid instrument catalogue")
    return payload["instruments"]


async def instruments(client: Any, exchange: str) -> list[dict]:
    response = await client.get(instruments_url(exchange))
    response.raise_for_status()
    return instrument_rows(response.json(), exchange)


def atm_iv_history_url(root: str | None = None) -> str:
    """T-2982: the one URL of market-data's recorded ATM IV per session (the option guide's IV percentile); ``root`` is
    a caller's already-checked market-data base (ideas' loopback guard), else base_url()."""
    return f"{(root or base_url()).rstrip('/')}/api/snapshots/atm-iv-history"


async def atm_iv_history(client: Any, symbol: str, before_day: str, *, root: str | None = None) -> list[float]:
    """T-2982: the recorded ATM IV (percent) of each session before ``before_day``, oldest first. Raises on an HTTP
    error or a body that is not market-data's answer for ``symbol`` (each caller maps it to its own empty history)."""
    response = await client.get(atm_iv_history_url(root), params={"symbol": symbol, "before": before_day})
    response.raise_for_status()
    payload = response.json()
    if (not isinstance(payload, dict) or payload.get("symbol") != symbol.upper()
            or not isinstance(payload.get("days"), list)):
        raise ValueError("market-data returned an invalid ATM IV history")
    return [row["atm_iv"] for row in payload["days"] if isinstance(row, dict) and "atm_iv" in row]


def chain_facts_url(root: str | None = None) -> str:
    """T-3651: the one URL of market-data's option-chain facts known before a moment (market_data/chain_facts.py)."""
    return f"{(root or base_url()).rstrip('/')}/api/snapshots/chain-facts"


async def chain_facts(client: Any, symbol: str, at: str, *, root: str | None = None) -> dict:
    """T-3651: the recorded chain facts of ``symbol`` known before ``at`` (ISO with offset); every missing fact is the
    string UNKNOWN. Raises on an HTTP error or a body that is not market-data's answer for ``symbol``."""
    response = await client.get(chain_facts_url(root), params={"symbol": symbol, "at": at})
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("symbol") != symbol.upper() or payload.get("status") not in ("OK", "UNKNOWN"):
        raise ValueError("market-data returned invalid chain facts")
    return payload


def historical_url(instrument_token: int, interval: str) -> str:
    """T-2643: the one URL of market-data's Kite history read (the one Kite history gateway, owners.yaml candles)."""
    return f"{base_url()}/api/market/historical/{int(instrument_token)}/{interval}"


def recorded_url() -> str:
    """T-3109: market-data's read of what it has already recorded for one stock or index (no Kite call)."""
    return f"{base_url()}/api/market/recorded"


# Owner review brief (Phase 4): what one batch run's history reads cost, counted by the tool from market-data's answers.
# A history answer carries ``read`` (market_data.kite.read_cost): the cache's outcome and the Kite requests the transport
# actually sent for that read. So the run's Kite calls are the transport's own count, never a second guess here; the
# tool adds only what market-data cannot see (its retries, the files it skipped as already complete, its stages).
RUN_COUNTS = ("sent", "retries", "error_answers", "unlabelled", "hits", "partial", "coalesced", "misses", "stream",
              "empty", "rechecks", "skipped", "backfill", "kite_calls", "kite_http_429", "kite_refused", "kite_resent",
              "kite_no_answer", "kite_http_errors", "kite_empty")
HISTORY_RUN: contextvars.ContextVar["HistoryRun | None"] = contextvars.ContextVar("marketmind_history_run",
                                                                                 default=None)


class HistoryRun:
    """One batch run's history reads. ``asked`` = reads sent to market-data less the tool's retries; ``failed`` = error
    answers not followed by a retry; ``kite_calls`` = Kite history requests market-data's transport sent for this run's
    reads (a read that joined another reader's call, or was answered from held days, costs none)."""

    def __init__(self, name: str, clock=time.monotonic) -> None:
        self.name, self.clock = name, clock
        self.started = clock()
        self.counts = dict.fromkeys(RUN_COUNTS, 0)
        self.tokens: set[int] = set()
        self.intervals: set[str] = set()
        self.stages: dict[str, float] = {}
        self.stage_name: str | None = None
        self.stage_at = self.started

    def mark(self, name: str | None) -> None:
        """The run enters stage ``name`` now (None: no stage); the time since the last mark goes to the stage it ends.
        A read made in a stage named ``backfill`` counts as backfill-triggered."""
        now = self.clock()
        if self.stage_name is not None:
            self.stages[self.stage_name] = self.stages.get(self.stage_name, 0.0) + now - self.stage_at
        self.stage_name, self.stage_at = name, now

    @contextlib.contextmanager
    def stage(self, name: str):
        before = self.stage_name
        self.mark(name)
        try:
            yield
        finally:
            self.mark(before)

    def sent(self, token: int, interval: str, reread: bool) -> None:
        self.counts["sent"] += 1
        self.tokens.add(int(token))
        self.intervals.add(interval)
        self.counts["rechecks"] += bool(reread)
        self.counts["backfill"] += self.stage_name == "backfill"

    def answer(self, status: int, payload: Any) -> None:
        """One answer of market-data's history read (any status); ``payload`` its parsed body or None."""
        payload = payload if isinstance(payload, dict) else {}
        read = payload.get("read") if isinstance(payload.get("read"), dict) else None
        if status != 200 or not isinstance(payload.get("candles"), list):
            self.counts["error_answers"] += 1
        else:
            self.counts["empty"] += not payload["candles"]
            if read is None:
                self.counts["unlabelled"] += 1          # a market-data without read costs: its Kite calls are unknown
        if read is None:
            return
        outcome = str(read.get("outcome") or "")
        if outcome.startswith("hit"):
            self.counts["hits"] += 1
        elif outcome == "coalesced":
            self.counts["coalesced"] += 1
        elif outcome == "stream":
            self.counts["stream"] += 1
        elif outcome == "miss":
            self.counts["misses"] += 1
            self.counts["partial"] += bool(read.get("partial"))
        for name in ("kite_calls", "http_429", "refused", "resent", "no_answer", "http_errors", "empty"):
            key = name if name == "kite_calls" else f"kite_{name}"
            self.counts[key] += int(read.get(name) or 0)

    def no_answer(self) -> None:
        self.counts["error_answers"] += 1

    def retry(self) -> None:
        self.counts["retries"] += 1

    def skip(self, n: int = 1) -> None:
        """Reads not made: the stored file already covers what was asked."""
        self.counts["skipped"] += n

    def result(self) -> dict:
        c = self.counts
        return {"asked": c["sent"] - c["retries"], "from_cache": c["hits"], "partly_cached": c["partial"],
                "joined": c["coalesced"], "from_stream": c["stream"], "sent_upstream": c["misses"],
                "kite_calls": c["kite_calls"], "retries": c["retries"],
                "throttled": c["kite_http_429"] + c["kite_refused"], "kite_http_429": c["kite_http_429"],
                "kite_queue_refused": c["kite_refused"], "kite_resent": c["kite_resent"],
                "kite_no_answer": c["kite_no_answer"], "kite_http_errors": c["kite_http_errors"],
                "empty": c["empty"], "failed": max(0, c["error_answers"] - c["retries"]), "rechecks": c["rechecks"],
                "skipped": c["skipped"], "backfill": c["backfill"], "unlabelled": c["unlabelled"],
                "symbols": len(self.tokens), "intervals": sorted(self.intervals),
                "seconds": round(self.clock() - self.started, 1), "stages": self._stage_seconds()}

    def _stage_seconds(self) -> dict[str, float]:
        out = dict(self.stages)
        if self.stage_name is not None:                 # the stage still open
            out[self.stage_name] = out.get(self.stage_name, 0.0) + self.clock() - self.stage_at
        return {name: round(s, 1) for name, s in out.items()}

    def line(self) -> str:
        """The run's one plain-words line (the jobs log); Kite calls are the transport's count, never the reads."""
        r = self.result()
        words = (f"History reads ({self.name}): {r['asked']} asked, {r['from_cache']} from cache, "
                 f"{r['partly_cached']} partly cached, {r['joined']} joined another read, "
                 f"{r['sent_upstream']} sent to Kite; {r['kite_calls']} Kite calls ({r['retries']} retried, "
                 f"{r['throttled']} throttled), {r['empty']} empty, {r['failed']} failed, {r['rechecks']} re-reads, "
                 f"{r['skipped']} skipped as complete, {r['backfill']} backfill; {r['symbols']} symbols, "
                 f"{'+'.join(r['intervals']) or 'no interval'}; {_duration(r['seconds'])}")
        if r["stages"]:
            words += " (" + ", ".join(f"{n} {_duration(s)}" for n, s in r["stages"].items()) + ")"
        if r["unlabelled"]:
            words += f"; {r['unlabelled']} answers carried no cost, so their Kite calls are not counted"
        return words


def _duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


@contextlib.contextmanager
def history_run(name: str, clock=time.monotonic):
    """Count every history read made inside (``historical`` and any reader calling ``note_history_*``); at the end,
    one plain line through shared.observability (printed too when no logging is configured). Nested runs count in
    the outermost one only."""
    outer = HISTORY_RUN.get()
    if outer is not None:
        yield outer
        return
    run = HistoryRun(name, clock)
    token = HISTORY_RUN.set(run)
    try:
        yield run
    finally:
        HISTORY_RUN.reset(token)
        line = run.line()
        _log.info(line, extra={"log_event": "history_run_summary", "log_fields": {"run": name, **run.result()}})
        if not logging.getLogger().handlers:
            print(line, flush=True)


def note_history_sent(token: int, interval: str, reread: bool = False) -> None:
    if (run := HISTORY_RUN.get()) is not None:
        run.sent(token, interval, reread)


def note_history_answer(response: Any, payload: Any = None) -> None:
    """One market-data history answer (an httpx response; ``payload`` its body when already parsed) into the run in
    progress; never raises."""
    run = HISTORY_RUN.get()
    if run is None:
        return
    if payload is None:
        try:
            payload = response.json()
        except Exception:
            payload = None
    run.answer(int(getattr(response, "status_code", 0) or 0), payload)


def note_history_no_answer() -> None:
    if (run := HISTORY_RUN.get()) is not None:
        run.no_answer()


def note_history_retry() -> None:
    if (run := HISTORY_RUN.get()) is not None:
        run.retry()


def note_history_skipped(n: int = 1) -> None:
    if (run := HISTORY_RUN.get()) is not None:
        run.skip(n)


def history_mark(name: str | None) -> None:
    """The run in progress enters stage ``name`` (HistoryRun.mark; a no-op outside a run)."""
    if (run := HISTORY_RUN.get()) is not None:
        run.mark(name)


def history_stage(name: str):
    """A stage of the run in progress (a no-op outside one)."""
    run = HISTORY_RUN.get()
    return run.stage(name) if run is not None else contextlib.nullcontext()


async def historical(client: Any, instrument_token: int, interval: str, start: datetime, end: datetime,
                     *, oi: bool = False, close_reread: bool = False, recheck: bool = False,
                     served: list | None = None) -> list[list]:
    """Candles of one history read. ``served`` (owner decision D2) gets the account ids of the Kite keys market-data
    sent the read on (the body's ``kite_accounts``; none when held days answered it). ``recheck`` (T-2636): the read is
    market-data's corporate-action re-read, fresh from Kite once per token, interval and session for every caller.
    Inside ``history_run`` the read and its answer (the body's ``read`` cost) are counted."""
    note_history_sent(instrument_token, interval, recheck or close_reread)
    try:
        response = await client.get(
            historical_url(instrument_token, interval),
            params={"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"),
                    "oi": oi, **({"close_reread": "true"} if close_reread else {}),
                    **({"recheck": "true"} if recheck else {})},
            headers={"X-MarketMind-Caller": "replay-lab"},   # T-1313: market-data records who used the Kite budget
        )
    except Exception:
        note_history_no_answer()
        raise
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if (run := HISTORY_RUN.get()) is not None:
        run.answer(response.status_code, payload)
    response.raise_for_status()
    if not isinstance(payload, dict) or payload.get("provider") != "KITE" or not isinstance(payload.get("candles"), list):
        raise ValueError("Insight data returned an invalid historical response")
    if served is not None and isinstance(payload.get("kite_accounts"), list):
        served.extend(str(a) for a in payload["kite_accounts"])
    return payload["candles"]


# T-3527: the one leg format and URL of market-data's basket margin CALCULATION (GET /api/kite/basket-margin,
# market_data/basket_margin.py: Kite basket margin calculation, https://kite.trade/docs/connect/v3/margins/, retrieved
# 2026-11-14). The trades hedge pairs and the strategy engine (shared.contracts.strategy_math) both build their legs here.
BASKET_MARGIN_PATH = "/api/kite/basket-margin"
# T-3551: the leg bound of both reads is shared.contracts.kite_api_catalogue.CALCULATION_LEGS.
# T-3551: market-data's charges CALCULATION of hypothetical legs (GET /api/kite/charges/legs, market_data/kite_charges.py:
# Kite's virtual contract note calculation, whose order_id "can be any random string to calculate charges for an
# imaginary order", https://kite.trade/docs/connect/v3/margins/, retrieved 2026-11-14), same leg format with a PRICE.
CHARGES_LEGS_PATH = "/api/kite/charges/legs"


def basket_margin_url() -> str:
    return f"{base_url()}{BASKET_MARGIN_PATH}"


def charges_legs_url() -> str:
    return f"{base_url()}{CHARGES_LEGS_PATH}"


def basket_leg_spec(exchange: str, tradingsymbol: str, side: str, quantity: int, product: str,
                    price: float | None = None) -> str:
    """One basket-margin leg ``EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT[:PRICE]`` (the route checks each value). ValueError
    when a part is empty, the quantity is not a positive whole number or the symbol holds ':'."""
    parts = [str(exchange or "").upper(), str(tradingsymbol or ""), str(side or "").upper(), quantity,
             str(product or "").upper()]
    if (not all(parts[i] for i in (0, 1, 2, 4)) or ":" in parts[1] or isinstance(quantity, bool)
            or not isinstance(quantity, int) or quantity <= 0):
        raise ValueError("a leg needs an exchange, a symbol without ':', a side, a positive whole quantity and a product")
    return ":".join(str(p) for p in parts) + (f":{price:g}" if price is not None else "")
