"""Owner 4 Nov 2026 ("how our tuning is going"): the committed results of the offline research studies, read for
Backtest > Tuning's "Tuning so far" card. RESEARCH / SIMULATED; read only; nothing here changes a live value.

Each folder of ``backtest/studies/results/<date>-<name>/`` holds the study's own raw report files exactly as its tool
wrote them (copied when the study's trials are registered, backtest/trial_ledger.py) and a ``study.json`` naming the
study (title, date, tool, pre-registration). The verdicts are computed here from those raw files with the success bar
the study's pre-registration fixed BEFORE it ran (cited per bar below); nothing is typed in.

    kind param_search   report_<FAMILY>_<SIDE>.json of backtest.tools.param_search: trials, the best variant with its
                        walk-forward folds, and the tool's own per-trial status (CANDIDATE / NOT_PROVEN)
    kind preregistered  study_<digest>_holdout.json of backtest.tools.preregistered_study, bar of
                        backtest/studies/t2736_preregistration.json success_bar
    kind ema_cross      ema_cross_report.json of backtest.tools.ema_cross_study, bar of
                        backtest/studies/ema_cross_preregistration.json success_bar
    kind strategy_matrix strategy_matrix_card_<timeframe>.json of backtest.tools.strategy_matrix_study (T-2770: one per
                        timeframe slice, live families re-sampled included), statuses of the T-2642 pre-registration
Pure Python (no service import).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "studies" / "results"
SUPPORTED, NOT_PROVEN = "SUPPORTED", "NOT PROVEN"
_log = logging.getLogger(__name__)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _gt(v, bar) -> bool:
    n = _num(v)
    return n is not None and n > bar


def _ge(v, bar) -> bool:
    n = _num(v)
    return n is not None and n >= bar


def _read(path: Path) -> dict | None:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _log.warning("study_result_unreadable file=%s error=%s", path.name, type(exc).__name__)
        return None
    return body if isinstance(body, dict) else None


# ── param_search: the tool's own statuses ──────────────────────────────────────────────────────────────────────────
def search_family(rep: dict) -> dict:
    top = (rep.get("top") or [None])[0] or {}
    folds = {k: v for k, v in (top.get("fold_r") or {}).items() if _num(v) is not None}
    cands = rep.get("candidates") or []
    return {"family": rep.get("family"), "side": rep.get("side"), "trials": rep.get("attempts"),
            "baseline_r": (rep.get("baseline") or {}).get("objective_r"),
            "best": {"changed": top.get("changed"), "objective_r": top.get("objective_r"),
                     "positive_share": top.get("positive_share"), "worst_fold": top.get("worst_fold"),
                     "folds": len(folds), "folds_positive": sum(1 for v in folds.values() if v > 0),
                     "status": top.get("status")} if top else None,
            "walk_forward_oos_r": (rep.get("walk_forward_selection") or {}).get("mean_oos_r"),
            "pbo": (rep.get("pbo") or {}).get("pbo"), "candidates": len(cands),
            "verdict": "CANDIDATE" if cands else NOT_PROVEN}


# ── pre-registered staged study: t2736_preregistration.json success_bar ─────────────────────────────────────────────
# "SUPPORTED only if, for the PRIMARY rule set: holdout mean net R per session > 0 and per trade > 0 with holdout session
# t >= 2.0; development: per-session walk-forward folds positive in >= 50 % and DSR >= 0.95. Anything else is NOT PROVEN."
STAGED_T_MIN, STAGED_FOLDS_MIN, STAGED_DSR_MIN = 2.0, 0.5, 0.95


def staged_rule_set(s: dict) -> dict:
    h, d, f = s.get("holdout") or {}, s.get("development") or {}, s.get("folds") or {}
    t = (h.get("session_t") or {}).get("t")
    dsr = (f.get("dsr") or {}).get("dsr")
    ok = (_gt(h.get("mean_r_session"), 0) and _gt(h.get("mean_r_trade"), 0) and _ge(t, STAGED_T_MIN)
          and _ge(f.get("positive_share_sessions"), STAGED_FOLDS_MIN) and _ge(dsr, STAGED_DSR_MIN))
    return {"label": s.get("label"), "primary": str(s.get("label") or "").startswith("PRIMARY"),
            "dev_r_session": d.get("mean_r_session"), "holdout_r_session": h.get("mean_r_session"),
            "holdout_r_trade": h.get("mean_r_trade"), "holdout_t": t, "holdout_trades": h.get("n"),
            "folds_positive_share": f.get("positive_share_sessions"), "dsr": dsr,
            "verdict": SUPPORTED if ok else NOT_PROVEN}


def staged_study(body: dict) -> list[dict]:
    out = []
    for key, sets in sorted((body.get("families") or {}).items()):
        family, _, side = key.partition("|")
        rows = {name: staged_rule_set(s) for name, s in sorted(sets.items()) if isinstance(s, dict)}
        primary = next((r for r in rows.values() if r["primary"]), None)
        out.append({"family": family, "side": side, "rule_sets": rows,
                    "verdict": primary["verdict"] if primary else NOT_PROVEN,
                    "supported_rule_sets": sum(1 for r in rows.values() if r["verdict"] == SUPPORTED)})
    return out


# ── EMA crossover study: ema_cross_preregistration.json success_bar ────────────────────────────────────────────────
# "SUPPORTED only if its out-of-sample mean net R after costs is > 0 with the 95 % session-bootstrap interval above 0,
# its selection-window mean net R is > 0 and >= 50 % of its selection years are positive; anything else is NOT PROVEN."
EMA_YEARS_MIN = 0.5


def ema_variant(v: dict) -> str:
    sel, oos = v.get("selection") or {}, v.get("oos") or {}
    ci = oos.get("mean_net_r_ci95") or [None]
    ok = (_gt(oos.get("mean_net_r"), 0) and _gt(ci[0], 0) and _gt(sel.get("mean_net_r"), 0)
          and _ge(v.get("positive_years"), EMA_YEARS_MIN))
    return SUPPORTED if ok else NOT_PROVEN


def ema_study(body: dict) -> dict:
    variants = body.get("variants") or {}
    scored = {name: ema_variant(v) for name, v in variants.items()}
    oos = {name: _num(((v.get("oos") or {}).get("mean_net_r"))) for name, v in variants.items()}
    best = max((n for n in oos if oos[n] is not None), key=lambda n: oos[n], default=None)
    pairs = {"slow_20_better": 0, "slow_21_better": 0, "same": 0}
    for name in variants:
        if "|EMA9/20|" not in name:
            continue
        a, b = oos.get(name), oos.get(name.replace("|EMA9/20|", "|EMA9/21|"))
        if a is None or b is None:
            continue
        pairs["slow_20_better" if a > b else "slow_21_better" if b > a else "same"] += 1
    bv = variants.get(best) or {}
    return {"variants": len(variants), "supported": sum(1 for x in scored.values() if x == SUPPORTED),
            "verdict": SUPPORTED if any(x == SUPPORTED for x in scored.values()) else NOT_PROVEN,
            "best": {"variant": best, "oos_r": oos.get(best), "selection_r": (bv.get("selection") or {}).get("mean_net_r"),
                     "positive_years": bv.get("positive_years"), "verdict": scored.get(best)} if best else None,
            "pairs_20_vs_21": pairs, "windows": body.get("windows")}


# ── T-2770 strategy matrix by timeframe: the study's own pre-registered statuses (t2642 prereg success_bar) ──────
MATRIX_TIMEFRAMES = ("5m", "15m", "30m", "60m", "D")
MATRIX_KEYS = ("trades", "mean_net_r", "win_rate", "profit_factor")


def matrix_row(r: dict) -> dict:
    """One compact card row (strategy_matrix_study.card_json) for the Tuning / Performance timeframe column."""
    sel, oos = r.get("selection") or {}, r.get("oos") or {}
    return {"variant": r.get("variant"), "timeframe": r.get("timeframe"), "family": r.get("family"),
            "instrument": r.get("instrument"), "live_family": bool(r.get("live_family")), "status": r.get("status"),
            "positive_years": r.get("positive_years"), "selection": {k: sel.get(k) for k in MATRIX_KEYS},
            "oos": {k: oos.get(k) for k in MATRIX_KEYS}}


def matrix_study(cards: list[dict]) -> dict:
    rows = [matrix_row(r) for c in cards for r in (c.get("rows") or [])]
    by_tf = []
    for tf in MATRIX_TIMEFRAMES:
        mine = [r for r in rows if r["timeframe"] == tf]
        if mine:
            by_tf.append({"timeframe": tf, "variants": len(mine),
                          "promising": sum(1 for r in mine if r["status"] in ("PROMISING", SUPPORTED)),
                          "supported": sum(1 for r in mine if r["status"] == SUPPORTED),
                          "live_rows": sum(1 for r in mine if r["live_family"])})
    return {"rows": rows, "by_timeframe": by_tf, "variants": len(rows),
            "supported": sum(1 for r in rows if r["status"] == SUPPORTED),
            "promising": sum(1 for r in rows if r["status"] == "PROMISING"),
            "verdict": SUPPORTED if any(r["status"] == SUPPORTED for r in rows) else NOT_PROVEN,
            "windows": next((c.get("windows") for c in cards if c.get("windows")), None)}


# ── the folder ─────────────────────────────────────────────────────────────────────────────────────────────────────
def read_study(folder: Path) -> dict | None:
    meta = _read(folder / "study.json")
    if not meta:
        return None
    kind = meta.get("kind")
    out = {"id": folder.name, "title": meta.get("title"), "ran": meta.get("ran"), "kind": kind,
           "label": meta.get("label"), "rules": meta.get("rules"), "prereg": meta.get("prereg"), "tool": meta.get("tool")}
    if kind == "param_search":
        reps = [r for r in (_read(p) for p in sorted(folder.glob("report_*.json"))) if r]
        fams = [search_family(r) for r in reps]
        out.update(families=fams, trials=sum(int(f["trials"] or 0) for f in fams),
                   verdict="CANDIDATE" if any(f["verdict"] == "CANDIDATE" for f in fams) else NOT_PROVEN)
    elif kind == "preregistered":
        body = next((b for b in (_read(p) for p in sorted(folder.glob("study_*_holdout.json"))) if b), None)
        if not body:
            return None
        fams = staged_study(body)
        out.update(families=fams, holdout_scored=bool(body.get("holdout_scored")), trials=body.get("trials_counted"),
                   verdict=SUPPORTED if any(f["verdict"] == SUPPORTED for f in fams) else NOT_PROVEN)
    elif kind == "ema_cross":
        body = _read(folder / "ema_cross_report.json")
        if not body:
            return None
        out.update(ema_study(body))
        out["trials"] = out["variants"]
    elif kind == "strategy_matrix":
        cards = [c for c in (_read(p) for p in sorted(folder.glob("strategy_matrix_card*.json"))) if c]
        if not cards:
            return None
        out.update(matrix_study(cards))
        out["trials"] = out["variants"]
    else:
        return None
    return out


def read_all(root: Path = RESULTS_DIR) -> list[dict]:
    """Every committed study, newest first ([] when none)."""
    if not root.is_dir():
        return []
    studies = [s for s in (read_study(d) for d in sorted(root.iterdir()) if d.is_dir()) if s]
    return sorted(studies, key=lambda s: (str(s.get("ran") or ""), s["id"]), reverse=True)
