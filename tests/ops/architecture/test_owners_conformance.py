"""T-1236 (owner 22 Oct 2026: "one engine one rule", "architecture must be followed"): every ownership fact sits in its
owner or in a listed exception of docs/architecture/owners.yaml, and the exception lists only shrink.

Facts (collected once by tests/ops/architecture/index.py): Kite calls, the Kite history endpoint, another service's
SQLite file, another service's route prefix, schedulers, config schedules, notifier sends, the /monitor URL in browser
code, and indicator / risk / calendar function definitions. Kite is reached only from the server, market-data
(insight_data/kite.py) and the live-signals collector; no service names another service's SQLite file.

When this fails: move the code to the owner (or call the owner's API). Only if that is a separate ticket, add an
exception {path, reason, ticket} to owners.yaml; the owner reviews it in the PR. Never widen `allowed` or a pattern
to make a change pass."""
from __future__ import annotations

import pytest

from .index import index, load_owners
from .rules import FACT_KINDS, evaluate, groups

GROUPS = groups(load_owners())


def _id(group) -> str:
    kind, domains = group[0], group[1]
    return f"{kind}[{domains}]" if kind == "sqlite_store" else kind


@pytest.fixture(scope="module")
def idx():
    return index()


def test_every_check_names_a_known_fact_kind():
    assert {g[0] for g in GROUPS} <= FACT_KINDS
    assert {"kite", "kite_history", "sqlite_store", "foreign_route", "scheduler", "notifier", "monitor_url",
            "indicator_def", "risk_def", "calendar_def", "statistics_def", "config_schedule"} <= {g[0] for g in GROUPS}


@pytest.mark.parametrize("group", GROUPS, ids=[_id(g) for g in GROUPS])
def test_no_fact_outside_its_owner_or_a_listed_exception(idx, group):
    result = evaluate(idx, *group)
    bad = [f"{f.path}:{f.line} {f.detail[:100]}" for f in result.violations]
    assert not bad, (f"{result.kind} outside its owner ({result.domain} in docs/architecture/owners.yaml); move it to "
                     f"the owner or list a reasoned, ticketed exception:\n" + "\n".join(bad))


@pytest.mark.parametrize("group", GROUPS, ids=[_id(g) for g in GROUPS])
def test_exceptions_only_shrink(idx, group):
    result = evaluate(idx, *group)
    assert not result.stale, f"{result.kind} ({result.domain}): " + "; ".join(result.stale)


def test_kite_only_from_server_market_data_and_the_live_signals_collector(idx):
    allowed = {"server"}
    for rel, f in idx.py.items():
        if f.kite:
            assert f.service in allowed or rel in {"mia/insight_data/kite.py", "mia/signal_engine/collector.py"}, rel
    kite_allowed = [p for d in idx.owners["domains"] for c in d.get("checks") or [] if c["fact"] == "kite"
                    for p in c.get("allowed") or []]
    assert sorted(kite_allowed) == ["mia/insight_data/kite.py", "mia/server/", "mia/signal_engine/collector.py"]
    assert not [e for d in idx.owners["domains"] for c in d.get("checks") or [] if c["fact"] == "kite"
                for e in c.get("exceptions") or []], "Kite exceptions are not allowed"


def test_every_sqlite_file_has_one_owning_domain():
    owners = load_owners()
    seen: dict[str, str] = {}
    for domain in owners["domains"]:
        for db in domain.get("db_files") or []:
            assert db not in seen, f"{db} owned by {seen[db]} and {domain['id']}"
            seen[db] = domain["id"]
            assert any(c["fact"] == "sqlite_store" for c in domain.get("checks") or []), \
                f"{domain['id']} owns {db} but has no sqlite_store check"
