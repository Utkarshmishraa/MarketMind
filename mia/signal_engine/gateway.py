"""Alert gateway (design D1 / section 3.4): a TRIGGERED signal goes to the Orchestrator, never to a notification.

* HTTP + JSON only. This module imports nothing from the Orchestrator, the server, Insight or the notifier.
* ``observe`` mode (default): the signal is still delivered, flagged ``gateway_mode: observe``; the Orchestrator
  records it for the Engine panel and creates NO idea / inbox item. ``submit``: the Orchestrator may create an
  UNPROVEN idea in the approval inbox. Either way the signal is stored in the engine's own SQLite.
* Idempotent by ``signal_id`` (the Orchestrator answers ``duplicate``); retries only on network errors / 5xx;
  a signal older than ``gateway.max_signal_age_min`` is never (re)sent: a stale entry is worse than none.
* ``deliver`` never raises, never talks to a broker and never calls Telegram.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from market_observability.service_token import service_headers   # T-1190

from . import ENGINE_VERSION
from .types import Signal

FAMILY = "INTRADAY_44EMA_PULLBACK"
# strategy_lab research strategies (config/research_strategies.yaml): delivered for the observed board only, never
# submitted, whatever gateway.mode says, until a strategy is APPROVED with an owner approval (none is).
RESEARCH_FAMILIES = ("S01_ORB", "S02_TREND_PULLBACK", "S03_VOL_COMPRESSION")
_LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}
# Docker Compose DNS names are accepted only for services that belong to this
# stack. Keep this list explicit: a configurable URL must never become an
# arbitrary external delivery target.
_STACK_SERVICE_HOSTS = {"decisions"}
_ALLOWED_GATEWAY_HOSTS = _LOOPBACK | _STACK_SERVICE_HOSTS
RETRY_BACKOFF_S = 2.0
log = logging.getLogger(__name__)


def _finite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def signal_to_payload(sig: Signal, cfg, engine_version: str = ENGINE_VERSION) -> dict:
    bar = sig.trigger_bar
    return {
        "schema_version": 1, "source": "SIGNAL_ENGINE", "mode": "LIVE",
        "signal_id": sig.signal_id, "family": sig.family,
        "family_status": "RESEARCH" if sig.family in RESEARCH_FAMILIES else "UNPROVEN", "calibrated": False,
        "symbol": sig.symbol, "underlying_label": sig.symbol.replace("_", " "), "token": sig.token, "side": sig.side,
        "session": sig.session,
        "trigger_bar": {"tf": bar.tf, "ts_open": bar.ts_open.isoformat(), "o": _finite(bar.o), "h": _finite(bar.h),
                        "l": _finite(bar.l), "c": _finite(bar.c), "v": bar.v, "source": bar.source},
        "trigger_close": _finite(sig.trigger_close), "invalidation": _finite(sig.invalidation), "pdc": _finite(sig.pdc),
        "conditions": [{"id": c.id, "ok": c.ok, "value": _finite(c.value), "threshold": _finite(c.threshold),
                        "label": c.label} for c in sig.conditions],
        "config_hash": sig.config_hash, "engine_version": engine_version,
        "gateway_mode": "observe" if sig.family in RESEARCH_FAMILIES else cfg.gateway.mode,
        "data_quality": sig.data_quality,
    }


def _delivery(status: str) -> str:
    return {"accepted": "ACCEPTED", "duplicate": "DUPLICATE", "observed": "OBSERVED", "blocked": "BLOCKED",
            "refused": "REFUSED"}.get(status, "FAILED")


class Gateway:
    def __init__(self, cfg, client: httpx.AsyncClient | None = None, store=None,
                 clock: Callable[[], datetime] | None = None, sleep: Callable | None = None):
        self.cfg, self.store = cfg, store
        self._client, self._own = client, client is None
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.sleep = sleep or asyncio.sleep
        host = (urlsplit(cfg.gateway.url).hostname or "").lower()
        self.url_ok = host in _ALLOWED_GATEWAY_HOSTS
        self.stats = {"delivered": 0, "failed": 0, "last_delivery": None, "last_error": None}

    async def aclose(self) -> None:
        if self._client is not None and self._own:
            await self._client.aclose()

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=5.0)
        return self._client

    def _remember(self, sig: Signal, delivery: str, response: dict | None) -> None:
        self.stats["last_delivery"] = {"signal_id": sig.signal_id, "delivery": delivery}
        if self.store is None:
            return
        try:
            self.store.save_signal(sig, delivery, response)
        except Exception as exc:       # never let evidence storage break the loop; /health shows it
            self.stats["last_error"] = f"store: {type(exc).__name__}"
            log.warning("signal_store_failed %s", type(exc).__name__)

    async def deliver(self, sig: Signal) -> dict:
        """Returns {"delivery": ..., "response": {...}|None, "attempts": n}. Never raises."""
        try:
            return await self._deliver(sig)
        except Exception as exc:       # defensive: the gateway must never take the engine loop down
            self.stats["failed"] += 1
            self.stats["last_error"] = f"{type(exc).__name__}"
            self._remember(sig, "FAILED", {"error": type(exc).__name__})
            return {"delivery": "FAILED", "response": {"error": type(exc).__name__}, "attempts": 0}

    async def _deliver(self, sig: Signal) -> dict:
        gw = self.cfg.gateway
        if not self.url_ok:
            self.stats["failed"] += 1
            result = {"delivery": "REFUSED", "response": {"reason": "gateway.url host is not an allowed local or stack service"}, "attempts": 0}
            self._remember(sig, result["delivery"], result["response"])
            return result
        payload = signal_to_payload(sig, self.cfg)
        attempts, response, last_error = 0, None, None
        for attempt in range(gw.retries + 1):
            age_min = (self.clock() - (sig.trigger_bar.ts_open + timedelta(minutes=5))).total_seconds() / 60
            if age_min > gw.max_signal_age_min:
                self.stats["failed"] += 1
                result = {"delivery": "STALE", "response": {"reason": f"signal is {age_min:.1f} min old"},
                          "attempts": attempts}
                self._remember(sig, "STALE", result["response"])
                return result
            attempts += 1
            try:
                reply = await self._http().post(gw.url, json=payload, headers=service_headers())   # T-1190
                if reply.status_code < 500 and reply.status_code != 429:
                    body = reply.json() if reply.headers.get("content-type", "").startswith("application/json") else {}
                    status = str(body.get("status", "refused" if reply.status_code >= 400 else "unknown"))
                    delivery = _delivery(status)
                    response = {"http": reply.status_code, **{k: body.get(k) for k in ("status", "idea_id", "reason", "would_be")}}
                    self.stats["delivered" if delivery != "FAILED" else "failed"] += 1
                    self._remember(sig, delivery, response)
                    return {"delivery": delivery, "response": response, "attempts": attempts}
                last_error = f"HTTP {reply.status_code}"
            except (httpx.HTTPError, ValueError) as exc:
                last_error = type(exc).__name__
            if attempt < gw.retries:
                await self.sleep(RETRY_BACKOFF_S)
        self.stats["failed"] += 1
        self.stats["last_error"] = last_error
        response = {"error": last_error}
        self._remember(sig, "FAILED", response)
        return {"delivery": "FAILED", "response": response, "attempts": attempts}
