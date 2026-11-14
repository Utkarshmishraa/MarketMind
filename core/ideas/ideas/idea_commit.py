"""One pass's save (IdeasService mixin, moved from ideas/service.py on 8 Nov 2026): the notification budget and
duplicate rule over the whole day, the entry stamps (market now, confirmation, late / missed), the save, the
session's entry latency and the outcome rows."""
from __future__ import annotations

import asyncio
import contextvars
import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta

import shared.session
from shared.contracts.kite_names import index_root
from ideas import stage_timing
from ideas.ideas import backtest_gate, equity_tenure, liquidity, risk_gate
from ideas.ideas.bar_reads import PASS_LANE, five_minute_start
from ideas.ideas.entries import IDEA_ENTRY_EVENTS, label_late_entries, log_late_entries, max_entry_age_s
from ideas.ideas.evidence import compute_outcome, entry_event
from ideas.ideas.idea_rows import bar_minutes, idea_from_stored
from ideas.ideas.index_targets import NIFTY as NIFTY_TARGET, index_spots
from ideas.ideas.lifecycle import STAGED_FAMILIES, Idea, IdeaEvent
from ideas.ideas.params import QuoteAgeNotConfigured, quote_max_age_seconds
from ideas.ideas.policy import apply_notification_budget
from ideas.ideas.series import IST
from ideas.ideas.store import WITHDRAWN

_log = logging.getLogger(__name__)

# G7 / time-awareness audit #21: in the closing auction (INDEX close .. F&O close, CAS era 15:15-15:40) F&O still trades,
# but no live pass ran, so ACTIVE ideas got no stop / target / trail / expiry-week FO.close exit until the next session
# (and a past-session event is never routed as a live alert). An EXITS-ONLY pass now runs then: this pass's open idea
# ids (picks.OPEN_STATUSES); _commit saves nothing else, so no new entry is ever made outside LIVE_SESSIONS.
EXITS_ONLY: contextvars.ContextVar[frozenset | None] = contextvars.ContextVar("ideas_exits_only", default=None)

# T-3013: (today, ids of the stored ideas opened before today that have not ended) for the current slow pass; None = no
# filtering (the fast pass, tests, other callers). _commit drops the past-session derivations no save can change.
SETTLED_PAST: contextvars.ContextVar[tuple[date, frozenset] | None] = contextvars.ContextVar("ideas_settled_past",
                                                                                              default=None)


def drop_settled_past(fresh: list[Idea], today: date, open_past: frozenset) -> list[Idea]:
    """T-3013 (live 5 Nov: the slow pass 50 s -> 170 s through the session). The slow lanes re-simulate 5 (option) / 15
    (equity) sessions of every symbol each pass, and each 16-symbol chunk (equity) went
    to ``_commit``, which reads ALL of today's stored ideas with their full events, rebuilds them, stamps and labels the
    batch and calls save_ideas, which then skips every past-session idea that is not stored (T-365) or already ended
    (TERMINAL). So the work per pass grew with (symbols with any idea in those sessions) x (ideas stored today), and
    most of it saved nothing. Dropped here: the ideas of a past session in which no idea of the batch is still open in
    the store (``open_past``). A session is kept or dropped WHOLE, because the notification budget groups by
    opened_session and the duplicate rule keys on it (policy.py), so what a kept idea is budgeted against is unchanged;
    today's ideas are always kept. Every dropped idea is one save_ideas would have skipped: the saved result is the same."""
    keep = {i.opened_session for i in fresh if i.opened_session < today and i.idea_id in open_past}
    return [i for i in fresh if i.opened_session >= today or i.opened_session in keep]


def exits_only(fresh: list[Idea], open_ids: frozenset | None) -> list[Idea]:
    """The ideas an exits-only pass may save: those already stored with an open status (their exit events); every
    other derivation (a new watchlist, idea or entry) is dropped. ``open_ids`` None = a normal live pass (unchanged)."""
    return fresh if open_ids is None else [i for i in fresh if i.idea_id in open_ids]


def card_series(memo, params: dict) -> tuple[Callable[[Idea], str], dict[str, int]]:
    """(the spot name a card's underlying bars and levels are held under, tokens by spot name) from the catalogue memo
    (IdeasService._catalogue_memo). T-3148: an index card is named by its F&O root (idea.symbol "NIFTY"), its bars and
    levels are held under the target's spot name ("NIFTY 50"); index_root is the one alias owner. A stock is its own
    spot (the Kite catalogue's NSE token)."""
    tokens = dict((memo or (None, ({}, {})))[1][0])
    targets = index_spots(params)
    spot_names = {root: t.symbol for root, t in targets.items()}
    tokens.update({t.symbol: t.token for t in targets.values()})
    return (lambda idea: spot_names.get(index_root(idea.symbol), idea.symbol)), tokens


def today_entry_at(idea: Idea, now: datetime, today: date) -> datetime | None:
    """The latest entry event of ``today`` at or before ``now`` (the one a card's checks are stamped on), else None."""
    from ideas.ideas import confirmation
    ats = [e.at for e in idea.events if e.type in confirmation.ENTRY_EVENTS
           and e.at <= now and e.at.astimezone(IST).date() == today]
    return max(ats) if ats else None


def card_bars(cache, token: int | None, day: date, at: datetime, cfg: dict) -> list:
    """The completed confirmation bars of one underlying closed by ``at``, from the bar cache (no request)."""
    from ideas.ideas import confirmation
    if not token:
        return []
    history = cache.bars(token, f"{cfg['bar_minutes']}m", five_minute_start(day))
    session = cache.bars(token, "1m", shared.session.fetch_start(day))
    return confirmation.merge_bars(history, session, at, cfg["bar_minutes"], cfg["history_bars"])


def _card_reads_done(running: dict, tokens: tuple, task: asyncio.Task) -> None:
    """F5: a finished card-bar read frees its tokens (the next commit may read them again if still missing). An
    unexpected error is logged, never raised into a commit: those cards say no data (fail closed)."""
    for token in tokens:
        if running.get(token) is task:
            running.pop(token)
    if not task.cancelled() and task.exception() is not None:
        _log.warning("idea_card_bars_unread tokens=%d error=%s", len(tokens), type(task.exception()).__name__)


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))], 1)


class IdeaCommit:
    async def _commit(self, fresh: list[Idea], now: datetime, params: dict, bars_for=None) -> int:
        """Budget, duplicate silencing and save for one pass. The budget and the duplicate rule are decided over the
        whole day (stored ideas this pass did not re-simulate join as read-only context), exactly as when every pass
        re-simulated everything, so a partial pass cannot hand out a slot twice. Only the fresh ideas are saved."""
        open_ids = EXITS_ONLY.get()   # G7 #21: an exits-only pass saves the exits of open ideas only
        fresh = exits_only(fresh, open_ids)
        settled = SETTLED_PAST.get()   # T-3013: past-session derivations no save can change never reach the save
        if settled is not None and fresh:
            fresh = drop_settled_past(fresh, *settled)
        if not fresh:
            stage_timing.add("commits_skipped", 1)
            return 0
        began = stage_timing.clock()
        try:
            await self._read_card_bars(fresh, now, params)   # T-3331: outside the save lock (Kite reads)
            return await self._commit_locked(fresh, now, params, bars_for)
        finally:
            stage_timing.lap("commit_s", began)
            stage_timing.add("commits", 1)

    async def _commit_locked(self, fresh: list[Idea], now: datetime, params: dict, bars_for) -> int:
        async with self.save_lock:
            today = now.astimezone(IST).date()
            stored = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "full")
            fresh_ids = {i.idea_id for i in fresh}
            ghosts = []
            for item in stored:
                if (item["idea_id"] in fresh_ids or not item.get("events") or item.get("status") == WITHDRAWN
                        or item.get("family") in STAGED_FAMILIES):
                    continue
                try:
                    ghosts.append(idea_from_stored(item))
                except (KeyError, TypeError, ValueError):
                    continue
            held_ideas = {g.idea_id for g in ghosts if any("backtest_hold" in e.detail for e in g.events)}
            universe = ghosts + fresh
            # T-564: the risk.yaml read in a thread, never on the loop (T-878: no capital snapshot read any more).
            # D-013 (owner 12 Nov 2026): an unreadable risk.yaml gives False: nothing is held for backtest reasons.
            if not await asyncio.to_thread(backtest_gate.enforce_mode):
                # off / advisory (the committed config): exactly the Batch 2 path; save_ideas stores the verdicts.
                apply_notification_budget(universe, params)
                screen = None
            else:
                # T-225 Batch 3 enforce: gate -> budget (held ideas take no slot) -> duplicate silencing -> save.
                screen = await asyncio.to_thread(self.store.backtest_screen, fresh)
                apply_notification_budget(universe, params, set(screen.held_ideas) | held_ideas)
            detected = self.clock()
            # T-1249: a new entry seen after the timeliness target is labelled LATE (shown, never suppressed)
            known = {e.get("event_id") for item in stored for e in (item.get("events") or [])}
            # T-1339: beyond monitoring.max_entry_age_minutes it is MISSED: never approvable, one alert saying how late (T-3110)
            # T-2007: an entry whose live price is already past its entry by more than the one chase limit (risk.yaml
            # entry.max_premium_chase_percent) is LATE too, with the price now against the entry in its reason
            # T-2689: every new entry carries which way NIFTY is going now (slope, side of its average, 5-min swing
            # structure); against it, or unknown, the card states it and is never Ready (T-3110)
            self._stamp_market_now(fresh, known, detected, params)
            # T-3526: every stock idea's NEW_IDEA carries its tenure label, thesis and time stop (a label, no gate)
            await asyncio.to_thread(equity_tenure.stamp, fresh, params)
            # T-2642 (mandate Part 4.1-4.2): every new entry carries its confirmation block (one vote per independent
            # indicator group); a trend that contradicts it keeps it Watch only (desk_action), the rest is information
            await asyncio.to_thread(self._stamp_confirmation, fresh, known, detected, params)
            chase_limit = (risk_gate.load_config()[0].get("entry") or {}).get("max_premium_chase_percent")
            self.last_late = label_late_entries(fresh, known, detected, self.tuning.latency_target_s,
                                                max_entry_age_s(params), self._live_price,
                                                chase_limit if isinstance(chase_limit, (int, float)) else None)
            log_late_entries(self.last_late, self.state.get("timeliness") or {}, PASS_LANE.get())
            # T-225: saving also reads the backtest gate cache (file + SQLite I/O); keep it off the event loop.
            # T-365 (K-003): a live pass observes today only; past-session ideas it re-simulates are context, never
            # new live records (they belong to the replay store) and past-dated events are never routed as alerts.
            created = len(await asyncio.to_thread(self.store.save_ideas, fresh, None, screen, detected,
                                                  live_session=today))
            self._note_latency(self.store.last_save, detected)
            await asyncio.to_thread(self._record_outcomes, fresh, bars_for)
        return created

    def _stamp_market_now(self, fresh: list[Idea], known: set, detected: datetime, params: dict) -> None:
        """T-2689: stamp ideas/ideas/market_now on this pass's new entry events from the session's NIFTY 50 1-minute
        bars this process already holds (the fast pass reads NIFTY 50 every minute as an index target and as the loss
        filter's market index; no read of its own here, so a pass's Kite requests are unchanged). An unreadable config,
        or no NIFTY bar closed within market_now.max_bar_age_minutes of the entry's bar, makes the entry UNKNOWN: a card
        that says so and is never Ready (fails closed for Ready)."""
        from ideas.ideas import market_now
        try:
            cfg, unreadable = market_now.settings(params), None
        except (KeyError, TypeError, ValueError) as exc:
            cfg, unreadable = None, f"the market-now settings could not be read ({type(exc).__name__})"
        if cfg is None and unreadable is None:
            return
        start = shared.session.fetch_start(detected.astimezone(IST).date())
        bars = self.cache.bars(NIFTY_TARGET.token, "1m", start) if cfg is not None else []
        market_now.stamp(fresh, known, bars, cfg, unreadable)

    def _card_reads_needed(self, fresh: list[Idea], now: datetime, params: dict
                           ) -> tuple[list[int], date, str, float]:
        """T-3331: the underlying tokens of this batch's entries of today whose confirmation bars the cache does not
        hold (no completed bar within confirmation max_bar_age_minutes of the entry). A stock card's underlying is read
        on 15-minute bars by the equity sweep only, so its 5-minute series was never held unless another lane read it
        (live 11-12 Nov: 25 of 33 stock cards 'no completed bar of the underlying'). Once read, the cache holds the
        series and the same entry needs nothing more. The last item is the commit's wait limit for those reads
        (confirmation.yaml card_read_deadline_seconds, architecture review F5)."""
        from ideas.ideas import confirmation
        try:
            cfg = confirmation.settings()
        except (OSError, KeyError, TypeError, ValueError):
            cfg = None   # the stamp itself holds every entry as not checked (fails closed)
        today = now.astimezone(IST).date()
        if cfg is None:
            return [], today, "5m", 0.0
        spot_of, tokens = card_series(getattr(self, "_catalogue_memo", None), params)
        limit = timedelta(minutes=cfg["max_bar_age_minutes"])
        step = timedelta(minutes=cfg["bar_minutes"])
        need: list[int] = []
        for idea in fresh:
            at = today_entry_at(idea, now, today)
            token = tokens.get(spot_of(idea)) if at else None
            if not token or token in need:
                continue
            held = card_bars(self.cache, token, today, at, cfg)
            if not held or at - (held[-1].ts + step) > limit:
                need.append(token)
        return need, today, f"{cfg['bar_minutes']}m", cfg["card_read_deadline_seconds"]

    async def _read_card_bars(self, fresh: list[Idea], now: datetime, params: dict) -> None:
        """T-3331: read the confirmation bars a new entry's card needs and the cache does not hold, before the stamp:
        the earlier sessions once a day (_warm_earlier_sessions, stored days) and today's closed bars (incremental,
        the shared limiter). A failed read leaves the card as before: its checks say no data and it is never Ready.
        T-3333: the previous session's levels (_prev) of a new entry's underlying are loaded here too, from the stored
        daily bars (no Kite read); the slow pass warmed them for the index targets only, so every stock card said
        'previous day high/low not loaded'. A spot already tried today is not read again (a daily refresh drops it).
        Architecture review F5 (12 Nov 2026): the Kite reads had no deadline, so a slow history read held every new
        idea's save and alert. The commit now waits at most confirmation.yaml card_read_deadline_seconds for them in
        all; a read not done by then goes on in the background (the next pass finds the bars in the cache, and a token
        still being read is not asked again) and this card's checks say no data: never Ready on missing bars."""
        today = now.astimezone(IST).date()
        spot_of, _ = card_series(getattr(self, "_catalogue_memo", None), params)
        spots = [s for s in dict.fromkeys(spot_of(i) for i in fresh if today_entry_at(i, now, today))
                 if (s, today) not in self._prev]
        if spots:
            await self._warm_prev(spots, today)
        need, today, interval, wait_s = await asyncio.to_thread(self._card_reads_needed, fresh, now, params)
        if not need:
            return
        running: dict[int, asyncio.Task] = self._card_reads_running
        waits = {running[t] for t in need if t in running}
        new = [t for t in need if t not in running]
        if new:
            task = asyncio.create_task(self._card_reads(new, today, interval, now))
            running.update((t, task) for t in new)
            task.add_done_callback(lambda done, tokens=tuple(new): _card_reads_done(running, tokens, done))
            waits.add(task)
        _, late = await asyncio.wait(waits, timeout=wait_s)
        if late:
            _log.warning("idea_card_bars_late tokens=%d wait_s=%s", len(need), wait_s)

    async def _card_reads(self, need: list[int], today: date, interval: str, now: datetime) -> None:
        """T-3331's reads of one commit (run as a task so the commit can stop waiting, F5)."""
        try:
            await self._warm_earlier_sessions(need, today, None, urgent=True)   # T-3466: an entry being saved now
            await self._prefetch([(t, interval, five_minute_start(today)) for t in need], now, True, None)
        except PermissionError as exc:   # a rejected Kite token: the save goes on, these cards say no data (never Ready)
            _log.warning("idea_card_bars_unread tokens=%d error=%s", len(need), type(exc).__name__)

    def _stamp_confirmation(self, fresh: list[Idea], known: set, detected: datetime, params: dict) -> None:
        """T-2642: stamp ideas/ideas/confirmation on this pass's new entry events from what this process already holds:
        the underlying's 5-minute bars (slow pass, and T-3331 _read_card_bars for a new entry's underlying) and today's
        1-minute bars (fast pass) in the bar cache, the previous session's levels already loaded (_prev), the contract's
        last live quote (liquidity), India VIX's stored daily closes (one read per call) and risk.yaml option_quality.
        No Kite request here. An unreadable config/confirmation.yaml stamps every new entry as not checked: held (fails
        closed)."""
        from ideas import bar_source
        from ideas.ideas import confirmation, direction_arbiter, options, vix_context
        try:
            cfg, why = confirmation.settings(), None
        except (OSError, KeyError, TypeError, ValueError) as exc:
            cfg, why = None, f"config/confirmation.yaml could not be read ({type(exc).__name__})"
        if cfg is None and why is None:
            return
        if not any(e.type in confirmation.ENTRY_EVENTS and e.event_id not in known for i in fresh for e in i.events):
            return
        spot_of, tokens = card_series(getattr(self, "_catalogue_memo", None), params)
        try:
            vix = vix_context.vix_context(self.store.daily_bars(vix_context.DAILY_KEY), detected)
        except Exception as exc:  # noqa: BLE001 - VIX is one reading of the volatility group: no data, never a stop
            vix = {"state": "UNAVAILABLE", "reason": f"India VIX not read ({type(exc).__name__})"}
        limits = (risk_gate.load_config()[0].get("option_quality") or {}) if cfg is not None else {}
        rate = (params.get("options") or {}).get("risk_free_rate")
        try:
            age_limit = quote_max_age_seconds()
        except QuoteAgeNotConfigured:
            age_limit = None

        def quote_of(idea: Idea) -> tuple[dict | None, str | None, float | None]:
            symbol = str((idea.contract or {}).get("tradingsymbol") or "").upper()
            if idea.kind != "OPTION" or not symbol:
                return None, None, None
            entry = liquidity.CACHE.get(liquidity._live_key(symbol))
            raw = entry[1] if entry and isinstance(entry[1], dict) else None
            if raw is None:
                return None, None, None
            try:
                age = (detected - datetime.fromisoformat(str(raw.get("timestamp")).replace("Z", "+00:00"))).total_seconds()
            except (TypeError, ValueError):
                return None, None, None
            if age_limit is None or age > age_limit:
                return None, "stale", max(age, 0.0)
            chain = liquidity.chain_from_contract_quote(raw, str((idea.contract or {}).get("underlying") or idea.symbol))
            return liquidity.build_quote(chain, idea.contract, limits, detected), "fresh", max(age, 0.0)

        def inputs_for(idea: Idea, event: IdeaEvent) -> confirmation.Inputs:
            day = event.at.astimezone(IST).date()
            spot = spot_of(idea)
            quote, state, age = quote_of(idea)
            return confirmation.Inputs(
                direction=direction_arbiter.direction(idea.kind, idea.side, idea.contract), at=event.at,
                bars=card_bars(self.cache, tokens.get(spot), day, event.at, cfg),
                prev=self._prev.get((spot, day)), kind=idea.kind, contract=idea.contract, quote=quote,
                quote_state=state, quote_age_s=age, vix=vix, rate=rate if isinstance(rate, (int, float)) else None,
                sessions_to_expiry=options.sessions_to_expiry,
                first_bar=bar_source.first_bar(token=tokens.get(spot), day=day) if tokens.get(spot) is not None else None)
        confirmation.stamp(fresh, known, cfg, inputs_for, why)

    def _live_price(self, idea: Idea) -> float | None:
        """T-1339: the live price a 'missed' row quotes, read from what this process already holds (no request): an
        option contract's last live quote within the gate's age limit (liquidity), a stock's price from this slow
        pass's quote screen. None = no live quote."""
        if idea.kind == "OPTION":
            symbol = str((idea.contract or {}).get("tradingsymbol") or "").upper()
            quote = liquidity._last_live(symbol) if symbol else None
            leg = quote.get("leg") if isinstance(quote, dict) else None
            try:
                price = float((leg or {}).get("lastPrice"))
            except (TypeError, ValueError):
                return None
            return price if price > 0 else None
        return self._screen_prices.get(idea.symbol)

    def _note_latency(self, report: dict, detected: datetime) -> None:
        """Entry-event latency of the session (T-267 reference point, checked in code): ``seconds`` = detected_at -
        bar_time, and bar_time (= event.at) is already the trigger bar's CLOSE for every family: equity and
        option ``entry_at`` is ``bar.ts + bar length`` (ideas/simulate.py, the options lane), exits use ``_bar_end``
        (lifecycle.py).
        So ``p50_seconds`` / ``within_target_pct`` are FROM THE CLOSE, the point ``latency_target_s`` is defined from.
        ``*_from_bar_start_seconds`` (+ the bar length) are recorded too, for comparison with readings that took
        bar_time for a bar start."""
        today = detected.astimezone(IST).date()
        if self._latency_day != today:
            self._latencies, self._latency_day = [], today
        for x in report.get("latencies", []):
            if x["type"] in IDEA_ENTRY_EVENTS:
                x.setdefault("bar_minutes", bar_minutes(x.get("family"), x.get("kind")))
                x.setdefault("seconds_from_bar_start", round(x["seconds"] + 60 * x["bar_minutes"], 1))
                self._latencies.append(x)
        seconds = [x["seconds"] for x in self._latencies]
        from_start = [x["seconds_from_bar_start"] for x in self._latencies]
        target = self.tuning.latency_target_s
        view = self.state.setdefault("timeliness", {})
        view.update(reference={"seconds": "detected_at - bar_time; bar_time is the trigger bar's CLOSE",
                               "from_bar_start_seconds": "detected_at - the trigger bar's START (close - bar length)"},
                    p50_from_bar_start_seconds=percentile(from_start, 0.5),
                    p90_from_bar_start_seconds=percentile(from_start, 0.9))
        view.update(target_seconds=target, events=len(seconds), p50_seconds=percentile(seconds, 0.5),
                    p90_seconds=percentile(seconds, 0.9), max_seconds=max(seconds) if seconds else None,
                    within_target_pct=round(100 * sum(s <= target for s in seconds) / len(seconds), 1)
                    if seconds else None, last=self._latencies[-1] if self._latencies else None,
                    history_conflicts=view.get("history_conflicts", 0) + len(report.get("conflicts", [])),
                    frozen_terminal=view.get("frozen_terminal", 0) + report.get("terminal", 0))
        # T-568 (T-523 acceptance): the same reading per kind, so equity (15m) and option entries are told apart
        by_kind: dict[str, list[float]] = defaultdict(list)
        for x in self._latencies:
            by_kind[str(x.get("kind") or "UNKNOWN")].append(x["seconds"])
        view["by_kind"] = {kind: {"events": len(values), "p50_seconds": percentile(values, 0.5),
                                  "p90_seconds": percentile(values, 0.9), "max_seconds": max(values),
                                  "within_target_pct": round(100 * sum(s <= target for s in values) / len(values), 1)}
                           for kind, values in sorted(by_kind.items())}

    def _outcome_bars(self, idea_payload_: dict):
        contract = idea_payload_.get("contract") or {}
        token = contract.get("instrument_token")
        if token is None:
            return [], 1
        for interval, minutes in (("1m", 1), ("5m", 5)):
            bars = self.cache.bars(token, interval, datetime.min.replace(tzinfo=IST))
            if bars:
                return bars, minutes
        return [], 1

    def _record_outcomes(self, fresh: list[Idea], bars_for=None) -> None:
        """Outcome and entry-evidence rows for the ideas this pass touched, computed from what is STORED (a frozen or
        conflicting idea is measured as recorded, never as re-simulated)."""
        ids = sorted({i.idea_id for i in fresh if any(e.type in ("ACTIVATED", "NEW_IDEA") for e in i.events)})
        if not ids:
            return
        stored = self.store.ideas(limit=len(ids), idea_ids=ids, events="full")
        rows = []
        for idea in stored:
            events = [e for e in idea["events"]]
            entry = entry_event(events)
            if entry is None:
                continue
            bars, minutes = (bars_for or self._outcome_bars)(idea)
            outcome = compute_outcome(idea, events, bars, minutes)
            if outcome is None:
                continue
            evidence = (entry.get("detail") or {}).get("evidence") or {}
            detected, bar_time = entry.get("detected_at"), entry.get("bar_time") or entry["at"]
            latency = None
            if detected:
                latency = round((datetime.fromisoformat(detected) - datetime.fromisoformat(bar_time)).total_seconds(), 1)
            rows.append({**outcome, "session": idea.get("opened_session"), "family": idea.get("family"),
                         "symbol": idea.get("symbol"), "tradingsymbol": (idea.get("contract") or {}).get("tradingsymbol"),
                         "entry_detected_at": detected, "entry_latency_s": latency,
                         "risk_per_lot": evidence.get("risk_per_lot"), "reward_risk_t1": evidence.get("reward_risk_t1"),
                         "underlying_price": evidence.get("underlying_price"), "regime": evidence.get("regime"),
                         "rule_version": entry.get("rule_version"),   # T-828: the entry event's family rule version
                         "gates": {"risk_gate_at_entry": evidence.get("risk_gate_at_entry"),
                                   "backtest_gate": (entry.get("detail") or {}).get("backtest_gate")}})
        self.store.record_outcomes(rows)
