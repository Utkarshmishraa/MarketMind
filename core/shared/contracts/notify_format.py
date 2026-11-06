"""Approval-inbox message text for alert / trade events (T-453, 01 §4.7, P2-8).

Pure formatting: no network, no Telegram, no broker. Moved unchanged from the former notifier service, which T-1183
removed; the approval inbox is its only user.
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


# T-2122 (owner 28 Oct 2026): the one true sentence about orders, in place of the retired SHADOW / PAPER / ALERT mode.
DECISION_SUPPORT_ONLY = "Decision support only: MarketMind never places orders."


def format_message(alert: dict[str, Any]) -> str:
    """The notification text for an alert / trade event (T-453: moved unchanged from the former notifier)."""
    if isinstance(alert.get("message"), str) and alert["message"].strip():
        return alert["message"]
    token = alert.get("event_type") or alert.get("decision", "UNKNOWN")
    label = _DECISION_EMOJI.get(token, f"[{token}]")
    instrument = alert.get("underlying") or alert.get("instrument", "UNKNOWN")
    mode = alert.get("mode")   # the tracked setup's PAPER / ALERT label; T-2122: no trading mode exists any more
    setup = alert.get("setup") or {}
    entry = setup.get("entry_trigger")
    watch = setup.get("watch_level")
    inv = setup.get("invalidation")
    lines = [
        f"Market Inteli Assist — {label}",
        f"Instrument: {instrument}",
        # T-363 / D-005: no confidence or certainty line and no trend/range regime line: nothing validates them.
    ]
    if mode:
        lines.append(f"Mode: {mode}")
    if watch:
        lines.append(f"Watch level: {watch}")
    if entry:
        lines.append(f"Entry trigger: {entry}")
    if inv:
        lines.append(f"Rule stop: {inv}")
    if alert.get("trade_id"):
        lines.append(f"Trade ID: {alert['trade_id']}")
    if alert.get("premium") is not None:
        lines.append(f"Option premium: {alert['premium']}")
    if alert.get("provider_symbol"):
        lines.append(f"Contract: {alert['provider_symbol']}")
    for key, title in (("entry", "Premium entry"), ("stop", "Premium stop"),
                       ("target_1", "Target 1"), ("target_2", "Target 2"),
                       ("underlying_invalidation", "Rule stop on the underlying")):
        if setup.get(key) is not None:
            lines.append(f"{title}: {setup[key]}")
    timestamp = alert.get("event_timestamp") or alert.get("created_at")
    try:
        source_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        ts = source_time.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %H:%M:%S IST") if source_time.tzinfo else "Unavailable"
    except (AttributeError, ValueError, TypeError):
        ts = "Unavailable"
    lines.append(f"Time: {ts}")
    if mode == "PAPER":
        lines.append("(PAPER trade — simulated, not real capital)")
    else:
        lines.append(DECISION_SUPPORT_ONLY)
    return "\n".join(lines)
