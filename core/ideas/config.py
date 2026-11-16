from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from shared.data_dirs import BROKER_ENV_FILE, IDEAS_DATA_DIR   # T-2508: the data keeps its folder
from shared.contracts import trades_client   # T-2838: the one trades URL rule


# the store's default place when ORCHESTRATOR_DB_PATH is unset (T-3023: research guards read it here, never name the file)
DEFAULT_TRADING_DB = IDEAS_DATA_DIR / "orchestrator.sqlite3"


def trading_db_path() -> Path:
    """T-1251: THE place of the decisions trading database (ORCHESTRATOR_DB_PATH, else orchestrator/data/), read by the
    service settings, the Orchestrator's CLIs and the settings CLI, so no other file names the store."""
    configured = os.getenv("ORCHESTRATOR_DB_PATH", "").strip()
    return Path(configured or DEFAULT_TRADING_DB).expanduser()


def _kite_credentials(env_file: Path) -> tuple[str | None, str | None]:
    # The server atomically replaces this file on reconnect/disconnect. Read both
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
            "environment or the MarketMind server env file"
        )
    return api_key or None, access_token or None


def current_kite_credentials(settings: Settings) -> tuple[str | None, str | None]:
    """Read the current session, retaining injected settings for env-only installs. T-3391: the app runs on whichever
    Kite key is logged in, so another registered account's session (its file beside the primary one) counts too; the
    primary file is read exactly as before."""
    from shared.contracts.kite_session import PRIMARY_ACCOUNT, key_order, sibling_session_file
    pair = _kite_credentials(settings.server_kite_env_file)
    for account in key_order():
        if account == PRIMARY_ACCOUNT:
            if all(pair):
                return pair
            continue
        other = sibling_session_file(settings.server_kite_env_file, account)
        if other.is_file() and all(found := _kite_credentials(other)):
            return found
    if settings.server_kite_env_file.is_file() or any(pair):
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
    insight_market_path: str
    server_kite_env_file: Path
    zerodha_api_base_url: str
    zerodha_api_key: str | None
    zerodha_access_token: str | None
    zerodha_instrument: str
    # Phase 3+
    insight_option_path: str = "/api/market/option-chain/{symbol}"
    # Owner 20 Oct: ONE setting for core's Kite-built Insight data service (INSIGHT_DATA_BASE_URL). It replaced
    # INSIGHT_API_BASE_URL (the retired remote Fyers-backed server) and INSIGHT_OPTION_BASE_URL. Local services only.
    insight_data_url: str = "http://127.0.0.1:8004"
    config_dir: Path = Path("config")
    trade_tracker_url: str | None = None
    candle_history_minutes: int = 200
    candle_refresh_interval_seconds: int = 60
    # T-2198: the longest /health/ready waits for the start-up warm of the Desk's reads (startup_warm.py) before it
    # reports ready anyway (technical bound, no trading value; ORCHESTRATOR_STARTUP_WARM_SECONDS)
    startup_warm_seconds: float = 20.0
    # Phase 5: AI explanation (local Ollama only — never call remote LLM APIs)


def load_settings() -> Settings:
    raw_port = os.getenv("ORCHESTRATOR_PORT", "8001")
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("ORCHESTRATOR_PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError("ORCHESTRATOR_PORT must be between 1 and 65535")

    db_path = trading_db_path()

    kite_env_file = Path(os.getenv("SERVER_KITE_ENV_FILE", str(BROKER_ENV_FILE))).expanduser()
    from ideas.loopback_url import market_data_url
    insight_data_url = market_data_url()   # T-2643: the one market-data URL rule
    zerodha_api_key, zerodha_access_token = _kite_credentials(kite_env_file)

    _project_root = Path(__file__).resolve().parent.parent
    config_dir = Path(
        os.getenv("ORCHESTRATOR_CONFIG_DIR", str(_project_root / "config"))
    ).expanduser()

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
        insight_market_path=os.getenv(
            "INSIGHT_MARKET_PATH",
            "/api/market/indices",
        ).strip(),
        insight_option_path=os.getenv(
            "INSIGHT_OPTION_PATH",
            "/api/market/option-chain/{symbol}",
        ).strip(),
        insight_data_url=insight_data_url,
        server_kite_env_file=kite_env_file,
        zerodha_api_base_url=os.getenv(
            "ZERODHA_API_BASE_URL",
            "http://127.0.0.1:8004",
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
            trades_client.base_url() or None
        ),
        candle_history_minutes=int(os.getenv("CANDLE_HISTORY_MINUTES", "200")),
        candle_refresh_interval_seconds=int(
            os.getenv("CANDLE_REFRESH_INTERVAL_SECONDS", "60")
        ),
        startup_warm_seconds=_positive_float("ORCHESTRATOR_STARTUP_WARM_SECONDS", 20.0),
    )
