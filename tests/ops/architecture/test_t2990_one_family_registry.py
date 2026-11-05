"""T-2990 (6 Nov service audit F7): one family registry check.

A strategy family's rules are spread over several config files (strategies.yaml families: the gate fields and class;
rule_sets.yaml: which values are its rules, hashed into its rule_version; family_basis.yaml: the basis line every Desk
card shows) plus partial family-keyed maps in other files, and the code names families as constants. Nothing tied them
together, so a family could be half-configured: present in one file and silently UNVERSIONED (no rule_sets entry), shown
without a basis (no family_basis entry), or a map key with a typo that no family ever reads.

The rules this guard holds (each extra is a reasoned exception below, never a silent one):
1. every family the system can store an idea under (strategies.yaml families, rule_sets.yaml families, the code's
   family constants, the paper-trial families) has a family_basis.yaml entry, and family_basis names no other family;
2. every strategies.yaml family has a rule_sets.yaml entry; rule_sets.yaml families outside strategies.yaml are exactly
   NOT_GATED (each with its reason);
3. paper-trial families are versioned by their pre-registration file (sha256 pinned in ideas/ideas/paper_trials.py),
   never by rule_sets.yaml;
4. every key / entry of a PARTIAL family map (below) is a known family (or a named pseudo-family): a partial map lists
   a subset on purpose, but a name in it that is no family is a dead or misspelt rule;
5. the strategy_lab research strategies (research_strategies.yaml strategies) are exactly ideas/signal_router.py
   RESEARCH_FAMILIES (their own namespace: recorded on the observed board only, never a Desk card).

Never delete a family from a check to pass: add the missing entry (basis / rule set) or a reasoned exception here.
Old code: no check; the guard reads the live config and fails on a family present in one file only.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import yaml

from .index import ROOT

CONFIG = Path("core/config")
TRIALS_PY = Path("core/ideas/ideas/paper_trials.py")
# code constants that name one idea family: file -> regex with one group
CODE_FAMILIES = {
    Path("core/ideas/signal_router.py"): r'^FAMILY = "([A-Z0-9_]+)"',
    Path("core/ideas/ideas/lifecycle.py"): r'^FOLLOWUP_FAMILY = "([A-Z0-9_]+)"',
}
CODE_FAMILY_SETS = {   # file -> regex of a frozenset literal of families
    Path("core/ideas/ideas/lifecycle.py"): r'^STAGED_FAMILIES = frozenset\(\{([^}]*)\}\)',
    Path("core/ideas/ideas/service.py"): r'^INTRADAY_OPTION_FAMILIES = frozenset\(\{([^}]*)\}\)',
}
RESEARCH_PY = Path("core/ideas/signal_router.py")

# rule_sets.yaml families that are not strategies.yaml families (no class, no backtest gate fields), with the reason
NOT_GATED = {
    "INTRADAY_44EMA_PULLBACK": "the signal engine's family (ideas/signal_router.py FAMILY): gated by signal_engine.yaml "
                               "gateway.mode and risk.yaml, its rules are signal_engine.yaml rules",
    "POSITIONAL_FOLLOWUP": "the follow-up of a stock idea stopped by a flash move (ideas/ideas/lifecycle.py "
                           "FOLLOWUP_FAMILY), switched by ideas.yaml equity.positional_followup_on_flash_stop",
}
# config file -> (dotted path, what it holds: "keys" of a map / "list" of names / "field" of each list item, reason)
PARTIAL_MAPS = {
    "backtest.yaml": ("engine.families", "list", "the families the replay engine can replay (INDEX_LEVELS has none)"),
    "selection.yaml": ("dataset.families", "list", "option families only: the outcome labeller prices premiums"),
    "validation.yaml": ("labelling.family_horizon", "keys", "same-day families; unlisted keep horizon_sessions"),
    "risk_budget.yaml": ("risk_budget.stop_check.setup_timeframe_by_family", "keys",
                         "families whose card bar timeframe is known; unlisted give stop_check UNAVAILABLE"),
    "ideas.yaml": ("monitoring.link.engine_families_trackable", "keys", "the owner's per engine-family switch (empty = off)"),
    "rule_changelog.yaml": ("entries", "field:family", "one entry per rule-version change of a rule_sets family or a "
                                                       "research strategy"),
}
PSEUDO_FAMILIES = {"ENGINE": "risk_budget.yaml: the collector signal engine's own triggers (collector/rules.py C6)"}


def _yaml(root: Path, name: str):
    return yaml.safe_load((root / CONFIG / name).read_text(encoding="utf-8")) or {}


def _get(tree, dotted: str):
    for part in dotted.split("."):
        if not isinstance(tree, dict):
            return None
        tree = tree.get(part)
    return tree


def _code_names(root: Path) -> dict[str, set[str]]:
    """{source: families} named by the code: the family constants and the paper-trial families."""
    out: dict[str, set[str]] = {}
    for rel, pattern in CODE_FAMILIES.items():
        hit = re.search(pattern, (root / rel).read_text(encoding="utf-8"), re.M)
        out.setdefault(str(rel), set()).update({hit.group(1)} if hit else {f"<no match {pattern}>"})
    for rel, pattern in CODE_FAMILY_SETS.items():
        hit = re.search(pattern, (root / rel).read_text(encoding="utf-8"), re.M)
        out.setdefault(str(rel), set()).update(set(re.findall(r'"([A-Z0-9_]+)"', hit.group(1))) if hit
                                               else {f"<no match {pattern}>"})
    return out


def trial_families(root: Path) -> set[str]:
    return set(re.findall(r'Trial\("T-\d+", "([A-Z0-9_]+)"', (root / TRIALS_PY).read_text(encoding="utf-8")))


def _partial(root: Path, name: str, dotted: str, kind: str) -> set[str] | None:
    node = _get(_yaml(root, name), dotted)
    if kind == "keys":
        return set(node) if isinstance(node, dict) else None
    if kind == "list":
        return set(node) if isinstance(node, list) else None
    field = kind.split(":", 1)[1]
    return {item.get(field) for item in node if isinstance(item, dict)} if isinstance(node, list) else None


def problems(root: Path = ROOT) -> list[str]:
    gated = set((_yaml(root, "strategies.yaml").get("families") or {}))
    rule_sets = set((_yaml(root, "rule_sets.yaml").get("families") or {}))
    basis = set((_yaml(root, "family_basis.yaml").get("families") or {}))
    trials = trial_families(root)
    code = _code_names(root)
    out: list[str] = []
    if not trials:
        out.append(f"{TRIALS_PY}: no Trial(...) family found (the pattern this guard reads changed)")
    storable = gated | rule_sets | trials | set().union(*code.values())
    for fam in sorted(storable - basis):
        out.append(f"{fam}: no family_basis.yaml families entry (its Desk cards show no basis)")
    for fam in sorted(basis - storable):
        out.append(f"family_basis.yaml families.{fam}: no such family in strategies.yaml, rule_sets.yaml, the code or "
                   "the paper trials (a stale or misspelt entry)")
    for fam in sorted(gated - rule_sets):
        out.append(f"strategies.yaml families.{fam}: no rule_sets.yaml entry (its ideas are stamped UNVERSIONED)")
    for fam in sorted((rule_sets - gated) ^ set(NOT_GATED)):
        where = "rule_sets.yaml has it outside strategies.yaml" if fam in rule_sets - gated else "NOT_GATED names it"
        out.append(f"{fam}: {where}; NOT_GATED must list exactly the rule_sets families that are not gated families")
    for fam in sorted(trials & (rule_sets | gated)):
        out.append(f"{fam}: a paper-trial family is versioned by its pre-registration file, not by config")
    for src, names in sorted(code.items()):
        for fam in sorted(names - rule_sets):
            out.append(f"{src} names {fam}: not a rule_sets.yaml family")
    research = set((_yaml(root, "research_strategies.yaml").get("strategies") or {}))
    known = storable | set(PSEUDO_FAMILIES) | research   # the changelog also records the research strategies' versions
    for name, (dotted, kind, _reason) in PARTIAL_MAPS.items():
        names = _partial(root, name, dotted, kind)
        if names is None:
            out.append(f"{name}: {dotted} is missing or not a {kind} (update PARTIAL_MAPS with the file)")
            continue
        for fam in sorted(n for n in names - known if n is not None):
            out.append(f"{name} {dotted}: {fam} is no family")
    hit = re.search(r"^RESEARCH_FAMILIES = \(([^)]*)\)", (root / RESEARCH_PY).read_text(encoding="utf-8"), re.M)
    routed = set(re.findall(r'"([A-Z0-9_]+)"', hit.group(1))) if hit else set()
    if research != routed:
        out.append(f"research_strategies.yaml strategies {sorted(research)} != {RESEARCH_PY} RESEARCH_FAMILIES "
                   f"{sorted(routed)}")
    if research & storable:
        out.append(f"research strategy ids reuse idea family ids: {sorted(research & storable)}")
    return out


def test_every_family_is_configured_in_every_registry_file():
    assert problems() == [], "\n".join(problems())


def test_every_exception_is_reasoned():
    assert all(len(r) > 20 for r in NOT_GATED.values()) and all(len(r[2]) > 20 for r in PARTIAL_MAPS.values())
    assert all(len(r) > 20 for r in PSEUDO_FAMILIES.values())


def _copy(tmp_path: Path) -> Path:
    for rel in [CONFIG / n for n in ("strategies.yaml", "rule_sets.yaml", "family_basis.yaml", "research_strategies.yaml",
                                     *PARTIAL_MAPS)] + [TRIALS_PY, RESEARCH_PY, *CODE_FAMILIES, *CODE_FAMILY_SETS]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, tmp_path / rel)
    return tmp_path


def _append_family(path: Path, family: str, body: str) -> None:
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    data["families"][family] = yaml.safe_load(body)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_a_family_in_one_file_only_fails(tmp_path):
    root = _copy(tmp_path)
    assert problems(root) == []
    _append_family(root / CONFIG / "strategies.yaml", "NEW_FAMILY", "{class: X, status: UNPROVEN}")
    found = problems(root)
    assert any("NEW_FAMILY: no family_basis.yaml" in p for p in found)
    assert any("families.NEW_FAMILY: no rule_sets.yaml entry" in p for p in found)


def test_a_misspelt_partial_map_key_and_a_stale_basis_entry_fail(tmp_path):
    root = _copy(tmp_path)
    vpath = root / CONFIG / "validation.yaml"
    vpath.write_text(vpath.read_text(encoding="utf-8").replace("    STAGED_BREAKDOWN: same_day",
                                                               "    STAGED_BREAKDWN: same_day"), encoding="utf-8")
    _append_family(root / CONFIG / "family_basis.yaml", "GONE_FAMILY", "{basis: x, status: UNPROVEN}")
    found = problems(root)
    assert any("STAGED_BREAKDWN is no family" in p for p in found)
    assert any("families.GONE_FAMILY: no such family" in p for p in found)
