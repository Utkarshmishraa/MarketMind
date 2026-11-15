"""Test helper: the options lane's params with every rule scenario switched off, so a baseline lane test sees the
baseline's decisions alone (owner 16 Nov 2026 switched the put scenarios S1, S2A and S3 on in config/ideas.yaml; the
scenario lane has its own tests). Pure: a deep copy, the config file is never changed."""
from __future__ import annotations

import copy


def baseline_only(params: dict) -> dict:
    out = copy.deepcopy(params)
    entries = (((out.get("option_lane") or {}).get("scenarios") or {}).get("entries") or {})
    for entry in entries.values():
        if isinstance(entry, dict) and entry.get("engine", "rule") == "rule":
            entry["enabled"] = False
    return out
