"""Read-view shaping for the ideas HTTP surface (Structure B D1, T-2159: moved out of ideas/router.py unchanged).

Pure functions over already-built rows and /monitor builds: list rows, the light / compact shapes, the desk and alerts
views, the monitor body encoding and its ETag, plus the small TTL memo the router's caches use. No route, no store
write, no clock rule. The ideas/router package modules import these by name; the router's cache windows and every
module attribute the tests patch stay in those modules (T-2146). Decision support only: nothing here decides, approves or places anything.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from ideas.ideas import idea_status as idea_status_mod
from ideas.ideas import monitor_shared
from ideas.inbox import HELD_BACKTEST

# T-602: GET /monitor?view=desk leaves each entry card's evidence out of the queue rows (0.63 -> ~0.23 MB on the
# 9 Oct-sized fixture); GET /api/orchestrator/inbox/{event_id} returns it when the case file opens. Row-level fields
# (status, payload, risk_gate verdict / checks / reasons, approval, liquidity, blocked_by, reward:risk, contract state,
# already_approved) stay on the row because the lists, chips, CHASE flag and sounds read them.
DESK_DETAIL_KEYS = ("sizing", "risk_day", "time_facts", "stop_check", "exposure", "guardrails", "message", "history",
                    "backtest")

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
_STATS_KEYS = ("n", "t1_rate", "expectancy_rupees", "total_rupees", "worst_trade_rupees", "worst_day_rupees",
               "max_drawdown_rupees", "avg_time_to_t1_minutes", "from", "to", "sessions")
_BACKTEST_GATE_KEYS = ("schema", "verdict", "code", "reason", "mode", "routing", "layer", "thresholds", "session",
                       "event_type", "n", "expectancy", "ci_level", "ci_low", "ci_high", "stressed_expectancy", "max_dd",
                       "t1_rate", "break_even_t1_rate")   # T-2261: the advisory line's "vs X% needed"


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
# session recorder (backtest/tools/live_session_recorder.py, one read a minute) logs each new row's identity and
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
    from ideas.ideas import monitor as _plain_mon, plain_facts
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
    # T-2243: no `reason` (the case file's "Backtest gate" line takes it from the full record on GET /inbox/{event_id})
    "backtest_gate": ("verdict", "code", "mode", "routing", "family", "cell", "view"),
    # T-1357 contract: the held card carries its compact figures (payload.backtest_hold.figures); `reason` only when it
    # has no figures (desk-rows.js backtestHoldLine says "numbers not in this answer (reason)"), DESK_HELD_LIST_CUT
    "backtest_hold": ("family", "code", "reason", "status", "gate", "mode", "figures", "n", "t1_rate",
                      "break_even_rate", "expectancy_after_costs", "stressed", "as_of"),
}
# T-2243 (live 29 Oct 12:36: view=desk 416,924 B with 89 held cards, ~4 KB each, budget 400,000 B): what else a held card
# carried that its list card never shows (pinned by test_t2243_desk_held_list):
# - no reader in mia/web at all: the market-alignment block (~455 B), the side-cap block, the late-detection block
#   (~200 B), the display quote's own bookkeeping (display_only, age_s, source, read, cache_age_s);
# - read only by the case file, which takes the card's full records from GET /inbox/{event_id} when it opens
#   (desk-model.js withCaseDetail: payload.detail / backtest_gate / backtest_hold, plain, idea_status): every idea reason
#   after the first (the list's basis line reads the first), the hold reason next to its figures, three figures the held
#   line never shows (the interval and the session count), the plain block's next step and rupees (the list card draws
#   its four answers and the chase warning), the status reason (the held chip's tooltip is the card's own backtest line).
# The default /monitor body keeps everything; the lanes and their rows are not changed (T-1972).
DESK_HELD_LIST_CUT = {"payload": ("intraday_regime", "side_cap"),
                      "payload.detail": ("late_detection",),
                      "backtest_hold.figures": ("ci_high", "ci_low", "sessions"),
                      "quote_display": ("display_only", "age_s", "source", "read", "cache_age_s"),
                      "plain": ("next", "rs"),
                      "idea_status": ("reason",)}


def held_list_row(row: dict) -> dict:
    """T-2243: a held card of view=desk without DESK_HELD_LIST_CUT (a copy; the default body is not changed)."""
    if not isinstance(row, dict):
        return row
    out = dict(row)
    for key in ("quote_display", "plain", "idea_status"):
        if isinstance(out.get(key), dict):
            out[key] = _without(out[key], DESK_HELD_LIST_CUT[key])
    # the list counts an idea's earlier events (desk-rows.js "+n earlier events"); their ids stay, their facts are on
    # the default body
    if isinstance(out.get("earlier_events"), list):
        out["earlier_events"] = [e.get("event_id") if isinstance(e, dict) else e for e in out["earlier_events"]]
    pay = out.get("payload")
    if not isinstance(pay, dict):
        return out
    pay = _without(pay, DESK_HELD_LIST_CUT["payload"])
    detail = pay.get("detail")
    if isinstance(detail, dict):
        detail = _without(detail, DESK_HELD_LIST_CUT["payload.detail"])
        if isinstance(detail.get("reasons"), list):
            detail["reasons"] = detail["reasons"][:1]
        pay["detail"] = detail
    hold = pay.get("backtest_hold")
    if isinstance(hold, dict) and isinstance(hold.get("figures"), dict):
        hold = {k: v for k, v in hold.items() if k != "reason"}
        hold["figures"] = _without(hold["figures"], DESK_HELD_LIST_CUT["backtest_hold.figures"])
        pay["backtest_hold"] = hold
    out["payload"] = pay
    return out


# T-1578: the approval line of a HELD_BACKTEST card (approval_decision). Plain words first, then the hold's own figures
# (payload.backtest_hold, backtest_gate.hold_record); a missing figure is left out, never invented.
HELD_PREFIX = "Held by the backtest gate"


def held_override_reason(hold: dict) -> str:
    from ideas.ideas.backtest_gate import NEGATIVE_EXPECTANCY_HOLD, finite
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
            cut.append(held_list_row(row))
            continue
        pay = dict(pay)
        for part, keys in DESK_HELD_BACKTEST_KEYS.items():
            if isinstance(pay.get(part), dict):
                pay[part] = {k: pay[part][k] for k in keys if k in pay[part]}
        family = _family_of(pay)
        out = held_list_row({**row, "payload": pay})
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
                    own = _residue(m["payload"][part], shared)
                    if own:
                        m["payload"][part] = own
                    else:   # T-2243: nothing of its own (the join reads a missing part as {})
                        del m["payload"][part]
        for m in members:
            m["payload"]["backtest_family"] = family
        families[family] = entry
    return cut, families


# T-2245 (live 29 Oct 13:36: an open position row is 5-10 KB, `active` 44,704 B for 5 positions): fields of a position
# row that NO script in mia/web reads (pinned by test_t2245_desk_active_list: a reader of one fails the test). Unlike an
# entry card, a position has no detail read on open (the case file draws the row itself), so only fields with no reader
# anywhere can go; every field a list row, the case file, the KPI strip or the alert rules read stays. The rows
# themselves (which positions, their order) are never touched (T-1972); the default /monitor body keeps everything.
DESK_ACTIVE_LIST_CUT = {"": ("execution_comparison", "last_alert", "link_candidates", "levels_status", "plan_state",
                             "plan_words", "current_stop_source"),
                        "time_facts": ("information_only", "minutes_to_fo_close", "minutes_to_mis_square_off",
                                       "plan_exit_rule", "theta_label", "theta_per_day_label",
                                       "theta_to_plan_exit_pct_of_premium", "theta_to_plan_exit_r",
                                       "theta_to_plan_exit_rupees_per_lot_calendar"),
                        "evidence": ("association", "inputs_hash"),
                        "early_exit": ("not_evaluated",),
                        "verdict": ("advised_stop", "rules_basis", "rules_broken"),
                        "risk_now": ("r_multiple_basis",),
                        "exit_value": ("quote_ltp", "quote_read", "vs_ltp")}
DESK_ACTIVE_ALERT_CUT = ("latency_seconds", "retired_label")


def active_list_row(row: dict) -> dict:
    """T-2245: an open position of view=desk without DESK_ACTIVE_LIST_CUT (a copy; the default body is not changed)."""
    if not isinstance(row, dict):
        return row
    out = _without(row, DESK_ACTIVE_LIST_CUT[""])
    for key, keys in DESK_ACTIVE_LIST_CUT.items():
        if key and isinstance(out.get(key), dict):
            out[key] = _without(out[key], keys)
    if isinstance(out.get("alerts"), list):
        out["alerts"] = [_without(a, DESK_ACTIVE_ALERT_CUT) for a in out["alerts"]]
    return out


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
    if isinstance(result.get("active"), list):
        result = {**result, "active": [active_list_row(r) for r in result["active"]]}
    return {**result, "queue": queue, "view": "desk", "backtest_families": families,
            "detail": {"path": "/api/orchestrator/inbox/{event_id}", "omitted": list(DESK_DETAIL_KEYS),
                       "lanes": ["queue.items", "queue.blocked", "queue.hard_to_exit", "queue.held", "queue.notices"],
                       "trimmed": [f"{where}.{k}" for where, keys in DESK_LIST_TRIM.items() for k in keys],
                       "trimmed_lanes": ["queue.items", "queue.blocked", "queue.hard_to_exit", "queue.held",
                                         "queue.notices", "queue.watch"],
                       "backtest_families": {"lane": "queue.held", "ref": "payload.backtest_family",
                                             "kept": {p: list(k) for p, k in DESK_HELD_BACKTEST_KEYS.items()}},
                       "held_cut": {p: list(k) for p, k in DESK_HELD_LIST_CUT.items()},
                       "active_cut": {p: list(k) for p, k in DESK_ACTIVE_LIST_CUT.items()}}}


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
ALERTS_VIEW_EVIDENCE_KEYS = ("state", "reason")   # T-2513: the Trades evidence chip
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
    # T-2513: Trades > Selected trade shows the trade-evidence chip (T-1186 / T-1896: its state and reason) and offers
    # "Track with this plan" when exactly one matching idea is hinted (POST /links/adopt). Both left the Desk with its My
    # trades lane; Trades already reads this feed, so it needs no second /monitor read.
    evidence = row.get("evidence")
    if isinstance(evidence, dict):
        out["evidence"] = _pick(evidence, ALERTS_VIEW_EVIDENCE_KEYS)
    hint = row.get("hint")
    if isinstance(hint, dict) and isinstance(hint.get("idea_ids"), list):
        out["hint"] = {"idea_ids": [str(i) for i in hint["idea_ids"]]}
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


# T-2128 contract: view=dashboard carries, under the FULL body's own key names, only what the Dashboard reads
# (mia/web/components/dashboard: model.js yourDayView / toApprove / premiumFacts / itemName, template.js mySymbols /
# newsView, Dashboard.jsx buildView): the Tracker's day summary whole (closed_today), the open positions' underlyings,
# every queue.items row's name / entry / live quote / premium_chase check, counts and the reasons. The default body
# (~600-700 KB with the held lane's evidence) stays for its other readers (probe, smoke); the lanes are not changed.
DASHBOARD_VIEW_TOP_KEYS = ("mode", "as_of", "counts", "active_reason", "closed_today")
DASHBOARD_VIEW_ACTIVE_KEYS = ("position_id", "key", "underlying", "symbol", "tradingsymbol", "quote_age_seconds",
                              "quote_state")   # quote age / state: the snapshot ages every view's active rows
DASHBOARD_VIEW_QUEUE_KEYS = ("event_id", "symbol", "title", "segment")
DASHBOARD_VIEW_CONTRACT_KEYS = ("display_name", "tradingsymbol", "underlying")
DASHBOARD_VIEW_QUOTE_KEYS = ("ask", "ltp", "bid", "as_of")
DASHBOARD_VIEW_CHECK_KEYS = ("name", "status", "limit")
DASHBOARD_VIEW_CHECKS = ("premium_chase",)


def _dashboard_queue_row(item: dict) -> dict:
    out = _pick(item, DASHBOARD_VIEW_QUEUE_KEYS)
    pay = item.get("payload")
    if isinstance(pay, dict):
        out["payload"] = _pick(pay, ("price",))
        if isinstance(pay.get("contract"), dict):
            out["payload"]["contract"] = _pick(pay["contract"], DASHBOARD_VIEW_CONTRACT_KEYS)
    if isinstance(item.get("liquidity"), dict):
        out["liquidity"] = _pick(item["liquidity"], DASHBOARD_VIEW_QUOTE_KEYS)
    gate = item.get("risk_gate")
    if isinstance(gate, dict):
        out["risk_gate"] = {"checks": [_pick(c, DASHBOARD_VIEW_CHECK_KEYS) for c in gate.get("checks") or []
                                       if isinstance(c, dict) and c.get("name") in DASHBOARD_VIEW_CHECKS]}
    return out


def dashboard_view(result: dict) -> dict:
    """T-2128: the /monitor body for view=dashboard (the Dashboard's monitorDashboard read): DASHBOARD_VIEW_* above.
    `active` null stays null (Tracker unreadable); the other queue lanes and every card's evidence are left out. Same
    build as every other view; nothing in the build is changed."""
    queue = result.get("queue") or {}
    active = result.get("active")
    return {**_pick(result, DASHBOARD_VIEW_TOP_KEYS), "view": "dashboard",
            "active": [_pick(r, DASHBOARD_VIEW_ACTIVE_KEYS) for r in active if isinstance(r, dict)]
            if isinstance(active, list) else active,
            "queue": {"items": [_dashboard_queue_row(i) for i in queue.get("items") or [] if isinstance(i, dict)]}}


def shape_monitor(result: dict, view: str | None) -> dict:
    """T-1380: one view of a /monitor build as the JSON-able dict FastAPI would encode (jsonable_encoder)."""
    shaped = (desk_view(result) if view == "desk" else alerts_view(result) if view == "alerts"
              else dashboard_view(result) if view == "dashboard" else result)
    if view in ("alerts", "dashboard"):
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
_ANNOT_CONFIG: dict = {"at": 0.0, "value": None}
