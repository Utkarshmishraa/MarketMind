"""Regression tests for multi-line secret redaction in ToolRunner (found in Claude's review of AI-034)."""
from datetime import UTC, datetime, timedelta

import pytest

from aiad.security.redact import REDACTED, redact_preserving_lines
from aiad.tools.runner import ToolRequest, ToolRunner

BODY = "MIIEowIBAAKCAQEAxyz987secretkeybody"
KEY = "-----BEGIN RSA PRIVATE KEY-----\n" + "\n".join(f"{BODY}{i}" for i in range(6)) + "\n-----END RSA PRIVATE KEY-----\n"


def make(tmp_path, content):
    (tmp_path / "notes.txt").write_text(content, encoding="utf-8")
    runner = ToolRunner()
    exp = datetime.now(UTC) + timedelta(minutes=5)
    grant = runner.issue_grant(task_id="t", root=tmp_path, expires_at=exp)

    def run(**kw):
        return runner.run(ToolRequest(task_id="t", grant_id=grant.grant_id, deadline=exp, **kw))
    return run


def test_preserving_redaction_keeps_line_count_and_hides_body():
    text = "a\n" + KEY + "b\n"
    out = redact_preserving_lines(text)
    assert BODY not in out and out.count("\n") == text.count("\n")
    assert out.splitlines()[0] == "a" and out.splitlines()[-1] == "b"


def test_unterminated_key_block_is_redacted_to_end():
    out = redact_preserving_lines("x\n-----BEGIN PRIVATE KEY-----\n" + BODY + "\nmore\n")
    assert BODY not in out and "more" not in out and out.startswith("x")


@pytest.mark.parametrize(("start", "end"), [(1, None), (3, 5), (4, 4), (2, 9), (6, 7)])
def test_line_ranges_never_leak_key_body(tmp_path, start, end):
    run = make(tmp_path, "intro\n" + KEY + "outro\n")
    r = run(operation="read_file", path="notes.txt", start_line=start, end_line=end)
    assert r.status == "ok" and BODY not in r.output


def test_line_numbers_stay_valid_after_redaction(tmp_path):
    run = make(tmp_path, "intro\n" + KEY + "outro\n")
    last = run(operation="read_file", path="notes.txt", start_line=9)
    assert "outro" in last.output  # the line after the key block is still line 9


def test_text_search_does_not_leak_key_body(tmp_path):
    run = make(tmp_path, "intro\n" + KEY + "outro\n")
    assert BODY not in run(operation="text_search", path=".", query="MIIEow").output
    assert BODY not in run(operation="text_search", path=".", query="secretkeybody").output


def test_single_line_secret_patterns_still_redacted_in_ranges(tmp_path):
    run = make(tmp_path, "ok\npassword=hunter2hunter2\nend\n")
    r = run(operation="read_file", path="notes.txt", start_line=2, end_line=2)
    assert "hunter2" not in r.output and REDACTED in r.output
