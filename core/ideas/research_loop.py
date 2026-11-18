"""T-2733 (owner 2 Nov 2026: "the system backtests, tunes and reports by itself; the owner only approves"): the nightly
research loop. RESEARCH / SIMULATED, decision support only: nothing here places, modifies or cancels an order, approves,
sizes or gates an idea, and nothing reaches a live setting without the owner's approval.

One after-close job (config/batches.yaml ``research_loop``, after the backtest run / certification and before the
chain summary; a night-hold job, so never inside the market-day hold) runs three steps in this order:

1. **search**: the T-1154 bounded search (``backtest.tools.param_search``, used as a library: its split, its folds, its
   trial ledger, its report) for each family x side of the nightly backtest, least recently searched first, inside one
   night budget of minutes (preparation counts) and a per-family budget of new trials. The gate's split drops holdout
   and embargo sessions while the trades file is read, so the holdout is never loaded; resumable (a settled trial is
   never run again); multiple testing: Benjamini-Hochberg across the variants of a run, the Deflated Sharpe Ratio over
   every attempt and PBO (param_search), plus the attempts of earlier nights counted against the family's trial budget
   (validation.yaml backtest_gate.trial_budget_per_family_year). Stops at the change freeze (shared.session).
2. **drift**: per family x side x regime, the live paper record (outcome records, PAPER_LIVE) against what the research
   promised for the same days: the REPLAY of the same sessions (ideas/paper_replay.py, rule version ``current``) where
   it has enough ideas, else the family's modelled backtest (development sessions; regime-matched when the backtest has
   that regime). Session-clustered standard errors, a two-sided z test and Benjamini-Hochberg across every group tested;
   each row says in plain words whether the gap is larger than chance explains.
3. **report**: the morning research report (strategy status, best / weak / deteriorating idea types, confirmations
   that add value against false confirmations, regimes that work / fail, experiment results, candidate changes with
   expected benefit, uncertainty and reasons to reject). Stored in the paper-ledger file beside the research summaries
   (table ``research_loop``, one row per session; ``performance.summary_view`` attaches it to the daily summary).

Candidates (status CANDIDATE) are the search's variants that pass param_search's own CANDIDATE rule, stored with their
evidence. The owner approves, rejects or rolls back through ideas (``research_loop_router``: service token + the web
proxy's owner marker, as every owner write): an approval writes a VERSIONED config row in the ideas store (``ui_prefs``
``research_config.<FAMILY>.<SIDE>``: version, the variant, who / when, the stack of earlier versions), a roll back
restores the version before it (a new row: nothing is ever deleted). The loop then measures the type's live paper
record since the approval against the candidate's expected figure. What reads an approved version: the research loop
and its live measurement; the live cards keep the config files until the card builder reads this version (stated on
every answer, ``LIVE_CARDS``), never silently.

    python -m ideas.research_loop night --session YYYY-MM-DD [--max-minutes 60] [--max-trials 120]
Exit 0 done (a freeze stop is DEFERRED), 1 a step failed (the others still ran), 2 configuration (idea database).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import re
import shutil
import sys
import time as wallclock
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import NormalDist
from types import SimpleNamespace
from typing import Callable

from ideas import clock as clk
from ideas.paper_ledger import PaperLedger
from shared.observability.progress import Progress, minutes_words
from shared.contracts.numeric import to_float

SCHEMA = "research_loop/1"
LABEL = "RESEARCH / SIMULATED"
STEPS = ("search", "matrix", "drift", "report")
CONFIG_PREF = "research_config."      # + FAMILY.SIDE: the versioned config rows (ideas store, ui_prefs)
DECISION_PREF = "research_candidate."  # + candidate id: a rejection
LIVE_CARDS = ("Live cards still use the config files: an approved version is what the research loop measures and the "
              "next card change reads; nothing on a live card changes by approving it here.")
ORDERS = "none: nothing here places, modifies or cancels an order, and nothing approves, sizes or gates an idea"
TABLE = """CREATE TABLE IF NOT EXISTS research_loop (
  session TEXT PRIMARY KEY, built_at TEXT NOT NULL, body_json TEXT NOT NULL);"""
_FP = re.compile(r"^[0-9a-f]{16}$")
_log = logging.getLogger(__name__)



def _search_workers(config: dict) -> int:
    """Owner 17 Nov 2026 22:35: the search's variants run on the backtest's own worker count (container CPUs, memory)."""
    try:
        from backtest.core.incremental import worker_count
        return worker_count(config) if config else 1
    except Exception:  # noqa: BLE001 - no backtest config (a test's data): inline
        return 1

def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _r(value, digits=4):
    return None if value is None else round(value, digits)


# ── the store: one row per session in the paper-ledger file ─────────────────────────────────────────────────────────
def write_body(ledger: PaperLedger, body: dict) -> None:
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("INSERT OR REPLACE INTO research_loop (session, built_at, body_json) VALUES (?,?,?)",
                     (body["session"], body["built_at"], json.dumps(body, sort_keys=True, default=str)))


def read_bodies(ledger: PaperLedger, limit: int = 30) -> list[dict]:
    """Stored nights, newest first; [] before the first run (read only)."""
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_loop'").fetchone():
            return []
        rows = conn.execute("SELECT body_json FROM research_loop ORDER BY session DESC LIMIT ?", (int(limit),)).fetchall()
    return [json.loads(r[0]) for r in rows]


def body_of(ledger: PaperLedger, session: str) -> dict | None:
    return next((b for b in read_bodies(ledger, 400) if b.get("session") == session), None)


# ── step 1: the bounded search (param_search as a library) ─────────────────────────────────────────────────────────
def plan_families(families: list[tuple[str, str]], history: list[dict]) -> list[tuple[str, str]]:
    """Least recently searched first (never searched = first), ties by name; ``history`` newest first."""
    last: dict[tuple, str] = {}
    for body in history:
        for f in (body.get("search") or {}).get("families") or []:
            if f.get("state") == "DONE":
                key = (f["family"], f["side"])
                last[key] = max(last.get(key, ""), str(body.get("session") or ""))
    return sorted(dict.fromkeys(families), key=lambda k: (last.get(k, ""), k))


def trades_fingerprint(trades: Path) -> str:
    stat = Path(trades).stat()
    return _hash([str(trades), stat.st_size, stat.st_mtime_ns])


def prune_old(search_dir: Path, keep: str) -> list[str]:
    """Disk budget: only the current trades file's folder is kept (earlier nights' counts live in the stored rows)."""
    gone = []
    if not search_dir.is_dir():
        return gone
    for child in search_dir.iterdir():
        if child.is_dir() and _FP.match(child.name) and child.name != keep:
            shutil.rmtree(child, ignore_errors=True)
            gone.append(child.name)
    return gone


def earlier_attempts(history: list[dict], family: str, side: str, experiment_id: str | None) -> int:
    """Attempts of this family's EARLIER experiments (other trades files), each counted once (its newest count)."""
    seen: dict[str, int] = {}
    for body in history:   # newest first: the first count of an experiment is its latest
        for f in (body.get("search") or {}).get("families") or []:
            eid = f.get("experiment_id")
            if (f.get("family"), f.get("side")) == (family, side) and eid and eid != experiment_id and eid not in seen:
                seen[eid] = int(f.get("attempts") or 0)
    return sum(seen.values())


def trial_budget(dev_sessions: int, validation: dict) -> int | None:
    per_year = (validation.get("backtest_gate") or {}).get("trial_budget_per_family_year")
    if per_year is None or not dev_sessions:
        return None
    return int(math.ceil(float(per_year) * dev_sessions / 245.0))   # 245: the folds' own trading-year length


def reasons_to_reject(c: dict, rep: dict, attempts_total: int, budget: int | None) -> list[str]:
    """Plain reasons the owner may reject a candidate (each from its own evidence; never a gate)."""
    out = ["Modelled option prices (the backtest's premium model on the underlying), not real option quotes: it "
           "never proves real-option profit."]
    pbo = (rep.get("pbo") or {}).get("pbo")
    if pbo is not None and pbo >= 0.5:
        out.append(f"Overfitting risk: in {pbo:.0%} of re-splits the best variant ranked in the bottom half on the "
                   "other half (PBO).")
    dsr = c.get("dsr")
    if dsr is None or dsr < 0.95:
        out.append(f"After allowing for every variant tried, the edge is not clearly above luck (deflated Sharpe "
                   f"{'unknown' if dsr is None else round(dsr, 2)}, needs 0.95).")
    if c.get("worst_fold") is not None and c["worst_fold"] < 0:
        out.append(f"It lost in at least one test year (worst year {c['worst_fold']:+.2f} R per trade).")
    wf = rep.get("walk_forward_selection") or {}
    if wf.get("mean_oos_r") is not None and wf.get("baseline_mean_oos_r") is not None \
            and wf["mean_oos_r"] <= wf["baseline_mean_oos_r"]:
        out.append("Picking the best variant each year did not beat the rule in force on the next year.")
    if budget is not None and attempts_total > budget:
        out.append(f"{attempts_total} variants tried for this family, above its trial budget of {budget} for this "
                   "much history: the chance of a false discovery is higher than the tests show.")
    changed = c.get("changed") if isinstance(c.get("changed"), dict) else {}
    if any(k in changed for k in ("t1_r", "stop_mult", "runner_mult", "partial_at_t1", "time_exit_min")):
        out.append("It moves the exit levels (stop, targets or the time exit): cards would show different levels.")
    return out


def candidates_of(rep: dict, session: str, experiment_id: str, attempts_total: int, budget: int | None) -> list[dict]:
    from backtest.tools.param_search import BASELINE
    base = (rep.get("baseline") or {}).get("objective_r")
    wf = rep.get("walk_forward_selection") or {}
    out = []
    for c in rep.get("candidates") or []:
        changed = c["changed"] if isinstance(c.get("changed"), dict) else {}
        benefit = _r(c["objective_r"] - base) if base is not None and c.get("objective_r") is not None else None
        out.append({
            "candidate_id": _hash([rep["family"], rep["side"], experiment_id, c["trial_id"]]),
            "family": rep["family"], "side": rep["side"], "session": session, "experiment_id": experiment_id,
            "trial_id": c["trial_id"], "changed": changed, "variant": {**BASELINE, **changed}, "status": "CANDIDATE",
            "label": "CANDIDATE (research on modelled trades; nothing applies until the owner approves)",
            "expected": {"objective_r": c.get("objective_r"), "baseline_r": base, "benefit_r": benefit,
                         "unit": "net R per modelled trade after costs, mean over the walk-forward test years"},
            "uncertainty": {"fold_r": c.get("fold_r"), "worst_fold": c.get("worst_fold"),
                            "positive_share": c.get("positive_share"), "n_test": c.get("n_test"), "t": c.get("t"),
                            "dsr": c.get("dsr"), "fdr_pass": c.get("fdr_pass"), "pbo": (rep.get("pbo") or {}).get("pbo"),
                            "walk_forward_oos_r": wf.get("mean_oos_r"),
                            "walk_forward_baseline_oos_r": wf.get("baseline_mean_oos_r"),
                            "attempts_total": attempts_total, "trial_budget": budget},
            "reasons_to_reject": reasons_to_reject(c, rep, attempts_total, budget)})
    return out


def search_step(*, session: str, families: list[tuple[str, str]], trades: Path, root: Path, out_dir: Path,
                history: list[dict], config: dict, costs: dict, rule: str, validation: dict, max_minutes: float,
                max_trials: int, seed: int, fold_sessions: int, min_trades: int, min_fold_trades: int,
                monotonic: Callable[[], float] = wallclock.monotonic,
                now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                held: Callable[[datetime], bool] | None = None) -> dict:
    """One night's bounded search; every family gets a row (DONE / WAITING_BUDGET / NO_TRADES / STOPPED_FREEZE /
    REFUSED / FAILED). Preparation time counts against the night budget."""
    from backtest.tools import param_search as ps
    held = held or ps.freeze_held
    fp = trades_fingerprint(trades)
    search_dir = out_dir / "search"
    pruned = prune_old(search_dir, fp)
    started, rows, candidates = monotonic(), [], []
    stopped = None
    planned = plan_families(families, history)
    progress = Progress("research loop search", len(planned), unit="family")
    for n, (family, side) in enumerate(planned, 1):
        row = {"family": family, "side": side}
        left = max_minutes - (monotonic() - started) / 60.0
        if stopped:
            rows.append({**row, "state": "STOPPED_FREEZE", "reason": stopped})
            continue
        if held(now()):
            stopped = "the change freeze began (shared.session.change_freeze): the search waits for the close"
            rows.append({**row, "state": "STOPPED_FREEZE", "reason": stopped})
            continue
        if left <= 0:
            rows.append({**row, "state": "WAITING_BUDGET",
                         "reason": f"tonight's {max_minutes:g}-minute budget is used; next night first"})
            continue
        out = search_dir / fp / f"{family}_{side}"
        progress.say(f"family {n} of {len(planned)}: {family} {side}, {left:.0f} of {max_minutes:g} min budget left")
        try:
            ps.check_out_dir(out, root)
            items, meta = ps.prepare_search(SimpleNamespace(out=out, family=family, side=side, trades=Path(trades),
                                                   root=Path(root)), config)
            if not items:
                rows.append({**row, "state": "NO_TRADES", "reason": "no development trade of this family and side"})
                continue
            left = max_minutes - (monotonic() - started) / 60.0
            got = ps.run_search(items, meta, out, family=family, side=side, seed=seed, max_trials=max_trials,
                                max_minutes=max(left, 0.0), fold_sessions=fold_sessions, costs=costs,
                                ambiguous_rule=rule, root=Path(root), now=now, held=held,
                                workers=_search_workers(config))
            rep = ps.report(out, family, side, min_trades, min_fold_trades, validation)
            (out / f"report_{family}_{side}.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
        except ps.Refused as exc:
            rows.append({**row, "state": "REFUSED", "reason": str(exc)})
            continue
        except Exception as exc:  # noqa: BLE001 - recorded on the night's row and in the job result, never silent
            _log.warning("research_loop_search_failed family=%s side=%s error=%s", family, side, type(exc).__name__)
            rows.append({**row, "state": "FAILED", "reason": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        eid = got["experiment_id"]
        total = rep["attempts"] + earlier_attempts(history, family, side, eid)
        budget = trial_budget(len(meta["dev_sessions"]), validation)
        found = candidates_of(rep, session, eid, total, budget)
        candidates.extend(found)
        rows.append({**row, "state": "DONE", "experiment_id": eid, "run": {k: got[k] for k in
                                                                            ("done", "failed", "cancelled", "skipped_resume")},
                     "attempts": rep["attempts"], "attempts_all_nights": total, "trial_budget": budget,
                     "dev_from": meta["dev_sessions"][0], "dev_to": meta["dev_sessions"][-1],
                     "holdout_from": meta["holdout_from"], "holdout": "never loaded (dropped while the file was read)",
                     "dropped_not_development": meta.get("dropped_not_development"),
                     "baseline": rep.get("baseline"), "best": (rep.get("top") or [None])[0],
                     "walk_forward_selection": {k: (rep.get("walk_forward_selection") or {}).get(k)
                                                for k in ("mean_oos_r", "baseline_mean_oos_r")},
                     "pbo": (rep.get("pbo") or {}).get("pbo"), "candidates": len(found)})
    return {"families": rows, "candidates": candidates, "trades_fingerprint": fp, "pruned": pruned,
            "budget": {"max_minutes": max_minutes, "max_trials_per_family": max_trials,
                       "minutes_used": round((monotonic() - started) / 60.0, 2)},
            "mode": "RESEARCH on development folds only; candidates for owner review, never applied"}


# ── step 1b (T-2770): the strategy matrix by timeframe ─────────────────────────────────────────────────────────────
MATRIX_TIMEFRAMES = ("5m", "15m", "30m", "60m", "D")
MATRIX_STUDY = "backtest.tools.strategy_matrix_study"
MATRIX_LABEL = "MODELLED / RESEARCH: pre-registered strategy matrix on development sessions; nothing applied"
MATRIX_ROW_KEYS = ("trades", "sessions", "win_rate", "mean_net_r", "mean_net_r_ci95", "profit_factor", "cost_per_trade_r")


def plan_timeframes(history: list[dict]) -> list[str]:
    """Least recently run timeframe slice first (never run = first), ties in MATRIX_TIMEFRAMES order."""
    last: dict[str, str] = {}
    for body in history:
        for row in (body.get("matrix") or {}).get("timeframes") or []:
            if row.get("state") == "DONE":
                last[row["timeframe"]] = max(last.get(row["timeframe"], ""), str(body.get("session") or ""))
    return sorted(MATRIX_TIMEFRAMES, key=lambda tf: (last.get(tf, ""), MATRIX_TIMEFRAMES.index(tf)))


def slice_minutes(history: list[dict], tf: str) -> float | None:
    """How long the newest DONE slice of ``tf`` took (None before the first)."""
    for body in history:
        for row in (body.get("matrix") or {}).get("timeframes") or []:
            if row.get("timeframe") == tf and row.get("state") == "DONE" and to_float(row.get("minutes")) is not None:
                return float(row["minutes"])
    return None


def matrix_config_version() -> str:
    """The pre-registration version the matrix trials count under (both pre-registration files' bytes)."""
    from backtest.tools import strategy_matrix_study as sm
    return hashlib.sha256(sm.PREREG.read_bytes() + sm.LIVE_PREREG.read_bytes()).hexdigest()[:12]


def matrix_trial_rows(names: list[str], session: str, version: str) -> list[dict]:
    """One study-register row per variant run (the reference variant is not a trial)."""
    from backtest.tools.strategy_matrix_study import VARIANTS
    reference = VARIANTS[0]
    return [{"source": "STUDY", "scope": "RESEARCH", "ticket": "T-2770", "study": MATRIX_STUDY,
             "family": "STRATEGY_MATRIX", "layer": "MODELLED", "variant": n, "evaluated_at": session,
             "config_version": version, "status": "STUDY_VARIANT", "development": None}
            for n in names if n != reference]


def register_matrix_trials(rows: list[dict], ledger: Path, register: Path | None = None) -> int:
    """Append to ``ledger`` the variants neither it nor the committed study register holds yet: a pre-registered variant
    counts once however often it is re-run (the T-2642 grid is registered already; the live-family rows are new), never
    once per night; returns how many were added."""
    from backtest import trial_ledger as tl
    register = register or tl.STUDY_REGISTER
    key = lambda r: (r.get("study"), r.get("layer"), r.get("variant"))   # noqa: E731
    seen = {key(r) for r in tl.read_rows(register) + tl.read_rows(ledger)}
    fresh = [r for r in rows if key(r) not in seen]
    if fresh:
        tl.append_jsonl(ledger, fresh)
    return len(fresh)


def matrix_rows(card: dict) -> list[dict]:
    """The compact by-timeframe rows the Tuning and Performance cards read (from the study's card JSON)."""
    out = []
    for r in card.get("rows") or []:
        out.append({"variant": r["variant"], "instrument": r["instrument"], "family": r["family"],
                    "timeframe": r["timeframe"], "live_family": bool(r.get("live_family")), "status": r["status"],
                    "positive_years": r.get("positive_years"), "dsr": r.get("dsr"),
                    "selection": {k: (r.get("selection") or {}).get(k) for k in MATRIX_ROW_KEYS},
                    "oos": {k: (r.get("oos") or {}).get(k) for k in MATRIX_ROW_KEYS}})
    return out


def matrix_step(*, session: str, history: list[dict], out_dir: Path, max_minutes: float,
                run_slice: Callable[[str, Path], dict], register: Callable[[list[str]], int] | None = None,
                monotonic: Callable[[], float] = wallclock.monotonic,
                now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                held: Callable[[datetime], bool] | None = None) -> dict:
    """The strategy matrix one timeframe slice at a time, least recently run first, inside the night budget: the first
    slice of a night always starts (so a short budget still moves on, one slice a night); a later one starts only when
    the minutes left cover its last run. Each slice: development sessions only (the study drops the holdout), every
    variant registered as a trial, its rows stored on the night's body (what tuning_progress reads)."""
    if held is None:
        from backtest.tools import param_search as ps
        held = ps.freeze_held
    started, rows, stopped = monotonic(), [], None
    planned = plan_timeframes(history)
    progress = Progress("research loop matrix", len(planned), unit="timeframe")
    for n, tf in enumerate(planned, 1):
        row = {"timeframe": tf}
        left = max_minutes - (monotonic() - started) / 60.0
        need = slice_minutes(history, tf)
        if stopped or held(now()):
            stopped = stopped or "the change freeze began (shared.session.change_freeze): the matrix waits for the close"
            rows.append({**row, "state": "STOPPED_FREEZE", "reason": stopped})
            continue
        if left <= 0 or (any(r["state"] == "DONE" for r in rows) and need is not None and need > left):
            rows.append({**row, "state": "WAITING_BUDGET", "reason": f"tonight's {max_minutes:g}-minute matrix budget "
                         f"is used ({left:.0f} min left, the slice took {need if need is not None else '?'} min); "
                         "a later night runs it first"})
            continue
        t0 = monotonic()
        out = out_dir / tf
        progress.say(f"timeframe {n} of {len(planned)}: {tf}, {left:.0f} of {max_minutes:g} min budget left")
        try:
            out.mkdir(parents=True, exist_ok=True)
            report = run_slice(tf, out)
            from backtest.tools import strategy_matrix_study as sm
            card = sm.card_json(report)
            (out / "strategy_matrix_card.json").write_text(json.dumps(card, indent=1, default=str), encoding="utf-8")
            added = register(list(report["variants"])) if register else 0
        except Exception as exc:  # noqa: BLE001 - recorded on the night's row and in the job result, never silent
            _log.warning("research_loop_matrix_failed timeframe=%s error=%s", tf, type(exc).__name__)
            rows.append({**row, "state": "FAILED", "reason": f"{type(exc).__name__}: {exc}"[:300],
                         "minutes": round((monotonic() - t0) / 60.0, 2)})
            continue
        found = matrix_rows(card)
        rows.append({**row, "state": "DONE", "minutes": round((monotonic() - t0) / 60.0, 2), "variants": len(found),
                     "trials_registered": added, "windows": card.get("windows"), "dsr_trials": card.get("dsr_trials"),
                     "live": card.get("live"), "rows": found,
                     "promising": sum(1 for r in found if r["status"] in ("PROMISING", "SUPPORTED"))})
    return {"timeframes": rows, "label": MATRIX_LABEL, "budget": {"max_minutes": max_minutes,
            "minutes_used": round((monotonic() - started) / 60.0, 2)},
            "mode": "RESEARCH on development sessions only (S2 holdout and embargo dropped); never applied"}


# ── step 2: drift (live paper against what the research promised) ───────────────────────────────────────────────────
def cluster_mean(values: list[tuple[str, float]]) -> dict | None:
    """Mean per idea with a session-clustered standard error (CR1: k/(k-1) small-sample factor); se None under 2
    sessions."""
    n = len(values)
    if not n:
        return None
    mean = sum(v for _, v in values) / n
    resid: dict[str, float] = {}
    for s, v in values:
        resid[s] = resid.get(s, 0.0) + (v - mean)
    k = len(resid)
    se = math.sqrt(k / (k - 1) * sum(x * x for x in resid.values())) / n if k >= 2 else None
    return {"n": n, "sessions": k, "mean": round(mean, 4), "se": _r(se, 6)}


def gap_test(paper: dict, ref_mean: float, ref_se: float | None) -> dict:
    """Two-sided z test of paper mean - reference mean (independent samples, variances added)."""
    var = (paper["se"] or 0.0) ** 2 + (ref_se or 0.0) ** 2
    gap = paper["mean"] - ref_mean
    if var <= 0:
        return {"gap": round(gap, 4), "z": None, "p": None}
    z = gap / math.sqrt(var)
    return {"gap": round(gap, 4), "z": round(z, 3), "p": round(2 * (1 - NormalDist().cdf(abs(z))), 6)}


def _words(family: str, side: str, regime: str) -> str:
    name = f"{family.replace('_', ' ').lower().capitalize()} {side}"
    return name if regime == "ALL" else f"{name} in {regime.replace('_', ' ').lower()} markets"


def _amount(value: float, unit: str) -> str:
    from shared.contracts.money import rupees
    return f"{value:+.2f} R" if unit == "R" else rupees(value, signed=True)


def drift(paper_units: list[dict], replay_units: list[dict], backtest: dict, min_n: int, q: float,
          ci_level: float = 0.95) -> dict:
    """Per (family, side, regime) and (family, side, ALL): the paper record against the REPLAY of the same sessions
    (R) when it has ``min_n`` ideas there, else the backtest (net rupees per lot; regime-matched when available)."""
    from backtest.core.certify import benjamini_hochberg
    closed = [u for u in paper_units if u.get("triggered") and u.get("net_r") is not None]
    groups: dict[tuple, list[dict]] = {}
    for u in closed:
        for regime in ("ALL", u.get("regime") or "UNAVAILABLE"):
            groups.setdefault((u["family"], u["side"], regime), []).append(u)
    replay = [u for u in replay_units if u.get("triggered") and u.get("net_r") is not None]
    bt = {(f["family"], f["side"]): f for f in backtest.get("families") or []}
    zc = NormalDist().inv_cdf(0.5 + ci_level / 2)
    rows, tested = [], {}
    for (family, side, regime), group in sorted(groups.items()):
        sessions = {u["session"] for u in group}
        row = {"family": family, "side": side, "regime": regime, "paper_n": len(group), "sessions": len(sessions)}
        if len(group) < min_n:
            rows.append({**row, "status": "INSUFFICIENT_SAMPLE",
                         "sentence": f"{_words(family, side, regime)}: {len(group)} closed paper ideas, too few to "
                                     f"judge (needs {min_n})."})
            continue
        same = [u for u in replay if (u["family"], u["side"]) == (family, side) and u["session"] in sessions
                and (regime == "ALL" or (u.get("regime") or "UNAVAILABLE") == regime)]
        if len(same) >= min_n:
            unit, basis = "R", "REPLAY_SAME_SESSIONS"
            paper = cluster_mean([(u["session"], u["net_r"]) for u in group])
            ref = cluster_mean([(u["session"], u["net_r"]) for u in same])
            ref_mean, ref_se, ref_words = ref["mean"], ref["se"], f"the replay of the same {len(sessions)} sessions"
            ref_n = ref["n"]
        else:
            f = bt.get((family, side))
            rupees = [(u["session"], u["net_rupees"]) for u in group if u.get("net_rupees") is not None]
            if not f or f.get("expectancy_rs") is None or len(rupees) < min_n:
                rows.append({**row, "status": "NO_REFERENCE", "sentence":
                             f"{_words(family, side, regime)}: no replay of the same days and no backtest figure "
                             "to compare with."})
                continue
            unit = "rupees"
            paper = cluster_mean(rupees)
            ci = f.get("expectancy_ci")
            fam_se = (ci[1] - ci[0]) / (2 * zc) if ci and len(ci) == 2 and None not in ci else None
            reg = next((x for x in f.get("by_regime") or [] if x.get("regime") == regime), None)
            if regime != "ALL" and reg and reg.get("expectancy_rs") is not None and reg.get("trades"):
                basis, ref_mean, ref_n = "BACKTEST_REGIME", float(reg["expectancy_rs"]), int(reg["trades"])
                # the regime's own range is not stored: the family range scaled by sqrt(N_family / N_regime)
                ref_se = fam_se * math.sqrt(int(f["trades"]) / ref_n) if fam_se and f.get("trades") else None
                ref_words = "the backtest in the same market type"
            else:
                basis, ref_mean, ref_se, ref_n = "BACKTEST_FAMILY", float(f["expectancy_rs"]), fam_se, f.get("trades")
                ref_words = "the family's backtest" + ("" if regime == "ALL" else " (all market types)")
        test = gap_test(paper, ref_mean, ref_se)
        key = (family, side, regime)
        tested[key] = test["p"]
        rows.append({**row, "status": "TESTED", "basis": basis, "unit": unit, "paper": paper,
                     "reference": {"mean": round(ref_mean, 4), "se": _r(ref_se, 6), "n": ref_n, "words": ref_words},
                     **test, "reference_range_known": ref_se is not None, "_words": ref_words})
    significant = benjamini_hochberg(tested, q) if tested else set()
    for row in rows:
        if row["status"] != "TESTED":
            continue
        key = (row["family"], row["side"], row["regime"])
        row["significant"] = key in significant
        row["direction"] = "worse" if row["gap"] < 0 else "better" if row["gap"] > 0 else "same"
        unit, words = row["unit"], row.pop("_words")
        verdict = ("larger than chance explains" if row["significant"] else "within what chance explains")
        p = "p unknown" if row["p"] is None else f"p={row['p']:.3f}"
        note = "" if row["reference_range_known"] else " (the backtest's range is unknown: only the paper spread counted)"
        row["sentence"] = (f"{_words(row['family'], row['side'], row['regime'])}: live paper "
                           f"{_amount(row['paper']['mean'], unit)} per idea over {row['paper']['n']} ideas; {words} "
                           f"{_amount(row['reference']['mean'], unit)}. The gap ({_amount(row['gap'], unit)}) is "
                           f"{verdict} ({p}, {len(tested)} groups tested together){note}.")
    flagged = [r for r in rows if r.get("significant")]
    return {"rows": sorted(rows, key=lambda r: (not r.get("significant"), r["status"] != "TESTED", r["family"],
                                                r["side"], r["regime"] != "ALL", r["regime"])),
            "flagged": len(flagged), "tested": len(tested), "fdr_q": q, "min_n": min_n,
            "basis": ("live paper (PAPER_LIVE outcome records) against the REPLAY of the same sessions (rule version "
                      "current) when it has enough ideas there, else the modelled backtest (development sessions); "
                      "session-clustered errors, two-sided z, Benjamini-Hochberg across every group tested"),
            "headline": (f"{len(flagged)} idea group(s) live differ from what the research promised by more than "
                         "chance explains." if flagged else
                         "No idea group's live paper record differs from the research by more than chance explains."
                         if tested else "Not enough closed paper ideas in any group to compare yet.")}


# ── step 3: the morning research report ────────────────────────────────────────────────────────────────────────────
def _type_words(t: dict) -> str:
    return f"{t['family'].replace('_', ' ').lower().capitalize()} {t['side']} {t.get('kind') or ''}".strip()


def _readiness(proof: Callable[[tuple], dict] | None, family: str, side: str, kind: str) -> dict:
    """The type's readiness words from card_readiness.type_proof (T-2878: the one verdict; never judged here)."""
    verdict = proof((family, side, kind)) if proof else None
    if verdict is None:
        return {"readiness": "NOT PROVEN", "readiness_reason": "proof rule unreadable"}
    return {"readiness": "PROVEN" if verdict["proven"] else "NOT PROVEN",   # D-013: a label, never a block
            "readiness_reason": verdict["why"]}


def _ready_line(status: list[dict]) -> str:
    return (f"{len(status)} idea types on paper; {sum(1 for s in status if s['readiness'].startswith('PROVEN'))} proven "
            "on paper, the rest not proven yet (they still alert, labelled).")


def with_current_proof(report: dict | None, proof: Callable[[tuple], dict] | None) -> dict | None:
    """T-2878: a stored morning report read with TODAY's proof verdict (card_readiness.type_proof over the current
    paper ledger and backtest), so the report never says PROVEN while the Desk says watch only. Read only."""
    if not isinstance(report, dict) or not isinstance(report.get("status"), list):
        return report
    out = dict(report)
    for name in ("status", "best", "weak"):
        out[name] = [{**s, **_readiness(proof, s["family"], s["side"], s["kind"])} for s in report.get(name) or []]
    lines = list(report.get("lines") or [])
    out["lines"] = [_ready_line(out["status"])] + lines[1:]
    return out


def build_report(*, session: str, mat: dict, backtest: dict, proof: Callable[[tuple], dict] | None,
                 daily: dict | None, search: dict | None, drift_: dict | None, candidates: list[dict]) -> dict:
    """Every line from the stored evidence; the local AI may only rephrase it (``ai_text`` stays None here)."""
    bt = {(f["family"], f["side"]): f for f in backtest.get("families") or []}
    status = []
    for t in mat.get("by_type") or []:
        f = bt.get((t["family"], t["side"])) or {}
        status.append({"family": t["family"], "side": t["side"], "kind": t["kind"], "closed": t["closed"],
                       "expectancy_r": t["expectancy_r"], "expectancy_r_ci": t["expectancy_r_ci"],
                       "win_rate": t["win_rate"], "sample": t["sample"],
                       **_readiness(proof, t["family"], t["side"], t["kind"]),
                       "certification": f.get("certification") or "NO_BACKTEST",
                       "backtest_expectancy_rs": f.get("expectancy_rs")})
    judged = [s for s in status if s["expectancy_r"] is not None]
    best = sorted((s for s in judged if s["expectancy_r"] > 0), key=lambda s: -s["expectancy_r"])[:3]
    weak = sorted((s for s in judged if s["expectancy_r"] <= 0), key=lambda s: s["expectancy_r"])[:3]
    worse_drift = [r for r in (drift_ or {}).get("rows") or [] if r.get("significant") and r.get("direction") == "worse"]
    deteriorating = [{"type": c["type"], "why": f"mean {c['earlier_mean_net_r']:+.2f} R earlier, {c['now_mean_net_r']:+.2f} R "
                      f"now ({c['sample']})"} for c in ((daily or {}).get("changes") or {}).get("deteriorated") or []]
    deteriorating += [{"type": _words(r["family"], r["side"], r["regime"]), "why": r["sentence"]} for r in worse_drift]
    inc = [r for r in mat.get("incremental") or [] if r.get("verdict") and r["family"] != "ALL"]
    adds = [r for r in inc if r["verdict"] == "adds value"]
    false_conf = [r for r in inc if r["verdict"] == "no added value"]
    regimes = [r for r in mat.get("by_regime") or [] if r.get("expectancy_r") is not None]
    experiments = (search or {}).get("families") or []
    lines = [_ready_line(status)]
    if best:
        lines.append("Best: " + "; ".join(f"{_type_words(s)} {s['expectancy_r']:+.2f} R per idea ({s['closed']})" for s in best) + ".")
    if weak:
        lines.append("Weak: " + "; ".join(f"{_type_words(s)} {s['expectancy_r']:+.2f} R per idea ({s['closed']})" for s in weak) + ".")
    if not judged:
        lines.append("No idea type has enough closed paper ideas to judge yet.")
    if drift_:
        lines.append(drift_["headline"])
    done = [e for e in experiments if e.get("state") == "DONE"]
    if experiments:
        lines.append(f"Tonight's search: {len(done)} of {len(experiments)} families searched, "
                     f"{sum(int((e.get('run') or {}).get('done') or 0) for e in done)} new variants, "
                     f"{len(candidates)} candidate change(s) for your review.")
    return {"session": session, "label": LABEL, "lines": lines, "status": status,
            "best": best, "weak": weak, "deteriorating": deteriorating,
            "confirmations": {"adds_value": [_conf(r) for r in adds], "false_confirmations": [_conf(r) for r in false_conf],
                              "rule": "on the same closed ideas: mean net R of those that passed the check against all"},
            "regimes": {"work": [_reg(r) for r in regimes if r["expectancy_r"] > 0],
                        "fail": [_reg(r) for r in regimes if r["expectancy_r"] <= 0],
                        "too_few": [r["regime"] for r in mat.get("by_regime") or [] if r.get("expectancy_r") is None]},
            "experiments": experiments, "candidates": [c["candidate_id"] for c in candidates],
            "ai_text": None, "ai_rule": "the local AI may only rephrase these numbers; no number comes from it"}


def _conf(r: dict) -> dict:
    return {"type": f"{r['family']} {r['side']} {r['kind']}".strip(), "confirmation": r["confirmation"],
            "delta_mean_net_r": r["delta_mean_net_r"], "passed_n": r["passed"]["n"], "base_n": r["base"]["n"]}


def _reg(r: dict) -> dict:
    return {"regime": r["regime"], "closed": r["closed"], "expectancy_r": r["expectancy_r"],
            "expectancy_r_ci": r.get("expectancy_r_ci")}


# ── the night ──────────────────────────────────────────────────────────────────────────────────────────────────────
def run_night(ledger: PaperLedger, session: str, *, search: Callable[[list[dict]], dict] | None,
              now: Callable[[], datetime] = clk.now, monotonic: Callable[[], float] = wallclock.monotonic,
              backtest_source=None, cfg: dict | None = None, proof=None,
              matrix: Callable[[list[dict]], dict] | None = None) -> dict:
    """search -> matrix -> drift -> report, in this order; a failed step is recorded and the next one still runs."""
    from backtest.splits import load_validation
    from ideas import performance
    from ideas.outcome_records import read_records
    cfg = cfg or performance._settings()
    validation = load_validation()
    q = float((validation.get("backtest_gate") or {}).get("fdr_q", 0.10))
    history = [b for b in read_bodies(ledger, 60) if b.get("session") != session]
    body = {"schema": SCHEMA, "session": session, "label": LABEL, "orders": ORDERS, "live_cards": LIVE_CARDS,
            "steps": [], "search": None, "matrix": None, "drift": None, "report": None, "candidates": []}

    progress = Progress("research loop")
    progress.start(f"session {session}")

    def step(name: str, fn):
        t0, at = monotonic(), now()
        progress.say(f"{name} started")
        try:
            out = fn()
            body["steps"].append({"name": name, "state": "DONE", "started_at": at.isoformat(),
                                  "minutes": round((monotonic() - t0) / 60.0, 2)})
            progress.say(f"{name} done in {minutes_words(body['steps'][-1]['minutes'])}")
            return out
        except Exception as exc:  # noqa: BLE001 - recorded, the night goes on (the job then exits 1)
            _log.warning("research_loop_step_failed step=%s error=%s", name, type(exc).__name__)
            body["steps"].append({"name": name, "state": "FAILED", "started_at": at.isoformat(),
                                  "minutes": round((monotonic() - t0) / 60.0, 2),
                                  "reason": f"{type(exc).__name__}: {exc}"[:300]})
            progress.say(f"{name} FAILED ({type(exc).__name__})")
            return None

    backtest = performance.backtest_families(backtest_source)
    if search is None:
        body["steps"].append({"name": "search", "state": "SKIPPED", "reason": "no backtest trades file to search"})
    else:
        body["search"] = step("search", lambda: search(history))
        body["candidates"] = (body["search"] or {}).get("candidates") or []
    if matrix is None:
        body["steps"].append({"name": "matrix", "state": "SKIPPED", "reason": "no backtest data root for the matrix"})
    else:
        body["matrix"] = step("matrix", lambda: matrix(history))
    records = read_records(ledger)
    units = performance.paper_units(records)
    body["drift"] = step("drift", lambda: drift(units, performance.replay_units(ledger), backtest, int(cfg["min_n"]),
                                                q, float(cfg["ci_level"])))

    def report():
        daily = performance.summary_view(ledger, "daily", session)
        return build_report(session=session, mat=performance.matrix(units, cfg), backtest=backtest, proof=proof,
                            daily=daily if daily.get("status") == "OK" else None, search=body["search"],
                            drift_=body["drift"], candidates=body["candidates"])
    body["report"] = step("report", report)
    body["built_at"] = now().isoformat()
    write_body(ledger, body)
    return body


def proof_rule(ledger: PaperLedger, families: list[dict] | None):
    """T-2878's one proof verdict (ideas/ideas/card_readiness.type_proof) over the paper ledger's type records and
    ``families`` (the backtest family rows; None = unreadable: nothing is proven). None when the rule is unreadable."""
    try:
        from ideas.ideas import card_readiness
        from shared.contracts.ideas_params import load_params
        from ideas.paper_scores import type_records_of
        cfg, records = card_readiness.settings(load_params()), type_records_of(ledger)
    except Exception as exc:  # noqa: BLE001 - the report says the rule is unreadable, never "proven"
        _log.warning("research_loop_proof_unreadable error=%s", type(exc).__name__)
        return None
    return lambda key: card_readiness.type_proof(key, records, families, cfg)


def current_proof(ledger: PaperLedger):
    """The proof verdict at read time: the backtest rows the page route kept (type_lifecycle.kept_families)."""
    from ideas.ideas.type_lifecycle import kept_families
    return proof_rule(ledger, kept_families())


# ── owner decisions: versioned config rows in the ideas store (ui_prefs) ───────────────────────────────────────────
BASE_STATE = {"version": 0, "candidate_id": None, "changed": {}, "label": "the rule in force (the config files)"}


class Refused(ValueError):
    """An owner action that may not apply (unknown / stale / decided candidate, nothing to roll back)."""


def _rows(repo, prefix: str) -> list[dict]:
    with repo.connect() as c:
        rows = c.execute("SELECT id, pref, value, set_at, source FROM ui_prefs WHERE pref LIKE ? ORDER BY id",
                         (prefix + "%",)).fetchall()
    out = []
    for r in rows:
        try:
            out.append({"pref": r["pref"], "set_at": r["set_at"], "by": r["source"], **json.loads(r["value"])})
        except (TypeError, ValueError):
            _log.warning("research_loop_pref_unreadable pref=%s", r["pref"])
    return out


def configs(repo) -> dict[tuple[str, str], dict]:
    """(family, side) -> the newest versioned config row (what is in force) with its history."""
    out: dict[tuple, dict] = {}
    for row in _rows(repo, CONFIG_PREF):
        key = (row["family"], row["side"])
        hist = out.get(key, {}).get("history", [])
        out[key] = {**row, "history": hist + [{k: row.get(k) for k in ("version", "action", "set_at", "by")}
                                               | {"candidate_id": row["applies"].get("candidate_id"),
                                                  "rolled_back": (row.get("rolled_back") or {}).get("candidate_id")}]}
    return out


def decisions(repo) -> dict[str, dict]:
    return {row["pref"][len(DECISION_PREF):]: row for row in _rows(repo, DECISION_PREF)}


def _insert(repo, pref: str, value: dict, by: str) -> None:
    with repo.connect() as c:
        c.execute("INSERT INTO ui_prefs (pref, value, set_at, source) VALUES (?, ?, ?, ?)",
                  (pref, json.dumps(value, sort_keys=True, default=str), clk.now().isoformat(), by[:40]))


def candidate_status(cid: str, latest: set, cfgs: dict, decided: dict, history_ids: set) -> str:
    in_force = {row["applies"].get("candidate_id") for row in cfgs.values()}
    if cid in in_force:
        return "APPROVED"
    history = [h for row in cfgs.values() for h in row["history"]]
    if any(h.get("rolled_back") == cid for h in history):
        return "ROLLED_BACK"
    if any(h.get("candidate_id") == cid and h.get("action") == "APPROVED" for h in history):
        return "REPLACED"   # a later approval of the same family x side took its place
    if cid in decided:
        return str(decided[cid].get("decision") or "REJECTED")
    return "CANDIDATE" if cid in latest else "SUPERSEDED"


def _find(ledger: PaperLedger, cid: str) -> tuple[dict | None, bool]:
    """(the candidate, whether it is from the newest night)."""
    bodies = read_bodies(ledger, 60)
    for i, body in enumerate(bodies):
        for c in body.get("candidates") or []:
            if c.get("candidate_id") == cid:
                return c, i == 0
    return None, False


def approve(repo, ledger: PaperLedger, cid: str, by: str) -> dict:
    cand, newest = _find(ledger, cid)
    if cand is None:
        raise Refused("no such candidate")
    if not newest:
        raise Refused("this candidate is from an earlier night: only the newest night's candidates can be approved")
    status = candidate_status(cid, {cid}, configs(repo), decisions(repo), set())
    if status != "CANDIDATE":
        raise Refused(f"this candidate is already {status.lower().replace('_', ' ')}")
    key = (cand["family"], cand["side"])
    current = configs(repo).get(key)
    state = current["applies"] if current else BASE_STATE
    version = (current["version"] if current else 0) + 1
    value = {"family": key[0], "side": key[1], "version": version, "action": "APPROVED",
             "applies": {"version": version, "candidate_id": cid, "changed": cand["changed"],
                         "variant": cand["variant"], "expected": cand["expected"], "session": cand["session"],
                         "label": "APPROVED research version"},
             "stack": (current["stack"] if current else []) + [state]}
    _insert(repo, f"{CONFIG_PREF}{key[0]}.{key[1]}", value, by)
    return configs(repo)[key]


def reject(repo, ledger: PaperLedger, cid: str, by: str, reason: str = "") -> dict:
    cand, _ = _find(ledger, cid)
    if cand is None:
        raise Refused("no such candidate")
    if candidate_status(cid, {cid}, configs(repo), decisions(repo), set()) != "CANDIDATE":
        raise Refused("this candidate is already decided")
    _insert(repo, DECISION_PREF + cid, {"decision": "REJECTED", "reason": str(reason or "")[:300],
                                        "family": cand["family"], "side": cand["side"]}, by)
    return decisions(repo)[cid]


def rollback(repo, family: str, side: str, by: str) -> dict:
    current = configs(repo).get((family, side))
    if not current or not current.get("stack"):
        raise Refused("nothing to roll back: the rule in force is the config files")
    value = {"family": family, "side": side, "version": current["version"] + 1, "action": "ROLLED_BACK",
             "applies": {**current["stack"][-1], "restored_by_version": current["version"] + 1},
             "rolled_back": {"version": current["applies"].get("version"),
                             "candidate_id": current["applies"].get("candidate_id")},
             "stack": current["stack"][:-1]}
    _insert(repo, f"{CONFIG_PREF}{family}.{side}", value, by)
    return configs(repo)[(family, side)]


def effective_config(repo, family: str, side: str) -> dict:
    """The approved research version of a family x side (BASE_STATE when none): the one reader of an approval."""
    row = configs(repo).get((family, side))
    return row["applies"] if row else dict(BASE_STATE)


# ── the view (GET /api/ideas/research-loop) ────────────────────────────────────────────────────────────────────────
def _when(value) -> datetime | None:
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return out if out.tzinfo else None


def measure_live(units: list[dict], since: str, min_n: int) -> dict:
    """The type's closed paper ideas since an approval: n, mean net R (shown from min_n on)."""
    start = _when(since)
    after = [u for u in units if u.get("triggered") and u.get("net_r") is not None and start is not None
             and (_when(u.get("at")) or start) > start]
    n = len(after)
    mean = round(sum(u["net_r"] for u in after) / n, 4) if n >= min_n and n else None
    return {"since": since, "closed": n, "mean_net_r": mean,
            "sample": "enough to judge" if n >= min_n else f"too few to judge (n={n}, needs {min_n})"}


def _forward_candidate() -> dict | None:
    """T-2770: the forward paper-only candidate from the forward trial ledger (replay data root); None unreadable."""
    try:
        from backtest.tools import forward_paper_trial as fpt
        from backtest.trial_ledger import read_rows
        from ideas import tuning_progress
        rows = read_rows(fpt.default_root() / "forward_trials" / "ledger.jsonl")
        return tuning_progress.forward_candidate(rows, fpt.TRIALS[tuning_progress.FORWARD_TRIAL])
    except Exception as exc:  # noqa: BLE001 - the card says the candidate is unreadable, never "ready"
        _log.warning("research_loop_forward_candidate_unreadable error=%s", type(exc).__name__)
        return None


def _research_rules() -> dict:
    """T-3231: the nightly research rule library (backtest/research_rules.py ``view``, replay data root); stated UNAVAILABLE when unreadable."""
    try:
        from backtest import research_rules
        return research_rules.view()
    except Exception as exc:  # noqa: BLE001 - the card says the library is unreadable, never "no edge"
        _log.warning("research_rules_view_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "reason": f"the research rules could not be read ({type(exc).__name__})"}


def view(repo, ledger: PaperLedger, cfg: dict | None = None) -> dict:
    base = {"schema": SCHEMA, "label": LABEL, "orders": ORDERS, "live_cards": LIVE_CARDS,
            "owner_only": "Approve, reject and roll back work only for the owner on this PC; every other device reads."}
    bodies = read_bodies(ledger, 120)   # the stored nights "Tuning so far" counts (newest first)
    cfgs, decided = configs(repo), decisions(repo)
    latest = bodies[0] if bodies else None
    # owner 4 Nov: Backtest > Tuning's "Tuning so far" (ideas/tuning_progress.py; the committed studies are
    # backtest/study_results.py's raw reports scored with their pre-registered bars)
    from backtest import study_results
    from ideas import tuning_progress
    base["tuning"] = tuning_progress.summary(bodies, cfgs, decided, study_results.read_all(), _forward_candidate())
    base["research_rules"] = _research_rules()   # T-3231: the research rule library's tiers and where it fired today
    latest_ids = {c["candidate_id"] for c in (latest or {}).get("candidates") or []}
    candidates = [{**c, "status": candidate_status(c["candidate_id"], latest_ids, cfgs, decided, set())}
                  for c in (latest or {}).get("candidates") or []]
    in_force = []
    if cfgs:
        from ideas import performance
        from ideas.outcome_records import read_records
        cfg = cfg or performance._settings()
        units = performance.paper_units(read_records(ledger))
        for (family, side), row in sorted(cfgs.items()):
            applies = row["applies"]
            mine = [u for u in units if (u["family"], u["side"]) == (family, side)]
            in_force.append({"family": family, "side": side, "version": row["version"], "action": row["action"],
                             "applies": applies, "set_at": row["set_at"], "by": row["by"],
                             "can_roll_back": bool(row.get("stack")), "history": row["history"],
                             "measured_live": measure_live(mine, row["set_at"], int(cfg["min_n"])),
                             "expected_r": (applies.get("expected") or {}).get("objective_r")})
    if latest is None:
        return {**base, "status": "UNAVAILABLE", "reason": "the research loop has not run yet (nightly job research_loop)",
                "candidates": [], "configs": in_force}
    return {**base, "status": "OK", "session": latest["session"], "built_at": latest.get("built_at"),
            "steps": latest.get("steps"), "report": with_current_proof(latest.get("report"), current_proof(ledger)),
            "drift": latest.get("drift"),
            "search": {k: (latest.get("search") or {}).get(k) for k in ("families", "budget", "mode")},
            "candidates": candidates, "configs": in_force}


# ── CLI (the nightly job) ──────────────────────────────────────────────────────────────────────────────────────────
def _families(trades: Path, layer: tuple[str, str]) -> list[tuple[str, str]]:
    """The family x side pairs of the trades file's searched layer (one streamed pass, names only)."""
    import gzip
    opener = gzip.open if str(trades).endswith(".gz") else open
    out: set = set()
    with opener(trades, "rt", encoding="utf-8") as handle:
        for line in handle:
            if '"family"' not in line:
                continue
            r = json.loads(line)
            if (r.get("layer"), r.get("interval")) == layer and r.get("family") and r.get("side"):
                out.add((r["family"], r["side"]))
    return sorted(out)


def matrix_runner(session: str, out_dir: Path, trades: Path | None, max_minutes: float,
                  trial_ledger_file: Path | None) -> Callable[[list[dict]], dict]:
    """The matrix step bound to the study (each slice = its timeframe's variants and, with the trades file, the live
    families on that timeframe) and the trial ledger the slices register in (None: not registered here)."""
    version = matrix_config_version()

    def run_slice(tf: str, out: Path) -> dict:
        from backtest.tools import strategy_matrix_study as sm
        return sm.run(out, timeframes={tf}, trades=trades)

    def register(names: list[str]) -> int:
        return register_matrix_trials(matrix_trial_rows(names, session, version), trial_ledger_file)

    return lambda history: matrix_step(session=session, history=history, out_dir=out_dir, max_minutes=max_minutes,
                                       run_slice=run_slice, register=register if trial_ledger_file else None)


def _matrix_once(args) -> int:
    """T-2770 'run once now': the matrix part alone (no idea database), every slice inside --max-minutes, its body
    written to --out/matrix_night.json; its trials are registered afterwards in the committed study register."""
    from backtest.core import data_root, load_config
    out = Path(args.out)
    config = load_config()
    root = data_root(config)
    trades = (root / ((config.get("data") or {}).get("trades_file") or "backtest/trades.jsonl")) if root else None
    run = matrix_runner(args.session, out, trades if trades is not None and trades.is_file() else None,
                        args.max_minutes, None)
    body = {"schema": SCHEMA, "session": args.session, "label": LABEL, "matrix": run([])}
    out.mkdir(parents=True, exist_ok=True)
    (out / "matrix_night.json").write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    rows = body["matrix"]["timeframes"]
    print("; ".join(f"{r['timeframe']} {r['state']}" for r in rows))
    return 0 if all(r["state"] == "DONE" for r in rows) else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m ideas.research_loop", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("matrix", help="T-2770: the strategy matrix part once (throwaway container)")
    m.add_argument("--session", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--max-minutes", type=float, default=600.0)
    n = sub.add_parser("night")
    n.add_argument("--session", required=True)
    n.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    n.add_argument("--max-minutes", type=float, default=60.0)
    n.add_argument("--max-trials", type=int, default=120)
    n.add_argument("--seed", type=int, default=1154)
    n.add_argument("--fold-sessions", type=int, default=245)
    n.add_argument("--min-trades", type=int, default=300)
    n.add_argument("--min-fold-trades", type=int, default=30)
    n.add_argument("--matrix-minutes", type=float, default=90.0, help="T-2770: the strategy matrix's night budget")
    args = p.parse_args(argv)
    if args.cmd == "matrix":
        return _matrix_once(args)
    session = date.fromisoformat(args.session).isoformat()
    from ideas.config import trading_db_path
    from ideas.paper_ledger import ledger_path, report_job
    from backtest.tools import param_search as ps
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return 2
    if ps.freeze_held(datetime.now(timezone.utc)):
        report_job(0, 0, None, detail="inside the change freeze: the research loop waits for the close", deferred=True)
        print("DEFERRED: inside the change freeze (shared.session.change_freeze)", file=sys.stderr)
        return 0
    ledger = PaperLedger(ledger_path(db))
    search = None
    from backtest.core import data_root, load_config
    config = load_config()
    root = data_root(config)
    trades = (root / ((config.get("data") or {}).get("trades_file") or "backtest/trades.jsonl")) if root else None
    if trades is not None and trades.is_file():
        from backtest.splits import load_validation
        from option_charges import load_costs
        validation = load_validation()
        rule = (validation.get("labelling") or {}).get("ambiguous_bar_rule", "stop_first")
        families = _families(trades, ps.LAYER)
        out_dir = ledger.database_path.parent / "research_loop"

        def search(history):
            return search_step(session=session, families=families, trades=trades, root=root, out_dir=out_dir,
                               history=history, config=config, costs=load_costs(), rule=rule, validation=validation,
                               max_minutes=args.max_minutes, max_trials=args.max_trials, seed=args.seed,
                               fold_sessions=args.fold_sessions, min_trades=args.min_trades,
                               min_fold_trades=args.min_fold_trades)
    matrix = None
    if root:
        from backtest import trial_ledger
        matrix = matrix_runner(session, ledger.database_path.parent / "research_loop" / "matrix",
                               trades if trades is not None and trades.is_file() else None, args.matrix_minutes,
                               trial_ledger.ledger_path(Path(root)))
    from ideas import performance
    bt = performance.backtest_families(None)   # the same backtest rows the report reads (one page read, kept)
    body = run_night(ledger, session, search=search, matrix=matrix,
                     proof=proof_rule(ledger, bt["families"] if bt.get("status") == "OK" else None))
    failed = [s["name"] for s in body["steps"] if s["state"] == "FAILED"]
    fams = (body.get("search") or {}).get("families") or []
    slices = (body.get("matrix") or {}).get("timeframes") or []
    crashed = crashed_lines(body)
    detail = (f"research loop {session}: steps " + ", ".join(f"{s['name']} {s['state']}" for s in body["steps"])
              + f"; {sum(1 for f in fams if f.get('state') == 'DONE')}/{len(fams)} families searched, "
              f"{len(body['candidates'])} candidate(s), {(body.get('drift') or {}).get('flagged', 0)} drift flag(s), "
              f"{sum(1 for r in slices if r.get('state') == 'DONE')}/{len(slices)} matrix timeframe slice(s)"
              + ("; FAILED: " + "; ".join(crashed) if crashed else ""))
    report_job(len(body["steps"]), len(body["steps"]), len(STEPS), detail=detail)
    print(detail)
    return 1 if failed or crashed else 0


def crashed_lines(body: dict) -> list[str]:
    """T-3862: one plain line per family search or matrix slice that crashed (state FAILED). A step that ran but had a
    crash inside it fails the job, so a crashed search never reads as SUCCESS (17 Nov: the 44 EMA pullback CE / PE
    searches crashed while the job said SUCCESS). Pure."""
    out = [f"the search for {f.get('family')} {f.get('side')} crashed ({f.get('reason') or 'no reason given'})"
           for f in (body.get("search") or {}).get("families") or [] if f.get("state") == "FAILED"]
    out += [f"the strategy matrix slice {r.get('timeframe')} crashed ({r.get('reason') or 'no reason given'})"
            for r in (body.get("matrix") or {}).get("timeframes") or [] if r.get("state") == "FAILED"]
    return out


if __name__ == "__main__":
    sys.exit(main())
