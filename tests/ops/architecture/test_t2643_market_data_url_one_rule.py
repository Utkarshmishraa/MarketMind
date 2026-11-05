"""T-2643 (service responsibility audit, 6 Nov 2026): ONE rule for where market-data answers.

Every service reads market-data over HTTP (owners.yaml kite_market_rest / candles: market-data is the one data layer).
Its base URL was resolved by 14 copies of ``os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")`` in broker,
ideas, jobs, trades, collector and backtest, three of them stripping blanks and the others not, some guarded by the ideas
loopback check and some not. The one rule is ``shared.contracts.market_data_client.base_url()`` (its env name
``BASE_URL_ENV`` and default ``DEFAULT_URL``); ideas wraps it once in ``ideas.loopback_url.market_data_url`` (the
SSRF guard). This guard fails when any other non-test Python file names the env variable ``INSIGHT_DATA_BASE_URL`` as a
string (a getenv copy, a constant naming it, a warning name), so a new copy cannot come back.

The same for market-data's instrument list: broker, ideas and the shared client each built the URL
``/api/market/instruments/{exchange}`` and checked its body (provider KITE, the exchange, a row list) in their own words.
``market_data_client.instruments_url`` / ``instrument_rows`` are the one URL and the one body check; any other non-test
string naming that path fails (market-data itself serves it; ai is its own image without core/shared). Likewise the
Kite history read ``/api/market/historical/{token}/{interval}`` (8 hand-built URLs): ``market_data_client.historical_url``.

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


INSTRUMENTS_PATH = "/api/market/instruments"
HISTORY_PATH = "/api/market/historical/"
PATHS = (INSTRUMENTS_PATH, HISTORY_PATH)
# market-data serves both routes; ai's image holds ai/ only (no core/shared to import), so it keeps its one reader
URL_ALLOWED_DIR, URL_ALLOWED_FILE = "core/market_data/", "ai/src/aiad/news/universe.py"
# the history URL's shrink-only copies (file -> follow-up), same reasons as EXCEPTIONS
HISTORY_EXCEPTIONS = {
    "core/collector/warmup.py": "T-2643 follow-up F1 (collector: market_data_client.historical_url, off-market deploy)",
    "core/backtest/core/data.py": "T-2643 follow-up F1 (backtest: same change)",
    "core/backtest/staged_replay.py": "T-2643 follow-up F1 (backtest: same change)",
}


def path_lines(text: str, paths: tuple[str, ...] = (INSTRUMENTS_PATH,)) -> list[int]:
    """Lines where a string (an f-string part too) names one of ``paths``; docstrings / comments are prose."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    docs = _docstring_ids(tree)
    return sorted({node.lineno for node in ast.walk(tree) if isinstance(node, ast.Constant)
                   and isinstance(node.value, str) and any(p in node.value for p in paths) and id(node) not in docs})


def _path_hits(path: str) -> dict[str, list[int]]:
    out = {}
    for base in SCAN:
        for rel, file in _walk(ROOT, base, {".py"}):
            if "/tests/" in f"/{rel}" or rel in (OWNER, URL_ALLOWED_FILE) or rel.startswith(URL_ALLOWED_DIR):
                continue
            lines = path_lines(file.read_text(encoding="utf-8", errors="replace"), (path,))
            if lines:
                out[rel] = lines
    return out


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


def test_only_the_owner_builds_the_instrument_list_url():
    found = [f"{rel}: lines {lines}" for rel, lines in sorted(_path_hits(INSTRUMENTS_PATH).items())]
    assert not found, ("read market-data's instrument list through market_data_client.instruments_url / "
                       "instrument_rows (the one URL and body check, T-2643):\n" + "\n".join(found))


def test_only_the_owner_builds_the_history_url():
    hits = _path_hits(HISTORY_PATH)
    found = [f"{rel}: lines {lines}" for rel, lines in sorted(hits.items()) if rel not in HISTORY_EXCEPTIONS]
    assert not found, ("build market-data's history URL with market_data_client.historical_url (T-2643):\n"
                       + "\n".join(found))
    gone = [rel for rel in HISTORY_EXCEPTIONS if rel not in hits]
    assert not gone, f"delete these T-2643 history exceptions (the file no longer builds the URL): {gone}"


def test_the_path_scan_sees_f_strings_and_skips_prose():
    source = '''"""GET /api/market/instruments/NFO in a docstring is prose."""
base = "x"
A = f"{base}/api/market/instruments/{1}"
# f"{base}/api/market/instruments/NSE" in a comment
B = "/api/market/instruments/NSE"
'''
    assert path_lines(source) == [3, 5]
    owner = (ROOT / OWNER).read_text(encoding="utf-8")
    assert path_lines(owner) and path_lines(owner, (HISTORY_PATH,))
    assert path_lines('x = f"{b}/api/market/historical/{t}/minute"\n', PATHS) == [1]


def test_the_one_body_check():
    import sys
    import pytest
    if str(ROOT / "core") not in sys.path:
        sys.path.insert(0, str(ROOT / "core"))
    from shared.contracts import market_data_client as mdc
    good = {"provider": "KITE", "exchange": "NFO", "instruments": [{"instrument_token": 1}]}
    assert mdc.instrument_rows(good, "nfo") == [{"instrument_token": 1}]
    for bad in (None, [], {**good, "provider": "NSE"}, {**good, "exchange": "NSE"}, {**good, "instruments": None}):
        with pytest.raises(ValueError):
            mdc.instrument_rows(bad, "NFO")
