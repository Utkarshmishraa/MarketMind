import json
from datetime import date

import httpx
import pytest

from aiad.intelligence.connectors.mia import MiaConnector
from aiad.reference import archive, compare, daily, ledger
from aiad.storage.db import connect, migrate

DAY = date(2026, 10, 2)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def alert(**kw):
    base = {"symbol": "belrise", "event": "target hit", "session": "2026-10-02",
            "alert_at": "2026-10-02T10:41:00+05:30", "published": {"return_pct": 3.1}}
    base.update(kw)
    return ledger.ReferenceAlert.model_validate(base)


# ---- ledger ----

def test_alert_is_normalised_and_stored_once(conn):
    a = alert()
    assert a.symbol == "BELRISE" and a.event == "TARGET_HIT"
    assert ledger.add_alert(conn, a) is True
    assert ledger.add_alert(conn, alert()) is False  # same content: not stored twice
    assert len(ledger.alerts_for(conn, DAY)) == 1


@pytest.mark.parametrize("bad", [{"symbol": "../etc"}, {"symbol": ""}, {"event": "x"}, {"session": "tomorrow"},
                                 {"source": "other"}])
def test_invalid_alerts_are_rejected(bad):
    with pytest.raises(ValueError):
        alert(**bad)


def test_naive_time_is_dropped_not_guessed():
    assert alert(alert_at="2026-10-02T10:41:00").alert_at is None


def test_credential_like_content_is_refused(conn):
    with pytest.raises(ValueError):
        ledger.add_alert(conn, alert(published={"api_key": "x"}))


def test_import_counts_bad_records_and_survives_bad_files(conn, tmp_path):
    f = tmp_path / "ref.json"
    f.write_text(json.dumps({"alerts": [
        {"symbol": "AZAD", "event": "TARGET_HIT", "session": "2026-09-30", "published": {"return_pct": 3.17}},
        {"symbol": "AZAD", "event": "TARGET_HIT", "session": "2026-09-30", "published": {"return_pct": 3.17}},
        {"symbol": "!!", "event": "EXIT", "session": "2026-09-30"},
        "junk", 7]}), "utf-8")
    assert ledger.import_file(conn, f) == {"added": 1, "duplicate": 1, "unreadable": 3}
    for content in ("{not json", "[]x", json.dumps({"alerts": "nope"})):
        g = tmp_path / "bad.json"
        g.write_text(content, "utf-8")
        assert ledger.import_file(conn, g)["unreadable"] == 1
    assert ledger.import_file(conn, tmp_path / "missing.json")["unreadable"] == 1


# ---- archive: optional, never fatal ----

def test_no_archive_configured_is_reported_not_fatal(monkeypatch):
    monkeypatch.delenv("AIAD_ARCHIVE_DIR", raising=False)
    st = archive.status()
    assert not st.configured and not st.available


def test_archive_copies_and_verifies_an_image(tmp_path):
    img = tmp_path / "shot.png"
    img.write_bytes(b"\x89PNG fake image bytes")
    root = tmp_path / "drive"
    digest, where, note = archive.archive_image(img, "2026-10-02", root)
    assert note == "archived" and where and (root / "reference" / "2026-10-02" / f"{digest}.png").exists()
    assert archive.archive_image(img, "2026-10-02", root)[1] == where  # repeat is harmless


def test_archive_that_is_full_or_unusable_degrades_to_a_note(tmp_path, monkeypatch):
    img = tmp_path / "shot.png"
    img.write_bytes(b"abc")
    monkeypatch.setattr(archive.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    digest, where, note = archive.archive_image(img, "d", tmp_path / "drive")
    assert where is None and "full" in note and len(digest) == 64
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert archive.archive_image(img, "d", blocker / "sub")[1] is None  # cannot create a directory there


def test_archive_refuses_non_images_and_huge_files(tmp_path):
    (tmp_path / "a.exe").write_bytes(b"x")
    with pytest.raises(ValueError):
        archive.archive_image(tmp_path / "a.exe", "d", tmp_path)
    big = tmp_path / "big.png"
    big.write_bytes(b"x")
    big_limit = archive.MAX_IMAGE_BYTES
    archive.MAX_IMAGE_BYTES = 0
    try:
        with pytest.raises(ValueError):
            archive.archive_image(big, "d", tmp_path)
    finally:
        archive.MAX_IMAGE_BYTES = big_limit


def test_pending_screenshots_are_kept_but_never_used_for_comparison(conn):
    assert ledger.add_pending_image(conn, "a" * 64, None, DAY) is True
    assert ledger.add_pending_image(conn, "a" * 64, None, DAY) is False
    assert ledger.alerts_for(conn, DAY) == []
    assert ledger.counts(conn) == {"PENDING_TRANSCRIPTION": 1}


# ---- comparison ----

def ref(symbol, event, at=None):
    return {"symbol": symbol, "event": event, "alert_at": at}


def idea(symbol, entry, status="OPEN", events=()):
    return {"symbol": symbol, "entry_at": entry, "status": status,
            "events": [{"type": t, "at": entry} for t in events]}


def test_comparison_classifies_every_symbol():
    refs = [ref("AAA", "TARGET_HIT", "2026-10-02T10:00:00+05:30"), ref("BBB", "EXIT"), ref("CCC", "TARGET_HIT"),
            ref("DDD", "CONVERTED")]
    ideas = [idea("AAA", "2026-10-02T10:12:00+05:30", events=["TARGET_1_HIT"]),
             idea("BBB", "2026-10-02T11:00:00+05:30", events=["TARGET_1_HIT"]),
             idea("EEE", "2026-10-02T11:00:00+05:30"),
             idea("DDD", "2026-10-02T11:00:00+05:30")]
    out = compare.compare_session(DAY, refs, ideas)
    rows = {r["symbol"]: r for r in out["rows"]}
    assert rows["AAA"]["verdict"] == "MATCHED" and rows["AAA"]["outcome"] == "agree"
    assert rows["AAA"]["mia_minus_reference_minutes"] == 12.0
    assert rows["BBB"]["outcome"] == "disagree"
    assert rows["CCC"]["verdict"] == "REFERENCE_ONLY" and rows["EEE"]["verdict"] == "MIA_ONLY"
    assert rows["DDD"]["outcome"] == "not_comparable"
    s = out["summary"]
    assert (s["matched"], s["reference_only"], s["mia_only"]) == (3, 1, 1)
    assert s["coverage"] == 0.75 and s["reliability"]["label"] == "insufficient"
    assert any("not ground truth" in n for n in out["notes"])


def test_ideas_from_other_days_and_naive_times_are_ignored():
    ideas = [idea("AAA", "2026-10-01T10:00:00+05:30"), idea("AAA", "2026-10-02T10:00:00"), idea("AAA", "garbage")]
    out = compare.compare_session(DAY, [ref("AAA", "EXIT")], ideas)
    assert out["rows"][0]["verdict"] == "REFERENCE_ONLY"


def test_session_boundary_uses_indian_time():
    late = idea("AAA", "2026-10-02T20:00:00+00:00")  # 01:30 on 3 Oct in India
    assert compare.compare_session(DAY, [ref("AAA", "EXIT")], [late])["rows"][0]["verdict"] == "REFERENCE_ONLY"


def test_empty_inputs_do_not_divide_by_zero():
    out = compare.compare_session(DAY, [], [])
    assert out["summary"]["coverage"] is None and out["rows"] == []


# ---- the daily job ----

def mia(handler):
    return MiaConnector("http://127.0.0.1:8001", transport=httpx.MockTransport(handler))


def ok_handler(request):
    assert request.method == "GET" and request.url.path == "/api/orchestrator/ideas"
    return httpx.Response(200, json={"items": [idea("BELRISE", "2026-10-02T10:50:00+05:30", events=["TARGET_1_HIT"]),
                                                {"symbol": "X", "token": "secret"}]})


def test_daily_with_no_reference_records_that_fact(conn):
    out = daily.run_daily(conn, DAY, mia(ok_handler))
    assert out["status"] == "NO_REFERENCE" and out["report"]["summary"] is None


def test_daily_compares_and_accumulates(conn):
    ledger.add_alert(conn, alert())
    out = daily.run_daily(conn, DAY, mia(ok_handler))
    assert out["status"] == "OK" and out["report"]["summary"]["matched"] == 1
    again = daily.run_daily(conn, DAY, mia(ok_handler))  # re-running does not double count
    assert again["cumulative"]["sessions"] == 1 and again["cumulative"]["reference_alerts"] == 1


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(500),
    lambda r: httpx.Response(200, json={"items": "x"}),
    lambda r: httpx.Response(200, content=b"<html>"),
    lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")),
])
def test_daily_survives_every_kind_of_mia_failure(conn, handler):
    ledger.add_alert(conn, alert())
    out = daily.run_daily(conn, DAY, mia(handler))
    assert out["status"] == "MIA_UNAVAILABLE" and out["report"]["summary"] is None
    assert conn.execute("SELECT status FROM reference_reports").fetchone()[0] == "MIA_UNAVAILABLE"


def test_daily_with_an_unusable_connector_is_recorded(conn):
    ledger.add_alert(conn, alert())
    assert daily.run_daily(conn, DAY, None)["status"] == "MIA_UNAVAILABLE"


# ---- API ----

def test_reference_api_records_compares_and_guards(tmp_path):
    from fastapi.testclient import TestClient

    from aiad.api.app import create_app

    db = tmp_path / "api.sqlite3"
    migrate(connect(db))
    app = create_app("tok", db_path=db, mia_url="http://127.0.0.1:8001", mia_transport=httpx.MockTransport(ok_handler))
    c = TestClient(app, base_url="http://127.0.0.1:8766")
    h = {"X-AIAD-Token": "tok"}
    for method, path in (("get", "/v1/reference/status"), ("post", "/v1/reference/daily"), ("post", "/v1/reference/alerts")):
        assert getattr(c, method)(path).status_code == 401
        assert getattr(c, method)(path, headers={**h, "Origin": "http://evil.example"}).status_code == 403
    body = {"symbol": "BELRISE", "event": "TARGET_HIT", "session": "2026-10-02", "published": {"return_pct": 3.1}}
    assert c.post("/v1/reference/alerts", headers=h, json=body).json() == {"recorded": True}
    assert c.post("/v1/reference/alerts", headers=h, json=body).json() == {"recorded": False}
    assert c.post("/v1/reference/alerts", headers=h, json={**body, "published": {"password": "x"}}).status_code == 422
    assert c.post("/v1/reference/alerts", headers=h, json={**body, "symbol": "../x"}).status_code == 422
    r = c.post("/v1/reference/daily?session=2026-10-02", headers=h).json()
    assert r["status"] == "OK" and r["report"]["summary"]["matched"] == 1
    assert c.post("/v1/reference/daily?session=oops", headers=h).status_code == 422
    st = c.get("/v1/reference/status", headers=h).json()
    assert st["alerts"] == {"TRANSCRIBED": 1} and st["cumulative"]["sessions"] == 1 and "detail" in st["archive"]


def test_empty_mia_idea_store_is_called_out_not_presented_as_a_miss(conn):
    ledger.add_alert(conn, alert())
    out = daily.run_daily(conn, DAY, mia(lambda r: httpx.Response(200, json={"items": []})))
    assert out["report"]["mia_ideas_pulled"] == 0
    assert any("not a measured miss" in n for n in out["report"]["notes"])
