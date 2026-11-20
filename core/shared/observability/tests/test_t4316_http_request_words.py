"""T-4316 (live review 20 Nov 2026): Logs warnings read only 'Http request' with no URL, status or reason. The request row's
own fields (method, path, status, duration) now make the sentence."""
from __future__ import annotations

from shared.observability import console_text


def test_a_request_row_says_which_request_and_how_it_ended():
    said = console_text.sentence("", "http_request", {"method": "GET", "path": "/api/ideas/desk/idea", "status": 503, "duration_ms": 2713.4})
    assert said == "A GET request to /api/ideas/desk/idea was answered 503 after 2713.4 ms"


def test_a_request_row_without_its_fields_does_not_print_braces():
    said = console_text.sentence("", "http_request", {})
    assert "{" not in said and "}" not in said
