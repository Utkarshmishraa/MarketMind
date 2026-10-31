"""T-490: the Kite login is refused on any machine that is not the live one (CLAUDE.md "No Kite on the dev machine").

The server owns the token exchange, and every browser path to it (the Next `/api/broker/kite/*` handlers and the
`/mia-backend/server` proxy) ends here, so this is the one place the rule is enforced. The machine role itself is
`shared/machine_role.py` (one reader, also used by decisions' readiness).
"""
from __future__ import annotations

from shared.machine_role import machine_role


def kite_login_refusal(**kwargs) -> str:
    """'' when this machine may log in to Kite; otherwise the plain reason shown to the user."""
    role, source = machine_role(**kwargs)
    if role == "live":
        return ""
    if role == "dev":
        return ("Kite login is blocked on this machine: it is a development PC "
                f"({source}). Log in on the live machine only; Kite allows one session per API key, "
                "so a login here would log the live machine out.")
    return ("Kite login is blocked on this machine: its role is not set, so it is treated as a development PC. "
            "On the live machine, start MarketMind with its Docker runner (it sets MARKETMIND_ROLE=live for the "
            "machines in deploy/live-machines.txt).")
