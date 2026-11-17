"""T-3801 (owner 17 Nov 2026: "companies page is empty"): the read-only views of the company research store that
Research > Companies shows. Fixtures come from the store's real writers (Store.upsert_company / add_document / add_fact
and the stored-news job's own run with its extraction), so the shapes are the real ones. Fails on the old code: there
was no view module, no read and no route; and the stored-news job renamed a config company to its symbol."""
from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

import pytest

from fundamentals import news_stream as ns
from fundamentals import view
from fundamentals.records import Basis, Company, DocKind, FilingDocument, FinancialFact, Method, PeriodType
from fundamentals.store import Store

NOW = datetime(2026, 11, 16, 14, 0, tzinfo=UTC)
CFG = {"enabled": True, "ai_extract": True, "ai_timeout_seconds": 5,
       "companies": [{"nse_symbol": "BEL", "bse_code": "500049", "isin": "INE263A01024", "name": "Bharat Electronics Limited",
                      "ir_page": None}],
       "news_stream": {"enabled": True, "days": 3, "max_names": 5, "max_stories_per_name": 2, "page_limit": 60},
       "sources": {"ai_filings": {"enabled": True}, "bse_announcements": {"enabled": False}, "company_ir": {"enabled": True}}}


def _doc(url: str, title: str, published: datetime | None) -> FilingDocument:
    return FilingDocument(url=url, source_id="ai_filings", publisher="NSE (exchange archive)", kind=DocKind.RESULT, title=title,
                          published_at=published, retrieved_at=NOW, sha256=hashlib.sha256(url.encode()).hexdigest())


def _fact(item: str, value: float, doc_id: int, method: Method = Method.TABLE, state: str = "ACCEPTED") -> FinancialFact:
    return FinancialFact(line_item=item, period_end=date(2026, 9, 30), period_type=PeriodType.Q, basis=Basis.CONSOLIDATED,
                         value=value, unit="CRORE", doc_id=doc_id, evidence=f"{item} {value}", method=method, state=state,
                         available_at=NOW)


def fill(path):
    """The store as the real writers leave it (also builds the web fixture tests/fixtures/t3801-research.json)."""
    store = Store(path)
    cid = store.upsert_company(Company(nse_symbol="BEL", bse_code="500049", isin="INE263A01024",
                                       name="Bharat Electronics Limited"), NOW)
    doc_id, _ = store.add_document(cid, _doc("https://nsearchives.test/bel-q2.pdf", "Q2 results",
                                             datetime(2026, 11, 3, 10, 0, tzinfo=UTC)))
    store.add_fact(cid, _fact("revenue", 5000.0, doc_id))
    store.add_fact(cid, _fact("ebitda", 1250.0, doc_id))
    store.add_fact(cid, _fact("pat", 900.0, doc_id, Method.LLM, "ACCEPTED"))       # the AI read it, its number is in the source
    store.add_fact(cid, _fact("ebit", 1100.0, doc_id, Method.LLM, "NEEDS_REVIEW"))  # the AI read it, not found in the source
    store.add_document(cid, FilingDocument(url="javascript:alert(1)//x", source_id="ai_filings", publisher="x",
                                           published_at=datetime(2026, 10, 1, tzinfo=UTC), retrieved_at=NOW, sha256="0" * 64))
    store.disable_source("bse_announcements", "robots.txt answered HTTP 403", NOW)

    def read(path_, params):
        if path_ == "/v1/news/briefings/watch":
            return {"symbols": ["BEL"]}
        return {"items": [{"url": "https://wire.test/bel-order", "symbols": ["BEL"], "title": "BEL wins order",
                           "summary": "orders worth Rs 569 crore", "publisher": "SIMULATED Wire",
                           "published_at": "2026-11-16T10:00:00+05:30", "topic": None}]}

    def extract(body):
        return {"state": "ACCEPTED", "method": "LLM", "evidence": [{"quote": "orders worth Rs 569 crore"}],
                "record": {"kind": "ORDER", "order": {"order_value": 569.0, "currency": "INR", "unit": "CRORE",
                                                      "customer": None, "status": "CONFIRMED_AWARD", "kind": "WIN"}}}
    ns.run(CFG, store, now=NOW, read=read, extractor=extract)
    return path


@pytest.fixture
def filled(tmp_path):
    return fill(tmp_path / "fundamentals.sqlite3")


def test_the_list_counts_documents_facts_orders_and_the_newest_date(filled):
    got = view.companies(filled)
    assert got["state"] == "OK"
    (bel,) = got["companies"]
    assert (bel["nse_symbol"], bel["documents"], bel["facts"], bel["order_events"], bel["news_documents"]) == ("BEL", 3, 4, 1, 1)
    assert bel["newest"].startswith("2026-11-16")
    assert got["sources_disabled"][0]["source"] == "BSE announcements"
    assert got["sources_disabled"][0]["reason"] == "robots.txt answered HTTP 403"


def test_the_stored_news_job_keeps_a_config_companys_own_name(filled):
    # old code: Company(nse_symbol=symbol, name=symbol) renamed "Bharat Electronics Limited" to "BEL"
    assert view.companies(filled)["companies"][0]["name"] == "Bharat Electronics Limited"
    assert ns.company_of(CFG, "HAL").name == "HAL"
    assert ns.company_of({"companies": [{"nse_symbol": "BEL"}]}, "BEL").name == "BEL"


def test_the_company_card_gives_every_figure_its_source_and_labels_the_ai(filled):
    card = view.company("bel", filled)
    assert card["state"] == "OK" and card["company"]["name"] == "Bharat Electronics Limited"
    facts = {f["line_item"]: f for f in card["facts"]}
    assert facts["revenue"]["label"] == "MEASURED" and facts["revenue"]["value_norm"] == 5000.0
    assert facts["revenue"]["review"] == "CONFIRMED"
    assert facts["revenue"]["document"]["title"] == "Q2 results"
    assert facts["revenue"]["document"]["url"] == "https://nsearchives.test/bel-q2.pdf"
    # an AI figure is never confirmed, even when ai accepted it (its number was found in the source)
    assert (facts["pat"]["label"], facts["pat"]["review"]) == ("AI", "AI_FOUND_IN_SOURCE")
    assert (facts["ebit"]["label"], facts["ebit"]["review"]) == ("AI", "NEEDS_REVIEW")
    (order,) = card["order_events"]
    assert order["label"] == "AI" and order["review"] == "AI_FOUND_IN_SOURCE" and order["value_cr"] == 569.0 and order["evidence"] == "orders worth Rs 569 crore"
    assert order["document"]["url"] == "https://wire.test/bel-order"
    assert [d["title"] for d in card["documents"]][0] == "BEL wins order"   # newest first


def test_ratios_use_confirmed_figures_only_and_say_what_is_missing(filled):
    ratios = {r["label"]: r for r in view.company("BEL", filled)["ratios"]}
    assert ratios["EBITDA margin"]["value"] == pytest.approx(25.0)
    # old code: the AI's accepted profit made an 18 % "confirmed" net margin; an AI figure never enters a confirmed ratio
    assert ratios["Net margin"]["value"] is None and "pat" in ratios["Net margin"]["missing"]


def test_a_missing_store_or_company_is_said_and_nothing_is_created(tmp_path):
    path = tmp_path / "none" / "fundamentals.sqlite3"
    assert view.companies(path) == {"state": "NO_STORE", "companies": []}
    assert view.company("BEL", path) == {"state": "NO_STORE"}
    assert not path.exists()
    empty = tmp_path / "empty.sqlite3"
    Store(empty)
    assert view.companies(empty)["state"] == "EMPTY"
    assert view.company("XYZ", empty) == {"state": "NOT_FOUND", "symbol": "XYZ"}


def test_owner_needs_names_the_missing_ir_pages_and_switched_off_sources_in_words():
    needs = view.owner_needs(CFG)
    assert any("Investor-relations page not named yet for BEL" in n for n in needs)
    assert "Sources switched off: BSE announcements." in needs
    assert not any(".yaml" in n or "_" in n for n in needs)
    assert any("switched off" in n for n in view.owner_needs({**CFG, "enabled": False}))


def test_a_config_code_that_differs_from_the_stored_one_skips_that_name_and_the_run_goes_on(tmp_path):
    store = Store(tmp_path / "f.sqlite3")
    store.upsert_company(Company(nse_symbol="BEL", bse_code="999999", name="Bharat Electronics Limited"), NOW)

    def read(path_, params):
        if path_ == "/v1/news/briefings/watch":
            return {"symbols": ["BEL", "HAL"]}
        return {"items": [{"url": f"https://wire.test/{params['about']}", "symbols": [params["about"]], "title": "t",
                           "summary": "s", "publisher": "SIMULATED Wire", "published_at": "2026-11-16T10:00:00+05:30"}]}
    out = ns.run(CFG, store, now=NOW, read=read, extractor=lambda body: {"state": "REJECTED"})
    assert out.new_documents == 1 and len(out.errors) == 1 and out.errors[0].startswith("BEL: stored identity differs")
    assert "stored identity differs" in ns.plain_line(out)
