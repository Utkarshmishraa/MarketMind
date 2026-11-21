"""T-4336 c2: how the family ladder's CUSUM behaves on the real session noise of the system backtest. RESEARCH, a simulation.

The method is fixed in ``core/backtest/studies/t4336_family_ladder_cusum_preregistration.json`` (committed first): the stored
MODELLED INTRADAY_44EMA_PULLBACK session mean net R, its own mean removed, resampled in blocks of 5 sessions; a break-even
family (mean 0 R, 60 sessions) gives the false-demotion rate, a -0.2 R family (30 sessions) the detection rate and delay, for
a grid of ``cusum_h`` and ``drift_r``, on a selection span and a confirmation span of the development sessions. The CUSUM is
``shared.contracts.cusum.cusum_breach``, the function the ladder runs. The pinned holdout is never read.

    python -m backtest.tools.calibration_cusum --trades <trades.jsonl[.gz]> --out <folder> [--register]

No Kite call, no setting, registry or config change.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest import trial_ledger  # noqa: E402
from backtest.tools import calibration_sweep as sweep  # noqa: E402
from shared.contracts.cusum import cusum_breach  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336_family_ladder_cusum_preregistration.json"
RUNS, SEED, BLOCK = 4000, 4336, 5
LEN_IN, LEN_OUT, SHIFT = 60, 30, -0.2
MIN_SESSIONS = 10
GRID_H, GRID_DRIFT = (3.0, 4.0, 5.0, 7.0, 9.0, 12.0), (0.1, 0.2, 0.3)
CURRENT = (7.0, 0.2)
MAX_FALSE, MIN_DETECT = 0.10, 0.70


def session_series(trades: list[dict], sessions: list[str]) -> np.ndarray:
    """Per-session mean net R over ``sessions``, own mean removed (the study sets the means itself)."""
    by: dict[str, list[float]] = defaultdict(list)
    keep = set(sessions)
    for t in trades:
        if t["session"] in keep:
            by[t["session"]].append(t["r"])
    x = np.array([sum(by[s]) / len(by[s]) for s in sessions if by.get(s)])
    return x - x.mean()


def block_bootstrap(residuals: np.ndarray, length: int, rng: np.random.Generator, block: int = BLOCK) -> np.ndarray:
    """A series of ``length`` sessions of circular blocks of ``block`` consecutive residuals (keeps runs and skew)."""
    n = len(residuals)
    starts = rng.integers(0, n, size=int(np.ceil(length / block)))
    idx = (starts[:, None] + np.arange(block)[None, :]).ravel()[:length] % n
    return residuals[idx]


def cell(residuals: np.ndarray, h: float, drift: float, runs: int = RUNS, seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    false = 0
    caught, delays = 0, []
    for _ in range(runs):
        if cusum_breach(list(block_bootstrap(residuals, LEN_IN, rng)), drift, h, MIN_SESSIONS)["breached"]:
            false += 1
        out = cusum_breach(list(SHIFT + block_bootstrap(residuals, LEN_OUT, rng)), drift, h, MIN_SESSIONS)
        if out["breached"]:
            caught += 1
            delays.append(out["index"] + 1)
    return {"cusum_h": h, "drift_r": drift, "false_demotion_60": false / runs, "detection_30": caught / runs,
            "median_delay": float(np.median(delays)) if delays else None, "runs": runs}


def meets(c: dict) -> bool:
    return c["false_demotion_60"] <= MAX_FALSE and c["detection_30"] >= MIN_DETECT


def decide(selection: list[dict], confirmation: list[dict]) -> dict:
    """The pre-registered rule over the two spans' grids (same cell order)."""
    both = [(a, b) for a, b in zip(selection, confirmation) if meets(a) and meets(b)]
    cur = next(((a, b) for a, b in zip(selection, confirmation) if (a["cusum_h"], a["drift_r"]) == CURRENT), None)
    if cur and meets(cur[0]) and meets(cur[1]):
        return {"verdict": "KEPT", "reason": "the current cell meets both targets on the selection and the confirmation span: studied, current kept"}
    if both:
        best = min(both, key=lambda p: abs(p[0]["cusum_h"] - CURRENT[0]) / CURRENT[0] + abs(p[0]["drift_r"] - CURRENT[1]) / CURRENT[1])
        return {"verdict": "CHANGE_PROPOSED", "candidate": {"cusum_h": best[0]["cusum_h"], "drift_r": best[0]["drift_r"]},
                "reason": "the current cell misses a target on a span; this cell meets both on both spans: a proposal only"}
    return {"verdict": "INSUFFICIENT", "reason": "no cell meets both targets on both spans: the targets cannot be met at the real session noise with this rule"}


def run(trades_path: Path, runs: int = RUNS) -> dict:
    trades, dropped = sweep.load_trades(trades_path)
    span = sweep.spans([t["session"] for t in trades])
    out = {}
    for name in ("selection", "confirmation"):
        res = session_series(trades, span[name])
        out[name] = {"sessions": len(res), "residual_sd": round(float(res.std(ddof=1)), 4),
                     "grid": [cell(res, h, d, runs) for h in GRID_H for d in GRID_DRIFT]}
    sha = hashlib.sha256(PREREG.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return {"study": "T-4336 c2 family ladder CUSUM", "label": "RESEARCH: a simulation on the stored session results, nothing changes",
            "prereg": PREREG.name, "prereg_sha256": sha, "family": sweep.FAMILY, "layer": "MODELLED_OPTION", "dropped_rows": dropped,
            "holdout_read": False, "targets": {"false_demotion_60_max": MAX_FALSE, "detection_30_min": MIN_DETECT},
            "spans": {k: [span[k][0], span[k][-1], len(span[k])] for k in ("selection", "confirmation")},
            **out, "verdict": decide(out["selection"]["grid"], out["confirmation"]["grid"]), "tries": len(GRID_H) * len(GRID_DRIFT)}


def ledger_rows(result: dict, evaluated_at: str) -> list[dict]:
    return [{"config_version": result["prereg_sha256"][:12], "development": None, "evaluated_at": evaluated_at, "family": sweep.FAMILY,
             "layer": "MODELLED_OPTION", "scope": "RESEARCH", "source": "STUDY", "status": "STUDY_VARIANT",
             "study": "backtest.tools.calibration_cusum", "ticket": "T-4336",
             "variant": f"family_ladder cusum_h={c['cusum_h']} drift_r={c['drift_r']}"} for c in result["selection"]["grid"]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--trades", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--evaluated-at", default=None)
    ap.add_argument("--register", action="store_true")
    args = ap.parse_args(argv)
    result = run(args.trades)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "t4336_family_ladder_cusum.json"
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["verdict"]))
    print(path)
    if args.register:
        if not args.evaluated_at:
            ap.error("--register needs --evaluated-at YYYY-MM-DD (the study's own date, never a wall clock)")
        print("registered", trial_ledger.register(ledger_rows(result, args.evaluated_at)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
