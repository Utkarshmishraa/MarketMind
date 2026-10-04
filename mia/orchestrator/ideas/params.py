from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"
# Top-level blocks the option lifecycle reads; copied into `staged` because the staged engine (and its callers)
# receive only that section.
SHARED_WITH_STAGED = ("ambiguous_bar_rule", "exits", "entry_timing")


def load_params(path: Path | None = None) -> dict[str, Any]:
    source = Path(path or DEFAULT_PATH)
    raw = source.read_bytes()
    params = yaml.safe_load(raw) or {}
    params["config_version"] = sha256(raw).hexdigest()[:12]
    if isinstance(params.get("staged"), dict):
        for key in SHARED_WITH_STAGED:
            if key in params:
                params["staged"].setdefault(key, params[key])
    return params
