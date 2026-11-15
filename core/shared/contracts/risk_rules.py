"""T-3023: the one reader of config/risk.yaml (the idea gate, entry, option quality and backtest gate blocks), shared by
the ideas service (risk_gate, monitor, card annotation, picks, alert budget) and the backtest certification. It moved
here from ideas/ideas/risk_gate.py so the backtest reads the same file without decisions code. An unreadable file gives
({}, None): every check that needs it then reports UNAVAILABLE, never PASS (fail closed)."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import yaml

from config_cache import parse_yaml

# T-2144: the one path of risk.yaml (the idea gate, picks and the alert budget all read it from here).
RISK_CONFIG = Path(__file__).resolve().parents[2] / "config" / "risk.yaml"


def load_config(path: Path | None = None) -> tuple[dict, str | None]:
    """risk.yaml and a short content hash; ({}, None) when unreadable (every check then reports UNAVAILABLE)."""
    try:
        source = Path(path or RISK_CONFIG)
        raw = source.read_bytes()
        data = parse_yaml(raw, str(source)) or {}   # T-1515 / T-1509: parsed once per file content, a copy per call
        return (data if isinstance(data, dict) else {}), sha256(raw).hexdigest()[:12]
    except (OSError, yaml.YAMLError):
        return {}, None
