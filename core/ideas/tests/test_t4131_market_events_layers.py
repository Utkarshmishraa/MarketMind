"""T-4131: market_events in layers (controller -> service -> repository, shapes in dto), behaviour unchanged.

The controllers (cli, combined_oi) only parse and print; the service decides; the repository is the only reader and
writer of the files. Fails on the old code: market_events.dto / repository / service / mwpl_service did not exist
(store.py held shapes, files and rules together; cli.py held the download; combined_oi.py its command and its job)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from market_events import cli, combined_oi, dto, repository, service

AT = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)


def event(**kw) -> dict:
    return {"event_type": "RESULTS", "symbol": "TCS", "date": "2026-11-20", "title": "Q2 results", "source_url": "u",
            "known_at": "2026-11-10T09:00:00+05:30", "fetched_at": "2026-11-10T09:00:00+05:30", **kw}


def test_dto_rules_convert_and_identify_without_io():
    assert dto.to_date("2026-11-20T23:00:00+00:00") == date(2026, 11, 20)
    assert dto.to_date(datetime(2026, 11, 19, 20, 0, tzinfo=timezone.utc)) == date(2026, 11, 20)   # IST day
    assert dto.to_datetime("2026-11-20").isoformat() == "2026-11-20T00:00:00+05:30"
    assert dto.event_key(event()) == ("RESULTS", "TCS", "2026-11-20")
    assert dto.event_key(event(event_type="CORP_ACTION", title="Bonus")) == ("CORP_ACTION", "TCS", "2026-11-20", "Bonus")
    assert dto.event_identity(event()) == ("RESULTS", "TCS", "q2 results")
    assert dto.event_identity(event(event_type="FO_BAN")) is None
    with pytest.raises(ValueError, match="title"):
        dto.validate({k: v for k, v in event().items() if k != "title"})


def test_the_repository_writes_whole_files_and_reads_bad_ones_as_missing(tmp_path):
    store = repository.EventStore(tmp_path / "ev")
    assert store.read("nse_fo_ban") is None and store.sources() == [] and store.status() == []
    store.write("nse_fo_ban", {"source": "nse_fo_ban", "status": "OK", "events": [event()]})
    assert store.read("nse_fo_ban")["events"] == [event()]
    assert not list((tmp_path / "ev").glob("*.tmp"))
    (tmp_path / "ev" / "broken.json").write_text("{not json", encoding="utf-8")
    assert store.read("broken") is None
    assert [r["source"] for r in store.status()] == ["broken", "nse_fo_ban"]


def test_the_service_keeps_the_last_good_events_on_a_failure(tmp_path):
    store = repository.EventStore(tmp_path)
    good = service.record_success(store, "nse_board_meetings", [event()], attempted_at=AT, source_url="u")
    assert good["status"] == "OK" and len(good["events"]) == 1
    failed = service.record_failure(store, "nse_board_meetings", "HTTP 403 " + "x" * 400, attempted_at=AT,
                                    source_url="u")
    assert failed["status"] == "UNAVAILABLE" and failed["events"] == good["events"]
    assert failed["last_success_at"] == good["last_success_at"] and len(failed["error"]) == 300


def config_file(tmp_path, monkeypatch) -> None:
    path = tmp_path / "market_events.yaml"
    path.write_text("sources: {}\n", encoding="utf-8")
    monkeypatch.setenv("MARKET_EVENTS_CONFIG", str(path))
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path / "store"))


def test_the_cli_status_and_list_answer_through_the_service(tmp_path, monkeypatch, capsys):
    config_file(tmp_path, monkeypatch)
    service.record_success(repository.EventStore(tmp_path / "store"), "nse_board_meetings", [event()],
                           attempted_at=AT, source_url="u")
    assert cli.main(["status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert [(r["source"], r["status"], r["events"]) for r in status] == [("nse_board_meetings", "OK", 1)]
    assert cli.main(["list", "--from", "2026-11-19", "--to", "2026-11-21", "--as-of", "2026-11-11"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [(r["symbol"], r["sources"]) for r in rows] == [("TCS", ["nse_board_meetings"])]
    assert cli.main(["list", "--from", "2026-11-19", "--to", "2026-11-21", "--as-of", "2026-11-09"]) == 0
    assert json.loads(capsys.readouterr().out) == []   # not yet known on the 9th: no look-ahead


def test_the_combined_oi_command_only_hands_over_to_its_service(tmp_path, monkeypatch, capsys):
    config_file(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(combined_oi, "run", lambda config, session: seen.append(session) or
                        (1, {"status": "UNAVAILABLE", "reason": "combined OI download is not a zip file"}))
    monkeypatch.setattr("shared.observability.client.configure", lambda name: type("T", (), {"close": lambda s: None})())
    assert combined_oi.main(["--session", "2026-11-18"]) == 1
    assert seen == [date(2026, 11, 18)]
    assert capsys.readouterr().out.strip() == "nse_combined_oi: UNAVAILABLE (combined OI download is not a zip file)"
