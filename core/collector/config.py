"""Loader and validator for core/config/signal_engine.yaml (design section 5.1).

Fail closed: an unknown key, a missing key, a wrong type or an out-of-range value raises
``ConfigError`` naming the dotted path, so a typo can never silently run with a default.
Attribute access works on every block: ``cfg.rules.pullback.touch_tolerance_atr``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

import yaml

import shared.session
import shared.data_dirs   # T-2519: the one list of the data folders

CONFIG_ENV = "MM_SIGNAL_ENGINE_CONFIG"
DATA_DIR_ENV = "MM_SIGNAL_DATA_DIR"
DISABLE_ENV = "MM_SIGNAL_ENGINE"
LEGACY_CONFIG_ENV = "MIA_SIGNAL_ENGINE_CONFIG"
LEGACY_DATA_DIR_ENV = "MIA_SIGNAL_DATA_DIR"
LEGACY_DISABLE_ENV = "MIA_SIGNAL_ENGINE"
CORE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = CORE_ROOT / "config" / "signal_engine.yaml"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ConfigError(ValueError):
    """Raised for any invalid signal engine configuration (the engine must not start)."""


def _pos(x): return x > 0
def _nonneg(x): return x >= 0
def _pct(x): return 0 <= x <= 100
def _frac(x): return 0 <= x <= 1
def _any(x): return True


def _leaf(kind, check=_any, nullable=False, choices=None):
    return {"__leaf__": True, "kind": kind, "check": check, "nullable": nullable, "choices": choices}


SCHEMA: dict[str, Any] = {
    "schema_version": _leaf("int", lambda x: x == 1),
    "enabled": _leaf("bool"),
    "strict_stack": _leaf("bool"),
    "data": {
        "root": _leaf("str", nullable=True),
        "spool_keep_days": _leaf("int", _pos),
        "ticks_keep_sessions": _leaf("int", _nonneg),   # T-3028: recorded ticks kept N trading sessions (0 = forever)
        "bars_flush_minutes": _leaf("int", _pos),
        "disk": {"min_free_mb": _leaf("int", _nonneg)},
    },
    "universe": {
        "indices": _leaf("list_str"),
        "stocks": _leaf("str", choices=("fno_all", "none")),
        "max_symbols": _leaf("int", _pos),
        "subscribe_options": _leaf("bool"),
        "index_volume_from": _leaf("str", choices=("FUT",)),
        "core_indices": _leaf("list_str"),         # T-1314: pinned index quotes (F&O root or NSE index tradingsymbol)
        "core_fno_underlyings": _leaf("bool"),     # T-1314: pin every F&O stock underlying of the instrument master
        "stream_stocks": {                         # T-3050: liquid stocks on the socket for tick tape and 1m bars only
            "enabled": _leaf("bool"),
            "max_stocks": _leaf("int", _nonneg),
            "lookback_sessions": _leaf("int", _pos),
            "min_sessions": _leaf("int", _pos),
            "min_price": _leaf("float", _nonneg),
            "min_avg_turnover_cr": _leaf("float", _nonneg),
            "evening_list": _leaf("bool"),         # owner 7 Nov 2026: tonight's list for tomorrow; the turnover rank is the fallback
        },
    },
    "ws": {
        "connections": _leaf("int", lambda x: x == 1),
        "mode": _leaf("str", choices=("ltp", "quote", "full")),
        "reconnect_interval_s": _leaf("float", _pos),
        "reconnect_max_s": _leaf("float", lambda x: 5 <= x <= 600),    # T-2669: back-off cap
        "reconnect_jitter": _leaf("float", lambda x: 0 <= x < 1),     # T-2669: share a delay may be shortened by
        "stale_after_s": _leaf("float", _pos),
        "symbol_live_after_s": _leaf("float", _pos),   # review 23 Oct: per-symbol liveness for idle-minute completion
        "watch_max": _leaf("int", lambda x: 0 <= x <= 3000),   # T-1314: Kite 3000 instruments / connection
        "instrument_ceiling": _leaf("int", lambda x: 1 <= x <= 3000),   # T-3050: all pinned + ws.watch_max stay inside it
        "instrument_warn_pct": _leaf("float", lambda x: 0 < x <= 100),  # T-3050: health warns at this share of Kite's limit
    },
    "leases": {                                   # T-1552 / T-1553 stage 3: option contracts leased into the stream
        "enabled": _leaf("bool"),
        "max_contracts": _leaf("int", lambda x: 0 <= x <= 3000),   # inside ws.watch_max (Kite 3000 / connection)
        "ttl_s": _leaf("float", lambda x: 1 <= x <= 3600),
        "max_ttl_s": _leaf("float", lambda x: 1 <= x <= 3600),
        "backfill": _leaf("bool"),
        "backfill_sessions": _leaf("int", lambda x: 1 <= x <= 10),
    },
    "capture": {                                  # MVP-004..008 (owner 11 Nov 2026): every Kite packet stored raw
        "raw": _leaf("bool"),                     # store every packet of every connection raw (raw_spool -> raw/)
        "extra_connections": _leaf("int", lambda x: 0 <= x <= 2),   # Kite: 3 WebSocket connections per API key
        "per_connection": _leaf("int", lambda x: 0 <= x <= 3000),   # Kite: 3000 instruments per connection
        # T-3408: the second Kite key's capture connections (all 3 of its own; never the engine's key)
        "other_key_connections": _leaf("int", lambda x: 0 <= x <= 3),
        # owner 12 Nov 2026: the extra connections' order, near the money first (collector.instruments.tiers)
        "index_expiries": _leaf("int", lambda x: 0 <= x <= 10),     # index options: nearest expiries taken
        "index_strikes": _leaf("int", lambda x: 0 <= x <= 100),     # index options: listed strikes each side of the money
        "stock_underlyings": _leaf("int", lambda x: 0 <= x <= 500),  # stocks by the previous session's traded value
        "stock_expiries": _leaf("int", lambda x: 0 <= x <= 10),     # stock options: nearest expiries taken
        "stock_strikes": _leaf("int", lambda x: 0 <= x <= 100),     # stock options: listed strikes each side of the money
        # T-3531: class 4, spread wings and hedges: listed strikes each side beyond near the money
        "index_wing_strikes": _leaf("int", lambda x: 0 <= x <= 200),
        "stock_wing_strikes": _leaf("int", lambda x: 0 <= x <= 200),
        "future_months": _leaf("int", lambda x: 0 <= x <= 3),       # T-3586: nearest futures expiries pinned in class 3
        "evaluating_max": _leaf("int", lambda x: 0 <= x <= 9000),   # class 2: contracts the strategy engine may publish
        "rotation_share": _leaf("float", lambda x: 0 <= x <= 0.5),   # T-3579: share of the slots rotating each day
        "bfo": _leaf("bool"),                     # T-3515: BSE F&O (BFO) of every BSE index in the intended universe
        "coverage_every_s": _leaf("float", lambda x: 0 <= x <= 3600),   # the stored coverage record's rewrite interval
        "min_free_mb": _leaf("int", _nonneg),     # raw writes stop (a data failure on System) below this free disk
        "max_pending": _leaf("int", _pos),        # extra connections' packets waiting for the loop; more = dropped, counted
        "silent_after_s": _leaf("float", _pos),   # a subscribed contract with no update this long counts as quiet
        # T-3302: raw ticks outside the keep-forever set stay whole this many trading sessions, then are reduced (0 = forever)
        "keep_raw_sessions": _leaf("int", _nonneg),
        "near_money_pct": _leaf("float", lambda x: 0 <= x <= 50),   # an index option within this % of the day's range is kept
        "budget_warn_days": _leaf("int", _pos),   # System check when a disk holds fewer days of raw capture than this
        "budget_act_days": _leaf("int", _pos),    # System act-now below this
    },
    "service": {
        "host": _leaf("str", choices=("127.0.0.1", "localhost", "::1")),
        "port": _leaf("int", lambda x: 1024 <= x <= 65535),
    },
    "cpu": {"threads": _leaf("int", lambda x: 1 <= x <= 16)},
    "sessions": {"watch_from": _leaf("clock"), "idle_after": _leaf("clock"), "close_grace_seconds": _leaf("float", _nonneg)},
    "warmup": {
        "bars_multiple": _leaf("int", _pos),
        "rest_calls_per_second": _leaf("float", lambda x: 0 < x <= 3),
        "fut_history_days": _leaf("int", _pos),
    },
    "reconcile": {
        "tolerance_pct": _leaf("float", _nonneg),
        "volume_tolerance_pct": _leaf("float", _nonneg),
    },
    "clock": {"max_slow_s": _leaf("float", _pos)},   # T-3375: the fast side is sessions.close_grace_seconds
    "gateway": {
        "mode": _leaf("str", choices=("observe", "submit")),
        "url": _leaf("str"),
        "max_ideas_per_session": _leaf("int", _nonneg),
        "max_signal_age_min": _leaf("float", _pos),
        "retries": _leaf("int", lambda x: 0 <= x <= 10),
    },
    "scanner": {                                  # R-088 / T-310..T-312: display + observe only, every default UNCALIBRATED
        "enabled": _leaf("bool"),
        "min_move_pct": _leaf("float", _nonneg),
        "strong_move_pct": _leaf("float", _nonneg),
        "gap_min_pct": _leaf("float", _nonneg),
        "orb_minutes": _leaf("int", lambda x: 1 <= x <= 120),
        "confirm_on_close": _leaf("bool"),
        "top_n": _leaf("int", lambda x: 1 <= x <= 100),
        "rvol_sessions": _leaf("int", lambda x: 1 <= x <= 60),
        "rvol_min_sessions": _leaf("int", lambda x: 1 <= x <= 60),
        "refresh_min_interval_s": _leaf("float", _nonneg),
        "max_tick_age_s": _leaf("float", _pos),
        "prefilter": {
            "enabled": _leaf("bool"),
            "min_move_pct": _leaf("float", _nonneg, nullable=True),
            "require_tag": _leaf("bool"),
        },
        "universe": {                            # T-306: which stocks the engine subscribes to; default = the current F&O list
            "mode": _leaf("str", choices=("fno_all", "liquidity_top_n")),
            "top_n": _leaf("int", lambda x: 1 <= x <= 1000),
            "lookback_sessions": _leaf("int", lambda x: 1 <= x <= 120),
            "min_sessions": _leaf("int", lambda x: 1 <= x <= 120),
        },
    },
    "rules": {
        "enabled": _leaf("bool"),
        "indicators": {
            "ema": _leaf("list_int", lambda x: len(x) == 4 and all(p > 0 for p in x)),
            "rsi": _leaf("int", _pos),
            "atr": _leaf("int", _pos),
            "vol_ma": _leaf("int", _pos),
        },
        "window": {"start": _leaf("clock"), "end": _leaf("clock")},
        "cooldown": {"minutes": _leaf("float", _nonneg), "max_signals_per_symbol_day": _leaf("int", _pos)},
        "macro": {
            "ema200_tf": _leaf("str", choices=("15m",)),
            "rsi_tf": _leaf("str", choices=("60m",)),
            "rsi_1h_level": _leaf("float", _pct),
        },
        "pullback": {
            "touch_tolerance_atr": _leaf("float", _nonneg),
            "max_pierce_atr": _leaf("float", _pos),
            "arm_lookback_bars": _leaf("int", _pos),
            "armed_max_bars": _leaf("int", _pos),
        },
        "rsi": {
            "pe_zone_mirror": _leaf("bool"),
            "zone_lo": _leaf("float", _pct),
            "zone_hi": _leaf("float", _pct),
            "cross_level": _leaf("float", _pct),
            "disarm_below": _leaf("float", _pct),
        },
        "big_candle": {
            "body_atr_min": _leaf("float", _nonneg),
            "body_to_range_min": _leaf("float", _frac),
            "close_in_range_min": _leaf("float", _frac),
            "close_beyond_ema_atr": _leaf("float", _nonneg),
        },
        "invalidate_below_ema_atr": _leaf("float", _nonneg),
        "volume": {"ratio_min": _leaf("float", _pos), "ma_excludes_trigger_bar": _leaf("bool")},
        "atr": {"min_pct_of_price": _leaf("float", _nonneg), "min_abs_by_symbol": _leaf("dict")},
        "pdc": {"mismatch_warn_pct": _leaf("float", _nonneg)},
    },
}


def _is_leaf(spec) -> bool:
    return isinstance(spec, dict) and spec.get("__leaf__") is True


def _coerce(path: str, spec: dict, value: Any) -> Any:
    kind = spec["kind"]
    if value is None:
        if spec["nullable"]:
            return None
        raise ConfigError(f"{path}: null is not allowed")
    if kind == "bool":
        if not isinstance(value, bool):
            raise ConfigError(f"{path}: expected true/false, got {value!r}")
    elif kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{path}: expected an integer, got {value!r}")
    elif kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ConfigError(f"{path}: expected a finite number, got {value!r}")
    elif kind == "str":
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{path}: expected a non-empty string, got {value!r}")
    elif kind == "clock":
        # a policy literal 'HH:MM' or a session-schedule anchor resolved per day (e.g. 'CM_CAS.open+15m', 'FO.close')
        if not isinstance(value, str) or not (_HHMM.match(value) or shared.session.is_anchor(value)):
            raise ConfigError(f"{path}: expected 'HH:MM' or a schedule anchor like 'FO.close-70m', got {value!r}")
    elif kind in ("list_int", "list_str"):
        want = int if kind == "list_int" else str
        if not isinstance(value, list) or not value or any(isinstance(x, bool) or not isinstance(x, want) for x in value):
            raise ConfigError(f"{path}: expected a non-empty list of {want.__name__}, got {value!r}")
        value = tuple(value)
    elif kind == "dict":
        if (not isinstance(value, dict) or any(not isinstance(k, str) for k in value)
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value.values())):
            raise ConfigError(f"{path}: expected a mapping of symbol -> number, got {value!r}")
        return dict(value)
    if spec["choices"] and value not in spec["choices"]:
        raise ConfigError(f"{path}: must be one of {list(spec['choices'])}, got {value!r}")
    if not spec["check"](value):
        raise ConfigError(f"{path}: value {value!r} is out of range")
    return value


class Node:
    """Read-only attribute view over a validated mapping."""

    def __init__(self, data: dict[str, Any]):
        object.__setattr__(self, "_d", data)

    def __getattr__(self, name: str) -> Any:
        try:
            return self._d[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        raise AttributeError("signal engine config is read-only")

    def __repr__(self) -> str:
        return f"Node({self._d!r})"

    def as_dict(self) -> dict[str, Any]:
        def plain(v):
            if isinstance(v, Node):
                return v.as_dict()
            if isinstance(v, tuple):
                return list(v)
            return v
        return {k: plain(v) for k, v in self._d.items()}


def _validate(path: str, spec: dict, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{path or '<root>'}: expected a mapping, got {type(raw).__name__}")
    prefix = f"{path}." if path else ""
    unknown = sorted(set(raw) - set(spec))
    if unknown:
        raise ConfigError(f"{prefix}{unknown[0]}: unknown key (known: {sorted(spec)})")
    missing = sorted(set(spec) - set(raw))
    if missing:
        raise ConfigError(f"{prefix}{missing[0]}: required key is missing")
    out: dict[str, Any] = {}
    for key, sub in spec.items():
        p = f"{prefix}{key}"
        out[key] = _coerce(p, sub, raw[key]) if _is_leaf(sub) else Node(_validate(p, sub, raw[key]))
    return out


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def config_hash(cfg: "Node | dict") -> str:
    """sha256 over the normalised ``rules`` and ``gateway`` blocks (stamped on every signal)."""
    src = cfg.as_dict() if isinstance(cfg, Node) else cfg
    body = {"rules": src["rules"], "gateway": src["gateway"]}
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


class Config(Node):
    """Validated configuration. Extra attributes: ``source``, ``data_root``, ``hash``."""

    def __init__(self, data: dict[str, Any], source: Path):
        super().__init__(data)
        object.__setattr__(self, "source", source)
        configured = (os.environ.get(DATA_DIR_ENV) or os.environ.get(LEGACY_DATA_DIR_ENV)
                      or data["data"].root)
        root = Path(configured) if configured else shared.data_dirs.BACKTEST_DATA_DIR / "market_minds"
        object.__setattr__(self, "data_root", root)
        object.__setattr__(self, "hash", config_hash(self))

    @property
    def enabled_effective(self) -> bool:
        switch = os.environ.get(DISABLE_ENV) or os.environ.get(LEGACY_DISABLE_ENV, "")
        off = switch.strip().lower() in ("off", "0", "false", "no")
        return bool(self.enabled) and not off


def _before(a: str, b: str) -> bool:
    """a < b for two policy literals. A schedule anchor resolves per day (a special session moves it), so a pair with an
    anchor is ordered at run time instead: a window whose start is not before its end that day admits nothing."""
    if shared.session.is_anchor(a) or shared.session.is_anchor(b):
        return True
    return _minutes(a) < _minutes(b)


def _cross_checks(d: dict[str, Any]) -> None:
    r = d["rules"]
    if not _before(r.window.start, r.window.end):
        raise ConfigError("rules.window: start must be before end")
    if not _before(d["sessions"].watch_from, r.window.start):
        raise ConfigError("sessions.watch_from must be before rules.window.start")
    if not _before(r.window.end, d["sessions"].idle_after):
        raise ConfigError("sessions.idle_after must be after rules.window.end")
    if r.rsi.zone_lo >= r.rsi.zone_hi:
        raise ConfigError("rules.rsi: zone_lo must be below zone_hi")
    if d["leases"].ttl_s > d["leases"].max_ttl_s:
        raise ConfigError("leases: ttl_s must be <= max_ttl_s")
    sc = d["scanner"]
    if sc.strong_move_pct < sc.min_move_pct:
        raise ConfigError("scanner: strong_move_pct must be >= min_move_pct")
    if sc.universe.min_sessions > sc.universe.lookback_sessions:
        raise ConfigError("scanner.universe: min_sessions must be <= lookback_sessions")
    if sc.rvol_min_sessions > sc.rvol_sessions:
        raise ConfigError("scanner: rvol_min_sessions must be <= rvol_sessions")


def parse_config(raw: Any, source: Path = DEFAULT_CONFIG) -> Config:
    data = _validate("", SCHEMA, raw)
    _cross_checks(data)
    return Config(data, source)


def load_config(path: "str | Path | None" = None) -> Config:
    """Load and validate the engine config. Raises ConfigError (never returns a partial config)."""
    configured_path = (path or os.environ.get(CONFIG_ENV) or os.environ.get(LEGACY_CONFIG_ENV)
                       or DEFAULT_CONFIG)
    src = Path(configured_path)
    try:
        raw = yaml.safe_load(src.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {src}") from None
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {src}: {exc}") from None
    if path is None and isinstance(raw, dict) and isinstance(raw.get("gateway"), dict):
        # Machine-local mode override outside git (marketmind engine mode ...; signal_mode.py). Runtime only: replay
        # reports and tools pass an explicit path and always see the repo yaml. Unreadable override -> observe.
        from signal_mode import resolve_mode
        raw["gateway"]["mode"] = resolve_mode(raw["gateway"].get("mode"))
    return parse_config(raw, src)
