"""T-1238: the web app (core/web) shows what the services computed; it computes no indicator, risk or statistics maths
of its own (T-1180 family patterns + Wilson / bootstrap / expectancy / Sharpe ... from owners.yaml `families`), and
GET /monitor is fetched from one poll module per browser app (owners.yaml `monitor_poll`).

The browser copies that exist today are the listed exceptions of the indicators / ideas / market_calendar /
monitor_poll domains of docs/architecture/owners.yaml; new ones fail, and an exception whose copy is gone fails too."""
from __future__ import annotations

import pytest

from .index import index
from .rules import allowed_of, exceptions_of, family_facts, matches, result_for

WEB = "core/web/"
MATH_FAMILIES = {"indicator": "indicator_def", "risk": "risk_def", "statistics": "statistics_def"}


@pytest.fixture(scope="module")
def idx():
    return index()


@pytest.mark.parametrize("family", sorted(MATH_FAMILIES))
def test_no_domain_maths_in_the_web_app(idx, family):
    kind = MATH_FAMILIES[family]
    listed = [e["path"] for e in exceptions_of(idx.owners, kind)] + allowed_of(idx.owners, kind)
    bad = sorted({f"{f.path}: {f.detail}" for f in family_facts(idx, family)
                  if f.path.startswith(WEB) and not any(matches(f.path, p) for p in listed)})
    assert not bad, (f"{family} maths in the web app; the owning service computes it and the page shows the value "
                     f"(docs/architecture/owners.yaml):\n" + "\n".join(bad))


def test_web_math_exceptions_are_the_known_browser_copies(idx):
    web = sorted(e["path"] for kind in MATH_FAMILIES.values() for e in exceptions_of(idx.owners, kind)
                 if e["path"].startswith(WEB))
    assert web == ["core/web/components/chart/indicators.js"], f"web maths exceptions only shrink: {web}"


def test_statistics_names_are_caught_in_browser_code(idx):
    import re
    pattern = re.compile(idx.owners["families"]["statistics"])
    from .index import snake
    for name in ("wilsonInterval", "bootstrapCi", "expectancy", "sharpeRatio", "profitFactor"):
        assert pattern.search(snake(name)), name
    for name in ("formatExpect", "shareRatio", "wilsonianLabel"):
        assert not pattern.search(snake(name)), name


def test_one_monitor_poll_module_per_browser_app(idx):
    result = result_for(idx, "monitor_url")
    assert not result.violations and not result.stale
    owners = allowed_of(idx.owners, "monitor_url")
    assert sorted(owners) == ["core/web/components/alerts-global/monitor-paths.js", "core/web/lib/desk-logic/desk-sources.js"]   # T-1574 / T-2524: the Desk's SOURCES
    in_web = {f.path for f in result.facts if f.path.startswith(WEB)}
    # T-1745: the Desk's SOURCES moved into the web app (lib/desk-logic); still the two owners only
    assert in_web == set(owners), f"the web app polls /monitor from {in_web}"
