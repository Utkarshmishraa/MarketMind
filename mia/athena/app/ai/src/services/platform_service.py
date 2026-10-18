"""
Platform service — OS-independent path resolution for Athena.

Every component that needs a directory or file path should call one of the
helpers below rather than constructing paths inline with hardcoded
``/mnt/...`` or ``C:\\...`` strings.

Resolution order for each helper:
  1. Read the corresponding environment variable (set in .env / .env.local).
  2. If absent or empty, fall back to a sensible default relative to the
     project root (the ``athena-clean/`` directory).
  3. Ensure the parent directory exists (for file paths) or the directory
     itself (for directory paths) so callers never hit a missing-dir error.
  4. Return a ``pathlib.Path`` — callers get ``.exists()``, ``/`` operator,
     ``str()``-conversion, etc. for free.

Works unchanged on Windows, Linux, macOS, and WSL.

Usage example::

    from src.services.platform_service import get_db_path, get_data_dir

    conn = sqlite3.connect(str(get_db_path()))
    reports_dir = get_data_dir() / "reports"
"""
from __future__ import annotations

import os
from pathlib import Path

# Anchored to the project root (athena-clean/) regardless of CWD or OS.
# Layout: athena-clean / app / ai / src / services / platform_service.py
#                      ←4   ←3  ←2  ←1  ← 0 (this file)
_PROJECT_ROOT: Path = Path(__file__).resolve().parents[4]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _resolve_dir(env_var: str, *default_parts: str) -> Path:
    """Resolve an env var to a directory Path, creating it if necessary."""
    raw = os.environ.get(env_var, "").strip()
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            p = (_PROJECT_ROOT / p).resolve()
    else:
        p = _PROJECT_ROOT.joinpath(*default_parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _resolve_file(env_var: str, *default_parts: str) -> Path:
    """Resolve an env var to a file Path, creating its parent dir if necessary."""
    raw = os.environ.get(env_var, "").strip()
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            p = (_PROJECT_ROOT / p).resolve()
    else:
        p = _PROJECT_ROOT.joinpath(*default_parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def project_root() -> Path:
    """Return the project root directory (``athena-clean/``)."""
    return _PROJECT_ROOT


def get_data_dir() -> Path:
    """Root data directory — ``DATA_DIR`` env or ``<project>/data``."""
    return _resolve_dir("DATA_DIR", "data")


def get_db_path() -> Path:
    """SQLite database file — ``DB_PATH`` env or ``<project>/data/news.db``."""
    return _resolve_file("DB_PATH", "data", "news.db")


def get_chroma_dir() -> Path:
    """ChromaDB persist directory — ``CHROMA_DIR`` env or ``<project>/data/chroma``."""
    return _resolve_dir("CHROMA_DIR", "data", "chroma")


def get_uploads_dir() -> Path:
    """File upload directory — ``UPLOADS_DIR`` env or ``<project>/data/uploads``."""
    return _resolve_dir("UPLOADS_DIR", "data", "uploads")


def get_models_dir() -> Path:
    """LLM model weights directory — ``MODELS_DIR`` env or ``<project>/data/models``."""
    return _resolve_dir("MODELS_DIR", "data", "models")


def get_logs_dir() -> Path:
    """Log directory — ``LOGS_DIR`` env or ``<project>/data/logs``."""
    return _resolve_dir("LOGS_DIR", "data", "logs")


def get_tickers_dir() -> Path:
    """Offline ticker/instrument cache — ``TICKERS_DIR`` env or ``<project>/data/tickers``."""
    return _resolve_dir("TICKERS_DIR", "data", "tickers")


def get_zerodha_dir() -> Path:
    """Zerodha portfolio storage — ``ZERODHA_DIR`` env or ``<project>/data/zerodha``."""
    return _resolve_dir("ZERODHA_DIR", "data", "zerodha")


def get_migrations_dir() -> Path:
    """SQL migration files directory (read-only, not auto-created)."""
    return _PROJECT_ROOT / "migrations"   # 19 Oct: shipped with the code, never under data/ (Docker mounts state over it)
