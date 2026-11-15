"""T-1567 (data-architecture review 24 Oct 2026, step 12 "own your own store"): each service writes only its own store.

Every Docker state volume and every data bind folder of deploy/docker/compose.yaml has ONE owner service in
docs/architecture/owners.yaml `store_mounts.owners`. Only the owner mounts it read-write; another service mounts it
read-only, or its read-write mount is a named exception (service, mount target) with a reason, a replacement and a
ticket. The list only shrinks: an exception whose mount is gone or read-only fails, so it is deleted when the write
moves to its owner. Secrets and tokens are bind folders like any other: their owner is the host runner (ops), so no
container may mount them read-write."""
from __future__ import annotations

import re

import pytest
import yaml

from .index import ROOT, load_owners

COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
BIND_ROOT = re.compile(r"^\$\{MARKETMIND_DATA_ROOT[^}]*\}/(?P<key>.+)$")
# T-2358 (owner review, 30 Oct): the one bind outside the data root is the checkout's docs folder, mounted read-only so
# the Development page reads the live board; it is a store like any other (key "board-docs", one owner in owners.yaml)
BOARD_BIND = "${MARKETMIND_BOARD_DIR:?Run Run-Docker.ps1 first}"
# T-2589: the second, the host's deploy evidence folder (local-data/deploy-smoke), read-only, for the Development
# page's releases (store "deploy-log")
DEPLOY_LOG_BIND = "${MARKETMIND_DEPLOY_LOG_DIR:?Run Run-Docker.ps1 first}"
# MVP 028: the third, the host's research registry (local-data/research/registry), read-only, for System > Strategies
RESEARCH_REGISTRY_BIND = "${MARKETMIND_RESEARCH_REGISTRY_DIR:?Run Run-Docker.ps1 first}"
# T-3650: the fourth, the host's fine-tune round results (local-data/models/eval), read-only, for the AI page
MODEL_EVAL_BIND = "${MARKETMIND_MODEL_EVAL_DIR:?Run Run-Docker.ps1 first}"


def store_key(mount: dict) -> str:
    """A named volume by its compose key, a bind by its folder below ${MARKETMIND_DATA_ROOT}."""
    source = str(mount["source"])
    if mount["type"] == "volume":
        return source
    if source == BOARD_BIND:
        assert mount.get("read_only") is True, "the board docs bind is read-only"
        return "board-docs"
    if source == DEPLOY_LOG_BIND:
        assert mount.get("read_only") is True, "the deploy log bind is read-only"
        return "deploy-log"
    if source == RESEARCH_REGISTRY_BIND:
        assert mount.get("read_only") is True, "the research registry bind is read-only"
        return "research-registry"
    if source == MODEL_EVAL_BIND:
        assert mount.get("read_only") is True, "the model eval bind is read-only"
        return "model-eval"
    found = BIND_ROOT.match(source)
    assert found, f"bind source outside the data root: {source}"
    return found["key"].rstrip("/")


def rw_mounts(compose: dict) -> dict[tuple[str, str], str]:
    """(service, target) -> store for every read-write volume or bind mount."""
    out = {}
    for service, spec in compose["services"].items():
        for mount in spec.get("volumes") or []:
            assert isinstance(mount, dict), f"{service}: use the long mount syntax so the mode is explicit: {mount}"
            if mount["type"] in ("volume", "bind") and not mount.get("read_only"):
                out[(service, mount["target"])] = store_key(mount)
    return out


@pytest.fixture(scope="module")
def spec():
    return load_owners()["store_mounts"]


@pytest.fixture(scope="module")
def compose():
    # T-2123: the stack is two compose projects (the app and the collector's own, compose.feed.yaml) on the same
    # volumes: every mount of both is checked
    app = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    feed = yaml.safe_load(COMPOSE.with_name("compose.feed.yaml").read_text(encoding="utf-8"))
    return {**app, "services": {**app["services"], **feed["services"]}}


def test_every_store_has_one_owner_service(spec, compose):
    services = set(load_owners()["services"])
    shared = {item["store"] for item in spec["shared"]}
    for store, owner in spec["owners"].items():
        assert owner in services, f"{store}: owner {owner!r} is not a service of owners.yaml"
        assert store not in shared, f"{store} is both owned and shared"
    for item in spec["shared"]:
        assert item.get("reason"), item
    mounted = {store_key(m) for s in compose["services"].values() for m in s.get("volumes") or []
               if m["type"] in ("volume", "bind")}
    unknown = sorted(mounted - set(spec["owners"]) - shared)
    assert not unknown, f"stores with no owner in owners.yaml store_mounts: {unknown}"
    assert set(compose["volumes"]) <= set(spec["owners"]) | shared


def test_only_the_owner_or_a_named_exception_mounts_a_store_read_write(spec, compose):
    shared = {item["store"] for item in spec["shared"]}
    excepted = {(e["service"], e["target"]) for e in spec["exceptions"]}
    foreign = {key: store for key, store in rw_mounts(compose).items()
               if store not in shared and spec["owners"][store] != key[0] and key not in excepted}
    assert not foreign, (f"read-write mounts of another service's store: {foreign}. Mount it read_only and read "
                         "through the owner (its API or a read-only mount), or move the write to the owner; never "
                         "add an exception to make this pass.")


def test_every_exception_is_still_a_foreign_read_write_mount_with_reason_and_ticket(spec, compose):
    mounts = rw_mounts(compose)
    for e in spec["exceptions"]:
        key = (e["service"], e["target"])
        assert key in mounts, f"{key} is gone or read-only: delete its store_mounts exception"
        assert mounts[key] == e["store"], (key, mounts[key], e["store"])
        assert spec["owners"][e["store"]] != e["service"], f"{key}: the owner needs no exception"
        assert e.get("reason") and e.get("replacement") and re.fullmatch(r"T-\d+", str(e.get("ticket", ""))), e


def test_no_ticketless_growth(spec):
    """Shrink-only, as measured on 24 Oct 2026 (T-1567): six foreign read-write mounts (jobs x3 into the ideas and
    market-data stores, three tape / engine writers into replay-data). Lower this number when an exception goes."""
    assert len(spec["exceptions"]) <= 4   # T-1640: the two jobs mounts of orchestrator-state are read-only now


def test_the_guard_catches_a_foreign_read_write_mount(spec, compose):
    """A jobs mount of the trades store without read_only would be a second writer of the trades database."""
    changed = yaml.safe_load(yaml.safe_dump(compose))
    jobs = changed["services"]["jobs"]["volumes"]
    tracker = next(m for m in jobs if m.get("source") == "tracker-state")
    tracker.pop("read_only")
    shared = {item["store"] for item in spec["shared"]}
    excepted = {(e["service"], e["target"]) for e in spec["exceptions"]}
    foreign = [key for key, store in rw_mounts(changed).items()
               if store not in shared and spec["owners"][store] != key[0] and key not in excepted]
    assert foreign == [("jobs", tracker["target"])]


def test_the_server_only_reads_the_replay_volume():
    """T-1567: the server only checks the session recorder's log age (session_controller); it never writes replay_lab/data."""
    server = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["broker"]
    mount = next(m for m in server["volumes"] if m.get("source") == "replay-data")
    assert mount["read_only"] is True
    text = (ROOT / "core" / "broker" / "src" / "controllers" / "session_controller.py").read_text(encoding="utf-8")
    assert 'BACKTEST_DATA_DIR / "live_sessions"' in text   # T-2519: replay_lab/data through shared.data_dirs
    writes = [p for p in (ROOT / "core" / "broker" / "src").rglob("*.py")
              if re.search(r"(replay_lab|BACKTEST_DATA_DIR).{0,80}(write_|mkdir|open\([^)]*[\"'][aw])",
                           p.read_text(encoding="utf-8", errors="ignore"))]
    assert not writes, writes
