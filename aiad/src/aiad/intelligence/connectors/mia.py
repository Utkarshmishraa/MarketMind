"""Read-only connector that pulls market evidence from MIA's existing HTTP API.

AIAD owns all AI logic and all validation, so it fetches and checks the data itself; MIA needs no
changes until its own AI call sites are cleaned up later. The connector can only GET a fixed
allowlist of MIA endpoints, only talks to loopback or private addresses, caps response size, never
follows redirects, never sends credentials, and turns every failure into a short safe message.
Everything returned is validated before AIAD uses it.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from aiad.analytics.trades import TradeRecord
from aiad.intelligence.market import DecisionContext, NiftyContext
from aiad.intelligence.safety import ContextRejected, check_context

DEFAULT_URL = "http://127.0.0.1:8001"
ALLOWED_GET = frozenset({
    "/health",
    "/api/orchestrator/nifty-context",   # T-2144: the NIFTY market context (the old /decision engine is retired)
    "/api/orchestrator/batch/daily",
    "/api/orchestrator/history",
    "/api/orchestrator/ideas",
    "/api/orchestrator/paper-trades",
    "/api/orchestrator/status",
    # review S6 (8 Oct 2026): a compact, projected, read-only summary of the user's own trades today (no fills,
    # no order ids, no account body); never the raw /personal/positions rows.
    "/api/orchestrator/personal/summary",
    # 8 Oct 2026 (live-demo rule): is TEST / replay data available now (outside market hours only)? aiad/api/test_gate.py
    "/api/orchestrator/test-mode",
})
_REVIEW_PATH = re.compile(r"^/api/orchestrator/ideas/[A-Za-z0-9_.:-]{1,120}/review$")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
PAGE = 200
MAX_PAGES = 5


PERSONAL_KEEP = ("available", "reason", "label", "as_of", "date", "day_totals", "exit_source_counts", "open_legs",
                 "closed_legs_latest", "closed_legs_note", "r_basis", "risk_today", "mode")


def ist_day(value: Any) -> str | None:
    """The IST trading date of an ISO timestamp (MIA's decision created_at is UTC; review S9)."""
    if not isinstance(value, str) or not value:
        return None
    from datetime import datetime, timedelta, timezone
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:10] if re.match(r"\d{4}-\d{2}-\d{2}", value) else None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(timezone(timedelta(hours=5, minutes=30))).date().isoformat()


class ConnectorError(Exception):
    """A short message that is safe to show to a user; never contains response bodies or secrets."""


_SERVICE_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")   # a Docker Compose service name: one DNS label, no dots


def validate_base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ConnectorError("MIA URL must be http(s) with a host")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path.strip("/"):
        raise ConnectorError("MIA URL must be just scheme://host:port, with no credentials or path")
    host = parts.hostname
    # T-1881: in the Docker stack MIA is the `decisions` service on the private backend network (compose sets
    # AIAD_MIA_URL=http://decisions:8001). A single-label name is a service on that network, never an internet host;
    # dotted names stay refused. Before this, 127.0.0.1 (the default) pointed at the ai container itself.
    if host != "localhost" and not _SERVICE_NAME.fullmatch(host):
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ConnectorError("MIA URL host must be localhost or a private IP address") from exc
        if not (ip.is_loopback or ip.is_private):
            raise ConnectorError("MIA URL must point at this machine or a private network, not the internet")
    return f"{parts.scheme}://{parts.netloc}"


class MiaConnector:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_base_url(base_url or os.environ.get("AIAD_MIA_URL") or DEFAULT_URL)
        self._timeout = timeout
        self._transport = transport

    # -- transport --------------------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if path not in ALLOWED_GET and not _REVIEW_PATH.match(path):
            raise ConnectorError("that MIA endpoint is not allowed")
        try:
            with httpx.Client(
                base_url=self.base_url, timeout=self._timeout, transport=self._transport,
                follow_redirects=False,
            ) as client, client.stream("GET", path, params=params) as resp:
                if resp.status_code != 200:
                    raise ConnectorError(f"MIA returned HTTP {resp.status_code}")
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ConnectorError("MIA response is larger than the allowed size")
        except httpx.TimeoutException as exc:
            raise ConnectorError("MIA did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise ConnectorError("MIA is not reachable") from exc
        try:
            return json.loads(bytes(body))
        except ValueError as exc:
            raise ConnectorError("MIA returned something that is not JSON") from exc

    # -- validated reads --------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        try:
            data = self._get("/health")
        except ConnectorError as exc:
            return {"reachable": False, "detail": str(exc)}
        report = data if isinstance(data, dict) else {}
        # MIA's health reports per-service states under "platform"; older shapes use "status".
        return {"reachable": True, "status": report.get("status") or report.get("platform")}

    @staticmethod
    def _decision(raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise ConnectorError("MIA decision is not an object")
        try:
            check_context(raw)  # credentials or oversized data from MIA are refused, not forwarded
            DecisionContext.model_validate(raw)
        except ContextRejected as exc:
            raise ConnectorError("MIA data was refused: " + str(exc)) from exc
        except ValueError as exc:
            raise ConnectorError("MIA data is not a valid decision") from exc
        return raw

    def latest_nifty_context(self) -> dict[str, Any]:
        raw = self._get("/api/orchestrator/nifty-context")
        if not isinstance(raw, dict):
            raise ConnectorError("MIA NIFTY context is not an object")
        try:
            check_context(raw)  # credentials or oversized data from MIA are refused, not forwarded
            NiftyContext.model_validate(raw)
        except ContextRejected as exc:
            raise ConnectorError("MIA data was refused: " + str(exc)) from exc
        except ValueError as exc:
            raise ConnectorError("MIA data is not a valid NIFTY context") from exc
        return raw

    def decision_history(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        data = self._get("/api/orchestrator/history", {"limit": max(1, min(limit, PAGE)), "offset": max(0, offset)})
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ConnectorError("MIA history has an unexpected shape")
        out = []
        for item in items:
            try:
                out.append(self._decision(item))
            except ConnectorError:
                continue  # one malformed record does not hide the rest
        return out

    def session_decisions(self, day: str, max_pages: int = 10) -> tuple[list[dict[str, Any]], bool]:
        """Every decision of one IST trading day (review S3: one page of 200 covered ~1.5 h of a session).
        History is newest first; pages are read until a decision from before `day` appears. Returns
        (decisions, complete); complete is False when the page cap stopped the read inside the session."""
        out: list[dict[str, Any]] = []
        for page in range(max_pages):
            data = self._get("/api/orchestrator/history", {"limit": PAGE, "offset": page * PAGE})
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise ConnectorError("MIA history has an unexpected shape")
            older = False
            for item in items:
                when = ist_day(item.get("created_at") if isinstance(item, dict) else None)
                if when is None:
                    continue
                if when < day:
                    older = True
                    continue
                if when != day:
                    continue
                try:
                    out.append(self._decision(item))
                except ConnectorError:
                    continue
            if older or len(items) < PAGE:
                return out, True
        return out, False

    def ideas(self, mode: str = "live", limit: int = 200, session: str | None = None,
              offset: int = 0) -> list[dict[str, Any]]:
        """MIA's alert ideas with their events, for comparison with reference alerts. Read-only.
        `session` (YYYY-MM-DD, IST) asks for the ideas opened on that trading day. `mode="test"` reads MIA's replay
        store (MIA calls it `mode=replay`; `test` was sent before and MIA answered HTTP 422)."""
        if mode not in {"live", "test"}:
            raise ConnectorError("unsupported ideas mode")
        params: dict[str, Any] = {"mode": "replay" if mode == "test" else "live", "limit": max(1, min(limit, PAGE))}
        if offset:
            params["offset"] = max(0, offset)
        if session is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", session):
                raise ConnectorError("session must be YYYY-MM-DD")
            params["session"] = session
        data = self._get("/api/orchestrator/ideas", params)
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ConnectorError("MIA ideas have an unexpected shape")
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                check_context(item)
            except ContextRejected:
                continue  # a record with credential-like content is dropped, not forwarded
            out.append(item)
        return out

    def session_ideas(self, mode: str, session: str, max_pages: int = 5) -> tuple[list[dict[str, Any]], bool]:
        """Every idea opened in one session (review S3: 189 ideas on 8 Oct), paged by 200. (ideas, complete)."""
        out: list[dict[str, Any]] = []
        for page in range(max_pages):
            items = self.ideas(mode=mode, limit=PAGE, session=session, offset=page * PAGE)
            out.extend(items)
            if len(items) < PAGE:
                return out, True
        return out, False

    def personal_summary(self) -> dict[str, Any]:
        """The user's own trades today, as MIA's compact read-only summary (review S6). Only the projected fields
        are kept here as well; a body with credential-like content is refused, never forwarded."""
        data = self._get("/api/orchestrator/personal/summary")
        if not isinstance(data, dict):
            raise ConnectorError("MIA personal summary has an unexpected shape")
        keep = {k: data.get(k) for k in PERSONAL_KEEP if k in data}
        try:
            check_context(keep)
        except ContextRejected as exc:
            raise ConnectorError("MIA personal summary was refused: " + str(exc)) from exc
        return keep

    def raw_items(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Evidence rows for knowledge intake (history, daily reports); credential-like or oversized rows are dropped
        (each row passes ``check_context``, T-473 / review S9d), so one bad row never hides the rest."""
        data = self._get(path, params)
        items = data.get("items", data.get("summaries")) if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ConnectorError("MIA evidence has an unexpected shape")
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                check_context(item)
            except ContextRejected:
                continue
            out.append(item)
        return out

    def idea_review(self, idea_id: str) -> dict[str, Any]:
        """Deterministic review of a closed idea (no narrative). Read-only."""
        data = self._get(f"/api/orchestrator/ideas/{idea_id}/review", {"mode": "live", "narrative": "false"})
        if not isinstance(data, dict):
            raise ConnectorError("MIA review has an unexpected shape")
        return data

    def paper_trades(self, max_records: int = 1000) -> tuple[list[TradeRecord], int]:
        """Return (trades, skipped). Records that cannot be understood are counted, not guessed."""
        records: list[TradeRecord] = []
        skipped = 0
        for page in range(MAX_PAGES):
            try:
                data = self._get("/api/orchestrator/paper-trades", {"limit": PAGE, "offset": page * PAGE})
            except ConnectorError as exc:
                raise ConnectorError(f"MIA could not provide paper trades: {exc}") from exc
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise ConnectorError("MIA trades have an unexpected shape")
            for i, raw in enumerate(items):
                trade = normalize_trade(raw, page * PAGE + i)
                if trade is None:
                    skipped += 1
                else:
                    records.append(trade)
            if len(items) < PAGE or len(records) >= max_records:
                break
        return records[:max_records], skipped


def _payload(raw: dict[str, Any]) -> dict[str, Any]:
    payload = raw.get("payload_json") or raw.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = None
    return payload if isinstance(payload, dict) else {}


def normalize_trade(raw: Any, index: int = 0) -> TradeRecord | None:
    """Map a Trade Tracker row to a TradeRecord, using only fields that are actually present."""
    if not isinstance(raw, dict):
        return None
    extra = _payload(raw)

    def pick(*keys: str) -> Any:
        for source in (raw, extra):
            for key in keys:
                if source.get(key) is not None:
                    return source[key]
        return None

    direction = pick("direction", "option_type")
    if direction not in ("CE", "PE"):
        direction = None
    try:
        return TradeRecord.model_validate({
            "trade_id": str(pick("trade_id", "id") or f"row-{index}"),
            "underlying": str(pick("underlying", "symbol", "instrument") or "NIFTY")[:40],
            "direction": direction,
            "state": str(pick("state", "status") or "UNKNOWN"),
            "mode": pick("mode"),
            "entry_price": pick("entry_price", "entry"),
            "exit_price": pick("exit_price"),
            "pnl_points": pick("pnl_points"),
            "stop": pick("stop", "stop_loss"),
            "lot_size": pick("lot_size"),
            "opened_at": pick("opened_at", "triggered_at", "created_at"),
            "closed_at": pick("closed_at", "exited_at", "updated_at"),
            "regime": pick("regime"),
            "setup_state": pick("setup_state", "setup"),
        })
    except ValueError:
        return None
