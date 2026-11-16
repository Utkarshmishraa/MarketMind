"""The after-close company research refresh on mocked sources (no network): off-market only, each source and the AI
fail on their own, a waiting extraction is retried the next night, extracted facts land with their provenance."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from fundamentals import job
from fundamentals.store import Store
from fundamentals.tests.pdf_fixture import make_pdf

NIGHT = datetime(2026, 11, 17, 13, 30, tzinfo=UTC)      # 19:00 IST
SESSION = datetime(2026, 11, 17, 5, 30, tzinfo=UTC)     # 11:00 IST
IR = "https://ir.example.com/investors"
ORDER_URL = "https://ir.example.com/order.pdf"
ORDER_TEXT = "Bharat Electronics Limited has received orders worth Rs 569 crore from the Ministry of Defence."


def _cfg(**over):
    cfg = {"enabled": True, "hold_ist": {"start": "CM_CAS.open-60m", "end": "FO.close+15m"}, "listing_days": 30,
           "max_companies": 10, "max_documents_per_company": 5, "ai_extract": True, "reconcile": {"tolerance_pct": 2.0},
           "sources": {"ai_filings": {"enabled": True, "daily_request_cap": 40, "pause_seconds": 0, "publisher": "NSE"},
                       "bse_announcements": {"enabled": True, "daily_request_cap": 20, "pause_seconds": 0},
                       "company_ir": {"enabled": True, "daily_request_cap": 30, "pause_seconds": 0}},
           "companies": [{"nse_symbol": "BEL", "bse_code": "500049", "isin": "INE263A01024",
                          "name": "Bharat Electronics Limited", "ir_page": IR}]}
    cfg.update(over)
    return cfg


def _site(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if "bseindia" in url:
            return httpx.Response(403, text="Forbidden")
        if url == IR:
            return httpx.Response(200, content=b"<a href='/order.pdf'>Order win</a>", headers={"content-type": "text/html"})
        if url == ORDER_URL:
            return httpx.Response(200, content=make_pdf(ORDER_TEXT), headers={"content-type": "application/pdf"})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def _record(state="ACCEPTED"):
    return {"state": state, "method": "LLM", "evidence": [{"field": "order_value", "quote": "orders worth Rs 569 crore"}],
            "record": {"kind": "ORDER", "order": {"order_value": 569.0, "currency": "INR", "unit": "CRORE",
                                                  "customer": "Ministry of Defence", "status": "CONFIRMED_AWARD",
                                                  "kind": "WIN", "segment": None, "duration_months": None}}}


def ai_down(_symbol, _days):
    raise httpx.ConnectError("ai is off")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "f.sqlite3")


def test_held_in_session_and_free_after_close():
    trading = lambda d: True   # noqa: E731
    assert job.held(SESSION, _cfg(), trading) is True
    assert job.held(NIGHT, _cfg(), trading) is False
    assert job.held(SESSION, _cfg(), lambda d: False) is False       # a verified holiday: no hold
    assert job.held(NIGHT, _cfg(hold_ist={}), trading) is True       # no window: fail closed


def test_main_skips_in_session_before_any_request(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MM_FUNDAMENTALS_DB", str(tmp_path / "f.sqlite3"))
    monkeypatch.setattr(job, "load_config", lambda: _cfg())
    monkeypatch.setattr(job, "held", lambda now, cfg: True)
    monkeypatch.setattr(job, "refresh", lambda *a, **k: pytest.fail("refresh ran inside the hold"))
    assert job.main([], now=SESSION) == 0 and "skipped" in capsys.readouterr().out


def test_failures_are_isolated_and_a_waiting_extraction_is_retried(store):
    calls = []

    def ai_off(body):
        raise httpx.ConnectError("ai is off")

    first = job.refresh(_cfg(), store, now=NIGHT, transport=_site(calls), extractor=ai_off, list_ai=ai_down)
    assert first.companies == 1 and first.new_documents == 1 and first.extraction_failed == 1
    assert any("ai_filings: ConnectError" in e for e in first.errors)        # the listing source failed alone
    assert first.refused.get("BLOCKED") == 1 and store.source_state("bse_announcements")["state"] == "DISABLED"
    assert store.documents("PENDING")[0]["url"] == ORDER_URL

    seen = []

    def ai_on(body):
        seen.append(body)
        return _record()

    second = job.refresh(_cfg(), store, now=NIGHT + timedelta(days=1), transport=_site(calls), extractor=ai_on,
                         list_ai=lambda s, d: [])
    assert second.order_events == 1 and second.extracted == 1 and second.new_documents == 0
    assert "569 crore" in seen[0]["text"] and seen[0]["published_at"] is None   # the IR page states no time
    bse = [c for c in calls if "bseindia" in c]
    assert len(bse) == 2 and bse[0].endswith("/robots.txt")                # one robots read, one refused list: then disabled
    rows = store.order_events(store.company(nse_symbol="BEL")["company_id"], NIGHT - timedelta(days=400),
                              NIGHT + timedelta(days=2), NIGHT + timedelta(days=2))
    assert rows == []                                       # no publish time: not placed on a date it may not have
    with store.connect() as conn:
        event = dict(conn.execute("SELECT * FROM corporate_order_event").fetchone())
    assert event["value_cr"] == 569.0 and event["status"] == "CONFIRMED_AWARD" and event["firm"] == 1
    assert event["announced_at"] is None and event["evidence"] == "orders worth Rs 569 crore"
    assert event["source_url"] == ORDER_URL and event["method"] == "LLM"


def test_results_facts_need_period_basis_and_unit(store):
    cid = store.upsert_company(job.Company(nse_symbol="BEL", name="Bharat Electronics Limited"), NIGHT)
    doc = {"doc_id": 7, "url": "https://x.example/r.pdf"}
    rec = {"state": "NEEDS_REVIEW", "method": "RULE", "evidence": [],
           "record": {"kind": "RESULTS", "results": {"period_type": "Q", "period_end": "2026-09-30",
                                                     "basis": "CONSOLIDATED", "unit": "CRORE", "revenue": 5764.11,
                                                     "ebitda": None, "pat": 1286.32, "eps_diluted": 1.75}}}
    assert job._store_extraction(store, cid, doc, rec, None, NIGHT)[:2] == (0, 3)
    facts = {f["line_item"]: f for f in store.facts_as_of(cid, NIGHT, accepted_only=False)}
    assert set(facts) == {"revenue", "pat", "eps_diluted"} and facts["revenue"]["state"] == "NEEDS_REVIEW"
    assert facts["eps_diluted"]["norm_unit"] == "INR_PER_SHARE" and "ebitda" not in facts
    no_period = {**rec, "record": {"kind": "RESULTS", "results": {**rec["record"]["results"], "period_end": None}}}
    assert job._store_extraction(store, cid, doc, no_period, None, NIGHT) == (
        0, 0, "period, basis or unit not stated: no facts stored")
    assert job._store_extraction(store, cid, doc, {"state": "REJECTED", "reject_reason": "sanitiser"}, None, NIGHT)[:2] \
        == (0, 0)


def test_a_switched_off_source_and_the_config_file(store):
    calls = []
    cfg = _cfg()
    cfg["sources"]["company_ir"]["enabled"] = False
    cfg["sources"]["bse_announcements"]["enabled"] = False
    out = job.refresh(cfg, store, now=NIGHT, transport=_site(calls), extractor=lambda b: _record(),
                      list_ai=lambda s, d: [])
    assert calls == [] and out.requests == 0
    real = job.load_config()
    assert real["sources"]["company_ir"]["daily_request_cap"] > 0 and real["hold_ist"]["start"]
    assert all(c["ir_page"] is None for c in real["companies"])   # no guessed IR addresses


def test_plain_summary_line():
    s = job.Summary(companies=4, new_documents=2, refused={"CAP_REACHED": 1})
    assert job.plain_line(s).startswith("Company research: 4 companies, 2 new filings read") and "cap reached 1" in \
        job.plain_line(s)
