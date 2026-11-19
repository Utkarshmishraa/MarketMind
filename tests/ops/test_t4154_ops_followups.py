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


# ── 2. `mm rest-collector` by hand between the morning start and the freeze (08:00-08:15) ────────────────────────────
# The full rest by hand is refused from the morning start of a trading day (T-3899); the collector's own rest was
# still accepted there: it stopped the collector minutes before the session and the watchdog started it again.
rc = _load("rest_cycle_t4154", ROOT / "deploy" / "docker" / "rest_cycle.py")
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST


class HandHost:
    def __init__(self, now):
        self.clock, self.lines, self.commands = now, [], []

    def run(self, argv, timeout=3600):
        self.commands.append([str(a) for a in argv])
        return 0, "done"

    def now(self):
        return self.clock

    def say(self, line):
        self.lines.append(line)


def collector_rest(when, tmp_path):
    from datetime import datetime
    host = HandHost(datetime(2026, 11, 13, *when, tzinfo=IST))          # Friday 13 Nov 2026, a trading day
    freeze = rc.POLICY.freeze_at(host.clock, CONF, schedule=SCHEDULE)["held"]
    code = rc.do_collector_rest(host, "2026-11-12", state_dir=tmp_path / "state", freeze_held=freeze,
                                smoke_dir=tmp_path / "smoke", locker=lambda *a, **k: rc._NoLock(), conf=CONF,
                                schedule=SCHEDULE)
    return code, host


def test_a_collector_rest_by_hand_after_the_morning_start_of_a_trading_day_is_refused(tmp_path):
    for when in ((8, 0), (8, 14)):
        code, host = collector_rest(when, tmp_path)
        assert code == 2 and host.commands == [], when                    # old code: feed-down ran
        assert host.lines == ["refused: 2026-11-13 is a trading day and its morning start (08:00 IST) has passed: the "
                              "collector stays up until 15:45 IST (the watchdog would start it again at once). Its "
                              "rest comes after its after-close work."]


def test_a_collector_rest_before_the_morning_start_and_after_the_close_is_as_before(tmp_path):
    for when in ((7, 59), (16, 30)):
        code, host = collector_rest(when, tmp_path)
        assert code == 0 and host.commands and host.commands[0][-2:] == ["-Action", "feed-down"], when
