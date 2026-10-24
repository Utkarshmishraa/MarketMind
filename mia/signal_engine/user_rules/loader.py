"""T-643: loader and validator of ``mia/config/user_rules.yaml`` (the user's own rules, SHADOW forward-test only).

Schema: docs/research/2026-10-custom-conditions-catalog.md section 5 ("P1-lite": the subset V1-V3 need). The file is
refused AS A WHOLE on any problem (fail closed): unknown keys, unknown indicators, impossible values or a bad switch
raise :class:`UserRulesError` with every problem listed in plain words, and nothing is evaluated.

The on/off switch is ``user_rules.enabled`` (default false). A machine-local override file
(``/etc/mia/user_rules.override.yaml``, env ``MIA_USER_RULES_OVERRIDE``) holding ``enabled: true|false`` wins over the
committed value, so the live machine can be switched without a code change and an update cannot undo it. A damaged
override means OFF. Both are read once when the signal engine starts: a change needs a restart of the
live-signals container (``docker restart marketmind-prod-live-signals``).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from ..config import MIA_ROOT

DEFAULT_PATH = MIA_ROOT / "config" / "user_rules.yaml"
OVERRIDE_ENV = "MIA_USER_RULES_OVERRIDE"
OVERRIDE_DEFAULT = Path("/etc/mia/user_rules.override.yaml")
SCHEMA_VERSION = 1
TIMEFRAMES = ("5m", "15m", "60m")                 # the engine's TimeframeStack builds these (bars.TF_MINUTES)
EMA_LENGTHS = (9, 21, 44, 200)                     # what the engine's IndicatorSeries carries (indicators._EMA_FIELDS)
PRICE_SERIES = ("open", "high", "low", "close")
OPS = ("above", "below", "at_or_above", "at_or_below", "rising", "falling")
LEVELS = ("or_high", "or_low")
LABEL = "SHADOW · your rule · advisory · not a trade instruction · UNPROVEN"
_ID_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_HM_RE = re.compile(r"^\d{2}:\d{2}$")
_ANCHOR_RE = re.compile(r"^(INDEX|CM_CAS)\.(open|close)([+-]\d{1,3}m)?$")


class UserRulesError(ValueError):
    """The rule file was refused. ``problems`` lists every reason (also joined into the message)."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("user_rules.yaml refused: " + "; ".join(self.problems))


@dataclass(frozen=True)
class Define:
    name: str
    kind: str                     # ema | atr | big_candle | or_high | or_low
    timeframe: Optional[str] = None
    length: Optional[int] = None
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Cond:
    kind: str                     # is | compare | slope
    left: Optional[str] = None
    op: Optional[str] = None
    right: Any = None
    bars: Optional[int] = None


@dataclass(frozen=True)
class Exits:
    atr: str
    stop_atr: float
    targets_atr: tuple
    time_exit: str                # schedule anchor, e.g. INDEX.close


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    instrument: str
    check_on: str
    active_from: str
    active_to: str
    alert_when: str               # every_bar | becomes_true
    cooldown_minutes: float
    max_per_day: int
    defines: dict
    conditions: tuple
    exits: Exits
    session_segment: str
    source: str
    rule_hash: str
    raw: dict


@dataclass(frozen=True)
class RuleSet:
    enabled: bool
    enabled_source: str           # "file" | "override"
    rules: tuple
    path: str
    file_hash: str

    def instruments(self) -> set:
        return {r.instrument for r in self.rules}


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _time_ok(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    t = v.strip()
    if _HM_RE.match(t):
        h, m = int(t[:2]), int(t[3:])
        return h < 24 and m < 60
    return bool(_ANCHOR_RE.match(t))


def _unknown(where: str, d: dict, allowed: set, problems: list) -> None:
    for k in d:
        if k not in allowed:
            problems.append(f"{where}: unknown key '{k}' (allowed: {', '.join(sorted(allowed))})")


def _define(rid: str, name: str, spec: Any, check_on: str, problems: list) -> Optional[Define]:
    where = f"rule {rid} define.{name}"
    if not isinstance(spec, dict):
        problems.append(f"{where}: must be a mapping")
        return None
    if "indicator" in spec:
        ind = spec.get("indicator")
        tf = spec.get("timeframe", check_on)
        if tf != check_on:
            problems.append(f"{where}: timeframe {tf!r} differs from check_on {check_on!r} (multi-timeframe rules are not "
                            "supported yet)")
        length = spec.get("length")
        if ind == "ema":
            _unknown(where, spec, {"indicator", "length", "source", "timeframe"}, problems)
            if spec.get("source", "close") != "close":
                problems.append(f"{where}: source must be close")
            if length not in EMA_LENGTHS:
                problems.append(f"{where}: EMA length {length!r} is not live in the engine (allowed: "
                                f"{', '.join(map(str, EMA_LENGTHS))})")
            return Define(name, "ema", tf, length if isinstance(length, int) else None)
        if ind == "atr":
            _unknown(where, spec, {"indicator", "length", "timeframe"}, problems)
            if not (isinstance(length, int) and not isinstance(length, bool) and 2 <= length <= 100):
                problems.append(f"{where}: ATR length must be a whole number 2-100, got {length!r}")
            return Define(name, "atr", tf, length if isinstance(length, int) else None)
        problems.append(f"{where}: unknown indicator {ind!r} (supported now: ema, atr)")
        return None
    if spec.get("pattern") == "big_candle":
        _unknown(where, spec, {"pattern", "timeframe", "colour", "body_min_atr", "atr", "atr_bar", "close_in_top_pct"},
                 problems)
        if spec.get("timeframe", check_on) != check_on:
            problems.append(f"{where}: timeframe differs from check_on {check_on!r}")
        if spec.get("colour") not in ("green", "red"):
            problems.append(f"{where}: colour must be green or red")
        if not (_num(spec.get("body_min_atr")) and 0 < spec["body_min_atr"] <= 10):
            problems.append(f"{where}: body_min_atr must be a number above 0 and at most 10, got {spec.get('body_min_atr')!r}")
        if not (_num(spec.get("close_in_top_pct")) and 0 < spec["close_in_top_pct"] <= 100):
            problems.append(f"{where}: close_in_top_pct must be a number in (0, 100], got {spec.get('close_in_top_pct')!r}")
        if spec.get("atr_bar", "previous") not in ("previous", "current"):
            problems.append(f"{where}: atr_bar must be previous or current")
        if not isinstance(spec.get("atr"), str):
            problems.append(f"{where}: atr must name an ATR defined in this rule")
        return Define(name, "big_candle", check_on, None,
                      {"colour": spec.get("colour"), "body_min_atr": spec.get("body_min_atr"), "atr": spec.get("atr"),
                       "atr_bar": spec.get("atr_bar", "previous"), "close_in_top_pct": spec.get("close_in_top_pct")})
    if spec.get("level") in LEVELS:
        _unknown(where, spec, {"level", "minutes"}, problems)
        mins = spec.get("minutes")
        if not (isinstance(mins, int) and not isinstance(mins, bool) and 1 <= mins <= 120):
            problems.append(f"{where}: opening-range minutes must be a whole number 1-120, got {mins!r}")
        return Define(name, spec["level"], None, None, {"minutes": mins})
    problems.append(f"{where}: needs indicator (ema, atr), pattern (big_candle) or level (or_high, or_low)")
    return None


def _condition(rid: str, i: int, c: Any, defines: dict, problems: list) -> Optional[Cond]:
    where = f"rule {rid} when.all[{i}]"
    if not isinstance(c, dict):
        problems.append(f"{where}: must be a mapping")
        return None
    if "is" in c:
        _unknown(where, c, {"is"}, problems)
        d = defines.get(c["is"])
        if d is None or d.kind != "big_candle":
            problems.append(f"{where}: 'is' must name a pattern defined in this rule, got {c['is']!r}")
        return Cond("is", left=c["is"])
    op = c.get("op")
    if op not in OPS:
        problems.append(f"{where}: op must be one of {', '.join(OPS)}, got {op!r}")
        return None
    left = c.get("left")
    if op in ("rising", "falling"):
        _unknown(where, c, {"left", "op", "bars"}, problems)
        if left not in defines or defines[left].kind not in ("ema", "atr"):
            problems.append(f"{where}: {op} needs left = an indicator defined in this rule, got {left!r}")
        bars = c.get("bars")
        if not (isinstance(bars, int) and not isinstance(bars, bool) and 1 <= bars <= 50):
            problems.append(f"{where}: bars must be a whole number 1-50, got {bars!r}")
        return Cond("slope", left=left, op=op, bars=bars)
    _unknown(where, c, {"left", "op", "right", "timeframe"}, problems)
    names = set(PRICE_SERIES) | {n for n, d in defines.items() if d.kind in ("ema", "atr", "or_high", "or_low")}
    if left not in names:
        problems.append(f"{where}: left must be a price ({', '.join(PRICE_SERIES)}) or a defined indicator/level, got {left!r}")
    right = c.get("right")
    if not (_num(right) or right in names):
        problems.append(f"{where}: right must be a number, a price or a defined indicator/level, got {right!r}")
    return Cond("compare", left=left, op=op, right=right)


def _rule(raw: Any, idx: int, problems: list) -> Optional[Rule]:
    if not isinstance(raw, dict):
        problems.append(f"rules[{idx}]: must be a mapping")
        return None
    rid = raw.get("id")
    if not (isinstance(rid, str) and _ID_RE.match(rid)):
        problems.append(f"rules[{idx}]: id must be lower-case letters, digits or _ (1-64), got {rid!r}")
        rid = f"#{idx}"
    _unknown(f"rule {rid}", raw, {"id", "name", "enabled", "instrument", "check_on", "active_hours", "alert_when",
                                  "cooldown", "max_per_day", "define", "when", "entry", "exits", "session_segment",
                                  "source"}, problems)
    if not isinstance(raw.get("enabled", True), bool):
        problems.append(f"rule {rid}: enabled must be true or false")
    if not isinstance(raw.get("name"), str) or not raw["name"].strip():
        problems.append(f"rule {rid}: name is required")
    if not isinstance(raw.get("instrument"), str) or not raw["instrument"].strip():
        problems.append(f"rule {rid}: instrument is required (for example \"NIFTY 50\")")
    check_on = raw.get("check_on")
    if check_on not in TIMEFRAMES:
        problems.append(f"rule {rid}: check_on must be one of {', '.join(TIMEFRAMES)}, got {check_on!r}")
    ah = raw.get("active_hours")
    if not (isinstance(ah, dict) and set(ah) == {"from", "to"} and _time_ok(ah.get("from")) and _time_ok(ah.get("to"))):
        problems.append(f"rule {rid}: active_hours must be {{from: .., to: ..}} with HH:MM or a schedule anchor such as "
                        "INDEX.open+15m")
        ah = {"from": "00:00", "to": "00:00"}
    if raw.get("alert_when", "every_bar") not in ("every_bar", "becomes_true"):
        problems.append(f"rule {rid}: alert_when must be every_bar or becomes_true")
    cd = raw.get("cooldown")
    if not (isinstance(cd, dict) and set(cd) == {"minutes"} and _num(cd["minutes"]) and 0 <= cd["minutes"] <= 375):
        problems.append(f"rule {rid}: cooldown must be {{minutes: 0-375}}")
        cd = {"minutes": 0}
    mpd = raw.get("max_per_day")
    if not (isinstance(mpd, int) and not isinstance(mpd, bool) and 1 <= mpd <= 50):
        problems.append(f"rule {rid}: max_per_day must be a whole number 1-50, got {mpd!r}")
        mpd = 1
    seg = raw.get("session_segment", "INDEX")
    if seg not in ("INDEX", "CM_CAS"):
        problems.append(f"rule {rid}: session_segment must be INDEX or CM_CAS")
    defines: dict = {}
    dspec = raw.get("define")
    if not isinstance(dspec, dict) or not dspec:
        problems.append(f"rule {rid}: define must be a non-empty mapping")
        dspec = {}
    for name, spec in dspec.items():
        if not (isinstance(name, str) and _ID_RE.match(name)) or name in PRICE_SERIES:
            problems.append(f"rule {rid}: define name {name!r} must be lower-case letters, digits or _ and not a price name")
            continue
        d = _define(str(rid), name, spec, check_on if check_on in TIMEFRAMES else "15m", problems)
        if d is not None:
            defines[name] = d
    for d in defines.values():
        if d.kind == "big_candle" and (d.params["atr"] not in defines or defines[d.params["atr"]].kind != "atr"):
            problems.append(f"rule {rid} define.{d.name}: atr {d.params['atr']!r} is not an ATR defined in this rule")
    when = raw.get("when")
    if not (isinstance(when, dict) and set(when) == {"all"} and isinstance(when["all"], list) and when["all"]):
        problems.append(f"rule {rid}: when must be {{all: [conditions]}} (any/nesting are not supported yet)")
        when = {"all": []}
    conds = [c for c in (_condition(str(rid), i, c, defines, problems) for i, c in enumerate(when["all"])) if c]
    entry = raw.get("entry", {"reference": "next_open"})
    if entry != {"reference": "next_open"}:
        problems.append(f"rule {rid}: entry must be {{reference: next_open}}")
    ex = raw.get("exits")
    exits = None
    if not isinstance(ex, dict):
        problems.append(f"rule {rid}: exits is required ({{atr, stop_atr, targets_atr, time_exit}})")
    else:
        _unknown(f"rule {rid} exits", ex, {"atr", "stop_atr", "targets_atr", "time_exit"}, problems)
        if ex.get("atr") not in defines or defines[ex.get("atr")].kind != "atr":
            problems.append(f"rule {rid} exits: atr must name an ATR defined in this rule")
        if not (_num(ex.get("stop_atr")) and 0 < ex["stop_atr"] <= 10):
            problems.append(f"rule {rid} exits: stop_atr must be a number above 0 and at most 10")
        tg = ex.get("targets_atr")
        if not (isinstance(tg, list) and tg and all(_num(t) and 0 < t <= 20 for t in tg) and len(tg) <= 4):
            problems.append(f"rule {rid} exits: targets_atr must be a list of 1-4 numbers above 0")
            tg = []
        if not (isinstance(ex.get("time_exit"), str) and _ANCHOR_RE.match(ex["time_exit"].strip())):
            problems.append(f"rule {rid} exits: time_exit must be a schedule anchor such as INDEX.close")
        exits = Exits(str(ex.get("atr")), float(ex.get("stop_atr") or 0), tuple(float(t) for t in tg),
                      str(ex.get("time_exit", "")).strip())
    if raw.get("enabled", True) is False:
        return None
    return Rule(id=str(rid), name=str(raw.get("name", "")).strip(), instrument=str(raw.get("instrument", "")).strip(),
                check_on=str(check_on), active_from=str(ah["from"]).strip(), active_to=str(ah["to"]).strip(),
                alert_when=raw.get("alert_when", "every_bar"), cooldown_minutes=float(cd["minutes"]),
                max_per_day=int(mpd), defines=defines, conditions=tuple(conds), exits=exits, session_segment=seg,
                source=str(raw.get("source", "")), rule_hash=_hash(raw), raw=raw)


def _override(path: Optional[Path]) -> Optional[bool]:
    """True/False from the machine-local override file; None when absent. Damaged -> False (OFF, fail closed)."""
    p = Path(path) if path is not None else Path(os.environ.get(OVERRIDE_ENV) or OVERRIDE_DEFAULT)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        return False
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    if isinstance(data, dict) and set(data) == {"enabled"} and isinstance(data["enabled"], bool):
        return data["enabled"]
    return False


def parse(data: Any, *, path: str = "<memory>", override: Optional[bool] = None) -> RuleSet:
    """Validate a parsed document. Raises UserRulesError listing every problem."""
    problems: list[str] = []
    if not isinstance(data, dict):
        raise UserRulesError(["the file must be a YAML mapping"])
    _unknown("file", data, {"schema_version", "user_rules", "rules"}, problems)
    if data.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}, got {data.get('schema_version')!r}")
    ur = data.get("user_rules")
    if not (isinstance(ur, dict) and set(ur) == {"enabled"} and isinstance(ur["enabled"], bool)):
        problems.append("user_rules must be {enabled: true|false} (the on/off switch)")
        ur = {"enabled": False}
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list):
        problems.append("rules must be a list")
        raw_rules = []
    rules = [r for r in (_rule(x, i, problems) for i, x in enumerate(raw_rules)) if r is not None]
    ids = [x.get("id") for x in raw_rules if isinstance(x, dict)]
    for dup in sorted({i for i in ids if isinstance(i, str) and ids.count(i) > 1}):
        problems.append(f"rule id {dup!r} is used more than once")
    if problems:
        raise UserRulesError(problems)
    enabled = ur["enabled"] if override is None else override
    return RuleSet(enabled=enabled, enabled_source="file" if override is None else "override", rules=tuple(rules),
                   path=path, file_hash=_hash(data))


def load(path: Optional[Path] = None, override_path: Optional[Path] = None) -> RuleSet:
    """Read and validate the rule file (+ the machine override of the switch). Raises UserRulesError."""
    p = Path(path or DEFAULT_PATH)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise UserRulesError([f"cannot read {p.name}: {type(exc).__name__}"]) from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark is not None else ""
        raise UserRulesError([f"not valid YAML{where}"]) from None
    return parse(data, path=str(p), override=_override(override_path))
