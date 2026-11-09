"""T-2143 (owner 29 Oct: "RAG is not visible"): a Desk explanation carries the knowledge-library documents AIAD sent
with the question (title, date, source), so the Desk shows them under the answer. Old code: the answer body had no
sources and aiad_text.answer dropped AIAD's `sources`. SIMULATED answers; no model, no Kite, no orders."""
from __future__ import annotations

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import aiad_text

SOURCES = [{"title": "SIMULATED Ltd wins order", "published_at": "2026-10-28T09:00:00+00:00", "source_type": "news",
            "source_name": "SIMULATED wire", "url": "https://example.test/a", "document_id": "x"}]


def test_aiad_text_answer_keeps_the_sources_aiad_sent(monkeypatch):
    async def fake(body, budget=90):
        return {"status": "ok", "result": {"text": "SIMULATED"}, "model_path": [{"model_id": "qwen3:8b", "location": "local"}],
                "sources": SOURCES, "retrieval": {"used": True, "count": 1, "symbol": "SIMNIFTY"}}
    monkeypatch.setattr(aiad_text, "_analyze", fake)
    out = asyncio.run(aiad_text.answer("Why?", {"idea": {"symbol": "SIMNIFTY"}}))
    assert out["sources"] == SOURCES and out["retrieval"]["used"] is True

