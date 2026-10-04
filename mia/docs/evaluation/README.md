# Retrieval evaluation

Run from the repository root:

```powershell
& athena/app/ai/.venv/Scripts/python.exe athena/app/ai/tools/evaluate_rag.py --output docs/evaluation/rag-current.json
```

The runner creates temporary SQLite databases, loads only explicitly SIMULATED fixtures, prevents application corpus bootstrap, clears cache between retrieval backends and records dataset hash, methodology and per-case rankings. It does not use live broker data, application credentials or trade history.

The development set contains company, macro, sector, market breadth, provider conflict, historical outcome, paraphrase, unsupported-topic and temporal-cutoff questions. This is nine hand-authored cases over seven documents. It is a regression baseline, not a representative production or held-out semantic benchmark.

Measured results on this local run:

| Backend | Baseline unsupported-result rate (2 cases) | Current rate | Current p95 |
|---|---:|---:|---:|
| Full-text + hash ranking | 0/2 | 0/2 | 19.987 ms |
| Hash fallback | 1/2 | 0/2 | 18.854 ms |

Both methods returned the expected first-ranked document for all seven answerable development cases. Those small-set results are not an accuracy claim. Timing is one cold unique-query run including SQLite work; it is not a production SLO or a demonstrated speedup.

The fix rejects candidates without meaningful query terms in their indexed text/title/symbol. This prevents hash collisions from producing unsupported evidence. It can miss semantic paraphrases with no shared words; a measured learned-embedding comparison is still required before relaxing this conservative gate.

Next: build a larger independently labelled corpus from approved, redacted real research/review evidence; separate held-out queries; benchmark learned local embeddings and candidate recall at realistic corpus size. Do not choose sqlite-vec/Chroma or add a network vector service without those measurements.
