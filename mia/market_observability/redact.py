"""Credential redaction for free text (log messages, tracebacks, journal lines).

REDACT is the same expression as scripts/session_transfer.py (the session export); a unit test keeps them equal.
"""
import re

REDACT = re.compile(r"(?i)\b(access_token|request_token|refresh_token|enctoken|api_secret|api_key|"
                    r"AIAD_CLIENT_TOKEN|[A-Z_]*TOKEN|password|authorization)(\s*[=:]\s*|\"\s*:\s*\")"
                    r"(bearer\s+)?[^\s\"',&]+")
_BEARER = re.compile(r'(?i)(bearer)\s+\S+')
_BOT = re.compile(r'(?i)(/bot)[^/\s]+')
_ASSIGN = re.compile(r'(?i)((?:access_token|api_key|secret|password)=)[^&\s]+')
_USERINFO = re.compile(r'(?i)(://[^/\s:@]+:)[^@\s/]+(@)')


def redact_text(value, limit: int | None = None) -> str:
    text = value if isinstance(value, str) else str(value)
    text = REDACT.sub(lambda m: m.group(1) + m.group(2) + '[REDACTED]', text)
    text = _BEARER.sub(r'\1 [REDACTED]', text)
    text = _BOT.sub(r'\1[REDACTED]', text)
    text = _ASSIGN.sub(r'\1[REDACTED]', text)
    text = _USERINFO.sub(r'\1[REDACTED]\2', text)
    if limit is not None and len(text) > limit:
        text = text[:limit] + f'... [truncated {len(text) - limit} chars]'
    return text
