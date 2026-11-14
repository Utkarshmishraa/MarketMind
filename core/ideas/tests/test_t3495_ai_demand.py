"""T-3495 (owner 13 Nov 2026: "ai should go down with stack; only up when required or used"): every AI text request of
the ideas service leaves the host watchdog one small use mark (ai-demand.json in the restart-requests folder), at most
once a minute; the watchdog starts ai and Ollama for it (tests/ops/test_t3495_ai_on_use.py). Temp folders, a fixed
clock; no AI service, no network."""
import asyncio
import json
from datetime import datetime, timezone

import pytest

from ideas import ai_demand, aiad_text

NOW = datetime(2026, 11, 14, 10, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _fresh():
    ai_demand.reset()
    yield
    ai_demand.reset()


def test_one_mark_a_minute_whole_file_with_its_time(tmp_path):
    ticks = iter([100.0, 130.0, 161.0])
    clock = lambda: next(ticks)   # noqa: E731
    assert ai_demand.note(tmp_path, monotonic=clock, now=lambda: NOW) is True
    assert json.loads((tmp_path / ai_demand.DEMAND_FILE).read_text(encoding="utf-8")) == {
        "schema": ai_demand.SCHEMA, "at": NOW.isoformat()}
    assert ai_demand.note(tmp_path, monotonic=clock, now=lambda: NOW) is False   # 30 s later: not again
    assert ai_demand.note(tmp_path, monotonic=clock, now=lambda: NOW) is True    # 61 s later
    assert sorted(p.name for p in tmp_path.iterdir()) == [ai_demand.DEMAND_FILE]   # no temp file left


def test_no_folder_configured_writes_nothing_and_a_failed_write_never_fails_the_request(tmp_path, monkeypatch):
    monkeypatch.delenv("MARKETMIND_RESTART_REQUESTS_DIR", raising=False)
    assert ai_demand.note() is False
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    assert ai_demand.note(blocker / "sub") is False


def test_an_ai_request_marks_the_use_even_when_the_ai_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKETMIND_RESTART_REQUESTS_DIR", str(tmp_path))
    monkeypatch.setattr(aiad_text, "_cfg", lambda: ("http://ai.invalid:8766", "token"))
    monkeypatch.setattr(aiad_text, "runtime_off", lambda: True)   # the AI rests: the old code sent nothing and said off
    with pytest.raises(aiad_text.AiadUnavailable):
        asyncio.run(aiad_text._analyze({"capability": "explain"}))
    assert (tmp_path / ai_demand.DEMAND_FILE).is_file()
