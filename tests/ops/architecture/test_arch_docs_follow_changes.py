"""T-2104 (29 Oct 2026): a branch that changes the stack's shape (compose.yaml, services.json, data-volumes.json,
owners.yaml or a store schema under mia/) without touching docs/ARCHITECTURE.md or a generated architecture doc fails
the architecture lane with a plain message naming what to update. Diff = merge base with main; the only skip is a
'[arch-docs: no change] <reason>' line on every commit that touches the file.

The lane runs on a git archive (no history), so the dev gate writes the branch record from the real repository
(scripts/arch_docs_check.py record) and names it in MM_ARCH_DIFF; test_this_branch checks that record."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess

import pytest

from .index import ROOT

_spec = importlib.util.spec_from_file_location("arch_docs_check", ROOT / "scripts" / "arch_docs_check.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

COMPOSE = "deploy/docker/compose.yaml"


def _commit(files, message="change"):
    return {"message": message, "files": list(files)}


@pytest.mark.parametrize("path", sorted(check.TRIGGERS))
def test_a_trigger_file_without_the_architecture_doc_fails_naming_what_to_update(path):
    found = check.problems([path, "mia/web/app/page.jsx"], [], [_commit([path])])
    assert len(found) == 1
    assert path in found[0] and "docs/ARCHITECTURE.md" in found[0] and check.TRIGGERS[path] in found[0]
    assert "[arch-docs: no change] <reason>" in found[0]


@pytest.mark.parametrize("doc", ["docs/ARCHITECTURE.md", "docs/architecture/diagrams/services.svg",
                                 "mia/web/public/architecture/current/architecture.json"])
def test_touching_the_architecture_doc_or_a_generated_one_passes(doc):
    assert check.problems([COMPOSE, doc], [], [_commit([COMPOSE]), _commit([doc])]) == []


def test_other_changes_pass():
    assert check.problems(["mia/orchestrator/api.py", "docs/PROCESS.md"], [], [_commit(["mia/orchestrator/api.py"])]) == []


def test_store_schema_lines_are_found_in_store_code_only():
    diff = "\n".join([
        "diff --git a/mia/trade_tracker/migrations.py b/mia/trade_tracker/migrations.py",
        "--- a/mia/trade_tracker/migrations.py", "+++ b/mia/trade_tracker/migrations.py", "@@ -10,0 +11 @@",
        '+    "CREATE INDEX IF NOT EXISTS idx_legs_first_seen ON legs(first_seen)",',
        "diff --git a/mia/orchestrator/old_store.py b/mia/orchestrator/old_store.py",
        "--- a/mia/orchestrator/old_store.py", "+++ /dev/null", "@@ -1,2 +0,0 @@",
        "-SQL = 'create table if not exists old (id integer)'",
        "diff --git a/mia/orchestrator/tests/test_store.py b/mia/orchestrator/tests/test_store.py",
        "--- a/mia/orchestrator/tests/test_store.py", "+++ b/mia/orchestrator/tests/test_store.py", "@@ -1 +1 @@",
        "+    db.execute('CREATE TABLE t (x)')",
        "diff --git a/mia/web/lib/util.test.js b/mia/web/lib/util.test.js",
        "--- a/mia/web/lib/util.test.js", "+++ b/mia/web/lib/util.test.js", "@@ -1 +1 @@", "+// CREATE TABLE in a test",
        "diff --git a/mia/orchestrator/query.py b/mia/orchestrator/query.py",
        "--- a/mia/orchestrator/query.py", "+++ b/mia/orchestrator/query.py", "@@ -3 +3 @@",
        "--- SELECT * FROM t   (a removed SQL comment line, not a file header)",
        "+SELECT x FROM t",
    ])
    assert check.schema_files(diff) == ["mia/orchestrator/old_store.py", "mia/trade_tracker/migrations.py"]


def test_a_schema_change_without_the_doc_fails():
    found = check.problems(["mia/trade_tracker/migrations.py"], ["mia/trade_tracker/migrations.py"],
                           [_commit(["mia/trade_tracker/migrations.py"])])
    assert len(found) == 1 and "store schema" in found[0] and check.SCHEMA_HINT in found[0]


def test_the_skip_needs_a_reason_on_every_commit_that_touches_the_file():
    ok = "Bump the web image's memory limit\n\n[arch-docs: no change] limit value only, no new service or store\n"
    assert check.problems([COMPOSE], [], [_commit([COMPOSE], ok)]) == []
    no_reason = "Bump\n\n[arch-docs: no change]\n"
    assert len(check.problems([COMPOSE], [], [_commit([COMPOSE], no_reason)])) == 1
    short = "Bump\n\n[arch-docs: no change] tiny\n"
    assert len(check.problems([COMPOSE], [], [_commit([COMPOSE], short)])) == 1
    # one skipped commit does not cover a second, unskipped commit to the same file
    assert len(check.problems([COMPOSE], [], [_commit([COMPOSE], ok), _commit([COMPOSE], "add a service")])) == 1
    # a skip on another file's commit does not cover this one
    found = check.problems([COMPOSE, "deploy/docker/services.json"], [],
                           [_commit([COMPOSE], ok), _commit(["deploy/docker/services.json"], "new service")])
    assert len(found) == 1 and "services.json" in found[0]


@pytest.mark.usefixtures("git_sandbox")
@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_record_reads_the_branch_since_the_merge_base_with_main(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)

    def write(rel, text):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")

    git("init", "-q", "-b", "main")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "user.name", "Fixture")
    write(COMPOSE, "services: {}\n")
    write("docs/ARCHITECTURE.md", "# A\n")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "develop")
    write(COMPOSE, "services: {web: {}}\n")
    write("mia/orchestrator/store.py", "SQL = 'CREATE INDEX i ON t(x)'\n")
    git("add", "-A")
    git("commit", "-q", "-m", "add web and an index")
    rec = check.record(repo)
    assert rec["main"] == "main" and rec["changed"] == [COMPOSE, "mia/orchestrator/store.py"]
    assert rec["schema_files"] == ["mia/orchestrator/store.py"]
    assert [c["files"] for c in rec["commits"]] == [[COMPOSE, "mia/orchestrator/store.py"]]
    assert len(check.check_record(rec)) == 2
    write("docs/ARCHITECTURE.md", "# A\n\nweb added\n")
    git("commit", "-q", "-am", "docs: web")
    assert check.check_record(check.record(repo)) == []
    out = tmp_path / "rec.json"
    assert check.main(["record", "--repo", str(repo), "--out", str(out)]) == 0
    assert check.main(["check", "--record", str(out)]) == 0


def test_the_dev_gate_hands_the_branch_record_to_the_lane():
    gate = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
    assert "scripts/arch_docs_check.py\" record" in gate
    lane = [l for l in gate.splitlines() if l.startswith("if ") and 'scripts/guards.sh"' in l]
    assert len(lane) == 1 and 'MM_ARCH_DIFF="$arch_rec"' in lane[0], lane


def test_this_branch():
    """The real check: the record the dev gate wrote for this push (MM_ARCH_DIFF). Run by hand:
    python scripts/arch_docs_check.py check --repo ."""
    path = os.environ.get("MM_ARCH_DIFF")
    if not path:
        pytest.skip("no branch record (MM_ARCH_DIFF): the dev gate supplies it; by hand: "
                    "python scripts/arch_docs_check.py check --repo .")
    rec = json.loads(open(path, encoding="utf-8").read())
    found = check.check_record(rec)
    assert not found, "\n".join(found)
