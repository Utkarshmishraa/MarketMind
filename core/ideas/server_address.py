"""The internal address of a sibling service for the ideas service (one place; docker network aware). A light module on
purpose: the engine path may import it without reaching the holding review or the backtest summary.

An address is the service's env variable when set, else its compose name in Docker, else loopback (``fallback``). Docker is
told by the stack's own marker (``MARKETMIND_DOCKER_NETWORK=1``) or the container file ``/.dockerenv``."""
from __future__ import annotations

import os
from typing import Any, Mapping


def in_docker(env: Mapping[str, Any] | None = None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("MARKETMIND_DOCKER_NETWORK") or "").strip() == "1" or os.path.exists("/.dockerenv")


def service_url(variable: str, compose_url: str, loopback_url: str, env: Mapping[str, Any] | None = None,
                docker: bool | None = None) -> str:
    """``variable`` of ``env``, else ``compose_url`` in Docker, else ``loopback_url`` ('' = none), without a trailing slash."""
    env = os.environ if env is None else env
    docker = in_docker(env) if docker is None else docker
    return str(env.get(variable) or (compose_url if docker else loopback_url)).rstrip("/")


def broker_base_url(env: Mapping[str, Any] | None = None, docker: bool | None = None) -> str:
    """The broker's address inside the stack (SERVER_INTERNAL_URL, else http://broker:8000 in Docker, else loopback)."""
    return service_url("SERVER_INTERNAL_URL", "http://broker:8000", "http://127.0.0.1:8000", env, docker)
