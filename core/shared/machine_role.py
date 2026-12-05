"""T-490 / T-2514: which machine is this (CLAUDE.md "No Kite on the dev machine"). The one Python reader of the role.

Kite allows one session per API key, so a login completed on a development PC logs the live machine out. Two services
read the role here: the broker (``broker/src/services/kite_login.py`` refuses the Kite login / token exchange unless
the role is ``live``) and decisions (``ideas/header_facts.py``: on a dev PC "no Kite login" is information, by
design, never a fix).

Role order, the same as `scripts/mm_policy.py machine_role` and the web server's `components/system/server-config.js`:
  1. `MARKETMIND_ROLE` (live | dev) in the environment (the Docker runners set it on the host, T-917);
  2. `MARKETMIND_ROLE=` in /etc/marketmind/marketmind.conf (only that line is read; nothing secret);
  3. this host name listed in local-data/live-machines.txt (WSL's host name is the Windows computer name; T-3505:
     kept on the machine, outside the public repository).
Nothing found is None ("not set"). Kite login is allowed only for "live": unknown fails closed.
"""
from __future__ import annotations

import os
import re
import socket
from pathlib import Path

ROLES = ("live", "dev")
MIA_CONF = Path("/etc/marketmind/marketmind.conf")
# core/shared/machine_role.py -> repository root (absent inside the Docker images: then the environment decides).
LIVE_MACHINES = Path(__file__).resolve().parents[2] / "local-data" / "live-machines.txt"
_CONF_ROLE = re.compile(r"^\s*MARKETMIND_ROLE=(\w+)", re.M)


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
            return match.group(1).lower(), f"MARKETMIND_ROLE in {mia_conf}"
    except (OSError, UnicodeDecodeError):
        pass
    try:
        listed = {line.strip().upper() for line in live_machines.read_text(encoding="utf-8").splitlines()
                  if line.strip() and not line.strip().startswith("#")}
    except (OSError, UnicodeDecodeError):
        listed = set()
    host = (hostname if hostname is not None else socket.gethostname()).strip().upper()
    if host and host in listed:
        return "live", "host name in local-data/live-machines.txt"
    return None, "not set"
