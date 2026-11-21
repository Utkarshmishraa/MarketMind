"""The tracker's legs: the FIFO legs of a pass, carried legs and their repairs, closing and recording (_apply).

Moved out of personal_trades.py unchanged (owner 9 Nov 2026, Trades rebuild: no module over ~1,000 lines); PersonalTracker
(trades.personal_trades) is the one class that mixes it in. Read-only towards the broker: nothing here places,
modifies or cancels an order."""
from __future__ import annotations

import asyncio
import httpx
import json
import shared.session
from dataclasses import field
from datetime import date, datetime, time, timedelta
from shared.contracts.kite_names import index_root
from shared.contracts.kite_session import PRIMARY_ACCOUNT
from shared.contracts.session_date import IST
from shared.observability.packed_read import packed_dicts
from trades import awareness, day_range, delivery, expiry_settlement, fills_basis, trade_advice
from trades.personal_config import (
    account_of_key,
    add_price,
    carry_still_open,
    contract_expired,
    _provenance,
    EXIT_FILLS,
    NOT_IN_ACCOUNT,
    position_key,
    session_day,
    SOURCE,
    tracker_schedule,
)
from trades.personal_rules import (_iso, _parse, entered_on, exits_today_of, first_fill_entry, lots_of, OPENED, opened_text, own_leg, set_leg_anchor,
                                   stop_in_force)
from shared.contracts.numeric import parse_number


class LegsMixin:
    def _legs(self, body: dict, fills: list[dict] | None, now: datetime, day: str,
              entries: dict[str, dict] | None = None) -> dict[str, list[dict]] | None:
        """Legs per contract of the broker ``day`` (``_read_day``). A contract whose fills do not add up to Kite's net
        quantity is left out (its figures fall back to Kite's and the leg figures are unknown). T-2809: a carried
        quantity whose own entry fills the server's store holds (``entries``, ``_carried_entries``) is seeded with
        those fills (FIFO, priced per fill, listed with their session) instead of a carry price derived from Kite's
        net average."""
        if fills is None:
            return None
        fills = [f for f in fills if session_day(_parse(f["at"]), self.cfg) == day]
        net = {position_key(r): r for r in body["net"]}
        by_key: dict[str, list[dict]] = {}
        for fill in fills:
            by_key.setdefault(fills_basis.contract_key(fill), []).append(fill)
        carries = {}
        held_carries = body.get("holding_carries") or {}
        for key, row in net.items():
            if delivery.is_delivery(row):
                # T-2389: a delivery's overnight quantity is the account's holding, not a carried trade; only the
                # quantity sold from holdings today is a carried lot, priced at the holding's average
                hold = held_carries.get(key)
                if hold:
                    carries[key] = {"quantity": hold["quantity"], "price": hold["price"], "basis": hold["basis"],
                                    "prev_close": parse_number(row.get("close_price")), "from_holdings": True,
                                    "holding": hold["holding"], "holding_reason": hold["reason"]}
                continue
            overnight = row.get("overnight_quantity") or 0
            if not overnight:
                continue
            # flat contract: Kite's `pnl` is the whole-contract result; its `realised` is 0.0 on flat NFO rows
            # (live, 8 Oct 2026), so it is never used here (fills_basis.carry_price)
            flat = None if row.get("quantity") else parse_number(row.get("pnl"))
            found = (entries or {}).get(key) or {}
            if found.get("lots"):   # T-2809: the carried quantity's own entry fills (server's stored fills)
                price, basis = found["price"], fills_basis.STORED_CARRY_BASIS
            else:
                price, basis = fills_basis.carry_price(overnight, parse_number(row.get("average_price")), by_key.get(key, []),
                                                       flat)
            # T-539: Kite's close_price (previous session close) marks the carried quantity for TODAY's P&L
            carries[key] = {"quantity": overnight, "price": price, "basis": basis,
                            "prev_close": parse_number(row.get("close_price"))}
            if found.get("lots"):
                carries[key].update(lots=found["lots"], first_entry_price=found["first_entry_price"])
        legs = fills_basis.build_legs(fills, carries)
        # A broker product conversion changes the current holding's product, not its executed fills.
        # Move only one unambiguous OPEN leg; never net unrelated product histories together.
        for source_key in list(legs):
            source = net.get(source_key)
            source_legs = legs[source_key]
            if not source or source.get("product") not in {"MIS", "NRML"} or source.get("quantity") != 0 \
                    or source.get("overnight_quantity") or not source_legs:
                continue
            leg = source_legs[-1]
            if leg["status"] != "OPEN" or leg.get("carried"):
                continue
            held = leg["open_quantity"] * (1 if leg["side"] == "BUY" else -1)
            active = [(key, row) for key, row in net.items()
                      if row.get("exchange") == source.get("exchange")
                      and row.get("tradingsymbol") == source.get("tradingsymbol") and row.get("quantity")]
            if len(active) != 1:
                continue
            target_key, target = active[0]
            if target_key in legs or target_key in by_key or target.get("product") not in {"MIS", "NRML"} \
                    or target.get("product") == source.get("product") or target.get("overnight_quantity") \
                    or target.get("quantity") != held:
                continue
            if source.get("instrument_token") is not None and target.get("instrument_token") is not None \
                    and source["instrument_token"] != target["instrument_token"]:
                continue
            source_legs.pop()
            leg["product_reconciliation"] = {"from_key": source_key, "from_leg_no": leg["leg_no"],
                "from_product": source["product"], "to_product": target["product"],
                "basis": "BROKER_NET_POSITION_AND_EXECUTED_FILLS", "observed_at": _iso(now)}
            leg["key"], leg["leg_no"] = target_key, 1
            legs[target_key] = [leg]
        # A converted holding may have closed before this poll: an unmatched entry
        # in one product and exit in the other, with both broker positions flat.
        for source_key in list(legs):
            source, source_legs = net.get(source_key), legs[source_key]
            if not source or source.get("quantity") != 0 or source.get("overnight_quantity") or not source_legs:
                continue
            entry = source_legs[-1]
            if entry["status"] != "OPEN" or entry.get("carried") or entry.get("closed_qty"):
                continue
            candidates = [(key, row) for key, row in net.items()
                          if row.get("exchange") == source.get("exchange")
                          and row.get("tradingsymbol") == source.get("tradingsymbol") and key != source_key]
            if len(candidates) != 1 or source.get("product") not in {"MIS", "NRML"}:
                continue
            target_key, target = candidates[0]
            if target.get("product") not in {"MIS", "NRML"} or target.get("quantity") != 0 \
                    or target.get("overnight_quantity") or not legs.get(target_key):
                continue
            exit_leg = legs[target_key][-1]
            if exit_leg["status"] != "OPEN" or exit_leg.get("carried") or exit_leg.get("closed_qty") \
                    or entry["side"] == exit_leg["side"] or entry["open_quantity"] != exit_leg["open_quantity"] \
                    or entry["entry_at"] >= exit_leg["entry_at"]:
                continue
            ids = {row["trade_id"] for row in entry.get("fill_list", []) + exit_leg.get("fill_list", [])}
            selected = [dict(fill, product=target["product"]) for fill in fills if fill["trade_id"] in ids]
            rebuilt = fills_basis.build_legs(selected)
            completed = rebuilt.get(target_key) or []
            if len(completed) != 1 or completed[0]["status"] != "CLOSED":
                continue
            replacement = completed[0]
            replacement["leg_no"] = exit_leg["leg_no"]
            replacement["product_reconciliation"] = {"from_key": source_key, "from_leg_no": entry["leg_no"],
                "from_product": source["product"], "to_product": target["product"],
                "basis": "BROKER_NET_POSITION_AND_EXECUTED_FILLS", "observed_at": _iso(now)}
            source_legs.pop()
            legs[target_key][-1] = replacement
        for key in list(legs):
            row = net.get(key)
            held = 0
            if legs[key] and legs[key][-1]["status"] == "OPEN":
                last = legs[key][-1]
                held = last["open_quantity"] * (1 if last["side"] == "BUY" else -1)
            if row is None or delivery.trade_quantity(row) != held:   # T-2389: a delivery's trade part only
                del legs[key]   # fills and Kite disagree: no fills-based figures for this contract
                continue
            for leg in legs[key]:
                leg["session"] = day   # T-2158: the broker day of the leg's fills (its carry day, never the clock's)
            carry = carries.get(key)
            if carry and legs[key] and legs[key][0]["carried"]:
                legs[key][0].update(carry_quantity=abs(int(carry["quantity"])), carry_price=carry["price"],
                                    carry_prev_close=carry["prev_close"],
                                    carry_entries_reason=None if carry.get("lots") or carry.get("from_holdings")
                                    else ((entries or {}).get(key) or {}).get("reason"))
                if carry.get("from_holdings"):   # T-2389: the shares sold from holdings, entry = the holding's average
                    legs[key][0].update(close_kind=delivery.SOLD_FROM_HOLDINGS, holding=carry["holding"],
                                        holding_reason=carry["holding_reason"])
        return legs

    @staticmethod
    def _set_carry_day(pos: dict, leg: dict | None, now: datetime) -> None:
        """T-539: what today's P&L of a carried leg needs (fills_basis.today_figures): carried quantity, its carry
        (entry) price, the previous session close and how much of the carried quantity is closed (FIFO: first). The
        close is kept from the first read of the session that had one and not re-read mid-day. No leg / not carried:
        nothing is set (a leg opened today has today = since entry)."""
        if not leg or not leg.get("carried"):
            return
        today = leg.get("session") or now.astimezone(IST).date().isoformat()
        old = pos.get("carry_day") or {}
        close = parse_number(leg.get("carry_prev_close"))
        if old.get("day") == today and parse_number(old.get("prev_close")) is not None:
            close = parse_number(old["prev_close"])
        qty = int(leg.get("carry_quantity") or 0)
        # T-2810: the carried quantity's own entry lots (T-2809), oldest first, so today's P&L of a partly closed
        # carried leg prices the closed and the open carried units lot by lot (fills_basis.carry_costs)
        lots = [{"qty": lot["qty"], "price": lot["price"]} for lot in fills_basis.lots_from_rows(leg.get("fill_list") or [])]
        pos["carry_day"] = {"day": today, "quantity": qty, "carry_price": parse_number(leg.get("carry_price")),
                            "lots": lots if sum(lot["qty"] for lot in lots) == abs(qty) and lots else None,
                            "prev_close": close,
                            "prev_close_source": fills_basis.PREV_CLOSE_SOURCE if close is not None else None,
                            "closed_quantity": min(qty, int(leg.get("closed_qty") or 0)),
                            "reason": None if close is not None else "Kite close_price missing for this contract"}

    def _overlay_leg(self, pos: dict, leg: dict | None, ltp: float | None, now: datetime | None = None,
                     row: dict | None = None, day: str | None = None) -> None:
        """Set the per-leg figures from the single fills computation (or leave Kite's, flagged, when no leg). The
        anchor entry comes from ``set_leg_anchor`` only (T-2031); ``row`` is the Kite row (its exit quantity today).
        T-2804: a read with no fills leg for the contract (journal not captured yet, or after midnight the new calendar
        day's empty journal) no longer wipes the fills an earlier read of the same session ``day`` stored: the leg is
        rebuilt from them while they still add up to Kite's held quantity (fills_basis.leg_from_stored)."""
        if leg is None and row is not None and day is not None:
            leg = fills_basis.leg_from_stored(pos, delivery.trade_quantity(row), day)
        pos["fills_source"] = None if leg is None else leg.get("fills_source")
        if leg is not None and now is not None:
            self._set_carry_day(pos, leg, now)
        if leg is not None:
            pnl = fills_basis.leg_pnl(leg, ltp)
            pos["product_reconciliation"] = leg.get("product_reconciliation")
            pos.update(leg_no=leg["leg_no"], avg_price=leg["open_avg"], avg_basis=fills_basis.BASIS,
                       entry_price=leg["entry_avg"], max_quantity=leg["max_quantity"], realised=pnl["realised"],
                       unrealised=pnl["unrealised"], carry_basis=leg.get("carry_basis"),
                       leg_fills=leg["fills"], pnl_basis=fills_basis.BASIS,
                       entry_order_values=leg.get("entry_order_values"),
                       entry_value_today=leg.get("entry_value_today"),
                       exit_order_values=leg.get("exit_order_values"), exit_value=leg.get("exit_value"),
                       fill_list=leg.get("fill_list"))
            # owner 21 Nov 2026: a Tracker that started late first SAW the leg after its entry: once the journal holds
            # the first fill, the leg is entered on that fill's time (the first sight is kept as ``tracked_from``)
            adopted = first_fill_entry(pos)
            pos.update({k: adopted[k] for k in ("opened_at", "opened_at_basis", "tracked_from") if k in adopted})
            if leg.get("fills_source") != fills_basis.STORED_FILLS_SOURCE:   # a rebuild keeps the last read's reason
                pos["carry_entries_reason"] = leg.get("carry_entries_reason")   # T-2809
            # T-2168: the realised figure a fills read gave for its session, kept apart from `realised` (which a later
            # no-fills read sets to unknown): what the carry-in takes as booked in that session (_booked_in)
            pos["session_realised"] = {"session": leg.get("session"), "realised": pnl["realised"],
                                       "open_quantity": leg["open_quantity"], "at": _iso(now) if now else None}
            if not leg.get("carried"):
                self._correct_false_carry(pos, now, leg)
        else:
            # Fills missing or disagreeing with Kite's net quantity: Kite's blended average can be wrong for a
            # re-entered contract (the 5 Oct fault), so no fills-basis P&L is computed from it (pnl / unrealised stay
            # unknown); the P&L contract labels an ESTIMATE from it instead (fills_basis.open_estimate, owner 5 Nov).
            # The average is the level anchor only while the contract had no exit today (T-2031, set_leg_anchor).
            pos.update(realised=None, pnl_basis=fills_basis.NO_FILLS_BASIS, unrealised=None,
                       entry_order_values=None, entry_value_today=None, exit_order_values=None, exit_value=None,
                       fill_list=None)
        set_leg_anchor(pos, leg, exits_today=exits_today_of(row, pos.get("side")), now=now)
        pos["pnl"] = pos.get("unrealised")   # open P&L = (LTP - average) x quantity, the one formula
        pos["leg_pnl"] = (None if pos.get("realised") is None or pos.get("unrealised") is None
                          else round(pos["realised"] + pos["unrealised"], 2))

    @staticmethod
    def _session_day(pos: dict) -> str:
        return pos.get("session_date") or _parse(pos["first_seen"]).astimezone(IST).date().isoformat()

    @classmethod
    def _correct_false_carry(cls, pos: dict, now: datetime | None, leg: dict | None = None) -> bool:
        """T-2810 (NIFTY 24500 CE, 4 Nov): a record first seen before its fills took ``carried`` from Kite's overnight
        quantity, which stays on the row all day, so a contract carried in, closed flat and opened again that session
        was stored carried and the T-2168 carry-in repair later refused it. A fills read of the record's own session
        proves otherwise: its OPEN leg is not the carried one (``leg``), or (no leg at hand) the record kept a leg
        number above 1 from such a read (the carried quantity is always leg 1). Then the record is an entry of that
        session: carried False, opened at its first fill, the correction kept in ``carry_corrected``. True when
        corrected."""
        if not pos.get("carried"):
            return False
        session = cls._session_day(pos)
        if leg is not None:
            proven = leg.get("session") == session and not leg.get("carried")
        else:
            proven = (int(parse_number(pos.get("leg_no")) or 0) > 1 and pos.get("pnl_basis") == fills_basis.BASIS
                      and (pos.get("session_realised") or {}).get("session") == session)
        if not proven:
            return False
        rows = [r for r in (leg or {}).get("fill_list") or pos.get("fill_list") or [] if not r.get("carried")]
        opened = (leg or {}).get("entry_at") or (min(str(r["time"]) for r in rows if r.get("time")) if rows else None)
        pos.update(carried=False, opened_at=opened, opened_at_basis="FIRST_FILL" if opened else "FIRST_SEEN_BY_TRACKER",
                   carry_day=None,
                   carry_corrected={"at": _iso(now) if now else None, "session": session, "ticket": "T-2810",
                                    "reason": "a fills read of its session shows the open leg was opened that session "
                                              "after the carried quantity went flat"})
        return True

    @staticmethod
    def _carried_on(pos: dict, today: str) -> bool:
        """The leg is a carried leg of `today`: recorded as carried (opened before today's first read), or an earlier
        session's record that Kite's overnight quantity showed was carried into today (T-405, `carried_into`)."""
        return bool(pos.get("carried")) or pos.get("carried_into") == today

    def _records_today(self, conn, today: str) -> list[dict]:
        """Today's leg records: the records of today's session, plus an earlier session's record carried into today
        (marked `carried_into` = today from Kite's overnight quantity at the first read, T-405: one record per carried
        leg). An earlier session's OPEN record that Kite did not show as carried (a stale row) is NOT a leg of today,
        so it can never blank today's figures. SUPERSEDED records (audited repair T-407) are never counted."""
        floor = (datetime.fromisoformat(today) - timedelta(days=2)).date().isoformat()
        # T-2130: the raw ISO text against the date (substr(x,1,10) >= 'YYYY-MM-DD' is exactly x >= 'YYYY-MM-DD'), so
        # each OR term has its index (migration 5, idx_personal_open) instead of substr() hiding the columns: no scan
        rows = packed_dicts(conn, "SELECT payload FROM personal_positions WHERE first_seen >= ? "
                            "OR status='OPEN' OR closed_at >= ?", (floor, floor))   # T-4303: one step, not a turn per row
        out = []
        for payload in trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows]):
            if payload.get("status") not in ("OPEN", "CLOSED"):
                continue
            day = self._session_day(payload)
            if day == today or (day < today and payload.get("carried_into") == today) \
                    or self._dated_after_its_close(payload, today):
                out.append(payload)
        return out

    @staticmethod
    def _dated_after_its_close(pos: dict, today: str) -> bool:
        """T-4223 (live 19 Nov 2026, Account B: two poll-based closes with a twin): a poll-based close (no fills) seen
        closing on ``today`` but stored with a LATER session date, as the old book-day rule (T-4013) wrote every record
        of the re-entry window. Such a date is no session of its own, so the record is today's: left out, it was never
        reconciled with its fills leg and the leg was stored a second time."""
        closed = _parse(pos.get("closed_at"))
        return (pos.get("status") == "CLOSED" and pos.get("pnl_basis") == "UNKNOWN_NO_FILLS"
                and closed is not None and closed.astimezone(IST).date().isoformat() == today
                and LegsMixin._session_day(pos) > today)

    def _mark_carried_in(self, stored: dict[str, dict], net: dict, now: datetime, today: str) -> None:
        """T-405: an earlier session's OPEN record whose contract Kite shows with an overnight quantity on the same
        side IS today's carried leg. Today's fills number the carried quantity as leg 1 (fills_basis.build_legs), so
        the record takes leg number 1 here, silently (no alert), instead of being closed and reopened at the first
        sync under a renumbered leg (false PERSONAL_CLOSED, duplicate record: 22550 CE and TATASTEEL, 8 Oct). The
        earlier leg number, the session and the realised figure booked before today are kept in `carry_in`."""
        for key, pos in stored.items():
            if pos.get("carried_into") == today or self._session_day(pos) >= today:
                continue
            if self._correct_false_carry(pos, now):   # T-2810: before its own-session leg number is replaced by 1
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
            row = net.get(key) or {}
            overnight = int(parse_number(row.get("overnight_quantity")) or 0)
            if not overnight or (overnight > 0) != (pos.get("side") == "BUY") or delivery.is_delivery(row):
                continue   # T-2389: a delivery's overnight quantity is a holding (_move_to_holdings), not a carry
            prior = pos.get("carry_in") or {}
            before = prior.get("realised_before", 0.0) if prior else 0.0
            booked = self._booked_in(pos, prior.get("day") or self._session_day(pos), overnight)
            # T-3739: the charges of those part exits (their sale orders and the buys they closed), so a closed carried
            # leg's net takes them off the money it booked earlier; before, only the closing day's orders were charged
            ch_prior, ch_prior_reason = fills_basis.charges_before_of(prior or None)
            ch_booked = fills_basis.booked_part_charges(pos, overnight, self._costs_cfg())
            # T-3739 (reopened 19 Nov): the fills of those part exits stay with the leg. The next fills read replaces
            # the record's fill list with the lots still held and the new session's fills, so until now only the
            # money was kept (realised_before) and a closed carried leg showed it with no fills behind it
            fills_before, fills_before_reason = fills_basis.fills_before_of(
                prior or None, pos.get("fill_list"), overnight, prior.get("day") or self._session_day(pos))
            if booked is None and fills_before is not None:   # the kept fill list is not that session's last read
                fills_before, fills_before_reason = None, "the fills this leg booked in its last session are unknown"
            pos["carry_in"] = {
                "fills_before": fills_before, "fills_before_reason": fills_before_reason,
                "day": today, "from_session": self._session_day(pos), "from_leg_no": pos.get("leg_no"),
                "overnight_quantity": overnight, "basis": "KITE_OVERNIGHT_QUANTITY",
                # realised by this leg in earlier sessions (partial exits); today's `realised` is today's part only
                "realised_before": None if before is None or booked is None else round(before + booked, 2),
                "charges_before": (None if ch_prior is None or ch_booked["total"] is None
                                   else round(ch_prior + ch_booked["total"], 2)),
                "charges_before_reason": ch_prior_reason or ch_booked["reason"]}
            pos.update(carried_into=today, leg_no=1)
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    @staticmethod
    def _booked_in(pos: dict, session: str, overnight: int) -> float | None:
        """T-2168 (RELIANCE 1200 CE, 29 Oct): the realised part a leg booked in ``session``, from the last FILLS read of
        that session (``session_realised``), never from ``realised`` a later no-fills read set to unknown (the pre-T-2158
        overnight reads wrote None at 00:00-06:55, and the 06:55 carry-in copied it). Unknown (None) when that read was of
        another session or held another quantity than Kite carried overnight (an exit after it is not in it). A record
        stored before T-2168 has no session figure: its ``realised`` is used, as before."""
        known = pos.get("session_realised")
        if known is None:
            return parse_number(pos.get("realised"))
        if known.get("session") != session or int(parse_number(known.get("open_quantity")) or 0) != abs(int(overnight)):
            return None
        return parse_number(known.get("realised"))

    CARRY_REPAIR_MAX_SESSIONS = 10   # sessions of stored fills one carry-in repair reads (a load bound, not a market rule)

    async def _repair_carry_in(self, client: httpx.AsyncClient, stored: dict[str, dict], now: datetime,
                               today: str) -> None:
        """T-2168 (b): a leg carried into ``today`` whose realised part from earlier sessions is unknown gets it from
        the server's stored broker fills of those sessions (read-only GET /kite/trade-journal?session_date=),
        FIFO from the leg's first fill (fills_basis.build_legs), once, audited in ``repair_history`` (the T-407 way:
        the previous value is kept; nothing is hand-edited). Only when the fills identify the leg: one OPEN leg on the
        record's side whose open quantity is Kite's overnight quantity and which started in the record's session at or
        before the Tracker first saw it. Otherwise the figure stays unknown and ``realised_before_repair`` says why. A
        failed read is retried at the next sync."""
        for key, pos in stored.items():
            carry = pos.get("carry_in") or {}
            if pos.get("carried_into") != today or carry.get("day") != today \
                    or carry.get("realised_before") is not None or carry.get("realised_before_repair"):
                continue
            found = await self._realised_from_store(client, key, pos, carry, today)
            if found is None:
                continue
            if found.get("realised_before") is None:
                carry["realised_before_repair"] = {"at": _iso(now), "status": "NOT_REPAIRABLE",
                                                   "reason": found["reason"], "ticket": "T-2168"}
            else:
                value = found["realised_before"]
                pos.setdefault("repair_history", []).append({
                    "type": "CARRY_IN_REALISED_BEFORE", "at": _iso(now), "ticket": "T-2168",
                    "sessions": found["sessions"], "basis": "FILLS_FIFO_V1 on the server's stored broker fills",
                    "previous": {"realised_before": carry.get("realised_before")}, "realised_before": value})
                carry.update(realised_before=value, realised_before_basis="STORED_SESSION_FILLS_FIFO_V1",
                             realised_before_repair={"at": _iso(now), "status": "REPAIRED", "ticket": "T-2168"},
                             # T-3739: the same stored fills give the part exits' own fills and charges (a session
                             # with no fills read left both unknown for good although the money was repaired)
                             fills_before=found["fills_before"], fills_before_reason=None,
                             charges_before=found["charges_before"]["total"],
                             charges_before_reason=found["charges_before"]["reason"])
            pos["carry_in"] = carry
            await asyncio.to_thread(self._save_one, pos, now)   # T-3485: off the event loop

    async def _realised_from_store(self, client: httpx.AsyncClient, key: str, pos: dict, carry: dict,
                                   today: str) -> dict | None:
        """{realised_before, sessions, fills_before, charges_before} or {realised_before: None, reason}; None when the
        store could not be read. T-3739: with the money, the fills that booked it (each with its session) and the
        charges of their orders ({"total", "reason"}); trades.repair_carried_fills reads stored legs through it too."""
        def unknown(reason: str) -> dict:
            return {"realised_before": None, "reason": reason}

        first = carry.get("from_session") or self._session_day(pos)
        if pos.get("carried"):
            return unknown("the leg was already carried into its first session: its entry is not in the stored fills")
        sched = tracker_schedule(self.cfg)
        if sched is None:
            return unknown("no trading calendar to list the sessions the leg was held")
        sessions, day = [], date.fromisoformat(first)
        while day.isoformat() < today:
            if len(sessions) >= self.CARRY_REPAIR_MAX_SESSIONS:
                return unknown(f"the leg was held more than {self.CARRY_REPAIR_MAX_SESSIONS} sessions")
            sessions.append(day.isoformat())
            day = shared.session.next_session(day, schedule=sched)
        if not sessions:
            return unknown("no earlier session")
        fills: list[dict] = []
        for session in sessions:
            # T-2809: one read per session and day; the leg's own account's store (T-3398)
            parsed = await self._session_fills(client, session, today, pos.get("account_id"))
            if parsed is None:
                return None
            if any(f is None for f in parsed):
                return unknown(f"a stored fill of {session} is unusable")
            mine = [f for f in parsed if fills_basis.contract_key(f) == key]
            if session == first and not mine:
                return unknown(f"the server's store has no fills of this contract for {session}")
            fills += mine
        legs = fills_basis.build_legs(fills).get(key) or []
        leg = legs[-1] if legs else None
        seen = _parse(pos.get("first_seen"))
        entry = _parse(leg.get("entry_at")) if leg else None
        if leg is None or leg["status"] != "OPEN" or leg["side"] != pos.get("side") \
                or leg["open_quantity"] != abs(int(parse_number(carry.get("overnight_quantity")) or 0)) \
                or entry is None or seen is None or entry > seen or session_day(entry, self.cfg) != first \
                or not leg.get("realised_known"):
            return unknown("the stored fills do not match this leg (side, carried quantity or entry)")
        overnight = abs(int(parse_number(carry.get("overnight_quantity")) or 0))
        rows = [{**r, "session": session_day(_parse(r["time"]), self.cfg)} for r in leg["fill_list"]]
        return {"realised_before": leg["realised"], "sessions": sessions,
                "fills_before": fills_basis.fills_before_of(None, rows, overnight, None)[0],
                "charges_before": fills_basis.booked_part_charges({**pos, "fill_list": leg["fill_list"]}, overnight,
                                                                  self._costs_cfg())}

    def _backfill_closed(self, legs: dict[str, list[dict]], net: dict, now: datetime, today: str) -> None:
        """Completed legs of today that have no record yet (first run mid-day, a missed poll): stored silently
        with correct per-leg figures; no alert is raised for history."""
        with self.repo.connect() as conn:
            records = self._records_today(conn, today)
        self._reconcile_observed_records(records, legs, now)
        self._repair_closed(records, legs, now)
        known = {(r["position_key"], r["leg_no"]) for r in records if r.get("leg_no") and r.get("status") != "SUPERSEDED"}
        legacy = {r["position_key"] for r in records if not r.get("leg_no") and r.get("status") != "SUPERSEDED"}
        for key, key_legs in legs.items():
            if key in legacy or key not in net:
                continue
            for leg in key_legs:
                if leg["status"] != "CLOSED" or (key, leg["leg_no"]) in known:
                    continue
                pos = self._leg_record(key, leg, net[key], now, today)
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)

    def _reconcile_observed_records(self, records: list[dict], legs: dict, now: datetime) -> None:
        """Repair only unknown poll-based closes corroborated by complete matching fills.

        Exact side, quantity, average and observed holding interval must identify one
        executed leg. Earlier, ambiguous and carried records remain unknown. Preserve
        the previous state in an audit; never alter the original broker fill ledger.
        """
        executed = [(key, leg) for key, rows in legs.items() for leg in rows if not leg.get("carried")]
        canonical = {(p.get("position_key"), p.get("leg_no")) for p in records
                     if p.get("status") == "CLOSED" and p.get("pnl_basis") == fills_basis.BASIS}
        for pos in sorted(records, key=lambda p: str(p.get("first_seen") or "")):
            if pos.get("status") != "CLOSED" or pos.get("pnl_basis") != "UNKNOWN_NO_FILLS" or pos.get("carried") or pos.get("carried_into"):
                continue
            seen, closed = _parse(pos.get("first_seen")), _parse(pos.get("closed_at"))
            if seen is None or closed is None or closed < seen:
                continue
            candidates = []
            for key, leg in executed:
                conversion = leg.get("product_reconciliation") or {}
                prior_product = pos.get("position_key") == conversion.get("from_key")
                if pos.get("position_key") != key and not prior_product:
                    continue
                number = conversion.get("from_leg_no") if prior_product else leg["leg_no"]
                if pos.get("leg_no") is not None and pos["leg_no"] != number:
                    continue
                entry = _parse(leg.get("entry_at"))
                end = _parse(leg.get("exit_at")) if leg["status"] == "CLOSED" else now
                if entry is None or end is None or not entry <= seen <= end or closed > now:
                    continue
                # T-4223: the quantity a poll-based record keeps is the LAST one the positions read showed: the leg's
                # whole quantity, or what was left after part of it was sold (the close seen seconds after the leg's)
                held = abs(parse_number(pos.get("quantity")) or 0)
                average = parse_number(pos.get("avg_price"))
                partly_left = 0 < held < leg["opened_qty"] and closed <= end + timedelta(seconds=120)
                if pos.get("side") != leg["side"] or not (held == leg["opened_qty"] or partly_left) \
                        or average is None or abs(average - leg["entry_avg"]) > 0.005:
                    continue
                premature_poll_close = leg["status"] == "CLOSED" and closed < end
                candidates.append((key, leg, prior_product, premature_poll_close))
            if len(candidates) != 1:
                continue
            key, leg, prior_product, premature_poll_close = candidates[0]
            previous = {field: pos.get(field) for field in ("status", "closed_at", "pnl_basis", "leg_no", "realised", "exit_price")}
            if prior_product or premature_poll_close or leg["status"] == "OPEN" or (key, leg["leg_no"]) in canonical:
                pos["status"] = "SUPERSEDED"
            else:
                self._close_fields(pos, leg, now)
                canonical.add((key, leg["leg_no"]))
            pos.setdefault("repair_history", []).append({"type": "BROKER_EXECUTION_RECONCILIATION",
                "at": _iso(now), "position_key": key, "leg_no": leg["leg_no"],
                "basis": "BROKER_NET_POSITION_AND_EXECUTED_FILLS", "previous": previous})
            with self.repo.connect() as conn:
                self._save(conn, pos, now)

    def _repair_closed(self, records: list[dict], legs: dict[str, list[dict]], now: datetime) -> None:
        """Today's CLOSED leg records whose figures were not computable from fills when they closed, recomputed once
        the fills agree with Kite (stored silently; no alert is raised again).

        Live 8 Oct 2026: The server caches the trade journal for 15 s (services/trade_journal.capture) while the Tracker
        polls positions every 10 s, so a leg that went flat was often seen flat BEFORE its exit fill was in the
        journal; it closed with realised unknown (UNKNOWN_NO_FILLS) and stayed unknown all day, which made the daily
        budget and lots-by-risk UNAVAILABLE. Also repaired: carried legs priced on the retired Kite-`realised` basis
        (a false 0). Only a fills leg with the SAME leg number, side and carried flag is used; nothing is guessed."""
        for pos in records:
            if pos.get("status") != "CLOSED" or not pos.get("leg_no"):
                continue
            # a record carried into today (T-405) is today's carried leg 1 although it was an entry of its own session
            carried = bool(pos.get("carried")) or bool(pos.get("carried_into"))
            # T-539: a carried leg closed before the day basis was kept gets only its carry_day (today's P&L input)
            day_only = carried and "carry_day" not in pos
            if pos.get("pnl_basis") != "UNKNOWN_NO_FILLS" \
                    and pos.get("carry_basis") not in fills_basis.RETIRED_CARRY_BASES and not day_only:
                continue
            leg = next((l for l in (legs.get(pos.get("position_key")) or [])
                        if l["leg_no"] == pos["leg_no"] and l["status"] == "CLOSED" and l["side"] == pos.get("side")
                        and bool(l["carried"]) == carried), None)
            if leg is None:
                continue
            if pos.get("pnl_basis") != "UNKNOWN_NO_FILLS" \
                    and pos.get("carry_basis") not in fills_basis.RETIRED_CARRY_BASES:
                self._set_carry_day(pos, leg, now)
                with self.repo.connect() as conn:
                    self._save(conn, pos, now)
                continue
            previous = {"pnl_basis": pos.get("pnl_basis"), "carry_basis": pos.get("carry_basis"),
                        "realised": pos.get("realised"), "exit_price": pos.get("exit_price"),
                        "exit_price_basis": pos.get("exit_price_basis"), "closed_at": pos.get("closed_at")}
            self._close_fields(pos, leg, now)
            pos["repaired"] = {"at": _iso(now), "from": previous,
                               "reason": "fills arrived after the close was seen" if previous["pnl_basis"]
                               == "UNKNOWN_NO_FILLS" else "carry price re-derived from Kite pnl (realised basis retired)"}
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
        from trades.personal_trades import PersonalTracker# the one class
        sign = 1 if pos["side"] == "BUY" else -1
        pos["product_reconciliation"] = leg.get("product_reconciliation")
        pos.update(status="CLOSED", closed_at=leg["exit_at"] or _iso(now), exit_price=leg["exit_avg"],
                   exit_price_basis="FILLS_AVERAGE_EXIT", realised=leg["realised"], unrealised=0.0, pnl=0.0,
                   leg_pnl=leg["realised"], avg_price=leg["entry_avg"], entry_price=leg["entry_avg"],
                   closed_quantity=leg["opened_qty"], max_quantity=leg["max_quantity"], leg_no=leg["leg_no"],
                   quantity=sign * leg["opened_qty"], avg_basis=fills_basis.BASIS, pnl_basis=fills_basis.BASIS,
                   lots=lots_of(leg["opened_qty"], pos.get("lot_size")),
                   leg_fills=leg["fills"], carry_basis=leg.get("carry_basis"),
                   # charges inputs (6 Oct): each executed order's value and the leg's buy/sell turnover
                   order_values=leg.get("order_values"), buy_value=leg.get("buy_value"),
                   sell_value=leg.get("sell_value"), fill_list=leg.get("fill_list"),
                   close_kind=leg.get("close_kind") or EXIT_FILLS)
        if leg.get("close_kind") == delivery.SOLD_FROM_HOLDINGS:
            # T-2389: shares sold from the account's holdings: bought in an earlier session (entry = the holding's
            # average from the server's holdings read), closed by today's sell fills; never an open short
            pos.update(close_kind=delivery.SOLD_FROM_HOLDINGS, holding=leg.get("holding"), carried=True,
                       holding_reason=leg.get("holding_reason"),
                       opened_at=None, opened_at_basis="HOLDING_BOUGHT_EARLIER", entry_price_basis=leg.get("carry_basis"))
        PersonalTracker._set_carry_day(pos, leg, now)
        set_leg_anchor(pos, leg, now=now)

    def _as_holdings_sale(self, pos: dict, leg: dict, now: datetime, reason: str) -> None:
        """T-2389: a stored delivery record that read a sale from holdings as an open short becomes that closed sale,
        in place (one record), audited in ``repair_history`` with the fields it had; no alert (nothing was traded now)."""
        previous = {k: pos.get(k) for k in ("status", "side", "quantity", "avg_price", "entry_price", "exit_price",
                                             "realised", "pnl_basis", "closed_at", "leg_no", "carried")}
        pos["side"] = leg["side"]
        self._close_fields(pos, leg, now)
        pos.setdefault("repair_history", []).append({"type": "DELIVERY_SALE_FROM_HOLDINGS", "at": _iso(now),
                                                     "ticket": "T-2389", "reason": reason, "previous": previous})
        with self.repo.connect() as conn:
            self._save(conn, pos, now)

    def _move_to_holdings(self, pos: dict, row: dict | None, now: datetime, today: str) -> None:
        """T-2389: a delivery bought in an earlier session and still held is the account's holding now (Kite moves it
        to holdings): the record leaves the trade lists with status MOVED_TO_HOLDINGS, no exit price, no P&L of its own
        (the Holdings view carries the shares) and no close alert."""
        pos.update(status=delivery.MOVED_TO_HOLDINGS, closed_at=_iso(now),
                   moved_to_holdings={"at": _iso(now), "session": today, "quantity": abs(pos.get("quantity") or 0),
                                      "average_price": parse_number(pos.get("avg_price")),
                                      "overnight_quantity": (row or {}).get("overnight_quantity"),
                                      "basis": "Kite CNC: a delivery still held after its session is a holding "
                                               "(kite.trade/docs/connect/v3/orders product CNC, retrieved 2026-10-30)"})
        with self.repo.connect() as conn:
            self._save(conn, pos, now)

    async def _apply(self, client: httpx.AsyncClient, body: dict, now: datetime, price_alerts: bool = True,
                     fills: list[dict] | None = None, quote_at: datetime | None = None) -> dict:
        opened = closed = 0
        # T-2389: a row is a trade by its trade quantity (a delivery's holdings part is not: delivery.trade_quantity)
        current = {position_key(r): r for r in body["open"] if delivery.trade_quantity(r)}
        net = {position_key(r): r for r in body["net"]}
        # T-3485: every SQLite read / write and JSON hydration of the pass runs on a worker thread, in the same order,
        # inside the sync's lock, so the event loop keeps serving ticks and reads while the database is slow
        stored = await asyncio.to_thread(self._stored_open)
        parked = self._parked(stored, body)   # T-3313: legs this read cannot speak for are left exactly as they are
        stored = {k: v for k, v in stored.items() if k not in parked}
        current = {k: v for k, v in current.items() if k not in parked}
        today = self._read_day(fills, net, stored, now)   # T-2158: the broker day of this read, never the calendar's
        entries = await self._carried_entries(client, net, today) if fills is not None else {}   # T-2809
        legs = self._legs(body, fills, now, today, entries)
        await asyncio.to_thread(self._mark_carried_in, stored, net, now, today)
        await self._repair_carry_in(client, stored, now, today)
        for key in [k for k in self._missing if k in current or k not in stored]:
            del self._missing[key]
        # Closed: stored OPEN positions missing from a successful read, whose side flipped, or whose leg ended
        # (a re-entry in the same contract is a NEW leg: close the old one, open the next).
        for key, pos in stored.items():
            row, key_legs = current.get(key), (legs or {}).get(key)
            alive = row is not None and (delivery.trade_quantity(row) > 0) == (pos["side"] == "BUY")
            leg = None
            if key_legs:
                last = key_legs[-1]
                if alive and last["status"] == "OPEN" and (pos.get("leg_no") in (None, last["leg_no"])
                                                           or entered_on(pos, last)):   # T-4203: its own entry fill
                    continue
                # a closed leg on the record's own side only (T-2389: a stored delivery "short" is not the closed
                # holdings sale of the same leg number); T-4203: the leg its own entry fill started, never another
                # leg that happens to carry the record's number
                leg = own_leg(pos, key_legs, "CLOSED")
                if leg is None and pos.get("leg_no") is None:
                    leg = next((l for l in reversed(key_legs) if l["status"] == "CLOSED"
                                and l["side"] == pos.get("side")), None)
                sale = next((l for l in key_legs if l.get("close_kind") == delivery.SOLD_FROM_HOLDINGS), None)
                if leg is None and sale is not None and delivery.is_delivery(pos) and pos.get("side") == "SELL":
                    await asyncio.to_thread(self._as_holdings_sale, pos, sale, now,
                                            "a delivery (CNC) sale was stored as an open short before T-2389")
                    closed += 1
                    continue
            elif alive:
                continue
            # T-2389: a delivery bought in an earlier session and no longer a trade quantity is the account's holding
            # now (Kite moves it to holdings): no exit, no made-up exit price. An absent row waits for the same
            # confirming reads as any close (T-408); a sale of it seen in today's fills closes it as usual (leg).
            if leg is None and delivery.is_delivery(pos) and pos.get("side") == "BUY"                     and self._session_day(pos) < today and (key in net or self._missing.get(key, 0) + 1 >= max(
                        1, int(self.cfg.close_confirm_reads))):
                self._missing.pop(key, None)
                await asyncio.to_thread(self._move_to_holdings, pos, net.get(key), now, today)
                continue
            if leg is None and row is None and key not in net:
                # T-408: absent from the read altogether (Kite keeps a position closed today in `net` with quantity
                # 0, so a flat row is a real close) and no fills leg confirms a close: an empty read right after a
                # restart looks the same, so close only after N consecutive successful reads show it gone.
                seen = self._missing.get(key, 0) + 1
                if seen < max(1, int(self.cfg.close_confirm_reads)):
                    self._missing[key] = seen
                    continue
            self._missing.pop(key, None)
            await asyncio.to_thread(self._close, pos, leg, now)
            closed += 1
        if legs:
            await asyncio.to_thread(self._backfill_closed, legs, net, now, today)
        stored = {k: v for k, v in (await asyncio.to_thread(self._stored_open)).items() if k not in parked}
        for key, row in current.items():
            pos = stored.get(key)
            fresh = self._from_row(row)
            self._live_overlay(fresh, now, quote_at)   # a live Kite tick, when there is one, is the price (8 Oct)
            key_legs = (legs or {}).get(key)
            leg = key_legs[-1] if key_legs and key_legs[-1]["status"] == "OPEN" else None
            if pos is None:
                carried = bool(leg["carried"]) if leg else carry_still_open(row)   # T-2810
                opened_at = (leg["entry_at"] if leg else _iso(now)) if not carried else None
                pos = {"id": await asyncio.to_thread(self._new_id, key, today), "position_key": key, "source": SOURCE, "status": "OPEN",
                       "first_seen": _iso(now), "session_date": today, "carried": carried, "opened_at": opened_at,
                       "opened_at_basis": "CARRIED_FROM_EARLIER_SESSION" if carried
                       else ("FIRST_FILL" if leg else "FIRST_SEEN_BY_TRACKER"),
                       "levels": None, "levels_at_entry": None, "levels_requested_at": None, "events_seen": [],
                       "targets_hit": 0, "peak": None, "trail_state": None, "current_stop": None,
                       "anchor_entry": None, **fresh}
                self._overlay_leg(pos, leg, fresh["ltp"], now, row, today)
                await asyncio.to_thread(self._save_opened, pos, row, now)
                opened += 1
            else:
                # Adding or reducing size changes the average and quantity only (T-253, trade-analysis F5): no
                # re-request, no moved stop or target. T-2792: the levels follow the latest signal (_follow_signal).
                old_qty = abs(pos.get("quantity") or 0)
                pos.update(fresh)
                self._overlay_leg(pos, leg, fresh["ltp"], now, row, today)
                await asyncio.to_thread(self._position_added, pos, old_qty, now)
            await self._ensure_levels(client, pos, now)
            await self._follow_signal(client, pos, now)   # T-2792: the latest signal plan of the contract
            if pos.get("kind") == "OPTION":
                pos["underlying_quote"] = await self._underlying(client, pos.get("underlying"), now)
                if self._expiry_close_wanted(pos, now):   # T-4015: only from its expiry day on (no thread hop before)
                    await asyncio.to_thread(self._read_expiry_close, pos, now)
            if price_alerts and self._quote_ok(quote_at, now):
                await self._check(client, pos, now)
                await asyncio.to_thread(self._time_check, pos, now)
            else:
                await asyncio.to_thread(self._save_one, pos, now)
        return {"open_positions": len(current), "opened": opened, "closed": closed, "book_day": today,
                "parked_legs": len(parked)}

    def _save_opened(self, pos: dict, row: dict, now: datetime) -> None:
        """A new leg's record and its OPENED event, one transaction (T-3485: run on a worker thread)."""
        with self.repo.connect() as conn:
            self._save(conn, pos, now)
            exits = exits_today_of(row, pos.get("side"))   # T-2794: a blended Kite average is said as one
            self._emit(conn, pos, OPENED, "", pos["ltp"], now, opened_text(pos, exits),
                       {"avg_basis": pos.get("avg_basis"), "exits_today": exits})
            awareness.record_safely(conn, pos, "ENTRY", now, provenance=_provenance())   # T-3775: what was on show

    @staticmethod
    def _parked(stored: dict[str, dict], body: dict) -> set[str]:
        """T-3313 (owner 12 Nov 2026: the app works with ANY one Kite key; a further account is tracked apart). The
        stored OPEN legs this positions read cannot speak for: a leg of an account this pass did not read
        (``accounts_read``; the primary only when absent), and a leg stamped with another Zerodha login's mark than the
        one its account read now (``user_marks``: the primary key was swapped to another Zerodha account). Such a leg is
        never closed, updated or merged with the new login's row of the same contract; it waits for its own login.
        A leg with no mark (stored before T-3313) or a read whose mark is unknown is treated as before."""
        read = set(body.get("accounts_read") or (PRIMARY_ACCOUNT,))
        marks = body.get("user_marks") or {}
        out = set()
        for key, pos in stored.items():
            account = account_of_key(key)
            mark, own = marks.get(account), pos.get("kite_user")
            if account not in read or (mark and own and mark != own):
                out.add(key)
        return out

    def _position_added(self, pos: dict, old_qty: float, now: datetime) -> None:
        """T-400 H5: quantity raised on an open leg (INFO fact, once per new quantity).
        T-2844 (live 5 Nov 11:03 NIFTY 24500 CE: "Added 1 lot at 125.48 ... Open risk now ₹3,923.60"; the add filled at
        239.85 and the open risk at the stop was ₹11,358.76): the positions read showed the new quantity before the
        trade journal held the add's fill, so the average was Kite's net average (102.66, blended over the lots sold
        today) and the add price was worked back from two different averages. The fact now waits until the leg is on
        the fills basis (``add_pending``), its price is the add's own fills and its open risk is risk_now's figure."""
        new_qty = abs(pos.get("quantity") or 0)
        pending = pos.get("add_pending") or {}
        base = int(pending.get("from_qty") or 0) or int(old_qty or 0)
        if not base or new_qty <= base:
            pos.pop("add_pending", None)
            return
        if pos.get("avg_basis") != fills_basis.BASIS:
            pos["add_pending"] = {"from_qty": base}   # the add's fills are not read yet
            return
        pos.pop("add_pending", None)
        lot = parse_number(pos.get("lot_size")) or 1.0
        added = new_qty - base
        price = add_price(pos.get("fill_list"), pos.get("side"), added)
        entry, initial = parse_number(pos.get("anchor_entry")), parse_number((pos.get("levels") or {}).get("stop"))
        side = 1 if pos.get("side") == "BUY" else -1
        r_at_add = (round(side * (price - entry) / abs(entry - initial), 2)
                    if None not in (price, entry, initial) and entry != initial else None)
        lots_added = added / lot
        stop = stop_in_force(pos)["stop"]
        loss = self._loss_text(pos, stop).replace(" Loss if the stop fills now:", " Open risk now")
        text = (f"Added {lots_added:g} lot{'s' if lots_added != 1 else ''}"
                + (f" at {price:,.2f}" if price is not None else "")
                + (f" (R-multiple {r_at_add:+.2f} at the add)" if r_at_add is not None else "")
                + f". Now {new_qty / lot:g} lots.{loss}")
        costs = self._costs()
        open_risk = self._risk_now(pos, self._risk_inputs(pos, costs), costs)["risk_at_stop"]
        with self.repo.connect() as conn:
            self._emit(conn, pos, "POSITION_ADDED", str(int(new_qty)), price, now, text,
                       {"add_price": price, "added_quantity": added, "open_risk_at_stop": open_risk,
                        "stop_in_force": stop, "ladder_at_add": self._ladder_at_add(pos, base, new_qty, price, stop)})
            awareness.record_safely(conn, pos, "ADD", now, discriminator=str(int(new_qty)),
                                    events=awareness.events_of(conn, pos["id"]), provenance=_provenance())   # T-3775

    @staticmethod
    def _ladder_at_add(pos: dict, quantity_before: float, quantity_after: float, add_price: float | None,
                       stop_in_force: float | None) -> dict:
        """D-42 (owner 21 Nov 2026, recording only): the ladder as it stood at one add, kept in the add's event so a later
        study can decide how an add should move it. The leg keeps the FIRST ENTRY's ladder (its stop at entry and
        targets); nothing is re-anchored here. Target, stop, average and quantity at that moment, plus the targets
        already reached."""
        levels = pos.get("levels") or {}
        return {"basis": "FIRST_ENTRY_LADDER", "quantity_before": quantity_before, "quantity_after": quantity_after,
                "add_price": add_price, "average": parse_number(pos.get("avg_price")),
                "first_entry": parse_number(pos.get("anchor_entry")), "stop_at_entry": parse_number(levels.get("stop")),
                "stop_in_force": stop_in_force, "targets": [t for t in (parse_number(v) for v in levels.get("targets") or [])
                                                            if t is not None], "targets_hit": int(pos.get("targets_hit") or 0)}

    EXPIRY_CLOSE_RETRY_SECONDS = 300  # how often an expiry close market-data does not hold yet is asked again (a load bound)

    @staticmethod
    def _expiry_close_wanted(pos: dict, now: datetime) -> bool:
        """An option on or past its expiry date that has no expiry close yet (cheap: no calendar read, no I/O)."""
        expiry = str(pos.get("expiry") or "")[:10]
        return (pos.get("kind") == "OPTION" and not isinstance(pos.get("expiry_close"), dict) and bool(expiry)
                and expiry <= now.astimezone(IST).date().isoformat())

    def _read_expiry_close(self, pos: dict, now: datetime, force: bool = False) -> bool:
        """T-4015: an index option whose contract has expired (personal_config.contract_expired, shared.session) gets
        its index's OFFICIAL close of the expiry day (trades.day_range.official_close: market-data's recorded day bar,
        read only once the session owner says the close is known; no Kite call), kept on the leg as ``expiry_close``:
        the final settlement price of the INDEX_CLOSE basis (trades.expiry_settlement.final_price). One answer per
        index and expiry day for every leg; an unknown one is asked again after EXPIRY_CLOSE_RETRY_SECONDS (``force``:
        now, for the leg being closed). True when the leg got its close. Blocking read: call it off the event loop."""
        if not self._expiry_close_wanted(pos, now):
            return False
        expiry = str(pos["expiry"])[:10]
        root = index_root(expiry_settlement.underlying_of(pos) or "")
        if root is None or contract_expired(pos, now, self.cfg) is None:
            return False
        day = date.fromisoformat(expiry)
        kept = self._expiry_closes.get((root, day))
        if kept is None or (kept[1].get("price") is None and (
                force or (now - kept[0]).total_seconds() >= self.EXPIRY_CLOSE_RETRY_SECONDS)):
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(5.0, connect=1.0)) as client:
                answer = day_range.official_close(client, root, day, now, tracker_schedule(self.cfg))
            kept = self._expiry_closes[(root, day)] = (now, answer)
        if kept[1].get("price") is None:
            return False
        pos["expiry_close"] = dict(kept[1])
        return True

    def _settle_expired(self, pos: dict, now: datetime) -> dict | None:
        """T-4015 / T-3930 (live 13 Nov: SENSEX 12 Nov 82600 CE, gone from Kite the morning after its expiry, closed
        "Net not known" at 08:51 at its last price): a leg with no exit fill whose contract has expired is BOOKED at
        its settlement (trades.expiry_settlement.settled_fields), dated at the end of the contract's trading on its
        expiry day. Returns the settlement record when booked, None when it is not an expired leg or its settlement
        is not known (the caller then closes it as before: unknown, never a made-up figure)."""
        expired = contract_expired(pos, now, self.cfg)
        if expired is None:
            return None
        self._read_expiry_close(pos, now, force=True)
        record = expiry_settlement.settlement_record(pos, day_end=expiry_settlement.parse_at(expired.get("day_end")),
                                                     costs=self._costs_cfg())
        fields, _why = expiry_settlement.settled_fields(pos, record, expired.get("ended_at") or expired.get("day_end"))
        if fields is None:
            return None
        pos.update(fields)
        return record

    def _close(self, pos: dict, leg: dict | None, now: datetime) -> None:
        """Close from the leg's fills (exit average, realised, close time = last fill). Without a leg the exit is
        the last polled LTP (approximate) and the realised figure is unknown; Kite's day-average price is never
        used (T-253, trade-analysis F2)."""
        settled = None
        if leg is not None:
            self._close_fields(pos, leg, now)
            exit_price, basis = leg["exit_avg"], "FILLS_AVERAGE_EXIT"
        elif (settled := self._settle_expired(pos, now)) is not None:
            exit_price, basis = pos["exit_price"], pos["exit_price_basis"]
        else:
            exit_price = pos.get("ltp")
            basis = "LAST_POLLED_LTP" if exit_price is not None else None
            pos.update(status="CLOSED", closed_at=_iso(now), exit_price=exit_price, exit_price_basis=basis,
                       close_kind=NOT_IN_ACCOUNT, realised=None, unrealised=0.0, pnl=None, leg_pnl=None,
                       pnl_basis="UNKNOWN_NO_FILLS", fill_list=None)
        text = (f"{pos['tradingsymbol']} is no longer open in the account (exit ~{exit_price}, "
                f"{basis or 'exit price unknown'}).")
        if settled is not None:
            day = date.fromisoformat(settled["expiry"])
            text = (f"{pos['tradingsymbol']} expired on {day.day} {day:%b} and is booked at its settlement: "
                    + ("worth nothing" if settled["state"] == expiry_settlement.EXPIRED_WORTHLESS
                       else f"{exit_price:,.2f} a unit") + f" (index close {settled['final_price']:,.2f}).")
        with self.repo.connect() as conn:
            self._save(conn, pos, now)
            self._emit(conn, pos, "PERSONAL_CLOSED", "", exit_price, now, text)
            awareness.record_safely(conn, pos, "EXIT", now, events=awareness.events_of(conn, pos["id"]),
                                    provenance=_provenance())   # T-3775: the plan and alerts on show at the exit
