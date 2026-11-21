"""One rule for a sibling service's internal address (T-4120 refactor slice): the env variable, else the compose name inside
Docker, else loopback. It was written three times (server_address, ops_board.broker_url, operations.probe_targets)."""
from __future__ import annotations

import asyncio

from ideas import ops_board
from ideas.server_address import broker_base_url, in_docker, service_url


def test_the_env_variable_wins_and_loses_its_trailing_slash():
    assert broker_base_url({"SERVER_INTERNAL_URL": "http://broker:9000/"}, docker=False) == "http://broker:9000"


def test_the_compose_name_in_docker_and_loopback_outside():
    assert broker_base_url({}, docker=True) == "http://broker:8000"
    assert broker_base_url({}, docker=False) == "http://127.0.0.1:8000"


def test_docker_is_told_by_the_stack_marker_in_the_environment():
    assert in_docker({"MARKETMIND_DOCKER_NETWORK": "1"}) is True
    assert broker_base_url({"MARKETMIND_DOCKER_NETWORK": " 1 "}) == "http://broker:8000"


def test_a_service_with_no_loopback_address_gives_nothing_outside_docker():
    assert service_url("SIGNAL_ENGINE_URL", "http://collector:8005", "", {}, docker=False) == ""
    assert service_url("SIGNAL_ENGINE_URL", "http://collector:8005", "", {}, docker=True) == "http://collector:8005"


def test_the_ops_board_session_reader_asks_the_one_address():
    seen = []

    async def get(url, headers, timeout):
        seen.append(url)
        return 200, {"checks": []}
    asyncio.run(ops_board.session_checks_reader(get, {"SERVER_INTERNAL_URL": "http://broker:8123"})())
    assert seen == ["http://broker:8123/session/today"]
