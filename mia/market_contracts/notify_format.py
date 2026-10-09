"""Notification message text shared by the Orchestrator inbox and the Telegram notifier (T-453, 01 §4.7, P2-8).

Pure formatting: no network, no Telegram, no broker. Moved unchanged from ``telegram_bot.api._format_message`` so the
Orchestrator no longer imports the notifier service; ``telegram_bot.api`` re-imports it under its old name.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

_DECISION_EMOJI = {
    "ALERT_CE": "[ALERT CE]",
    "ALERT_PE": "[ALERT PE]",
    "ARMED_CE": "[ARMED CE]",
    "ARMED_PE": "[ARMED PE]",
    "WATCH_CE": "[WATCH CE]",
    "WATCH_PE": "[WATCH PE]",
    "NO_TRADE":  "[NO TRADE]",
}


def format_message(alert: dict[str, Any]) -> str:
    """The notification text for an alert / trade event (T-453: moved unchanged from telegram_bot.api)."""
    if isinstance(alert.get("message"), str) and alert["message"].strip():
        return alert["message"]
    token = alert.get("event_type") or alert.get("decision", "UNKNOWN")
    label = _DECISION_EMOJI.get(token, f"[{token}]")
    instrument = alert.get("underlying") or alert.get("instrument", "UNKNOWN")
    mode = alert.get("mode", "SHADOW")
    setup = alert.get("setup") or {}
    entry = setup.get("entry_trigger")
    watch = setup.get("watch_level")
    inv = setup.get("invalidation")
    lines = [
        f"Market Inteli Assist — {label}",
        f"Instrument: {instrument}",
        # T-363 / D-005: no confidence or certainty line and no trend/range regime line: nothing validates them.
        f"Mode: {mode}",
    ]
    if watch:
        lines.append(f"Watch level: {watch}")
    if entry:
        lines.append(f"Entry trigger: {entry}")
    if inv:
        lines.append(f"Invalidation: {inv}")
    if alert.get("trade_id"):
        lines.append(f"Trade ID: {alert['trade_id']}")
    if alert.get("premium") is not None:
        lines.append(f"Option premium: {alert['premium']}")
    if alert.get("provider_symbol"):
        lines.append(f"Contract: {alert['provider_symbol']}")
    for key, title in (("entry", "Premium entry"), ("stop", "Premium stop"),
                       ("target_1", "Target 1"), ("target_2", "Target 2"),
                       ("underlying_invalidation", "Underlying invalidation")):
        if setup.get(key) is not None:
            lines.append(f"{title}: {setup[key]}")
    timestamp = alert.get("event_timestamp") or alert.get("created_at")
    try:
        source_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        ts = source_time.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %H:%M:%S IST") if source_time.tzinfo else "Unavailable"
    except (AttributeError, ValueError, TypeError):
        ts = "Unavailable"
    lines.append(f"Time: {ts}")
    if mode == "SHADOW":
        lines.append("(SHADOW mode — observation only, no real position)")
    elif mode == "PAPER":
        lines.append("(PAPER trade — simulated, not real capital)")
    return "\n".join(lines)
