"""T-3801: builds core/web/tests/fixtures/t3801-research.json, the Research tabs' Vitest fixture, from the REAL writers
and reads (the jump-risk job and router, fundamentals.view and the companies router) on the Python tests' fixed data,
so the web tests never run on a hand-made shape (a fake with the wrong keys failed a job live on 16 Nov).
test_t3801_research_routes.py checks the committed file equals a fresh build.

    python -m ideas.tests.t3801_web_fixture            # (WSL venv, from core) rewrites the fixture
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[2] / "web" / "tests" / "fixtures" / "t3801-research.json"
FIXED_CONFIG = {"enabled": True, "ai_extract": True, "news_stream": {"enabled": True},
                "companies": [{"nse_symbol": n, "name": n, "ir_page": None} for n in ("BEL", "HAL")],
                "sources": {"ai_filings": {"enabled": True}, "bse_announcements": {"enabled": True}}}


def build(tmp: Path) -> dict:
    import ideas.tomorrow_watchlist as tw
    from backtest.quant import jump_risk as jr
    from backtest.quant.jump import MertonParams, simulate_returns
    from fundamentals import view
    from fundamentals.tests import test_t3801_view as tv
    from ideas import companies_router
    from ideas.ideas.store import IdeaStore
    from ideas.jump_risk import job
    from ideas.jump_risk import router as jrouter
    from ideas.jump_risk.store import JumpRiskStore
    from ideas.tests import test_t3801_jump_risk as tj

    store = IdeaStore(tmp / "ideas.sqlite3", "LIVE")
    store.initialize()
    store.upsert_daily_bars("NIFTY_50", tj.series(300, 1, jump_at=280))
    store.upsert_daily_bars("RELIANCE", tj.series(300, 2, jump_at=150, gap=0.97))
    store.upsert_daily_bars("TINY", tj.series(60, 3)[:-1] + [tj.series(300, 3)[-1]])
    saved, tw.fno_names = tw.fno_names, (lambda: {"RELIANCE", "TINY"})
    out = JumpRiskStore(tmp / "j.sqlite3")
    try:
        job.run("2026-11-17", tj.NOW, store, tj.CFG, out, bars_of=lambda k: (store.daily_bars(k), "ideas day store"),
                left_out_of=lambda sym, seg: tj.SPLIT.get(sym, {}))
    finally:
        tw.fno_names = saved
    status = {"job": "jump_risk", "last_session": "2026-11-17", "last_status": "SUCCESS",
              "last_finished_at": "2026-11-17T11:02:00+00:00",
              "last_result": "Jump risk 2026-11-17: 3 names, 2 measured, 1 with not enough day bars",
              "next_run_at": "2026-11-18T16:00+05:30"}
    jump = jrouter.read(JumpRiskStore(out.path, read_only=True), status)
    never = {**status, "last_session": None, "last_status": None, "last_finished_at": None, "last_result": None}
    jump_empty = jrouter.read(JumpRiskStore(tmp / "none" / "j.sqlite3", read_only=True), never)
    # the model block exactly as merton_p returns it on a long series (what NIFTY shows live with 10 years of bars)
    rets = simulate_returns(MertonParams.physical(0.1, 0.115, 25.0, -0.0034, 0.022), 1 / 252, 2700, seed=1)
    px, long = 100.0, []
    for i, r in enumerate(rets):
        px *= math.exp(r)
        long.append({"session": (date(2016, 1, 1) + timedelta(days=i)).isoformat(), "open": px, "close": px})
    model_long = jr.merton_p(long, bootstrap=8)

    fpath = tv.fill(tmp / "f.sqlite3")
    # raw scheduler words as the batch state holds them: they must never reach the screen (the web test checks)
    statuses = [{**never, "job": "fundamentals_refresh", "last_session": "2026-11-16", "last_status": "FAILED",
                 "last_finished_at": "2026-11-16T19:06:31+00:00", "last_result": "exit code 1: KeyError: 'id'"},
                {**never, "job": "fundamentals_news", "last_session": "2026-11-16", "last_status": "DEFERRED",
                 "last_result": "not_before day_bars_final not reached"}]
    statuses_empty = [{**never, "job": "fundamentals_refresh"}, {**never, "job": "fundamentals_news"}]
    needs = view.owner_needs(FIXED_CONFIG)   # a fixed config: never the live fundamentals.yaml
    companies = companies_router.list_view(view.companies(fpath), statuses, needs)
    company = {"label": "INFORMATION ONLY", **view.company("BEL", fpath)}
    companies_empty = companies_router.list_view(view.companies(tmp / "none.sqlite3"), statuses_empty, needs)

    body = {"_doc": "T-3801: built by core/ideas/tests/t3801_web_fixture.py from the real writers and reads; regenerate, never hand-edit",
            "jump": jump, "jump_empty": jump_empty, "model_long": model_long,
            "companies": companies, "company": company, "companies_empty": companies_empty}

    return rounded(json.loads(json.dumps(body, sort_keys=True, default=str)))


def rounded(value):
    """Floats to 6 significant figures: the fixture and its check never depend on the last bits of a fit."""
    if isinstance(value, float):
        return float(f"{value:.6g}")
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [rounded(v) for v in value]
    return value


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        FIXTURE.write_text(json.dumps(build(Path(tmp)), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"written {FIXTURE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
