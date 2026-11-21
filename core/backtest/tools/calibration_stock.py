"""T-4336 stage 3, study S6: the stock idea levels, signals and universe floors on a ten-year stock backtest. RESEARCH, read-only.

The method is fixed in ``core/backtest/studies/t4336s3_stock_ideas_preregistration.json`` (committed first). The replays themselves are run
by ``backtest.core.cli run --layers EQUITY`` on throwaway copies of the code, one per variant (the list ``VARIANTS`` below is the list the
runner script uses, in the same order); this module reads the baseline's and every variant's stored trades and scores them:

* the mean net R per trade of a variant minus the baseline's, on the selection span and on the confirmation span (a trade counts in a span
  when its 10-session label ends inside it), cluster bootstrap over blocks of 10 sessions, Holm over the setting's variants;
* the tighter universe floors on the baseline's trades, exactly the stage 2 study (``calibration_sweep.run_c4`` on ``load_equity``).

    python -m backtest.tools.calibration_stock --work <folder of the runs> --day-root <backtest/day> --out <folder>

No Kite call, no setting change.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest.tools import calibration_common as cc, calibration_sweep as sweep  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336s3_stock_ideas_preregistration.json"
MODULE = "backtest.tools.calibration_stock"
BLOCK, MIN_SHARE, MARGIN, HALF, FLAT = 10, 0.70, 0.03, 0.015, 0.05
VARIANTS = ["base", "flash.stop_atr=1.0", "flash.stop_atr=2.0", "flash.target_atr=0.5", "flash.target_atr=1.0", "flash.target_atr=1.25",
            "flash.min_target_pct=1.5", "flash.min_target_pct=3.5", "breakout.lookback_sessions=10", "breakout.lookback_sessions=40",
            "breakout.rsi_min=50", "breakout.rsi_min=60", "breakout.min_volume_ratio=1.0", "breakout.min_volume_ratio=2.0",
            "pullback.ema_touch_pct=0.5", "pullback.ema_touch_pct=1.5", "pullback.touch_sessions=2", "pullback.touch_sessions=5",
            "entry_buffer_pct=0.05", "entry_buffer_pct=0.2", "max_gap_atr=0.25", "max_gap_atr=1.0", "universe.min_price=25",
            "universe.min_avg_turnover_cr=2.5"]
AMENDMENT = ("The pre-registration says the baseline needs one change in a copy of config/backtest.yaml (engine.equity.stored_universe.from 2018-01-01). It does not: the code of "
             "T-4128 (universe fo_history, the point-in-time F&O list from the end-of-day store) already reaches 2018 with the live config, so the baseline IS the live rule on "
             "ten years; the 'stored universe from 2025-10-01' belonged to the older universe mode the 19 Nov backup's trades were built with (13,261 trades, 204 sessions). "
             "Whether the price and turnover floors of ideas.yaml universe still apply in the fo_history mode is read from the relaxed variants: identical trades mean they do not bind.")
LEVEL_VARIANTS = [v for v in VARIANTS[1:] if not v.startswith("universe.")]
UNIVERSE_RELAXED = [v for v in VARIANTS[1:] if v.startswith("universe.")]


def load(path: Path) -> list[dict]:
    out = []
    for r in cc.read_rows(path, layers={"EQUITY"}):
        v = cc.net_r(r)
        if v is not None and r.get("horizon_end"):
            out.append({"session": r["session"], "horizon_end": r["horizon_end"], "r": v, "symbol": r["symbol"], "family": r["family"]})
    return out


def spans(base: list[dict]) -> dict:
    sessions = sorted({r["session"] for r in base})
    sp = cc.split_sessions(sessions)
    dev_end = sp["confirmation"][-1]
    return {"sessions": sessions, "dev_end": dev_end, "holdout_first": sp["holdout_first"]}


def in_span(rows: list[dict], sp: dict, span: str) -> list[dict]:
    if span == "selection":
        return [r for r in rows if r["session"] <= cc.SELECTION_END and r["horizon_end"] <= cc.SELECTION_END]
    return [r for r in rows if cc.CONFIRM_START <= r["session"] <= sp["dev_end"] and r["horizon_end"] <= sp["dev_end"]]


def compare(base: list[dict], var: list[dict], sessions: list[str], boot: int = cc.BOOT) -> dict:
    """Mean net R per trade of ``var`` minus that of ``base`` (cluster bootstrap over 10-session blocks)."""
    block = {s: i // BLOCK for i, s in enumerate(sessions)}
    nb = max(block.values()) + 1
    tot, cnt = np.zeros((2, nb)), np.zeros((2, nb))
    for k, rows in enumerate((base, var)):
        for r in rows:
            b = block.get(r["session"])
            if b is not None:
                tot[k, b] += r["r"]
                cnt[k, b] += 1
    n = cnt.sum(axis=1)
    if n.min() == 0:
        return {"n_base": int(n[0]), "n_variant": int(n[1]), "diff": None, "p": None}
    draws = np.random.default_rng(cc.SEED).integers(0, nb, size=(boot, nb))
    num, den = tot[:, draws].sum(axis=2), cnt[:, draws].sum(axis=2)
    ok = (den[0] > 0) & (den[1] > 0)
    d = num[1][ok] / den[1][ok] - num[0][ok] / den[0][ok]
    p = min(1.0, 2.0 * min(float((d >= 0).mean()), float((d <= 0).mean())))
    return {"n_base": int(n[0]), "n_variant": int(n[1]), "share": float(n[1] / n[0]), "mean_base": float(tot[0].sum() / n[0]),
            "mean_variant": float(tot[1].sum() / n[1]), "diff": float(tot[1].sum() / n[1] - tot[0].sum() / n[0]),
            "ci95": [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))], "p": max(p, 1.0 / boot),
            "total_r_base": float(tot[0].sum()), "total_r_variant": float(tot[1].sum())}


def decide(sel: list[dict], con: list[dict], names: list[str]) -> dict:
    """The pre-registered rule over a setting's variants (``sel`` / ``con``: ``compare`` results in the order of ``names``)."""
    if not sel or sel[0].get("n_base", 0) < 1000:
        return {"verdict": "INSUFFICIENT", "why": "the baseline holds fewer than 1,000 trades on the selection span"}
    adj = cc.holm_adjusted([s.get("p") or 1.0 for s in sel])
    passing = []
    for k, (s, c) in enumerate(zip(sel, con)):
        if s.get("diff") is None or c.get("diff") is None:
            continue
        if s["share"] >= MIN_SHARE and s["diff"] >= MARGIN and adj[k] < cc.ALPHA and c["diff"] >= HALF and c["p"] < cc.ALPHA \
                and c["total_r_variant"] >= c["total_r_base"]:
            passing.append(k)
    if passing:
        k = min(passing, key=lambda j: abs(sel[j]["diff"]))
        return {"verdict": "CHANGE_PROPOSED", "variant": names[k], "passing": [names[j] for j in passing],
                "why": "higher mean net R on both spans (Holm on the selection span), total net R not lower on the confirmation span"}
    if all(v.get("ci95") and max(abs(v["ci95"][0]), abs(v["ci95"][1])) <= FLAT for v in sel + con if v.get("diff") is not None):
        return {"verdict": "FLAT", "why": f"every variant's difference to the baseline lies inside +-{FLAT} R on both spans"}
    return {"verdict": "KEPT", "why": "no variant beat the current value on both spans after the Holm correction"}


def run(work: Path, day_root: Path, boot: int = cc.BOOT, prefix: str = "rq") -> dict:
    base_path = work / f"{prefix}0" / "backtest" / "trades.jsonl"
    base = load(base_path)
    sp = spans(base)
    base_sel, base_con = in_span(base, sp, "selection"), in_span(base, sp, "confirmation")
    result = {"study": "T-4336 stage 3 S6: stock idea levels, signals and universe floors on a ten-year stock backtest",
              "label": "RESEARCH / STORED_DAILY_SURVIVORS (delisted stocks never fetched are not seen; bars as served today): nothing here changes a setting",
              "prereg": PREREG.name, "prereg_sha256": cc.prereg_digest(PREREG), "holdout_read": False, "baseline_trades": len(base),
              "baseline_trades_selection": len(base_sel), "baseline_trades_confirmation": len(base_con), "dev_end": sp["dev_end"],
              "sessions": len(sp["sessions"]), "amendment_after_the_first_run": AMENDMENT, "variants": {}}
    for n, kv in enumerate(VARIANTS):
        if n == 0:
            continue
        path = work / f"{prefix}{n}" / "backtest" / "trades.jsonl"
        if not path.is_file():
            result["variants"][kv] = {"missing": True}
            continue
        v = load(path)
        result["variants"][kv] = {"trades": len(v), "selection": compare(base_sel, in_span(v, sp, "selection"), sp["sessions"], boot),
                                  "confirmation": compare(base_con, in_span(v, sp, "confirmation"), sp["sessions"], boot)}
    have = [k for k in LEVEL_VARIANTS if not result["variants"][k].get("missing")]
    result["levels_decision"] = decide([result["variants"][k]["selection"] for k in have], [result["variants"][k]["confirmation"] for k in have], have)
    uni = [k for k in UNIVERSE_RELAXED if not result["variants"][k].get("missing")]
    result["universe_relaxed_decision"] = decide([result["variants"][k]["selection"] for k in uni], [result["variants"][k]["confirmation"] for k in uni], uni)
    # the tighter floors: the stage 2 study, unchanged, on the ten-year baseline
    trades, dropped = sweep.load_equity(base_path, day_root)
    span = sweep.equity_spans(sorted({t["session"] for t in trades}))
    c4 = sweep.run_c4(trades, span)
    result["universe_tighter"] = {"trades": len(trades), "dropped": dropped, "selection_sessions": len(span["selection"]),
                                  "confirmation_sessions": len(span["confirmation"]), **c4}
    return result


def ledger_rows(evaluated_at: str) -> list[dict]:
    version = cc.prereg_digest(PREREG)[:12]
    names = VARIANTS[1:] + [f"{k} {v} (tighter)" for k, vals in (("min_price", (100, 200, 500)), ("min_avg_turnover_cr", (10, 25, 50))) for v in vals]
    return cc.ledger_rows(cc.TICKET, MODULE, "EQUITY", evaluated_at, version, names, "STOCK_IDEAS")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", type=Path, required=True, help="the folder holding the roots rq0 (baseline), rq1 ... of the runs")
    ap.add_argument("--day-root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--boot", type=int, default=cc.BOOT)
    a = ap.parse_args(argv)
    result = run(a.work, a.day_root, a.boot)
    cc.write_json(a.out / "t4336s3_stock_ideas.json", result)
    print("levels", json.dumps(result["levels_decision"]))
    print("universe relaxed", json.dumps(result["universe_relaxed_decision"]))
    print("universe tighter", json.dumps(result["universe_tighter"]["verdicts"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
