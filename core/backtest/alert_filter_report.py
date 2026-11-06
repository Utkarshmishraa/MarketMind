"""T-3103: the alert filter lab's tables. Pure: rows in, numbers out, no file and no clock, so the Backtest page and the
command line tool show the same figures. RESEARCH ONLY.

A row is one idea: {session, side, is_index, verdict, failed, no_data, conditions, <outcome key>: {net_r, net_rs, st_r,
hits, exit_type, ...} or None}. Ideas of one day move together, so every interval resamples whole sessions, never single
ideas. The random-pick benchmark asks the question a filter must answer: does it beat picking the same number of ideas at
random from the same session and side? That removes the market's direction, which a raw mean in a rising month does not.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from statistics import mean, median

from shared.contracts.event_kinds import STOP_HIT_KINDS

DRAWS = 1000
SEED = 20261106


def session_ci(rows: list[dict], key: str, draws: int = DRAWS, seed: int = SEED) -> tuple[float, float] | None:
    """95 % bootstrap interval of the mean net R over whole sessions; None with fewer than two sessions."""
    by: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        if r.get(key):
            by[r["session"]].append(r[key]["net_r"])
    days = sorted(by)
    if len(days) < 2:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(draws):
        total = count = 0
        for day in rng.choices(days, k=len(days)):
            total += sum(by[day])
            count += len(by[day])
        means.append(total / count)
    means.sort()
    return round(means[int(0.025 * draws)], 3), round(means[int(0.975 * draws)], 3)


def _named(row: dict, key: str) -> dict:
    return {"idea": row.get("label") or row.get("symbol"), "session": row["session"], "net_r": row[key]["net_r"],
            "net_rs": row[key]["net_rs"]}


def group_line(rows: list[dict], key: str) -> dict:
    """The one line per group: counts, target and stop shares, net R, rupees per lot, worst and best idea."""
    priced = [r for r in rows if r.get(key)]
    out = {"ideas": len(rows), "priced": len(priced), "sessions": len({r["session"] for r in priced})}
    if not priced:
        return out
    n = len(priced)
    results = [r[key] for r in priced]
    net = [p["net_r"] for p in results]
    day: dict[str, float] = defaultdict(float)
    for r in priced:
        day[r["session"]] += r[key]["net_r"]
    stressed = [p["st_r"] for p in results if p.get("st_r") is not None]
    stressed_rs = [p["st_rs"] for p in results if p.get("st_rs") is not None]
    worst, best = min(priced, key=lambda r: r[key]["net_r"]), max(priced, key=lambda r: r[key]["net_r"])
    ci = session_ci(priced, key)
    out.update(
        t1=sum(p["hits"] >= 1 for p in results), t2=sum(p["hits"] >= 2 for p in results),
        t3=sum(p["hits"] >= 3 for p in results),
        stopped=sum(p["hits"] == 0 and p["exit_type"] in STOP_HIT_KINDS for p in results),
        mean_r=round(mean(net), 3), median_r=round(median(net), 3), sum_r=round(sum(net), 1), ci95=ci,
        winners=sum(v > 0 for v in net), rs_per_lot=round(mean(p["net_rs"] for p in results)),
        rs_total=round(sum(p["net_rs"] for p in results)),
        stress_r=round(mean(stressed), 3) if stressed else None,
        stress_rs_per_lot=round(mean(stressed_rs)) if stressed_rs else None,
        worst_day_r=round(min(day.values()), 1), best_day_r=round(max(day.values()), 1),
        worst=_named(worst, key), best=_named(best, key))
    out["t1_pct"] = round(out["t1"] / n * 100)
    return out


def random_pick_benchmark(picked: list[dict], pool: list[dict], key: str, draws: int = 2000, seed: int = SEED) -> dict | None:
    """The mean net R of ``picked`` against random picks of the same count from ``pool`` in the same session and side.
    share_at_least = how often random picks did as well: small means better than chance before counting trials tried."""
    picked = [r for r in picked if r.get(key)]
    if not picked:
        return None
    pools: dict[tuple, list[float]] = defaultdict(list)
    for r in pool:
        if r.get(key):
            pools[(r["session"], r["side"])].append(r[key]["net_r"])
    need = Counter((r["session"], r["side"]) for r in picked)
    rng = random.Random(seed)
    actual = mean(r[key]["net_r"] for r in picked)
    means = []
    for _ in range(draws):
        values: list[float] = []
        for cell, k in need.items():
            values += rng.sample(pools[cell], k)
        means.append(mean(values))
    return {"picked_mean_r": round(actual, 3), "random_mean_r": round(mean(means), 3),
            "share_at_least": round(sum(m >= actual for m in means) / draws, 3), "draws": draws}


def verdict_tables(rows: list[dict], key: str) -> dict:
    """Qualified, not qualified, no data and all, then each cut by direction and by index or stock."""
    groups = {"qualifies": [r for r in rows if r["verdict"] == "QUALIFIES"],
              "fails": [r for r in rows if r["verdict"] == "FAILS"],
              "no_data": [r for r in rows if r["verdict"] == "NO_DATA"], "all": rows}
    cuts = {"all": lambda r: True, "CE": lambda r: r["side"] == "CE", "PE": lambda r: r["side"] == "PE",
            "index": lambda r: r["is_index"], "stock": lambda r: not r["is_index"]}
    return {cut: {name: group_line([r for r in group if test(r)], key) for name, group in groups.items()}
            for cut, test in cuts.items()}


def condition_counts(rows: list[dict]) -> dict:
    """Per condition: pass, fail, no data; ``only_failure`` = ideas this condition alone stopped (a near miss)."""
    out: dict[str, dict] = {}
    for r in rows:
        for c in r["conditions"]:
            line = out.setdefault(c["key"], {"pass": 0, "fail": 0, "no data": 0, "only_failure": 0})
            line[c["state"]] += 1
        if len(r["failed"]) == 1 and not r["no_data"]:
            out[r["failed"][0]]["only_failure"] += 1
    return out


def _f(value, width: int, places: int = 2) -> str:
    return f"{'-':>{width}}" if value is None else f"{value:>+{width}.{places}f}"


TABLE_HEAD = (f"{'group':26}{'ideas':>6}{'priced':>7}{'ses':>4}{'T1':>5}{'T2':>5}{'T3':>5}{'stop':>5}{'win':>5}{'medR':>7}"
              f"{'meanR':>7}{'95% CI (sessions)':>19}{'sumR':>8}{'Rs/lot':>8}{'Rs total':>10}{'stressR':>8}")


def text_line(name: str, g: dict) -> str:
    """One aligned table line; a group with nothing priced shows its counts only."""
    if not g.get("priced"):
        return f"{name[:25]:26}{g['ideas']:>6}{0:>7}"
    ci = f"[{g['ci95'][0]:+.2f},{g['ci95'][1]:+.2f}]" if g.get("ci95") else "one session"
    return (f"{name[:25]:26}{g['ideas']:>6}{g['priced']:>7}{g['sessions']:>4}{g['t1']:>5}{g['t2']:>5}{g['t3']:>5}"
            f"{g['stopped']:>5}{g['winners']:>5}{_f(g['median_r'], 7)}{_f(g['mean_r'], 7, 3)}{ci:>19}{_f(g['sum_r'], 8, 1)}"
            f"{g['rs_per_lot']:>+8d}{g['rs_total']:>+10d}{_f(g['stress_r'], 8, 3)}")


def text_tables(tables: dict, title: str) -> list[str]:
    lines = [title, TABLE_HEAD]
    for cut, groups in tables.items():
        for name, g in groups.items():
            lines.append(text_line(f"{cut}: {name}", g))
    return lines
