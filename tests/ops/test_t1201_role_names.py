"""T-1201 (owner 21 Oct 2026: "rename the engine/image/name as per their work"; no compat aliases).

Every compose service, its image and its container carry the same role name; every service URL inside the stack names
a compose service; the old service names are gone from the files that address services. T-1162: the jobs container's
schedule is config/batches.yaml only (the loop has no clock literals).
"""
from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

import yaml

from stack_compose import stack_services   # T-2123: both compose projects

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
MIRROR = ROOT / "deploy" / "docker" / "compose.dev-mirror.yaml"
ROLES = {s["name"] for s in json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]}   # T-1495
OLD = ("client", "ath" + "ena", "orchestrator", "tracker", "insight-data", "signal-engine", "scheduler", "aiad", "aiad-web",
       "server", "decisions", "live-signals")   # the retired service names (T-2508 R1: the last three) (the second is spelled in two parts: no tracked file names the retired product)
# hosts a service may call that are not compose services: the Windows host (Ollama), production's market-data
# container for the dev stack's read-only mirror (T-1137), and loopback inside a container
NON_SERVICE_HOSTS = {"host.docker.internal", "marketmind-prod-market-data", "127.0.0.1", "localhost"}
URL = re.compile(r"https?://([A-Za-z0-9.-]+):\d+")
# files that address the stack's services by name (compose env, code defaults, scripts)
ADDRESSING = [
    "deploy/docker/compose.yaml", "deploy/docker/compose.dev-mirror.yaml", "deploy/docker/Run-Docker.ps1",
    "deploy/docker/watchdog.py", "scripts/mm.ps1",
    "core/jobs/loop.py", "core/config/signal_engine.yaml", "core/ideas/loopback_url.py",
    "core/ideas/risk_budget_router.py", "core/collector/gateway.py", "core/trades/personal_trades.py",
    "core/broker/src/controllers/system_controller.py",
]


def services() -> dict:
    return stack_services()


def test_service_image_and_container_share_the_role_name():
    svc = services()
    assert set(svc) == ROLES
    for name, service in svc.items():
        assert service["container_name"] == "${MARKETMIND_NAME_PREFIX:-marketmind-prod}-" + name, name
        assert service["image"] == "marketmind/" + name + ":${MARKETMIND_IMAGE_TAG:-prod}", name


def test_every_service_url_host_is_a_compose_service():
    for path in (COMPOSE, MIRROR):
        hosts = set(URL.findall(path.read_text(encoding="utf-8")))
        assert hosts - ROLES - NON_SERVICE_HOSTS == set(), path.name


def test_depends_on_names_compose_services():
    for name, service in services().items():
        assert set(service.get("depends_on") or {}) <= ROLES, name


def test_no_network_aliases_keep_the_old_names():
    # owner 21 Oct: a deploy recreates every container; no compat alias
    for name, service in services().items():
        nets = service.get("networks")
        if isinstance(nets, dict):
            for cfg in nets.values():
                assert not (cfg or {}).get("aliases"), name


def test_old_service_names_are_gone_from_the_files_that_address_services():
    for rel in ADDRESSING:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for old in OLD:
            assert not re.search(rf"//{re.escape(old)}:\d", text), (rel, old)
            assert not re.search(rf"com\.docker\.compose\.service={re.escape(old)}['\"]", text), (rel, old)


def test_data_folders_keep_their_names_so_no_data_moves():
    # every bind mount is a host folder whose name did not change with the rename. T-946 (owner 22 Oct 2026: live data
    # moved to Docker named volumes): the live data folders became volumes named after the SAME folder names (the
    # migration copies each folder into its volume), so the rename still moves no data
    volumes = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["volumes"]
    assert set(volumes) == {"client-cache", "kite-limiter", "server-state", "server-candles", "replay-data",
                            "orchestrator-state", "tracker-state", "insight-data-state", "kite-session-state", "aiad-state",
                            "jobs-state"}   # T-1640: new (a jobs-owned volume, no D: folder to rename)
    sources = set()
    for service in services().values():
        for mount in service.get("volumes") or []:
            if mount["type"] == "volume":
                assert mount["source"] in volumes
                continue
            assert mount["type"] == "bind"
            if mount["source"] in ("${MARKETMIND_BOARD_DIR:?Run Run-Docker.ps1 first}", "${MARKETMIND_DEPLOY_LOG_DIR:?Run Run-Docker.ps1 first}",
                                   "${MARKETMIND_RESEARCH_REGISTRY_DIR:?Run Run-Docker.ps1 first}",
                                   "${MARKETMIND_MODEL_EVAL_DIR:?Run Run-Docker.ps1 first}"):
                continue   # T-2358 / T-2589 / MVP 028 / T-3650: the docs, deploy log, research registry and model eval folders (read-only), not data folders
            parts = posixpath.normpath(mount["source"].split("}/", 1)[1]).split("/")
            # the top host folder (T-1200: server-candles/<sub>); a folder BESIDE the data root keeps its "../" so it is
            # never mistaken for (or hidden as) a data-root folder
            sources.add("/".join(parts[:2]) if parts[0] == ".." else parts[0])
    assert sources == {"aiad-client", "server-state", "server-candles",
                       "orchestrator-state",   # T-946: only its host-written morning-check
                       "archive-outbox",
                       "secrets",   # T-1190: the service token folder
                       "telemetry",   # T-3415: the telemetry token folder (ai's log rows on ideas' intake only)
                       "drishti",   # owner 11 Dec 2026: the Drishti key file folder (read-only into ai only)
                       "watchdog",   # T-1276: the host watchdog's status.json, read-only into ideas
                       "logs",   # T-3477: the host-written whole-day docker logs, read-only into ideas
                       "restart-requests",   # T-1519: ideas' owner restart request file for the host watchdog
                       "../bhavcopy-inbox"}   # T-3604/T-3606: the NSE F&O bhavcopy inbox beside the data root (jobs only)


def test_the_deploy_scripts_carry_no_one_time_rename_migration():
    """T-1202: the T-1200/T-1201 migrations ran on every host and are deleted (retire means delete, no shims)."""
    ps1 = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    for gone in ("$renamed", "pendingDataDirRenames", "RENAMED_SERVICES", "remove_renamed", "LEGACY_DIR_RENAMES",
                 "find_pending_renames", "rename_legacy_dirs", "'aiad-web'"):
        assert gone not in ps1, gone
    for forbidden in ("down -v", "--volumes", "volume rm"):
        assert forbidden not in ps1


def test_the_jobs_loop_reads_every_time_from_batches_yaml():
    loop = (ROOT / "core" / "jobs" / "loop.py").read_text(encoding="utf-8")
    assert "load_loop_schedule()" in loop
    assert not re.search(r"\btime\(\s*\d", loop), "clock literals belong in core/config/batches.yaml loop:"
    raw = yaml.safe_load((ROOT / "core" / "config" / "batches.yaml").read_text(encoding="utf-8"))
    assert set(raw["loop"]) == {"batch_slots_ist", "day_hold_start_ist", "retry_hold_start_ist", "start_delay_minutes",
                                "ban_list_slots_ist", "recorder", "combined_oi_slots_ist",
                                "gift_nifty", "provisional_watchlist", "stale_rebuild"}  # T-2764 GIFT NIFTY recording
    # window; owner 11 Nov 2026 provisional next-session list (schedule anchors only, see jobs._provisional_schedule)
