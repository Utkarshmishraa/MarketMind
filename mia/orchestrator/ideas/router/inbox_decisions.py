"""Ideas router: inbox writes: Tracker events, approve and reject (T-2146: moved out of ideas/router.py build_router
unchanged). Puts decision_snapshot on ctx for the link adoption route."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from orchestrator.ideas.read_views import FULL_STATUSES
from orchestrator.ideas.service import IdeasService
from orchestrator.ideas.store import IdeaStore
from orchestrator.inbox import INFO_ONLY, trade_event_text


class Decision(BaseModel):
    note: str = Field(default="", max_length=500)


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    live, service, store_for, catalogue_snapshot = ctx.live, ctx.service, ctx.store_for, ctx.catalogue_snapshot
    annotate_gate, approval_decision, desk_watch_reason = ctx.annotate_gate, ctx.approval_decision, ctx.desk_watch_reason

    @router.post("/api/orchestrator/inbox/events")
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

    def from_this_pc(request: Request) -> None:
        """T-1768: approve / reject act only on a write from this PC (the web proxy's loopback marker); the phone views."""
        from market_observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc as marked
        if not marked(request.headers):
            raise HTTPException(403, VIEW_ONLY_REFUSAL)

    @router.post("/api/orchestrator/inbox/{event_id}/approve", dependencies=[Depends(from_this_pc)])
    async def approve(event_id: str, mode: str = "live", body: Decision | None = None):
        body = body or Decision()
        from orchestrator.ideas import monitor, risk_gate
        if mode == "live":   # T-229: an item whose window has passed lapses (with its reason) instead of approving
            try:
                lapsed = await asyncio.to_thread(monitor.check_before_approval, live, event_id, None,
                                                 catalogue_snapshot()[0])
            except monitor.MonitoringConfigError as exc:
                raise HTTPException(409, "Monitoring config invalid; approvals are refused until it is fixed: "
                                         f"{exc}") from exc
            if lapsed:
                raise HTTPException(409, f"Lapsed: {lapsed}. This item is no longer actionable.")
        risk, risk_version = await asyncio.to_thread(risk_gate.load_config)
        gate = risk.get("idea_gate") if isinstance(risk.get("idea_gate"), dict) else {}
        current = await asyncio.to_thread(store_for(mode).inbox.get, event_id)   # T-564: SQLite off the loop
        status = (current or {}).get("status")
        if status == INFO_ONLY:   # T-225 enforce, backtest_gate.index_plan: info_only
            raise HTTPException(409, "Information only (risk.yaml backtest_gate.index_plan: info_only): the NIFTY "
                                     "09:30 plan has no backtest and cannot be approved.")
        # T-250 ADR-9: the verdicts shown at this moment are always evaluated (fresh) so they are stored with the approval.
        # T-362 (fail closed, I-001/Q-001..Q-003/Q-011/X-R-001): approval needs a positive result, not the absence of
        # a negative one. REFUSED (no live quote on an option, INVALID_LEVELS, a hard FAIL such as the ban list or a
        # live price past the stop, a notice, risk.yaml unreadable) is never approvable.
        store = store_for(mode)
        annotated = None
        if current is not None:
            annotated = [dict(current)]
            await annotate_gate(store, annotated, mode, full=lambda _item: True, use_cache=False)   # T-566: fresh
            from replay_lab.backtest.gate_store import gate_config_version
            try:
                live_gate_version = await asyncio.to_thread(gate_config_version)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("approval_gate_version_failed error=%s", type(exc).__name__)
                live_gate_version = None
            decision = approval_decision(annotated[0], gate, mode, risk_version is not None,
                                          risk.get("backtest_gate"), live_gate_version)
            if decision["never"]:
                raise HTTPException(409, "Not approvable: " + "; ".join(decision["never"]) + ".")
            if (status in FULL_STATUSES and (current.get("payload") or {}).get("idea_id")
                    and (watch := desk_watch_reason(annotated[0], gate)) is not None):
                # T-2127 (from T-2111, owner 28 Oct): ONE rule for approving: only a card the Desk's take-or-watch rule
                # (desk_action.py, never re-implemented here) judges TAKE is approvable. A WATCH card (held by the
                # backtest, a risk-gate BLOCK or UNAVAILABLE, a thin quote, not triggered, unproven) is refused with its
                # watch_reason and no written reason releases it. Before, a direct POST approved a WATCH row with a
                # written override reason (the HELD_BACKTEST and OVERRIDE paths, deleted here: a TAKE card has no
                # override line) although the Desk showed it as "Watch only - do not trade" with no Approve.
                raise HTTPException(409, f"Not approvable: Watch only - do not trade: {watch}.")
        snapshot = decision_snapshot(annotated[0], gate_mode=gate.get("mode"), risk_version=risk_version,
                                     gate_version=live_gate_version) if annotated else None
        extra = None
        if mode == "live" and (current or {}).get("category") == "STOCK_IDEA":
            from orchestrator.ideas import cash_short
            if str(((current or {}).get("payload") or {}).get("side") or "").upper() == "SELL" and not cash_short.sell_offered():
                # T-871: the Equity section is BUY only; a SELL stock card left from before is never handed to the Tracker
                raise HTTPException(409, "A stock SELL idea is not offered: the Equity section is BUY only (no naked "
                                         "short selling: SEBI 5 Jan 2024 framework). Nothing was approved.")
            handoff = await _equity_handoff_payload(current, service, live)
            if handoff is not None:   # same transaction as the approval: no approval without its outbox row
                extra = lambda conn, h=handoff: conn.execute(
                    "INSERT OR IGNORE INTO equity_handoffs(idea_id, payload_json) VALUES (?,?)", h)
        result = await asyncio.to_thread(decide, event_id, mode, True, body, snapshot, extra)
        if mode == "live":   # T-229: an approved F&O entry waits for the user's own entry (bookkeeping only)
            try:
                link = await asyncio.to_thread(monitor.create_link_on_approval, live, result)
            except Exception as exc:   # the approval stands; the missing link is visible and logged
                import logging
                logging.getLogger(__name__).warning("link_create_failed event_id=%s error=%s", event_id,
                                                    type(exc).__name__)
                link = None
            result = {**result, "link": link}
            # T-487: the approval record names its link (created after the approval transaction)
            link_id = (link or {}).get("link_id") if isinstance(link, dict) else None
            if link_id and snapshot is not None:
                try:
                    if await asyncio.to_thread(store.inbox.amend_snapshot, event_id, {"link_id": link_id}) \
                            and isinstance(result.get("decision_snapshot"), dict):
                        result["decision_snapshot"] = {**result["decision_snapshot"], "link_id": link_id}   # = stored row
                except Exception as exc:   # the link row itself carries the event id; this is the convenience copy
                    import logging
                    logging.getLogger(__name__).warning("approval_snapshot_link_failed event_id=%s error=%s", event_id,
                                                        type(exc).__name__)
        return result

    @router.post("/api/orchestrator/inbox/{event_id}/reject", dependencies=[Depends(from_this_pc)])
    async def reject(event_id: str, mode: str = "live", body: Decision | None = None):
        return await asyncio.to_thread(decide, event_id, mode, False, body)   # T-564: SQLite write off the loop

    def decision_snapshot(item: dict, gate_mode: str | None, risk_version=None, gate_version=None,
                          now: datetime | None = None) -> dict:
        """T-250 ADR-9: what the person saw when approving (risk-gate verdict + reasons + config version,
        backtest verdict, the levels/contract/message of the card). Stored in the approval row itself.

        T-487 (schema 2): also the live quote the gate judged with its age at approval, the config versions the gate
        ran on (risk.yaml, backtest gate) and the code commit that evaluated it, so the record is read back as stored
        and never recomputed. The link id is added once the link exists (Inbox.amend_snapshot). T-2138: the
        release-source key of the deleted HELD_BACKTEST path is no longer written; older rows keep theirs, unread."""
        from market_observability.version import build_info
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

    def decide(event_id: str, mode: str, approve_it: bool, body: Decision | None, snapshot: dict | None = None,
               extra=None):
        store = store_for(mode)
        try:
            return store.inbox.decide(event_id, approve_it, (body or Decision()).note, snapshot, extra)
        except KeyError as exc:
            raise HTTPException(404, "Inbox item not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    async def _equity_handoff_payload(inbox_item: dict, svc: "IdeasService", store: IdeaStore):
        """Build an EquityIdea contract for the item being approved; returns (idea_id, json) for the outbox row that
        Inbox.decide writes in the approval transaction (T-250 ADR-9), or None (logged; the approval still stands)."""
        import logging
        _log = logging.getLogger(__name__)
        from market_contracts.trades import EquityIdea
        try:
            payload = inbox_item.get("payload", {})
            idea_id = payload.get("idea_id")
            if not idea_id:
                return
            ideas = await asyncio.to_thread(store.ideas, limit=2000)   # T-564: SQLite off the loop
            idea = next((i for i in ideas if i["idea_id"] == idea_id), None)
            if not idea:
                return
            tokens, _ = await svc.catalogue()
            token = tokens.get(idea["symbol"])
            if not token:
                _log.warning("equity_handoff_no_token symbol=%s idea_id=%s", idea["symbol"], idea_id)
                return
            contract = EquityIdea(
                idea_id=idea_id,
                symbol=idea["symbol"],
                side=idea["side"],
                horizon=idea["horizon"],
                entry=idea["entry"],
                stop=idea["stop"],
                targets=idea["targets"],
                triggered_at=idea["entry_at"],
                instrument_token=int(token),
                score=idea.get("score"),
                reasons=idea.get("reasons") or [],
            )
            from orchestrator.ideas.store import _json
            return idea_id, _json(contract.model_dump(mode="json"))
        except Exception as exc:
            _log.warning("equity_handoff_failed idea_id=%s error=%s", payload.get("idea_id"), exc)

    ctx.decision_snapshot = decision_snapshot
