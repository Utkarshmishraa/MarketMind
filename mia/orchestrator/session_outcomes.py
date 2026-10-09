"""Session outcomes read model (T-236, R-082): every idea MIA triggered on one IST session, with how it ended.

Read only. Built from the stored idea events and the WS-C ``idea_outcomes`` rows (T-252); it never re-simulates an idea,
never approves, alerts or orders anything, and never invents a number: anything that cannot be computed from the stored
evidence is ``None`` (rupees without a lot size or an exit price, R without a stop, and so on).

T-558 (review 9 Oct, F5): R and rupees are the ACTUAL result, from the idea's own closing event (a T1 touch moves the
stop to cost and books nothing, so "T1 then trailed at cost" is about 0 R, said in ``exit_reason``). The replay labeller's
policy (``replay_lab.outcomes``: the whole position leaves at the first of target 1 / stop) is reported beside it as
``counterfactual_t1_exit_*``, labelled COUNTERFACTUAL and never added to a live total. R is measured on the idea's own
traded price (option premium for option ideas, share price for equity ideas), signed by side. Rupees after costs are computed for option ideas only (``config/costs.yaml`` is a long-premium
option cost model) with the fallback slippage, because no quote spread is stored per idea.

Rows whose provenance is not LIVE (REPLAY / SIMULATED / DEMO) are listed, marked, and excluded from every live total.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime

from orchestrator.ideas.evidence import (COUNTERFACTUAL_T1_LABEL, OTHER_EXIT_TYPES, STOP_TYPES, compute_outcome,
                                         entry_event, exit_reason)
from orchestrator.ideas.level_check import levels_issue
from orchestrator.ideas.series import IST

_log = logging.getLogger(__name__)
SCHEMA = "session_outcomes/1"
LIVE = "LIVE"
OUTCOMES = ("T1_BEFORE_STOP", "STOP_FIRST", "EXPIRED", "OPEN", "NOT_ENTERED")
NOTE = ("Decision support, not orders. Outcome = first of target 1 / stop after the entry alert. R and rupees are the ACTUAL "
        "result at the idea's own exit (a T1 touch moves the stop to cost and books nothing), on the traded price; rupees "
        "are for 1 lot after costs (option ideas only, fallback slippage) and null where the evidence is missing. "
        "'If booked at T1' figures are COUNTERFACTUAL and never part of a total of what happened.")
_FLAG_KEYS = ("simulated", "demo", "mock", "replay", "test")
_NO_MONEY = {"gross_rupees_1_lot": None, "costs_rupees_1_lot": None, "net_rupees_1_lot": None}


def today_ist() -> date:
    return datetime.now(IST).date()


def provenance(idea: dict, store_mode: str, outcome_row: dict | None) -> str:
    """LIVE only when the store is the live one and nothing on the idea or its outcome row says otherwise."""
    names = {"REPLAY": "REPLAY", "TEST": "REPLAY", "SIMULATED": "SIMULATED", "MOCK": "SIMULATED", "DEMO": "DEMO"}
    for source in (store_mode, (outcome_row or {}).get("mode"), idea.get("mode")):
        found = names.get(str(source or "").upper())
        if found:
            return found
    for key in _FLAG_KEYS:
        if idea.get(key) is True:
            return names[key.upper()]
    return LIVE


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _json(text):
    try:
        return json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return None


def _gate_verdict(gate) -> dict | None:
    if not isinstance(gate, dict):
        return None
    return {"verdict": gate.get("verdict"), "code": gate.get("code"), "mode": gate.get("mode"), "reason": gate.get("reason")}


def _first_detail(events: list[dict], key: str):
    for event in events:
        value = (event.get("detail") or {}).get(key)
        if value is not None:
            return value
    return None


def classify(first_outcome: str, entered: bool, closed: bool) -> str:
    if not entered:
        return "NOT_ENTERED"
    if first_outcome == "T1":
        return "T1_BEFORE_STOP"
    if first_outcome == "STOP":
        return "STOP_FIRST"
    if first_outcome == "EXIT_OTHER" or closed:
        return "EXPIRED"
    return "OPEN"


def _exit_event(events: list[dict], first_outcome: str, entry_at) -> dict | None:
    wanted = {"T1": lambda t: t in ("TARGET_1_HIT", "TARGET_HIT"), "STOP": lambda t: t in STOP_TYPES,
              "EXIT_OTHER": lambda t: t in OTHER_EXIT_TYPES}.get(first_outcome)
    if wanted is None:
        return None
    return next((e for e in events if wanted(e["type"]) and e["at"] >= entry_at), None)


def _closing_event(events: list[dict], entry_at) -> dict | None:
    """The event that closed the position (stop, trailing stop, time / expiry exit, final target)."""
    return next((e for e in events if e["at"] >= entry_at and (
        e["type"] in STOP_TYPES | OTHER_EXIT_TYPES | {"TARGET_HIT"}
        or (e["type"].startswith("TARGET_") and (e.get("detail") or {}).get("final")))), None)


def _fail_reason(label: str, exit_event: dict | None, events: list[dict], outcome: dict) -> tuple[str | None, str | None]:
    """(code, plain text) for a failed or expired idea; None for a win, an open idea or one never entered."""
    if label not in ("STOP_FIRST", "EXPIRED"):
        return None, None
    if exit_event is None:
        code = "IDEA_EXPIRED" if any(e["type"] == "IDEA_EXPIRED" for e in events) else "CLOSED_WITHOUT_EXIT_EVENT"
        return code, "the idea closed without reaching target 1 or the stop"
    detail = exit_event.get("detail") or {}
    parts = []
    minutes = _num(outcome.get("minutes_to_outcome"))
    if minutes is not None:
        parts.append(f"{'stop' if label == 'STOP_FIRST' else 'exit'} {minutes:g} min after the entry alert")
    mfe = _num(outcome.get("mfe_r"))
    if mfe is not None:
        parts.append(f"best excursion {mfe:+.2f}R before it")
    if detail.get("reason"):
        parts.append(str(detail["reason"]).replace("_", " ").lower())
    return exit_event["type"], "; ".join(parts) or exit_event["type"].replace("_", " ").lower()


def _rupees(kind, entry, exit_price, side, lot_size, costs_cfg) -> dict:
    entry, exit_price, lot = _num(entry), _num(exit_price), _num(lot_size)
    if kind != "OPTION" or costs_cfg is None or entry is None or exit_price is None or not lot or lot <= 0:
        return dict(_NO_MONEY)
    if str(side or "BUY").upper() != "BUY":   # the costs model is long premium
        return dict(_NO_MONEY)
    try:
        from replay_lab.outcomes import costs_for
        cost = costs_for(entry, exit_price, int(lot), 1, costs_cfg)["total"]
    except Exception as exc:   # a missing / broken cost file must not fake a rupee figure
        _log.warning("session_outcomes_costs_unavailable error=%s", type(exc).__name__)
        return dict(_NO_MONEY)
    gross = (exit_price - entry) * int(lot)
    return {"gross_rupees_1_lot": round(gross, 2), "costs_rupees_1_lot": round(cost, 2),
            "net_rupees_1_lot": round(gross - cost, 2)}


def build_row(idea: dict, outcome_row: dict | None, store_mode: str, costs_cfg: dict | None) -> dict:
    events = [e for e in idea.get("events") or [] if not e.get("void_reason")]
    entry_ev = entry_event(events)
    computed = compute_outcome(idea, events, ()) if entry_ev else None
    stored = outcome_row or {}
    first = stored.get("first_outcome") or "NONE"
    if first == "NONE" and computed:
        first = computed["first_outcome"]
    closed = bool(stored.get("closed")) or bool((computed or {}).get("closed")) or idea.get("status") in ("CLOSED", "EXPIRED")
    entered = entry_ev is not None
    label = classify(first, entered, closed)
    entry = _num(stored.get("entry_price")) or _num((computed or {}).get("entry_price")) or _num(idea.get("entry"))
    stop = _num(stored.get("initial_stop"))
    if stop is None:
        stop = _num((computed or {}).get("initial_stop")) if computed else _num(idea.get("stop"))
    targets = [t for t in (idea.get("targets") or []) if _num(t) is not None]
    side = str(idea.get("side") or "BUY").upper()
    # T-335: R and rupees are never computed from incoherent initial levels (stored rows stay as evidence)
    issue = levels_issue(side, entry, stop, targets) if entered else None
    risk = abs(entry - stop) if entry is not None and stop is not None and issue is None else None
    first_ev = _exit_event(events, first, entry_ev["at"]) if entered else None   # first of T1 / stop / other exit
    close_ev = _closing_event(events, entry_ev["at"]) if entered else None       # how the idea actually ended
    exit_price = _num(close_ev["price"]) if close_ev else None
    first_price = _num(first_ev["price"]) if first_ev else None
    settled = entered and label != "OPEN"
    sign = 1 if side == "BUY" else -1

    def r_at(price):
        return round(sign * (price - entry) / risk, 3) if price is not None and entry is not None and risk else None

    r_multiple = r_at(exit_price) if settled else None
    # COUNTERFACTUAL (replay labeller policy): out at T1 if T1 traded first, otherwise the recorded exit
    cf_price = first_price if first == "T1" else exit_price
    cf_r = r_at(cf_price) if settled else None
    contract = idea.get("contract") or {}
    lot_size = contract.get("lot_size") or _first_detail(events, "lot_size")
    money = (_rupees(idea.get("kind"), entry, exit_price, side, lot_size, costs_cfg)
             if settled and issue is None else dict(_NO_MONEY))
    cf_money = (_rupees(idea.get("kind"), entry, cf_price, side, lot_size, costs_cfg)
                if settled and issue is None and cf_r is not None else dict(_NO_MONEY))
    exit_ev = first_ev
    merged = {**(computed or {}), **{k: v for k, v in stored.items() if v is not None}}
    code, why = _fail_reason(label, exit_ev, events, merged)
    gates = _json(stored.get("gates_json")) or {}
    backtest = _gate_verdict(gates.get("backtest_gate")) or _gate_verdict(_first_detail(events, "backtest_gate"))
    risk_gate = gates.get("risk_gate_at_entry")
    regime = _json(stored.get("regime_json"))
    regime = regime if isinstance(regime, dict) else None
    return {
        "idea_id": idea.get("idea_id"), "symbol": idea.get("symbol"), "tradingsymbol": contract.get("tradingsymbol"),
        "kind": idea.get("kind"), "side": side, "family": idea.get("family"),
        "provenance": provenance(idea, store_mode, stored), "status": idea.get("status"),
        "triggered_at": idea.get("entry_at"), "entry_at": entry_ev["at"] if entry_ev else None,
        "entry": entry, "stop": stop, "targets": targets, "lot_size": _num(lot_size),
        "levels_valid": issue is None, "levels_issue": issue,
        "outcome": label, "outcome_at": exit_ev["at"] if exit_ev else None,
        "minutes_to_outcome": _num(merged.get("minutes_to_outcome")),
        # T-558: what actually happened (the idea's own exit) ...
        "exit_type": close_ev["type"] if close_ev else None, "exit_at": close_ev["at"] if close_ev else None,
        "exit_price": exit_price, "exit_reason": exit_reason(close_ev, r_multiple) if close_ev else None,
        "r_multiple": r_multiple, "mfe_r": _num(stored.get("mfe_r")), "mae_r": _num(stored.get("mae_r")),
        **money,
        # ... and, separately labelled, what booking the whole position at T1 would have paid
        "counterfactual_t1_exit_r": cf_r,
        "counterfactual_t1_exit_net_rupees_1_lot": cf_money["net_rupees_1_lot"],
        "counterfactual_label": COUNTERFACTUAL_T1_LABEL if cf_r is not None else None,
        "regime": regime, "regime_label": regime.get("market_regime") if regime else None,
        "gates": {"backtest": backtest, "risk": risk_gate if isinstance(risk_gate, dict) else None},
        "failure_code": code, "failure_reason": why,
    }


def _bucket() -> dict:
    return {"entered": 0, "t1": 0, "stop_first": 0, "expired": 0, "open": 0, "net_rupees_1_lot": 0.0, "rupees_known": 0}


MIN_JUDGE_N = 20   # T-471 (04 §8): below this many decided ideas a bucket says "too few to judge", never a rate


def _hour_ist(at) -> str | None:
    try:
        moment = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        return None
    return f"{moment.astimezone(IST).hour:02d}:00"


def comparisons(live: list[dict]) -> dict:
    """T-471 (04 §8): entered live ideas compared by regime, backtest gate verdict and entry hour (IST). Each bucket
    has n (decided), T1-first, stop-first and a win rate only from MIN_JUDGE_N decided ideas. "Taken vs not" needs the
    user's own take/link per idea, which the session record does not hold yet (T-494): reported UNAVAILABLE."""
    keys = {"by_regime": lambda r: r.get("regime_label") or "UNKNOWN",
            "by_gate_verdict": lambda r: ((r.get("gates") or {}).get("backtest") or {}).get("verdict") or "NONE",
            "by_hour": lambda r: _hour_ist(r.get("entry_at")) or "UNKNOWN"}
    out: dict = {}
    for name, key in keys.items():
        buckets: dict[str, dict] = {}
        for row in live:
            if row["outcome"] in ("NOT_ENTERED", "OPEN"):
                continue
            b = buckets.setdefault(str(key(row)), {"n": 0, "t1": 0, "stop_first": 0, "expired": 0})
            b["n"] += 1
            b[{"T1_BEFORE_STOP": "t1", "STOP_FIRST": "stop_first", "EXPIRED": "expired"}[row["outcome"]]] += 1
        for b in buckets.values():
            b["win_rate"] = round(b["t1"] / b["n"], 4) if b["n"] >= MIN_JUDGE_N else None
            b["note"] = None if b["n"] >= MIN_JUDGE_N else f"too few to judge (n={b['n']}, needs {MIN_JUDGE_N})"
        out[name] = dict(sorted(buckets.items()))
    out["taken_vs_not"] = {"status": "UNAVAILABLE",
                           "reason": "the session record has no per-idea 'you took it' flag yet (T-494 journal fields)"}
    return out


def _total(rows: list[dict], key: str) -> dict:
    values = [r[key] for r in rows if _num(r.get(key)) is not None]
    return {"sum": round(sum(values), 3) if values else None, "n": len(values)}


def counterfactual_total(live: list[dict]) -> dict:
    """T-558: the policy "whole position out at T1 when T1 traded first, otherwise the recorded exit", over the live
    ideas whose counterfactual is known. COUNTERFACTUAL: shown beside the actual result, never added to it."""
    r = _total(live, "counterfactual_t1_exit_r")
    money = _total(live, "counterfactual_t1_exit_net_rupees_1_lot")
    return {"label": COUNTERFACTUAL_T1_LABEL, "r_sum": r["sum"], "n": r["n"],
            "net_rupees_1_lot": round(money["sum"], 2) if money["sum"] is not None else None, "rupees_known": money["n"]}


def summarise(rows: list[dict]) -> dict:
    live = [r for r in rows if r["provenance"] == LIVE]
    excluded: dict[str, int] = {}
    invalid_levels = sum(1 for r in live if r.get("levels_valid") is False)
    for row in rows:
        if row["provenance"] != LIVE:
            excluded[row["provenance"]] = excluded.get(row["provenance"], 0) + 1
    counts = {name: sum(r["outcome"] == name for r in live) for name in OUTCOMES}
    families: dict[str, dict] = {}
    reasons: dict[str, int] = {}
    net, known = 0.0, 0
    key_of = {"T1_BEFORE_STOP": "t1", "STOP_FIRST": "stop_first", "EXPIRED": "expired", "OPEN": "open"}
    for row in live:
        if row["outcome"] == "NOT_ENTERED":
            continue
        bucket = families.setdefault(row["family"] or "UNKNOWN", _bucket())
        bucket["entered"] += 1
        bucket[key_of[row["outcome"]]] += 1
        if row["net_rupees_1_lot"] is not None:
            bucket["net_rupees_1_lot"] = round(bucket["net_rupees_1_lot"] + row["net_rupees_1_lot"], 2)
            bucket["rupees_known"] += 1
            net, known = net + row["net_rupees_1_lot"], known + 1
        if row["failure_code"]:
            reasons[row["failure_code"]] = reasons.get(row["failure_code"], 0) + 1
    decided = counts["T1_BEFORE_STOP"] + counts["STOP_FIRST"] + counts["EXPIRED"]
    return {"realised_r": _total(live, "r_multiple"), "counterfactual_t1_exit": counterfactual_total(live),
            "t1_then_trailed_at_cost": sum(1 for r in live if r["outcome"] == "T1_BEFORE_STOP"
                                           and str(r.get("exit_reason") or "").startswith("trailed at cost")),
            "counts": {**{k.lower(): v for k, v in counts.items()}, "triggered": len(live),
                       "entered": len(live) - counts["NOT_ENTERED"]},
            "decided": decided, "win_rate": round(counts["T1_BEFORE_STOP"] / decided, 4) if decided else None,
            "net_rupees_1_lot": round(net, 2) if known else None, "rupees_known": known,
            "by_family": dict(sorted(families.items())),
            "by_reason": dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
            "excluded_from_live": excluded, "levels_invalid": invalid_levels,
            "comparisons": comparisons(live)}


def build(store, session: date | None = None, costs_cfg: dict | None = None, limit: int = 500) -> dict:
    session = session or today_ist()
    iso = session.isoformat()
    ideas = store.ideas(session=iso, limit=max(1, min(int(limit), 2000)), events="full")
    outcome_rows = {r["idea_id"]: r for r in store.outcomes(iso)}
    rows = [build_row(idea, outcome_rows.get(idea.get("idea_id")), store.mode, costs_cfg) for idea in ideas]
    rows.sort(key=lambda r: (str(r["entry_at"] or r["triggered_at"] or ""), str(r["idea_id"])))
    return {"schema": SCHEMA, "session": iso, "as_of": datetime.now(IST).isoformat(), "mode": str(store.mode).upper(),
            "summary": summarise(rows), "items": rows, "note": NOTE,
            "costs_basis": "config/costs.yaml, fallback slippage" if costs_cfg is not None
            else "costs unavailable: no rupee figures"}
