"""T-4244 (live 19 Nov 2026: GET /api/ideas/backtest/view/research-rules 1.3 s against 500 ms): the tab's body is the 13 MB research
library (0.9 MB gzipped) and every read of an UNCHANGED library encoded it again (json.dumps, ~0.12 s holding the GIL) and
gzipped it again (level 9, ~0.27 s). Now the library's JSON text is kept by the identity of the value (the same object while
its source file is unchanged), and the compressed bytes of a big body are kept by the body's digest.
Counted work on fixed data, no timing: the old code encoded and compressed on every read."""
from __future__ import annotations

import asyncio
import json

import httpx
from fastapi import FastAPI
from starlette.middleware.gzip import GZipResponder

from ideas import backtest_view as bv, http_perf

SUMMARY = {"state": "CURRENT", "run": {"run_id": "r1", "finished_at": "2026-11-08T10:07:23+00:00"}, "shown_version": "v1",
           "freshness": {"state": "CURRENT", "stale": False, "covered_through": "2026-11-06"}, "recent": {"state": "OK"},
           "families": [], "recent_only_families": [], "closest_to_certified": {"cells": []}, "study_evidence": {"state": "OK"}}


def _library(rules: int = 3000) -> dict:
    """A library of the real shape (a state, a rules list of long dicts), big enough to be kept by the gzip layer."""
    return {"state": "OK", "session": "2026-11-19", "built_at": "2026-11-19T17:40:00+00:00", "fired": [],
            "rules": [{"name": f"RULE_{i}", "title": "a rule with a long title " * 4, "state": "OK",
                       "tiers": {f"5m|stop {j}": {"tier": "NO EDGE", "n": i + j, "cost_words": "gross edge against the cost a trade " * 3}
                                 for j in range(3)}} for i in range(rules)]}


def _get(app, path, headers=None):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            return await c.get(path, headers=headers or {})
    return asyncio.run(run())


def _app(tmp_path, research, wrap=False):
    view = bv.BacktestView(tmp_path / "t.sqlite3", None, summary=lambda: SUMMARY, research=research)
    api = FastAPI()
    api.include_router(bv.build_router(tmp_path / "t.sqlite3", view=view))
    return http_perf.SelectiveGZip(api, minimum_size=1024) if wrap else api


def test_the_library_is_encoded_once_while_it_is_the_same_value(tmp_path, monkeypatch):
    library = _library(40)
    encoded = []
    real = json.dumps
    monkeypatch.setattr(http_perf.json, "dumps", lambda obj, *a, **k: encoded.append(isinstance(obj, dict) and "rules" in obj) or real(obj, *a, **k))
    api = _app(tmp_path, lambda: library)
    first = _get(api, "/api/ideas/backtest/view/research-rules")
    second = _get(api, "/api/ideas/backtest/view/research-rules")
    assert first.status_code == second.status_code == 200
    assert encoded.count(True) == 1, "the library is encoded once for two reads of an unchanged library"
    assert first.json()["research_rules"] == library and second.json() == first.json()
    # the same bytes as encoding the whole body at once (the rest of the body is read afresh each time)
    assert second.content == http_perf.json_body(second.json()).body
    changed = _library(41)
    library_now = {"v": changed}
    api = _app(tmp_path, lambda: library_now["v"])
    _get(api, "/api/ideas/backtest/view/research-rules")
    library_now["v"] = {**changed, "session": "2026-11-20"}
    assert _get(api, "/api/ideas/backtest/view/research-rules").json()["research_rules"]["session"] == "2026-11-20"


def test_the_tab_sends_what_the_page_reads_and_keeps_it_per_library_value():
    """T-4362: the grading workings and per-year splits stay in the library; the page's figures and words are sent."""
    from ideas import backtest_view_parts as parts
    tier = {"tier": "SMALL EDGE", "primary": {"n": 40, "mean": 0.2, "t": 2.1, "years": {}}, "forward": {"n": 3, "mean": 0.1, "t": 0.4},
            "reasons": ["too few"], "neighbours_positive": "2/2", "cost_words": "gross +0.2", "checks": {"proven": []},
            "forward_cost_basis": "long words", "decay": {"state": "RECOVERED", "s": 1.0, "control": "CONTROL_X"}}
    library = {"state": "OK", "fired": [], "market_cells": [{"rule": "R", "line": "signal", "tier": "SMALL EDGE", "n": 9, "basis": "words"}],
               "rules": [{"name": "R", "title": "A rule", "lines": {"signal": {"years": {}}}, "tiers": {"signal": tier}},
                         {"name": "WAITING", "title": "No tiers yet", "state": "WAITING_BUDGET"}]}
    sent = parts.research_tab(library)
    assert sent is parts.research_tab(library), "the same library value gives the same object, so its bytes are kept"
    rule = sent["rules"][0]
    assert "lines" not in rule and "lines" in library["rules"][0], "the library itself is never changed"
    got = rule["tiers"]["signal"]
    assert got["primary"] == {"n": 40, "mean": 0.2, "t": 2.1} and got["forward"] == {"n": 3, "mean": 0.1, "t": 0.4}
    assert (got["reasons"], got["neighbours_positive"], got["cost_words"], got["decay"]) == (["too few"], "2/2", "gross +0.2", {"state": "RECOVERED", "s": 1.0})
    assert "checks" not in got and "forward_cost_basis" not in got
    assert sent["rules"][1] == library["rules"][1]
    assert sent["market_cells"] == [{"rule": "R", "line": "signal", "tier": "SMALL EDGE", "n": 9}]


def test_kept_json_is_json_body_byte_for_byte_and_falls_back_for_what_json_cannot_write():
    kept = http_perf.KeptJson("big")
    body = {"tab": "t", "big": {"é": [1, 2.5, None, "₹"], "n": {"deep": True}}, "after": {"x": 1}}
    assert kept.body(body).body == http_perf.json_body(body).body
    assert kept.body({"tab": "t", "big": "text"}).body == http_perf.json_body({"tab": "t", "big": "text"}).body   # not a dict or list
    from datetime import date
    odd = {"tab": "t", "big": {"day": date(2026, 11, 19)}}
    assert kept.body(odd).body == http_perf.json_body(odd).body
    assert kept.body(["not", "a", "dict"]).body == http_perf.json_body(["not", "a", "dict"]).body


def test_a_big_body_read_again_is_gzipped_once_and_reaches_the_client_unchanged(tmp_path, monkeypatch):
    http_perf._GZIP_KEPT.clear()
    compressed = []
    real = GZipResponder.apply_compression

    def spy(self, body, *, more_body):
        compressed.append(len(body))
        return real(self, body, more_body=more_body)
    monkeypatch.setattr(GZipResponder, "apply_compression", spy)
    library = _library()
    api = _app(tmp_path, lambda: library, wrap=True)
    heads = {"accept-encoding": "gzip"}
    first = _get(api, "/api/ideas/backtest/view/research-rules", heads)
    second = _get(api, "/api/ideas/backtest/view/research-rules", heads)
    assert first.headers["content-encoding"] == second.headers["content-encoding"] == "gzip"
    assert len(first.content) > 0 and first.content == second.content and first.json() == second.json()
    assert len([n for n in compressed if n > http_perf.GZIP_KEEP_MIN_BYTES]) == 1, compressed
    assert first.content[:2] == b'{"'   # httpx has decoded it
    # another body is compressed on its own; a small body is never kept
    other = _library(3100)
    api = _app(tmp_path, lambda: other, wrap=True)
    _get(api, "/api/ideas/backtest/view/research-rules", heads)
    assert len([n for n in compressed if n > http_perf.GZIP_KEEP_MIN_BYTES]) == 2
    assert len(http_perf._GZIP_KEPT) == 2
