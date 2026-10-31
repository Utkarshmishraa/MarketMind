"""Cloud analysis through the official Claude Code and Codex command-line tools (user's own subscriptions).

Opt-in per machine (user decision, 4 Oct 2026: allowed on the RTX 5070 Ti analysis machine while local
Qwen 14B is being proven; the goal is to switch them off once local results are good enough).

Only the prompt AIAD built from validated, credential-free evidence is sent. The tools run without a
shell, from an empty temporary directory, with a minimal environment, a time limit and no file or
network tools granted by AIAD. A rate/usage-limit answer is reported as RATE_LIMITED so the next
provider in the order can answer instead.

Configuration (environment of aiad-api, e.g. /etc/aiad/aiad.env):
  AIAD_ANALYSIS_PROVIDERS   order, e.g. "claude,codex,local" (default "local" = cloud off)
  AIAD_CLAUDE_CMD           default "claude"   (args: -p --output-format json; prompt on stdin)
  AIAD_CODEX_CMD            default "codex"    (args: exec --skip-git-repo-check --sandbox read-only -)
  AIAD_CLOUD_TIMEOUT        seconds per call, default 150
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass

KNOWN = ("claude", "codex", "local")
_LIMIT_WORDS = ("rate limit", "usage limit", "limit reached", "hit your", "429", "quota", "too many requests",
                "credit balance", "resets")


@dataclass
class CloudAnswer:
    provider: str
    text: str | None
    failure: str | None  # None | RATE_LIMITED | UNAVAILABLE | TIMEOUT | ERROR
    detail: str
    seconds: float


def provider_order() -> list[str]:
    raw = os.environ.get("AIAD_ANALYSIS_PROVIDERS", "local")
    order = [p.strip().lower() for p in raw.split(",") if p.strip().lower() in KNOWN]
    return order or ["local"]


def cloud_enabled() -> bool:
    return any(p != "local" for p in provider_order())


def _command(provider: str) -> list[str] | None:
    if provider == "claude":
        exe = shutil.which(os.environ.get("AIAD_CLAUDE_CMD", "claude"))
        return [exe, "-p", "--output-format", "json"] if exe else None
    if provider == "codex":
        exe = shutil.which(os.environ.get("AIAD_CODEX_CMD", "codex"))
        return [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "-"] if exe else None
    return None


def _env() -> dict[str, str]:
    keep = ("HOME", "PATH", "LANG", "LC_ALL", "USER", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "TERM",
            "CLAUDE_CODE_OAUTH_TOKEN", "CODEX_HOME")  # CLI logins; values are never logged
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.setdefault("TERM", "dumb")
    return env


def _extract(provider: str, stdout: str) -> str:
    if provider == "claude":
        try:
            body = json.loads(stdout)
            if body.get("is_error"):
                raise RuntimeError(str(body.get("result") or body.get("subtype") or "error"))
            return str(body.get("result") or "")
        except ValueError:
            return stdout
    return stdout  # codex exec prints the final message


def ask(provider: str, prompt: str, timeout: float | None = None) -> CloudAnswer:
    started = time.monotonic()
    cmd = _command(provider)
    if cmd is None:
        return CloudAnswer(provider, None, "UNAVAILABLE", f"{provider} command-line tool not installed for this user", 0.0)
    limit = float(timeout or os.environ.get("AIAD_CLOUD_TIMEOUT", "150"))
    with tempfile.TemporaryDirectory(prefix="aiad-cloud-") as workdir:
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=limit, cwd=workdir,
                                  env=_env(), check=False)
        except subprocess.TimeoutExpired:
            return CloudAnswer(provider, None, "TIMEOUT", f"no answer within {int(limit)} s", time.monotonic() - started)
        except OSError as exc:
            return CloudAnswer(provider, None, "UNAVAILABLE", type(exc).__name__, time.monotonic() - started)
    seconds = time.monotonic() - started
    combined = f"{proc.stdout}\n{proc.stderr}".lower()
    if any(word in combined for word in _LIMIT_WORDS) and (proc.returncode != 0 or not proc.stdout.strip()
                                                           or '"is_error": true' in combined or '"is_error":true' in combined):
        return CloudAnswer(provider, None, "RATE_LIMITED", "subscription limit reached", seconds)
    if proc.returncode != 0:
        return CloudAnswer(provider, None, "ERROR", f"exit {proc.returncode}: {proc.stderr.strip()[:160]}", seconds)
    try:
        text = _extract(provider, proc.stdout).strip()
    except RuntimeError as exc:
        failure = "RATE_LIMITED" if any(w in str(exc).lower() for w in _LIMIT_WORDS) else "ERROR"
        return CloudAnswer(provider, None, failure, str(exc)[:160], seconds)
    if not text:
        return CloudAnswer(provider, None, "ERROR", "empty answer", seconds)
    return CloudAnswer(provider, text, None, "ok", seconds)
