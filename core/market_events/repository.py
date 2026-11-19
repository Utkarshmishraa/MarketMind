"""Where market_events keeps its data, and the only module that reads or writes it (T-4131: the repository layer).

One JSON file per source under the configured data dir::

    {"source": "nse_fo_ban", "status": "OK" | "UNAVAILABLE", "source_url": ..., "last_attempt_at": ...,
     "last_success_at": ..., "error": null, "meta": {...}, "events": [event, ...]}

(shapes: market_events.dto). The repository reads and writes whole files atomically (a temporary file, then a
rename); which events a file holds after a download (merge, revisions, retention) is the service's rule
(market_events.service). It also reads the configuration (core/config/market_events.yaml, env MARKET_EVENTS_CONFIG)
and the cached Kite NFO catalogue the expiry source needs. No SQL: the store is files (T-012).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from market_events.dto import SourceFile, SourceStatus
from shared.data_dirs import IDEAS_DATA_DIR   # T-2519: the one list of the data folders

CORE_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = CORE_ROOT / "config" / "market_events.yaml"


def load_config(path: Path | str | None = None) -> dict:
    """The market_events configuration: ``path``, else env MARKET_EVENTS_CONFIG, else core/config/market_events.yaml.
    Fails with OSError (missing file) or a YAML error (unreadable)."""
    with open(path or os.getenv("MARKET_EVENTS_CONFIG") or CONFIG_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def resolve(path: str | Path) -> Path:
    """A configured path: absolute as given, relative ones under core/."""
    path = Path(path)
    return path if path.is_absolute() else CORE_ROOT / path


def data_dir(config: dict | None = None) -> Path:
    """The event store folder: env MARKET_EVENTS_DIR (T-1640: the jobs-owned volume), else the configured
    ``data_dir``, else <ideas data>/market_events."""
    override = os.getenv("MARKET_EVENTS_DIR")
    if override:
        return Path(override)
    config = config if config is not None else load_config()
    return resolve(config.get("data_dir") or IDEAS_DATA_DIR / "market_events")


def cache_dir(config: dict | None = None) -> Path:
    """The raw HTTP response cache: ``<MARKET_EVENTS_DIR>/cache`` when the store is moved by the environment (T-1640:
    the jobs-owned volume; the cache then moves with it), otherwise the configured ``cache_dir``."""
    override = os.getenv("MARKET_EVENTS_DIR")
    if override:
        return Path(override) / "cache"
    config = config if config is not None else load_config()
    return resolve(config.get("cache_dir") or IDEAS_DATA_DIR / "market_events" / "cache")


def read_catalogue(path: Path) -> dict:
    """The cached Kite NFO catalogue (backtest.tools.catalogue) as JSON. OSError / ValueError when it is missing or
    unreadable; the service turns that into an UNAVAILABLE source."""
    return json.loads(path.read_text(encoding="utf-8"))


class EventStore:
    """The source files of one store folder."""

    def __init__(self, directory: Path | str):
        """A store over ``directory`` (created on the first write)."""
        self.directory = Path(directory)

    def path(self, source: str) -> Path:
        """The file of ``source``."""
        return self.directory / f"{source}.json"

    def read(self, source: str) -> SourceFile | None:
        """The stored file of ``source``; None when it is missing or unreadable."""
        try:
            return json.loads(self.path(source).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, source: str, payload: SourceFile) -> None:
        """Replace the file of ``source`` with ``payload`` atomically (a reader never sees half a file)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.path(source).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path(source))

    def sources(self) -> list[str]:
        """The names of the stored sources, sorted; [] when the folder does not exist."""
        if not self.directory.is_dir():
            return []
        return sorted(p.stem for p in self.directory.glob("*.json"))

    def status(self) -> list[SourceStatus]:
        """One status row per stored source (its state and event count, not its events)."""
        rows: list[SourceStatus] = []
        for source in self.sources():
            payload = self.read(source) or {}
            rows.append({"source": source, "status": payload.get("status", "UNKNOWN"),
                         "last_attempt_at": payload.get("last_attempt_at"),
                         "last_success_at": payload.get("last_success_at"), "error": payload.get("error"),
                         "events": len(payload.get("events") or []), "meta": payload.get("meta") or {}})
        return rows
