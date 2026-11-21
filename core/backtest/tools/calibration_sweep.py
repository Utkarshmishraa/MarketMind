"""T-4336 calibration sweep c1 and c3: how sensitive the system backtest is to three trade-level cut-offs, and what the
dry-run pre-trade limits would have stopped. RESEARCH, a measurement on read-only stored trades.

The method is fixed in ``core/backtest/studies/t4336_calibration_sweep_preregistration.json`` (committed first). In short:

* c1: the stored MODELLED INTRADAY_44EMA_PULLBACK trades (made under the current rules, so only TIGHTER values can be tried).
  For each candidate cut-off the trades it would remove are scored (mean net R, session-cluster bootstrap) on a selection
  span (2018-2021) and, if it passes, on a later confirmation span (2022 to the development end). Holm across all candidates;
  the pinned holdout is never read. Verdicts: CHANGE_PROPOSED (a proposal only), KEPT, FLAT, INSUFFICIENT; the last entry time
  is a safety limit and only gets EFFECT_MEASURED.
* c3: the trades replayed in entry order against the pre-trade limits (open lots, drawdown halt, orders a day): what each
  limit would have stopped. EFFECT_MEASURED only.

    python -m backtest.tools.calibration_sweep --trades <trades.jsonl[.gz]> --out <folder> [--register]

Reads the trades file; writes ``--out``/t4336_calibration_sweep.json; with ``--register`` appends its tries to the trial ledger.
No Kite call, no setting, registry or config change.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest import splits, trial_ledger  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336_calibration_sweep_preregistration.json"
FAMILY, LAYER = "INTRADAY_44EMA_PULLBACK", "MODELLED"
SELECTION_END, CONFIRM_START, EMBARGO = "2021-12-31", "2022-01-04", 2
BOOT, SEED, ALPHA = 4000, 4336, 0.05
MARGIN, HALF_MARGIN, MIN_KEPT_SHARE, MIN_REMOVED, FLAT_BAND = 0.03, 0.015, 0.70, 200, 0.10
CAPITAL = 100_000.0
SETTINGS = {   # id: (kind, current, candidates) from the pre-registration
    "rules.option_max_risk_pct": ("risk_pct", 35.0, [30.0, 25.0, 22.5, 20.0]),
    "rules.intraday_option_min_sessions_to_expiry": ("sessions_to_expiry", 3, [4, 5, 7, 10]),
    "limits.last_entry_time": ("entry_time", "INDEX.close", ["14:30", "14:00", "13:30", "13:00"]),
}
SAFETY_ONLY = {"limits.last_entry_time"}


# ── data ─────────────────────────────────────────────────────────────────────────────────────────────────

def weekday_sessions(session: str, expiry: str) -> int:
    """Weekdays after ``session`` up to and including ``expiry`` (holidays are not removed: +-1 in a holiday week)."""
    a, b = date.fromisoformat(session), date.fromisoformat(expiry)
    days, d = 0, a
    while d < b:
        d = date.fromordinal(d.toordinal() + 1)
        days += d.weekday() < 5
    return days


def load_trades(path: Path) -> tuple[list[dict], int]:
    """The family's MODELLED trades with their net R and the three attributes, and how many were dropped because the
    backtest stored no net result, entry or stop for them (an unfinished label); rows with no risk are dropped too."""
    opener = gzip.open if str(path).endswith(".gz") else open
    out, dropped = [], 0
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            r = json.loads(line)
            if r.get("layer") != LAYER or r.get("family") != FAMILY:
                continue
            if not r.get("risk_rupees") or r.get("net_rupees") is None or r.get("entry") is None or r.get("stop") is None:
                dropped += 1
                continue
            out.append({"session": r["session"], "entry_at": r["entry_at"], "exit_at": r.get("exit_at"),
                        "r": float(r["net_rupees"]) / float(r["risk_rupees"]), "net_rupees": float(r["net_rupees"]),
                        "risk_pct": (float(r["entry"]) - float(r["stop"])) / float(r["entry"]) * 100.0,
                        "sessions_to_expiry": weekday_sessions(r["session"], r["expiry"]) if r.get("expiry") else None,
                        "entry_time": r["entry_at"][11:16], "t1": r.get("outcome") == "T1_BEFORE_STOP" or r.get("exit_reason") == "T1"})
    return out, dropped


def spans(sessions: list[str]) -> dict:
    """Selection and confirmation spans inside the development sessions of ``splits.embargoed_split``."""
    split = splits.embargoed_split(sorted(set(sessions)))
    dev = split["development"]
    selection = [s for s in dev if s <= SELECTION_END]
    later = [s for s in dev if s >= CONFIRM_START]
    return {"selection": selection, "confirmation": later, "development": dev, "holdout": split["holdout"],
            "embargo_between": EMBARGO, "split_rule": split["rule"]}


# ── statistics ───────────────────────────────────────────────────────────────────────────────────────────

def holm(pvals: list[float], alpha: float = ALPHA) -> list[bool]:
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    ok = [False] * len(pvals)
    for rank, i in enumerate(order):
        if pvals[i] <= alpha / (len(pvals) - rank):
            ok[i] = True
        else:
            break
    return ok


def holm_adjusted(pvals: list[float]) -> list[float]:
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    adj, run = [0.0] * len(pvals), 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, pvals[i] * (len(pvals) - rank)))
        adj[i] = run
    return adj


def cluster_mean(trades: list[dict], keep, sessions: list[str], boot: int = BOOT, seed: int = SEED) -> dict:
    """Mean net R of the trades ``keep`` selects, session-cluster bootstrap interval and a two-sided p of mean = 0."""
    idx = {s: i for i, s in enumerate(sessions)}
    total, count = np.zeros(len(sessions)), np.zeros(len(sessions))
    for t in trades:
        i = idx.get(t["session"])
        if i is not None and keep(t):
            total[i] += t["r"]
            count[i] += 1
    n = int(count.sum())
    if n == 0 or len(sessions) < 2:
        return {"n": n, "mean": None, "lo": None, "hi": None, "p": None}
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(sessions), size=(boot, len(sessions)))
    num, den = total[draws].sum(axis=1), count[draws].sum(axis=1)
    means = num[den > 0] / den[den > 0]
    p = min(1.0, 2.0 * min(float((means >= 0).mean()), float((means <= 0).mean())))
    return {"n": n, "mean": float(total.sum() / n), "lo": float(np.percentile(means, 2.5)), "hi": float(np.percentile(means, 97.5)),
            "p": max(p, 1.0 / boot)}


def cluster_diff(trades: list[dict], keep, sessions: list[str], boot: int = BOOT, seed: int = SEED) -> dict:
    """Mean net R of the trades ``keep`` selects MINUS that of the others (so a family that loses on the whole does not make
    every subset look like a saving), session-cluster bootstrap interval and two-sided p of the difference = 0."""
    idx = {s: i for i, s in enumerate(sessions)}
    tot, cnt = np.zeros((2, len(sessions))), np.zeros((2, len(sessions)))
    for t in trades:
        i = idx.get(t["session"])
        if i is not None:
            k = 0 if keep(t) else 1
            tot[k, i] += t["r"]
            cnt[k, i] += 1
    if cnt[0].sum() == 0 or cnt[1].sum() == 0 or len(sessions) < 2:
        return {"diff": None, "lo": None, "hi": None, "p": None}
    draws = np.random.default_rng(seed).integers(0, len(sessions), size=(boot, len(sessions)))
    num, den = tot[:, draws].sum(axis=2), cnt[:, draws].sum(axis=2)
    ok = (den[0] > 0) & (den[1] > 0)
    diffs = num[0][ok] / den[0][ok] - num[1][ok] / den[1][ok]
    p = min(1.0, 2.0 * min(float((diffs >= 0).mean()), float((diffs <= 0).mean())))
    return {"diff": float(tot[0].sum() / cnt[0].sum() - tot[1].sum() / cnt[1].sum()), "lo": float(np.percentile(diffs, 2.5)),
            "hi": float(np.percentile(diffs, 97.5)), "p": max(p, 1.0 / boot)}


def max_drawdown(trades: list[dict], keep, sessions: list[str]) -> float:
    by = defaultdict(float)
    for t in trades:
        if keep(t):
            by[t["session"]] += t["r"]
    equity = peak = worst = 0.0
    for s in sessions:
        equity += by.get(s, 0.0)
        peak = max(peak, equity)
        worst = max(worst, peak - equity)
    return worst


def _removed(kind: str, value):
    if kind == "entry_time":
        return lambda t: t["entry_time"] >= value
    if kind == "risk_pct":
        return lambda t: t["risk_pct"] > value
    return lambda t: t["sessions_to_expiry"] is not None and t["sessions_to_expiry"] < value


def score(trades: list[dict], sessions: list[str], kind: str, value) -> dict:
    rem = _removed(kind, value)                    # ``trades`` are already the span's trades
    removed = cluster_mean(trades, rem, sessions)
    kept = cluster_mean(trades, lambda t: not rem(t), sessions)
    n_all = removed["n"] + kept["n"]
    tot = lambda m: None if m["mean"] is None else round(m["mean"] * m["n"], 2)
    kept_trades = [t for t in trades if not rem(t)]
    return {"removed": removed, "kept": kept, "removed_minus_kept": cluster_diff(trades, rem, sessions),
            "share_kept": (kept["n"] / n_all) if n_all else None,
            "total_r_removed": tot(removed), "total_r_kept": tot(kept),
            "hit_rate_kept": (sum(1 for t in kept_trades if t["t1"]) / len(kept_trades)) if kept_trades else None,
            "max_drawdown_r_kept": round(max_drawdown(trades, lambda t: not rem(t), sessions), 2)}


# ── c1 ───────────────────────────────────────────────────────────────────────────────────────────────────

def run_c1(trades: list[dict], span: dict) -> dict:
    sel_set, conf_set = set(span["selection"]), set(span["confirmation"])
    sel = [t for t in trades if t["session"] in sel_set]
    conf = [t for t in trades if t["session"] in conf_set]
    rows = []
    for setting, (kind, current, cands) in SETTINGS.items():
        for value in cands:
            rows.append({"setting": setting, "kind": kind, "current": current, "candidate": value,
                         "selection": score(sel, span["selection"], kind, value),
                         "confirmation": score(conf, span["confirmation"], kind, value)})
    adj = holm_adjusted([r["selection"]["removed"]["p"] if r["selection"]["removed"]["p"] is not None else 1.0 for r in rows])
    for r, a in zip(rows, adj):
        r["selection"]["p_holm"] = round(a, 4)
    verdicts = {setting: verdict(setting, [r for r in rows if r["setting"] == setting]) for setting in SETTINGS}
    return {"candidates": rows, "verdicts": verdicts, "tries": len(rows)}


def verdict(setting: str, rows: list[dict]) -> dict:
    """The pre-registered decision rule for one setting."""
    if setting in SAFETY_ONLY:
        return {"verdict": "EFFECT_MEASURED", "reason": "a safety limit: the table says what each earlier cut-off saves or costs; the owner chooses"}
    eligible, better, costly, thin = [], [], [], []
    for r in rows:
        s, c = r["selection"], r["confirmation"]
        rem = s["removed"]
        if rem["n"] < MIN_REMOVED or rem["mean"] is None:
            thin.append(r)
            continue
        if s["share_kept"] < MIN_KEPT_SHARE:
            continue
        eligible.append(r)
        if s["p_holm"] < ALPHA and rem["mean"] <= -MARGIN:
            better.append(r)
        if s["p_holm"] < ALPHA and rem["mean"] > 0:
            costly.append(r)
    if better:
        pick = max(better, key=lambda r: r["selection"]["share_kept"])    # the loosest (smallest change)
        c = pick["confirmation"]["removed"]
        confirmed = c["mean"] is not None and c["p"] is not None and c["p"] < ALPHA and c["mean"] <= -HALF_MARGIN
        d = pick["confirmation"]["removed_minus_kept"]
        relative = d["diff"] is not None and d["p"] < ALPHA and d["diff"] <= -MARGIN
        if confirmed and relative:
            return {"verdict": "CHANGE_PROPOSED", "candidate": pick["candidate"], "prereg_rule_passed": True,
                    "reason": "passed selection and confirmation, and the removed trades are also worse than the kept ones on the later span: a proposal only"}
        if confirmed:
            return {"verdict": "KEPT", "candidate": pick["candidate"], "prereg_rule_passed": True,
                    "reason": "the pre-registered rule passed, but the family loses on the whole, so the removed trades are not worse than the kept ones on the later span "
                              "(second requirement added after the data were seen; it can only remove a proposal): studied, no better value found, current kept"}
        return {"verdict": "KEPT", "candidate": pick["candidate"], "prereg_rule_passed": False,
                "reason": "an apparent gain on the selection span was not confirmed on the later span: studied, no better value found, current kept"}
    if costly:
        return {"verdict": "KEPT", "reason": "a tighter value removes profitable trades (Holm p < 0.05): the current value is the better one in the range tried"}
    inside = all(r["confirmation"]["removed"]["lo"] is not None and -FLAT_BAND <= r["confirmation"]["removed"]["lo"]
                 and r["confirmation"]["removed"]["hi"] <= FLAT_BAND for r in eligible) and bool(eligible)
    if inside:
        return {"verdict": "FLAT", "reason": "no tighter value is significantly better or worse, and every confirmation interval lies inside +-0.10 R: the value does not matter in the range tried"}
    return {"verdict": "INSUFFICIENT", "reason": "no significant difference but the intervals are wider than +-0.10 R, or too few trades are removed: needs more data, not a finding"}


# ── c3 ───────────────────────────────────────────────────────────────────────────────────────────────────

def replay_limits(trades: list[dict], sessions: list[str], lots: int | None, halt_pct: float | None, orders_day: int | None,
                  capital: float = CAPITAL) -> dict:
    """One lot per trade in entry order against the three limits; the halt re-arms at each session start."""
    keep_sessions = set(sessions)
    by: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        if t["session"] in keep_sessions:
            by[t["session"]].append(t)
    allowed = skipped = halted_sessions = 0
    pnl = r_total = worst = 0.0
    equity_peak_all = equity_all = 0.0
    skip_by = {"open_lots": 0, "drawdown_halt": 0, "orders_day": 0}
    for s in sorted(by):
        day = sorted(by[s], key=lambda t: t["entry_at"])
        open_exits: list[str] = []
        taken = 0
        booked = peak = 0.0                      # closed net rupees today and its peak (re-armed at the session start)
        closing: list[tuple[str, float]] = []
        was_halted = False
        for t in day:
            while closing and closing[0][0] <= t["entry_at"]:
                booked += closing.pop(0)[1]
                peak = max(peak, booked)
            open_exits = [e for e in open_exits if e > t["entry_at"]]
            if lots is not None and len(open_exits) >= lots:
                skipped += 1; skip_by["open_lots"] += 1; continue
            if halt_pct is not None and peak - booked >= capital * halt_pct / 100.0:
                skipped += 1; skip_by["drawdown_halt"] += 1; was_halted = True; continue
            if orders_day is not None and taken >= orders_day:
                skipped += 1; skip_by["orders_day"] += 1; continue
            taken += 1
            allowed += 1
            exit_at = t["exit_at"] or t["entry_at"][:11] + "15:30:00+05:30"
            open_exits.append(exit_at)
            closing.append((exit_at, t["net_rupees"]))
            closing.sort()
            pnl += t["net_rupees"]
            r_total += t["r"]
            equity_all += t["net_rupees"]
            equity_peak_all = max(equity_peak_all, equity_all)
            worst = max(worst, equity_peak_all - equity_all)
        halted_sessions += was_halted
    total = allowed + skipped
    return {"allowed": allowed, "skipped": skipped, "share_allowed": (allowed / total) if total else None,
            "net_rupees": round(pnl, 0), "net_r": round(r_total, 1), "max_drawdown_rupees": round(worst, 0),
            "sessions_halted": halted_sessions, "skipped_by": skip_by}


def run_c3(trades: list[dict], span: dict) -> dict:
    sessions = span["development"]
    cur = {"lots": 2, "halt": 10.0, "orders": 20}
    grid = {"lots": [1, 2, 3, 5, None], "halt": [5.0, 10.0, 20.0, None], "orders": [10, 20, 40, None]}
    rows = []
    for key, values in grid.items():
        for v in values:
            cfg = {**cur, key: v}
            out = replay_limits(trades, sessions, cfg["lots"], cfg["halt"], cfg["orders"])
            rows.append({"limit": key, "value": "none" if v is None else v, "is_current": v == cur[key], **out})
    nolimit = replay_limits(trades, sessions, None, None, None)
    return {"capital_rupees": CAPITAL, "current": cur, "span": [sessions[0], sessions[-1], len(sessions)],
            "rows": rows, "no_limit": nolimit, "assumption": "closed trades only; the drawdown halt is measured from the session's own peak and re-arms at the next session start; one lot per trade at the stored net rupees"}


# ── run ──────────────────────────────────────────────────────────────────────────────────────────────────

def ledger_rows(c1: dict, evaluated_at: str, config_version: str) -> list[dict]:
    return [{"config_version": config_version, "development": None, "evaluated_at": evaluated_at, "family": FAMILY,
             "layer": "MODELLED_OPTION", "scope": "RESEARCH", "source": "STUDY", "status": "STUDY_VARIANT",
             "study": "backtest.tools.calibration_sweep", "ticket": "T-4336", "variant": f"{r['setting']}={r['candidate']}"}
            for r in c1["candidates"]]


def run(trades_path: Path, boot: int | None = None) -> dict:
    global BOOT
    if boot:
        BOOT = boot
    trades, dropped = load_trades(trades_path)
    span = spans([t["session"] for t in trades])
    prereg_sha = hashlib.sha256(PREREG.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return {"study": "T-4336 calibration sweep c1 and c3", "label": "RESEARCH, MODELLED_OPTION: a measurement, nothing changes",
            "prereg": PREREG.name, "prereg_sha256": prereg_sha, "family": FAMILY, "layer": LAYER, "trades": len(trades), "dropped_without_a_stored_result": dropped,
            "spans": {k: [v[0], v[-1], len(v)] for k, v in span.items() if isinstance(v, list) and v},
            "holdout_read": False,
            "amendment_after_the_first_run": ("The first run showed the family loses on the whole (mean net R about -0.2 on both spans), so the "
                                              "pre-registered 'removed trades lose' test passes for almost any subset. A second requirement was added "
                                              "before any verdict was recorded: the removed trades must also be worse than the kept ones on the later "
                                              "span (removed minus kept <= -0.03 R, p < 0.05). It can only remove a proposal, never add one; the "
                                              "descriptive removed-minus-kept figures of every candidate are in the table."),
            "c1": run_c1(trades, span), "c3": run_c3(trades, span)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--trades", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--evaluated-at", default=None)
    ap.add_argument("--register", action="store_true", help="append this study's tries to backtest/research_trials.jsonl")
    args = ap.parse_args(argv)
    result = run(args.trades)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "t4336_calibration_sweep.json"
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({s: v["verdict"] for s, v in result["c1"]["verdicts"].items()}))
    print(path)
    if args.register:
        if not args.evaluated_at:
            ap.error("--register needs --evaluated-at YYYY-MM-DD (the study's own date, never a wall clock)")
        print("registered", trial_ledger.register(ledger_rows(result["c1"], args.evaluated_at, result["prereg_sha256"][:12])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
