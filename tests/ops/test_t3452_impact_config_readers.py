"""T-3452: the change-impact gate missed core/ideas/tests/test_t413_kite_limiter_shared.py when
core/config/kite_limits.yaml changed (the test imports kite_limiter, the one reader of the file, but never names it).
A changed data file now also selects the tests that import a source module naming it (one hop: a widely imported
reader would otherwise pull in most of the suite)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan_t3452", ROOT / "scripts" / "hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
sys.modules["hotfix_plan_t3452"] = hp
_spec.loader.exec_module(hp)

TREE = {
    "core/config/kite_limits.yaml": "quote: {limit: 1, target: 0.8}\n",
    "core/kite_limiter.py": 'LIMITS_FILE = Path(__file__).parent / "config" / "kite_limits.yaml"\n',
    "core/ideas/__init__.py": "",
    "core/ideas/feed.py": "import kite_limiter\n",
    "core/ideas/tests/test_t413_kite_limiter_shared.py": "import kite_limiter\n",
    "core/ideas/tests/test_feed.py": "from ideas import feed\n",
    "core/ideas/tests/test_names_yaml.py": "open('core/config/kite_limits.yaml')\n",
    "core/ideas/tests/test_unrelated.py": "def test_x(): pass\n",
    "tests/impact-always.txt": "",
}


def _impact(changed):
    def read(p):
        return TREE.get(p, "")

    def listdir(prefix, suffixes):
        return sorted(f for f in TREE if f.startswith(prefix) and PurePosixPath(f).suffix in suffixes)
    return hp.impact(changed, read, listdir, "", ())


def test_a_config_change_selects_the_tests_of_its_reader_module():
    picked = _impact(["core/config/kite_limits.yaml"])["pytest"]["core"]
    assert "ideas/tests/test_t413_kite_limiter_shared.py" in picked   # imports the reader directly
    assert "ideas/tests/test_feed.py" not in picked                   # only through ideas.feed: one hop only
    assert "ideas/tests/test_names_yaml.py" in picked                 # names the file (as before)
    assert "ideas/tests/test_unrelated.py" not in picked


def test_the_reader_module_change_still_selects_its_importers():
    picked = _impact(["core/kite_limiter.py"])["pytest"]["core"]
    assert {"ideas/tests/test_t413_kite_limiter_shared.py", "ideas/tests/test_feed.py"} <= set(picked)
    assert "ideas/tests/test_unrelated.py" not in picked
