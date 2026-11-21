"""T-4336 stage 3, studies S1 (regime policy bands) and S7 (market-now line) on the system backtest. RESEARCH, read-only.

The method is fixed in ``core/backtest/studies/t4336s3_market_context_preregistration.json`` (committed first). The stored MODELLED option
trades are labelled afterwards by NIFTY's regime at the entry (the live classifier under each policy variant) or by the market-now line
(live ``market_now.snapshot`` / ``judge`` on NIFTY 1-minute bars); the spread of mean net R between the trades the label says agree with
the market and those it says go against it is compared, variant against the current value, on the same trades (paired session-cluster
bootstrap), selection 2018 to 2021, confirmation 2022 to 24 Aug 2024. The pinned holdout is never read.

    python -m backtest.tools.calibration_regime --root <data root> --out <folder> [--limit N] [--register --evaluated-at YYYY-MM-DD]

No Kite call, no setting change; the policy variants are written to a temporary file named by MIA_REGIME_POLICY_FILE.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

from shared.contracts.kite_names import index_spot_name
from datetime import datetime, timedelta
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest.tools import calibration_common as cc  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336s3_market_context_preregistration.json"
MODULE = "backtest.tools.calibration_regime"
FAMILIES = ("INTRADAY_44EMA_PULLBACK", "TRIAL_NIFTY_ORB60", "TRIAL_BANKNIFTY_ST30", "TRIAL_NIFTY_GAPDOWN_GO")
WARMUP = 260
CURRENT = {"rsi": (55, 45), "atr": (0.3, 0.8, 1.5), "vwap": 0.001}
REGIME_VARIANTS = ([("current", CURRENT)] +
                   [(f"rsi {a}/{b}", {**CURRENT, "rsi": (a, b)}) for a, b in ((52, 48), (58, 42), (60, 40))] +
                   [(f"atr x{k}", {**CURRENT, "atr": tuple(round(v * k, 4) for v in CURRENT["atr"])}) for k in (0.75, 1.25)] +
                   [(f"vwap band {b}", {**CURRENT, "vwap": b}) for b in (0.0005, 0.002, 0.003)])
SLOPE_VARIANTS = [("current (slope 45, swing 5)", 45, 5)] + [(f"slope {w} min", w, 5) for w in (15, 30, 60, 90)] + [(f"swing bar {s} min", 45, s) for s in (3, 10)]
DAY_VARIANTS = [("current (since open 0.2, last hour 0.1)", 0.2, 0.1), ("since open 0.1", 0.1, 0.1), ("since open 0.3", 0.3, 0.1),
                ("last hour 0.0", 0.2, 0.0), ("last hour 0.2", 0.2, 0.2)]


def policy_text(v: dict) -> str:
    (bull, bear), (lo, mid, hi) = v["rsi"], v["atr"]
    return (f"version: 1\nrsi_momentum:\n  bull_band: {bull}\n  bear_band: {bear}\natr_pct:\n  low: {lo}\n  normal: {mid}\n  high: {hi}\n"
            f"vwap_band: {v['vwap']}\n")


def direction(row: dict) -> int:
    return 1 if row["side"] == "CE" else -1


def regime_group(label: str, d: int) -> int | None:
    """1 = the regime agrees with the trade's direction, 0 = against it, None = RANGE / other / unknown."""
    if label == "TREND_UP":
        return 1 if d > 0 else 0
    if label == "TREND_DOWN":
        return 1 if d < 0 else 0
    return None


def load(root: Path, limit: int | None, seed: int = 4338):
    rows = []
    for fam in FAMILIES:
        fam_rows = list(cc.read_rows(Path(root) / "backtest" / "trades.jsonl.gz", layers={"MODELLED"}, families={fam}))
        dev, _ = cc.development_rows(fam_rows)
        rows += [{**r, "fam": fam} for r in dev]
    if limit and len(rows) > limit:
        import random
        random.Random(seed).shuffle(rows)
        rows = rows[:limit]
    return rows


def run_regime(rows: list[dict], nifty5: list) -> dict:
    from backtest.core.regime_report import RegimeAt
    labels = []   # per variant: {(entry_at): label}
    for name, v in REGIME_VARIANTS:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "regime_policy.yaml"
            path.write_text(policy_text(v), encoding="utf-8")
            os.environ["MIA_REGIME_POLICY_FILE"] = str(path)
            at = RegimeAt(nifty5)
            labels.append({r["entry_at"]: at(datetime.fromisoformat(r["entry_at"]), WARMUP) for r in rows})
        print(f"regime variant {name}: labelled {len(labels[-1])} entry times", file=sys.stderr, flush=True)
    os.environ.pop("MIA_REGIME_POLICY_FILE", None)
    return {"labels": labels}


def study(rows: list[dict], group, names: list[str], boot: int = cc.BOOT) -> dict:
    out = {}
    for span in ("selection", "confirmation"):
        part = [r for r in rows if r["span"] == span]
        sessions = sorted({r["session"] for r in part})
        out[span] = cc.spread_stats(part, group, sessions, len(names), boot=boot)
    out["decision"] = cc.decide(out["selection"], out["confirmation"], names)
    out["names"] = names
    return out


def market_labels(rows: list[dict], nifty1: list) -> tuple[list[dict], list[dict]]:
    """Per row: the market-now alignment under each slope / swing variant and the with-the-day verdict under each threshold pair."""
    from ideas.ideas import market_now as mn
    by_day: dict = {}
    for b in nifty1:
        by_day.setdefault(b.session, []).append(b)
    align = [dict() for _ in SLOPE_VARIANTS]
    day = [dict() for _ in DAY_VARIANTS]
    base = {"index": index_spot_name("NIFTY"), "max_bar_age_minutes": 5.0}
    for n, r in enumerate(rows):
        at = datetime.fromisoformat(r["entry_at"])
        bars = by_day.get(at.date()) or []
        d = direction(r)
        for k, (_, window, swing) in enumerate(SLOPE_VARIANTS):
            snap = mn.snapshot(bars, at, {**base, "slope_window_minutes": window, "swing_bar_minutes": swing})
            align[k][r["entry_at"] + r["symbol"]] = mn._alignment(snap, d)["alignment"]
            if k == 0:
                for j, (_, lo, hi) in enumerate(DAY_VARIANTS):
                    day[j][r["entry_at"] + r["symbol"]] = mn.day_verdict(snap, d, {"with_day_since_open_pct": lo, "with_day_m60_against_max_pct": hi})["answer"]
        if n % 5000 == 0:
            print(f"market-now labelled {n} of {len(rows)}", file=sys.stderr, flush=True)
    return align, day


def run(root: Path, limit: int | None = None, boot: int = cc.BOOT) -> dict:
    from backtest.core import load_config
    from backtest.core.data import Cache
    cache = Cache(Path(root), load_config())
    rows = load(root, limit)
    nifty5 = cache.bars("5minute", "NIFTY 50")
    result = {"study": "T-4336 stage 3 S1 and S7: regime policy bands and the market-now line", "label": "RESEARCH / MODELLED_OPTION: nothing here changes a setting",
              "prereg": PREREG.name, "prereg_sha256": cc.prereg_digest(PREREG), "trades": len(rows),
              "sessions": {s: len({r["session"] for r in rows if r["span"] == s}) for s in ("selection", "confirmation")},
              "holdout_read": False}
    lab = run_regime(rows, nifty5)["labels"]
    key = lambda r: r["entry_at"]
    s1 = study(rows, lambda v, r: regime_group(lab[v][key(r)], direction(r)), [n for n, _ in REGIME_VARIANTS], boot)
    s1["group_sizes_current"] = {g: sum(1 for r in rows if regime_group(lab[0][key(r)], direction(r)) == g) for g in (1, 0)}
    s1["left_out_current"] = sum(1 for r in rows if regime_group(lab[0][key(r)], direction(r)) is None)
    result["S1_regime_policy"] = s1
    nifty1 = cache.bars("minute", "NIFTY 50")
    align, day = market_labels(rows, nifty1)
    k2 = lambda r: r["entry_at"] + r["symbol"]
    result["S7_alignment"] = study(rows, lambda v, r: 1 if align[v][k2(r)] == "WITH" else 0 if align[v][k2(r)] == "AGAINST" else None,
                                   [n for n, _, _ in SLOPE_VARIANTS], boot)
    result["S7_with_day"] = study(rows, lambda v, r: 1 if day[v][k2(r)] == "yes" else 0 if day[v][k2(r)] == "no" else None,
                                  [n for n, _, _ in DAY_VARIANTS], boot)
    return result


def ledger_rows(evaluated_at: str) -> list[dict]:
    version = cc.prereg_digest(PREREG)[:12]
    names = ([n for n, _ in REGIME_VARIANTS[1:]] + [n for n, _, _ in SLOPE_VARIANTS[1:]] + [n for n, _, _ in DAY_VARIANTS[1:]])
    return cc.ledger_rows(cc.TICKET, MODULE, "MODELLED", evaluated_at, version, names, "REGIME_AND_MARKET_NOW")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--boot", type=int, default=cc.BOOT)
    ap.add_argument("--register", action="store_true")
    ap.add_argument("--evaluated-at")
    a = ap.parse_args(argv)
    result = run(a.root, a.limit, a.boot)
    cc.write_json(a.out / "t4336s3_regime_and_market_now.json", result)
    if a.register:
        from backtest import trial_ledger
        print("registered", trial_ledger.register(ledger_rows(a.evaluated_at)), "tries")
    for k in ("S1_regime_policy", "S7_alignment", "S7_with_day"):
        print(k, json.dumps(result[k]["decision"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
