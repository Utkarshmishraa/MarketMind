"""Offline ranking metrics and the retriever comparison (board T-118). These do not measure financial
prediction accuracy.

Returned metrics (mean_recall_at_k, mean_reciprocal_rank) measure document retrieval quality only. They do
not establish signal accuracy, financial edge, or live-release readiness.

`compare_retrievers` runs one held-out question set (docs/evaluation/knowledge_heldout_v1.json) through:
  bm25               SQLite FTS5 ranked by bm25() (true BM25, OR of meaningful query words)
  hashed_vector      the store's 64-dim hashed bag-of-words cosine (what the store calls an "embedding")
  production_hybrid  aiad.knowledge.store.search_knowledge on a temporary store (what hosts get today)
  learned            optional: a local Ollama embedding model (e.g. nomic-embed-text), cosine ranking
  learned_threshold  the same, keeping only results above a fixed similarity (chosen before the run)
  bm25_learned_rrf   reciprocal-rank fusion of bm25 and learned
and measures the extractive context compressor on the best answers. Local only; nothing leaves the machine.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
import time
from math import ceil
from pathlib import Path
from typing import Any

LEARNED_THRESHOLD = 0.55  # fixed a priori for nomic-embed-text; not tuned on this set
RRF_K = 60


def evaluate_rankings(cases, rankings, latencies_ms, k=5):
    if k < 1:
        raise ValueError('k must be positive')
    details = []
    for case in cases:
        expected = set(case['expected_document_ids'])
        returned = list(dict.fromkeys(rankings[case['id']]))[:k]
        hits = expected.intersection(returned)
        rank = next((i + 1 for i, value in enumerate(returned) if value in expected), None)
        details.append({'case_id': case['id'], 'category': case['category'],
            'expected': sorted(expected), 'returned': returned,
            'recall_at_k': len(hits)/len(expected) if expected else None,
            'reciprocal_rank': 1/rank if rank else (0 if expected else None),
            'unexpected_result_on_unanswerable': bool(returned) if not expected else None,
            'latency_ms': latencies_ms[case['id']]})
    answerable = [row for row in details if row['expected']]
    empty = [row for row in details if not row['expected']]
    times = sorted(latencies_ms.values())
    return {'k': k, 'case_count': len(details), 'answerable_count': len(answerable),
        'unanswerable_count': len(empty),
        'mean_recall_at_k': sum(row['recall_at_k'] for row in answerable)/len(answerable) if answerable else None,
        'mean_reciprocal_rank': sum(row['reciprocal_rank'] for row in answerable)/len(answerable) if answerable else None,
        'unanswerable_false_result_rate': sum(row['unexpected_result_on_unanswerable'] for row in empty)/len(empty) if empty else None,
        'p50_ms': times[max(0,ceil(.5*len(times))-1)] if times else None,
        'p95_ms': times[max(0,ceil(.95*len(times))-1)] if times else None,
        'cases': details}


# ---- retriever comparison (T-118) ----

def _meaningful(query: str) -> list[str]:
    from aiad.knowledge.store import _tokenize

    stop = {"the", "a", "an", "and", "or", "is", "in", "on", "at", "of", "to", "for", "by", "with", "latest",
            "recent", "update", "updates", "what", "which", "who", "how", "why", "when", "where", "does", "do",
            "can", "may", "be", "it", "are", "this", "that", "from", "as", "its", "we", "our", "should", "there"}
    return [t for t in _tokenize(query) if t not in stop][:12]


def _cosine(a: list[float], b: list[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


class _Bm25:
    def __init__(self, docs: list[dict[str, Any]]):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE VIRTUAL TABLE d USING fts5(key UNINDEXED, title, body)")
        self.conn.executemany("INSERT INTO d (key, title, body) VALUES (?,?,?)",
                              [(x["key"], x["title"], x["body"]) for x in docs])

    def rank(self, query: str) -> list[str]:
        words = _meaningful(query)
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words)
        return [r[0] for r in self.conn.execute("SELECT key FROM d WHERE d MATCH ? ORDER BY bm25(d) LIMIT 25", (match,))]


def _hashed_rank(docs: list[dict[str, Any]], query: str) -> list[str]:
    from aiad.knowledge.store import _vectorize

    q = _vectorize(query)
    scored = [(_cosine(q, _vectorize(f"{d['title']} {d['body']}")), d["key"]) for d in docs]
    return [k for s, k in sorted(scored, key=lambda t: -t[0]) if s > 0]


def _production_ranker(docs: list[dict[str, Any]]):
    """search_knowledge over a temporary store holding only the evaluation corpus. Returns (rank, cleanup)."""
    import shutil

    from aiad.knowledge import store

    tmp = tempfile.mkdtemp(prefix="aiad-eval-")
    previous = os.environ.get("AIAD_KNOWLEDGE_DB")

    def cleanup() -> None:
        if previous is None:
            os.environ.pop("AIAD_KNOWLEDGE_DB", None)
        else:
            os.environ["AIAD_KNOWLEDGE_DB"] = previous
        shutil.rmtree(tmp, ignore_errors=True)

    os.environ["AIAD_KNOWLEDGE_DB"] = str(Path(tmp) / "eval.sqlite3")
    try:
        for d in docs:
            store.ingest_document(source_type="evaluation", source_key=d["key"], title=d["title"], body=d["body"],
                                  source_name="evaluation corpus")
    except Exception:
        cleanup()
        raise

    def rank(query: str) -> list[str]:
        out = store.search_knowledge(query, limit=25)
        return [r["documentId"].split(":", 1)[1] for r in out["results"]]

    return rank, cleanup


def _ollama_embed(model: str, texts: list[str], endpoint: str) -> list[list[float]]:
    import httpx

    r = httpx.post(f"{endpoint.rstrip('/')}/api/embed", json={"model": model, "input": texts}, timeout=120.0)
    r.raise_for_status()
    return r.json()["embeddings"]


def _rrf(*rankings: list[str]) -> list[str]:
    score: dict[str, float] = {}
    for ranking in rankings:
        for i, key in enumerate(ranking):
            score[key] = score.get(key, 0.0) + 1.0 / (RRF_K + i + 1)
    return [k for k, _ in sorted(score.items(), key=lambda t: -t[1])]


def compare_retrievers(dataset_path: str | Path, *, ks: tuple[int, ...] = (1, 3), embed_model: str | None = None,
                       endpoint: str = "http://127.0.0.1:11434", compress_budget: int = 300) -> dict[str, Any]:
    from aiad.knowledge.compressor import compress

    data = json.loads(Path(dataset_path).read_text("utf-8"))
    docs, questions = data["documents"], data["questions"]
    by_key = {d["key"]: d for d in docs}
    cases = [{"id": q["id"], "category": "negative" if not q["expected"] else "answerable",
              "expected_document_ids": q["expected"]} for q in questions]

    arms: dict[str, Any] = {"bm25": _Bm25(docs).rank, "hashed_vector": lambda q: _hashed_rank(docs, q)}
    production, restore = _production_ranker(docs)
    arms["production_hybrid"] = production
    learned_note = "not run (no embedding model given)"
    try:
        if embed_model:
            try:
                started = time.perf_counter()
                doc_vecs = _ollama_embed(embed_model, [f"search_document: {d['title']}. {d['body']}" for d in docs], endpoint)
                q_vecs = _ollama_embed(embed_model, [f"search_query: {q['question']}" for q in questions], endpoint)
                embed_ms = (time.perf_counter() - started) * 1000
                sims = {q["id"]: sorted(((_cosine(v, dv), d["key"]) for dv, d in zip(doc_vecs, docs)), key=lambda t: -t[0])
                        for q, v in zip(questions, q_vecs)}
                by_text = {q["question"]: q["id"] for q in questions}
                arms["learned"] = lambda text: [k for _, k in sims[by_text[text]]]
                arms["learned_threshold"] = lambda text: [k for s, k in sims[by_text[text]] if s >= LEARNED_THRESHOLD]
                bm25 = arms["bm25"]
                arms["bm25_learned_rrf"] = lambda text: _rrf(bm25(text), [k for _, k in sims[by_text[text]]])
                learned_note = (f"{embed_model} via local Ollama; {len(docs) + len(questions)} texts embedded in "
                                f"{embed_ms:.0f} ms (one batch each); threshold {LEARNED_THRESHOLD} fixed before the run")
            except Exception as exc:  # noqa: BLE001 - optional arm
                learned_note = f"not run: {type(exc).__name__}: {str(exc)[:120]}"

        report: dict[str, Any] = {"dataset": data["name"], "review": data.get("review"), "documents": len(docs),
                                  "questions": len(questions),
                                  "answerable": sum(1 for c in cases if c["expected_document_ids"]),
                                  "negatives": sum(1 for c in cases if not c["expected_document_ids"]),
                                  "learned": learned_note, "arms": {}}
        rankings_by_arm: dict[str, dict[str, list[str]]] = {}
        for name, rank in arms.items():
            rankings, lat = {}, {}
            for q in questions:
                t0 = time.perf_counter()
                rankings[q["id"]] = rank(q["question"])
                lat[q["id"]] = round((time.perf_counter() - t0) * 1000, 2)
            rankings_by_arm[name] = rankings
            per_k = {}
            for k in ks:
                ev = evaluate_rankings(cases, rankings, lat, k=k)
                per_k[f"k{k}"] = {m: (round(ev[m], 3) if isinstance(ev[m], float) else ev[m]) for m in
                                  ("mean_recall_at_k", "mean_reciprocal_rank", "unanswerable_false_result_rate")}
            misses = [q["id"] for q in questions if q["expected"] and not set(q["expected"]) & set(rankings[q["id"]][:max(ks)])]
            report["arms"][name] = {**per_k, "p50_ms": evaluate_rankings(cases, rankings, lat)["p50_ms"],
                                    f"missed_at_k{max(ks)}": misses}

        # Compressor: top-3 of each arm, compressed to the budget; does the answer phrase survive?
        comp = {}
        for name, rankings in rankings_by_arm.items():
            kept_full = kept_comp = n = 0
            ratios = []
            for q in questions:
                if not q.get("answer_contains"):
                    continue
                passages = [{"key": k, "text": f"{by_key[k]['title']}. {by_key[k]['body']}"} for k in rankings[q["id"]][:3]]
                full = " ".join(p["text"] for p in passages)
                out = compress(q["question"], passages, compress_budget)
                n += 1
                kept_full += q["answer_contains"].lower() in full.lower()
                kept_comp += q["answer_contains"].lower() in out["text"].lower()
                if out["ratio"] is not None:
                    ratios.append(out["ratio"])
            comp[name] = {"answer_in_top3": round(kept_full / n, 3) if n else None,
                          "answer_after_compression": round(kept_comp / n, 3) if n else None,
                          "mean_size_ratio": round(sum(ratios) / len(ratios), 3) if ratios else None}
        report["compressor"] = {"budget_chars": compress_budget, "by_arm": comp,
                                "note": "Share of answerable questions whose expected answer phrase is present in the "
                                        "top-3 passages before and after extractive compression."}
        return report
    finally:
        restore()
