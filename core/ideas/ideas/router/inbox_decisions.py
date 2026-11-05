"""Ideas router: inbox writes: Tracker events (T-2146: moved out of ideas/router.py build_router unchanged). Puts
decision_snapshot on ctx for the link adoption route.

Owner 5 Nov 2026 ("simplify: once an idea is verified it shows on the Desk"): the approve and reject routes are
retired. Every idea is already followed on paper (the paper ledger and its outcome records); the Desk shows the
verified ones (desk_action TAKE) and folds the rest into "Being tested on paper". Approval rows stored before stay on
disk untouched."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import APIRouter, Body, HTTPException

from ideas.inbox import trade_event_text


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    live = ctx.live

    @router.post("/api/ideas/inbox/events")
    async def accept_event(event: dict = Body(...)):
        """External services (Trade Tracker) submit lifecycle events here for approval."""
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise HTTPException(422, "A stable event_id is required")
        title, message = trade_event_text(event)
        try:
            item = await asyncio.to_thread(lambda: live.inbox.accept(   # T-564: SQLite write off the loop
                event_id=event_id, source="TRACKER", category="TRADE", title=title, message=message, payload=event,
                symbol=event.get("underlying"), event_at=event.get("event_timestamp")))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"status": "accepted", "event_id": item["event_id"], "inbox_status": item["status"]}

    def decision_snapshot(item: dict, gate_mode: str | None, risk_version=None, gate_version=None,
                          now: datetime | None = None) -> dict:
        """T-250 ADR-9: what the person saw when approving (risk-gate verdict + reasons + config version,
        backtest verdict, the levels/contract/message of the card). Stored in the approval row itself.

        T-487 (schema 2): also the live quote the gate judged with its age at approval, the config versions the gate
        ran on (risk.yaml, backtest gate) and the code commit that evaluated it, so the record is read back as stored
        and never recomputed. The link id is added once the link exists (Inbox.amend_snapshot). T-2138: the
        release-source key of the deleted HELD_BACKTEST path is no longer written; older rows keep theirs, unread."""
        from shared.observability.version import build_info
        payload = item.get("payload") or {}
        keep = ("idea_id", "kind", "symbol", "underlying", "side", "decision", "mode", "contract", "entry", "stop",
                "stop_loss", "targets", "target", "target_1", "target_2", "target_3", "trade_setup", "setup", "price",
                "event_type", "backtest_hold")
        at = now or datetime.now(timezone.utc)
        liq = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
        quote = None
        if liq is not None:
            quote = {k: liq.get(k) for k in ("verdict", "source", "as_of", "bid", "ask", "ltp", "spread_pct",
                                             "volume_lots", "oi_lots", "lot_size", "reasons")}
            try:
                age = (at - datetime.fromisoformat(str(liq.get("as_of")).replace("Z", "+00:00"))).total_seconds()
                quote["age_seconds_at_approval"] = round(age, 1)
            except (TypeError, ValueError):
                quote["age_seconds_at_approval"] = None   # no readable quote time: unknown, never zero
        info = build_info("orchestrator")
        # T-501 (T-400 should-fix 3): the risk planned at the decision, stored, so a later review reads what was sized on
        sz = item.get("sizing") if isinstance(item.get("sizing"), dict) else None
        sizing = None if sz is None else {k: sz.get(k) for k in (
            "planned_risk_per_lot", "sized_on", "loss_per_lot_at_stop", "loss_per_lot_all_in",
            "modelled_risk_per_lot", "costs_per_lot", "slippage_per_lot", "slippage_basis",   # T-950: no 1R fields
            "lots_that_fit", "fit", "binding", "unavailable")}
        return {"schema": 2, "captured_at": at.isoformat(), "sizing": sizing,
                "gate_mode": gate_mode,
                "risk_gate": item.get("risk_gate"), "backtest": item.get("backtest"),
                "quote": quote,
                "config": {"risk_yaml_version": risk_version, "backtest_gate_version": gate_version},
                "code": {"commit": info["commit"], "describe": info["describe"]},
                "levels": {k: payload[k] for k in keep if k in payload},
                "card": {"title": item.get("title"), "message": item.get("message"), "event_at": item.get("event_at"),
                         "category": item.get("category"), "segment": item.get("segment")}}

    ctx.decision_snapshot = decision_snapshot
