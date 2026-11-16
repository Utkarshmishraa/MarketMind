"""T-2838 (finish the modular cleanup: one trades HTTP client rule): ONE rule for where the trades service answers.

Ideas, broker, jobs and backtest tools reached trades through eight copies of ``os.getenv("TRADE_TRACKER_URL",
"http://127.0.0.1:8002")`` (some stripping blanks or the trailing slash, one with no default at all). The one rule is
``shared.contracts.trades_client.base_url()`` with its ``URL_ENV`` and ``DEFAULT_URL``. This guard fails when any other
non-test Python file in core/ or scripts/ names the env variable or the loopback default URL as a string (docstrings and
comments are prose), so a copy cannot come back. The broker's System page link table names the trades docs URL as a
link, not a read (ALLOWED_URL). Old code: eight files outside the owner named the env, nine the default URL.
"""
from __future__ import annotations

import ast

from .index import ROOT, _docstring_ids, _walk

OWNER = "core/shared/contracts/trades_client.py"
ENV = "TRADE_TRACKER_URL"
DEFAULT = "http://127.0.0.1:8002"
SCAN = ("core", "scripts")
# the System page's link table (Service APIs: the trades docs and its front-door path), shown to the owner, never read
ALLOWED_URL = {"core/broker/src/controllers/system_controller.py"}


def literal_lines(text: str, needle: str) -> list[int]:
    """Lines where a string constant (an f-string part too) equals or contains ``needle``; docstrings are prose."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    docs = _docstring_ids(tree)
    return sorted({node.lineno for node in ast.walk(tree) if isinstance(node, ast.Constant)
                   and isinstance(node.value, str) and needle in node.value and id(node) not in docs})


def _hits(needle: str) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for base in SCAN:
        for rel, path in _walk(ROOT, base, {".py"}):
            if "/tests/" in f"/{rel}" or rel == OWNER:
                continue
            lines = literal_lines(path.read_text(encoding="utf-8", errors="replace"), needle)
            if lines:
                out[rel] = lines
    return out


def test_only_the_owner_names_the_trades_url_env():
    found = _hits(ENV)
    assert not found, ("read the trades base URL through shared.contracts.trades_client.base_url(), never a copy of "
                       "the env rule (T-2838):\n" + "\n".join(f"{r}: lines {n}" for r, n in sorted(found.items())))


def test_only_the_owner_names_the_trades_default_url():
    found = {rel: lines for rel, lines in _hits(DEFAULT).items() if rel not in ALLOWED_URL}
    assert not found, ("use shared.contracts.trades_client.DEFAULT_URL / base_url() (T-2838):\n"
                       + "\n".join(f"{r}: lines {n}" for r, n in sorted(found.items())))


def test_the_allowed_link_table_still_names_it():
    gone = [rel for rel in ALLOWED_URL if rel not in _hits(DEFAULT)]
    assert not gone, f"delete these ALLOWED_URL entries (the file no longer names {DEFAULT}): {gone}"


def test_the_owner_itself_is_seen_and_prose_is_skipped():
    owner = (ROOT / OWNER).read_text(encoding="utf-8")
    assert literal_lines(owner, ENV) and literal_lines(owner, DEFAULT)   # the scan cannot pass by seeing nothing
    source = '''"""TRADE_TRACKER_URL in a docstring is prose."""
import os
A = os.getenv("TRADE_TRACKER_URL", "http://127.0.0.1:8002")
# os.getenv("TRADE_TRACKER_URL") in a comment
B = f"{A or 'http://127.0.0.1:8002'}/api/runtime"
'''
    assert literal_lines(source, ENV) == [3] and literal_lines(source, DEFAULT) == [3, 5]


def test_the_one_rule_reads_the_env_on_every_call(monkeypatch):
    import sys
    if str(ROOT / "core") not in sys.path:
        sys.path.insert(0, str(ROOT / "core"))
    from shared.contracts import trades_client as tc
    monkeypatch.delenv(ENV, raising=False)
    assert tc.base_url() == tc.DEFAULT_URL == DEFAULT
    monkeypatch.setenv(ENV, " http://trades:8002/ ")
    assert tc.base_url() == "http://trades:8002"
    monkeypatch.setenv(ENV, "  ")
    assert tc.base_url() == ""
