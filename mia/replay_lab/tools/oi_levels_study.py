"""T-1226 (research only, report only): do the strikes with the largest open-interest ADDITION near spot act as next-day
support / resistance for NIFTY and BANKNIFTY?

Data: the NSE F&O bhavcopy (UDiFF daily files, one-time public download approved by the owner 25 Oct 2026; read
read-only from --fo-dir, never copied into the repository). Columns checked on the real files: TckrSymb, FinInstrmTp
(IDO index option, IDF index future), XpryDt, StrkPric, OptnTp, UndrlygPric, OpnIntrst, ChngInOpnIntrst, HghPric,
LwPric, ClsPric.

Market rule (D-004, primary source): NSE F&O Trading Regulations 1.3.37 "Open Interest" - contracts not yet offset,
closed or fulfilled, ONE side counted (https://archives.nseindia.com/global/content/regulations/NSEFOregulations.pdf,
retrieved 25 Oct 2026). So a rise in OI says new positions were opened; it does NOT say who wrote the option:
"call writing" is an inference, not a fact in the data.

Pre-registered (25 Oct 2026, before any run). Day d's levels from d's close; outcome on day d+1, nearest expiry only:
* resistance = a CE strike above d's underlying close, support = a PE strike below it, within WINDOW_PCT;
* variants: ``round_strike`` (baseline: the nearest round strike, 100 NIFTY / 500 BANKNIFTY), ``max_oi_total`` (largest
  open interest), ``max_oi_add`` (largest ChngInOpnIntrst, the hypothesis);
* outcome per level on d+1: TOUCHED if the APPROXIMATE spot range reached it (index future high/low minus d+1's basis,
  future close - underlying close: labelled APPROX), then HELD if the underlying closed on the near side, else BROKE;
* score = HELD 1 / BROKE 0 per touched level; paired against the baseline per (day, index, side), an untouched level
  counting as no signal (skipped); session bootstrap and Holm (replay_lab.tools.study_common);
* development / held-out split = target_exit_study.split_for (validation.yaml holdout_fraction 0.25, the most recent
  sessions); held-out days are COUNTED only, never evaluated.
No option P&L and no costs here: a level study, not a trade study. Never a gate, a rule change or a live number.

    python -m replay_lab.tools.oi_levels_study --fo-dir /mnt/d/MarketMind/evidence/nse-raw/fo-bhavcopy
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from replay_lab.tools.fo_bhavcopy_iv import _num, read_rows
from replay_lab.tools.study_common import _paired_bootstrap, holm

INDICES = (("NIFTY", 100.0), ("BANKNIFTY", 500.0))   # (bhavcopy TckrSymb, round-strike step of the baseline)
WINDOW_PCT = 3.0
VARIANTS = ("round_strike", "max_oi_total", "max_oi_add")
SOURCE_RULE = ("NSE F&O Trading Regulations 1.3.37 Open Interest, "
               "https://archives.nseindia.com/global/content/regulations/NSEFOregulations.pdf, retrieved 2026-10-25")


def day_rows(path: Path, keep=("IDO", "IDF", "STF")) -> tuple[str, list[dict]]:
    """(session, rows of the kept instrument types) of one bhavcopy file; numbers parsed."""
    out, session = [], None
    for r in read_rows(path):
        if r.get("FinInstrmTp") not in keep:
            continue
        session = session or r.get("TradDt")
        out.append({"type": r["FinInstrmTp"], "symbol": r.get("TckrSymb"), "expiry": r.get("XpryDt"),
                    "strike": _num(r.get("StrkPric")), "opt": r.get("OptnTp") or None, "under": _num(r.get("UndrlygPric")),
                    "oi": _num(r.get("OpnIntrst")) or 0.0, "oi_add": _num(r.get("ChngInOpnIntrst")) or 0.0,
                    "open": _num(r.get("OpnPric")), "high": _num(r.get("HghPric")), "low": _num(r.get("LwPric")),
                    "close": _num(r.get("ClsPric"))})
    return str(session or ""), out


def load_days(fo_dir: Path, keep=("IDO", "IDF", "STF")) -> dict[str, list[dict]]:
    """session -> kept rows, for every bhavcopy zip in fo_dir (read-only)."""
    days = {}
    for path in sorted(Path(fo_dir).glob("BhavCopy_NSE_FO_*.csv.zip")):
        session, rows = day_rows(path, keep)
        if session:
            days[session] = rows
    return days


def nearest(rows: list[dict], kind: str, symbol: str) -> list[dict]:
    """Rows of the nearest expiry of ``kind`` (IDO / IDF / STF) for ``symbol``."""
    mine = [r for r in rows if r["type"] == kind and r["symbol"] == symbol and r["expiry"]]
    if not mine:
        return []
    first = min(r["expiry"] for r in mine)
    return [r for r in mine if r["expiry"] == first]


def levels(rows: list[dict], symbol: str, step: float) -> dict | None:
    """Day d's three candidate levels per side for one index, or None when the day has no usable chain."""
    chain = nearest(rows, "IDO", symbol)
    spot = next((r["under"] for r in chain if r["under"]), None)
    if not chain or not spot:
        return None
    lo, hi = spot * (1 - WINDOW_PCT / 100), spot * (1 + WINDOW_PCT / 100)
    calls = [r for r in chain if r["opt"] == "CE" and spot < r["strike"] <= hi]
    puts = [r for r in chain if r["opt"] == "PE" and lo <= r["strike"] < spot]
    if not calls or not puts:
        return None
    out = {"spot": spot, "resistance": {}, "support": {}}
    for side, legs in (("resistance", calls), ("support", puts)):
        round_ = (spot // step + 1) * step if side == "resistance" else (-(-spot // step) - 1) * step
        out[side]["round_strike"] = round_
        out[side]["max_oi_total"] = max(legs, key=lambda r: (r["oi"], -abs(r["strike"] - spot)))["strike"]
        adds = [r for r in legs if r["oi_add"] > 0]
        out[side]["max_oi_add"] = (max(adds, key=lambda r: (r["oi_add"], -abs(r["strike"] - spot)))["strike"]
                                   if adds else None)
    return out


def next_day_range(rows: list[dict], symbol: str) -> dict | None:
    """d+1's APPROX spot high / low (future high / low minus the close basis) and the underlying close."""
    fut = nearest(rows, "IDF", symbol)
    chain = nearest(rows, "IDO", symbol)
    under = next((r["under"] for r in chain if r["under"]), None) or next((r["under"] for r in fut if r["under"]), None)
    if not fut or not under or fut[0]["high"] is None or fut[0]["close"] is None:
        return None
    basis = fut[0]["close"] - under
    return {"high": fut[0]["high"] - basis, "low": fut[0]["low"] - basis, "close": under}


def outcome(side: str, level: float | None, nxt: dict) -> float | None:
    """1 HELD, 0 BROKE, None not touched (no signal)."""
    if level is None:
        return None
    if side == "resistance":
        return None if nxt["high"] < level else (1.0 if nxt["close"] < level else 0.0)
    return None if nxt["low"] > level else (1.0 if nxt["close"] > level else 0.0)


def run(days: dict[str, list[dict]]) -> dict:
    from replay_lab.tools.target_exit_study import split_for
    sessions = sorted(days)
    dev, hold = split_for(sessions[:-1])          # the last day has no d+1
    dev_set = set(dev)
    obs = {v: {} for v in VARIANTS}              # variant -> key -> (session, score)
    for d, d1 in zip(sessions, sessions[1:]):
        if d not in dev_set:
            continue
        for symbol, step in INDICES:
            lv, nxt = levels(days[d], symbol, step), next_day_range(days[d1], symbol)
            if not lv or not nxt:
                continue
            for side in ("resistance", "support"):
                for v in VARIANTS:
                    score = outcome(side, lv[side][v], nxt)
                    if score is not None:
                        obs[v][f"{d}|{symbol}|{side}"] = (d, score)
    result = {"development_days": len(dev), "held_out_days_counted_only": len(hold),
              "held_out_range": [hold[0], hold[-1]] if hold else None, "source_rule": SOURCE_RULE, "variants": {}}
    base = obs[VARIANTS[0]]
    pvals = {}
    for v in VARIANTS:
        vals = [s for _, s in obs[v].values()]
        row = {"touched": len(vals), "held_rate": round(sum(vals) / len(vals), 3) if vals else None}
        if v != VARIANTS[0]:
            diffs: dict[str, list[float]] = {}
            for key, (sess, s) in obs[v].items():
                if key in base:
                    diffs.setdefault(sess, []).append(s - base[key][1])
            mean, ci, p = _paired_bootstrap(diffs)
            row.update(paired_n=sum(len(x) for x in diffs.values()), held_rate_diff=mean, diff_ci=ci, diff_p=p)
            pvals[v] = p
        result["variants"][v] = row
    for v, p in holm(pvals).items():
        result["variants"][v]["diff_p_holm"] = p
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fo-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(run(load_days(args.fo_dir, keep=("IDO", "IDF"))), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
