"""The idea store's notify log and the checks a pass makes before an entry is offered (agreeing ideas, re-entry after a
stop, direction conflicts, late entries, withdrawals, contract screen). Repository role: reads and writes the idea
database; fails on a locked database."""
from __future__ import annotations

import logging
import json
import sqlite3
from datetime import date, datetime
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.idea_store_read import IDEA_TERMINAL_STATUS
from ideas import clock as clk
from ideas.ideas.level_check import ENTRY_TYPES
from ideas.ideas.lifecycle import Idea, stable_id
from ideas.ideas.messages import NOT_OFFERED_EVENT
from shared.contracts.money import rupee_price
from ideas.ideas import my_strategies, paper_trials
from shared.session import IST
from ideas.inbox import ALERT_ONLY
from ideas.ideas.store_schema import WITHDRAWAL_EVENT, WITHDRAWN
from ideas.ideas.store_rows import _json

_log = logging.getLogger("ideas.ideas.store")   # the store's one log name (operations rows and filters keep it)


class OfferChecksMixin:
    """The notify log and pre-offer checks part of ideas.ideas.store.IdeaStore."""

    def _log_notify(self, conn: sqlite3.Connection, idea: Idea, event, why: dict | None) -> None:
        """Record whether a new event reached the inbox (``why`` None) or which rule kept it out. ENTRY events go to
        idea_notify_log; a silenced follow-up (target, stop, exit, ...) is logged with its rule."""
        if event.type not in ENTRY_TYPES:
            if why is not None:
                _log.info("idea_followup_silenced idea_id=%s event_id=%s type=%s reason=%s owner=%s", idea.idea_id,
                          event.event_id, event.type, why.get("reason"), why.get("owner") or "-")
            return
        try:
            conn.execute("INSERT OR IGNORE INTO idea_notify_log (event_id, idea_id, mode, session, type, segment, family,"
                         " at, shown, reason, cap) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (event.event_id, idea.idea_id, self.mode, event.at.astimezone(IST).date().isoformat(),
                          event.type, "FNO" if idea.kind == "OPTION" else "STOCK", idea.family,
                          event.at.astimezone(IST).isoformat(), 0 if why else 1,
                          (why or {}).get("reason"), (why or {}).get("cap")))
        except sqlite3.Error:   # visibility aid only: never blocks saving an idea or routing its alert
            _log.warning("idea_notify_log_failed event_id=%s", event.event_id, exc_info=True)

    def _live_entries(self, conn: sqlite3.Connection, idea: Idea) -> list[dict]:
        """The stored live option ideas of this mode and session on this idea's underlying and CE / PE whose ENTRY reached
        the inbox (idea_notify_log, in save order), newest last, without the idea itself: {idea_id, status, family, side,
        at, contract, held}. Unreadable: []."""
        ended = sorted(IDEA_TERMINAL_STATUS)
        try:
            rows = conn.execute(
                "SELECT n.idea_id, n.at, i.status, i.family, i.side, i.payload_json, e.detail_json FROM idea_notify_log n"
                " JOIN ideas i ON i.idea_id = n.idea_id LEFT JOIN idea_events e ON e.event_id = n.event_id"
                f" WHERE n.mode=? AND n.session=? AND n.shown=1 AND i.symbol=? AND i.kind='OPTION'"
                f" AND n.type IN ({','.join('?' * len(ENTRY_TYPES))}) AND i.status NOT IN ({','.join('?' * len(ended))})"
                " ORDER BY n.rowid",
                (self.mode, idea.opened_session.isoformat(), idea.symbol, *ENTRY_TYPES, *ended)).fetchall()
        except sqlite3.Error:
            _log.warning("idea_live_entries_read_failed idea_id=%s", idea.idea_id, exc_info=True)
            return []
        option_type = (idea.contract or {}).get("option_type")
        out: list[dict] = []
        for row in rows:
            try:
                contract = json.loads(row["payload_json"] or "{}").get("contract") or {}
            except (TypeError, ValueError, AttributeError):
                continue
            if row["idea_id"] != idea.idea_id and contract.get("option_type") == option_type:
                out.append({"idea_id": row["idea_id"], "status": row["status"], "family": row["family"],
                            "side": row["side"], "at": row["at"], "contract": contract,
                            "held": '"backtest_hold"' in (row["detail_json"] or "")})
        return out


    def _agreeing_line(self, conn: sqlite3.Connection, idea: Idea) -> str | None:
        """T-3110 (owner 6 Nov 2026; evidence: 85 ideas this rule silenced, +0.146 R, no worse than those shown): the plain
        line of an option idea that another live idea already alerted on the same underlying and CE / PE, naming it. A
        label only: two ideas agreeing is said, never scored."""
        if idea.kind != "OPTION" or not isinstance(idea.contract, dict):
            return None
        from ideas.ideas.card_readiness import type_label
        others = [r for r in self._live_entries(conn, idea) if r["side"] == idea.side]
        if not others:
            return None
        first = others[0]
        name = first["contract"].get("label") or first["contract"].get("tradingsymbol") or idea.symbol
        more = f" and {len(others) - 1} more" if len(others) > 1 else ""
        return (f"Another idea type agrees: {type_label((first['family'], first['side'], 'OPTION'))} on {name}, "
                f"since {clk.ist_hhmm(datetime.fromisoformat(first['at']))}{more}")

    def _not_offered(self, conn: sqlite3.Connection, idea: Idea, event, reason: str, why: str,
                     at: datetime | None = None) -> dict | None:
        """T-3110 (owner 6 Nov 2026: data-safety drops no longer vanish): an event a data-safety rule keeps from being an
        entry (``reason``: levels_invalid, contract_refused, sell_not_offered, replayed, missed_ended) raises ONE info row
        per idea and reason, saying why: ALERT_ONLY, kind NOT_OFFERED (no tier names it, so INFO: no sound, no banner, and
        an old bar never rings), never approvable. ``at``: when it is reported, for an event of an earlier day. Returns
        the new inbox row, or None when this idea already said so."""
        event_id = stable_id(idea.idea_id, NOT_OFFERED_EVENT, reason)
        if conn.execute("SELECT 1 FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone() is not None:
            return None
        subject = (idea.contract or {}).get("label") or idea.symbol
        when = (at or event.at).astimezone(IST)
        message = "\n".join([f"Not offered: {subject}", f"{why}.", "Information only: it cannot be acted on.",
                             f"{when:%d %b %Y %H:%M IST}"])
        payload = {"idea_id": idea.idea_id, "event_type": NOT_OFFERED_EVENT, "entry_event": event.type, "price": event.price,
                   "detail": {"reason": reason, "why": why, "bar_time": event.at.isoformat()}, "mode": "ALERT",
                   "kind": idea.kind, "symbol": idea.symbol, "side": idea.side, "contract": idea.contract}
        return self.inbox.accept_in(conn, event_id=event_id, source="IDEAS",
                                    category="OPTION_IDEA" if idea.kind == "OPTION" else "STOCK_IDEA",
                                    title=f"NOT OFFERED · {subject}", message=message, payload=payload,
                                    symbol=idea.symbol, event_at=when.isoformat(), status=ALERT_ONLY)


    def open_ids_before(self, session: date) -> frozenset[str]:
        """T-3013: ids of the stored ideas opened before ``session`` that have not ended (status not in
        IDEA_TERMINAL_STATUS). Only these past-session ideas can still get a new event from a live save: any other
        past-session derivation is skipped (never stored, T-365) or frozen (TERMINAL, history_check). T-1491: an idea on
        its own stored levels is left out too: no derivation of it is saved, whichever pass makes one."""
        terminal = sorted(IDEA_TERMINAL_STATUS)
        with self.connect() as conn:
            return frozenset(r["idea_id"] for r in conn.execute(
                f"SELECT idea_id FROM ideas WHERE opened_session<? AND status NOT IN ({','.join('?' * len(terminal))})"
                " AND idea_id NOT IN (SELECT idea_id FROM idea_own_levels)", (session.isoformat(), *terminal)))

    def _reentry_after_stop(self, conn: sqlite3.Connection, idea: Idea) -> dict | None:
        """T-1351: the latest earlier idea of this session on the same contract (stock: symbol and side; option: the
        underlying, side and CE / PE) that ended at its stop before this idea's first event, as a plain fact with its
        result per lot (per share for a stock), else None. A label only; nothing is suppressed."""
        if not idea.events:
            return None
        since = idea.events[0].at
        option_type = (idea.contract or {}).get("option_type") if idea.kind == "OPTION" else None
        try:
            rows = conn.execute(
                f"SELECT idea_id, payload_json FROM ideas WHERE mode=? AND opened_session=? AND symbol=? AND kind=?"
                f" AND side=? AND idea_id<>? AND status IN ({','.join('?' * len(IDEA_TERMINAL_STATUS))})",
                (self.mode, idea.opened_session.isoformat(), idea.symbol, idea.kind, idea.side, idea.idea_id,
                 *sorted(IDEA_TERMINAL_STATUS))).fetchall()
            best = None
            for row in rows:
                payload = json.loads(row["payload_json"] or "{}")
                contract = payload.get("contract") or {}
                if option_type is not None and contract.get("option_type") != option_type:
                    continue
                events = conn.execute("SELECT type, at, price FROM idea_events WHERE idea_id=? AND void_reason IS NULL"
                                      " ORDER BY at, rowid", (row["idea_id"],)).fetchall()
                entry = next((e for e in events if e["type"] in ("ACTIVATED", "NEW_IDEA")), None)
                stop = next((e for e in events if e["type"] in STOP_HIT_KINDS), None)
                if entry is None or stop is None or stop["price"] is None or entry["price"] is None:
                    continue
                stop_at = datetime.fromisoformat(stop["at"])
                if stop_at > since or (best is not None and stop_at <= best[0]):
                    continue
                best = (stop_at, row["idea_id"], payload, entry, stop)
        except (sqlite3.Error, TypeError, ValueError):   # a label only: unreadable history never blocks saving
            _log.warning("idea_reentry_read_failed idea_id=%s", idea.idea_id, exc_info=True)
            return None
        if best is None:
            return None
        stop_at, first_id, payload, entry, stop = best
        sign = 1 if idea.side == "BUY" else -1
        lot = int((payload.get("contract") or {}).get("lot_size") or 0) if idea.kind == "OPTION" else 0
        points = round(sign * (float(stop["price"]) - float(entry["price"])), 2)
        rupees = round(points * lot, 2) if lot else None
        unit = "per lot" if lot else "per share"
        amount = rupee_price(abs(rupees if rupees is not None else points))
        result = f"{amount} {'loss' if points < 0 else 'gain'} {unit} on the first"
        hhmm = clk.ist_hhmm(stop_at)
        return {"idea_id": first_id, "family": payload.get("family"),
                "label_first": (payload.get("contract") or {}).get("label") or payload.get("symbol"),
                "stop_event": stop["type"], "stop_at": stop["at"], "stop_hhmm": hhmm, "entry": entry["price"],
                "exit": stop["price"], "points": points, "lot_size": lot or None, "rupees_per_lot": rupees,
                "label": f"RE-ENTRY after stop at {hhmm} ({result})"}

    def notify_summary(self, session: date) -> dict:
        """Today's entry ideas shown vs kept out of the inbox, by rule and segment (GET /monitor ``silenced``).
        Read-only; counts start with the first pass after idea_notify_log existed."""
        day = session.isoformat()
        with self.connect() as conn:
            rows = conn.execute("SELECT segment, shown, reason, cap, at FROM idea_notify_log WHERE mode=? AND session=?"
                                " ORDER BY at", (self.mode, day)).fetchall()
        out = {"session": day, "total": 0, "shown": 0, "by_reason": {}, "by_segment": {}}
        for row in rows:
            seg = out["by_segment"].setdefault(row["segment"], {"shown": 0, "silenced": 0, "by_reason": {},
                                                               "budget_cap": None, "budget_full_at": None})
            if row["shown"]:
                out["shown"] += 1
                seg["shown"] += 1
                continue
            reason = row["reason"] or "unknown"
            out["total"] += 1
            seg["silenced"] += 1
            out["by_reason"][reason] = out["by_reason"].get(reason, 0) + 1
            seg["by_reason"][reason] = seg["by_reason"].get(reason, 0) + 1
            if reason == "session_budget":
                seg["budget_cap"] = row["cap"] if row["cap"] is not None else seg["budget_cap"]
                seg["budget_full_at"] = seg["budget_full_at"] or row["at"]   # first event refused for the budget
        # alert-flow audit 9 Oct 2026: the kept-out entries themselves (newest first, bounded), each with its rule, so the
        # desk can list them for review instead of a bare count. Read-only.
        out["items"] = []
        with self.connect() as conn:
            # T-1352: an idea attached to another's contract was never created: its name comes from the attachment
            kept = conn.execute("SELECT n.event_id, n.idea_id, n.type, n.segment, n.family, n.at, n.reason, n.cap,"
                                " COALESCE(i.symbol, a.symbol) AS symbol, i.payload_json, a.label AS attached_label,"
                                " a.owner_idea_id FROM idea_notify_log n LEFT JOIN ideas i ON i.idea_id = n.idea_id"
                                " LEFT JOIN idea_contract_attachments a ON a.idea_id = n.idea_id AND a.mode = n.mode"
                                " WHERE n.mode=? AND n.session=? AND n.shown=0 ORDER BY n.at DESC, n.event_id"
                                " LIMIT ?", (self.mode, day, self.KEPT_ITEMS_LIMIT)).fetchall()
        for row in kept:
            label = None
            try:
                label = ((json.loads(row["payload_json"]) if row["payload_json"] else {}).get("contract") or {}).get("label")
            except (TypeError, ValueError):
                label = None
            item = {"event_id": row["event_id"], "idea_id": row["idea_id"], "type": row["type"],
                    "segment": row["segment"], "family": row["family"], "at": row["at"],
                    "reason": row["reason"] or "unknown", "cap": row["cap"], "symbol": row["symbol"],
                    "label": label or row["attached_label"] or row["symbol"]}
            if row["owner_idea_id"]:
                item["owner"] = row["owner_idea_id"]
            out["items"].append(item)
        out["items_limit"] = self.KEPT_ITEMS_LIMIT
        return out

    KEPT_ITEMS_LIMIT = 50


    def _direction_conflict(self, conn: sqlite3.Connection, idea: Idea, event, arbiter: dict, detected: datetime,
                            now: str, routable: bool) -> dict | None:
        """T-1353: the direction arbiter for one idea with a new entry event. The pair is found when the idea POSTS
        (IDEA / NEW_IDEA) while an opposite-direction idea on the same underlying is live the same session
        (direction_arbiter.LIVE_STATUSES), recorded once, and returned as a plain fact on every later entry event of
        the newer idea. The rule (``arbiter['rule']``, default off) acts only at the post of a routable entry:
        withdraw_older withdraws an older side still PENDING / APPROACHING (labelled; never an ACTIVE one)."""
        from ideas.ideas import direction_arbiter as da
        mine = da.direction(idea.kind, idea.side, idea.contract)
        if mine is None or paper_trials.is_trial(idea.family):   # T-2960: a paper trial takes no part in the arbiter
            return None
        rule = arbiter.get("rule", "off")
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT c.*, i.status AS live_status FROM idea_direction_conflicts c LEFT JOIN ideas i"
                " ON i.idea_id = c.other_idea_id WHERE c.idea_id=? AND c.mode=? ORDER BY c.other_since DESC",
                (idea.idea_id, self.mode))]
            if not rows and event.type in da.POST_TYPES:
                rows = self._record_conflicts(conn, idea, event, mine, rule, detected, now, routable)
        except (sqlite3.Error, TypeError, ValueError):   # a label only: unreadable history never blocks saving
            _log.warning("idea_direction_conflict_failed idea_id=%s", idea.idea_id, exc_info=True)
            return None
        if not rows:
            return None
        top = rows[0]
        status = top.get("live_status") or top.get("other_status")
        since = clk.ist_hhmm(datetime.fromisoformat(top["other_since"])) if top["other_since"] else None
        posted = clk.ist_hhmm(datetime.fromisoformat(top["idea_at"])) if top["idea_at"] else None
        return {"other_idea_id": top["other_idea_id"], "other_label": top["other_label"],
                "other_word": top["other_side"], "other_status": status, "other_since": top["other_since"],
                "idea_at": top["idea_at"], "pairs": len(rows), "rule": top["rule"], "action": top["action"],
                "label": da.fact(top["idea_side"], top["other_side"], top["other_label"], since, posted, top["action"])}

    def live_ideas_today(self, session: date) -> list[dict]:
        """T-3093: today's live ideas, oldest first, for the exposure fact (direction_arbiter.exposure_of). Read only."""
        from ideas.ideas import direction_arbiter as da
        live = sorted(da.LIVE_STATUSES)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT idea_id, kind, side, json_extract(payload_json, '$.contract.option_type') AS option_type FROM ideas"
                f" WHERE mode=? AND opened_session=? AND status IN ({','.join('?' * len(live))}) ORDER BY entry_at, idea_id",
                (self.mode, session.isoformat(), *live)).fetchall()
        return [dict(r) for r in rows]

    def my_signal_sides(self, session: date) -> dict[str, int]:
        """Today's My strategy signals by side, whatever became of them: a bought call long, a bought put short. Read only, a fact on the Desk."""
        with self.connect() as conn:
            rows = conn.execute("SELECT json_extract(payload_json, '$.contract.option_type') AS option_type, COUNT(*) AS n FROM ideas"
                                " WHERE mode=? AND opened_session=? AND family LIKE ? GROUP BY 1",
                                (self.mode, session.isoformat(), f"{my_strategies.FAMILY_PREFIX}%")).fetchall()
        found = {r["option_type"]: r["n"] for r in rows}
        return {"long": found.get("CE", 0), "short": found.get("PE", 0)}

    def _record_conflicts(self, conn: sqlite3.Connection, idea: Idea, event, mine: int, rule: str,
                          detected: datetime, now: str, routable: bool) -> list[dict]:
        """T-1353: record (once) every live opposite-direction idea on this idea's underlying when it posts, and apply
        the rule in force (default off: LABEL_ONLY)."""
        from ideas.ideas import direction_arbiter as da
        live = sorted(da.LIVE_STATUSES)
        found = conn.execute(
            f"SELECT idea_id, kind, side, status, family, payload_json FROM ideas WHERE mode=? AND opened_session=?"
            f" AND symbol=? AND idea_id<>? AND status IN ({','.join('?' * len(live))})",
            (self.mode, idea.opened_session.isoformat(), idea.symbol, idea.idea_id, *live)).fetchall()
        my_word = da.side_word(idea.kind, idea.contract, mine)
        my_label = (idea.contract or {}).get("label") or idea.symbol
        out = []
        for row in found:
            if paper_trials.is_trial(row["family"]):   # T-2960: a paper trial idea never holds or withdraws a card
                continue
            payload = json.loads(row["payload_json"] or "{}")
            other = da.direction(row["kind"], row["side"], payload.get("contract"))
            if other is None or other != -mine:
                continue
            ended = self._ended_now.get(row["idea_id"])
            if ended is not None and ended <= event.at:   # T-1725: lapsed before this post (same save, written later)
                continue
            first = conn.execute(f"SELECT MIN(at) AS at FROM idea_events WHERE idea_id=? AND void_reason IS NULL AND type"
                                 f" IN ({','.join('?' * len(da.SINCE_TYPES))})", (row["idea_id"], *da.SINCE_TYPES)).fetchone()
            since = first["at"] if first is not None else None
            action = da.LABEL_ONLY
            if routable and rule == "withdraw_older" and row["status"] in da.PENDING_STATUSES:
                if self._withdraw(conn, row["idea_id"], da.WITHDRAW_REASON, detected):
                    action = da.WITHDRAWN_OLDER
                    self._arbiter_out_now.add(row["idea_id"])
                    self.last_save.setdefault("arbiter_withdrawn", []).append(row["idea_id"])
            rec = {"idea_id": idea.idea_id, "other_idea_id": row["idea_id"], "mode": self.mode,
                   "session": idea.opened_session.isoformat(), "symbol": idea.symbol, "idea_side": my_word,
                   "idea_label": my_label, "idea_at": event.at.isoformat(),
                   "other_side": da.side_word(row["kind"], payload.get("contract"), other),
                   "other_label": (payload.get("contract") or {}).get("label") or payload.get("symbol"),
                   "other_since": since, "other_status": row["status"], "rule": rule, "action": action,
                   "recorded_at": now}
            conn.execute(f"INSERT OR IGNORE INTO idea_direction_conflicts ({', '.join(rec)}) VALUES"
                         f" ({','.join('?' * len(rec))})", tuple(rec.values()))
            self._note(conn, "idea_state_changed", [row["idea_id"]])
            _log.info("idea_direction_conflict idea_id=%s other=%s symbol=%s rule=%s action=%s", idea.idea_id,
                      row["idea_id"], idea.symbol, rule, action)
            out.append({**rec, "live_status": WITHDRAWN if action == da.WITHDRAWN_OLDER else row["status"]})
        out.sort(key=lambda r: r["other_since"] or "", reverse=True)
        return out

    _UNSET = object()


    def _superseded_notice(self, idea: Idea, event, detected: datetime, ready_cfg: dict | None) -> bool:
        """T-2402 (live 2-4 Nov: 25 of 33 APPROACHING and 16 WATCHLIST notices 30-260 min after their bar, every one
        derived on the idea's FIRST save together with its later stage, e.g. ICICIGI APPROACHING 10:35 shown at 14:55
        with the 14:55 entry): an early notice (EARLY_NOTICE_TYPES) past the entry-age limit whose idea already holds a
        later stage in this same derivation is no longer a heads-up: the level it watched was crossed. It is stored
        as evidence (idea_events) and counted, never routed. A late notice that is still the idea's newest stage keeps
        the T-2402 LATE label. No limit readable (ready_cfg None): nothing is suppressed."""
        if event.type not in self.EARLY_NOTICE_TYPES or ready_cfg is None or event is idea.events[-1]:
            return False
        from ideas.ideas import card_readiness
        minutes = card_readiness.lateness_minutes(event.at, detected)
        if minutes is None or minutes <= ready_cfg["max_age_s"] / 60:
            return False
        later = idea.events[idea.events.index(event) + 1]
        self.last_save["late_notices_superseded"] = self.last_save.get("late_notices_superseded", 0) + 1
        _log.info("idea_late_notice_superseded idea_id=%s event=%s minutes=%.0f by=%s", idea.idea_id, event.type,
                  minutes, later.type)
        return True

    def _first_late_entry(self, conn: sqlite3.Connection, idea: Idea, event) -> bool:
        """T-1339: log this late entry with its rule; True when it is the idea's first (one alert per idea says so)."""
        posted = conn.execute("SELECT 1 FROM idea_notify_log WHERE mode=? AND idea_id=? AND reason='missed_entry' LIMIT 1",
                              (self.mode, idea.idea_id)).fetchone()
        self._log_notify(conn, idea, event, {"reason": "missed_entry", "cap": None})
        _log.warning("idea_entry_late idea_id=%s event=%s first=%s", idea.idea_id, event.type, posted is None)
        return posted is None


    def _withdraw(self, conn: sqlite3.Connection, idea_id: str, reason: str, at: datetime) -> bool:
        """Mark a stored non-terminal idea WITHDRAWN: append an IDEA_WITHDRAWN event with the reason (append-only
        evidence; nothing is deleted), lapse its still-pending inbox rows and post a not-approvable notice."""
        row = conn.execute("SELECT status, payload_json FROM ideas WHERE idea_id=?", (idea_id,)).fetchone()
        if row is None or row["status"] in IDEA_TERMINAL_STATUS:
            return False
        test = self.mode == "REPLAY"
        stamp = at.astimezone(IST).isoformat()   # 8 Oct: IST (+05:30) like every other event, never UTC (history read 07:21 for 12:51)
        payload = json.loads(row["payload_json"])
        payload["status"] = WITHDRAWN
        conn.execute("UPDATE ideas SET status=?, updated_at=?, payload_json=? WHERE idea_id=?",
                     (WITHDRAWN, stamp, _json(payload), idea_id))
        self._note(conn, "idea_state_changed", [idea_id], status=WITHDRAWN)
        stored = [r["event_id"] for r in conn.execute("SELECT event_id FROM idea_events WHERE idea_id=? ORDER BY rowid",
                                                      (idea_id,))]
        event_id = stable_id(idea_id, WITHDRAWAL_EVENT, len(stored))
        subject = (payload.get("contract") or {}).get("label") or payload.get("symbol")
        message = "\n".join([f"Alert withdrawn: {subject}", f"Reason: {reason}.",
                             "Do not act on the earlier entry alert for this idea; it is no longer a rule match.",
                             f"{at.astimezone(IST):%d %b %Y %H:%M IST}"])
        from ideas import rule_version
        from shared.observability import provenance
        prov = provenance.stamp(self.data_source)   # T-365
        family = payload.get("family")
        conn.execute("INSERT OR IGNORE INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message,"
                     " bar_time, detected_at, code_commit, config_id, data_source, rule_version)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (event_id, idea_id, self.mode, WITHDRAWAL_EVENT, stamp, payload.get("entry") or 0.0,
                      _json({"reason": reason}), message, stamp, None if test else stamp, prov["code_commit"],
                      prov["config_id"], prov["data_source"], rule_version.rule_version(family)))   # files only (T-793)
        for earlier in stored:
            self.inbox.lapse(earlier, f"idea withdrawn: {reason}", by="idea withdrawal", conn=conn)
        # A visible notice (alerts feed), never approvable and never pending.
        self.inbox.accept_in(conn, event_id=event_id, source="REPLAY" if test else "IDEAS", category="OPTION_IDEA",
                             title=f"WITHDRAWN · {subject}", message=message,
                             payload={"idea_id": idea_id, "event_type": WITHDRAWAL_EVENT, "price": 0.0,
                                      "detail": {"reason": reason}, "mode": "TEST" if test else "ALERT",
                                      "kind": payload.get("kind"), "symbol": payload.get("symbol"),
                                      "side": payload.get("side"), "contract": payload.get("contract")},
                             symbol=payload.get("symbol"), event_at=stamp, status=ALERT_ONLY)
        _log.warning("idea_withdrawn idea_id=%s reason=%s", idea_id, reason)
        return True


    def _contract_screen(self, ideas: list[Idea]) -> list[Idea]:
        """T-229: never create an idea on an EXPIRED or INVALID_CONTRACT contract. EXPIRED compares the contract
        expiry with the idea's own session (replay of past sessions is unaffected); INVALID_CONTRACT needs today's
        cached Kite list (live only). An idea already stored keeps updating, so its history is never cut short."""
        from ideas.contract_validity import NOT_LIVE, contract_check
        candidates = [i for i in ideas if i.contract]
        if not candidates:
            return ideas
        rows = None
        if self.mode == "LIVE" and self.catalogue_source is not None:
            try:
                rows, _ = self.catalogue_source()
            except Exception:
                rows = None
        ids = sorted({i.idea_id for i in candidates})
        stored: set[str] = set()
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                stored |= {r["idea_id"] for r in conn.execute(
                    f"SELECT idea_id FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})"
                    " AND json_extract(payload_json, '$.contract') IS NOT NULL", chunk)}   # finding 1: no contract yet
        refused: set[str] = set()
        today = clk.now(IST).date()
        for idea in candidates:
            if idea.idea_id in stored:
                continue
            # the catalogue is today's list, so it only judges ideas of today's session
            day_rows = rows if rows is not None and idea.opened_session == today else None
            check = contract_check(idea.contract, day_rows, idea.opened_session)
            if check and (check["state"] in NOT_LIVE):
                refused.add(idea.idea_id)
                self.__dict__.setdefault("_contract_refused", []).append((idea, check["state"], check["reason"]))
                _log.warning("idea_contract_invalid idea_id=%s contract=%s state=%s reason=%s", idea.idea_id,
                             idea.contract.get("tradingsymbol"), check["state"], check["reason"])
        return [i for i in ideas if i.idea_id not in refused]
