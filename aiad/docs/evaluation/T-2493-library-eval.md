# T-2493 AI library: real-question evaluation (31 Oct 2026)

**Status:** author-labelled (Claude), not yet reviewed by the owner. Retrieval quality of the Desk / Ask sources only;
not answer correctness and not trading accuracy. The library is explanation only: no decision, gate, sizing or alert
path reads it (`tests/ops/architecture/test_t2493_rag_never_decides.py`).

## The set

- `aiad/tests/fixtures/t2493_library_eval.json`: 20 questions of the kinds in the AIAD request log (why is X moving,
  latest news on X, results, index direction, a question about the past) over a 28-document SIMULATED library. No
  logged text or personal data is copied.
- The library carries the faults measured on live Desk answers on 29 Oct (research report E.3): another company with
  the same first word (ITC Hotels, Reliance Power, HDFC Life, SBI Life, SBI Securities), a wrong tag (a budget story
  tagged CGPOWER), one story twice (under the old `market_news` name and as `news`, or from two feeds), stale and
  future-dated stories, and a record of the retired NIFTY engine.
- Each document belongs to a story; scores count stories, so a second copy of one story is a wrong source.

## How it runs

`aiad/tests/test_t2493_library_eval.py` loads the set into a temporary store and asks each question through the
production path (`library.find_documents` over `store.search_knowledge`, history allowed only when the question asks
about the past). It prints the scores and fails below the floors:

| Measure | Floor | Before T-2493 (develop 990adf97d) | After |
|---|---|---|---|
| precision@3 (stories) | 0.85 | 0.558 | 0.967 |
| recall@3 | 0.85 | 0.941 | 1.000 |
| false sources (no-answer questions that got one) | 0.0 | 0.333 | 0.000 |

Run: `cd aiad && PYTHONPATH=src:. python -m pytest -q -s tests/test_t2493_library_eval.py` (WSL, AIAD venv).

The one remaining miss is q14 ("What happened with the Infosys buyback historically?"): retrieval searches the
symbol, not the question's words, so the buyback story is one of three Infosys stories (research J-7).

## Next

Replace the author labels with owner-reviewed questions (research J-5: 100+ questions from the request log) before
using the numbers to choose between retrieval methods (e.g. an embedding model, J-8).
