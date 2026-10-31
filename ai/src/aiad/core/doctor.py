"""Doctor report: read-only, bounded, redacted. Never loads, pulls or starts models."""
from __future__ import annotations

from pydantic import BaseModel, Field

from aiad.hardware.detector import HardwareSnapshot, snapshot
from aiad.models.registry import ModelDefinition, build_registry
from aiad.providers.ollama_discovery import (
    DEFAULT_ENDPOINT,
    DiscoveryResult,
    discover,
    is_loopback,
)


class DoctorReport(BaseModel):
    hardware: HardwareSnapshot
    ollama: DiscoveryResult
    models: list[ModelDefinition]
    warnings: list[str] = Field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return self.ollama.status == "ok"


def run_doctor(endpoint: str = DEFAULT_ENDPOINT) -> DoctorReport:
    hw = snapshot()
    disc = discover(endpoint)
    models = build_registry(disc)
    warnings: list[str] = list(hw.missing)
    if disc.status != "ok" and disc.error:
        warnings.append(disc.error)
    if not is_loopback(endpoint):
        warnings.append(
            "Ollama endpoint is not loopback; inference is not verified local or private "
            "and must not be treated as LOCAL_ONLY."
        )
    if any(m.cloud_backed for m in disc.installed):
        warnings.append("Cloud-backed Ollama models detected; they are excluded from LOCAL_ONLY.")
    if not any("qwen" in m.id.lower() for m in models):
        warnings.append("No Qwen-family model installed (the AI service never downloads models automatically).")
    for g in hw.gpus:
        if g.vram_free is not None and g.vram_total and g.vram_free < 0.1 * g.vram_total:
            warnings.append(
                f"GPU {g.index} ({g.name}) has <10% VRAM free; a resident model may belong to another app."
            )
    return DoctorReport(hardware=hw, ollama=disc, models=models, warnings=warnings)
