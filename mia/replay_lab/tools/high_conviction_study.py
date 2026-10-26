"""Few but solid (R-113, owner request 26 Oct 2026; REPLAY ONLY, report only: nothing here changes a live rule, idea or
database; Kite is never contacted).

Pre-registration, levers and the decision rule: docs/research/2026-10-26-r113-high-conviction.md (committed before any
variant was scored). Candidates are the trades of the existing backtest engine (replay_lab.backtest.engine): the option
layers of its trades.jsonl and its EQUITY layer re-run on the F&O stock universe. Costs reuse R-111's measured
half-spread (option_rebuild_study) and target_exit_study.net_per_lot. Every threshold is UNCALIBRATED ("to calibrate").

    # 0. the engine's EQUITY layer on the cached F&O stocks, every cached session (data root read-only)
    python -m replay_lab.tools.high_conviction_study equity --out eq_trades.jsonl --workers 2
    # 1. every variant on the development sessions (spreads: option_rebuild_study spreads)
    python -m replay_lab.tools.high_conviction_study evaluate /data/backtest/trades.jsonl eq_trades.jsonl \\
        --spreads spreads.json --ledger /data/backtest/trials.jsonl --json dev.json --markdown dev.md
    # 2. ONCE, the selected variant of each class on its held-out sessions
    python -m replay_lab.tools.high_conviction_study holdout /data/backtest/trades.jsonl eq_trades.jsonl \\
        --spreads spreads.json --variant "SO.." --variant "NO.." --variant "SC.." --json holdout.json
    # 3. the trials into the one ledger (mia/replay_lab/research_trials.jsonl)
    python -m replay_lab.tools.high_conviction_study register --evaluated-at 2026-10-26 --config-version <12-hex>
"""
from __future__ import annotations

import argparse
import bisect
import functools
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

from replay_lab.tools import option_rebuild_study as orb
from replay_lab.tools import study_common
from replay_lab.tools.target_exit_study import max_drawdown, net_per_lot, split_for, study_config

# Pre-registered thresholds (26 Oct 2026, all "to calibrate")
PREMIUM_FLOOR = 10.0             # P10: alert review 26 Oct rule 1
QUALITY_MAX = 0.15               # Q: measured cost at T1 / gross T1 reward
DAILY_CAP = 2                    # Q: first N qualifying ideas per day
NOTIONAL = 100_000.0             # cash results per Rs 1 lakh
SELECT_MIN = {"SO": 300, "NO": 60, "SC": 300}
MAX_IDEAS_PER_DAY = 3.0
SIG = 0.05
STUDY = "replay_lab.tools.high_conviction_study"
PRIOR_HOLDOUT_TESTS = 2          # R-111 V1, R-112 N8 (same families, same late sessions)
FAMILIES = {"SO": ("STAGED_BREAKOUT", "STAGED_BREAKDOWN"), "NO": ("STAGED_BREAKOUT", "STAGED_BREAKDOWN"),
            "SC": ("BREAKOUT", "PULLBACK")}
LEDGER_FAMILIES = {"STAGED", "STAGED_BREAKOUT", "STAGED_BREAKDOWN", "BREAKOUT", "PULLBACK", "EQUITY"}
LEDGER_FAMILY = {"SO": "STAGED", "NO": "STAGED", "SC": "EQUITY"}   # EQUITY = the cash BREAKOUT + PULLBACK ideas
PRIMARY = {"SO": ("MODELLED", "5minute"), "NO": ("MODELLED", "5minute"), "SC": ("EQUITY", "15minute")}
SECONDARY = {"SO": (("REAL_OPTION", "minute"), ("MODELLED", "minute")),
             "NO": (("REAL_OPTION", "minute"), ("MODELLED", "minute")), "SC": ()}
CLASS_TITLE = {"SO": "Stock options (R-111 liquid names)", "NO": "NIFTY options", "SC": "Stocks, cash"}

VARIANTS: dict[str, dict] = {
    "SO0 baseline STAGED on L27": {"cls": "SO"},
    "SO1 L27 + P10 + D": {"cls": "SO", "floor": True, "dir": True},
    "SO2 SO1 + M": {"cls": "SO", "floor": True, "dir": True, "market": True},
    "SO3 SO2 + A": {"cls": "SO", "floor": True, "dir": True, "market": True, "aligned": True},
    "SO4 SO3 + Q": {"cls": "SO", "floor": True, "dir": True, "market": True, "aligned": True, "quality": DAILY_CAP},
    "NO0 baseline STAGED on NIFTY": {"cls": "NO"},
    "NO1 D": {"cls": "NO", "dir": True},
    "NO2 D + M": {"cls": "NO", "dir": True, "market": True},
    "NO3 D + M + first idea per day": {"cls": "NO", "dir": True, "market": True, "cap": 1},
    "SC0 baseline every cash idea": {"cls": "SC"},
    "SC1 M + A": {"cls": "SC", "market": True, "aligned": True},
    "SC2 SC1 + D": {"cls": "SC", "market": True, "aligned": True, "dir": True},
    "SC3 SC2 BUY only": {"cls": "SC", "market": True, "aligned": True, "dir": True, "buy_only": True},
    "SC4 SC2 + Q": {"cls": "SC", "market": True, "aligned": True, "dir": True, "quality": DAILY_CAP},
}
BULL = {"CE", "BUY"}


def baseline(cls: str) -> str:
    return next(n for n, v in VARIANTS.items() if v["cls"] == cls)


# ── NIFTY 50 5-minute session direction ──────────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=1)
def _nifty_5m() -> dict:
    from replay_lab.backtest import data_root, load_config
    from replay_lab.backtest.data import Cache, nse_symbol
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    out: dict = {}
    for b in cache.bars("5minute", nse_symbol(orb.NIFTY, config)):
        out.setdefault(b.session.isoformat(), []).append(b)
    return {s: sorted(v, key=lambda b: b.ts) for s, v in out.items()}


def session_side(bars: list, at: datetime) -> str | None:
    """'UP' / 'DOWN' of the last 5-minute bar closed by ``at`` against the session's first-bar open; None otherwise."""
    if not bars:
        return None
    ends = [b.ts + timedelta(minutes=5) for b in bars]
    k = bisect.bisect_right(ends, at)
    if k == 0:
        return None
    last = bars[k - 1].close
    return "UP" if last > bars[0].open else "DOWN" if last < bars[0].open else None


def recorded_sessions_between(first: str, last: str) -> list[str]:
    return [s for s in sorted(_nifty_5m()) if first <= s <= last]


# ── one candidate row (re-costed) ────────────────────────────────────────────────────────────────────────────

def option_row(t: dict, spreads: dict, costs_cfg: dict, stress: float = 1.0) -> dict | None:
    """The engine's option trade at the measured half-spread (x ``stress``); None when it cannot be re-costed."""
    qty, entry = t.get("quantity") or 0, t.get("entry") or 0.0
    if not qty or entry <= 0 or t.get("lot_size") is None:
        return None
    under = "NIFTY" if t["symbol"] == "NIFTY" else t["symbol"]
    cfg = orb.costs_with(costs_cfg, orb.half_spread_pct(spreads, under, entry) * stress)
    exit_price = entry + t["gross_rupees"] / qty
    gross, cost, net = net_per_lot(entry, [(1.0, exit_price)], qty, cfg)
    _g, cost_t1, _n = net_per_lot(entry, [(1.0, t["t1"])], qty, cfg)
    reward = (t["t1"] - entry) * qty
    risk = (entry - t["stop"]) * qty
    return {"gross": gross, "cost": cost, "net": net, "net_r": round(net / risk, 3) if risk > 0 else 0.0,
            "quality": round(cost_t1 / reward, 4) if reward > 0 else math.inf}


def cash_row(t: dict, stress: float = 1.0) -> dict | None:
    qty, entry = t.get("quantity") or 0, t.get("entry") or 0.0
    if not qty or entry <= 0:
        return None
    scale = NOTIONAL / (qty * entry)
    cost = t["cost_rupees"] + (stress - 1.0) * (t.get("slippage_rupees") or 0.0)
    net = t["gross_rupees"] - cost
    reward = t.get("reward_rupees") or 0.0
    risk = t.get("risk_rupees") or 0.0
    return {"gross": round(t["gross_rupees"] * scale, 2), "cost": round(cost * scale, 2), "net": round(net * scale, 2),
            "net_r": round(net / risk, 3) if risk > 0 else 0.0,
            "quality": round(t["cost_rupees"] / reward, 4) if reward > 0 else math.inf}


def class_of(t: dict, liquid: set[str]) -> str | None:
    layer, family = t.get("layer"), t.get("family")
    if layer == "EQUITY":
        return "SC" if family in FAMILIES["SC"] else None
    if family not in FAMILIES["SO"]:
        return None
    if t.get("symbol") == "NIFTY":
        return "NO"
    return "SO" if t.get("symbol") in liquid else None


def load_rows(paths: list[Path], spreads: dict, costs_cfg: dict) -> dict:
    """{cls: {(layer, interval): [row]}} of every candidate, re-costed, with the lever inputs (no variant applied)."""
    liquid = {u for u in spreads["underlyings"] if orb.liquid(spreads, u)}
    nifty = _nifty_5m()
    out: dict = {}
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                t = json.loads(line)
                cls = class_of(t, liquid)
                if cls is None or not t.get("horizon_complete", True):
                    continue
                key = (t["layer"], t["interval"])
                if key not in {PRIMARY[cls], *SECONDARY[cls]}:
                    continue
                got = cash_row(t) if cls == "SC" else option_row(t, spreads, costs_cfg)
                stressed = cash_row(t, 2.0) if cls == "SC" else option_row(t, spreads, costs_cfg, 2.0)
                if got is None:
                    continue
                at = datetime.fromisoformat(t["entry_at"])
                out.setdefault(cls, {}).setdefault(key, []).append({
                    **got, "net_x2": stressed["net"], "session": t["session"], "entry_at": t["entry_at"],
                    "symbol": t["symbol"], "side": t["side"], "family": t["family"], "entry": t["entry"],
                    "reason": t.get("exit_reason") or t.get("outcome"),
                    "market_trend": t.get("market_trend"), "alignment": t.get("alignment"),
                    "session_side": session_side(nifty.get(t["session"]) or [], at)})
    return out


# ── variants ─────────────────────────────────────────────────────────────────────────────────────────────────

def passes(r: dict, spec: dict) -> str | None:
    """None when the row passes the variant's filters, else the skip reason."""
    bull = r["side"] in BULL
    if spec.get("buy_only") and not bull:
        return "SELL side"
    if spec.get("floor") and r["entry"] < PREMIUM_FLOOR:
        return "premium below floor"
    if spec.get("dir") and r["session_side"] != ("UP" if bull else "DOWN"):
        return "against or no session direction"
    if spec.get("market"):
        trend = r["market_trend"]
        if trend in (None, "UNAVAILABLE") or trend == ("TREND_DOWN" if bull else "TREND_UP"):
            return "market daily trend against or unknown"
    if spec.get("aligned") and r["alignment"] != "ALIGNED":
        return "own trend not aligned"
    if spec.get("quality") and r["quality"] > QUALITY_MAX:
        return "quality score above the floor"
    return None


def apply(rows: list[dict], spec: dict, sessions: set[str]) -> tuple[list[dict], dict[str, int]]:
    kept, skipped = [], {}
    for r in rows:
        if r["session"] not in sessions:
            continue
        why = passes(r, spec)
        if why:
            skipped[why] = skipped.get(why, 0) + 1
        else:
            kept.append(r)
    cap = spec.get("quality") or spec.get("cap")
    if cap:
        by: dict[str, list[dict]] = {}
        for r in kept:
            by.setdefault(r["session"], []).append(r)
        kept = []
        for items in by.values():
            items.sort(key=lambda r: (r["entry_at"], r["quality"]))
            kept += items[:cap]
            if len(items) > cap:
                skipped["daily cap"] = skipped.get("daily cap", 0) + len(items) - cap
    kept.sort(key=lambda r: r["entry_at"])
    return kept, skipped


def describe(rows: list[dict], skipped: dict, days: list[str]) -> dict:
    s = orb.summarise(rows, skipped)
    per = {}
    for r in rows:
        per[r["session"]] = per.get(r["session"], 0) + 1
    counts = [per.get(d, 0) for d in days]
    total_days = len(counts) or 1
    s["ideas_per_day"] = {"days": len(counts), "mean": round(sum(counts) / total_days, 2),
                          "share_0": round(sum(c == 0 for c in counts) / total_days, 3),
                          "share_1": round(sum(c == 1 for c in counts) / total_days, 3),
                          "share_2": round(sum(c == 2 for c in counts) / total_days, 3),
                          "share_3plus": round(sum(c >= 3 for c in counts) / total_days, 3),
                          "max": max(counts) if counts else 0}
    if rows:
        s["max_dd"] = max_drawdown([r["net"] for r in rows])
        s["exp_x2"] = round(sum(r["net_x2"] for r in rows) / len(rows), 1)
        s["exp_r"] = round(sum(r["net_r"] for r in rows) / len(rows), 3)
    return s


def holm_with_prior(pvalues: dict[str, float | None], prior: int) -> dict[str, float | None]:
    """Holm over our p-values plus ``prior`` earlier trials whose p-values are unknown and ranked after ours."""
    known = sorted((p, k) for k, p in pvalues.items() if p is not None)
    m = len(known) + prior
    out: dict[str, float | None] = {k: None for k in pvalues}
    running = 0.0
    for i, (p, k) in enumerate(known):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = round(running, 4)
    return out


def prior_trials(ledger: Path | None) -> int:
    from replay_lab import trial_ledger
    rows = trial_ledger.read_rows(trial_ledger.STUDY_REGISTER)
    if ledger is not None:
        rows += trial_ledger.read_rows(ledger)
    return sum(1 for r in rows if r.get("family") in LEDGER_FAMILIES and r.get("ticket") != "R-113")


def split_sessions(rows: list[dict]) -> tuple[list[str], list[str]]:
    return split_for({r["session"] for r in rows})


def evaluate(data: dict, prior: int) -> dict:
    report: dict = {"prior_trials": prior, "classes": {}}
    pvals = {}
    for cls in ("SO", "NO", "SC"):
        primary = data.get(cls, {}).get(PRIMARY[cls], [])
        dev, hold = split_sessions(primary)
        entry = {"primary": "|".join(PRIMARY[cls]), "development": [dev[0], dev[-1], len(dev)] if dev else None,
                 "held_out": [hold[0], hold[-1], len(hold)] if hold else None, "layers": {}}
        for key in (PRIMARY[cls], *SECONDARY[cls]):
            rows = data.get(cls, {}).get(key, [])
            if not rows:
                continue
            kdev, _khold = split_sessions(rows)
            days = recorded_sessions_between(kdev[0], kdev[-1])
            entry["layers"]["|".join(key)] = {
                "development": [kdev[0], kdev[-1], len(kdev)],
                "variants": {n: describe(*apply(rows, spec, set(kdev)), days)
                             for n, spec in VARIANTS.items() if spec["cls"] == cls}}
        prim = entry["layers"].get("|".join(PRIMARY[cls]), {}).get("variants", {})
        for n, s in prim.items():
            if n != baseline(cls):
                pvals[n] = s.get("p_gt0")
        report["classes"][cls] = entry
    adj = holm_with_prior(pvals, prior)
    for cls, entry in report["classes"].items():
        prim = entry["layers"].get("|".join(PRIMARY[cls]), {}).get("variants", {})
        for n, p in adj.items():
            if n in prim:
                prim[n]["p_gt0_holm"] = p
        entry["selected"] = select(cls, prim)
    report["holm_m"] = len([p for p in pvals.values() if p is not None]) + prior
    return report


def select(cls: str, variants: dict) -> str | None:
    """The pre-registered selection rule (doc section 1)."""
    ok = []
    for n, s in variants.items():
        if n == baseline(cls) or s["n"] < SELECT_MIN[cls] or not s.get("ci"):
            continue
        if s["ideas_per_day"]["mean"] > MAX_IDEAS_PER_DAY:
            continue
        ok.append((s["ci"][0], s["exp_net"], n))
    return max(ok)[2] if ok else None


def holdout(data: dict, names: list[str]) -> dict:
    report: dict = {"classes": {}}
    pvals = {}
    for name in names:
        spec = VARIANTS[name]
        cls = spec["cls"]
        entry = {"variant": name, "layers": {}}
        for key in (PRIMARY[cls], *SECONDARY[cls]):
            rows = data.get(cls, {}).get(key, [])
            if not rows:
                continue
            _dev, hold = split_sessions(rows)
            if not hold:
                entry["layers"]["|".join(key)] = {"held_out": None}
                continue
            s = describe(*apply(rows, spec, set(hold)), recorded_sessions_between(hold[0], hold[-1]))
            entry["layers"]["|".join(key)] = {"held_out": [hold[0], hold[-1], len(hold)], "summary": s}
            if key == PRIMARY[cls]:
                pvals[name] = s.get("p_gt0")
        report["classes"][cls] = entry
    adj = holm_with_prior(pvals, PRIOR_HOLDOUT_TESTS)
    for cls, entry in report["classes"].items():
        prim = entry["layers"].get("|".join(PRIMARY[cls]), {}).get("summary")
        if prim is None:
            entry["qualifies"] = False
            continue
        prim["p_gt0_holm"] = adj.get(entry["variant"])
        entry["qualifies"] = bool(prim.get("ci") and prim["ci"][0] > 0 and prim["p_gt0_holm"] is not None
                                  and prim["p_gt0_holm"] < SIG)
    report["holm_m"] = len(pvals) + PRIOR_HOLDOUT_TESTS
    return report


def equity_config(config: dict) -> dict:
    """The backtest config for the R-113 cash run: the cached F&O stocks (no point-in-time Total Market file before
    Oct 2026, so the configured universe replays only 7 sessions) and the cash families only."""
    engine = dict(config.get("engine") or {})
    engine["equity"] = {**(engine.get("equity") or {}), "universe": "fo"}
    engine["families"] = list(FAMILIES["SC"])
    return {**config, "engine": engine}


def equity_trades(out: Path, workers: int) -> int:
    """The existing EQUITY layer (replay_lab.backtest.engine.run) into ``out``; no store, no checkpoint (data read-only)."""
    from replay_lab.backtest import engine, load_config
    trades = engine.run(config=equity_config(load_config()), layers=[engine.EQUITY], incremental=False,
                        workers=workers, progress=lambda m: print(m, flush=True))
    with open(out, "w", encoding="utf-8") as handle:
        for t in trades:
            handle.write(json.dumps(t, default=str) + "\n")
    return len(trades)


def ledger_rows(evaluated_at: str, config_version: str) -> list[dict]:
    """One STUDY_VARIANT row per non-baseline variant per layer it was scored on (trial_ledger.register shape)."""
    return [{"source": "STUDY", "scope": "RESEARCH", "ticket": "R-113", "study": STUDY, "family": LEDGER_FAMILY[cls],
             "layer": "|".join(key), "variant": name, "evaluated_at": evaluated_at, "config_version": config_version,
             "status": "STUDY_VARIANT", "development": None}
            for name, spec in VARIANTS.items() if name != baseline(cls := spec["cls"])
            for key in (PRIMARY[cls], *SECONDARY[cls])]


# ── markdown ─────────────────────────────────────────────────────────────────────────────────────────────────

HEADER = ("| Variant | n | Ideas/day mean (0 / 1 / 2 / 3+ days, max) | Net {unit} [session 95 %] | Hit | Cost | Cost x2 | "
          "Worst day | Max DD | p(exp>0) {p} |\n|---|---|---|---|---|---|---|---|---|---|")


def _row(name: str, s: dict, p_key: str) -> str:
    d = s["ideas_per_day"]
    days = (f"{d['mean']:.2f} ({d['share_0'] * 100:.0f} / {d['share_1'] * 100:.0f} / {d['share_2'] * 100:.0f} / "
            f"{d['share_3plus'] * 100:.0f} %, {d['max']})")
    if not s["n"]:
        return f"| {name} | 0 | {days} | - | - | - | - | - | - | - |"
    ci = f"{s['ci'][0]:,.0f} to {s['ci'][1]:,.0f}" if s.get("ci") else "n/a"
    p = "-" if s.get(p_key) is None else f"{s[p_key]:.3f}"
    return (f"| {name} | {s['n']} | {days} | {s['exp_net']:,.0f} [{ci}] | {s['hit'] * 100:.1f} % | "
            f"{s['mean_cost']:,.0f} | {s['exp_x2']:,.0f} | {s['worst_day'][1]:,.0f} ({s['worst_day'][0]}) | "
            f"{s['max_dd']:,.0f} | {p} |")


def unit(cls: str) -> str:
    return "Rs per Rs 1 lakh" if cls == "SC" else "Rs/lot"


def markdown_dev(report: dict) -> str:
    md = [f"Holm m = {report['holm_m']} (R-113 variants on the primary layers + {report['prior_trials']} earlier "
          "ledger trials of the same families)."]
    for cls, entry in report["classes"].items():
        for layer, got in entry["layers"].items():
            a, b, n = got["development"]
            p = "Holm" if layer == entry["primary"] else "(not tested)"
            md.append(f"#### {CLASS_TITLE[cls]}, {layer}{' (primary)' if layer == entry['primary'] else ''}: "
                      f"development {a}..{b} ({n} sessions with a candidate)\n\n"
                      + HEADER.format(unit=unit(cls), p=p) + "\n"
                      + "\n".join(_row(k, v, "p_gt0_holm" if layer == entry["primary"] else "p_gt0")
                                  for k, v in got["variants"].items()))
        md.append(f"Selected for {CLASS_TITLE[cls]}: **{entry['selected']}**")
    return "\n\n".join(md)


def markdown_holdout(report: dict) -> str:
    md = [f"Holm m = {report['holm_m']} (R-113 holdout tests + {PRIOR_HOLDOUT_TESTS} earlier holdout tests of the "
          "same families)."]
    for cls, entry in report["classes"].items():
        for layer, got in entry["layers"].items():
            if got.get("held_out") is None:
                md.append(f"#### HOLDOUT {CLASS_TITLE[cls]}, {layer}: no held-out sessions")
                continue
            a, b, n = got["held_out"]
            md.append(f"#### HOLDOUT {CLASS_TITLE[cls]}, {layer}: {a}..{b} ({n} sessions with a candidate)\n\n"
                      + HEADER.format(unit=unit(cls), p="Holm" if "p_gt0_holm" in got["summary"] else "")
                      + "\n" + _row(entry["variant"], got["summary"],
                                    "p_gt0_holm" if "p_gt0_holm" in got["summary"] else "p_gt0"))
        md.append(f"{CLASS_TITLE[cls]}: {entry['variant']} **{'QUALIFIES' if entry['qualifies'] else 'does not qualify'}**")
    return "\n\n".join(md)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register")
    reg.add_argument("--evaluated-at", required=True)
    reg.add_argument("--config-version", required=True)
    eq = sub.add_parser("equity")
    eq.add_argument("--out", type=Path, required=True)
    eq.add_argument("--workers", type=int, default=2)
    for name in ("evaluate", "holdout"):
        p = sub.add_parser(name)
        p.add_argument("trades", type=Path, nargs="+")
        p.add_argument("--spreads", type=Path, required=True)
        p.add_argument("--ledger", type=Path)
        p.add_argument("--json", type=Path)
        p.add_argument("--markdown", type=Path)
        if name == "holdout":
            p.add_argument("--variant", action="append", required=True)
    args = parser.parse_args()
    if args.command == "register":
        from replay_lab import trial_ledger
        added = trial_ledger.register(ledger_rows(args.evaluated_at, args.config_version))
        print(f"{added} R-113 study trials registered in {trial_ledger.STUDY_REGISTER}")
        return
    if args.command == "equity":
        n = equity_trades(args.out, args.workers)
        print(f"{n} EQUITY trades written to {args.out}")
        return
    _params, costs_cfg, config_version = study_config()
    spreads = json.loads(args.spreads.read_text(encoding="utf-8"))
    data = load_rows(args.trades, spreads, costs_cfg)
    if args.command == "evaluate":
        report = evaluate(data, prior_trials(args.ledger))
        text = markdown_dev(report)
    else:
        unknown = [v for v in args.variant if v not in VARIANTS]
        if unknown:
            raise SystemExit(f"unknown variant(s) {unknown!r}")
        report = holdout(data, args.variant)
        text = markdown_holdout(report)
    report.update(config_version=config_version, costs_version=costs_cfg["config_version"],
                  inputs=[str(p) for p in args.trades])
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
