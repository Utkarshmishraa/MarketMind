"""T-3715 (owner's method: buy a NIFTY / BANKNIFTY CE or PE on a 5-minute signal with an entry, a stop and a target):
the metrics pack of a backtest run, per (family, side) and per option layer (REAL_OPTION and MODELLED never mixed).

REPORT ONLY: nothing here changes an entry, an exit, a cost, a gate cell or a certification; the run's own trades and
rejected candidates are read back after they are written (backtest.core.run_report calls :func:`attach`), so the pack
is not a backtest input and never moves the backtest version (run_report is cut from the fingerprint closure,
gate_store.NOT_RESULT_INPUTS).

Per (family|side, layer), stats.json ``metrics.groups``:

* ``funnel`` (whole run): signals seen = entries + exclusions; entries priced, still open, without a price; exclusions
  by reason (rejected_candidates); stock-days / sessions not tested by reason for the underlyings this family touched
  in this layer (stats.json not_evaluated).
* ``outcomes`` (development sessions only, the exit the gate judges, stats.certify_exit): net win rate, average win,
  average loss, median and mean trade, tails P5 / P1, MAE / MFE in R (P10 / P50 / P90) and holding time (P50 / P90).
* ``by`` breakdowns, each bucket with n and expectancy after costs: time of day (minutes after the open / before the
  close of the trade's segment, from shared.session, never a clock time), weekday, trading sessions to expiry
  (shared.session.trading_sessions_to_expiry), IV percentile (a recorded IV against the same underlying's earlier
  recorded IVs; modelled IV is not a recording, so 'not measured') and trend regime (the trade's regime label).
* ``permutation``: the block sign-flip test (backtest.quant.permutation) of the net result against two no-signal
  controls: not trading (0 per trade) and a no-skill entry with the same stop, target and costs (gross 0, net minus
  the costs: baseline.py's driftless random walk). SIMULATED, information only.

A group with fewer trades than validation.yaml reporting.min_n shows counts only, never a rate or a mean.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

SCHEMA = 1
OPTION_LAYERS = ("REAL_OPTION", "MODELLED")   # the owner's method buys options; the stock layer is not in the pack
SEGMENT = "FO"                                # an option trade's session clock (shared.session segment)
# time-of-day buckets: minutes after the segment's open, and the last stretch before its close (session-relative)
AFTER_OPEN_EDGES_MIN = (30, 90, 180)
BEFORE_CLOSE_MIN = 60
# trading sessions to expiry (shared.session convention: entry day not counted, expiry day counted)
DTE_BUCKETS = ((0, 0, "expiry day"), (1, 1, "1 session"), (2, 3, "2-3 sessions"), (4, 7, "4-7 sessions"),
               (8, None, "8 or more sessions"))
IV_MIN_HISTORY = 20                  # earlier recorded IVs of the same underlying before a percentile is read
IV_PERCENTILE_EDGES = (25, 50, 75)
PERMUTATION_REPS = 5000
PERMUTATION_SEED = 3715
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
NOT_MEASURED = "NOT MEASURED"
# the trade fields the pack reads (a slim copy per trade: the trades file is read back after the run)
TRADE_KEYS = ("layer", "interval", "family", "side", "symbol", "session", "entry_at", "outcome", "net_rupees",
              "gross_rupees", "cost_rupees", "horizon_complete", "expiry", "iv", "iv_source", "regime", "mae_r",
              "mfe_r", "exit_at", "first_touch_at", "exit_reason", "universe_basis")
MANAGED_KEYS = ("outcome", "net_rupees", "gross_rupees", "cost_rupees", "exit_reason")


def slim(trade: dict) -> dict:
    from backtest.outcomes import MANAGED_EXIT
    out = {k: trade[k] for k in TRADE_KEYS if k in trade}
    managed = trade.get(MANAGED_EXIT)
    if isinstance(managed, dict):
        out[MANAGED_EXIT] = {k: managed.get(k) for k in MANAGED_KEYS}
    return out


def is_option_layer(layer_key: str) -> bool:
    return str(layer_key).split("|", 1)[0] in OPTION_LAYERS


def _q(values: list[float], qs: tuple[float, ...]) -> list[float]:
    import numpy as np
    return [round(float(v), 2) for v in np.quantile(np.asarray(values, dtype=float), qs)]


def _when(value) -> datetime | None:
    if not value:
        return None
    from shared.session import IST
    at = datetime.fromisoformat(str(value).replace(" ", "T"))
    return (at if at.tzinfo else at.replace(tzinfo=IST)).astimezone(IST)


def development_sessions(stats: dict, layer: str, sessions: Iterable[str]) -> set[str]:
    """The layer's development sessions exactly as stats.build split them: inside its development span, calibration
    sessions left out (embargo and holdout lie after the span)."""
    dev = ((stats.get("layers") or {}).get(layer) or {}).get("development") or {}
    lo, hi = dev.get("from"), dev.get("to")
    if not lo or not hi:
        return set()
    calibration = set((stats.get("split") or {}).get("calibration_sessions") or [])
    return {s for s in sessions if lo <= s <= hi and s not in calibration}


# ---- buckets ----

def time_bucket(trade: dict, schedule=None) -> str:
    import shared.session as session_mod
    at = _when(trade.get("entry_at"))
    if at is None:
        return "entry time unknown"
    day = date.fromisoformat(trade["session"])
    sched = schedule or session_mod.load()
    opened, closes = sched.open_time(day, SEGMENT, any_day=True), sched.close_time(day, SEGMENT, any_day=True)
    if opened is None or closes is None:
        return "session times unknown"
    after_open = (at - sched.at(day, opened)).total_seconds() / 60.0
    before_close = (sched.at(day, closes) - at).total_seconds() / 60.0
    if before_close <= BEFORE_CLOSE_MIN:
        return f"last {BEFORE_CLOSE_MIN} min before the close"
    lo = 0
    for edge in AFTER_OPEN_EDGES_MIN:
        if after_open < edge:
            return f"{lo}-{edge} min after the open"
        lo = edge
    return f"{lo} min after the open to {BEFORE_CLOSE_MIN} min before the close"


def weekday_bucket(trade: dict) -> str:
    return WEEKDAYS[date.fromisoformat(trade["session"]).weekday()]


def dte_bucket(trade: dict, schedule=None) -> str:
    import shared.session as session_mod
    if not trade.get("expiry"):
        return "no expiry"
    n = session_mod.trading_sessions_to_expiry(date.fromisoformat(trade["session"]),
                                               date.fromisoformat(str(trade["expiry"])[:10]), schedule)
    for lo, hi, words in DTE_BUCKETS:
        if n >= lo and (hi is None or n <= hi):
            return words
    return "no expiry"


def regime_bucket(trade: dict) -> str:
    return str(trade.get("regime") or "no trend label")


def recorded_iv(trade: dict) -> float | None:
    """An IV the market printed (iv_source MARKET); a modelled IV is not a recording."""
    value = trade.get("iv")
    if trade.get("iv_source") != "MARKET" or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def iv_percentiles(trades: list[dict]) -> dict[int, str]:
    """{id(trade): bucket} for trades with a recorded IV and at least IV_MIN_HISTORY earlier recorded IVs of the same
    underlying (strictly earlier entries only: no lookahead)."""
    history: dict[str, list[float]] = defaultdict(list)
    out: dict[int, str] = {}
    for t in sorted(trades, key=lambda r: r["entry_at"]):
        iv = recorded_iv(t)
        if iv is None:
            continue
        past = history[t.get("symbol") or ""]
        if len(past) >= IV_MIN_HISTORY:
            pct = 100.0 * sum(v <= iv for v in past) / len(past)
            lo = 0
            for edge in IV_PERCENTILE_EDGES:
                if pct < edge:
                    break
                lo = edge
            hi = next((e for e in IV_PERCENTILE_EDGES if e > lo), 100)
            out[id(t)] = f"IV percentile {lo}-{hi}"
        past.append(iv)
    return out


# ---- figures ----

def bucket_cell(rows: list[dict], min_n: int) -> dict:
    n = len(rows)
    if n < min_n:
        return {"n": n}
    return {"n": n, "expectancy_rupees": round(sum(float(r["net_rupees"]) for r in rows) / n, 2)}


def breakdown(rows: list[dict], key, min_n: int) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    return {label: bucket_cell(items, min_n) for label, items in sorted(groups.items())}


def holding_minutes(trade: dict) -> float | None:
    start, end = _when(trade.get("entry_at")), _when(trade.get("exit_at") or trade.get("first_touch_at"))
    if start is None or end is None:
        return None
    return max((end - start).total_seconds() / 60.0, 0.0)


def _spread(values: list[float], qs: tuple[float, ...], names: tuple[str, ...], min_n: int) -> dict:
    if not values:
        return {"state": NOT_MEASURED, "n": 0}
    if len(values) < min_n:
        return {"n": len(values)}
    return {"n": len(values), **dict(zip(names, _q(values, qs)))}


def outcomes(rows: list[dict], min_n: int) -> dict:
    """The trade figures of one group (development trades of the judged exit). Under ``min_n``: counts only."""
    nets = [float(r["net_rupees"]) for r in rows]
    wins, losses = [x for x in nets if x > 0], [x for x in nets if x < 0]
    out: dict = {"n": len(nets), "wins": len(wins), "losses": len(losses), "flat": len(nets) - len(wins) - len(losses)}
    if len(nets) < min_n:
        out["counts_only"] = True
        return out
    out.update({"net_win_rate": round(len(wins) / len(nets), 4),
                "avg_win_rupees": round(sum(wins) / len(wins), 2) if wins else None,
                "avg_loss_rupees": round(sum(losses) / len(losses), 2) if losses else None,
                "median_rupees": _q(nets, (0.5,))[0], "expectancy_rupees": round(sum(nets) / len(nets), 2)})
    out["tail_p5_rupees"], out["tail_p1_rupees"] = _q(nets, (0.05, 0.01))
    pct = (0.1, 0.5, 0.9)
    names = ("p10", "p50", "p90")
    out["mae_r"] = _spread([float(r["mae_r"]) for r in rows if isinstance(r.get("mae_r"), (int, float))],
                           pct, names, min_n)
    out["mfe_r"] = _spread([float(r["mfe_r"]) for r in rows if isinstance(r.get("mfe_r"), (int, float))],
                           pct, names, min_n)
    held = [m for m in (holding_minutes(r) for r in rows) if m is not None]
    out["holding_minutes"] = _spread(held, (0.5, 0.9), ("p50", "p90"), min_n)
    return out


def permutation(rows: list[dict], key: str, min_n: int, reps: int = PERMUTATION_REPS,
                seed: int = PERMUTATION_SEED) -> dict:
    """Block sign-flip tests of the net result per trade against the two no-signal controls (SIMULATED)."""
    from backtest.quant import permutation as perm
    from backtest.quant.rng import keyed_seed
    if len(rows) < min_n:
        return {"state": "TOO FEW TRADES", "n": len(rows), "min_n": min_n}
    nets = [float(r["net_rupees"]) for r in rows]
    sessions = [r["session"] for r in rows]
    out = {"n": len(rows), "not_trading": perm.sign_flip_test(nets, sessions, 0.0, reps=reps,
                                                              seed=keyed_seed(seed, key + "|flat"))}
    costs = [r.get("cost_rupees") for r in rows]
    if all(isinstance(c, (int, float)) for c in costs):
        out["no_signal_entry"] = perm.sign_flip_test(nets, sessions, [-float(c) for c in costs], reps=reps,
                                                     seed=keyed_seed(seed, key + "|no_signal"))
    else:
        out["no_signal_entry"] = {"state": NOT_MEASURED, "reason": "a trade without its cost"}
    return out


def build(trades: Iterable[dict], rejected: dict, stats: dict, validation: dict | None = None,
          schedule=None, reps: int = PERMUTATION_REPS) -> dict:
    """The pack. ``rejected``: {(layer_key, family, side): {reason_code: count}} plus "symbols":
    {(layer_key, family, side): set} (:func:`count_rejected`)."""
    from backtest import baseline
    from backtest.core import stats as stats_mod
    from backtest.splits import load_validation
    validation = validation if validation is not None else load_validation()
    min_n = int(baseline.settings(validation)["min_n"])
    exit_name = stats_mod.certify_exit(validation)
    trades = [t for t in trades if is_option_layer(stats_mod.layer_key(t))]
    by_group: dict[tuple, list[dict]] = defaultdict(list)
    for t in trades:
        by_group[(stats_mod.layer_key(t), t["family"], t["side"])].append(t)
    counts, symbols = rejected.get("counts") or {}, rejected.get("symbols") or {}
    keys = set(by_group) | {k for k in counts if is_option_layer(k[0])}
    gaps = _not_tested(stats.get("not_evaluated") or {})
    groups: dict[str, dict] = defaultdict(dict)
    for key in sorted(keys):
        layer, family, side = key
        rows = by_group.get(key, [])
        excluded = dict(sorted((counts.get(key) or {}).items()))
        scored = [r for r in rows if r.get("outcome") in stats_mod.LABELLED and r.get("net_rupees") is not None]
        closed = [r for r in scored if stats_mod.horizon_closed(r)]
        touched = {r.get("symbol") for r in rows} | set(symbols.get(key) or ())
        not_tested: dict[str, int] = defaultdict(int)
        for (gap_layer, symbol, code), n in gaps.items():
            if gap_layer == layer.split("|", 1)[0] and symbol in touched:
                not_tested[code] += n
        funnel = {"signals": len(rows) + sum(excluded.values()), "entries": len(rows), "priced": len(closed),
                  "still_open": len(scored) - len(closed), "no_price": len(rows) - len(scored),
                  "excluded": excluded, "not_tested_symbol_sessions": dict(sorted(not_tested.items()))}
        dev = development_sessions(stats, layer, {r["session"] for r in rows})
        judged = [r for r in stats_mod.judged_rows([r for r in closed if r["session"] in dev], validation)
                  if r.get("net_rupees") is not None]
        cell = {"funnel": funnel, "outcomes": outcomes(judged, min_n)}
        if judged:
            ivs = iv_percentiles(judged)
            cell["by"] = {"time_of_day": breakdown(judged, lambda r: time_bucket(r, schedule), min_n),
                          "weekday": breakdown(judged, weekday_bucket, min_n),
                          "sessions_to_expiry": breakdown(judged, lambda r: dte_bucket(r, schedule), min_n),
                          "iv_percentile": (breakdown([r for r in judged if id(r) in ivs], lambda r: ivs[id(r)], min_n)
                                            if ivs else {"state": NOT_MEASURED,
                                                         "reason": "no recorded implied volatility on these trades"}),
                          "trend_regime": breakdown(judged, regime_bucket, min_n)}
            cell["permutation"] = permutation(judged, f"{family}|{side}|{layer}", min_n, reps=reps)
        groups[f"{family}|{side}"][layer] = cell
    return {"schema": SCHEMA, "label": "REPORT ONLY", "exit": exit_name, "min_n": min_n,
            "basis": "funnel: the whole run; trade figures: development sessions, the exit the gate judges",
            "groups": dict(groups)}


def _not_tested(summary: dict) -> dict[tuple, int]:
    out: dict[tuple, int] = defaultdict(int)
    for r in summary.get("rows") or []:
        out[(str(r.get("layer") or ""), r.get("symbol"), r["reason_code"])] += int(r.get("sessions") or 0)
    return out


def count_rejected(lines: Iterable[str]) -> dict:
    """Exclusions per (layer_key, family, side) and reason, and the underlyings each touched, from the rejected
    candidates file's lines (streamed: the file is large)."""
    counts: dict[tuple, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    symbols: dict[tuple, set] = defaultdict(set)
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        key = (f"{row.get('layer')}|{row.get('interval')}", str(row.get("family") or ""), str(row.get("side") or ""))
        counts[key][str(row.get("reason_code") or "UNKNOWN")] += 1
        if row.get("symbol"):
            symbols[key].add(row["symbol"])
    return {"counts": {k: dict(v) for k, v in counts.items()}, "symbols": dict(symbols)}


def read_trades(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [slim(json.loads(line)) for line in handle if line.strip()]


def attach(stats: dict, root: Path, config: dict) -> dict | None:
    """Read the run's trades and rejected candidates back, put the pack in ``stats["metrics"]`` and rewrite the stats
    file. None (nothing written) when the run wrote no trades file."""
    from backtest.core import stats as stats_mod
    data = config.get("data") or {}
    trades_path = Path(root) / data.get("trades_file", "backtest/trades.jsonl")
    stats_path = Path(root) / data.get("stats_file", "backtest/stats.json")
    if not trades_path.is_file() or not stats_path.is_file():
        return None
    rejected_path = Path(root) / data.get("rejected_candidates_file", "backtest/rejected_candidates.jsonl")
    if rejected_path.is_file():
        with open(rejected_path, encoding="utf-8") as handle:
            rejected = count_rejected(handle)
    else:
        rejected = {"counts": {}, "symbols": {}}
    pack = build(read_trades(trades_path), rejected, stats)
    stats["metrics"] = pack
    stats_mod.write(stats, stats_path)
    return pack


# ---- plain words (the run's detail file and `cli report`) ----

def _rs(value) -> str:
    from shared.contracts.money import rupees
    return "not measured" if value is None else rupees(value)


def _cell_words(cell: dict) -> str:
    return f"{cell['n']} trades" + (f", {_rs(cell['expectancy_rupees'])} a trade" if "expectancy_rupees" in cell
                                    else " (too few for a figure)")


def lines(pack: dict | None) -> list[str]:
    if not pack or not pack.get("groups"):
        return []
    from backtest.core.run_report import family_name, layer_words
    min_n = pack.get("min_n")
    out = [f"\nTrade figures per strategy (options; report only; exit judged: {pack.get('exit')}; "
           f"{pack.get('basis')}; under {min_n} trades only counts are shown):"]
    for group in sorted(pack["groups"]):
        for layer, cell in sorted(pack["groups"][group].items()):
            f = cell["funnel"]
            family, _, side = group.partition("|")
            out.append(f"  {family_name(family)} ({side}), {layer_words(layer)}:")
            excl = "; ".join(f"{code.replace('_', ' ').lower()} {n}" for code, n in f["excluded"].items()) or "none"
            out.append(f"    signals {f['signals']} -> entries {f['entries']} (priced {f['priced']}, still open "
                       f"{f['still_open']}, no price {f['no_price']}); left out: {excl}")
            if f["not_tested_symbol_sessions"]:
                out.append("    not tested (underlying-days): " + "; ".join(
                    f"{code.replace('_', ' ').lower()} {n}" for code, n in f["not_tested_symbol_sessions"].items()))
            o = cell["outcomes"]
            if o.get("counts_only"):
                out.append(f"    {o['n']} development trades ({o['wins']} won, {o['losses']} lost): too few for a figure")
                continue
            out.append(f"    {o['n']} development trades: {o['net_win_rate']:.0%} won after costs, average win "
                       f"{_rs(o['avg_win_rupees'])}, average loss {_rs(o['avg_loss_rupees'])}, median "
                       f"{_rs(o['median_rupees'])}, mean {_rs(o['expectancy_rupees'])}; worst 5% {_rs(o['tail_p5_rupees'])}, "
                       f"worst 1% {_rs(o['tail_p1_rupees'])}")
            for name, words in (("mae_r", "worst move against (R)"), ("mfe_r", "best move in favour (R)")):
                s = o.get(name) or {}
                out.append(f"    {words}: " + (f"P10 {s['p10']}, P50 {s['p50']}, P90 {s['p90']}" if "p50" in s
                                                else "not measured"))
            h = o.get("holding_minutes") or {}
            out.append("    time held: " + (f"half the trades within {h['p50']:.0f} min, 90% within {h['p90']:.0f} min"
                                            if "p50" in h else "not measured"))
            for dim, words in (("time_of_day", "by time of day"), ("weekday", "by weekday"),
                               ("sessions_to_expiry", "by sessions to expiry"), ("iv_percentile", "by IV percentile"),
                               ("trend_regime", "by market trend")):
                block = (cell.get("by") or {}).get(dim) or {}
                if block.get("state") == NOT_MEASURED:
                    out.append(f"    {words}: not measured ({block.get('reason')})")
                else:
                    out.append(f"    {words}: " + "; ".join(f"{label} {_cell_words(c)}" for label, c in block.items()))
            p = cell.get("permutation") or {}
            if p.get("state") == "TOO FEW TRADES":
                continue
            flat, ctrl = p.get("not_trading") or {}, p.get("no_signal_entry") or {}
            out.append(f"    luck test (simulated): chance a no-edge result looks this good: vs not trading "
                       f"{flat.get('p', 'not measured')}, vs an entry with no signal (same stop, target, costs) "
                       f"{ctrl.get('p', 'not measured')}")
    return out
