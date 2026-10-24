"""T-883: the desk v2 browser test (tests/e2e/desk-v2-ui.cjs, ~210 s alone and the release gate's critical path) was split
into the parts desk-v2-a/b/c-ui.cjs, which the gate runs in parallel. The cases themselves live once, verbatim, in
desk-v2-cases.cjs. These tests pin that the split skipped nothing: every case of the pre-split script is still registered,
in its old order, and every registered case runs in exactly one part; the parts hold no assertions of their own and the
old single script is gone (no case runs twice); the gate starts the parts first and weights them."""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "tests/e2e"
GATE = (ROOT / "scripts/release-gate.sh").read_text(encoding="utf-8")

# The top-level cases of tests/e2e/desk-v2-ui.cjs at ae2295c7 (before the split), in run order: one per [ok] line (the
# viewport loop and the closing-auction / after-close strip loop gave one per iteration).
PRE_SPLIT = ["switch", "framed", "T-546", "T-611", "T-612", "T-652", "T-527", "T-531", "T-602", "T-585",
             "T-826", "T-856", "T-863", "1366x768", "1920x1080", "390x844", "strip 15:25 LIVE", "strip 16:30 CLOSED",
             "T-586", "throwaway Orchestrator"]
# T-1348 (owner 22 Oct ~15:00: "remove unwanted filters"; Watchlist and Ended date tabs removed): cases retired WITH the
# feature they tested, never to make the gate pass: T-603 (desk tabs, stage strip, tier filter), T-525 (Watchlist cards and
# their modal), T-1054 (the Ended date picker; earlier days are in Review > Results by day). The new Desk is covered by
# tests/e2e/desk-left-column-ui.cjs. A retired name may never come back silently.
RETIRED_BY_T1348 = ["T-603", "T-525", "T-1054"]
# assert.<method>( calls: 417 in desk-v2-ui.cjs at ae2295c7; T-1348 removed the three cases above (370 remain on 22 Oct)
# T-1401 (owner 23 Oct: the Desk lives only inside the web shell): the stand-alone strip / alert bar assertions and the
# T-1026 case were retired with that mode (their facts are the shell's Market panel and Alert box); 357 remain
# Audit 23 Oct (floor was 357 but the file counted 356: one more assertion had been lost than stated). 14 assertions net left
# with T-1401, all of the retired stand-alone mode: T-1026 (3, the strip's NIFTY / BANKNIFTY quotes), the strip / budget-pill
# widths and title (6), the CRITICAL banner texts, the stop siren and the "three URGENT banners above the case" pair (6, the
# shell's Alert box owns banners and sound), the sound-control fit / placement (4), the collapsed context line height. Each
# was replaced by a behaviour check where the Desk still has the behaviour. The one with a live Desk equivalent that had
# been dropped, T-622 "controls never overlap or overflow", is restored on the tools line (358 now).
PRE_SPLIT_ASSERTS = 358
# The cases registered since the split, in run order, each added deliberately (a new case is listed here when it is
# registered, so a case that silently disappears fails too): T-883 the late-stylesheet boot, T-937 the phone boot CLS,
# T-966 the Desk time-to-filled with live-like latencies, T-934 the Desk wording facts, T-833 the review link to the ledger,
# and T-590 immediate feedback for safe actions.
# T-1401 retired T-1026 (the stand-alone strip's NIFTY / BANKNIFTY quotes; the web shell's Market panel shows the indices).
# T-1648: the 1366 Desk's load CLS (framed and stand-alone) with a late /monitor.
ADDED_SINCE_SPLIT = ["T-883", "T-937", "T-1648", "T-966", "T-934", "T-833", "T-590", "T-976", "T-911", "T-1059", "T-1060", "T-1061"]
PARTS = sorted(E2E.glob("desk-v2-*-ui.cjs"))


def _part_cases(path: Path) -> list[str]:
    m = re.search(r"^const CASES = (\[.*?\]);$", path.read_text(encoding="utf-8"), re.M)
    assert m, f"{path.name}: no one-line CASES list"
    return ast.literal_eval(m.group(1))


def _registered() -> list[str]:
    node = shutil.which("node")
    assert node, "node is needed to list the registered desk v2 cases (fails closed)"
    out = subprocess.run([node, str(E2E / "desk-v2-cases.cjs"), "--list"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_three_parts_named_for_the_gate_glob_and_no_old_script():
    assert [p.name for p in PARTS] == ["desk-v2-a-ui.cjs", "desk-v2-b-ui.cjs", "desk-v2-c-ui.cjs"]
    assert not (E2E / "desk-v2-ui.cjs").exists(), "the pre-split script would run every case a second time"
    assert not (E2E / "desk-v2-cases.cjs").name.endswith("-ui.cjs"), "the case library is not a gate script itself"


def test_every_registered_case_runs_in_exactly_one_part_and_no_pre_split_case_is_lost():
    registered = _registered()
    assert len(registered) == len(set(registered)), "a case name is registered twice"
    assert not set(registered) & set(RETIRED_BY_T1348), "a case retired with its feature (T-1348) is registered again"
    assert [n for n in registered if n in PRE_SPLIT] == PRE_SPLIT, "a pre-split case is missing or out of its old order"
    assert [n for n in registered if n not in PRE_SPLIT] == ADDED_SINCE_SPLIT, "a case added since the split is missing, new or out of order"
    in_parts = [n for p in PARTS for n in _part_cases(p)]
    assert sorted(in_parts) == sorted(registered), {"not in any part": sorted(set(registered) - set(in_parts)),
                                                    "unknown or repeated": sorted(n for n in in_parts if in_parts.count(n) > 1 or n not in registered)}


def test_parts_hold_no_assertions_and_the_cases_keep_every_assertion():
    for p in PARTS:
        code = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("//")]
        assert len(code) == 2 and code[1].startswith("require('./desk-v2-cases.cjs').run("), f"{p.name}: only the case list and the run call"
        assert "assert" not in p.read_text(encoding="utf-8")
    cases = (E2E / "desk-v2-cases.cjs").read_text(encoding="utf-8")
    assert len(re.findall(r"\bassert\.[a-zA-Z]+\(", cases)) >= PRE_SPLIT_ASSERTS
    # the run checks that every case of a part exists and none repeats, and ends with the page-error / external checks
    assert "`${part}: unknown or repeated case names`" in cases
    assert "assert.deepEqual(errors, [], 'page errors: ' + errors.join('\\n'));" in cases
    assert "assert.deepEqual(external, [], 'no external requests');" in cases


def test_the_gate_starts_the_parts_first_and_weights_the_cpu_budget_parts():
    assert 'for f in "$WORK"/tests/e2e/desk-v2-*-ui.cjs "$WORK"/tests/e2e/*-ui.cjs; do' in GATE
    first = re.search(r"^FIRST=\((.*?)\)$", GATE, re.S | re.M).group(1).split()
    assert first[1:4] == ["ui-desk-v2-a-ui", "ui-desk-v2-b-ui", "ui-desk-v2-c-ui"]
    assert 'for _p in a b; do [ -n "${JS[ui-desk-v2-$_p-ui]:-}" ] && JW[ui-desk-v2-$_p-ui]=2; done' in GATE
    assert "ui-desk-v2-ui" not in GATE
    # the render budget sits in parts A and B (the 2-slot ones)
    assert "'1366x768'" in (E2E / "desk-v2-a-ui.cjs").read_text(encoding="utf-8")
    assert "'1920x1080'" in (E2E / "desk-v2-b-ui.cjs").read_text(encoding="utf-8")
