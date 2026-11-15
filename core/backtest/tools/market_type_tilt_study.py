"""T-3205 step 2: score the pre-registered market-type lowering rules (studies/t3205_market_type_tilt_preregistration.json) on the My strategy
rows' development cells as the research rule library stores them (latest.json ``rules[].lines[<line>].market``, development span only; the
holdout is never read). RESEARCH ONLY: no idea, no alert, no order.

    python -m backtest.tools.market_type_tilt_study --latest <latest.json> --out backtest/studies/results/t3205_market_type_tilt_development.json
    python -m backtest.tools.market_type_tilt_study --record <result.json> --evaluated-at <YYYY-MM-DD>   # the trial ledger row
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import NormalDist

from backtest import research_rules as rr

PREREG_FILE = "t3205_market_type_tilt_preregistration.json"
PREREG = rr.STUDIES / PREREG_FILE
LABELS = {"up": "TREND_UP", "sideways": "RANGE", "down": "TREND_DOWN"}
TRIES = 3


def lowered(name: str, side: str, market: str) -> bool:
    """The pre-registered rule: up lowers short rows, down lowers long rows, sideways lowers the trend-following rows."""
    if market == "up":
        return side == "short"
    if market == "down":
        return side == "long"
    return market == "sideways" and "_TREND_" in name


def cells(body: dict) -> tuple[list[dict], str]:
    """Each scored MY_* row's development cell per market type: {row, side, market, n, mean, t}. ``body``: latest.json, or the
    research-loop read that wraps it under ``research_rules``."""
    body = body.get("research_rules", body) if isinstance(body.get("research_rules"), dict) else body
    out = []
    for r in body.get("rules") or []:
        if not str(r.get("name", "")).startswith("MY_"):
            continue
        key = next(iter(r.get("tiers") or {}), None)
        market = ((r.get("lines") or {}).get(key) or {}).get("market") or {}
        for label, m in sorted(market.items()):
            word = next((w for w, lab in LABELS.items() if lab == label), label)
            if word in LABELS and isinstance(m, dict) and m.get("n"):
                out.append({"row": r["name"], "side": r.get("sides"), "market": word, "n": int(m["n"]), "mean": m.get("mean"), "t": m.get("t")})
    return out, str(body.get("session"))


def pool(group: list[dict]) -> dict:
    """n-weighted mean; CONSERVATIVE se = n-weighted sum of the cells' se (bound for any correlation between rows)."""
    used = [c for c in group if c["n"] >= 2 and c["t"] not in (None, 0) and c["mean"] is not None]
    n = sum(c["n"] for c in used)
    if not n:
        return {"n": 0, "cells": len(used), "left_out": len(group) - len(used)}
    mean = sum(c["n"] * c["mean"] for c in used) / n
    se = sum(c["n"] / n * abs(c["mean"] / c["t"]) for c in used)
    return {"n": n, "cells": len(used), "left_out": len(group) - len(used), "mean_net_pct": round(mean, 4), "se": round(se, 4),
            "t": round(mean / se, 2) if se else None, "rows": sorted(c["row"] for c in used)}


def z_of(k: int) -> float:
    return NormalDist().inv_cdf(1 - 0.05 / k)


def score(body: dict, library_tries: int | None = None) -> dict:
    found, session = cells(body)
    rows = sorted({c["row"] for c in found})
    k = 3 * len(rows)
    z_star = z_of(k)
    tries = library_tries if library_tries is not None else int((body.get("research_rules") or body).get("tries_counted") or 0)
    z_whole = z_of(tries + TRIES) if tries else None
    types = {}
    for m in LABELS:
        low = [c for c in found if c["market"] == m and lowered(c["row"], c["side"], m)]
        kept = [c for c in found if c["market"] == m and not lowered(c["row"], c["side"], m)]
        L, K = pool(low), pool(kept)
        t = L.get("t")
        ok = bool(L.get("n") and L["mean_net_pct"] < 0 and t is not None and t <= -z_star and K.get("n")
                  and K["mean_net_pct"] >= L["mean_net_pct"])
        types[m] = {"lowered": L, "kept": K, "verdict": "PASS" if ok else "FAIL",
                    "whole_search": None if z_whole is None else ("clears" if t is not None and t <= -z_whole else "does not clear")}
    return {"study": "backtest.tools.market_type_tilt_study", "ticket": "T-3205", "prereg": PREREG_FILE,
            "prereg_digest": _digest(), "layer": "UNDERLYING_REPLAY", "span": "development only (holdout never read)",
            "snapshot_session": session, "rows_scored": rows, "cells": found, "bonferroni_k": k, "z_star": round(z_star, 3),
            "whole_search_tries": tries + TRIES if tries else None, "whole_search_z": round(z_whole, 3) if z_whole else None,
            "label": "UNCALIBRATED; in-sample to the record the rules were chosen from", "types": types,
            "passed": sorted(m for m, v in types.items() if v["verdict"] == "PASS")}


def _digest() -> str:
    from backtest.core.holdout_once import digest
    return digest(PREREG)


def search_row(result: dict, evaluated_at: str) -> dict:
    """The research_searches.jsonl row: this search's tries (one rule per type) and its verdict."""
    said = "; ".join(f"{m} {v['verdict']} (lowered n {v['lowered'].get('n')}, mean {v['lowered'].get('mean_net_pct')}, t {v['lowered'].get('t')})"
                     for m, v in result["types"].items())
    return {"combinations_tried": TRIES, "config_version": result["prereg_digest"][:12], "evaluated_at": evaluated_at, "exploratory": False,
            "note": (f"market-type lowering rules on the My strategy rows' development cells (pre-registered {PREREG_FILE}); Bonferroni over "
                     f"{result['bonferroni_k']} row x type cells, z* {result['z_star']}; whole-search label over {result['whole_search_tries']} tries; "
                     f"{said}; development only, holdout not read; any switch wired later carries this total on top of the earlier totals"),
            "study": result["study"], "ticket": "T-3205"}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--latest")
    p.add_argument("--out")
    p.add_argument("--record", help="append this result's search row to backtest/research_searches.jsonl")
    p.add_argument("--evaluated-at")
    a = p.parse_args(argv)
    if a.record:
        from backtest.trial_ledger import SEARCHES, append_jsonl
        append_jsonl(SEARCHES, [search_row(json.loads(Path(a.record).read_text(encoding="utf-8")), a.evaluated_at)])
        return 0
    result = score(json.loads(Path(a.latest).read_text(encoding="utf-8")))
    Path(a.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["types"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
