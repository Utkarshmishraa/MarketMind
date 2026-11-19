"""T-367 (security scope docs/reviews/2026-10/t490-t367-security-scope.md, "ai least privilege"): core's ai client was
created with no capability list, which ai reads as EVERY capability (aiad.security.clients.capability_allowed), future
ones included. `Run-Docker.ps1 aiad-token` now gives it an explicit list. This test lists every core -> ai call
(server, ideas, the web's knowledge/ask and Start AI relays through the server, the jobs intake) and proves each
capability it needs is in that list, and that the list holds nothing core does not call."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN_DOCKER = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
# T-2159 (Structure B A1): the knowledge routes are in api/knowledge_routes.py, registered by app.py create_app
AIAD_APP = "\n".join((ROOT / "ai" / "src" / "aiad" / "api" / name).read_text(encoding="utf-8")
                     for name in ("app.py", "knowledge_routes.py", "pullback_routes.py",
                                  "second_opinion_routes.py", "model_rounds_routes.py", "channel_routes.py"))
SOURCES = ("*.py", "*.ts", "*.tsx", "*.js", "*.mjs")
SKIP = re.compile(r"(^|/)(tests?|__tests__|node_modules|\.next)(/|$)")
PATH_RE = re.compile(r"/v1/[a-z][a-z_/{}]*")

# ai path -> the capability its route checks (None: client token only, no capability check)
ROUTES = {
    "/v1/knowledge/documents": "knowledge/publish",    # core POSTs documents; the GET listing has no capability check
    "/v1/knowledge/search": "knowledge/search",
    "/v1/knowledge/purge": "knowledge/purge",
    "/v1/knowledge/intake": "knowledge/intake",
    "/v1/knowledge/refresh": "knowledge/intake",   # T-2143: the after-close index refresh, the intake's grant and lock
    "/v1/news/embed": "knowledge/intake",   # T-3119: the after-close news vectors, the jobs client's run grant
    "/v1/news": "news/read",
    "/v1/news/items/{item_id}": "news/read",
    "/v1/news/items/{key}/briefing": "news/read",   # T-3109: a story's briefing for the News drawer
    "/v1/news/briefings/watch": "knowledge/intake",   # T-3109: the symbols whose stories are briefed ahead, the run grant
    "/v1/news/releases": "news/read",   # T-3611: actual release times for market_events release_actuals
    "/v1/news/events/{event_id}": "news/read",   # T-3611 step 8: one event view (the News page, the quick view)
    "/v1/news/exposure": "news/read",   # T-3611 step 8: one instrument's exposure links (the quick view)
    "/v1/news/drishti/intelligence": "news/read",   # T-4119: News > Drishti, every Drishti measure (stored data, 0 credits)
    "/v1/news/drishti/reads": "news/read",   # T-4119: the stock / index-member sentiment reads and company facts (ideas/news_sentiment.py, mood)
    "/v1/news/event_classes": "news/read",   # T-3749: the measured past effect of each kind of official filing (News)
    "/v1/news/context": "news/read",   # T-3611 step 5: an alert's news context at its sent time (ideas/alerts/news_context.py)
    "/v1/news/known_before": "news/read",   # T-3611 step 7: the event studies' known-before snapshots (backtest/event_studies.py)
    "/v1/news/filings": "news/read",   # company research intake: a symbol's stored exchange filings (fundamentals/intake.py)
    "/v1/news/extract": "knowledge/intake",   # company research: one filing's facts, the jobs client's run grant (fundamentals/job.py)
    "/v1/news/extractions": "news/read",   # T-3747: News › Insights' extracted facts of the watch names (ideas/mood/service.py)
    "/v1/news/sources": "news/read",   # T-3738: each feed's health for the official-source alert (ideas/alerts/news_sources.py)
    "/v1/news/symbols": "news/read",   # T-2778: the Desk's advisory "stock in play" counts (ideas/news_in_play.py)
    "/v1/model/warm": "model/warm",
    "/v1/ask": "market/answer_question",   # T-2450 Ask MarketMind: the Desk answer capability, checked per sentence
    "/v1/ask/stream": "market/answer_question",   # T-2458: the same answer streamed sentence by sentence
    # owner 7 Nov 2026: the pullback read (trades/pullback_read.py) and its after-close score (jobs/pullback_outcomes.py)
    "/v1/pullback/reads": "market/pullback_read", "/v1/pullback/due": "market/pullback_read",
    "/v1/pullback/outcomes": "market/pullback_read", "/v1/pullback/eval": "market/pullback_read",
    # T-3651: the second opinion's score (ideas/alerts/second_opinion.py) and its weekly retrain (ideas/second_opinion_job.py)
    "/v1/second_opinion/score": "market/second_opinion", "/v1/second_opinion/train": "market/second_opinion",
    "/v1/second_opinion/model": "market/second_opinion",
    "/v1/second_opinion/explain": "market/second_opinion",   # T-3656: the Round 3 explainer on an alert (desk_ai_explain.py)
    # T-4238 (owner 19 Nov 2026): the channel watch's relay (ideas/channel_router.py): the Chrome extension's messages in, the owner's card out
    "/v1/channel/posts": "channel/ingest", "/v1/channel/window": "channel/read", "/v1/channel/ideas": "channel/read",
    "/v1/channel/report": "channel/read", "/v1/channel/status": "channel/read",
    "/v1/knowledge/metrics": None, "/v1/operations/jobs": None, "/v1/operations/summary": None, "/v1/model": None,
    "/v1/model/rounds": None,   # T-3650: the AI page's training rounds (read-only, client guard only, like /v1/model)
    "/v1/health": None, "/v1/intelligence/status": None, "/v1/intelligence/jobs/{job_id}": None,
    "/v1/intelligence/analyze": "BODY",   # the capability is the body's domain/task (INTELLIGENCE below)
}
# every intelligence request core sends: (file, the request text that names it, capability)
INTELLIGENCE = [
    ("core/broker/src/services/ai_gateway.py", '"domain": "text", "task": "generate"', "text/generate"),
    ("core/ideas/ai_text.py", '"domain": "text", "task": "generate"', "text/generate"),
    ("core/ideas/ai_text.py", '"task": "answer_question"', "market/answer_question"),
    ("core/ideas/ai_validation.py", '"domain": "market", "task": "explain_decision"', "market/explain_decision"),
]


def granted() -> list[str]:
    m = re.search(r"\$aiadMiaCapabilities = @\((.*?)\)", RUN_DOCKER, re.S)
    assert m, "Run-Docker.ps1 must define $aiadMiaCapabilities"
    return re.findall(r"'([^']+)'", m.group(1))


def mia_calls() -> set[str]:
    found = set()
    for pattern in SOURCES:
        for f in (ROOT / "core").rglob(pattern):
            rel = f.relative_to(ROOT).as_posix()
            if not SKIP.search(rel):
                found.update(PATH_RE.findall(f.read_text(encoding="utf-8", errors="replace")))
    return found


def test_every_mia_call_to_aiad_is_listed():
    unknown = mia_calls() - set(ROUTES)
    assert not unknown, f"a new core -> AI service call: map it to its capability in ROUTES (and the grant list): {unknown}"


def test_the_route_table_matches_aiad():
    for path, cap in ROUTES.items():
        if cap in (None, "BODY"):
            continue
        assert f'require_capability(client, "{cap}")' in AIAD_APP, (path, cap)
    assert 'require_capability(client, f"{req.domain}/{req.task}")' in AIAD_APP


ROUTE_RE = re.compile(r'@app\.(?:get|post|put|delete)\("(/v1/[^"]*)"')


def _ai_route_blocks() -> dict[str, list[str]]:
    """T-4174: each route ai registers (path with {names} as {}) -> the source of every handler registered on it, from
    its decorator to the next one."""
    marks = list(ROUTE_RE.finditer(AIAD_APP))
    blocks: dict[str, list[str]] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(AIAD_APP)
        blocks.setdefault(re.sub(r"\{[^}]*\}", "{}", m.group(1)), []).append(AIAD_APP[m.start():end])
    return blocks


def test_every_listed_call_reaches_a_registered_route_that_checks_its_capability():
    """The table above was checked for the capability's NAME anywhere in ai's source (the previous test), so a route that
    was renamed or removed, or whose handler dropped its check while another handler kept the name, still passed."""
    blocks = _ai_route_blocks()
    for path, cap in ROUTES.items():
        handlers = blocks.get(re.sub(r"\{[^}]*\}", "{}", path))
        assert handlers, f"{path}: ai registers no such route"
        if cap not in (None, "BODY"):
            assert any(f'require_capability(client, "{cap}")' in h for h in handlers), f"{path}: no handler checks {cap}"


def test_every_needed_capability_is_granted_and_nothing_more():
    for file, needle, _ in INTELLIGENCE:
        assert needle in (ROOT / file).read_text(encoding="utf-8"), (file, needle)
    needed = {c for p, c in ROUTES.items() if c not in (None, "BODY") and p in mia_calls()}
    needed |= {cap for _, _, cap in INTELLIGENCE}
    grant = granted()
    assert len(grant) == len(set(grant)) and not any(c.endswith("/*") for c in grant), "explicit capabilities only"
    assert set(grant) == needed, f"missing {needed - set(grant)}, not called {set(grant) - needed}"


def test_the_client_is_created_and_kept_with_the_list():
    assert "client add mia --description 'core in Docker (T-795)' @capabilityArgs" in RUN_DOCKER
    assert "ai-router client set mia @capabilityArgs" in RUN_DOCKER   # an existing token keeps working, list applied
