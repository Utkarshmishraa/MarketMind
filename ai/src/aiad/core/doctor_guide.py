"""AI-019 trial: objective validator and prompt for the `doctor` guide Qwen writes.

The guide is checked against the real CLI (commands/flags) and the real doctor warnings, and may
not claim behavior doctor does not have (it is read-only; it never starts, pulls or loads models).
"""
from __future__ import annotations

import re

# (topic, keywords that must appear, any of them) - drawn from core/doctor.py warnings.
REQUIRED_TOPICS: dict[str, tuple[str, ...]] = {
    "ollama unreachable": ("not reachable", "unreachable", "cannot reach"),
    "no qwen model": ("qwen",),
    "cloud-backed models": ("cloud",),
    "non-loopback endpoint": ("loopback",),
    "low free vram": ("vram",),
    "read-only": ("read-only", "read only"),
}
REQUIRED_HEADINGS = ("what doctor checks", "reading the output", "troubleshooting")
FALSE_CLAIMS = [
    re.compile(r"doctor[^.\n]{0,40}\b(will|can|may)?\s*(automatically\s+)?(start|pull|download|install|load|unload)s?\b"),
    re.compile(r"\bfalls? back to (the )?cloud\b"),
    re.compile(r"\buses? (claude|codex|openai)\b"),
]
_SENTENCE_BREAK = re.compile(r"[.\n]")
_NEGATION = re.compile(r"\b(never|not|no|cannot|without)\b")
_EXIT_ONE = re.compile(r"(exit (code|status)|exits?|returns?)[^.\n]{0,60}(?<![\w.])1(?!\w|\.\d)")
_CMD = re.compile(r"ai-router\s+([a-z][a-z-]*)((?:\s+--?[A-Za-z][\w-]*(?:[ =]\S+)?)*)")


def cli_surface() -> dict[str, set[str]]:
    import typer.main

    from aiad.cli.main import app

    group = typer.main.get_command(app)
    return {
        name: {o for p in cmd.params for o in p.opts} | {"--help"}
        for name, cmd in group.commands.items()  # type: ignore[attr-defined]
    }


def validate_doctor_guide(text: str, surface: dict[str, set[str]] | None = None) -> list[str]:
    surface = surface if surface is not None else cli_surface()
    body = text.strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    low = body.lower()
    errors: list[str] = []
    if not body.startswith("# "):
        errors.append("must start with a '# ' title")
    errors += [f"missing heading containing: {h!r}" for h in REQUIRED_HEADINGS if h not in low]
    for topic, keys in REQUIRED_TOPICS.items():
        if not any(k in low for k in keys):
            errors.append(f"does not cover: {topic}")
    if not _EXIT_ONE.search(low):
        errors.append("does not cover: exit code 1 when Ollama is unreachable")
    for m in _CMD.finditer(body):
        name, rest = m.group(1), m.group(2) or ""
        if name not in surface:
            errors.append(f"unknown command 'ai-router {name}' (real: {', '.join(sorted(surface))})")
            continue
        for flag in re.findall(r"--?[A-Za-z][\w-]*", rest):
            if flag not in surface[name]:
                errors.append(f"'ai-router {name}' has no option {flag} (real: {sorted(surface[name])})")
    for pat in FALSE_CLAIMS:
        for hit in pat.finditer(low):
            # Negation only counts within the same sentence/line as the claim.
            sentence = _SENTENCE_BREAK.split(low[: hit.start()])[-1] + hit.group(0)
            if not _NEGATION.search(sentence):
                errors.append(f"unsupported claim near: {hit.group(0)!r}")
    return errors


def doctor_guide_prompt() -> str:
    return (
        "Write a short user guide in Markdown for the command `ai-router doctor`. Output Markdown only.\n\n"
        "Facts (use only these; do not invent commands, options or behavior):\n"
        "- `ai-router doctor` prints hardware (OS environment, CPU, RAM, GPU VRAM), the Ollama status "
        "and version, and installed models with their declared capabilities.\n"
        "- The only option is `--endpoint` (default http://127.0.0.1:11434).\n"
        "- It is read-only: it never starts Ollama, never downloads, loads or unloads models, and never "
        "calls a cloud provider.\n"
        "- Exit code is 0 when Ollama is reachable, exit code 1 when it is not.\n"
        "- Warnings you must explain, each with what to do:\n"
        "  1. Ollama is not reachable: start Ollama yourself; no cloud fallback is used.\n"
        "  2. No Qwen-family model installed: install one yourself with the Ollama CLI; the AI service never "
        "downloads models automatically.\n"
        "  3. Cloud-backed Ollama models detected: they are excluded from LOCAL_ONLY.\n"
        "  4. Ollama endpoint is not loopback: inference is not verified local or private.\n"
        "  5. A GPU has less than 10% VRAM free: a resident model may belong to another application.\n\n"
        "Required level-2 headings: What doctor checks, Reading the output, Troubleshooting.\n"
        "Start with a '# ' title. Keep it under 400 words.\n"
    )
