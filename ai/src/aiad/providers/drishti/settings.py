"""The Drishti credit plan and where the key lives (T-4117). Every value is listed in core/config/settings_registry.yaml
(group data, ids data.drishti_*), with its source or labelled an owner preference.

- GRANT 1,000: the Sandbox plan's credit grant (D2 https://drishti.manasija.in/docs/pricing, retrieved 18 Nov 2026;
  the account's balance read 1,000 before the first run, 19 Nov 2026).
- RESERVE 700: owner decision 19 Nov 2026 (owner preference): the balance never goes below 700, so the first phase
  spends at most 300 of the grant.
- DAILY 300: owner preference (19 Nov 2026, v2 D-008): all runs together per UTC day, never more than the phase.
- WARN 200 and 250: owner preference (19 Nov 2026): a warning line when the grant spent passes each.

The API key is read only from the file named by AIAD_DRISHTI_ENV_FILE, a KEY=VALUE env file in the format of the
server's env file (the line DRISHTI_API_KEY=...). It is never taken from the process environment (it would show in
`docker inspect`), never logged, never returned and never stored. No file, no key: nothing is sent.
"""
from __future__ import annotations

import os
from pathlib import Path

GRANT_DEFAULT = 1000.0
RESERVE_DEFAULT = 700.0
DAILY_DEFAULT = 300.0
WARN_DEFAULT = (200.0, 250.0)
KEY_FILE_ENV = "AIAD_DRISHTI_ENV_FILE"
KEY_NAME = "DRISHTI_API_KEY"


def _number(name: str, default: float, low: float = 0.0, high: float = 1_000_000.0) -> float:
    """An env number in [low, high]; the default when unset or unreadable (a typo never widens a limit past `high`)."""
    try:
        value = float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default
    return max(low, min(high, value))


def grant() -> float:
    return _number("AIAD_DRISHTI_GRANT_CREDITS", GRANT_DEFAULT)


def reserve_floor() -> float:
    return _number("AIAD_DRISHTI_RESERVE_CREDITS", RESERVE_DEFAULT)


def daily_cap() -> float:
    return _number("AIAD_DRISHTI_DAILY_CREDITS", DAILY_DEFAULT)


def warn_levels() -> tuple[float, ...]:
    raw = os.environ.get("AIAD_DRISHTI_WARN_SPENT", "").strip()
    if not raw:
        return WARN_DEFAULT
    try:
        return tuple(sorted(float(p) for p in raw.split(",") if p.strip()))
    except ValueError:
        return WARN_DEFAULT


def db_path() -> Path:
    """The Drishti database (credit ledger, reservations, answer cache): AIAD_DRISHTI_DB, else <ai data dir>/drishti.sqlite3."""
    override = os.environ.get("AIAD_DRISHTI_DB", "").strip()
    if override:
        return Path(override)
    from aiad.storage.db import default_data_dir
    return default_data_dir() / "drishti.sqlite3"


def api_key() -> str | None:
    """The key from the env file named by AIAD_DRISHTI_ENV_FILE, or None (unset, missing file, no such line)."""
    path = os.environ.get(KEY_FILE_ENV, "").strip()
    if not path:
        return None
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        name, sep, value = line.strip().partition("=")
        if sep and name.strip().removeprefix("export ").strip() == KEY_NAME:
            value = value.strip().strip("'\"")
            return value or None
    return None
