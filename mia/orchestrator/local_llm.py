"""Local Ollama text generation only — never a remote LLM API."""
from __future__ import annotations

import re

import httpx

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


async def generate(base_url: str, model: str, prompt: str, timeout: float = 90) -> tuple[str, str]:
    """Return (text, model used). Falls back to an installed local model if the configured one is missing."""
    async with httpx.AsyncClient(timeout=timeout) as client:
        body = {"model": model, "prompt": prompt, "stream": False}
        response = await client.post(f"{base_url}/api/generate", json=body)
        if response.status_code == 404:
            installed = [m["name"] for m in (await client.get(f"{base_url}/api/tags")).json().get("models", [])]
            preferred = [n for n in installed if n.startswith(model)] + [n for n in installed if n.startswith("llama")]
            if not installed:
                response.raise_for_status()
            model = (preferred or installed)[0]
            response = await client.post(f"{base_url}/api/generate", json={**body, "model": model})
        response.raise_for_status()
    return _THINK.sub("", response.json().get("response", "")).strip(), model
