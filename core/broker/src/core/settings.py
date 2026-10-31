"""
Central runtime configuration for the server.

This module intentionally keeps infrastructure configuration in one place.
Environment variables remain the source of truth so the server works consistently
on Windows, Linux, WSL and Docker.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)

    if value is None:
        return default

    try:
        return int(value)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)

    if value is None:
        return default

    try:
        return float(value)
    except ValueError:
        return default


def _resolve_data_dir() -> Path:
    configured = os.getenv("SERVER_DATA_DIR")

    if configured:
        path = Path(configured).expanduser()

        if not path.is_absolute():
            # Resolve relative to the server data's parent folder (core/server, T-2508) rather than the
            # current shell working directory.
            path = BROKER_DATA_DIR.parent / path

        return path.resolve()

    return BROKER_DATA_DIR.resolve()


@dataclass(frozen=True)
class ServerSettings:
    """Runtime configuration shared by the server subsystems."""

    environment: str
    service_name: str

    data_dir: Path
    log_dir: Path
    log_file: Path

    log_level: str
    json_logs: bool
    console_logs: bool

    request_log_query_string: bool
    request_log_headers: bool

    scanner_enabled: bool
    news_ingestion_enabled: bool

    chroma_path: Path
    chroma_collection: str
    embedding_model: str

    backtest_years: int
    backtest_enabled: bool

    api_host: str
    api_port: int


def load_settings() -> ServerSettings:
    data_dir = _resolve_data_dir()

    log_dir = Path(
        os.getenv("SERVER_LOG_DIR", str(data_dir / "logs"))
    ).expanduser()

    if not log_dir.is_absolute():
        log_dir = (data_dir / log_dir).resolve()
    else:
        log_dir = log_dir.resolve()

    log_file = Path(
        os.getenv("SERVER_LOG_FILE", str(log_dir / "server.log"))
    ).expanduser()

    if not log_file.is_absolute():
        log_file = (log_dir / log_file).resolve()
    else:
        log_file = log_file.resolve()

    chroma_path = Path(
        os.getenv("CHROMA_PATH", str(data_dir / "chroma"))
    ).expanduser()

    if not chroma_path.is_absolute():
        chroma_path = (data_dir / chroma_path).resolve()
    else:
        chroma_path = chroma_path.resolve()

    return ServerSettings(
        environment=os.getenv("SERVER_ENV", "development").strip(),
        service_name=os.getenv("SERVER_SERVICE_NAME", "server").strip(),

        data_dir=data_dir,
        log_dir=log_dir,
        log_file=log_file,

        log_level=os.getenv("SERVER_LOG_LEVEL", "INFO").upper().strip(),
        json_logs=_env_bool("SERVER_JSON_LOGS", True),
        console_logs=_env_bool("SERVER_CONSOLE_LOGS", True),

        request_log_query_string=_env_bool(
            "SERVER_REQUEST_LOG_QUERY",
            False,
        ),
        request_log_headers=_env_bool(
            "SERVER_REQUEST_LOG_HEADERS",
            False,
        ),

        scanner_enabled=_env_bool(
            "ENABLE_TICKER_SCANNER",
            True,
        ),
        news_ingestion_enabled=_env_bool(
            "ENABLE_NEWS_INGESTION",
            True,
        ),

        chroma_path=chroma_path,
        chroma_collection=os.getenv(
            "CHROMA_COLLECTION",
            "server_news",
        ).strip(),

        embedding_model=os.getenv(
            "EMBEDDING_MODEL",
            "nomic-embed-text",
        ).strip(),

        backtest_years=max(
            1,
            _env_int(
                "BACKTEST_YEARS",
                5,
            ),
        ),

        backtest_enabled=_env_bool(
            "ENABLE_ALERT_BACKTEST",
            True,
        ),

        api_host=os.getenv(
            "SERVER_HOST",
            "127.0.0.1",
        ).strip(),

        api_port=_env_int(
            "SERVER_PORT",
            8000,
        ),
    )


_settings: ServerSettings | None = None


def get_settings() -> ServerSettings:
    """
    Return the process-wide immutable settings object.

    Settings are loaded lazily so importing modules does not unexpectedly
    create directories or touch the filesystem.
    """

    global _settings

    if _settings is None:
        _settings = load_settings()

    return _settings


def ensure_runtime_directories(settings: ServerSettings | None = None) -> None:
    """Create the server's runtime directories if they do not exist."""

    settings = settings or get_settings()

    settings.data_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    settings.log_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    settings.chroma_path.mkdir(
        parents=True,
        exist_ok=True,
    )