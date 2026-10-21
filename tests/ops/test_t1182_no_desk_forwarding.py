"""T-1182 (architecture spec 7.4, docs/architecture/target-2026-10/README.md "Gap audit and plan", 21 Oct): the Desk
never forwards outside the app. T-1183 removed the forwarder (api.py forward_approved), its switch and the
mia/telegram_bot service, so the allowed-forwarder list is empty:

1. Behaviour: an APPROVED live inbox row is never posted anywhere, whatever the retired NOTIFICATION_FORWARDING_ENABLED
   variable says, and neither the inbox nor its rows carry a forwarding field any more (21-22 Oct: fully removed).
2. Static: no Orchestrator module posts to a notifier / Telegram URL or imports a Telegram package, no code, setting or
   shipped config names the retired switch, the notifier package is gone, and the Desk browser code posts to no notifier."""
from __future__ import annotations

import ast
import re
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ORCH = ROOT / "mia" / "orchestrator"
# No place is allowed to post to a notifier (T-1183 removed the last one).
KNOWN_FORWARDERS: set[tuple[str, str]] = set()
SEND_CALLS = {"post", "put", "patch", "request", "stream", "send", "urlopen", "Request"}
NOTIFIER_TEXT = re.compile(r"telegram|/api/telegram|api\.telegram\.org|notif", re.I)


def _orchestrator_modules(root: Path = ROOT):
    for path in sorted((root / "mia" / "orchestrator").rglob("*.py")):
        rel = path.relative_to(root)
        if not {"tests", "__pycache__"} & set(rel.parts) and not path.name.startswith("test_"):
            yield path


def _mentions_notifier(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and NOTIFIER_TEXT.search(sub.value):
            return True
        if isinstance(sub, ast.Attribute) and NOTIFIER_TEXT.search(sub.attr):
            return True
        if isinstance(sub, ast.Name) and NOTIFIER_TEXT.search(sub.id):
            return True
    return False


def notifier_senders(root: Path = ROOT) -> set[tuple[str, str]]:
    """(module, enclosing function) of every HTTP send whose URL or arguments name a notifier / Telegram target, plus
    every Telegram endpoint literal and every telegram import anywhere in the Orchestrator."""
    sites: set[tuple[str, str]] = set()
    for path in _orchestrator_modules(root):
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        def visit(node: ast.AST, func: str) -> None:
            for child in ast.iter_child_nodes(node):
                name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else func
                if isinstance(child, ast.Call):
                    callee = child.func.attr if isinstance(child.func, ast.Attribute) else getattr(child.func, "id", "")
                    if callee in SEND_CALLS and any(_mentions_notifier(a) for a in [*child.args, *child.keywords]):
                        sites.add((rel, name))
                if (isinstance(child, ast.Constant) and isinstance(child.value, str)
                        and re.search(r"/api/telegram|api\.telegram\.org", child.value)):
                    sites.add((rel, name))
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    mods = [a.name for a in child.names] + [getattr(child, "module", None) or ""]
                    if any(m.split(".")[0] in {"telegram", "telegram_bot", "telebot"} for m in mods):
                        sites.add((rel, name))
                visit(child, name)

        visit(tree, "<module>")
    return sites


def test_no_orchestrator_module_posts_to_a_notifier():
    sites = notifier_senders()
    assert sites == KNOWN_FORWARDERS, f"notifier/Telegram send in the Orchestrator (T-1182/T-1183): {sorted(sites)}"


def test_the_notifier_package_and_the_forwarder_are_gone():
    assert not list((ROOT / "mia" / "telegram_bot").rglob("*.py")), "mia/telegram_bot was removed by T-1183"
    assert not (ORCH / "forward_guard.py").exists()
    api = (ORCH / "api.py").read_text(encoding="utf-8")
    assert "forward_approved" not in api and "notification_service_url" not in api


def test_desk_browser_code_posts_to_no_notifier():
    bad = [f"{p.relative_to(ROOT).as_posix()}:{n}" for p in sorted((ORCH / "dashboard").rglob("*.js"))
           for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
           if re.search(r"/api/telegram|api\.telegram\.org|:8003\b", line)]
    assert not bad, bad


def test_no_shipped_default_or_code_turns_forwarding_on():
    registry = yaml.safe_load((ROOT / "mia/config/settings_registry.yaml").read_text(encoding="utf-8"))
    rows = registry if isinstance(registry, list) else registry.get("settings", registry)
    # the switch is gone from the registry (21-22 Oct): no row can be turned on, and no row belongs to a notifier
    assert not [r.get("id") for r in rows if isinstance(r, dict)
                and r.get("source", {}).get("name") in {"NOTIFICATION_FORWARDING_ENABLED", "NOTIFICATION_SERVICE_URL"}]
    assert not [r["id"] for r in rows if isinstance(r, dict) and r.get("source", {}).get("service") == "notifier"]
    for rel in ("mia/orchestrator/.env.example",):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert not re.search(r"^\s*NOTIFICATION_(FORWARDING_ENABLED|SERVICE_URL)=", text, re.M), rel
    compose = yaml.safe_load((ROOT / "deploy/docker/compose.yaml").read_text(encoding="utf-8"))
    for name, service in compose["services"].items():
        env = service.get("environment") or {}
        names = set(env) if isinstance(env, dict) else {str(e).split("=", 1)[0] for e in env}
        assert not names & {"NOTIFICATION_FORWARDING_ENABLED", "NOTIFICATION_SERVICE_URL"}, name
    # no Orchestrator code reads the retired switch
    readers = [p.relative_to(ROOT).as_posix() for p in _orchestrator_modules()
               if re.search(r"getenv\(['\"]NOTIFICATION_FORWARDING_ENABLED|environ.*NOTIFICATION_FORWARDING_ENABLED",
                            p.read_text(encoding="utf-8"))]
    assert not readers, readers


@pytest.fixture
def orchestrator_imports():
    sys.path.insert(0, str(ROOT / "mia"))
    yield
    sys.path.remove(str(ROOT / "mia"))


def _wait(check, seconds: float = 10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("condition not met in time")


def test_approved_rows_are_never_forwarded_even_with_the_retired_switch_on(tmp_path, monkeypatch, orchestrator_imports):
    import httpx
    from fastapi.testclient import TestClient

    from orchestrator.api import create_app
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings

    monkeypatch.setenv("NOTIFICATION_FORWARDING_ENABLED", "true")   # read by nothing since T-1183
    settings = replace(make_settings(tmp_path / "orchestrator.sqlite3", insight=False), trading_mode="PAPER")
    repo = Repository(settings.database_path)
    repo.initialize()
    posted: list[str] = []

    async def fake_post(self, url, *args, **kwargs):
        posted.append(str(url))
        return httpx.Response(200, json={"status": "accepted"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    event = {"event_id": "t1182:TARGET_1_HIT", "event_type": "TARGET_1_HIT", "mode": "PAPER", "underlying": "NIFTY",
             "provider_symbol": "NFO:NIFTY26OCT25000CE", "event_timestamp": "2026-10-01T06:00:00+00:00",
             "setup": {"entry": 100, "target_1": 120}}
    with TestClient(create_app(settings, repo)) as client:
        inbox = lambda: {i["event_id"]: i for i in client.get("/api/orchestrator/inbox").json()["items"]}  # noqa: E731
        assert "forwarding_enabled" not in client.get("/api/orchestrator/inbox").json()   # no switch to report
        assert client.post("/api/orchestrator/inbox/events", json=event).json()["inbox_status"] == "PENDING_APPROVAL"
        assert client.post(f"/api/orchestrator/inbox/{event['event_id']}/approve").json()["status"] == "APPROVED"
        row = _wait(lambda: inbox().get(event["event_id"]))
        assert "forward_status" not in row and "forwarded_at" not in row   # retired columns are not served
        assert "forward_approved" not in client.app.state.supervisor.states()
    assert not [u for u in posted if NOTIFIER_TEXT.search(u) or ":8003" in u], posted
