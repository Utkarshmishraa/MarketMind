"""Allowlisted environment for child processes (AI-032, Phase 1 slice).

Allowlisting is necessary but not an OS sandbox; see docs/THREAT_MODEL.md.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping

ALLOWED_ENV = frozenset(
    {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME",
     "USERPROFILE", "LANG", "LC_ALL", "TERM",
     # nvidia-smi/NVML fails on Windows without PROGRAMFILES (verified on RTX 2060 host).
     "PROGRAMFILES", "PROGRAMW6432", "SYSTEMDRIVE", "PROGRAMDATA"}
)


EXTRA_PREFIXES = ("AIAD_", "AI_")
_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE", re.IGNORECASE)


def build_child_env(
    extra: Mapping[str, str] | None = None, source: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Return only allowlisted variables from `source` (default: os.environ) plus `extra`."""
    src = os.environ if source is None else source
    env = {k: v for k, v in src.items() if k.upper() in ALLOWED_ENV}
    if extra:
        # `extra` may only add AIAD_* or AI_* settings. Anything else (PATH, LD_PRELOAD, NODE_OPTIONS,
        # PYTHONPATH, credentials...) could alter or hijack the child and bypasses the allowlist.
        bad = [k for k in extra if not k.upper().startswith(EXTRA_PREFIXES) or _SECRET_NAME.search(k)]
        if bad:
            raise ValueError(f"child environment additions must be non-secret AI_* or AIAD_* names: {bad}")
        env.update(extra)
    return env
