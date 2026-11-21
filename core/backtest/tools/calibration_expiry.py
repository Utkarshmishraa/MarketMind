"""T-4336 stage 3, study S2: the expiry floors on a RELAXED replay of the system backtest. RESEARCH, read-only.

The method is fixed in ``core/backtest/studies/t4336s3_expiry_floor_preregistration.json`` (committed first). The replays are run by
``backtest.core.cli run --layers MODELLED --intervals 5minute`` on throwaway copies of the code whose ``config/ideas.yaml`` floors
(``options.min_sessions_to_expiry``, ``option_levels.stock_/index_min_sessions_to_expiry``) are 3 (the baseline, the current value), 2, 1 and 0;
the live config is never touched. This module pairs each signal of a relaxed run with the baseline's trade of the same signal and scores the
paired difference of net R where the contract differs (a nearer expiry: the zone the floor binds in), per span, with a session-cluster
bootstrap, and counts the signals only the relaxed run could book.

    python -m backtest.tools.calibration_expiry --work <folder of the runs> --out <folder>

No Kite call, no setting change.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

import shared.session  # noqa: E402
from backtest.tools import calibration_common as cc, calibration_sweep as sweep  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336s3_expiry_floor_preregistration.json"
MODULE = "backtest.tools.calibration_expiry"
FLOORS = (2, 1, 0)
INDEXES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
MARGIN, HALF, FLAT, MIN_PAIRS = 0.03, 0.015, 0.05, 200


def signal_key(r: dict) -> tuple:
    return (r["family"], r["symbol"], r["session"], r["entry_at"], r["side"])


def load_run(path: Path) -> dict[tuple, dict]:
    out = {}
    for r in cc.read_rows(path, layers={"MODELLED"}):
        v = cc.net_r(r)
        if v is not None:
            out[signal_key(r)] = {"r": v, "session": r["session"], "contract": r.get("contract"), "expiry": r.get("expiry"), "symbol": r["symbol"], "family": r["family"]}
    return out


def pair(base: dict, relaxed: dict, schedule) -> dict:
    """Pairs of one relaxed run against the baseline: the signals booked by both with another contract, those only the relaxed run booked and
    those only the baseline booked (a nearer contract the model could not price or the booking floor refused)."""
    pairs, only_relaxed, only_base, same = [], [], 0, 0
    for k, t in relaxed.items():
        b = base.get(k)
        if b is None:
            only_relaxed.append({**t, "left": sweep.sessions_to_expiry(t["session"], t["expiry"], schedule) if t["expiry"] else None})
        elif b["contract"] == t["contract"]:
            same += 1
        else:
            pairs.append({"session": t["session"], "r": t["r"] - b["r"], "r_relaxed": t["r"], "r_base": b["r"], "symbol": t["symbol"], "family": t["family"],
                          "left": sweep.sessions_to_expiry(t["session"], t["expiry"], schedule) if t["expiry"] else None})
    only_base = sum(1 for k in base if k not in relaxed)
    return {"pairs": pairs, "only_relaxed": only_relaxed, "only_base": only_base, "same": same}


def kind_of(symbol: str) -> str:
    return "INDEX" if symbol in INDEXES else "STOCK"


def span_rows(rows: list[dict], sp: dict) -> dict:
    sel, con = set(sp["selection"]), set(sp["confirmation"])
    return {"selection": [r for r in rows if r["session"] in sel], "confirmation": [r for r in rows if r["session"] in con]}


def summarise(rows: list[dict], sessions: list[str], boot: int) -> dict:
    keep = lambda t: True
    m = sweep.cluster_mean(rows, keep, sessions, boot=boot)
    return {"n": m["n"], "mean_diff": m["mean"], "ci95": [m["lo"], m["hi"]], "p": m["p"]}


def decide(per_floor: dict) -> dict:
    """The pre-registered rule over the floors tried for one kind of options (``per_floor``: floor -> {"selection": summary, "confirmation": summary});
    the thin-sample test is the loosest-but-one floor, 2."""
    floors = tuple(sorted(per_floor, reverse=True))
    sel2 = per_floor[floors[0]]["selection"]
    if sel2["n"] < MIN_PAIRS:
        return {"verdict": "INSUFFICIENT", "why": f"fewer than {MIN_PAIRS} paired signals on the selection span for the floor 2 ({sel2['n']})"}
    adj = cc.holm_adjusted([per_floor[f]["selection"]["p"] or 1.0 for f in floors])
    passing = [f for f, a in zip(floors, adj) if per_floor[f]["selection"]["mean_diff"] is not None and per_floor[f]["selection"]["mean_diff"] >= MARGIN and a < cc.ALPHA
               and per_floor[f]["confirmation"]["mean_diff"] is not None and per_floor[f]["confirmation"]["mean_diff"] >= HALF and (per_floor[f]["confirmation"]["p"] or 1.0) < cc.ALPHA]
    if passing:
        return {"verdict": "CHANGE_PROPOSED", "floor": min(passing), "passing": passing, "why": "a looser floor beats the current one on both spans (Holm on the selection span)"}
    inside = all(per_floor[f][s]["ci95"][0] is not None and abs(per_floor[f][s]["ci95"][0]) <= FLAT and abs(per_floor[f][s]["ci95"][1]) <= FLAT
                 for f in floors for s in ("selection", "confirmation"))
    if inside:
        return {"verdict": "FLAT", "why": f"every floor's paired difference lies inside +-{FLAT} R on both spans"}
    return {"verdict": "KEPT", "why": "no looser floor beat the current one on both spans after the Holm correction"}


def by_left(rows: list[dict], sp: dict, boot: int) -> dict:
    """Net R of the trades of the floor-0 run by the sessions left at entry (0, 1, 2 or more), for the one-day expiry check of the risk gate."""
    out = {}
    for name, test in (("0 or 1 session left", lambda t: t["left"] is not None and t["left"] <= 1), ("2 or more sessions left", lambda t: t["left"] is not None and t["left"] >= 2)):
        out[name] = {}
        for span in ("selection", "confirmation"):
            part = [t for t in rows if t["session"] in set(sp[span]) and test(t)]
            out[name][span] = summarise([{**t, "r": t["r_relaxed"]} for t in part], sp[span], boot) if part else {"n": 0, "mean_diff": None, "ci95": [None, None], "p": None}
    return out


def run(work: Path, boot: int = cc.BOOT, prefix: str = "r", floors: tuple = FLOORS) -> dict:
    schedule = shared.session.load()
    base = load_run(work / f"{prefix}3" / "backtest" / "trades.jsonl")
    sessions = sorted({t["session"] for t in base.values()})
    sp = cc.split_sessions(sessions)
    result = {"study": "T-4336 stage 3 S2: expiry floors on a relaxed replay", "label": "RESEARCH / MODELLED_OPTION: the floors are relaxed in a throwaway copy of the code only",
              "prereg": PREREG.name, "prereg_sha256": cc.prereg_digest(PREREG), "holdout_read": False, "baseline_trades": len(base),
              "sessions": {"selection": len(sp["selection"]), "confirmation": len(sp["confirmation"])}, "floors": {}, "decisions": {}}
    paired_by_floor: dict[int, dict] = {}
    for f in floors:
        run_rows = load_run(work / f"{prefix}{f}" / "backtest" / "trades.jsonl")
        p = pair(base, run_rows, schedule)
        paired_by_floor[f] = p
        entry = {"trades": len(run_rows), "same_contract": p["same"], "paired": len(p["pairs"]), "only_relaxed": len(p["only_relaxed"]), "only_baseline": p["only_base"], "kinds": {}}
        for kind in ("STOCK", "INDEX"):
            rows = [t for t in p["pairs"] if kind_of(t["symbol"]) == kind]
            sr = span_rows(rows, sp)
            entry["kinds"][kind] = {s: summarise(sr[s], sp[s], boot) for s in ("selection", "confirmation")}
            entry["kinds"][kind]["zone_mean_net_r_relaxed"] = {s: (sum(t["r_relaxed"] for t in sr[s]) / len(sr[s]) if sr[s] else None) for s in ("selection", "confirmation")}
            entry["kinds"][kind]["zone_mean_net_r_baseline"] = {s: (sum(t["r_base"] for t in sr[s]) / len(sr[s]) if sr[s] else None) for s in ("selection", "confirmation")}
        result["floors"][str(f)] = entry
    for kind in ("STOCK", "INDEX"):
        result["decisions"][kind] = decide({f: result["floors"][str(f)]["kinds"][kind] for f in floors})
    loosest = min(floors)
    result["only_relaxed_loosest"] = {kind: len([t for t in paired_by_floor[loosest]["only_relaxed"] if kind_of(t["symbol"]) == kind]) for kind in ("STOCK", "INDEX")}
    result["by_sessions_left_loosest"] = by_left(list(paired_by_floor[loosest]["pairs"]), sp, boot)
    result["by_sessions_left_note"] = (f"the loosest floor ({loosest})'s trades in the zone, split by the sessions left at entry: the one-day expiry check of the risk gate "
                                       "(risk.yaml option_quality.min_days_to_expiry 1) keeps out the first group")
    return result


def ledger_rows(evaluated_at: str) -> list[dict]:
    version = cc.prereg_digest(PREREG)[:12]
    return cc.ledger_rows(cc.TICKET, MODULE, "MODELLED", evaluated_at, version, [f"expiry floor {f}" for f in FLOORS], "EXPIRY_FLOOR")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", type=Path, required=True, help="the folder holding the data roots r3 (baseline), r2, r1, r0 of the runs")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--boot", type=int, default=cc.BOOT)
    ap.add_argument("--floors", type=int, nargs="+", default=list(FLOORS), help="the relaxed floors whose roots exist (the baseline root is r3)")
    ap.add_argument("--name", default="t4336s3_expiry_floor.json")
    a = ap.parse_args(argv)
    result = run(a.work, a.boot, floors=tuple(a.floors))
    cc.write_json(a.out / a.name, result)
    print(json.dumps(result["decisions"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
