"""T-3837: the AI service's note on stale company names reaches the News page's feed status (ingestion.namesNote);
a current list sends none. Fixed page bodies, no AI service."""
from __future__ import annotations

from src.dto.news_dto import Ingestion
from src.services import news_reader

PAGE = {"offset": 0, "limit": 18, "returned": 0, "hasMore": False, "nextOffset": None}
NOTE = ("Company names for matching stories are 23 h old: the rebuild failed at the last news run and is tried again"
        " at the next one.")


def test_a_stale_names_note_is_relayed():
    body = {"items": [], "page": PAGE, "ingestion": {"source_ok_count": 3, "names": {"status": "STALE", "note": NOTE}}}
    ingestion = news_reader.to_legacy_page(body)["ingestion"]
    assert ingestion["namesNote"] == NOTE and Ingestion(**ingestion).namesNote == NOTE


def test_a_current_list_or_an_older_ai_sends_no_note():
    for ingestion in ({"names": {"status": "FRESH", "note": None}}, {}):
        relayed = news_reader.to_legacy_page({"items": [], "page": PAGE, "ingestion": ingestion})["ingestion"]
        assert relayed["namesNote"] is None
