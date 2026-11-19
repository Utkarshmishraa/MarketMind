"""T-4154 (19 Nov 2026), the ops follow-ups of the 19 Nov batch. Fixed inputs; nothing runs on the machine.

1. The change-impact gate missed tests/ops/test_t2681_one_service_name.py on a front-door route change: the nightly of
   18 Nov failed on a new owner-only read (GET /api/ideas/pretrade) that no gate had run the route tests for. A changed
   client file selected only client unit tests, never the Python tests that read it by path, and a route added in a
   service's own source named no file a route test names. Now: a client file change also selects the Python tests
   naming it, and a route decorator line in the diff (or a change of the browser's route table) runs the route tests
   of tests/impact-always.txt (kind ``routes``).
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hp = _load("hotfix_plan_t4154", ROOT / "scripts" / "hotfix_plan.py")

TREE = {
    "core/ideas/__init__.py": "",
    "core/ideas/pretrade_router.py": "router = object()\n",
    "core/ideas/tests/test_pretrade.py": "import ideas.pretrade_router\n",
    "core/web/lib/front-door-routes.json": "{}",
    "core/web/lib/format.js": "export const f = 1;\n",
    "core/web/tests/format.test.js": "import {f} from '../lib/format.js';\n",
    "tests/ops/test_routes_privacy.py": 'ROUTES = ROOT / "core" / "web" / "lib" / "front-door-routes.json"\n',
    "tests/ops/test_one_name.py": "import test_routes_privacy as guard\n",
    "tests/ops/test_unrelated.py": "def test_x():\n    pass\n",
    "tests/impact-always.txt": "routes tests/ops/test_routes_privacy.py\nroutes tests/ops/test_one_name.py\n",
}


def plan(changed, diff=""):
    def read(p):
        return TREE.get(p, "")

    def listdir(prefix, suffixes):
        return sorted(f for f in TREE if f.startswith(prefix) and PurePosixPath(f).suffix in suffixes)
    return hp.impact(changed, read, listdir, diff)


def test_a_route_table_change_runs_the_python_tests_that_read_it_and_the_route_tests():
    r = plan(["core/web/lib/front-door-routes.json"])
    assert r["pytest"]["."] == ["tests/ops/test_one_name.py", "tests/ops/test_routes_privacy.py"]
    assert r["always"]["routes"] == 2


def test_a_client_file_no_python_test_names_selects_none():
    r = plan(["core/web/lib/format.js"])
    assert "." not in r["pytest"] and r["always"]["routes"] == 0 and r["vitest"] == ["tests/format.test.js"]


def test_a_route_added_or_removed_in_a_service_runs_the_route_tests():
    added = "+++ b/core/ideas/pretrade_router.py\n+    @router.get(\"/api/ideas/pretrade\")\n+    async def pretrade():\n"
    r = plan(["core/ideas/pretrade_router.py"], diff=added)
    assert r["always"]["routes"] == 2 and "tests/ops/test_one_name.py" in r["pytest"]["."]
    removed = "--- a/core/ideas/x.py\n-@app.post('/api/ideas/old')\n"
    assert plan(["core/ideas/pretrade_router.py"], diff=removed)["always"]["routes"] == 2
    body_only = "+    return {\"ok\": True}   # router.get is named in a comment only\n"
    quiet = plan(["core/ideas/pretrade_router.py"], diff=body_only)
    assert quiet["always"]["routes"] == 0 and "." not in quiet["pytest"]


def test_the_real_route_tests_are_on_the_list_and_a_bad_kind_is_refused():
    lists = hp.read_always((ROOT / "tests" / "impact-always.txt").read_text(encoding="utf-8"))
    assert lists["routes"] == ["tests/ops/test_t2508_front_door_privacy.py", "tests/ops/test_t2681_one_service_name.py"]
    assert all((ROOT / p).is_file() for p in lists["routes"])
    try:
        hp.read_always("route tests/ops/test_x.py\n")
    except ValueError as exc:
        assert "safety|integrity|collector|routes" in str(exc)
    else:
        raise AssertionError("an unknown kind was accepted")
