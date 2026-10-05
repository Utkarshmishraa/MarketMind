# T-118 Knowledge retrieval: BM25 vs current hybrid vs learned embeddings (5 Oct 2026)

**Status:** first measurement on a small, *unreviewed* held-out set. Numbers are retrieval quality only — not
answer correctness and not trading accuracy.

## What was measured

- **Question set:** `docs/evaluation/knowledge_heldout_v1.json` — 24 short documents written from this
  project's own docs (ports, safety rules, retention, provider order, admission, T-155, Kite, Liquide …),
  28 paraphrased answerable questions and 8 negatives (facts not in the corpus, including one credential
  question). Drafted by Claude; **needs a person's review** (`review.status = DRAFT_NEEDS_USER_REVIEW`).
- **Command:** `ai-router knowledge evaluate --embed-model nomic-embed-text:v1.5` (WSL, RTX 2060 machine,
  local Ollama only; nothing left the machine). Raw output:
  `docs/evaluation/knowledge_heldout_v1_results_2026-10-05.json`.
- **Arms:**
  - `bm25` — SQLite FTS5 ranked by `bm25()`, OR of meaningful query words.
  - `hashed_vector` — the store's 64-dimension hashed bag-of-words cosine (what `store.py` calls an embedding).
  - `production_hybrid` — `store.search_knowledge` on a temporary store: what MIA/Athena get today.
  - `learned` — `nomic-embed-text:v1.5` (137M, F16, 0.32 GB VRAM) cosine; `learned_threshold` keeps only
    similarity ≥ 0.55 (fixed before the run, not tuned); `bm25_learned_rrf` = reciprocal-rank fusion (k=60).

## Results (n = 28 answerable, 8 negatives)

| Arm | Recall@1 | Recall@3 | MRR@3 | Negatives returning something | Missed @3 |
|---|---|---|---|---|---|
| bm25 | 0.786 | 0.964 | 0.857 | 0.625 | q14 |
| hashed_vector | 0.250 | 0.393 | 0.310 | 1.000 | 17 questions |
| **production_hybrid (today)** | **0.500** | 0.893 | 0.667 | 0.625 | q08, q18, q24 |
| learned (nomic) | 0.821 | 0.964 | 0.887 | 1.000 | q20 |
| learned_threshold 0.55 | 0.821 | 0.964 | 0.887 | 0.875 | q20 |
| bm25 + learned (RRF) | **0.964** | **1.000** | **0.982** | 1.000 | — |

Latency: BM25 ≈ 0.03 ms/query, production ≈ 4.5 ms/query (in-process, tiny corpus). Embedding 60 texts with
nomic took 0.49 s warm (22.8 s on the first call, which included loading the model).

## Findings

1. **The current hybrid ranks worse than plain BM25** (Recall@1 0.50 vs 0.79). Cause in `store.py`: the FTS
   path sorts candidates by `updated_at`, gives every FTS hit the same `bm25_score=1.0`, then re-scores with the
   hashed vector (which on its own is close to random: Recall@3 0.39) plus word overlap. The real BM25 rank is
   thrown away.
2. **Learned embeddings help on paraphrases** (Recall@1 0.82 alone) and **BM25 + learned fused** answered every
   question in the top 3 and 27/28 at rank 1. BM25 missed the credential paraphrase (q14, no shared words);
   nomic missed the lot-size question (q20, an exact term).
3. **No arm rejects unanswerable questions.** BM25 and the hybrid return something for 5 of 8 negatives; cosine
   ranking always returns something; the a-priori 0.55 threshold removed only one. Retrieval cannot decide
   answerability on its own — the answering step must keep refusing when the passages do not contain the fact
   (the trade desk's grounding check is the right pattern).

## Decision proposed (old T-022: BM25 vs learned embeddings)

- **Now (small, safe):** rank the FTS candidates by `bm25()` instead of `updated_at` and keep the hashed vector
  only as a tie-breaker (or drop it). Not measured as a change yet; plain BM25 on this set reached Recall@1 0.79
  versus 0.50 today. Changing the ranking changes what MIA/Athena receive, so it should be its own ticket with
  this evaluation as the acceptance test.
- **Next:** add an optional learned-embedding column (nomic-embed-text, local, 0.3 GB VRAM) and fuse with BM25 by
  RRF. It is cheap on the RTX 2060 but competes with the chat model for VRAM, so it should be computed at
  ingest time in batches and the query embedding only on search; the admission planner must account for it.
- **Not decided:** any similarity threshold for "no answer". Needs a larger, reviewed negative set.

## Context compressor (AI-024)

Implemented as `aiad/knowledge/compressor.py`: extractive, deterministic, verbatim sentences scored by overlap
with the question, original order, source key kept per sentence. Measured on the top-3 passages of each arm:

| Budget | Answer phrase in top-3 (RRF) | …after compression | Size ratio |
|---|---|---|---|
| 300 chars | 1.000 | 0.714 | 0.37 |
| 500 chars | 1.000 | 0.750 | 0.51 |

It loses the answer for about a quarter of the questions, because paraphrased questions share few words with
the answering sentence. **Do not enable it by default.** Use it only when the evidence would otherwise be cut
by the context window, and prefer keeping the top-ranked passage whole and compressing the rest.

## Limits

Small set (one question ≈ 3.6 points of recall); corpus and questions written by the same agent that evaluates;
short documents (one chunk each), so chunking effects are not measured; the production store's freshness and
source-type boosts were neutral here (no dates). Re-run after the user reviews the set and on a copy of the real
knowledge store.

## T-194 re-run: production search now ranks by BM25 (5 Oct 2026)

Change in `store.py`: the live FTS path orders candidates by `bm25(rag_chunks_fts, 1,1,1,0,0,0,0)` (text, title,
symbol; URL/date columns weigh 0) instead of `updated_at`, and the score uses BM25 normalized to the query's best
hit (weight 0.55) with word overlap 0.12, freshness 0.12 and the hashed vector 0.03 as tie-breakers, plus the
unchanged symbol/source boosts. Point-in-time (`as_of`) searches get the same BM25 from an in-memory FTS5 table over
the known revisions. Weights were set before this re-run and not tuned on the set. The query stop list now matches
the `bm25` arm. Retrieval version `revision-aware-v4-bm25` (also invalidates cached v3 results). Embeddings/hybrid
not enabled.

Command: `ai-router knowledge evaluate` (offline, no embedding model). Raw output:
`docs/evaluation/knowledge_heldout_v1_results_2026-10-05_T-194.json`.

| production_hybrid | Recall@1 | Recall@3 | MRR@3 | Negatives returning something | Missed @3 |
|---|---|---|---|---|---|
| before (v3) | 0.500 | 0.893 | 0.667 | 0.625 | q08, q18, q24 |
| after (v4-bm25) | **0.821** | 0.929 | **0.863** | 0.625 | q14, q18 |
| plain bm25 arm (reference) | 0.786 | 0.964 | 0.857 | 0.625 | q14 |

q14 has no shared words with its answer (needs learned embeddings). q18 ("daily comparison with the external advisory
service") is still missed: BM25 alone puts the answer at rank 3, but the overlap/vector tie-breakers push it out of the top 5. Same
limits as above apply (small, unreviewed set written by the evaluating agent).
