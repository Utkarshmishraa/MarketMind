"""Central TEST / HISTORICAL REPLAY switch (replay_lab/settings.yaml)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from config_cache import load_yaml

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_PATH = ROOT / "replay_lab" / "settings.yaml"
_LIVE_SESSIONS = {"PRE_MARKET", "OPENING", "ACTIVE", "LATE_SESSION", "CLOSING", "CLOSING_AUCTION", "UNKNOWN"}
_REASON_TEXT = {
    "MARKET_SESSION_LIVE": "TEST data is off while the market session is live (pre-open to the F&O close, or an "
                           "unverified session). It switches on again after the close.",
    "DISABLED_IN_SETTINGS": "TEST mode is disabled in replay_lab/settings.yaml on this machine.",
    "FORCED_OFF_BY_ENVIRONMENT": "TEST mode is forced off on this machine (MIA_TEST_MODE=0).",
}


def load_settings(path: Path = SETTINGS_PATH) -> dict:
    try:
        return load_yaml(path) or {}   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError):
        return {}


def status(now: datetime | None = None, path: Path = SETTINGS_PATH, session_engine=None) -> dict:
    from orchestrator.session import MarketSessionEngine
    settings = load_settings(path)
    config = settings.get("test_mode") or {}
    configured = bool(config.get("enabled"))
    forced_off = os.getenv("MIA_TEST_MODE", "").strip().lower() in {"0", "false", "no", "off"}
    now = now or datetime.now(timezone.utc)
    session = (session_engine or MarketSessionEngine()).current_session(now).value
    market_live = session in _LIVE_SESSIONS
    active = configured and not forced_off and (not market_live or bool(config.get("allow_during_market_hours")))
    reason = ("DISABLED_IN_SETTINGS" if not configured else "FORCED_OFF_BY_ENVIRONMENT" if forced_off
              else "MARKET_SESSION_LIVE" if not active else "ENABLED")
    replay = dict(settings.get("replay") or {})
    if replay.get("default_sessions") in (None, "auto", []):
        replay["default_sessions"] = last_sessions(now, session_engine, int(replay.get("sessions", 3)))
        replay["sessions_source"] = "auto: last completed NSE sessions (holiday calendar); candles from Kite historical"
    # 8 Oct (live-demo rule): replay/TEST data is never served while the market is live, and the UI disables its TEST
    # switch with this reason. `available` is the one flag every screen and endpoint checks (== active).
    return {"enabled": configured, "active": active, "available": active, "market_live": market_live,
            "disabled_reason": None if active else _REASON_TEXT.get(reason, reason), "reason": reason, "market_session": session,
            "label": config.get("label", "TEST / HISTORICAL REPLAY"),
            "database": str(database_path(path, settings)),
            "settings_file": str(path), "replay": replay, "as_of": now.isoformat()}


def database_path(path: Path = SETTINGS_PATH, settings: dict | None = None) -> Path:
    """The TEST store (replay_lab/settings.yaml test_mode.database, default data/replay.sqlite3)."""
    config = ((load_settings(path) if settings is None else settings).get("test_mode") or {})
    return (path.parent / config.get("database", "data/replay.sqlite3")).resolve()


def open_store(database: str | Path | None = None):
    """T-488: the one way to open the TEST store for use: IdeaStore(REPLAY) with its schema and numbered
    migrations applied (initialize). Root cause of user_version 3 vs 5 on the live replay.sqlite3 (24 Oct): the
    callers each built their own IdeaStore and only some initialised it, and only when TEST mode was used."""
    from orchestrator.ideas.store import IdeaStore
    store = IdeaStore(Path(database) if database is not None else database_path(), "REPLAY")
    store.initialize()
    return store


def migrate_store(path: Path = SETTINGS_PATH):
    """T-488: bring an EXISTING TEST store up to the latest numbered migrations (decisions runs this at every start,
    so a deploy migrates it even when nobody opens TEST mode). A missing file is left missing; returns the
    MigrationResult or None."""
    database = database_path(path)
    if not database.is_file():
        return None
    from orchestrator.ideas.persistence_migrations import ensure_persistence_schema
    return ensure_persistence_schema(database)


def last_sessions(now: datetime, session_engine=None, count: int = 3) -> list[str]:
    """The last `count` completed NSE trading sessions before `now` (T-180: replaces fixed dates in settings).
    Today counts only after the close. Candles for them come from Kite's historical API (fetched on demand)."""
    from datetime import timedelta
    from orchestrator.session import IST, MarketSessionEngine
    engine = session_engine if hasattr(session_engine, 'is_market_open_today') else MarketSessionEngine()
    import market_schedule
    local = now.astimezone(IST)
    # T-360: today is complete once its official close is known (schedule: 15:30 pre-CAS, 15:35 CAS era); no row -> not yet
    known = market_schedule.load().official_close_known_at(local.date(), "CM_CAS")
    day = local.date() if known is not None and local.time() >= known else local.date() - timedelta(days=1)
    out: list[str] = []
    for _ in range(30):
        if engine.is_market_open_today(day):
            out.append(day.isoformat())
            if len(out) == count:
                break
        day -= timedelta(days=1)
    return sorted(out)
