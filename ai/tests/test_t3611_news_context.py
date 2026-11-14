"""T-3611 step 5 (market intelligence): an alert's news context as the store knew it at the alert's moment (known before
T), with its label against the alert's side. Fixtures only (SIMULATED feeds), fixed clock, no network. Each case failed
before step 5: there was no context read (aiad.news.context, GET /v1/news/context did not exist)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import context, job
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)
from tests.test_t3609_news_history_official import T0, WIRE, _run, _wire, conn  # noqa: F401

BEAT = "Infosys Q2 results: net profit beats estimates, shares surge"


@pytest.fixture(autouse=True)
def _static_names(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(tmp_path / "no-universe.json"))   # the static list, fixed


def _wire_run(c, title, at, link):
    return _run(c, {"direct-test": _wire(title, "", link)}, [WIRE], at)


def test_the_companys_own_news_supports_or_conflicts_by_the_alerts_side_with_its_evidence(conn):
    _wire_run(conn, BEAT, T0, "https://wire.test/beat")
    at = T0 + timedelta(minutes=5)
    up = context.read(conn, at, "INFY", "BULLISH")
    assert (up["labels"], up["store_status"]) == (["SUPPORTING_CATALYST", "UNVERIFIED_BREAKING_NEWS"], "OK")   # a media report
    [event] = up["events"]
    assert (event["relation"], event["effect"], event["path"], event["severity"]) == ("SUPPORTING", "UP", "DIRECT", "HIGH")
    assert event["evidence"][0]["url"] == "https://wire.test/beat" and event["evidence"][0]["title"] == BEAT
    assert context.read(conn, at, "INFY", "BEARISH")["labels"][0] == "CONFLICTING_CATALYST"
    assert context.read(conn, T0 + timedelta(hours=3), "INFY", None)["labels"] == ["RELATED_NEWS", "NEWS_STALE"]   # no side: never judged


def test_known_before_the_alert_a_later_report_is_not_seen(conn):
    _wire_run(conn, "Market wrap: what moved stocks on Friday", T0, "https://wire.test/wrap")
    _wire_run(conn, BEAT, T0 + timedelta(minutes=30), "https://wire.test/beat")
    before = context.read(conn, T0 + timedelta(minutes=10), "INFY", "BULLISH")
    assert (before["label"], before["events"]) == ("NO_RELEVANT_NEWS", [])
    assert context.read(conn, T0 + timedelta(minutes=31), "INFY", "BULLISH")["label"] == "SUPPORTING_CATALYST"


def test_a_stale_store_never_says_no_news_and_an_empty_one_is_unavailable(conn):
    assert context.read(conn, T0, "INFY", "BULLISH")["labels"] == ["NEWS_UNAVAILABLE"]
    _wire_run(conn, "Market wrap: what moved stocks on Friday", T0, "https://wire.test/wrap")
    late = context.read(conn, T0 + timedelta(hours=2), "INFY", "BULLISH")
    assert late["labels"] == ["NEWS_STALE"] and "NO_RELEVANT_NEWS" not in late["labels"]


def test_a_reported_unconfirmed_story_is_unverified_breaking_news_not_a_catalyst(conn):
    _wire_run(conn, "Infosys in talks to acquire a US firm, sources say", T0, "https://wire.test/rumour")
    got = context.read(conn, T0 + timedelta(minutes=20), "INFY", "BULLISH")
    assert got["labels"] == ["UNVERIFIED_BREAKING_NEWS"]
    assert got["events"][0]["credibility"] == "UNVERIFIED" and got["events"][0]["relation"] == "RELATED"
    assert context.read(conn, T0 + timedelta(minutes=150), "INFY", "BULLISH")["labels"][0] != "UNVERIFIED_BREAKING_NEWS"


def test_a_driver_event_is_related_news_never_a_catalyst_on_a_guess(conn):
    _wire_run(conn, "RBI hikes repo rate by 25 bps", T0, "https://wire.test/rbi")
    got = context.read(conn, T0 + timedelta(minutes=5), "BANKNIFTY", "BEARISH")
    assert got["entity"] == "INDEX:NIFTY BANK" and not {"SUPPORTING_CATALYST", "CONFLICTING_CATALYST"} & set(got["labels"])
    assert got["events"][0]["relation"] == "RELATED"
    assert got["events"][0]["sign"] == "MIXED" and got["events"][0]["effect"] == "UNKNOWN"


def test_the_context_read_is_served_with_the_news_read_grant(api, news_env):
    client, tokens = api
    assert job.run_once(fetch=news_env["fetch"])["status"] == "OK"
    at = (datetime.now(UTC) + timedelta(seconds=5)).isoformat()
    body = client.get("/v1/news/context", params={"at": at, "symbol": "INFY", "side": "BULLISH"},
                      headers=auth(tokens["news_only"])).json()
    assert body["schema_version"] == context.SCHEMA and body["store_status"] == "OK" and body["label"] in context.LABELS
    early = client.get("/v1/news/context", params={"at": "2026-01-01T00:00:00Z", "symbol": "INFY"},
                       headers=auth(tokens["news_only"])).json()
    assert early["labels"] == ["NEWS_UNAVAILABLE"]
    assert client.get("/v1/news/context", params={"at": "soon", "symbol": "INFY"},
                      headers=auth(tokens["news_only"])).status_code == 422
    assert client.get("/v1/news/context", params={"at": at, "symbol": "INFY"},
                      headers=auth(tokens["search_only"])).status_code == 403
