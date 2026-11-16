"""T-1705 (architect rec 2: gate e1807335 failed on a hand-edited ui-tokens.css): one regeneration entry point
(scripts/regen.py --all | --check | --staged) and a pre-commit hook that regenerates the outputs of staged generator
sources (or of a staged hand-edited output), stages them and says so.

Old behaviour: nothing ran at commit time, so a hand edit of core/orchestrator/dashboard/ui-tokens.css was committed as
it was and only the release gate (test_ui_tokens.py) found it. The hook cases below commit in a throwaway repository
(sandboxed git environment, scripts/git_env.py) and fail without .githooks/pre-commit."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from git_env import sandbox_git_env  # noqa: E402

import pytest  # noqa: E402

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment

_spec = importlib.util.spec_from_file_location("regen", ROOT / "scripts" / "regen.py")
regen = importlib.util.module_from_spec(_spec)
sys.modules["regen"] = regen   # its dataclass looks the module up by name
_spec.loader.exec_module(regen)

WEB_CSS = "core/web/app/ui-tokens.css"


def _names(hits):
    """The generators a staged path triggers (T-2589: current_state is also checked on every commit; see below)."""
    return sorted(g.name for g, why in hits if why != [regen.EVERY_COMMIT])


def test_every_generator_is_known_with_sources_and_outputs():
    gens = {g.name: g for g in regen.generators(ROOT)}
    assert set(gens) == {"ui_tokens", "owners_table", "batches_table", "architecture", "board", "current_state"}
    assert gens["current_state"].outputs == ["docs/CURRENT_STATE.md"] and gens["current_state"].always   # T-2589
    assert "docs/board.json" in gens["current_state"].sources
    assert [g.name for g in regen.generators(ROOT)][-2:] == ["board", "current_state"]   # it reads the fresh BOARD.md
    assert gens["batches_table"].outputs == ["docs/BATCHES_AND_CALENDAR.md"]   # T-1538
    assert {WEB_CSS, "core/web/lib/ui-layout.js"} <= set(gens["ui_tokens"].outputs)
    assert "core/config/ui/" in gens["ui_tokens"].sources
    assert gens["owners_table"].outputs == ["docs/ARCHITECTURE.md"]
    assert "docs/BOARD.md" in gens["board"].outputs


def test_staged_paths_pick_their_generators():
    gens = regen.generators(ROOT)
    assert _names(regen.triggered(["core/config/ui/tokens.json"], gens)) == ["ui_tokens"]
    assert _names(regen.triggered([WEB_CSS], gens)) == ["ui_tokens"]          # a hand edit of an output
    assert _names(regen.triggered(["docs/architecture/owners.yaml"], gens)) == ["architecture", "owners_table"]
    assert _names(regen.triggered(["docs/architecture/diagrams/services.svg"], gens)) == ["architecture"]
    assert _names(regen.triggered(["docs/board.json", "docs/BOARD.md"], gens)) == ["board", "current_state"]   # T-2589
    assert "batches_table" in _names(regen.triggered(["core/config/batches.yaml"], gens))
    # T-2589: an unrelated commit triggers only the every-commit status block (its live part is outside git)
    assert [(g.name, why) for g, why in regen.triggered(["core/ideas/api.py", "README.md"], gens)] == [
        ("current_state", [regen.EVERY_COMMIT])]
    assert regen.triggered([], gens) == []


def test_check_passes_on_the_committed_tree():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "regen.py"), "--check"], cwd=ROOT, capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "every generated file is up to date" in r.stdout


# --- the pre-commit hook in a throwaway repository ------------------------------------------------------------------
FILES = ["scripts/regen.py", "scripts/git_env.py", "scripts/ui_tokens.py", ".githooks/pre-commit",
         "core/config/ui/tokens.json", "core/config/ui/layout.json", "core/config/ui/perf-budget.json",
         WEB_CSS, "core/web/lib/ui-layout.js",
         # T-3660: the index list (ui_tokens reads kite_names.py and instruments.yaml, writes core/web/lib/index-list.js)
         "core/shared/contracts/kite_names.py", "core/config/instruments.yaml", "core/web/lib/index-list.js"]


def _repo(tmp_path):
    repo = tmp_path / "repo"
    for rel in FILES:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, repo / rel)
    (repo / ".githooks" / "pre-commit").chmod(0o755)
    env = sandbox_git_env(tmp_path / "home")

    def git(*args, check=True):
        r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                           capture_output=True, text=True, env=env, timeout=300)
        assert not check or r.returncode == 0, r.stdout + r.stderr
        return r
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "fixture")   # the fixture's own first commit, before the hook is installed
    git("config", "core.hooksPath", ".githooks")
    return repo, git


def test_hook_replaces_a_hand_edited_output_and_says_so(tmp_path):
    repo, git = _repo(tmp_path)
    clean = (repo / WEB_CSS).read_text(encoding="utf-8")
    (repo / WEB_CSS).write_text(clean.replace("--gap:", "--gap: 99px; --was-gap:", 1), encoding="utf-8")
    git("add", WEB_CSS)
    r = git("commit", "-m", "hand edit")
    assert f"regen: ui_tokens: {WEB_CSS} staged -> regenerated and staged {WEB_CSS}" in r.stdout + r.stderr, r.stdout + r.stderr
    committed = git("show", f"HEAD:{WEB_CSS}").stdout
    assert committed == clean          # the generator's rendering, not the hand edit


def test_hook_regenerates_outputs_of_a_staged_source(tmp_path):
    repo, git = _repo(tmp_path)
    layout_path = repo / "core/config/ui/layout.json"
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    layout["gap"] = int(layout["gap"]) + 3
    layout_path.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    git("add", "core/config/ui/layout.json")
    r = git("commit", "-m", "wider gap")
    assert "regen: ui_tokens: core/config/ui/layout.json staged -> regenerated and staged" in r.stdout + r.stderr, r.stdout + r.stderr
    changed = set(git("show", "--name-only", "--format=", "HEAD").stdout.split())
    assert {"core/config/ui/layout.json", WEB_CSS, "core/web/lib/ui-layout.js"} <= changed
    assert _has_gap(git("show", f"HEAD:{WEB_CSS}").stdout, layout["gap"])


def test_hook_is_silent_for_unrelated_commits(tmp_path):
    repo, git = _repo(tmp_path)
    (repo / "notes.txt").write_text("x\n", encoding="utf-8")
    git("add", "notes.txt")
    r = git("commit", "-m", "notes")
    assert "regen:" not in r.stdout + r.stderr
    assert set(git("show", "--name-only", "--format=", "HEAD").stdout.split()) == {"notes.txt"}


# --- T-1734: the hook regenerates from the STAGED files, never from the working tree ----------------------------------
def _has_gap(css, gap):
    """T-2157: --gap is fluid (clamp(phone end, ..., layout gap)); its desktop end is the layout value."""
    return re.search(rf"--gap: clamp\([^;]*, {gap}px\);", css) is not None


def _gap_edit(repo, delta):
    path = repo / "core/config/ui/layout.json"
    layout = json.loads(path.read_text(encoding="utf-8"))
    layout["gap"] = int(layout["gap"]) + delta
    path.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    return layout["gap"]


def test_hook_renders_the_staged_source_not_an_unstaged_edit_of_it(tmp_path):
    """Old behaviour: the generator read the working tree, so the unstaged gap (+10) was committed in ui-tokens.css
    while the committed layout.json said +3."""
    repo, git = _repo(tmp_path)
    tree_css = (repo / WEB_CSS).read_text(encoding="utf-8")
    staged_gap = _gap_edit(repo, 3)
    git("add", "core/config/ui/layout.json")
    unstaged_gap = _gap_edit(repo, 7)            # a further edit, not staged
    r = git("commit", "-m", "wider gap")
    out = r.stdout + r.stderr
    assert "regen: ui_tokens: core/config/ui/layout.json staged -> regenerated and staged" in out, out
    assert "unstaged edits to its sources or outputs stay in the working tree" in out, out
    committed_css = git("show", f"HEAD:{WEB_CSS}").stdout
    assert _has_gap(committed_css, staged_gap) and not _has_gap(committed_css, unstaged_gap)
    assert json.loads(git("show", "HEAD:core/config/ui/layout.json").stdout)["gap"] == staged_gap
    assert json.loads((repo / "core/config/ui/layout.json").read_text(encoding="utf-8"))["gap"] == unstaged_gap
    assert (repo / WEB_CSS).read_text(encoding="utf-8") == tree_css   # the user's working tree is left alone
    assert git("diff", "--cached", "--name-only").stdout == ""        # nothing left half-staged


def test_hook_with_a_clean_tree_leaves_the_working_copy_equal_to_the_commit(tmp_path):
    repo, git = _repo(tmp_path)
    _gap_edit(repo, 3)
    git("add", "core/config/ui/layout.json")
    git("commit", "-m", "wider gap")
    assert git("status", "--porcelain", "--untracked-files=no").stdout == ""


def test_hook_stages_into_the_index_git_commit_a_hands_it(tmp_path):
    """`git commit -a` gives the hook a temporary index (GIT_INDEX_FILE); old behaviour dropped it and `git add` hit
    the locked default index, so the commit was blocked."""
    repo, git = _repo(tmp_path)
    gap = _gap_edit(repo, 3)
    r = git("commit", "-a", "-m", "wider gap")
    assert "regen: ui_tokens:" in r.stdout + r.stderr, r.stdout + r.stderr
    assert _has_gap(git("show", f"HEAD:{WEB_CSS}").stdout, gap)
    assert git("status", "--porcelain", "--untracked-files=no").stdout == ""


def test_hook_refuses_a_staged_merge_conflict_marker(tmp_path):
    """T-2531 (31 Oct): merge 4fbbf79bb committed conflict markers after a failed write; the hook now refuses them.
    The markers are built here, so this file never holds a marker line itself."""
    repo, git = _repo(tmp_path)
    ours, theirs, mid = "<" * 7 + " HEAD", ">" * 7 + " branch", "=" * 7
    (repo / "notes.txt").write_text("\n".join(["a", ours, "mine", mid, "theirs", theirs, ""]), encoding="utf-8")
    git("add", "notes.txt")
    r = git("commit", "-m", "half-resolved merge", check=False)
    assert r.returncode != 0 and "merge conflict markers in: notes.txt" in r.stdout + r.stderr, r.stdout + r.stderr
    (repo / "notes.txt").write_text("\n".join(["a", "mine", mid, "a lone line of equals signs is fine", ""]), encoding="utf-8")
    git("add", "notes.txt")
    git("commit", "-m", "resolved")
