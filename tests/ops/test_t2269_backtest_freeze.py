"""T-2269: a change to a backtest fingerprint file is refused inside the change freeze, noted off-market.

29 Oct 2026: in-session hotfixes changed files in the backtest fingerprint (gate_store.py IMPLEMENTATION_FILES), so the
night's backtest cells no longer matched the running code and every Desk verdict (112/112) was a version mismatch until
the next night's rebuild. The hotfix lane (scripts/hotfix-check.sh -> scripts/hotfix_plan.py plan) and `mm deploy`
(scripts/mm.ps1 -> hotfix_plan.py backtest) now ask the one rule: the diff since the last good deploy against the
commit's own gate_store.py lists, refused when the freeze holds (fail closed), a rebuild note otherwise."""
from __future__ import annotations

import ast
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan_t2269", ROOT / "scripts/hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)
STORE = (ROOT / hp.GATE_STORE).read_text(encoding="utf-8")
CHECK = (ROOT / "scripts/hotfix-check.sh").read_text(encoding="utf-8")
MM = (ROOT / "scripts/mm.ps1").read_text(encoding="utf-8-sig")
LIFECYCLE = "mia/orchestrator/ideas/lifecycle.py"
FILES = {
    hp.GATE_STORE: STORE,
    "mia/orchestrator/tests/test_lifecycle.py": "from orchestrator.ideas import lifecycle\n",
}
ls = lambda pre, suf: sorted(f for f in FILES if f.startswith(pre) and f.endswith(suf))   # noqa: E731


def _store_tuple(name: str) -> tuple:
    node = next(n for n in ast.parse(STORE).body
                if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == name for t in n.targets))
    return ast.literal_eval(node.value)


def test_the_fingerprint_list_is_gate_stores_own():
    inputs = hp.backtest_inputs(lambda p: STORE if p == hp.GATE_STORE else "")
    assert inputs == ({f"mia/{n}" for n in _store_tuple("IMPLEMENTATION_FILES")}
                      | {f"mia/config/{n}" for n in _store_tuple("VERSIONED_CONFIG")})
    assert "mia/config/ideas.yaml" in inputs and LIFECYCLE in inputs


def test_in_the_freeze_a_fingerprint_hotfix_is_refused_naming_the_files():
    res = hp.plan("decisions", [LIFECYCLE], lambda p: FILES.get(p, ""), ls, "", held=True)
    assert len(res["refused"]) == 1
    why = res["refused"][0]
    assert LIFECYCLE in why and "every backtest result stale" in why and "night rebuild" in why


def test_the_plan_holds_by_default_fail_closed():
    assert "refused" in hp.plan("decisions", [LIFECYCLE], lambda p: FILES.get(p, ""), ls, "")


def test_off_market_it_is_a_note_naming_the_rebuild():
    refused, notes = hp.backtest_check([LIFECYCLE, "docs/x.md"], lambda p: FILES.get(p, ""), held=False)
    assert refused == [] and len(notes) == 1
    assert LIFECYCLE in notes[0] and "stale_check --rebuild" in notes[0] and "backtest_stale_rebuild" in notes[0]


def test_a_change_outside_the_fingerprint_is_neither_refused_nor_noted():
    assert hp.backtest_check(["mia/orchestrator/ideas/policy.py"], lambda p: FILES.get(p, ""), held=True) == ([], [])


def test_the_hotfix_check_passes_off_market_only_when_the_freeze_guard_says_not_held():
    guard = next(ln for ln in CHECK.splitlines() if "market_hours_guard.py\" --held" in ln)
    assert '[ "$?" = 1 ] && OFF=(--off-market)' in guard
    assert '"${OFF[@]}"' in next(ln for ln in CHECK.splitlines() if '--diff "$WORK/diff.txt"' in ln)


def test_mm_deploy_asks_the_same_rule_before_it_deploys_and_copies_no_list():
    body = MM[MM.index("    'deploy' {"):MM.index("    'rollback' {")]
    i = body.index("BacktestFingerprint $full")
    assert body.index("refused: full deploys wait until") < i
    assert i < body.index("DeployWithSmoke $pos[0]")
    fn = MM[MM.index("function BacktestFingerprint"):MM.index("function DeployCollector")]
    assert "'backtest'" in fn and "$lastGood" in fn and "--off-market" in fn and "(MarketHours)" in fn
    assert not re.search(r"lifecycle\.py|IMPLEMENTATION_FILES", MM)


def test_no_override_option_exists():
    for args in (["plan", "--help"], ["backtest", "--help"]):
        out = subprocess.run([sys.executable, str(ROOT / "scripts/hotfix_plan.py"), *args], capture_output=True, text=True)
        assert "override" not in out.stdout.lower() and "--force" not in out.stdout


@pytest.mark.usefixtures("git_sandbox")
def test_the_deploy_subcommand_reads_the_commit_diff_and_its_own_gate_store(tmp_path):
    repo = tmp_path / "r"
    (repo / "mia/replay_lab/backtest").mkdir(parents=True)
    (repo / "mia/orchestrator/ideas").mkdir(parents=True)
    (repo / hp.GATE_STORE).write_text(STORE, encoding="utf-8")
    (repo / LIFECYCLE).write_text("x = 1\n", encoding="utf-8")
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)  # noqa: E731
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    (repo / LIFECYCLE).write_text("x = 2\n", encoding="utf-8")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "change")
    run = lambda *extra: subprocess.run([sys.executable, str(ROOT / "scripts/hotfix_plan.py"), "backtest", "--repo",  # noqa: E731
                                         str(repo), "--base", "HEAD~1", "--sha", "HEAD", *extra],
                                        capture_output=True, text=True)
    held = run()
    assert held.returncode == 3 and held.stdout.startswith("REFUSED\t") and LIFECYCLE in held.stdout
    off = run("--off-market")
    assert off.returncode == 0 and off.stdout.startswith("NOTE\t") and "stale_check --rebuild" in off.stdout
    same = subprocess.run([sys.executable, str(ROOT / "scripts/hotfix_plan.py"), "backtest", "--repo", str(repo),
                           "--base", "HEAD", "--sha", "HEAD"], capture_output=True, text=True)
    assert same.returncode == 0 and "no backtest fingerprint file changed" in same.stdout
