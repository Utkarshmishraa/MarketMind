"""R-095 follow-ups: ideas credential retry, collector idle retry (the systemd timer pair
was retired with the WSL tier, 21 Oct 2026)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_ideas_credential_retry_is_60_seconds_and_configurable():
    src = text("mia/orchestrator/ideas/service.py")
    assert re.search(r'CREDENTIAL_RETRY_S = float\(.*IDEAS_CREDENTIAL_RETRY_SECONDS.*or 60\)', src)
    # T-261 (8 Oct): the wait goes through a heartbeat-aware helper (beats every 30 s while it waits)
    assert re.search(r"await (asyncio\.sleep|wait)\(CREDENTIAL_RETRY_S\)", src) and "asyncio.sleep(300)" not in src


def test_collector_idle_retry_is_wired_from_the_engine():
    src = text("mia/signal_engine/service.py")
    assert "idle_retry_s" in src and "retry_window" in src and "_maybe_rewarm" in src
