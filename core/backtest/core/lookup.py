"""Fast, read-only lookup of precomputed backtest statistics for one idea (T-190).

``backtest_for(symbol, family, side, kind)`` never raises and never computes a backtest: it reads the stats
file written by ``python -m backtest.core.cli run`` (re-read at most every ``lookup.cache_seconds``) and
returns both layers' numbers, or ``status: UNAVAILABLE`` with a reason. Evidence for a human only.
"""
from __future__ import annotations

import json
import threading
import time as clock
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backtest.core import MODELLED, REAL_OPTION, UNAVAILABLE, data_root, load_config

LAYER_ORDER = (f"{REAL_OPTION}|minute", f"{MODELLED}|5minute", f"{MODELLED}|minute")
FIELDS = ("n", "still_open", "t1_rate", "expectancy_rupees", "total_rupees", "worst_trade_rupees", "worst_day_rupees",
          "max_drawdown_rupees", "avg_time_to_t1_minutes", "from", "to", "sessions", "baseline")
EXPLAIN = {REAL_OPTION: "Real Kite option candles of live contracts (expired contracts have no Kite history, so "
                        "this covers only recent months).",
           MODELLED: "Same entry rules on the underlying's own candles over a long period; option premium is "
                     "Black-Scholes-modelled (realised-volatility IV proxy). Not real option prices."}

_lock = threading.Lock()
_cache: dict[str, Any] = {"path": None, "mtime": None, "read_at": 0.0, "stats": None, "config": None}


def _unavailable(reason: str, **extra) -> dict:
    return {"status": UNAVAILABLE, "reason": reason, "layers": {}, "primary": None, **extra}


def _config() -> dict:
    if _cache["config"] is None:
        _cache["config"] = load_config()
    return _cache["config"]


def _stats_path(config: dict) -> Path | None:
    root = data_root(config)
    if root is None:
        return None
    return root / (config.get("data") or {}).get("stats_file", "backtest/stats.json")


def _load(path: Path | None, ttl: float) -> dict | None:
    with _lock:
        now = clock.monotonic()
        if _cache["path"] == path and now - _cache["read_at"] < ttl:
            return _cache["stats"]
        stats = None
        if path is not None and path.is_file():
            mtime = path.stat().st_mtime
            if _cache["path"] == path and _cache["mtime"] == mtime:
                stats = _cache["stats"]
            else:
                stats = json.loads(path.read_text(encoding="utf-8"))
            _cache["mtime"] = mtime
        _cache.update(path=path, read_at=now, stats=stats)
        return stats


def _trim(summary: dict | None) -> dict | None:
    if not summary:
        return None
    return {k: summary.get(k) for k in FIELDS if k in summary}


def reset_cache() -> None:
    with _lock:
        _cache.update(path=None, mtime=None, read_at=0.0, stats=None, config=None)


def shared_inputs(config: dict | None = None) -> dict:
    """T-927: what every backtest_for call of one list read shares, resolved once per read instead of once per row:
    the config, the stats file path (a stat per configured data root) and the evidence fingerprint (three YAML reads).
    Pass the dict as ``shared=``; the answers are the same as without it. T-2790: the fingerprint is resolved here,
    once, not on first use: rows looked up in parallel threads each missed the lazy entry and recomputed it (live
    4 Nov: the backtest step 1.1 s mean, max 5.9 s, on the builds that made a new dict). A fingerprint that cannot be
    computed raises here, so each row then resolves (and reports) it itself, as before."""
    from backtest.core import stats as stats_module
    config = config or _config()
    return {"config": config, "stats_path": _stats_path(config), "fingerprint": stats_module.current_fingerprint()}


def _fingerprint(shared: dict | None) -> str:
    from backtest.core import stats as stats_module
    return stats_module.current_fingerprint() if shared is None else shared["fingerprint"]


def backtest_for(symbol: str | None, family: str | None, side: str | None, kind: str | None = "OPTION", *,
                 config: dict | None = None, stats_path: Path | None = None, shared: dict | None = None) -> dict:
    """Both layers' statistics for (symbol, family, side); UNAVAILABLE with a reason when there are none.
    ``shared`` (shared_inputs()): the per-read config, stats path and fingerprint, so a list read resolves them once."""
    try:
        if (kind or "").upper() != "OPTION":
            return _unavailable("only option idea families are backtested (T-190)")
        if not symbol or not family or side not in {"CE", "PE"}:
            return _unavailable("idea has no symbol, family or option side")
        config = config or (shared["config"] if shared is not None else _config())
        ttl = float((config.get("lookup") or {}).get("cache_seconds", 60))
        path = stats_path or (shared["stats_path"] if shared is not None else _stats_path(config))
        stats = _load(path, ttl)
        if not stats:
            return _unavailable("no backtest statistics yet (python -m backtest.core.cli run)")
        group = f"{family}|{side}"
        # sessions of this symbol the replay could not evaluate point in time (shown, never counted as a pass)
        gaps = [r for r in ((stats.get("not_evaluated") or {}).get("rows") or [])
                if r.get("symbol") == symbol and r.get("layer") in {REAL_OPTION, MODELLED}]
        own = ((stats.get("symbols") or {}).get(symbol) or {}).get(group) or {}
        uni = (stats.get("universe") or {}).get(group) or {}
        layers = {}
        for key in sorted(set(own) | set(uni), key=lambda k: LAYER_ORDER.index(k) if k in LAYER_ORDER else 99):
            layer, interval = key.split("|", 1)
            mine, fam = own.get(key) or {}, uni.get(key) or {}
            layers[key] = {"layer": layer, "interval": interval, "explain": EXPLAIN.get(layer),
                           "period": (stats.get("layers") or {}).get(key),
                           "symbol": {"development": _trim(mine.get("development")),
                                      "holdout": _trim(mine.get("holdout"))},
                           "universe": {"development": _trim(fam.get("development")),
                                        "holdout": _trim(fam.get("holdout"))}}
        if not layers:
            return _unavailable(f"no backtested trades for {family} {side} in any layer",
                                generated_at=stats.get("generated_at"), not_evaluated=gaps)
        primary = next((k for k in LAYER_ORDER if k in layers and
                        ((layers[k]["symbol"]["development"] or {}).get("n") or 0) > 0), None)
        generated = stats.get("generated_at")
        max_age = (config.get("lookup") or {}).get("max_age_days")
        stale = False
        if generated and isinstance(max_age, (int, float)):
            age = datetime.now(timezone.utc) - datetime.fromisoformat(generated)
            stale = age.total_seconds() > max_age * 86400
        # F9-9: numbers computed under a different backtest.yaml than the one now committed are stale too
        live_version, stats_version = config.get("config_version"), stats.get("config_version")
        version_mismatch = bool(live_version and stats_version and live_version != stats_version)
        stale = stale or version_mismatch
        # T-368: config_version covers backtest.yaml, but not costs.yaml or the validation/split rules.
        # The writer stores the fingerprint over all of those inputs. Missing fingerprints identify legacy
        # statistics that cannot be verified against today's evidence contract.
        expected_fingerprint = _fingerprint(shared)
        recorded_fingerprint = stats.get("evidence_fingerprint")
        fingerprint_mismatch = (not isinstance(recorded_fingerprint, str)
                                or recorded_fingerprint != expected_fingerprint)
        stale = stale or fingerprint_mismatch
        reason = None if primary else f"no backtested {symbol} trades for this family; universe numbers only"
        if version_mismatch:
            reason = "stats were produced with a different backtest.yaml than the one now in use; rerun backtest_run" + (f" ({reason})" if reason else "")
        elif fingerprint_mismatch:
            reason = ("stats are missing or have a different validation/split/cost fingerprint than the current "
                      "configuration; rerun backtest_run" + (f" ({reason})" if reason else ""))
        return {"status": "STALE" if stale else "OK", "reason": reason,
                "symbol": symbol, "family": family, "side": side, "primary": primary, "layers": layers,
                "generated_at": generated, "config_version": stats.get("config_version"),
                "costs_version": stats.get("costs_version"), "horizon_sessions": stats.get("horizon_sessions"),
                # T-2735: the family's own label horizon (SAME_DAY_PLAN_EXIT for option cards) and the slippage basis
                "label_horizon": (stats.get("label_horizons") or {}).get(family),
                "slippage_source": stats.get("slippage_source"),
                "lots": stats.get("lots"), "not_evaluated": gaps}
    except Exception as exc:  # never break the caller (the inbox)
        return _unavailable(f"backtest lookup failed ({type(exc).__name__})")
