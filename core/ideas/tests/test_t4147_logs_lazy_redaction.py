"""T-4147 (19 Nov 2026 triage: GET /api/ideas/operations/logs?q= over 6 hours took 17 s on the live app, 20,005 rows scanned).

Root cause: every one of the window's rows was given its owner wording and redacted again (every string of its data) before the
service, level and search filters were applied, although the page shows 200 rows at most. Now a row is redacted and worded only
when it is shown or when the raw row holds the search text (the search still runs on the redacted text, so a secret is never
found by its own value). Counting calls, fixed clock, fixture database; no services, no network."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pytest

from shared.observability import settings
from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository

NOW = datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc)
SECRET = "sEcReT-abc123-zz9"
ROWS = 400


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("MARKET_TELEMETRY_URL", "http://127.0.0.1:9/never")
    settings.reload()
    handlers = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = handlers
    settings.reload()


@pytest.fixture
def ops(tmp_path):
    operations = Operations(Repository(tmp_path / "orchestrator.sqlite3"), {})
    for i in range(ROWS):
        message = f"Kite read slow for token {i}"
        if i in (7, 123, 301):
            message += " needle"
        operations.accept({"event_id": f"e{i}", "service": "ORCHESTRATOR", "event": "application_log",
                           "timestamp": (NOW - timedelta(seconds=i)).isoformat(),
                           "data": {"level": "WARNING", "logger": "ideas.api", "message": message,
                                    "fields": {"duration_ms": i, "route": "/api/x"}}})
    operations.accept({"event_id": "s1", "service": "SERVER", "event": "application_log",
                       "timestamp": (NOW - timedelta(seconds=500)).isoformat(),
                       "data": {"level": "ERROR", "logger": "broker.kite", "message": f"login failed access_token={SECRET}"}})
    operations.writer.flush()
    return operations


class _Counter:
    def __init__(self, monkeypatch):
        self.words = self.redactions = 0
        real_words, real_redact = logs.words_of, logs.redact_text

        def words(event, data):
            self.words += 1
            return real_words(event, data)

        def redact(value, limit=None):
            self.redactions += 1
            return real_redact(value, limit)
        monkeypatch.setattr(logs, "words_of", words)
        monkeypatch.setattr(logs, "redact_text", redact)


def _read(ops, tmp_path, **kw):
    return logs.read(ops.store.connect, tmp_path, now=NOW, since="6h", **kw)


def test_a_page_of_five_rows_words_and_redacts_only_what_it_shows(ops, tmp_path, monkeypatch):
    count = _Counter(monkeypatch)
    model = _read(ops, tmp_path, limit=5)
    assert len(model["items"]) == 5 and model["matched"] >= ROWS and model["scanned"] >= ROWS
    assert count.words <= 5 + 20, f"old: the wording was built for every row of the window ({count.words})"
    assert count.redactions < ROWS, f"old: every string of every row was redacted ({count.redactions})"
    assert all(row["words"] is not None or row["message"] for row in model["items"])
    assert sum(sum(per.values()) for per in model["counts"].values()) == model["scanned"]   # counts still cover every row


def test_a_search_redacts_only_the_rows_that_hold_its_text_and_finds_the_same_rows(ops, tmp_path, monkeypatch):
    count = _Counter(monkeypatch)
    model = _read(ops, tmp_path, q="needle")
    assert model["matched"] == 3 and sorted(r["message"].split()[-2] for r in model["items"]) == ["123", "301", "7"]
    assert count.redactions < 60, f"old: all {ROWS} rows were redacted for one search ({count.redactions})"
    none = _read(ops, tmp_path, q="no-such-text")
    assert none["matched"] == 0 and none["items"] == []


def test_a_secret_is_still_never_found_by_its_own_value_and_the_redaction_marker_is_searchable(ops, tmp_path):
    assert _read(ops, tmp_path, q=SECRET.lower())["matched"] == 0
    assert SECRET not in str(_read(ops, tmp_path, q="login failed"))
    marked = _read(ops, tmp_path, q="redacted")
    assert marked["matched"] == 1 and marked["items"][0]["service"] == "broker"
    assert _read(ops, tmp_path, q="access_token=[redacted]")["matched"] == 1


def test_the_service_and_level_filters_still_apply_before_the_page(ops, tmp_path):
    model = _read(ops, tmp_path, limit=3, level="WARN", service="ideas")
    assert {r["service"] for r in model["items"]} == {"ideas"} and len(model["items"]) == 3
    assert model["matched"] == ROWS - 1 and all(r["owner_level"] in ("WARN", "ALERT") for r in model["items"])
