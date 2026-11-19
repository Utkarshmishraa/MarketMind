"""The broker service's internal address for the ideas service (one place; docker network aware). A light module on
purpose: the engine path may import it without reaching the holding review or the backtest summary."""
from __future__ import annotations

import os


def broker_base_url() -> str:
    docker = os.getenv("MARKETMIND_DOCKER_NETWORK") == "1"
    return (os.getenv("SERVER_INTERNAL_URL") or ("http://broker:8000" if docker else "http://127.0.0.1:8000")).rstrip("/")
