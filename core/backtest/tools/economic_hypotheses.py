"""T-3450 (owner's 13 Nov 2026 external review): a small pre-registered set of economic hypotheses as rows of the nightly research rule
library (backtest/studies/research_rules.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no Kite call, never an idea, an
alert or an order; nothing live reads this module.

The rules are their pre-registration (backtest/studies/t3450_economic_hypotheses_preregistration.json, written 14 Nov 2026 before any
figure existed); ``RULES`` reads primary and neighbours FROM that file, so a value cannot drift from it. Day rules reuse
published_session_rules' session walk (``_step_session``) and event (``_event``); which session is an index's expiry day comes from the one
modelled contract calendar (``backtest.core.engine.modelled_expiries`` on config/backtest.yaml, every row cited there).

  decomposition   H1: overnight (close t -> open t+1) and intraday (open t+1 -> close t+1) long legs, each kept when its condition held
                  at its entry: close location of t, India VIX close of t (``RuleInput.vix``, row param ``vix_bars``), the t+1 gap.
  first_minutes   H2: the open -> close of the first N minutes sets the side; in at that candle's close, out at the session's last close.
  gap_fade        H3: fade an opening gap to the previous close (else the close), lines by gap size and by the stock's liquidity bucket
                  (median close x volume of the sessions before the day, Rs crore).
  expiry_fade     H4: fade the first N minutes to the close; lines by expiry day vs other day and by era (split 2025-01-01).
  iv_percentile   H5 (T-3603): buy the index's ATM monthly call and put at the close on REAL NSE F&O closes (``RuleInput.fo_eod``, row param
                  ``fo_eod``, the T-3449 store), out at the same contract's close a few sessions later; lines by whether the ATM IV
                  (Black-76, backtest.tools.fo_iv) is under its 1-year percentile and by option type.
  unavailable     participant OI, results drift, index rebalancing: rows listed UNAVAILABLE, never run.

Time-aware (CLAUDE.md): sessions, their length and holidays come only from ``RuleInput.schedule`` (shared.session); an unknown day gives
no signal (fail closed).
"""
from __future__ import annotations

import hashlib
import json
import statistics
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from backtest import research_rules as rr
from backtest.tools import fo_iv
from backtest.tools import published_rules as pub
from backtest.tools import published_session_rules as ses

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3450_economic_hypotheses_preregistration.json"
ERA_SPLIT = date(2025, 1, 1)          # NSE/FAOP/65336 (29 Nov 2024), cited in the pre-registration and config/backtest.yaml
CRORE = 1e7
SEGMENT = ses.SEGMENT


@dataclass(frozen=True)
class Rule:
    name: str
    primary: dict
    neighbours: dict
    lines: tuple
    events: object                    # (inp, params, reading) -> list[dict]
    intraday: bool = False


def _prereg() -> dict:
    return json.loads(PREREG.read_text(encoding="utf-8"))


def version_of(row: dict) -> str:
    """The shared session walk and trade path live in published_session_rules / published_rules: their sources are part of these rules."""
    digest = hashlib.sha256()
    for module in (ses, pub):
        digest.update(Path(module.__file__).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


# ------------------------------------------------------------------------------------------------- H1 decomposition (day)

def _pct(price: float, base: float) -> float:
    """% move of ``price`` over ``base``, to 6 decimals so a bucket edge (1.5 %) is not missed by float noise."""
    return round((price / base - 1) * 100, 6)


def _clv(b) -> float | None:
    rng = float(b.high) - float(b.low)
    return None if rng <= 0 else (float(b.close) - float(b.low)) / rng


def decomposition(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    bars, sch, vix, out = inp.daily, inp.schedule, inp.vix or {}, []
    q, (vlo, vhi), g = p["close_q"], p["vix"], p["gap"]
    for i in range(len(bars) - 1):
        b, nxt = bars[i], bars[i + 1]
        if not ses._known(sch, b.session) or ses._step_session(sch, b.session, 1) != nxt.session:
            continue
        c, o1, c1 = float(b.close), float(nxt.open), float(nxt.close)
        conds = []
        clv = _clv(b)
        if clv is not None:
            if clv >= 1 - q:
                conds.append("close_top")
            elif clv <= q:
                conds.append("close_bottom")
        v = vix.get(b.session)
        if v is not None:
            conds.append("vix_high" if v >= vhi else "vix_low" if v < vlo else None)
        conds = [x for x in conds if x]
        gap = _pct(o1, c)
        for cond in conds:
            ev = ses._event(inp, f"overnight|{cond}", reading, 1, b.session, b.session, c, o1, "OPEN_NEXT", exit_day=nxt.session)
            out += [ev] if ev else []
        intraday_conds = conds + (["gap_up"] if gap >= g else ["gap_down"] if gap <= -g else [])
        for cond in intraday_conds:
            ev = ses._event(inp, f"intraday|{cond}", reading, 1, nxt.session, nxt.session, o1, c1, "CLOSE", exit_day=nxt.session)
            out += [ev] if ev else []
    return out


# ------------------------------------------------------------------------------------------------- H3 gap fade (day)

def _bucket(value: float, edges) -> int:
    """Index of the bucket ``value`` falls in: 0 under edges[0] (no bucket for gap size), then 1..len(edges)."""
    return sum(value >= e for e in edges)


GAP_NAMES = {1: "gap_small", 2: "gap_mid", 3: "gap_large"}
LIQ_NAMES = {0: "liq_low", 1: "liq_mid", 2: "liq_high"}


def gap_fade(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    bars, sch, out = inp.daily, inp.schedule, []
    n = int(p["liq_days"])
    index = underlying_of(inp.symbol) is not None
    for i in range(1, len(bars)):
        b, prev = bars[i], bars[i - 1]
        if not ses._known(sch, b.session) or ses._step_session(sch, b.session, -1) != prev.session:
            continue
        o, pc = float(b.open), float(prev.close)
        gap = _pct(o, pc)
        size = _bucket(abs(gap), p["edges"])
        if size == 0:
            continue
        if index:
            liq = "index"
        else:
            if i < n:
                continue
            value = statistics.median(float(x.close) * float(x.volume or 0) for x in bars[i - n:i]) / CRORE
            liq = LIQ_NAMES[_bucket(value, p["liq_cr"])]
        side = -1 if gap > 0 else 1
        reached = float(b.low) <= pc if side < 0 else float(b.high) >= pc
        ev = ses._event(inp, f"{GAP_NAMES[size]}|{liq}", reading, side, b.session, b.session, o, pc if reached else float(b.close),
                        "TARGET" if reached else "CLOSE", target=pc)
        out += [ev] if ev else []
    return out


# ------------------------------------------------------------------------------------------------- H2 / H4 intraday

def _first_move(bars, minutes: int, m: int):
    """(index of the first-``minutes`` candle, its move from the session open in %), or None when the session is too short."""
    k = minutes // m
    if k < 1 or len(bars) <= k:
        return None
    return k - 1, (float(bars[k - 1].close) / float(bars[0].open) - 1) * 100


def first_minutes(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    sch, out, m = inp.schedule, [], inp.bar_minutes or 5
    for day in sorted(inp.intraday or {}):
        bars = inp.intraday[day]
        hit = _first_move(bars, p["minutes"], m) if ses._full(sch, day, bars, m) else None
        if hit is None or hit[1] == 0:
            continue
        k, move = hit
        side = 1 if move > 0 else -1
        ev = ses._event(inp, f"rest|{pub.SIDES[side]}", reading, side, day, day, float(bars[k].close), float(bars[-1].close), "CLOSE")
        out += [ev] if ev else []
    return out


@lru_cache(maxsize=1)
def _model() -> dict:
    from backtest.core import load_config
    from backtest.core.engine import modelled_settings
    return modelled_settings(load_config())


def underlying_of(symbol: str) -> str | None:
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return next((u for u, spot in INDEX_SPOT_NAMES.items() if spot == symbol), None)


def is_expiry_day(underlying: str, day: date, model: dict) -> bool:
    """``day`` is a scheduled (holiday-shifted) weekly or monthly expiry of ``underlying`` by the one modelled calendar."""
    from backtest.core.engine import modelled_expiries
    found = modelled_expiries(underlying, day, model, months=1)
    return bool(found) and found[0] == day


def expiry_fade(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    sch, out, m = inp.schedule, [], inp.bar_minutes or 5
    underlying = underlying_of(inp.symbol)
    if underlying is None:
        return []
    model = _model()
    for day in sorted(inp.intraday or {}):
        bars = inp.intraday[day]
        hit = _first_move(bars, p["minutes"], m) if ses._full(sch, day, bars, m) else None
        if hit is None or hit[1] == 0:
            continue
        k, move = hit
        side = -1 if move > 0 else 1
        kind = "expiry" if is_expiry_day(underlying, day, model) else "other"
        era = "pre2025" if day < ERA_SPLIT else "post2025"
        ev = ses._event(inp, f"{kind}|{era}", reading, side, day, day, float(bars[k].close), float(bars[-1].close), "CLOSE")
        out += [ev] if ev else []
    return out


# ------------------------------------------------------------------------------------------------- H5 IV percentile (day, real option closes)

def _atm(inp: rr.RuleInput, day: date, after: date, rate: float) -> tuple | None:
    """(expiry, strike, future, {CE: row, PE: row}, iv) of the day's ATM option: the nearest futures-listed expiry after ``after``, the strike
    nearest its future close with both legs liquid (fo_iv's rule), its IV the mean of the two legs' unflagged Black-76 IVs; None otherwise."""
    rows = (inp.fo_eod or {}).get(day) or []
    futures = {r.expiry: r.close for r in rows if r.option_type == "XX" and r.close and r.close > 0}
    expiry = min((e for e in futures if date.fromisoformat(e) > after), default=None)
    if expiry is None:
        return None
    fwd = float(futures[expiry])
    legs: dict[float, dict] = {}
    for r in rows:
        if r.expiry == expiry and r.option_type in ("CE", "PE") and (r.contracts or 0) >= fo_iv.MIN_CONTRACTS and (r.close or 0) > fo_iv.TICK:
            legs.setdefault(float(r.strike), {})[r.option_type] = r
    both = [k for k, v in legs.items() if len(v) == 2]
    if not both:
        return None
    strike = min(both, key=lambda k: (abs(k - fwd), k))
    ivs = []
    for side, r in legs[strike].items():
        point = fo_iv.row_iv({"trade_date": day.isoformat(), "symbol": inp.symbol, "expiry": expiry, "strike": strike, "option_type": side,
                              "close": float(r.close), "contracts": r.contracts}, (fwd, fo_iv.FUTURE), rate)
        if point["flags"] or point["iv"] is None:
            return None
        ivs.append(point["iv"])
    return expiry, strike, fwd, legs[strike], sum(ivs) / len(ivs)


def _rate() -> float:
    import market_rates
    return float(market_rates.risk_free_rate())


def _sessions_after(sch, day: date, n: int) -> date | None:
    """The ``n``-th session after ``day`` by shared.session; None when ``day`` or a day on the way is unknown (fail closed)."""
    if not ses._known(sch, day):
        return None
    for _ in range(n):
        day = ses._step_session(sch, day, 1)
        if day is None:
            return None
    return day


def iv_percentile(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    if underlying_of(inp.symbol) is None or not inp.fo_eod:
        return []
    from backtest.core.engine import lot_reader
    sch, rate, hold, out, model = inp.schedule, _rate(), int(p["hold_sessions"]), [], _model()
    days = sorted(inp.fo_eod)
    last = days[-1]
    history: list[tuple[date, float]] = []
    for day in days:
        exit_day = _sessions_after(sch, day, hold)
        atm = _atm(inp, day, exit_day, rate) if exit_day else None
        if atm is None:
            continue
        expiry, strike, fwd, legs, iv = atm
        window = [v for d, v in history if (day - d).days <= int(p["lookback_days"])]
        history.append((day, iv))
        if len(window) < int(p["min_history"]) or not inp.scored(day):
            continue
        kind = "low" if 100.0 * sum(v < iv for v in window) / len(window) < float(p["pctl"]) else "other"
        later = {(r.expiry, float(r.strike), r.option_type): r for r in (inp.fo_eod.get(exit_day) or [])}
        lot = lot_reader(underlying_of(inp.symbol), day, model, 0)(date.fromisoformat(expiry))[0] or None   # T-3604/T-3607: NSE lot known that day
        for side in ("CE", "PE"):
            entry = float(legs[side].close)
            if exit_day > last:
                gross, outcome, premium_exit = None, "OPEN", None
            else:
                r = later.get((expiry, strike, side))
                if r is None or not r.contracts or not r.close:
                    continue                                  # no trade printed on the exit day: no exit price, no trade
                premium_exit = float(r.close)
                gross, outcome = (premium_exit - entry) / fwd * 100, "CLOSE"
            ev = rr.event(f"{kind}|{side}", reading, 1, day, day, fwd, None, None, gross, outcome, fwd, None)
            # T-3604: the option's own fills, so the row is charged as the option bought (research_rules costs "option")
            ev.update(held_sessions=hold, premium_entry=entry, premium_exit=premium_exit, lot=lot, exit_day=exit_day.isoformat())
            out.append(ev)
    return out


# ------------------------------------------------------------------------------------------------- the registry's detectors

def _rules() -> dict:
    h = _prereg()["hypotheses"]
    spec = (("decomposition", "H1_decomposition", decomposition, False), ("first_minutes", "H2_first_minutes", first_minutes, True),
            ("gap_fade", "H3_gap_fade", gap_fade, False), ("expiry_fade", "H4_expiry_fade", expiry_fade, True),
            ("iv_percentile", "H5_iv_percentile", iv_percentile, False))
    return {name: Rule(name, h[key]["primary"], h[key]["neighbours"], tuple(h[key]["lines"]), fn, intraday)
            for name, key, fn, intraday in spec}


RULES = _rules()


def readings(rule: Rule, wanted) -> dict[str, dict]:
    out = {rr.PRIMARY: dict(rule.primary)}
    out.update({name: {**rule.primary, **change} for name, change in rule.neighbours.items()})
    return {k: v for k, v in out.items() if wanted(k)}


def run(inp: rr.RuleInput, rule: Rule) -> list[dict]:
    if rule.intraday and not inp.intraday:
        return []
    out = []
    for reading, p in readings(rule, inp.wants).items():
        out += rule.events(inp, p, reading)
    return out


def _detector(rule: Rule, lines=None):
    def detect(inp: rr.RuleInput) -> list[dict]:
        return run(inp, rule)
    detect.tries = [(line, r) for line in (lines or rule.lines) for r in (rr.PRIMARY, *rule.neighbours)]
    return detect


def unavailable(inp) -> list[dict]:
    """Never run: every row of this detector is UNAVAILABLE (its reason in the registry row and the pre-registration)."""
    raise RuntimeError("T-3450 unavailable hypotheses are not evaluated on stored bars")


unavailable.tries = (("hypothesis", rr.PRIMARY),)

# The registry's detectors: ``rule_<name>`` (the gap fade split by universe: the index lines and the stock lines).
_GAP = RULES["gap_fade"].lines
DETECTORS = {
    "rule_decomposition": _detector(RULES["decomposition"]),
    "rule_first_minutes": _detector(RULES["first_minutes"]),
    "rule_gap_fade_index": _detector(RULES["gap_fade"], tuple(x for x in _GAP if x.endswith("|index"))),
    "rule_gap_fade_stocks": _detector(RULES["gap_fade"], tuple(x for x in _GAP if not x.endswith("|index"))),
    "rule_expiry_fade": _detector(RULES["expiry_fade"]),
    "rule_iv_percentile": _detector(RULES["iv_percentile"]),
}
globals().update(DETECTORS)
