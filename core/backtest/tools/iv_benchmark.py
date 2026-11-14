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

4. **study** (``premium_study``, T-2998, ``--study-fit-end``): candidate refinements of the model's IV, a skew in
   log-moneyness x = ln(K/S) (``SKEW``), a term per days-to-expiry bucket (``SHORT_DATED``) and both (``BOTH``), as a
   multiplier exp(f) on the configured IV (``SurfaceVol``), fitted per INDEX / STOCK on the snapshot points of the
   sessions up to the fit end and scored on the later ones: level error, return error over the holding and the
   per-trade net gap vs the recorded relabel (session bootstrap), with the decision rule ``study_verdict``. RESEARCH:
   the engine never reads a candidate. ``--study-set path`` (T-2998 follow-up) scores, the same way, candidates for
   the premium PATH over the holding instead (``PATH_CANDIDATES``): the contract's IV fixed at its strike
   (STICKY_STRIKE) or following its moneyness (STICKY_MONEYNESS), a fitted spot beta in place of the configured
   elasticity (SPOT_BETA), an intraday IV drift by minute after the open priced at each bar's own minute
   (INTRADAY_DRIFT, ``TimedVol``), and the previous session's recorded ATM IV as the level (PREV_ATM_LEVEL).

5. **forward test** (T-3011, ``--t3011 fit | score``, pre-registration
   ``core/backtest/studies/t3011_premium_forward_preregistration.json``): the one candidate
   INTRADAY_DRIFT+PREV_ATM_LEVEL and T-2998's SHORT_DATED, with the same rule (``study_verdict``): ``fit`` freezes the
   terms on the sessions up to 4 Nov 2026 and drops every later bar before computing anything; ``score`` reads 5 - 24 Nov
   once (``holdout_once``) and refuses, unspent, while the copy does not reach the last session.

Not measured (no input on disk): bid/ask spread (bars carry trades, not quotes) and quote latency; the costs include
the paper ledger's slippage. Daily bhavcopy closes (``fo_bhavcopy`` / ``fo_iv``) are end-of-day only and never
turned into intraday fills (mandate part 8).

    python -m backtest.tools.iv_benchmark --trades <trades.jsonl> [--root DATA] --out <file.json> [--text <file.txt>]
        [--study-fit-end YYYY-MM-DD]
    python -m backtest.tools.iv_benchmark --t3011 fit|score [--trades <trades.jsonl>] --root DATA --out <dir>/t3011.json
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
from backtest.outcomes import MARKET, STOP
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
    expiry = contract.expiry_at().astimezone(IST)   # T-3597: the index or the stock option instant
    return max((expiry - (ts + timedelta(minutes=1))).total_seconds() / (365 * 86400), 1e-6)


def _price(spots: list, contract: Contract, vol, rate: float) -> list:
    """engine.premium_bars, or (T-2998 path study) bar by bar at each bar's own minute for a time-dependent IV
    (``TimedVol``: ``vol.at(ts)`` is the IV at that minute)."""
    if hasattr(vol, "at"):
        return [engine.premium_bars([b], contract, vol.at(b.ts), rate, 1)[0] for b in spots]
    return engine.premium_bars(spots, contract, vol, rate, 1)


def _sigma(vol, spot) -> float:
    """The IV a model prices the underlying bar ``spot`` at."""
    vol = vol.at(spot.ts) if hasattr(vol, "at") else vol
    return vol(spot.close) if callable(vol) else vol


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


def _snapshot_points(ctx, minutes, min_premium: float, skipped: dict, until: date | None = None):
    """The snapshot points of measurement 1: (underlying, kind, contract, option bar, underlying bar, observed IV)
    for every traded recorded option bar at a sample minute (one underlying in memory at a time). ``until``: a bar of a
    later session is dropped before anything is computed from it."""
    wanted: dict[date, set] = {}
    for underlying, contracts in sorted(ctx.cache.captured_contracts().items()):
        und = _Underlying(ctx, underlying)
        kind = kind_of(underlying, ctx.config)
        for contract in sorted(contracts, key=lambda c: c.tradingsymbol):
            for b in ctx.cache.option_minutes(contract.tradingsymbol):
                if b.session not in wanted:
                    open_at = shared.session.session_open_at(b.session, any_day=True)
                    wanted[b.session] = {open_at + timedelta(minutes=m) for m in minutes} if open_at else set()
                if b.ts not in wanted[b.session] or b.session > contract.expiry or (until and b.session > until):
                    continue
                if not b.volume or b.close < min_premium:
                    skipped["not traded or below the minimum premium"] += 1
                    continue
                spot = und.by_ts.get(b.session, {}).get(b.ts)
                if spot is None or spot.close <= 0:
                    skipped["no underlying bar"] += 1
                    continue
                observed = implied_vol(b.close, spot.close, contract.strike, _years(contract, b.ts), ctx.rate,
                                       contract.option_type)
                yield und, kind, contract, b, spot, observed


def snapshot_benchmark(ctx, minutes=SAMPLE_MINUTES, min_premium: float = MIN_PREMIUM) -> dict:
    """Measurement 1 (module docstring) over every captured contract of ``ctx.cache``."""
    level: dict[str, list[float]] = defaultdict(list)
    iv_gap: dict[str, list[float]] = defaultdict(list)
    skipped: dict[str, int] = defaultdict(int)
    variants = _variants(ctx.model)
    for und, kind, contract, b, spot, observed in _snapshot_points(ctx, minutes, min_premium, skipped):
        money = moneyness_bucket(moneyness(spot.close, contract.strike, contract.option_type))
        dte = dte_bucket(b.session, contract.expiry)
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
    return (MARKET,) if row["family"].startswith("INTRADAY") else (STOP, MARKET)


def _label(ctx, row: dict, contract: Contract, bars: list, scale: float, order: str) -> dict:
    entry_at = datetime.fromisoformat(row["entry_at"])
    return engine._trade(engine.REAL_OPTION, "minute", row["symbol"], row["family"], row["side"],
                         date.fromisoformat(row["session"]), entry_at, row["planned_entry"] * scale,
                         row["stop"] * scale, [row["t1"] * scale], contract, bars, 1, ctx.costs, ctx.labelling,
                         ctx.lots, {}, entry_order=order)


def _net(label: dict) -> float | None:
    return label.get("net_rupees")


def _scale_models(scales) -> dict:
    """flip_one's default models: the configured IV, then at each of ``scales`` x that IV."""
    return {"model": lambda vol, contract, session: vol,
            **{f"model_iv_x{s}": (lambda vol, contract, session, s=s: _scaled(vol, s)) for s in scales}}


def flip_one(ctx, row: dict, und: _Underlying, option_bars: list, scales=IV_SCALES, models: dict | None = None
             ) -> dict | str:
    """Measurement 3 for one REAL_OPTION row: {recorded, model, model@scale..., order, reproduced, return_error} or a
    skip reason. ``models`` (T-2998): {name: f(configured vol, contract, session) -> vol} in place of the scales;
    ``return_error`` = per model, its premium return minus the recorded one from the first matched minute at or after
    the entry to the last matched minute, % points."""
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
    out = {"order": order, "reproduced": reproduced, "recorded": _label(ctx, row, contract, matched, 1.0, order),
           "return_error": {}}
    first, last = matched[ref + 1], matched[-1]
    for name, adjust in (models or _scale_models(scales)).items():
        priced = _price(spots, contract, adjust(vol, contract, session), ctx.rate)
        k = priced[ref].close / matched[ref].close if matched[ref].close > 0 else None
        if not k or priced[ref].close <= 0:
            return "model premium zero at the entry"
        out[name] = _label(ctx, row, contract, priced, k, order)
        if first.close > 0 and priced[ref + 1].close > 0:
            out["return_error"][name] = 100 * ((priced[-1].close / priced[ref + 1].close - 1)
                                               - (last.close / first.close - 1))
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


# ── T-2998: candidate refinements of the premium model, fitted on the early minutes and scored on the later ones ──
# RESEARCH only: nothing here is read by the engine; a refinement goes to the owner before any backtest uses it.

CANDIDATES = ("SKEW", "SHORT_DATED", "BOTH")   # f = a + b x + c x^2 | d[dte bucket] | d[dte bucket] + b x + c x^2
BASE = "MODEL"                                 # the configured model, unchanged
FIT_Y_CLIP = 1.0            # |ln(observed IV / model IV)| above this is a solver outlier: clipped before the fit
FACTOR_CLIP = (0.5, 3.0)    # the candidate's IV multiplier exp(f) stays inside this
X_CLIP = 0.3                # ln(K/S) beyond this is priced at the edge (no extrapolation of the quadratic)
MIN_FIT_POINTS = 30         # a class / days-to-expiry bucket with fewer fit points gets no term
MIN_JUDGED_TRADES = 20      # a class with fewer held-out trades is judged on level only (its trade gap is reported)
WORSE_CELL = 0.01           # a cell whose median absolute level error grows more than this (1 point) is listed
MIN_CELL_POINTS = 30


def log_moneyness(spot: float, strike: float) -> float:
    """x = ln(K/S): one value for a call and a put at the same strike (put-call parity: one IV per strike)."""
    return math.log(strike / spot)


def _solve(rows: list[list[float]], ys: list[float]) -> list[float]:
    """Ordinary least squares by the normal equations (a handful of columns), Gauss-Jordan with partial pivoting."""
    k = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(k)] + [sum(r[i] * y for r, y in zip(rows, ys))]
         for i in range(k)]
    for i in range(k):
        a[i][i] += 1e-12
    for col in range(k):
        pivot = max(range(col, k), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(k):
            if r != col and a[col][col]:
                f = a[r][col] / a[col][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col])]
    return [a[i][k] / a[i][i] if a[i][i] else 0.0 for i in range(k)]


def fit_surface(points: list[tuple[str, float, str, float]], candidate: str) -> dict:
    """Fit one candidate per class from (kind, x, dte bucket, y = ln(observed IV / model IV)) points:
    {kind: {"a", "b", "c", "d": {bucket: term}, "n"}}. y is clipped to +-FIT_Y_CLIP."""
    by_kind: dict[str, list] = defaultdict(list)
    for kind, x, dte, y in points:
        by_kind[kind].append((max(-X_CLIP, min(X_CLIP, x)), dte, max(-FIT_Y_CLIP, min(FIT_Y_CLIP, y))))
    out = {}
    for kind, pts in sorted(by_kind.items()):
        cell = {"a": 0.0, "b": 0.0, "c": 0.0, "d": {}, "n": len(pts)}
        if len(pts) >= MIN_FIT_POINTS:
            counts: dict[str, int] = defaultdict(int)
            for _, dte, _ in pts:
                counts[dte] += 1
            buckets = [d for _, _, d in DTE if counts[d] >= MIN_FIT_POINTS] if candidate != "SKEW" else []
            skew = candidate in ("SKEW", "BOTH")
            rows = [([1.0] if candidate == "SKEW" else []) + [1.0 if dte == d else 0.0 for d in buckets]
                    + ([x, x * x] if skew else []) for x, dte, _ in pts]
            coef = _solve(rows, [y for _, _, y in pts])
            if candidate == "SKEW":
                cell.update(a=coef[0], b=coef[1], c=coef[2])
            else:
                cell["d"] = dict(zip(buckets, coef[:len(buckets)]))
                if skew:
                    cell.update(b=coef[-2], c=coef[-1])
        out[kind] = {k: (round(v, 5) if isinstance(v, float) else
                         {d: round(t, 5) for d, t in v.items()} if isinstance(v, dict) else v) for k, v in cell.items()}
    return out


class SurfaceVol:
    """A candidate's IV at a price: the configured IV (a constant or an ``IvPath``) x exp(a + b x + c x^2 + d), with
    x = ln(K/S) clipped to +-X_CLIP and the multiplier clipped to FACTOR_CLIP; d is the contract's days-to-expiry
    term for the session. Callable like ``IvPath``, so ``engine.premium_bars`` prices it unchanged."""
    __slots__ = ("base", "strike", "a", "b", "c")

    def __init__(self, base, strike: float, cell: dict, dte: str) -> None:
        self.base, self.strike = base, strike
        self.a = cell.get("a", 0.0) + (cell.get("d") or {}).get(dte, 0.0)
        self.b, self.c = cell.get("b", 0.0), cell.get("c", 0.0)

    def __call__(self, spot: float) -> float:
        sigma = self.base(spot) if callable(self.base) else self.base
        if spot <= 0:
            return sigma
        x = max(-X_CLIP, min(X_CLIP, log_moneyness(spot, self.strike)))
        return sigma * min(max(math.exp(self.a + self.b * x + self.c * x * x), FACTOR_CLIP[0]), FACTOR_CLIP[1])


def surface_vol(base, contract: Contract, session: date, surface: dict, kind: str):
    cell = surface.get(kind)
    return SurfaceVol(base, contract.strike, cell, dte_bucket(session, contract.expiry)) if cell else base


# ── T-2998 follow-up: candidates for the premium PATH over the holding (how the contract's IV moves in a session) ──

PATH_CANDIDATES = ("STICKY_STRIKE", "STICKY_MONEYNESS", "SPOT_BETA", "INTRADAY_DRIFT", "PREV_ATM_LEVEL")
# combinations of path candidates (applied right to left: "A+B" = A on top of B), scored after the path set as an
# exploratory POST-HOC set: chosen after the held-out results, so never judged as a pre-registered test
PATH_COMBOS = ("INTRADAY_DRIFT+PREV_ATM_LEVEL", "INTRADAY_DRIFT+STICKY_STRIKE")
T3011_SET = "t3011_forward"
T3011_CANDIDATE, T3011_EXPLORATORY = "INTRADAY_DRIFT+PREV_ATM_LEVEL", "INTRADAY_DRIFT_BY_SIDE+PREV_ATM_LEVEL"
STUDY_SETS = {"level": CANDIDATES, "path": PATH_CANDIDATES, "path_post_hoc": PATH_COMBOS,
              T3011_SET: (T3011_CANDIDATE, "SHORT_DATED", T3011_EXPLORATORY)}
NEAR_MONEY = 0.05           # |ln(K/S)| of the points that fit the spot beta and the intraday drift
ATM_BAND = 0.02             # |ln(K/S)| of the points that make a session's recorded ATM IV
PREV_ATM_MAX_DAYS = 7       # the previous session's ATM IV is used only this many calendar days back


class TimedVol:
    """A time-dependent IV: the base IV x exp(h(minutes after the scheduled open)), h linear between the fitted
    sample minutes, 0 before the first and flat after the last. ``at(ts)`` is the spot-callable IV of that minute
    (``_price`` prices bar by bar)."""
    __slots__ = ("base", "knots", "open_at")

    def __init__(self, base, h: dict, session: date) -> None:
        self.base, self.open_at = base, shared.session.session_open_at(session, any_day=True)
        self.knots = sorted((int(m), float(v)) for m, v in h.items())

    def drift(self, ts: datetime) -> float:
        if not self.knots or self.open_at is None:
            return 0.0
        m = (ts - self.open_at).total_seconds() / 60
        if m <= self.knots[0][0]:
            return self.knots[0][1] if m == self.knots[0][0] else 0.0
        for (m0, v0), (m1, v1) in zip(self.knots, self.knots[1:]):
            if m <= m1:
                return v0 + (v1 - v0) * (m - m0) / (m1 - m0)
        return self.knots[-1][1]

    def at(self, ts: datetime):
        return SurfaceVol(self.base, 1.0, {"a": self.drift(ts)}, "")


def _clip(y: float, lim: float = FIT_Y_CLIP) -> float:
    return max(-lim, min(lim, y))


def fit_spot_beta(points: list) -> dict:
    """SPOT_BETA: per class, ln(IV2 / IV1) = alpha + beta ln(S2 / S1) over consecutive observed points of the same
    contract and session, the first near the money. ``points``: (kind, contract key, session, ts, spot, observed IV,
    x) with x = ln(K/S). {kind: {"alpha", "beta", "n"}}; a class with fewer than MIN_FIT_POINTS pairs: no beta."""
    series: dict[tuple, list] = defaultdict(list)
    for kind, key, session, ts, spot, observed, x in points:
        series[(kind, key, session)].append((ts, spot, observed, x))
    rows: dict[str, list] = defaultdict(list)
    for (kind, _, _), pts in series.items():
        pts.sort()
        for (_, s1, o1, x1), (_, s2, o2, _) in zip(pts, pts[1:]):
            if abs(x1) <= NEAR_MONEY and o1 > 0 and o2 > 0 and s1 > 0 and s2 > 0:
                rows[kind].append((math.log(s2 / s1), _clip(math.log(o2 / o1))))
    out = {}
    for kind, pairs in sorted(rows.items()):
        if len(pairs) < MIN_FIT_POINTS:
            out[kind] = {"alpha": None, "beta": None, "n": len(pairs)}
            continue
        alpha, beta = _solve([[1.0, dx] for dx, _ in pairs], [y for _, y in pairs])
        out[kind] = {"alpha": round(alpha, 5), "beta": round(beta, 4), "n": len(pairs)}
    return out


def fit_intraday_drift(points: list) -> dict:
    """INTRADAY_DRIFT: per class and sample minute m (minutes after the open), the mean residual change of the
    observed IV from the first sample minute of the same near-the-money contract and session, net of the base's own
    path: ln(IV_m / IV_first) - ln(base_m / base_first). ``points``: (kind, contract key, session, minute, observed
    IV, base IV, x). {kind: {"h": {minute: mean}, "n": {minute: count}}}; a minute with fewer than MIN_FIT_POINTS
    changes gets no knot."""
    first = min(SAMPLE_MINUTES)
    series: dict[tuple, dict] = defaultdict(dict)
    for kind, key, session, minute, observed, base, x in points:
        series[(kind, key, session)][minute] = (observed, base, x)
    sums: dict[str, dict] = defaultdict(lambda: defaultdict(list))
    for (kind, _, _), by_min in series.items():
        start = by_min.get(first)
        if not start or abs(start[2]) > NEAR_MONEY or start[0] <= 0 or start[1] <= 0:
            continue
        for minute, (o, b, _) in by_min.items():
            if minute != first and o > 0 and b > 0:
                sums[kind][minute].append(_clip(math.log(o / start[0]) - math.log(b / start[1])))
    out = {}
    for kind, by_min in sorted(sums.items()):
        h = {first: 0.0, **{m: round(sum(v) / len(v), 5) for m, v in sorted(by_min.items())
                            if len(v) >= MIN_FIT_POINTS}}
        out[kind] = {"h": h if len(h) > 1 else {}, "n": {m: len(v) for m, v in sorted(by_min.items())}}
    return out


def session_atm_iv(points: list) -> dict:
    """PREV_ATM_LEVEL's input: {underlying: [(session, median observed IV of that session's points with |ln(K/S)| <=
    ATM_BAND)]} sorted by session. ``points``: (underlying, session, observed IV, x)."""
    found: dict[tuple, list] = defaultdict(list)
    for underlying, session, observed, x in points:
        if observed and observed > 0 and abs(x) <= ATM_BAND:
            found[(underlying, session)].append(observed)
    out: dict[str, list] = defaultdict(list)
    for (underlying, session), ivs in sorted(found.items()):
        out[underlying].append((session.isoformat(), round(median(ivs), 5)))
    return dict(out)


def previous_atm(atm: dict, underlying: str, session: date) -> float | None:
    """The latest recorded ATM IV of ``underlying`` from a session BEFORE ``session`` (point in time), at most
    PREV_ATM_MAX_DAYS calendar days back."""
    best = None
    for day, iv in atm.get(underlying) or []:
        d = date.fromisoformat(day)
        if d < session and (session - d).days <= PREV_ATM_MAX_DAYS:
            best = iv
    return best


def _level_ref(base):
    """(sigma0, ref) of the base IV: an IvPath's level and previous close, or a constant and no reference."""
    return (base.sigma0, base.ref) if isinstance(base, engine.IvPath) else (base, None)


def candidate_vol(name: str, params: dict, base, contract: Contract, session: date, kind: str, underlying: str):
    """The IV of candidate ``name`` (fitted ``params``) for one contract and session, from the configured ``base``;
    ``A+B`` = candidate A applied to candidate B's IV."""
    if "+" in name:
        outer, inner = name.split("+", 1)
        inner_vol = candidate_vol(inner, params, base, contract, session, kind, underlying)
        return candidate_vol(outer, params, inner_vol, contract, session, kind, underlying)
    if name in CANDIDATES:
        return surface_vol(base, contract, session, params[name], kind)
    sigma0, ref = _level_ref(base)
    if name in ("STICKY_STRIKE", "STICKY_MONEYNESS"):
        cell = (params[name] or {}).get(kind)
        if not cell:
            return base
        if name == "STICKY_MONEYNESS" or not ref:
            return SurfaceVol(sigma0, contract.strike, cell, "")
        return SurfaceVol(sigma0, contract.strike, cell, "")(ref)   # fixed at the strike: x0 = ln(K / ref)
    if name == "SPOT_BETA":
        beta = ((params[name] or {}).get(kind) or {}).get("beta")
        if beta is None or not isinstance(base, engine.IvPath):
            return base
        return engine.IvPath(base.sigma0, base.ref, -beta, base.floor, base.cap)
    if name in ("INTRADAY_DRIFT", "INTRADAY_DRIFT_BY_SIDE"):
        key = kind if name == "INTRADAY_DRIFT" else f"{kind}|{contract.option_type}"
        h = ((params[name] or {}).get(key) or {}).get("h")
        return TimedVol(base, h, session) if h else base
    if name == "PREV_ATM_LEVEL":
        level = previous_atm(params[name] or {}, underlying, session)
        if level is None:
            return base
        if isinstance(base, engine.IvPath):
            return engine.IvPath(min(max(level, base.floor), base.cap), base.ref, base.elasticity, base.floor,
                                 base.cap)
        return level
    raise ValueError(f"unknown candidate {name}")


def fit_candidates(points: list, fit_end: date, study_set: str) -> dict:
    """Every candidate of ``study_set`` fitted on the FIT part of the snapshot points (PREV_ATM_LEVEL is point in time
    on every session, no fit). ``points``: (session, kind, contract, spot bar, close, base vol, observed, underlying)."""
    fit = [p for p in points if p[6] and _part(p[0], fit_end) == "FIT"]
    if study_set == "level":   # every path set (path, path_post_hoc) shares the path fits below
        rows = [(kind, log_moneyness(spot.close, c.strike), dte_bucket(s, c.expiry),
                 math.log(observed / _sigma(vol, spot))) for s, kind, c, spot, _, vol, observed, _ in fit]
        return {name: fit_surface(rows, name) for name in CANDIDATES}, len(rows)
    strike_rows, money_rows, beta_rows, drift_rows, side_rows = [], [], [], [], []
    for s, kind, c, spot, _, vol, observed, _ in fit:
        sigma0, ref = _level_ref(vol)
        y = math.log(observed / sigma0)
        x = log_moneyness(spot.close, c.strike)
        money_rows.append((kind, x, "", y))
        strike_rows.append((kind, log_moneyness(ref, c.strike) if ref else x, "", y))
        beta_rows.append((kind, c.tradingsymbol, s, spot.ts, spot.close, observed, x))
        open_at = shared.session.session_open_at(s, any_day=True)
        if open_at:
            minute = int((spot.ts - open_at).total_seconds() // 60)
            drift_rows.append((kind, c.tradingsymbol, s, minute, observed, _sigma(vol, spot), x))
            side_rows.append((f"{kind}|{c.option_type}", c.tradingsymbol, s, minute, observed, _sigma(vol, spot), x))
    atm = session_atm_iv([(u, s, o, log_moneyness(spot.close, c.strike))
                          for s, _, c, spot, _, _, o, u in points if o])
    fitted = {"STICKY_STRIKE": fit_surface(strike_rows, "SKEW"), "STICKY_MONEYNESS": fit_surface(money_rows, "SKEW"),
              "SPOT_BETA": fit_spot_beta(beta_rows), "INTRADAY_DRIFT": fit_intraday_drift(drift_rows),
              "PREV_ATM_LEVEL": atm}
    if study_set == T3011_SET:
        fitted["INTRADAY_DRIFT_BY_SIDE"] = fit_intraday_drift(side_rows)
        fitted["SHORT_DATED"] = fit_surface([(kind, log_moneyness(spot.close, c.strike), dte_bucket(s, c.expiry),
                                              math.log(observed / _sigma(vol, spot)))
                                             for s, kind, c, spot, _, vol, observed, _ in fit], "SHORT_DATED")
    return fitted, len(fit)


def _part(session: date, fit_end: date) -> str:
    return "FIT" if session <= fit_end else "SCORE"


def study_points(ctx, minutes=SAMPLE_MINUTES, min_premium: float = MIN_PREMIUM, until: date | None = None
                 ) -> tuple[list, dict]:
    """The snapshot points of the study once, at the configured model's IV, and the skip counts."""
    skipped: dict[str, int] = defaultdict(int)
    points = []
    for und, kind, contract, b, spot, observed in _snapshot_points(ctx, minutes, min_premium, skipped, until):
        vol = und.iv(b.session, ctx.model)
        if vol is None:
            skipped["no model iv"] += 1
            continue
        points.append((b.session, kind, contract, spot, b.close, vol, observed, und.underlying))
    return points, skipped


def _plain(value):
    """What a value reads as after a JSON file (minute keys become text), so a frozen fit compares equal to a refit."""
    return json.loads(json.dumps(value, default=str))


def study_snapshot(ctx, fit_end: date, minutes=SAMPLE_MINUTES, min_premium: float = MIN_PREMIUM,
                   study_set: str = "level", collected: tuple | None = None, frozen: dict | None = None) -> dict:
    """The snapshot points once (configured model), the candidates of ``study_set`` fitted on the FIT part only, then
    every model scored on both parts: level error and IV gap by class / moneyness / days to expiry. ``collected``:
    points already read (``study_points``). ``frozen``: terms fixed earlier, scored instead of this run's refit, which
    is only compared with them."""
    points, skipped = collected if collected is not None else study_points(ctx, minutes, min_premium)
    params, fit_points = fit_candidates(points, fit_end, study_set)
    refit_matches = {k: _plain(params[k]) == v for k, v in frozen.items()} if frozen else None
    params = {**params, **(frozen or {})}
    names = STUDY_SETS[study_set]
    prev_atm = params.get("PREV_ATM_LEVEL") if any("PREV_ATM_LEVEL" in n for n in names) else None
    level_source: dict[str, int] = defaultdict(int)
    level: dict[str, list[float]] = defaultdict(list)
    iv_gap: dict[str, list[float]] = defaultdict(list)
    for session, kind, contract, spot, close, base, observed, underlying in points:
        part = _part(session, fit_end)
        if prev_atm is not None:
            level_source[f"{part}|{_level_source(prev_atm, underlying, session)}"] += 1
        money = moneyness_bucket(moneyness(spot.close, contract.strike, contract.option_type))
        dte = dte_bucket(session, contract.expiry)
        for name in (BASE, *names):
            vol = base if name == BASE else candidate_vol(name, params, base, contract, session, kind, underlying)
            priced = _price([spot], contract, vol, ctx.rate)[0].close
            sigma = _sigma(vol, spot)
            for key in (f"{part}|{name}", f"{part}|{name}|{kind}", f"{part}|{name}|{kind}|m={money}",
                        f"{part}|{name}|{kind}|dte={dte}"):
                level[key].append(priced / close - 1)
                if observed is not None:
                    iv_gap[key].append(100 * (sigma - observed))
    return {"points": len(points), "fit_points": fit_points, "skipped": dict(skipped), "surfaces": params,
            "refit_matches_frozen": refit_matches, "level_source": dict(level_source),
            "level_error": {k: _stats(v) for k, v in sorted(level.items())},
            "iv_gap_vol_points": {k: _stats(v) for k, v in sorted(iv_gap.items())}}


def _level_source(atm: dict, underlying: str, session: date) -> str:
    """Where a PREV_ATM_LEVEL price takes its level from: the recorded ATM IV, or the base's VIX ratio (labelled)."""
    return "LEVEL=PREV_ATM" if previous_atm(atm, underlying, session) is not None else "LEVEL=VIX_FALLBACK"


def study_trades(rows: list[dict], ctx, surfaces: dict, fit_end: date, study_set: str = "level") -> dict:
    """Every REAL_OPTION trade relabelled (flip_one) on the recorded bars and on each model's bars: per part (SCORE,
    and ALL_SESSIONS for reference) and group (ALL, INDEX / STOCK, CE / PE, family, family|class): the per-trade net
    gap model - recorded with the session-bootstrap interval, the summed nets, the same-outcome share and the return
    error over the holding."""
    real = sorted((r for r in rows if r.get("layer") == engine.REAL_OPTION and r.get("net_rupees") is not None),
                  key=lambda r: (r["symbol"], r["session"]))
    names = (BASE, *STUDY_SETS[study_set])
    labelled = study_set == T3011_SET   # the forward test counts the trades priced on the fallback level
    skipped: dict[str, int] = defaultdict(int)
    groups: dict[str, list[dict]] = defaultdict(list)
    reproduced = total = 0
    und: _Underlying | None = None
    for row in real:
        if und is None or und.underlying != row["symbol"]:
            und = _Underlying(ctx, row["symbol"])
        kind = kind_of(row["symbol"], ctx.config)
        models = {BASE: lambda vol, contract, session: vol,
                  **{n: (lambda vol, contract, session, n=n: candidate_vol(n, surfaces, vol, contract, session, kind,
                                                                          row["symbol"]))
                     for n in names[1:]}}
        got = flip_one(ctx, row, und, ctx.cache.option_minutes(row["contract"]), models=models)
        if isinstance(got, str):
            skipped[got] += 1
            continue
        if got["recorded"].get("net_rupees") is None or any(got[n].get("net_rupees") is None for n in names):
            skipped["unlabelled on the matched minutes"] += 1
            continue
        total += 1
        reproduced += got["reproduced"]
        item = {"session": row["session"], "recorded": got["recorded"]["net_rupees"],
                "outcome": got["recorded"]["outcome"], **{n: got[n] for n in names},
                "return_error": got["return_error"]}
        for part in (_part(date.fromisoformat(row["session"]), fit_end), "ALL_SESSIONS"):
            source = (_level_source(surfaces["PREV_ATM_LEVEL"], row["symbol"], date.fromisoformat(row["session"]))
                      if labelled else None)
            for key in ("ALL", kind, row["side"], f"{kind}|{row['side']}", row["family"], f"{row['family']}|{kind}",
                        *((source,) if source else ())):
                groups[f"{part}|{key}"].append(item)
    cells, session_gaps = {}, {}
    for key, items in sorted(groups.items()):
        cell = {"n": len(items), "recorded_net_rupees": round(sum(i["recorded"] for i in items), 2)}
        for n in names:
            diffs: dict[str, list[float]] = defaultdict(list)
            for i in items:
                diffs[i["session"]].append(i[n]["net_rupees"] - i["recorded"])
            if key == "SCORE|ALL":
                session_gaps[n] = dict(diffs)
            mean, ci, p = _paired_bootstrap(dict(diffs))
            ret = [i["return_error"][n] for i in items if n in i["return_error"]]
            cell[n] = {"net_rupees": round(sum(i[n]["net_rupees"] for i in items), 2),
                       "per_trade_gap_rupees": mean, "gap_ci95": ci, "gap_p": p,
                       "same_outcome_share": round(sum(i[n]["outcome"] == i["outcome"] for i in items) / len(items), 3),
                       "return_error_pct_points": _stats(ret)}
        cells[key] = cell
    return {"trades": total, "reproduced": reproduced, "skipped": dict(skipped), "groups": cells,
            "score_session_gaps": session_gaps}


def study_verdict(snapshot: dict, trades: dict, names=CANDIDATES) -> dict:
    """The decision rule written before scoring (SCORE part): a candidate is RECOMMENDED only if the ALL per-trade gap
    and the ALL median absolute level error both shrink and no class (INDEX / STOCK) gets worse on either (a class
    with fewer than MIN_JUDGED_TRADES held-out trades on level only). Also the worsened cells (n >= MIN_CELL_POINTS)."""
    lv, groups = snapshot.get("level_error") or {}, trades.get("groups") or {}

    def level(name, key=""):
        return (lv.get(f"SCORE|{name}{key}") or {}).get("median_abs")

    def gap(name, key):
        v = ((groups.get(f"SCORE|{key}") or {}).get(name) or {}).get("per_trade_gap_rupees")
        return abs(v) if v is not None else None

    out = {}
    for name in names:
        checks, reasons = [], []

        def check(label, new, old):
            ok = new is not None and old is not None and new < old if label.startswith("ALL") else \
                new is None or old is None or new <= old
            checks.append(ok)
            if not ok:
                reasons.append(f"{label}: {new} vs base {old}")

        check("ALL per-trade gap |Rs|", gap(name, "ALL"), gap(BASE, "ALL"))
        check("ALL level median abs", level(name), level(BASE))
        for kind in ("INDEX", "STOCK"):
            check(f"{kind} level median abs", level(name, f"|{kind}"), level(BASE, f"|{kind}"))
            if (groups.get(f"SCORE|{kind}") or {}).get("n", 0) >= MIN_JUDGED_TRADES:
                check(f"{kind} per-trade gap |Rs|", gap(name, kind), gap(BASE, kind))
        worse = []
        prefix = f"SCORE|{name}|"
        for key, cell in lv.items():
            if key.startswith(prefix) and cell.get("n", 0) >= MIN_CELL_POINTS:
                base = lv.get(f"SCORE|{BASE}|{key[len(prefix):]}") or {}
                if base.get("n") and cell["median_abs"] - base["median_abs"] > WORSE_CELL:
                    worse.append(f"{key[len(prefix):]} {100 * base['median_abs']:.1f}% -> "
                                 f"{100 * cell['median_abs']:.1f}%")
        out[name] = {"recommended": all(checks), "failed": reasons, "worse_cells": worse}
    return out


def premium_study(rows: list[dict], ctx, fit_end: date, study_set: str = "level") -> dict:
    snapshot = study_snapshot(ctx, fit_end, study_set=study_set)
    trades = study_trades(rows, ctx, snapshot["surfaces"], fit_end, study_set)
    return {"fit_end": fit_end.isoformat(), "study_set": study_set, "candidates": list(STUDY_SETS[study_set]),
            "snapshot": snapshot, "trades": trades,
            "verdict": study_verdict(snapshot, trades, STUDY_SETS[study_set]), "model_base": ctx.model.get("iv_model"),
            "label": "RESEARCH: candidate premium models vs recorded Kite option premiums; no setting changed"}


# ── T-3011: the forward test, fixed in core/backtest/studies/t3011_premium_forward_preregistration.json ─────────────

T3011_PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3011_premium_forward_preregistration.json"
T3011_DIGEST = "2ac4679b8165d37f"     # holdout_once.digest of the committed file: another text is another study
T3011_FIT_END, T3011_SCORE_END = date(2026, 11, 4), date(2026, 11, 24)
T3011_FROZEN = ("INTRADAY_DRIFT", "INTRADAY_DRIFT_BY_SIDE", "SHORT_DATED")
T3011_MIN_SESSIONS = 8                # the session count the T-2998 rule was first used on
T3011_FIT_FILE = "t3011_fit.json"


def _prereg_checked(prereg: Path, digest: str = T3011_DIGEST) -> None:
    from backtest.core import holdout_once
    if holdout_once.digest(prereg) != digest:
        raise SystemExit(f"{prereg.name} is not the committed pre-registration ({digest}); refused")


def t3011_fit(ctx, out_dir: Path, prereg: Path = T3011_PREREG, digest: str = T3011_DIGEST) -> dict:
    """Freeze the terms once, from the sessions up to the fit end only (a later bar is dropped before it is read)."""
    _prereg_checked(prereg, digest)
    path = out_dir / T3011_FIT_FILE
    if path.exists():
        raise SystemExit(f"{path} exists: the fit is frozen once; refused")
    points, skipped = study_points(ctx, until=T3011_FIT_END)
    params, fit_points = fit_candidates(points, T3011_FIT_END, T3011_SET)
    frozen = {"fit_end": T3011_FIT_END.isoformat(), "prereg_digest": digest, "fit_points": fit_points,
              "points": len(points), "skipped": dict(skipped), "base_model": _plain(ctx.model),
              "last_session_read": max((p[0] for p in points), default=T3011_FIT_END).isoformat(),
              "terms": _plain({k: params[k] for k in T3011_FROZEN})}
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(frozen, indent=2), encoding="utf-8")
    return frozen


def t3011_sessions() -> list[date]:
    """The score sessions from the one calendar (5 - 24 Nov 2026: 13 sessions, the last Mon 23 Nov; 24 Nov is a holiday)."""
    sched, day, out = shared.session.load(), T3011_FIT_END + timedelta(days=1), []
    while day <= T3011_SCORE_END:
        if sched.day_state(day) == "OPEN":
            out.append(day)
        day += timedelta(days=1)
    return out


def t3011_refusal(point_sessions: set, trade_sessions: set) -> str | None:
    """Why the score must not be read yet (nothing spent), else None."""
    sessions = t3011_sessions()
    last = sessions[-1]
    if last not in point_sessions:
        return f"no recorded option snapshot of the last score session {last}"
    if last not in trade_sessions:
        return f"the trades file holds no trade of the last score session {last}: it needs a backtest rebuild"
    held = len(trade_sessions & set(sessions))
    if held < T3011_MIN_SESSIONS:
        return f"only {held} score sessions hold a trade, below {T3011_MIN_SESSIONS}"
    return None


def abs_gap_shrink_p(base: dict, cand: dict, draws: int = 5000, seed: int = 3011) -> float:
    """One-sided paired session-bootstrap p of 'the candidate's |mean per-trade gap| is not smaller than the base's'.
    ``base`` / ``cand``: {session: [per-trade gaps]}. REPORT ONLY: the rule has no noise bar."""
    import numpy as np
    days = sorted(set(base) & set(cand))
    if not days:
        return 1.0
    b = np.array([sum(base[d]) for d in days], dtype=float)
    c = np.array([sum(cand[d]) for d in days], dtype=float)
    n = np.array([len(base[d]) for d in days], dtype=float)
    w = np.random.default_rng(seed).multinomial(len(days), np.full(len(days), 1.0 / len(days)), size=draws).astype(float)
    count = np.maximum(w @ n, 1.0)
    return (1 + int((np.abs((w @ c) / count) >= np.abs((w @ b) / count)).sum())) / (draws + 1)


def t3011_score(rows: list[dict], ctx, out_dir: Path, prereg: Path = T3011_PREREG, digest: str = T3011_DIGEST) -> dict:
    """Score the frozen terms on the score sessions once, by T-2998's rule. Written, then the read is marked spent."""
    from backtest.core import holdout_once
    from backtest.tools.calibration_fits import holm
    _prereg_checked(prereg, digest)
    marker = holdout_once.marker(prereg, out_dir)
    if marker.exists():
        raise SystemExit(f"the score of {prereg.name} is already spent ({marker.key}); refused")
    path = out_dir / T3011_FIT_FILE
    if not path.is_file():
        raise SystemExit(f"{path} is missing: run --t3011 fit first; refused")
    frozen = json.loads(path.read_text(encoding="utf-8"))
    if frozen.get("base_model") != _plain(ctx.model):
        raise SystemExit("the configured base model differs from the one frozen at the fit: a new pre-registration; "
                         "refused")
    collected = study_points(ctx, until=T3011_SCORE_END)
    rows = [r for r in rows if date.fromisoformat(r["session"]) <= T3011_SCORE_END]
    why = t3011_refusal({p[0] for p in collected[0]}, {date.fromisoformat(r["session"]) for r in rows})
    if why:
        raise SystemExit(f"T-3011 score refused, nothing spent: {why}")
    snapshot = study_snapshot(ctx, T3011_FIT_END, study_set=T3011_SET, collected=collected, frozen=frozen["terms"])
    trades = study_trades(rows, ctx, snapshot["surfaces"], T3011_FIT_END, T3011_SET)
    names = STUDY_SETS[T3011_SET]
    verdict = study_verdict(snapshot, trades, names)
    gaps = trades["score_session_gaps"]
    judged = [n for n in names if n != T3011_EXPLORATORY]
    p_values = {n: abs_gap_shrink_p(gaps.get(BASE) or {}, gaps.get(n) or {}) for n in judged}
    adjusted = holm(p_values)
    for n in judged:
        verdict[n]["report_only"] = {"p_abs_gap_not_smaller": p_values[n], "p_holm": adjusted[n][0]}
    side = verdict[T3011_EXPLORATORY]
    side.update(rule_would_pass=side["recommended"], recommended=False,
                failed=["EXPLORATORY: reported only", *side["failed"]])
    study = {"fit_end": T3011_FIT_END.isoformat(), "score_end": T3011_SCORE_END.isoformat(), "study_set": T3011_SET,
             "prereg_digest": digest, "candidates": list(names), "snapshot": snapshot, "trades": trades,
             "verdict": verdict, "model_base": ctx.model.get("iv_model"),
             "label": "RESEARCH: forward test of premium model candidates; no setting changed"}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "t3011_score.json").write_text(json.dumps(study, indent=2), encoding="utf-8")
    header = (f"T-3011 forward test, pre-registration {prereg.name} ({digest}). RESEARCH; no setting changed.\n"
              f"Report only, p that |ALL gap| did not shrink: {p_values}; Holm "
              f"{ {n: adjusted[n][0] for n in judged} }.\nRefit equal to the frozen terms: "
              f"{snapshot['refit_matches_frozen']}. Level source of the points: {snapshot['level_source']}.")
    (out_dir / "t3011_score.txt").write_text(study_text(study, header), encoding="utf-8")
    marker.write_text(json.dumps({"study": "T-3011 premium forward test", "ticket": "T-3011",
                                  "sessions": [d.isoformat() for d in t3011_sessions()]}))
    return study


def _fitted_lines(name: str, fitted: dict) -> list[str]:
    if name == "PREV_ATM_LEVEL":
        days = sum(len(v) for v in fitted.values())
        return [f"  {name:16s} point in time: {len(fitted)} underlyings, {days} underlying-sessions with a recorded "
                f"ATM IV (|ln K/S| <= {ATM_BAND})"]
    out = []
    for kind, c in fitted.items():
        if name in CANDIDATES or name.startswith("STICKY"):
            d = " ".join(f"{b}:{t:+.3f}" for b, t in (c.get("d") or {}).items())
            out.append(f"  {name:16s} {kind:5s} n {c['n']:6d}  a {c['a']:+.3f} b {c['b']:+.3f} c {c['c']:+.3f}"
                       + (f"  d {d}" if d else ""))
        elif name == "SPOT_BETA":
            out.append(f"  {name:16s} {kind:5s} pairs {c['n']:6d}  beta {c['beta']}  alpha {c['alpha']}"
                       + (f"  (elasticity -beta = {-c['beta']:+.2f})" if c.get("beta") is not None else ""))
        else:
            h = " ".join(f"{m}:{v:+.3f}" for m, v in c["h"].items())
            out.append(f"  {name:16s} {kind:5s} h(min after open) {h or 'none'}  n {c['n']}")
    return out


def study_text(study: dict, header: str = "") -> str:
    snap, trades, verdict = study["snapshot"], study["trades"], study["verdict"]
    lv, ivg, groups = snap["level_error"], snap["iv_gap_vol_points"], trades["groups"]
    cands = tuple(study.get("candidates") or CANDIDATES)
    names = (BASE, *cands)

    def gap(part, key, n):
        c = (groups.get(f"{part}|{key}") or {}).get(n) or {}
        return (f"Rs {c['per_trade_gap_rupees']:+.0f} {tuple(c['gap_ci95']) if c.get('gap_ci95') else ''}"
                if c.get("per_trade_gap_rupees") is not None else "-")

    lines = [header.rstrip(), "", "TOOL VERDICT (held-out part: sessions after " + study["fit_end"] + ")", "=" * 100]
    for n in cands:
        v = verdict[n]
        lines.append(f"- {n}: {'RECOMMENDED' if v['recommended'] else 'not recommended'}"
                     + (f" (fails: {'; '.join(v['failed'])})" if v["failed"] else ""))
    lines.append(f"  per-trade net gap model - recorded, ALL held-out trades (n "
                 f"{(groups.get('SCORE|ALL') or {}).get('n', 0)}): " + ", ".join(f"{n} {gap('SCORE', 'ALL', n)}"
                                                                                  for n in names))
    lines.append("  median abs level error, held out: " + ", ".join(
        f"{n} {_pct(lv.get(f'SCORE|{n}'), 'median_abs')} (signed {_pct(lv.get(f'SCORE|{n}'))})" for n in names))
    lines += ["", f"1. FITTED TERMS (FIT part, {snap['fit_points']} points with an observed IV)", "=" * 100]
    for n in dict.fromkeys(part for c in cands for part in c.split("+")):   # a combination's parts
        lines += _fitted_lines(n, snap["surfaces"].get(n) or {})
    for part in ("SCORE", "FIT"):
        lines += ["", f"2{'a' if part == 'SCORE' else 'b'}. LEVEL ERROR, {part} part (median signed / median abs, "
                  "IV gap vp; per model)", "=" * 100]
        for kind in ("INDEX", "STOCK"):
            cells = [""] + [f"|m={m}" for _, _, m in MONEYNESS] + [f"|dte={d}" for _, _, d in DTE]
            for cell in cells:
                head = lv.get(f"{part}|{BASE}|{kind}{cell}") or {}
                if not head.get("n"):
                    continue
                row = "  ".join(f"{_pct(lv.get(f'{part}|{n}|{kind}{cell}')):>7s}/"
                                f"{_pct(lv.get(f'{part}|{n}|{kind}{cell}'), 'median_abs'):>6s} "
                                f"{_vp(ivg.get(f'{part}|{n}|{kind}{cell}')):>6s}" for n in names)
                lines.append(f"  {kind + cell:16s} n {head['n']:6d}  {row}")
        lines.append("  columns: " + ", ".join(names))
    for part in ("SCORE", "ALL_SESSIONS"):
        lines += ["", f"3{'a' if part == 'SCORE' else 'b'}. TRADES, {part}: per-trade net gap (model - recorded, Rs, "
                  "95 % session bootstrap) and return error over the holding (median % points)", "=" * 100]
        for key, c in groups.items():
            if not key.startswith(part + "|"):
                continue
            ret = "  ".join(f"{n} {c[n]['return_error_pct_points'].get('median', 0):+.2f}" for n in names
                            if c[n]["return_error_pct_points"].get("n"))
            lines.append(f"  {key[len(part) + 1:]:26s} n {c['n']:4d} recorded Rs {c['recorded_net_rupees']:+,.0f}")
            lines.append("      gap  " + "  ".join(f"{n} {gap(part, key[len(part) + 1:], n)}" for n in names))
            lines.append("      ret  " + ret)
    lines += ["", "4. CELLS WORSE THAN THE BASE MODEL (held out, median abs level error up > 1 point, n >= 30)",
              "=" * 100]
    for n in cands:
        lines.append(f"  {n}: " + ("; ".join(verdict[n]["worse_cells"]) or "none"))
    lines += ["", f"trades relabelled {trades['trades']} (reproduce the trades file's net: {trades['reproduced']}); "
              f"skipped: snapshot {snap['skipped']}, trades {trades['skipped']}"]
    return "\n".join(lines) + "\n"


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
    parser.add_argument("--trades", help="the backtest's trades file (not read by --t3011 fit)")
    parser.add_argument("--root")
    parser.add_argument("--out", required=True)
    parser.add_argument("--text", help="also write the plain-text report here (method header from --header)")
    parser.add_argument("--header", help="a text file put above the report (the method, written first)")
    parser.add_argument("--study-set", choices=sorted(STUDY_SETS), default="level",
                        help="with --study-fit-end: the level candidates (skew, days to expiry) or the path candidates "
                             "(sticky strike / moneyness, spot beta, intraday drift, previous session's ATM IV) or the "
                             "post-hoc combinations of path candidates (path_post_hoc: exploratory, not a test)")
    parser.add_argument("--study-fit-end", type=date.fromisoformat,
                        help="T-2998: run the premium model study instead (fit on sessions up to this date, score on "
                             "the later ones)")
    parser.add_argument("--t3011", choices=("fit", "score"),
                        help="T-3011: freeze the forward test's terms, or read its score once (next to --out)")
    args = parser.parse_args(argv)
    if args.t3011 != "fit" and not args.trades:
        parser.error("--trades is required")
    config = load_config()
    root = Path(args.root) if args.root else data_root(config)
    rows = []
    if args.t3011 != "fit":
        with open(args.trades, encoding="utf-8") as handle:
            for line in handle:
                if '"REAL_OPTION"' in line:
                    rows.append(json.loads(line))
    cache = Cache(root, config)
    ctx = engine.Context(config, cache)
    if args.t3011 == "fit":
        got = t3011_fit(ctx, Path(args.out).parent)
        print(json.dumps({k: got[k] for k in ("fit_end", "last_session_read", "fit_points", "points")}))
        return 0
    if args.t3011 == "score":
        got = t3011_score(rows, ctx, Path(args.out).parent)
        print(json.dumps({n: v["recommended"] for n, v in got["verdict"].items()}))
        return 0
    header = Path(args.header).read_text(encoding="utf-8") if args.header else ""
    if args.study_fit_end:
        study = premium_study(rows, ctx, args.study_fit_end, args.study_set)
        Path(args.out).write_text(json.dumps(study, indent=2), encoding="utf-8")
        if args.text:
            Path(args.text).write_text(study_text(study, header), encoding="utf-8")
        print(json.dumps({n: v["recommended"] for n, v in study["verdict"].items()}))
        return 0
    report = {"snapshot": snapshot_benchmark(ctx), "trades": benchmark(rows, cache, config),
              "flip": flip_benchmark(rows, ctx), "model_new": ctx.model.get("iv_model"),
              "label": "RESEARCH: MODELLED vs recorded Kite option premiums; no setting changed"}
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.text:
        Path(args.text).write_text(text_report(report, header), encoding="utf-8")
    print(json.dumps({k: report[k].get("points", report[k].get("trades")) for k in ("snapshot", "trades", "flip")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
