"""The studied alert channel against OUR data: the orchestration of the research (R-117 follow-up, T-3974). RESEARCH,
SIMULATED, UNCALIBRATED, development reading only: nothing here changes an alert, a card, a gate or a setting.

    python -m backtest.research.channel_study audit  --audit <dir> --out <dir>
    python -m backtest.research.channel_study run    --audit <dir> --data <data root copy> --out <dir> [--workers 8]
    python -m backtest.research.channel_study report --out <dir>

Needs the Windows ``.venv-win`` python with ``PYTHONPATH=core``, off-market, on a READ-ONLY COPY of the data root
(``local-data/volume-backup/<day>/replay-data/data``, docs/COMMANDS.md). Real posts never leave the audit folder: the
outputs are aggregates, one row per rule signal, and per-idea numbers keyed by the audit's own ids (no text).

``run`` has two kinds of work per symbol, from the 1-minute bars (2016 to the last session held; sessions before
``history_from`` are warm-up only, owner 13 Nov 2026):
1. the channel's OWN ideas on that symbol: what the underlying did after the idea's minute (recorded prices, no option
   model), against the same side at the same minute on the symbol's other sessions of that year, and the idea's contract
   replayed on a MODELLED premium path (their plan from their own stop and targets);
2. for the symbols of the rule universe: every registered rule (``channel_rules.REGISTRY``) on every session, its contract
   (ATM, the registered expiry rule), and every registered plan (``channel_plan.plan_grid``) on the MODELLED premium path.

The rule signals are stored one row per signal with a result vector over the plan grid, so every table of the report is a
slice of one pre-registered run (``trials`` = rules x plans, counted for the deflated Sharpe).
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import numpy as np

from backtest.research import channel_audit as au
from backtest.research import channel_plan as cp
from backtest.research import channel_rules as cr
from backtest.research import execution as ex
from shared.session import IST

SPLIT = date(2024, 1, 1)         # development (in sample) before, out of sample from: the channel's own era (Mar 2024 on)
INDEX_UNIVERSE = ("NIFTY", "BANKNIFTY")
STOCK_UNIVERSE = ("TRENT", "BAJFINANCE", "PERSISTENT", "INDIGO", "EICHERMOT", "CDSL", "APOLLOHOSP", "HAL", "COFORGE", "TECHM",
                  "POLYCAB", "TITAN", "HEROMOTOCO", "HINDZINC", "BHARTIARTL", "VOLTAS", "M&M", "SIEMENS", "JSWSTEEL",
                  "GRASIM", "SHRIRAMFIN", "DIXON", "INDHOTEL", "HINDALCO", "BAJAJ-AUTO", "CGPOWER", "LODHA", "AXISBANK",
                  "UPL", "BEL", "SBIN", "VEDL", "LT", "INFY", "AUROPHARMA", "ABB", "CHOLAFIN", "DIVISLAB", "MUTHOOTFIN",
                  "RELIANCE")
MIN_TRADES, MIN_SESSIONS = 100, 50     # no verdict on a cell below this (UNCALIBRATED convention)
INDEX_MIN_DTE_DAYS, STOCK_MIN_DTE_DAYS = 1, 5   # the registered expiry rule: nearest expiry at least this many calendar days away
REAL_FROM = date(2026, 10, 15)         # first session of our recorded option bars
REAL_PLANS = ("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD", "S25_CHAN_NOBOOK_EOD", "LADDER_NIFTY_RUNNER",
              "LADDER_STOCK_OPTION_RUNNER", "S15_TIGHT_BOOK50_H45")


def is_index_name(name: str) -> bool:
    return name in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")


# ------------------------------------------------------------------------------------------------------------ audit

def load_audit(folder: Path) -> dict:
    j = lambda n: json.loads((Path(folder) / n).read_text(encoding="utf-8"))
    return {"trades": j("trades.json"), "posts": j("posts.json"), "verified": j("verified.json")["rows"],
            "charts": j("charts.json")}


def audit_report(audit: dict) -> dict:
    """The channel as numbers (task 1): no bars needed. Segments: instrument x side, the audit's setup letter, era."""
    trades = audit["trades"]
    ctx = {r["id"]: r["underlying_context"] for r in audit["verified"]}
    opts = [t for t in trades if au.option_idea(t)]
    seg = lambda t: f"{au.instrument(t)}|{t['side']}"
    setup = lambda t: (ctx.get(t["id"], {}).get("setup") or "unread")[:1]
    out = {"label": au.LABEL, "ideas": len(trades), "option_ideas": len(opts),
           "by_instrument_side": {k: len(v) for k, v in au.group(trades, seg).items()},
           "by_year_instrument_side": au.by_year_side(trades),
           "post_kinds": dict(__import__("collections").Counter(p["kind"] for p in audit["posts"])),
           "setup_counts": {k: len(v) for k, v in au.group(opts, setup).items()}}
    def block(rows):
        return {"geometry": au.geometry_summary(rows), "lifecycle": au.lifecycle(rows), "outcomes": au.outcome_summary(rows),
                "outcomes_final_leg": au.outcome_summary(rows, "final"), "outcomes_first_leg": au.outcome_summary(rows, "first"),
                "time_profile": au.time_profile(rows)}
    out["all_options"] = block(opts)
    out["segments"] = {k: block(v) for k, v in au.group(opts, seg).items() if len(v) >= 10}
    out["by_setup"] = {k: block(v) for k, v in au.group(opts, setup).items()}
    out["by_setup_instrument"] = {k: block(v) for k, v in au.group(opts, lambda t: f"{setup(t)}|{au.instrument(t)}").items() if len(v) >= 20}
    out["by_era"] = {k: block(v) for k, v in au.group(opts, lambda t: t["era"]).items()}
    out["by_year"] = {k: block(v) for k, v in au.group(opts, lambda t: t["idea_time"][:4]).items()}
    def feat(name):
        return lambda t: ctx.get(t["id"], {}).get(name)
    q = au.quartiles
    out["context"] = {
        "dte_index": q([feat("dte")(t) for t in opts if t.get("is_index") and feat("dte")(t) is not None]),
        "dte_stock": q([feat("dte")(t) for t in opts if not t.get("is_index") and feat("dte")(t) is not None]),
        "otm_pct": q([feat("otm_pct")(t) for t in opts if feat("otm_pct")(t) is not None]),
        "index_zero_dte_share": None, "minutes_from_open": q([feat("minutes_from_open")(t) for t in opts if feat("minutes_from_open")(t) is not None]),
    }
    idx_dte = [feat("dte")(t) for t in opts if t.get("is_index") and feat("dte")(t) is not None]
    out["context"]["index_zero_dte_share"] = round(sum(1 for d in idx_dte if d == 0) / len(idx_dte), 4) if idx_dte else None
    out["context_by_setup"] = {s: {k: q([feat(k)(t) for t in rows if feat(k)(t) is not None])
                                   for k in ("spot_vs_pdh_pct", "from_day_low_pct", "from_day_high_pct", "day_change_pct", "minutes_from_open")}
                               for s, rows in au.group(opts, setup).items()}
    out["verified_57"] = au.verified_summary(audit["verified"])
    mine = [r for r in audit["verified"] if (r.get("our_alerts") or {}).get("status") == "checked"]
    near = [(r, a) for r in mine for a in (r["our_alerts"].get("ours_within_15min") or [])]
    out["our_alerts_overlap"] = {
        "ideas_with_our_alert_history_that_day": len(mine),
        "ideas_with_an_alert_of_ours_within_15_min": len({r["id"] for r, _a in near}),
        "same_side": len({r["id"] for r, a in near if a.get("same_side")}),
        "minutes_ours_vs_theirs": au.quartiles([a.get("minutes_vs_theirs") for _r, a in near]),
        "ours_earlier_share": round(sum(1 for _r, a in near if (a.get("minutes_vs_theirs") or 0) < 0) / len(near), 4) if near else None,
        "our_alert_status": dict(__import__("collections").Counter(a.get("status") for _r, a in near)),
        "note": "audit overlap data: the idea days our alert history covers (15 Oct - 17 Nov 2026); minutes < 0 = ours came first"}
    out["charts"] = {"summary": audit["charts"].get("summary"), "note": "chart reads are the audit's own words; not copied"}
    return out


# ------------------------------------------------------------------------------------------------- per-symbol work

def _worker_init(data_root: str) -> None:
    os.environ["MIA_BACKTEST_DATA_DIR"] = data_root


def _engine():
    from backtest.core import engine as E
    return E


def iv_for(vol):
    """The engine's IV (a float or an ``IvPath``) as a vector function."""
    if hasattr(vol, "sigma0"):
        return cp.iv_path(vol.sigma0, vol.ref, vol.elasticity, vol.floor, vol.cap)
    return cp.iv_const(float(vol))


def dte_days(session: date, expiry: date) -> int:
    return (expiry - session).days


def pick_expiry(expiries: list[date], session: date, is_index: bool) -> date | None:
    least = INDEX_MIN_DTE_DAYS if is_index else STOCK_MIN_DTE_DAYS
    return next((e for e in expiries if (e - session).days >= least), None)


class Symbol:
    """One underlying's bars and the engine inputs the research reads (daily, VIX, IV, lots, ticks)."""

    def __init__(self, underlying: str, data_root: str):
        from backtest.core import load_config
        from backtest.core.data import Cache, intraday_bars
        E = _engine()
        self.E, self.underlying = E, underlying
        self.cfg = load_config()
        self.data_root = data_root
        self.cache = Cache(Path(data_root), self.cfg)
        self.ctx = E.Context(self.cfg, self.cache)
        self.symbol = E.nse_symbol(underlying, self.cfg)
        raw, _filled = intraday_bars(self.cache, "minute", self.symbol)
        self.sessions = cr.session_arrays([(b.ts, b.open, b.high, b.low, b.close) for b in raw])
        del raw
        self.days = cr.build_days(self.sessions)
        self.by_session = {d.session: d for d in self.days}
        self.daily = self.cache.daily(self.symbol)
        self.is_index = is_index_name(underlying)
        self._costs: dict = {}
        from option_charges import backtest_costs, load_costs
        self._base_costs = backtest_costs(load_costs())
        self.current_lot = 1 if self.is_index else None
        self._iv: dict = {}

    def costs_on(self, session: date) -> dict:
        if session not in self._costs:
            from option_charges import schedule_for
            self._costs[session] = schedule_for(self._base_costs, session)[0]
        return self._costs[session]

    def iv_on(self, session: date):
        if session not in self._iv:
            E = self.E
            days = [b.session for b in self.daily]
            before = self.daily[:bisect_left(days, session)]
            market, vix = E.iv_inputs(self.ctx, session)
            found = E.modelled_iv(before, market, vix, self.ctx.model)
            self._iv[session] = None if found is None else (iv_for(found[0]), E.iv_level(found[0]), found[1],
                                                            (vix[-1].close if vix else None))
        return self._iv[session]

    def member(self, session: date) -> bool:
        return bool(self.E.fo_member(self.ctx, self.underlying, session)[0])

    def spec_for(self, session: date, spot: float, side: str, expiry: date | None = None, strike: float | None = None):
        """(OptionSpec, expiries) of the registered contract at ``session`` (ATM, the registered expiry rule), or of a stated
        ``expiry`` / ``strike`` (a channel idea's own contract); None when a lot, a step or an expiry instant is unknown."""
        E, ctx = self.E, self.ctx
        expiries = E.modelled_expiries(self.underlying, session, ctx.model)
        e = expiry or pick_expiry(expiries, session, self.is_index)
        if e is None:
            return None, expiries
        lot_of = E.lot_reader(self.underlying, session, ctx.model, self.current_lot)
        lot = lot_of(e)
        if lot is None:
            return None, expiries
        listed = lambda: E.listed_at_open(ctx, self.underlying, session)
        ref = self.by_session[session].pdc or spot
        step, _basis = E.strike_step(self.underlying, session, ref, spot, ctx.model, listed)
        tick, _tb = E.option_tick(session, spot, listed)
        k = float(strike) if strike else float(E.atm_strike(spot, step))
        import shared.session
        from shared.contracts.option_contract import is_index as _is_index
        exp_ts = shared.session.option_expiry_at(e, index=_is_index(self.underlying)).timestamp()
        return cp.OptionSpec(self.underlying, side, k, e, exp_ts, int(lot[0]), float(tick)), expiries


def friction_half(underlying: str, premium: float, at: datetime, moneyness: str | None = "ATM+-1%"):
    from option_charges import friction_for
    cell = friction_for(underlying, premium, at, moneyness)
    return None if cell is None else ex.half_spread(cell, ex.MODELS["base"])


def contract_names(spec: cp.OptionSpec) -> list[str]:
    """The Kite tradingsymbols a contract can carry: the weekly form (yy, one month character, dd) and the monthly form."""
    from shared.contracts.kite_names import format_strike
    e, k = spec.expiry, format_strike(spec.strike)
    mc = {10: "O", 11: "N", 12: "D"}.get(e.month, str(e.month))
    return [f"{spec.underlying}{e:%y}{mc}{e:%d}{k}{spec.side}", f"{spec.underlying}{e:%y}{e:%b}".upper() + f"{k}{spec.side}"]


def real_path(data_root: str, spec: cp.OptionSpec, session: date, from_min: int) -> dict | None:
    """OUR recorded 1-minute option bars of the contract (REAL_OPTION) from the entry minute to the end of the session and
    the next one, as the arrays ``plan_trade`` reads; None when the contract was not recorded."""
    import gzip
    for name in contract_names(spec):
        f = Path(data_root) / "universe" / "options_minute" / f"{name}.json.gz"
        if not f.is_file():
            continue
        try:
            rows = json.loads(gzip.open(f, "rt", encoding="utf-8").read()).get("candles") or []
        except (OSError, ValueError, EOFError):
            continue
        t, o, h, l, c = [], [], [], [], []
        base = cr.day_epoch(session) + from_min * 60.0
        for r in rows:
            ts = datetime.fromisoformat(str(r[0])[:-2] + ":" + str(r[0])[-2:]).timestamp() if len(str(r[0])) > 6 else None
            if ts is None or ts < base:
                continue
            t.append(ts); o.append(float(r[1])); h.append(float(r[2])); l.append(float(r[3])); c.append(float(r[4]))
        if len(o) >= 3:
            return {"t": t, "o": o, "h": h, "l": l, "c": c, "name": name}
    return None


def next_session(sym: Symbol, session: date) -> date | None:
    keys = sorted(sym.by_session)
    i = bisect_left(keys, session)
    return keys[i + 1] if i + 1 < len(keys) and keys[i] == session else None


def trade_columns(plans: dict) -> list[str]:
    return list(plans)


def run_signal(sym: Symbol, day: cr.Day, sig: cr.Signal, plans: dict, k_fill: int, iv_state, rate: float) -> dict | None:
    """One rule signal -> one row: features and the result vector over the plan grid (None if no contract or no data)."""
    a = day.arr
    spot0 = float(a[k_fill, 1])
    spec, expiries = sym.spec_for(day.session, spot0, sig.side)
    if spec is None:
        return None
    nxt = next_session(sym, day.session)
    parts = [(day.session, a[k_fill:])]
    if nxt is not None:
        parts.append((nxt, sym.by_session[nxt].arr))
    path = cp.premium_path(parts, spec, iv_state[0], rate)
    if len(path["o"]) < 3 or path["o"][0] <= 0:
        return None
    at = datetime.fromtimestamp(float(path["t"][0]), tz=IST)
    half = friction_half(sym.underlying, float(path["o"][0]), at)
    if half is None:
        return None
    costs = sym.costs_on(day.session)
    entry_t = float(path["t"][0])
    syms = f"{sym.underlying}{spec.expiry:%y%b}{int(spec.strike)}{spec.side}".upper()
    lists = {k: path[k].tolist() for k in ("o", "h", "l", "c", "t")}
    res = {}
    for name, plan in plans.items():
        lim = cp.exit_epoch_for(plan.exit_rule, entry_t, day.session, nxt)
        res[name] = cp.plan_trade(lists, 0, plan, half_spread=half, tick=spec.tick, lot=spec.lot, costs=costs, symbol=syms,
                                  exit_epoch=lim)
    real = None
    if day.session >= REAL_FROM and sym.data_root:
        rp = real_path(sym.data_root, spec, day.session, int(a[k_fill, 0]))
        if rp is not None and abs(rp["t"][0] - entry_t) <= 5 * 60 and rp["o"][0] > 0:
            rhalf = friction_half(sym.underlying, rp["o"][0], datetime.fromtimestamp(rp["t"][0], tz=IST))
            if rhalf is not None:
                real = {"name": rp["name"], "mid": rp["o"][0], "res": {}}
                for pname in REAL_PLANS:
                    plan = plans.get(pname)
                    if plan is None:
                        continue
                    r = cp.plan_trade(rp, 0, plan, half_spread=rhalf, tick=spec.tick, lot=spec.lot, costs=costs, symbol=syms,
                                      exit_epoch=cp.exit_epoch_for(plan.exit_rule, rp["t"][0], day.session, nxt))
                    real["res"][pname] = (r["r"], r["net"], r.get("ret_pct"), r["result"])
    full = cp.premium_path([(day.session, a)], spec, iv_state[0], rate)   # the modelled whole day, against the NSE daily row
    under = cr.underlying_path(day, sig) or {}
    d_open, d_close = float(a[0, 1]), float(a[-1, 4])
    rng = float(a[:, 2].max() - a[:, 3].min())
    sgn = 1.0 if sig.side == "CE" else -1.0
    meta = {"rule": sig.rule, "underlying": sym.underlying, "is_index": sym.is_index, "session": day.session.toordinal(),
            "side": sig.side, "decision_min": sig.decision_min, "spot": sig.spot, "tf": sig.tf,
            "dte": dte_days(day.session, spec.expiry), "otm_pct": round(abs(spec.strike - spot0) / spot0 * 100, 3),
            "iv0": round(iv_state[1], 4), "iv_basis": iv_state[2], "vix_prev": iv_state[3],
            "gap_pct": round((d_open / day.pdc - 1) * 100, 3) if day.pdc else None,
            "prev_range_pct": round((day.pdh - day.pdl) / day.pdc * 100, 3) if day.pdc else None,
            "expiry_today": day.session in expiries and any(e == day.session for e in expiries),
            "trend_day": bool(rng > 0 and abs(d_close - d_open) / rng >= 0.5),
            "day_dir_aligned": bool(sgn * (d_close - d_open) > 0),
            "entry_ask": res[next(iter(plans))].get("entry_fill"), "half_spread": round(half, 5),
            "premium0": float(path["o"][0]), "lot": spec.lot, "strike": spec.strike, "expiry": spec.expiry.toordinal(),
            "m_day": (float(full["o"][0]), float(full["h"].max()), float(full["l"].min()), float(full["c"][-1])),
            "contract": syms,
            **{f"u_{k}": v for k, v in under.items()}}
    return {"meta": meta, "real": real,
            "res": {n: (r["r"], r["net"], r.get("ret_pct"), r["result"], r.get("exit_at"), r.get("ambiguous", 0)) for n, r in res.items()}}


def run_rules(sym: Symbol, plans: dict) -> list[dict]:
    out = []
    E = sym.E
    for day in sym.days:
        if day.session < sym.ctx.history_from or day.pdh is None:
            continue
        if not sym.member(day.session):
            continue
        if (day.session - day.prev_session).days > 5:     # a hole in the history: the previous-day levels are not the previous session's
            continue
        iv_state = sym.iv_on(day.session)
        if iv_state is None:
            continue
        for sig in cr.signals_for_day(day, sym.is_index):
            k = cr.fill_index(day, sig.decision_min)
            if k is None or day.arr[k, 0] - sig.decision_min > 5:
                continue
            row = run_signal(sym, day, sig, plans, k, iv_state, sym.ctx.rate)
            if row:
                out.append(row)
    return out


def underlying_vs_control(sym: Symbol, ideas: list[dict]) -> list[dict]:
    """The channel's ideas on this symbol: the underlying's forward path from the idea's minute in the idea's direction,
    and the mean of the same side at the same minute on the symbol's other sessions of the same year (the control)."""
    out = []
    for t in ideas:
        it = datetime.fromisoformat(t["idea_time"])
        day = sym.by_session.get(it.date())
        if day is None or day.pdh is None:
            continue
        m = it.hour * 60 + it.minute
        side = ("CE" if t.get("action") == "BUY" else "PE") if t["side"] == "FUT" else t["side"]
        sig = cr.Signal("IDEA", side, day.session, m, 0.0, 1)
        path = cr.underlying_path(day, sig)
        if not path:
            continue
        ctrl = []
        for d2 in sym.days:
            if d2.session.year == day.session.year and d2.session != day.session:
                p2 = cr.underlying_path(d2, cr.Signal("CTRL", side, d2.session, m, 0.0, 1))
                if p2:
                    ctrl.append(p2)
        c = {k: (float(np.mean([p[k] for p in ctrl])) if ctrl else None) for k in
             ("ret_15m", "ret_30m", "ret_60m", "ret_120m", "ret_close", "mfe_pct", "mae_pct")}
        out.append({"id": t["id"], "idea": path, "control": c, "control_n": len(ctrl), "context": idea_context(sym, day, m, side)})
    return out


def idea_context(sym: Symbol, day: cr.Day, minute: int, side: str) -> dict:
    """What the underlying looked like at the idea's minute, from OUR bars (my definitions of the audit's flags) and where
    my own rule for that setup would have fired the same day (minutes earlier(-) / later(+) than the idea)."""
    b15 = day.bars[15]
    k = int(np.searchsorted(b15[:, 0], minute, side="right")) - 1
    seen = day.arr[day.arr[:, 0] < minute]
    out = {"t15": cr.trend_at(day, 15, minute), "t30": cr.trend_at(day, 30, minute)}
    want = 1 if side == "CE" else -1
    out["aligned15"] = bool(out["t15"] == want)
    out["aligned30"] = bool(out["t30"] == want)
    if len(seen) and day.pdh is not None and k >= 0:
        c = float(seen[-1, 4])
        out["above_pdh"], out["below_pdl"] = bool(c > day.pdh), bool(c < day.pdl)
        out["from_pdh_pct"] = round((c / day.pdh - 1) * 100, 3)
        out["from_day_low_pct"] = round((c / float(seen[:, 3].min()) - 1) * 100, 3)
        out["from_day_high_pct"] = round((c / float(seen[:, 2].max()) - 1) * 100, 3)
        out["day_change_pct"] = round((c / float(day.arr[0, 1]) - 1) * 100, 3)
        out["gap_pct"] = round((float(day.arr[0, 1]) / day.pdc - 1) * 100, 3) if day.pdc else None
        out["minutes_from_open"] = int(minute - day.open_min)
        tf = cr.tf_for(sym.is_index)
        # touch against close: where the idea sits against the previous-day level on its side, and how long after the first
        # touch (any 1-minute print beyond) and the first closed-bar close beyond it came
        level = day.pdh if side == "CE" else day.pdl
        beyond = (lambda x: x > level) if side == "CE" else (lambda x: x < level)
        out["spot_beyond_level"] = bool(beyond(c))
        bt = day.bars[tf]
        closed = bt[bt[:, 0] <= minute]
        out["closed_bar_beyond"] = bool(len(closed) and beyond(closed[-1, 4]))
        touched = seen[(seen[:, 2] > level) if side == "CE" else (seen[:, 3] < level)]
        out["minutes_since_first_touch"] = int(minute - touched[0, 0]) if len(touched) else None
        beyond_closed = bt[(bt[:, 4] > level) if side == "CE" else (bt[:, 4] < level)]
        beyond_closed = beyond_closed[beyond_closed[:, 0] <= minute]
        out["minutes_since_first_close_beyond"] = int(minute - beyond_closed[0, 0]) if len(beyond_closed) else None
        out["gap_beyond_level_at_open"] = bool(beyond(float(day.arr[0, 1])))
        lags = {}
        for r in ("A", "B", "C", "D", "E", "CT"):
            s = cr.RULES[r](day, tf)
            if s is not None and s.side == side:
                lags[r] = int(minute - s.decision_min)
        out["lag_minutes_by_rule"] = lags
    return out


# ---------------------------------------------------------------------------------- the channel's own contracts

def replay_ideas(sym: Symbol, ideas: list[dict], plans: dict) -> list[dict]:
    """Each option idea's OWN contract (their strike and expiry; a derived expiry is UNVALIDATED) on a MODELLED premium path
    from the idea's minute: the modelled ask against the stated entry, and their plan (their stop and targets as % of the
    entry, no booking, stop to cost at T1) plus the registered grid."""
    out = []
    for t in ideas:
        if not au.option_idea(t) or not t.get("expiry") or not t.get("strike") or not t.get("entry"):
            continue
        it = datetime.fromisoformat(t["idea_time"])
        day = sym.by_session.get(it.date())
        if day is None or it.date() < sym.ctx.history_from:
            continue
        m = it.hour * 60 + it.minute
        k = cr.fill_index(day, m)
        if k is None or day.arr[k, 0] - m > 5:
            continue
        iv_state = sym.iv_on(day.session)
        expiry = date.fromisoformat(t["expiry"])
        if iv_state is None or expiry < day.session:
            continue
        spec, _ = sym.spec_for(day.session, float(day.arr[k, 1]), t["side"], expiry, float(t["strike"]))
        if spec is None:
            continue
        nxt = next_session(sym, day.session)
        parts = [(day.session, day.arr[k:])] + ([(nxt, sym.by_session[nxt].arr)] if nxt else [])
        path = cp.premium_path(parts, spec, iv_state[0], sym.ctx.rate)
        if len(path["o"]) < 3 or path["o"][0] <= 0:
            continue
        at = datetime.fromtimestamp(float(path["t"][0]), tz=IST)
        spot = float(day.arr[k, 1])
        otm = (spec.strike - spot) / spot * 100 * (1 if t["side"] == "CE" else -1)
        mon = "ITM>1%" if otm < -1 else "ATM+-1%" if otm <= 1 else "OTM1-3%" if otm <= 3 else "OTM3-7%" if otm <= 7 else "OTM>7%"
        half = friction_half(sym.underlying, float(path["o"][0]), at, mon)
        if half is None:
            continue
        geo = au.plan_geometry(t)
        theirs = {}
        if geo:
            tg = tuple(geo[f"t{i}_pct"] for i in (1, 2) if f"t{i}_pct" in geo)
            theirs["THEIR_NOBOOK_EOD"] = cp.Plan("THEIR_NOBOOK_EOD", geo["stop_pct"], tg, (0.0,) * len(tg),
                                                 ("cost", "prev")[:len(tg)], "EOD")
            theirs["THEIR_NOBOOK_NEXT"] = cp.Plan("THEIR_NOBOOK_NEXT", geo["stop_pct"], tg, (0.0,) * len(tg),
                                                  ("cost", "prev")[:len(tg)], "NEXT")
            theirs["THEIR_BOOK50_EOD"] = cp.Plan("THEIR_BOOK50_EOD", geo["stop_pct"], tg, (0.5, 0.25)[:len(tg)],
                                                 ("cost", "prev")[:len(tg)], "EOD")
        lists = {kk: path[kk].tolist() for kk in ("o", "h", "l", "c", "t")}
        res = {}
        for name, plan in {**theirs, **{n: p for n, p in plans.items() if n in ("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD")}}.items():
            lim = cp.exit_epoch_for(plan.exit_rule, float(path["t"][0]), day.session, nxt)
            r = cp.plan_trade(lists, 0, plan, half_spread=half, tick=spec.tick, lot=spec.lot, costs=sym.costs_on(day.session),
                              symbol=f"{sym.underlying}{expiry:%y%b}{int(spec.strike)}{spec.side}".upper(), exit_epoch=lim)
            res[name] = (r["r"], r["net"], r.get("ret_pct"), r["result"], r.get("rungs"))
        stated = float(t["entry"])
        hi, lo = float(max(path["h"][:30])), float(min(path["l"][:30]))
        out.append({"id": t["id"], "session": day.session.toordinal(), "modelled_mid": float(path["o"][0]), "stated_entry": stated,
                    "ratio": round(stated / float(path["o"][0]), 4), "within_30min_range": bool(lo * 0.9 <= stated <= hi * 1.1),
                    "expiry_basis": t.get("expiry_basis"), "is_index": sym.is_index, "side": t["side"], "res": res})
    return out


def work(task: tuple) -> dict:
    underlying, data_root, ideas, do_rules, plan_names = task
    plans = cp.plan_grid()
    plans = {n: plans[n] for n in plan_names} if plan_names else plans
    try:
        sym = Symbol(underlying, data_root)
    except Exception as exc:    # noqa: BLE001 - one symbol's missing data is counted, never stops the run
        return {"underlying": underlying, "error": f"{type(exc).__name__}: {exc}"}
    out = {"underlying": underlying, "sessions": len(sym.days)}
    out["ideas"] = underlying_vs_control(sym, [t for t in ideas if t["underlying"] == underlying])
    out["replay"] = replay_ideas(sym, [t for t in ideas if t["underlying"] == underlying], plans)
    out["rules"] = run_rules(sym, plans) if do_rules else []
    return out


def run(audit_dir: Path, data_root: Path, out_dir: Path, workers: int, symbols: list[str] | None = None, ideas_only: bool = False) -> None:
    from multiprocessing import Pool
    audit = load_audit(audit_dir)
    ideas = [t for t in audit["trades"] if t.get("underlying") not in ("MCX", "BSE")]
    names = sorted({t["underlying"] for t in ideas})
    rule_universe = set(INDEX_UNIVERSE) | set(STOCK_UNIVERSE)
    if symbols:
        names = [n for n in names if n in symbols] + [n for n in symbols if n not in names]
    else:
        names = sorted(set(names) | rule_universe)
    plan_names = list(cp.plan_grid())
    by_sym = defaultdict(list)
    for t in ideas:
        by_sym[t["underlying"]].append(t)
    if ideas_only:
        names = [n for n in names if by_sym.get(n)]
    tasks = [(n, str(data_root), by_sym.get(n, []), n in rule_universe and not ideas_only, plan_names) for n in names]
    tasks.sort(key=lambda t: not t[3])     # the rule universe first
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    if workers <= 1:
        # one process, one symbol at a time, each result written to ``parts/<symbol>.pkl`` and freed (memory stays near one
        # symbol's bars); a symbol already in ``parts`` is skipped, so a stopped run resumes
        _worker_init(str(data_root))
        parts = out_dir / ("parts_ideas" if ideas_only else "parts")
        parts.mkdir(exist_ok=True)
        for i, task in enumerate(tasks, 1):
            f = parts / (task[0].replace("&", "_") + ".pkl")
            if f.is_file():
                continue
            r = work(task)
            with open(f, "wb") as fh:
                pickle.dump(r, fh)
            print(f"[{i}/{len(tasks)}] {r['underlying']} "
                  f"{r.get('error') or (str(len(r['rules'])) + ' signals, ' + str(len(r['ideas'])) + ' ideas, ' + str(len(r['replay'])) + ' replays')}",
                  flush=True)
            del r
            import gc
            gc.collect()
        with open(parts / "_plans.pkl", "wb") as fh:
            pickle.dump({"plans": plan_names, "split": SPLIT.toordinal(), "label": cr.LABEL}, fh)
        return
    with Pool(workers, initializer=_worker_init, initargs=(str(data_root),)) as pool:
        for i, r in enumerate(pool.imap_unordered(work, tasks), 1):
            results.append(r)
            print(f"[{i}/{len(tasks)}] {r['underlying']} "
                  f"{r.get('error') or (str(len(r['rules'])) + ' signals, ' + str(len(r['ideas'])) + ' ideas, ' + str(len(r['replay'])) + ' replays')}",
                  flush=True)
    with open(out_dir / ("ideas_results.pkl" if ideas_only else "raw_results.pkl"), "wb") as fh:
        pickle.dump({"results": results, "plans": plan_names, "split": SPLIT.toordinal(), "label": cr.LABEL}, fh)


# ------------------------------------------------------------------------- the channel's claims vs NSE daily prices

TOL = 0.02   # a stated price within 2 % of the day's traded range counts as supported (rounding, tick, a print between bars)


def _row(con, day: str, symbol: str, instrument: str, expiry: str, strike: float, side: str):
    return con.execute("select open, high, low, close, contracts, open_interest, lot_size, underlying from fo_eod where trade_date=? "
                       "and symbol=? and instrument=? and expiry=? and strike=? and option_type=?",
                       (day, symbol, instrument, expiry, float(strike), side)).fetchone()


def bhavcopy_check(trades: list[dict], db_path: Path) -> dict:
    """The channel's stated prices against NSE's daily F&O file (REAL_PRICES: the contract's day open / high / low / close,
    ``backtest.tools.fo_bhavcopy``; personal research use only, never redistributed, NSE named as the source): is the stated
    entry inside the idea day's traded range, was the first target reachable and the stop touchable that day, and is every
    posted target price inside the range of the day it was posted. Only ideas whose own contract (stated expiry) is in the
    file; a derived expiry is re-matched to the nearest listed expiry and counted apart. Daily rows cannot order a stop and
    a target inside one day, so a day touching both is ``ambiguous``."""
    from backtest.tools.fo_bhavcopy import Store
    with Store(db_path).connect() as con:
        return _bhavcopy_check(trades, con)


def _bhavcopy_check(trades: list[dict], con) -> dict:
    out = {"matched": 0, "no_row": 0, "rematched_derived": 0, "entry_in_range": 0, "entry_checked": 0,
           "classes": defaultdict(int), "target_posts": {"checked": 0, "supported": 0}, "by_inst": defaultdict(lambda: defaultdict(int))}
    per_idea = {}
    for t in trades:
        if not au.option_idea(t) or not t.get("strike") or not t.get("entry") or not t.get("expiry"):
            continue
        inst = "OPTIDX" if t.get("is_index") else "OPTSTK"
        day = t["idea_time"][:10]
        row = _row(con, day, t["underlying"], inst, t["expiry"], t["strike"], t["side"])
        rem, alt = False, None
        if row is None and t.get("expiry_basis") != "posted":
            alt = con.execute("select expiry from fo_eod where trade_date=? and symbol=? and instrument=? and strike=? and option_type=? "
                              "and expiry>=? order by expiry limit 1", (day, t["underlying"], inst, float(t["strike"]), t["side"], day)).fetchone()
            if alt:
                row, rem = _row(con, day, t["underlying"], inst, alt[0], t["strike"], t["side"]), True
        if row is None:
            out["no_row"] += 1
            continue
        out["matched"] += 1
        out["rematched_derived"] += int(rem)
        _o, hi, lo, _c, n, oi, _lot, _und = row
        entry, stop = float(t["entry"]), t.get("stop")
        out["entry_checked"] += 1
        in_range = lo * (1 - TOL) <= entry <= hi * (1 + TOL)
        out["entry_in_range"] += int(in_range)
        geo = au.plan_geometry(t)
        reach = touch = None
        if geo and "t1_pct" in geo:
            reach = hi >= entry * (1 + geo["t1_pct"]) * (1 - TOL)
            touch = lo <= float(stop) * (1 + TOL)
        cls = ("T1 reachable only" if reach and not touch else "stop touched only" if touch and not reach
               else "both (ambiguous)" if reach and touch else "neither") if reach is not None else "no plan"
        out["classes"][f"{au.instrument(t)}|{cls}"] += 1
        out["by_inst"][au.instrument(t)]["matched"] += 1
        out["by_inst"][au.instrument(t)]["entry_in_range"] += int(in_range)
        for hit in t.get("target_hits") or []:
            if hit.get("price") and hit.get("time"):
                r2 = _row(con, hit["time"][:10], t["underlying"], inst, alt[0] if rem else t["expiry"], t["strike"], t["side"])
                if r2:
                    out["target_posts"]["checked"] += 1
                    out["target_posts"]["supported"] += int(r2[2] * (1 - TOL) <= hit["price"] <= r2[1] * (1 + TOL))
        per_idea[t["id"]] = {"in_range": bool(in_range), "class": cls, "volume": int(n or 0), "oi": int(oi or 0)}
    out["by_inst"] = {k: dict(v) for k, v in out["by_inst"].items()}
    out["classes"] = dict(out["classes"])
    out["label"] = ("REAL_PRICES: NSE daily F&O file; entry inside the idea day's range, first target reachable and stop touchable "
                    "that day (a day touching both cannot be ordered); tolerance 2 %; the file is NSE's, never redistributed")
    out["per_idea"] = per_idea
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("audit", "run", "bhav"))
    ap.add_argument("--audit", type=Path, required=True)
    ap.add_argument("--data", type=Path)
    ap.add_argument("--db", type=Path, help="the F&O end-of-day store (fo_eod.sqlite3), for bhav")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--symbols", default="")
    ap.add_argument("--ideas-only", action="store_true", help="only the channel's own ideas (no rule signals): ideas_results.pkl")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.cmd == "audit":
        (a.out / "01_channel_audit.json").write_text(json.dumps(audit_report(load_audit(a.audit)), indent=1), encoding="utf-8")
        return 0
    if a.cmd == "bhav":
        (a.out / "02_bhavcopy_check.json").write_text(json.dumps(bhavcopy_check(load_audit(a.audit)["trades"], a.db), indent=1),
                                                      encoding="utf-8")
        return 0
    os.environ["MIA_BACKTEST_DATA_DIR"] = str(a.data)
    run(a.audit, a.data, a.out, a.workers, [s for s in a.symbols.split(",") if s] or None, a.ideas_only)
    return 0


if __name__ == "__main__":
    sys.exit(main())
