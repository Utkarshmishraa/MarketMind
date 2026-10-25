"""T-1768 (review MM-01, lead decision 24 Oct, owner delegated): only the PC itself writes. Approve and reject act only
on a request the web proxy marked as coming from this PC (X-MarketMind-Loopback-Write, set by the proxy alone and
stripped from browsers by middleware.js); a request without it - the phone over Tailscale, a forged call with only the
service token - is refused 403 "View only from this device" and the card stays untouched. SIMULATED cards, temp SQLite.
"""
from __future__ import annotations

import pytest

from market_observability.service_token import LOOPBACK_WRITE_HEADER
from orchestrator.tests.test_t362_fail_closed import app, card, seed  # noqa: F401  (fixture)


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_a_write_without_the_from_this_pc_marker_is_refused_and_changes_nothing(app, action):  # noqa: F811
    client, store, _ = app
    seed(store, "v1")
    before = card(client, "v1")["status"]
    client.headers.pop(LOOPBACK_WRITE_HEADER)
    response = client.post(f"/api/orchestrator/inbox/v1/{action}", json={})
    assert response.status_code == 403
    assert response.json() == {"detail": "View only from this device"}
    assert card(client, "v1")["status"] == before


@pytest.mark.parametrize("value", ["0", "true", ""])
def test_only_the_exact_marker_counts(app, value):  # noqa: F811
    client, store, _ = app
    seed(store, "v2")
    client.headers[LOOPBACK_WRITE_HEADER] = value
    assert client.post("/api/orchestrator/inbox/v2/approve", json={}).status_code == 403


def test_a_marked_write_from_this_pc_still_approves(app):  # noqa: F811
    client, store, _ = app
    seed(store, "v3")
    assert client.post("/api/orchestrator/inbox/v3/approve", json={}).status_code == 200
