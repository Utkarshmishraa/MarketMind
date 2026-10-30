"""T-2493 (docs/reviews/2026-10-31-rag-research.md F, J-9): the AI library (AIAD's knowledge search, RAG) never decides.

"Nothing in the decision path reads the library" was true in code but not enforced. This guard follows every MIA
decision module (idea scanning, gates, risk and sizing, alerts, the tracker, the signal engine, replay and strategy
research) through its imports inside MIA and fails when one of them reaches the library:
- by text: the knowledge routes (``/v1/knowledge``), Ask (``/v1/ask``), the library-reading desk task
  (``"answer_question"``), MIA's knowledge client, or the AIAD library functions;
- by import: an AIAD knowledge / library / Ask module, MIA's knowledge client, or an Orchestrator module that calls AIAD
  for text (``aiad_text``, ``desk_ai_router``, ``ask_evidence_router``).

EXPLANATION lists the few decision-area files allowed to reach it, each because it only EXPLAINS a result to the
trader and its answer goes back to the screen, never into a decision; NOT_REACHING lists modules on the import path that
load an AI client but do not read the library. Both only shrink (an entry that no longer applies fails). Never weaken
this guard to pass: move the call to an explanation route, or add a reasoned entry for the owner to review."""
from __future__ import annotations

import fnmatch
import re

from .index import ROOT, index, module_name
from .source_scan import code_lines

DECISION_SCOPE = ("mia/orchestrator/ideas/*", "mia/orchestrator/alerts/*", "mia/orchestrator/alert_*.py",
                  "mia/orchestrator/*risk*.py", "mia/orchestrator/*gate*.py", "mia/orchestrator/guardrails.py",
                  "mia/orchestrator/exposure.py", "mia/orchestrator/inbox.py", "mia/orchestrator/paper_ledger.py",
                  "mia/trade_tracker/*", "mia/signal_engine/*", "mia/replay_lab/*", "mia/strategy_lab/*")
# route modules among them are explanation endpoints only if listed below; everything else in scope decides or feeds
LIBRARY_TEXT = re.compile(r"/v1/knowledge|/v1/ask\b|[\"']answer_question[\"']|\bknowledge_client\b|"
                          r"\bsearch_knowledge\s*\(|\bfind_documents\s*\(")
LIBRARY_MODULES = ("aiad.knowledge", "aiad.intelligence.library", "aiad.intelligence.ask", "aiad.intelligence.runner",
                   "src.services.knowledge_client", "orchestrator.aiad_text", "orchestrator.desk_ai_router",
                   "orchestrator.ask_evidence_router")

EXPLANATION = {
    "mia/orchestrator/ideas/router/idea_review.py":
        "GET /ideas/{id}/review?narrative=true: AIAD's grounded Q&A explains a closed idea's computed review to the "
        "trader (answer_question); the text is returned on the review screen and stored nowhere the engine reads",
}
NOT_REACHING = {
    "mia/orchestrator/aiad_validation.py":
        "the advisory idea check calls market/explain_decision (AIAD runner._run_text; only answer_question reads the "
        "library) and imports aiad_text only for the client token; its verdict never changes the idea or its alert "
        "(ideas/store.py)",
}
# the explanation routes outside the decision scope that DO call the library (named so a rename is noticed)
EXPLANATION_ROUTES = {
    "mia/orchestrator/desk_ai_router.py": "Desk explain / ask / debrief (answer_question): text on the Desk only",
    "mia/orchestrator/ask_evidence_router.py": "Ask MarketMind: the facts card's news (/v1/knowledge/search) and the "
                                               "checked answer (/v1/ask); read-only, on the Ask page only",
}


def _in(rel: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(rel, p) for p in patterns)


def _text_hits(rel: str) -> list[str]:
    return [f"{rel}:{n}" for n, code in code_lines(ROOT / rel) if LIBRARY_TEXT.search(code)]


def _library_loads(rel: str, f) -> list[str]:
    return sorted(m for m in f.loads if any(m == lib or m.startswith(lib + ".") for lib in LIBRARY_MODULES))


def reaching() -> dict[str, list[str]]:
    """Decision-scope files (and the MIA modules they load) that reach the library, with the evidence."""
    idx = index()
    by_module = {module_name(rel): rel for rel in idx.py if rel.startswith("mia/")}
    stack = [rel for rel in idx.py if _in(rel, DECISION_SCOPE)]
    seen: set[str] = set()
    found: dict[str, list[str]] = {}
    while stack:
        rel = stack.pop()
        if rel in seen or rel in EXPLANATION or rel in NOT_REACHING:
            continue
        seen.add(rel)
        f = idx.py[rel]
        why = _text_hits(rel) + [f"loads {m}" for m in _library_loads(rel, f)]
        if why:
            found[rel] = why
        stack.extend(by_module[m] for m in f.loads if m in by_module)
    return found


def test_no_decision_gate_sizing_or_alert_module_reaches_the_ai_library():
    bad = reaching()
    assert not bad, ("MIA decision code reaches the AI library (RAG never decides; docs/reviews/2026-10-31-rag-research"
                     ".md F): move the call to an explanation route, or add a reasoned EXPLANATION entry for the "
                     "owner to review:\n" + "\n".join(f"{rel}: {', '.join(why)}" for rel, why in sorted(bad.items())))


def test_the_allow_lists_still_apply_and_only_shrink():
    idx = index()
    for rel in EXPLANATION:
        assert _in(rel, DECISION_SCOPE), f"{rel} is not decision code any more: delete its EXPLANATION entry"
        assert _text_hits(rel) or _library_loads(rel, idx.py[rel]), f"{rel} no longer reaches the library: delete it"
    for rel in NOT_REACHING:
        assert rel in idx.py and _library_loads(rel, idx.py[rel]), f"{rel} loads no AI client any more: delete it"
        assert not _text_hits(rel), f"{rel} now calls the library itself; it cannot stay in NOT_REACHING"
    for rel in EXPLANATION_ROUTES:
        assert not _in(rel, DECISION_SCOPE) and _text_hits(rel) + _library_loads(rel, idx.py[rel]), rel
    assert len(EXPLANATION) + len(NOT_REACHING) <= 2   # measured 31 Oct 2026; lower it when an entry goes


def test_the_scope_is_the_real_decision_path_and_the_checker_sees_each_form():
    idx = index()
    for rel in ("mia/orchestrator/ideas/service.py", "mia/orchestrator/ideas/risk_gate.py",
                "mia/orchestrator/ideas/store.py", "mia/orchestrator/alerts/service.py", "mia/orchestrator/alert_budget.py"):
        assert rel in idx.py and _in(rel, DECISION_SCOPE), rel
    for line in ('await client.get(f"{base}/v1/knowledge/search")', 'body = {"task": "answer_question"}',
                 "from src.services import knowledge_client", "out = search_knowledge(q)", "find_documents(s, sym)",
                 'r = await c.post(f"{base}/v1/ask", json=b)'):
        assert LIBRARY_TEXT.search(line), line
    for line in ("def explain_decision(d):", '"/v1/intelligence/analyze"', "knowledge_clientele = 1"):
        assert not LIBRARY_TEXT.search(line), line
