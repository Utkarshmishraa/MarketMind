"""NIFTY-only option idea study at measured costs (R-112, owner request 26 Oct 2026; REPLAY ONLY, report only: nothing
here changes a live rule, idea or database; Kite is never contacted). Stock options stay off.

Pre-registration, levers and the decision rule: docs/research/2026-10-26-nifty-option-study.md (committed before any
variant was scored). Reuses R-111's one exit policy, measured slippage and confirmation entry
(replay_lab/tools/option_rebuild_study.py); adds the time-of-day window (W), at most one open NIFTY idea (O1) and the
expiry-day split (E). Every threshold is UNCALIBRATED ("to calibrate").

    # 1. candidates (target_exit_study extract --symbols NIFTY / BANKNIFTY FINNIFTY), spreads (option_rebuild_study)
    # 2. every variant on the development sessions
    python -m replay_lab.tools.nifty_option_study evaluate cand_real.jsonl.gz cand_model.jsonl.gz \\
        --secondary sec_real.jsonl.gz sec_model.jsonl.gz --spreads spreads.json --json dev.json --markdown dev.md
    # 3. ONCE, the single selected variant on the held-out sessions
    python -m replay_lab.tools.nifty_option_study holdout cand_real.jsonl.gz cand_model.jsonl.gz \\
        --secondary sec_real.jsonl.gz sec_model.jsonl.gz --spreads spreads.json --variant "N.." --json holdout.json
"""
from __future__ import annotations

import argparse
import functools
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

from replay_lab.tools import option_rebuild_study as orb
from replay_lab.tools import study_common
from replay_lab.tools.target_exit_study import iter_candidates, run_lifecycle, scan, split_for, study_config

# Pre-registered thresholds (26 Oct 2026, all "to calibrate")
WINDOW_FROM = "FO.open+15m"         # no entry in the first 15 minutes of the F&O session (09:30 on a normal day)
WINDOW_BEFORE = "FO.open+315m"      # entry strictly before 14:30 when the F&O open is 09:15 (schedule anchors, T-492)
MAX_OPEN = 1                        # O1: at most one NIFTY idea open at a time
SELECT_MIN_TRADES = 100
SELECT_FALLBACK_MIN = 30
PRIMARY_REAL_MIN = 100

G15 = {"rr": 1.5}
W, O1 = {"window": True}, {"one_open": MAX_OPEN}
VARIANTS: dict[str, dict] = {
    "N0 live NIFTY rules": {"manage": "live"},
    "N1 T1 1.0R / stop / 15:15": {"rr": 1.0},
    "N2 T1 1.5R / stop / 15:15": dict(G15),
    "N3 N2 + 5m confirmation": {**G15, "confirm": 5},
    "N4 N2 + 15m confirmation": {**G15, "confirm": 15},
    "N5 N2 + one open": {**G15, **O1},
    "N6 N2 + 09:30-14:30 window": {**G15, **W},
    "N7 N2 + one open + window": {**G15, **O1, **W},
    "N8 live exits + one open + window": {"manage": "live", **O1, **W},
    "N9 N7 non-expiry days": {**G15, **O1, **W, "skip_expiry": True},
}


@functools.lru_cache(maxsize=1)
def _model() -> dict:
    from replay_lab.backtest import load_config
    return (load_config().get("engine") or {}).get("modelled") or {}


@functools.lru_cache(maxsize=None)
def expiry_day(underlying: str, session: date) -> bool:
    """The session is a weekly expiry date of ``underlying`` (replay_lab.backtest.engine.modelled_expiries: the one
    expiry calendar of the replay, used for both layers)."""
    from replay_lab.backtest.engine import modelled_expiries
    got = modelled_expiries(underlying, session, _model())
    return bool(got) and got[0] == session


def in_window(session: date, entry_at: datetime) -> bool:
    import market_schedule
    start, before = (market_schedule.resolve_time(v, session) for v in (WINDOW_FROM, WINDOW_BEFORE))
    if start is None or before is None:
        return False                                                   # no schedule era: fail closed
    return datetime.combine(session, start, entry_at.tzinfo) <= entry_at < datetime.combine(session, before,
                                                                                            entry_at.tzinfo)


def live_exit_at(c, params: dict) -> datetime:
    """When the live lifecycle closes the trade (the closing event), else the end of the last window bar."""
    _price, reason, events = run_lifecycle(c, c.stop, list(c.targets), params)
    if reason == "SESSION_EXIT" or not events:
        return c.premium[-1].ts + timedelta(minutes=1)
    return events[-1].at


def variant_trade(c, spec: dict, params: dict, costs_cfg: dict, spreads: dict, is_expiry=None):
    """Trade row (R-111's row plus exit time and the expiry flag) or a skip reason."""
    got = orb.variant_trade(c, spec, params, costs_cfg, spreads)
    if isinstance(got, str):
        return got
    if spec.get("manage") == "live":
        got["exit_at"] = live_exit_at(c, params).isoformat()
    if spec.get("window") and not in_window(c.session, datetime.fromisoformat(got["entry_at"])):
        return "outside the entry window"
    expiry = (is_expiry or expiry_day)(c.contract.underlying, c.session)
    if spec.get("skip_expiry") and expiry:
        return "expiry day"
    return {**got, "expiry_day": expiry, "underlying": c.contract.underlying}


def one_open(rows: list[dict], max_open: int) -> tuple[list[dict], dict[str, int]]:
    """At most ``max_open`` ideas of the same underlying open at once (entry to its own exit); later ones skipped."""
    kept, skipped = [], 0
    by: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        by.setdefault((r["session"], r.get("underlying", "")), []).append(r)
    for items in by.values():
        open_: list[dict] = []
        for r in sorted(items, key=lambda r: r["entry_at"]):
            at = datetime.fromisoformat(r["entry_at"])
            open_ = [o for o in open_ if datetime.fromisoformat(o["exit_at"]) > at]
            if len(open_) >= max_open:
                skipped += 1
                continue
            open_.append(r)
            kept.append(r)
    return kept, ({"one open at a time": skipped} if skipped else {})


def score(path: Path, names: list[str], sessions: set[str], spreads: dict, params: dict, costs_cfg: dict) -> dict:
    rows = {n: [] for n in names}
    skipped: dict[str, dict[str, int]] = {n: {} for n in names}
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
        if VARIANTS[n].get("one_open"):
            kept, extra = one_open(kept, VARIANTS[n]["one_open"])
            for k, v in extra.items():
                skipped[n][k] = skipped[n].get(k, 0) + v
        out[n] = (kept, skipped[n])
    return out


def describe(rows: list[dict], skipped: dict[str, int]) -> dict:
    """orb.summarise plus the descriptive expiry-day / non-expiry-day split (not tested)."""
    s = orb.summarise(rows, skipped)
    s["expiry_split"] = {label: orb.summarise([r for r in rows if r["expiry_day"] is flag], {})
                         for label, flag in (("expiry", True), ("non_expiry", False))}
    return s


def evaluate_layer(path: Path, spreads: dict, params: dict, costs_cfg: dict) -> dict:
    info = scan(path)
    dev, hold = split_for(info["sessions"])
    names = list(VARIANTS)
    scored = score(path, names, set(dev), spreads, params, costs_cfg)
    result = {"layer": info["layer"], "symbols": info["symbols"], "development": [dev[0], dev[-1], len(dev)],
              "held_out_sessions": len(hold), "variants": {n: describe(*scored[n]) for n in names}}
    adj = study_common.holm({n: result["variants"][n].get("p_gt0") for n in names})
    for n, p in adj.items():
        result["variants"][n]["p_gt0_holm"] = p
    return result


def select(layers: dict) -> str | None:
    """The pre-registered selection rule (doc section 1)."""
    model, real = layers.get("MODELLED"), layers.get("REAL_OPTION")
    if model is None:
        return None
    base = next(iter(VARIANTS))
    b0_real = real["variants"][base].get("exp_net") if real else None

    def pick(min_n: int) -> str | None:
        ok = []
        for n, s in model["variants"].items():
            if s["n"] < min_n:
                continue
            r = real["variants"][n].get("exp_net") if real else None
            if b0_real is not None and (r is None or r < b0_real):
                continue
            ok.append((s["exp_net"], r if r is not None else -math.inf, n))
        return max(ok)[2] if ok else None
    return pick(SELECT_MIN_TRADES) or pick(SELECT_FALLBACK_MIN)


def _row(name: str, s: dict, p_key: str = "p_gt0_holm") -> str:
    if not s["n"]:
        return f"| {name} | 0 | - | - | - | - | - | - | - |"
    ci = f"{s['ci'][0]:,.0f} to {s['ci'][1]:,.0f}" if s.get("ci") else "n/a"
    p = "-" if s.get(p_key) is None else f"{s[p_key]:.3f}"
    split = s.get("expiry_split") or {}

    def part(k: str) -> str:
        x = split.get(k) or {}
        return f"{x['exp_net']:,.0f} ({x['n']})" if x.get("n") else "- (0)"
    return (f"| {name} | {s['n']} | {s['exp_net']:,.0f} [{ci}] | {s['hit'] * 100:.1f} % | {s['mean_cost']:,.0f} | "
            f"{s['worst_day'][1]:,.0f} ({s['worst_day'][0]}) | {p} | {part('expiry')} | {part('non_expiry')} |")


HEADER = ("| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) {p} | Expiry day Rs (n) | "
          "Other days Rs (n) |\n|---|---|---|---|---|---|---|---|---|")


def markdown(result: dict, title: str) -> str:
    a, b, n = result["development"]
    lines = [f"### {title} {result['layer']}: development {a}..{b} ({n} sessions; {result['held_out_sessions']} held "
             f"out, not run)", "", HEADER.format(p="Holm")]
    lines += [_row(k, v) for k, v in result["variants"].items()]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("evaluate", "holdout"):
        p = sub.add_parser(name)
        p.add_argument("candidates", type=Path, nargs="+")
        p.add_argument("--secondary", type=Path, nargs="*", default=[])
        p.add_argument("--spreads", type=Path, required=True)
        p.add_argument("--json", type=Path)
        p.add_argument("--markdown", type=Path)
        if name == "holdout":
            p.add_argument("--variant", required=True)
    args = parser.parse_args()
    params, costs_cfg, config_version = study_config()
    spreads = json.loads(args.spreads.read_text(encoding="utf-8"))
    report: dict = {"config_version": config_version, "costs_version": costs_cfg["config_version"], "primary": {},
                    "secondary": {}}
    md = []
    groups = (("primary", "NIFTY", args.candidates), ("secondary", "BANKNIFTY / FINNIFTY (secondary)", args.secondary))
    if args.command == "evaluate":
        for group, title, paths in groups:
            for path in paths:
                result = evaluate_layer(path, spreads, params, costs_cfg)
                report[group][result["layer"]] = result
                md.append(markdown(result, title))
        report["selected"] = select(report["primary"])
        md.append(f"Selected by the pre-registered rule: **{report['selected']}**")
    else:
        if args.variant not in VARIANTS:
            raise SystemExit(f"unknown variant {args.variant!r}")
        for group, title, paths in groups:
            for path in paths:
                info = scan(path)
                _dev, hold = split_for(info["sessions"])
                if not hold:
                    report[group][info["layer"]] = {"held_out": None}
                    md.append(f"### HOLDOUT {title} {info['layer']}: no held-out sessions")
                    continue
                kept, skipped = score(path, [args.variant], set(hold), spreads, params, costs_cfg)[args.variant]
                s = describe(kept, skipped)
                report[group][info["layer"]] = {"held_out": [hold[0], hold[-1], len(hold)], args.variant: s}
                md.append(f"### HOLDOUT {title} {info['layer']} {hold[0]}..{hold[-1]} ({len(hold)} sessions)\n\n"
                          + HEADER.format(p="") + "\n" + _row(args.variant, s, "p_gt0"))
    text = "\n\n".join(md)
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
