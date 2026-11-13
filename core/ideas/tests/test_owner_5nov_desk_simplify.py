"""Owner 5 Nov 2026 00:30 ("This is becoming so complex - simplify. Once a trade/idea is verified it should show on the
Desk"): ONE verdict per idea. Verified = its idea type is proven on paper (T-2688) AND every live check passes
(desk_action TAKE); a verified card says why, first with its type's paper record. Everything else is tested on paper
automatically, with a one-line reason ("Type not proven yet: 23 of 30 paper ideas"). The approve / reject routes and
the Monitored read are retired (stored approvals stay on disk untouched).

Old code: POST /api/ideas/inbox/{id}/approve and /reject and GET /api/ideas/monitored existed; a verified card's why
line never named its type's paper record; the unproven reason read "Watch only: this idea type is not proven yet
(paper: 23 ideas, too few to judge; ...)". SIMULATED cards and records, fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

from ideas.ideas import desk_action
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t2688_idea_type_proof import STAGED, _verdict, cfg, rec  # noqa: F401  (fixture)


# T-2878: the one proof verdict (paper rupees AND R positive, backtest supports it) in words
WHY_PROVEN = ("Type proven: 42 paper ideas, +0.31 R, +₹310 avg over 10 trading days (low end of the 90% range "
              "+₹310); backtest +₹40 per trade over 1,200 modelled trades")


def test_a_verified_card_says_why_with_its_types_paper_record_first(cfg):  # noqa: F811
    fact, out = _verdict({STAGED: rec(42, 310.0)}, cfg)
    assert fact["proven"] == WHY_PROVEN
    assert out["desk_action"] == desk_action.TAKE
    assert out["why_take"].startswith(WHY_PROVEN + " · ")
    assert "Risk checks pass" in out["why_take"]


def test_an_unverified_card_states_its_one_plain_reason_and_stays_takeable(cfg):  # noqa: F811
    fact, out = _verdict({STAGED: rec(23, 500.0)}, cfg)
    assert "proven" not in fact
    assert out["desk_action"] == desk_action.TAKE   # D-013 (owner 12 Nov 2026): a line, never a block
    assert "Type not proven yet: 23 of 30 paper ideas" in out["idea_lines"]


def test_the_approve_reject_and_monitored_routes_are_gone(tmp_path):
    from fastapi.testclient import TestClient

    from ideas.api import create_app
    event = {"event_id": "t5nov:TARGET_1_HIT", "event_type": "TARGET_1_HIT", "mode": "PAPER", "underlying": "NIFTY",
             "event_timestamp": "2026-11-05T05:00:00+00:00", "setup": {"entry": 100, "target_1": 120}}
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3", insight=False))) as client:
        assert client.post("/api/ideas/inbox/events", json=event).status_code == 200   # the Tracker's intake stays
        for action in ("approve", "reject"):
            assert client.post(f"/api/ideas/inbox/{event['event_id']}/{action}", json={}).status_code == 404, action
        assert client.get("/api/ideas/monitored").status_code == 404
