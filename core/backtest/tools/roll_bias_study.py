"""T-3411 part 2 (15 Nov 2026): the ROLL BIAS of Kite's continuous futures day series, measured against NSE's own dated contracts.

RESEARCH ONLY, paper, not advice. Reads a COPIED data root read only (``--root``: ``backtest/futures_continuous``, ``backtest/day`` and the
F&O end-of-day store ``fo_eod/fo_eod.sqlite3``, T-3449) and writes one JSON body to ``--out``. Development sessions only: the store is read
before the research holdout start (cut in its query) and every session from the embargo on is dropped (``index_study_common.research_split``).

Per session the CONTRACT KITE HELD is the dated NSE contract (``fo_bhavcopy.Store.future_bars``) matched by the one reader's rule
(``backtest.core.continuous.held_contracts``: nearest NSE close at Kite's own adjustment factor, within its MATCH_PCT). A ROLL is a session whose held contract differs
from the previous session's. The TRUE return of a session is the held contract's own close-to-close move (its bar on the session before);
on a non-roll session that is Kite's return. Per roll:

* ``bias_pct``: Kite's step against the true return of the roll session, (1 + kite) / (1 + true) - 1, which is the calendar spread the
  stitch adds (new contract over expiring one, at the session before).
* ``reader_residual_pct``: what the one adjusted reader (``Cache.continuous_futures``, ratio back-adjustment, T-3423 / T-3429; with
  these contracts passed its rolls are measured on them, so this checks the wiring; ``--spot-only`` reads it without them: the
  spot-referenced method's error) leaves of it: its compounded move over the ``WINDOW`` sessions each side of the roll against the true compounded move. 0 means
  the reader removed exactly the stitch; a residual is the day's basis change the cash reference also removes, or a roll day it put on a
  neighbouring session.

The summary gives per underlying and per group (index / stock) the count, median, mean and sum of both, over the development span.
HEURISTIC (UNCALIBRATED, not a market rule): WINDOW (and the reader's MATCH_PCT).

    python -m backtest.tools.roll_bias_study --root <copied data root> --out roll_bias.json [--names NIFTY BANKNIFTY]
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

WINDOW = 3           # sessions each side of a roll over which the reader's compounded move is compared with the true one
LABEL = ("RESEARCH ONLY, paper, not advice. KITE_CONTINUOUS day closes against NSE F&O bhavcopy closes of the dated contracts (fo_eod store); "
         "development sessions only, research holdout not read")


def rolls(kite, held: dict, dated: dict, adjusted=None, actions=frozenset()) -> list[dict]:
    """One row per roll of the matched span: {day, old_expiry, new_expiry, kite_step_pct, true_pct, bias_pct, reader_residual_pct}."""
    from backtest.core.continuous import contract_returns
    truth = contract_returns(kite, held, dated, actions)
    adj = {b.session: float(b.close) for b in (adjusted or [])}
    sessions = [b.session for b in kite]
    close = {b.session: float(b.close) for b in kite}
    out = []
    for i in range(1, len(sessions)):
        p, d = sessions[i - 1], sessions[i]
        if p not in held or d not in held or held[p][0] == held[d][0] or d not in truth:
            continue
        kite_step = close[d] / close[p] - 1
        row = {"day": d.isoformat(), "old_expiry": held[p][0].isoformat(), "new_expiry": held[d][0].isoformat(),
               "kite_step_pct": _r(kite_step * 100), "true_pct": _r(truth[d] * 100),
               "bias_pct": _r(((1 + kite_step) / (1 + truth[d]) - 1) * 100), "reader_residual_pct": None}
        lo, hi = max(0, i - WINDOW), min(len(sessions) - 1, i + WINDOW)
        span = sessions[lo: hi + 1]
        steps = list(zip(span, span[1:]))
        if adj and all(a in adj and b in adj for a, b in steps) and all(b in truth for _, b in steps):
            reader = adj[span[-1]] / adj[span[0]]
            true = 1.0
            for _, b in steps:
                true *= 1 + truth[b]
            row["reader_residual_pct"] = _r((reader / true - 1) * 100)
        out.append(row)
    return out


def summary(values: list[float]) -> dict:
    v = sorted(x for x in values if x is not None)
    if not v:
        return {"n": 0}
    n = len(v)
    med = v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2
    return {"n": n, "median_pct": _r(med), "mean_pct": _r(sum(v) / n), "sum_pct": _r(sum(v), 2),
            "mean_abs_pct": _r(sum(abs(x) for x in v) / n)}


def _r(x, d: int = 4):
    return None if x is None else round(float(x), d)


def study(cache, store, names: list[str] | None = None, spot_only: bool = False) -> dict:
    """The whole read on ``cache`` (a backtest.core.data.Cache on a copied root) and ``store`` (an fo_bhavcopy.Store). The reader's
    adjusted series is read with the store's contracts (``spot_only``: without them, the spot-referenced method's residual)."""
    from backtest.core import nse_adjustments
    from backtest.core.continuous import held_contracts
    from backtest.tools.index_study_common import research_split
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    calendar = [b.session.isoformat() for b in cache.daily(INDEX_SPOT_NAMES["NIFTY"])]
    split = research_split(calendar)
    dev = set(split["development"])
    record = nse_adjustments.load()
    stored = sorted(p.name for p in (cache.own / "futures_continuous").iterdir() if p.is_dir())
    rows, groups = [], {"index": {"bias": [], "residual": []}, "stock": {"bias": [], "residual": []}}
    for name in names or stored:
        every = store.future_bars(name, split["holdout_from"])
        dated = {e: {d: b for d, b in bars.items() if d.isoformat() in dev} for e, bars in every.items()}
        kite = [b for b in cache.continuous_futures(name, adjusted=False)["bars"] if b.session.isoformat() in dev]
        adjusted = [b for b in cache.continuous_futures(name, dated=None if spot_only else every)["bars"] if b.session.isoformat() in dev]
        group = "index" if name in INDEX_SPOT_NAMES else "stock"
        if not kite or not dated:
            rows.append({"underlying": name, "group": group, "rolls": [], "why": "no Kite bars or no NSE contract in the development span"})
            continue
        held = held_contracts(kite, dated)   # the reader's own match (backtest.core.continuous)
        actions = {date.fromisoformat(r["day"]) for r in (record.get("days") or {}).get(name, []) if r.get("day")}
        found = rolls(kite, held, dated, adjusted, actions)
        groups[group]["bias"] += [r["bias_pct"] for r in found]
        groups[group]["residual"] += [r["reader_residual_pct"] for r in found]
        offs = sorted(abs(v[2]) for v in held.values())
        rows.append({"underlying": name, "group": group, "sessions": len(kite), "matched": len(held),
                     "scale_breaks": sum(1 for v in held.values() if v[3]),
                     "median_abs_close_diff_pct": _r(offs[len(offs) // 2]) if offs else None,
                     "span": [kite[0].session.isoformat(), kite[-1].session.isoformat()],
                     "bias": summary([r["bias_pct"] for r in found]),
                     "reader_residual": summary([r["reader_residual_pct"] for r in found]), "rolls": found})
    return {"label": LABEL, "development": [min(dev), max(dev)] if dev else None, "holdout_from": split["holdout_from"],
            "heuristics": {"window": WINDOW, "status": "UNCALIBRATED"},
            "groups": {g: {"bias": summary(v["bias"]), "reader_residual": summary(v["residual"])} for g, v in groups.items()},
            "underlyings": rows}


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; study() carries the logic
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", required=True, type=Path, help="a COPIED data root (read only)")
    ap.add_argument("--store", type=Path, default=None, help="the fo_eod store (default <root>/fo_eod/fo_eod.sqlite3)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--names", nargs="*")
    ap.add_argument("--spot-only", action="store_true", help="the reader without NSE's contracts (the spot-referenced residual)")
    args = ap.parse_args(argv)
    from backtest.core import load_config
    from backtest.core.data import Cache
    from backtest.tools.fo_bhavcopy import Store
    body = study(Cache(args.root, load_config()), Store(args.store or args.root / "fo_eod" / "fo_eod.sqlite3"), args.names,
                 args.spot_only)
    args.out.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    for g, s in body["groups"].items():
        print(f"{g}: bias {s['bias']} | reader residual {s['reader_residual']}", flush=True)
    for r in body["underlyings"]:
        if r["group"] == "index":
            print(f"{r['underlying']}: bias {r.get('bias')} | residual {r.get('reader_residual')}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
