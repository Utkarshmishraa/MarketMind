"""T-2943 / T-2984 / T-3082: the long-lived Python services with many worker threads run on 2 glibc arenas. Old compose: only
ideas did, so broker (38 threads live 6 Nov), market-data and trades got up to 8 x CPU arenas that keep freed memory."""
from __future__ import annotations

from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "deploy" / "docker" / "compose.yaml"


def test_ideas_broker_market_data_and_trades_cap_their_glibc_arenas():
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    for name in ("ideas", "broker", "market-data", "trades"):
        assert services[name]["environment"].get("MALLOC_ARENA_MAX") == "2", name
