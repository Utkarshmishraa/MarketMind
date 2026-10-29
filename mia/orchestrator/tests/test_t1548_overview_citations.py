"""T-1548 (live 29 Oct): the cited settings showed no source on screen and there was no Muhurat row. The settings
overview now carries each row's primary sources (evidence, or the URL + retrieved date its note cites) and one row
per special session of the one session schedule, with its circulars."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestrator import settings_overview as so

IST = timezone(timedelta(hours=5, minutes=30))
MIA = Path(__file__).resolve().parents[1].parent
ROOT = MIA.parent


def _overview() -> dict:
    out = so.build_overview(files=so.Files(ROOT), environ={}, now=datetime(2026, 10, 29, 10, 0, tzinfo=IST))
    return {r["id"]: r for r in out["settings"]}


def test_registry_evidence_and_note_citations_reach_the_rows():
    by = _overview()
    slip = by["rules.costs_slippage"]["evidence"]          # the option tick-size circular
    assert any("FAOP70382" in e["url"] and e["title"] and e["retrieved"] == "2026-10-24" for e in slip)
    kite = by["data.kite_history_max_days"]["evidence"]    # UNVALIDATED: no evidence block, the note cites the docs
    assert kite == [{"url": "https://kite.trade/docs/connect/v3/historical/", "title": None, "retrieved": "2026-10-24"}]


def test_the_muhurat_session_is_a_row_with_its_circulars():
    row = _overview()["schedule.special_session.2026-11-08"]
    assert "Muhurat" in row["label"] and "Sun 08 Nov 2026" in row["label"]
    assert "F&O 14:20-15:40" in row["display"] and "whole session 14:05-15:50 IST" in row["display"]
    assert row["status"] == "VALIDATED" and "served by the session schedule" in row["meaning"]
    urls = {e["url"] for e in row["evidence"]}
    assert "https://nsearchives.nseindia.com/content/circulars/FAOP76940.pdf" in urls
    assert all(e["title"] and e["retrieved"] == "2026-10-24" for e in row["evidence"])


def test_note_citation_parser():
    entry = {"note": "x (https://a.example/doc, retrieved 2026-10-22); y"}
    assert so.citations(entry) == [{"url": "https://a.example/doc", "title": None, "retrieved": "2026-10-22"}]
    assert so.citations({"note": "no source here"}) == []
