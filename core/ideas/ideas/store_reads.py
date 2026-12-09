"""Read models of the idea store: the idea lists (compact or full events), one idea, outcomes, statuses and signal
plans, and the replay clear. Repository role: SQLite reads (and the replay delete); fails on a locked database."""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from ideas import rule_version, clock as clk
from ideas.ideas.lifecycle import Idea
from shared.session import IST
from ideas.tomorrow_watchlist_read import annotate_on_list
from ideas.sqlite_rows import rows_at_once
from ideas.ideas.store_schema import (CARRY_ENDED, LATEST_SESSION, PROVENANCE_COLUMNS, REDERIVED_COLUMN, REENTRY_KEY,
                                      WITHDRAWN)
from ideas.ideas.store_rows import _compact, _json, _reentry_fact, with_display_name

_log = logging.getLogger("ideas.ideas.store")   # the store's one log name (operations rows and filters keep it)

# T-2940 / T-2925 (5 Nov: the Desk list p95 745 ms, its build's `rows` step 300 ms alone off-market and 600 ms with
# events=full; the monitor reads today's ideas the same way): every compact read decoded every event of every idea
# (~5 MB of detail JSON for the Desk's 400 ideas) to drop most of it again, although an idea's events are append-only.
# Compact reads keep each idea's compact events with the stamp of its stored events (count, newest rowid, the void
# and provenance stamps that an UPDATE may set); an idea whose stamp moved is decoded again. Bounded (technical).
EVENTS_MEMO_MAX = 4000


class IdeaReadsMixin:
    """The read-model part of ideas.ideas.store.IdeaStore."""

    def _backtest_verdicts(self, ideas: list[Idea]) -> dict[str, dict]:
        """T-225 / T-3591: backtest verdicts of the not-yet-stored entry events, read once from the nightly verdict file
        and frozen at accept time (``ideas.ideas.backtest_gate``). Read-only; any failure records no verdict and never
        changes what is saved or routed."""
        try:
            if not ideas:
                return {}
            ids = sorted({i.idea_id for i in ideas})
            known: set[str] = set()
            with self.connect() as conn:
                for start in range(0, len(ids), 500):
                    chunk = ids[start:start + 500]
                    known |= {r["event_id"] for r in conn.execute(
                        f"SELECT event_id FROM idea_events WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk)}
            new = [(idea, event) for idea in ideas for event in idea.events if event.event_id not in known]
            if not new:
                return {}
            from ideas.ideas import backtest_gate
            verdicts = backtest_gate.verdicts_for(self, new)
            events = {event.event_id: (idea, event) for idea, event in new}
            for event_id, verdict in list(verdicts.items()):
                try:
                    _json(verdict)   # the inbox payload is strict JSON (allow_nan=False)
                except (TypeError, ValueError):
                    idea, event = events[event_id]
                    verdicts[event_id] = backtest_gate.error_verdict(
                        backtest_gate._idea_dict(idea), backtest_gate._event_dict(event), "verdict not serialisable",
                        verdict.get("mode") if isinstance(verdict, dict) else None)
            return verdicts
        except Exception:  # the gate must never break saving or routing ideas
            _log.warning("backtest_gate_skipped", exc_info=True)
            return {}

    def _notified_sql(self, conn: sqlite3.Connection, include_void: bool) -> str:
        """T-927: the /ideas?notified_only filter in SQL, so LIMIT / OFFSET count notified ideas (it was applied in
        Python to the newest 5000 ideas). Same rule as before: ``notify`` missing or truthy, and at least one of the
        returned (non-voided) events is not in ``silent_events``."""
        columns = set(self._schema.names(conn, "idea_events"))
        void = "" if include_void or "void_reason" not in columns else " AND e.void_reason IS NULL"
        kind = "json_type(ideas.payload_json, '$.notify')"
        value = "json_extract(ideas.payload_json, '$.notify')"
        return (f"({kind} IS NULL OR {kind} = 'true' OR ({kind} IN ('integer', 'real') AND {value} != 0)"
                f" OR ({kind} = 'text' AND {value} != '') OR ({kind} = 'array' AND json_array_length({value}) > 0)"
                f" OR ({kind} = 'object' AND {value} != '{{}}'))"
                f" AND EXISTS (SELECT 1 FROM idea_events e WHERE e.idea_id = ideas.idea_id{void}"
                " AND e.event_id NOT IN (SELECT value FROM json_each(CASE WHEN json_type(ideas.payload_json,"
                " '$.silent_events') = 'array' THEN json_extract(ideas.payload_json, '$.silent_events') ELSE '[]' END)))")


    def _event_stamps(self, conn, idea_ids: list[str], voidable: bool, columns: set) -> dict[str, tuple]:
        """T-2940: {idea_id: stamp of its non-void stored events} in one step (no detail decoded): the count, the newest
        rowid (an append or a replace moves it) and the lengths of the columns an UPDATE may set later."""
        extra = [c for c in (*PROVENANCE_COLUMNS, REDERIVED_COLUMN) if c in columns]
        inner = (f"SELECT json_array(idea_id, count(*), max(rowid){''.join(f', total(length({c}))' for c in extra)})"
                 f" AS s FROM idea_events WHERE idea_id IN ({','.join('?' * len(idea_ids))})"
                 + (" AND void_reason IS NULL" if voidable else "") + " GROUP BY idea_id")
        # one sqlite3 step for the whole chunk (T-2300: a GIL hand-off per row made reads slow beside busy threads)
        found = json.loads(conn.execute(f"SELECT json_group_array(json(s)) FROM ({inner})", idea_ids).fetchone()[0])
        return {row[0]: tuple(row[1:]) for row in found}

    def _remember_events(self, idea_id: str, stamp, compact_events: list[dict], reentry) -> None:
        with self._events_memo_lock:
            self._events_memo.pop(idea_id, None)
            self._events_memo[idea_id] = (stamp, compact_events, reentry)
            while len(self._events_memo) > EVENTS_MEMO_MAX:   # the idea kept longest ago goes first
                self._events_memo.pop(next(iter(self._events_memo)))

    def ideas(self, status: str | None = None, limit: int = 200, session: str | None = None,
              include_void: bool = False, offset: int = 0, events: str = "full",
              idea_id: str | None = None, idea_ids: list[str] | None = None,
              include_quarantined: bool = False, notified_only: bool = False, carry_open: bool = False) -> list[dict]:
        """Newest first; `session` (IST trading date, YYYY-MM-DD) selects ideas opened on that day. Voided events
        (T-229) are skipped unless ``include_void`` (audit), which marks them with their void_reason.

        T-252 read path: events of all returned ideas come from one query per 500 ideas (was one per idea).
        ``events``: "full" (default, every field), "compact" (list view: no message, heavy detail keys only on the
        first event; roughly a third of the size), "none" (no events). ``offset`` paginates. Ideas carry
        ``lifecycle_flags`` (e.g. DOUBLE_LIFECYCLE) when the migration recorded any.
        T-365: ideas quarantined as REPLAYED_INTO_LIVE are left out unless ``include_quarantined`` (then they carry
        ``provenance``); events carry their code_commit / config_id / data_source / provenance when stored.
        T-1723: ``session`` may be ``latest`` (resolve_session: the newest session with stored ideas, up to today IST);
        ``carry_open`` adds the ideas of earlier sessions that have not ended (not CARRY_ENDED, T-1760), which a
        session's list still shows as carried, and those that ended in the session itself (T-1752)."""
        if events not in ("full", "compact", "none"):
            raise ValueError("events must be full, compact or none")
        where, params = [], []
        if status:
            where.append("status=?")
            params.append(status)
        if session == LATEST_SESSION:
            session = self.resolve_session(session)
            if session is None:
                return []
        if session and carry_open:
            ended = sorted(CARRY_ENDED)
            # T-1752: an earlier idea that ended IN this session stays (the Desk's Finished lane and today's decided
            # rows look it up by idea_id, as they did on the undated list); updated_at is an IST stamp
            where.append(f"(opened_session=? OR (opened_session<? AND (status NOT IN ({','.join('?' * len(ended))})"
                         " OR substr(updated_at, 1, 10)>=?)))")
            params += [session, session, *ended, session]
        elif session:
            where.append("opened_session=?")
            params.append(session)
        if idea_id:
            where.append("idea_id=?")
            params.append(idea_id)
        if idea_ids is not None:
            if not idea_ids:
                return []
            wanted = sorted(set(idea_ids))[:900]
            where.append(f"idea_id IN ({','.join('?' * len(wanted))})")
            params += wanted
        with self.connect() as conn:
            # T-2300: the rows come in ONE sqlite3 step each (ideas.sqlite_rows: a GIL hand-off per row made this read
            # 0.5-1 s in session); table / column facts from the schema cache, not a metadata scan per read
            tables = self._schema.tables(conn)
            quarantine = "idea_quarantine" in tables
            if quarantine and not include_quarantined:
                where.append("idea_id NOT IN (SELECT idea_id FROM idea_quarantine)")
            if notified_only:
                where.append(self._notified_sql(conn, include_void))
            rows = rows_at_once(conn, "ideas", ["payload_json"], where=" AND ".join(where),
                                order="entry_at DESC, idea_id", params=params, tail="LIMIT ? OFFSET ?",
                                tail_params=(limit, max(0, offset)))
            ideas = [with_display_name(json.loads(r["payload_json"])) for r in rows]
            if quarantine and include_quarantined and ideas:
                marked = self.quarantined_ids(conn)
                from shared.observability.provenance import REPLAYED_INTO_LIVE
                for idea in ideas:
                    if idea["idea_id"] in marked:
                        idea["provenance"] = REPLAYED_INTO_LIVE
            # SELECT-only readers (backtest tools) may open a database that was never migrated
            event_columns = self._schema.names(conn, "idea_events")
            columns = set(event_columns)
            voidable = "void_reason" in columns
            stamped = "detected_at" in columns
            by_id = {idea["idea_id"]: idea for idea in ideas}
            for idea in ideas:
                idea["events"] = []
            ids = sorted(by_id)
            # T-2940 / T-2925: compact reads (the Desk list, the monitor's today ideas) keep each idea's compact events
            memo_mode = events == "compact" and not include_void
            memo_hits: dict[str, tuple] = {}
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                if events != "none":
                    fetch = chunk
                    if memo_mode:
                        stamps = self._event_stamps(conn, chunk, voidable, columns)
                        kept = {i: hit for i in chunk if (hit := self._events_memo.get(i)) is not None
                                and hit[0] == stamps.get(i)}   # taken now: another read may evict meanwhile
                        fetch = [i for i in chunk if i not in kept]
                    fetch_marks = ",".join("?" * len(fetch))
                    for e in (rows_at_once(conn, "idea_events", event_columns, order="idea_id, at, rowid", params=fetch,
                                           where=f"idea_id IN ({fetch_marks})"
                                           + ("" if include_void or not voidable else " AND void_reason IS NULL"))
                              if fetch else []):
                        item = {"event_id": e["event_id"], "type": e["type"], "at": e["at"], "price": e["price"],
                                "detail": json.loads(e["detail_json"]), "message": e["message"]}
                        if stamped:
                            item["bar_time"], item["detected_at"] = e["bar_time"] or e["at"], e["detected_at"]
                        if voidable and e["void_reason"]:
                            item["void_reason"] = e["void_reason"]
                        for name in PROVENANCE_COLUMNS:   # T-365 stamp (absent on rows written before it)
                            if name in columns and e[name] is not None:
                                item[name] = e[name]
                        if "rule_version" in columns:   # T-828; rows stored before it read as their own bucket
                            item["rule_version"] = e["rule_version"] or rule_version.LEGACY
                        if REDERIVED_COLUMN in columns and e[REDERIVED_COLUMN]:   # T-1729
                            item[REDERIVED_COLUMN] = json.loads(e[REDERIVED_COLUMN])
                        by_id[e["idea_id"]]["events"].append(item)
                    if memo_mode:
                        for idea_id in fetch:   # built now: kept compact with the stamp they were read at
                            full = by_id[idea_id]["events"]
                            kept[idea_id] = (stamps.get(idea_id), _compact(full), _reentry_fact(full))
                            self._remember_events(idea_id, *kept[idea_id])
                        for idea_id in chunk:   # a fresh copy for the caller (it may trim or pop keys)
                            memo_hits[idea_id] = hit = kept[idea_id]
                            by_id[idea_id]["events"] = [{**e, "detail": dict(e["detail"])} for e in hit[1]]
                if "idea_annotations" in tables:
                    for a in rows_at_once(conn, "idea_annotations", ["idea_id", "kind", "note", "created_at"],
                                          where=f"idea_id IN ({marks})", order="annotation_id", params=chunk):
                        by_id[a["idea_id"]].setdefault("lifecycle_flags", []).append(
                            {"kind": a["kind"], "note": a["note"], "created_at": a["created_at"]})
                if "idea_contract_attachments" in tables:   # T-1352: other lanes that fired on this idea's contract
                    for a in rows_at_once(conn, "idea_contract_attachments",
                                          self._schema.names(conn, "idea_contract_attachments"),
                                          where=f"owner_idea_id IN ({marks})", order="first_at, idea_id, rowid",
                                          params=chunk):
                        at = datetime.fromisoformat(a["first_at"]).astimezone(IST) if a["first_at"] else None
                        by_id[a["owner_idea_id"]].setdefault("attached", []).append(
                            {"idea_id": a["idea_id"], "family": a["family"], "label": a["label"],
                             "first_type": a["first_type"], "first_at": a["first_at"], "last_type": a["last_type"],
                             "last_at": a["last_at"],
                             "note": f"{a['family']} also fired on this contract"
                                     f"{f' at {at:%H:%M}' if at else ''}: recorded here, not a separate idea"})
                if "idea_direction_conflicts" in tables:   # T-1353: both sides of a direction conflict carry it
                    from ideas.ideas.direction_arbiter import older_fact
                    for c in rows_at_once(conn, "idea_direction_conflicts",
                                          self._schema.names(conn, "idea_direction_conflicts"),
                                          where=f"idea_id IN ({marks}) OR other_idea_id IN ({marks})",
                                          order="idea_at, rowid", params=chunk + chunk):
                        posted = datetime.fromisoformat(c["idea_at"]).astimezone(IST) if c["idea_at"] else None
                        base = {"rule": c["rule"], "action": c["action"], "session": c["session"]}
                        if c["idea_id"] in by_id:
                            by_id[c["idea_id"]].setdefault("direction_conflicts", []).append(
                                {**base, "role": "NEWER", "other_idea_id": c["other_idea_id"],
                                 "other_label": c["other_label"], "other_side": c["other_side"],
                                 "other_since": c["other_since"]})
                        if c["other_idea_id"] in by_id:
                            by_id[c["other_idea_id"]].setdefault("direction_conflicts", []).append(
                                {**base, "role": "OLDER", "other_idea_id": c["idea_id"], "other_label": c["idea_label"],
                                 "other_side": c["idea_side"], "other_since": c["idea_at"],
                                 "note": older_fact(dict(c), f"{posted:%H:%M}" if posted else None)})
        for idea in ideas:   # T-1351: the re-entry fact stamped on the idea's first entry event
            hit = memo_hits.get(idea["idea_id"])
            fact = hit[2] if hit is not None else _reentry_fact(idea.get("events") or [])
            if fact is not None:
                idea[REENTRY_KEY] = fact
            annotate_on_list(idea)   # T-3216: ``on_list``, the fact stamped on its entry event (kept by the compact view)
        if events == "compact":
            for idea in ideas:
                if idea["idea_id"] not in memo_hits:   # kept events are compact already
                    idea["events"] = _compact(idea["events"])
        elif events == "none":
            for idea in ideas:
                idea.pop("events", None)
        return ideas

    def resolve_session(self, session: str | None) -> str | None:
        """T-1723: ``latest`` -> the newest opened_session (YYYY-MM-DD) at or before today IST (None when no idea is
        stored); any other value is returned as given. The Desk's list follows the stored data, so a weekend or a
        morning before the first idea still reads the last session's ideas."""
        if session != LATEST_SESSION:
            return session
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(opened_session) AS s FROM ideas WHERE opened_session<=?",
                               (clk.today().isoformat(),)).fetchone()
        return row["s"] if row and row["s"] else None

    def idea(self, idea_id: str, events: str = "full") -> dict | None:
        """One idea by id (indexed lookup; replaces scanning the newest N ideas)."""
        found = self.ideas(limit=1, idea_id=idea_id, events=events, include_quarantined=True)
        return found[0] if found else None

    def record_outcomes(self, rows: list[dict]) -> int:
        """Upsert derived outcome rows (``evidence.compute_outcome`` + the entry evidence stamped on the entry
        event). A closed row never changes again; the first outcome, once set, is kept."""
        written = 0
        now = clk.now().isoformat()
        with self.connect() as conn:
            for row in rows:
                prior = conn.execute("SELECT closed, first_outcome FROM idea_outcomes WHERE idea_id=?",
                                     (row["idea_id"],)).fetchone()
                if prior is not None and prior["closed"]:
                    continue
                if prior is not None and prior["first_outcome"] not in (None, "NONE") and row["first_outcome"] == "NONE":
                    continue
                conn.execute(
                    "INSERT OR REPLACE INTO idea_outcomes (idea_id, mode, session, family, symbol, tradingsymbol,"
                    " entry_bar_time, entry_detected_at, entry_latency_s, entry_price, initial_stop, target_1,"
                    " risk_points, risk_per_lot, reward_risk_t1, underlying_price, regime_json, gates_json,"
                    " first_outcome, first_outcome_bar_time, minutes_to_outcome, mfe_r, mae_r, bars_used, closed,"
                    " updated_at, exit_type, exit_at, exit_price, realised_r, exit_reason, counterfactual_t1_exit_r,"
                    " rule_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["idea_id"], self.mode, row.get("session"), row.get("family"), row.get("symbol"),
                     row.get("tradingsymbol"), row.get("entry_bar_time"), row.get("entry_detected_at"),
                     row.get("entry_latency_s"), row.get("entry_price"), row.get("initial_stop"), row.get("target_1"),
                     row.get("risk_points"), row.get("risk_per_lot"), row.get("reward_risk_t1"),
                     row.get("underlying_price"), _json(row.get("regime")), _json(row.get("gates")),
                     row.get("first_outcome"), row.get("first_outcome_bar_time"), row.get("minutes_to_outcome"),
                     row.get("mfe_r"), row.get("mae_r"), row.get("bars_used"), 1 if row.get("closed") else 0, now,
                     row.get("exit_type"), row.get("exit_at"), row.get("exit_price"), row.get("realised_r"),
                     row.get("exit_reason"), row.get("counterfactual_t1_exit_r"), row.get("rule_version")))
                written += 1
        return written


    def session_version(self, session: str) -> tuple:
        """T-2891 / T-2939: a stamp of everything stored about the ideas OPENED on ``session`` (their rows, events,
        outcomes, Tracker links, inbox cards, marks and process notes), from indexed reads only (no payload decoded).
        A settled session's read models (Day review, session outcomes) are kept on this stamp: the decisions
        database's own version (size, mtime, change-bus sequence) moves on every write of TODAY's session, so a past
        session's body was rebuilt (4.9 s in the session) although nothing of that session had changed."""
        ids = "SELECT idea_id FROM ideas WHERE opened_session=?"
        parts = [("ideas", "SELECT count(*), max(updated_at), max(status) FROM ideas WHERE opened_session=?"),
                 ("idea_events", f"SELECT count(*), max(rowid) FROM idea_events WHERE idea_id IN ({ids})"),
                 ("idea_outcomes", "SELECT count(*), max(updated_at) FROM idea_outcomes WHERE session=?"),
                 ("idea_position_links", f"SELECT count(*), max(updated_at) FROM idea_position_links"
                                         f" WHERE idea_id IN ({ids})"),
                 ("idea_marks", f"SELECT count(*), max(recorded_at) FROM idea_marks WHERE idea_id IN ({ids})"),
                 ("idea_process_journal", f"SELECT count(*), max(entry_id) FROM idea_process_journal"
                                          f" WHERE idea_id IN ({ids})"),
                 ("idea_alert_snapshots", f"SELECT count(*), max(first_shown_at) FROM idea_alert_snapshots"
                                          f" WHERE idea_id IN ({ids})")]
        from ideas.inbox import IDEA_ID_EXPR
        parts.append(("notification_inbox", f"SELECT count(*), max(decided_at), max(status),"
                                            f" sum(length(history_json)) FROM notification_inbox"
                                            f" WHERE {IDEA_ID_EXPR} IN ({ids})"))
        with self.connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return (session, *(tuple(conn.execute(sql, (session,)).fetchone()) if name in tables else None
                               for name, sql in parts))

    def outcomes(self, session: str | None = None) -> list[dict]:
        with self.connect() as conn:
            sql = "SELECT * FROM idea_outcomes" + (" WHERE session=?" if session else "") + " ORDER BY entry_bar_time"
            return [dict(r) for r in conn.execute(sql, (session,) if session else ())]

    def idea_statuses(self, idea_ids) -> dict[str, str]:
        """{idea_id: stored status}: the status column only (T-2049: the held lane's per-build check, no event decode)."""
        ids = sorted({i for i in idea_ids if i})
        found: dict[str, str] = {}
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                found.update((row["idea_id"], row["status"]) for row in conn.execute(
                    f"SELECT idea_id, status FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk))
        return found

    # T-2792: the idea events that move a live idea's stop (lifecycle.manage_exits / the T1 stop-to-cost rule)
    LEVEL_EVENT_TYPES = ("STOP_TRAILED", "STOP_TO_COST")

    def latest_signal_plan(self, tradingsymbol: str, side: str, open_statuses) -> dict | None:
        """T-2792 (owner 5 Nov 2026): the newest idea of this store's mode whose position is open (``open_statuses``,
        picks_rows.OPEN_STATUSES) on this exact contract (the F&O ``contract.tradingsymbol``, else a stock idea's symbol)
        and side, quarantined replay rows left out. {idea_id, family, status, stop, targets, signal_at, levels_at};
        ``levels_at`` = its last stop move (STOP_TRAILED / STOP_TO_COST), else its entry. None when there is none. T-4329: an idea
        whose levels are unusable (no positive stop, no target) is still the plan, with ``stop`` None / ``targets``
        empty, so the Tracker can tell "no usable stop" from "no idea". Read-only."""
        symbol, side = str(tradingsymbol or "").strip().upper(), str(side or "").strip().upper()
        statuses = sorted({str(s) for s in open_statuses})
        if not symbol or side not in ("BUY", "SELL") or not statuses:
            return None
        with self.connect() as conn:
            quarantine = ("AND idea_id NOT IN (SELECT idea_id FROM idea_quarantine)"
                          if "idea_quarantine" in self._schema.tables(conn) else "")
            row = conn.execute(
                f"SELECT idea_id, status, entry_at, payload_json FROM ideas WHERE mode=? AND side=?"
                f" AND status IN ({','.join('?' * len(statuses))})"
                " AND (upper(json_extract(payload_json, '$.contract.tradingsymbol'))=?"
                "      OR (json_extract(payload_json, '$.contract') IS NULL AND upper(symbol)=?))"
                f" {quarantine} ORDER BY entry_at DESC, idea_id LIMIT 1",
                (self.mode, side, *statuses, symbol, symbol)).fetchone()
            if row is None:
                return None
            moved = conn.execute(
                f"SELECT MAX(at) AS at FROM idea_events WHERE idea_id=?"
                f" AND type IN ({','.join('?' * len(self.LEVEL_EVENT_TYPES))})"
                + (" AND void_reason IS NULL" if "void_reason" in self._schema.names(conn, "idea_events") else ""),
                (row["idea_id"], *self.LEVEL_EVENT_TYPES)).fetchone()
        payload = json.loads(row["payload_json"])

        def number(value):
            try:
                out = float(value)
            except (TypeError, ValueError):
                return None
            return out if out == out and out > 0 else None
        stop = number(payload.get("stop"))
        targets = [t for t in (number(v) for v in payload.get("targets") or []) if t is not None]
        return {"idea_id": row["idea_id"], "family": payload.get("family"), "status": row["status"], "stop": stop,
                "targets": targets, "signal_at": row["entry_at"],
                "levels_at": (moved["at"] if moved and moved["at"] else row["entry_at"])}

    def triggered_today(self, session) -> list[tuple[str, str, dict, bool | None]]:
        """T-2689: (kind, side, {"option_type"}, with_day) of every idea of ``session`` (a date) of this store's mode
        that triggered (a non-voided ACTIVATED / NEW_IDEA event), withdrawn ideas excluded: the book's direction count.
        T-2952: ``with_day`` = its latest such event's stamped "With the NIFTY day" check (market_now.with_day.ok; None
        when not stamped or unknown), the fact its card reads."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT i.kind, i.side, json_extract(i.payload_json, '$.contract.option_type') AS option_type,"
                " (SELECT json_extract(e.detail_json, '$.market_now.with_day.ok') FROM idea_events e"
                " WHERE e.idea_id = i.idea_id AND e.type IN ('ACTIVATED', 'NEW_IDEA') AND e.void_reason IS NULL"
                " ORDER BY e.at DESC, e.rowid DESC LIMIT 1) AS with_day FROM ideas i"
                " WHERE i.mode=? AND i.opened_session=? AND i.status != ? AND EXISTS (SELECT 1 FROM idea_events e"
                " WHERE e.idea_id = i.idea_id AND e.type IN ('ACTIVATED', 'NEW_IDEA') AND e.void_reason IS NULL)",
                (self.mode, str(session), WITHDRAWN)).fetchall()
        return [(r["kind"], r["side"], {"option_type": r["option_type"]},
                 None if r["with_day"] is None else bool(r["with_day"])) for r in rows]

    def ideas_by_id(self, idea_ids) -> dict[str, dict]:
        """{idea_id: idea} with non-voided events, for the T-229 lapse sweep and monitor (no session scan)."""
        ids = sorted({i for i in idea_ids if i})
        found: dict[str, dict] = {}
        with self.connect() as conn:   # T-2670: one sqlite3 step per query (sqlite_rows; every list read's readiness)
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                for row in rows_at_once(conn, "ideas", ["payload_json"], where=f"idea_id IN ({marks})", params=chunk,
                                        order="idea_id"):
                    idea = with_display_name(json.loads(row["payload_json"]))
                    found[idea["idea_id"]] = idea
                for idea_id in chunk:
                    if idea_id in found:
                        found[idea_id]["events"] = []
                for e in rows_at_once(conn, "idea_events", ["event_id", "idea_id", "type", "at", "price"],
                                      where=f"idea_id IN ({marks}) AND void_reason IS NULL", params=chunk,
                                      order="at, rowid"):
                    if e["idea_id"] in found:
                        found[e["idea_id"]]["events"].append({"event_id": e["event_id"], "type": e["type"],
                                                              "at": e["at"], "price": e["price"]})
        return found


    def clear_replay(self, families: set[str], categories: set[str] = frozenset()) -> None:
        """Remove one replay's ideas (by family) with their events and inbox items; other replays are kept."""
        if self.mode != "REPLAY":
            raise ValueError("Only the replay database can be cleared")
        marks = ",".join("?" * len(families))
        ids = f"SELECT idea_id FROM ideas WHERE family IN ({marks})"
        with self.connect() as conn:
            conn.execute(f"DELETE FROM notification_inbox WHERE event_id IN "
                         f"(SELECT event_id FROM idea_events WHERE idea_id IN ({ids}))", tuple(families))
            conn.execute(f"DELETE FROM idea_outcomes WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM idea_annotations WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM idea_events WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM ideas WHERE family IN ({marks})", tuple(families))
            for category in categories:
                conn.execute("DELETE FROM notification_inbox WHERE category = ?", (category,))
