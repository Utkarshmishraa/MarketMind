"""T-1229 (research only, report only): on index-bearish days, do F&O stocks of the WEAKEST sector fall more than the
F&O stock average (and on index-bullish days, do the STRONGEST sector's stocks rise more)?

Data, read read-only by absolute path and never copied into the repository: the NSE F&O bhavcopy (--fo-dir; stock
futures STF and index futures IDF, nearest expiry) and the NSE sector index constituent lists (--sector-dir,
ind_nifty*list.csv from archives.nseindia.com, downloaded 25 Oct 2026). The lists are TODAY's members applied to the
whole year (not point in time): survivorship / membership look-ahead is possible and labelled in the report.

Pre-registered (25 Oct 2026, before any run). For each session d (all inputs known at d's open):
* index bias = NIFTY nearest future's open on d vs its close on d-1: BEARISH below, BULLISH above (a gap read);
* sector strength at d-1's close = mean LOOKBACK-session return of the sector's F&O members minus NIFTY future's;
* outcome per stock = its nearest future's open -> close return on d, in the bias direction (short on BEARISH, long on
  BULLISH), in % GROSS: an underlying proxy of a stock option, no option P&L and no costs;
* variants: ``all_fno`` (baseline: every F&O stock), ``aligned_sector`` (BEARISH: weakest sector, BULLISH: strongest),
  ``opposite_sector`` (the other end, a control); per day the mean over the variant's stocks, paired with the baseline
  day mean; session bootstrap and Holm (replay_lab.tools.study_common);
* development / held-out = target_exit_study.split_for (validation.yaml holdout_fraction 0.25, the most recent
  sessions): held-out days are COUNTED only, never evaluated.
Never a gate, a rule change or a live number.

    python -m replay_lab.tools.sector_alignment_study --fo-dir .../fo-bhavcopy --sector-dir .../sector-indices
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from replay_lab.tools.oi_levels_study import load_days, nearest
from replay_lab.tools.study_common import _paired_bootstrap, holm

LOOKBACK = 5
VARIANTS = ("all_fno", "aligned_sector", "opposite_sector")
CAVEAT = "sector lists are current members applied to every day (not point in time); GROSS underlying-future proxy, no costs"


def sectors(sector_dir: Path) -> dict[str, set[str]]:
    """sector file stem -> member symbols (NSE ind_nifty*list.csv)."""
    out = {}
    for path in sorted(Path(sector_dir).glob("ind_nifty*list.csv")):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            out[path.stem.removeprefix("ind_nifty").removesuffix("list")] = {
                r["Symbol"].strip() for r in csv.DictReader(handle) if r.get("Symbol")}
    return out


def futures(rows: list[dict]) -> dict[str, dict]:
    """symbol -> nearest stock future row (open, close) of one day; 'NIFTY' -> the index future."""
    out = {}
    for kind in ("STF", "IDF"):
        for sym in {r["symbol"] for r in rows if r["type"] == kind}:
            near = nearest(rows, kind, sym)
            if near and near[0]["open"] and near[0]["close"]:
                out[sym] = near[0]
    return out


def run(days: dict[str, list[dict]], members: dict[str, set[str]]) -> dict:
    from replay_lab.tools.target_exit_study import split_for
    sessions = sorted(days)
    fut = {s: futures(days[s]) for s in sessions}
    dev, hold = split_for(sessions[LOOKBACK + 1:])
    dev_set = set(dev)
    per_day = {v: {} for v in VARIANTS}
    bias_count = {"BEARISH": 0, "BULLISH": 0}
    for i in range(LOOKBACK + 1, len(sessions)):
        d, prev, back = sessions[i], sessions[i - 1], sessions[i - 1 - LOOKBACK]
        if d not in dev_set:
            continue
        today, y, old = fut[d], fut[prev], fut[back]
        if not all("NIFTY" in x for x in (today, y, old)) or today["NIFTY"]["open"] == y["NIFTY"]["close"]:
            continue
        bias = "BEARISH" if today["NIFTY"]["open"] < y["NIFTY"]["close"] else "BULLISH"
        sign = -1.0 if bias == "BEARISH" else 1.0
        index_ret = y["NIFTY"]["close"] / old["NIFTY"]["close"] - 1
        strength = {}
        for name, syms in members.items():
            rets = [y[s]["close"] / old[s]["close"] - 1 for s in syms if s in y and s in old]
            if len(rets) >= 3:
                strength[name] = sum(rets) / len(rets) - index_ret
        if len(strength) < 2:
            continue
        weak, strong = min(strength, key=strength.get), max(strength, key=strength.get)
        aligned, opposite = (weak, strong) if bias == "BEARISH" else (strong, weak)
        move = {s: sign * (r["close"] / r["open"] - 1) * 100 for s, r in today.items() if s != "NIFTY"}
        picks = {"all_fno": set(move), "aligned_sector": members[aligned] & set(move),
                 "opposite_sector": members[opposite] & set(move)}
        if not picks["aligned_sector"] or not picks["opposite_sector"]:
            continue
        bias_count[bias] += 1
        for v, syms in picks.items():
            per_day[v][d] = (bias, sum(move[s] for s in syms) / len(syms))
    result = {"development_days": len(dev), "held_out_days_counted_only": len(hold),
              "held_out_range": [hold[0], hold[-1]] if hold else None, "days_by_bias": bias_count, "caveat": CAVEAT,
              "variants": {}}
    pvals = {}
    for v in VARIANTS:
        for bias in ("BEARISH", "BULLISH", "ALL"):
            vals = {d: x for d, (b, x) in per_day[v].items() if bias in ("ALL", b)}
            row = {"days": len(vals), "mean_move_pct": round(sum(vals.values()) / len(vals), 3) if vals else None}
            if v != VARIANTS[0]:
                base = per_day[VARIANTS[0]]
                diffs = {d: [x - base[d][1]] for d, x in vals.items() if d in base}
                mean, ci, p = _paired_bootstrap(diffs)
                row.update(diff_vs_all_pct=mean, diff_ci=ci, diff_p=p)
                pvals[f"{v}|{bias}"] = p
            result["variants"][f"{v}|{bias}"] = row
    for k, p in holm(pvals).items():
        result["variants"][k]["diff_p_holm"] = p
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fo-dir", required=True, type=Path)
    parser.add_argument("--sector-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(run(load_days(args.fo_dir, keep=("STF", "IDF")), sectors(args.sector_dir)), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
