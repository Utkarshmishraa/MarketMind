from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"


def load_params(path: Path | None = None) -> dict[str, Any]:
    source = Path(path or DEFAULT_PATH)
    raw = source.read_bytes()
    params = yaml.safe_load(raw) or {}
    params["config_version"] = sha256(raw).hexdigest()[:12]
    return params
