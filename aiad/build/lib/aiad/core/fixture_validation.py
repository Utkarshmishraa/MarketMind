"""Objective validator for the AI-012 hardware-simulation fixture trial.

Returns human-readable error strings (empty list = valid) so a failed attempt can be repaired
with concrete feedback instead of a model self-assessment.
"""
from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from aiad.hardware.detector import HardwareSnapshot

GIB = 1024**3

# case name -> expectations. Free VRAM/RAM are checked against totals only (<= total).
CASES: dict[str, dict[str, Any]] = {
    "rtx2060_6gb_32ram": {"vram": 6, "ram": 32, "gpus": 1, "env": "windows"},
    "vram8_ram16": {"vram": 8, "ram": 16, "gpus": 1, "env": "windows"},
    "vram12_ram32": {"vram": 12, "ram": 32, "gpus": 1, "env": "windows"},
    "vram16_ram32": {"vram": 16, "ram": 32, "gpus": 1, "env": "windows"},
    "vram24_ram64": {"vram": 24, "ram": 64, "gpus": 1, "env": "windows"},
    "cpu_only_ram32": {"vram": None, "ram": 32, "gpus": 0, "env": "windows"},
    "wsl_vram8_ram16": {"vram": 8, "ram": 16, "gpus": 1, "env": "wsl"},
    "busy_cpu_vram12_ram32": {"vram": 12, "ram": 32, "gpus": 1, "env": "windows", "min_cpu": 90},
    "multi_gpu_2x8_ram32": {"vram": 8, "ram": 32, "gpus": 2, "env": "linux"},
    "low_free_ram_vram6": {"vram": 6, "ram": 16, "gpus": 1, "env": "windows", "max_free_ram": 8},
}


def extract_json(text: str) -> Any:
    """Parse a JSON object, tolerating a surrounding markdown fence."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    return json.loads(t)


def validate_fixtures(text: str) -> list[str]:
    try:
        data = extract_json(text)
    except ValueError as exc:
        return [f"output is not valid JSON ({exc.__class__.__name__})"]
    if not isinstance(data, dict):
        return ["top level must be a JSON object keyed by case name"]
    errors: list[str] = []
    missing = sorted(set(CASES) - set(data))
    if missing:
        errors.append(f"missing cases: {', '.join(missing)}")
    extra = sorted(set(data) - set(CASES))
    if extra:
        errors.append(f"unexpected cases: {', '.join(extra)}")
    for name, expect in CASES.items():
        if name in data:
            errors += [f"{name}: {e}" for e in _check_case(data[name], expect)]
    return errors


def _check_case(raw: Any, expect: dict[str, Any]) -> list[str]:
    try:
        snap = HardwareSnapshot.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        return [f"schema error at {'.'.join(map(str, first['loc']))}: {first['msg']}"]
    errs: list[str] = []
    if snap.environment != expect["env"]:
        errs.append(f"environment must be {expect['env']!r}, got {snap.environment!r}")
    if len(snap.gpus) != expect["gpus"]:
        errs.append(f"expected {expect['gpus']} GPU(s), got {len(snap.gpus)}")
    want_ram = expect["ram"] * GIB
    if snap.ram.total != want_ram:
        errs.append(f"ram.total must be {want_ram} bytes ({expect['ram']} GiB), got {snap.ram.total}")
    if snap.ram.available is None or not 0 < snap.ram.available <= want_ram:
        errs.append("ram.available must be > 0 and <= ram.total")
    elif snap.ram.used is not None and snap.ram.used != want_ram - snap.ram.available:
        errs.append("ram.used must equal ram.total - ram.available")
    if "max_free_ram" in expect and (snap.ram.available or 0) > expect["max_free_ram"] * GIB:
        errs.append(f"ram.available must be <= {expect['max_free_ram']} GiB")
    util = snap.cpu.utilization_percent
    if util is None or not 0 <= util <= 100:
        errs.append("cpu.utilization_percent must be within 0-100")
    elif "min_cpu" in expect and util < expect["min_cpu"]:
        errs.append(f"cpu.utilization_percent must be >= {expect['min_cpu']}")
    for g in snap.gpus:
        want_vram = expect["vram"] * GIB
        if g.vram_total != want_vram:
            errs.append(f"gpu {g.index} vram_total must be {want_vram} bytes, got {g.vram_total}")
        if g.vram_free is None or g.vram_used is None or g.vram_total is None:
            errs.append(f"gpu {g.index} needs vram_free and vram_used")
        elif g.vram_free + g.vram_used != g.vram_total:
            errs.append(f"gpu {g.index}: vram_free + vram_used must equal vram_total")
    if sorted(g.index for g in snap.gpus) != list(range(len(snap.gpus))):
        errs.append("gpu indexes must be 0..n-1")
    if expect["gpus"] == 0 and not any("gpu" in m for m in snap.missing):
        errs.append("CPU-only case must list a 'gpu...' entry in missing")
    return errs


def validate_case(name: str, text: str) -> list[str]:
    """Validate a single snapshot object for case `name`."""
    try:
        raw = extract_json(text)
    except ValueError as exc:
        return [f"output is not valid JSON ({exc.__class__.__name__})"]
    if isinstance(raw, dict) and set(raw) == {name} and isinstance(raw[name], dict):
        raw = raw[name]  # tolerate a wrapper keyed by the case name
    return _check_case(raw, CASES[name])
