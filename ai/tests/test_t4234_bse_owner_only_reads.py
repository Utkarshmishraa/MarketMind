"""T-4234 (from the BSE feed work, 19 Nov 2026): BSE's announcements are the owner's on screen (T-4067). The page and the
story read were filtered; the briefing route and the event view were not (a viewer who knew the 32-character key got a
BSE-only story's briefing), the symbol counts counted BSE-only stories, and a feed held by the site's own request added
an error-history row every cadence. Filings here are SIMULATED in the feeds' shape; no network."""
from __future__ import annotations

from datetime import UTC, datetime

from aiad.news import health, marks, store
from tests.test_news_contract_and_job import news_env  # noqa: F401 (fixture)
from tests.test_t4067_bse_announcements import BOARD, T0, _fresh, api_client, run_env  # noqa: F401 (fixtures)


def test_the_briefing_route_of_a_bse_only_story_is_the_owners(api_client):
    client, headers, key = api_client
    assert client.get(f"/v1/news/items/{key}/briefing", headers=headers).status_code == 404       # old: 200 for a viewer
    owner = client.get(f"/v1/news/items/{key}/briefing", params={"owner": "true"}, headers=headers)
    assert owner.status_code == 200 and owner.json()["key"] == key


def test_the_event_view_lists_no_bse_article_for_a_viewer(api_client):
    client, headers, _ = api_client
    conn = store.connect()
    try:
        [event_id] = [r[0] for r in conn.execute("SELECT DISTINCT event_id FROM news_event_evidence").fetchall()]
        assert [a["source_id"] for a in marks.event_view(conn, event_id, T0, owner=True)["articles"]] == ["bse-announcements"]
        assert marks.event_view(conn, event_id, T0) is None        # old: the BSE article, its link and its title
    finally:
        conn.close()
    assert client.get(f"/v1/news/events/{event_id}", headers=headers).status_code == 404
    assert client.get(f"/v1/news/events/{event_id}", params={"owner": "true"}, headers=headers).status_code == 200


def test_the_symbol_counts_leave_out_a_bse_only_story(run_env):   # noqa: F811
    run, _ = run_env
    from tests.test_t4067_bse_announcements import _bse, _nse
    run(**{"nse-announcements": _nse(), "bse-announcements": _bse(BOARD)})
    conn = store.connect()
    try:
        counts = store.symbol_counts(conn, window_hours=48, now=T0)
    finally:
        conn.close()
    assert counts["symbols"] == {}                                  # old: {"QUESS": {"stories": 1, ...}}


def test_a_feed_on_hold_adds_one_history_row_not_one_per_cadence(news_env):   # noqa: F811
    conn = store.connect()
    try:
        held = {"source_id": "bse-announcements", "name": "BSE", "ok": False, "fetched": 0, "kind": "ON_HOLD",
                "error": "not asked: the site asked us to wait until 22:50 IST"}
        for minute in range(5):
            health.record(conn, [held], datetime(2026, 11, 19, 17, minute, tzinfo=UTC))
        rows = conn.execute("SELECT COUNT(*) FROM news_source_errors WHERE source_id = 'bse-announcements'").fetchone()[0]
        assert rows == 1                                            # old: 5
        health.record(conn, [{**held, "kind": "REFUSED", "error": "HTTP 403"}], datetime(2026, 11, 19, 17, 30, tzinfo=UTC))
        assert conn.execute("SELECT COUNT(*) FROM news_source_errors WHERE source_id = 'bse-announcements'").fetchone()[0] == 2
    finally:
        conn.close()
