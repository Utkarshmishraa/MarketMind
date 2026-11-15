"""Small text helpers shared by the Test-a-day report and the options lane check (one copy each)."""
from __future__ import annotations

from datetime import datetime

from shared.session import IST


def hm(value) -> str:
    """An ISO instant as IST HH:MM:SS; '-' when there is none."""
    return datetime.fromisoformat(value).astimezone(IST).strftime("%H:%M:%S") if value else "-"
