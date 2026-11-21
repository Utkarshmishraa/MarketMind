"""T-4333 grader power test (owner 21 Nov 2026: "how do we decide 'no edge' and confirm it works as expected"): does the research library's grader SEE an edge when
there is one, and stay quiet when there is none? RESEARCH / SIMULATED. It reads the grade, it never changes it: every rule below is graded by the library's own
``research_rules.score`` (the line's blocks) and ``research_rules.tiers`` (``tier_of``, the hierarchical Benjamini-Hochberg q, the Deflated Sharpe), inside the
REAL library's own context: the stored scored lines of the night's rule library sit in the same call, so the false-discovery bar a synthetic rule faces is the
one a real rule faces. Seeded, deterministic.

    python -m backtest.research.grader_power run --root <data root> --out <result.json> [--rules 100]

NEGATIVE controls (no edge by construction, so the share graded SMALL EDGE or better is the false-positive rate; the grader's own design is q <= 0.10):
  random_entry   random entries on the REAL stored 5-minute bars of NIFTY 50 and NIFTY BANK (entry on a random bar, held 6 / 12 / 24 bars, a random side), net of the
                 library's futures round trip: the no-signal control's own construction, on real prices;
  sign_shuffle   a real scored rule line's own per-day net results with the sign of every day drawn at random: the same magnitudes, no edge.
  Each with the four neighbour readings a pre-registered rule carries (they share 80 percent of the primary's trades, as a one-setting neighbour does), and with none (the
  library's rule today).
POSITIVE controls: an edge planted into trades whose noise is the real kind (a Student-t with 4 degrees of freedom): +0.03 / 0.05 / 0.10 / 0.15 / 0.20 / 0.30 percent net
  a trade, 300 / 1000 / 3000 trades over the real development session calendar, per-trade noise 0.7 percent (an index 5-minute rule) and 1.5 percent (a stock rule);
  the detection rate is the share graded SMALL EDGE or better. The minimum detectable edge is the smallest planted edge detected at 80 percent power.
Every rule also records WHICH check stopped it (n, mean, t, both halves, neighbours, q), so "no edge" can be read as "cannot see it" where that is the case.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from backtest import research_rules as rr
from backtest.quant.rng import keyed_seed

LABEL = "RESEARCH · SIMULATED · NOT CERTIFIED · a test of the grader, never a result about a strategy"
SEED = 20261121
COST_PCT = 0.0202                    # one futures round trip, the library's own figure for an index rule (research_rules.cost_pct)
EDGES = (0.03, 0.05, 0.10, 0.15, 0.20, 0.30)
SIZES = (300, 1000, 3000)
SIGMAS = (0.7, 1.5)
NEIGHBOUR_SHARE = 0.8                # a one-setting neighbour keeps this share of the primary's trades
N_NEIGHBOURS = 4
DF = 4                               # Student-t degrees of freedom of a trade's noise (fat tails, as real net %)
BATCH = 20                           # synthetic rules graded in one library call
GOOD = (rr.SMALL_EDGE, rr.PROVEN)
READINGS = tuple(f"near_{i}" for i in range(N_NEIGHBOURS))


def trade(day: str, net: float) -> dict:
    return {"signal_day": day, "net_pct": float(net), "gross_pct": float(net) + COST_PCT, "cost_pct": COST_PCT, "traded_cost_pct": COST_PCT, "outcome": "HORIZON"}


def noise(rng: np.random.Generator, n: int, sd: float) -> np.ndarray:
    """Student-t noise scaled to a standard deviation of ``sd``."""
    return rng.standard_t(DF, n) * sd / math.sqrt(DF / (DF - 2.0))


def planted_trades(rng: np.random.Generator, days: list[str], n: int, edge: float, sd: float) -> list[dict]:
    chosen = rng.choice(len(days), size=n, replace=True)
    nets = edge + noise(rng, n, sd)
    return [trade(days[i], v) for i, v in zip(sorted(chosen), nets)]


def neighbours_of(rng: np.random.Generator, base: list[dict], redraw) -> dict[str, list[dict]]:
    """``N_NEIGHBOURS`` readings that keep ``NEIGHBOUR_SHARE`` of the primary's trades and redraw the rest with ``redraw(day)`` (the same edge, fresh noise)."""
    out = {}
    for name in READINGS:
        keep = rng.random(len(base)) < NEIGHBOUR_SHARE
        out[name] = [t if k else trade(t["signal_day"], redraw(t["signal_day"])) for t, k in zip(base, keep)]
    return out


def make_result(name: str, readings: dict[str, list[dict]], half_cut: str | None) -> dict:
    """A rule result shaped as ``research_rules.run_rule`` returns it, scored by the library's own ``score`` (primary + neighbours, one line)."""
    lines = {"signal": {reading: rr.score(trades, half_cut, {}) for reading, trades in readings.items()}}
    return {"name": name, "development": {"lines": lines}, "universe": ["NIFTY"], "detector": "synthetic", "costs": "futures", "forward": None}


def grade(context: list[dict], synthetic: list[dict], library_tries: int) -> dict[str, dict]:
    """{name: tier row} of the synthetic rules graded together with the real context (deep copies: the stored results are never touched)."""
    results = [copy.deepcopy(r) for r in context] + synthetic
    rr.tiers(results, library_tries)
    return {r["name"]: r["tiers"]["signal"] for r in synthetic if "signal" in r.get("tiers", {})}


def limiting(row: dict) -> list[str]:
    """The checks a SMALL EDGE line missed (its own reasons), in the library's words."""
    return list(row.get("reasons") or [])


def run_batches(context, items: list[tuple[str, dict]], library_tries: int) -> list[dict]:
    """``items``: (name, readings) pairs; returns one outcome row per rule: {name, tier, reasons, t, mean, n}."""
    out = []
    for i in range(0, len(items), BATCH):
        chunk = items[i:i + BATCH]
        synth = [make_result(name, spec["readings"], spec["half_cut"]) for name, spec in chunk]
        got = grade(context, synth, library_tries)
        for name, spec in chunk:
            row = got.get(name)
            a = (row or {}).get("primary") or {}
            out.append({"name": name, "tier": (row or {}).get("tier"), "reasons": limiting(row or {}), "t": a.get("t"), "mean": a.get("mean"), "n": a.get("n"),
                        "neighbours": (row or {}).get("neighbours_positive"), "q": (row or {}).get("bh_q")})
    return out


# ── the controls ────────────────────────────────────────────────────────────────────────────────────────────────────

def positive_specs(rng_seed: int, days: list[str], half_cut: str, rules: int, with_neighbours: bool) -> list[tuple[str, dict, dict]]:
    """(name, spec, meta) for every cell of the power grid, ``rules`` rules each."""
    out = []
    for edge in EDGES:
        for n in SIZES:
            for sd in SIGMAS:
                for k in range(rules):
                    key = f"plant|{edge}|{n}|{sd}|{int(with_neighbours)}|{k}"
                    rng = np.random.default_rng(keyed_seed(rng_seed, key))
                    base = planted_trades(rng, days, n, edge, sd)
                    readings = {rr.PRIMARY: base}
                    if with_neighbours:
                        readings.update(neighbours_of(rng, base, lambda d, r=rng, e=edge, s=sd: float(e + noise(r, 1, s)[0])))
                    out.append((key, {"readings": readings, "half_cut": half_cut}, {"edge": edge, "n": n, "sd": sd, "neighbours": with_neighbours}))
    return out


def shuffle_specs(rng_seed: int, series: dict[str, dict[str, float]], half_cut: str, rules: int, with_neighbours: bool) -> list[tuple[str, dict, dict]]:
    """Sign-shuffled copies of the real scored lines' own per-day results (lines with at least 100 days), ``rules`` of them, drawn with replacement."""
    keys = sorted(k for k, v in series.items() if len(v) >= 100)
    out = []
    for k in range(rules):
        key = f"shuffle|{int(with_neighbours)}|{k}"
        rng = np.random.default_rng(keyed_seed(rng_seed, key))
        src = keys[int(rng.integers(len(keys)))]
        days = sorted(series[src])
        mags = np.array([abs(series[src][d]) for d in days])
        signs = rng.choice([-1.0, 1.0], len(days))
        base = [trade(d, m * s) for d, m, s in zip(days, mags, signs)]
        readings = {rr.PRIMARY: base}
        if with_neighbours:
            readings.update(neighbours_of(rng, base, lambda d, r=rng, m={d: x for d, x in zip(days, mags)}: float(m[d] * r.choice([-1.0, 1.0]))))
        out.append((key, {"readings": readings, "half_cut": half_cut}, {"source": src, "neighbours": with_neighbours}))
    return out


def random_entry_specs(rng_seed: int, bars_by_index: dict[str, list], half_cut: str, rules: int, with_neighbours: bool) -> list[tuple[str, dict, dict]]:
    """Random entries on real 5-minute bars: a random bar, a random side, held 6 / 12 / 24 bars inside the session, net of one futures round trip."""
    names = sorted(bars_by_index)
    out = []
    for k in range(rules):
        key = f"random|{int(with_neighbours)}|{k}"
        rng = np.random.default_rng(keyed_seed(rng_seed, key))
        name = names[int(rng.integers(len(names)))]
        bars = bars_by_index[name]
        hold = int(rng.choice([6, 12, 24]))
        n = int(rng.choice(SIZES))

        def draw(r=rng, b=bars, h=hold) -> dict:
            while True:
                i = int(r.integers(len(b) - h))
                if b[i].session == b[i + h].session:
                    side = 1.0 if r.random() < 0.5 else -1.0
                    return trade(b[i].session.isoformat(), side * (b[i + h].close / b[i].close - 1.0) * 100.0 - COST_PCT)
        base = sorted((draw() for _ in range(n)), key=lambda t: t["signal_day"])
        readings = {rr.PRIMARY: base}
        if with_neighbours:
            for nb in READINGS:
                keep = rng.random(len(base)) < NEIGHBOUR_SHARE
                readings[nb] = [t if kp else draw() for t, kp in zip(base, keep)]
        out.append((key, {"readings": readings, "half_cut": half_cut}, {"index": name, "hold_bars": hold, "n": n, "neighbours": with_neighbours}))
    return out


# ── the read-outs ───────────────────────────────────────────────────────────────────────────────────────────────────

def rate(rows: list[dict]) -> dict:
    n = len(rows)
    good = sum(1 for r in rows if r["tier"] in GOOD)
    return {"rules": n, "small_edge_or_better": good, "rate": (good / n) if n else None,
            "why_not": dict(Counter(reason for r in rows if r["tier"] not in GOOD for reason in (r["reasons"] or ["(no reason recorded)"])).most_common(8))}


def power_table(rows: list[dict], metas: dict[str, dict]) -> list[dict]:
    cells: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        m = metas[r["name"]]
        cells[(m["edge"], m["n"], m["sd"], m["neighbours"])].append(r)
    return [{"edge_pct": e, "trades": n, "noise_pct": sd, "neighbours": nb, **rate(v), "mean_t": (float(np.mean([x["t"] for x in v if x["t"] is not None])) if any(x["t"] is not None for x in v) else None)}
            for (e, n, sd, nb), v in sorted(cells.items())]


def minimum_detectable(table: list[dict], power: float = 0.80) -> list[dict]:
    """Per (trades, noise, neighbours): the smallest planted edge detected at ``power`` (None: none of the grid)."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in table:
        groups[(r["trades"], r["noise_pct"], r["neighbours"])].append(r)
    out = []
    for (n, sd, nb), v in sorted(groups.items()):
        hit = [r["edge_pct"] for r in sorted(v, key=lambda r: r["edge_pct"]) if (r["rate"] or 0) >= power]
        out.append({"trades": n, "noise_pct": sd, "neighbours": nb, "minimum_edge_pct": (min(hit) if hit else None), "power": power,
                    "grid_max_rate": max((r["rate"] or 0) for r in v)})
    return out


def real_context(root: Path) -> tuple[list[dict], int, list[str], str, dict[str, dict[str, float]]]:
    """(the stored scored rule results, the library's try count, the development sessions, the library's half cut, {rule|line: per-day net})."""
    from backtest.research.works_list import read_json
    lp = Path(root) / "backtest" / "research_rules"
    body = read_json(lp / "latest.json")   # plain on the live volume, gzip in a backup copy
    context = [r for r in body["rules"] if (r.get("development") or {}).get("lines") and not str(r.get("name", "")).startswith(rr.CONTROL_PREFIX)]
    days: set[str] = set()
    series: dict[str, dict[str, float]] = {}
    for f in sorted((lp / "dev").glob("*.json*")):
        try:
            d = read_json(Path(str(f)[:-3]) if f.suffix == ".gz" else f)
        except (OSError, ValueError):
            continue
        for key, vals in (d.get("series") or {}).items():
            if key.endswith("\tprimary") and vals:
                series[f"{f.name.split('.')[0]}|{key.split(chr(9))[0]}"] = vals
                days.update(vals)
    sessions = sorted(days)
    half_cut = sessions[len(sessions) // 2]
    return context, int(body.get("tries_counted") or 0), sessions, half_cut, series


def run(root: Path, rules: int = 100, negatives: int = 200, log=print) -> dict:
    from backtest.core import load_config
    from backtest.core.data import Cache
    root = Path(root)
    context, tries, days, half_cut, series = real_context(root)
    log(f"context: {len(context)} real rules, {tries} tries counted, {len(days)} development sessions, half cut {half_cut}")
    cache = Cache(root, load_config())
    bars = {name: [b for b in cache.bars("5minute", name) if days[0] <= b.session.isoformat() <= days[-1]] for name in ("NIFTY 50", "NIFTY BANK")}
    out: dict = {"label": LABEL, "seed": SEED, "context": {"real_rules": len(context), "library_tries": tries, "sessions": len(days), "half_cut": half_cut,
                                                          "cost_pct": COST_PCT, "noise_df": DF, "neighbour_share": NEIGHBOUR_SHARE}}
    negative = {}
    for nb in (True, False):
        for label, specs in (("random_entry", random_entry_specs(SEED, bars, half_cut, negatives, nb)), ("sign_shuffle", shuffle_specs(SEED, series, half_cut, negatives, nb))):
            rows = run_batches(context, [(n, s) for n, s, _ in specs], tries)
            negative[f"{label}|neighbours={nb}"] = rate(rows)
            log(f"negative {label} neighbours={nb}: {negative[f'{label}|neighbours={nb}']['small_edge_or_better']} of {len(rows)} graded SMALL EDGE or better")
    out["negative"] = negative
    power = []
    for nb in (True, False):
        specs = positive_specs(SEED, days, half_cut, rules, nb)
        rows = run_batches(context, [(n, s) for n, s, _ in specs], tries)
        power += power_table(rows, {n: m for n, _, m in specs})
        log(f"positive neighbours={nb}: {len(rows)} rules graded")
    out["power"] = power
    out["minimum_detectable_edge"] = minimum_detectable(power)
    return out


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--rules", type=int, default=100, help="rules per cell of the power grid")
    r.add_argument("--negatives", type=int, default=200, help="rules per negative control")
    a = ap.parse_args(argv)
    body = run(a.root, a.rules, a.negatives)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(body, indent=1, allow_nan=False, default=lambda o: o.item() if hasattr(o, "item") else str(o)), encoding="utf-8")
    print(json.dumps({"negative": {k: (v["small_edge_or_better"], v["rules"]) for k, v in body["negative"].items()}, "minimum_detectable_edge": body["minimum_detectable_edge"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
