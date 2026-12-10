"""The tracker's read model of closed legs: the closed-trades range, one closed trade and its change marker.

Moved out of personal_trades.py unchanged (owner 9 Nov 2026, Trades rebuild: no module over ~1,000 lines); PersonalTracker
(trades.personal_trades) is the one class that mixes it in. Read-only towards the broker: nothing here places,
modifies or cancels an order."""
from __future__ import annotations

import copy
import json
import sqlite3
from datetime import date, datetime, timezone
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.session_date import IST
from shared.observability.packed_read import packed_dicts
from trades import awareness, expiry_settlement, fills_basis, gtt_plan, trade_advice
from trades.personal_config import close_kind_of, contract_expired, position_key, retired_event_types, SOURCE
from trades.closed_story import event_rows, story
from trades.personal_rules import (_parse, _superseded_carry_close, closed_r, entry_stop_of, exit_slip, first_fill_entry,
                                   no_stop_reason_of)
from shared.contracts.numeric import parse_number
from shared.contracts.stop_words import basis_words
from trades.wire import leg_rev, wire_of
from typing import Any


CLOSED_KEPT_S = 30.0   # UNCALIBRATED technical bound: how long a kept closed-trades answer ignores the clock (expiry passing)


class ClosedMixin:
    def closed_trades(self, start: date, end: date) -> dict:
        """The closed legs of [start, end] (IST exit day), each whole (execution, fills, full review, levels, charge
        parts) with its ``rev``. Owner 8 Nov 2026: the Trades page reads its prepared view (trades.trades_view), so the
        lean list of T-2241 retired with the old page; one leg is also ``closed_trade``.

        T-4199 (live 20 Nov 2026: day-score p95 4.5 s, 280-520 ms a read): every caller (day score, analytics, record by
        kind, the Trades view) rebuilt EVERY closed leg's whole view on each read. The answer is kept per range while the
        store's change marker (``_closed_marker``) and the costs config version are the same, for at most CLOSED_KEPT_S (a
        contract's expiry passes by the clock, which the marker cannot see); each caller gets its own copy.
        T-4204: callers that arrive together wait for one build."""
        with self._closed_lock:
            return self._closed_one(start, end)

    def _closed_one(self, start: date, end: date) -> dict:
        key = (start, end)
        marker = (self._closed_marker(), (self._costs_cfg() or {}).get("config_version"))
        now = self._monotonic()
        kept = self._closed_kept.get(key)
        if kept is not None and kept[0] == marker and now - kept[1] < CLOSED_KEPT_S:
            return copy.deepcopy(kept[2])
        body = self._closed_trades(start, end)
        # an answer older than the bound is never served again, so it is not held (the full history is ~3 MB of JSON, several MB as objects)
        self._closed_kept = {k: v for k, v in self._closed_kept.items() if now - v[1] < CLOSED_KEPT_S}
        self._closed_kept[key] = (marker, now, copy.deepcopy(body))
        return body

    def _closed_marker(self) -> tuple:
        """T-2241: a cheap change marker of everything the closed-trades read is built from (closed positions, their
        versioned advice, events, idea links and the recorded orders): row counts and newest rowid / stamp, a few
        indexed aggregates. Any write to those stores moves it, so a kept answer is never served stale."""
        self.initialize()
        queries = ("SELECT COUNT(*), MAX(updated_at) FROM personal_positions WHERE status='CLOSED'",
                   "SELECT COUNT(*), MAX(rowid) FROM personal_trade_advice",
                   "SELECT COUNT(*), MAX(rowid) FROM personal_events",
                   "SELECT COUNT(*), MAX(rowid) FROM personal_idea_link_events",
                   "SELECT COUNT(*), MAX(rowid) FROM broker_orders",
                   "SELECT COUNT(*), MAX(rowid) FROM broker_order_events")
        out = []
        with self.repo.connect() as conn:
            for q in queries:
                try:
                    out.append(tuple(conn.execute(q).fetchone()))
                except sqlite3.OperationalError:   # a table not made yet (before its migration): no rows
                    out.append(())
        return tuple(out)

    def closed_trades_wire(self, start: date, end: date) -> tuple[bytes, str]:
        """T-2241: ``closed_trades`` as (bytes, ETag), kept per range while the store's change marker is the same, so
        an unchanged re-read neither rebuilds the answer nor re-serialises it."""
        key = (start, end)
        marker = self._closed_marker()
        kept = self._closed_wire.get(key)
        if kept is not None and kept[0] == marker:
            return kept[1], kept[2]
        raw, etag = wire_of(self.closed_trades(start, end), "trades")
        if len(self._closed_wire) >= 16:
            self._closed_wire.clear()
        self._closed_wire[key] = (marker, raw, etag)
        return raw, etag

    def closed_trade(self, position_id: str) -> dict | None:
        """T-2241: ONE closed leg exactly as the full closed-trades read builds it (execution facts included), with its
        ``rev``; None when no closed record has this id."""
        self.initialize()
        costs_cfg = self._costs_cfg()
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_positions WHERE id=? AND status='CLOSED'",
                               (position_id,)).fetchone()
            if row is None:
                return None
            pos = trade_advice.hydrate(conn, [json.loads(row["payload"])])[0]
        item = self._closed_view(pos, costs_cfg, None)
        from trades import order_history
        with self.repo.connect() as conn:
            orders = order_history.load_orders(conn, {item["tradingsymbol"]})
        item["execution"] = order_history.execution(item, orders, order_history.thin_lots_limit())
        item["rev"] = leg_rev(item)
        with self.repo.connect() as conn:   # T-3775: what MarketMind showed at his entry, adds and exit (evidence, read only)
            shown = awareness.read(conn, position_id)
        return {"source": SOURCE, "view": "detail", "item": item, "awareness": shown,
                "costs_config_version": (costs_cfg or {}).get("config_version")}

    def _closed_trades(self, start: date, end: date) -> dict:
        self.initialize()
        costs_cfg = self._costs_cfg()
        costs_for = None
        with self.repo.connect() as conn:
            rows = packed_dicts(conn, "SELECT payload FROM personal_positions WHERE status='CLOSED'")   # T-4303: one step
        records = [json.loads(r["payload"]) for r in rows]
        # T-405 (legacy rows written before the fix and not yet repaired, T-407): an earlier session's record closed
        # with no fills on the day a carried leg record of that day exists is the same position; listing both counted
        # it twice. It is left out exactly as in the positions view (_superseded_carry_close).
        carried_by_day: dict[str, set] = {}
        for pos in records:
            if pos.get("carried"):
                carried_by_day.setdefault(self._session_day(pos), set()).add(pos.get("position_key"))
        # T-2683: only the range's legs are hydrated and looked up (the carried set above needs payload keys only)
        in_range = [(pos, closed) for pos in records
                    if start <= (closed := _parse(pos["closed_at"]).astimezone(IST).date()) <= end]
        with self.repo.connect() as conn:
            trade_advice.hydrate(conn, [pos for pos, _ in in_range])
        lookups = self._closed_lookups([pos["id"] for pos, _ in in_range])
        items, superseded = [], []
        for pos, closed in in_range:
            day = closed.isoformat()
            if _superseded_carry_close(pos, day, carried_by_day.get(day, set())):
                superseded.append(pos["id"])
                continue
            items.append(self._closed_view(pos, costs_cfg, costs_for, lookups))
        items.sort(key=lambda i: i["exit_at"])
        # T-977: execution facts of each leg from the recorded orders (read only) and the period's exit-wait pattern
        from trades import order_history
        with self.repo.connect() as conn:
            orders = order_history.load_orders(conn, {i["tradingsymbol"] for i in items})
        thin_limit = order_history.thin_lots_limit()
        for item in items:
            item["execution"] = order_history.execution(item, orders, thin_limit)
            item["rev"] = leg_rev(item)
        return {"from": start.isoformat(), "to": end.isoformat(), "source": SOURCE, "items": items,
                "execution_summary": order_history.summary(items),
                "superseded": superseded,
                "costs_config_version": (costs_cfg or {}).get("config_version"),
                "limitations": ["Per-leg entry, exit and P&L come from the day's fills (FIFO, "
                                f"{fills_basis.BASIS}); Kite's day-average price is never used.",
                                "A closed leg without fills has an unknown P&L (null), never 0.",
                                "What each net counts: one leg of one account (position_key), listed on the IST day "
                                "of its last exit, from its first buy to its last sale. A leg carried over a night "
                                "includes the lots it sold in earlier sessions (booked_earlier; their fills are "
                                "listed first, marked earlier_session, so the list adds up to the gross) and those "
                                "sales' charges (charges_before). fills_earlier_reason marks a leg recorded before "
                                "19 Nov 2026 whose earlier fills were not kept, charges_since_entry_scope "
                                "WITHOUT_EARLIER_SESSION_SALES one recorded before 17 Nov 2026 whose earlier "
                                "charges were not kept.",
                                "Net = gross - charges from config/costs.yaml (brokerage per executed order, STT, "
                                "exchange, SEBI, stamp, GST); no slippage is added to real fills.",
                                "A leg held into expiry carries its own settlement record (expiry_settlement), apart "
                                "from the order charges: an index option settles in cash at the final settlement "
                                "price (in the money at intrinsic value, with exercise STT on a bought option at the "
                                "dated rate; out of the money worthless); a stock option or future settles by "
                                "delivery from the broker's fills / holdings, its P&L pending until then. An unknown "
                                "final settlement price leaves the settlement and its charge unknown, never 0.",
                                "Outcome NO_STOP_RECORDED: no stop was recorded for the leg (the rule levels "
                                "were unavailable or the leg opened and closed between two reads), so R is unknown."]}

    def _expiry_settlement(self, pos: dict, costs_cfg, now: datetime | None = None) -> dict | None:
        """T-3518: the settlement record of a closed leg held into its expiry (trades.expiry_settlement), once its
        contract's expiry day has ended (personal_config.contract_expired, shared.session); None otherwise."""
        ended = contract_expired(pos, now or datetime.now(timezone.utc), self.cfg)
        if ended is None:
            return None
        return expiry_settlement.settlement_record(pos, day_end=expiry_settlement.parse_at(ended.get("day_end")),
                                                   costs=costs_cfg)

    def _closed_view(self, pos: dict, costs_cfg, costs_for, lookups: dict | None = None) -> dict:
        pos = first_fill_entry(pos)   # owner 21 Nov 2026: a late-started Tracker's entry time is the first fill's
        entry, exit_ = pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price"), \
            pos.get("exit_price")
        quantity = abs(pos.get("closed_quantity") or pos.get("quantity") or 0) or None
        lot = pos.get("lot_size")
        # T-620: gross / charges / net are THE per-leg contract (fills_basis.pnl_contract); gross_pnl, costs, net_pnl
        # and square_off_charge below are aliases of it, never a second calculation. The contract's gross includes a
        # carried leg's earlier-session realised part (T-405) and its charges include a broker exit's square-off
        # charge (T-391.BE3), exactly as this view computed them before.
        carried = bool(pos.get("carried")) or bool(pos.get("carried_into"))
        contract = self._contract(pos, costs_cfg, carried)
        gross, net = contract["gross_since_entry"], contract["net_since_entry"]
        net_reason = contract["net_since_entry_reason"]
        charges = fills_basis.leg_charges(pos, costs_cfg)
        costs = charges if charges.get("total") is not None else None
        src = fills_basis.exit_source(pos.get("fill_list"), pos.get("product"))
        rms = contract["square_off_charge"]
        at_entry = pos.get("levels_at_entry") or {}
        stop, stop_source, _ = entry_stop_of(pos)   # T-1525: the one entry-stop rule (also the review's)
        user_plan = pos.get("user_plan") or {}
        # T-3518: a leg held into expiry gets its settlement + charge record, kept apart from the order charges
        settlement = self._expiry_settlement(pos, costs_cfg)
        net_settled, net_settled_reason = expiry_settlement.net_after_settlement(net, settlement)
        if settlement is not None and settlement["state"] in (expiry_settlement.DELIVERY_PENDING,
                                                              expiry_settlement.SETTLEMENT_PENDING):
            gross, net, net_reason = None, None, settlement["reason"]   # physical delivery: no P&L invented
        # T-4015: a leg BOOKED at its expiry settlement has one net everywhere: its settlement charge (exercise STT on
        # a bought option exercised in the money) is in its charges, so net_since_entry = net_after_settlement
        booked = close_kind_of(pos) == expiry_settlement.EXPIRY_SETTLEMENT and settlement is not None
        if booked:
            stt = settlement.get("charges")
            ch = contract.get("charges_since_entry")
            net, net_reason = net_settled, net_settled_reason
            contract = {**contract, "net_since_entry": net_settled, "net_since_entry_reason": net_settled_reason,
                        "charges_since_entry": None if stt is None or ch is None else round(ch + stt, 2),
                        "charges_since_entry_reason": contract.get("charges_since_entry_reason") if stt is not None
                        else (settlement.get("reason") or "the settlement charge is unknown"),
                        "charges_since_entry_parts": None if contract.get("charges_since_entry_parts") is None else {
                            **contract["charges_since_entry_parts"], "exercise_stt": stt}}
        estimate = pos.get("order_values_basis") == expiry_settlement.ENTRY_CHARGES_ESTIMATE
        r = closed_r(pos, net)
        trade_risk = r["trade_risk"]
        pre = lookups if lookups is not None else self._closed_lookups([pos["id"]])
        types = [e["event_type"] for e in pre["events"].get(pos["id"], [])]
        rows = event_rows(pre["events"].get(pos["id"], []))
        slip = exit_slip(pos, rows, trade_risk)
        opened, closed = _parse(pos.get("opened_at")), _parse(pos.get("closed_at"))
        first = next((t for t in types if t in {"TARGET_1_HIT", *STOP_HIT_KINDS}), None)
        # 6 Oct ("outcome is coming as no levels"): the old NO_LEVELS hid WHY. A leg has a stop only when the core rule
        # levels were AVAILABLE while it was open; a leg that opened and closed between two reads (backfilled from
        # fills) or whose levels request failed has none. Nothing is invented after the fact.
        has_stop = parse_number(stop) is not None
        outcome = ("T1_BEFORE_STOP" if first == "TARGET_1_HIT" else "STOP_FIRST" if first in STOP_HIT_KINDS
                   else "NEITHER" if has_stop else "NO_STOP_RECORDED")
        no_stop_reason = None if has_stop else no_stop_reason_of(pos)
        return {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"],
                # T-3398: whose account (trades.personal_config.account_of_key): the per-account analytics and the
                # tracked label of the closed list (view_parts.closed_row) read it
                "position_key": pos.get("position_key"),
                "name": pos.get("display_name") or pos["tradingsymbol"], "kind": pos.get("kind"),
                # T-1454: the contract's Kite token, so the after-close archive can fetch the bars of what was traded
                "instrument_token": pos.get("instrument_token"),
                "underlying": pos.get("underlying"), "side": pos.get("side"), "product": pos.get("product"),
                "leg_no": pos.get("leg_no"),
                "entry_at": pos.get("opened_at"), "entry_at_basis": pos.get("opened_at_basis"),
                "tracked_from": pos.get("tracked_from"),   # set only when the first fill is earlier than the first sight
                "entry_price": entry,
                "exit_at": pos.get("closed_at"), "exit_price": exit_, "exit_price_basis": pos.get("exit_price_basis"),
                "quantity": quantity, "lot_size": lot, "gross_pnl": gross, "costs": costs, "net_pnl": net,
                "net_pnl_reason": net_reason, "pnl_basis": pos.get("pnl_basis"),
                # T-4015: said beside the charges when the entry's charges are an estimate (fills not kept)
                "charges_since_entry_note": expiry_settlement.ENTRY_CHARGES_ESTIMATE_NOTE if estimate else None,
                "expiry_settlement": settlement, "net_after_settlement": net_settled,
                "net_after_settlement_reason": net_settled_reason,
                **{k: r[k] for k in ("r_multiple", "r_gross", "r_net", "r_basis")},
                # T-2928: the idea the leg came from (the owner's link, else its recorded match), kept after close
                "idea_link": (idea := self._idea_of(pre["links"].get(pos["id"]), pre["matches"].get(pos["id"]))),
                "exit_slip": slip, "review": self.rule_review(pos, types, slip, idea),
                "gtt_plan": gtt_plan.leg_view(pos, contract, costs_cfg),   # T-3420: the system's shadow GTT plan vs yours
                "user_stop_moves": (user_plan.get("moves") or []) if user_plan else [],
                "hold_minutes": round((closed - opened).total_seconds() / 60, 1) if opened and closed else None,
                "outcome": outcome, "no_stop_reason": no_stop_reason, "stop": stop, "stop_source": stop_source,
                # D-41: where the stop at entry came from ("stop from the idea's signal"), the one phrase (stop_words)
                "stop_note": basis_words(pos.get("stop_basis")) or None,
                "user_plan": user_plan or None,
                "levels_at_entry": at_entry or None, "events": types,
                # owner 21 Nov 2026: every event with its time, level and traded price, and the one block each closed
                # trade shows (targets, stop moves, exit): see trades/closed_story.py
                "event_log": rows, "story": story(pos, rows, stop, slip),
                # T-913: which of `events` are retired types (config/alerts.yaml retired.events, the one list), so the
                # UI labels them "retired rule" without a copy of the list of its own
                "retired_events": sorted(set(types) & retired_event_types()),
                "opened_at_utc": pos.get("opened_at"), "lots": (quantity // int(lot)) if lot and quantity and not quantity % int(lot) else None,
                "option_type": pos.get("option_type"), "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                "exchange": pos.get("exchange"), "max_quantity": pos.get("max_quantity"),
                "carried": carried, "close_kind": close_kind_of(pos), "holding": pos.get("holding"),   # T-2389
                "exit_source": src["source"], "exit_source_reason": src["reason"],
                "exit_source_basis": src.get("basis"),
                # T-539 / T-620: the contract (pnl_today = the leg's P&L on its exit day, carried quantity from the
                # previous close; charges_today / net_today on that day) incl. square_off_charge
                **contract,
                **self._fills_view(pos)}
