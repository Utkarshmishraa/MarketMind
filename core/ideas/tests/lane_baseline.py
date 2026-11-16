"""Test helper: the options lane's params with every rule scenario switched off, so a baseline lane test sees the
baseline's decisions alone (owner 16 Nov 2026 switched the put scenarios S1, S2A and S3 on in config/ideas.yaml; the
scenario lane has its own tests) and the index expansion source switched off (owner 16 Nov 2026, on in config; its own
tests in test_index_expansion_lane.py). Pure: a deep copy, the config file is never changed."""
from __future__ import annotations

import copy


def baseline_only(params: dict) -> dict:
    out = copy.deepcopy(params)
    expansion = (out.get("option_lane") or {}).get("index_expansion")
    if isinstance(expansion, dict):   # owner 16 Nov 2026: the index expansion source has its own tests
        expansion["enabled"] = False
    entries = (((out.get("option_lane") or {}).get("scenarios") or {}).get("entries") or {})
    for entry in entries.values():
        if isinstance(entry, dict) and entry.get("engine", "rule") == "rule":
            entry["enabled"] = False
    return out
