"""Machine-local override of the signal engine's gateway mode (`marketmind engine mode observe|submit`).

The repo's mia/config/signal_engine.yaml is in git and is identical on every machine; whether THIS machine lets engine
signals become approvable ideas is a per-machine operating decision. It is therefore kept in a small file OUTSIDE the
git tree (default /etc/mia/signal_engine.override.yaml, env MIA_SIGNAL_ENGINE_OVERRIDE) so an update never changes it:

    gateway:
      mode: submit        # or observe

Resolution (shared by the engine and the Orchestrator router, which must not import each other):
  * no override file            -> the repo yaml's value
  * valid override file         -> its value wins over the yaml
  * unreadable/invalid override -> "observe" (fail closed: a damaged file can never switch submit on)
Both sides resolve the same way and the router still treats "either side says observe" as observe.
T-1776: a resolved "submit" is only a request. The router also needs the signal's family to hold a CERTIFIED backtest
verdict with the owner's approval reference (orchestrator/backtest_summary.py family_submit_allowed); otherwise the
signal is observed with SUBMIT_REFUSED and a warning is logged.
Standalone module on purpose: no imports from signal_engine or orchestrator.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

OVERRIDE_ENV = "MIA_SIGNAL_ENGINE_OVERRIDE"
DEFAULT_OVERRIDE = Path("/etc/mia/signal_engine.override.yaml")
MODES = ("observe", "submit")


def override_path() -> Path:
    return Path(os.environ.get(OVERRIDE_ENV) or DEFAULT_OVERRIDE)


def read_override(path: Path | None = None) -> tuple[str | None, str | None]:
    """-> (mode, error). (None, None): no override file. (None, error): present but unusable (callers treat as observe)."""
    src = path or override_path()
    try:
        text = src.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, f"cannot read {src}: {exc}"[:200]
    try:
        raw = yaml.safe_load(text)
        mode = raw["gateway"]["mode"]
    except (yaml.YAMLError, KeyError, TypeError) as exc:
        return None, f"invalid {src}: {type(exc).__name__}"[:200]
    if mode not in MODES:
        return None, f"invalid {src}: gateway.mode must be observe or submit"
    return mode, None


def resolve_mode(yaml_mode: str, path: Path | None = None) -> str:
    yaml_mode = yaml_mode if yaml_mode in MODES else "observe"
    mode, error = read_override(path)
    if error:
        return "observe"
    return mode or yaml_mode
