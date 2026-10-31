"""Context compressor (AI-024, board T-118): shrink retrieved passages to a character budget before they go
into a small local model's context window.

Extractive and deterministic: whole sentences are kept verbatim (never paraphrased), scored by overlap with
the question's meaningful words, and returned in their original order with the source key of each passage,
so citations still point at real text. A passage's first sentence is kept as a fallback when nothing matches,
so the model can still see that the source exists. No model is involved.
"""
from __future__ import annotations

import re
from typing import Any

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"[a-z0-9_]+")
STOPWORDS = frozenset({"the", "a", "an", "and", "or", "is", "are", "in", "on", "at", "of", "to", "for", "by", "with",
                       "what", "which", "who", "how", "why", "when", "where", "does", "do", "can", "may", "be", "it",
                       "this", "that", "from", "as", "its", "i", "we", "our", "there", "should", "after", "before"})


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in STOPWORDS and len(w) > 1}


def compress(question: str, passages: list[dict[str, Any]], budget_chars: int = 600) -> dict[str, Any]:
    """passages: [{"key": str, "text": str}, ...] in retrieval order. Returns kept sentences and statistics."""
    q = _words(question)
    candidates = []  # (score, passage_rank, sentence_index, key, sentence)
    for rank, p in enumerate(passages):
        sentences = [s.strip() for s in _SENTENCE.split(p.get("text") or "") if s.strip()]
        for i, sentence in enumerate(sentences):
            overlap = len(q & _words(sentence))
            # Earlier passages and sentences win ties; a zero-overlap first sentence is a weak fallback.
            score = overlap + (0.01 if i == 0 else 0.0) - rank * 0.001
            if overlap or i == 0:
                candidates.append((score, rank, i, p.get("key"), sentence))
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    kept, used = [], 0
    for c in candidates:
        if used + len(c[4]) + 1 > budget_chars:
            continue
        kept.append(c)
        used += len(c[4]) + 1
    kept.sort(key=lambda c: (c[1], c[2]))
    original = sum(len(p.get("text") or "") for p in passages)
    return {"sentences": [{"key": c[3], "text": c[4]} for c in kept],
            "text": " ".join(f"[{c[3]}] {c[4]}" for c in kept),
            "chars_in": original, "chars_out": used,
            "ratio": round(used / original, 3) if original else None}
