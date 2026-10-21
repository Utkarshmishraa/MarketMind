"""T-490: which machine is this, for the Kite login (CLAUDE.md "No Kite on the dev machine").

Kite allows one session per API key, so a login completed on a development PC logs the live machine out. The server owns
the token exchange, and every browser path to it (the Next `/api/broker/kite/*` handlers and the `/mia-backend/server`
proxy) ends here, so this is the one place the rule is enforced.

Role order, the same as `scripts/mm_policy.py machine_role` and the client's `server-config.js`:
  1. `MARKETMIND_ROLE` (live | dev) in the environment (the Docker runners set it on the host, T-917);
  2. `MIA_ROLE=` in /etc/mia/mia.conf (only that line is read);
  3. this host name listed in deploy/live-machines.txt (WSL's host name is the Windows computer name).
Nothing found is None ("not set"). Kite login is allowed only for "live": unknown fails closed.
"""
from __future__ import annotations

import os
import re
import socket
from pathlib import Path

ROLES = ("live", "dev")
MIA_CONF = Path("/etc/mia/mia.conf")
# src/services/machine_role.py -> repository root (absent inside the Docker image: then the environment decides).
_PARENTS = Path(__file__).resolve().parents
LIVE_MACHINES = (_PARENTS[6] if len(_PARENTS) > 6 else _PARENTS[-1]) / "deploy" / "live-machines.txt"
_CONF_ROLE = re.compile(r"^\s*MIA_ROLE=(\w+)", re.M)


def machine_role(env=None, mia_conf: Path | None = None, live_machines: Path | None = None,
                 hostname: str | None = None) -> tuple[str | None, str]:
    """(role, where it came from). role is 'live', 'dev' or None."""
    env = os.environ if env is None else env
    mia_conf = MIA_CONF if mia_conf is None else mia_conf
    live_machines = LIVE_MACHINES if live_machines is None else live_machines
    explicit = str(env.get("MARKETMIND_ROLE") or "").strip().lower()
    if explicit in ROLES:
        return explicit, "MARKETMIND_ROLE"
    try:
        match = _CONF_ROLE.search(mia_conf.read_text(encoding="utf-8"))
        if match and match.group(1).lower() in ROLES:
            return match.group(1).lower(), f"MIA_ROLE in {mia_conf}"
    except (OSError, UnicodeDecodeError):
        pass
    try:
        listed = {line.strip().upper() for line in live_machines.read_text(encoding="utf-8").splitlines()
                  if line.strip() and not line.strip().startswith("#")}
    except (OSError, UnicodeDecodeError):
        listed = set()
    host = (hostname if hostname is not None else socket.gethostname()).strip().upper()
    if host and host in listed:
        return "live", "host name in deploy/live-machines.txt"
    return None, "not set"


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
