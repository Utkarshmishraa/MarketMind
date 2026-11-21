"""T-4333 (owner 21 Nov 2026): how the studied channel trades, and what its option ideas did on OUR recorded option prices. RESEARCH ONLY: local
files in, local aggregates out; no Telegram access, no container, no republishing; the channel's results are UNAUDITED and every n is small.

    python -m backtest.tools.channel_style_study run --audit <audit dir> --data <data root copy> --out <result.json>
    python -m backtest.tools.channel_style_study register --evaluated-at YYYY-MM-DD

``run`` has two parts. (1) ``channel_style``: the published table reconciled against its own daily summaries, our parse of the posts checked
against it, the payoff shape of the published rows and of the audit's closing-post labels. (2) The real-price replay: every option idea of the
audit from 15 Oct 2026 whose contract we recorded (``real_chain``) is entered at the idea minute at the recorded bar price plus the MEASURED
half-spread of that contract that day, and run on (a) the channel's own plan (its stop and targets, stop to cost then to the first target,
three exit styles) and (b) the registered alternative plans of ``channel_plan.plan_grid``. Every variant is a counted try (pre-registration
``t4333_channel_style_preregistration.json``, written before the run). The window is 26 recorded sessions in one rising market: a check of the
channel's claims and of the model, never a verdict on an edge.
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import datetime
from pathlib import Path

from backtest.research import channel_audit as au
from backtest.research import channel_plan as cp
from backtest.research import channel_style as cs
from backtest.research import real_chain as rc
from shared.session import IST

HERE = Path(__file__).resolve().parent.parent / "studies"
PREREG = HERE / "t4333_channel_style_preregistration.json"
TABLE = HERE / "t4333_channel_published_table_16_20nov.json"
TICKET = "T-4333"
STUDY = "backtest.tools.channel_style_study"
FAMILY = "CHANNEL_STYLE_REAL"
LAYER = "REAL_OPTION"
BOOT_REPS, BOOT_SEED = 4000, 20261121

THEIR = ("THEIR_NOBOOK_EOD", "THEIR_NOBOOK_NEXT", "THEIR_BOOK50_EOD")
REGISTERED = ("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD", "S25_CHAN_NOBOOK_EOD", "S15_TIGHT_BOOK50_H45", "LADDER_NIFTY_RUNNER",
              "LADDER_STOCK_OPTION_RUNNER")


def variants() -> list[str]:
    return [*THEIR, *REGISTERED]


def their_plans(t: dict) -> dict[str, cp.Plan]:
    """The channel's own plan of one idea, as the three exit styles of its posts (no booking, exit at the day's end or the next session; a 50 / 25
    percent booking at its first two targets); levels are its stop and targets as percent of its stated entry."""
    geo = au.plan_geometry(t)
    if not geo:
        return {}
    tg = tuple(geo[f"t{i}_pct"] for i in (1, 2) if f"t{i}_pct" in geo)
    after = ("cost", "prev")[:len(tg)]
    return {"THEIR_NOBOOK_EOD": cp.Plan("THEIR_NOBOOK_EOD", geo["stop_pct"], tg, (0.0,) * len(tg), after, "EOD"),
            "THEIR_NOBOOK_NEXT": cp.Plan("THEIR_NOBOOK_NEXT", geo["stop_pct"], tg, (0.0,) * len(tg), after, "NEXT"),
            "THEIR_BOOK50_EOD": cp.Plan("THEIR_BOOK50_EOD", geo["stop_pct"], tg, (0.5, 0.25)[:len(tg)], after, "EOD")}


def boot_mean(values: list[float], seed: int = BOOT_SEED, reps: int = BOOT_REPS) -> dict:
    """Mean, 95 percent bootstrap interval over ideas (n small: the interval is the honest part of the figure)."""
    n = len(values)
    if n == 0:
        return {"n": 0}
    rng = random.Random(seed)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(reps))
    return {"n": n, "mean": round(sum(values) / n, 4), "lo": round(means[int(.025 * reps)], 4), "hi": round(means[int(.975 * reps) - 1], 4)}


def claim_check(t: dict, c: dict) -> dict | None:
    """The channel's own claim against the recorded bars of its contract: did its first target trade before its stop after the idea minute."""
    geo = au.plan_geometry(t)
    if not geo or "t1_pct" not in geo:
        return None
    i = rc.start_index(c, datetime.fromisoformat(t["idea_time"]).timestamp())
    if i is None:
        return None
    ref = float(t["entry"])
    t1, stop = ref * (1 + geo["t1_pct"]), ref * (1 - geo["stop_pct"])
    first = None
    for k in range(i, len(c["t"])):
        if datetime.fromtimestamp(c["t"][k], tz=IST).date() != datetime.fromtimestamp(c["t"][i], tz=IST).date():
            break
        hi, lo = c["h"][k], c["l"][k]
        if lo <= stop and hi >= t1:
            first = "both in one bar"; break
        if lo <= stop:
            first = "stop first"; break
        if hi >= t1:
            first = "target first"; break
    return {"first": first or "neither that day", "stated_entry": ref, "recorded_open": c["o"][i], "ratio": round(ref / c["o"][i], 3)}


def replay(trades: list[dict], data_root: str) -> dict:
    """Run the variants on every option idea since the first recorded session; returns the per-idea rows and the totals."""
    halves: dict[str, dict] = {}
    rows, skipped = [], {"no price in the post": 0, "contract not recorded": 0, "no bar in time": 0}
    for t in trades:
        if not au.option_idea(t) or t["idea_time"][:10] < rc.FIRST_SESSION.isoformat():
            continue
        if not (t.get("expiry") and t.get("strike") and t.get("entry")):
            skipped["no price in the post"] += 1
            continue
        expiry = datetime.fromisoformat(t["expiry"]).date()
        c = rc.find_contract(data_root, t["underlying"], expiry, float(t["strike"]), t["side"])
        if c is None:
            skipped["contract not recorded"] += 1
            continue
        at = datetime.fromisoformat(t["idea_time"])
        sess = at.date()
        if sess not in halves:
            halves[sess] = rc.measured_halves(data_root, sess)
        half = halves[sess].get(c["name"])
        nxt = rc.next_session_of(c, sess)
        plans = {**their_plans(t), **{n: p for n, p in cp.plan_grid().items() if n in REGISTERED}}
        res, ok = {}, False
        for name, plan in plans.items():
            ee = rc.exit_epoch(plan.exit_rule, at.timestamp(), sess, nxt)
            r = rc.trade_on(c, at.timestamp(), plan, exit_epoch=ee, half=half)
            if r is None or r.get("r") is None:
                continue
            ok = True
            res[name] = {"r": round(r["r"], 4), "net": round(r["net"], 1), "result": r["result"]}
        if not ok:
            skipped["no bar in time"] += 1
            continue
        rows.append({"id": t["id"], "day": sess.isoformat(), "instrument": au.instrument(t), "side": t["side"], "lot": c["lot"],
                     "half_source": "measured quotes" if half is not None else "friction table", "claimed_outcome": t.get("outcome"),
                     "claim": claim_check(t, c), "res": res})
    return {"rows": rows, "skipped": skipped}


def summarise(rows: list[dict]) -> dict:
    out = {}
    for name in variants():
        for group, sel in (("all", rows), ("index", [r for r in rows if r["instrument"] == "INDEX"]),
                           ("stock", [r for r in rows if r["instrument"] == "STOCK"])):
            v = [r["res"][name] for r in sel if name in r["res"]]
            if not v:
                continue
            rs = [x["r"] for x in v]
            net = [x["net"] for x in v]
            out.setdefault(name, {})[group] = {"R": boot_mean(rs), "win": round(sum(1 for x in rs if x > 0) / len(rs), 3),
                                               "net_rupees_per_lot": boot_mean(net), "readable": len(rs) >= au.MIN_N}
    return out


def claims(rows: list[dict]) -> dict:
    firsts = [r["claim"]["first"] for r in rows if r.get("claim")]
    ratios = sorted(r["claim"]["ratio"] for r in rows if r.get("claim"))
    from collections import Counter
    return {"target_or_stop_first_on_recorded_bars": dict(Counter(firsts)),
            "stated_entry_over_recorded_open": {"n": len(ratios), "median": ratios[len(ratios) // 2] if ratios else None,
                                                "q1": ratios[len(ratios) // 4] if ratios else None, "q3": ratios[3 * len(ratios) // 4] if ratios else None},
            "claimed_outcomes": dict(Counter(r["claimed_outcome"] for r in rows))}


def run(audit_dir: Path, data_root: str, out: Path) -> dict:
    trades = json.loads((audit_dir / "trades.json").read_text(encoding="utf-8"))
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    rep = replay(trades, data_root)
    res = {"label": cs.LABEL, "real_label": rc.LABEL,
           "table_reconciliation": cs.reconcile_days(table), "parse_check": cs.parse_check(table, trades),
           "published_payoff": cs.published_payoff(table), "payoff_shape": cs.payoff_shape(trades),
           "real_replay": {"ideas_replayed": len(rep["rows"]), "skipped": rep["skipped"], "variants": variants(),
                           "summary": summarise(rep["rows"]), "claims": claims(rep["rows"]), "rows": rep["rows"],
                           "note": "26 recorded sessions in one rising market, contracts we recorded only: a check of the channel's claims and of the model, "
                                   "not a verdict. The spread is the contract's measured median half-spread that day (friction table when none)."}}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    return res


def register(evaluated_at: str, path: Path | None = None) -> int:
    from backtest import trial_ledger
    rows = trial_ledger.study_rows_for(TICKET, STUDY, [LAYER], evaluated_at, "channel-style-1", FAMILY, variants())
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--audit", required=True)
    r.add_argument("--data", required=True)
    r.add_argument("--out", required=True)
    g = sub.add_parser("register")
    g.add_argument("--evaluated-at", required=True)
    g.add_argument("--path")
    a = p.parse_args(argv)
    if a.cmd == "run":
        res = run(Path(a.audit), a.data, Path(a.out))
        print(json.dumps({"replayed": res["real_replay"]["ideas_replayed"], "skipped": res["real_replay"]["skipped"]}))
        return 0
    print(register(a.evaluated_at, Path(a.path) if a.path else None), "tries registered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
