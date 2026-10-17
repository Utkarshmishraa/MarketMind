"""T-928: what the 15-minute OPENING-phase block costs or saves (REPLAY / REPORT ONLY: nothing here changes a live rule,
idea, database or service, and nothing calls Kite).

The legacy NIFTY RiskEngine (orchestrator/risk.py) hard-blocks new entries in the OPENING phase of orchestrator/session.py
(OPENING_SESSION_NO_TRADE), whose length is risk.yaml session_rules.opening_phase_minutes (15, a house CONVENTION).
Question: do NIFTY entries in the first ``--block`` minutes after the INDEX continuous open do worse, net of costs, than
entries after it?

    python -m replay_lab.tools.opening_block_study --decisions /dev/shm/t928/orchestrator.sqlite3 --json out.json --md out.md

Two lenses, never mixed:
  LIVE      a COPY of the orchestrator database (read only): every recorded NIFTY decision inside the OPENING phase,
            whether OPENING_SESSION_NO_TRADE was its ONLY hard block (= the block alone stopped it), and how many
            decisions of the whole day passed the RiskEngine at all.
  REPLAY    the T-634 NIFTY replay frame (replay_lab.tools.user_conditions_study: recorded 5-minute NIFTY 50 bars from the
            backtest cache, the session schedule, stop 1 x ATR(14, 15m), target 1 x ATR, stop_first, exit at the plan
            exit, futures costs from config/costs.yaml, 1 lot):
            (a) every-bar baseline: a long AND a short entry at every 5-minute open, bucketed by minutes after the
                open (blocked window vs the next 15 minutes vs the rest); it needs no signal, so it shows whether the
                opening minutes are structurally worse for a fixed-ATR entry;
            (b) the pre-declared T-634 signal variants run with the block OFF (0) and ON (``--block``): the trades the
                block removes (entry inside the window) and each arm's totals (with first-of-day frequency the block
                also changes which trade is first).
Statistics: hit rate = T1 before stop with a Wilson 95 % interval; net R = (exit - entry) / risk minus costs / risk,
mean with a 95 % session bootstrap; development / held-out split from config/validation.yaml (user_conditions_study.split).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from replay_lab.tools import user_conditions_study as uc

IST = timezone(timedelta(hours=5, minutes=30))
BUCKETS = ("blocked window", "next 15 min", "rest of day")


# ── LIVE lens ───────────────────────────────────────────────────────────────────────────────────────────────

def live_lens(db: Path, block: int) -> dict:
    """Per session: decisions inside [open, open + block) and what blocked them (copy of the database, read only)."""
    from orchestrator.risk import _SOFT_CODES
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute("SELECT created_at, instrument, decision, payload_json FROM decisions ORDER BY created_at").fetchall()
    con.close()
    out: dict = {}
    for created, instrument, decision, payload in rows:
        at = datetime.fromisoformat(created).astimezone(IST)
        w = uc.index_window(at.date())
        if w is None or not (w[0] <= at < w[1]):
            continue
        p = json.loads(payload)
        reasons = set((p.get("risk") or {}).get("reasons") or [])
        hard = reasons - set(_SOFT_CODES)
        day = out.setdefault(at.date().isoformat(), {"decisions": 0, "passed_risk": 0, "by_decision": {},
                                                     "window": 0, "window_opening_block": 0, "window_sole_block": 0,
                                                     "window_other_blocks": {}})
        day["decisions"] += 1
        day["by_decision"][decision] = day["by_decision"].get(decision, 0) + 1
        if not hard:
            day["passed_risk"] += 1
        if at < w[0] + timedelta(minutes=block):
            day["window"] += 1
            if "OPENING_SESSION_NO_TRADE" in hard:
                day["window_opening_block"] += 1
                if hard == {"OPENING_SESSION_NO_TRADE"}:
                    day["window_sole_block"] += 1
            for code in hard - {"OPENING_SESSION_NO_TRADE"}:
                day["window_other_blocks"][code] = day["window_other_blocks"].get(code, 0) + 1
    return out


# ── REPLAY lens ─────────────────────────────────────────────────────────────────────────────────────────────

class _Arm:
    """Run user_conditions_study with opening_session_no_trade_minutes replaced by ``minutes`` (restored on exit)."""

    def __init__(self, minutes: int):
        self.minutes = minutes

    def __enter__(self):
        self.saved = uc.rules
        fixed = dict(self.saved(), no_trade_min=int(self.minutes))
        uc.rules = lambda: fixed
        return self

    def __exit__(self, *exc):
        uc.rules = self.saved
        return False


def _trade(fr, mk, e: int, side: str) -> dict | None:
    """One entry at the open of 5-minute bar ``e``: stop 1 x ATR15, T1 1 x ATR15, stop_first, futures costs, 1 lot."""
    from replay_lab.backtest.engine import equity_costs, mirror_bars
    day = fr.b5[e].session
    at = fr.b5[e].ts
    j = uc.last_closed15(fr, at)
    a15 = fr.ind["atr15"][j] if j >= 0 else None
    path = uc.exit_path(fr, e)
    if not a15 or not path:
        return None
    entry = path[0].open
    risk = uc.STOP_ATR * a15
    target = uc.TARGETS_ATR[0] * a15
    bars = path if side == "BUY" else mirror_bars(path, entry)
    reason, px, _ = uc.simulate(bars, entry, entry - risk, entry + target)
    real = px if side == "BUY" else 2 * entry - px
    gross = (px - entry) / risk
    cost = equity_costs(entry, real, mk.lot, side, mk.costs["futures"])["total"]
    open_at = uc.index_window(day)[0]
    return {"session": day.isoformat(), "side": side, "minute": int((at - open_at).total_seconds() // 60),
            "hit": int(reason == "target"), "stop": int(reason == "stop"),
            "gross_r": round(gross, 4), "net_r": round(gross - cost / (risk * mk.lot), 4)}


def _bucket(minute: int, block: int) -> str:
    return "blocked window" if minute < block else "next 15 min" if minute < block + 15 else "rest of day"


def stats(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    hits = sum(r["hit"] for r in rows)
    by: dict[str, list] = {}
    for r in rows:
        s = by.setdefault(r["session"], [0.0, 0])
        s[0] += r["net_r"]
        s[1] += 1
    from replay_lab.tools.target_exit_study import _bootstrap
    return {"n": n, "sessions": len(by), "hit": round(hits / n, 4), "hit_ci": uc.wilson(hits, n),
            "stop": round(sum(r["stop"] for r in rows) / n, 4),
            "gross_r": round(sum(r["gross_r"] for r in rows) / n, 4), "net_r": round(sum(r["net_r"] for r in rows) / n, 4),
            "net_ci": _bootstrap(list(by.values()), uc.BOOTSTRAP, uc.SEED)}


def replay_lens(block: int) -> dict:
    fr, mk, meta = uc.load_all()
    sessions = sorted(fr.first5)
    dev, hold = uc.split(sessions)
    part = lambda s: "held-out" if s in hold else "dev"   # noqa: E731
    # (a) every-bar baseline, block OFF so the window's bars are eligible
    base: list[dict] = []
    with _Arm(0):
        for day in sessions:
            win = uc.entry_window(day)
            for i in range(fr.first5[day], fr.last5[day] + 1):
                at = fr.b5[i].ts
                if win[0] <= at <= win[1] and at < win[2]:
                    for side in ("BUY", "SELL"):
                        t = _trade(fr, mk, i, side)
                        if t:
                            base.append(t)
    baseline = {}
    for p in ("all", "dev", "held-out"):
        for side in ("BUY", "SELL", "both"):
            for name in BUCKETS:
                rows = [r for r in base if (p == "all" or part(r["session"]) == p)
                        and (side == "both" or r["side"] == side) and _bucket(r["minute"], block) == name]
                baseline[f"{p} | {side} | {name}"] = stats(rows)
    # (b) pre-declared T-634 signal variants, block OFF vs ON
    signals = {}
    for name, spec in uc.variant_names():
        arms = {}
        for minutes in (0, block):
            with _Arm(minutes):
                if spec["cond"] == "C1":
                    trig = [(fr.c15[s], e) for s, e in uc.triggers_c1(fr, spec["k"], spec["rel"])]
                else:
                    trig = [(fr.c5[s], e) for s, e in uc.triggers_c2(fr, *spec["st"])]
                trig = uc.apply_frequency(fr, trig, spec["freq"])
                arms[minutes] = [t for t in (_trade(fr, mk, e, "BUY") for _, e in trig) if t]
        off, on = arms[0], arms[block]
        removed = [r for r in off if r["minute"] < block]
        signals[name] = {"off": stats(off), "on": stats(on), "removed": stats(removed),
                         "removed_held_out": stats([r for r in removed if part(r["session"]) == "held-out"]),
                         "kept_after_window_off": stats([r for r in off if r["minute"] >= block])}
    return {"meta": {k: v for k, v in meta.items() if k not in ("dropped", "pcr_days")},
            "split": {"dev": [min(dev), max(dev), len(dev)], "held_out": [min(hold), max(hold), len(hold)]},
            "baseline": baseline, "signals": signals}


# ── report ──────────────────────────────────────────────────────────────────────────────────────────────────

def _p(x):
    return "-" if x is None else f"{100 * x:.1f} %"


def _ci(ci, pct=True):
    if not ci:
        return "-"
    return f"{_p(ci[0])}-{_p(ci[1])}" if pct else f"{ci[0]:+.3f} to {ci[1]:+.3f}"


def _row(label: str, s: dict) -> str:
    if not s.get("n"):
        return f"| {label} | 0 | - | - | - | - |"
    return (f"| {label} | {s['n']} | {_p(s['hit'])} ({_ci(s['hit_ci'])}) | {_p(s['stop'])} | {s['net_r']:+.3f} | "
            f"{_ci(s['net_ci'], pct=False)} |")


def markdown(result: dict, block: int) -> str:
    lines = []
    live = result.get("live")
    if live:
        lines += ["### LIVE decisions (copy of the orchestrator database)\n",
                  f"| Session | Decisions | Passed RiskEngine (no hard block) | In first {block} min | "
                  "OPENING_SESSION_NO_TRADE | ... as the ONLY hard block | Other blocks in the window (top 4) |",
                  "|---|---|---|---|---|---|---|"]
        for day, d in sorted(live.items()):
            top = sorted(d["window_other_blocks"].items(), key=lambda kv: -kv[1])[:4]
            lines.append(f"| {day} | {d['decisions']} | {d['passed_risk']} | {d['window']} | {d['window_opening_block']} | "
                         f"{d['window_sole_block']} | {', '.join(f'{k} {v}' for k, v in top) or '-'} |")
        lines.append("")
    rep = result.get("replay")
    if rep:
        m = rep["meta"]
        lines += [f"### REPLAY: every-bar baseline (NIFTY 50 5-minute, {m['first']} .. {m['last']}, {m['sessions']} "
                  f"sessions; held-out {rep['split']['held_out'][0]} .. {rep['split']['held_out'][1]})\n",
                  "| Part / side / entry minutes after the open | n | T1 before stop (Wilson 95 %) | Stop first | "
                  "Net R | Net R 95 % (session bootstrap) |", "|---|---|---|---|---|---|"]
        for key, s in rep["baseline"].items():
            lines.append(_row(key, s))
        lines += ["", f"### REPLAY: T-634 signal variants, block OFF (0) vs ON ({block} min), long only\n",
                  "| Variant / arm | n | T1 before stop (Wilson 95 %) | Stop first | Net R | Net R 95 % |",
                  "|---|---|---|---|---|---|"]
        for name, v in rep["signals"].items():
            for arm in ("off", "on", "removed", "removed_held_out"):
                lines.append(_row(f"{name} / {arm}", v[arm]))
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--block", type=int, default=None, help="minutes (default: risk.yaml session_rules.opening_phase_minutes)")
    ap.add_argument("--decisions", type=Path, help="COPY of orchestrator.sqlite3 for the LIVE lens")
    ap.add_argument("--no-replay", action="store_true")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--md", type=Path)
    args = ap.parse_args()
    block = args.block
    if block is None:
        from orchestrator.session import opening_phase_minutes
        block = opening_phase_minutes()
        if block is None:
            raise SystemExit("risk.yaml session_rules.opening_phase_minutes is missing or invalid")
    result: dict = {"block_minutes": block}
    if args.decisions:
        result["live"] = live_lens(args.decisions, block)
    if not args.no_replay:
        result["replay"] = replay_lens(block)
    if args.json:
        args.json.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8", newline="\n")
    text = markdown(result, block)
    if args.md:
        args.md.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
