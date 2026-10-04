"""Trial definitions. Context is synthetic and contains no credentials or repository content."""
from __future__ import annotations

import json

from aiad.core.fixture_validation import CASES, extract_json, validate_fixtures

EXAMPLE = {
    "cpu": {"model": "Example CPU", "physical_cores": 8, "logical_cores": 16, "utilization_percent": 12.5},
    "environment": "windows",
    "gpus": [{
        "vendor": "nvidia", "name": "Example GPU", "index": 0,
        "vram_total": 8589934592, "vram_used": 1073741824, "vram_free": 7516192768,
        "utilization_percent": 5.0, "source": "test",
    }],
    "inference_location": "unverified",
    "missing": [],
    "ram": {"total": 17179869184, "available": 12884901888, "used": 4294967296},
    "taken_at": "2026-01-01T00:00:00Z",
}

CASE_TEXT = {
    "rtx2060_6gb_32ram": "windows, 1 GPU with 6 GiB VRAM, 32 GiB RAM",
    "vram8_ram16": "windows, 1 GPU with 8 GiB VRAM, 16 GiB RAM",
    "vram12_ram32": "windows, 1 GPU with 12 GiB VRAM, 32 GiB RAM",
    "vram16_ram32": "windows, 1 GPU with 16 GiB VRAM, 32 GiB RAM",
    "vram24_ram64": "windows, 1 GPU with 24 GiB VRAM, 64 GiB RAM",
    "cpu_only_ram32": "windows, NO GPUs (gpus is an empty list; missing has \"gpu.nvidia: not found\"), 32 GiB RAM",
    "wsl_vram8_ram16": "environment wsl, 1 GPU with 8 GiB VRAM, 16 GiB RAM",
    "busy_cpu_vram12_ram32": "windows, 1 GPU with 12 GiB VRAM, 32 GiB RAM, cpu utilization_percent 95",
    "multi_gpu_2x8_ram32": "environment linux, 2 GPUs (index 0 and 1) each 8 GiB VRAM, 32 GiB RAM",
    "low_free_ram_vram6": "windows, 1 GPU with 6 GiB VRAM, 16 GiB RAM total but only 6 GiB available",
}


def ai012_prompt() -> str:
    assert set(CASE_TEXT) == set(CASES)
    cases = "\n".join(f"- {k}: {v}" for k, v in CASE_TEXT.items())
    return (
        "Create hardware snapshot test fixtures as ONE JSON object. Output JSON only.\n"
        "Keys are the case names below; each value has the same fields as this example:\n"
        f"{json.dumps(EXAMPLE)}\n\n"
        "Rules:\n"
        "- All memory values are integer BYTES. 1 GiB = 1073741824 bytes.\n"
        "- For each GPU: vram_free + vram_used must equal vram_total exactly.\n"
        "- ram.used must equal ram.total - ram.available exactly.\n"
        "- ram.available must be greater than 0 and not more than ram.total.\n"
        "- cpu.utilization_percent is between 0 and 100.\n"
        "- Keep cpu model and gpu names short.\n\n"
        f"Cases:\n{cases}\n"
    )


def case_prompt(name: str) -> str:
    return (
        "Create ONE hardware snapshot test fixture as a single JSON object. Output JSON only.\n"
        f"It has the same fields as this example:\n{json.dumps(EXAMPLE)}\n\n"
        "Rules:\n"
        "- All memory values are integer BYTES. 1 GiB = 1073741824 bytes.\n"
        "- GPU: vram_free + vram_used must equal vram_total exactly.\n"
        "- ram.used must equal ram.total - ram.available exactly.\n"
        "- ram.available must be greater than 0 and not more than ram.total.\n"
        "- cpu.utilization_percent is between 0 and 100. Keep names short.\n\n"
        f"Case {name}: {CASE_TEXT[name]}\n"
    )


def save_ai012(text: str, path: str) -> None:
    from pathlib import Path

    assert not validate_fixtures(text)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(extract_json(text), indent=2) + "\n", encoding="utf-8")
