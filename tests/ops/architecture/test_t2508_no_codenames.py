"""T-2508 (owner 31 Oct 2026): the product is MarketMind; the old codenames "MIA" and "AIAD" never reach a user.

Every string a core service or the ai service can send (Python string constants: not docstrings, not comments, not log
calls) is scanned for MIA or AIAD as a word. Names that only CONTAIN them stay (MIA_RULE, AIAD_CLIENT_TOKEN, the
``aiad`` package, ``mia`` fields): they are data, env or code identifiers, not words. The web's own strings are guarded
by core/web/tests/t2508-no-codenames.test.js.

ALLOWED lists the stored or data identifiers that must keep the old value, each with its reason. It only shrinks: an
entry that no longer matches a string fails. Never weaken this guard to pass: say what the thing is in plain words."""
from __future__ import annotations

import ast
import re
import sys

from .index import ROOT

WORD = re.compile(r"\b(?:MIA|AIAD|Orchestrator|Signal [Ee]ngine)\b")
SCOPE = ("core", "ai/src")
LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical", "log"}

# (repo path, full-string pattern) -> why the value stays
ALLOWED = {
    ("ai/src/aiad/knowledge/intake.py", r"Orchestrator HTTP evidence"):
        "the stored knowledge-source provenance label; changing it would split existing source records",
    ("core/backtest/tools/promote.py", r"MIA"):
        "the stored `system` value of a labelled scoreboard trade (MIA vs REFERENCE); old reports and promotions read it",
    ("core/backtest/tools/scoreboard.py", r"MIA"):
        "the same stored `system` value, written into the scoreboard JSON and filtered on",
    ("ai/src/aiad/api/app.py", r"MIA"):
        "a machine error `code` of the streamed answer events (the connector failed), not text; clients key on it",
    ("ai/src/aiad/storage/db.py", r"AIAD"):
        "the AI service's data folder name on disk (LOCALAPPDATA/AIAD); renaming it would orphan the stored data",
    ("ai/src/aiad/news/store.py", r"(?s)\s*CREATE TABLE IF NOT EXISTS news_items.*"):
        "the news store's SQL schema (a SQL comment inside it); it is stored in sqlite_master, never shown",
    ("ai/src/aiad/intelligence/safety.py",
     r"MIA's signal was BUY\.|MIA does not tell you to buy or sell\.|MIA opened a SELL idea at 10:20\.|"
     r"MIA would only buy in LIVE mode; it is in SHADOW\.|Users ask whether to buy; MIA does not answer that\.|"
     r"MIA's buy idea at 24500 hit target 1\.|The user wanted to buy; MIA blocked the idea\.|"
     r"MIA raised a buy signal at 9:30\."):
        "the advice filter's reviewed exception sentences (8 Oct review, rows in ai/tests/data/advice_corpus.json); "
        "matched exactly, never shown",
}


def _visible_strings(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    hidden = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                hidden.add(id(first.value))
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            hidden.add(id(node.value))
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if name in LOG_CALLS:
                hidden.update(id(sub) for sub in ast.walk(node))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in hidden:
            yield node.lineno, node.value


def _sources():
    for top in SCOPE:
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if "/tests/" in rel or path.name == "conftest.py" or "node_modules" in rel:
                continue
            yield rel, path


def scan():
    hits, used = [], set()
    for rel, path in _sources():
        for line, text in _visible_strings(path):
            if not WORD.search(text):
                continue
            key = next((k for k in ALLOWED if k[0] == rel and re.fullmatch(k[1], text)), None)
            if key:
                used.add(key)
            else:
                hits.append(f"{rel}:{line}: {text[:120]!r}")
    return hits, used


def test_no_codename_in_a_served_string():
    hits, _ = scan()
    assert not hits, "Retired product or service name in a string a service sends; say what it is in plain words:\n" + "\n".join(hits)


def test_allowed_entries_still_apply():
    _, used = scan()
    stale = sorted(set(ALLOWED) - used)
    assert not stale, f"ALLOWED entries that match nothing any more (delete them): {stale}"
    assert all(len(why) > 40 for why in ALLOWED.values())


def test_the_scan_sees_a_codename(tmp_path, monkeypatch):
    # the guard is not blind: a served string with the codename is found, a docstring, a log line and an identifier are not
    mod = tmp_path / "core" / "x.py"
    mod.parent.mkdir(parents=True)
    mod.write_text('"""MIA docstring."""\nimport logging\nlogging.info("AIAD log")\n'
                   'LABEL = "MIA rule stop"\nKEY = "MIA_RULE"\nENV = "AIAD_CLIENT_TOKEN"\n', encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    hits, _ = scan()
    assert hits == ["core/x.py:4: 'MIA rule stop'"]


def test_the_scan_sees_retired_service_names(tmp_path, monkeypatch):
    mod = tmp_path / "core" / "x.py"
    mod.parent.mkdir(parents=True)
    mod.write_text('LABEL = "Orchestrator unavailable"\nOTHER = "Signal engine unavailable"\n'
                   'TITLE = "Signal Engine unavailable"\nKEY = "orchestrator_evidence"\n', encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    hits, _ = scan()
    assert len(hits) == 3
    assert all("unavailable" in hit for hit in hits)


# T-2599 (owner 1 Nov: the daily reliability card listed "Decisions" and "Server"): a map from a telemetry service id to
# the name a service SENDS uses today's service names (broker, ideas, trades, market-data), never the retired ones.
TELEMETRY_IDS = {"ORCHESTRATOR", "SERVER", "INSIGHT_DATA", "TRACKER"}
RETIRED_SERVICE_NAME = re.compile(r"(?i)decisions|server|orchestrator|tracker|insight(?: data)?")


def scan_service_names():
    hits = []
    for rel, path in _sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if (isinstance(key, ast.Constant) and key.value in TELEMETRY_IDS and isinstance(value, ast.Constant)
                        and isinstance(value.value, str) and RETIRED_SERVICE_NAME.fullmatch(value.value)):
                    hits.append(f"{rel}:{node.lineno}: {key.value} -> {value.value!r}")
    return hits


def test_no_retired_service_name_is_served_for_a_telemetry_id():
    hits = scan_service_names()
    assert not hits, ("A telemetry service id maps to a retired name; use broker / ideas / trades / market-data "
                      "(shared.observability.ops_minutes.BUDGET_SERVICES):\n" + "\n".join(hits))


def test_the_service_name_scan_sees_a_retired_name(tmp_path, monkeypatch):
    mod = tmp_path / "core" / "x.py"
    mod.parent.mkdir(parents=True)
    mod.write_text('LABELS = {"ORCHESTRATOR": "Decisions", "SERVER": "Server", "TRACKER": "trades"}\n', encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert scan_service_names() == ["core/x.py:1: ORCHESTRATOR -> 'Decisions'", "core/x.py:1: SERVER -> 'Server'"]
