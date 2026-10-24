"""T-643: evaluation of the user's rules on CLOSED candles of one symbol (pure: no I/O, no clock, no network).

Indicators come from the engine's own streaming :class:`signal_engine.indicators.IndicatorSeries` (SMA-seeded EMA,
Wilder ATR), the same recurrences T-634 hand-checked (``replay_lab/tools/user_conditions_study.py``; the parity test
compares them). Candles come from the engine's bar builder (``bars.aggregate`` / ``TimeframeStack``), so nothing
here builds bars of its own.

No look-ahead: a candle is evaluated once, when it is pushed, from the snapshots of that candle and the ones before
it; the opening range uses only 1-minute bars that closed before the candle closed. Unknown input (indicator not warm,
no schedule, no opening-range bars) makes the condition unknown and the rule does not fire (fail closed).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional, Sequence

import market_schedule

from .. import bars as bars_mod
from ..indicators import IndicatorSeries
from .loader import Rule

IST = bars_mod.IST
WARM_MULTIPLE = 3                     # the engine's warmup.bars_multiple: EMA44 on 15m is warm after 132 candles
_FIELD = {9: "ema9", 21: "ema21", 44: "ema44", 200: "ema200"}


def _tf_minutes(tf: str) -> int:
    return bars_mod.TF_MINUTES[tf]


def resolve_at(text: str, day: date, schedule) -> Optional[datetime]:
    """'HH:MM' or a schedule anchor (INDEX.open+15m, INDEX.close) as an IST datetime on ``day``; None = unknown."""
    try:
        t = market_schedule.resolve_time(text, day, schedule)
    except Exception:
        return None
    return datetime.combine(day, t, IST) if t is not None else None


def session_bounds(day: date, segment: str, schedule) -> Optional[tuple]:
    w = schedule.window(day, segment, any_day=True)   # F1: the bars being evaluated prove the session
    return (datetime.combine(day, w[0], IST), datetime.combine(day, w[1], IST)) if w else None


@dataclass
class RuleState:
    day: Optional[date] = None
    count: int = 0
    last_fire: Optional[datetime] = None
    prev_true: Optional[bool] = None


@dataclass
class Evaluation:
    rule_id: str
    bar_open: datetime
    bar_close: datetime
    fired: bool
    all_true: Optional[bool]          # None = some condition unknown
    reason: str
    conditions: list = field(default_factory=list)
    values: dict = field(default_factory=dict)


class SymbolRules:
    """Every enabled rule of one instrument, with its own indicator series per (timeframe, ATR length)."""

    def __init__(self, symbol: str, rules: Sequence[Rule], schedule=None):
        self.symbol = symbol
        self.rules = [r for r in rules if r.instrument == symbol]
        self._schedule = schedule
        emas: dict = {}
        self.keys: dict = {}            # rule id -> {define name: series key}
        for r in self.rules:
            atr_len = next((d.length for d in r.defines.values() if d.kind == "atr"), 14)
            key = (r.check_on, atr_len)
            emas.setdefault(key, set()).update(d.length for d in r.defines.values() if d.kind == "ema")
            self.keys[r.id] = key
        self.series = {k: IndicatorSeries(k[0], tuple(sorted(v)), 14, k[1], 20, WARM_MULTIPLE)
                       for k, v in emas.items()}
        self.tfs = sorted({k[0] for k in self.series})
        self.last_ts: dict = {tf: None for tf in self.tfs}
        self.state = {r.id: RuleState() for r in self.rules}
        self.last_eval: dict = {}
        self.stats = {"evaluated": 0, "fired": 0, "suppressed_cooldown": 0, "suppressed_max_per_day": 0,
                      "unknown": 0}

    @property
    def schedule(self):
        return self._schedule or bars_mod.current_schedule()

    def seed(self, bars_by_tf: dict) -> None:
        """History of CLOSED candles per timeframe (oldest first). Nothing is evaluated for history."""
        for key, s in self.series.items():
            hist = list(bars_by_tf.get(key[0]) or [])
            s.seed(hist)
            if hist:
                self.last_ts[key[0]] = hist[-1].ts_open

    def on_bar(self, bar, today_1m: Sequence = (), evaluate: bool = True) -> list[Evaluation]:
        """Push one CLOSED candle; evaluate the rules checked on its timeframe. A candle at or before the last one pushed
        is ignored (replays never re-push)."""
        tf = bar.tf
        if tf not in self.last_ts:
            return []
        last = self.last_ts[tf]
        if last is not None and bar.ts_open <= last:
            return []
        for key, s in self.series.items():
            if key[0] == tf:
                s.push(bar)
        self.last_ts[tf] = bar.ts_open
        if not evaluate:
            return []
        return [self._evaluate(r, bar, today_1m) for r in self.rules if r.check_on == tf]

    # -- one rule on one closed candle --------------------------------------------------------------------------
    def _evaluate(self, rule: Rule, bar, today_1m: Sequence) -> Evaluation:
        day = bar.ts_open.astimezone(IST).date()
        close = bars_mod.bucket_end(bar.ts_open, bar.tf)
        st = self.state[rule.id]
        if st.day != day:
            st.day, st.count, st.last_fire, st.prev_true = day, 0, None, None
        series = self.series[self.keys[rule.id]]
        need = 1 + max([c.bars for c in rule.conditions if c.kind == "slope"] or [1])
        snaps = series.snapshots(need)
        values: dict = {"open": bar.o, "high": bar.h, "low": bar.l, "close": bar.c}
        conds: list = []

        def unknown(reason: str) -> Evaluation:
            self.stats["evaluated"] += 1
            self.stats["unknown"] += 1
            ev = Evaluation(rule.id, bar.ts_open, close, False, None, reason, conds, values)
            self.last_eval[rule.id] = ev
            return ev

        if not snaps or snaps[-1].ts_open != bar.ts_open:
            return unknown("NOT_EVALUATED: indicator series out of step")
        cur = snaps[-1]
        if not cur.warm:
            return unknown(f"WARMUP: {series.n} of {series.warm_bars} candles")
        bounds = session_bounds(day, rule.session_segment, self.schedule)
        if bounds is None:
            return unknown("NO_SCHEDULE: no session era covers this date")
        # resolve every defined value on this candle
        for name, d in rule.defines.items():
            if d.kind == "ema":
                values[name] = getattr(cur, _FIELD[d.length])
            elif d.kind == "atr":
                values[name] = cur.atr14
                values[f"{name}_prev"] = snaps[-2].atr14 if len(snaps) >= 2 else None
            elif d.kind in ("or_high", "or_low"):
                values[name] = self._opening_range(d, bounds[0], close, today_1m)
        for c in rule.conditions:
            conds.append(self._condition(rule, c, bar, values, snaps))
        all_true: Optional[bool] = (False if any(c["ok"] is False for c in conds)
                                    else None if any(c["ok"] is None for c in conds) else True)
        a_from = resolve_at(rule.active_from, day, self.schedule)
        a_to = resolve_at(rule.active_to, day, self.schedule)
        in_hours = a_from is not None and a_to is not None and a_from <= close <= a_to and close <= bounds[1]
        self.stats["evaluated"] += 1
        fired, reason = False, "conditions not met" if all_true is False else "unknown input" if all_true is None else ""
        if all_true is True:
            if not in_hours:
                reason = f"outside active hours {rule.active_from}-{rule.active_to}"
            elif rule.alert_when == "becomes_true" and st.prev_true is True:
                reason = "still true (becomes_true)"
            elif st.last_fire is not None and close < st.last_fire + timedelta(minutes=rule.cooldown_minutes):
                reason = f"cooldown until {(st.last_fire + timedelta(minutes=rule.cooldown_minutes)).strftime('%H:%M')}"
                self.stats["suppressed_cooldown"] += 1
            elif st.count >= rule.max_per_day:
                reason = f"max_per_day {rule.max_per_day} reached"
                self.stats["suppressed_max_per_day"] += 1
            else:
                fired, reason = True, "all conditions true"
                st.count += 1
                st.last_fire = close
                self.stats["fired"] += 1
        if all_true is None:
            self.stats["unknown"] += 1
        else:
            st.prev_true = all_true
        ev = Evaluation(rule.id, bar.ts_open, close, fired, all_true, reason, conds, values)
        self.last_eval[rule.id] = ev
        return ev

    @staticmethod
    def _opening_range(d, open_at: datetime, close: datetime, today_1m: Sequence) -> Optional[float]:
        end = open_at + timedelta(minutes=int(d.params["minutes"]))
        if close < end:
            return None                                       # the range is not complete yet: unknown
        inside = [b for b in today_1m if open_at <= b.ts_open < end and b.ts_open + timedelta(minutes=1) <= close]
        if not inside:
            return None
        return max(b.h for b in inside) if d.kind == "or_high" else min(b.l for b in inside)

    @staticmethod
    def _condition(rule: Rule, c, bar, values: dict, snaps) -> dict:
        def val(x):
            if isinstance(x, (int, float)) and not isinstance(x, bool):
                return float(x)
            return values.get(x)

        if c.kind == "is":
            d = rule.defines[c.left]
            p = d.params
            atr_v = values.get(f"{p['atr']}_prev") if p["atr_bar"] == "previous" else values.get(p["atr"])
            rng = bar.h - bar.l
            green = p["colour"] == "green"
            body = (bar.c - bar.o) if green else (bar.o - bar.c)
            if atr_v is None or atr_v <= 0:
                return {"id": c.left, "label": f"{c.left}: ATR not known", "ok": None, "value": None, "threshold": None}
            loc = ((bar.c - bar.l) if green else (bar.h - bar.c)) / rng if rng > 0 else 0.0
            body_atr = body / atr_v
            need_loc = 1.0 - float(p["close_in_top_pct"]) / 100.0
            ok = body > 0 and rng > 0 and body_atr >= float(p["body_min_atr"]) and loc >= need_loc
            values["body"] = round(body, 4)
            values["body_atr"] = round(body_atr, 4)
            values["close_location_pct"] = round(loc * 100.0, 2)
            values["atr_used_for_body"] = atr_v
            return {"id": c.left, "label": (f"{p['colour']} body {body:.2f} = {body_atr:.2f} x ATR (min {p['body_min_atr']}), "
                                            f"close at {loc * 100:.0f} % of range (min {need_loc * 100:.0f} %)"),
                    "ok": bool(ok), "value": round(body_atr, 4), "threshold": float(p["body_min_atr"])}
        if c.kind == "slope":
            key = _FIELD.get(rule.defines[c.left].length) if rule.defines[c.left].kind == "ema" else "atr14"
            if len(snaps) < c.bars + 1:
                return {"id": f"{c.left}_{c.op}", "label": f"{c.left} {c.op}: not enough candles", "ok": None,
                        "value": None, "threshold": 0.0}
            now_v, then_v = getattr(snaps[-1], key), getattr(snaps[-1 - c.bars], key)
            if now_v is None or then_v is None:
                return {"id": f"{c.left}_{c.op}", "label": f"{c.left} {c.op}: unknown", "ok": None, "value": None,
                        "threshold": 0.0}
            slope = now_v - then_v
            values[f"{c.left}_slope_{c.bars}"] = round(slope, 4)
            ok = slope > 0 if c.op == "rising" else slope < 0
            return {"id": f"{c.left}_{c.op}", "label": f"{c.left} change over {c.bars} candles {slope:+.2f} ({c.op})",
                    "ok": ok, "value": round(slope, 4), "threshold": 0.0}
        lv, rv = val(c.left), val(c.right)
        cid = f"{c.left}_{c.op}_{c.right}"
        if lv is None or rv is None:
            return {"id": cid, "label": f"{c.left} {c.op} {c.right}: unknown", "ok": None, "value": lv, "threshold": rv}
        ok = {"above": lv > rv, "below": lv < rv, "at_or_above": lv >= rv, "at_or_below": lv <= rv}[c.op]
        return {"id": cid, "label": f"{c.left} {lv:,.2f} {c.op} {c.right} {rv:,.2f}", "ok": ok, "value": lv,
                "threshold": rv}
