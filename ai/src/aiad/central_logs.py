"""T-3415: the ai service's logs reach MarketMind's central log store (the Logs page) through the one log transport,
core's ``shared.observability`` (no transport of ai's own).

In Docker the ai image carries ``shared.observability`` (compose: the ``core`` build context, nothing else of core)
and the telemetry token (MARKETMIND_TELEMETRY_TOKEN_FILE), which opens ideas' events intake for rows of the service
``AI`` only; ai holds no service token and can write nothing else. ai still runs on its own (ai/AGENTS.md: no core
dependency): without the package, outside Docker or in a test, nothing changes and its logs stay on its console.
"""
from __future__ import annotations

SERVICE = "AI"   # the telemetry service name (ideas.operations TELEMETRY_ONLY_SERVICES; the Logs page shows it as ai)


def configure():
    """Route this process's logging through shared.observability as service AI; the telemetry client, or None when
    shared.observability is not on the path (ai alone)."""
    try:
        from shared.observability.client import configure as central
    except ImportError:
        return None
    return central(SERVICE)
