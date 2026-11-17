"""The change-impact gate's selection basics (scripts/hotfix_plan.py impact helpers) and the full gate's scheduling.

Kept from the retired market-hours hotfix lane's tests (T-1253, retired by T-3802 on 17 Nov 2026: every deploy carries
the change-impact gate): the web selection through the import graph, the node tests a change deleted, the shard plan
that keeps every file, and the full gate's speed-ups that change only order and slots, never the tests."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan", ROOT / "scripts/hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)
GATE = (ROOT / "scripts/release-gate.sh").read_text(encoding="utf-8")


# ---------------------------------------------------------------- web selection
WEB = {
    "app/layout.jsx": "import Shell from '@/components/Shell';\n",
    "app/trades/page.jsx": "import TradesTable from '../../components/trades/TradesTable';\n",
    "app/news/page.jsx": "import NewsList from '@/components/NewsList';\n",
    "components/trades/TradesTable.jsx": "import {fmt} from '@/lib/format';\n",
    "components/NewsList.jsx": "export default function NewsList() {}\n",
    "components/Shell.jsx": "export default function Shell() {}\n",
    "components/Orphan.jsx": "export default function Orphan() {}\n",
    "lib/format.js": "export const fmt = 1;\n",
    "tests/format.test.js": "import {fmt} from '../lib/format.js';\n",
}


def test_web_unit_tests_are_reached_through_imports_and_no_playwright_spec_is_selected():
    vit, unc = hp.select_web(["core/web/lib/format.js"], WEB)
    assert unc == [] and vit == ["tests/format.test.js"]
    assert hp.select_web(["core/web/tests/e2e/news.spec.ts"], WEB) == ([], [])   # T-2123: specs run nightly only


def test_a_web_file_no_module_imports_runs_the_unit_tests_that_name_it_and_a_deleted_one_runs_nothing():
    # 17 Nov gate 7c2883c2: core/web/server.mjs and the generated architecture.json forced every vitest file
    web = {**WEB, "server.mjs": "createServer()\n", "public/architecture/current/architecture.json": "{}\n",
           "tests/server.test.js": "const src = read('server.mjs');\n",
           "tests/arch.test.jsx": "fetch('/architecture/current/architecture.json')\n"}
    assert hp.select_web(["core/web/server.mjs"], web) == (["tests/server.test.js"], [])
    assert hp.select_web(["core/web/public/architecture/current/architecture.json"], web) == (["tests/arch.test.jsx"], [])
    assert hp.select_web(["core/web/components/Gone.jsx"], web) == ([], [])     # deleted by the change
    assert hp.select_web(["core/web/components/Orphan.jsx"], web)[1] == ["core/web/components/Orphan.jsx"]


def test_a_file_the_change_deleted_never_forces_a_whole_suite():
    # 17 Nov gate 7c2883c2: "no test reaches tests/ops/test_t1253_hotfix_lane.py" (deleted) ran all of tests/ops
    files = {"tests/ops/test_a.py": "def test_a():\n    pass\n", "tests/impact-always.txt": "",
             "core/ideas/__init__.py": "", "core/ideas/tests/test_x.py": "def test_x():\n    pass\n"}
    read = lambda f: files.get(f, "")   # noqa: E731
    listdir = lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf))   # noqa: E731
    plan = hp.impact(["tests/ops/test_t1253_hotfix_lane.py", "scripts/hotfix-check.sh"], read, listdir)
    assert plan["full"] == [] and plan["pytest"] == {}
    # but a deleted module still imported (by a test, or by a source a test reaches) runs those tests: they break
    files.update({"core/ideas/user.py": "from ideas import gone\n",
                  "core/ideas/tests/test_user.py": "import ideas.user\n\ndef test_u():\n    pass\n",
                  "core/ideas/tests/test_direct.py": "from ideas.gone import f\n\ndef test_d():\n    pass\n"})
    plan = hp.impact(["core/ideas/gone.py"], read, listdir)
    assert plan["full"] == []
    ran = sorted(t for ts in plan["pytest"].values() for t in ts)
    assert ran == ["ideas/tests/test_direct.py", "ideas/tests/test_user.py"]


# ---------------------------------------------------------------- the faster full gate
def test_gate_speedups_change_only_order_and_slots():
    # one archive of the commit, extracted once (owner 24 Oct 2026: web/ is a hard-link copy of src/)
    assert GATE.count('archive "$COMMIT"') == 1 and 'archive "$COMMIT" | tar -x -C "$WORK"' in GATE
    assert 'cp -al "$WORK/." "$WEB/"' in GATE
    # timing files: still one process per file; only the start order (longest first) and the lanes changed
    assert '-m pytest "$f" "$@") >"$log.one.$k" 2>&1' in GATE
    assert '[ "$GATE_MARKET_HOURS" = 1 ] && par=1' in GATE
    assert 'if [ "$GATE_MARKET_HOURS" = 1 ] || [ "${GATE_TIMING_LANES:-2}" = 1 ]; then timing_lane' in GATE

# (the gate's content-keyed Docker build reuse is gone with the build itself, owner 24 Oct 2026:
#  tests/ops/test_t979_gate_docker_images.py covers the COPY-source check that replaced it)


def test_t1253_shard_parts_are_balanced_and_keep_every_file(tmp_path):
    """Old: every 2nd file per part (73bb0a41: parts of 140 s and 184 s). New: longest first on the lightest part."""
    import json
    import subprocess
    import sys
    files = [f"ideas/tests/t{i}.py" for i in range(8)]
    (tmp_path / "list.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    (tmp_path / "w.json").write_text(json.dumps({"files": {files[0]: 50, files[2]: 40, files[4]: 30}}), encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "gate_shards.py"), "plan", "--files", str(tmp_path / "list.txt"),
                    "--shards", "2", "--out-prefix", str(tmp_path / "p"), "--weights", str(tmp_path / "w.json")], check=True)
    parts = [(tmp_path / f"p.{k}").read_text(encoding="utf-8").split() for k in (1, 2)]
    assert sorted(parts[0] + parts[1]) == sorted(files) and not (tmp_path / "p.expected").exists()
    assert files[0] in parts[0] and files[2] in parts[1] and files[4] in parts[1]   # 50 | 40 + 30, not 50+40+30 | ~1


def test_a_node_test_the_change_deleted_is_not_selected():
    # 29 Oct night gate: T-1935 deleted core/tests/test_desk_review_closed_tracker.js and the gate tried to run it
    present = {"core/tests/test_t389_review.js": "require('../web/lib/desk-logic/desk-review.js')"}
    chosen, _ = hp.select_node(["core/tests/test_desk_review_closed_tracker.js", "core/tests/test_t389_review.js"], present)
    assert chosen == ["core/tests/test_t389_review.js"]
