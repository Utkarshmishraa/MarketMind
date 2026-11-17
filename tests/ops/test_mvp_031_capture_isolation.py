"""MVP 031 (owner 11 Nov 2026): deployment isolation after the raw capture (MVP 002, 004-011) landed. The app deploy plan
never lists the collector (deploy/docker/tests/Test-DeployImages.ps1, T-2123); this file checks what raw capture added:

* its code (collector/raw_capture.py, capture_pool.py, instruments.py, raw_candles.py) is the collector's alone: a
  change to it reaches the collector and no app service (T-3802 session plan), and it is in the collector's own
  image (scripts/feed_context.py's import closure) and in no app service's ownership;
* its settings (signal_engine.yaml ``capture.raw``) are read by the collector only;
* nothing in the app project runs it: no app compose service starts the collector or names the raw capture;
* the strategies view (MVP 028) reads the collector over HTTP (GET /health), never its code;
* MVP 029: a scenario switch cannot reach the collector: no collector module reads the options lane's settings.
SIMULATED: files and plans only, no Docker.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RAW = ("core/collector/raw_capture.py", "core/collector/capture_pool.py", "core/collector/instruments.py",
       "core/collector/raw_candles.py")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hp = _load("hotfix_plan_mvp031", ROOT / "scripts" / "hotfix_plan.py")
fc = _load("feed_context_mvp031", ROOT / "scripts" / "feed_context.py")


def test_raw_capture_code_reaches_the_collector_alone_and_no_app_deploy_restarts_it():
    # T-3802: an in-session app deploy restarts the services a change reaches; raw capture code reaches the collector
    # only, which waits for `mm deploy collector` after the session
    sources = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8", errors="replace")
               for p in (ROOT / "core").rglob("*.py") if "node_modules" not in p.parts}
    reach = hp.reached_services(list(RAW), sources)
    for path in RAW:
        assert (ROOT / path).is_file(), path
    assert reach["collector"], reach
    # an app module that imports the capture code (ideas' data-collection view) restarts with it; the market-data capture
    # never imports it, and the collector itself only waits for its own deploy
    assert not reach["market-data"], reach
    plan = hp.session_plan(reach, [], owner_reason=True)
    assert "collector" not in plan["restart"] and "collector" in plan["wait"]


def test_raw_capture_is_in_the_collectors_own_image():
    closure = fc.closure(ROOT / "core")
    for path in RAW:
        assert path.removeprefix("core/") in closure, path
    assert not [p for p in closure if p.startswith(("ideas/", "trades/", "broker/", "web/"))]


def test_no_app_service_starts_the_collector_or_runs_raw_capture():
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    assert "collector" not in compose["services"]
    for name, svc in compose["services"].items():
        command = json.dumps(svc.get("command") or "") + json.dumps(svc.get("entrypoint") or "")
        assert "collector" not in command and "raw_capture" not in command, name
    services = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]
    assert [s["name"] for s in services if s.get("project") == "feed"] == ["collector"]


def test_the_raw_capture_settings_are_read_by_the_collector_only():
    cfg = yaml.safe_load((ROOT / "core" / "config" / "signal_engine.yaml").read_text(encoding="utf-8"))
    assert isinstance(cfg.get("capture"), dict) and "raw" in cfg["capture"]      # capture.raw and its limits
    readers = []
    for path in (ROOT / "core").rglob("*.py"):
        if "tests" in path.parts or "node_modules" in path.parts:
            continue
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if "signal_engine.yaml" in text and not rel.startswith("core/collector/"):
            readers.append(rel)
    # only documentation-style mentions outside the collector: no app service loads the collector's settings to act
    for rel in readers:
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        assert "capture.raw" not in text and "raw_capture" not in text.replace("raw_capture_line", ""), rel


def test_the_strategies_view_reads_the_collector_over_http_never_its_code():
    text = (ROOT / "core" / "ideas" / "system_view" / "strategies.py").read_text(encoding="utf-8")
    assert "from collector" not in text and "import collector" not in text
    assert "data_collection._engine_health()" in text     # the one GET /health reader (data_collection)


def test_a_scenario_switch_cannot_reach_the_collector():
    """MVP 029: the scenario switches live in config/ideas.yaml option_lane.scenarios; the collector reads none of it."""
    for path in (ROOT / "core" / "collector").rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for word in ("option_lane", "scenarios", "ideas_params", "load_params"):   # the lane's settings and their reader
            assert word not in text, f"{path.relative_to(ROOT)} names {word}: a scenario switch would reach the collector"
