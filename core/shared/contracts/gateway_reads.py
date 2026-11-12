"""T-1554 / T-1555: the switch that moves the remaining direct Kite account reads onto the market-data gateway.

``MIA_KITE_GATEWAY_READS`` (settings registry ``data.kite_gateway_reads``) is off by default (owner: a data-path change
ships switched off until proven live). Off: each service reads as before. On: the Server's holdings, permission probe,
trades, orders, profile and margins, and the Orchestrator's Kite-use card, read market-data's ``/api/account/*``,
``/api/diagnostics/kite`` and ``/health`` instead (one Kite caller, its queues and the shared limiter). Each old path and
its kite_gateway exception is deleted once the switch is proven live. Read-only: nothing here orders anything."""
from __future__ import annotations

import os

SWITCH = "MIA_KITE_GATEWAY_READS"
# the account reads market-data serves (GET /api/account/<name>) and the Kite path each one reads
ACCOUNT_PATHS = {"holdings": "/portfolio/holdings", "trades": "/trades", "orders": "/orders",
                 "profile": "/user/profile", "margins": "/user/margins/equity",
                 # T-3393 (Kite Connect v3, retrieved 2026-11-12): held stocks in a running exchange auction
                 # (https://kite.trade/docs/connect/v3/portfolio/) and the owner's own Kite alerts, read only
                 # (https://kite.trade/docs/connect/v3/alerts/; creating, changing or deleting one is never called)
                 "auctions": "/portfolio/holdings/auctions", "alerts": "/alerts"}


def on(env=None) -> bool:
    """True when the switch is set to 1 / true / yes / on; anything else (unset included) is off."""
    return str((env if env is not None else os.environ).get(SWITCH, "")).strip().lower() in {"1", "true", "yes", "on"}

