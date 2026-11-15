"""T-3591: the live backtest verdict file, the one contract between its writer and its reader.

The jobs step ``backtest_verdicts`` (``backtest.core.live_verdict``, after the night's backtest run and
certification) evaluates the backtest verdict of every family x side x symbol for the NEXT session and writes it under
the backtest data root: one JSON file per kind x family x side (``{symbol: verdict}``) and a manifest written last
(schema, the session the verdicts are for, the risk.yaml backtest_gate digest they were judged with, the backtest
version, the exit the figures judge and each file's sha256). The ideas service reads it (``ideas.ideas.backtest_gate``)
and never runs backtest code in-process (T-3377).

The reader fails closed: a missing, stale, half-written or other-version file, or a family / symbol it does not hold,
is a verdict "Backtest not available" with its own data-fault code, never a pass. A verdict never blocks an alert
(D-013): it is a labelled line on the card. Pure: names, codes and the shared figure helpers; no I/O beyond paths.
"""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from shared.contracts.kite_names import index_daily_key
from shared.contracts.numeric import finite_number as finite

SCHEMA = 1           # the verdict dict
FILE_SCHEMA = 1      # the file layout and manifest; a reader of another schema reads "not available"
ELIGIBLE, HOLD, NOT_APPLICABLE = "ELIGIBLE", "HOLD", "N/A"
# T-2351 / D-013: the only gate modes. off: no verdict at all; advisory: computed, stored and shown, never a hold.
MODES = ("off", "advisory")
FOLDER = "backtest/live_verdicts"   # under the backtest data root (MIA_BACKTEST_DATA_DIR in every container)
MANIFEST = "manifest.json"

TEXT = {
    "INVALID_MODE": "backtest_gate.mode is not off / advisory",
    "THRESHOLD_MISSING": "a risk.yaml backtest_gate threshold is missing",
    "UNKNOWN_KIND": "no deciding layer for this idea kind",
    "UNMAPPED_FAMILY": "family not in config/strategies.yaml",
    "UNPROVEN_FAMILY": "family is UNPROVEN (no published rule set)",
    "FAMILY_DISABLED": "family's strategy class is DISABLED",
    "REGIME_UNAVAILABLE": "NIFTY daily trend unavailable as of the previous close",
    "REGIME_STALE": "NIFTY daily bars do not include the previous session",
    "VIX_UNAVAILABLE": "India VIX unavailable as of the previous close",
    "VIX_STALE": "India VIX does not include the previous session",
    "ALIGNMENT_UNAVAILABLE": "symbol's own daily trend unavailable",
    "OWN_BARS_STALE": "symbol's own daily bars do not include the previous session",   # T-2270
    "REGIME_INELIGIBLE": "family not eligible in today's regime",
    "DIRECTION_FILTER_UNAVAILABLE": "trend filter (S1) needs more daily history",
    "DIRECTION_FILTER_DISAGREES": "trend filter (S1) disagrees with the idea's direction",
    "NO_CACHE": "no backtest gate cache",
    "LOOKUP_ERROR": "backtest gate cache could not be read",
    "NO_COMPLETE_RUN": "no completed backtest gate run",
    "CONFIG_VERSION_MISMATCH": "cache built for another config version",
    "CACHE_AFTER_DECISION": "cache covers the decision session (look-ahead)",
    "STALE": "cache older than max_stats_age_sessions",
    "NOT_CERTIFIED": "family x side has no holdout certification",
    "CERTIFICATION_FAILED": "family x side failed its holdout certification",
    "NOT_APPROVED": "certified, but no owner approval reference is recorded for this certification",
    "DEMOTED": "certified and approved, but its forward paper results decayed: demoted to PAPER (T-1589)",
    "MANIFEST_MISMATCH": "approved, but its code, settings, data or cost model changed since the approval (T-1263)",
    "WITHDRAWN": "the owner withdrew this approval (T-1263)",
    "SUSPENDED": "the owner suspended this approval (T-1263)",
    "ROLLED_BACK": "the owner rolled this approval back to an earlier one (T-1263)",
    "OWNER_ACTION_UNKNOWN": "an unknown owner action is recorded on this approval (T-1263)",
    "NO_CELL": "no regime-matched backtest cell (own or peer)",
    "INSUFFICIENT_TRADES": "too few regime-matched trades",
    "SYMBOL_CONTRADICTS": "symbol's own trades lose money in this regime",
    "REAL_OPTION_CONTRADICTS": "real-option trades lose money in this regime",
    "MODELLED_SCREEN_ONLY": "deciding layer is MODELLED (Black-Scholes premiums): a screen that can only hold",
    "T1_RATE_BELOW_MIN": "T1-before-stop rate below the minimum",
    "NEGATIVE_EXPECTANCY": "expectancy below the minimum",
    "CI_BELOW_MIN": "expectancy confidence bound below the minimum",
    "COST_STRESS_FAIL": "expectancy at stressed costs below the minimum",
    "DRAWDOWN_EXCEEDED": "max drawdown above the maximum",
    "WALK_FORWARD_FAIL": "too few positive walk-forward folds",
    "MISSING_STAT": "a required statistic is missing from the cell",
    "EVALUATION_ERROR": "backtest gate could not be evaluated",
    # T-3591: the verdict file's own faults (the reader's, never the evaluation's)
    "NO_VERDICT_FILE": "no nightly backtest verdict file",
    "VERDICT_FILE_UNREADABLE": "the nightly backtest verdict file could not be read",
    "VERDICT_VERSION_MISMATCH": "the nightly backtest verdicts were judged with other settings or another file schema",
    "VERDICT_STALE": "the nightly backtest verdicts are for another session",
    # not a data fault: the night evaluated every family it knows for every symbol it holds bars for (an unmapped family
    # or a symbol outside the backtest universe has no backtest), so the card says "no past evidence"
    "NO_VERDICT": "no nightly backtest verdict for this family, side and symbol",
}

# T-2121: what a verdict rests on. FIGURE: an evaluated cell with an expectancy after costs. DATA_FAULT: no figure
# because an input was missing, unreadable or built for other code (the codes below). NO_EVIDENCE: no figure although
# every input was there (no regime-matched cell, too few trades). ``data_faults`` lists every fault code of the verdict.
FIGURE, NO_EVIDENCE, DATA_FAULT = "FIGURE", "NO_EVIDENCE", "DATA_FAULT"
FILE_FAULT_CODES = frozenset({"NO_VERDICT_FILE", "VERDICT_FILE_UNREADABLE", "VERDICT_VERSION_MISMATCH",
                              "VERDICT_STALE"})
DATA_FAULT_CODES = frozenset({
    "NO_CACHE", "LOOKUP_ERROR", "NO_COMPLETE_RUN", "CONFIG_VERSION_MISMATCH", "CACHE_AFTER_DECISION", "STALE",
    "REGIME_UNAVAILABLE", "REGIME_STALE", "VIX_UNAVAILABLE", "VIX_STALE", "ALIGNMENT_UNAVAILABLE",
    "OWN_BARS_STALE",   # T-2270: the symbol's own daily bars miss the previous session (REGIME_STALE is NIFTY's)
    "DIRECTION_FILTER_UNAVAILABLE", "MISSING_STAT", "THRESHOLD_MISSING", "INVALID_MODE", "UNKNOWN_KIND",
    "EVALUATION_ERROR"}) | FILE_FAULT_CODES


def evidence_state(verdict: dict) -> tuple[str, list[str]]:
    """T-2121: (FIGURE / DATA_FAULT / NO_EVIDENCE, the verdict's data-fault codes in reason order)."""
    faults = [r["code"] for r in verdict.get("reasons") or [] if isinstance(r, dict) and r.get("code") in DATA_FAULT_CODES]
    if finite(verdict.get("expectancy")) is not None:
        return FIGURE, faults
    return (DATA_FAULT if faults else NO_EVIDENCE), faults


def label_evidence(verdict: dict) -> dict:
    verdict["evidence_state"], verdict["data_faults"] = evidence_state(verdict)
    return verdict


def subject(idea: dict) -> dict:
    """Cell coordinates of an idea: options are keyed by the NFO underlying and CE/PE, equity by symbol and side."""
    contract = idea.get("contract") or {}
    option = idea.get("kind") == "OPTION"
    symbol = str((contract.get("underlying") if option else None) or idea.get("symbol") or "")
    side = str(contract.get("option_type") if option else idea.get("side") or "")
    return {"symbol": symbol, "side": side, "family": idea.get("family"), "kind": idea.get("kind"),
            "daily_symbol": index_daily_key(symbol) or index_daily_key(str(idea.get("symbol"))) or str(idea.get("symbol"))}


def fault_verdict(idea: dict, event: dict, code: str, detail: str = "", mode: str | None = None) -> dict:
    """HOLD with one ``code`` and no figure: an evaluation error, or (T-3591) a verdict file that is missing, stale or
    of another version (data faults), or without this family / symbol (NO_VERDICT: no evidence). Never a pass."""
    who = subject(idea)
    reason = f"{TEXT.get(code, code)} ({detail})" if detail else TEXT.get(code, code)
    out = {"schema": SCHEMA, "mode": mode, "routing": "UNCHANGED", "thresholds": "UNCALIBRATED",
           "event_id": event.get("event_id"), "event_type": event.get("type"), "family": who["family"],
           "symbol": who["symbol"], "side": who["side"], "kind": who["kind"], "verdict": HOLD, "code": code,
           "reason": reason, "reasons": [{"code": code, "detail": reason}]}
    return label_evidence(out)


def error_verdict(idea: dict, event: dict, exc: BaseException | str, mode: str | None = None) -> dict:
    """HOLD EVALUATION_ERROR: what any failure while gathering inputs or evaluating becomes."""
    return fault_verdict(idea, event, "EVALUATION_ERROR", exc if isinstance(exc, str) else type(exc).__name__, mode)


# T-1357: the compact figures of a verdict's deciding cell (the symbol's own, or the shrunk peer cell it used)
HOLD_FIGURES = ("family", "symbol", "side", "kind", "layer", "evidence", "n", "sessions", "t1_rate",
                "break_even_t1_rate", "expectancy", "stressed_expectancy", "ci_low", "ci_high", "run_id", "evaluated_at",
                "upper_bound")   # T-2997: the MODELLED upper-bound label


def hold_figures(verdict: dict) -> dict:
    """The verdict's compact numbers (HOLD_FIGURES plus the cell source, regime and the cache's as-of session); a
    missing figure is left out, never invented."""
    out = {k: verdict.get(k) for k in HOLD_FIGURES if verdict.get(k) is not None}
    cell = verdict.get("cell") if isinstance(verdict.get("cell"), dict) else {}
    regime = verdict.get("regime") if isinstance(verdict.get("regime"), dict) else {}
    for key, value in (("source", cell.get("source")), ("peer_source", cell.get("peer_source")),
                       ("regime_key", regime.get("regime_key")), ("as_of", verdict.get("cache_covered_through"))):
        if value is not None:
            out[key] = value
    return out


def older_version_label(older: dict) -> str:
    """'previous build <v> (as of <date>)': stated on every verdict that shows an older run's figure."""
    return f"previous build {older.get('config_version')} (as of {older.get('as_of') or 'unknown'})"


def rate_text(figures: dict) -> str:
    """', T1 59% vs break-even 71%' when both rates are numbers, else ''."""
    t1, be = finite(figures.get("t1_rate")), finite(figures.get("break_even_t1_rate"))
    return f", T1 {t1:.0%} vs break-even {be:.0%}" if t1 is not None and be is not None else ""


def previous_build_text(older: dict) -> str:
    """P02: the previous-build figure as the verdict states it (its label, n, expectancy after costs, stressed, T1
    vs break-even), and that it never releases anything. A missing figure is left out, never invented."""
    ex, st = finite(older.get("expectancy")), finite(older.get("stressed_expectancy"))
    parts = f"n {older.get('n')}" if older.get("n") is not None else ""
    if ex is not None:
        parts += (", " if parts else "") + f"expectancy after costs {ex:,.0f} rupees per lot"
    if st is not None:
        parts += f" (stressed {st:,.0f})"
    return (f"{older.get('label') or older_version_label(older)}: {parts}{rate_text(older)}; "
            "not yet rebuilt for the running code, so this figure never releases an idea")


# ── the file ────────────────────────────────────────────────────────────────────────────────────────────────────

def folder(root: Path | str) -> Path:
    return Path(root) / FOLDER


def file_name(kind: str, family: str, side: str) -> str:
    """One file per kind x family x side; any character outside [A-Za-z0-9_-] becomes '-'."""
    safe = "".join(c if c.isalnum() or c in "_-" else "-" for c in f"{kind}_{family}_{side}")
    return f"{safe}.json"


def settings_digest(gate: dict | None) -> str:
    """sha256 of the risk.yaml backtest_gate block the verdicts were judged with, without ``mode`` (off / advisory
    decide only whether a verdict is shown, never its content). Writer and reader compute it the same way."""
    block = {k: v for k, v in (gate or {}).items() if k != "mode"}
    return sha256(json.dumps(block, sort_keys=True, default=str).encode()).hexdigest()


def content_digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def manifest(session: str, gate: dict, written_at: str, config_version: str | None, judged_exit: str,
             files: dict[str, str], **extra: Any) -> dict:
    """The manifest the writer saves last: the reader trusts a family file only when its sha256 is listed here."""
    return {"file_schema": FILE_SCHEMA, "schema": SCHEMA, "session": session, "settings_digest": settings_digest(gate),
            "written_at": written_at, "config_version": config_version, "judged_exit": judged_exit,
            "files": dict(sorted(files.items())), **extra}
