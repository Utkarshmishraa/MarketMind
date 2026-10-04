"""
Runtime signal/gate parameter store, profiling, and calibration helpers.

Supports:
- persisted named parameter profiles
- active profile selection per regime
- rollback-safe history with restore lineage
- bounded walk-forward calibration over thresholds and core score weights
- calibration scoring informed by stored signal feedback and strategy performance
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone

from src.services.wealth_db import (
    apply_preferred_sqlite_pragmas,
    connect_db as shared_connect_db,
    db_path,
    ensure_wealth_schema,
    DB_WRITE_LOCK as _DB_WRITE_LOCK,
)

log = logging.getLogger("athena-ai")

_LEGACY_PARAM_TABLE = "signal_runtime_parameters"
_PROFILE_TABLE = "signal_runtime_profiles"
_HISTORY_TABLE = "signal_runtime_parameter_history"
_GLOBAL_REGIME = "GLOBAL"

# Guard: run schema DDL only once per process to avoid repeated write contention.
# Uses the shared DB_WRITE_LOCK from wealth_db to coordinate with all other writers.
_tables_initialized = False
_tables_init_lock = threading.Lock()  # guards _tables_initialized flag only
_tables_init_retry_after = 0.0
_TABLE_INIT_RETRY_BACKOFF_S = 5.0

DEFAULT_RUNTIME_PARAMS: dict[str, float] = {
    "breakout_score_threshold": 1.2,
    "buy_score_threshold": 0.75,
    "buy_watch_score_threshold": 0.4,
    "watch_score_threshold": 0.1,
    "watch_negative_score_threshold": -0.35,
    "book_profit_watch_score_threshold": -0.75,
    "sell_score_threshold": -1.2,
    "actionable_confidence_floor": 0.80,
    "informational_confidence_floor": 0.72,
    "actionable_confidence_relax_max": 0.08,
    "actionable_confidence_tighten_max": 0.04,
    "breakout_volume_floor": 1.3,  # was 1.5 — alert gate volume floor for BREAKOUT/BREAKDOWN
    "breakout_volume_relax_max": 0.30,
    "breakout_volume_tighten_max": 0.30,
    "partial_confidence_margin": 0.04,
    "partial_volume_margin": 0.20,
    # RSI: approaching oversold is context, not a standalone BUY signal.
    # Cap below the trend-alignment weight so trend dominates.
    "rsi_oversold_strong_weight": 0.30,   # RSI < 30 — meaningfully oversold
    "rsi_oversold_weight": 0.15,          # RSI 30–40 — approaching oversold
    "rsi_neutral_weight": 0.05,
    "rsi_overbought_weight": 0.20,
    "rsi_overbought_strong_weight": 0.30,
    "macd_positive_weight": 0.30,
    "sma200_trend_weight": 0.25,          # primary trend — highest weight
    "sma50_trend_weight": 0.20,           # intermediate trend
    "sma20_trend_weight": 0.15,           # short trend
    # Bollinger: near lower band is context; alone it's not actionable.
    "bollinger_extreme_weight": 0.20,
    "support_proximity_weight": 0.20,
    "resistance_proximity_weight": 0.20,
    "breakout_confirmation_weight": 0.65,  # high-quality breakout: volume + price move
    "breakout_confirmation_volume_ratio": 1.5,  # was 2.0 — 1.5x is sufficient for quality check
    "breakout_confirmation_pct_change": 2.5,  # was 3.5 — lower bar for breakout confirmation score
    "entry_adverse_day_watch_pct": -2.0,
    "entry_adverse_day_block_pct": -5.0,
    "entry_risk_reward_watch_floor": 1.5,
    "entry_risk_reward_block_floor": 1.0,
    "entry_resistance_gap_watch_pct": 2.0,
    "entry_resistance_gap_block_pct": 1.0,
    "entry_day_chase_watch_pct": 6.0,
    "entry_day_chase_block_pct": 9.0,
    "entry_rsi_watch_threshold": 75.0,
    "entry_rsi_block_threshold": 80.0,
    "entry_exceptional_volume_ratio": 3.0,
    "entry_exceptional_breakout_quality_floor": 0.8,
    "confidence_penalty_rsi_watch_threshold": 75.0,
    "confidence_penalty_rsi_block_threshold": 85.0,
    "confidence_penalty_day_move_watch_pct": 8.0,
    "confidence_penalty_day_move_block_pct": 15.0,
    "confidence_penalty_support_distance_watch_pct": 8.0,
    "confidence_penalty_support_distance_block_pct": 12.0,
    "confidence_penalty_near_52w_high_pct": 1.5,
    "confidence_penalty_rsi_watch": 0.06,
    "confidence_penalty_rsi_block": 0.12,
    "confidence_penalty_day_move_watch": 0.06,
    "confidence_penalty_day_move_block": 0.12,
    "confidence_penalty_support_distance_watch": 0.05,
    "confidence_penalty_support_distance_block": 0.10,
    "confidence_penalty_near_52w_high": 0.05,
    "confidence_penalty_exceptional_relief_factor": 0.50,
    "breakout_close_buffer_pct": 0.15,  # was 0.25 — easier close-confirmation above resistance
    "breakout_close_near_high_pct": 1.5,  # was 1.2 — slight leniency on close-near-high check
    "breakout_quality_confidence_floor": 0.76,  # was 0.80 — minimum confidence to keep BREAKOUT label
    "breakout_market_breadth_floor": 0.48,
    "breakout_sector_strength_floor": 0.50,
    # Hard cap: no single indicator contributes more than this to the composite score.
    "indicator_single_cap": 0.35,
}

_CACHE_TTL_SECONDS = 300
_PARAM_CACHE: dict[str, tuple[float, dict[str, float]]] | None = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_profile(profile: str | None) -> str:
    value = str(profile or "default").strip()
    return value or "default"


def _normalize_regime(regime: str | None) -> str:
    value = str(regime or "").strip().upper()
    return value or _GLOBAL_REGIME


def _cache_key(profile: str | None, regime: str | None) -> str:
    return f"{_normalize_profile(profile)}|{_normalize_regime(regime)}"


def _cache_get(profile: str | None, regime: str | None, force_refresh: bool) -> dict[str, float] | None:
    global _PARAM_CACHE
    if force_refresh:
        return None
    if _PARAM_CACHE is None:
        _PARAM_CACHE = {}
        return None
    entry = _PARAM_CACHE.get(_cache_key(profile, regime))
    if not entry:
        return None
    cached_at, payload = entry
    if time.time() - cached_at >= _CACHE_TTL_SECONDS:
        return None
    return dict(payload)


def _cache_set(profile: str | None, regime: str | None, params: dict[str, float]) -> None:
    global _PARAM_CACHE
    if _PARAM_CACHE is None:
        _PARAM_CACHE = {}
    _PARAM_CACHE[_cache_key(profile, regime)] = (time.time(), dict(params))


def _connect_db() -> sqlite3.Connection:
    path = db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = shared_connect_db(path, timeout=30)
    try:
        apply_preferred_sqlite_pragmas(conn)
        conn.execute("PRAGMA busy_timeout=30000")
    except sqlite3.OperationalError:
        pass
    return conn


def _is_locked_error(exc: Exception) -> bool:
    return "database is locked" in str(exc).lower()


def _current_market_regime_name() -> str:
    ensure_wealth_schema()
    with _connect_db() as conn:
        try:
            row = conn.execute(
                "SELECT regime FROM market_regime_log ORDER BY captured_at DESC LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:
            row = None
    if row and row[0]:
        return _normalize_regime(row[0])
    return _GLOBAL_REGIME


def _ensure_signal_param_tables() -> None:
    global _tables_initialized, _tables_init_retry_after
    if _tables_initialized:
        return
    if time.time() < _tables_init_retry_after:
        return
    with _tables_init_lock:
        if _tables_initialized:
            return
        if time.time() < _tables_init_retry_after:
            return
        # ensure_wealth_schema acquires _DB_WRITE_LOCK internally — call it outside
        ensure_wealth_schema()
        try:
            with _DB_WRITE_LOCK:
                with _connect_db() as conn:
                    conn.execute(
                        f"""
                        CREATE TABLE IF NOT EXISTS {_LEGACY_PARAM_TABLE} (
                            profile TEXT PRIMARY KEY,
                            params_json TEXT NOT NULL DEFAULT '{{}}',
                            source TEXT NOT NULL DEFAULT '',
                            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                        )
                        """
                    )
                    conn.execute(
                        f"""
                        CREATE TABLE IF NOT EXISTS {_PROFILE_TABLE} (
                            profile TEXT PRIMARY KEY,
                            regime TEXT NOT NULL DEFAULT '{_GLOBAL_REGIME}',
                            params_json TEXT NOT NULL DEFAULT '{{}}',
                            source TEXT NOT NULL DEFAULT '',
                            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                            is_active INTEGER NOT NULL DEFAULT 0
                        )
                        """
                    )
                    conn.execute(
                        f"""
                        CREATE TABLE IF NOT EXISTS {_HISTORY_TABLE} (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            profile TEXT NOT NULL,
                            regime TEXT NOT NULL DEFAULT '{_GLOBAL_REGIME}',
                            params_json TEXT NOT NULL DEFAULT '{{}}',
                            source TEXT NOT NULL DEFAULT '',
                            symbol TEXT,
                            start_date TEXT,
                            end_date TEXT,
                            trial_count INTEGER,
                            best_score REAL,
                            best_metrics_json TEXT,
                            restored_from_history_id INTEGER,
                            created_at TEXT NOT NULL DEFAULT (datetime('now'))
                        )
                        """
                    )
                    for statement in (
                        f"ALTER TABLE {_PROFILE_TABLE} ADD COLUMN regime TEXT NOT NULL DEFAULT '{_GLOBAL_REGIME}'",
                        f"ALTER TABLE {_PROFILE_TABLE} ADD COLUMN is_active INTEGER NOT NULL DEFAULT 0",
                        f"ALTER TABLE {_HISTORY_TABLE} ADD COLUMN regime TEXT NOT NULL DEFAULT '{_GLOBAL_REGIME}'",
                        f"ALTER TABLE {_HISTORY_TABLE} ADD COLUMN restored_from_history_id INTEGER",
                    ):
                        try:
                            conn.execute(statement)
                        except sqlite3.OperationalError:
                            pass
                    conn.execute(
                        f"""
                        INSERT OR IGNORE INTO {_PROFILE_TABLE} (profile, regime, params_json, source, updated_at, is_active)
                        SELECT profile, '{_GLOBAL_REGIME}', params_json, source, updated_at,
                               CASE WHEN profile = 'default' THEN 1 ELSE 0 END
                        FROM {_LEGACY_PARAM_TABLE}
                        """
                    )
                    conn.commit()
            _tables_initialized = True
            _tables_init_retry_after = 0.0
        except sqlite3.OperationalError as exc:
            if _is_locked_error(exc):
                _tables_init_retry_after = time.time() + _TABLE_INIT_RETRY_BACKOFF_S
                log.warning(
                    "signal_calibration_service: runtime-param table init deferred due to DB lock; using defaults until retry"
                )
                return
            raise


def _merged_params(params: dict | None) -> dict[str, float]:
    merged = dict(DEFAULT_RUNTIME_PARAMS)
    if params:
        for key, value in params.items():
            if key in merged:
                merged[key] = float(value)
    return merged


def _decode_json_dict(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        decoded = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _select_profile_row(
    conn: sqlite3.Connection,
    *,
    profile: str | None = None,
    regime: str | None = None,
) -> sqlite3.Row | None:
    conn.row_factory = sqlite3.Row
    if profile:
        return conn.execute(
            f"""
            SELECT profile, regime, params_json, source, updated_at, is_active
            FROM {_PROFILE_TABLE}
            WHERE profile = ?
            LIMIT 1
            """,
            (_normalize_profile(profile),),
        ).fetchone()

    target_regime = _normalize_regime(regime)
    if target_regime != _GLOBAL_REGIME:
        row = conn.execute(
            f"""
            SELECT profile, regime, params_json, source, updated_at, is_active
            FROM {_PROFILE_TABLE}
            WHERE regime = ? AND is_active = 1
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (target_regime,),
        ).fetchone()
        if row:
            return row
    row = conn.execute(
        f"""
        SELECT profile, regime, params_json, source, updated_at, is_active
        FROM {_PROFILE_TABLE}
        WHERE regime = ? AND is_active = 1
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (_GLOBAL_REGIME,),
    ).fetchone()
    if row:
        return row
    row = conn.execute(
        f"""
        SELECT profile, regime, params_json, source, updated_at, is_active
        FROM {_PROFILE_TABLE}
        WHERE profile = 'default'
        LIMIT 1
        """
    ).fetchone()
    return row


def get_runtime_params(
    force_refresh: bool = False,
    *,
    profile: str | None = None,
    regime: str | None = None,
) -> dict[str, float]:
    cached = _cache_get(profile, regime, force_refresh)
    if cached is not None:
        return cached

    try:
        _ensure_signal_param_tables()
        with _connect_db() as conn:
            row = _select_profile_row(
                conn,
                profile=profile,
                regime=regime or _current_market_regime_name(),
            )
        params = _merged_params(_decode_json_dict(row["params_json"]) if row else None)
    except sqlite3.OperationalError as exc:
        if not _is_locked_error(exc):
            raise
        # Never fail ticker analysis because calibration tables are momentarily locked.
        params = dict(DEFAULT_RUNTIME_PARAMS)
        log.warning(
            "signal_calibration_service: DB locked while reading runtime params; falling back to defaults"
        )
    _cache_set(profile, regime, params)
    return dict(params)


def get_runtime_param_profile(
    *,
    profile: str | None = None,
    regime: str | None = None,
    force_refresh: bool = False,
) -> dict:
    _ensure_signal_param_tables()
    resolved_regime = regime or _current_market_regime_name()
    params = get_runtime_params(force_refresh=force_refresh, profile=profile, regime=resolved_regime)
    with _connect_db() as conn:
        row = _select_profile_row(conn, profile=profile, regime=resolved_regime)
    if row:
        return {
            "profile": str(row["profile"]),
            "regime": _normalize_regime(row["regime"]),
            "params": params,
            "source": str(row["source"] or "manual"),
            "updatedAt": str(row["updated_at"] or ""),
            "isDefault": False,
            "isActive": bool(int(row["is_active"] or 0)),
        }
    return {
        "profile": "default",
        "regime": _GLOBAL_REGIME,
        "params": params,
        "source": "default",
        "updatedAt": "",
        "isDefault": True,
        "isActive": True,
    }


def list_runtime_profiles() -> list[dict]:
    _ensure_signal_param_tables()
    with _connect_db() as conn:
        rows = conn.execute(
            f"""
            SELECT p.profile, p.regime, p.params_json, p.source, p.updated_at, p.is_active,
                   COUNT(h.id) AS history_count
            FROM {_PROFILE_TABLE} p
            LEFT JOIN {_HISTORY_TABLE} h
              ON h.profile = p.profile AND h.regime = p.regime
            GROUP BY p.profile, p.regime, p.params_json, p.source, p.updated_at, p.is_active
            ORDER BY p.is_active DESC, p.regime ASC, p.updated_at DESC
            """
        ).fetchall()
    return [
        {
            "profile": str(row[0]),
            "regime": _normalize_regime(row[1]),
            "params": _merged_params(_decode_json_dict(row[2])),
            "source": str(row[3] or ""),
            "updatedAt": str(row[4] or ""),
            "isDefault": False,
            "isActive": bool(int(row[5] or 0)),
            "historyCount": int(row[6] or 0),
        }
        for row in rows
    ]


def _record_runtime_param_history(
    *,
    profile: str,
    regime: str,
    params: dict[str, float],
    source: str,
    symbol: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    trial_count: int | None = None,
    best_score: float | None = None,
    best_metrics: dict | None = None,
    restored_from_history_id: int | None = None,
    created_at: str,
) -> None:
    with _connect_db() as conn:
        conn.execute(
            f"""
            INSERT INTO {_HISTORY_TABLE} (
                profile, regime, params_json, source, symbol, start_date, end_date,
                trial_count, best_score, best_metrics_json, restored_from_history_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _normalize_profile(profile),
                _normalize_regime(regime),
                json.dumps(params),
                source[:120],
                symbol,
                start_date,
                end_date,
                trial_count,
                best_score,
                json.dumps(best_metrics or {}),
                restored_from_history_id,
                created_at,
            ),
        )
        conn.commit()


def save_runtime_params(
    params: dict[str, float],
    *,
    profile: str = "default",
    regime: str = _GLOBAL_REGIME,
    source: str = "manual",
    activate: bool = True,
    history_meta: dict | None = None,
) -> dict:
    global _PARAM_CACHE
    merged = _merged_params(params)
    normalized_profile = _normalize_profile(profile)
    normalized_regime = _normalize_regime(regime)
    _ensure_signal_param_tables()
    now_iso = _now_iso()
    with _connect_db() as conn:
        if activate:
            conn.execute(
                f"UPDATE {_PROFILE_TABLE} SET is_active = 0 WHERE regime = ?",
                (normalized_regime,),
            )
        conn.execute(
            f"""
            INSERT INTO {_PROFILE_TABLE} (profile, regime, params_json, source, updated_at, is_active)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile) DO UPDATE SET
                regime = excluded.regime,
                params_json = excluded.params_json,
                source = excluded.source,
                updated_at = excluded.updated_at,
                is_active = excluded.is_active
            """,
            (normalized_profile, normalized_regime, json.dumps(merged), source[:120], now_iso, 1 if activate else 0),
        )
        if normalized_profile == "default" and normalized_regime == _GLOBAL_REGIME:
            conn.execute(
                f"""
                INSERT INTO {_LEGACY_PARAM_TABLE} (profile, params_json, source, updated_at)
                VALUES ('default', ?, ?, ?)
                ON CONFLICT(profile) DO UPDATE SET
                    params_json = excluded.params_json,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(merged), source[:120], now_iso),
            )
        conn.commit()
    _record_runtime_param_history(
        profile=normalized_profile,
        regime=normalized_regime,
        params=merged,
        source=source,
        symbol=(history_meta or {}).get("symbol"),
        start_date=(history_meta or {}).get("start_date"),
        end_date=(history_meta or {}).get("end_date"),
        trial_count=(history_meta or {}).get("trial_count"),
        best_score=(history_meta or {}).get("best_score"),
        best_metrics=(history_meta or {}).get("best_metrics"),
        restored_from_history_id=(history_meta or {}).get("restored_from_history_id"),
        created_at=now_iso,
    )
    _PARAM_CACHE = {}
    _cache_set(normalized_profile, normalized_regime, merged)
    return {
        "profile": normalized_profile,
        "regime": normalized_regime,
        "params": merged,
        "source": source,
        "updatedAt": now_iso,
        "isActive": bool(activate),
    }


def activate_runtime_profile(profile: str) -> dict:
    normalized_profile = _normalize_profile(profile)
    _ensure_signal_param_tables()
    with _connect_db() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f"""
            SELECT profile, regime, params_json, source, updated_at
            FROM {_PROFILE_TABLE}
            WHERE profile = ?
            LIMIT 1
            """,
            (normalized_profile,),
        ).fetchone()
        if row is None:
            return {"error": f"Calibration profile {normalized_profile} not found"}
        normalized_regime = _normalize_regime(row["regime"])
        conn.execute(
            f"UPDATE {_PROFILE_TABLE} SET is_active = 0 WHERE regime = ?",
            (normalized_regime,),
        )
        conn.execute(
            f"UPDATE {_PROFILE_TABLE} SET is_active = 1, updated_at = ? WHERE profile = ?",
            (_now_iso(), normalized_profile),
        )
        conn.commit()
    global _PARAM_CACHE
    _PARAM_CACHE = {}
    return get_runtime_param_profile(profile=normalized_profile, regime=normalized_regime, force_refresh=True)


def list_runtime_param_history(limit: int = 10) -> list[dict]:
    _ensure_signal_param_tables()
    clamped_limit = max(1, min(int(limit), 100))
    with _connect_db() as conn:
        rows = conn.execute(
            f"""
            SELECT id, profile, regime, params_json, source, symbol, start_date, end_date,
                   trial_count, best_score, best_metrics_json, restored_from_history_id, created_at
            FROM {_HISTORY_TABLE}
            ORDER BY id DESC
            LIMIT ?
            """,
            (clamped_limit,),
        ).fetchall()
    items: list[dict] = []
    for row in rows:
        items.append(
            {
                "id": int(row[0]),
                "profile": str(row[1]),
                "regime": _normalize_regime(row[2]),
                "params": _merged_params(_decode_json_dict(row[3])),
                "source": str(row[4] or ""),
                "symbol": str(row[5] or ""),
                "startDate": str(row[6] or ""),
                "endDate": str(row[7] or ""),
                "trialCount": int(row[8] or 0),
                "bestScore": float(row[9] or 0.0),
                "bestMetrics": _decode_json_dict(row[10]),
                "restoredFromHistoryId": int(row[11]) if row[11] is not None else None,
                "createdAt": str(row[12] or ""),
            }
        )
    return items


def get_runtime_param_history_item(history_id: int) -> dict | None:
    _ensure_signal_param_tables()
    with _connect_db() as conn:
        row = conn.execute(
            f"""
            SELECT id, profile, regime, params_json, source, symbol, start_date, end_date,
                   trial_count, best_score, best_metrics_json, restored_from_history_id, created_at
            FROM {_HISTORY_TABLE}
            WHERE id = ?
            LIMIT 1
            """,
            (int(history_id),),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": int(row[0]),
        "profile": str(row[1]),
        "regime": _normalize_regime(row[2]),
        "params": _merged_params(_decode_json_dict(row[3])),
        "source": str(row[4] or ""),
        "symbol": str(row[5] or ""),
        "startDate": str(row[6] or ""),
        "endDate": str(row[7] or ""),
        "trialCount": int(row[8] or 0),
        "bestScore": float(row[9] or 0.0),
        "bestMetrics": _decode_json_dict(row[10]),
        "restoredFromHistoryId": int(row[11]) if row[11] is not None else None,
        "createdAt": str(row[12] or ""),
    }


def restore_runtime_params_from_history(history_id: int, *, activate: bool = True) -> dict:
    item = get_runtime_param_history_item(history_id)
    if item is None:
        return {"error": f"Calibration history item {history_id} not found"}
    saved = save_runtime_params(
        item["params"],
        profile=item["profile"],
        regime=item["regime"],
        source=f"restore:history:{int(history_id)}",
        activate=activate,
        history_meta={
            "symbol": item["symbol"] or None,
            "start_date": item["startDate"] or None,
            "end_date": item["endDate"] or None,
            "trial_count": item["trialCount"],
            "best_score": item["bestScore"],
            "best_metrics": item["bestMetrics"],
            "restored_from_history_id": int(history_id),
        },
    )
    return {
        "historyId": int(history_id),
        "profile": saved["profile"],
        "regime": saved["regime"],
        "params": saved["params"],
        "source": saved["source"],
        "updatedAt": saved["updatedAt"],
        "isActive": saved["isActive"],
    }


def _parse_iso_date(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def _format_iso_date(value: date) -> str:
    return value.isoformat()


def _build_walk_forward_ranges(start_date: str, end_date: str, folds: int) -> list[tuple[str, str]]:
    start = _parse_iso_date(start_date)
    end = _parse_iso_date(end_date)
    if end < start:
        raise ValueError("end_date must be on or after start_date")
    clamped_folds = max(1, min(int(folds), 6))
    total_days = (end - start).days + 1
    if clamped_folds == 1 or total_days <= 30:
        return [(start_date, end_date)]
    step = max(1, total_days // clamped_folds)
    ranges: list[tuple[str, str]] = []
    fold_start = start
    while fold_start <= end and len(ranges) < clamped_folds:
        fold_end = min(end, fold_start + timedelta(days=step - 1))
        if len(ranges) == clamped_folds - 1:
            fold_end = end
        ranges.append((_format_iso_date(fold_start), _format_iso_date(fold_end)))
        fold_start = fold_end + timedelta(days=1)
    return ranges or [(start_date, end_date)]


def _weighted_signal_type_counts(signal_samples: list[dict]) -> dict[str, float]:
    counts: dict[str, float] = {}
    total = 0.0
    for sample in signal_samples:
        signal = str(sample.get("signal") or "").upper()
        if not signal:
            continue
        counts[signal] = counts.get(signal, 0.0) + 1.0
        total += 1.0
    if total <= 0:
        return {}
    return {key: value / total for key, value in counts.items()}


def _load_outcome_signal_stats() -> tuple[dict[str, dict], dict[str, dict]]:
    ensure_wealth_schema()
    strategy_stats: dict[str, dict] = {}
    feedback_stats: dict[str, dict] = {}
    with _connect_db() as conn:
        for row in conn.execute(
            """
            SELECT strategy_name, total_trades, win_rate, avg_win_loss
            FROM strategy_performance
            """
        ).fetchall():
            strategy_stats[str(row[0]).upper()] = {
                "totalTrades": int(row[1] or 0),
                "winRate": float(row[2] or 0.0),
                "avgWinLoss": float(row[3] or 0.0),
            }
        for row in conn.execute(
            """
            SELECT signal_type, COUNT(*) AS samples, AVG(outcome_pct) AS avg_outcome_pct
            FROM signal_feedback
            WHERE outcome_pct IS NOT NULL
            GROUP BY signal_type
            """
        ).fetchall():
            feedback_stats[str(row[0] or "").upper()] = {
                "samples": int(row[1] or 0),
                "avgOutcomePct": float(row[2] or 0.0),
            }
    return strategy_stats, feedback_stats


def _feedback_alignment_bonus(signal_samples: list[dict]) -> float:
    signal_mix = _weighted_signal_type_counts(signal_samples)
    if not signal_mix:
        return 0.0
    strategy_stats, feedback_stats = _load_outcome_signal_stats()
    bonus = 0.0
    for signal, weight in signal_mix.items():
        strategy = strategy_stats.get(signal)
        if strategy:
            bonus += weight * ((strategy["winRate"] - 0.5) * 4.0 + min(strategy["avgWinLoss"], 3.0) * 0.2)
        feedback = feedback_stats.get(signal)
        if feedback and feedback["samples"] > 0:
            bonus += weight * max(-1.5, min(1.5, feedback["avgOutcomePct"] / 4.0))
    return round(bonus, 6)


def _candidate_grid(config: dict) -> dict[str, list[float]]:
    return {
        "breakout_score_threshold": [float(v) for v in config.get("breakout_score_thresholds", [1.1, 1.2, 1.3])],
        "buy_score_threshold": [float(v) for v in config.get("buy_score_thresholds", [0.65, 0.75, 0.85])],
        "actionable_confidence_floor": [float(v) for v in config.get("actionable_confidence_floors", [0.74, 0.80])],
        "breakout_volume_floor": [float(v) for v in config.get("breakout_volume_floors", [1.3, 1.5])],
        "macd_positive_weight": [float(v) for v in config.get("macd_positive_weights", [0.30, 0.40])],
        "support_proximity_weight": [float(v) for v in config.get("support_proximity_weights", [0.40, 0.50])],
        "breakout_confirmation_weight": [float(v) for v in config.get("breakout_confirmation_weights", [0.55, 0.75])],
        "sma200_trend_weight": [float(v) for v in config.get("sma200_trend_weights", [0.15, 0.25])],
    }


def _candidate_param_sets(base_params: dict[str, float], config: dict) -> list[dict[str, float]]:
    grid = _candidate_grid(config)
    max_candidates = max(1, min(int(config.get("max_candidates", 256)), 1024))
    keys = list(grid.keys())
    candidates: list[dict[str, float]] = []
    for values in itertools.product(*(grid[key] for key in keys)):
        candidate = dict(base_params)
        candidate.update(dict(zip(keys, values)))
        candidates.append(candidate)
        if len(candidates) >= max_candidates:
            break
    return candidates


def _mean(values: list[float]) -> float:
    return (sum(values) / len(values)) if values else 0.0


def _evaluate_candidate(
    symbol: str,
    ranges: list[tuple[str, str]],
    candidate: dict[str, float],
    config: dict,
) -> dict | None:
    from src.services.backtest_service import run_backtest

    fold_metrics: list[dict] = []
    signal_samples: list[dict] = []
    total_trades = 0
    for fold_start, fold_end in ranges:
        run_config = dict(config)
        run_config["signal_params"] = candidate
        result = run_backtest(symbol.upper(), fold_start, fold_end, run_config)
        if not result:
            continue
        metrics = dict(result.get("metrics", {}))
        metrics["foldStart"] = fold_start
        metrics["foldEnd"] = fold_end
        fold_metrics.append(metrics)
        total_trades += len(result.get("trades", []))
        signal_samples.extend(result.get("signal_samples", []))
    if not fold_metrics:
        return None

    total_signal_samples = int(sum(int(metric.get("signal_samples", 0) or 0) for metric in fold_metrics))
    total_actionable = int(sum(int(metric.get("actionable_signals", 0) or 0) for metric in fold_metrics))
    min_samples = max(1, int(config.get("min_signal_samples", 10)))
    min_actionable = max(1, int(config.get("min_actionable_signals", 3)))
    if total_signal_samples < min_samples or total_actionable < min_actionable:
        return {
            "accepted": False,
            "rejectionReason": "insufficient_samples",
            "signalSamples": total_signal_samples,
            "actionableSignals": total_actionable,
        }

    fold_actionable_returns = [float(metric.get("avg_actionable_return_pct", 0.0) or 0.0) for metric in fold_metrics]
    fold_positive_rates = [float(metric.get("positive_outcome_rate", 0.0) or 0.0) for metric in fold_metrics]
    fold_drawdowns = [float(metric.get("max_drawdown", 0.0) or 0.0) for metric in fold_metrics]
    fold_win_rates = [float(metric.get("win_rate", 0.0) or 0.0) for metric in fold_metrics]

    avg_actionable_return = _mean(fold_actionable_returns)
    positive_outcome_rate = _mean(fold_positive_rates)
    max_drawdown = max(fold_drawdowns) if fold_drawdowns else 0.0
    win_rate = _mean(fold_win_rates)
    overfit_penalty = max(0.0, max(fold_actionable_returns) - min(fold_actionable_returns)) * float(
        config.get("overfit_penalty_multiplier", 1.5)
    )
    feedback_bonus = _feedback_alignment_bonus(signal_samples)

    score = (
        avg_actionable_return
        + positive_outcome_rate * 5.0
        + win_rate * 2.0
        - max_drawdown * 10.0
        + feedback_bonus
        - overfit_penalty
    )
    summary = {
        "signal_samples": total_signal_samples,
        "actionable_signals": total_actionable,
        "positive_outcome_rate": round(positive_outcome_rate, 4),
        "avg_actionable_return_pct": round(avg_actionable_return, 4),
        "avg_forward_return_pct": round(_mean([float(metric.get("avg_forward_return_pct", 0.0) or 0.0) for metric in fold_metrics]), 4),
        "win_rate": round(win_rate, 4),
        "max_drawdown": round(max_drawdown, 4),
        "walkForwardFolds": len(fold_metrics),
        "folds": [
            {
                "startDate": metric["foldStart"],
                "endDate": metric["foldEnd"],
                "signalSamples": int(metric.get("signal_samples", 0) or 0),
                "actionableSignals": int(metric.get("actionable_signals", 0) or 0),
                "avgActionableReturnPct": round(float(metric.get("avg_actionable_return_pct", 0.0) or 0.0), 4),
                "positiveOutcomeRate": round(float(metric.get("positive_outcome_rate", 0.0) or 0.0), 4),
            }
            for metric in fold_metrics
        ],
        "feedbackAlignmentBonus": round(feedback_bonus, 6),
        "overfitPenalty": round(overfit_penalty, 6),
        "totalTrades": total_trades,
    }
    return {
        "accepted": True,
        "params": candidate,
        "score": round(score, 6),
        "metrics": summary,
    }


def calibrate_runtime_params(
    symbol: str,
    start_date: str,
    end_date: str,
    config: dict | None = None,
    *,
    profile: str = "default",
    regime: str | None = None,
    activate: bool = True,
) -> dict:
    config = dict(config or {})
    normalized_profile = _normalize_profile(profile or config.get("profile"))
    normalized_regime = _normalize_regime(regime or config.get("regime"))
    try:
        ranges = _build_walk_forward_ranges(start_date, end_date, int(config.get("walk_forward_folds", 3)))
    except ValueError as exc:
        return {"error": str(exc), "symbol": symbol.upper()}

    base_params = get_runtime_params(profile=normalized_profile if normalized_profile != "default" else None, regime=normalized_regime)
    best_result: dict | None = None
    trials: list[dict] = []

    for candidate in _candidate_param_sets(base_params, config):
        result = _evaluate_candidate(symbol, ranges, candidate, config)
        if not result or not result.get("accepted"):
            continue
        trial = {
            "params": result["params"],
            "score": result["score"],
            "metrics": result["metrics"],
        }
        trials.append(trial)
        if best_result is None or trial["score"] > best_result["score"]:
            best_result = trial

    if best_result is None:
        return {"error": "Calibration failed: no candidate passed quality gates", "symbol": symbol.upper()}

    saved = save_runtime_params(
        best_result["params"],
        profile=normalized_profile,
        regime=normalized_regime,
        source=f"calibration:{symbol.upper()}:{start_date}:{end_date}",
        activate=activate,
        history_meta={
            "symbol": symbol.upper(),
            "start_date": start_date,
            "end_date": end_date,
            "trial_count": len(trials),
            "best_score": best_result["score"],
            "best_metrics": best_result["metrics"],
        },
    )
    return {
        "symbol": symbol.upper(),
        "startDate": start_date,
        "endDate": end_date,
        "profile": saved["profile"],
        "regime": saved["regime"],
        "trialCount": len(trials),
        "bestScore": best_result["score"],
        "bestMetrics": best_result["metrics"],
        "params": saved["params"],
        "updatedAt": saved["updatedAt"],
        "isActive": saved["isActive"],
    }
