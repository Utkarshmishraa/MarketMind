"""T-2908: the after-close chain's GIFT NIFTY score job (one market-data POST per session; no network here)."""
from __future__ import annotations

import httpx

from jobs import gift_nifty as job
from jobs.jobs import load_settings


def _transport(body: dict, seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, dict(request.url.params), request.headers.get("X-MarketMind-Caller")))
        return httpx.Response(200, json=body)
    return httpx.MockTransport(handler)


def test_the_score_mode_posts_the_session_and_counts_the_reads():
    seen: list = []
    rows = [{"slot": "night", "status": "SCORED"}, {"slot": "morning", "status": "UNSCORED"},
            {"slot": "preopen", "status": "SCORED"}]
    code, out = job.run(_transport({"status": "SCORED", "detail": "2 of 3 reads scored", "rows": rows}, seen),
                        score="2026-11-05")
    assert seen == [("POST", job.SCORE_PATH, {"session": "2026-11-05"}, "jobs")]      # the bulk Kite lane
    assert (code, out["scored"], out["reads"]) == (0, 2, 3)
    assert job.run(_transport({"status": "SKIPPED", "detail": "Kite not logged in"}, []), score="2026-11-05")[0] == \
        job.NO_LOGIN


def test_every_session_is_scored_by_the_after_close_chain():
    j = next(j for j in load_settings().jobs if j.name == "gift_nifty_score")
    assert (j.module, j.args, j.catch_up, j.trading_days_only, j.kite_heavy) == \
        ("jobs.gift_nifty", ("--score", "{session}"), "each", True, True)
