"""T-225 / T-3591: the live backtest verdict of each new entry event, read from the nightly verdict file.

The verdict is evaluated in the jobs container (``backtest.core.live_verdict``, jobs step ``backtest_verdicts`` after
the night's backtest run and certification) for every kind x family x side x symbol of the next session, and written
as the file of ``shared.contracts.backtest_verdict``. This module only reads it (T-3377: the ideas process runs no
backtest code): ``verdicts_for`` (read-only, never raises) looks each new entry event up once per
``IdeaStore.save_ideas`` call, stamps the event's id and type and the current intraday regime label on it, and the
store freezes it into the event detail and the inbox payload; nothing re-decides it later.

Fails closed: no file, a half-written or unreadable file, a file for another session or judged with other risk.yaml
backtest_gate settings is a verdict "Backtest not available" with its own data-fault code, never ELIGIBLE. D-013
(owner 12 Nov 2026: "going forward i dont want any alerts to be blocked"): a verdict never holds, routes or silences
anything; it is the labelled backtest line and chip of the card. The holding modes (enforce, enforce_negative) are
deleted; the only modes are off (no verdict) and advisory. Cards held before the switch keep their stored
HELD_BACKTEST status and their hold line (history). Decision support only: nothing here sizes, approves, routes or
places an order.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from config_cache import memo_by_stat
from ideas import clock as clk
from shared.session import IST
from shared.contracts import backtest_verdict as bv
from shared.contracts.backtest_verdict import (DATA_FAULT, DATA_FAULT_CODES, ELIGIBLE, FIGURE, HOLD, MODES,  # noqa: F401
                                               NO_EVIDENCE, NOT_APPLICABLE, TEXT, error_verdict, evidence_state,
                                               fault_verdict, finite, older_version_label, subject)
from shared.contracts.money import rupees

log = logging.getLogger(__name__)


def load_settings() -> dict:
    """risk.yaml backtest_gate and idea_gate.entry_events as one evaluation config (T-878: every threshold a fixed
    risk.yaml value; nothing derived from the owner's capital)."""
    from shared.contracts.risk_rules import load_config as risk_config
    risk, _ = risk_config()
    entry_events = (risk.get("idea_gate") or {}).get("entry_events") or []
    return {"gate": dict(risk["backtest_gate"]) if isinstance(risk.get("backtest_gate"), dict) else {},
            "entry_events": entry_events}


# T-2011: the pre-entry notices get the same verdict as an entry (a label on the notice). WATCHLIST is also in
# risk.yaml idea_gate.entry_events today; naming it here keeps it covered whatever that list says.
PRE_ENTRY_NOTICES = frozenset({"APPROACHING", "WATCHLIST"})


def gated_events(settings: dict) -> set[str]:
    """The one set of event types that get a verdict: risk.yaml idea_gate.entry_events plus the pre-entry notices."""
    return {str(e) for e in settings.get("entry_events") or []} | PRE_ENTRY_NOTICES


# ── the verdict file (shared.contracts.backtest_verdict; written by backtest.core.live_verdict) ─────────────────

def verdict_root() -> Path | None:
    """The backtest data root every container mounts (MIA_BACKTEST_DATA_DIR); None = no verdict file anywhere."""
    value = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    return Path(value) if value else None


class VerdictFileError(Exception):
    """A family file that is missing, unreadable or not the one the manifest lists (half-written set)."""


def read_manifest(root: Path | None) -> tuple[dict | None, str | None, str]:
    """(manifest, None, '') or (None, fault code, detail): NO_VERDICT_FILE / VERDICT_FILE_UNREADABLE."""
    if root is None:
        return None, "NO_VERDICT_FILE", "no backtest data root configured"
    path = bv.folder(root) / bv.MANIFEST
    if not path.is_file():
        return None, "NO_VERDICT_FILE", f"none at {path}"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, "VERDICT_FILE_UNREADABLE", type(exc).__name__
    if not isinstance(record, dict) or not isinstance(record.get("files"), dict):
        return None, "VERDICT_FILE_UNREADABLE", "the manifest lists no files"
    return record, None, ""


def _family_table(root: Path, name: str, digest: str) -> dict:
    """{symbol: verdict} of one family file, parsed once per file state; its sha256 must be the manifest's."""
    path = bv.folder(root) / name

    def parse() -> dict:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise VerdictFileError(f"{name}: {type(exc).__name__}") from exc
        if bv.content_digest(raw) != digest:
            raise VerdictFileError(f"{name} is not the file the manifest lists")
        table = json.loads(raw)
        if not isinstance(table, dict):
            raise VerdictFileError(f"{name} is not a mapping")
        return table
    return memo_by_stat(f"backtest_gate.family_table|{path}|{digest}", [path], parse)


def not_applicable(idea: dict, event: dict, mode: str) -> dict:
    who = subject(idea)
    return {"schema": bv.SCHEMA, "mode": mode, "routing": "UNCHANGED", "thresholds": "UNCALIBRATED",
            "event_id": event.get("event_id"), "event_type": event.get("type"), "family": who["family"],
            "symbol": who["symbol"], "side": who["side"], "kind": who["kind"], "verdict": NOT_APPLICABLE,
            "code": NOT_APPLICABLE, "reason": f"kind {who['kind']} not in applies_to", "reasons": []}


def read_verdict(idea: dict, event: dict, gate: dict, book: tuple[dict | None, str | None, str],
                 root: Path | None) -> dict:
    """The event's verdict from the file, or a fault verdict saying why there is none (fail closed)."""
    mode = str(gate.get("mode", "off"))
    if mode not in MODES:
        return fault_verdict(idea, event, "INVALID_MODE", f"backtest_gate.mode {mode!r} is not one of {MODES}", mode)
    who = subject(idea)
    if who["kind"] not in (gate.get("applies_to") or []):
        return not_applicable(idea, event, mode)
    record, code, detail = book
    if record is None:
        return fault_verdict(idea, event, code or "NO_VERDICT_FILE", detail, mode)
    if (record.get("file_schema") != bv.FILE_SCHEMA or record.get("schema") != bv.SCHEMA
            or record.get("settings_digest") != bv.settings_digest(gate)):
        return fault_verdict(idea, event, "VERDICT_VERSION_MISMATCH",
                             f"written {record.get('written_at')} for backtest {record.get('config_version')}", mode)
    at = datetime.fromisoformat(str(event.get("at")))
    session = (at.astimezone(IST) if at.tzinfo else at).date().isoformat()
    if record.get("session") != session:
        return fault_verdict(idea, event, "VERDICT_STALE",
                             f"verdicts for {record.get('session')}, decision session {session}", mode)
    name = bv.file_name(str(who["kind"]), str(who["family"]), who["side"])
    digest = record["files"].get(name)
    found = _family_table(root, name, str(digest)).get(who["symbol"]) if digest and root is not None else None
    if not isinstance(found, dict):
        return fault_verdict(idea, event, "NO_VERDICT", f"{who['family']} {who['side']} {who['symbol']}", mode)
    verdict = copy.deepcopy(found)
    verdict.update(event_id=event.get("event_id"), event_type=event.get("type"), mode=mode)
    return verdict


def verdicts_for(store, items: list[tuple[Any, Any]], now: datetime | None = None,
                 root: Path | None = None) -> dict[str, dict]:
    """Verdicts for new entry events: ``items`` = [(Idea, IdeaEvent)]. Read-only; never raises. Returns
    {event_id: verdict}; an empty dict when the gate is off (nothing is stored then)."""
    try:
        settings = load_settings()
    except Exception as exc:  # unreadable risk.yaml: the gate's own mode is unknown -> record nothing new
        log.warning("backtest_gate_config_unreadable error=%s", type(exc).__name__)
        return {}
    gate = settings["gate"]
    mode = gate.get("mode", "off")
    if not gate or mode == "off":
        return {}
    entry = gated_events(settings)
    wanted = [(i, e) for i, e in items if e.type in entry]
    if not wanted:
        return {}
    now = now or clk.now()
    root = root if root is not None else verdict_root()
    book = read_manifest(root)
    intraday = _intraday_inputs(store)   # T-1354: the current regime snapshot, once per call
    out: dict[str, dict] = {}
    for idea, event in wanted:
        idea_d, event_d = _idea_dict(idea), _event_dict(event)
        try:
            verdict = read_verdict(idea_d, event_d, gate, book, root)
            label_intraday(verdict, intraday, now)
        except (VerdictFileError, ValueError) as exc:
            verdict = fault_verdict(idea_d, event_d, "VERDICT_FILE_UNREADABLE", str(exc)[:200], mode)
        except Exception as exc:  # noqa: BLE001 - the verdict says so (EVALUATION_ERROR), never a pass
            verdict = error_verdict(idea_d, event_d, exc, mode)
        out[event.event_id] = verdict
        log_verdict(event.event_id, idea_d.get("family"), verdict["verdict"], verdict["code"], mode, now,
                    reason=verdict.get("reason"), symbol=verdict.get("symbol"),
                    policy_version=verdict.get("config_version"))
    return out


# T-2056: a live pass may re-derive an event and ask for its verdict again; the verdict is logged when it is new or
# changed for that event; the memo is per IST session.
_verdict_log_lock = threading.Lock()
_verdict_log: dict[str, Any] = {"session": None, "seen": {}}


GATE_OUTCOME = {ELIGIBLE: "PASS", HOLD: "BLOCK"}   # T-2593: the line's word; N/A stays N/A (the gate does not apply)


def log_verdict(event_id: str, family: str | None, verdict: str, code: str, mode: str, now: datetime, *,
                reason: str | None = None, symbol: str | None = None, policy_version: str | None = None) -> bool:
    """Log one backtest_gate_verdict unless this event already logged the same (verdict, code, mode) this session.
    Returns whether a line was written. T-2593: the line says PASS or BLOCK (``outcome``; D-013: a BLOCK is a label,
    it holds nothing), why (``reason``), the strategy (``family``, ``symbol``) and the backtest version it was judged
    with (``policy_version``)."""
    session = now.astimezone(IST).date()
    key = (verdict, code, mode)
    with _verdict_log_lock:
        if _verdict_log["session"] != session:
            _verdict_log.update(session=session, seen={})
        if _verdict_log["seen"].get(event_id) == key:
            return False
        _verdict_log["seen"][event_id] = key
    log.info("backtest_gate_verdict", extra={"log_event": "backtest_gate_verdict", "log_fields": {
        "event_id": event_id, "outcome": GATE_OUTCOME.get(verdict, verdict), "family": family, "symbol": symbol,
        "verdict": verdict, "code": code, "reason": reason, "mode": mode, "policy_version": policy_version}})
    return True


def _intraday_inputs(store) -> tuple[dict | None, dict]:
    """T-1354: (current regime snapshot block, intraday_regime settings); a missing source reads as no snapshot."""
    from ideas.ideas import intraday_regime
    try:
        source = getattr(store, "regime_source", None)
        snapshot = source() if source else None
    except Exception:  # noqa: BLE001 - a label input: unreadable = no snapshot (said so on the verdict)
        snapshot = None
    return snapshot, intraday_regime.settings()


def label_intraday(verdict: dict, intraday: tuple[dict | None, dict], now: datetime) -> dict:
    """T-1354 (live 22 Oct: every verdict said RANGE|NORMAL_VOL as of 21 Oct close while the live snapshot said
    BREAKDOWN_FORMING): the verdict names the regime its cells were read with (the previous close, ``basis``) and the
    current intraday regime with its age (``intraday``: CURRENT_INTRADAY, or STALE with the previous close named), and
    whether the two disagree. A label only: the cells and the verdict are unchanged."""
    from ideas.ideas import intraday_regime
    regime = verdict.get("regime")
    if not isinstance(regime, dict):
        return verdict
    snapshot, cfg = intraday
    now_view = intraday_regime.current(snapshot, now, cfg, {"market_trend": regime.get("market_trend"),
                                                            "session": regime.get("as_of_previous_close")})
    regime["basis"] = intraday_regime.PREVIOUS_CLOSE
    regime["intraday"] = now_view
    regime["intraday_disagrees"] = (now_view.get("basis") == intraday_regime.CURRENT
                                    and now_view.get("trend") != regime.get("market_trend"))
    return verdict


def _idea_dict(idea) -> dict:
    return {"kind": idea.kind, "symbol": idea.symbol, "side": idea.side, "family": idea.family,
            "contract": idea.contract, "idea_id": idea.idea_id}


def _event_dict(event) -> dict:
    return {"event_id": event.event_id, "type": event.type, "at": event.at.isoformat()}


# ── card words ─────────────────────────────────────────────────────────────────────────────────────────────────

# The hold code of the cards held before D-011 / D-013 (stored payload.backtest_hold; history, never written now)
NEGATIVE_EXPECTANCY_HOLD = "NEGATIVE_EXPECTANCY_AFTER_COSTS"


def lost_money_line(figures: dict) -> str | None:
    """'this setup lost money - 604 past trades, −₹322 each on average' for a negative expectancy, else None (the one
    text of a losing backtest figure)."""
    ex = finite(figures.get("expectancy"))
    if ex is None or ex >= 0:
        return None
    trades = f"{figures['n']} past trades, " if figures.get("n") is not None else ""
    return f"this setup lost money - {trades}{rupees(ex)} each on average"


def hold_plain_line(hold: dict | None) -> str:
    """T-2000: the backtest line of a card held before D-013 (stored HELD_BACKTEST, history), in plain words from its
    own payload.backtest_hold figures. A missing figure is left out, never invented."""
    hold = hold if isinstance(hold, dict) else {}
    figures = hold.get("figures") if isinstance(hold.get("figures"), dict) else {}
    if (text := unavailable_text(None, hold)) is not None:   # T-2121: a data fault or a previous build's figure
        return text
    if hold.get("code") == NEGATIVE_EXPECTANCY_HOLD and (lost := lost_money_line(figures)) is not None:
        return f"Backtest: {lost}"
    return f"Backtest: held back by the past-results check ({hold.get('reason') or hold.get('code') or 'no reason recorded'})"


def judged_exit_words(root: Path | None = None) -> str:
    """T-2421: the plain name of the exit the backtest figures judge, as the night's verdict file states it (the
    writer reads validation.yaml labelling.certify_exit); no file: said so, never guessed."""
    record, _, _ = read_manifest(root if root is not None else verdict_root())
    words = (record or {}).get("judged_exit")
    return str(words) if words else "exit unknown: no nightly backtest verdicts"


# T-2077 / T-2121: the plain words of every data-fault code (no internal code ever reaches a card)
FAULT_TEXT = {
    "CONFIG_VERSION_MISMATCH": "the backtest results were built for an older code version (the previous build's results stay in use, labelled; they are rebuilt by hand or at the next scheduled slot)",
    "NO_CACHE": "no backtest results on this machine yet",
    "NO_COMPLETE_RUN": "no backtest run has finished yet",
    "LOOKUP_ERROR": "the backtest results could not be read",
    "STALE": "the backtest results are too old",
    "VIX_UNAVAILABLE": "India VIX history unavailable, so today's market cell is unknown",
    "EVALUATION_ERROR": "the backtest check could not run",
    "CACHE_AFTER_DECISION": "the backtest results already include today's session, so they are not used",
    "REGIME_UNAVAILABLE": "NIFTY daily history unavailable, so today's market cell is unknown",
    "REGIME_STALE": "the daily bars miss the previous session, so today's market cell is uncertain",
    "VIX_STALE": "India VIX misses the previous session, so today's market cell is uncertain",
    "ALIGNMENT_UNAVAILABLE": "too little daily history for this symbol to place it in a market cell",
    "OWN_BARS_STALE": "this symbol's own daily prices are out of date (they miss the previous session)",   # T-2270
    "DIRECTION_FILTER_UNAVAILABLE": "too little daily history for the trend filter",
    "MISSING_STAT": "a past-results figure is missing from the backtest cell",
    "THRESHOLD_MISSING": "a backtest check setting is missing",
    "INVALID_MODE": "the backtest check setting is invalid",
    "UNKNOWN_KIND": "this kind of idea has no backtest layer",
    # T-3591: the nightly verdict file
    "NO_VERDICT_FILE": "no nightly backtest verdicts on this machine yet (written after the close)",
    "VERDICT_FILE_UNREADABLE": "the nightly backtest verdicts could not be read",
    "VERDICT_VERSION_MISMATCH": "the nightly backtest verdicts were judged with other backtest check settings "
                                "(rewritten after the close)",
    "VERDICT_STALE": "the nightly backtest verdicts are for another session (rewritten after the close)",
}
UNAVAILABLE = "Backtest not available"   # T-2121: the one prefix of a verdict that rests on missing or faulty data


def verdict_faults(verdict: dict | None) -> list[str]:
    """T-2121: the data-fault codes of a stored verdict: its ``data_faults`` when recorded, else the fault codes of its
    reasons, else its own code when that is one (a verdict stored before ``data_faults`` existed)."""
    if not isinstance(verdict, dict):
        return []
    if isinstance(verdict.get("data_faults"), list):
        return [str(c) for c in verdict["data_faults"]]
    faults = [r["code"] for r in verdict.get("reasons") or [] if isinstance(r, dict) and r.get("code") in DATA_FAULT_CODES]
    return faults or ([verdict["code"]] if verdict.get("code") in DATA_FAULT_CODES else [])


def previous_build_hold(hold: dict | None) -> dict | None:
    """T-2121: the older-version stamp of a stored hold whose figures are a previous build's, else None. Such figures
    are never a result of the running code."""
    if not isinstance(hold, dict):
        return None
    older = hold.get("older_version")
    return older if isinstance(older, dict) and older.get("config_version") else None


def previous_build_note(older: dict) -> str:
    """'previous build <v> (as of <d>): −₹634 / lot after costs, 114 past trades; not a result of the running code'."""
    ex = finite(older.get("expectancy"))
    parts = [f"{rupees(ex, signed=True)} / lot after costs"] if ex is not None else []
    if older.get("n") is not None:
        parts.append(f"{older['n']} past trades")
    return (f"{older.get('label') or older_version_label(older)}: {', '.join(parts) or 'no figure'}; "
            "not a result of the running code")


def unavailable_text(verdict: dict | None, hold: dict | None = None) -> str | None:
    """T-2121: "Backtest not available: <plain reason>" when the card has no backtest figure of the running code because
    an input was missing, unreadable or built for other code; the previous build's figure, when there is one, follows
    labelled as such. None when the verdict carries a figure of the running code or has no data fault (no regime-matched
    cell / too few trades is evidence, not a fault). Fails closed: a fault never becomes a figure or a pass."""
    verdict = verdict if isinstance(verdict, dict) else {}
    older_hold = previous_build_hold(hold)
    if finite(verdict.get("expectancy")) is not None and older_hold is None:
        return None
    faults = verdict_faults(verdict) or (verdict_faults(hold) if isinstance(hold, dict) else [])
    if not faults and older_hold is not None:
        faults = ["CONFIG_VERSION_MISMATCH"]   # figures of a previous build: the running code has none
    if not faults:
        return None
    text = f"{UNAVAILABLE}: {FAULT_TEXT.get(faults[0]) or TEXT.get(faults[0]) or 'an input was missing'}"
    older = verdict.get("older_version") if isinstance(verdict.get("older_version"), dict) else None
    if older is None and older_hold is not None:
        older = {**((hold or {}).get("figures") or {}), **older_hold}
    if older is not None and finite(older.get("expectancy")) is not None:
        text += f" ({previous_build_note(older)})"
    return text
