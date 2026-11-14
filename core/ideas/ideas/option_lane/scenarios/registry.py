"""The scenario registry (MM-MVP-001, 003, 013, 014): ``option_lane.scenarios`` of config/ideas.yaml, the ONE source.

Shape (every value in the file, none in code):

    scenarios:
      strategy_id: ...                   # the lane's strategy (every audit row names it)
      baseline: {strategy_id, config_hash, mapping: {uptrend: B1, sideways: R, downtrend: veto}}
      regime_states: {lookback_bars, max_changes}     # the environment's transition reading (regime_state.py)
      common: {...}                      # what every rule scenario shares unless its entry says otherwise
      entries: {B1: {...}, R: {...}, B2: {...}, ..., T1: {...}}

An entry is one of three engines: ``baseline`` (B1, R: the live router's rule for one regime, ``regime``), ``rule`` (a
scenario of rules.py, judged on closed bars) or ``policy`` (T1, the transition policy). A rule entry's effective
settings are ``common`` deep-merged with the entry, plus what the lane already decides once: the checks' limits
(option_lane quote_max_age_s, max_half_spread_pct, min_oi_lots, min_volume_lots), the expiry floor
(options.min_sessions_to_expiry) and the targets (options.targets_r) unless the entry sets its own. Its config hash is
a short sha256 of exactly those settings, so a changed value anywhere it reads is a new hash. Every entry's hash (rule, baseline or policy) is its
content only: the switch (``enabled``) and the ``maturity`` are recorded apart and never change it (MVP 029).

Failure isolation (MM-MVP-015): an invalid ENTRY makes only that scenario unavailable (``problem`` says why; recorded,
never alerting); an invalid block shape raises ScenarioConfigError and the runner then runs the baseline alone.
Maturity: experimental -> shadow-validated -> approved (owner's call); an enabled experimental scenario alerts labelled
EXPERIMENTAL. Pure: params in, a Book out.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, field

from ideas.ideas.options import EXPIRY_RULES, STRIKE_RULES

BASELINE, RULE, POLICY = "baseline", "rule", "policy"
MATURITIES = ("experimental", "shadow-validated", "approved")
MATURITY_WORDS = {"experimental": "EXPERIMENTAL", "shadow-validated": "SHADOW-VALIDATED", "approved": ""}
REGIME_STATES = ("uptrend", "downtrend", "sideways", "bullish_transition", "bearish_transition", "uncertain")
TRANSITIONS = ("bullish_transition", "bearish_transition")
BASE_REGIMES = ("uptrend", "downtrend", "sideways")
VETO = "veto"
CONFIRMATIONS = ("vwap_side", "ema_side", "di_side", "candle_body", "market_side")
RECORDED_APART = ("enabled", "maturity")   # the owner's switch and the stage: never part of a config hash
MERGED = ("contract", "liquidity", "exits", "risk", "qualification")   # deep-merged from common
LANE_LIQUIDITY = ("quote_max_age_s", "max_half_spread_pct", "min_oi_lots", "min_volume_lots")   # from option_lane
ENTRY_KEYS = frozenset({"name", "engine", "regime", "enabled", "maturity", "version", "instruments", "regimes", "sides",
                        "timeframe_minutes", "trend_minutes", "adx_period", "ema_fast", "ema_slow", "trigger",
                        "qualification", "confirmations", "min_confirmations", "min_body_pct", "missing_vwap",
                        "contract", "liquidity", "exits", "risk", "priority", "variants", "research_sample", "allow",
                        "uncertain", "opening_range_minutes"})


class ScenarioConfigError(ValueError):
    """option_lane.scenarios has an invalid shape: no scenario runs (the baseline lane runs alone) and the log says why."""


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    name: str
    engine: str
    enabled: bool
    maturity: str
    version: int
    settings: dict = field(default_factory=dict, compare=False)   # the effective settings (rule) / the entry
    config_hash: str = ""
    problem: str | None = None        # why it is unavailable (an invalid entry); None = available

    @property
    def available(self) -> bool:
        return self.problem is None

    @property
    def label(self) -> str:
        """'EXPERIMENTAL' / 'SHADOW-VALIDATED' / '' (approved): the word an alert of this scenario carries."""
        return MATURITY_WORDS.get(self.maturity, self.maturity.upper())

    def facts(self, variant: str | None = None) -> dict:
        return {"id": self.scenario_id, "name": self.name, "engine": self.engine, "version": self.version,
                "maturity": self.maturity, "config_hash": self.config_hash, "enabled": self.enabled,
                "variant": variant}


@dataclass(frozen=True)
class Book:
    strategy_id: str
    baseline: dict                    # strategy_id, config_hash (configured), live_hash, matches, mapping
    regime_states: dict
    scenarios: dict                   # id -> Scenario

    def rules(self) -> list[Scenario]:
        """The rule scenarios that run: switched on and valid, by priority then id."""
        out = [s for s in self.scenarios.values() if s.engine == RULE and s.enabled and s.available]
        return sorted(out, key=lambda s: (s.settings["priority"], s.scenario_id))

    def unavailable(self) -> list[Scenario]:
        """The switched-on scenarios whose entry is invalid (each refuses with its problem; the others run)."""
        return [s for s in self.scenarios.values() if s.enabled and not s.available]

    @property
    def policy(self) -> Scenario | None:
        return next((s for s in self.scenarios.values() if s.engine == POLICY), None)

    def baseline_for(self, regime: str | None) -> Scenario | None:
        """The baseline scenario the live router's ``regime`` rule is (B1 uptrend, R sideways); None: vetoed / unknown."""
        sid = self.baseline["mapping"].get(regime) if regime else None
        return self.scenarios.get(sid) if sid and sid != VETO else None

    def allowed(self, scenario: Scenario, state: str) -> tuple[bool, str, Scenario | None]:
        """(may run, why, the T1 policy when it let it run) for ``scenario`` in the environment ``state``. A transition
        runs only what an enabled T1 allows; uncertain and unknown run nothing (fail closed)."""
        if state in TRANSITIONS:
            policy = self.policy
            if policy is None or not policy.enabled or not policy.available:
                return False, f"NIFTY in a {state.replace('_', ' ')}: the transition policy (T1) is off", None
            if scenario.scenario_id not in policy.settings["allow"].get(state, ()):
                return False, f"NIFTY in a {state.replace('_', ' ')}: T1 does not allow {scenario.scenario_id}", None
            return True, f"T1 allows {scenario.scenario_id} in a {state.replace('_', ' ')}", policy
        if state not in scenario.settings["regimes"]:
            return False, f"NIFTY {state.replace('_', ' ')}: not a regime of {scenario.scenario_id}", None
        return True, f"NIFTY {state}", None


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def _content(entry: dict) -> dict:
    """An entry without what is recorded apart from its hash (the switch and the maturity): the hash is the content."""
    return {k: v for k, v in entry.items() if k not in RECORDED_APART}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in over.items():
        out[key] = _merge(out[key], value) if key in MERGED and isinstance(out.get(key), dict) and isinstance(value, dict) \
            else copy.deepcopy(value)
    return out


def _num(value, low: float, high: float, whole: bool = False) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return False
    return low <= value <= high and (not whole or float(value).is_integer())


def _need(ok: bool, why: str) -> None:
    if not ok:
        raise ScenarioConfigError(why)


def load(params: dict) -> Book | None:
    """The Book of ``option_lane.scenarios`` (None when the block is absent: the baseline lane runs alone)."""
    block = ((params or {}).get("option_lane") or {}).get("scenarios")
    if block is None:
        return None
    _need(isinstance(block, dict), "option_lane scenarios: a block")
    _need(isinstance(block.get("strategy_id"), str) and block["strategy_id"].strip() != "",
          "option_lane scenarios strategy_id: a name")
    base = block.get("baseline")
    _need(isinstance(base, dict) and isinstance(base.get("strategy_id"), str) and isinstance(base.get("config_hash"), str),
          "option_lane scenarios baseline: strategy_id and config_hash")
    mapping = base.get("mapping")
    _need(isinstance(mapping, dict) and set(mapping) == set(BASE_REGIMES),
          f"option_lane scenarios baseline mapping: exactly {', '.join(BASE_REGIMES)}")
    states = block.get("regime_states")
    _need(isinstance(states, dict) and _num(states.get("lookback_bars"), 1, 24, True)
          and _num(states.get("max_changes"), 1, 24, True),
          "option_lane scenarios regime_states: lookback_bars and max_changes, whole numbers 1-24")
    common, entries = block.get("common"), block.get("entries")
    _need(isinstance(common, dict) and isinstance(entries, dict) and entries,
          "option_lane scenarios: a common block and entries")
    lane = (params or {}).get("option_lane") or {}
    options = (params or {}).get("options") or {}
    inherited = {"liquidity": {k: lane.get(k) for k in LANE_LIQUIDITY},
                 "contract": {"min_sessions_to_expiry": options.get("min_sessions_to_expiry")},
                 "exits": {"targets_r": options.get("targets_r")}}
    scenarios = {sid: _entry(str(sid), entry, common, inherited) for sid, entry in entries.items()}
    for regime, sid in mapping.items():
        if sid == VETO:
            continue
        _need(sid in scenarios and scenarios[sid].engine == BASELINE and scenarios[sid].settings.get("regime") == regime,
              f"option_lane scenarios baseline mapping {regime}: a baseline entry for that regime, or {VETO}")
    for s in scenarios.values():
        if s.engine == POLICY and s.available:
            unknown = {x for names in s.settings["allow"].values() for x in names} - set(scenarios)
            if unknown:
                scenarios[s.scenario_id] = _broken(s.scenario_id, s.settings, f"allows unknown scenarios {sorted(unknown)}")
    qualification = lane.get("qualification")
    live = _qualification_hash(qualification)
    baseline = {"strategy_id": base["strategy_id"], "config_hash": base["config_hash"], "live_hash": live,
                "matches": live == base["config_hash"], "mapping": dict(mapping)}
    return Book(block["strategy_id"], baseline, {"lookback_bars": int(states["lookback_bars"]),
                                                 "max_changes": int(states["max_changes"])}, scenarios)


def _qualification_hash(block) -> str | None:
    """qualify.version of option_lane.qualification as configured (the baseline's hash); None without the block."""
    if not isinstance(block, dict):
        return None
    from ideas.ideas.option_lane import qualify
    return qualify.version(block)


def _broken(sid: str, entry, why: str) -> Scenario:
    entry = entry if isinstance(entry, dict) else {}
    enabled = entry.get("enabled") is True
    return Scenario(sid, str(entry.get("name") or sid), str(entry.get("engine") or RULE), enabled,
                    entry.get("maturity") if entry.get("maturity") in MATURITIES else "experimental",
                    int(entry["version"]) if _num(entry.get("version"), 1, 10000, True) else 0, dict(entry),
                    _hash(_content(entry)), f"{sid}: {why}")


def _entry(sid: str, entry, common: dict, inherited: dict) -> Scenario:
    try:
        return _valid(sid, entry, common, inherited)
    except ScenarioConfigError as exc:
        return _broken(sid, entry, str(exc))


def _head(sid: str, entry: dict) -> tuple[str, bool, str, int]:
    _need(isinstance(entry.get("name"), str) and entry["name"].strip() != "", "name: a text")
    _need(isinstance(entry.get("enabled"), bool), "enabled: true or false")
    _need(entry.get("maturity") in MATURITIES, f"maturity: one of {', '.join(MATURITIES)}")
    _need(_num(entry.get("version"), 1, 10000, True), "version: a whole number from 1")
    return entry["name"], entry["enabled"], entry["maturity"], int(entry["version"])


def _valid(sid: str, entry, common: dict, inherited: dict) -> Scenario:
    _need(isinstance(entry, dict), "an entry block")
    _need(not set(entry) - ENTRY_KEYS, f"unknown keys {sorted(set(entry) - ENTRY_KEYS)}")
    engine = entry.get("engine", RULE)
    name, enabled, maturity, version = _head(sid, entry)
    if engine == BASELINE:
        _need(entry.get("regime") in BASE_REGIMES, f"regime: one of {', '.join(BASE_REGIMES)}")
        return Scenario(sid, name, BASELINE, enabled, maturity, version, dict(entry), _hash({"id": sid, **_content(entry)}))
    if engine == POLICY:
        allow = entry.get("allow")
        _need(isinstance(allow, dict) and set(allow) <= set(TRANSITIONS)
              and all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in allow.values()),
              f"allow: {{{', '.join(TRANSITIONS)}: [scenario ids]}}")
        _need(entry.get("uncertain") == "block", "uncertain: block (an uncertain market runs no scenario)")
        settings = {"allow": {k: tuple(v) for k, v in allow.items()}, "uncertain": "block"}
        return Scenario(sid, name, POLICY, enabled, maturity, version, settings, _hash({"id": sid, **_content(entry)}))
    _need(engine == RULE, f"engine: {BASELINE}, {RULE} or {POLICY}")
    from ideas.ideas.option_lane.scenarios import rules
    _need(sid in rules.RULES, f"no rule is written for {sid} (one of {', '.join(sorted(rules.RULES))})")
    merged = _merge(_merge(inherited, common), entry)
    for key in ("name", "enabled", "maturity", "version", "engine"):
        merged.pop(key, None)
    _check_rule(sid, merged)
    check_settings(sid, merged)
    return Scenario(sid, name, RULE, enabled, maturity, version, merged, _hash({"id": sid, "version": version, **merged}))


def _check_rule(sid: str, s: dict) -> None:
    _need(isinstance(s.get("instruments"), list) and s["instruments"]
          and all(isinstance(x, str) and x.strip() for x in s["instruments"]), "instruments: a list of option roots")
    s["instruments"] = [x.strip().upper() for x in s["instruments"]]
    _need(isinstance(s.get("regimes"), list) and s["regimes"] and set(s["regimes"]) <= set(BASE_REGIMES),
          f"regimes: a list of {', '.join(BASE_REGIMES)} (transitions are T1's)")
    _need(isinstance(s.get("sides"), list) and s["sides"] and set(s["sides"]) <= {"CE", "PE"}, "sides: CE and / or PE")
    _need(isinstance(s.get("trigger"), str) and s["trigger"].strip() != "", "trigger: the trigger in words")
    for key, low, high in (("timeframe_minutes", 1, 60), ("trend_minutes", 1, 60), ("adx_period", 2, 50),
                           ("ema_fast", 2, 100), ("ema_slow", 3, 200), ("opening_range_minutes", 1, 120)):
        _need(_num(s.get(key), low, high, True), f"{key}: a whole number from {low} to {high}")
    _need(s["ema_fast"] < s["ema_slow"], "ema_fast below ema_slow")
    _need(isinstance(s.get("confirmations"), list) and set(s["confirmations"]) <= set(CONFIRMATIONS),
          f"confirmations: a list of {', '.join(CONFIRMATIONS)}")
    _need(_num(s.get("min_confirmations"), 0, len(s["confirmations"]), True),
          "min_confirmations: a whole number up to the confirmations listed")
    _need(_num(s.get("min_body_pct"), 0, 100), "min_body_pct: 0-100")
    _need(s.get("missing_vwap") in ("skip", "fail"), "missing_vwap: skip or fail (an index has no volume, no VWAP)")
    c = s.get("contract")
    _need(isinstance(c, dict) and c.get("expiry") in EXPIRY_RULES and c.get("strike") in STRIKE_RULES
          and _num(c.get("steps"), 1, 10, True) and _num(c.get("min_sessions_to_expiry"), 0, 30, True),
          f"contract: expiry {'/'.join(EXPIRY_RULES)}, strike {'/'.join(STRIKE_RULES)}, steps 1-10")
    if c["strike"] == "delta":
        _need(_num(c.get("target_delta"), 0.05, 0.95), "contract target_delta: 0.05-0.95 (research option)")
    q = s.get("liquidity")
    _need(isinstance(q, dict) and _num(q.get("quote_max_age_s"), 1, 120) and _num(q.get("max_half_spread_pct"), 0.05, 10)
          and _num(q.get("min_oi_lots"), 0, 100000) and _num(q.get("min_volume_lots"), 0, 100000)
          and _num(q.get("max_spread_rs", 0), 0, 1000)
          and _num(q.get("min_volume", 0), 0, 1e9) and _num(q.get("min_depth_qty", 0), 0, 1e7),
          "liquidity: quote_max_age_s 1-120, max_half_spread_pct 0.05-10, min_oi_lots, min_volume_lots, max_spread_rs, "
          "min_volume, min_depth_qty (0 = not judged)")
    e = s.get("exits")
    targets = e.get("targets_r") if isinstance(e, dict) else None
    _need(isinstance(targets, list) and targets and all(_num(t, 0.1, 20) for t in targets)
          and list(targets) == sorted(targets), "exits targets_r: rising R multiples")
    _need(_num(e.get("trail_after_r"), 0, 20) and _num(e.get("trail_lock_r"), 0, 20)
          and _num(e.get("time_exit_minutes"), 1, 375, True),
          "exits: trail_after_r, trail_lock_r (R) and time_exit_minutes 1-375")
    r = s.get("risk")
    _need(isinstance(r, dict) and _num(r.get("max_alerts_per_session"), 1, 50, True) and _num(r.get("lots"), 1, 100, True),
          "risk: max_alerts_per_session 1-50, lots 1-100")
    _need(_num(s.get("priority"), 0, 1000, True), "priority: a whole number 0-1000 (lower first)")
    sample = s.get("research_sample")
    _need(sample is None or _num(sample, 0, 1e7, True), "research_sample: absent or a count of tested trades")


# the qualification keys each rule reads and their allowed range (a config check; the values are config/ideas.yaml)
SPECS = {
    "B2": {"adx_min": (0, 100), "di_gap": (0, 100), "swing_candles": (3, 60), "min_pullback_pct": (0, 20),
           "max_pullback_pct": (0, 50)},
    "B3": {"base_candles": (2, 60), "max_base_range_pct": (0, 20), "min_break_pct": (0, 10), "reversal_window": (2, 60),
           "min_drop_pct": (0, 20)},
    "S1": {"adx_min": (0, 100), "di_gap": (0, 100), "lookback": (1, 60), "open_near_high_pct": (0, 10),
           "lower_high_candles": (2, 20)},
    "S2A": {"swing_candles": (3, 60), "min_drop_pct": (0, 20), "max_drop_pct": (0, 50), "min_red_candles": (1, 10)},
    "S2B": {"swing_candles": (3, 60), "min_drop_pct": (0, 20), "max_drop_pct": (0, 50)},
    "S3": {"base_candles": (2, 60), "max_base_range_pct": (0, 20), "min_break_pct": (0, 10), "retest_window": (2, 30),
           "retest_tol_pct": (0, 5)},
    "R1": {"range_candles": (4, 120), "min_width_pct": (0, 20), "max_width_pct": (0, 20), "adx_max": (0, 100),
           "edge_pct": (0, 50)},
    "R2": {"max_width_pct": (0, 20), "min_break_pct": (0, 10), "volume_mult": (0, 20)},
    "R3": {"window": (2, 30)},
}
R2_WINDOWS = (15, 30, 60)             # the owner's consolidation windows (minutes): the only ones allowed
R3_LEVELS = ("previous_day", "opening_range")


def check_settings(sid: str, s: dict) -> None:
    """The rule's own qualification block (and variants, sides) in range; raises ScenarioConfigError."""
    from ideas.ideas.option_lane.scenarios.rules import PER_SIDE, SIDES, VARIANTS
    q = s.get("qualification")
    if not isinstance(q, dict):
        raise ScenarioConfigError("qualification: a block")
    if sid in SIDES and list(s["sides"]) != list(SIDES[sid]):
        raise ScenarioConfigError(f"sides: {', '.join(SIDES[sid])} (the scenario's own side)")
    blocks = [(side.lower(), q.get(side.lower())) for side in s["sides"]] if sid in PER_SIDE else [("", q)]
    for where, block in blocks:
        if not isinstance(block, dict):
            raise ScenarioConfigError(f"qualification {where}: a block for that side")
        for key, (low, high) in SPECS[sid].items():
            if not _num(block.get(key), low, high):
                raise ScenarioConfigError(f"qualification {where} {key}: a number from {low} to {high}"
                                          .replace("  ", " "))
        if sid == "R2" and (not isinstance(block.get("windows"), list) or not block["windows"]
                            or not set(block["windows"]) <= set(R2_WINDOWS)):
            raise ScenarioConfigError(f"qualification {where} windows: some of {list(R2_WINDOWS)} minutes")
        if sid == "R3" and (not isinstance(block.get("levels"), list) or not block["levels"]
                            or not set(block["levels"]) <= set(R3_LEVELS)):
            raise ScenarioConfigError(f"qualification {where} levels: some of {', '.join(R3_LEVELS)}")
        if "min_pullback_pct" in block and block["min_pullback_pct"] > block["max_pullback_pct"]:
            raise ScenarioConfigError("qualification: min_pullback_pct at most max_pullback_pct")
        if "min_drop_pct" in block and "max_drop_pct" in block and block["min_drop_pct"] > block["max_drop_pct"]:
            raise ScenarioConfigError("qualification: min_drop_pct at most max_drop_pct")
        if "min_width_pct" in block and block["min_width_pct"] > block["max_width_pct"]:
            raise ScenarioConfigError("qualification: min_width_pct at most max_width_pct")
    if sid in VARIANTS:
        variants = s.get("variants")
        if not isinstance(variants, list) or not variants or not set(variants) <= set(VARIANTS[sid]):
            raise ScenarioConfigError(f"variants: some of {', '.join(VARIANTS[sid])}")
    elif s.get("variants") is not None:
        raise ScenarioConfigError("variants: only B3 and S3 have variants")
