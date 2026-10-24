"""T-1520 (owner 23 Oct 2026: "optimise our data layer so it keeps fetching and data is passed to other services, no
direct Kite call"): only the data-layer gateway (docs/architecture/owners.yaml `kite_gateway.owner`) is a Kite caller.

A Kite caller is a Python file of the index that
- has a Kite fact (kiteconnect import, KiteConnect / KiteTicker construction, an api.kite.trade URL literal), or
- loads the Kite client ``insight_data.kite`` or the shared Kite budget ``kite_limiter`` (taking a slot = calling Kite), or
- names the Kite REST base variable ``KITE_API_BASE_URL`` or the Kite MCP host / history tool.
Every caller outside the owner is a named exception with a reason, a replacement read and a ticket; the list only
shrinks (an exception whose file no longer calls Kite fails, so it is deleted when the file moves to the gateway)."""
from __future__ import annotations

import re

import pytest

from .index import ROOT, index, matches

CLIENT_MODULES = ("insight_data.kite", "kite_limiter", "kiteconnect")
KITE_TEXT = re.compile(r"KITE_API_BASE_URL|mcp\.kite\.trade|[\"']get_historical_data[\"']")


def why_kite(rel: str, f) -> list[str]:
    reasons = [f"kite:{kind}" for _, kind in f.kite]
    reasons += [f"loads:{m}" for m in sorted(f.loads)
                if any(m == c or m.startswith(c + ".") for c in CLIENT_MODULES)]
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    reasons += [f"names:{m}" for m in sorted(set(KITE_TEXT.findall(text)))]
    return reasons


@pytest.fixture(scope="module")
def gateway():
    idx = index()
    spec = idx.owners["kite_gateway"]
    callers = {rel: why for rel, f in idx.py.items() if (why := why_kite(rel, f))}
    return spec, callers


def _owned(spec, rel: str) -> bool:
    return any(matches(rel, pattern) for pattern in spec["owner"])


def test_only_the_gateway_or_a_named_exception_calls_kite(gateway):
    spec, callers = gateway
    excepted = {e["path"] for e in spec["exceptions"]}
    outside = {rel: why for rel, why in callers.items() if not _owned(spec, rel) and rel not in excepted}
    assert not outside, (f"Kite callers outside the data-layer gateway: {outside}. Read the data from market-data "
                         "instead (owners.yaml kite_gateway); never add an exception to make this pass.")


def test_every_exception_still_calls_kite_and_says_why_and_what_replaces_it(gateway):
    spec, callers = gateway
    stale = [e["path"] for e in spec["exceptions"] if e["path"] not in callers]
    assert not stale, f"these files no longer call Kite: delete their kite_gateway exception: {stale}"
    for e in spec["exceptions"]:
        assert e.get("reason") and e.get("replacement") and re.fullmatch(r"T-\d+", e.get("ticket", "")), e
        assert not _owned(spec, e["path"]), e


def test_the_gateway_owner_is_the_market_data_service(gateway):
    spec, callers = gateway
    assert spec["owner"] == ["mia/insight_data/", "mia/kite_limiter.py"]
    assert "mia/insight_data/kite.py" in callers                # the one Kite REST client lives in the gateway


def test_no_ticketless_growth(gateway):
    """Shrink-only, as measured on 23 Oct 2026 (T-1520): ten files outside the gateway. Lower this number when an
    exception is removed; it never goes up."""
    spec, _ = gateway
    assert len(spec["exceptions"]) <= 10
