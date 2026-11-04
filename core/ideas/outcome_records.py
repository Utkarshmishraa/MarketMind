"""T-2642 (owner mandate Part 4.3 + Part 6, alert outcome intelligence): ONE outcome record per idea of a session, its
lifecycle outcome state and its failure reasons. Decision support only: nothing here gates, sizes, routes, approves or
orders anything; no live rule reads it.

One source of truth, extended, never copied:
* the idea, its stable id and its immutable event history (WATCHLIST -> APPROACHING -> IDEA -> ACTIVATED -> exits) are
  the idea store's append-only ``idea_events`` (IdeaStore.save_ideas stamps, at signal time, the regime, the risk gate,
  the backtest gate verdict, the market-now judgement, the intraday regime, the direction conflict, the side cap and the
  loss-filter checks on the entry event);
* how it ended (R, rupees, exit) is the session outcomes read model (ideas/session_outcomes.build_row) and the paper
  result is the ONE paper ledger row (ideas/paper_ledger.py: its fills, costs and provenance);
* the alert's quote at signal time is the journal (idea_alert_snapshots when first shown, idea_card_verdicts when
  queued: bid / ask / spread / quote age / verdict), and why an entry did not reach the owner is idea_notify_log.
This module copies those stored facts into one row per idea (``idea_outcome_records``, a table of the paper-ledger
file, the alert_review / paper_replay precedent) and adds only what no store holds: the lifecycle state, the state path
and the failure reasons. Nothing is re-simulated; a fact that was not stored at signal time stays null.

Lifecycle states (``STATES``, exactly the mandate's list). An idea that never triggered is never a win or a loss
(NEVER_TRIGGERED / INVALIDATED_BEFORE_ENTRY / FILTERED_OUT / EXPIRED carry no result), and an idea is never a winner
before its horizon completes (an open idea is PAPER_OPEN; an untriggered idea of an unfinished session keeps its last
stage). "Horizon complete" for an intraday idea is the session's bars being final (shared.session.settled_since: an
unverified day is not complete, fail closed); a positional idea completes only by its own terminal event.

Failure reasons (``FAILURES``): a controlled, expandable list assigned by deterministic rules (``RULES``) from the
record's stored facts, several per idea allowed; the cuts are config/alert_review.yaml ``outcomes`` (UNCALIBRATED,
review labels like the T-1343 flaw tags). A rule whose input was not stored never fires (a missing fact is never a
reason); IV_CRUSH needs an implied-volatility change no store records yet, so it stays silent until one does.

Batch job (config/batches.yaml ``outcome_records``, after paper_ledger and alert_review):
    python -m ideas.outcome_records --session YYYY-MM-DD
It writes the session's records, then the daily and weekly research summaries (ideas/performance.py) into the same
file. Idempotent per session. Exit 2 = configuration / missing input (idea database not found): not retried (T-930).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime
from pathlib import Path

import yaml

from shared.contracts.event_kinds import STOP_HIT_KINDS, closes_idea
from ideas import clock as clk
from ideas.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA_VERSION = "outcome_records/1"
EXIT_CONFIG_ERROR = 2
CUTS_FILE = Path(__file__).resolve().parents[1] / "config" / "alert_review.yaml"

# ── lifecycle states (owner mandate Part 4.3, exactly this list) ──────────────────────────────────────────────────
STATES = {
    "GENERATED": "generated", "FILTERED_OUT": "filtered out", "WATCH_ONLY": "watch only", "APPROACHING": "approaching",
    "TRIGGERED": "triggered", "READY_FOR_REVIEW": "ready for review", "PAPER_OPEN": "paper open",
    "TARGET_HIT": "target hit", "STOP_HIT": "stop hit", "MANAGED_PROFIT_EXIT": "managed profitable exit",
    "MANAGED_LOSS_EXIT": "managed losing exit", "TIME_EXIT": "time exit", "NEVER_TRIGGERED": "never triggered",
    "INVALIDATED_BEFORE_ENTRY": "invalidated before entry", "MISSED_LATE": "missed (late)", "EXPIRED": "expired",
    "UNSCORABLE_DATA": "unscorable (data)",
}
# states that carry a result (the idea traded on paper and its horizon completed)
SCORED_STATES = frozenset({"TARGET_HIT", "STOP_HIT", "MANAGED_PROFIT_EXIT", "MANAGED_LOSS_EXIT", "TIME_EXIT",
                           "MISSED_LATE"})
UNTRIGGERED_STATES = frozenset({"GENERATED", "FILTERED_OUT", "WATCH_ONLY", "APPROACHING", "READY_FOR_REVIEW",
                                "NEVER_TRIGGERED", "INVALIDATED_BEFORE_ENTRY", "EXPIRED"})

# ── failure reasons (controlled vocabulary; add a code here and a rule in RULES) ─────────────────────────────────────
FAILURES = {
    "FALSE_BREAKOUT": "false breakout: stopped soon after the entry, never really in favour",
    "NO_FOLLOW_THROUGH": "no follow-through: never moved far enough in favour to reach a target",
    "ENTRY_TOO_LATE": "entry too late: the trigger came long after the level was crossed",
    "MARKET_MOVED_AGAINST": "the market moved against the idea at once",
    "CHOPPY_RANGE": "choppy / range-bound market",
    "POOR_REWARD_RISK": "poor reward to risk at the signal (target 1 too close for the stop)",
    "PREMIUM_TOO_HIGH": "premium too high: the paper fill was well above the card's entry",
    "THETA_DECAY": "theta decay: an option held a long time without moving, closed at a loss",
    "IV_CRUSH": "implied volatility fell after the entry",
    "WIDE_SPREAD": "wide bid/ask spread at the alert",
    "POOR_LIQUIDITY": "poor liquidity at the alert",
    "STALE_QUOTE": "the alert's quote was old",
    "SLIPPAGE": "the stop filled beyond the planned stop",
    "STOP_BEFORE_TARGET": "was in favour, then stopped before target 1",
    "WRONG_REGIME": "against the market regime at the signal",
    "DATA_GAP": "data gap: the result cannot be scored from the stored evidence",
    "MISSED_DELAYED": "the alert arrived too late to act on (missed)",
}
LOSS_STATES = frozenset({"STOP_HIT", "MANAGED_LOSS_EXIT", "TIME_EXIT", "MISSED_LATE"})
INTRADAY_HORIZONS = ("OPTION", "INTRADAY")
READY_STATUSES = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "LAPSED")   # inbox: the card was approvable
WATCH_STATUSES = ("INFO_ONLY", "HELD_BACKTEST", "ALERT_ONLY")
_PRE_ENTRY_STAGES = {"WATCHLIST": "WATCH_ONLY", "APPROACHING": "APPROACHING"}
_INVALIDATED = {"UNDERLYING_INVALIDATION", "PREMIUM_BELOW_STOP"}
THIN_VERDICTS = ("THIN", "ILLIQUID", "NO_DEPTH", "WIDE")

TABLE = """
CREATE TABLE IF NOT EXISTS idea_outcome_records (
  idea_id TEXT PRIMARY KEY, session TEXT NOT NULL, provenance TEXT NOT NULL, store_provenance TEXT,
  family TEXT, side TEXT, kind TEXT, horizon TEXT, symbol TEXT, tradingsymbol TEXT, timeframe_minutes INTEGER,
  rule_version TEXT, config_id TEXT, code_commit TEXT, signal_at TEXT, signal_detected_at TEXT, triggered_at TEXT,
  entry REAL, stop REAL, targets_json TEXT NOT NULL DEFAULT '[]', reward_risk_t1 REAL,
  regime_label TEXT, regime_json TEXT, quote_json TEXT, confirmations_json TEXT NOT NULL DEFAULT '{}',
  contradictions_json TEXT NOT NULL DEFAULT '[]', watch_reason TEXT, filter_reason TEXT, backtest_json TEXT,
  paper_status TEXT NOT NULL, entry_fill_basis TEXT, state TEXT NOT NULL, path_json TEXT NOT NULL,
  horizon_complete INTEGER NOT NULL, outcome TEXT, exit_type TEXT, exit_at TEXT, gross_r REAL, net_r REAL,
  net_rupees_1_lot REAL, costs_rupees_1_lot REAL, mfe_r REAL, mae_r REAL, minutes_to_outcome REAL,
  failures_json TEXT NOT NULL DEFAULT '[]', chart_json TEXT, stages_json TEXT NOT NULL DEFAULT '[]',
  built_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idea_outcome_records_session ON idea_outcome_records(session);
CREATE INDEX IF NOT EXISTS idea_outcome_records_type ON idea_outcome_records(family, side, kind);
CREATE TABLE IF NOT EXISTS research_summaries (
  kind TEXT NOT NULL CHECK (kind IN ('daily','weekly')), period TEXT NOT NULL, session TEXT NOT NULL,
  built_at TEXT NOT NULL, body_json TEXT NOT NULL, PRIMARY KEY (kind, period));
"""
COLUMNS = ("idea_id", "session", "provenance", "store_provenance", "family", "side", "kind", "horizon", "symbol",
           "tradingsymbol", "timeframe_minutes", "rule_version", "config_id", "code_commit", "signal_at",
           "signal_detected_at", "triggered_at", "entry", "stop", "targets_json", "reward_risk_t1", "regime_label",
           "regime_json", "quote_json", "confirmations_json", "contradictions_json", "watch_reason", "filter_reason",
           "backtest_json", "paper_status", "entry_fill_basis", "state", "path_json", "horizon_complete", "outcome",
           "exit_type", "exit_at", "gross_r", "net_r", "net_rupees_1_lot", "costs_rupees_1_lot", "mfe_r", "mae_r",
           "minutes_to_outcome", "failures_json", "chart_json", "stages_json", "built_at")
JSON_COLUMNS = ("targets_json", "regime_json", "quote_json", "confirmations_json", "contradictions_json",
                "backtest_json", "path_json", "failures_json", "chart_json", "stages_json")


def ensure_schema(conn) -> None:
    conn.executescript(TABLE)


def load_cuts(path: Path = CUTS_FILE) -> dict:
    """config/alert_review.yaml ``outcomes`` (raises when missing: the job's config error)."""
    return dict((yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})["outcomes"])


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _at(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


# ── signal-time facts (read from what the stores recorded then; never recomputed) ─────────────────────────────────
def _events(idea: dict) -> list[dict]:
    return sorted((e for e in idea.get("events") or [] if not e.get("void_reason")),
                  key=lambda e: (str(e.get("at") or ""), str(e.get("event_id") or "")))


def entry_card_event(events: list[dict]) -> dict | None:
    """The event that announced or opened the entry: ACTIVATED, else NEW_IDEA, else the IDEA card."""
    for kind in ("ACTIVATED", "NEW_IDEA", "IDEA"):
        found = next((e for e in events if e.get("type") == kind), None)
        if found is not None:
            return found
    return None


def confirmations(event: dict | None) -> dict:
    """{name: {passed, why}} of the checks stamped on the entry event: each loss filter (T-1006), the market now
    (T-2689: WITH passes; AGAINST / UNKNOWN fail; MIXED neither), the intraday regime (T-1354) and the backtest gate
    verdict (ELIGIBLE passes)."""
    detail = (event or {}).get("detail") or {}
    out: dict[str, dict] = {}
    for name, check in (((detail.get("loss_filters") or {}).get("checks")) or {}).items():
        if isinstance(check, dict) and "passed" in check:
            out[f"loss_filter:{name}"] = {"passed": bool(check["passed"]), "why": check.get("why")}
    market = detail.get("market_now")
    if isinstance(market, dict) and market.get("alignment"):
        align = market["alignment"]
        out["market_now"] = {"passed": True if align == "WITH" else None if align == "MIXED" else False,
                             "why": market.get("label") or align}
    intraday = (detail.get("evidence") or {}).get("intraday_regime")
    if isinstance(intraday, dict) and intraday.get("alignment"):
        align = intraday["alignment"]
        out["intraday_regime"] = {"passed": True if align == "WITH" else False if align == "AGAINST" else None,
                                  "why": intraday.get("label") or align}
    gate = detail.get("backtest_gate")
    if isinstance(gate, dict) and gate.get("verdict"):
        out["backtest_gate"] = {"passed": gate["verdict"] == "ELIGIBLE", "why": gate.get("reason") or gate["verdict"]}
    # T-2642 (mandate Part 4.1-4.2): one row per independent indicator group (ideas/ideas/confirmation.py, stamped at
    # signal time): CONFIRMS passes, CONTRADICTS fails, MIXED neither; a group with no data or stale data was not
    # measured, so it is left out (never counted as a pass or a fail)
    block = detail.get("confirmation")
    for name, group in ((block.get("groups") or {}) if isinstance(block, dict) else {}).items():
        verdict = (group or {}).get("verdict")
        if verdict in ("CONFIRMS", "CONTRADICTS", "MIXED"):
            out[f"group:{name}"] = {"passed": {"CONFIRMS": True, "CONTRADICTS": False}.get(verdict),
                                    "why": f"{group.get('label') or name} {verdict.lower()}: {group.get('text') or ''}"}
    return out


def contradictions(event: dict | None, checks: dict) -> list[str]:
    """Plain facts that spoke against the idea at the signal: a failed check, an opposite-direction idea live on the
    same underlying (T-1353), the same-side cap (T-2014)."""
    detail = (event or {}).get("detail") or {}
    evidence = detail.get("evidence") or {}
    out = [f"{name}: {c.get('why') or 'failed'}" for name, c in sorted(checks.items())
           if c.get("passed") is False and name != "backtest_gate"]
    conflict = evidence.get("direction_conflict")
    if isinstance(conflict, dict):
        out.append(f"direction conflict: {conflict.get('label') or conflict.get('other_word') or 'opposite idea live'}")
    cap = evidence.get("side_cap")
    if isinstance(cap, dict) and cap.get("capped"):
        out.append(f"side cap: {cap.get('label') or 'too many open ideas on this side'}")
    return out


def watch_reason(event: dict | None, card: dict | None) -> str | None:
    """Why an entry was shown as watch only (stored at signal time), else None."""
    detail = (event or {}).get("detail") or {}
    evidence = detail.get("evidence") or {}
    market = detail.get("market_now")
    if isinstance(market, dict) and market.get("held"):
        return market.get("label") or "market direction against the idea or unknown"
    conf = detail.get("confirmation")   # T-2642: the trend group contradicted the entry (or was not checked)
    if isinstance(conf, dict) and conf.get("watch"):
        return str(conf["watch"])
    intraday = evidence.get("intraday_regime")
    if isinstance(intraday, dict) and intraday.get("held"):
        return intraday.get("label") or "against the intraday regime"
    cap = evidence.get("side_cap")
    if isinstance(cap, dict) and cap.get("capped"):
        return cap.get("label") or "same-side cap"
    if detail.get("backtest_hold") is not None:
        return "held by the backtest gate"
    if (card or {}).get("status") in WATCH_STATUSES:
        reasons = ((card.get("at_queue") or {}).get("approval_reasons") or [])
        return "; ".join(str(r) for r in reasons) or f"shown as information only ({card['status'].lower()})"
    return None


def quote_at_signal(card: dict | None) -> dict | None:
    """The alert's quote: first shown (idea_alert_snapshots) and when queued (idea_card_verdicts), as stored."""
    if not card:
        return None
    shown, queued = card.get("at_alert") or {}, card.get("at_queue") or {}
    if not shown and not queued:
        return None
    pick = lambda k: shown.get(k) if shown.get(k) is not None else queued.get(k)   # noqa: E731
    return {"bid": _num(pick("bid")), "ask": _num(pick("ask")), "ltp": _num(pick("ltp")),
            "spread_pct": _num(pick("spread_pct")), "quote_as_of": pick("quote_as_of"),
            "quote_age_s": _num(queued.get("quote_age_s")), "verdict": pick("quote_verdict"),
            "source": pick("quote_source"), "missing_reason": pick("quote_missing_reason"),
            "volume_lots": _num(queued.get("volume_lots")), "oi_lots": _num(queued.get("oi_lots"))}


def record_provenance(row: dict, paper: dict | None, quote: dict | None) -> str:
    """REAL_OPTION / MODELLED / EQUITY / REPLAY / TEST. An option is REAL_OPTION when a recorded quote priced it (the
    paper entry fill ALERT_QUOTE / TAPE, else a bid / ask stored with the alert), MODELLED otherwise."""
    store = str(row.get("provenance") or "").upper()
    if store == "REPLAY":
        return "REPLAY"
    if store in ("SIMULATED", "DEMO", "TEST", "MOCK"):
        return "TEST"
    if str(row.get("kind") or "").upper() != "OPTION":
        return "EQUITY"
    basis = (paper or {}).get("entry_fill_basis")
    if basis in ("ALERT_QUOTE", "TAPE"):
        return "REAL_OPTION"
    if basis is None and quote and (quote.get("bid") or quote.get("ask")):
        return "REAL_OPTION"
    return "MODELLED"


# ── lifecycle ────────────────────────────────────────────────────────────────────────────────────────────────────
def terminal_state(row: dict, paper: dict | None) -> str | None:
    """The result state of an entered idea whose position closed, else None (still open)."""
    exit_type = row.get("exit_type")
    if not exit_type or row.get("outcome") == "OPEN":
        return None
    net = _num((paper or {}).get("net_r"))
    result = net if net is not None else _num(row.get("r_multiple"))
    if exit_type in ("TIME_EXIT", "EXPIRY_EXIT"):
        return "TIME_EXIT"
    if exit_type == "TARGET_HIT" or (exit_type.startswith("TARGET_") and exit_type.endswith("_HIT")):
        return "TARGET_HIT"
    if exit_type == "STOP_HIT" and row.get("outcome") == "STOP_FIRST" and \
            (row.get("exit_reason") or "") != "underlying invalidation exit":
        return "STOP_HIT"
    if exit_type in STOP_HIT_KINDS or exit_type == "STOP_HIT":   # trailed / after T1 / invalidation exit: managed
        if result is None:
            return None
        return "MANAGED_PROFIT_EXIT" if result > 0 else "MANAGED_LOSS_EXIT"
    return None


def horizon_complete(idea: dict, events: list[dict], session: date, settled: datetime | None) -> bool:
    """The idea's horizon is over: a terminal status, or (intraday horizon) the session's bars are final."""
    if any(closes_idea(e.get("type") or "", (e.get("detail") or {}).get("final")) for e in events):
        return True
    if idea.get("status") in ("CLOSED", "EXPIRED", "CANCELLED", "WITHDRAWN"):
        return True
    if str(idea.get("horizon") or "") in INTRADAY_HORIZONS:
        return settled is not None and settled.date() >= session
    return False


def lifecycle(idea: dict, events: list[dict], row: dict, paper: dict | None, notify: dict[str, dict],
              cards: dict[str, dict], complete: bool) -> tuple[str, list[str]]:
    """(state, path): the idea's current or final state and every state it passed through, in order."""
    path = ["GENERATED"]

    def step(state: str) -> None:
        if path[-1] != state:
            path.append(state)

    entered = row.get("outcome") not in (None, "NOT_ENTERED")
    missed = any((notify.get(e.get("event_id")) or {}).get("reason") == "missed_entry" for e in events)
    filtered = None
    for event in events:
        kind = event.get("type") or ""
        log = notify.get(event.get("event_id")) or {}
        card = cards.get(event.get("event_id"))
        if kind in _PRE_ENTRY_STAGES:
            step(_PRE_ENTRY_STAGES[kind])
        elif kind in ("IDEA", "NEW_IDEA", "ACTIVATED"):
            if log and not log.get("shown") and log.get("reason") not in (None, "missed_entry"):
                filtered = log.get("reason")
            elif watch_reason(event, card) is not None:
                step("WATCH_ONLY")
            elif (card or {}).get("status") in READY_STATUSES:
                step("READY_FOR_REVIEW")
            if kind in ("ACTIVATED", "NEW_IDEA") and entered:
                step("TRIGGERED")
        elif kind == "IDEA_CANCELLED" and not entered:
            reason = (event.get("detail") or {}).get("reason")
            if reason == "LOSS_FILTER":
                return "FILTERED_OUT", path + ["FILTERED_OUT"]
            if reason in _INVALIDATED or reason is None:
                return "INVALIDATED_BEFORE_ENTRY", path + ["INVALIDATED_BEFORE_ENTRY"]
        elif kind == "IDEA_WITHDRAWN" and not entered:
            return "INVALIDATED_BEFORE_ENTRY", path + ["INVALIDATED_BEFORE_ENTRY"]
    if not entered:
        if filtered is not None:
            return "FILTERED_OUT", path + ["FILTERED_OUT"]
        if missed:
            return "MISSED_LATE", path + ["MISSED_LATE"]
        expired = next((e for e in events if e.get("type") == "IDEA_EXPIRED"), None)
        if expired is not None:
            why = str((expired.get("detail") or {}).get("reason") or "")
            final = "NEVER_TRIGGERED" if "did not trade" in why or path[-1] == "READY_FOR_REVIEW" else "EXPIRED"
            return final, path + [final]
        if any(e.get("type") == "TRACKING_ENDED" for e in events):
            return "EXPIRED", path + ["EXPIRED"]
        if complete:
            return "NEVER_TRIGGERED", path + ["NEVER_TRIGGERED"]
        return path[-1], path
    if not row.get("levels_valid", True):
        return "UNSCORABLE_DATA", path + ["UNSCORABLE_DATA"]
    step("PAPER_OPEN")
    end = terminal_state(row, paper)
    if end is None:
        ended_untracked = any(e.get("type") == "TRACKING_ENDED" for e in events)
        if ended_untracked or (complete and row.get("outcome") != "OPEN"):
            return "UNSCORABLE_DATA", path + ["UNSCORABLE_DATA"]
        return "PAPER_OPEN", path
    if missed:   # traded on paper, but the owner's card came too late: the result is kept, the state says missed
        return "MISSED_LATE", path + [end, "MISSED_LATE"]
    return end, path + [end]


# ── failure reasons (deterministic rules over the record; several allowed) ──────────────────────────────────────
def _is_loss(rec: dict) -> bool:
    net = _num(rec.get("net_r"))
    return rec["state"] in LOSS_STATES and (net is None or net < 0) and rec["state"] != "TARGET_HIT"


def _mfe(rec: dict) -> float | None:
    return _num(rec.get("mfe_r"))


def _r_false_breakout(rec, cuts):
    minutes, mfe = _num(rec.get("minutes_to_outcome")), _mfe(rec)
    return (rec["state"] == "STOP_HIT" and minutes is not None and mfe is not None
            and minutes <= cuts["quick_stop_minutes"] and cuts["against_max_mfe_r"] < mfe < cuts["false_breakout_max_mfe_r"])


def _r_no_follow_through(rec, cuts):
    mfe = _mfe(rec)
    return (_is_loss(rec) and rec["state"] != "STOP_HIT" and mfe is not None
            and mfe < cuts["follow_through_min_mfe_r"])


def _r_entry_too_late(rec, cuts):
    lag = _num((rec.get("facts") or {}).get("cross_to_activated_min"))
    return _is_loss(rec) and lag is not None and lag > cuts["late_trigger_minutes"]


def _r_moved_against(rec, cuts):
    mfe = _mfe(rec)
    return _is_loss(rec) and mfe is not None and mfe <= cuts["against_max_mfe_r"]


def _r_choppy(rec, cuts):
    return _is_loss(rec) and str(rec.get("regime_label") or "") in ("RANGE", "LOW_VOLATILITY", "CHOPPY")


def _r_poor_rr(rec, cuts):
    rr = _num(rec.get("reward_risk_t1"))
    return _is_loss(rec) and rr is not None and rr < cuts["min_reward_risk"]


def _r_premium_high(rec, cuts):
    fill, entry = _num((rec.get("facts") or {}).get("entry_fill")), _num(rec.get("entry"))
    return (_is_loss(rec) and rec.get("kind") == "OPTION" and fill is not None and entry
            and 100 * (fill - entry) / entry > cuts["premium_chase_pct"])


def _r_theta(rec, cuts):
    minutes = _num(rec.get("minutes_to_outcome"))
    return (rec["state"] == "TIME_EXIT" and _is_loss(rec) and rec.get("kind") == "OPTION"
            and str(rec.get("side") or "BUY") == "BUY" and minutes is not None and minutes >= cuts["theta_hold_minutes"])


def _r_iv_crush(rec, cuts):
    change = _num((rec.get("facts") or {}).get("iv_change_pct"))   # no store records it yet: silent until one does
    return _is_loss(rec) and change is not None and change <= cuts["iv_crush_pct"]


def _r_wide_spread(rec, cuts):
    spread = _num((rec.get("quote") or {}).get("spread_pct"))
    return _is_loss(rec) and spread is not None and spread > cuts["wide_spread_pct"]


def _r_liquidity(rec, cuts):
    verdict = str((rec.get("quote") or {}).get("verdict") or "").upper()
    return _is_loss(rec) and verdict in THIN_VERDICTS


def _r_stale(rec, cuts):
    age = _num((rec.get("quote") or {}).get("quote_age_s"))
    return _is_loss(rec) and age is not None and age > cuts["stale_quote_seconds"]


def _r_slippage(rec, cuts):
    beyond = _num((rec.get("facts") or {}).get("r_beyond_stop"))
    return beyond is not None and beyond > cuts["slippage_r"]


def _r_stop_before_target(rec, cuts):
    mfe = _mfe(rec)
    return rec["state"] == "STOP_HIT" and mfe is not None and mfe >= cuts["stop_before_target_min_mfe_r"]


def _r_wrong_regime(rec, cuts):
    checks = rec.get("confirmations") or {}
    return _is_loss(rec) and any((checks.get(k) or {}).get("passed") is False for k in ("market_now", "intraday_regime"))


def _r_data_gap(rec, cuts):
    return rec["state"] == "UNSCORABLE_DATA"


def _r_missed(rec, cuts):
    return rec["state"] == "MISSED_LATE" or "MISSED_LATE" in (rec.get("path") or [])


RULES = {"FALSE_BREAKOUT": _r_false_breakout, "NO_FOLLOW_THROUGH": _r_no_follow_through,
         "ENTRY_TOO_LATE": _r_entry_too_late, "MARKET_MOVED_AGAINST": _r_moved_against, "CHOPPY_RANGE": _r_choppy,
         "POOR_REWARD_RISK": _r_poor_rr, "PREMIUM_TOO_HIGH": _r_premium_high, "THETA_DECAY": _r_theta,
         "IV_CRUSH": _r_iv_crush, "WIDE_SPREAD": _r_wide_spread, "POOR_LIQUIDITY": _r_liquidity,
         "STALE_QUOTE": _r_stale, "SLIPPAGE": _r_slippage, "STOP_BEFORE_TARGET": _r_stop_before_target,
         "WRONG_REGIME": _r_wrong_regime, "DATA_GAP": _r_data_gap, "MISSED_DELAYED": _r_missed}


def failure_reasons(rec: dict, cuts: dict) -> list[str]:
    """Every failure code whose rule holds for ``rec`` (FAILURES order). An idea that never triggered gets none: it
    did not fail, it did not trade (a missed or unscorable one still says why)."""
    if rec["state"] in UNTRIGGERED_STATES:
        return []
    return [code for code in FAILURES if RULES[code](rec, cuts)]


# ── one record ───────────────────────────────────────────────────────────────────────────────────────────────────
def chart_ref(row: dict) -> dict | None:
    """What the existing alert -> chart link needs (web lib/desk-logic/desk-review.js momentHref): the record keeps
    the fields, the page builds the link with that one function."""
    at = row.get("entry_at") or row.get("triggered_at")
    if not row.get("symbol") or not at:
        return None
    return {"symbol": row.get("symbol"), "tradingsymbol": row.get("tradingsymbol"), "strike": row.get("strike"),
            "option_type": row.get("option_type"), "entry_at": at, "entry": row.get("entry"), "stop": row.get("stop"),
            "targets": row.get("targets") or []}


def build_record(idea: dict, row: dict, paper: dict | None, notify: dict[str, dict], session: str,
                 complete: bool, cuts: dict, built_at: str) -> dict:
    """The outcome record of one idea from its stored facts (``row``: its session_outcomes item)."""
    from ideas.ideas.service import bar_minutes
    from ideas import reward_risk
    events = _events(idea)
    cards = {c.get("event_id"): c for c in ((row.get("journal") or {}).get("cards") or [])}
    entry_ev = entry_card_event(events)
    card = cards.get((entry_ev or {}).get("event_id"))
    checks = confirmations(entry_ev)
    quote = quote_at_signal(card)
    state, path = lifecycle(idea, events, row, paper, notify, cards, complete)
    detail = (entry_ev or {}).get("detail") or {}
    stamp = (detail.get("evidence") or {})
    entry_log = notify.get((entry_ev or {}).get("event_id")) or {}
    filter_reason = next((log.get("reason") for e in events
                          if (log := notify.get(e.get("event_id"))) and not log.get("shown")
                          and log.get("reason") not in (None, "missed_entry")), None)
    if state == "FILTERED_OUT" and filter_reason is None:
        cancel = next((e for e in events if e.get("type") == "IDEA_CANCELLED"), None)
        filter_reason = ((cancel or {}).get("detail") or {}).get("why") or "loss filter"
    first = events[0] if events else {}
    lag = row.get("trigger_lag") or {}
    slip = row.get("stop_slippage") or {}
    paper = paper or {}
    rec = {
        "idea_id": row.get("idea_id"), "session": session,
        "provenance": record_provenance(row, paper or None, quote), "store_provenance": row.get("provenance"),
        "family": row.get("family") or "UNKNOWN", "side": str(row.get("side") or "BUY").upper(),
        "kind": str(row.get("kind") or "").upper(), "horizon": row.get("horizon"), "symbol": row.get("symbol"),
        "tradingsymbol": row.get("tradingsymbol"), "timeframe_minutes": bar_minutes(row.get("family"), row.get("kind")),
        "rule_version": row.get("rule_version"), "config_id": (entry_ev or first).get("config_id"),
        "code_commit": (entry_ev or first).get("code_commit"), "signal_at": first.get("at"),
        "signal_detected_at": first.get("detected_at"), "triggered_at": row.get("entry_at"),
        "entry": _num(row.get("entry")), "stop": _num(row.get("stop")), "targets": row.get("targets") or [],
        "reward_risk_t1": reward_risk.value(row.get("entry"), row.get("stop"), (row.get("targets") or [])[:1], "t1",
                                            side=row.get("side")),
        "regime_label": row.get("regime_label"),
        "regime": {"daily": stamp.get("regime") if "regime" in stamp else row.get("regime"),
                   "market_now": detail.get("market_now"), "intraday": stamp.get("intraday_regime")},
        "quote": quote, "confirmations": checks, "contradictions": contradictions(entry_ev, checks),
        "watch_reason": watch_reason(entry_ev, card), "filter_reason": filter_reason,
        "backtest": (row.get("gates") or {}).get("backtest"),
        "paper_status": paper.get("status") or "NONE", "entry_fill_basis": paper.get("entry_fill_basis"),
        "state": state, "path": path, "horizon_complete": bool(complete), "outcome": row.get("outcome"),
        "exit_type": row.get("exit_type"), "exit_at": row.get("exit_at"),
        "gross_r": _num(paper.get("gross_r")), "net_r": _num(paper.get("net_r")),
        "net_rupees_1_lot": _num(paper.get("net_rupees_1_lot")), "costs_rupees_1_lot": _num(paper.get("costs_rupees_1_lot")),
        "mfe_r": _num(row.get("mfe_r")), "mae_r": _num(row.get("mae_r")),
        "minutes_to_outcome": _num(row.get("minutes_to_outcome")),
        "chart": chart_ref(row),
        "stages": [{"event_id": e.get("event_id"), "type": e.get("type"), "at": e.get("at"),
                    "detected_at": e.get("detected_at"), "price": e.get("price")} for e in events],
        "facts": {"cross_to_activated_min": lag.get("cross_to_activated_min"), "entry_fill": paper.get("entry_fill"),
                  "r_beyond_stop": slip.get("r_beyond_stop") if slip.get("basis") else None,
                  "entry_notify": entry_log.get("reason")},
        "built_at": built_at,
    }
    if state in SCORED_STATES and rec["net_r"] is None and rec["paper_status"] != "CLOSED":
        # traded and over, but the ledger could not price it: unscorable, never a guessed result
        rec["state"], rec["path"] = "UNSCORABLE_DATA", path + ["UNSCORABLE_DATA"]
    rec["failures"] = failure_reasons(rec, cuts)
    return rec


def to_row(rec: dict) -> tuple:
    values = {**rec, "targets_json": rec["targets"], "regime_json": rec["regime"], "quote_json": rec["quote"],
              "confirmations_json": rec["confirmations"], "contradictions_json": rec["contradictions"],
              "backtest_json": rec["backtest"], "path_json": rec["path"], "failures_json": rec["failures"],
              "chart_json": rec["chart"], "stages_json": rec["stages"], "horizon_complete": int(rec["horizon_complete"])}
    return tuple(json.dumps(values[c], sort_keys=True, default=str) if c in JSON_COLUMNS and values[c] is not None
                 else values[c] for c in COLUMNS)


def from_row(row: dict) -> dict:
    out = dict(row)
    for column in JSON_COLUMNS:
        out[column[:-5]] = json.loads(out.pop(column)) if out.get(column) else None
    out["horizon_complete"] = bool(out["horizon_complete"])
    return out


# ── the session's records ──────────────────────────────────────────────────────────────────────────────────────────
def notify_rows(store, idea_ids: list[str]) -> dict[str, dict]:
    """{event_id: {shown, reason}} of idea_notify_log for these ideas (read only)."""
    ids = sorted({i for i in idea_ids if i})
    if not ids:
        return {}
    out: dict[str, dict] = {}
    with store.connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_notify_log'").fetchone():
            return {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in conn.execute(f"SELECT event_id, shown, reason FROM idea_notify_log WHERE mode=? AND idea_id IN "
                                  f"({','.join('?' * len(chunk))})", [store.mode, *chunk]):
                out[r["event_id"]] = {"shown": bool(r["shown"]), "reason": r["reason"]}
    return out


def paper_rows(ledger: PaperLedger, session: str) -> dict[str, dict]:
    if not ledger.exists():
        return {}
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_ledger'").fetchone():
            return {}
        return {r["idea_id"]: dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE session=?", (session,))}


def settled_now(now: datetime) -> datetime | None:
    import shared.session
    try:
        return shared.session.settled_since(now)
    except Exception as exc:  # noqa: BLE001 - an unreadable calendar: nothing is complete (fail closed)
        _log.warning("outcome_records_calendar_unreadable error=%s", type(exc).__name__)
        return None


def build_session(store, ledger: PaperLedger, session: date, costs_cfg: dict | None, cuts: dict,
                  now: datetime | None = None, settled=None) -> list[dict]:
    """Every idea of ``session`` as one record (read only on the idea store and the ledger)."""
    from ideas import session_outcomes
    now = now or clk.now()
    iso = session.isoformat()
    report = session_outcomes.build(store, session, costs_cfg, limit=2000, now=now)
    ideas = {i["idea_id"]: i for i in store.ideas(session=iso, limit=2000, events="full")}
    notify = notify_rows(store, list(ideas))
    paper = paper_rows(ledger, iso)
    settled = settled_now(now) if settled is None else settled
    built = now.isoformat()
    out = []
    for row in report["items"]:
        idea = ideas.get(row["idea_id"]) or {"events": []}
        complete = horizon_complete(idea, _events(idea), session, settled or None)
        out.append(build_record(idea, row, paper.get(row["idea_id"]), notify, iso, complete, cuts, built))
    return sorted(out, key=lambda r: (str(r["signal_at"] or ""), r["idea_id"]))


def write_session(ledger: PaperLedger, session: str, records: list[dict]) -> int:
    """Replace one session's records in one transaction (idempotent on the same evidence)."""
    with ledger.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM idea_outcome_records WHERE session=?", (session,))
        conn.executemany(f"INSERT INTO idea_outcome_records ({', '.join(COLUMNS)}) VALUES "
                         f"({', '.join('?' * len(COLUMNS))})", [to_row(r) for r in records])
    return len(records)


def read_records(ledger: PaperLedger, sessions: list[str] | None = None) -> list[dict]:
    """Stored records (oldest first), read only; [] before the first build."""
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_outcome_records'").fetchone():
            return []
        sql = "SELECT * FROM idea_outcome_records"
        args: list = []
        if sessions:
            sql += f" WHERE session IN ({','.join('?' * len(sessions))})"
            args = list(sessions)
        rows = [from_row(dict(r)) for r in conn.execute(sql + " ORDER BY session, signal_at, idea_id", args)]
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-2642 nightly outcome records + research summary (never an order).")
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    parser.add_argument("--ledger", default=None, help="default: the paper-ledger file of --db")
    args = parser.parse_args(argv)
    session = date.fromisoformat(args.session)
    from ideas.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    try:
        cuts = load_cuts()
    except (OSError, KeyError, TypeError, yaml.YAMLError) as exc:
        print(f"CONFIG: config/alert_review.yaml outcomes unreadable ({type(exc).__name__})", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    from ideas.ideas.store import IdeaStore
    from ideas import paper_ledger, performance
    try:
        costs_cfg = paper_ledger.load_costs_config()
    except Exception as exc:  # noqa: BLE001 - records are still written; rupee fields come from the ledger
        _log.warning("outcome_records_cost_config_unavailable error=%s", type(exc).__name__)
        costs_cfg = None
    store = IdeaStore(db, "LIVE")   # read use only
    ledger = PaperLedger(Path(args.ledger) if args.ledger else ledger_path(db))
    records = build_session(store, ledger, session, costs_cfg, cuts)
    written = write_session(ledger, session.isoformat(), records)
    summaries = performance.write_summaries(ledger, session)
    detail = (f"outcome records {session}: {written} ideas; research summary daily "
              f"{summaries['daily']['period']} + weekly {summaries['weekly']['period']}")
    paper_ledger.report_job(written, written, written, detail=detail)
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
