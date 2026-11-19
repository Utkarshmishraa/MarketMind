"""T-4238: the channel watch's service routes (client token + capability): a post in, the window, the day's ideas with their evidence,
the day's report, the status. Synthetic data, fixed clock, a store in tmp_path."""
import pytest
from fastapi.testclient import TestClient
from tests import channel_synth as s
from tests.channel_synth import clock  # noqa: F401 (fixture)

from aiad.api.app import create_app
from aiad.channel_watch import ingest
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate


@pytest.fixture
def api(tmp_path, monkeypatch, clock):
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AIAD_CHANNEL_WATCH", "1")
    now = [s.at(9, 37)]
    ingest.set_runtime(ingest.Runtime(readers=s.FakeReaders(clock), clock=clock, now=lambda: now[0], db=tmp_path / "w.sqlite3"))
    db = tmp_path / "svc.sqlite3"
    conn = connect(db)
    migrate(conn)
    token = create_client(conn, "mia")
    narrow = create_client(conn, "reader", capabilities=["channel/read"])
    conn.close()
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    yield client, {"Authorization": f"Bearer {token}"}, {"Authorization": f"Bearer {narrow}"}, now
    ingest.set_runtime(None)


def body(post, **over):
    return {"post_id": post.post_id, "at": post.at.isoformat(), "text": post.text, "reply_to": post.reply_to, **over}


def test_a_post_comes_in_is_processed_and_the_ideas_read_shows_it_with_its_evidence(api):
    client, auth, _, now = api
    r = client.post("/v1/channel-watch/posts", headers=auth, json=body(s.day_posts()[1], has_image=True, image_url="https://example.invalid/x.jpg", chat="Some channel"))
    assert r.status_code == 200 and r.json()["accepted"] is True and r.json()["kind"] == "idea"
    ideas = client.get("/v1/channel-watch/ideas", headers=auth).json()
    assert ideas["label"] == "AI" and ideas["day"] == "2026-11-19" and ideas["decision_support_only"] is True
    item = ideas["items"][0]
    assert item["trade_id"] == "C20261119-101" and item["evidence"]["contract"]["tradingsymbol"] == "NIFTY26NOV23200CE"
    assert item["evidence"]["win_chance"]["label"] == "UNCALIBRATED" and "never a forecast" in ideas["words"]
    assert client.get("/v1/channel-watch/ideas?day=2026-11-18", headers=auth).json()["items"] == []


def test_a_late_post_is_acknowledged_as_late_and_creates_no_idea(api):
    client, auth, _, now = api
    now[0] = s.at(15, 40)
    r = client.post("/v1/channel-watch/posts", headers=auth, json=body(s.day_posts()[1]))
    assert r.status_code == 200 and r.json()["late"] is True and r.json()["accepted"] is False
    assert client.get("/v1/channel-watch/ideas", headers=auth).json()["items"] == []


def test_a_bad_post_is_refused_by_shape(api):
    client, auth, _, _ = api
    assert client.post("/v1/channel-watch/posts", headers=auth, json={**body(s.day_posts()[1]), "post_id": "../x"}).status_code == 422
    assert client.post("/v1/channel-watch/posts", headers=auth, json={**body(s.day_posts()[1]), "at": "not a date at all"}).status_code == 422
    assert client.post("/v1/channel-watch/posts", headers=auth, json={**body(s.day_posts()[1]), "extra": 1}).status_code == 422
    assert client.post("/v1/channel-watch/posts", headers=auth, json={**body(s.day_posts()[1]), "text": "x" * 8001}).status_code == 422


def test_the_routes_need_a_client_token_and_the_right_capability(api):
    client, auth, narrow, _ = api
    assert client.get("/v1/channel-watch/window").status_code == 401
    assert client.post("/v1/channel-watch/posts", json=body(s.day_posts()[1])).status_code == 401
    assert client.get("/v1/channel-watch/ideas", headers=narrow).status_code == 200
    assert client.post("/v1/channel-watch/posts", headers=narrow, json=body(s.day_posts()[1])).status_code == 403      # read only


def test_the_window_route_is_the_extensions_heartbeat_and_the_status_says_reading(api):
    client, auth, _, now = api
    w = client.get("/v1/channel-watch/window?who=extension", headers=auth).json()
    assert w["in_window"] is True and w["state"] == "WATCHING" and w["start"].endswith("09:20:00+05:30") and w["end"].endswith("15:25:00+05:30")
    assert client.get("/v1/channel-watch/status", headers=auth).json()["state"] == "WATCHING"
    assert client.get("/v1/channel-watch/window?who=bad", headers=auth).status_code == 422


def test_the_report_route_returns_the_newest_row_or_none(api):
    client, auth, _, now = api
    assert client.get("/v1/channel-watch/report", headers=auth).json()["report"] is None
    for post in s.day_posts():
        now[0] = post.at
        client.post("/v1/channel-watch/posts", headers=auth, json=body(post))
    now[0] = s.at(16, 30)
    ingest.runtime().tick()
    rep = client.get("/v1/channel-watch/report", headers=auth).json()
    assert rep["report"]["day"] == "2026-11-19" and rep["report"]["measured_on"] == 3 and rep["label"] == "AI"
