# Trial report: BUGFIX-001, local agent loop on synthetic bugs (Qwen)

Date: 3 October 2026. Model `qwen3:8b` (Q4_K_M), RTX 2060 6 GB host, resident context 4096, no cloud call. Supervisor and reviewer: Claude (author of the loop; independent review by Codex/owner still required).

## What was tested

The propose-only agent loop (`aiad.core.agent`): route, targeted retrieval from an exact-source index, local model proposes JSON edits, deterministic checks (each `old` text must match exactly once in the real file, Python syntax, then an objective validator), bounded repair, reviewable diff. It never writes to the repository.

Five synthetic repositories (`tests/fixtures/bugfix/*`), each one small module plus its own tests: off-by-one range (`sumton`), case handling (`palindrome`), dropped last chunk (`chunks`), order-losing dedupe (`dedupe`), swapped clamp branches (`clamp`). Each task text states the symptom, not the fix. The objective validator applies the patch to a temp copy and runs that fixture's tests (`pytest`, allowlisted environment, no credentials present). A separate test proves each fixture fails before the fix and passes with a hand-written reference fix, so the oracle is fair.

## Results (actually measured)

| Case | Attempts | Result |
| --- | --- | --- |
| sumton, palindrome, chunks, dedupe, clamp | 1 each | 5/5 passed, tests green |

All five diffs were read by the reviewer: each changes only the buggy lines, is correct, and none touches tests. Five reviews were recorded in the evidence store (`simple-bugfix`: 5 validated runs, 100% pass, 5 reviewed, 0 infrastructure errors). The category is **OBSERVED, not trusted**: the provisional gate needs 10 reviewed trials and a supervisor sign-off.

## What this does and does not show

- It shows the loop works end to end on this hardware with the resident model, with real retrieval, real validation and a real diff.
- It does **not** show Qwen can fix real repositories. These are textbook single-function bugs in 4-line files that an 8B model has almost certainly seen in many forms. First-try success on all five says little about multi-file bugs, large files (the model sees a window), ambiguous tasks, or unfamiliar code. Expect failures there; the next fixtures should include them so the evidence is not flattering by construction.
- Repair and failure paths are covered by unit tests with mocked models, not by this run: no real attempt needed repair.
- Validator limit: passing the fixture's tests is evidence of correctness only as far as those tests are complete.

## Findings during the work (fixed)

1. **CRLF repositories silently broke exact matching.** A model replies with LF; files with CRLF endings never matched a multi-line `old`. Fixed: for files whose every line ending is CRLF, the model's text is converted to CRLF before matching and the file keeps CRLF; mixed-ending files are matched exactly (no guessing); LF files stay exact. Tests added. This would have broken the loop on many Windows repositories.
2. Test fixtures written with text mode turned LF into CRLF on Windows and changed what was indexed; fixtures now write bytes.

## Decisions

- No trust change: `simple-bugfix` stays OBSERVED. No sign-off was recorded.
- Next trials: multi-file bug, large-file window case, a task with a misleading symptom, and a task whose fix needs a second retrieval. Record failures as MODEL, CONTEXT or VALIDATION failures, and keep them.
- AI-xxx tickets using this loop should not move to DONE until an independent reviewer has read the diffs and the loop's code.
