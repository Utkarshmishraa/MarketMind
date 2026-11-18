"""Idea <-> position links: the owner's bookkeeping of which position follows which approved idea (never an order).
Repository role: reads and writes idea_position_links; fails on a locked database or a refused state change."""
from __future__ import annotations

import logging
import json
import sqlite3
from hashlib import sha256
from ideas.sqlite_rows import rows_at_once
from ideas.ideas.store_schema import AUTO_ALERT, LINK_STATES
from ideas.ideas.store_rows import _json

_log = logging.getLogger("ideas.ideas.store")   # the store's one log name (operations rows and filters keep it)
MONITORING_WORDS = {None: "new", "WAITING_ENTRY": "approved", "ENTERED": "monitoring", "CLOSED": "closed",
                    "LAPSED": "expired", "SKIPPED": "skipped"}


def log_monitoring(idea_id, symbol, from_state, to_state, reason) -> None:
    """Spec 16: one INFO line per Desk monitoring state change of an approved idea (approved -> monitoring -> closed /
    expired); the stop / target outcome is the alert service's alert_fired line."""
    _log.info('desk_monitoring idea_id=%s symbol=%s from_state=%s to_state=%s reason="%s"', idea_id, symbol or "-",
              MONITORING_WORDS.get(from_state, from_state), MONITORING_WORDS.get(to_state, to_state),
              str(reason or "").replace('"', "'")[:80])


def _link_contract(item: dict, idea: dict | None) -> dict:
    """The one contract a link records for an inbox item: the F&O contract of an option idea (exchange NFO, segment FNO
    unless stated), or for a STOCK_IDEA (T-1037, approve-to-track AT-3) the cash symbol on NSE (segment STOCK, as
    inbox.segment_of)."""
    payload = item.get("payload") or {}
    contract = dict((idea or {}).get("contract") or payload.get("contract") or {})
    if item.get("category") == "STOCK_IDEA" and not contract.get("tradingsymbol"):
        symbol = (idea or {}).get("symbol") or payload.get("symbol")
        contract = {"tradingsymbol": symbol, "exchange": "NSE", "underlying": symbol, "segment": "STOCK"}
    contract["exchange"] = contract.get("exchange") or "NFO"
    contract["segment"] = item.get("segment") or contract.get("segment") or "FNO"
    contract["underlying"] = contract.get("underlying") or payload.get("symbol")
    return contract


class PositionLinksMixin:
    """The idea <-> position links part of ideas.ideas.store.IdeaStore (bookkeeping, never an order)."""

    # ── T-229 idea <-> position links (user bookkeeping; never an order) ──

    def create_link(self, item: dict, idea: dict | None, approved_at: str, lapse_at: str | None,
                    session: str) -> dict:
        """WAITING_ENTRY link for an approved inbox item. Idempotent per inbox event; an idea that already has an open
        (WAITING_ENTRY / ENTERED) link returns that link, so one idea never waits twice for the same contract."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = _link_contract(item, idea)
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE inbox_event_id=?", (item["event_id"],)).fetchone()
            if row is None:
                row = conn.execute("SELECT * FROM idea_position_links WHERE idea_id=? AND state IN"
                                   " ('WAITING_ENTRY','ENTERED') ORDER BY approved_at LIMIT 1", (idea_id,)).fetchone()
            if row is not None:
                return self._link(row)
            history = [{"at": approved_at, "from": None, "to": "WAITING_ENTRY", "basis": None, "by": "person",
                        "note": f"approved inbox item {item['event_id']}"}]
            token = contract.get("instrument_token")
            conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                         " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                         " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                         " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (link_id, idea_id, item["event_id"], item["category"], contract["segment"],
                          contract.get("tradingsymbol"), contract["exchange"],
                          int(token) if token is not None else None,
                          contract["underlying"], session, "WAITING_ENTRY", "approved",
                          None, None, approved_at, lapse_at, None, None, approved_at, _json(history)))
            self._note(conn, "idea_state_changed", [idea_id], link_state="WAITING_ENTRY")
            log_monitoring(idea_id, contract.get("tradingsymbol"), None, "WAITING_ENTRY", "approved")
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def insert_adopted_link(self, conn, item: dict, idea: dict, *, at: str, session: str,
                            position_id: str, reason: str) -> None:
        """Insert an after-entry link inside the approval transaction; never create an order."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = _link_contract(item, idea)
        if not idea_id or not contract.get("tradingsymbol") or not position_id:
            raise ValueError("Adoption needs an idea contract and open position")
        existing = conn.execute("SELECT link_id FROM idea_position_links WHERE position_id=? OR"
                                " (idea_id=? AND state IN ('WAITING_ENTRY','ENTERED')) LIMIT 1",
                                (position_id, idea_id)).fetchone()
        if existing is not None:
            raise ValueError("That position or idea is already linked")
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        history = [{"at": at, "from": None, "to": "ENTERED", "basis": "MANUAL", "by": "person",
                    "position_id": position_id, "note": reason[:300]}]
        token = contract.get("instrument_token")
        try:
            conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                         " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                         " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                         " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (link_id, idea_id, item["event_id"], item["category"], contract["segment"],
                          contract["tradingsymbol"], contract["exchange"],
                          int(token) if token is not None else None,
                          contract["underlying"], session, "ENTERED", reason[:300],
                          "MANUAL", position_id, at, None, at, None, at, _json(history)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("That position or idea was linked by another request") from exc
        self._note(conn, "idea_state_changed", [idea_id], link_state="ENTERED")
        self._report_entry(conn, link_id)
        log_monitoring(idea_id, contract["tradingsymbol"], None, "ENTERED", "adopted after entry")

    def alerted_entry_cards(self, start_utc: str, end_utc: str, tradingsymbols: set[str]) -> list[dict]:
        """T-1338: the inbox entry cards core put up between ``start_utc`` and ``end_utc`` (received_at, UTC ISO) on these
        exact option contracts, oldest first. Rejected cards and replay rows quarantined into live are left out (the
        user said no / it was never a live alert). T-3110: so is a paper trial's labelled alert: a buy never links to a
        trial, so its ledger row stays as measured. Read-only."""
        if not tradingsymbols:
            return []
        symbols = sorted(tradingsymbols)
        with self.inbox.connect() as conn:
            visible = self.inbox._visible(conn, False)
            rows = conn.execute(
                "SELECT * FROM notification_inbox WHERE received_at >= ? AND received_at < ? AND status <> 'REJECTED'"
                " AND json_extract(payload_json, '$.paper_trial') IS NULL"
                f" AND json_extract(payload_json, '$.contract.tradingsymbol') IN ({','.join('?' * len(symbols))})"
                + (f" AND {visible}" if visible else "") + " ORDER BY received_at, rowid",
                (start_utc, end_utc, *symbols)).fetchall()
        return [self.inbox._row(row) for row in rows]

    def insert_alert_link(self, item: dict, idea: dict, *, position_id: str, at: str, session: str,
                          reason: str) -> dict | None:
        """T-1338: an ENTERED link made automatically (link_basis AUTO_ALERT) for the user's buy on the exact contract
        of an alerted idea; never an approval (approved_at stays NULL) and never an order. None when the card, the idea
        or the position already has a link (another writer won): nothing is overwritten."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = _link_contract(item, idea)
        if not idea_id or not contract.get("tradingsymbol") or not position_id:
            return None
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        history = [{"at": at, "from": None, "to": "ENTERED", "basis": AUTO_ALERT, "by": "auto-link (alert match)",
                    "position_id": position_id, "note": reason[:300]}]
        token = contract.get("instrument_token")
        with self.connect() as conn:
            if conn.execute("SELECT 1 FROM idea_position_links WHERE position_id=? OR idea_id=? OR inbox_event_id=?"
                            " LIMIT 1", (position_id, idea_id, item["event_id"])).fetchone() is not None:
                return None
            try:
                conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                             " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                             " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                             " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (link_id, idea_id, item["event_id"], item["category"], contract["segment"],
                              contract["tradingsymbol"], contract["exchange"],
                              int(token) if token is not None else None,
                              contract["underlying"], session, "ENTERED", reason[:300],
                              AUTO_ALERT, position_id, None, None, at, None, at, _json(history)))
            except sqlite3.IntegrityError:
                return None
            self._note(conn, "idea_state_changed", [idea_id], link_state="ENTERED")
            self._report_entry(conn, link_id)
            log_monitoring(idea_id, contract["tradingsymbol"], None, "ENTERED", "linked automatically (alert match)")
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def link(self, link_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
        return self._link(row) if row else None

    def links(self, states: tuple[str, ...] | None = None, session: str | None = None,
              idea_ids: list[str] | None = None) -> list[dict]:
        where, params = [], []
        if states:
            where.append(f"state IN ({','.join('?' * len(states))})")
            params += list(states)
        if session:
            where.append("session=?")
            params.append(session)
        if idea_ids is not None:
            if not idea_ids:
                return []
            where.append(f"idea_id IN ({','.join('?' * len(idea_ids))})")
            params += list(idea_ids)
        with self.connect() as conn:   # T-2673: one sqlite3 step (sqlite_rows; 49 links 1 -> 130 ms beside a busy thread)
            rows = rows_at_once(conn, "idea_position_links", self._schema.names(conn, "idea_position_links"),
                                where=" AND ".join(where), params=params, order="approved_at, link_id")
        return [self._link(r) for r in rows]

    def transition_link(self, link_id: str, to: str, *, only_from: tuple[str, ...], reason: str, at: str,
                        basis: str | None = None, position_id: str | None = None,
                        by: str = "system", close_kind: str | None = None) -> dict:
        """One audited state change. Raises KeyError (unknown link) or ValueError (wrong state, or the position is
        already linked elsewhere). The history keeps every transition, including a position an earlier unlink removed."""
        if to not in LINK_STATES:
            raise ValueError(f"Unknown link state {to}")
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
            if row is None:
                raise KeyError(link_id)
            if row["state"] not in only_from:
                raise ValueError(f"Link is {row['state']}")
            if position_id is not None:
                other = conn.execute("SELECT link_id FROM idea_position_links WHERE position_id=? AND link_id<>?",
                                     (position_id, link_id)).fetchone()
                if other is not None:
                    raise ValueError("That position is already linked to another idea")
            history = json.loads(row["history_json"] or "[]")
            history.append({"at": at, "from": row["state"], "to": to, "basis": basis, "note": reason[:300], "by": by,
                            "position_id": position_id if position_id is not None else row["position_id"]})
            keep = position_id if position_id is not None else row["position_id"]
            # T-412 (a): the SELECT above is not in a write transaction, so another writer (the user's skip on
            # the event loop, auto-link or the lapse sweep in a worker thread, another process) can change this row in
            # between. The UPDATE applies only if the row is still exactly what was read (same state and history), and
            # the position is still unlinked elsewhere; otherwise nothing is written and the caller gets ValueError,
            # so an auto-link can never overwrite the user's skip.
            moved = conn.execute(
                "UPDATE idea_position_links SET state=?, state_reason=?, link_basis=?, position_id=?,"
                " entered_at=?, closed_at=?, updated_at=?, history_json=?, close_kind=? WHERE link_id=? AND state=?"
                " AND history_json IS ? AND (? IS NULL OR NOT EXISTS (SELECT 1 FROM idea_position_links o"
                " WHERE o.position_id=? AND o.link_id<>?))",
                (to, reason[:300], basis or row["link_basis"], keep,
                 at if to == "ENTERED" else row["entered_at"],
                 at if to in ("CLOSED", "SKIPPED", "LAPSED") else (None if to == "ENTERED" else row["closed_at"]),
                 at, _json(history),
                 # T-1038: set when the link closes; a re-entry clears it
                 close_kind if to == "CLOSED" else (None if to == "ENTERED" else row["close_kind"]),
                 link_id, row["state"], row["history_json"], position_id, position_id, link_id)).rowcount
            if moved != 1:
                now = conn.execute("SELECT state FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
                if now is None:
                    raise KeyError(link_id)
                if now["state"] == row["state"] and position_id is not None:
                    raise ValueError("That position is already linked to another idea")
                raise ValueError(f"Link is {now['state']} (changed while this request ran)")
            self._note(conn, "idea_state_changed", [row["idea_id"]], link_state=to)
            if to == "ENTERED":
                self._report_entry(conn, link_id)
            log_monitoring(row["idea_id"], row["tradingsymbol"], row["state"], to, reason)
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def _report_entry(self, conn: sqlite3.Connection, link_id: str) -> None:
        """T-1041 (AT-7): every move of a link to ENTERED (auto-link, alert match, "I took this", adoption) reports the
        ENTRY_DETECTED fact to the one alert service, in the same transaction as the link (as inbox rows do)."""
        from ideas.alerts import service as alert_service
        if self.mode != "LIVE" or not alert_service.has_tables(conn):
            return
        row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
        alert_service.report_entry_detected_in(conn, dict(row), bus=self.change_bus)

    @staticmethod
    def _link(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["history"] = json.loads(item.pop("history_json") or "[]")
        attribution = {"state": "UNCONFIRMED", "source": "MATCH_ONLY", "at": None, "note": None}
        for event in item["history"]:
            # A fresh association starts unconfirmed even when it reuses a prior position ID.
            if event.get("to") in {"WAITING_ENTRY", "ENTERED"}:
                attribution = {"state": "UNCONFIRMED", "source": "MATCH_ONLY", "at": None, "note": None}
            if event.get("type") == "IDEA_ATTRIBUTION" and event.get("position_id") == item.get("position_id"):
                attribution = {"state": event["state"], "source": "USER", "at": event["at"], "note": event.get("note")}
        item["attribution"] = attribution
        # positions a person unlinked from this idea (stored history: the unlink route was retired 17 Nov 2026)
        # are never auto-linked to it again
        item["unlinked_positions"] = sorted({h["position_id"] for h in item["history"]
                                             if h.get("from") == "ENTERED" and h.get("to") == "WAITING_ENTRY"
                                             and h.get("position_id")})
        return item
