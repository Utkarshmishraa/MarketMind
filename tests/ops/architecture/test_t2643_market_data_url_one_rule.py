"""T-2643 (service responsibility audit, 6 Nov 2026): ONE rule for where market-data answers.

Every service reads market-data over HTTP (owners.yaml kite_market_rest / candles: market-data is the one data layer).
Its base URL was resolved by 14 copies of ``os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")`` in broker,
ideas, jobs, trades, collector and backtest, three of them stripping blanks and the others not, some guarded by the ideas
loopback check and some not. The one rule is ``shared.contracts.market_data_client.base_url()`` (its env name
``BASE_URL_ENV`` and default ``DEFAULT_URL``); ideas wraps it once in ``ideas.loopback_url.market_data_url`` (the
SSRF guard). This guard fails when any other non-test Python file names the env variable ``INSIGHT_DATA_BASE_URL`` as a
string (a getenv copy, a constant naming it, a warning name), so a new copy cannot come back.

EXCEPTIONS is SHRINK-ONLY: an entry whose literal is gone fails too (delete it). Never add a file to pass: call
``market_data_client.base_url()``. Old code: 14 files outside the owner named it.
"""
from __future__ import annotations

import ast

from .index import ROOT, _docstring_ids, _walk

OWNER = "core/shared/contracts/market_data_client.py"
ENV = "INSIGHT_DATA_BASE_URL"
SCAN = ("core", "ai", "scripts")
# file -> (reason, ticket that removes it)
EXCEPTIONS = {
    "core/collector/service.py": ("collector capture code changes only by its own off-market deploy (T-2123); "
                                  "three reads of the same env rule (warm-up, contract bars, lease reads)",
                                  "T-2643 follow-up F1 (collector: use market_data_client.base_url)"),
    "core/backtest/staged_replay.py": ("core/backtest was edited by another agent on 6 Nov (option pricing benchmark); "
                                       "left for its next change", "T-2643 follow-up F1 (backtest: same change)"),
}


def literal_lines(text: str) -> list[int]:
    """Lines where ``text`` names the env variable as a plain string (docstrings and comments are prose, not reads)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    docs = _docstring_ids(tree)
    return sorted(node.lineno for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and node.value == ENV and id(node) not in docs)


def _hits() -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for base in SCAN:
        for rel, path in _walk(ROOT, base, {".py"}):
            if "/tests/" in f"/{rel}" or rel == OWNER:
                continue
            lines = literal_lines(path.read_text(encoding="utf-8", errors="replace"))
            if lines:
                out[rel] = lines
    return out


def test_only_the_owner_names_the_market_data_url_env():
    found = {rel: lines for rel, lines in _hits().items() if rel not in EXCEPTIONS}
    assert not found, ("read market-data's base URL through shared.contracts.market_data_client.base_url() (ideas: "
                       "ideas.loopback_url.market_data_url), never a copy of the env rule (T-2643):\n"
                       + "\n".join(f"{rel}: lines {lines}" for rel, lines in sorted(found.items())))


def test_every_exception_still_names_it():
    hits = _hits()
    gone = [rel for rel in EXCEPTIONS if rel not in hits]
    assert not gone, f"delete these T-2643 exceptions (the file no longer names {ENV}): {gone}"


def test_the_owner_itself_is_seen():
    """The scan sees the owner's own constant: the guard cannot pass by scanning nothing."""
    assert len(literal_lines((ROOT / OWNER).read_text(encoding="utf-8"))) == 1


def test_the_scan_finds_each_copy_and_skips_prose():
    source = '''"""Docstring naming INSIGHT_DATA_BASE_URL is prose."""
import os
A = os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").rstrip("/")
B = "INSIGHT_DATA_BASE_URL"
def f():
    """INSIGHT_DATA_BASE_URL in a docstring."""
    return os.environ.get('INSIGHT_DATA_BASE_URL')
# os.getenv("INSIGHT_DATA_BASE_URL") in a comment
C = "see INSIGHT_DATA_BASE_URL"
'''
    assert literal_lines(source) == [3, 4, 7]


def test_the_one_rule_reads_the_env_on_every_call(monkeypatch):
    import sys
    if str(ROOT / "core") not in sys.path:
        sys.path.insert(0, str(ROOT / "core"))
    from shared.contracts import market_data_client as mdc
    monkeypatch.delenv(ENV, raising=False)
    assert mdc.base_url() == mdc.DEFAULT_URL == "http://127.0.0.1:8004"
    monkeypatch.setenv(ENV, " http://market-data:8004/ ")
    assert mdc.base_url() == "http://market-data:8004"
    monkeypatch.setenv(ENV, "  ")
    assert mdc.base_url() == ""
