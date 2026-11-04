"""T-437 (02 FT-52): link routes check the mode before the body: replay is 409 whatever the body, live without a
position is 422, and live with an open position still links."""
from ideas.tests.test_monitor_links import approve, client, make_idea, position  # noqa: F401  (fixture)


def test_replay_mode_is_409_even_with_an_empty_body(client):
    c, _, _ = client
    r = c.post("/api/ideas/links/anything/enter?mode=replay", json={})
    assert r.status_code == 409 and "live-only" in r.json()["detail"]


def test_live_mode_without_position_is_422(client):
    c, _, _ = client
    r = c.post("/api/ideas/links/anything/enter", json={})
    assert r.status_code == 422 and "position_id" in r.json()["detail"]


def test_live_mode_with_position_still_links(client):
    c, store, tracker = client
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")   # a stored approval's waiting link
    tracker.items = [position("mine", "Z26OCT100CE", "10:04")]
    r = c.post(f"/api/ideas/links/{link['link_id']}/enter", json={"position_id": "mine"})
    assert r.status_code == 200 and r.json()["state"] == "ENTERED"
