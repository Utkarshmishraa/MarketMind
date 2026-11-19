"""T-3975 / owner 19 Nov 2026 (the first thing he will use): "whatever trade was suggested the entire day should be available post
market on the Trades page, so we can check and analyse which worked and which failed, and the system can redo analysis, refine
and tune". The DAY TABLE: one row for EVERY idea the system raised in a session, whether it was alerted, held back, missed or not
offered, with what happened to it afterwards (our recorded bars, the paper ledger's costs) and a plain verdict.

One table, one owner (ideas): this module builds it from what the Day review already keeps (ideas/day_review.py: every idea of the
session with its paper outcome, its stages, its stop in force and the link to your own trade) plus the options lane's decisions
that never became an idea (missed, refused, no contract: record.session_setups). Nothing is re-simulated here and no number is
invented: a figure that is not stored yet is None and the row says so. The table of a finished session is stored as one file per
session beside the Day review's kept bodies (``FeedbackStore.keep_table``) so the research code reads the same rows the owner
sees (``read_stored``). Served by GET /api/ideas/day-review/table[.csv] (owner only, ideas/day_review_router.py).

Everything here is PAPER / SIMULATED unless a column says otherwise: 1 lot at the card's entry, stop and targets under the idea's
own exit rules, net after config/costs.yaml. Information only: no order, no approval, no rule change.

Verdict (``verdict``, with its plain words ``verdict_words``):
  WORKED        the idea reached target 1;
  STOPPED_OUT   it was entered and its stop was reached before target 1;
  FAILED        it was entered and ended another way at a loss after costs (a time exit, an expiry exit);
  EXPIRED       it ended without target or stop at no loss, or its entry price was never reached;
  NOT_TRADABLE  it was refused or held back for the quote (spread, open interest, volume, depth: too hard to get in and out);
  NOT_OFFERED   it was not alerted for another reason (a check, no contract, a held-back family, watch only) or was missed;
  UNDECIDED     it is still open, or its outcome is not stored yet."""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date
from typing import Any, Iterable

from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number
from shared.contracts.kite_names import INDEX_LABELS, is_index
from shared.contracts.numeric import parse_number

SCHEMA = "day_table/1"
LABEL = "PAPER / SIMULATED: 1 lot at the card's entry, stop and targets under the idea's own exit rules, net after costs"
VERDICTS = {"WORKED": "Worked", "STOPPED_OUT": "Stopped out", "FAILED": "Failed", "EXPIRED": "Expired",
            "NOT_TRADABLE": "Not tradable", "NOT_OFFERED": "Not offered", "UNDECIDED": "Not decided yet"}
DECIDED = ("WORKED", "STOPPED_OUT", "FAILED", "EXPIRED")
NOT_TRADABLE_CHECKS = frozenset({"spread", "oi", "volume", "depth"})   # option_lane.check: the quote tests
COLUMNS = ("session", "row_key", "source", "name", "kind", "rule", "signal_at", "alerted", "alert_at", "alert_lag_seconds",
           "state", "reason", "entry", "stop_in_force", "stop_note", "target_1", "target_2", "target_3", "best_price", "worst_price",
           "target_1_at", "target_2_at", "target_3_at", "stop_at", "exit_at", "exit_reason", "result_rupees_1_lot",
           "result_basis", "verdict", "verdict_words", "taken", "your_trade", "your_trade_id", "feedback", "label")


def _iso(value: Any) -> str | None:
    """A stored time as one ISO text with its offset (the stored forms differ: 'T' or a space), the text as it is when unreadable."""
    if not value:
        return None
    from ideas import clock as clk
    at = clk.parse_aware(value)
    return at.isoformat() if at is not None else str(value)


def _lag_seconds(signal_at: Any, alert_at: Any) -> float | None:
    from ideas import clock as clk
    a, b = clk.parse_aware(signal_at), clk.parse_aware(alert_at)
    return None if a is None or b is None else round(max(0.0, (b - a).total_seconds()), 1)


def _kind_words(symbol: Any, kind: Any, option_type: Any) -> str:
    option = str(kind or "").upper() == "OPTION" or str(option_type or "").upper() in ("CE", "PE")
    where = "Index" if is_index(symbol) else "Stock"
    return f"{where} option" if option else (f"{where} future" if str(kind or "").upper().startswith("FUT") else where)


def _stage_times(stages: Iterable[dict]) -> dict[str, str | None]:
    out: dict[str, str | None] = {"target_1_at": None, "target_2_at": None, "target_3_at": None, "stop_at": None}
    for s in stages or []:
        kind, at = str((s or {}).get("type") or ""), (s or {}).get("at")
        n = target_number(kind)
        if n in (1, 2, 3) and out[f"target_{n}_at"] is None:
            out[f"target_{n}_at"] = _iso(at)
        elif kind in STOP_HIT_KINDS and out["stop_at"] is None:
            out["stop_at"] = _iso(at)
    return out


def verdict_of(*, group: str | None, state: str | None, net: float | None, entered: bool, failed_check: str | None = None,
               alerted: bool = True) -> str:
    """The plain verdict of one row (see the module words). ``group``: the day review's outcome group of an idea (target, stop,
    other_exit, open, not_triggered) or None for a decision that never became an idea."""
    if state == "take_with_care" or (failed_check or "") in NOT_TRADABLE_CHECKS:
        return "NOT_TRADABLE"
    if group is None or (not alerted and group in ("not_triggered", None)):
        return "NOT_OFFERED"
    if group == "target":
        return "WORKED"
    if group == "stop":
        return "STOPPED_OUT"
    if group == "other_exit":
        return "FAILED" if net is not None and net < 0 else "EXPIRED"
    if group == "not_triggered":
        return "EXPIRED"
    return "UNDECIDED"


ALERTED_STATES = ("approved", "skipped", "pending", "expired")   # day_review.STATES: an entry card reached you
LAPSED_WORDS = "Expired, no decision"


def _verdict_words(verdict: str, state: str | None) -> str:
    """T-4272 (live review 20 Nov 2026: 'Expired before you decided' beside the verdict 'Not decided yet'): a card that lapsed
    before the owner chose is said as that; it stays UNDECIDED for the counts (its outcome is not stored), so no rate moves."""
    return LAPSED_WORDS if verdict == "UNDECIDED" and state == "expired" else VERDICTS[verdict]


def _reason_words(card: dict) -> str:
    gates = {g.get("gate"): g for g in card.get("gates") or [] if isinstance(g, dict)}
    parts = [card.get("state_words")]
    note = card.get("decision_note")
    if note:
        parts.append(str(note))
    if card.get("state") in ("held", "take_with_care") and gates.get("backtest", {}).get("words"):
        parts.append(str(gates["backtest"]["words"]) if card.get("state") == "held" else str(gates.get("liquidity", {}).get("words") or ""))
    return ". ".join(p for p in parts if p)


def card_row(session: str, card: dict) -> dict[str, Any]:
    """One row from a Day review card (an idea the system raised)."""
    from shared.contracts.kite_names import contract_name
    from shared.contracts.stop_words import stop_words
    out = card.get("outcome") or {}
    levels = card.get("levels") or {}
    targets = list(levels.get("targets") or [])
    pair = card.get("stop_pair") or {}
    stop = parse_number(pair.get("stop_now")) if pair.get("stop_now") is not None else parse_number(levels.get("stop"))
    entry = parse_number(out.get("entry")) if out.get("entry") is not None else parse_number(levels.get("entry"))
    sign = -1.0 if str(card.get("side") or "BUY").upper() == "SELL" else 1.0
    mfe, mae = parse_number(out.get("max_favourable_points")), parse_number(out.get("max_adverse_points"))
    entered = out.get("code") not in (None, "NOT_ENTERED")
    alerted = card.get("state") in ALERTED_STATES
    net = parse_number(out.get("net_rupees_1_lot"))
    verdict = verdict_of(group=out.get("group"), state=card.get("state"), net=net, entered=entered, alerted=alerted)
    if not alerted and verdict not in ("NOT_TRADABLE",):
        verdict = "NOT_OFFERED"
    own = card.get("own_trade") or {}
    fb = card.get("feedback") or {}
    ledger = out.get("basis") == "PAPER_LEDGER"
    row = {"session": session, "row_key": f"idea:{card.get('idea_id')}", "source": "idea",
           "name": contract_name(card.get("contract"), card.get("symbol")) or str(card.get("contract") or card.get("symbol") or "Idea"),
           "kind": _kind_words(card.get("symbol"), card.get("kind"), card.get("option_type")),
           "rule": _family_words(card.get("family")), "signal_at": _iso(card.get("signal_at") or card.get("time")),
           "alerted": alerted, "alert_at": _iso(card.get("shown_at")) if alerted else None, "alert_lag_seconds": None, "state": card.get("state_words"),
           "reason": _reason_words(card), "entry": entry, "stop_in_force": stop, "stop_note": stop_words(pair) if pair else "",
           "target_1": parse_number(targets[0]) if len(targets) > 0 else None,
           "target_2": parse_number(targets[1]) if len(targets) > 1 else None,
           "target_3": parse_number(targets[2]) if len(targets) > 2 else None,
           "best_price": round(entry + sign * mfe, 2) if entered and entry is not None and mfe is not None else None,
           "worst_price": round(entry - sign * mae, 2) if entered and entry is not None and mae is not None else None,
           **_stage_times(card.get("stages") or []), "exit_at": _iso(out.get("exit_at")) if entered else None,
           "exit_reason": out.get("exit_reason") if entered else ("entry price never reached" if out.get("code") == "NOT_ENTERED" else None),
           "result_rupees_1_lot": net, "result_basis": (None if net is None else "paper ledger, after costs" if ledger else
                            "session figures, before tonight's ledger"),
           "verdict": verdict, "verdict_words": _verdict_words(verdict, card.get("state")), "taken": own.get("taken"),
           "your_trade": (own.get("words") if own else None),
           "your_trade_id": str(((own.get("link") or {}).get("position_id") or (own.get("match") or {}).get("position_id") or "")) or None,
           "feedback": fb.get("verdict"), "label": LABEL}
    row["alert_lag_seconds"] = _lag_seconds(row["signal_at"], row["alert_at"])
    return row


def _family_words(family: Any) -> str:
    text = str(family or "").strip()
    return "Rule not stored" if not text else text.lower().replace("_", " ").capitalize()


def lane_row(session: str, t: dict) -> dict[str, Any]:
    """One row from an options lane decision that never became an idea: missed, refused by a check, no contract."""
    from shared.contracts.kite_names import contract_name
    from ideas.ideas.option_lane import agree
    state = str(t.get("state") or "")
    failed = str(t.get("failed_check") or "") or None
    name = contract_name(t.get("tradingsymbol"), t.get("symbol")) or " ".join(
        x for x in (INDEX_LABELS.get(str(t.get("symbol")), str(t.get("symbol") or "")), "call" if t.get("side") == "CE" else "put" if t.get("side") == "PE" else "") if x)
    verdict = "NOT_TRADABLE" if failed in NOT_TRADABLE_CHECKS else "NOT_OFFERED"
    mine = t.get("source") == agree.MY_STRATEGY
    words = {"MISSED": "Missed: it arrived too late", "NO_CONTRACT": "Not offered: no contract", "NO_LEVELS": "Not offered: no levels",
             "REFUSED": "Not offered", "ALERTED": "Decided, not sent"}.get(state, "Not offered")
    return {"session": session, "row_key": f"lane:{t.get('trigger_id')}", "source": "lane", "name": name,
            "kind": _kind_words(t.get("symbol"), "OPTION", None), "rule": agree.rule_name(t.get("source"), t.get("family"),
                                                                                         agree.strategy_names() if mine else None),
            "signal_at": _iso(t.get("bar_close_at")), "alerted": False, "alert_at": None, "alert_lag_seconds": None, "state": words,
            "reason": str(t.get("words") or ""), "entry": None, "stop_in_force": None, "stop_note": "", "target_1": None,
            "target_2": None, "target_3": None, "best_price": None, "worst_price": None, "target_1_at": None,
            "target_2_at": None, "target_3_at": None, "stop_at": None, "exit_at": None, "exit_reason": None,
            "result_rupees_1_lot": None, "result_basis": None, "verdict": verdict, "verdict_words": VERDICTS[verdict],
            "taken": None, "your_trade": None, "your_trade_id": None, "feedback": None, "label": LABEL}


def _bucket() -> dict[str, Any]:
    return {"ideas": 0, "alerted": 0, "worked": 0, "failed": 0, "decided": 0, "priced": 0, "net_total": 0.0}


def _count(b: dict, row: dict) -> None:
    b["ideas"] += 1
    b["alerted"] += int(bool(row["alerted"]))
    if row["alerted"] and row["verdict"] in DECIDED:
        b["decided"] += 1
        b["worked"] += int(row["verdict"] == "WORKED")
        b["failed"] += int(row["verdict"] in ("STOPPED_OUT", "FAILED"))
        if row["result_rupees_1_lot"] is not None:
            b["priced"] += 1
            b["net_total"] += float(row["result_rupees_1_lot"])


def _shown(b: dict) -> dict[str, Any]:
    d = b["decided"]
    return {"ideas": b["ideas"], "alerted": b["alerted"], "decided": d,
            "worked_pct": round(100.0 * b["worked"] / d, 1) if d else None,
            "failed_pct": round(100.0 * b["failed"] / d, 1) if d else None, "priced": b["priced"],
            "average_result_rupees_1_lot": round(b["net_total"] / b["priced"], 2) if b["priced"] else None}


def summary(rows: list[dict]) -> dict[str, Any]:
    """The strip: ideas, alerted, worked % and failed % of the alerted ideas that were decided, the average result per lot after
    costs over the priced ones, and the same by kind and by rule."""
    total, kinds, rules = _bucket(), defaultdict(_bucket), defaultdict(_bucket)
    for row in rows:
        _count(total, row)
        _count(kinds[row["kind"]], row)
        _count(rules[row["rule"]], row)
    counts = defaultdict(int)
    for row in rows:
        counts[row["verdict"]] += 1
    return {**_shown(total), "by_verdict": dict(counts), "by_kind": {k: _shown(v) for k, v in sorted(kinds.items())},
            "by_rule": {k: _shown(v) for k, v in sorted(rules.items())},
            "note": "Worked and failed are shares of the alerted ideas whose outcome is decided; open and not stored ones are left out."}


def build(session: str, cards: list[dict], lane_setups: list[dict] | None) -> dict[str, Any]:
    """The day's table from the Day review's cards and the lane's decisions. A lane decision whose idea is a card is that card's row,
    never a second one."""
    rows = [card_row(session, c) for c in cards or []]
    ideas = {str(c.get("idea_id")) for c in cards or []}
    rows += [lane_row(session, t) for t in lane_setups or [] if not t.get("idea_id") or str(t["idea_id"]) not in ideas]
    rows.sort(key=lambda r: (str(r.get("signal_at") or ""), r["row_key"]))
    return {"schema": SCHEMA, "label": LABEL, "session": session, "columns": list(COLUMNS), "verdicts": VERDICTS, "rows": rows,
            "summary": summary(rows)}


def csv_text(table: dict) -> str:
    """The table as CSV (one header row, the table's columns, UTF-8 text) for the owner's own analysis."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in table.get("rows") or []:
        writer.writerow(["" if row.get(c) is None else row.get(c) for c in COLUMNS])
    return out.getvalue()


def filtered(table: dict, *, kind: str | None = None, rule: str | None = None, verdict: str | None = None) -> dict:
    """The table cut to one kind, rule and / or verdict (its summary is of the cut rows)."""
    rows = [r for r in table["rows"] if (not kind or r["kind"] == kind) and (not rule or r["rule"] == rule)
            and (not verdict or r["verdict"] == verdict)]
    return {**table, "rows": rows, "summary": summary(rows), "filter": {"kind": kind, "rule": rule, "verdict": verdict}}


def stored_json(table: dict) -> str:
    return json.dumps(table, ensure_ascii=False, sort_keys=True)


def is_session(value: Any) -> bool:
    try:
        date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


KEEPABLE = ("OPEN", "HISTORY")   # day_review.period_state: from the session's F&O close on; before it the day is not finished


def session_table(store, ledger, feedback, session: "date | None", *, costs_cfg: dict | None, positions=None,
                  positions_reason: str | None = None, now=None) -> dict[str, Any]:
    """The day table of one session as the Day review sees it (the owner reads it on Trades; the nightly step stores it): the review's
    cards and the options lane's decisions of the session, with the period it is in. ``{"status": "UNAVAILABLE", "reason": ...}`` when
    there is no completed session. A lane read that fails still gives the ideas, and says the lane rows are not listed (``note``)."""
    import logging
    from ideas import day_review
    from ideas.ideas.option_lane import record
    view = day_review.view(store, ledger, feedback, session, costs_cfg=costs_cfg, positions=positions,
                           positions_reason=positions_reason, now=now, stale_ok=True)
    if view.get("status") != "OK":
        return {"status": "UNAVAILABLE", "reason": view.get("reason") or "no completed session found"}
    iso = view["session"]
    try:
        lane, lane_note = record.session_setups(store, iso), None
    except Exception as exc:   # noqa: BLE001 - the ideas still show; the lane's missed and refused rows say they are not read
        logging.getLogger(__name__).warning("day_table_lane_unreadable error=%s", type(exc).__name__)
        lane, lane_note = [], "the options lane's decisions of this session could not be read: its missed and refused rows are not listed"
    table = build(iso, view["cards"], lane)
    table.update(status="OK", period_state=view.get("period_state"), previous_session=view.get("previous_session"),
                 later_session=view.get("later_session"), outcome_basis=view.get("outcome_basis"),
                 ledger_built_at=view.get("ledger_built_at"), note=lane_note, as_of=view.get("as_of"))
    return table


def keep_after_close(store, ledger, feedback, session: "date", *, costs_cfg: dict | None, now=None) -> dict[str, Any]:
    """The after-close step (the nightly paper_ledger job, once the session's outcomes are in the ledger): store the session's day table
    (``FeedbackStore.keep_table``) so the research code reads it without anyone opening the Trades page. The page's later read of the
    same finished session replaces it with the same rows. Nothing is stored before the session's close or when there is no table;
    returns {kept, rows, reason}. A failure is the caller's to state, never hidden."""
    table = session_table(store, ledger, feedback, session, costs_cfg=costs_cfg, now=now)
    if table.get("status") != "OK":
        return {"kept": False, "rows": 0, "reason": table.get("reason")}
    if table.get("period_state") not in KEEPABLE or table.get("session") != session.isoformat():
        return {"kept": False, "rows": 0, "reason": "the session is not finished"}
    feedback.keep_table(table["session"], table)
    return {"kept": True, "rows": len(table["rows"]), "reason": None}
