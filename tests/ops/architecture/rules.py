"""Evaluate docs/architecture/owners.yaml against the code index (tests/ops/architecture/index.py).

One evaluator for every ownership guard, so the conformance test, the UI-maths test and the thin T-1176 / T-1180 /
T-1182 wrappers can never disagree about what a fact is or which exception covers it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .index import Index, matches, snake

FAMILY_FACTS = {"indicator_def": "indicator", "risk_def": "risk", "calendar_def": "calendar",
                "statistics_def": "statistics"}
FACT_KINDS = {"kite", "kite_history", "sqlite_store", "foreign_route", "scheduler", "config_schedule", "notifier",
              "monitor_url", *FAMILY_FACTS}
TICKET = re.compile(r"^T-\d+$")


@dataclass
class Fact:
    path: str
    detail: str            # store name, route path, function name, fact kind ...
    line: int = 0


@dataclass
class Result:
    kind: str
    domain: str
    facts: list[Fact] = field(default_factory=list)
    violations: list[Fact] = field(default_factory=list)     # outside the owner and not a listed exception
    stale: list[str] = field(default_factory=list)           # an exception / owner file whose fact is gone


def family_patterns(owners: dict) -> dict[str, re.Pattern]:
    return {name: re.compile(pattern) for name, pattern in owners["families"].items()}


def _in(path: str, patterns) -> bool:
    return any(matches(path, p) for p in patterns or [])


def family_facts(idx: Index, family: str) -> list[Fact]:
    pattern = family_patterns(idx.owners)[family]
    return [Fact(rel, name, line) for rel, f in sorted(idx.files().items()) for line, name in f.defs
            if pattern.search(snake(name))]


def raw_facts(idx: Index, kind: str, domain: dict | None = None) -> list[Fact]:
    out: list[Fact] = []
    if kind in FAMILY_FACTS:
        return family_facts(idx, FAMILY_FACTS[kind])
    if kind == "kite":
        out = [Fact(rel, what, line) for rel, f in idx.py.items() for line, what in f.kite]
    elif kind == "kite_history":
        out = [Fact(rel, text, line) for rel, f in idx.py.items() for line, text in f.kite_history]
    elif kind == "scheduler":
        out = [Fact(rel, f"{what} in {func}", line) for rel, f in idx.py.items() for line, what, func in f.schedulers]
    elif kind == "notifier":
        out = [Fact(rel, func, line) for rel, f in idx.py.items() for line, func in f.notifier]
    elif kind == "monitor_url":
        out = [Fact(rel, text, line) for rel, f in idx.js.items() for line, text in f.monitor]
    elif kind == "config_schedule":
        out = [Fact(rel, key) for rel, key in idx.config_schedules]
    elif kind == "foreign_route":
        prefixes = [(svc, p) for svc, spec in idx.owners["services"].items() for p in spec.get("routes") or []]
        for rel, f in idx.py.items():
            for line, _method, route in f.routes:
                owner = next((svc for svc, p in prefixes if route.startswith(p)), None)
                if owner and owner != f.service:
                    out.append(Fact(rel, route, line))
    elif kind == "sqlite_store":
        stores = set((domain or {}).get("db_files") or [])
        service = ((domain or {}).get("owner") or {}).get("service")
        for rel, f in idx.py.items():
            if f.service != service:
                out += [Fact(rel, db) for db in sorted(f.db_names & stores)]
    else:
        raise KeyError(f"unknown fact kind {kind!r} in owners.yaml")
    return sorted(out, key=lambda x: (x.path, x.line, x.detail))


def _exception_key(kind: str, entry: dict) -> tuple[str, str | None]:
    detail = entry.get("store") if kind == "sqlite_store" else entry.get("route") if kind == "foreign_route" else None
    return entry["path"], detail


def _covered(kind: str, fact: Fact, exceptions: list[dict]) -> bool:
    for entry in exceptions:
        path, detail = _exception_key(kind, entry)
        if matches(fact.path, path) and (detail is None or detail == fact.detail):
            return True
    return False


def _is_file(pattern: str) -> bool:
    return not pattern.endswith("/") and not set("*?[") & set(pattern)


def groups(owners: dict) -> list[tuple[str, str, list[dict], dict | None]]:
    """(kind, domain ids, checks, domain) groups: one group per fact kind, except sqlite_store (one per domain, since
    each domain owns its own db_files)."""
    by_kind: dict[str, list[tuple[dict, dict]]] = {}
    out = []
    for domain in owners["domains"]:
        for check in domain.get("checks") or []:
            if check["fact"] == "sqlite_store":
                out.append(("sqlite_store", domain["id"], [check], domain))
            else:
                by_kind.setdefault(check["fact"], []).append((domain, check))
    for kind, items in by_kind.items():
        out.append((kind, ",".join(d["id"] for d, _ in items), [c for _, c in items], None))
    return out


def evaluate(idx: Index, kind: str, domain_ids: str, checks: list[dict], domain: dict | None) -> Result:
    allowed = [p for c in checks for p in c.get("allowed") or []]
    exceptions = [e for c in checks for e in c.get("exceptions") or []]
    scopes = [p for c in checks for p in c.get("scope") or []]
    facts = [f for f in raw_facts(idx, kind, domain) if not scopes or _in(f.path, scopes)]
    result = Result(kind, domain_ids, facts)
    result.violations = [f for f in facts if not _in(f.path, allowed) and not _covered(kind, f, exceptions)]
    for entry in exceptions:
        path, detail = _exception_key(kind, entry)
        if _in(path, allowed):
            result.stale.append(f"{path}: listed as an exception but it is inside the owner {allowed}")
        elif not any(matches(f.path, path) and (detail is None or detail == f.detail) for f in facts):
            result.stale.append(f"{path}{' ' + detail if detail else ''}: its {kind} fact is gone; delete the exception")
    for pattern in allowed:
        if _is_file(pattern) and not any(f.path == pattern for f in facts):
            result.stale.append(f"{pattern}: the owner no longer has a {kind} fact (moved? update owners.yaml)")
    return result


def results(idx: Index) -> list[Result]:
    return [evaluate(idx, *group) for group in groups(idx.owners)]


def result_for(idx: Index, kind: str) -> Result:
    found = [r for r in results(idx) if r.kind == kind]
    assert len(found) == 1, f"owners.yaml declares {len(found)} {kind} groups"
    return found[0]


def exceptions_of(owners: dict, kind: str) -> list[dict]:
    return [e for d in owners["domains"] for c in d.get("checks") or [] if c["fact"] == kind
            for e in c.get("exceptions") or []]


def allowed_of(owners: dict, kind: str) -> list[str]:
    return [p for d in owners["domains"] for c in d.get("checks") or [] if c["fact"] == kind
            for p in c.get("allowed") or []]


def package_owner(owners: dict) -> dict[str, str]:
    """top-level import package -> service (or 'shared')."""
    out = {pkg: svc for svc, spec in owners["services"].items() for pkg in spec.get("packages") or []}
    out.update({item["package"]: "shared" for item in owners.get("shared") or []})
    return out


def import_crossings(idx: Index) -> list[Fact]:
    """(file, imported package) pairs where a file imports another service's package; detail = the package."""
    owner_of = package_owner(idx.owners)
    out = []
    for rel, f in sorted(idx.py.items()):
        for line, module in f.imports:
            top = module.split(".")[0]
            target = owner_of.get(top)
            if target is None or target == "shared" or target == f.service:
                continue
            out.append(Fact(rel, top, line))
    return out
