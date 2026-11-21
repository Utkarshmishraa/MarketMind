"""T-3516: bearish PE scenarios of the options lane in a NIFTY downtrend (the regime the live router vetoes), as one row of the nightly
research rule library (studies/research_rules_t3516.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no idea, no alert, no
order; the live veto (option_lane.qualification.by_regime downtrend: off, scenarios.baseline mapping downtrend: veto) and the S1 / S3
switches stay as they are.

Pre-registration: ``studies/t3516_bearish_lane_scenarios_preregistration.json`` (written 15 Nov 2026 before any figure of these lines).
The scenario logic is the live code: ``ideas.ideas.option_lane.scenarios.evaluate.judge`` with rules S1 / S3 and their settings from the
live registry (config/ideas.yaml). ``ResearchView`` stands in for the lane's View on closed 5-minute candles: the trend reading (ADX, DI, EMA
gap) on 15-minute candles of the closed history, VWAP skipped on an index (no volume, as live), the opening range and the previous day.
The regime is the lane's router classifier (``sideways_day_filter.regime_of``: NIFTY's closed 5-minute bars, one preparation).

Lines (pre-registration ``lines``): S1 as configured, S1 + breakdown confirmation, S3 per variant, S3 + trend-down filter, S3 + breakdown
confirmation, S3 + IV filter (India VIX, the only stored IV proxy). Readings: the exit's time (primary 60 minutes, neighbours 30 / 120).
"""
from __future__ import annotations

import bisect
import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

import shared.session
from backtest import research_rules as rr
from shared.contracts import indicators as ind

PREREG_FILE = "t3516_bearish_lane_scenarios_preregistration.json"
PREREG = json.loads((rr.STUDIES / PREREG_FILE).read_text(encoding="utf-8"))
LINES: dict = PREREG["lines"]
BARS = int(PREREG["regime"]["regime_bars"])
DOWN = PREREG["regime"]["wanted"]
TREND = PREREG["filters"]["trend"]
VIX_SESSIONS = int(PREREG["filters"]["vix"]["sessions"])
EXITS = {reading: int(minutes) for reading, minutes in PREREG["trade"]["readings"].items()}
MAX_PER_SESSION = 2
ROWS = ("BEARISH_LANE_PE_SCENARIOS",)
PARAMS = {"nifty_bars": True, "vix_bars": True}
SIDE = "PE"
STEP = timedelta(minutes=5)
SCENARIOS = ("S1", "S3")


@dataclass(frozen=True)
class Candle:
    at: datetime          # the candle's open (the lane's candle ``at``)
    open: float
    high: float
    low: float
    close: float
    volume: float


def live_scenarios() -> dict:
    """{S1, S3: the live registry's Scenario} (config/ideas.yaml option_lane.scenarios); ValueError when one is missing or invalid."""
    from ideas.ideas.option_lane.scenarios import registry
    from shared.contracts.ideas_params import load_params
    book = registry.load(load_params())
    if book is None:
        raise ValueError("option_lane.scenarios is absent from config/ideas.yaml")
    out = {}
    for sid in SCENARIOS:
        s = book.scenarios.get(sid)
        if s is None or not s.available:
            raise ValueError(f"scenario {sid} is not a valid entry of option_lane.scenarios")
        out[sid] = s
    return out


def line_scenarios(live: dict) -> dict:
    """{line: the Scenario it judges with}: a variant line keeps only its variant; the others are the live entry as configured."""
    out = {}
    for line, spec in LINES.items():
        s = live[spec["scenario"]]
        out[line] = replace(s, settings={**s.settings, "variants": [spec["variant"]]}) if spec["variant"] else s
    return out


class Trend:
    """ADX, +DI / -DI and the EMA gap on ``trend_minutes`` candles built on each session's grid from its open; ``at(t)`` reads the last
    candle closed by ``t``."""

    def __init__(self, sessions: dict, s: dict) -> None:
        size = timedelta(minutes=int(s["trend_minutes"]))
        rows = []
        for day in sorted(sessions):
            opened = shared.session.fetch_start(day)
            buckets: dict[int, list] = {}
            for b in sorted(sessions[day], key=lambda b: b.ts):
                if b.ts >= opened:
                    buckets.setdefault(int((b.ts - opened) / size), []).append(b)
            for k in sorted(buckets):
                g = buckets[k]
                rows.append((opened + (k + 1) * size, max(b.high for b in g), min(b.low for b in g), g[-1].close))
        self.closed = [r[0] for r in rows]
        h, lo, c = [r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows]
        period = int(s["adx_period"])
        self.adx = ind.adx(h, lo, c, period)
        self.plus, self.minus = ind.dmi(h, lo, c, period) if rows else ([], [])
        fast, slow = ind.ema(c, int(s["ema_fast"])), ind.ema(c, int(s["ema_slow"]))
        self.gap = [None if f is None or w is None else f - w for f, w in zip(fast, slow)]

    def at(self, t: datetime) -> dict:
        i = bisect.bisect_right(self.closed, t) - 1
        if i < 0:
            return {"adx": None, "plus_di": None, "minus_di": None, "ema_gap": None, "market_move": None, "why": "no closed candle"}
        return {"adx": self.adx[i], "plus_di": self.plus[i], "minus_di": self.minus[i], "ema_gap": self.gap[i], "market_move": None}


class ResearchView:
    """The lane View's reads on closed 5-minute candles of one session (``candles`` up to the judged one)."""

    def __init__(self, root: str, day: date, opened: datetime, candles: list, previous, trend: dict) -> None:
        self.root, self.day, self.opened, self._c, self._prev, self._trend = root, day, opened, candles, previous, trend
        self.at = candles[-1].at + STEP

    def candles(self, minutes: int) -> list:
        if int(minutes) != 5:
            raise ValueError(f"the research view holds 5-minute candles, not {minutes}")
        return self._c

    def session_vwap_now(self) -> float | None:
        c = self._c
        if not any(b.volume for b in c):
            return None   # an index has no volume: VWAP unavailable (the scenario records it skipped, as live)
        line = ind.session_vwap([b.high for b in c], [b.low for b in c], [b.close for b in c], [b.volume or 0.0 for b in c],
                                [self.day] * len(c))
        return line[-1] if line else None

    def candle_ema(self, minutes: int, period: int) -> float | None:
        closes = [b.close for b in self.candles(minutes)]
        line = ind.ema(closes, period) if len(closes) >= period else []
        return line[-1] if line else None

    def previous_day(self):
        return self._prev

    def opening_range(self, minutes: int):
        cut = self.opened + timedelta(minutes=minutes)
        rows = [b for b in self._c if b.at < cut]
        if self.at < cut or not rows:
            return None
        return max(b.high for b in rows), min(b.low for b in rows)

    def opening_range_note(self) -> str:
        return ""

    def trend(self, s: dict) -> dict:
        return dict(self._trend)


def trend_ok(t: dict) -> bool:
    """The pre-registered trend-down filter: ADX >= adx_min, -DI over +DI by di_gap, the fast EMA under the slow."""
    if None in (t.get("adx"), t.get("plus_di"), t.get("minus_di"), t.get("ema_gap")):
        return False
    return t["adx"] >= TREND["adx_min"] and t["minus_di"] - t["plus_di"] >= TREND["di_gap"] and t["ema_gap"] < 0


def vix_ok(vix: dict | None, day: date) -> bool:
    """The IV filter: the previous session's India VIX close at or under the median of the VIX_SESSIONS sessions before ``day``."""
    before = [vix[d] for d in sorted(vix or ()) if d < day][-VIX_SESSIONS:]
    return len(before) == VIX_SESSIONS and before[-1] <= median(before)


def walk(candles: list, i: int, entry: float, stop: float, minutes: int, side: int = -1) -> tuple[int, float, str]:
    """(exit candle, exit price, outcome) of a trade from candle ``i``'s close (``side`` -1 a short, +1 a long; T-4333 shares the walk): the stop
    (at the open when a candle opened beyond it), the first close at or after ``minutes`` from the entry, else the session's last close."""
    due = candles[i].at + STEP + timedelta(minutes=minutes)
    for j in range(i + 1, len(candles)):
        c = candles[j]
        if side < 0 and c.high >= stop:
            return j, max(stop, c.open), "STOP"
        if side > 0 and c.low <= stop:
            return j, min(stop, c.open), "STOP"
        if c.at + STEP >= due:
            return j, c.close, "TIME"
    return len(candles) - 1, candles[-1].close, "CLOSE"


def setups(inp: rr.RuleInput, scenarios: dict, regime) -> dict[str, list]:
    """{line: [(day, candles, entry candle, entry, stop)]}: every qualified PE setup of a line in a NIFTY downtrend, in time order."""
    from ideas.ideas.option_lane.scenarios.evaluate import SETUP, judge
    trend = Trend(inp.intraday, next(iter(scenarios.values())).settings)
    days = sorted(inp.intraday)
    found: dict[str, list] = {line: [] for line in LINES}
    vix_memo: dict[date, bool] = {}
    for k, day in enumerate(days):
        rows = sorted(inp.intraday[day], key=lambda b: b.ts)
        opened = shared.session.fetch_start(day)
        if not inp.scored(day) or not rows or rows[0].ts != opened:
            continue
        candles = [Candle(b.ts, b.open, b.high, b.low, b.close, b.volume or 0.0) for b in rows]
        prev = inp.intraday[days[k - 1]] if k else None
        previous = (max(b.high for b in prev), min(b.low for b in prev)) if prev else None
        for i in range(len(candles)):
            at = candles[i].at + STEP
            view = ResearchView(inp.symbol, day, opened, candles[:i + 1], previous, trend.at(at))
            judged: dict[int, object] = {}
            down = None
            for line, spec in LINES.items():
                s = scenarios[line]
                o = judged.setdefault(id(s), judge(s, view, SIDE))
                if o.kind != SETUP or (spec["trend"] and not trend_ok(view.trend(s.settings))):
                    continue
                if spec["vix"] and not vix_memo.setdefault(day, vix_ok(inp.vix, day)):
                    continue
                if down is None:
                    down = regime is not None and regime(at, BARS) == DOWN
                if not down:
                    break
                ei, entry = i, candles[i].close
                if spec["confirm"]:
                    if i + 1 >= len(candles) or not candles[i + 1].close < candles[i].low:
                        continue
                    ei, entry = i + 1, candles[i + 1].close
                if o.invalidation is not None and o.invalidation > entry:
                    found[line].append((day, candles, ei, entry, float(o.invalidation)))
    return found


def check_row(row: dict) -> None:
    if row.get("name") not in ROWS or str(row.get("detector")).split(":", 1)[-1] != "research_rule":
        raise ValueError(f"not a row of {PREREG_FILE}")
    if row.get("preregistration") != PREREG_FILE or (row.get("params") or {}) != PARAMS or row.get("sides") != "short":
        raise ValueError(f"params must be {PARAMS}, sides short and preregistration {PREREG_FILE}")
    live_scenarios()


def version_of(row: dict) -> str:
    """The live S1 / S3 entries and the scenario rule code are part of the rule: a change there is a new version (and new tries)."""
    from ideas.ideas.option_lane.scenarios import evaluate, rules
    live = live_scenarios()
    digest = hashlib.sha256("|".join(live[s].config_hash for s in SCENARIOS).encode())
    for module in (rules, evaluate):
        digest.update(Path(module.__file__).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """Each line's setups, walked once per reading (at most MAX_PER_SESSION a session, none while one is open)."""
    from backtest.tools.sideways_day_filter import regime_of
    if not inp.intraday or int(inp.bar_minutes or 0) != 5:
        return []
    found = setups(inp, line_scenarios(live_scenarios()), regime_of(inp.nifty))
    out = []
    for line, items in found.items():
        for reading, minutes in EXITS.items():
            if not inp.wants(reading):
                continue
            taken: dict[date, tuple[int, int]] = {}
            for day, candles, ei, entry, stop in items:
                n, busy = taken.get(day, (0, -1))
                if n >= MAX_PER_SESSION or ei <= busy:
                    continue
                xi, price, outcome = walk(candles, ei, entry, stop, minutes)
                taken[day] = (n + 1, xi)
                out.append(rr.event(line, reading, -1, day, day, entry, stop, None, (entry - price) / entry * 100, outcome, entry, price))
    return out


research_rule.tries = [(line, reading) for line in LINES for reading in EXITS]
