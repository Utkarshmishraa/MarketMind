"""T-2440 (owner hand-over: debug a Python service from VS Code): the dev-only debugpy add-on. Production compose files
never carry debugpy or a debug port; the add-on runs the same uvicorn commands as compose.yaml under debugpy, publishes
its ports on loopback only, is loaded only by `mm dev up -Debug`, and each port has its VS Code attach entry."""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
DEBUG = DOCKER / "compose.dev-debug.yaml"
PROD_COMPOSE = ["compose.yaml", "compose.feed.yaml", "compose.ai-always.yaml", "compose.tools.yaml"]
DEBUG_PORT = 5678


def load(name):
    return yaml.safe_load((DOCKER / name).read_text(encoding="utf-8"))


def test_production_compose_has_no_debugpy_and_no_debug_port():
    for name in PROD_COMPOSE:
        text = (DOCKER / name).read_text(encoding="utf-8")
        assert "debugpy" not in text.lower(), name
        assert "compose.dev-debug" not in text, name
        for svc, spec in (yaml.safe_load(text).get("services") or {}).items():
            for port in spec.get("ports") or []:
                assert str(DEBUG_PORT) not in str(port) and ":56" not in str(port), (name, svc, port)
    # in the app project only the web app publishes a port (core/AGENTS.md)
    published = [s for s, spec in load("compose.yaml")["services"].items() if spec.get("ports")]
    assert published == ["web"]
    # no image installs debugpy: the Python images are built from compose.yaml's inline Dockerfiles and the lock
    assert "debugpy" not in (ROOT / "core" / "requirements" / "runtime.lock.txt").read_text(encoding="utf-8").lower()


def test_debug_add_on_runs_the_production_command_under_debugpy_on_loopback():
    debug = yaml.safe_load(DEBUG.read_text(encoding="utf-8"))
    base = load("compose.yaml")["services"]
    services = json.loads((DOCKER / "services.json").read_text(encoding="utf-8"))["services"]
    dev_python_api = {s["name"] for s in services if s["dev"] and s.get("project") != "feed" and s["name"] != "web"}
    assert set(debug["services"]) == dev_python_api == {"broker", "ideas", "trades", "market-data"}
    host_ports = set()
    for name, spec in debug["services"].items():
        prefix = ["python", "-m", "debugpy", "--listen", f"0.0.0.0:{DEBUG_PORT}", "-m"]
        assert spec["command"][:6] == prefix, name
        assert spec["command"][6:] == base[name]["command"], name   # the same uvicorn command as production
        (port,) = spec["ports"]
        host, published, target = port.split(":")
        assert host == "127.0.0.1" and target == str(DEBUG_PORT), name   # this PC only, never the LAN
        host_ports.add(int(published))
        assert spec["environment"]["PYTHONPATH"] == base[name]["environment"]["PYTHONPATH"] + ":/opt/debugpy"
        assert [v["target"] for v in spec["volumes"]] == ["/opt/debugpy"] and spec["volumes"][0]["read_only"] is True
        assert "image" not in spec and "build" not in spec and "user" not in spec   # never a new image or root
    assert len(host_ports) == 4
    # the dev-only debugpy volume, never one of the data volumes
    assert debug["volumes"]["debugpy"] == {"external": True, "name": "marketmind-dev-debugpy"}


def test_only_the_dev_subcommand_loads_the_add_on_and_only_with_debug():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    dev = mm[mm.index("    'dev' {"):mm.index("    'ai' {")]
    assert "$a += '-DebugPython'" in dev and "$PSBoundParameters.ContainsKey('Debug')" in dev
    assert dev.index("$debug = $act -eq 'up' -and") < dev.index("$a += '-DebugPython'")
    assert mm.count("-DebugPython") == 1 and mm.count("marketmind-dev-debugpy") == 2   # up installs, down removes
    # Run-Docker loads the add-on for the dev stack only and refuses it for production
    run = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "if ($DebugPython) {" in run and "$Stack -ne 'dev'" in run and "'--file', 'compose.dev-debug.yaml'" in run
    # no production path names the add-on
    for rel in ("scripts/run-gate.sh", "scripts/impact-gate.sh", "scripts/release-gate.sh", "deploy/docker/watchdog.py",
                "deploy/docker/rest_cycle.py", "deploy/docker/DeployImages.ps1", "deploy/docker/DesiredStack.ps1"):
        assert "dev-debug" not in (ROOT / rel).read_text(encoding="utf-8-sig"), rel


def test_vscode_has_one_attach_entry_per_debug_port():
    text = (ROOT / ".vscode" / "launch.json").read_text(encoding="utf-8")
    launch = json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))
    attach = {c["name"]: c for c in launch["configurations"] if c.get("request") == "attach" and c["type"] == "debugpy"}
    debug = yaml.safe_load(DEBUG.read_text(encoding="utf-8"))["services"]
    for name, spec in debug.items():
        (entry,) = [c for n, c in attach.items() if n.startswith(f"Attach to {name} (local copy")]
        assert entry["connect"] == {"host": "127.0.0.1", "port": int(spec["ports"][0].split(":")[1])}
        assert entry["pathMappings"] == [{"localRoot": "${workspaceFolder}/core", "remoteRoot": "/opt/mia"}]
