"""Best-effort secret redaction (AI-033, Phase 1 slice). Defense in depth only."""
from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
    re.compile(r"(?im)^(\s*(?:proxy-)?authorization\s*:\s*).+$"),
    re.compile(r"(?im)^(\s*(?:set-)?cookie\s*:\s*).+$"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@\S+"),
    re.compile(
        r"(?i)\b((?:api[_-]?key|secret|token|password|passwd|pwd)[A-Za-z0-9_-]*\s*[=:]\s*)"
        r"[\"']?[^\s\"',;]+[\"']?"
    ),
]


def redact(text: str) -> str:
    out = text
    for pat in _PATTERNS:
        if pat.groups:
            out = pat.sub(lambda m: m.group(1) + REDACTED, out)
        else:
            out = pat.sub(REDACTED, out)
    return out


# A private-key block, or an unterminated one (BEGIN without END) through end of text.
_PEM_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*)",
    re.DOTALL,
)


def redact_preserving_lines(text: str) -> str:
    """Redact like `redact`, but replace multi-line private-key blocks line for line.

    Callers that slice by line (line-range reads, per-line search) must redact the whole text
    first: a slice through the middle of a key body contains no BEGIN/END marker, so redacting the
    slice alone would leak it. Keeping the line count stable keeps line numbers valid.
    """

    def blank(match: re.Match[str]) -> str:
        return "\n".join([REDACTED] * (match.group(0).count("\n") + 1))

    return redact(_PEM_BLOCK.sub(blank, text))
