"""T-2735 point 2 + T-2647 (mandate W5): how far the MODELLED option premium is from the RECORDED one, and whether
the gap changes a family's after-cost result. RESEARCH, a measurement: no setting changes, no Kite call.

The MODELLED layer prices an option by Black-Scholes (the one formula, ``shared.contracts.option_facts.bs_price``,
through ``backtest.core.engine.premium_bars``) at the IV of ``engine.modelled_iv``: ``new`` = the configured
``iv_model`` (VIX_PATH: the underlying's realised vol x INDIA VIX / NIFTY realised vol, with the spot path), ``old`` =
the constant realised_vol x multiplier (REALISED_PROXY). Both read only closes before the session. The OBSERVED side is
the real Kite 1-minute bars of listed contracts in the cache (``options_minute``). Three measurements:

1. **snapshot** (every recorded contract, not only traded ones): at the bar-open minutes ``SAMPLE_MINUTES`` after the scheduled open (shared.session) of
   every session of every ``options_minute`` file, where the option bar traded (volume > 0) and closed at or above
   ``MIN_PREMIUM``, the model price of the same contract from the underlying's bar close at that minute vs the
   recorded close: level error model / recorded - 1, and the IV gap (model IV - the IV the one solver
   ``option_facts.implied_vol`` finds in the recorded close), in vol points. Split by moneyness (``MONEYNESS``, signed
   so OTM is positive for both sides), calendar days to expiry (``DTE``) and INDEX vs STOCK.
2. **trades** (``benchmark``, T-2735): for every REAL_OPTION trade, the model's premium RETURN from the entry minute to
   the last matched minute minus the recorded one (what moves a trade's R).
3. **flip** (``flip_benchmark``): each REAL_OPTION trade is labelled again by the engine's own labeller
   (``engine._trade``, same costs, fills, stop-first rule, plan exit) twice on the SAME minutes (those where both a
   recorded option bar and an underlying bar exist): on the recorded bars, and on model bars with the plan's entry,
   stop and T1 scaled by model / recorded premium at the last matched minute before the entry (the plan keeps its
   percent distances, as a MODELLED trade's would). Per family (and INDEX / STOCK): summed after-cost rupees and R,
   recorded vs model, whether the SIGN flips, the share of trades with the same outcome, and the per-trade difference
   with a session-bootstrap interval. IV sensitivity: the model run again at ``IV_SCALES`` x its IV. A check: the
   recorded relabel on all recorded bars must reproduce the trades file's own net (``reproduced``).

Not measured (no input on disk): bid/ask spread (bars carry trades, not quotes) and quote latency; the costs include
the paper ledger's slippage. Daily bhavcopy settlement prices (``fo_bhavcopy_iv``) are end-of-day only and never
turned into intraday fills (mandate part 8).

    python -m backtest.tools.iv_benchmark --trades <trades.jsonl> [--root DATA] --out <file.json> [--text <file.txt>]
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

import shared.session
from backtest.core import data_root, engine, load_config
from backtest.core.data import Cache, by_session, nse_symbol
from backtest.tools.study_common import _paired_bootstrap
from shared.contracts.option_facts import implied_vol

Contract, IST = engine.Contract, engine.IST   # the engine's own contract / time zone (no direct ideas import here)

SAMPLE_MINUTES = (15, 75, 135, 195, 255, 315, 345)   # bar opens this many minutes after the session open (09:15 era:
#                                                      09:30 10:30 11:30 12:30 13:30 14:30 15:00)
MIN_PREMIUM = 1.0          # rupees: below this the 0.05 tick alone is a 5 % level error
MONEYNESS = ((-math.inf, -0.05, "DEEP_ITM"), (-0.05, -0.015, "ITM"), (-0.015, 0.015, "ATM"), (0.015, 0.05, "OTM"),
             (0.05, math.inf, "DEEP_OTM"))
DTE = ((0, 0, "0"), (1, 2, "1-2"), (3, 6, "3-6"), (7, 13, "7-13"), (14, 29, "14-29"), (30, 10 ** 6, "30+"))
IV_SCALES = (0.8, 1.2)
REPRODUCED_RUPEES = 1.0    # a relabel within Rs 1 of the trades file's net counts as reproduced


def _stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "median_abs": round(median(abs(v) for v in values), 4),
            "median": round(median(values), 4), "mean": round(sum(values) / len(values), 4),
            "share_positive": round(sum(1 for v in values if v > 0) / len(values), 3)}


def moneyness(spot: float, strike: float, side: str) -> float:
    """ln(K/S) for a call, ln(S/K) for a put: > 0 out of the money, < 0 in the money, for both sides."""
    return math.log(strike / spot) if side == "CE" else math.log(spot / strike)


def moneyness_bucket(value: float) -> str:
    return next(name for lo, hi, name in MONEYNESS if lo <= value < hi)


def dte_bucket(session: date, expiry: date) -> str:
    days = (expiry - session).days
    return next(name for lo, hi, name in DTE if lo <= days <= hi)


def kind_of(underlying: str, config: dict) -> str:
    return "INDEX" if underlying in ((config.get("fetch") or {}).get("index_symbols") or {}) else "STOCK"


def _years(contract: Contract, ts: datetime) -> float:
    """premium_bars' own clock: time to the expiry instant at the bar's close (1-minute bars)."""
    expiry = shared.session.option_expiry_at(contract.expiry).astimezone(IST)
    return max((expiry - (ts + timedelta(minutes=1))).total_seconds() / (365 * 86400), 1e-6)


def _variants(model: dict) -> dict:
    return {"old": {**model, "iv_model": {"kind": "REALISED_PROXY"}}, "new": model}


def _scaled(vol, scale: float):
    if isinstance(vol, engine.IvPath):
        return engine.IvPath(vol.sigma0 * scale, vol.ref, vol.elasticity, vol.floor * scale, vol.cap * scale)
    return vol * scale


def _keys(variant: str, kind: str, money: str, dte: str) -> list[str]:
    return [variant, f"{variant}|{kind}", f"{variant}|m={money}", f"{variant}|dte={dte}",
            f"{variant}|{kind}|m={money}", f"{variant}|{kind}|dte={dte}"]


class _Underlying:
    """One underlying's minute bars by session and timestamp and its session IVs (memoised), read once."""

    def __init__(self, ctx, underlying: str) -> None:
        self.ctx, self.underlying = ctx, underlying
        name = nse_symbol(underlying, ctx.config)
        self.minutes = by_session(ctx.cache.bars("minute", name))
        self.by_ts = {s: {b.ts: b for b in bars} for s, bars in self.minutes.items()}
        self.daily = ctx.cache.daily(name)
        self._iv: dict = {}

    def iv(self, session: date, spec: dict):
        key = (session, json.dumps(spec.get("iv_model"), sort_keys=True))
        if key not in self._iv:
            daily = [b for b in self.daily if b.session < session]
            found = None
            if len(daily) >= 30:
                market, vix = engine.iv_inputs(self.ctx, session)
                found = engine.modelled_iv(daily, market, vix, spec)
            self._iv[key] = found[0] if found else None
        return self._iv[key]


def snapshot_benchmark(ctx, minutes=SAMPLE_MINUTES, min_premium: float = MIN_PREMIUM) -> dict:
    """Measurement 1 (module docstring) over every captured contract of ``ctx.cache``."""
    level: dict[str, list[float]] = defaultdict(list)
    iv_gap: dict[str, list[float]] = defaultdict(list)
    skipped: dict[str, int] = defaultdict(int)
    variants = _variants(ctx.model)
    wanted: dict[date, set] = {}
    for underlying, contracts in sorted(ctx.cache.captured_contracts().items()):
        und = _Underlying(ctx, underlying)
        kind = kind_of(underlying, ctx.config)
        for contract in sorted(contracts, key=lambda c: c.tradingsymbol):
            for b in ctx.cache.option_minutes(contract.tradingsymbol):
                if b.session not in wanted:
                    open_at = shared.session.session_open_at(b.session, any_day=True)
                    wanted[b.session] = {open_at + timedelta(minutes=m) for m in minutes} if open_at else set()
                if b.ts not in wanted[b.session] or b.session > contract.expiry:
                    continue
                if not b.volume or b.close < min_premium:
                    skipped["not traded or below the minimum premium"] += 1
                    continue
                spot = und.by_ts.get(b.session, {}).get(b.ts)
                if spot is None or spot.close <= 0:
                    skipped["no underlying bar"] += 1
                    continue
                money = moneyness_bucket(moneyness(spot.close, contract.strike, contract.option_type))
                dte = dte_bucket(b.session, contract.expiry)
                observed = implied_vol(b.close, spot.close, contract.strike, _years(contract, b.ts), ctx.rate,
                                       contract.option_type)
                for name, spec in variants.items():
                    vol = und.iv(b.session, spec)
                    if vol is None:
                        skipped[f"no iv {name}"] += 1
                        continue
                    priced = engine.premium_bars([spot], contract, vol, ctx.rate, 1)[0].close
                    for key in _keys(name, kind, money, dte):
                        level[key].append(priced / b.close - 1)
                        if observed is not None:
                            sigma = vol(spot.close) if callable(vol) else vol
                            iv_gap[key].append(100 * (sigma - observed))
                    if observed is None:
                        skipped[f"no observed iv {name}"] += 1
    return {"points": len(level.get("new", [])), "skipped": dict(skipped),
            "level_error": {k: _stats(v) for k, v in sorted(level.items())},
            "iv_gap_vol_points": {k: _stats(v) for k, v in sorted(iv_gap.items())}}


def benchmark(rows: list[dict], cache: Cache, config: dict) -> dict:
    """Measurement 2 over ``rows`` (REAL_OPTION trade rows); see the module docstring."""
    ctx = engine.Context(config, cache)
    model = ctx.model
    variants = {**_variants(model),
                # the configured level without the spot path: separates the two parts of the change
                "new_level_only": {**model, "iv_model": {**(model.get("iv_model") or {}), "spot_elasticity": 0.0}}}
    level: dict[str, list[float]] = {}
    ret: dict[str, list[float]] = {}
    skipped: dict[str, int] = {}
    minute_memo: dict[str, dict] = {}
    real = sorted((r for r in rows if r.get("layer") == engine.REAL_OPTION), key=lambda r: (r["symbol"], r["session"]))
    for row in real:
        session = date.fromisoformat(row["session"])
        underlying = row["symbol"]
        name = nse_symbol(underlying, config)
        if name not in minute_memo:
            minute_memo.clear()   # one underlying's minute history in memory at a time
            minute_memo[name] = by_session(cache.bars("minute", name))
        spot_bars = minute_memo[name].get(session) or []
        option = [b for b in cache.option_minutes(row["contract"]) if b.session == session]
        daily = [b for b in cache.daily(name) if b.session < session]
        if not spot_bars or not option or len(daily) < 30:
            skipped["no bars"] = skipped.get("no bars", 0) + 1
            continue
        contract = Contract(row["contract"], 1, underlying, date.fromisoformat(row["expiry"]), float(row["strike"]),
                            row["side"], int(row.get("lot_size") or 1))
        cut_at = shared.session.resolve_time(ctx.labelling["plan_exit_spec"], session)
        entry_at = datetime.fromisoformat(row["entry_at"])
        stop = datetime.combine(session, cut_at, IST) if cut_at else None
        recorded = {b.ts: b.close for b in option if b.ts >= entry_at and (stop is None or b.ts < stop)}
        spot = [b for b in spot_bars if b.ts in recorded]
        if len(spot) < 2:
            skipped["no matched minutes"] = skipped.get("no matched minutes", 0) + 1
            continue
        market, vix = engine.iv_inputs(ctx, session)
        kind = kind_of(underlying, config)
        money = moneyness_bucket(moneyness(spot[0].close, contract.strike, contract.option_type))
        dte = dte_bucket(session, contract.expiry)
        for name_, spec in variants.items():
            found = engine.modelled_iv(daily, market, vix, spec)
            if found is None:
                skipped[f"no iv {name_}"] = skipped.get(f"no iv {name_}", 0) + 1
                break
            priced = engine.premium_bars(spot, contract, found[0], ctx.rate, 1)
            pairs = [(p.close, recorded[s.ts]) for p, s in zip(priced, spot) if recorded[s.ts] > 0 and p.close > 0]
            if len(pairs) < 2:
                break
            (m0, r0), (m1, r1) = pairs[0], pairs[-1]
            for key in [f"{name_}|{row['side']}", *_keys(name_, kind, money, dte)]:
                level.setdefault(key, []).extend(m / r - 1 for m, r in pairs)
                ret.setdefault(key, []).append(100 * ((m1 / m0 - 1) - (r1 / r0 - 1)))
    return {"trades": len(ret.get("new", [])), "skipped": skipped,
            "level_error": {k: _stats(v) for k, v in sorted(level.items())},
            "return_error_pct_points": {k: _stats(v) for k, v in sorted(ret.items())},
            "old": "constant IV = realised_vol x realised_vol_multiplier (REALISED_PROXY)",
            "new": f"iv_model {json.dumps(model.get('iv_model'), sort_keys=True)}"}


def _orders(row: dict) -> tuple[str, ...]:
    """The entry orders a row may have been labelled with: intraday ORB = MARKET; staged = STOP or MARKET (the plan's
    condition is not in the row, so the one that reproduces the row's own net is used)."""
    return (engine.MARKET,) if row["family"].startswith("INTRADAY") else (engine.STOP, engine.MARKET)


def _label(ctx, row: dict, contract: Contract, bars: list, scale: float, order: str) -> dict:
    entry_at = datetime.fromisoformat(row["entry_at"])
    return engine._trade(engine.REAL_OPTION, "minute", row["symbol"], row["family"], row["side"],
                         date.fromisoformat(row["session"]), entry_at, row["planned_entry"] * scale,
                         row["stop"] * scale, [row["t1"] * scale], contract, bars, 1, ctx.costs, ctx.labelling,
                         ctx.lots, {}, entry_order=order)


def _net(label: dict) -> float | None:
    return label.get("net_rupees")


def flip_one(ctx, row: dict, und: _Underlying, option_bars: list, scales=IV_SCALES) -> dict | str:
    """Measurement 3 for one REAL_OPTION row: {recorded, model, model@scale..., order, reproduced} or a skip reason."""
    session = date.fromisoformat(row["session"])
    contract = Contract(row["contract"], 1, row["symbol"], date.fromisoformat(row["expiry"]), float(row["strike"]),
                        row["side"], int(row.get("lot_size") or 1))
    cut_at = shared.session.resolve_time(ctx.labelling["plan_exit_spec"], session)
    plan_cut = datetime.combine(session, cut_at, IST) if cut_at else None
    recorded = engine.cut_bars([b for b in option_bars if b.session == session], plan_cut, 1)
    spot_at = und.by_ts.get(session, {})
    matched = [b for b in recorded if b.ts in spot_at]
    entry_at = datetime.fromisoformat(row["entry_at"])
    before = [i for i, b in enumerate(matched) if b.ts < entry_at]
    if not before or len(matched) - before[-1] < 2:
        return "no matched minutes around the entry"
    vol = und.iv(session, ctx.model)
    if vol is None:
        return "no model iv"
    order, reproduced = None, False
    for candidate in _orders(row):
        full = _label(ctx, row, contract, recorded, 1.0, candidate)
        if _net(full) is not None and abs(_net(full) - row["net_rupees"]) <= REPRODUCED_RUPEES:
            order, reproduced = candidate, True
            break
    order = order or _orders(row)[0]
    spots = [spot_at[b.ts] for b in matched]
    ref = before[-1]
    out = {"order": order, "reproduced": reproduced, "recorded": _label(ctx, row, contract, matched, 1.0, order)}
    for name, scale in (("model", 1.0), *((f"model_iv_x{s}", s) for s in scales)):
        priced = engine.premium_bars(spots, contract, _scaled(vol, scale), ctx.rate, 1)
        k = priced[ref].close / matched[ref].close if matched[ref].close > 0 else None
        if not k or priced[ref].close <= 0:
            return "model premium zero at the entry"
        out[name] = _label(ctx, row, contract, priced, k, order)
    return out


def _r(label: dict) -> float | None:
    risk = (label.get("entry") or 0) - (label.get("stop") or 0) if label.get("entry") is not None else None
    net, qty = label.get("net_rupees"), label.get("quantity")
    return net / (risk * qty) if net is not None and risk and qty else None


def flip_benchmark(rows: list[dict], ctx, scales=IV_SCALES) -> dict:
    """Measurement 3 over ``rows``; see the module docstring."""
    real = sorted((r for r in rows if r.get("layer") == engine.REAL_OPTION and r.get("net_rupees") is not None),
                  key=lambda r: (r["symbol"], r["session"]))
    skipped: dict[str, int] = defaultdict(int)
    groups: dict[str, list[dict]] = defaultdict(list)
    reproduced = total = 0
    und: _Underlying | None = None
    names = ["model", *(f"model_iv_x{s}" for s in scales)]
    for row in real:
        if und is None or und.underlying != row["symbol"]:
            und = _Underlying(ctx, row["symbol"])   # one underlying in memory at a time
        got = flip_one(ctx, row, und, ctx.cache.option_minutes(row["contract"]), scales)
        if isinstance(got, str):
            skipped[got] += 1
            continue
        if got["recorded"].get("net_rupees") is None or any(got[n].get("net_rupees") is None for n in names):
            skipped["unlabelled on the matched minutes"] += 1
            continue
        total += 1
        reproduced += got["reproduced"]
        item = {"session": row["session"], "recorded": got["recorded"], **{n: got[n] for n in names}}
        kind = kind_of(row["symbol"], ctx.config)
        for key in ("ALL", row["family"], f"{row['family']}|{kind}", kind):
            groups[key].append(item)
    families = {}
    for key, items in sorted(groups.items()):
        rec = sum(i["recorded"]["net_rupees"] for i in items)
        rec_r = [x for x in (_r(i["recorded"]) for i in items) if x is not None]
        cell = {"n": len(items), "recorded_net_rupees": round(rec, 2),
                "recorded_mean_r": round(sum(rec_r) / len(rec_r), 3) if rec_r else None}
        for n in names:
            mod = sum(i[n]["net_rupees"] for i in items)
            mod_r = [x for x in (_r(i[n]) for i in items) if x is not None]
            diffs: dict[str, list[float]] = defaultdict(list)
            for i in items:
                diffs[i["session"]].append(i[n]["net_rupees"] - i["recorded"]["net_rupees"])
            mean, ci, p = _paired_bootstrap(dict(diffs))
            cell[n] = {"net_rupees": round(mod, 2), "mean_r": round(sum(mod_r) / len(mod_r), 3) if mod_r else None,
                       "sign_flip": (rec > 0) != (mod > 0),
                       "same_outcome_share": round(sum(i[n]["outcome"] == i["recorded"]["outcome"]
                                                       for i in items) / len(items), 3),
                       "per_trade_diff_rupees": mean, "diff_ci95": ci, "diff_p": p}
        families[key] = cell
    return {"trades": total, "reproduced": reproduced, "skipped": dict(skipped), "groups": families}


# ── report ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _pct(cell: dict | None, field: str = "median") -> str:
    return f"{100 * cell[field]:+.1f}%" if cell and cell.get("n") else "-"


def _vp(cell: dict | None) -> str:
    return f"{cell['median']:+.1f}" if cell and cell.get("n") else "-"


def text_report(report: dict, header: str = "") -> str:
    snap, flip, trades = report.get("snapshot") or {}, report.get("flip") or {}, report.get("trades") or {}
    lv, ivg = snap.get("level_error") or {}, snap.get("iv_gap_vol_points") or {}
    groups = flip.get("groups") or {}
    flips = [k for k, c in groups.items() if "|" not in k and k != "ALL" and k not in ("INDEX", "STOCK")
             and c["model"]["sign_flip"]]
    lines = [header.rstrip(), "", "0. BOTTOM LINE", "=" * 100]
    new = lv.get("new") or {}
    lines.append(f"- Snapshot ({snap.get('points', 0)} traded option minutes): the configured model (new) prices "
                 f"{_pct(new)} vs recorded (median signed; median absolute {_pct(new, 'median_abs')}); its IV is "
                 f"{_vp(ivg.get('new'))} vol points off the IV in the recorded price. Old constant IV: "
                 f"{_pct(lv.get('old'))} (abs {_pct(lv.get('old'), 'median_abs')}).")
    for kind in ("INDEX", "STOCK"):
        lines.append(f"  {kind}: level {_pct(lv.get(f'new|{kind}'))} (abs {_pct(lv.get(f'new|{kind}'), 'median_abs')},"
                     f" n {(lv.get(f'new|{kind}') or {}).get('n', 0)}), IV gap {_vp(ivg.get(f'new|{kind}'))} vp.")
    lines.append(f"- Profitability flip ({flip.get('trades', 0)} REAL_OPTION trades relabelled, "
                 f"{flip.get('reproduced', 0)} reproduce the trades file's own net): "
                 + (f"the model FLIPS the after-cost sign of {', '.join(flips)}." if flips else
                    "no family's after-cost sign flips under the model."))
    for key, c in groups.items():
        if "|" in key or key in ("INDEX", "STOCK"):
            continue
        m = c["model"]
        lines.append(f"  {key}: recorded Rs {c['recorded_net_rupees']:+,.0f} ({c['recorded_mean_r']} R/trade) vs model "
                     f"Rs {m['net_rupees']:+,.0f} ({m['mean_r']} R/trade), n {c['n']}, same outcome "
                     f"{100 * m['same_outcome_share']:.0f}%, per-trade diff Rs {m['per_trade_diff_rupees']} "
                     f"CI {m['diff_ci95']}{'  SIGN FLIP' if m['sign_flip'] else ''}")
    lines += ["", "1. LEVEL ERROR BY MONEYNESS x DAYS TO EXPIRY (new model, median signed / median abs, n)", "=" * 100]
    for kind in ("INDEX", "STOCK"):
        lines.append(f"{kind}")
        for _, _, money in MONEYNESS:
            c = lv.get(f"new|{kind}|m={money}")
            g = ivg.get(f"new|{kind}|m={money}")
            lines.append(f"  {money:9s} level {_pct(c):>7s} / {_pct(c, 'median_abs'):>7s}  IV gap {_vp(g):>6s} vp"
                         f"  n {(c or {}).get('n', 0)}")
        for _, _, dte in DTE:
            c = lv.get(f"new|{kind}|dte={dte}")
            g = ivg.get(f"new|{kind}|dte={dte}")
            lines.append(f"  dte {dte:5s} level {_pct(c):>7s} / {_pct(c, 'median_abs'):>7s}  IV gap {_vp(g):>6s} vp"
                         f"  n {(c or {}).get('n', 0)}")
    lines += ["", "2. TRADE RETURN ERROR (model return - recorded return, entry to last matched minute, % points)",
              "=" * 100]
    for key in ("old", "new", "new_level_only", "new|INDEX", "new|STOCK", "new|CE", "new|PE"):
        c = (trades.get("return_error_pct_points") or {}).get(key)
        if c and c.get("n"):
            lines.append(f"  {key:16s} n {c['n']:5d}  median {c['median']:+.2f}  median abs {c['median_abs']:.2f}  "
                         f"mean {c['mean']:+.2f}  model higher {100 * c['share_positive']:.0f}%")
    lines += ["", "3. FLIP DETAIL (family | INDEX/STOCK, and the IV sensitivity)", "=" * 100]
    for key, c in groups.items():
        sens = "  ".join(f"{n.split('_x')[-1]}x IV Rs {c[n]['net_rupees']:+,.0f}{' FLIP' if c[n]['sign_flip'] else ''}"
                         for n in c if n.startswith("model_iv_x"))
        lines.append(f"  {key:28s} n {c['n']:4d} recorded Rs {c['recorded_net_rupees']:+,.0f}  model Rs "
                     f"{c['model']['net_rupees']:+,.0f}{' FLIP' if c['model']['sign_flip'] else ''}  {sens}")
    lines += ["", f"skipped: snapshot {snap.get('skipped')}, trades {trades.get('skipped')}, flip {flip.get('skipped')}"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trades", required=True)
    parser.add_argument("--root")
    parser.add_argument("--out", required=True)
    parser.add_argument("--text", help="also write the plain-text report here (method header from --header)")
    parser.add_argument("--header", help="a text file put above the report (the method, written first)")
    args = parser.parse_args(argv)
    config = load_config()
    root = Path(args.root) if args.root else data_root(config)
    rows = []
    with open(args.trades, encoding="utf-8") as handle:
        for line in handle:
            if '"REAL_OPTION"' in line:
                rows.append(json.loads(line))
    cache = Cache(root, config)
    ctx = engine.Context(config, cache)
    report = {"snapshot": snapshot_benchmark(ctx), "trades": benchmark(rows, cache, config),
              "flip": flip_benchmark(rows, ctx), "model_new": ctx.model.get("iv_model"),
              "label": "RESEARCH: MODELLED vs recorded Kite option premiums; no setting changed"}
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.text:
        header = Path(args.header).read_text(encoding="utf-8") if args.header else ""
        Path(args.text).write_text(text_report(report, header), encoding="utf-8")
    print(json.dumps({k: report[k].get("points", report[k].get("trades")) for k in ("snapshot", "trades", "flip")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
