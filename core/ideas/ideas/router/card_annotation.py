"""The one card annotation of the ideas router: risk gate, approval, liquidity, sizing and card facts (T-2146: moved
out of ideas/router.py build_router unchanged). build(ctx) defines it on the router's shared state and puts
annotate_gate and approval_decision on ctx for the route groups."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

from ideas import stage_timing
from ideas.ideas import idea_status as idea_status_mod
from ideas.ideas import positional_flags
from ideas.ideas.read_views import (FULL_STATUSES, HELD_PREFIX, HELD_WINDOW, _ANNOT_CONFIG, _TTLCache,
                                           actionable_row, held_override_reason)
from ideas.ideas.display_errors import mark_display_error
from ideas.ideas.router import shared
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from ideas.inbox import HELD_BACKTEST


GET_QUOTE_WAIT_S = 0.8   # T-1296: a GET never waits longer than this for option quotes


ANNOTATE_CONCURRENCY = 8
LIGHT_CACHE_SECONDS = 300.0
FACTS_CACHE_SECONDS = 15.0
LIGHT_RULE_CHECKS = ("last_entry_time", "premium_chase")   # desk-model rulesFromItems reads these (T-874: no opening_window)


ANNOT_CONFIG_TTL = 30.0      # seconds one read of the annotation config (risk/quote/gate/schedule/backtest inputs) serves
_lap = stage_timing.lap


def ideas_of_days(store: IdeaStore, wanted: dict[date, set[str]]) -> dict[date, list[dict] | None]:
    """T-1681: {day: the stored ideas of that session among the wanted ids} (the rows the card annotation looks its idea
    up in), each the same full idea a whole-session read returns. A day whose read fails is None, as before (the stored
    idea is only a fallback for the card's levels; the row then records that itself)."""
    out: dict[date, list[dict] | None] = {}
    for day in sorted(wanted):
        ids = sorted(wanted[day])
        try:
            out[day] = store.ideas(limit=len(ids), session=day.isoformat(), idea_ids=ids)
        except Exception as exc:  # noqa: BLE001 - see the docstring
            logging.getLogger(__name__).warning("idea_day_read_failed day=%s error=%s", day, type(exc).__name__)
            out[day] = None
    return out


def _row_idea(item: dict, day_ideas: dict[date, list[dict] | None], event_time) -> tuple[date | None, dict | None]:
    """The row's event day and its stored idea (from ideas_of_days' result), or None when that day has none.
    ``event_time``: risk_gate.event_time (imported once by the caller, not per row)."""
    at = event_time(item.get("event_at"))
    day = at.date() if at else None
    ideas_today = day_ideas.get(day) if day else None
    return day, next((i for i in ideas_today or [] if i["idea_id"] == (item.get("payload") or {})["idea_id"]), None)


def _backtests_at_once(items: list[dict], day_ideas: dict[date, list[dict] | None], shared: dict | None) -> None:
    """T-190: each full row's precomputed historical backtest for its idea's (symbol, family, option side); read-only
    and fast (a cached JSON read). Evidence for a human: it never approves, blocks or routes. Failure -> UNAVAILABLE.
    T-927: ``shared`` (lookup.shared_inputs, once per annotate call) saves the per-row path and fingerprint work.
    T-2790: every row of one annotate call in ONE worker-thread step. A row whose event time cannot be read gets none
    here: annotate_one meets the same error and records it (as before)."""
    from ideas.ideas.risk_gate import event_time
    try:
        from backtest.core.lookup import backtest_for
    except Exception as exc:  # noqa: BLE001 - the inbox must always load
        backtest_for, failed = None, exc
    for item in items:
        try:
            _day, idea = _row_idea(item, day_ideas, event_time)
        except Exception:  # noqa: BLE001 - see the docstring
            continue
        try:
            if backtest_for is None:
                raise failed
            pay = item.get("payload") or {}
            idea = idea or {}
            contract = pay.get("contract") or idea.get("contract") or {}
            item["backtest"] = backtest_for(idea.get("symbol") or pay.get("symbol"), idea.get("family"),
                                            contract.get("option_type"), pay.get("kind") or idea.get("kind"),
                                            shared=shared)
        except Exception as exc:  # the inbox must always load
            item["backtest"] = {"status": "UNAVAILABLE", "layers": {}, "primary": None,
                                "reason": f"backtest lookup failed ({type(exc).__name__})"}


def per_call_inputs() -> dict:
    """T-927: what every row of one annotate_gate call reads the same, read once per call (worker thread): the session
    schedule (shared.session.load re-read the file two or three times per row), the backtest lookup's shared inputs
    (a stat of each data root per row) and costs.yaml (one YAML parse per entry card's sizing, on the event loop).
    A None value makes each row read that input itself, exactly as before."""
    from ideas import risk_budget
    from ideas.ideas import event_check, risk_gate
    try:
        from backtest.core import lookup as backtest_lookup
        backtest = backtest_lookup.shared_inputs()
    except Exception:  # noqa: BLE001 - each row then resolves (and reports) it itself, as before
        backtest = None
    schedule = risk_gate._schedule()
    try:   # the card facts' event files (event store config + downloads, calendar, NFO universe): once, not per card
        events = event_check.shared_inputs(schedule=schedule)
    except Exception:  # noqa: BLE001 - each card then reads (and reports) them itself, as before
        events = None
    return {"schedule": schedule, "backtest": backtest, "costs": risk_budget.load_costs(), "events": events}


def build(ctx: SimpleNamespace) -> None:
    config, service, live, catalogue_snapshot = ctx.config, ctx.service, ctx.live, ctx.catalogue_snapshot
    monitor_writes, detail_lock, detail_state = ctx.monitor_writes, ctx.detail_lock, ctx.detail_state
    annot_memo, annot_flights, annot_state = ctx.annot_memo, ctx.annot_flights, ctx.annot_state

    guard_cache: dict[str, Any] = {"at": None, "body": None, "reason": None}

    async def personal_positions_today() -> tuple[dict | None, str | None]:
        """The user's own positions (Tracker personal read, status=all), cached 30 s: ADVISORY guardrails, the daily
        budget and the exposure facts (T-400). Never used for a gate decision."""
        import httpx
        url = getattr(config, "trade_tracker_url", None)
        if not url:
            return None, "Trade Tracker not configured"
        now = time.monotonic()
        if guard_cache["at"] is not None and now - guard_cache["at"] < 30:
            return guard_cache["body"], guard_cache["reason"]

        async def fetch() -> tuple[dict | None, str | None]:
            try:
                from ideas.loopback_url import service_client   # T-1568: shared TLS context
                async with service_client(5) as client:
                    response = await client.get(f"{url.rstrip('/')}/api/trades/personal/positions",
                                                params={"status": "all"})
                response.raise_for_status()
                body = response.json()
                body, reason = (body, None) if isinstance(body, dict) else (None, "unexpected Trade Tracker response")
            except Exception as exc:  # noqa: BLE001 - advisory: unknown is shown as unknown
                body, reason = None, f"Trade Tracker unreachable ({type(exc).__name__})"
            guard_cache.update(at=now, body=body, reason=reason)
            return body, reason
        # T-566: rows are annotated concurrently, so the first reads of a window share one Tracker request
        task = guard_cache.get("task")
        if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
            task = guard_cache["task"] = asyncio.ensure_future(fetch())
        return await asyncio.shield(task)

    def ban_status(day: date | None) -> dict | None:
        """The exchange F&O ban list for the IST day the card is judged on (the approval day for a pending live
        card, else the event day); None when no ban store is configured."""
        # user 9 Oct 2026: today's list missing -> the previous trading day's list (labelled, basis PREVIOUS_DAY);
        # nothing from the last 3 trading days -> unknown (fail closed). ideas/ban_gate.py status().
        from ideas.ideas import ban_gate
        return ban_gate.status(getattr(service, "ban_list", None), day)

    def near_ban_status(day: date, symbol: str | None) -> dict | None:
        """T-991: the near-ban warning of *symbol* on *day* (ideas.ban_list.near_ban_fact), None when unknown."""
        from ideas import ban_list as _ban_list
        store = getattr(service, "ban_list", None)
        if store is None or not symbol or not hasattr(store, "mwpl_level"):
            return None
        try:
            level = store.mwpl_level(symbol, day)
        except Exception:  # noqa: BLE001 - display only: an unreadable level is unknown (nothing shown), never a gate error
            return None
        return _ban_list.near_ban_fact(symbol, level)

    async def _sizing_budget(risk: dict):
        """(risk_budget config, computed budget, daily budget block) for the information-only sizing block (T-400:
        1R from Kite start-of-day cash, 1R available from the daily budget); None when unreadable."""
        try:
            from ideas import risk_budget_router as rbr
            cfg, budget = await rbr.current_budget()
            body, why = await personal_positions_today()
            legs, reason = rbr.legs_from_tracker(body) if body is not None else (None, why)
            return cfg, budget, rbr.day_block(budget, legs, reason)
        except Exception as exc:  # noqa: BLE001 - the cards load without it (logged, T-1120)
            import logging
            logging.getLogger(__name__).warning("idea_sizing_budget_failed error=%s", type(exc).__name__)
            return None

    def _attach_rr(item: dict, subject: dict, risk: dict) -> None:
        """T-349: the card shows reward:risk on the SAME basis the gate used (risk.yaml entry.rr_basis), additively.
        T-1522: the one helper's card fields (reward_risk.card_fields); also called on the gate-error path, so every
        reader (plain_facts, the Desk) only reads it."""
        from ideas import reward_risk
        from ideas.ideas import risk_gate
        try:
            levels = risk_gate._levels(subject, "risk_reward")
            if isinstance(levels, dict):
                return
            item.update(reward_risk.card_fields(levels[0], levels[1], subject.get("targets"),
                                                reward_risk.basis_of(risk.get("entry"))))
        except Exception as exc:  # noqa: BLE001 - display only; the gate verdict is unaffected
            mark_display_error(item, "reward_risk", exc, "card_reward_risk_failed")   # T-3502: logged and marked

    def _option_entry(item: dict, gate: dict) -> bool:
        """An option entry card (from the raw item, so it holds even when the payload is malformed)."""
        pay = item.get("payload") or {}
        return ((item.get("category") == "OPTION_IDEA" or pay.get("kind") == "OPTION")
                and pay.get("event_type") in set(gate.get("entry_events") or []))

    def _equity_entry(item: dict, gate: dict) -> bool:
        """T-501: a stock (cash equity) entry card, the counterpart of _option_entry."""
        pay = item.get("payload") or {}
        return ((item.get("category") == "STOCK_IDEA" or pay.get("kind") == "EQUITY")
                and pay.get("event_type") in set(gate.get("entry_events") or []))

    def _equity_price_line(item: dict, gate: dict, mode: str) -> str | None:
        """T-501 (audit K4): the plain words when a live stock entry card fails its live-price check (the gate's
        non-overridable quote_vs_levels, fed by liquidity.equity_quote): why it cannot be approved and what to do.
        None when the check passed or does not apply. A missing check on a live card fails closed."""
        if mode != "live" or item.get("status") not in FULL_STATUSES or not _equity_entry(item, gate):
            return None
        name = (item.get("payload") or {}).get("symbol") or item.get("symbol") or "this stock"
        check = next((c for c in (item.get("risk_gate") or {}).get("checks") or []
                      if c.get("name") == "quote_vs_levels"), None)
        if check is None:
            return (f"No live price check ran for {name}: a stock idea is approved only after its live price is "
                    "checked against the card. Refresh the card in market hours and approve again.")
        if check.get("status") == "FAIL":
            return (f"{name}: {check.get('reason')}. The price has moved away from this card, so it cannot be "
                    "approved; wait for a new card.")
        if check.get("status") != "PASS":
            why = (item.get("equity_quote") or {}).get("reason") or check.get("reason")
            return (f"No fresh live price for {name} ({why}): a stock idea is approved only after its "
                    "live price is checked against the card's entry and stop. Try again in a minute, in market hours.")
        return None

    def approval_decision(item: dict, gate: dict, mode: str, config_ok: bool,
                          backtest_policy: dict | None = None, live_gate_version: str | None = None) -> dict:
        """T-362 (fail closed): what approving this card needs, shown on the card (item["approval"]) and applied by the
        approve endpoint. state OK | OVERRIDE (a written reason of min_override_chars) | REFUSED (never approvable)."""
        from ideas.ideas import liquidity
        pay = item.get("payload") or {}
        never: list[str] = []
        override: list[str] = []
        if pay.get("idea_id"):
            event_type = pay.get("event_type")
            from ideas.ideas import paper_only
            if paper_only.stamp(item).get("paper_only"):   # owner 26 Oct 2026: no option idea is approvable
                never.append(paper_only.REASON)
            if not config_ok:
                never.append("risk.yaml is unreadable, so no gate can run: approvals are refused until it is fixed")
            if event_type in set(gate.get("not_approvable_events") or []):
                never.append(f"{event_type} is a notice, not an entry: it cannot be approved")
            policy = backtest_policy or {}
            if (mode == "live" and event_type in set(gate.get("entry_events") or [])
                    and policy.get("mode") not in {"off", "advisory", "enforce_negative"}
                    and policy.get("allow_override") is not True):
                # T-1357: enforce_negative leaves every entry it does not hold exactly as in advisory (its held cards go
                # through the HELD_BACKTEST override path of the approve route); T-2261: advisory never needs ELIGIBLE
                evidence = pay.get("backtest_gate")
                if not isinstance(evidence, dict) or evidence.get("verdict") != "ELIGIBLE":
                    never.append("Strategy eligibility evidence is missing or not ELIGIBLE; risk overrides cannot release it")
                elif not live_gate_version or evidence.get("config_version") != live_gate_version:
                    never.append("Strategy eligibility belongs to an unavailable or obsolete configuration")
            if item.get("status") == HELD_BACKTEST:
                # T-1578 (owner 22 Oct 2026, docs/DECISIONS.md): a held card is approvable with a written reason when
                # risk.yaml backtest_gate.allow_override is true (the approve route's HELD_BACKTEST path); the reason
                # names the hold and its figures. Without this a held card that passed the risk gate came back OK and
                # the Desk showed "not approvable".
                hold = pay.get("backtest_hold") if isinstance(pay.get("backtest_hold"), dict) else {}
                if event_type not in set(gate.get("entry_events") or []):
                    # T-1730 (root cause): this branch added the override line for ANY event type of a held row, so a
                    # held idea's STOP_HIT / TARGET_HIT / TRAILING_STOP_HIT / EXPIRED / CANCELLED notice was "approvable
                    # with a written reason" (only APPROACHING, a not_approvable_event, was refused). A notice is not an
                    # entry (I-003), held or not.
                    if event_type not in set(gate.get("not_approvable_events") or []):
                        never.append(f"{event_type or 'this event'} is a notice of a held idea, not an entry: it cannot "
                                     "be approved")
                elif item.get(HELD_WINDOW):
                    never.append(f"{item[HELD_WINDOW]}: a held card is approvable only inside the window a pending "
                                 "card has")
                elif policy.get("allow_override") is True:
                    override.insert(0, held_override_reason(hold))
                else:
                    never.append(f"{HELD_PREFIX}: {hold.get('reason') or hold.get('code') or 'no reason recorded'}; "
                                 "risk.yaml backtest_gate.allow_override is false, so a held idea cannot be approved")
            if mode == "live" and item.get("status") in FULL_STATUSES and _option_entry(item, gate):
                # T-1605: a HELD_BACKTEST option card is approvable (with a reason, T-1578), so it needs the same
                # fresh live quote as a pending one; before, a held card went through on the reason alone
                quote = item.get("liquidity")
                if not isinstance(quote, dict):
                    never.append("no live option quote was fetched for this card (the gate could not run): approval "
                                 "needs a live quote")
                elif quote.get("verdict") == liquidity.THIN:
                    # owner 22 Oct 2026 (docs/DECISIONS.md): a thin contract is approvable with a written reason, like
                    # any other gate BLOCK; the card keeps its 'hard to exit' line. No usable quote stays REFUSED.
                    override.append(liquidity.block_reason(quote)
                                    + " (hard to exit: approve only with a written reason)")
                elif liquidity.block_reason(quote):
                    never.append(liquidity.block_reason(quote) + " (approval needs a live quote that meets the "
                                 "option_quality limits)")
            if (price_line := _equity_price_line(item, gate, mode)) is not None:
                never.append(price_line)   # T-501: the stock's live price vs card, in plain words
            if "INVALID_LEVELS" in (item.get("blocked_by") or []):
                never.append(f"INVALID_LEVELS: {item.get('levels_issue')}: the entry, stop and targets are not coherent")
            from ideas.ideas.risk_gate import event_time
            if event_type in set(gate.get("entry_events") or []) and event_time(item.get("event_at")) is None:
                # T-1775 (review MM-02): an essential input that cannot be verified refuses; no written reason releases it
                never.append("event time missing: the card's age cannot be checked (and it never lapses)")
            verdict = item.get("risk_gate") or {}
            # T-501: when the stock's live-price line above already says it, the gate line does not repeat it
            # (T-2889: premium_chase judges the same live price on a stock card)
            said = ({"quote_vs_levels", "premium_chase"} if pay.get("idea_id") and _equity_price_line(item, gate, mode)
                    else set())
            repeat = said and not [c for c in verdict.get("checks") or []
                                   if c.get("status") in ("FAIL", "UNAVAILABLE") and c.get("name") not in said]
            if gate.get("mode") != "annotate" and not repeat:   # enforce, also when the mode is missing (fail closed)
                reasons = "; ".join(verdict.get("reasons") or []) or "no reason recorded"
                if verdict.get("verdict") == "BLOCK":
                    hard = verdict.get("hard_failures") or []
                    (never if hard else override).append(
                        f"Risk gate BLOCK{' (not overridable: ' + ', '.join(hard) + ')' if hard else ''}: {reasons}")
                elif verdict.get("verdict") == "UNAVAILABLE":
                    # T-1775 (review MM-02): an essential check (risk.yaml idea_gate.non_overridable_checks: market
                    # session, F&O ban, live quote vs card, contract facts / expiry) that could not be verified refuses;
                    # only quality checks keep the written-reason override. A verdict without the list fails closed.
                    unknown = verdict.get("unavailable") or ["the gate"]
                    essential = verdict.get("hard_unavailable", unknown)
                    if essential:
                        named = "; ".join(f"{c.get('label')}: {c.get('reason')}" for c in verdict.get("checks") or []
                                          if c.get("name") in essential) or reasons
                        never.append(f"Risk gate UNAVAILABLE (not overridable: could not verify "
                                     f"{', '.join(essential)}): {named}")
                    else:
                        override.append(f"Risk gate UNAVAILABLE (could not verify: {', '.join(unknown)}): {reasons}")
        state = "REFUSED" if never else "OVERRIDE" if override else "OK"
        # 5 Nov evening: no `why` copy (it was `never or override` word for word and nothing read it)
        return {"state": state, "never": never, "override": override,
                "min_override_chars": int(gate.get("min_override_chars") or 10)}

    light_cache = _TTLCache(LIGHT_CACHE_SECONDS)
    facts_cache = _TTLCache(FACTS_CACHE_SECONDS)
    sizing_cache = _TTLCache(FACTS_CACHE_SECONDS, max_entries=4)

    def _light_annotate(items: list[dict], risk: dict, version: str | None, gate: dict, mode: str,
                        use_cache: bool, schedule=None) -> None:
        """T-566: the light shape of rows the desk cannot act on (lapsed, decided, alert-only, lifecycle notices), in
        ONE worker-thread call for all of them. No backtest lookup, no ban read, no quote. The risk gate's rule limits
        (opening window, last entry time, chase limit) stay stamped on `risk_gate.checks` because the desk's closed-
        trade review reads them from today's rows; the verdict is N/A (never re-evaluated here) and approval REFUSED.
        Cached by row version (event, status, decision time) and risk.yaml version: nothing else enters it."""
        from ideas.ideas import risk_gate
        for item in items:
            key = (mode, item.get("event_id"), item.get("status"), item.get("decided_at"), version, item.get(HELD_WINDOW))
            fields = light_cache.get(key) if use_cache else None
            if fields is None:
                fields = {}
                checks: list[dict] = []
                try:
                    subject = risk_gate.subject_from_item(item, None)
                    verdict = risk_gate.evaluate(subject, {"idea": None, "config_version": version, "backtest": None,
                                                           "ban": None, "now": None, "schedule": schedule}, risk)
                    checks = [{k: c[k] for k in ("name", "status", "limit") if k in c}
                              for c in verdict.get("checks") or [] if c.get("name") in LIGHT_RULE_CHECKS]
                    _attach_rr(fields, subject, risk)
                except Exception:  # noqa: BLE001 - a light row is information only; it never becomes approvable
                    checks = []
                why = item.get(HELD_WINDOW) or f"{item.get('status') or 'UNKNOWN'}: not actionable"
                fields["risk_gate"] = {"verdict": "N/A", "view": "light", "checks": checks, "reasons": [why]}
                fields["approval"] = {"state": "REFUSED", "never": [why]}
                if use_cache:
                    light_cache.put(key, fields)
            item.update(fields)

    def mark_held_windows(items: list[dict], catalogue_rows) -> None:
        """T-1731: item[HELD_WINDOW] = the plain reason on every live held row past the pending card's approval window
        (monitor.held_window_passed); nothing is written to the store. Rules that cannot be read refuse every held row
        (fail closed, as check_before_approval refuses a pending one)."""
        from ideas.ideas import monitor
        for item in items:
            item.pop(HELD_WINDOW, None)
        try:
            passed = monitor.held_window_passed(live, items, None, catalogue_rows)
        except monitor.MonitoringConfigError as exc:
            passed = {i["event_id"]: f"held card's approval window could not be checked (monitoring config invalid: "
                                     f"{exc})" for i in items if i.get("status") == HELD_BACKTEST}
        for item in items:
            if item.get("event_id") in passed:
                item[HELD_WINDOW] = passed[item["event_id"]]

    def mark_readiness(store: IdeaStore, items: list[dict], now=None) -> None:
        """T-2690 / T-2692: item[card_readiness.NOW_KEY] = the card's read-time readiness facts (target already hit,
        missed - arrived late, too close to the plan exit, levels age, T-2688 idea type not proven on paper;
        ideas/ideas/card_readiness.annotate) on every
        entry card, at ``now`` (monitor.clock: ideas.clock). The Desk's take-or-watch rule reads them, so the approve route refuses
        the same cards. Rules or ideas that cannot be read hold every entry card (fail closed)."""
        import sqlite3

        from ideas.ideas import card_readiness, monitor
        from ideas.ideas.params import load_params
        for item in items:
            item.pop(card_readiness.NOW_KEY, None)
        entries = [i for i in items if str((i.get("payload") or {}).get("event_type") or "").upper()
                   in card_readiness.ENTRY_EVENTS]
        if not entries:
            return
        try:
            cfg = card_readiness.settings(load_params())
        except Exception:  # noqa: BLE001 - unreadable rules: every entry card is held (annotate(cfg=None))
            logging.getLogger(__name__).warning("card_readiness_rules_unreadable", exc_info=True)
            cfg = None
        try:
            ideas = store.ideas_by_id((i.get("payload") or {}).get("idea_id") for i in entries)
        except sqlite3.Error:
            logging.getLogger(__name__).warning("card_readiness_ideas_unreadable", exc_info=True)
            ideas, cfg = {}, None
        now = now or monitor.clock()   # the read path's one clock (as monitor.held_window_passed)
        near = card_readiness.near_plan_exit(now, cfg) if cfg is not None else None   # one schedule read per call
        from ideas.ideas.type_lifecycle import kept_families
        records = card_readiness.type_records(store.database_path)   # T-2688: one paper-record read per call
        families = kept_families()   # T-2878: the backtest rows the proof rule reads (None: no type proven)
        proofs: dict = {}   # owner 5 Nov: one proof verdict per idea type per pass (same records and families)
        for item in entries:
            fact = card_readiness.annotate(item, ideas.get((item.get("payload") or {}).get("idea_id")), now, cfg, near,
                                           records, families, proofs)
            if fact:
                item[card_readiness.NOW_KEY] = fact

    async def annotate_gate(store: IdeaStore, items: list[dict], mode: str, full=None, use_cache: bool = True) -> None:
        """The one card annotation (_annotate_rows) plus the display premiums. T-1316 (live 22 Oct: /monitor views and
        /inbox each ran the same per-card annotation at once on the 2-CPU decisions container): a live read
        (use_cache) of a fully annotated row reuses the annotation another read computed for the same row version
        within MONITOR_REUSE_SECONDS, or joins it while it runs (single flight per row), so concurrent reads annotate
        each card once. The approval and detail reads (use_cache=False) and replay rows always compute fresh."""
        if mode == "live" and store is live:   # T-1731: before the row keys and the full / light split read it
            await asyncio.to_thread(mark_held_windows, items, catalogue_snapshot()[0])
            await asyncio.to_thread(mark_readiness, store, items)
            from ideas import news_in_play   # T-2778: the advisory "stock in play" label (RESEARCH, never a gate)
            await news_in_play.mark(items)
        is_full = full or actionable_row
        if use_cache and mode == "live" and store is live:
            await _shared_rows(store, items, mode, is_full)
        else:
            await _annotate_rows(store, items, mode, full, use_cache)
        if mode == "live":
            # T-1288: APPROACHING / WATCHLIST option rows get their premium for DISPLAY (item["quote_display"]), after
            # and apart from the gate: one no-wait read per build, never item["liquidity"] or any gate field.
            import logging
            from ideas.ideas import liquidity as _liq, monitor as _mon
            t = time.monotonic()
            try:
                if await _liq.attach_display_quotes([i for i in items if not i.get(HELD_WINDOW)], FULL_STATUSES,
                                                    _mon.clock()):
                    _lap("annotate.display_quotes", t)
            except Exception:  # noqa: BLE001 - display only; attach_display_quotes never raises
                logging.getLogger(__name__).warning("idea_display_quotes_failed", exc_info=True)
        if not use_cache:
            # T-1359: the detail / approval read's item["plain"] (four fact answers with their basis, next line,
            # rupees) from the card's own fields, on the gate's own thresholds (the risk.yaml / ideas.yaml copies read
            # above). Display only. The desk list carries the compact form (desk_row); other lists none (T-566 budget).
            from ideas.ideas import monitor as _plain_mon, plain_facts
            cfg = _ANNOT_CONFIG.get("value")
            plain_facts.attach(items, plain_facts.limits(cfg[0][0], cfg[1]) if cfg else None,
                               _plain_mon.clock() if mode == "live" else None)

    def _annot_key(item: dict, full: bool) -> tuple:
        """What one row's annotation depends on besides the shared inputs: the row version and the annotation shape."""
        cached = _ANNOT_CONFIG.get("value")
        version = cached[0][1] if cached is not None and time.monotonic() - _ANNOT_CONFIG["at"] < ANNOT_CONFIG_TTL \
            else None
        return (item.get("event_id"), item.get("status"), item.get("decided_at"), item.get("provenance"), full, version,
                item.get(HELD_WINDOW))

    async def _shared_rows(store: IdeaStore, items: list[dict], mode: str, is_full) -> None:
        """T-1316: reuse / join / compute each full row's annotation (see annotate_gate). Light rows and rows that are
        not idea events are computed as before (the light shape has its own row-version cache)."""
        t = time.monotonic()
        generation = monitor_writes["generation"]
        with detail_lock:
            epoch = detail_state["epoch"]
        loop = asyncio.get_running_loop()
        compute: list[dict] = []
        mine: list[tuple[dict, tuple, asyncio.Future, dict]] = []
        joins: list[tuple[dict, asyncio.Future]] = []
        hits = 0
        from ideas.ideas import liquidity as _liq
        # never longer than the option-quote cache (IDEAS_QUOTE_TTL_SECONDS): a reused card never shows a quote that a
        # fresh annotation would have re-read
        window = min(shared.MONITOR_REUSE_SECONDS, _liq._ttl())
        for item in items:
            full = bool(is_full(item))
            if not full or not (item.get("payload") or {}).get("idea_id") or monitor_writes["active"]:
                compute.append(item)   # a read that overlaps a write never shares (T-262)
                continue
            key = _annot_key(item, full)
            with detail_lock:
                hit = annot_memo.get(key)
            if hit is not None and hit["generation"] == generation \
                    and time.monotonic() - hit["at"] < window:
                item.update(hit["fields"])
                hits += 1
                continue
            flight = annot_flights.get(key)
            if flight is not None and flight["generation"] == generation and not flight["future"].done():
                joins.append((item, flight["future"]))
                continue
            future = loop.create_future()
            annot_flights[key] = {"generation": generation, "future": future}
            mine.append((item, key, future, dict(item)))
            compute.append(item)
        annot_state["hits"] += hits
        annot_state["joins"] += len(joins)
        annot_state["computed"] += len(mine)
        _lap("annotate.shared_lookup", t)
        try:
            if compute:
                await _annotate_rows(store, compute, mode, is_full, True)
            for item, key, future, before in mine:
                fields = {k: v for k, v in item.items() if k not in before or before[k] is not v}
                if not future.done():
                    future.set_result(fields)
                key = _annot_key(before, True)   # the risk.yaml version this annotation actually read
                with detail_lock:
                    if detail_state["epoch"] == epoch and monitor_writes["generation"] == generation:
                        annot_memo[key] = {"at": time.monotonic(), "generation": generation,
                                           "idea_id": (item.get("payload") or {}).get("idea_id"), "fields": fields}
                        if len(annot_memo) > 2000:
                            oldest = sorted(annot_memo, key=lambda k: annot_memo[k]["at"])[:1000]
                            for old in oldest:
                                annot_memo.pop(old, None)
        finally:
            for _item, key, future, _before in mine:
                if not future.done():   # the computing read was cancelled or failed: joiners compute themselves
                    future.cancel()
                if annot_flights.get(key, {}).get("future") is future:
                    annot_flights.pop(key, None)
        if joins:
            t = time.monotonic()
            retry = []
            for item, future in joins:
                try:
                    item.update(await asyncio.shield(future))
                except asyncio.CancelledError:
                    if not future.cancelled():
                        raise   # this request itself was cancelled
                    retry.append(item)
            if retry:
                await _annotate_rows(store, retry, mode, is_full, True)
            _lap("annotate.shared_wait", t)

    async def _annotate_rows(store: IdeaStore, items: list[dict], mode: str, full=None, use_cache: bool = True) -> None:
        """T-181/T-362: add item["risk_gate"] (PASS / BLOCK / UNAVAILABLE / N/A) and item["approval"] (what approving
        needs, with the reasons) to idea items. Never hides one; a failure here marks the card UNAVAILABLE with
        blocked_by GATE_ERROR (approval then needs an override, and an option card needs its live quote), so an
        exception can never make a card approvable without checks (Q-011, X-R-001).

        T-566: `full(item)` says which rows get the full annotation (default: PENDING_APPROVAL and HELD rows); the
        others get the light shape (_light_annotate). Full rows are annotated concurrently (at most
        ANNOTATE_CONCURRENCY at a time), each with the same calls in the same order as before; per call the ban list
        is read once per day, the sizing block and the guardrails config once (T-927: the session schedule, costs.yaml
        and the backtest lookup's inputs too, per_call_inputs). The T-526 single batched quote read
        per call is unchanged and no per-row network call is added. `use_cache=False` (approve, detail) reads every
        input fresh."""
        import logging
        from ideas import guardrails
        from ideas.ideas import risk_gate
        is_full = full or actionable_row
        try:
            # T-262: config work runs in a worker thread so the event loop stays free while the queue is annotated.
            def annotation_config():
                from backtest.core import gate_store   # T-1719: the one memoised gate version (re-hashed on a file change)
                loaded = risk_gate.load_config()
                policy = loaded[0].get("backtest_gate") or {}
                live_version = None
                if policy.get("mode") != "off":
                    try:
                        live_version = gate_store.current_version()
                    except Exception as exc:
                        logging.getLogger(__name__).warning("approval_gate_version_failed error=%s", type(exc).__name__)
                return loaded, risk_gate.approval_quote_config(), live_version, per_call_inputs()
            t = time.monotonic()
            # Owner 20 Oct (the 'Desk list was slow' line every minute): re-reading these files cost ~0.16 s per Desk
            # refresh; they change only outside the freeze, so one read serves ANNOT_CONFIG_TTL seconds.
            hit = _ANNOT_CONFIG.get("value")
            if hit is not None and time.monotonic() - _ANNOT_CONFIG["at"] < ANNOT_CONFIG_TTL:
                (risk, version), quote_cfg, live_gate_version, per_call = hit
            else:
                hit = await asyncio.to_thread(annotation_config)
                _ANNOT_CONFIG.update(value=hit, at=time.monotonic())
                (risk, version), quote_cfg, live_gate_version, per_call = hit
            schedule, backtest_shared = per_call["schedule"], per_call["backtest"]
            _lap("annotate.config", t)
            gate = risk.get("idea_gate") if isinstance(risk.get("idea_gate"), dict) else {}
            # I-004: time checks at the approval / read instant, on the same clock as the lapse check (monitor.clock)
            from ideas.ideas import monitor as _monitor
            now = _monitor.clock().astimezone(IST) if mode == "live" else None
            # T-1681: the stored ideas the full rows need (the card's levels fall back to them), read once for all of them
            # by id within each event day (was every idea of each day, the whole session's rows, per read)
            wanted: dict[date, set[str]] = {}
            for item in items:
                pay = item.get("payload") or {}
                if not pay.get("idea_id") or not is_full(item):
                    continue
                try:
                    at = risk_gate.event_time(item.get("event_at"))
                except Exception:  # noqa: BLE001 - that row records the failure itself (annotate_one)
                    at = None
                if at is not None:
                    wanted.setdefault(at.date(), set()).add(pay["idea_id"])
            day_ideas: dict[date, list[dict] | None] = {}
            if wanted:
                t = time.monotonic()
                day_ideas = await asyncio.to_thread(ideas_of_days, store, wanted)
                _lap("annotate.load_days", t)
            if mode == "live":
                # T-526 (re-land): exactly ONE batched Insight read per annotate call for every pending option card's
                # contract (one Kite /quote call). The cards below read only that result: no per-card network call,
                # and a contract it did not answer is NO_QUOTE (fail closed).
                from ideas.ideas import liquidity
                try:
                    wanted = []
                    for item in items:
                        pay = item.get("payload") or {}
                        if item.get("status") not in FULL_STATUSES or not pay.get("idea_id") \
                                or not _option_entry(item, gate) or not is_full(item):
                            continue
                        contract = pay.get("contract")
                        if not isinstance(contract, dict):   # the card falls back to the stored idea's contract
                            at = risk_gate.event_time(item.get("event_at"))
                            day = at.date() if at else None
                            idea = next((i for i in day_ideas.get(day) or [] if i["idea_id"] == pay["idea_id"]), None)
                            contract = (idea or {}).get("contract")
                        if isinstance(contract, dict):
                            wanted.append(contract)   # T-808: the contract (token) so the WebSocket answers first
                    t = time.monotonic()
                    # T-1296 (live 22 Oct 10:30: /monitor p50 7.4 s, /inbox p50 10 s with ~50 pending cards): a read
                    # (use_cache) waits at most GET_QUOTE_WAIT_S for the one shared quote batch, then the cards use the
                    # cache / the newest live quote within the gate's age limit; the approval path (use_cache=False)
                    # still waits for a fresh quote, so the gate stays fail-closed.
                    if use_cache:
                        try:   # the shared batch keeps running in the background and fills the cache for the next read
                            await asyncio.wait_for(asyncio.shield(liquidity.prefetch_contract_quotes(wanted)),
                                                   timeout=GET_QUOTE_WAIT_S)
                        except asyncio.TimeoutError:
                            pass
                    else:
                        await liquidity.prefetch_contract_quotes(wanted)
                    _lap("annotate.quote_prefetch", t)
                except Exception:   # noqa: BLE001 - the cards then read no quote: NO_QUOTE, fail closed
                    logging.getLogger(__name__).warning("idea_quote_prefetch_failed")
            heavy, light = [], []
            for item in items:
                if not (item.get("payload") or {}).get("idea_id"):
                    item["risk_gate"] = {"verdict": "N/A", "checks": [], "reasons": ["not an idea event"],
                                         "config_source": {"file": "config/risk.yaml", "version": version}}
                    continue
                (heavy if is_full(item) else light).append(item)
            shared: dict[Any, asyncio.Future] = {}
            # T-1297: the card facts' per-underlying / per-build reads (indicators, daily bars, VIX) are shared by every
            # card of this call through one memo (card_risk._once), never re-read per card
            # T-1964: a live list read keeps each underlying's indicators / daily bars across reads (card_risk._reused);
            # the detail and approval reads (use_cache False) read them fresh
            card_shared = {"schedule": schedule, "events": per_call["events"], "memo": {},
                           "reuse": use_cache and mode == "live"}

            def once(key, factory):
                """One computation per annotate call for what every card shares (ban list per day, sizing, guardrails)."""
                if key not in shared:
                    shared[key] = asyncio.ensure_future(factory())
                return asyncio.shield(shared[key])

            async def sizing() -> Any:
                cached = sizing_cache.get("sizing") if use_cache else None
                if cached is None:
                    cached = (await _sizing_budget(risk),)
                    if use_cache and cached[0] is not None:
                        sizing_cache.put("sizing", cached)
                return cached[0]

            if heavy:
                # T-2790 (live 4 Nov: annotate.row.backtest mean 0.49 s, max 5.9 s; 1.1 s mean on the builds that
                # re-read the annotation config): every row's backtest evidence in ONE worker-thread step, after the
                # shared inputs (fingerprint included) were resolved once. Before, each row took its own thread-pool
                # turn and up to ANNOTATE_CONCURRENCY rows recomputed the lazy fingerprint at once.
                t = time.monotonic()
                await asyncio.to_thread(_backtests_at_once, heavy, day_ideas, backtest_shared)
                _lap("annotate.backtest", t)

            def _equity_row_symbol(item: dict, idea: dict | None) -> str | None:
                payload = item.get("payload") or {}
                return payload.get("symbol") or (idea or {}).get("symbol") or item.get("symbol")

            # 13 Nov (live monitor_build_slow annotate.row.equity_quote=21.9 s cumulative): every live approvable stock
            # entry row's price in ONE batched quotes read (liquidity.equity_quotes), never one call per row
            equity_prices: dict[str, tuple] = {}
            if mode == "live":
                from ideas.ideas import liquidity
                eq_symbols = []
                for item in heavy:
                    if item.get("status") in FULL_STATUSES and not _option_entry(item, gate) \
                            and _equity_entry(item, gate):
                        try:
                            eq_symbols.append(_equity_row_symbol(item, _row_idea(item, day_ideas,
                                                                                  risk_gate.event_time)[1]))
                        except Exception:  # noqa: BLE001 - that row records the failure itself (annotate_one)
                            continue
                if eq_symbols:
                    t = time.monotonic()
                    equity_prices = await liquidity.equity_quotes(eq_symbols)
                    _lap("annotate.equity_quotes_batch", t)

            async def annotate_one(item: dict) -> None:
                payload = item.get("payload") or {}
                try:
                    day, idea = _row_idea(item, day_ideas, risk_gate.event_time)
                    # T-1605: every approvable row (PENDING_APPROVAL, HELD_BACKTEST) is judged at the approval / read
                    # instant with its live quote; before, a held card got neither (no quote, time checks at event time)
                    pending = item.get("status") == "PENDING_APPROVAL"
                    approvable = item.get("status") in FULL_STATUSES
                    subject = risk_gate.subject_from_item(item, idea)
                    when = now if (now is not None and approvable) else None
                    ban_day = when.date() if when else day
                    context = {"idea": idea, "config_version": version, "backtest": item["backtest"],
                               "ban": await once(("ban", ban_day), lambda: asyncio.to_thread(ban_status, ban_day)),
                               "now": when, "approval_quote": quote_cfg, "schedule": schedule}
                    if mode == "live" and approvable and _option_entry(item, gate):
                        # T-278/T-318 (R-092) + T-362 (Q-002): the live quote is fetched at approval AND compared with
                        # the card (quote_vs_levels, premium_chase, spread/volume/OI checks in the gate).
                        from ideas.ideas import liquidity
                        contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else None
                        t = time.monotonic()
                        item["liquidity"] = await liquidity.option_quote(
                            (idea or {}).get("symbol") or item.get("symbol"), contract, risk.get("option_quality") or {})
                        _lap("annotate.row.option_quote", t)
                        if item["liquidity"].get("verdict") not in (liquidity.OK, liquidity.THIN):   # NO_QUOTE: never
                            item["blocked_by"] = ["LIQUIDITY_" + str(item["liquidity"].get("verdict"))]   # approvable
                        # owner 22 Oct 2026 (docs/DECISIONS.md): a THIN contract is an entry card again (it alerts and
                        # is approvable with a written reason through the gate's spread/volume/OI checks); it keeps
                        # its plain warning line "hard to exit: ...".
                        if (thin := liquidity.hard_to_exit(item["liquidity"])) is not None:
                            item["hard_to_exit"] = thin
                        q = item["liquidity"]
                        context["quote_required"] = True
                        context["quote"] = ({"bid": q.get("bid"), "ask": q.get("ask"), "ltp": q.get("ltp"),
                                             "volume": q.get("volume_lots"), "oi": q.get("oi_lots"),
                                             "as_of": q.get("as_of")} if q.get("verdict") in ("OK", "THIN") else None)
                    elif mode == "live" and approvable and _equity_entry(item, gate):
                        # T-501 (audit K4): a stock card is approved only on its live price checked against the card
                        # (risk.yaml idea_gate.checks.EQUITY quote_vs_levels, non-overridable: no price refuses)
                        from ideas.ideas import liquidity
                        t = time.monotonic()
                        symbol = _equity_row_symbol(item, idea)
                        held = equity_prices.get(liquidity.equity_symbol(symbol))
                        quote, why = held if held is not None else await liquidity.equity_quote(symbol)
                        _lap("annotate.row.equity_quote", t)
                        item["equity_quote"] = quote or {"reason": why}
                        context["quote_required"] = True
                        context["quote"] = quote
                    t = time.monotonic()
                    item["risk_gate"] = await asyncio.to_thread(risk_gate.evaluate, subject, context, risk)
                    _lap("annotate.row.risk_gate", t)
                    _attach_rr(item, subject, risk)
                    _flag_invalid_levels(item, subject, idea)
                    entry_card = subject.get("event_type") in set(gate.get("entry_events") or [])
                    if entry_card and _option_entry(item, gate) and ban_day is not None:
                        # T-991: NSE's MWPL level of the underlying as a plain warning (advice only, never a gate);
                        # no stored level or below NSE's 60% alert level -> no key at all
                        near = await once(("near_ban", ban_day, (idea or {}).get("symbol") or payload.get("symbol")),
                                          lambda: asyncio.to_thread(near_ban_status, ban_day,
                                                                    (idea or {}).get("symbol") or payload.get("symbol")))
                        if near is not None:
                            item["near_ban"] = near
                    sizing_budget = None
                    # T-1120 (root cause): a HELD_BACKTEST entry card (the 22 Oct negative-expectancy hold) is an entry
                    # card the desk shows and can approve with a reason, but the sizing block was built for
                    # PENDING_APPROVAL rows only, so its Risk and size said "no server sizing". Facts only (D-006).
                    if entry_card and item.get("status") in FULL_STATUSES:
                        from ideas import risk_budget as _rb
                        from backtest.core.engine import equity_costs   # the one cash-equity charges formula
                        t = time.monotonic()
                        sizing_budget = await once("sizing", sizing)   # T-323: display only, never decides
                        _lap("annotate.row.sizing", t)
                        if sizing_budget:
                            q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else {}
                            bid, ask = q.get("bid"), q.get("ask")
                            spread = (ask - bid) if all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                        for v in (bid, ask)) and ask >= bid > 0 else None
                            item["sizing"] = _rb.item_sizing(sizing_budget[1], sizing_budget[0], subject,
                                                             item.get("backtest"), daily=sizing_budget[2],
                                                             rr_basis=str((risk.get("entry") or {}).get("rr_basis")
                                                                          or "t1").lower(), spread=spread,
                                                             costs=per_call["costs"], equity_charges=equity_costs)
                            item["risk_day"] = sizing_budget[2]
                    # T-1586: Skip / Paper / Eligible with its three facts (display only, never decides), on the detail
                    # read only; a list row's word and reason come from desk_row (idea_status.for_list), T-566 budget
                    if entry_card and not use_cache:
                        stress = await once("bad_fill_stress", lambda: asyncio.to_thread(idea_status_mod.stress))
                        item["idea_status"] = idea_status_mod.idea_status(payload.get("backtest_gate"),
                                                                          item.get("sizing"), stress)
                    if pending and entry_card:
                        if sizing_budget:
                            t = time.monotonic()
                            await _attach_card_facts(item, subject, idea, sizing_budget, now, use_cache, card_shared)
                            _lap("annotate.row.card_facts", t)
                        # T-1591: a positional stock idea's dated red-flag facts (results, F&O ban), never a score
                        flags = positional_flags.facts(symbol=(idea or {}).get("symbol") or payload.get("symbol"),
                                                       kind=subject.get("kind"), horizon=(idea or {}).get("horizon"),
                                                       event_check=item.get("event_check"), ban=context.get("ban"))
                        if flags is not None:
                            item["red_flags"] = flags
                        guard_cfg = await once("guardrails", lambda: asyncio.to_thread(guardrails.load))
                        if guard_cfg.get("enabled") is True:   # D-006: ADVISORY only, never part of the verdict
                            t = time.monotonic()
                            positions, why = await personal_positions_today()
                            _lap("annotate.row.positions", t)
                            guard = guardrails.evaluate(guard_cfg, positions, now or datetime.now(IST), why, card=item)
                            # 22 Oct gate (T-566 diet): list reads carry the card's own WARN rows only; the detail /
                            # approval read (use_cache False) keeps the full block; day facts are risk-day `pattern`
                            item["guardrails"] = guardrails.for_list(guard) if use_cache else guard
                except Exception as exc:
                    item["risk_gate"] = {"verdict": "UNAVAILABLE", "checks": [], "config_source": None,
                                         "gate_error": True, "unavailable": ["gate_error"], "hard_failures": [],
                                         "hard_unavailable": ["gate_error"],
                                         "reasons": [f"risk gate could not be evaluated ({type(exc).__name__})"]}
                    item["blocked_by"] = [*(item.get("blocked_by") or []), "GATE_ERROR"]
                    item.setdefault("backtest", {"status": "UNAVAILABLE", "layers": {}, "primary": None,
                                                 "reason": "backtest lookup skipped (inbox annotation failed)"})
                    if "reward_risk" not in item:   # T-1522 (T-1503 root): the card's own levels, the gate's basis
                        try:
                            _attach_rr(item, risk_gate.subject_from_item(item, None), risk)
                        except Exception as rr_exc:  # noqa: BLE001 - display only; a malformed payload has no figure
                            mark_display_error(item, "reward_risk", rr_exc, "card_reward_risk_failed")   # T-3502
                item["approval"] = approval_decision(item, gate, mode, version is not None,
                                                      risk.get("backtest_gate"), live_gate_version)

            bound = asyncio.Semaphore(ANNOTATE_CONCURRENCY)

            async def bounded(item: dict) -> None:
                async with bound:
                    await annotate_one(item)

            jobs = [bounded(item) for item in heavy]
            if light:
                jobs.append(asyncio.to_thread(_light_annotate, light, risk, version, gate, mode, use_cache, schedule))
            if jobs:
                t = time.monotonic()
                results = await asyncio.gather(*jobs, return_exceptions=True)
                _lap("annotate.rows", t)
                failed = next((r for r in results if isinstance(r, BaseException)), None)
                if failed is not None:
                    raise failed
        except Exception as exc:
            logging.getLogger(__name__).warning("idea_risk_gate_failed error=%s", type(exc).__name__)
            for item in items:
                item.setdefault("risk_gate", {"verdict": "UNAVAILABLE", "checks": [], "config_source": None,
                                              "gate_error": True, "unavailable": ["gate_error"], "hard_failures": [],
                                         "hard_unavailable": ["gate_error"],
                                              "reasons": ["risk gate could not be evaluated"]})
                if (item.get("payload") or {}).get("idea_id"):
                    item["approval"] = {"state": "REFUSED", "never": ["the risk gate could not run"], "override": [],
                                        "min_override_chars": 10}

    # T-1579: the worker pass records each new entry card's quote and gate verdict with this same annotation
    from ideas.ideas import journal as _journal

    async def _annotate_for_journal(items: list[dict]) -> None:
        await annotate_gate(live, items, "live", full=lambda _item: True, use_cache=True)
    _journal.set_card_annotator(_annotate_for_journal)

    og_cache: dict[str, Any] = {"cfg": None}

    async def _attach_card_facts(item: dict, subject: dict, idea: dict | None, sizing_budget: tuple, now,
                                 use_cache: bool = False, shared: dict | None = None) -> None:
        """T-400.6-8: stop against volatility, option time facts and related positions (information only).
        T-566: one card's facts are reused for FACTS_CACHE_SECONDS while its sizing and your open legs are unchanged
        (the signal-engine read waits up to 3 s per card)."""
        from shared.contracts import option_facts
        from ideas.ideas import card_risk
        try:
            og_cache["cfg"] = og_cache["cfg"] or option_facts.load_config()
            body, why = await personal_positions_today()
            open_items = None if body is None else [p for p in body.get("items") or []
                                                     if isinstance(p, dict) and p.get("status") == "OPEN"]
            key = None
            if use_cache:
                # T-2760 (live 3-4 Nov: list 'annotate' up to 630 ms): the key is what card_facts reads - the card's
                # planned risk per lot, the budget's 1R and the day's open legs - not the whole sizing block, whose
                # margin snapshot time and cash figures change on most reads, so nearly every read missed and
                # recomputed every pending card's facts
                budget, day = sizing_budget[1] or {}, sizing_budget[2] or {}
                key = (item.get("event_id"), item.get("status"), (item.get("sizing") or {}).get("planned_risk_per_lot"),
                       budget.get("one_r"),
                       json.dumps([[leg.get("name"), leg.get("pnl_at_stop")] for leg in day.get("legs") or []
                                   if isinstance(leg, dict)], default=str),
                       json.dumps([[p.get("id"), p.get("quantity"), p.get("underlying")] for p in open_items or []],
                                  default=str), why)
                hit = facts_cache.get(key)
                if hit is not None:
                    item.update(hit)
                    return
            facts = await card_risk.card_facts(service, subject=subject, idea=idea, budget=sizing_budget[1],
                                               cfg=sizing_budget[0], og_cfg=og_cache["cfg"], day=sizing_budget[2],
                                               positions=open_items, positions_reason=why,
                                               sizing=item.get("sizing"), now=now or datetime.now(IST),
                                               shared=shared)
            if key is not None:
                facts_cache.put(key, facts)
            item.update(facts)
        except Exception as exc:  # noqa: BLE001 - display only; T-3502: logged and marked on the card
            mark_display_error(item, "card_facts", exc, "card_facts_failed")

    def _flag_invalid_levels(item: dict, subject: dict, idea: dict | None) -> None:
        """T-335: an entry card whose levels are incoherent is never approvable (blocked_by INVALID_LEVELS)."""
        from ideas.ideas.level_check import ENTRY_TYPES, levels_issue
        if item.get("status") != "PENDING_APPROVAL" or subject.get("event_type") not in ENTRY_TYPES:
            return
        side = "BUY" if subject.get("kind") == "OPTION" else (item.get("payload") or {}).get("side") or (idea or {}).get("side")
        issue = levels_issue(side, subject.get("entry"), subject.get("stop"), subject.get("targets"))
        if issue:
            item["blocked_by"] = [*(item.get("blocked_by") or []), "INVALID_LEVELS"]
            item["levels_issue"] = issue

    ctx.annotate_gate = annotate_gate
    ctx.approval_decision = approval_decision
