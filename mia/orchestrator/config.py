from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _read_env_value(path: Path, name: str) -> str:
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip().removeprefix("export ").strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value
    return ""


def _kite_credentials(env_file: Path) -> tuple[str | None, str | None]:
    # Athena atomically replaces this file on reconnect/disconnect. Read both
    # values from one snapshot; never mix it with stale worker environment data.
    if env_file.is_file():
        values = {}
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip().removeprefix("export ").strip()] = value.strip().strip("\"'")
        api_key = values.get("ZERODHA_API_KEY", "") or values.get("KITE_API_KEY", "")
        access_token = values.get("ZERODHA_ACCESS_TOKEN", "") or values.get("KITE_ACCESS_TOKEN", "")
    else:
        api_key = os.getenv("ZERODHA_API_KEY", "") or os.getenv("KITE_API_KEY", "")
        access_token = os.getenv("ZERODHA_ACCESS_TOKEN", "") or os.getenv("KITE_ACCESS_TOKEN", "")
    api_key = api_key.strip()
    access_token = access_token.strip()
    if bool(api_key) != bool(access_token):
        raise ValueError(
            "Set both ZERODHA_API_KEY and ZERODHA_ACCESS_TOKEN in the "
            "environment or Athena env file"
        )
    return api_key or None, access_token or None


def current_kite_credentials(settings: Settings) -> tuple[str | None, str | None]:
    """Read the current session, retaining injected settings for env-only installs."""
    pair = _kite_credentials(settings.athena_kite_env_file)
    if settings.athena_kite_env_file.is_file() or any(pair):
        return pair
    return settings.zerodha_api_key, settings.zerodha_access_token


def _positive_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive number") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive number")
    return value


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    database_path: Path
    request_timeout_seconds: float
    freshness_seconds: float
    max_price_disagreement_pct: float
    insight_base_url: str | None
    insight_market_path: str
    insight_fyers_status_path: str
    athena_kite_env_file: Path
    zerodha_api_base_url: str
    zerodha_api_key: str | None
    zerodha_access_token: str | None
    zerodha_instrument: str
    # Phase 3+
    insight_option_path: str = "/api/market/option-chain/{symbol}"
    # T-143: option evidence may come from MIA's Kite-backed Insight data service while index prices
    # for the independent cross-check still come from insight_base_url. None = use insight_base_url.
    insight_option_base_url: str | None = None
    config_dir: Path = Path("config")
    trade_tracker_url: str | None = None
    notification_service_url: str | None = None
    trading_mode: str = "SHADOW"         # SHADOW | PAPER | ALERT
    candle_history_minutes: int = 200
    candle_refresh_interval_seconds: int = 60
    # Phase 5: AI explanation (local Ollama only — never call remote LLM APIs)


def load_settings() -> Settings:
    raw_port = os.getenv("ORCHESTRATOR_PORT", "8001")
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("ORCHESTRATOR_PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError("ORCHESTRATOR_PORT must be between 1 and 65535")

    configured_db_path = os.getenv("ORCHESTRATOR_DB_PATH", "").strip()
    db_path = Path(
        configured_db_path
        or Path(__file__).resolve().parent / "data" / "orchestrator.sqlite3"
    ).expanduser()

    default_kite_env_file = (
        Path(__file__).resolve().parent.parent / "athena" / "app" / "ai" / ".env.local"
    )
    kite_env_file = Path(
        os.getenv("ATHENA_KITE_ENV_FILE", str(default_kite_env_file))
    ).expanduser()
    insight_base_url = (
        os.getenv("INSIGHT_API_BASE_URL", "")
        .strip()
        .rstrip("/")
    )
    zerodha_api_key, zerodha_access_token = _kite_credentials(kite_env_file)

    _project_root = Path(__file__).resolve().parent.parent
    config_dir = Path(
        os.getenv("ORCHESTRATOR_CONFIG_DIR", str(_project_root / "config"))
    ).expanduser()

    _raw_mode = os.getenv("ORCHESTRATOR_TRADING_MODE", "SHADOW").strip().upper()
    if _raw_mode not in ("SHADOW", "PAPER", "ALERT"):
        _raw_mode = "SHADOW"

    return Settings(
        host=os.getenv("ORCHESTRATOR_HOST", "127.0.0.1").strip(),
        port=port,
        database_path=db_path,
        request_timeout_seconds=_positive_float("ORCHESTRATOR_HTTP_TIMEOUT", 5.0),
        freshness_seconds=_positive_float("ORCHESTRATOR_FRESHNESS_SECONDS", 60.0),
        max_price_disagreement_pct=_positive_float(
            "ORCHESTRATOR_MAX_PRICE_DISAGREEMENT_PCT",
            0.1,
        ),
        insight_base_url=insight_base_url or None,
        insight_market_path=os.getenv(
            "INSIGHT_MARKET_PATH",
            "/api/market/indices",
        ).strip(),
        insight_fyers_status_path=os.getenv(
            "INSIGHT_FYERS_STATUS_PATH",
            "/api/fyers/status",
        ).strip(),
        insight_option_path=os.getenv(
            "INSIGHT_OPTION_PATH",
            "/api/market/option-chain/{symbol}",
        ).strip(),
        insight_option_base_url=os.getenv("INSIGHT_OPTION_BASE_URL", "").strip().rstrip("/") or None,
        athena_kite_env_file=kite_env_file,
        zerodha_api_base_url=os.getenv(
            "ZERODHA_API_BASE_URL",
            "https://api.kite.trade",
        )
        .strip()
        .rstrip("/"),
        zerodha_api_key=zerodha_api_key or None,
        zerodha_access_token=zerodha_access_token or None,
        zerodha_instrument=os.getenv(
            "ZERODHA_NIFTY_INSTRUMENT",
            "NSE:NIFTY 50",
        ).strip(),
        config_dir=config_dir,
        trade_tracker_url=(
            os.getenv("TRADE_TRACKER_URL", "http://127.0.0.1:8002").strip() or None
        ),
        notification_service_url=(
            os.getenv("NOTIFICATION_SERVICE_URL", "http://127.0.0.1:8003").strip() or None
        ),
        trading_mode=_raw_mode,
        candle_history_minutes=int(os.getenv("CANDLE_HISTORY_MINUTES", "200")),
        candle_refresh_interval_seconds=int(
            os.getenv("CANDLE_REFRESH_INTERVAL_SECONDS", "60")
        ),
    )
