"""HTTP surface for stock / option ideas, the approval inbox and TEST / HISTORICAL REPLAY."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from market_observability.step_timing import SERVER_TIMING, StepTimer
from pydantic import BaseModel, Field


from orchestrator import clock as clk
from orchestrator import stage_timing
from orchestrator import test_mode
from orchestrator.candles import Candle
from orchestrator.http_perf import etag_matches, json_body, json_off_loop
from orchestrator.ideas import idea_status as idea_status_mod
from orchestrator.ideas import monitor_shared
from orchestrator.ideas import positional_flags
from orchestrator.ideas.params import load_params
from orchestrator.ideas.service import IdeasService
from orchestrator.ideas.ranking import idea_segment, top_view
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.store import CARRY_ENDED, LATEST_SESSION, IdeaStore, ended_in_session
from orchestrator.inbox import ALERT_ONLY, HELD_BACKTEST, INFO_ONLY, SEGMENTS, trade_event_text
from orchestrator.option_charts import chart_projection

# T-915: reports live in the one configured home (writable data volume in Docker), the same one the writers use
# T-262: concurrent GET /monitor calls share one computation, and a finished body is reused for this long. A technical
# cache window (no trading value): the dashboard polls every monitoring.poll_seconds (15 s), so this only coalesces
# bursts (several tabs and views polling together). Any write through this router ends the window at once.
# T-1267 (21 Oct session: 1,207 of 1,526 slow builds were separate full-view rebuilds of the same state): 2 -> 5 s, and
# the full, desk and alerts views of one (mode, segment) share ONE build; only the rendering differs per view.
GET_QUOTE_WAIT_S = 0.8   # T-1296: a GET never waits longer than this for option quotes
MONITOR_REUSE_SECONDS = 5.0
MONITOR_VIEWS = "^(desk|alerts)$"
# T-570 (desk polling load): a GET /monitor that names the last body's ETag (If-None-Match) is answered 304 at once,
# with no SQLite read, no Tracker read and no annotation, while (1) no change hint was published on the T-586 bus,
# (2) no write went through this router, (3) the last body held no open or closing position (prices move without a
# change hint) and (4) that body is younger than this window. Technical cache window (no trading value): what changes
# without a hint (a new Tracker position, a clock-driven gate check, a fresher option quote) shows at most this late;
# every committed idea / inbox / link / alert write is announced on the bus and ends the window at once.
MONITOR_IDLE_REVALIDATE_SECONDS = 30.0
# T-1380: the one-writer snapshot (orchestrator/ideas/desk_snapshot.py) serves every GET from the current build; these
# windows are its bounds. With an open position a snapshot is current for the price window (None: monitoring.poll_seconds,
# the screens' own poll cadence) and rebuilt just before it ends while a screen is open; quote ages are served as of now.
MONITOR_PRICE_REFRESH_SECONDS: float | None = None
# T-602: GET /monitor?view=desk leaves each entry card's evidence out of the queue rows (0.63 -> ~0.23 MB on the
# 9 Oct-sized fixture); GET /api/orchestrator/inbox/{event_id} returns it when the case file opens. Row-level fields
# (status, payload, risk_gate verdict / checks / reasons, approval, liquidity, blocked_by, reward:risk, contract state,
# already_approved) stay on the row because the lists, chips, CHASE flag and sounds read them.
DESK_DETAIL_KEYS = ("sizing", "risk_day", "time_facts", "stop_check", "exposure", "guardrails", "message", "history",
                    "backtest")
DISCLAIMER = ("Decision support only — not investment advice. Ideas are rule-based observations and require "
              "approval before any notification is forwarded. No orders are placed.")

# T-566 (9 Oct session: /monitor p50 5.8 s, /inbox p50 4.3 s, 1.6 MB bodies). Only rows the desk can act on get the
# full gate / liquidity / backtest annotation; a lapsed or decided row gets a light shape (its stored fields, the
# rule limits stamped by the gate, no backtest). Lists carry a backtest summary; the full block is on
# GET /api/orchestrator/inbox/{event_id} and on /inbox?view=full. Technical cache windows only (no trading value):
# a light row's annotation depends on nothing but the row and risk.yaml; card facts and the sizing block are
# information only (D-006) and already read 30 s-cached Tracker positions.
FULL_STATUSES = frozenset({"PENDING_APPROVAL", HELD_BACKTEST})
# T-1731 (lead decision, option C of docs/designs/T-1722-held-card-lapse.md): a held card past the pending card's
# approval window (monitor.held_window_passed, computed at read / approve time) carries the plain reason under this
# key; it keeps HELD_BACKTEST but is no longer approvable and lists in the light shape, like a lapsed row.
HELD_WINDOW = "held_window_passed"


SESSION_PATTERN = rf"^(\d{{4}}-\d{{2}}-\d{{2}}|{LATEST_SESSION})$"   # T-1723: /ideas?session= is a date or `latest`


def _session_arg(session: str | None) -> str | None:
    """T-1723: the /ideas session argument as the store reads it (a real YYYY-MM-DD date or ``latest``)."""
    if session is None or session == LATEST_SESSION:
        return session
    try:
        return date.fromisoformat(session).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "session must be a date (YYYY-MM-DD) or latest") from exc


def actionable_row(item: dict) -> bool:
    """A row the desk can act on: pending, or held and still inside the pending card's window (T-1731)."""
    return item.get("status") in FULL_STATUSES and not item.get(HELD_WINDOW)


# T-1731: what the inbox list keeps of an out-of-window held row's stored hold record (the plain reason and its code);
# the figures, run and version stamps (~0.9 KB a row, 144 rows on Sat 24 Oct) stay on GET /api/orchestrator/inbox/{id}
HOLD_COMPACT_KEYS = ("gate", "status", "mode", "code", "reason")


def compact_hold(item: dict) -> dict:
    """The list form of payload.backtest_hold (in place), like list_row's compact backtest_gate record."""
    pay = item.get("payload")
    if isinstance(pay, dict) and isinstance(pay.get("backtest_hold"), dict):
        record = pay["backtest_hold"]
        item["payload"] = {**pay, "backtest_hold": {**{k: record[k] for k in HOLD_COMPACT_KEYS if k in record},
                                                    "view": "compact"}}
    return item
ANNOTATE_CONCURRENCY = 8
LIGHT_CACHE_SECONDS = 300.0
# T-1680: an unchanged live idea list (same store version, date and instrument list) is reused at most this long;
# technical bound only (the version key decides), so a forgotten input can never keep a body longer than this
IDEAS_LIST_CACHE_SECONDS = 300.0
FACTS_CACHE_SECONDS = 15.0
LIGHT_RULE_CHECKS = ("last_entry_time", "premium_chase")   # desk-model rulesFromItems reads these (T-874: no opening_window)
_STATS_KEYS = ("n", "t1_rate", "expectancy_rupees", "total_rupees", "worst_trade_rupees", "worst_day_rupees",
               "max_drawdown_rupees", "avg_time_to_t1_minutes", "from", "to", "sessions")
_BACKTEST_GATE_KEYS = ("schema", "verdict", "code", "reason", "mode", "routing", "layer", "thresholds", "session",
                       "event_type", "n", "expectancy", "ci_level", "ci_low", "ci_high", "stressed_expectancy", "max_dd",
                       "t1_rate")
DETAIL_CACHE_SECONDS = FACTS_CACHE_SECONDS   # T-602: the case-file read reuses the card-facts window (technical)


def _stats(block, keys=_STATS_KEYS) -> dict | None:
    return {k: block[k] for k in keys if k in block} if isinstance(block, dict) else None


def backtest_summary(block) -> Any:
    """T-566: the list form of an idea's backtest block (9.3 KB -> under 1 KB). It keeps the top-level fields and the
    shown layer only (`primary`, else the first): its symbol development figures and the universe development n /
    T1 rate / expectancy, which is what the desk case file and the coach read. `summary` names n, expectancy and the
    evidence class of that layer. The other layers, holdout figures and per-stat baselines are on the detail read
    (GET /api/orchestrator/inbox/{event_id}, /inbox?view=full)."""
    if not isinstance(block, dict) or block.get("view") == "summary":
        return block
    layers = block.get("layers") if isinstance(block.get("layers"), dict) else {}
    out = {k: v for k, v in block.items() if k != "layers"}
    key = block.get("primary") or next(iter(layers), None)
    shown = layers.get(key) if key else None
    out["layers"] = {}
    if isinstance(shown, dict):
        out["layers"][key] = {"layer": shown.get("layer"), "interval": shown.get("interval"),
                              "symbol": {"development": _stats((shown.get("symbol") or {}).get("development"))},
                              "universe": {"development": _stats((shown.get("universe") or {}).get("development"),
                                                                 ("n", "t1_rate", "expectancy_rupees",
                                                                  "worst_trade_rupees"))}}
    dev = ((shown or {}).get("symbol") or {}).get("development") if isinstance(shown, dict) else None
    dev = dev if isinstance(dev, dict) else {}
    n, exp = dev.get("n") or 0, dev.get("expectancy_rupees")
    min_n = (dev.get("baseline") or {}).get("min_n") if isinstance(dev.get("baseline"), dict) else None
    klass = ("NONE" if not n else "NEGATIVE" if isinstance(exp, (int, float)) and exp < 0
             else "INSUFFICIENT" if not isinstance(exp, (int, float)) or (min_n and n < min_n) else "NOT_NEGATIVE")
    out["summary"] = {"layer": key, "n": n, "expectancy_rupees": exp, "min_n": min_n, "class": klass,
                      "layers_total": len(layers)}
    out["view"] = "summary"
    return out


def light_payload(payload) -> Any:
    """T-566: a list row's payload with its stored backtest-gate record compacted to what the cards show (verdict,
    code, reason, mode, routing, layer, thresholds and the headline figures); the full record (reasons list, regime,
    cache keys) stays in the store and on the detail read. Every other payload field is unchanged."""
    if (not isinstance(payload, dict) or not isinstance(payload.get("backtest_gate"), dict)
            or payload["backtest_gate"].get("view") == "compact"):
        return payload
    gate = payload["backtest_gate"]
    return {**payload, "backtest_gate": {**{k: gate[k] for k in _BACKTEST_GATE_KEYS if k in gate}, "view": "compact"}}


def _list_check(check):
    """A gate check in a list: a PASS / N/A check without a basis label drops its reason text (the desk shows the
    reasons of FAIL / UNAVAILABLE checks and the label of a previous-day PASS); the detail read has every reason."""
    if (not isinstance(check, dict) or check.get("status") in ("FAIL", "UNAVAILABLE") or check.get("basis")
            or "reason" not in check):
        return check
    return {k: v for k, v in check.items() if k != "reason"}


# The desk's own row kind (desk-format.js queueKind + LIFECYCLE_RE, kept in step): the desk history lane lists decided
# rows of kind "entry" outside the PERSONAL_TRADE / TRADE categories, and its case file shows their notification text.
_DESK_LIFECYCLE_RE = re.compile(r"(TARGET(?:_\d+)?_HIT|STOP_HIT|TRAILING|TRAIL_|EXPIRED|INVALID|STOP_MOVED|STOP_TRAIL)")


def desk_lists_message(item: dict) -> bool:
    """T-566: True when a decided row is one the desk lists with its message (see _DESK_LIFECYCLE_RE)."""
    if item.get("category") in ("PERSONAL_TRADE", "TRADE"):
        return False
    event_type = str((item.get("payload") or {}).get("event_type") or "")
    if item.get("category") in ("INDEX_PLAN", "WATCHLIST") or event_type == "WATCHLIST":
        return False
    return not _DESK_LIFECYCLE_RE.search(event_type)


def list_row(item: dict, actionable: bool = True, keep_message: bool = True) -> dict:
    """T-566: the list form of an annotated row (in place). The backtest block becomes its summary, the stored
    backtest-gate record its compact form and PASS checks lose their reason text. A row that is not actionable also
    leaves out its status-change log (`history`) and, when `keep_message` is False (a notice the desk never lists),
    its notification text; both are on GET /api/orchestrator/inbox/{event_id}."""
    if isinstance(item.get("backtest"), dict):
        item["backtest"] = backtest_summary(item["backtest"])
    item["payload"] = light_payload(item.get("payload"))
    gate = item.get("risk_gate")
    if isinstance(gate, dict) and isinstance(gate.get("checks"), list):
        item["risk_gate"] = {**gate, "checks": [_list_check(c) for c in gate["checks"]]}
    if not actionable:
        item.pop("history", None)
        if not keep_message:
            item.pop("message", None)
        pay = item.get("payload")
        if isinstance(pay, dict) and isinstance(pay.get("backtest_gate"), dict):   # no card shows it on a decided row
            record = pay["backtest_gate"]
            kept = {k: record[k] for k in ("verdict", "code", "mode", "routing") if k in record}
            item["payload"] = {**pay, "backtest_gate": {**kept, "view": "compact"}}
    return item


# T-1723 (live Sat 24 Oct: /inbox?limit=200 379 KB, the Desk history lane and the Charts Finished lane read a small part
# of it): GET /inbox?view=history keeps only the fields those readers use (desk-rows endedRows / decidedEntriesToday,
# desk-model levelsOfItem / lifecycleSteps / caseSteps step 5, desk-view ticketOf premiumFacts, desk-format queueKind /
# itemTimeIso, rulesFromItems, desk-ai subjectOf, context-panel; every reader listed in the T-1723 board row), plus the
# honest-data labels (source, test, provenance). True keeps the value as it is, a dict projects an object, a one-item
# list projects each element of a list. Everything else stays on the list (no view) and on GET /inbox/{event_id}.
_LEVELS = ("stop", "targets", "level", "spot", "reasons", "horizon", "reason", "old_stop", "previous_stop", "flash_stop",
           "new_stop", "flash_leg_return_pct", "trend_level", "new_target", "ema50")
HISTORY_VIEW: dict = {
    **{k: True for k in ("event_id", "status", "category", "decided_at", "event_at", "received_at", "decision_note",
                         "segment", "title", "symbol", "message", "reward_risk", "rr_used", "lot_size", "contract",
                         "tradingsymbol", "side", "underlying", "idea_id", "decision_id", "family", "source", "test",
                         "provenance")},
    "paper_only": {k: True for k in ("label", "reason")},   # T-2018
    "liquidity": {k: True for k in ("ask", "ltp", "bid", "as_of", "lot_size")},
    "quote_display": {k: True for k in ("state", "ltp", "ask", "bid", "as_of", "reason")},
    "risk_gate": {"checks": [{k: True for k in ("name", "limit", "status")}]},
    "payload": {**{k: True for k in ("idea_id", "event_type", "contract", "price", "message", "side", "kind", "position",
                                     "symbol", "family", "horizon", "decision_id")},
                "detail": {k: True for k in _LEVELS},
                "backtest_gate": {"family": True}},
}
# T-1964 (live 28 Oct: 461 of the 857 daily GET /inbox reads came from a Python service, p95 1.17 s): the jobs loop's
# session recorder (replay_lab/tools/live_session_recorder.py, one read a minute) logs each new row's identity and
# delivery lag only, yet read the default list, which annotates every pending card (gate, quotes, backtest, card facts).
# view=events is the stored rows' identity fields with the lapse projection and no annotation: nothing a gate reads.
EVENTS_VIEW: dict = {k: True for k in ("event_id", "status", "category", "symbol", "title", "event_at", "received_at",
                                       "source", "segment", "provenance", "test")}


def project(value: Any, spec: Any) -> Any:
    """``value`` cut to ``spec`` (HISTORY_VIEW's form); a value whose type does not match its spec is kept as it is."""
    if spec is True:
        return value
    if isinstance(spec, list):
        return [project(v, spec[0]) for v in value] if isinstance(value, list) else value
    if isinstance(value, dict):
        return {k: project(value[k], sub) for k, sub in spec.items() if k in value}
    return value


# T-566 (review 17 Oct: view=desk still 0.43 MB with 61 entry + 39 watch rows, live copy of 16 Oct): fields of a queue row
# that no reader of view=desk uses (desk-model / desk-view / desk-format / desk-v2 / alerts-fx / desk-live-prices; pinned
# by test_t566_monitor_desk_diet). They are copies or inputs of what the desk does show: the level-calculation inputs and
# the evidence copy of entry / stop / targets / lot (the card shows payload.price and detail.stop / targets), the
# approval texts `override` / `why` (the desk words its own approval line and reads only `state` and `never`), the
# gate's config stamp and its lists of failed / unavailable check names (the desk reads every check itself) and each
# check's `passed` flag (its `status` says the same), and the event check's coverage table, its unavailable / notes
# lists and checklist copy (the case file shows its `flag` / `state` / `detail` line). Everything stays on GET /api/orchestrator/inbox/{event_id} and on
# the default /monitor body.
DESK_LIST_TRIM = {"payload.detail": ("level_inputs", "evidence", "short_rule"),
                  "approval": ("override", "why"),
                  "risk_gate": ("config_source", "hard_failures", "unavailable", "hard_unavailable"),
                  "risk_gate.checks": ("passed",),
                  "event_check": ("coverage", "unavailable", "notes", "checklist_item")}


def _without(block, keys) -> Any:
    return {k: v for k, v in block.items() if k not in keys} if isinstance(block, dict) else block


def desk_trim(item: dict) -> dict:
    """T-566: a queue row without DESK_LIST_TRIM (a copy; the computed body is shared with the default view)."""
    out = dict(item)
    pay = out.get("payload")
    if isinstance(pay, dict) and isinstance(pay.get("detail"), dict):
        out["payload"] = {**pay, "detail": _without(pay["detail"], DESK_LIST_TRIM["payload.detail"])}
    if isinstance(out.get("approval"), dict):
        out["approval"] = _without(out["approval"], DESK_LIST_TRIM["approval"])
    gate = out.get("risk_gate")
    if isinstance(gate, dict):
        gate = _without(gate, DESK_LIST_TRIM["risk_gate"])
        if isinstance(gate.get("checks"), list):
            gate["checks"] = [_without(c, DESK_LIST_TRIM["risk_gate.checks"]) for c in gate["checks"]]
        out["risk_gate"] = gate
    if isinstance(out.get("event_check"), dict):
        out["event_check"] = _without(out["event_check"], DESK_LIST_TRIM["event_check"])
    return out


def desk_row(item: dict) -> dict:
    """T-602: the /monitor?view=desk form of an entry card: DESK_DETAIL_KEYS left out (on the detail read).
    T-566: and DESK_LIST_TRIM, which no desk reader uses. T-1359: plus the compact plain-language block (`plain`,
    plain_facts.compact), computed from the full row before the trim, on the gate's own thresholds. T-1586: an entry
    card's status word and reason (idea_status.for_list); its three facts are on the detail read."""
    from orchestrator.ideas import monitor as _plain_mon, plain_facts
    out = desk_trim({k: v for k, v in item.items() if k not in DESK_DETAIL_KEYS})
    cfg = _ANNOT_CONFIG.get("value")
    plain = plain_facts.list_form(item, plain_facts.limits(cfg[0][0], cfg[1]) if cfg else None, _plain_mon.clock())
    if plain is not None:
        out["plain"] = plain
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    gate = (cfg[0][0].get("idea_gate") if cfg and isinstance(cfg[0][0].get("idea_gate"), dict) else None) or {}
    if pay.get("event_type") in set(gate.get("entry_events") or []):   # T-1586: the card's word and its reason
        out["idea_status"] = idea_status_mod.for_list(pay.get("backtest_gate"))
    return out


# T-1563 (data-architecture review 24 Oct: view=desk 719 KB, of which ~440 KB was the held cards' backtest records; 125
# held cards of 3 families each carried a 2.4 KB backtest_gate and a 0.9 KB backtest_hold): in view=desk a held card keeps
# only the backtest fields a Desk reader uses (desk-model.js backtestHoldLine, ideaRow's held approval, the case file's
# "Backtest gate" line and the family name), and the values its family's held cards share are sent ONCE in the body's
# `backtest_families` map. The card names its family in payload.backtest_family; desk-model.js joinBacktestFamilies puts
# the card back together ({...family part, ...card part}, exact for these keys). The full records (reasons, regime,
# older-version figures, cache keys) stay on GET /api/orchestrator/inbox/{event_id}, which the case file reads on open
# (T-602), and on the default /monitor body.
DESK_HELD_BACKTEST_KEYS = {
    "backtest_gate": ("verdict", "code", "reason", "mode", "routing", "family", "cell", "view"),
    # T-1357 contract: the held card carries its compact figures (payload.backtest_hold.figures)
    "backtest_hold": ("family", "code", "reason", "status", "gate", "mode", "figures", "n", "t1_rate",
                      "break_even_rate", "expectancy_after_costs", "stressed", "as_of"),
}


# T-1578: the approval line of a HELD_BACKTEST card (approval_decision). Plain words first, then the hold's own figures
# (payload.backtest_hold, backtest_gate.hold_record); a missing figure is left out, never invented.
HELD_PREFIX = "Held by the backtest gate"


def held_override_reason(hold: dict) -> str:
    from orchestrator.ideas.backtest_gate import NEGATIVE_EXPECTANCY_HOLD, finite
    figures = hold.get("figures") if isinstance(hold.get("figures"), dict) else {}
    why = hold.get("reason") or hold.get("code") or "no reason recorded"
    if hold.get("code") != NEGATIVE_EXPECTANCY_HOLD:
        return f"{HELD_PREFIX}: {why} (approve only with a written reason)"
    ex, st = finite(figures.get("expectancy")), finite(figures.get("stressed_expectancy"))
    t1, be = finite(figures.get("t1_rate")), finite(figures.get("break_even_t1_rate"))
    parts = [f"expectancy {ex:,.0f} rupees per lot after costs" if ex is not None else None,
             f"stressed {st:,.0f}" if st is not None else None,
             f"n {figures['n']}" if figures.get("n") is not None else None,
             f"T1 {t1:.0%} vs break-even {be:.0%}" if t1 is not None and be is not None else None,
             f"as of {str(figures['as_of'])[:10]}" if figures.get("as_of") else None]
    detail = ", ".join(p for p in parts if p) or why
    older = (hold.get("older_version") or {}).get("label") if isinstance(hold.get("older_version"), dict) else None
    return (f"{HELD_PREFIX}: the backtest loses money after costs ({detail}"
            + (f"; {older}" if older else "") + "); approve only with a written reason")


def _family_of(payload: dict) -> str | None:
    for part in ("backtest_hold", "backtest_gate"):
        block = payload.get(part)
        if isinstance(block, dict) and isinstance(block.get("family"), str) and block["family"]:
            return block["family"]
    return payload.get("family") if isinstance(payload.get("family"), str) and payload.get("family") else None


def _shared(blocks: list[dict]) -> dict:
    """The values every block has equal; for a key whose value is a mapping in every block, the shared part of those
    mappings one level down (a card then keeps only its own sub-keys). Exactly what desk-model.js joinBacktestFamilies
    undoes: {...family, ...card}, and for a mapping on both sides {...family[k], ...card[k]}."""
    first, out = blocks[0], {}
    for k, v in first.items():
        if not all(k in b for b in blocks[1:]):
            continue
        if all(b[k] == v for b in blocks[1:]):
            out[k] = v
        elif all(isinstance(b[k], dict) for b in blocks):
            part = {sk: sv for sk, sv in v.items() if all(sk in b[k] and b[k][sk] == sv for b in blocks[1:])}
            if part:
                out[k] = part
    return out


def _residue(block: dict, shared: dict) -> dict:
    out = {}
    for k, v in block.items():
        if k not in shared:
            out[k] = v
        elif shared[k] != v and isinstance(v, dict) and isinstance(shared[k], dict):
            out[k] = {sk: sv for sk, sv in v.items() if sk not in shared[k]}
    return out


def backtest_families(rows: list) -> tuple[list, dict]:
    """T-1563: the held lane of view=desk with each card's backtest records cut to DESK_HELD_BACKTEST_KEYS and the
    values shared by all held cards of one family (two or more cards) moved into one map entry. Returns (rows,
    families); a card with no family, or alone in its family, keeps its cut records whole. Pure: the input rows are not
    changed."""
    cut, groups = [], {}
    for row in rows:
        pay = row.get("payload") if isinstance(row, dict) else None
        if not isinstance(pay, dict) or not any(isinstance(pay.get(p), dict) for p in DESK_HELD_BACKTEST_KEYS):
            cut.append(row)
            continue
        pay = dict(pay)
        for part, keys in DESK_HELD_BACKTEST_KEYS.items():
            if isinstance(pay.get(part), dict):
                pay[part] = {k: pay[part][k] for k in keys if k in pay[part]}
        family = _family_of(pay)
        out = {**row, "payload": pay}
        cut.append(out)
        if family:
            groups.setdefault(family, []).append(out)
    families: dict[str, dict] = {}
    for family, members in groups.items():
        if len(members) < 2:
            continue
        entry = {}
        for part in DESK_HELD_BACKTEST_KEYS:
            blocks = [m["payload"].get(part) for m in members]
            if not all(isinstance(b, dict) for b in blocks):
                continue
            shared = _shared(blocks)
            if shared:
                entry[part] = shared
                for m in members:
                    m["payload"][part] = _residue(m["payload"][part], shared)
        for m in members:
            m["payload"]["backtest_family"] = family
        families[family] = entry
    return cut, families


def desk_view(result: dict) -> dict:
    """T-602: the /monitor body for view=desk. The entry-card lists (items, blocked, held) leave out their evidence
    (DESK_DETAIL_KEYS); T-566: those and the watch rows also leave out DESK_LIST_TRIM. Positions, waiting links, alerts
    and counts are the default body's, so a field the desk reads elsewhere is kept. T-1563: the held cards' backtest
    records are cut and shared per family (backtest_families above)."""
    queue = dict(result.get("queue") or {})
    # T-1348: hard_to_exit = the thin-only cards (footer); T-1356: notices = the APPROACHING cards (Waiting for entry)
    for lane in ("items", "blocked", "hard_to_exit", "held", "notices"):
        queue[lane] = [desk_row(i) for i in queue.get(lane) or []]
    queue["held"], families = backtest_families(queue["held"])
    if isinstance(queue.get("watch"), list):
        queue["watch"] = [desk_trim(i) for i in queue["watch"]]
    return {**result, "queue": queue, "view": "desk", "backtest_families": families,
            "detail": {"path": "/api/orchestrator/inbox/{event_id}", "omitted": list(DESK_DETAIL_KEYS),
                       "lanes": ["queue.items", "queue.blocked", "queue.hard_to_exit", "queue.held", "queue.notices"],
                       "trimmed": [f"{where}.{k}" for where, keys in DESK_LIST_TRIM.items() for k in keys],
                       "trimmed_lanes": ["queue.items", "queue.blocked", "queue.hard_to_exit", "queue.held",
                                         "queue.notices", "queue.watch"],
                       "backtest_families": {"lane": "queue.held", "ref": "payload.backtest_family",
                                             "kept": {p: list(k) for p, k in DESK_HELD_BACKTEST_KEYS.items()}}}}


# T-1269 contract: view=alerts carries, under the FULL body's own key names, only the fields the app shell's global
# alerts read (mia/web/components/alerts-global/model.js evaluate / criticalAlertKeys / bannerItems, useGlobalAlerts.js,
# through the Desk's alerts-fx.js classify / plan / newIdeaIds / newIdeaSound), so the shell runs the same rules on it.
ALERTS_VIEW_ALERT_KEYS = ("event_id", "alert_key", "event_type", "tier", "category", "event_at", "position_id",
                          "idea_id", "name", "tradingsymbol", "symbol", "title",
                          "service")   # T-2126: a watchdog service alert's compact block (alerts/ops_facts.VIEW_KEYS)
ALERTS_VIEW_DERIVED_KEYS = ("alert_key", "kind", "event_type", "position_id", "title", "tradingsymbol")
ALERTS_VIEW_DERIVED_DETAIL = ("quote_age_seconds", "level")
# position_id / key / name / tradingsymbol / link.idea_id: alert to position match; current_stop / stop / ltp: the banner
# line; closing / quote_stale / quote_age_seconds / avg_price / side / targets: alerts-fx's fallback checks, which run
# only when alerts_derived is not a list (the alert service unreadable)
ALERTS_VIEW_ACTIVE_KEYS = ("position_id", "key", "name", "tradingsymbol", "current_stop", "stop", "ltp", "closing",
                           "quote_stale", "quote_age_seconds", "avg_price", "side", "targets")
TRAIL_EVENT_TYPES = ("STOP_TRAILED", "TRAIL_MOVED", "STOP_TO_COST")   # alerts-fx trailHistory (T-1115 banner detail)
TRAIL_EVENT_KEYS = ("event_type", "type", "kind", "event_at", "at", "created_at")
TRAIL_STOP_KEYS = ("previous_stop", "old_stop", "from", "new_stop", "current_stop", "stop", "to")
# T-2111: desk_action / ready_alert_key: the shell chimes only a TAKE row whose READY_TO_TAKE alert the server raised
ALERTS_VIEW_QUEUE_KEYS = ("event_id", "status", "test", "category", "event_type", "tradingsymbol", "side", "symbol",
                          "desk_action", "ready_alert_key")
ALERTS_VIEW_PAYLOAD_KEYS = ("event_type", "option_type", "side", "underlying", "symbol")
ALERTS_VIEW_CONTRACT_KEYS = ("tradingsymbol", "option_type", "underlying")


def _pick(row, keys) -> dict:
    return {k: row[k] for k in keys if k in row} if isinstance(row, dict) else {}


def _trail_event(event: dict) -> dict | None:
    kind = str(event.get("event_type") or event.get("type") or event.get("kind") or "").upper()
    if kind not in TRAIL_EVENT_TYPES:
        return None
    out = {**_pick(event, TRAIL_EVENT_KEYS), **_pick(event, TRAIL_STOP_KEYS)}
    for nested in ("detail", "payload"):
        if isinstance(event.get(nested), dict):
            out[nested] = _pick(event[nested], TRAIL_STOP_KEYS)
    return out


def _alerts_active_row(row: dict) -> dict:
    out = _pick(row, ALERTS_VIEW_ACTIVE_KEYS)
    link = row.get("link")
    out["link"] = {"idea_id": link.get("idea_id")} if isinstance(link, dict) else None
    trail = [t for t in (_trail_event(e) for e in row.get("alerts") or [] if isinstance(e, dict)) if t]
    if trail:
        out["alerts"] = trail
    return out


def _alerts_queue_row(item: dict) -> dict:
    out = _pick(item, ALERTS_VIEW_QUEUE_KEYS)
    pay = item.get("payload")
    if isinstance(pay, dict):
        out["payload"] = _pick(pay, ALERTS_VIEW_PAYLOAD_KEYS)
        if isinstance(pay.get("contract"), dict):
            out["payload"]["contract"] = _pick(pay["contract"], ALERTS_VIEW_CONTRACT_KEYS)
    if isinstance(item.get("contract"), dict):
        out["contract"] = _pick(item["contract"], ALERTS_VIEW_CONTRACT_KEYS)
    for block in ("risk_gate", "liquidity"):
        if isinstance(item.get(block), dict):
            out[block] = {"verdict": item[block].get("verdict")}
    return out


def _derived_row(row: dict) -> dict:
    out = _pick(row, ALERTS_VIEW_DERIVED_KEYS)
    if isinstance(row.get("detail"), dict):
        out["detail"] = _pick(row["detail"], ALERTS_VIEW_DERIVED_DETAIL)
    return out


def alerts_view(result: dict) -> dict:
    """T-1267 / T-1269: the /monitor body for view=alerts, the app shell's global alerts poll on every page but the
    Dashboard (which keeps the full read under its own query key). Same key names as the full body, rows trimmed to
    the fields the shell reads (ALERTS_VIEW_* above): `alerts` and `alerts_derived` (null stays null: the alert service
    was unreadable), `active` (null stays null: Tracker unreadable), `queue.items`, `alerts_policy` and
    `alert_stats.flood`. Prices, P&L, closed_today, the other queue lanes and card evidence are left out, so its ETag
    changes only when one of these does (an open leg's ltp does change it). Same build."""
    queue = result.get("queue") or {}
    derived = result.get("alerts_derived")
    active = result.get("active")
    stats = result.get("alert_stats")
    return {"mode": result.get("mode"), "as_of": result.get("as_of"), "view": "alerts",
            "alerts": [_pick(a, ALERTS_VIEW_ALERT_KEYS) for a in result.get("alerts") or [] if isinstance(a, dict)],
            "alerts_derived": [_derived_row(d) for d in derived if isinstance(d, dict)]
            if isinstance(derived, list) else derived,
            "active": [_alerts_active_row(r) for r in active if isinstance(r, dict)] if isinstance(active, list) else active,
            "queue": {"items": [_alerts_queue_row(i) for i in queue.get("items") or [] if isinstance(i, dict)]},
            "alerts_policy": result.get("alerts_policy") or {},
            "alert_stats": {"flood": bool(stats.get("flood")) if isinstance(stats, dict) else False}}


def shape_monitor(result: dict, view: str | None) -> dict:
    """T-1380: one view of a /monitor build as the JSON-able dict FastAPI would encode (jsonable_encoder)."""
    shaped = desk_view(result) if view == "desk" else alerts_view(result) if view == "alerts" else result
    if view == "alerts":
        return jsonable_encoder(shaped)
    return monitor_shared.share(   # T-2128 / T-2131: market-wide facts once per body (on the encoded copy)
        jsonable_encoder(shaped))


def encode_monitor(encoded: dict, view: str | None) -> tuple[bytes, str]:
    """A shaped view rendered exactly as JSONResponse renders it, and its ETag (hash of the body without the top-level
    `as_of`, the read instant)."""
    body = JSONResponse(encoded).body
    stamp = json.dumps({"as_of": encoded.get("as_of")}, separators=(",", ":"))[1:-1].encode()
    digest = hashlib.blake2b(body.replace(stamp, b"", 1), digest_size=12).hexdigest()
    return body, f'"{view or "full"}-{digest}"'


def render_monitor(result: dict, view: str | None) -> tuple[bytes, str, bool]:
    """One view of a /monitor build rendered as FastAPI renders a returned dict, its ETag and whether the build is
    idle. Runs in a worker thread."""
    body, etag = encode_monitor(shape_monitor(result, view), view)
    return body, etag, _monitor_idle(result)


def _monitor_idle(result: dict) -> bool:
    """T-570: True when a /monitor body holds no open or closing position (Tracker read, prices move without a hint)."""
    active = result.get("active")
    return isinstance(active, list) and not active


class _TTLCache:
    """A small time-bounded memo (technical, per process). Expired entries are dropped when the cache grows."""

    def __init__(self, seconds: float, max_entries: int = 4000) -> None:
        self.seconds, self.max_entries, self.data = seconds, max_entries, {}

    def get(self, key):
        hit = self.data.get(key)
        if hit is None or time.monotonic() - hit[0] > self.seconds:
            return None
        return hit[1]

    def put(self, key, value) -> None:
        now = time.monotonic()
        if len(self.data) >= self.max_entries:
            self.data = {k: v for k, v in self.data.items() if now - v[0] <= self.seconds}
            if len(self.data) >= self.max_entries:
                self.data.clear()
        self.data[key] = (now, value)


class Decision(BaseModel):
    note: str = Field(default="", max_length=500)
    # T-198: approving an idea the risk gate BLOCKs (idea_gate.mode: enforce) needs a written reason.
    override_reason: str = Field(default="", max_length=500)


class LinkEnter(BaseModel):
    # T-437 (02 FT-52): optional in the model so the live-only mode check answers first (409 for replay); a live
    # request without a position is refused with 422 inside the handler.
    position_id: str | None = Field(default=None, min_length=1, max_length=64)
    note: str = Field(default="", max_length=300)


class LinkNote(BaseModel):
    note: str = Field(default="", max_length=300)


class LinkAttribution(BaseModel):
    state: Literal["UNCONFIRMED", "CONFIRMED_IDEA", "INDEPENDENT"]
    position_id: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=300)


class LinkAdopt(BaseModel):
    idea_id: str = Field(min_length=1, max_length=128)
    position_id: str = Field(min_length=1, max_length=64)
    override_reason: str = Field(default="", max_length=500)


class ProcessNote(BaseModel):
    """T-494: the user's process note for one idea (journal.add_process_entry checks the vocabulary and limits)."""
    followed_plan: bool | None = None
    rule_broken: str | None = Field(default=None, max_length=128)
    failure_code: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=500)
    mood: str | None = Field(default=None, max_length=32)


def _candles(bars: list[Bar], minutes: int, interval: str) -> list[Candle]:
    out = []
    for bar in bars:
        start = bar.ts.astimezone(timezone.utc)
        out.append(Candle(start, start + timedelta(minutes=minutes), bar.open, bar.high, bar.low, bar.close,
                          int(bar.volume), True, interval))
    return out



def chart_levels(idea: dict, use_contract: bool) -> dict:
    """Levels drawn on an idea chart, in the chart's own unit.

    Contract chart: the idea's premium levels (entry, stop at entry, trailing stop, targets).
    Underlying chart of an OPTION idea (T-545, user 9 Oct 2026: 'Underlying chart UNAVAILABLE: Service returned HTTP 500'):
    only underlying-price levels (underlying invalidation, underlying price at entry); premium levels are never drawn on a
    stock/index price axis. Equity idea: entry / stop / first target. A level that is not set yet (watch stage, no targets)
    is left out instead of raising IndexError."""
    events = idea.get("events") or []
    opened = (events[0].get("detail") or {}) if events else {}
    targets = list(idea.get("targets") or [])
    if idea.get("kind") == "OPTION" and not use_contract:
        levels = {}
        if idea.get("underlying_invalidation") is not None:
            levels["underlying_invalidation"] = idea["underlying_invalidation"]
        entry_px = (idea.get("evidence") or {}).get("underlying_price") or idea.get("underlying_price")
        if entry_px is not None:
            levels["underlying_at_entry"] = entry_px
        return levels
    initial_stop = opened.get("stop", idea.get("stop"))
    levels = {k: v for k, v in (("entry", idea.get("entry")), ("stop", initial_stop)) if v is not None}
    if idea.get("stop") is not None and idea.get("stop") != initial_stop:
        levels["trailing_stop" if use_contract else "current_stop"] = idea["stop"]
    if use_contract:
        levels.update({f"target_{n}": t for n, t in enumerate(targets, 1)})
    elif targets:
        levels["target"] = targets[0]
        first = (opened.get("targets") or [None])[0]
        if first is not None and first != targets[0]:
            levels["initial_target"] = first
    return levels

# T-866 (live 16 Oct: a /monitor rebuild took 0.7-4.7 s): per-request stage timings (orchestrator/stage_timing.py).
# Rows annotated concurrently add up, so "annotate.row.*" is summed over rows; a build over MONITOR_SLOW_SECONDS logs
# one monitor_build_slow line naming every stage. Nothing else changes.
MONITOR_SLOW_SECONDS = 1.0   # owner 20 Oct: warn only above the Desk target (T-1134: p95 under 1 s), not every refresh
ANNOT_CONFIG_TTL = 30.0      # seconds one read of the annotation config (risk/quote/gate/schedule/backtest inputs) serves
_ANNOT_CONFIG: dict = {"at": 0.0, "value": None}
_lap = stage_timing.lap
_STAGES = stage_timing._STAGES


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


# T-927: the event fields the desk's idea list readers use (desk-model.js, desk-v2.js, desk-review.js, desk-format.js,
# ideas-view.js: type, time, price, id; the opening event's detail stop, targets, reasons; an APPROACHING event's
# level / spot / distance_atr). Everything else of an event (later events' detail, notification texts, provenance
# stamps) stays available with events=full on the same list.
DESK_EVENT_KEYS = ("event_id", "type", "at", "price", "void_reason")
DESK_APPROACH_DETAIL = ("level", "spot", "distance_atr")
DESK_OPENING_DETAIL = ("stop", "targets", "reasons")


def desk_events(items: list[dict]) -> None:
    """Trim each idea's events to DESK_EVENT_KEYS (the first event keeps DESK_OPENING_DETAIL; APPROACHING events keep
    DESK_APPROACH_DETAIL). Used for GET /ideas?notified_only=true (the desk lists), in place."""
    for item in items:
        events = item.get("events")
        if not isinstance(events, list):
            continue
        out = []
        for index, event in enumerate(events):
            slim = {k: event[k] for k in DESK_EVENT_KEYS if k in event}
            detail = event.get("detail") if isinstance(event.get("detail"), dict) else {}
            if index == 0:
                slim["detail"] = {k: detail[k] for k in DESK_OPENING_DETAIL if k in detail}
                if str(event.get("type") or "").upper() == "APPROACHING":
                    slim["detail"].update({k: detail[k] for k in DESK_APPROACH_DETAIL if k in detail})
            elif str(event.get("type") or "").upper() == "APPROACHING":
                slim["detail"] = {k: detail[k] for k in DESK_APPROACH_DETAIL if k in detail}
            out.append(slim)
        item["events"] = out


def per_call_inputs() -> dict:
    """T-927: what every row of one annotate_gate call reads the same, read once per call (worker thread): the session
    schedule (market_schedule.load re-read the file two or three times per row), the backtest lookup's shared inputs
    (a stat of each data root per row) and costs.yaml (one YAML parse per entry card's sizing, on the event loop).
    A None value makes each row read that input itself, exactly as before."""
    from orchestrator import risk_budget
    from orchestrator.ideas import event_check, risk_gate
    try:
        from replay_lab.backtest import lookup as backtest_lookup
        backtest = backtest_lookup.shared_inputs()
    except Exception:  # noqa: BLE001 - each row then resolves (and reports) it itself, as before
        backtest = None
    schedule = risk_gate._schedule()
    try:   # the card facts' event files (event store config + downloads, calendar, NFO universe): once, not per card
        events = event_check.shared_inputs(schedule=schedule)
    except Exception:  # noqa: BLE001 - each card then reads (and reports) them itself, as before
        events = None
    return {"schedule": schedule, "backtest": backtest, "costs": risk_budget.load_costs(), "events": events}


def build_router(config, service: IdeasService, live: IdeaStore) -> APIRouter:
    # T-262: /monitor single-flight state. A write request through this router (approve, reject, link enter / skip /
    # unlink, events, levels, scans) starts a new generation before and after it runs, so a /monitor read that follows
    # a write never joins or reuses a body computed before that write finished.
    # T-1380: the snapshot compares this generation; a build that overlapped a write is never kept.
    monitor_writes = {"generation": 0, "active": 0}
    # T-602: the case-file detail read (GET /inbox/{event_id}) per live row, for DETAIL_CACHE_SECONDS, dropped early by
    # a change hint that names the row or its idea (or any position / unnamed change) and by any write here.
    detail_cache: dict[str, tuple[float, Any, bytes]] = {}
    detail_state = {"epoch": 0, "computes": 0}
    detail_lock = threading.Lock()
    # T-1316: the shared card annotation (annotate_gate): row key -> {at, generation, idea_id, fields} for
    # MONITOR_REUSE_SECONDS, the in-flight computations by row key, and counters (tests, diagnosis). Dropped with the
    # detail reads (a change hint naming the row or its idea, any position change, any write through this router).
    annot_memo: dict[tuple, dict] = {}
    annot_flights: dict[tuple, dict] = {}
    annot_state = {"hits": 0, "joins": 0, "computed": 0}

    def drop_details(event_ids=None, idea_ids=None) -> None:
        with detail_lock:
            detail_state["epoch"] += 1
            if event_ids is None and idea_ids is None:
                detail_cache.clear()
                annot_memo.clear()
                return
            for key in [k for k, v in detail_cache.items()
                        if k in (event_ids or ()) or (idea_ids and v[1] in idea_ids)]:
                detail_cache.pop(key, None)
            for key in [k for k, v in annot_memo.items()
                        if k[0] in (event_ids or ()) or (idea_ids and v["idea_id"] in idea_ids)]:
                annot_memo.pop(key, None)

    def on_change(body: dict) -> None:
        """T-586 change hint (writer thread): drop the detail reads it may have changed."""
        kind, ids = body.get("type"), set(body.get("ids") or ())
        if kind in ("alert_acked", "decision_recorded", "monitor_changed"):
            return                                  # none enters an inbox row's annotation (T-1380: our own push)
        if body.get("truncated") or not ids or kind in ("position_changed", "quote_freshness_changed"):
            drop_details()                          # sizing, risk day and exposure read your positions
        elif kind in ("inbox_changed", "alert_raised"):
            drop_details(event_ids=ids)
        elif kind in ("new_idea", "idea_state_changed"):
            drop_details(idea_ids=ids)
        else:
            drop_details()

    bus = getattr(live, "change_bus", None)
    if bus is not None and hasattr(bus, "add_listener"):
        bus.add_listener(on_change)

    def bus_seq() -> int | None:
        current = getattr(live, "change_bus", None)
        return getattr(current, "seq", None) if current is not None else None

    async def track_writes(request: Request):
        if request.method in ("GET", "HEAD", "OPTIONS") or request.url.path.startswith("/api/orchestrator/replay/"):
            yield   # reads, and TEST-mode replays (their own store, never the live monitor), leave the window alone
            return
        from orchestrator.ideas import monitor as _mon
        monitor_writes["active"] += 1
        monitor_writes["generation"] += 1   # T-1380: every monitor snapshot is old from here on
        drop_details()
        _mon.drop_feed_reads()   # T-1316: the alerts feed / statistics rows are read fresh after a write
        try:
            yield
        finally:
            monitor_writes["active"] -= 1
            monitor_writes["generation"] += 1
            drop_details()
            _mon.drop_feed_reads()

    router = APIRouter(dependencies=[Depends(track_writes)])

    def catalogue_snapshot() -> tuple:
        """T-229: the cached Kite instrument list (rows, loaded_at) or (None, None); never a Kite call."""
        market = getattr(service, "watch_market", None)
        snapshot = getattr(market, "snapshot", None)
        if snapshot is None:
            return None, None
        try:
            return snapshot()
        except Exception:
            return None, None

    if getattr(live, "catalogue_source", None) is None:
        live.catalogue_source = catalogue_snapshot

    def _underlying_token(name):
        """NSE instrument token for an underlying or index name from the cached catalogue (no Kite call); None if unknown."""
        rows, _ = catalogue_snapshot()
        for r in rows or []:
            if r.get("symbol") == name and r.get("exchange") == "NSE":
                return r.get("instrument_token")
        return None

    try:   # T-331: closed 5m bars for the early-exit warning come from the idea passes' own cache, never a fetch
        from orchestrator.ideas import early_exit
        early_exit.set_bars_source(early_exit.cache_bars_source(service.cache, _underlying_token))
    except Exception:  # noqa: BLE001 - without it the bar-based causes report "no bar source wired"
        pass

    def show_lapses(store: IdeaStore, items: list[dict], cfg: dict | None = None) -> set[str]:
        """T-442: a GET never writes. The lapse sweep runs in the background (api.lapse_sweeper, sweep_seconds); a live
        read shows each due item exactly as the sweep will store it (monitor.project_lapses), so an expired item is
        never shown approvable. A rule that cannot be read leaves rows as stored and is logged. Returns the ids."""
        if store is not live:
            return set()
        import logging
        from orchestrator.ideas import monitor
        try:
            return {event_id for event_id, _ in monitor.project_lapses(live, items, None, catalogue_snapshot()[0],
                                                                       cfg=cfg)}
        except monitor.MonitoringConfigError as exc:
            logging.getLogger(__name__).warning("inbox_lapse_projection_skipped reason=%s", exc)
            return set()

    LAPSE_FIELDS = ("status", "decided_at", "decision_note", "history")

    def due_lapses(store: IdeaStore) -> dict[str, dict]:
        """T-442: every pending queue row the sweep would lapse now (the sweep's own selection), projected, by event_id."""
        if store is not live:
            return {}
        from orchestrator.ideas import monitor
        try:
            cfg = monitor.load_monitoring()   # T-1515: one read serves the selection and the projection
        except monitor.MonitoringConfigError as exc:   # rows stay as stored, as the sweep would leave them
            import logging
            logging.getLogger(__name__).warning("inbox_lapse_projection_skipped reason=%s", exc)
            return {}
        rows = store.inbox.select(statuses=[monitor.PENDING], categories=cfg["queue_categories"], limit=100000,
                                  include_quarantined=True)
        due = show_lapses(store, rows, cfg)
        return {row["event_id"]: row for row in rows if row["event_id"] in due}

    def store_for(mode: str) -> IdeaStore:
        if mode == "live":
            return live
        # T-1851: the old shared TEST store (mode=replay) is retired; TEST rows come from a Test-a-day run
        # (GET /api/orchestrator/test-day/runs/{id}/desk), each run in its own sandbox database
        raise HTTPException(422, "mode must be live (TEST rows: /api/orchestrator/test-day/runs)")

    @router.get("/api/orchestrator/test-mode")
    async def test_mode_status():
        return test_mode.status()

    @router.get("/api/orchestrator/ideas/top")
    def top(n: int = Query(default=5, ge=1, le=20)):   # T-250 V2: sync def = Starlette threadpool, not the event loop
        scan = live.latest_scan()
        view = top_view(scan, live.ideas(limit=300), n)
        return {"mode": "LIVE", "as_of": view["as_of"], "buy": view["buy"], "sell": view["sell"],
                "stocks": view["stocks"], "fno": view["fno"],
                "scan": {k: scan.get(k) for k in ("scan_id", "created_at", "as_of", "universe", "config_version",
                                                  "algorithm_version", "all_candidates")} if scan else None,
                "state": service.state, "test_mode": test_mode.status(), "disclaimer": DISCLAIMER}

    @router.post("/api/orchestrator/ideas/scan")
    async def scan_now():
        if service.state["state"] != "RUNNING":
            asyncio.create_task(service.scan())
            await asyncio.sleep(0)
        return service.state

    @router.get("/api/orchestrator/ideas/status")
    async def scan_status():
        return service.state

    @router.get("/api/orchestrator/ideas/stock-profiles")
    async def stock_profiles(symbols: str = Query(default="", max_length=4000)):
        # T-018: sector + market-cap bucket for stock cards (display only; cached niftyindices lists, no network).
        from orchestrator.ideas.stock_profile import stock_profiles as profiles
        wanted = [s for s in symbols.split(",") if s.strip()][:200]
        return await asyncio.to_thread(profiles, wanted)

    @router.get("/api/orchestrator/ideas")
    def ideas(request: Request, mode: str = "live", status: str | None = None, limit: int = Query(default=100, ge=1, le=500),   # T-250 V2: threadpool
                    notified_only: bool = False, segment: str | None = None,
                    session: str | None = Query(default=None, pattern=SESSION_PATTERN),
                    carry: bool = False,
                    include_quarantined: bool = False,   # T-365: REPLAYED_INTO_LIVE ideas are hidden by default
                    offset: int = Query(default=0, ge=0),
                    events: str = Query(default="compact", pattern="^(full|compact|none)$")):
        # T-252: `events=compact` (default) leaves out notification texts and heavy detail keys except on the first
        # and last event (list payload well under 200 KB); `full` is the old shape; `offset` + `limit` paginate.
        # T-1723: `session` is a date or `latest` (the newest stored session up to today IST, so a list URL never names a
        # date); `carry=true` with a session adds earlier sessions' ideas that have not ended (the Desk's carried rows).
        store = store_for(mode)
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        session = _session_arg(session)
        # T-1680: a live list is a pure function of the stored rows (ideas, events, inbox statuses, links, kept contract
        # checks: all in the live database), the IST date and the loaded instrument list, so its body is reused while
        # none of them changed (the store's write version: every announced change plus any commit to the file)
        version_fn = getattr(request.app.state, "read_version", None)
        if mode == "live" and callable(version_fn):
            rows, loaded_at = catalogue_snapshot()
            query = (status, limit, notified_only, segment, session, carry, include_quarantined, offset, events)
            stamp = (version_fn(), datetime.now(IST).date(), loaded_at, len(rows) if rows is not None else None)
            hit = ideas_list_cache.get(query)
            if hit is not None and hit[0] == stamp:
                return Response(content=hit[1], media_type="application/json")
            response = _ideas_body(store, mode, status, limit, notified_only, segment, session, include_quarantined,
                                   offset, events, carry)
            ideas_list_cache.put(query, (stamp, response.body))
            return response
        return _ideas_body(store, mode, status, limit, notified_only, segment, session, include_quarantined, offset,
                           events, carry)

    ideas_list_cache = _TTLCache(IDEAS_LIST_CACHE_SECONDS, max_entries=16)

    def _ideas_body(store: IdeaStore, mode: str, status, limit, notified_only, segment, session, include_quarantined,
                    offset, events, carry: bool = False) -> Response:
        # T-927: notified_only is applied in the query (store.ideas), before LIMIT / OFFSET; only a segment filter
        # (computed from the contract) still reads the newest 5000 and filters here.
        filtered = segment is not None
        items = store.ideas(status=status, limit=5000 if filtered else limit, session=session, events=events,
                            offset=0 if filtered else offset, include_quarantined=include_quarantined,
                            notified_only=notified_only, carry_open=carry)
        from orchestrator.ideas.level_check import annotate_levels   # T-335: read-time only, nothing is rewritten
        for item in items:
            item["segment"] = idea_segment(item)
            annotate_levels(item)
        if segment is not None:
            items = [i for i in items if i["segment"] == segment.upper()]
        items = items[offset:offset + limit] if filtered else items[:limit]
        if mode == "live":
            annotate_ideas(items)
        if carry and session:   # T-1760: a carried idea whose shown status ended (e.g. its contract EXPIRED) is not carried
            day = store.resolve_session(session)
            items = [i for i in items if i.get("opened_session") == day or i.get("status") not in CARRY_ENDED
                     or ended_in_session(i, day)]   # T-1752: ended in this session: kept, as on the undated list
        if notified_only and events == "compact":
            desk_events(items)   # T-927: the desk list's event shape (events=full keeps every event field)
        from orchestrator.ideas import paper_only
        paper_only.stamp_all(items)   # T-2018: every option idea row says PAPER ONLY on the Desk's ideas read
        return json_body({"mode": mode.upper(), "items": items, "offset": offset,   # T-1515
                          "events": events,
                          "disclaimer": DISCLAIMER})

    def annotate_ideas(items: list[dict]) -> None:
        """T-229 2.5: contract_state on each live idea, a display status (an ACTIVE / PENDING idea on an EXPIRED or
        INVALID_CONTRACT contract is reported with that state; the stored status is kept as stored_status and never
        rewritten) and approval {inbox_status, link_state}. UNVERIFIED keeps the status but is never called valid."""
        from orchestrator.contract_validity import NOT_LIVE, contract_check, prime_kept
        rows, _ = catalogue_snapshot()
        today = clk.today()   # T-2108: the engine clock (live: the wall clock), so a test can pin the day
        prime_kept((i.get("contract") for i in items), today)   # T-1680: one read for every kept check below
        event_ids = [e["event_id"] for i in items for e in i.get("events") or []]
        inbox_status = live.inbox.statuses(event_ids) if event_ids else {}   # T-1680: the status column only
        links = {}
        for link in live.links(idea_ids=sorted({i["idea_id"] for i in items})):
            links[link["idea_id"]] = link   # ordered by approval time: the latest link wins
        for item in items:
            check = contract_check(item.get("contract"), rows if item.get("opened_session") == today.isoformat()
                                   else None, today)
            item["contract_state"] = check["state"] if check else None
            item["contract_reason"] = check["reason"] if check else None
            item["stored_status"] = item.get("status")
            if check and check["state"] in NOT_LIVE and item.get("status") in ("ACTIVE", "PENDING", "WATCH",
                                                                                 "WATCH_ONLY", "APPROACHING"):
                item["status"] = check["state"]
            statuses = [inbox_status[e["event_id"]] for e in item.get("events") or [] if e["event_id"] in inbox_status]
            link = links.get(item["idea_id"])
            item["approval"] = {"inbox_status": statuses[-1] if statuses else None,
                                "approved": "APPROVED" in statuses,
                                "link_state": link["state"] if link else None,
                                "link_id": link["link_id"] if link else None}

    def find_idea(store: IdeaStore, idea_id: str) -> dict:
        found = store.idea(idea_id)   # T-252: indexed lookup (was a scan of the newest 1000 ideas)
        if found is None:
            raise HTTPException(404, "Idea not found")
        return found

    async def idea_bars(idea: dict, mode: str, use_contract: bool, timeframe: str) -> tuple[list[Bar], int, str]:
        """Bars for the idea's own instrument from Kite (live ideas only; T-1851 retired the replay store)."""
        contract = idea.get("contract") or {}
        minutes = {"5m": 5, "15m": 15, "60m": 60, "day": 375}[timeframe]
        token = contract.get("instrument_token") if use_contract else None
        if token is None:
            tokens, _ = await service.catalogue()
            token = tokens.get(idea["symbol"])
        if token is None:
            raise HTTPException(503, "Instrument token unavailable")
        now = datetime.now(timezone.utc)
        bars = await service._history(int(token), timeframe, now - timedelta(days=365 if timeframe == "day" else 20), now)
        return bars, minutes, timeframe

    @router.get("/api/orchestrator/ideas/{idea_id}/review")
    async def idea_review(idea_id: str, mode: str = "live", narrative: bool = False):
        from orchestrator.ideas.review import review_idea, review_prompt
        idea = find_idea(store_for(mode), idea_id)
        option = idea["kind"] == "OPTION"
        bars, minutes, _ = await idea_bars(idea, mode, option, "5m" if option else "15m")
        review = review_idea(idea, bars, minutes)
        review["mode"] = mode.upper()
        if narrative:
            # T-178: AIAD's grounded Q&A over this idea and its computed review (every figure checked).
            from orchestrator.aiad_text import AiadUnavailable, answer
            from orchestrator.explain import idea_evidence
            try:
                out = await answer("Explain this idea: why it was opened, what happened to it since, and what the "
                                   "computed review shows. Use plain words.", idea_evidence(idea, review), "idea_review")
                review["narrative"] = out["answer"]
                review["narrative_model"] = f"{out['provider']['label']}; answers only from this idea's evidence"   # S8
                review["narrative_provider"] = out["provider"]
                review["narrative_checks"] = out["checks"]
            except AiadUnavailable as exc:
                review["narrative_error"] = f"AI explanation unavailable (AIAD): {exc}"
        return review

    @router.get("/api/orchestrator/ideas/{idea_id}/chart")
    async def idea_chart(idea_id: str, mode: str = "live", instrument: str = "auto",
                         timeframe: str = Query(default="15m", pattern="^(5m|15m|60m|day)$")):
        idea = find_idea(store_for(mode), idea_id)
        use_contract = idea["kind"] == "OPTION" and instrument in {"auto", "contract"}
        contract = idea.get("contract") or {}
        if use_contract:
            identity = {**contract, "provider_symbol": f"NFO:{contract['tradingsymbol']}", "kind": "OPTION_CONTRACT"}
        else:
            identity = {"underlying": idea["symbol"], "provider_symbol": f"NSE:{idea['symbol']}",
                        "tradingsymbol": idea["symbol"], "kind": "EQUITY"}
        bars, minutes, timeframe = await idea_bars(idea, mode, use_contract, timeframe)
        candles = _candles(bars[-400:], minutes, timeframe)
        if not candles:
            raise HTTPException(503, "No closed candles available")
        levels = chart_levels(idea, use_contract)
        if use_contract:
            opened = idea["events"][0]["detail"] if idea["events"] else {}
            identity.update(entry=idea["entry"], option_stop=opened.get("stop", idea["stop"]),
                            underlying_invalidation=idea.get("underlying_invalidation"))
        projection = await asyncio.to_thread(chart_projection, candles, identity, timeframe)
        projection["premium_levels" if use_contract else "price_levels"] = levels
        projection["price_axis"] = "OPTION_PREMIUM" if use_contract else "UNDERLYING_PRICE"
        projection["idea_id"], projection["mode"] = idea_id, mode.upper()
        projection["markers"] = [{"time": int(datetime.fromisoformat(e["at"]).timestamp()) - minutes * 60,
                                  "type": e["type"], "price": e["price"]} for e in idea["events"]]
        projection["warnings"] = [w for w in projection["warnings"] if "NIFTY" not in w] + [
            "Lines show this idea's own levels; the identity header names the exact instrument on this chart."]
        return projection

    @router.get("/api/orchestrator/inbox")
    async def inbox(mode: str = "live", status: str | None = None, category: str | None = None,
                    segment: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                    view: str | None = Query(default=None, pattern="^(queue|all|full|history|events)$"),
                    include_quarantined: bool = False):   # T-365: REPLAYED_INTO_LIVE rows hidden by default
        # T-566: rows the desk can act on (PENDING_APPROVAL, HELD) carry the full annotation with a backtest summary;
        # lapsed / decided rows the light shape. view=full: every row fully annotated with the full backtest block.
        # T-1928 (live 25 Oct: p95 738 ms over 142 reads while a cold run takes 35-110 ms off-market): each step's time
        # goes out as Server-Timing and into the request's http_request event (steps_ms), so a slow read names its step
        steps = StepTimer()
        store = store_for(mode)
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        # T-442: read-only. Due lapses are shown as the background sweep will store them; nothing is written here.
        due = await asyncio.to_thread(due_lapses, store)
        steps.lap("lapses")
        if view == "queue":   # T-229: actionable pending ideas only, oldest first (fixed order)
            from orchestrator.ideas.monitor import MonitoringConfigError, load_monitoring
            try:
                categories = load_monitoring()["queue_categories"]
            except MonitoringConfigError as exc:
                raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
            items = await asyncio.to_thread(store.inbox.select, statuses=["PENDING_APPROVAL"], categories=categories,
                                            segment=segment.upper() if segment else None, limit=limit + len(due),
                                            include_quarantined=include_quarantined)
            items = [i for i in items if i["event_id"] not in due][:limit]
        else:
            items = await asyncio.to_thread(store.inbox.items, status, category, limit,
                                            segment.upper() if segment else None, include_quarantined)
            for item in items:
                if item["event_id"] in due:
                    item.update({k: due[item["event_id"]][k] for k in LAPSE_FIELDS})
            if status:   # a filtered read keeps only rows still in that status
                items = [i for i in items if i.get("status") == status]
            if status == "LAPSED" and due:   # T-948: due-but-unswept rows are LAPSED at read time (monitor.project_lapses)
                have = {i["event_id"] for i in items}
                extra = [dict(row) for row in due.values() if row["event_id"] not in have
                         and (not category or row.get("category") == category)
                         and (not segment or row.get("segment") == segment.upper())
                         and (include_quarantined or row.get("provenance") != "REPLAYED_INTO_LIVE")]
                items = sorted(items + extra, key=lambda i: str(i.get("event_at") or i.get("received_at") or ""),
                               reverse=True)[:limit]
        steps.lap("rows")
        full = view == "full"
        if view == "events":   # T-1964: identity fields only (EVENTS_VIEW); no annotation, no quote, no gate
            items = [project(item, EVENTS_VIEW) for item in items]
            steps.lap("annotate")
            steps.lap("shape")
            return await _inbox_answer(store, mode, items, due, include_quarantined, "events", steps)
        # T-1316 (live 22 Oct: annotate.quote_prefetch sat at the full GET_QUOTE_WAIT_S 0.80 s on every read): this GET
        # reads card quotes like a Desk build (liquidity.build_read: stream + cache, one background batch, no wait);
        # the approval path and the detail read (use_cache=False) still wait for a fresh quote (fail closed)
        from orchestrator.ideas import liquidity as _liq
        with _liq.build_read():
            await annotate_gate(store, items, mode, full=(lambda _item: True) if full else None)
        steps.lap("annotate")
        if not full:
            for item in items:
                actionable = actionable_row(item)
                list_row(item, actionable=actionable, keep_message=actionable or desk_lists_message(item))
                if item.get(HELD_WINDOW):   # T-1731: the hold's figures stay on the case-file read
                    compact_hold(item)
        from orchestrator.ideas import paper_only
        paper_only.stamp_all(items)   # T-2018: every option idea row says PAPER ONLY (the approval read alone missed rows)
        if view == "history":   # T-1723: the Desk / Charts history lanes' fields only
            items = [project(item, HISTORY_VIEW) for item in items]
        steps.lap("shape")
        return await _inbox_answer(store, mode, items, due, include_quarantined,
                                   "full" if full else "history" if view == "history" else "list", steps)

    async def _inbox_answer(store: IdeaStore, mode: str, items: list[dict], due: dict, include_quarantined: bool,
                            view_name: str, steps: StepTimer) -> Response:
        """The inbox list body: the rows, the counts as they will be once the sweep has stored the due lapses, and
        the read's steps as Server-Timing (T-1928)."""
        counts, pending = await asyncio.to_thread(lambda: (store.inbox.counts(include_quarantined),
                                                                  store.inbox.pending_by_segment()))
        steps.lap("counts")
        for row in due.values():   # T-442: the counts as they will be once the sweep has stored these lapses
            quarantined = row.get("provenance") == "REPLAYED_INTO_LIVE"
            if include_quarantined or not quarantined:
                counts["PENDING_APPROVAL"] = counts.get("PENDING_APPROVAL", 0) - 1
                counts["LAPSED"] = counts.get("LAPSED", 0) + 1
                if counts["PENDING_APPROVAL"] <= 0:
                    counts.pop("PENDING_APPROVAL")
            if not quarantined and row.get("segment") in pending:
                pending[row["segment"]] = max(0, pending[row["segment"]] - 1)
        response = await json_off_loop({"mode": mode.upper(), "items": items,   # T-1515
                                        "counts": counts, "pending_by_segment": pending,
                                        "view": view_name})
        steps.lap("encode")
        response.headers[SERVER_TIMING] = steps.header()
        return response

    @router.get("/api/orchestrator/inbox/{event_id}")
    async def inbox_item(event_id: str, mode: str = "live", fresh: bool = False):
        """T-566: one inbox row with the full annotation (gate, liquidity, sizing, card facts, the full backtest
        block), whatever its status. Read-only; the lists carry the light / summary shapes.

        T-602: this is the desk case file's evidence read (/monitor?view=desk leaves DESK_DETAIL_KEYS out). A live row's
        body is reused for DETAIL_CACHE_SECONDS and dropped early by a T-586 change hint naming the row or its idea, by
        any position change and by any write through this router; `fresh=true` always recomputes. The body carries
        `computed_at`; the response has an ETag, so a repeat with If-None-Match is a 304 with no body."""
        store = store_for(mode)
        cacheable = mode == "live" and bus_seq() is not None
        if cacheable and not fresh:
            with detail_lock:
                hit = detail_cache.get(event_id)
            if hit is not None and time.monotonic() - hit[0] < DETAIL_CACHE_SECONDS:
                return Response(content=hit[2], media_type="application/json")
        with detail_lock:
            epoch = detail_state["epoch"]
        item = await asyncio.to_thread(store.inbox.get, event_id)
        if item is None:
            raise HTTPException(404, "Inbox item not found")
        items = [dict(item)]
        await asyncio.to_thread(show_lapses, store, items)   # T-442: a due lapse reads LAPSED; nothing is written
        detail_state["computes"] += 1
        await annotate_gate(store, items, mode, full=lambda _item: True, use_cache=False)
        result = {"mode": mode.upper(), "item": items[0], "view": "full",
                  "computed_at": datetime.now(timezone.utc).isoformat()}
        body = (await json_off_loop(result)).body
        if cacheable:
            with detail_lock:
                if detail_state["epoch"] == epoch:   # nothing changed while it was computed
                    idea_id = (items[0].get("payload") or {}).get("idea_id")
                    detail_cache[event_id] = (time.monotonic(), idea_id, body)
                    if len(detail_cache) > 500:
                        oldest = min(detail_cache, key=lambda k: detail_cache[k][0])
                        detail_cache.pop(oldest, None)
        return Response(content=body, media_type="application/json")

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
                from orchestrator.loopback_url import service_client   # T-1568: shared TLS context
                async with service_client(5) as client:
                    response = await client.get(f"{url.rstrip('/')}/api/tracker/personal/positions",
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
        from orchestrator.ideas import ban_gate
        return ban_gate.status(getattr(service, "ban_list", None), day)

    async def _sizing_budget(risk: dict):
        """(risk_budget config, computed budget, daily budget block) for the information-only sizing block (T-400:
        1R from Kite start-of-day cash, 1R available from the daily budget); None when unreadable."""
        try:
            from orchestrator import risk_budget_router as rbr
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
        from orchestrator import reward_risk
        from orchestrator.ideas import risk_gate
        try:
            levels = risk_gate._levels(subject, "risk_reward")
            if isinstance(levels, dict):
                return
            item.update(reward_risk.card_fields(levels[0], levels[1], subject.get("targets"),
                                                reward_risk.basis_of(risk.get("entry"))))
        except Exception:  # noqa: BLE001 - display only; the gate verdict is unaffected
            pass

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
        from orchestrator.ideas import liquidity
        pay = item.get("payload") or {}
        never: list[str] = []
        override: list[str] = []
        if pay.get("idea_id"):
            event_type = pay.get("event_type")
            from orchestrator.ideas import paper_only
            if paper_only.stamp(item).get("paper_only"):   # owner 26 Oct 2026: no option idea is approvable
                never.append(paper_only.REASON)
            if not config_ok:
                never.append("risk.yaml is unreadable, so no gate can run: approvals are refused until it is fixed")
            if event_type in set(gate.get("not_approvable_events") or []):
                never.append(f"{event_type} is a notice, not an entry: it cannot be approved")
            policy = backtest_policy or {}
            if (mode == "live" and event_type in set(gate.get("entry_events") or [])
                    and policy.get("mode") not in {"off", "shadow", "enforce_negative"}
                    and policy.get("allow_override") is not True):
                # T-1357: enforce_negative leaves every entry it does not hold exactly as in shadow (its held cards go
                # through the HELD_BACKTEST override path of the approve route)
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
            from orchestrator.ideas.risk_gate import event_time
            if event_type in set(gate.get("entry_events") or []) and event_time(item.get("event_at")) is None:
                # T-1775 (review MM-02): an essential input that cannot be verified refuses; no written reason releases it
                never.append("event time missing: the card's age cannot be checked (and it never lapses)")
            verdict = item.get("risk_gate") or {}
            # T-501: when the stock's live-price line above already says it, the gate line does not repeat it
            said = {"quote_vs_levels"} if pay.get("idea_id") and _equity_price_line(item, gate, mode) else set()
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
        return {"state": state, "never": never, "override": override,
                "min_override_chars": int(gate.get("min_override_chars") or 10),
                "why": never or override}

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
        from orchestrator.ideas import risk_gate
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
                fields["approval"] = {"state": "REFUSED", "never": [why], "why": [why]}
                if use_cache:
                    light_cache.put(key, fields)
            item.update(fields)

    def mark_held_windows(items: list[dict], catalogue_rows) -> None:
        """T-1731: item[HELD_WINDOW] = the plain reason on every live held row past the pending card's approval window
        (monitor.held_window_passed); nothing is written to the store. Rules that cannot be read refuse every held row
        (fail closed, as check_before_approval refuses a pending one)."""
        from orchestrator.ideas import monitor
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

    async def annotate_gate(store: IdeaStore, items: list[dict], mode: str, full=None, use_cache: bool = True) -> None:
        """The one card annotation (_annotate_rows) plus the display premiums. T-1316 (live 22 Oct: /monitor views and
        /inbox each ran the same per-card annotation at once on the 2-CPU decisions container): a live read
        (use_cache) of a fully annotated row reuses the annotation another read computed for the same row version
        within MONITOR_REUSE_SECONDS, or joins it while it runs (single flight per row), so concurrent reads annotate
        each card once. The approval and detail reads (use_cache=False) and replay rows always compute fresh."""
        if mode == "live" and store is live:   # T-1731: before the row keys and the full / light split read it
            await asyncio.to_thread(mark_held_windows, items, catalogue_snapshot()[0])
        is_full = full or actionable_row
        if use_cache and mode == "live" and store is live:
            await _shared_rows(store, items, mode, is_full)
        else:
            await _annotate_rows(store, items, mode, full, use_cache)
        if mode == "live":
            # T-1288: APPROACHING / WATCHLIST option rows get their premium for DISPLAY (item["quote_display"]), after
            # and apart from the gate: one no-wait read per build, never item["liquidity"] or any gate field.
            import logging
            from orchestrator.ideas import liquidity as _liq, monitor as _mon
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
            from orchestrator.ideas import monitor as _plain_mon, plain_facts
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
        from orchestrator.ideas import liquidity as _liq
        # never longer than the option-quote cache (IDEAS_QUOTE_TTL_SECONDS): a reused card never shows a quote that a
        # fresh annotation would have re-read
        window = min(MONITOR_REUSE_SECONDS, _liq._ttl())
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
        from orchestrator import guardrails
        from orchestrator.ideas import risk_gate
        is_full = full or actionable_row
        try:
            # T-262: config work runs in a worker thread so the event loop stays free while the queue is annotated.
            def annotation_config():
                from replay_lab.backtest import gate_store   # T-1719: the one memoised gate version (re-hashed on a file change)
                loaded = risk_gate.load_config()
                policy = loaded[0].get("backtest_gate") or {}
                live_version = None
                if policy.get("mode") not in {"off", "shadow"}:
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
            from orchestrator.ideas import monitor as _monitor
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
                from orchestrator.ideas import liquidity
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

            async def annotate_one(item: dict) -> None:
                payload = item.get("payload") or {}
                try:
                    at = risk_gate.event_time(item.get("event_at"))
                    day = at.date() if at else None
                    ideas_today = day_ideas.get(day) if day else None
                    idea = next((i for i in ideas_today or [] if i["idea_id"] == payload["idea_id"]), None)
                    t = time.monotonic()
                    item["backtest"] = await asyncio.to_thread(idea_backtest, item, idea, backtest_shared)   # its own 60 s stats cache
                    _lap("annotate.row.backtest", t)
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
                        from orchestrator.ideas import liquidity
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
                        from orchestrator.ideas import liquidity
                        t = time.monotonic()
                        quote, why = await liquidity.equity_quote(payload.get("symbol") or (idea or {}).get("symbol")
                                                                 or item.get("symbol"))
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
                    sizing_budget = None
                    # T-1120 (root cause): a HELD_BACKTEST entry card (the 22 Oct negative-expectancy hold) is an entry
                    # card the desk shows and can approve with a reason, but the sizing block was built for
                    # PENDING_APPROVAL rows only, so its Risk and size said "no server sizing". Facts only (D-006).
                    if entry_card and item.get("status") in FULL_STATUSES:
                        from orchestrator import risk_budget as _rb
                        from replay_lab.backtest.engine import equity_costs   # the one cash-equity charges formula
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
                        except Exception:  # noqa: BLE001 - display only; a malformed payload has no figure
                            pass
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
                                        "min_override_chars": 10, "why": ["the risk gate could not run"]}

    # T-1579: the worker pass records each new entry card's quote and gate verdict with this same annotation
    from orchestrator.ideas import journal as _journal

    async def _annotate_for_journal(items: list[dict]) -> None:
        await annotate_gate(live, items, "live", full=lambda _item: True, use_cache=True)
    _journal.set_card_annotator(_annotate_for_journal)

    og_cache: dict[str, Any] = {"cfg": None}

    async def _attach_card_facts(item: dict, subject: dict, idea: dict | None, sizing_budget: tuple, now,
                                 use_cache: bool = False, shared: dict | None = None) -> None:
        """T-400.6-8: stop against volatility, option time facts and related positions (information only).
        T-566: one card's facts are reused for FACTS_CACHE_SECONDS while its sizing and your open legs are unchanged
        (the signal-engine read waits up to 3 s per card)."""
        from orchestrator import option_guide
        from orchestrator.ideas import card_risk
        try:
            og_cache["cfg"] = og_cache["cfg"] or option_guide.load_config()
            body, why = await personal_positions_today()
            open_items = None if body is None else [p for p in body.get("items") or []
                                                     if isinstance(p, dict) and p.get("status") == "OPEN"]
            key = None
            if use_cache:
                key = (item.get("event_id"), item.get("status"),
                       json.dumps(item.get("sizing"), sort_keys=True, default=str),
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
        except Exception:  # noqa: BLE001 - display only
            pass

    def _flag_invalid_levels(item: dict, subject: dict, idea: dict | None) -> None:
        """T-335: an entry card whose levels are incoherent is never approvable (blocked_by INVALID_LEVELS)."""
        from orchestrator.ideas.level_check import ENTRY_TYPES, levels_issue
        if item.get("status") != "PENDING_APPROVAL" or subject.get("event_type") not in ENTRY_TYPES:
            return
        side = "BUY" if subject.get("kind") == "OPTION" else (item.get("payload") or {}).get("side") or (idea or {}).get("side")
        issue = levels_issue(side, subject.get("entry"), subject.get("stop"), subject.get("targets"))
        if issue:
            item["blocked_by"] = [*(item.get("blocked_by") or []), "INVALID_LEVELS"]
            item["levels_issue"] = issue

    def idea_backtest(item: dict, idea: dict | None, shared: dict | None = None) -> dict:
        """T-190: precomputed historical backtest for this idea's (symbol, family, option side); read-only and fast
        (a cached JSON read). Evidence for a human: it never approves, blocks or routes. Failure -> UNAVAILABLE.
        T-927: ``shared`` (lookup.shared_inputs, once per annotate call) saves the per-row path and fingerprint work."""
        try:
            from replay_lab.backtest.lookup import backtest_for
            pay = item.get("payload") or {}
            idea = idea or {}
            contract = pay.get("contract") or idea.get("contract") or {}
            return backtest_for(idea.get("symbol") or pay.get("symbol"), idea.get("family"),
                                contract.get("option_type"), pay.get("kind") or idea.get("kind"), shared=shared)
        except Exception as exc:  # the inbox must always load
            return {"status": "UNAVAILABLE", "layers": {}, "primary": None,
                    "reason": f"backtest lookup failed ({type(exc).__name__})"}

    @router.post("/api/orchestrator/inbox/events")
    async def accept_event(event: dict = Body(...)):
        """External services (Trade Tracker) submit lifecycle events here for approval."""
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise HTTPException(422, "A stable event_id is required")
        if event.get("mode") == "SHADOW":
            return {"status": "skipped", "reason": "SHADOW mode events are not notifications"}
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
        also_from = None
        current = await asyncio.to_thread(store_for(mode).inbox.get, event_id)   # T-564: SQLite off the loop
        status = (current or {}).get("status")
        if status == INFO_ONLY:   # T-225 enforce, backtest_gate.index_plan: info_only
            raise HTTPException(409, "Information only (risk.yaml backtest_gate.index_plan: info_only): the NIFTY "
                                     "09:30 plan has no backtest and cannot be approved.")
        if status == HELD_BACKTEST:   # T-225 Batch 3 enforce: held before approval (design D3)
            bt = risk.get("backtest_gate") if isinstance(risk.get("backtest_gate"), dict) else {}
            hold = (current.get("payload") or {}).get("backtest_hold") or {}
            why = hold.get("reason") or hold.get("code") or "no reason recorded"
            if bt.get("allow_override") is not True:
                raise HTTPException(409, f"Held by backtest gate: {why}. risk.yaml backtest_gate.allow_override is "
                                         "false, so a held idea cannot be approved.")
            minimum = int(gate.get("min_override_chars") or 10)
            reason = body.override_reason.strip()
            if len(reason) < minimum:
                raise HTTPException(409, f"Held by backtest gate: {why}. Approving needs an override reason "
                                         f"(at least {minimum} characters).")
            note = (f"OVERRIDE of backtest gate HOLD ({why}): {reason}" + (f" | {body.note}" if body.note else ""))
            body = Decision(note=note[:500], override_reason=body.override_reason)
            also_from = HELD_BACKTEST
        # T-250 ADR-9: the verdicts shown at this moment are always evaluated so they are stored with the approval.
        # T-362 (fail closed, I-001/Q-001..Q-003/Q-011/X-R-001): approval needs a positive result, not the absence of
        # a negative one. REFUSED (no live quote on an option, INVALID_LEVELS, a hard FAIL such as the ban list or a
        # live price past the stop, a notice, risk.yaml unreadable) is never approvable; BLOCK or UNAVAILABLE needs a
        # written override reason, which is stored with the approval.
        store = store_for(mode)
        item = await asyncio.to_thread(store.inbox.get, event_id)   # T-564: SQLite off the loop
        annotated = None
        if item is not None:
            annotated = [dict(item)]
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
            if decision["override"]:
                minimum = decision["min_override_chars"]
                reason = body.override_reason.strip()
                if len(reason) < minimum:
                    raise HTTPException(409, "; ".join(decision["override"]) + f". Approving needs an override reason "
                                             f"(at least {minimum} characters) that says what you checked yourself.")
                # T-1578: the held line is already in the HELD_BACKTEST note above (stored once, in one form)
                others = [o for o in decision["override"] if not o.startswith(HELD_PREFIX)]
                if others and also_from == HELD_BACKTEST:
                    # T-1605: a held option card now also carries its quote / gate overrides; the held line (which
                    # already holds the reason) stays first so the 500-character cut never removes it
                    note = f"{body.note} | OVERRIDE ({' | '.join(others)})"
                    body = Decision(note=note[:500], override_reason=body.override_reason)
                elif others:
                    note = (f"OVERRIDE ({' | '.join(others)}): {reason}" + (f" | {body.note}" if body.note else ""))
                    body = Decision(note=note[:500], override_reason=body.override_reason)
        snapshot = decision_snapshot(annotated[0], gate_mode=gate.get("mode"), also_from=also_from,
                                     risk_version=risk_version, gate_version=live_gate_version) if annotated else None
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
        result = await asyncio.to_thread(decide, event_id, mode, True, body, also_from, snapshot, extra)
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

    def decision_snapshot(item: dict, gate_mode: str | None, also_from: str | None, risk_version=None,
                          gate_version=None, now: datetime | None = None) -> dict:
        """T-250 ADR-9: what the person saw when approving (risk-gate verdict + reasons + config version,
        backtest verdict, the levels/contract/message of the card). Stored in the approval row itself.

        T-487 (schema 2): also the live quote the gate judged with its age at approval, the config versions the gate
        ran on (risk.yaml, backtest gate) and the code commit that evaluated it, so the record is read back as stored
        and never recomputed. The link id is added once the link exists (Inbox.amend_snapshot)."""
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
                "gate_mode": gate_mode, "released_from": also_from,
                "risk_gate": item.get("risk_gate"), "backtest": item.get("backtest"),
                "quote": quote,
                "config": {"risk_yaml_version": risk_version, "backtest_gate_version": gate_version},
                "code": {"commit": info["commit"], "describe": info["describe"]},
                "levels": {k: payload[k] for k in keep if k in payload},
                "card": {"title": item.get("title"), "message": item.get("message"), "event_at": item.get("event_at"),
                         "category": item.get("category"), "segment": item.get("segment")}}

    def decide(event_id: str, mode: str, approve_it: bool, body: Decision | None, also_from: str | None = None,
               snapshot: dict | None = None, extra=None):
        store = store_for(mode)
        try:
            return store.inbox.decide(event_id, approve_it, (body or Decision()).note, also_from, snapshot, extra)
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
                mode="ALERT",
                instrument_token=int(token),
                score=idea.get("score"),
                reasons=idea.get("reasons") or [],
            )
            from orchestrator.ideas.store import _json
            return idea_id, _json(contract.model_dump(mode="json"))
        except Exception as exc:
            _log.warning("equity_handoff_failed idea_id=%s error=%s", payload.get("idea_id"), exc)

    @router.get("/api/orchestrator/ideas/config")
    async def ideas_config():
        params = load_params()
        from orchestrator.ideas.risk_gate import load_config
        risk, risk_version = load_config()
        # Limits the approval cards check against; read from risk.yaml, never duplicated in the dashboard.
        # T-400: there is no rupee ceiling. The per-trade figure is the computed 1R (Kite start-of-day cash x your
        # risk_pct) and the daily one the computed daily budget; both ADVISORY (D-006), null when unknown.
        from orchestrator import guardrails, risk_budget_router
        guard = guardrails.load()
        on = guard.get("enabled") is True
        try:
            _, budget = await risk_budget_router.current_budget()
        except Exception:  # noqa: BLE001 - unknown stays unknown
            budget = {}
        limits = {"one_r_rupees": budget.get("one_r"), "daily_budget_rupees": budget.get("daily_budget_rupees"),
                  "risk_pct": budget.get("risk_pct"), "daily_limit_r": budget.get("daily_limit_r"),
                  "capital_source": budget.get("equity_source"), "unavailable": budget.get("unavailable") or {},
                  "limits_enforcement": "ADVISORY", "guardrails_enabled": on,
                  "min_risk_reward": (risk.get("entry") or {}).get("min_risk_reward"),
                  "rr_basis": (risk.get("entry") or {}).get("rr_basis") or "t1",
                  "mode": risk.get("mode"), "idea_gate": risk.get("idea_gate"), "config_version": risk_version,
                  # 8 Oct 2026: advisory facts on the desk (D-006, never a gate): trades/day and the last entry time
                  "max_trades_per_day": guard.get("trades_per_day") if on else None,
                  "last_entry_time": (risk.get("entry") or {}).get("last_new_entry_time_ist")}
        # T-225: the backtest gate block (mode shadow: the card shows each event's stored verdict; nothing re-decides it)
        gate = risk.get("backtest_gate") if isinstance(risk.get("backtest_gate"), dict) else None
        return {"config_version": params["config_version"], "algorithm_version": params["algorithm_version"],
                "parameters": {k: v for k, v in params.items() if k != "config_version"}, "risk_limits": limits,
                "backtest_gate": gate}

    # ── Personal trades (the user's own broker positions): rule levels + evidence events, decision support only ──

    @router.post("/api/orchestrator/levels")
    async def personal_levels(body: dict = Body(...)):
        """MIA rule levels (stop, targets, trailing, risk) for a position the user holds; UNAVAILABLE with
        reasons when an input is missing. Never sizes, approves or places anything."""
        from orchestrator.ideas.levels import levels_for
        return await levels_for(service, body)

    @router.get("/api/orchestrator/personal/positions")
    async def personal_positions():
        """Read-only pass-through of the Tracker's open personal positions, so the Markets tab can chart the user's
        own trades (user, 5 Oct 2026). Only chart fields are returned; no account body, nothing written."""
        import httpx
        url = getattr(config, "trade_tracker_url", None)
        if not url:
            raise HTTPException(503, "Trade Tracker URL not configured")
        from orchestrator.loopback_url import service_client   # T-1568: shared TLS context
        try:
            async with service_client(5) as client:
                response = await client.get(f"{url.rstrip('/')}/api/tracker/personal/positions")
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(503, f"Trade Tracker unreachable: {type(exc).__name__}") from exc
        keep = ("id", "tradingsymbol", "display_name", "exchange", "instrument_token", "underlying", "kind", "option_type",
                "strike", "expiry", "side", "quantity", "avg_price", "status", "levels",
                "level_sources", "price")   # T-1311 / T-1327: the one level block (MIA vs yours) and the one price
        items = [{k: p.get(k) for k in keep} for p in body.get("items") or []
                 if str(p.get("status") or "").upper() != "CLOSED" and p.get("quantity")]
        return {"as_of": body.get("as_of"), "items": items, "mode": "WATCH_ONLY"}

    @router.post("/api/orchestrator/inbox/personal-events")
    async def accept_personal_event(event: dict = Body(...)):
        """Trade Tracker PERSONAL_TRADE events (the user's own positions). Filed as category PERSONAL_TRADE with the
        Tracker's own message; the fixed label below is always prepended. T-229: status ALERT_ONLY (alerts feed and the
        position's alert log; never pending, never approvable). The T-218 card fields stay in the payload."""
        event_id = event.get("event_id")
        message = str(event.get("message") or "").strip()
        if not isinstance(event_id, str) or not event_id.strip() or not message:
            raise HTTPException(422, "A stable event_id and message are required")
        if event.get("category") != "PERSONAL_TRADE" or event.get("source") != "PERSONAL":
            raise HTTPException(422, "Only PERSONAL_TRADE events from source PERSONAL are accepted here")
        prefix = "Your position (personal trade) — MIA rule levels, decision support only, no orders placed"
        text = message if message.startswith(prefix) else f"{prefix}. {message}"
        title = f"{event.get('event_type') or 'EVENT'} · {event.get('tradingsymbol') or event.get('underlying') or ''} (personal)"
        try:
            item = await asyncio.to_thread(lambda: live.inbox.accept(   # T-564: SQLite write off the loop
                event_id=event_id, source="TRACKER", category="PERSONAL_TRADE", title=title, message=text,
                payload=event, symbol=event.get("underlying"), event_at=event.get("event_timestamp"),
                status=ALERT_ONLY))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        from orchestrator.ideas import monitor
        if event.get("event_type") in monitor.LINK_ON_EVENTS and getattr(live, "mode", "LIVE") == "LIVE":
            # T-2030: link the new position to its idea now, in the background (the Tracker's delivery of its next
            # event is not held for it); the 30 s early-exit worker pass stays the safety net
            task = asyncio.ensure_future(monitor.link_on_open(live, getattr(config, "trade_tracker_url", None)))
            link_tasks.add(task)
            task.add_done_callback(link_done)
        return {"status": "accepted", "event_id": item["event_id"], "inbox_status": item["status"]}

    link_tasks: set[asyncio.Future] = set()   # T-2030: open-event links, referenced until done

    def link_done(task: asyncio.Future) -> None:
        link_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logging.getLogger(__name__).warning("link_on_open_failed error=%s (the early-exit worker pass links it)",
                                                type(task.exception()).__name__)

    # -- T-229 monitoring focus: one read model and the user's own link bookkeeping (no orders, no approvals) --

    @router.get("/api/orchestrator/monitor")
    async def monitor_view(request: Request, mode: str = "live", segment: str | None = None,
                           view: str | None = Query(default=None, pattern=MONITOR_VIEWS)):
        """Active trades (open personal positions, enriched when linked to an approved idea), approved ideas waiting
        for entry, the compact approval queue and the alerts feed, with a version hash for patch-only UIs.

        T-602: `view=desk` leaves each entry card's evidence (DESK_DETAIL_KEYS) out of the queue rows; the case file
        reads it from GET /api/orchestrator/inbox/{event_id}. T-570: every 200 carries an ETag; a request whose
        If-None-Match names it gets 304 with no body, at once and with no SQLite / Tracker work while nothing can have
        changed (see MONITOR_IDLE_REVALIDATE_SECONDS), else after the usual build when the new body is the same. A
        request without If-None-Match always gets the body.
        T-1267: `view=alerts` is the compact body for the global alerts poll (alerts_view), with its own ETag / 304.
        T-1380: every view is served from the one-writer snapshot (desk_snapshot.MonitorSnapshot: one build per change
        per (mode, segment), rendered once per view, quote ages as of the serve instant, `snapshot` block + headers);
        a new build is announced as `monitor_changed` on GET /api/orchestrator/events."""
        if mode != "live":
            raise HTTPException(422, "The monitor covers live positions only")
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        body, etag, how, meta = await monitor_snapshot.serve((mode, segment.upper() if segment else None), view)
        headers = {"ETag": etag, "Cache-Control": "no-cache", "X-Monitor-Built-At": meta["built_at"],
                   "X-Monitor-Snapshot-Age": str(meta["age_seconds"])}
        if etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers={**headers, "X-Monitor-Revalidated": how})
        return Response(content=body, media_type="application/json", headers=headers)

    async def monitor_build(key: tuple) -> dict:
        """T-1380: one /monitor build for the snapshot (every view renders from it, T-1267). Runs in the snapshot's own
        build task, so its stage timings are never shared with another build."""
        from orchestrator.ideas import monitor
        from orchestrator import contract_validity
        _mode, seg = key
        # a push / price build has no request around it: it reads exactly like a GET (api.ReadOnlyRequests), so a build
        # never writes and never announces a change that would start another build
        contract_validity.read_only_requests().set(True)   # this build task's own context only
        stages = stage_timing.start()   # this task's own context (ensure_future copied it): never shared with another build
        started = time.monotonic()

        async def annotate(items: list[dict]) -> None:
            # T-566: the queue's ENTRY rows (the ones the desk approves or shows evidence for) get the full annotation
            # with a backtest summary. A watch row (index plan, watchlist: information, never approvable; the desk
            # reads its payload levels only) and a lifecycle notice (it only feeds the alerts feed, in its compact
            # form) get the light shape.
            t = time.monotonic()
            cfg = await asyncio.to_thread(monitor.load_monitoring)

            def entry(i: dict) -> bool:
                return i.get("status") in FULL_STATUSES and monitor.queue_kind(i, cfg) == "entry"
            await annotate_gate(live, items, "live", full=entry)
            for item in items:
                list_row(item, actionable=entry(item))
            _lap("annotate", t)
        try:
            from orchestrator.ideas import liquidity as _liq   # T-976: open option legs valued at the fresh best bid

            async def exit_quotes(contracts: list) -> dict:
                # T-1267: the GET never waits for Insight's quote fetch (cache / WebSocket, one background refresh)
                return await _liq.prefetch_contract_quotes(contracts, wait=False)
            result = await monitor.build_monitor(live, getattr(config, "trade_tracker_url", None), catalogue_snapshot(),
                                                 annotate, seg, quotes=exit_quotes)
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
        # T-826: one shared cause for every option idea without a quote (the desk shows a banner, not N BLOCKED rows)
        stages["build"] = round(time.monotonic() - started - stages.get("annotate", 0.0), 4)   # without the annotation
        from orchestrator.ideas import liquidity
        t = time.monotonic()
        result = {**result, "quote_feed": await liquidity.quote_feed_state()}   # a copy: the computed body is shared
        _lap("quote_feed", t)
        from orchestrator.ideas import paper_only
        for rows in (result.get("queue") or {}).values():   # T-2018: the held, watch and notice rows say PAPER ONLY too
            if isinstance(rows, list):
                paper_only.stamp_all(rows)
        total = time.monotonic() - started
        if total > MONITOR_SLOW_SECONDS:
            import logging
            logging.getLogger(__name__).warning("monitor_build_slow total_s=%.3f segment=%s %s", total, seg or "all",
                                                " ".join(f"{k}={v:.3f}" for k, v in sorted(stages.items())))
        return result

    # T-1380: the one writer of the /monitor view (see desk_snapshot.py for what triggers a build and the bounds)
    from orchestrator.ideas.desk_snapshot import MonitorSnapshot
    monitor_snapshot = MonitorSnapshot(
        monitor_build, shape_monitor, encode_monitor, monitor_writes,
        lambda: (MONITOR_REUSE_SECONDS, MONITOR_IDLE_REVALIDATE_SECONDS, MONITOR_PRICE_REFRESH_SECONDS),
        getattr(live, "change_bus", None), slow_seconds=lambda: MONITOR_SLOW_SECONDS)


    def link_or_404(link_id: str) -> dict:
        link = live.link(link_id)
        if link is None:
            raise HTTPException(404, "Link not found")
        return link

    @router.post("/api/orchestrator/links/{link_id}/attribution")
    async def classify_attribution(link_id: str, body: LinkAttribution, mode: str = "live"):
        if mode != "live":
            raise HTTPException(409, "Personal trade attribution is live-only")
        from orchestrator.ideas import monitor
        try:
            return await asyncio.to_thread(live.set_link_attribution, link_id, body.state,
                                           expected_position_id=body.position_id,
                                           at=monitor.clock().astimezone(timezone.utc).isoformat(), note=body.note)
        except KeyError as exc:
            raise HTTPException(404, "Link not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/api/orchestrator/links/adopt")
    async def link_adopt(body: LinkAdopt, mode: str = "live"):
        """Approve a matching idea after the user's fill and start its audited lifecycle at ENTERED."""
        from orchestrator.ideas import monitor, risk_gate
        from replay_lab.backtest.gate_store import gate_config_version
        if mode != "live":
            raise HTTPException(409, "Personal trade adoption is live-only")

        timeout = monitor.load_monitoring()["tracker_timeout_seconds"]
        positions, reason = await monitor.tracker_positions(getattr(config, "trade_tracker_url", None), timeout)
        if positions is None:
            raise HTTPException(503, reason)
        position = next((p for p in positions.get("items", []) if p.get("id") == body.position_id), None)
        if position is None or position.get("status") != "OPEN":
            raise HTTPException(409, "That position is not open in the Trade Tracker")

        ideas = await asyncio.to_thread(live.ideas, limit=5000)
        idea = next((i for i in ideas if i.get("idea_id") == body.idea_id), None)
        if idea is None:
            raise HTTPException(404, "Idea not found")
        contract = idea.get("contract") or {}
        if (position.get("source") != "PERSONAL" or not contract.get("tradingsymbol")
                or position.get("tradingsymbol") != contract.get("tradingsymbol")
                or (position.get("exchange") or "NFO") != (contract.get("exchange") or "NFO")):
            raise HTTPException(409, "That open position does not match the idea's exact contract")

        # Adoption is available only for an idea that has not already been approved or linked.
        existing_links = await asyncio.to_thread(live.links)
        if any(link.get("position_id") == body.position_id for link in existing_links):
            raise HTTPException(409, "That position is already linked to an idea")
        if any(link.get("idea_id") == body.idea_id and link.get("state") in ("WAITING_ENTRY", "ENTERED")
               for link in existing_links):
            raise HTTPException(409, "That idea is already being tracked")

        current_session = monitor.clock().astimezone(IST).date().isoformat()
        try:
            categories = monitor.load_monitoring()["queue_categories"]
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
        pending = await asyncio.to_thread(live.inbox.select, statuses=[monitor.PENDING], categories=categories,
                                          limit=5000, include_quarantined=False)
        pending_by_id = {(item.get("payload") or {}).get("idea_id"): item for item in pending}
        today_ideas = await asyncio.to_thread(live.ideas, limit=5000, session=current_session)
        matching_ids = {candidate.get("idea_id") for candidate in today_ideas
                        if (candidate.get("contract") or {}).get("tradingsymbol") == position.get("tradingsymbol")
                        and ((candidate.get("contract") or {}).get("exchange") or "NFO") == (position.get("exchange") or "NFO")
                        and candidate.get("idea_id") in pending_by_id}
        if len(matching_ids) != 1 or body.idea_id not in matching_ids:
            raise HTTPException(409, "No unique pending entry idea matches this personal position")
        item = pending_by_id[body.idea_id]
        risk, risk_version = await asyncio.to_thread(risk_gate.load_config)
        gate = risk.get("idea_gate") if isinstance(risk.get("idea_gate"), dict) else {}
        if (item.get("payload") or {}).get("event_type") not in set(gate.get("entry_events") or []):
            raise HTTPException(409, "This idea is not an actionable entry")
        if not position.get("id"):
            raise HTTPException(409, "Trade Tracker did not provide a stable position id")

        try:
            lapsed = await asyncio.to_thread(monitor.check_before_approval, live, item["event_id"], None,
                                             catalogue_snapshot()[0])
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(409, "Monitoring config invalid; adoption is refused until it is fixed: "
                                     f"{exc}") from exc
        if lapsed:
            raise HTTPException(409, f"Lapsed: {lapsed}. This idea is no longer actionable.")

        annotated = [dict(item)]
        await annotate_gate(live, annotated, mode, full=lambda _item: True, use_cache=False)
        try:
            live_gate_version = await asyncio.to_thread(gate_config_version)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("approval_gate_version_failed error=%s", type(exc).__name__)
            live_gate_version = None
        verdict = approval_decision(annotated[0], gate, mode, risk_version is not None,
                                    risk.get("backtest_gate"), live_gate_version)
        if verdict["never"]:
            raise HTTPException(409, "Not approvable: " + "; ".join(verdict["never"]) + ".")
        if verdict["override"]:
            minimum = verdict["min_override_chars"]
            override = body.override_reason.strip()
            if len(override) < minimum:
                raise HTTPException(409, "; ".join(verdict["override"]) + f". Adoption needs an override reason "
                                         f"(at least {minimum} characters).")
        else:
            override = ""

        at = monitor.clock().astimezone(timezone.utc).isoformat()
        session = current_session
        note = "adopted after entry" + (f" · override: {override}" if override else "")
        snapshot = decision_snapshot(annotated[0], gate_mode=gate.get("mode"), also_from=None,
                                     risk_version=risk_version, gate_version=live_gate_version)
        snapshot["adopted_after_entry"] = True
        snapshot["approved_alert_quality_eligible"] = False
        def write_adoption(conn):
            live.insert_adopted_link(conn, item, idea, at=at, session=session, position_id=body.position_id,
                                     reason=note)

        try:
            result = await asyncio.to_thread(live.inbox.decide, item["event_id"], True, note, None, snapshot,
                                             write_adoption)
        except KeyError as exc:
            raise HTTPException(404, "Inbox item not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        link_id = hashlib.sha256(item["event_id"].encode()).hexdigest()[:16]
        link = await asyncio.to_thread(live.link, link_id)
        if link is None:
            raise HTTPException(500, "Adoption was recorded without a readable tracking link")
        return {**result, "link": link, "adopted_after_entry": True}

    def link_transition(link_id: str, to: str, only_from: tuple[str, ...], reason: str, **extra) -> dict:
        import logging
        from orchestrator.ideas import monitor
        link_or_404(link_id)
        try:
            link = live.transition_link(link_id, to, only_from=only_from, reason=reason,
                                        at=monitor.clock().isoformat(), by="person", **extra)
        except KeyError as exc:
            raise HTTPException(404, "Link not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        logging.getLogger(__name__).info("link_%s link_id=%s position_id=%s", to.lower(), link_id,
                                         link.get("position_id"))
        return link

    @router.post("/api/orchestrator/links/{link_id}/enter")
    async def link_enter(link_id: str, body: LinkEnter, mode: str = "live"):
        """The user's "I took this": link an OPEN Tracker position to an approved idea that waits for entry."""
        from orchestrator.ideas import monitor
        if mode != "live":
            raise HTTPException(409, "Links are live-only; replay positions are never linked")
        if not body.position_id:
            raise HTTPException(422, "position_id is required: pick the open Tracker position you took")
        link = await asyncio.to_thread(link_or_404, link_id)   # T-564: SQLite off the loop
        if link["state"] != "WAITING_ENTRY":
            raise HTTPException(409, f"Link is {link['state']}")
        try:
            timeout = monitor.load_monitoring()["tracker_timeout_seconds"]
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
        positions, reason = await monitor.tracker_positions(getattr(config, "trade_tracker_url", None), timeout)
        if positions is None:   # fail closed: never link a position we cannot see
            raise HTTPException(503, reason)
        position = next((p for p in positions["items"] if p.get("id") == body.position_id), None)
        if position is None or position.get("status") != "OPEN":
            raise HTTPException(409, "That position is not open in the Trade Tracker")
        note = f"I took this ({position.get('tradingsymbol')})" + (f": {body.note}" if body.note else "")
        return await asyncio.to_thread(lambda: link_transition(link_id, "ENTERED", ("WAITING_ENTRY",), note,
                                                               basis="MANUAL", position_id=body.position_id))

    @router.post("/api/orchestrator/links/{link_id}/skip")
    async def link_skip(link_id: str, mode: str = "live", body: LinkNote | None = None):
        if mode != "live":
            raise HTTPException(409, "Links are live-only")
        note = (body or LinkNote()).note
        return await asyncio.to_thread(link_transition, link_id, "SKIPPED", ("WAITING_ENTRY",),
                                       "skipped by user" + (f": {note}" if note else ""))   # T-564: off the loop

    @router.post("/api/orchestrator/links/{link_id}/unlink")
    async def link_unlink(link_id: str, mode: str = "live", body: LinkNote | None = None):
        """Undo a wrong link: ENTERED -> WAITING_ENTRY. That position is never auto-linked to this idea again."""
        if mode != "live":
            raise HTTPException(409, "Links are live-only")
        note = (body or LinkNote()).note
        link = await asyncio.to_thread(link_or_404, link_id)
        # T-1338: an automatic alert link was never approved, so undoing it never leaves an "approved, waiting" idea:
        # it ends SKIPPED (the idea is then never auto-linked again)
        to = "SKIPPED" if link.get("link_basis") == "AUTO_ALERT" else "WAITING_ENTRY"
        return await asyncio.to_thread(lambda: link_transition(   # T-564: SQLite write off the loop
            link_id, to, ("ENTERED",), "unlinked by user" + (f": {note}" if note else ""),
            clear_position=True))

    @router.get("/api/orchestrator/ideas/{idea_id}/process")
    async def idea_process_notes(idea_id: str, mode: str = "live"):
        """T-1657: the idea's saved process notes (journal.load, oldest first) and the vocabulary a new note may use
        (journal.process_vocabulary), for the Desk's process-note form. Read only. 404 = no such idea."""
        from orchestrator.ideas import journal
        store = store_for(mode)
        await asyncio.to_thread(find_idea, store, idea_id)
        notes = await asyncio.to_thread(lambda: journal.load(store, [idea_id])[idea_id]["process"])
        return {"idea_id": idea_id, "mode": str(store.mode).upper(), "notes": notes, **journal.process_vocabulary()}

    @router.post("/api/orchestrator/ideas/{idea_id}/process")
    async def idea_process_note(idea_id: str, body: ProcessNote, mode: str = "live"):
        """T-494: append the user's process note to idea_process_journal (followed the plan, rule broken, failure code
        from the fixed 05 §11.4 vocabulary, note, mood). Recording only: no decision path reads it. Before this route
        journal.add_process_entry had no caller outside the tests, so the live table stayed empty (live 24 Oct: 0 rows).
        422 = the note does not fit the vocabulary or limits; 404 = no such idea. T-1039 (AT-5): a lesson is written on
        LIVE ideas only; a replay / simulated idea is 409 (the lesson record is the owner's real trading evidence)."""
        from orchestrator.ideas import journal
        if str(mode).lower() != "live":
            raise HTTPException(409, "Lessons are written on live ideas only; this is a replay or simulated idea.")
        store = store_for(mode)
        await asyncio.to_thread(find_idea, store, idea_id)
        try:
            return await asyncio.to_thread(lambda: journal.add_process_entry(
                store, idea_id, followed_plan=body.followed_plan, rule_broken=body.rule_broken,
                failure_code=body.failure_code, note=body.note, mood=body.mood))
        except journal.JournalError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
