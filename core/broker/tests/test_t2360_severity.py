"""T-2360: the Development page's parser reads a ticket's severity (impact) from the title marker right after the
priority ("P2 · S2 · ..."), with its plain words; a ticket without one has none. Fails on the old parser (no field)."""
from src.services.development_workspace import SEVERITY_WORDS, parse_tracker, split_severity

BOARD = """# Tasks
| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | P1 · S1 · Desk shows a stale quote as live | Claude | TODO | SIMULATED |
| T-002 | P2 · Charts wait for the cache | Codex | IN REVIEW | SIMULATED |
| T-003 | S3 · Footer words | Claude | TODO | SIMULATED |
| T-004 | P3 · S3 bucket naming (no marker: no separator) | Claude | TODO | SIMULATED |
"""


def test_severity_is_read_from_the_title_marker_with_its_words():
    rows = {r["id"]: r for r in parse_tracker(BOARD)}
    assert (rows["T-001"]["severity"], rows["T-001"]["severity_word"]) == ("S1", "trading data, money or safety")
    assert rows["T-002"]["severity"] is None and rows["T-002"]["severity_word"] is None
    assert rows["T-003"]["severity"] == "S3"
    assert rows["T-004"]["severity"] is None
    assert rows["T-001"]["title"] == "P1 · S1 · Desk shows a stale quote as live"   # the title is kept as written


def test_split_severity_keeps_the_priority_prefix_and_the_rest():
    assert split_severity("P2 · S2 · Trades page") == ("P2 · ", "S2", "Trades page")
    assert split_severity("P0 - s1 - x") == ("P0 - ", "S1", "x")
    assert split_severity("Plain title") == ("", None, "Plain title")
    assert set(SEVERITY_WORDS) == {"S1", "S2", "S3"}
