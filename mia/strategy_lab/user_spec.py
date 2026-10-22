"""The user's own strategies (T-1242, owner 22 Oct 2026): a typed, CLOSED schema; research only.

A user strategy is a set of conditions picked from a fixed catalogue: no code, no free expressions, no formula text.
Every field is a choice from a list or a number inside a bound from ``config/research_strategies.yaml``
(``user_strategies``). A spec with any problem is refused whole, with every problem listed in plain words.

Conditions are a discriminated union on ``kind``:

* ``compare_value``      an oscillator or range indicator against a number (``RSI(14) > 60``, ``ATR(14) < 120``)
* ``compare_indicator``  two price-scale series (``close crosses_above EMA(21)``, ``EMA(9) > SMA(50)``)

All conditions must hold on the same closed bar (AND). The direction is CE (the index is expected to rise) or PE (to
fall); stop = ``stop_atr`` x ATR(14) of the signal bar = 1R, target = ``target_r`` R. What a user strategy may do:
be replayed at night on the development split and shown as RESEARCH / USER. What it may never do: reach the live
idea pipeline, an alert, the inbox, the Desk or an order (tests/ops/test_user_strategies_no_live_path.py).
Pure Python, standard library + yaml.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Union

import yaml

from strategy_lab.spec import CONFIG_PATH

LABEL = "RESEARCH · USER STRATEGY · replay on development data only · never an alert or a trade · UNPROVEN"
COMPARATORS = (">", "<", ">=", "<=", "crosses_above", "crosses_below")
DIRECTIONS = ("CE", "PE")
CONDITION_KINDS = ("compare_value", "compare_indicator")
# id -> (label, scale, parameter names). Scale decides which condition kind may use it.
INDICATORS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "close": ("Close price", "price", ()),
    "ema": ("EMA", "price", ("length",)),
    "sma": ("SMA", "price", ("length",)),
    "vwap": ("Session VWAP", "price", ()),
    "supertrend": ("Supertrend line", "price", ("period", "multiplier")),
    "rsi": ("RSI (Wilder)", "oscillator", ("length",)),
    "atr": ("ATR (Wilder)", "points", ("length",)),
}
# D-002 (owner 8 Oct): an index has no volume, so its VWAP is UNAVAILABLE and never faked.
VWAP_UNAVAILABLE = "VWAP is unavailable on an index: an index has no traded volume (D-002)"
_NAME_RE = re.compile(r"^[A-Za-z0-9 _.()\-]{1,60}$")
_HM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_SPEC_KEYS = {"name", "instrument", "direction", "timeframe", "entry_from", "entry_until", "exit_by", "conditions",
              "stop_atr", "target_r"}


class UserSpecError(ValueError):
    """The strategy was refused. ``problems`` lists every reason."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("strategy refused: " + "; ".join(self.problems))


@dataclass(frozen=True)
class Bounds:
    instruments: tuple[str, ...]
    max_active: int
    max_conditions: int
    timeframes: tuple[str, ...]
    earliest_entry: str
    latest_entry: str
    latest_exit: str
    stop_atr: tuple[float, float]
    target_r: tuple[float, float]
    lengths: dict
    supertrend_period: tuple[int, ...]
    supertrend_multiplier: tuple[float, ...]
    value_ranges: dict
    night_job: dict


def load_bounds(path: Path | str | None = None) -> Bounds:
    data = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    u = data.get("user_strategies") or {}
    if not u:
        raise UserSpecError(["research_strategies.yaml has no user_strategies section"])
    session, st = u["session"], u["supertrend"]
    return Bounds(instruments=tuple(data.get("option_indices") or ()), max_active=int(u["max_active"]),
                  max_conditions=int(u["max_conditions"]), timeframes=tuple(u["timeframes"]),
                  earliest_entry=str(session["earliest_entry"]), latest_entry=str(session["latest_entry"]),
                  latest_exit=str(session["latest_exit"]),
                  stop_atr=(float(u["stop_atr"]["min"]), float(u["stop_atr"]["max"])),
                  target_r=(float(u["target_r"]["min"]), float(u["target_r"]["max"])),
                  lengths={k: tuple(int(x) for x in v) for k, v in u["lengths"].items()},
                  supertrend_period=tuple(int(x) for x in st["period"]),
                  supertrend_multiplier=tuple(float(x) for x in st["multiplier"]),
                  value_ranges={k: (float(v[0]), float(v[1])) for k, v in u["value_ranges"].items()},
                  night_job=dict(u.get("night_job") or {}))


# --------------------------------------------------------------------------------------------- typed spec


@dataclass(frozen=True)
class Operand:
    indicator: str
    length: int | None = None
    period: int | None = None
    multiplier: float | None = None

    @property
    def key(self) -> str:
        parts = [self.indicator] + [str(v) for v in (self.length, self.period, self.multiplier) if v is not None]
        return ":".join(parts)

    @property
    def label(self) -> str:
        name = INDICATORS[self.indicator][0]
        args = [str(v) for v in (self.length, self.period, self.multiplier) if v is not None]
        return f"{name}({', '.join(args)})" if args else name

    def to_dict(self) -> dict:
        out: dict[str, Any] = {"indicator": self.indicator}
        for k in ("length", "period", "multiplier"):
            if getattr(self, k) is not None:
                out[k] = getattr(self, k)
        return out


@dataclass(frozen=True)
class ValueCondition:
    left: Operand
    op: str
    value: float
    kind: str = "compare_value"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "left": self.left.to_dict(), "op": self.op, "value": self.value}

    @property
    def label(self) -> str:
        return f"{self.left.label} {self.op.replace('_', ' ')} {self.value:g}"


@dataclass(frozen=True)
class IndicatorCondition:
    left: Operand
    op: str
    right: Operand
    kind: str = "compare_indicator"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "left": self.left.to_dict(), "op": self.op, "right": self.right.to_dict()}

    @property
    def label(self) -> str:
        return f"{self.left.label} {self.op.replace('_', ' ')} {self.right.label}"


Condition = Union[ValueCondition, IndicatorCondition]


@dataclass(frozen=True)
class UserStrategySpec:
    name: str
    instrument: str
    direction: str
    timeframe: str
    entry_from: str
    entry_until: str
    exit_by: str
    conditions: tuple[Condition, ...]
    stop_atr: float
    target_r: float

    def to_dict(self) -> dict:
        return {"name": self.name, "instrument": self.instrument, "direction": self.direction,
                "timeframe": self.timeframe, "entry_from": self.entry_from, "entry_until": self.entry_until,
                "exit_by": self.exit_by, "conditions": [c.to_dict() for c in self.conditions],
                "stop_atr": self.stop_atr, "target_r": self.target_r}

    @property
    def fingerprint(self) -> str:
        """Identity of the rules (the name is not part of it: renaming does not make a new experiment)."""
        body = {k: v for k, v in self.to_dict().items() if k != "name"}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]

    def operands(self) -> list[Operand]:
        out: list[Operand] = []
        for c in self.conditions:
            out.append(c.left)
            if isinstance(c, IndicatorCondition):
                out.append(c.right)
        return out


# --------------------------------------------------------------------------------------------- parsing


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return None
    return float(v)


def _operand(raw: Any, where: str, b: Bounds, problems: list[str]) -> Operand | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: pick an indicator from the list")
        return None
    ind = raw.get("indicator")
    if ind not in INDICATORS:
        problems.append(f"{where}: unknown indicator {ind!r} (choose one of {', '.join(INDICATORS)})")
        return None
    allowed = {"indicator", *INDICATORS[ind][2]}
    extra = sorted(set(raw) - allowed)
    if extra:
        problems.append(f"{where}: {INDICATORS[ind][0]} takes no {', '.join(extra)}")
    length = period = multiplier = None
    if "length" in INDICATORS[ind][2]:
        length = raw.get("length")
        if isinstance(length, bool) or length not in b.lengths.get(ind, ()):
            problems.append(f"{where}: {INDICATORS[ind][0]} length must be one of {list(b.lengths.get(ind, ()))}")
            length = None
    if ind == "supertrend":
        period, multiplier = raw.get("period"), _number(raw.get("multiplier"))
        if isinstance(period, bool) or period not in b.supertrend_period:
            problems.append(f"{where}: Supertrend period must be one of {list(b.supertrend_period)}")
        if multiplier not in b.supertrend_multiplier:
            problems.append(f"{where}: Supertrend multiplier must be one of {list(b.supertrend_multiplier)}")
    return Operand(ind, length, period, multiplier)


def _hm(v: Any, where: str, problems: list[str]) -> str | None:
    if not isinstance(v, str) or not _HM_RE.match(v):
        problems.append(f"{where}: give a time like 09:30")
        return None
    return v


def parse_spec(raw: Any, bounds: Bounds | None = None) -> UserStrategySpec:
    """The typed spec, or :class:`UserSpecError` with every problem. Unknown keys anywhere are refused."""
    b = bounds or load_bounds()
    problems: list[str] = []
    if not isinstance(raw, dict):
        raise UserSpecError(["the strategy must be an object of the catalogue's fields"])
    extra = sorted(set(raw) - _SPEC_KEYS)
    if extra:
        problems.append(f"unknown fields {extra} (only the catalogue's fields are accepted)")
    name = raw.get("name")
    if not isinstance(name, str) or not _NAME_RE.match(name.strip() or "-"):
        problems.append("name: 1-60 letters, digits, spaces or . _ - ( )")
    if raw.get("instrument") not in b.instruments:
        problems.append(f"instrument must be one of {list(b.instruments)}")
    if raw.get("direction") not in DIRECTIONS:
        problems.append("direction must be CE or PE")
    if raw.get("timeframe") not in b.timeframes:
        problems.append(f"timeframe must be one of {list(b.timeframes)}")
    start = _hm(raw.get("entry_from"), "entry_from", problems)
    until = _hm(raw.get("entry_until"), "entry_until", problems)
    exit_by = _hm(raw.get("exit_by"), "exit_by", problems)
    if start and until and exit_by:
        if start < b.earliest_entry:
            problems.append(f"entry_from must be at or after {b.earliest_entry}")
        if until > b.latest_entry:
            problems.append(f"entry_until must be at or before {b.latest_entry}")
        if exit_by > b.latest_exit:
            problems.append(f"exit_by must be at or before {b.latest_exit}")
        if not start < until < exit_by:
            problems.append("times must run entry_from < entry_until < exit_by")
    stop, target = _number(raw.get("stop_atr")), _number(raw.get("target_r"))
    if stop is None or not b.stop_atr[0] <= stop <= b.stop_atr[1]:
        problems.append(f"stop_atr must be a number from {b.stop_atr[0]:g} to {b.stop_atr[1]:g}")
    if target is None or not b.target_r[0] <= target <= b.target_r[1]:
        problems.append(f"target_r must be a number from {b.target_r[0]:g} to {b.target_r[1]:g}")
    conds_raw = raw.get("conditions")
    conditions: list[Condition] = []
    if not isinstance(conds_raw, list) or not 1 <= len(conds_raw) <= b.max_conditions:
        problems.append(f"conditions: 1 to {b.max_conditions} conditions")
        conds_raw = conds_raw if isinstance(conds_raw, list) else []
    for i, c in enumerate(conds_raw[: b.max_conditions]):
        where = f"condition {i + 1}"
        if not isinstance(c, dict) or c.get("kind") not in CONDITION_KINDS:
            problems.append(f"{where}: kind must be one of {list(CONDITION_KINDS)}")
            continue
        kind = c["kind"]
        allowed = {"kind", "left", "op", "value"} if kind == "compare_value" else {"kind", "left", "op", "right"}
        extra = sorted(set(c) - allowed)
        if extra:
            problems.append(f"{where}: unknown fields {extra}")
        op = c.get("op")
        if op not in COMPARATORS:
            problems.append(f"{where}: comparator must be one of {list(COMPARATORS)}")
        left = _operand(c.get("left"), f"{where} left", b, problems)
        if kind == "compare_value":
            value = _number(c.get("value"))
            if left is not None:
                scale = INDICATORS[left.indicator][1]
                if scale == "price":
                    problems.append(f"{where}: {left.label} is a price; compare it with another price series, "
                                    "not a fixed number")
                elif value is None or not (b.value_ranges[left.indicator][0] <= value
                                           <= b.value_ranges[left.indicator][1]):
                    lo, hi = b.value_ranges[left.indicator]
                    problems.append(f"{where}: the number must be from {lo:g} to {hi:g}")
            if left is not None and value is not None and op in COMPARATORS:
                conditions.append(ValueCondition(left, op, value))
        else:
            right = _operand(c.get("right"), f"{where} right", b, problems)
            for side in (left, right):
                if side is not None and INDICATORS[side.indicator][1] != "price":
                    problems.append(f"{where}: {side.label} is not a price series; compare it with a number")
            if left is not None and right is not None and left == right:
                problems.append(f"{where}: both sides are the same series")
            if left is not None and right is not None and op in COMPARATORS:
                conditions.append(IndicatorCondition(left, op, right))
    for c in conditions:
        if "vwap" in {c.left.indicator, getattr(getattr(c, "right", None), "indicator", None)} \
                and raw.get("instrument") in b.instruments:
            problems.append(VWAP_UNAVAILABLE)
            break
    if problems:
        raise UserSpecError(problems)
    return UserStrategySpec(name=name.strip(), instrument=raw["instrument"], direction=raw["direction"],
                            timeframe=raw["timeframe"], entry_from=start, entry_until=until, exit_by=exit_by,
                            conditions=tuple(conditions), stop_atr=stop, target_r=target)


def catalogue(bounds: Bounds | None = None) -> dict:
    """Everything the builder form may offer (dropdowns only). Served read-only to the UI."""
    b = bounds or load_bounds()
    indicators = []
    for ind, (label, scale, params) in INDICATORS.items():
        item: dict[str, Any] = {"id": ind, "label": label, "scale": scale, "params": {}}
        if "length" in params:
            item["params"]["length"] = list(b.lengths.get(ind, ()))
        if ind == "supertrend":
            item["params"] = {"period": list(b.supertrend_period), "multiplier": list(b.supertrend_multiplier)}
        if ind in b.value_ranges:
            item["value_range"] = list(b.value_ranges[ind])
        if ind == "vwap":
            item["unavailable"] = VWAP_UNAVAILABLE      # every allowed instrument is an index
        indicators.append(item)
    return {"label": LABEL, "indicators": indicators, "comparators": list(COMPARATORS),
            "condition_kinds": list(CONDITION_KINDS), "instruments": list(b.instruments),
            "directions": list(DIRECTIONS), "timeframes": list(b.timeframes),
            "session": {"earliest_entry": b.earliest_entry, "latest_entry": b.latest_entry,
                        "latest_exit": b.latest_exit},
            "stop_atr": list(b.stop_atr), "target_r": list(b.target_r), "max_active": b.max_active,
            "max_conditions": b.max_conditions}
