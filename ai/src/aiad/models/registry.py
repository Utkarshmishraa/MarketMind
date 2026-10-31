"""ModelRegistry (AI-015, minimal): installed inventory plus configurable *declared* capabilities.

Declared capabilities are configuration hints. Verified capability comes only from recorded
observations (AI-017) and is intentionally empty here.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from aiad.providers.ollama_discovery import DiscoveryResult

# Prefix -> declared capabilities. Configuration, not architecture: override via config later.
DEFAULT_DECLARED: dict[str, list[str]] = {
    "qwen3": ["text", "coding", "reasoning", "structured-output"],
    "qwen2.5-coder": ["text", "coding"],
    "qwen": ["text"],
    "llama": ["text"],
    "nomic-embed": ["embeddings"],
}


class ModelDefinition(BaseModel):
    id: str
    provider: str = "ollama"
    digest: str | None = None
    quantization: str | None = None
    parameter_size: str | None = None
    size_bytes: int | None = None
    # Private filtered Ollama GGUF metadata; used by admission estimates, never emitted in API dumps.
    gguf_metadata: dict[str, object] | None = Field(default=None, exclude=True)
    installed: bool = True
    local_verified: bool = False
    declared_capabilities: list[str] = Field(default_factory=lambda: ["text"])
    verified_capabilities: list[str] = Field(default_factory=list)
    resident: bool = False
    resident_vram_bytes: int | None = None
    resident_size_bytes: int | None = None   # T-2451: Ollama /api/ps size (with context); == VRAM = all on GPU
    resident_context: int | None = None


def declared_for(tag: str, table: dict[str, list[str]] = DEFAULT_DECLARED) -> list[str]:
    name = tag.lower()
    for prefix in sorted(table, key=len, reverse=True):
        if name.startswith(prefix):
            return list(table[prefix])
    return ["text"]


def build_registry(
    discovery: DiscoveryResult, table: dict[str, list[str]] = DEFAULT_DECLARED
) -> list[ModelDefinition]:
    running = {r.digest or r.tag: r for r in discovery.running}
    out: list[ModelDefinition] = []
    for m in discovery.installed:
        r = running.get(m.digest or m.tag)
        out.append(
            ModelDefinition(
                id=m.tag,
                digest=m.digest,
                quantization=m.quantization,
                parameter_size=m.parameter_size,
                size_bytes=m.size_bytes,
                gguf_metadata=m.gguf_metadata,
                # Only a loopback endpoint with no cloud markers is treated as local. This is not
                # proof of egress control; see THREAT_MODEL ("Local Ollama routes to cloud").
                local_verified=discovery.loopback and not m.cloud_backed,
                declared_capabilities=declared_for(m.tag, table),
                resident=r is not None,
                resident_vram_bytes=r.size_vram_bytes if r else None,
                resident_size_bytes=r.size_bytes if r else None,
                resident_context=r.context_length if r else None,
            )
        )
    return out
