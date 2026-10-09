"""`marketmind ban-list`: parsing and validation follow the Batch-page panel (client/lib/ban-list.js) and the
Orchestrator's rules (orchestrator/ban_list.py); the POST goes to the Orchestrator over loopback."""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parent / "mia"))
import ban_list_cli as bl  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
NSE = "Securities in Ban For Trade Date 06-OCT-2026:\n1,AMBUJACEM\n2,BANDHANBNK\n3,SAIL\n"


def test_nse_csv_text_gives_symbols_and_the_header_date():
    p = bl.parse_text(NSE)
    assert p["symbols"] == ["AMBUJACEM", "BANDHANBNK", "SAIL"] and p["header_date"] == date(2026, 10, 6) and not p["invalid"]


@pytest.mark.parametrize("text", ["sail, ambujacem bandhanbnk", "SAIL\nAMBUJACEM\nBANDHANBNK", "SAIL;AMBUJACEM;BANDHANBNK"])
def test_plain_lists(text):
    assert bl.parse_text(text)["symbols"] == ["SAIL", "AMBUJACEM", "BANDHANBNK"]


def test_comments_and_duplicates_are_ignored():
    p = bl.parse_text("# paste below\n\nSAIL\nSAIL\n# end\nM&M\nBAJAJ-AUTO")
    assert p["symbols"] == ["SAIL", "M&M", "BAJAJ-AUTO"]


def test_none_means_an_explicit_empty_list():
    assert bl.parse_text("# NSE lists none\nNONE\n")["none"] is True
    payload, _ = bl.build_payload("NONE", date(2026, 10, 6), datetime.now(IST))
    assert payload == {"symbols": [], "as_of": "2026-10-06", "source": "MANUAL"}


@pytest.mark.parametrize("text", ["SAIL sail$", "SAIL 123", "SAIL " + "A" * 33, "SAIL SA!IL"])
def test_invalid_input_is_refused_and_nothing_is_built(text):
    payload, msg = bl.build_payload(text, date(2026, 10, 6), datetime.now(IST))
    assert payload is None and "valid symbol" in msg


def test_empty_or_comment_only_input_is_refused():
    for text in ("", "# only comments\n\n"):
        payload, msg = bl.build_payload(text, None, datetime.now(IST))
        assert payload is None and "No symbols" in msg


def test_too_many_symbols_refused():
    text = " ".join(f"S{i}" for i in range(501))
    payload, msg = bl.build_payload(text, date(2026, 10, 6), datetime.now(IST))
    assert payload is None and "Too many" in msg


def test_symbols_and_none_together_refused():
    payload, msg = bl.build_payload("SAIL", date(2026, 10, 6), datetime.now(IST), none_flag=True)
    assert payload is None and "Nothing was loaded" in msg


def test_the_trade_date_comes_from_the_nse_header_then_the_next_trading_day():
    assert bl.build_payload(NSE, None, datetime(2026, 10, 5, 10, 0, tzinfo=IST))[0]["as_of"] == "2026-10-06"
    # no header: the list pasted on Monday evening is for Tuesday
    assert bl.build_payload("SAIL", None, datetime(2026, 10, 5, 18, 0, tzinfo=IST))[0]["as_of"] == "2026-10-06"


@pytest.mark.parametrize("now,expected", [
    (datetime(2026, 10, 6, 10, 0, tzinfo=IST), date(2026, 10, 6)),    # Tuesday morning: today
    (datetime(2026, 10, 6, 16, 0, tzinfo=IST), date(2026, 10, 7)),    # after the cutoff: next trading day
    (datetime(2026, 10, 9, 18, 0, tzinfo=IST), date(2026, 10, 12)),   # Friday evening: skips the weekend
    (datetime(2026, 10, 19, 18, 0, tzinfo=IST), date(2026, 10, 21)),  # Monday evening: Tuesday 20 Oct is a holiday
])
def test_target_date(now, expected):
    assert bl.target_date(now) == expected


def test_load_posts_to_the_loopback_orchestrator_with_source_manual(tmp_path, monkeypatch, capsys):
    sent = {}
    monkeypatch.setattr(bl, "http_json", lambda url, body=None, timeout=15: sent.update(url=url, body=body) or (200, {"set": 3, "as_of": "2026-10-06"}))
    f = tmp_path / "ban.txt"
    f.write_text(NSE, encoding="utf-8-sig")
    assert bl.main(["load", "--file", str(f)]) == 0
    assert sent["url"].startswith("http://127.0.0.1:8001/") and sent["body"]["source"] == "MANUAL"
    assert sent["body"]["symbols"] == ["AMBUJACEM", "BANDHANBNK", "SAIL"] and sent["body"]["as_of"] == "2026-10-06"
    assert "F&O BAN LIST: LOADED" in capsys.readouterr().out


def test_mutating_cli_request_uses_the_local_api_token(monkeypatch):
    captured = {}

    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self): return b'{"ok":true}'

    def fake_urlopen(request, timeout):
        captured["headers"] = {key.lower(): value for key, value in request.header_items()}
        return Response()

    monkeypatch.setenv("MARKETMIND_API_TOKEN", "fixture-api-token")
    monkeypatch.setattr(bl.urllib.request, "urlopen", fake_urlopen)
    bl.http_json(bl.URL, {"symbols": ["SAIL"]})

    assert captured["headers"]["x-marketmind-api-token"] == "fixture-api-token"


def test_load_invalid_never_posts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bl, "http_json", lambda *a, **k: pytest.fail("must not post"))
    f = tmp_path / "ban.txt"
    f.write_text("SAIL bad$symbol", encoding="utf-8")
    assert bl.main(["load", "--file", str(f)]) == 2
    assert "F&O BAN LIST: NOT LOADED" in capsys.readouterr().out


def test_the_orchestrator_accepts_what_the_cli_builds():
    from orchestrator.ban_list import normalise_symbols
    payload, _ = bl.build_payload(NSE, None, datetime(2026, 10, 5, 10, 0, tzinfo=IST))
    assert normalise_symbols(payload["symbols"]) == payload["symbols"]


def test_fetch_reports_not_loaded_when_nse_stays_silent(monkeypatch, capsys):
    monkeypatch.setattr(bl, "loaded_dates", lambda: ({}, ""))
    ran = []
    assert bl.cmd_fetch(datetime(2026, 10, 6, 10, 0, tzinfo=IST), runner=lambda cmd, **k: ran.append(cmd)) == 1
    assert ran == [["systemctl", "start", "mia-ban-list.service"]] and "F&O BAN LIST: NOT LOADED" in capsys.readouterr().out
