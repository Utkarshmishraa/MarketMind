"""Option idea rebuild (owner request 26 Oct 2026; REPLAY ONLY, report only: nothing here changes a live rule, idea or
database; Kite is never contacted).

Pre-registration, levers and the decision rule: docs/research/2026-10-26-option-rebuild.md (committed before any
variant was scored). Variants combine the levers of docs/reviews/2026-10-26-logic-expert-review.md section 4:
liquidity first (L), one exit policy stop / T1 / 15:15 (G), near-expiry premium stop (X), one market bet (O) and a
confirmation entry (C). Every threshold is UNCALIBRATED ("to calibrate").

    # 1. measured slippage + per-underlying liquidity class from the recorded live option quotes (bid / ask / OI)
    python -m replay_lab.tools.option_rebuild_study spreads /data/live_sessions --out spreads.json
    # 2. every variant on the development sessions (candidates: target_exit_study extract)
    python -m replay_lab.tools.option_rebuild_study evaluate cand_real.jsonl.gz cand_model.jsonl.gz \\
        --spreads spreads.json --json dev.json --markdown dev.md
    # 3. ONCE, the single selected variant on the held-out sessions
    python -m replay_lab.tools.option_rebuild_study holdout cand_real.jsonl.gz cand_model.jsonl.gz \\
        --spreads spreads.json --variant "V5 ..." --json holdout.json
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import random
import statistics
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from replay_lab.tools import study_common
from replay_lab.tools.target_exit_study import (BOOTSTRAP, INDEX_UNDERLYINGS, SEED, SESSION_EXIT, fo_session,
                                                iter_candidates, net_per_lot, raise_to_rr, scan, split_for,
                                                study_config, trade_row)

# Pre-registered thresholds (26 Oct 2026, all "to calibrate"; review section 4 #3 / #4 / #6)
MIN_OI_LOTS = 500
MAX_SPREAD_PCT = 1.5
MIN_PREMIUM = 5.0               # one 0.05 tick <= 1 % of the premium
NEAR_EXPIRY_SESSIONS = 2
NEAR_EXPIRY_STOP_PCT = 25.0
MAX_SAME_SIDE_OPEN = 3
CHASE_CAP = 0.05
BUCKETS = (5, 20, 50, 100, 250)  # premium bucket edges (Rs) for the measured half-spread
SELECT_MIN_TRADES = 300
PRIMARY_REAL_MIN = 100
NIFTY = "NIFTY"

L, O = {"liquid": True}, {"one_bet": True}
VARIANTS: dict[str, dict] = {
    "B0 live rules": {"manage": "live"},
    "V1 L + live exits": {**L, "manage": "live"},
    "V2 L + T1 1.0R / stop / 15:15": {**L, "rr": 1.0},
    "V3 L + T1 1.5R / stop / 15:15": {**L, "rr": 1.5},
    "V4 L + stop or 15:15": {**L, "rr": math.inf},
    "V5 V3 + one bet": {**L, **O, "rr": 1.5},
    "V6 V2 + one bet": {**L, **O, "rr": 1.0},
    "V7 V4 + one bet": {**L, **O, "rr": math.inf},
    "V8 V5 + 5m confirmation": {**L, **O, "rr": 1.5, "confirm": 5},
    "V9 V5 + 15m confirmation": {**L, **O, "rr": 1.5, "confirm": 15},
    "V10 V5 + near-expiry 25% stop": {**L, **O, "rr": 1.5, "near_expiry": True},
    "V11 T1 1.5R + one bet, no L": {**O, "rr": 1.5},
}


# ── measured spreads and liquidity (recorded live quotes) ────────────────────────────────────────────────────

def bucket(premium: float) -> str:
    lo = 0
    for edge in BUCKETS:
        if premium < edge:
            return f"{lo}-{edge}"
        lo = edge
    return f">={BUCKETS[-1]}"


def measure_spreads(paths: list[Path]) -> dict:
    """Median half-spread % per (kind, premium bucket) and per-underlying median spread % / OI lots, from quotes."""
    per_contract: dict[str, dict] = {}
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    q = json.loads(line)["q"]
                except (ValueError, KeyError):
                    continue
                leg = q.get("leg") or {}
                bid, ask, lot = leg.get("bidprice"), leg.get("askPrice"), q.get("lot_size")
                if not (isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and bid > 0 and ask >= bid
                        and lot):
                    continue
                mid = (bid + ask) / 2
                slot = per_contract.setdefault(q["tradingsymbol"], {"und": q.get("underlying"), "spread": [], "mid": [],
                                                                    "oi": []})
                slot["spread"].append((ask - bid) / mid * 100)
                slot["mid"].append(mid)
                if isinstance(leg.get("openInterest"), (int, float)):
                    slot["oi"].append(leg["openInterest"] / lot)
    buckets: dict[str, list[float]] = {}
    unders: dict[str, dict[str, list[float]]] = {}
    for slot in per_contract.values():
        med_spread, med_mid = statistics.median(slot["spread"]), statistics.median(slot["mid"])
        kind = "index" if slot["und"] in INDEX_UNDERLYINGS else "stock"
        buckets.setdefault(f"{kind}|{bucket(med_mid)}", []).append(med_spread / 2)
        u = unders.setdefault(slot["und"], {"spread": [], "oi": []})
        u["spread"].append(med_spread)
        if slot["oi"]:
            u["oi"].append(statistics.median(slot["oi"]))
    return {"contracts": len(per_contract), "files": [str(p) for p in paths],
            "half_spread_pct": {k: {"median": round(statistics.median(v), 3), "n": len(v)} for k, v in
                                sorted(buckets.items())},
            "underlyings": {u: {"spread_pct": round(statistics.median(v["spread"]), 3),
                                "oi_lots": round(statistics.median(v["oi"]), 1) if v["oi"] else None,
                                "contracts": len(v["spread"])} for u, v in sorted(unders.items())}}


def half_spread_pct(spreads: dict, underlying: str, premium: float) -> float:
    """Measured median half-spread % for the premium bucket; the nearest measured bucket of the kind when empty."""
    kind = "index" if underlying in INDEX_UNDERLYINGS else "stock"
    table = spreads["half_spread_pct"]
    key = f"{kind}|{bucket(premium)}"
    if key in table:
        return table[key]["median"]
    names = [f"{kind}|{bucket(e - 0.01)}" for e in BUCKETS] + [f"{kind}|>={BUCKETS[-1]}"]
    idx = names.index(key)
    known = sorted((abs(i - idx), names[i]) for i in range(len(names)) if names[i] in table)
    if not known:
        raise ValueError(f"no measured half-spread for {kind}")
    return table[known[0][1]]["median"]


def liquid(spreads: dict, underlying: str) -> bool:
    u = spreads["underlyings"].get(underlying)
    return bool(u and u["oi_lots"] is not None and u["oi_lots"] >= MIN_OI_LOTS and u["spread_pct"] <= MAX_SPREAD_PCT)


def costs_with(costs_cfg: dict, pct: float) -> dict:
    return {**costs_cfg, "slippage": {**costs_cfg["slippage"], "use_half_spread_when_quoted": False,
                                      "fallback_pct_of_premium_per_side": pct}}


# ── NIFTY direction (session open vs the last closed minute) ─────────────────────────────────────────────────

@functools.lru_cache(maxsize=1)
def _nifty() -> dict:
    from replay_lab.backtest import data_root, load_config
    from replay_lab.backtest.data import Cache, nse_symbol
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    out: dict = {}
    for b in cache.bars("minute", nse_symbol(NIFTY, config)):
        out.setdefault(b.session, []).append(b)
    return {s: sorted(v, key=lambda b: b.ts) for s, v in out.items()}


def nifty_side(session, at: datetime) -> str | None:
    bars = _nifty().get(session) or []
    known = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
    if not bars or not known:
        return None
    return "CE" if known[-1].close > bars[0].open else "PE" if known[-1].close < bars[0].open else None


# ── one exit policy: static stop, one target (or none), 15:15 ────────────────────────────────────────────────

def static_exit(premium, stop: float, target: float):
    """(exit price, exit time, reason): stop first on a bar touching both; a bar opening through a level fills at its
    open; still open -> the last close (the window already ends by SESSION_EXIT)."""
    for b in premium:
        end = b.ts + timedelta(minutes=1)
        if b.open <= stop:
            return b.open, end, "STOP"
        if b.low <= stop:
            return stop, end, "STOP"
        if b.open >= target:
            return b.open, end, "T1"
        if b.high >= target:
            return target, end, "T1"
    last = premium[-1]
    return last.close, last.ts + timedelta(minutes=1), "SESSION_EXIT"


def confirmed_entry(c, minutes: int):
    """The candidate re-entered at the first ``minutes`` underlying candle (anchored at the F&O open) ending after the
    activation that closes beyond the broken level; skip reason otherwise (no chase above the IDEA entry + CHASE_CAP)."""
    if c.level is None:
        return "no level"
    beyond = (lambda x: x > c.level) if c.contract.option_type == "CE" else (lambda x: x < c.level)
    open_t, _close, _ = fo_session(c.session)
    start = datetime.combine(c.session, open_t, c.activated_at.tzinfo)
    at = None
    for b in c.underlying:
        end = b.ts + timedelta(minutes=1)
        if end > c.activated_at and int((end - start).total_seconds()) % (minutes * 60) == 0 and beyond(b.close):
            at = end
            break
    if at is None:
        return "never confirmed"
    before = [b for b in c.premium if b.ts + timedelta(minutes=1) <= at]
    after = [b for b in c.premium if b.ts >= at]
    if not before or not after:
        return "no premium at the confirmation"
    entry = before[-1].close
    if entry > c.entry * (1 + CHASE_CAP) + 1e-9:
        return "chase above the entry cap"
    return replace(c, entry=entry, activated_at=at, premium=after)


def sessions_to_expiry(c) -> int | None:
    import market_schedule
    try:
        return market_schedule.trading_sessions_to_expiry(c.session, c.contract.expiry)
    except market_schedule.ScheduleError:
        return None


def variant_trade(c, spec: dict, params: dict, costs_cfg: dict, spreads: dict):
    """Trade row (with entry / exit time and side for the one-bet pass) or a skip reason."""
    if not c.premium:
        return "no premium path"
    if not c.stop < c.entry:
        return "no valid ladder"
    if spec.get("liquid"):
        if not liquid(spreads, c.contract.underlying):
            return "illiquid underlying"
        if c.entry < MIN_PREMIUM:
            return "premium below floor"
    cfg = costs_with(costs_cfg, half_spread_pct(spreads, c.contract.underlying, c.entry))
    if spec.get("manage") == "live":
        row = trade_row(c, c.stop, list(c.targets), {"manage": "live"}, params, cfg)
        return {**row, "side": c.contract.option_type, "entry_at": c.activated_at.isoformat(), "exit_at": None}
    trade = c
    if spec.get("confirm"):
        trade = confirmed_entry(c, spec["confirm"])
        if isinstance(trade, str):
            return trade
    stop = trade.stop
    if spec.get("near_expiry"):
        left = sessions_to_expiry(trade)
        if left is not None and left <= NEAR_EXPIRY_SESSIONS:
            stop = max(stop, math.floor(round(trade.entry * (1 - NEAR_EXPIRY_STOP_PCT / 100) / 0.05, 6)) * 0.05)
    if not stop < trade.entry:
        return "entry at or below the stop"
    rr = spec["rr"]
    target = math.inf if rr == math.inf else raise_to_rr(trade.entry, stop, [trade.entry + 1e-6], rr)[0]
    price, exit_at, reason = static_exit(trade.premium, stop, target)
    gross, cost, net = net_per_lot(trade.entry, [(1.0, price)], trade.contract.lot_size, cfg)
    risk = (trade.entry - stop) * trade.contract.lot_size
    return {"session": c.session.isoformat(), "activated_at": c.activated_at.isoformat(), "reason": reason,
            "gross": gross, "cost": cost, "net": net, "net_r": round(net / risk, 3) if risk > 0 else 0.0,
            "side": c.contract.option_type, "entry_at": trade.activated_at.isoformat(), "exit_at": exit_at.isoformat()}


def one_bet(rows: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Direction filter (NIFTY side at the entry minute) then at most MAX_SAME_SIDE_OPEN same-side open at once."""
    kept, skipped = [], {}
    by_session: dict[str, list[dict]] = {}
    for r in rows:
        by_session.setdefault(r["session"], []).append(r)
    from datetime import date
    for session, items in by_session.items():
        open_: list[dict] = []
        for r in sorted(items, key=lambda r: r["entry_at"]):
            at = datetime.fromisoformat(r["entry_at"])
            side = nifty_side(date.fromisoformat(session), at)
            if side != r["side"]:
                skipped["against or no NIFTY direction"] = skipped.get("against or no NIFTY direction", 0) + 1
                continue
            open_ = [o for o in open_ if datetime.fromisoformat(o["exit_at"]) > at]
            if sum(1 for o in open_ if o["side"] == r["side"]) >= MAX_SAME_SIDE_OPEN:
                skipped["same-side cap"] = skipped.get("same-side cap", 0) + 1
                continue
            open_.append(r)
            kept.append(r)
    return kept, skipped


# ── scoring ──────────────────────────────────────────────────────────────────────────────────────────────────

def _session_means(rows: list[dict]) -> list[tuple[float, int]]:
    by: dict[str, list] = {}
    for r in rows:
        slot = by.setdefault(r["session"], [0.0, 0])
        slot[0] += r["net"]
        slot[1] += 1
    return [(s, n) for s, n in by.values()]


def bootstrap_stats(rows: list[dict], samples: int = BOOTSTRAP, seed: int = SEED):
    """(95 % interval, one-sided p of mean <= 0) resampling whole sessions."""
    groups = _session_means(rows)
    if len(groups) < 2:
        return None, None
    rng, means = random.Random(seed), []
    for _ in range(samples):
        total = count = 0
        for _ in groups:
            s, n = groups[rng.randrange(len(groups))]
            total += s
            count += n
        means.append(total / count)
    means.sort()
    return (round(means[int(0.025 * samples)], 1), round(means[int(0.975 * samples) - 1], 1)), \
        round(sum(1 for m in means if m <= 0) / samples, 4)


def summarise(rows: list[dict], skipped: dict[str, int]) -> dict:
    out = {"n": len(rows), "sessions": len({r["session"] for r in rows}), "skipped": skipped}
    if not rows:
        return out
    nets = [r["net"] for r in rows]
    days: dict[str, float] = {}
    for r in rows:
        days[r["session"]] = days.get(r["session"], 0.0) + r["net"]
    ci, p = bootstrap_stats(rows)
    worst_day = min(days.items(), key=lambda kv: kv[1])
    out.update(exp_net=round(sum(nets) / len(nets), 1), ci=ci, p_gt0=p, hit=round(sum(n > 0 for n in nets) / len(nets), 3),
               worst_day=[worst_day[0], round(worst_day[1], 0)], total=round(sum(nets), 0),
               mean_cost=round(sum(r["cost"] for r in rows) / len(rows), 1),
               reasons={k: sum(1 for r in rows if r["reason"] == k) for k in sorted({r["reason"] for r in rows})})
    return out


def score(path: Path, names: list[str], sessions: set[str], spreads: dict, params: dict, costs_cfg: dict) -> dict:
    rows = {n: [] for n in names}
    skipped = {n: {} for n in names}
    for c in iter_candidates(path):
        if c.session.isoformat() not in sessions:
            continue
        key = f"{c.contract.tradingsymbol}|{c.activated_at.isoformat()}"
        for n in names:
            got = variant_trade(c, VARIANTS[n], params, costs_cfg, spreads)
            if isinstance(got, str):
                skipped[n][got] = skipped[n].get(got, 0) + 1
            else:
                rows[n].append({**got, "key": key})
    out = {}
    for n in names:
        kept = rows[n]
        if VARIANTS[n].get("one_bet"):
            kept, extra = one_bet(kept)
            for k, v in extra.items():
                skipped[n][k] = skipped[n].get(k, 0) + v
        out[n] = (kept, skipped[n])
    return out


def paired(base: list[dict], mine: list[dict]):
    """Mean difference per baseline idea (a skipped idea = 0) vs the baseline, session bootstrap (study_common)."""
    got = {r["key"]: r["net"] for r in mine}
    diffs: dict[str, list[float]] = {}
    for b in base:
        diffs.setdefault(b["session"], []).append(got.get(b["key"], 0.0) - b["net"])
    return study_common._paired_bootstrap(diffs)


def evaluate_layer(path: Path, spreads: dict, params: dict, costs_cfg: dict) -> dict:
    info = scan(path)
    dev, hold = split_for(info["sessions"])
    names = list(VARIANTS)
    scored = score(path, names, set(dev), spreads, params, costs_cfg)
    base_rows = scored[names[0]][0]
    result = {"layer": info["layer"], "development": [dev[0], dev[-1], len(dev)], "held_out_sessions": len(hold),
              "variants": {}}
    for n in names:
        s = summarise(*scored[n])
        if n != names[0]:
            mean, ci, p = paired(base_rows, scored[n][0])
            s.update(vs_b0=mean, vs_b0_ci=ci, vs_b0_p=p)
        result["variants"][n] = s
    adj = study_common.holm({n: result["variants"][n].get("p_gt0") for n in names[1:]})
    for n, p in adj.items():
        result["variants"][n]["p_gt0_holm"] = p
    # B0 at the old flat 0.5 % fallback, for the link to T-1590 / T-1224
    old = [trade_row(c, c.stop, list(c.targets), {"manage": "live"}, params, costs_cfg) for c in iter_candidates(path)
           if c.session.isoformat() in set(dev) and c.premium and c.stop < c.entry]
    result["b0_flat_half_pct"] = summarise(old, {})
    return result


def select(layers: dict) -> str | None:
    """The pre-registered selection rule (doc section 1)."""
    model = next((v for k, v in layers.items() if k == "MODELLED"), None)
    real = next((v for k, v in layers.items() if k == "REAL_OPTION"), None)
    if model is None:
        return None
    b0_real = real["variants"]["B0 live rules"].get("exp_net") if real else None
    ok = []
    for n, s in model["variants"].items():
        if n.startswith("B0") or s["n"] < SELECT_MIN_TRADES:
            continue
        r = real["variants"][n].get("exp_net") if real else None
        if b0_real is not None and (r is None or r < b0_real):
            continue
        ok.append((s["exp_net"], r if r is not None else -math.inf, n))
    return max(ok)[2] if ok else None


def _row(name: str, s: dict) -> str:
    if not s["n"]:
        return f"| {name} | 0 | - | - | - | - | - | - |"
    ci = f"{s['ci'][0]:,.0f} to {s['ci'][1]:,.0f}" if s.get("ci") else "n/a"
    vs = "-" if s.get("vs_b0") is None else f"{s['vs_b0']:+,.0f}"
    holm = "-" if s.get("p_gt0_holm") is None else f"{s['p_gt0_holm']:.3f}"
    return (f"| {name} | {s['n']} | {s['exp_net']:,.0f} [{ci}] | {s['hit'] * 100:.1f} % | {s['mean_cost']:,.0f} | "
            f"{s['worst_day'][1]:,.0f} ({s['worst_day'][0]}) | {holm} | {vs} |")


def markdown(result: dict) -> str:
    a, b, n = result["development"]
    lines = [f"### {result['layer']}: development {a}..{b} ({n} sessions; {result['held_out_sessions']} held out, not run)",
             "", "| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | vs B0 Rs/idea |",
             "|---|---|---|---|---|---|---|---|"]
    lines += [_row(k, v) for k, v in result["variants"].items()]
    lines.append(_row("B0 at the old flat 0.5 % slippage", result["b0_flat_half_pct"]))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sp = sub.add_parser("spreads")
    sp.add_argument("root", type=Path)
    sp.add_argument("--out", type=Path, required=True)
    for name in ("evaluate", "holdout"):
        p = sub.add_parser(name)
        p.add_argument("candidates", type=Path, nargs="+")
        p.add_argument("--spreads", type=Path, required=True)
        p.add_argument("--json", type=Path)
        p.add_argument("--markdown", type=Path)
        if name == "holdout":
            p.add_argument("--variant", required=True)
    args = parser.parse_args()
    if args.command == "spreads":
        got = measure_spreads(sorted(args.root.glob("*/option_quotes.ndjson")))
        args.out.write_text(json.dumps(got, indent=1), encoding="utf-8")
        print(json.dumps(got["half_spread_pct"], indent=1))
        return
    params, costs_cfg, config_version = study_config()
    spreads = json.loads(args.spreads.read_text(encoding="utf-8"))
    report: dict = {"config_version": config_version, "costs_version": costs_cfg["config_version"], "layers": {}}
    md = []
    if args.command == "evaluate":
        for path in args.candidates:
            result = evaluate_layer(path, spreads, params, costs_cfg)
            report["layers"][result["layer"]] = result
            md.append(markdown(result))
        report["selected"] = select(report["layers"])
        md.append(f"Selected by the pre-registered rule: **{report['selected']}**")
    else:
        if args.variant not in VARIANTS:
            raise SystemExit(f"unknown variant {args.variant!r}")
        for path in args.candidates:
            info = scan(path)
            _dev, hold = split_for(info["sessions"])
            kept, skipped = score(path, [args.variant], set(hold), spreads, params, costs_cfg)[args.variant]
            s = summarise(kept, skipped)
            report["layers"][info["layer"]] = {"held_out": [hold[0], hold[-1], len(hold)], args.variant: s}
            md.append(f"### HOLDOUT {info['layer']} {hold[0]}..{hold[-1]} ({len(hold)} sessions)\n\n"
                      "| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) | vs B0 |\n"
                      "|---|---|---|---|---|---|---|---|\n" + _row(args.variant, {**s, "p_gt0_holm": s.get("p_gt0")}))
    text = "\n\n".join(md)
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
