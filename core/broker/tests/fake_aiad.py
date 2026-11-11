"""In-memory stand-in for AIAD's knowledge API, for MIA tests (SIMULATED; real AIAD is tested in ai/)."""
from __future__ import annotations

import re

import httpx


class FakeAiad:
    def __init__(self) -> None:
        self.documents: dict[str, dict] = {}

    def __call__(self, method: str, path: str, *, timeout: float = 10.0, params=None, json=None, **_):
        request = httpx.Request(method, "http://aiad.test" + path)
        if path == "/v1/knowledge/documents" and method == "POST":
            results = []
            for doc in json["documents"]:
                doc_id = f"{doc['source_type']}:{doc['source_key']}"
                self.documents[doc_id] = doc
                results.append({"sourceKey": doc["source_key"], "documentId": doc_id, "chunkCount": 1, "updated": True})
            return httpx.Response(200, json={"accepted": len(results), "results": results}, request=request)
        if path == "/v1/knowledge/search":
            params = params or {}
            words = set(re.findall(r"[a-z0-9]+", str(params.get("q", "")).lower()))
            hits = []
            for doc_id, doc in self.documents.items():
                if params.get("symbol") and doc.get("symbol", "").upper() != str(params["symbol"]).upper():
                    continue
                if params.get("source_type") and doc["source_type"] != params["source_type"]:
                    continue
                text = f"{doc.get('title', '')} {doc['body']}".lower()
                score = sum(1 for w in words if w in text)
                if score:
                    hits.append({"documentId": doc_id, "title": doc.get("title"), "symbol": doc.get("symbol"),
                                 "sourceType": doc["source_type"], "snippet": doc["body"][:200], "score": score,
                                 "confidence": min(1.0, score / max(1, len(words))),
                                 "citations": [{"documentId": doc_id, "title": doc.get("title"), "url": doc.get("url", ""),
                                                "publishedAt": doc.get("published_at"), "contentHash": "fake"}]})
            hits.sort(key=lambda h: -h["score"])
            limit = int(params.get("limit", 5))
            return httpx.Response(200, json={"query": params.get("q"), "limit": limit, "count": len(hits[:limit]),
                                             "results": hits[:limit]}, request=request)
        if path == "/v1/knowledge/metrics":
            return httpx.Response(200, json={"documents": {"count": len(self.documents), "chunks": len(self.documents)}},
                                  request=request)
        if path == "/v1/knowledge/purge":
            gone = [k for k, d in self.documents.items() if d["source_type"] == json["source_type"]]
            for k in gone:
                del self.documents[k]
            return httpx.Response(200, json={"sourceType": json["source_type"], "documents": len(gone)}, request=request)
        if path == "/v1/operations/jobs":
            return httpx.Response(200, json={"jobs": [{"id": "aiad-knowledge-intake", "name": "Decision evidence intake",
                                                       "owner": "AI / Knowledge", "status": "OK", "history": []}]},
                                  request=request)
        return httpx.Response(404, json={"detail": "not found"}, request=request)


def install(monkeypatch) -> FakeAiad:
    from src.services import ai_gateway, knowledge_client

    fake = FakeAiad()
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "test-token")
    monkeypatch.setattr(ai_gateway, "request", fake)
    monkeypatch.setattr(knowledge_client, "_JOBS", None)   # T-3288: the kept jobs answer starts empty with each fake
    return fake
