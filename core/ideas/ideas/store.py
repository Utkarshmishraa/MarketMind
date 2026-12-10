"""Persistence for idea scans, ideas and immutable idea events (live or replay database): the IdeaStore class and
its save path. Repository role; the schema is ideas.ideas.store_schema and the pure row rules ideas.ideas.store_rows."""
from __future__ import annotations

import logging
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator
from shared.contracts.idea_store_read import IDEA_TERMINAL_STATUS
from ideas import rule_version, clock as clk
from ideas.ideas.level_check import ENTRY_TYPES, levels_issue
from ideas.ideas.lifecycle import HOLD_UNTIL, STAGED_FAMILIES, Idea
from ideas.ideas.idea_rows import bar_minutes
from ideas.ideas.entries import late_words
from ideas.ideas.messages import IDEA_LINES_KEY, LATE_DETAIL_KEY, MISSED_DETAIL_KEY, action_head, exit_plan_line, render
from ideas import family_standing
from ideas.ideas import my_strategies, paper_trials
from shared.contracts.kite_names import index_root
from shared.session import IST
from ideas.inbox import ALERT_ONLY, Inbox
from ideas.tomorrow_watchlist_read import ON_LIST_KEY
from ideas.sqlite_rows import SchemaCache
from ideas.ideas.store_schema import (CANCELLED_REASON, NOTICE_STAGES, OWN_LEVELS_KEY, OWN_LEVELS_OPEN_MAX,
                                      OWN_LEVELS_REASON, REDERIVED_COLUMN, REENTRY_KEY)
from ideas.ideas.store_rows import _json, adopt_stored_ids, card_levels, idea_payload, pass_levels, rederived_mark
from ideas.ideas.store_migrations import IdeaMigrationsMixin
from ideas.ideas.store_market import MarketRowsMixin
from ideas.ideas.store_offers import OfferChecksMixin
from ideas.ideas.store_links import PositionLinksMixin
from ideas.ideas.store_reads import IdeaReadsMixin

_log = logging.getLogger("ideas.ideas.store")   # the store's one log name (operations rows and filters keep it)


class IdeaStore(IdeaMigrationsMixin, MarketRowsMixin, OfferChecksMixin, PositionLinksMixin, IdeaReadsMixin):
    """The idea store of one mode (LIVE or REPLAY): saves each pass's ideas and their append-only events, and serves
    the reads. Its parts: ideas.ideas.store_migrations, store_market, store_offers, store_links, store_reads."""
    # T-586: the Orchestrator's SSE bus (ideas.events.attach); None = silent (replay stores, tests).
    change_bus = None

    def __init__(self, database_path: Path, mode: str) -> None:
        self.database_path, self.mode = Path(database_path), mode
        self._schema = SchemaCache()   # T-2300: tables / columns, re-read when the schema version moves
        # T-2940: idea_id -> (stamp of its stored events, compact events, re-entry fact); EVENTS_MEMO_MAX ideas
        self._events_memo: dict[str, tuple] = {}
        self._events_memo_lock = threading.Lock()
        self.inbox = Inbox(self.database_path, test=mode == "REPLAY")
        # T-229: () -> (catalogue rows | None, loaded_at | None) from the cached Kite instrument list (never a fetch).
        self.catalogue_source = None
        # T-3200: the alert filter's reads, set by the live service: tradingsymbol -> held quote body; (symbol, direction, at) -> the market facts. Unset: unknown, and an unknown fails its switch.
        # T-365: where this store's bars come from (stamped on every new event); the live worker reads Kite historical
        self.data_source = "ZERODHA_HISTORICAL" if mode == "LIVE" else "REPLAY"
        self.last_save: dict = {"latencies": [], "terminal": 0, "conflicts": [], "behind": 0, "new_events": 0}

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        # T-2930: this thread's pooled connection (WAL set once when it opens), change hints published after the commit
        from ideas import events as change_events
        with change_events.announced_connection(self.database_path) as connection:
            yield connection

    def _note(self, conn: sqlite3.Connection, type_: str, ids, **extra) -> None:
        """T-586: queue a change hint; published after this connection commits (never on rollback)."""
        if self.change_bus is not None:
            from ideas import events as change_events
            change_events.note(conn, self.change_bus, type_, ids, **extra)

    # Event types whose arrival is an entry decision: they carry the entry evidence stamp (T-252 / R-082 section 6).
    EVIDENCE_EVENT_TYPES = ("IDEA", "ACTIVATED", "NEW_IDEA")
    EARLY_NOTICE_TYPES = ("WATCHLIST", "APPROACHING", "SETUP_SEEN")   # T-2402: heads-ups before an entry (a late one = information)
    regime_source = None   # () -> JSON-able dict | None, wired by the Orchestrator (market regime at detection time)

    def _stored_state(self, conn: sqlite3.Connection, idea_ids: list[str]) -> dict[str, dict]:
        """{idea_id: {status, payload_json, event_ids}} for the ideas already stored (two queries per 500 ids)."""
        ids = sorted(set(idea_ids))
        state: dict[str, dict] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            for row in conn.execute(f"SELECT idea_id, status, payload_json FROM ideas WHERE idea_id IN ({marks})",
                                    chunk):
                state[row["idea_id"]] = {"status": row["status"], "payload_json": row["payload_json"],
                                         "event_ids": [], "events": [], "notice_ids": set(), "versions": set(),
                                         "levels": {}}
            entry = ",".join("?" * len(ENTRY_TYPES))
            for row in conn.execute(
                    "SELECT idea_id, event_id, type, at, rule_version, code_commit, price,"
                    f" CASE WHEN type IN ({entry}) THEN json_extract(detail_json, '$.stop') END AS stop,"
                    f" CASE WHEN type IN ({entry}) THEN json_extract(detail_json, '$.targets') END AS targets"
                    f" FROM idea_events WHERE idea_id IN ({marks}) ORDER BY rowid", (*ENTRY_TYPES, *ENTRY_TYPES, *chunk)):
                if row["idea_id"] in state:
                    held = state[row["idea_id"]]
                    held["event_ids"].append(row["event_id"])
                    held["events"].append((row["event_id"], row["type"], row["at"]))
                    held["versions"].add((row["rule_version"] or rule_version.LEGACY, row["code_commit"] or "unknown"))
                    if row["type"] in NOTICE_STAGES:
                        held["notice_ids"].add(row["event_id"])
                    if row["type"] in ENTRY_TYPES:   # T-2399: the levels each entry card was sent with
                        targets = json.loads(row["targets"]) if row["targets"] else None
                        held["levels"][row["event_id"]] = card_levels(row["price"], row["stop"], targets)
        return state

    @staticmethod
    def _notice_ids(idea: Idea) -> set[str]:
        if idea.family not in STAGED_FAMILIES:
            return set()
        return {e.event_id for e in idea.events if e.type in NOTICE_STAGES}

    def adopt_stored(self, ideas: list[Idea]) -> list[Idea]:
        """T-1491: ``ideas`` with the staged ones carrying the ids their already-stored events were saved with
        (``adopt_stored_ids``), so the budget, silencing and the backtest gate see stored events as stored."""
        if not any(i.family in STAGED_FAMILIES for i in ideas):
            return list(ideas)
        with self.connect() as conn:
            stored = self._stored_state(conn, [i.idea_id for i in ideas if i.family in STAGED_FAMILIES])
        return [adopt_stored_ids(i, stored[i.idea_id]["events"]) if i.idea_id in stored else i for i in ideas]

    @staticmethod
    def history_check(prior: dict, event_ids: list[str], notices=frozenset(), levels: dict | None = None) -> str:
        """One idea = one lifecycle (ADR-10 / FT-08). A stored idea only ever grows by appended events.
        TERMINAL: it already ended, so it is frozen. CONFLICT: the pass derived a different history (a re-simulation
        that disagrees with what was recorded); the record stays as recorded. BEHIND: the pass has seen fewer events
        than are stored (no new information). OK: the pass extends the stored history.
        T-1491: a notice stage (NOTICE_STAGES: ``notices`` = the pass's notice event ids, ``prior['notice_ids']`` the
        stored ones) is left out of the comparison: a re-derivation that drops or gains the APPROACHING notice of a
        stored idea is the same lifecycle (the stored notice stays as recorded; a late one is never added).
        T-2399: ``levels`` = the pass's {event_id: card_levels} of its entry events. An entry event id names the stage
        and its bar time but not its price, so a re-run over a revised premium bar derived the SAME id with other
        levels and was accepted silently (live 30 Oct: ETERNAL 345 CE card buy above 14.75 stop 11.95 activated at
        9.00). Levels are part of the identity: a stored entry event re-derived with other levels, or a new entry
        event whose levels differ from the last entry card stored, is a CONFLICT - never an activation on levels the
        trader was not shown."""
        if prior["status"] in IDEA_TERMINAL_STATUS:
            return "TERMINAL"
        if IdeaStore.history_disagreement(prior, event_ids, notices, levels) is not None:
            return "CONFLICT"
        stored = [e for e in prior["event_ids"] if e not in prior.get("notice_ids", ())]
        return "BEHIND" if len([e for e in event_ids if e not in notices]) < len(stored) else "OK"

    @staticmethod
    def history_disagreement(prior: dict, event_ids: list[str], notices=frozenset(),
                             levels: dict | None = None) -> tuple[str, object, object] | None:
        """The rule of ``history_check``: what a pass disagrees with its stored history on, None when it does not.
        (part, stored, pass): "events" = the event ids at the first position that differs; "levels" = the card levels
        of the entry event that differs (T-2399). T-3046: the warning names this, so a conflict can be traced."""
        stored = [e for e in prior["event_ids"] if e not in prior.get("notice_ids", ())]
        event_ids = [e for e in event_ids if e not in notices]
        common = min(len(stored), len(event_ids))
        for had, derived in zip(stored[:common], event_ids[:common]):
            if had != derived:
                return "events", had, derived
        if levels:
            sent = prior.get("levels") or {}
            for e in event_ids[:common]:
                if sent.get(e) is not None and levels.get(e) is not None and sent[e] != levels[e]:
                    return "levels", sent[e], levels[e]
            card = next((sent[e] for e in reversed(stored) if e in sent), None)
            for e in event_ids[common:]:
                if card is not None and levels.get(e) is not None and levels[e] != card:
                    return "levels", card, levels[e]
        return None

    def _log_conflict(self, idea: Idea, prior: dict, event_ids: list[str]) -> None:
        """T-3046 (live 6 Nov: 16 ideas, stored_events=1 pass_events=1, nothing said which part differed or which idea it
        was): one warning per idea and disagreement with the idea, the part, both sides and each side's stage and bar
        time. A repeat of the same disagreement on a later pass is counted in ``last_save`` only."""
        found = self.history_disagreement(prior, event_ids, self._notice_ids(idea), pass_levels(idea))
        part, had, derived = found if found is not None else ("unknown", None, None)
        said = self.__dict__.setdefault("_conflicts_said", set())
        if (idea.idea_id, part, str(had), str(derived)) in said:
            return
        said.add((idea.idea_id, part, str(had), str(derived)))
        _log.warning("idea_history_conflict idea_id=%s symbol=%s family=%s session=%s stored_events=%d pass_events=%d"
                     " part=%s stored=%s pass=%s stored_stages=%s pass_stages=%s", idea.idea_id, idea.symbol,
                     idea.family, idea.opened_session.isoformat(), len(prior["event_ids"]), len(event_ids), part, had,
                     derived, ",".join(f"{kind}@{at}" for _, kind, at in prior.get("events") or []),
                     ",".join(f"{e.type}@{e.at.isoformat()}" for e in idea.events))

    def _keep_own_levels(self, conn: sqlite3.Connection, idea: Idea, prior: dict, event_ids: list[str], now: str) -> str:
        """T-1491: name an earlier-session idea that disagrees with its re-derivation; its later events come from its
        stored levels from now on. One line, once ever (the mark survives a restart): the disagreement is handled, so it
        is no warning and no history conflict. Returns the rule version it opened under (its first event's)."""
        found = self.history_disagreement(prior, event_ids, self._notice_ids(idea), pass_levels(idea))
        part, had, derived = found if found is not None else ("unknown", None, None)
        first = conn.execute("SELECT rule_version FROM idea_events WHERE idea_id=? ORDER BY rowid LIMIT 1",
                             (idea.idea_id,)).fetchone()
        opened = (first["rule_version"] if first else None) or rule_version.LEGACY
        conn.execute("INSERT OR IGNORE INTO idea_own_levels (idea_id, mode, opened_rule_version, part, stored, derived,"
                     " marked_at) VALUES (?,?,?,?,?,?,?)",
                     (idea.idea_id, self.mode, opened, part, str(had), str(derived), now))
        _log.info("idea_own_levels_kept idea_id=%s symbol=%s family=%s session=%s part=%s stored=%s pass=%s rule_version=%s",
                  idea.idea_id, idea.symbol, idea.family, idea.opened_session.isoformat(), part, had, derived, opened)
        return opened


    def own_levels_open(self, limit: int = OWN_LEVELS_OPEN_MAX, before: date | None = None) -> list[dict]:
        """T-1491: the stored ideas (full events) that keep to their own levels and have not ended, oldest mark first.
        T-3021: plus the open paper ideas of the signal engine (paper_trials.ENGINE_PAPER): no pass derives them, their
        stored levels are all they have, so this one walk gives them their stop, target and time exit.
        T-3221 ``before`` (the live slow pass's session): plus every open stock idea opened before it. The re-derivation
        reaches a stock idea only while its session is inside the equity sweep's window (15 sessions of a 21-day series)
        and only while today's rules derive the very same id; an idea it no longer derives (16 Oct HAL, KARURVYSYA,
        SGMART: ACTIVE for 15 sessions on a 10-session Flash limit) never got a stop, target or time exit. The walk is
        the one lifecycle on the stored levels, so an agreeing re-derivation adds the same event ids (history_check).
        T-3223: and every open option idea opened before it. The old option path's carry follow (T-1887 carry_starts) went
        with that path (T-3266, 8 Nov), so a carried intraday option idea of the old families (POWERINDIA 30 Oct,
        ICICIBANK 29 Oct, NATIONALUM 26 Oct) was walked by nobody and stayed ACTIVE past its plan exit; it now ends by
        the one lifecycle (lifecycle.plan_exit, stop, targets, expiry exit) on its own stored levels."""
        terminal = sorted(IDEA_TERMINAL_STATUS)
        ended = ",".join("?" * len(terminal))
        engine = sorted(paper_trials.ENGINE_PAPER)   # T-3144: and the open My strategy ideas (below), the same way
        with self.connect() as conn:
            ids = [r["idea_id"] for r in conn.execute(
                "SELECT o.idea_id FROM idea_own_levels o JOIN ideas i ON i.idea_id=o.idea_id WHERE o.mode=? AND"
                f" i.status NOT IN ({ended}) ORDER BY o.marked_at, o.idea_id LIMIT ?",
                (self.mode, *terminal, limit))]
            ids += [r["idea_id"] for r in conn.execute(
                f"SELECT idea_id FROM ideas WHERE (family IN ({','.join('?' * len(engine))}) OR family LIKE ?)"
                f" AND status NOT IN ({ended}) ORDER BY idea_id LIMIT ?",
                (*engine, f"{my_strategies.FAMILY_PREFIX}%", *terminal, limit))
                if self.mode == "LIVE" and r["idea_id"] not in ids]
            # T-3266: every open idea of the options alert lane walks its own stored levels the same way
            ids += [r["idea_id"] for r in conn.execute(
                f"SELECT i.idea_id FROM ideas i WHERE i.mode=? AND i.status NOT IN ({ended}) AND i.idea_id IN"
                " (SELECT idea_id FROM option_lane_log WHERE idea_id IS NOT NULL) ORDER BY i.idea_id LIMIT ?",
                (self.mode, *terminal, limit)) if r["idea_id"] not in ids]
            if before is not None:   # a forward paper trial is followed in its own session only (untracked.py)
                trials = sorted(paper_trials.FAMILIES)
                ids += [r["idea_id"] for r in conn.execute(
                    f"SELECT idea_id FROM ideas WHERE mode=? AND kind IN ('EQUITY','OPTION') AND opened_session<?"
                    f" AND status NOT IN ({ended}) AND family NOT IN ({','.join('?' * len(trials))})"
                    " ORDER BY opened_session, idea_id LIMIT ?",
                    (self.mode, before.isoformat(), *terminal, *trials, limit))
                    if r["idea_id"] not in ids]
        return self.ideas(limit=len(ids), idea_ids=ids, events="full") if ids else []

    def _on_tonights_list(self, idea: Idea) -> dict | None:
        """T-3216: the fact for ``idea`` when its share (a stock idea) or underlying (an option idea) is a pick of the
        evening list for its session (the paper-ledger file the jobs container writes, read only), else None. Read when
        the idea's first entry event is saved (one keyed row, a few new ideas a pass), so the list as it stands then,
        the morning rebuild (T-3190) included; an unreadable file is no fact, never a failed save."""
        from ideas import tomorrow_watchlist_read as watchlist
        from ideas.paper_ledger import PaperLedger, ledger_path
        day = idea.opened_session.isoformat()
        try:
            row = watchlist.read(PaperLedger(ledger_path(self.database_path)), day)
        except Exception as exc:  # noqa: BLE001 - a display fact: unreadable is no fact, never a failed save
            _log.warning("idea_on_list_unreadable session=%s error=%s", day, type(exc).__name__)
            row = None
        underlying = (idea.contract or {}).get("underlying") if isinstance(idea.contract, dict) else None
        return watchlist.on_list_fact(row["body"] if row else None, idea.symbol, underlying)

    def _entry_stamp(self, idea: Idea, event, gate_config) -> dict:
        """Regime and the risk-gate verdict as known when core detected the entry (never recomputed later)."""
        stamp: dict = {}
        try:
            regime = self.regime_source() if self.regime_source else None
        except Exception:
            regime = None
        stamp["regime"] = regime
        try:
            from ideas.ideas import risk_gate
            config = gate_config[0]
            subject = {"idea_id": idea.idea_id, "event_type": event.type, "kind": idea.kind, "entry": event.price,
                       "stop": event.detail.get("stop", idea.stop),
                       "targets": event.detail.get("targets", idea.targets), "contract": idea.contract,
                       "at": event.at.isoformat()}
            result = risk_gate.evaluate(subject, {}, config)
            checks = result.get("checks") or []
            stamp["risk_gate_at_entry"] = {
                "verdict": result.get("verdict"),
                "failed": [c["name"] for c in checks if c["status"] == "FAIL"],
                "unavailable": [c["name"] for c in checks if c["status"] == "UNAVAILABLE"],
                "note": "static checks only; quote-based checks need the fresh quote taken at approval"}
        except Exception:
            stamp["risk_gate_at_entry"] = {"verdict": "UNAVAILABLE", "note": "gate could not be evaluated"}
        return stamp

    def save_ideas(self, ideas: list[Idea], label: str | None = None, verdicts: dict[str, dict] | None = None,
                   detected_at: datetime | None = None, live_session: date | None = None,
                   own_levels: frozenset[str] = frozenset()) -> list[dict]:
        """Upsert ideas; append unseen events and route each to the approval inbox. Returns new inbox items.

        ``verdicts`` ({event_id: verdict}, T-225 / T-3591): the backtest verdicts of the new entry events, read here
        from the nightly verdict file when absent. A label only (D-013): stored and shown, routing unchanged.
        ``detected_at``: the wall clock at which core saw these events (default now); every new event stores it next
        to its bar time. A stored idea only grows by appended events (``history_check``); ``self.last_save`` reports
        what the call did (new event latencies, frozen / conflicting ideas).
        ``live_session`` (T-365, K-003; passed by the live ideas pass): the session a live pass observes. An idea opened
        before it that is not already stored is never created by a live pass (past sessions belong to the replay
        store), and a new event of a stored idea whose bar is before it is stored as REPLAYED_INTO_LIVE, never routed
        to the inbox. Every new event carries code_commit / config_id / data_source (P-001 / P-002).
        ``own_levels`` (T-1491): the ids in ``ideas`` advanced on their own stored levels (ideas/own_levels.py): the
        only way a named idea (idea_own_levels) still grows. Their new events carry the rule version it opened under."""
        created: list[dict] = []
        triggered: list[tuple[dict, object]] = []  # live ideas whose entry triggered now, for ai analysis
        test = self.mode == "REPLAY"
        detected = detected_at or clk.now()
        now = detected.isoformat()
        self.last_save = {"latencies": [], "terminal": 0, "conflicts": [], "behind": 0, "new_events": 0}
        self._contract_refused: list[tuple[Idea, str]] = []
        ideas = self._contract_screen(self.adopt_stored(ideas))   # T-1491: stored events keep their stored ids
        gate = verdicts if verdicts is not None else self._backtest_verdicts(ideas)   # read-only, before the write
        gate_config = [None]
        if not test:
            try:
                from shared.contracts import risk_rules
                gate_config[0] = risk_rules.load_config()[0]
            except Exception as exc:  # noqa: BLE001 - T-3111: never silent: logged, and a monitoring alert (monitor_build.monitoring_causes)
                gate_config[0] = {}
                _log.warning("save_ideas_rules_unreadable rules=risk error=%s", type(exc).__name__)
                self.last_save.setdefault("rules_unreadable", []).append("risk settings")
        from ideas import rule_version
        from shared.observability import provenance
        prov = provenance.stamp(self.data_source)
        try:
            rule_versions = rule_version.versions()   # T-828: files only, before the write transaction (T-793)
        except Exception as exc:  # noqa: BLE001 - T-1890: every event is stamped UNVERSIONED:<family>, with the reason
            rule_versions = {}
            self.last_save["rule_versions_unavailable"] = f"{type(exc).__name__}: {exc}"
            _log.warning("t1890_rule_versions_unavailable reason=%s", self.last_save["rule_versions_unavailable"])
        from ideas.ideas import cash_short
        try:
            sell_ok = cash_short.sell_offered()   # T-871: read once, files only, before the transaction
        except Exception:  # noqa: BLE001 - unreadable config: fail closed (no SELL stock entry offered)
            sell_ok = False
        guard = live_session if (live_session is not None and not test) else None
        self.last_save["past_session_skipped"] = 0
        try:   # T-1222: the close line's net R after costs (config/costs.yaml), files only, before the transaction
            from ideas import risk_budget
            costs = risk_budget.load_costs()
        except Exception:  # noqa: BLE001 - unreadable: the close line says "not computed"
            costs = None
        from ideas.ideas import direction_arbiter, intraday_regime, market_now
        if test:
            arbiter, regime_cfg = dict(direction_arbiter.DEFAULTS), dict(intraday_regime.DEFAULTS)
            ready_cfg = None
        else:   # T-1353 / T-1354: files only, before the transaction; unreadable -> rules off, labels on
            try:
                from shared.contracts.ideas_params import load_params
                params = load_params()
            except Exception as exc:  # noqa: BLE001 - T-3111: never silent: logged, and a monitoring alert (monitor_build.monitoring_causes)
                params = {}
                _log.warning("save_ideas_rules_unreadable rules=ideas error=%s", type(exc).__name__)
                self.last_save.setdefault("rules_unreadable", []).append("idea settings")
            arbiter, regime_cfg = direction_arbiter.settings(params), intraday_regime.settings(params)
            from ideas.ideas import card_readiness
            try:   # T-2690 / T-2692: the entry-age limit of a late card; unreadable -> no label
                ready_cfg = card_readiness.settings(params)
            except (KeyError, TypeError, ValueError):
                _log.warning("card_readiness_rules_unreadable", exc_info=True)
                ready_cfg = None
                self.last_save.setdefault("rules_unreadable", []).append("card readiness settings")
        confidence_table = None
        if not test:   # T-3200: files only, before the transaction; unreadable: the alert says too few to say
            from ideas.alerts import alert_confidence, service as alert_service
            from ideas.paper_ledger import ledger_path
            if (alert_service.inbox_tiers() or {}).get("alert_confidence"):
                confidence_table = alert_confidence.read_table(ledger_path(self.database_path))
        self._arbiter_out_now: set[str] = set()   # T-1353: ids the arbiter withdrew in this call
        # T-1725: when an idea of this call ends (its last event); an older side that ended at or before the newer
        # side's post is not live at that post, whichever of the two this call writes first
        self._ended_now = {i.idea_id: i.events[-1].at for i in ideas if i.status in IDEA_TERMINAL_STATUS and i.events}
        with self.connect() as conn:
            try:
                provenance.record_in(conn, now=clk.now())   # the config behind config_id stays reconstructable from this database
            except Exception:  # noqa: BLE001 - evidence helper; never blocks saving
                _log.warning("t365_config_registry_failed", exc_info=True)
            live_since = {} if test else self._derivation_versions(conn, ideas, rule_versions, prov["code_commit"], now)
            for refused, state, why in self._contract_refused:   # alert-flow audit 9 Oct: a refused entry leaves a trace
                for event in refused.events:                     # (GET /monitor silenced), not only a log line
                    self._log_notify(conn, refused, event, {"reason": f"contract_{str(state).lower()}"})
                if refused.events and guard is not None and refused.opened_session >= guard:
                    row = self._not_offered(conn, refused, refused.events[0], "contract_refused",   # T-3110: it says why
                                            f"Contract refused: {why}")
                    if row is not None:
                        created.append(row)
            stored = self._stored_state(conn, [i.idea_id for i in ideas])
            kept_on_own = {r["idea_id"]: r["opened_rule_version"] for r in conn.execute(
                "SELECT idea_id, opened_rule_version FROM idea_own_levels WHERE mode=?", (self.mode,))}   # T-1491
            for idea in ideas:
                prior = stored.get(idea.idea_id)
                if idea.idea_id in kept_on_own and idea.idea_id not in own_levels:
                    self.last_save["own_levels_rederived"] = self.last_save.get("own_levels_rederived", 0) + 1
                    continue   # T-1491: its later events come from its stored levels, never from a re-derivation
                if guard is not None and prior is None and idea.opened_session < guard:
                    self.last_save["past_session_skipped"] += 1   # T-365: a live pass never creates past ideas
                    continue
                event_ids = [e.event_id for e in idea.events]
                if idea.idea_id in self._arbiter_out_now:   # T-1353: withdrawn earlier in this call; frozen
                    self.last_save["terminal"] += 1
                    continue
                if prior is not None:
                    outcome = self.history_check(prior, event_ids, self._notice_ids(idea), pass_levels(idea))
                    if outcome == "TERMINAL":
                        self.last_save["terminal"] += 1
                        continue
                    if (outcome == "CONFLICT" and guard is not None and idea.opened_session < guard
                            and idea.idea_id not in own_levels):
                        kept_on_own[idea.idea_id] = self._keep_own_levels(conn, idea, prior, event_ids, now)   # T-1491
                        self.last_save.setdefault("own_levels_kept", []).append(idea.idea_id)
                        continue
                    if outcome == "CONFLICT":
                        self.last_save["conflicts"].append(idea.idea_id)
                        self._log_conflict(idea, prior, event_ids)
                        continue
                    if outcome == "BEHIND":
                        self.last_save["behind"] += 1
                        continue
                reentry = self._UNSET   # T-1351: looked up once per idea, only when it has a new entry event
                conflict = self._UNSET  # T-1353: the direction arbiter, once per idea, only on a new entry event
                agrees = self._UNSET    # T-3110: another live idea on this underlying and CE / PE, once per idea
                on_list = self._UNSET   # T-3216: the name is on its session's evening list, once per idea
                payload_json = _json(idea_payload(idea))
                if prior is None or prior["payload_json"] != payload_json or prior["status"] != idea.status:
                    conn.execute("INSERT OR REPLACE INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (idea.idea_id, self.mode, idea.kind, idea.symbol, idea.side, idea.family,
                                  idea.horizon, idea.status, idea.opened_session.isoformat(),
                                  idea.entry_at.isoformat(), now, payload_json))
                known = set(prior["event_ids"]) if prior else set()
                if prior is not None and len(prior["notice_ids"]) < len(prior["event_ids"]):
                    # T-1491: a notice a re-derivation gains for an idea already past it is never added (late, and
                    # the stored lifecycle stays as recorded); it is skipped like a stored event
                    late = {e.event_id for e in idea.events if e.type in NOTICE_STAGES and e.event_id not in known}
                    if late:
                        self.last_save["late_notices"] = self.last_save.get("late_notices", 0) + len(late)
                        known |= late
                if prior is None:   # T-586 change hints (ids only; the desk re-reads /ideas, /monitor)
                    self._note(conn, "new_idea", [idea.idea_id], status=idea.status)
                elif prior["status"] != idea.status or any(e.event_id not in known for e in idea.events):
                    self._note(conn, "idea_state_changed", [idea.idea_id], status=idea.status)
                subject = idea.contract["label"] if idea.contract else idea.symbol
                prefix = f"[{label}] " if test and label else ""
                for event in idea.events:
                    if event.event_id in known:
                        continue
                    message = render(idea, event, test=test, costs=costs)
                    verdict = gate.get(event.event_id)
                    detail = {**event.detail, "backtest_gate": verdict} if verdict is not None else event.detail
                    regime_fact = None   # T-1354: the idea against the current intraday regime (entry events)
                    if not test and event.type in self.EVIDENCE_EVENT_TYPES:
                        if reentry is self._UNSET:
                            reentry = self._reentry_after_stop(conn, idea)
                        if conflict is self._UNSET:
                            routable = idea.notify and event.event_id not in idea.silent_events
                            conflict = self._direction_conflict(conn, idea, event, arbiter, detected, now, routable)
                        stamp = self._entry_stamp(idea, event, gate_config)
                        # no previous-close fallback here: the gate verdict on this event names it (label_intraday),
                        # and the idea must read the same with the gate off or advisory (T-225 parity)
                        regime_fact = intraday_regime.assess(idea.kind, idea.side, idea.contract, stamp.get("regime"),
                                                             detected, regime_cfg)
                        detail = {**detail, "evidence": {**(detail.get("evidence") or {}), **stamp,
                                                         REENTRY_KEY: reentry,
                                                         direction_arbiter.CONFLICT_KEY: conflict,
                                                         intraday_regime.INTRADAY_KEY: regime_fact}}
                        if reentry is not None:   # T-1351: the trader sees it on the alert itself
                            message = f"{reentry['label']}\n{message}"
                        if on_list is self._UNSET:
                            on_list = self._on_tonights_list(idea)
                        if on_list is not None:   # T-3216: a plain fact on the alert and the idea; nothing reads it as a rule
                            detail = {**detail, ON_LIST_KEY: on_list}
                            message = f"{on_list['label']}\n{message}"
                        if conflict is not None:   # T-1353
                            message = f"{conflict['label']}\n{message}"
                        if regime_fact["alignment"] == intraday_regime.AGAINST:   # T-1354
                            message = f"{regime_fact['label']}\n{message}"
                    replayed = guard is not None and event.at.astimezone(IST).date() < guard
                    opened_under = kept_on_own.get(idea.idea_id) if idea.idea_id in own_levels else None   # T-1491
                    if opened_under is not None:
                        detail = {**detail, OWN_LEVELS_KEY: {"rule_version": opened_under, "reason": OWN_LEVELS_REASON}}
                    version = (opened_under or rule_versions.get(idea.family, f"UNVERSIONED:{idea.family}"),
                               str(prov["code_commit"] or "unknown"))
                    mark = None if test or prior is None or opened_under is not None else rederived_mark(
                        event.at, version, live_since.get(idea.family), prior.get("versions") or set(),
                        bar_minutes(idea.family, idea.kind))
                    if mark is not None:   # T-1729
                        self.last_save["rederived"] = self.last_save.get("rederived", 0) + 1
                    conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json,"
                                 " message, bar_time, detected_at, code_commit, config_id, data_source, provenance,"
                                 f" rule_version, {REDERIVED_COLUMN}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (event.event_id, idea.idea_id, self.mode, event.type, event.at.isoformat(), event.price,
                                  _json(detail), message, event.at.isoformat(), None if test else now,
                                  prov["code_commit"], prov["config_id"], prov["data_source"],
                                  provenance.REPLAYED_INTO_LIVE if replayed else None, version[0],
                                  _json(mark) if mark is not None else None))
                    self.last_save["new_events"] += 1
                    if replayed:   # T-365: stored as evidence of what the pass derived, never an entry or a sound
                        self.last_save["replayed_into_live"] = self.last_save.get("replayed_into_live", 0) + 1
                        row = self._not_offered(conn, idea, event, "replayed",   # T-3110: one info row per idea says so
                                                f"Replayed: this {event.type.replace('_', ' ').lower()} is from "
                                                f"{event.at.astimezone(IST):%d %b %H:%M} IST, seen only now",
                                                at=detected)
                        if row is not None:
                            created.append(row)
                        continue
                    if event.type == "IDEA_CANCELLED":   # T-361 (H-004): the pending entry stops being approvable now
                        for earlier in known | {e.event_id for e in idea.events if e is not event}:
                            self.inbox.lapse(earlier, f"idea cancelled: {CANCELLED_REASON}", by="idea cancellation",
                                             conn=conn)
                    if not test:
                        self.last_save["latencies"].append(
                            {"idea_id": idea.idea_id, "symbol": idea.symbol, "type": event.type,
                             "family": idea.family, "kind": idea.kind,
                             "bar_time": event.at.isoformat(), "detected_at": now,
                             "seconds": round((detected - event.at).total_seconds(), 1)})
                    # T-3110: a forward paper trial is stored and measured exactly as before (notify false, its reason in
                    # idea_notify_log) and also raises a labelled alert: information only, never approvable, never Ready
                    # D-013 (owner 12 Nov 2026): also the 44 EMA paper ideas (observe mode stores them silent with the
                    # paper_trial reason; they used to raise nothing). A submit-mode engine idea stays a normal card.
                    # owner 19 Nov 2026: not a paper only family (ideas/family_standing): measured and shown, no alert at all
                    trial = not test and not (idea.silent_reasons.get("*") or {}).get(family_standing.SILENT_KEY) and (
                        idea.family in paper_trials.FAMILIES or (
                            paper_trials.is_trial(idea.family)
                            and (idea.silent_reasons.get("*") or {}).get("reason") == paper_trials.SILENT_REASON))
                    if not idea.notify or event.event_id in idea.silent_events:
                        why = idea.silent_reasons.get(event.event_id) or (
                            idea.silent_reasons.get("*") if not idea.notify else None) or {"reason": "unknown"}
                        self._log_notify(conn, idea, event, why)
                        if not trial:
                            continue
                    if event.type in ENTRY_TYPES and "stop" in event.detail and levels_issue(
                            idea.side, event.price, event.detail.get("stop"), event.detail.get("targets")):
                        # T-335: the event stays as evidence but an entry with incoherent levels never reaches the inbox
                        _log.warning("idea_levels_invalid idea_id=%s event=%s issue=%s", idea.idea_id, event.type,
                                     levels_issue(idea.side, event.price, event.detail.get("stop"),
                                                  event.detail.get("targets")))
                        self._log_notify(conn, idea, event, {"reason": "levels_invalid"})
                        row = None if test else self._not_offered(
                            conn, idea, event, "levels_invalid", "Levels do not check out: "
                            f"{levels_issue(idea.side, event.price, event.detail.get('stop'), event.detail.get('targets'))}")
                        if row is not None:   # T-3110: it says why, no sound
                            created.append(row)
                        continue
                    if (idea.kind == "EQUITY" and idea.side == "SELL" and event.type in ENTRY_TYPES
                            and not sell_ok):
                        # T-871: defence in depth: a cash-equity SELL entry is stored as evidence but never offered
                        self._log_notify(conn, idea, event, {"reason": "sell_not_offered"})
                        row = None if test else self._not_offered(
                            conn, idea, event, "sell_not_offered", "A cash-equity sell is not offered: stock ideas are "
                            "buy only (ideas.yaml equity.allow_sell)")
                        if row is not None:   # T-3110: it says why, no sound
                            created.append(row)
                        continue
                    late_entry = None
                    if event.type in ENTRY_TYPES and not test:
                        # T-1339: an entry found too long after its bar closed is never an approvable entry. T-3110
                        # (owner 6 Nov 2026): a late one still reaches the owner as an entry alert saying how late; its
                        # status stays information only
                        missed = (event.detail or {}).get(MISSED_DETAIL_KEY)
                        if not missed and guard is not None and ready_cfg is not None:
                            # T-2692 (live 2 Nov: CGPOWER 830 CE shown 34 min after its 12:20 bar): a live pass ages
                            # every entry reaching this point, whichever path derived it.
                            from ideas.ideas import card_readiness
                            if (why := card_readiness.missed(event.at, detected, ready_cfg)) is not None:
                                missed = {"message": late_words(card_readiness.lateness_minutes(event.at, detected),
                                                                event.price, None),
                                          "reason": why, "bar_time": event.at.isoformat(),
                                          "detected_at": detected.isoformat()}
                                event.detail[MISSED_DETAIL_KEY] = missed
                        if missed:
                            first = self._first_late_entry(conn, idea, event)
                            if not first:
                                continue
                            if idea.status in IDEA_TERMINAL_STATUS:
                                # T-2402 (live 2-4 Nov: UNIONBANK IDEA 11:10 + CANCELLED 11:11 both first seen at 14:32):
                                # nothing is left to act on, so it is no entry alert. T-3110: it still says what happened
                                self.last_save["missed_ended"] = self.last_save.get("missed_ended", 0) + 1
                                row = self._not_offered(conn, idea, event, "missed_ended",
                                                        f"{missed.get('message') or 'Late'} The idea had already ended "
                                                        f"({str(idea.status).replace('_', ' ').lower()})")
                                if row is not None:
                                    created.append(row)
                                continue
                            late_entry = missed
                    if not test and self._superseded_notice(idea, event, detected, ready_cfg):
                        continue   # T-2402: stored as evidence, never a heads-up for a stage already passed
                    if not trial and late_entry is None:   # (a trial and a late entry have their own reason in the log)
                        self._log_notify(conn, idea, event, None)
                        if not test:
                            triggered.append((idea_payload(idea), event))
                    category = ("WATCHLIST" if event.type == "WATCHLIST" else
                                "OPTION_IDEA" if idea.kind == "OPTION" else "STOCK_IDEA")
                    note = f" · {idea.annotations[event.event_id]}" if event.event_id in idea.annotations else ""
                    if (event.detail or {}).get(LATE_DETAIL_KEY) or late_entry is not None:   # T-1249: labelled LATE, routed
                        note = f" · LATE{note}"
                    if late_entry is not None:   # T-3110: 'Late by N min. Entry was X, price now Y' leads the alert
                        message = f"{late_entry.get('message')}\n{message}"
                    if trial:
                        note = f" · {paper_trials.LABEL}{note}"
                        message = f"{paper_trials.LABEL}: measured on paper, not an entry to take.\n{message}"
                    late_notice = None
                    if event.type in self.EARLY_NOTICE_TYPES and not test and ready_cfg is not None:
                        # T-2402 (live 2 Nov: WATCHLIST / APPROACHING shown 44-178 min after their bar, replayed when a
                        # symbol was first worked): an early notice past the entry-age limit says so (LATE N min), never
                        # passing as a fresh heads-up; its routing is unchanged (a notice is never an entry)
                        from ideas.ideas import card_readiness
                        minutes = card_readiness.lateness_minutes(event.at, detected)
                        if minutes is not None and minutes > ready_cfg["max_age_s"] / 60:
                            late_notice = {"minutes": round(minutes, 1), "limit_minutes": ready_cfg["max_age_s"] / 60,
                                           "bar_time": event.at.isoformat(), "detected_at": detected.isoformat()}
                            note = f" · LATE {minutes:.0f} min{note}"
                    again = (reentry if event.type in self.EVIDENCE_EVENT_TYPES and reentry is not self._UNSET
                             else None)
                    if again is not None:   # T-1351
                        note = f" · RE-ENTRY after stop {again['stop_hhmm']}{note}"
                    clash = (conflict if event.type in self.EVIDENCE_EVENT_TYPES and conflict is not self._UNSET
                             else None)
                    if clash is not None:   # T-1353
                        note = f" · CONFLICT with {clash['other_word']}{note}"
                    if regime_fact is not None and regime_fact["alignment"] == intraday_regime.AGAINST:   # T-1354
                        note = f" · AGAINST MARKET{note}"
                    market = (event.detail or {}).get(market_now.KEY) if event.type in ENTRY_TYPES else None
                    if isinstance(market, dict) and market.get("held"):   # T-2689: against the market now / unknown (a line)
                        word = "AGAINST MARKET NOW" if market.get("alignment") == market_now.AGAINST else "MARKET UNKNOWN"
                        note = f" · {word}{note}"
                        message = f"{market.get('label')}\n{message}"
                    payload = {"idea_id": idea.idea_id, "event_type": event.type, "price": event.price,
                               "detail": event.detail, "mode": "TEST" if test else "ALERT", "kind": idea.kind,
                               "symbol": idea.symbol, "side": idea.side, "contract": idea.contract}
                    if isinstance(on_list, dict) and event.type in self.EVIDENCE_EVENT_TYPES:   # T-3216: the alert says it too
                        payload["detail"] = {**(event.detail or {}), ON_LIST_KEY: on_list}
                    if verdict is not None:   # advisory: stored and shown only; status/category/routing unchanged
                        payload["backtest_gate"] = verdict
                    if again is not None:
                        payload[REENTRY_KEY] = again
                    extra = {}
                    if event.type == "IDEA_CANCELLED":   # T-361: a cancellation notice is shown, never approvable
                        extra["status"] = ALERT_ONLY
                    if late_notice is not None:          # T-2402: a late early notice says how late, in its title too
                        payload["late_notice"] = late_notice
                    if clash is not None:
                        payload[direction_arbiter.CONFLICT_KEY] = clash
                    if regime_fact is not None:
                        payload[intraday_regime.INTRADAY_KEY] = regime_fact
                    # T-3110 (owner 6 Nov 2026; T-2689 asked for "marked", it was built as a hold): against the market now,
                    # or unknown, is a normal card with the line; desk_action keeps it from ever reading Ready
                    if trial or (late_entry is not None and "status" not in extra):
                        extra["status"] = ALERT_ONLY   # T-3110: stated on the alert, never a card to approve
                    lines = []
                    if idea.kind == "EQUITY" and event.type in ENTRY_TYPES and idea.score is not None:
                        lines.append(f"Setup score {idea.score:.1f} (weights UNCALIBRATED)")   # T-3110: shown, never a cut
                    if not test and event.type in ENTRY_TYPES and not trial:
                        if agrees is self._UNSET:
                            agrees = self._agreeing_line(conn, idea)
                        if agrees is not None:
                            lines.append(agrees)
                            note = f" · ANOTHER IDEA TYPE AGREES{note}"
                            message = f"{agrees}\n{message}"
                    # T-3144: every alert of a My strategy idea says the owner's plain line and the setup's name
                    if (mine_lines := my_strategies.alert_lines(idea.events[0].detail.get(my_strategies.DETAIL_KEY))):
                        lines = [*mine_lines, *lines]
                        event.detail.setdefault(my_strategies.DETAIL_KEY, idea.events[0].detail[my_strategies.DETAIL_KEY])
                        note = f" · MY STRATEGY: {idea.events[0].detail[my_strategies.DETAIL_KEY]['name']}{note}"
                        message = "\n".join([*mine_lines, message])
                    if confidence_table is not None and event.type in ENTRY_TYPES and idea.kind == "OPTION" and not trial:   # T-3200: a label only, on the alert and the card
                        said = alert_confidence.label(confidence_table, idea.family, alert_confidence.ALL_TIERS, index_root(idea.symbol) is not None, (idea.contract or {}).get("option_type"))
                        lines.append(said["line"])
                        event.detail.setdefault(alert_confidence.DETAIL_KEY, {**said, "tier": alert_confidence.ALL_TIERS})
                    if trial:
                        lines.append(paper_trials.LABEL)
                        payload["paper_trial"] = {"label": paper_trials.LABEL, "ticket": paper_trials.silent_reason(idea.family)["ticket"]}
                    if not test and not trial and event.type in ENTRY_TYPES and idea.kind == "OPTION" and idea.stop is not None:   # owner 7 Nov: levels are the plan; on the alert, the card and the message
                        exit_line = exit_plan_line(list(idea.targets or ()), float(idea.stop), idea.exit_state.get(HOLD_UNTIL))
                        lines.append(exit_line)
                        message = f"{message}\n{exit_line}"
                    if lines:
                        payload[IDEA_LINES_KEY] = lines
                    created.append(self.inbox.accept_in(
                        conn, event_id=event.event_id, source="REPLAY" if test else "IDEAS",
                        category=category,
                        title=f"{prefix}{action_head(event)}{event.type.replace('_', ' ')} · {subject}{note}", message=message,
                        payload=payload, symbol=idea.symbol, event_at=event.at.isoformat(), **extra))
        if triggered:
            from ideas import ai_validation  # advisory only; never affects the idea or its alert
            for payload, event in triggered:
                ai_validation.submit_idea(self, payload, event)
        return created

    def record_lane_idea(self, conn: sqlite3.Connection, idea: Idea, detected: datetime) -> bool:
        """T-3266: the options alert lane's idea and its opening event, inside the lane's own transaction (``conn``):
        no screen, no hold, no filter. Its later events (target, stop, exit) come from its stored levels (own_levels_open
        lists every idea the lane logged). False when the idea is already stored (the lane's duplicate rule)."""
        if conn.execute("SELECT 1 FROM ideas WHERE idea_id=?", (idea.idea_id,)).fetchone() is not None:
            return False
        from ideas import rule_version
        from shared.observability import provenance
        prov = provenance.stamp(self.data_source)
        try:
            version = rule_version.versions().get(idea.family, f"UNVERSIONED:{idea.family}")
        except Exception:  # noqa: BLE001 - T-1890: stamped UNVERSIONED with the family, never a failed write
            version = f"UNVERSIONED:{idea.family}"
        now = detected.isoformat()
        conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (idea.idea_id, self.mode, idea.kind, idea.symbol, idea.side, idea.family, idea.horizon, idea.status,
                      idea.opened_session.isoformat(), idea.entry_at.isoformat(), now, _json(idea_payload(idea))))
        for event in idea.events:
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message,"
                         " bar_time, detected_at, code_commit, config_id, data_source, rule_version)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (event.event_id, idea.idea_id, self.mode, event.type, event.at.isoformat(), event.price,
                          _json(event.detail), str(event.detail.get("words") or event.type), event.at.isoformat(), now,
                          prov["code_commit"], prov["config_id"], prov["data_source"], version))
        self._note(conn, "new_idea", [idea.idea_id], status=idea.status)
        return True

    @staticmethod
    def _derivation_versions(conn: sqlite3.Connection, ideas: list[Idea], rule_versions: dict, code_commit,
                             now: str) -> dict[str, str]:
        """T-1729: {family: when its current (rule_version, code_commit) first saved in this store}, recording the
        version on its first save (``now``) for every family of this call."""
        commit = str(code_commit or "unknown")
        out: dict[str, str] = {}
        for family in sorted({i.family for i in ideas}):
            version = rule_versions.get(family, f"UNVERSIONED:{family}")
            conn.execute("INSERT OR IGNORE INTO idea_derivation_versions (family, rule_version, code_commit,"
                         " first_saved_at) VALUES (?,?,?,?)", (family, version, commit, now))
            row = conn.execute("SELECT first_saved_at FROM idea_derivation_versions WHERE family=? AND rule_version=?"
                               " AND code_commit=?", (family, version, commit)).fetchone()
            out[family] = row["first_saved_at"]
        return out
