"""T-457 (05 C13, no value change): the risk gate's minimum days to expiry never exceeds a minimum the idea generator
uses, so the gate cannot silently block every idea the generator is allowed to make. Fails if someone raises the
gate above a generation minimum."""
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "config"


def _dte_minimums(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else str(key)
            # T-1610: a floor in trading sessions is at least as many calendar days, so it counts here too
            if key.endswith(("min_days_to_expiry", "min_sessions_to_expiry")) and isinstance(value, (int, float)):
                yield here, value
            else:
                yield from _dte_minimums(value, here)


def test_risk_gate_minimum_is_not_above_any_generation_minimum():
    gate = list(_dte_minimums(yaml.safe_load((CONFIG / "risk.yaml").read_text(encoding="utf-8"))))
    ideas = list(_dte_minimums(yaml.safe_load((CONFIG / "ideas.yaml").read_text(encoding="utf-8"))))
    assert gate and ideas
    gate_min = max(v for _, v in gate)
    too_low = [(k, v) for k, v in ideas if v < gate_min]
    assert not too_low, f"risk.yaml min_days_to_expiry {gate_min} is above generation minimums {too_low}"
