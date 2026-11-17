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


def build(tmp: Path) -> dict:
    import ideas.tomorrow_watchlist as tw
    from backtest.quant import jump_risk as jr
    from backtest.quant.jump import MertonParams, simulate_returns
    from fundamentals import view
    from fundamentals.job import load_config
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
        job.run("2026-11-17", tj.NOW, store, tj.CFG, out, bars_of=lambda k: (store.daily_bars(k), "ideas day store"))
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
    model_long = jr.merton_p(long)

    fpath = tv.fill(tmp / "f.sqlite3")
    statuses = [{**never, "job": "fundamentals_refresh"}, {**never, "job": "fundamentals_news"}]
    needs = view.owner_needs(load_config())
    companies = companies_router.list_view(view.companies(fpath), statuses, needs)
    company = {"label": "INFORMATION ONLY", **view.company("BEL", fpath)}
    companies_empty = companies_router.list_view(view.companies(tmp / "none.sqlite3"), statuses, needs)

    body = {"_doc": "T-3801: built by core/ideas/tests/t3801_web_fixture.py from the real writers and reads; regenerate, never hand-edit",
            "jump": jump, "jump_empty": jump_empty, "model_long": model_long,
            "companies": companies, "company": company, "companies_empty": companies_empty}

    return json.loads(json.dumps(body, sort_keys=True, default=str))


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        FIXTURE.write_text(json.dumps(build(Path(tmp)), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"written {FIXTURE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
