"""Optional-package probes (design D3). Imports are lazy and happen only after the CPU guard ran.

The four packages are installed best-effort by the installer (``requirements/signal-engine.optional.txt``);
a machine without them keeps working: the engine reports DISABLED with the exact package names.
"""
from __future__ import annotations

import importlib

PACKAGES = ("pyarrow", "polars", "duckdb", "numba")
STORAGE_PACKAGES = ("pyarrow",)          # mandatory even when strict_stack is false


def probe(packages: tuple[str, ...] = PACKAGES) -> dict[str, str | None]:
    """{package: version or None}. A package that is present but fails to import counts as missing."""
    result: dict[str, str | None] = {}
    for name in packages:
        try:
            module = importlib.import_module(name)
            result[name] = str(getattr(module, "__version__", "unknown"))
        except Exception:                 # ImportError, or a broken binary wheel (OSError, llvmlite)
            result[name] = None
    return result


def missing(cfg, found: dict[str, str | None]) -> list[str]:
    required = PACKAGES if cfg.strict_stack else STORAGE_PACKAGES
    return [p for p in required if found.get(p) is None]


def status_reason(cfg, found: dict[str, str | None]) -> tuple[str, str]:
    """('DISABLED', reason) when the engine must not run, else ('READY', 'OK')."""
    if not cfg.enabled_effective:
        return "DISABLED", "CONFIG_DISABLED"
    absent = missing(cfg, found)
    if absent:
        return "DISABLED", "MISSING_PACKAGE: " + ", ".join(absent)
    return "READY", "OK"
