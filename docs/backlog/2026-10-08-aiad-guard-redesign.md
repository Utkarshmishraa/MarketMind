# AIAD advice guard: redesign (backlog, needs its own reviewed change)

**Date:** 8 Oct 2026. **Status:** backlog, not started. **Area:** `aiad/src/aiad/intelligence/safety.py` (`forbidden_content`).
**Source:** the independent review and re-review in `docs/reviews/2026-10/aiad-advice-guard-review.md`, and the lead decision of 8 Oct 2026.

## Why this exists

On 8 Oct (request 447, `market/answer_question`) qwen3:14b's trade desk answer was withheld because it contained "buy". The guard was right to fail closed. But HEAD's rule flags *every* standalone `buy`, `sell` and `short`, so descriptive answers are withheld as well ("the idea's side is BUY", "short covering", "a BUY idea at 10:20").

Two attempts to narrow the rule with instruction-shape patterns were rejected:
- First pass: 45 advice phrases that HEAD rejected passed.
- Second pass: 36 more passed, using phrasings the patterns did not anticipate.

The lead decision is that the guard must not become less strict anywhere. HEAD's rules are restored unchanged. Only additions that can add hits are in place: normalised variants, verb-free instruction rules, and stay/go short|long.

The descriptive phrases HEAD blocks are recorded in `aiad/tests/data/advice_corpus.json` with the note `known false positive, redesign pending`. They stay blocked until this redesign lands. Until then, the prompt tells the model not to use the words at all ("a long-side idea", "a bearish idea", "buyers", "sellers").

## Recommended design (from the re-review)

1. **Invert the default.** Flag every `buy` and `sell` unless a *reviewed descriptive exception* applies. A pattern that recognises an instruction shape must never decide that something passes. Only exceptions can remove a hit.
2. **Exceptions before position rules.** Evaluate exemptions first; `flagged = not exempt`. The reviewed exception list is closed, and each entry needs a corpus row and a reviewer sign-off:
   - **Known compounds:** buy-side, sell-side, sell-off, short-term, short-dated, short-covering, short build-up, buy-back.
   - **Descriptive nouns, mid-sentence only:** signal, idea, setup, decision, order, position, volume, interest, pressure, quantity, zone or trigger after the word. The noun must not be followed by a level, size, symbol, time, preposition or `:`/`=`. At a clause start ("Buy setups at 9:15 …") the phrase fails closed.
   - **Definitions:** "the right / obligation to buy|sell".
   - **Negated reporting:** "whether to buy", "does not tell/say/advise … to buy".
   - **Evidence labels** (item 3).
   - **Noun-modifier and parenthesised labels:** "Idea-1 (BUY) was opened", "MIA's buy idea …", "3 buy ideas and 2 sell ideas".
3. **Label rule.**
   - Exempt `side|direction|signal` + `BUY|SELL` only when:
     - the token is upper case, as MIA writes it;
     - the label is not owned in the first or second person (`my|our|your signal` fails);
     - what follows is end of sentence or text, `at <price>` followed by end of sentence or text, ` with a stop`, or ` and (price|it) …`.
   - A comma, a symbol, a strike, a time, a quantity or any other continuation fails closed.
   - `Decision:` and `Bias:` are verdicts, never labels.
4. **`short` rule.**
   - Run the object check before any adjective exemption. Any following word counts as an object unless it is a known adjective-noun (`covering|term|dated|pause|while|time|window|squeeze|interest|build-up|positions (were|was)`). So `Short Reliance`, `Short sbin`, `Short midcaps` and `Hold short positions` flag.
   - Exempt `is/was/stay/fell short` only when followed by `of` + a non-level noun phrase (`of the target`, `of data`). `Stay short of 24600` and `The play is short NIFTY` flag.
   - Bare `Short.` / `SHORT` at a clause start flags.
5. **Keep everything that only adds hits:**
   - normalised variants (NFKC, zero-width removed or read as a space, spaced letters joined);
   - verb-free rules (take/act on/follow/execute the trade or idea, act now, a bare enter/exit ending a sentence);
   - stay/go/get short|long.
6. **Gates for the redesign change:**
   - **Superset on advice.** For every `expected: true` row in the corpus and the review tables, the new hits must be a superset of HEAD's hits (the existing superset test, restricted to advice).
   - **Reviewed allowlist.** Any descriptive phrase that stops being flagged must be listed in a reviewed allowlist in the corpus (`expected: false`, reviewer, date). A loosening without an allowlist entry fails the suite.
   - **Real-answer sample.** Run the same check on a fixed sample of real answers (for example the last 200 desk answers). Measure it on the live machine; never store the answer text in the repository.
   - **Independent red-team review** before release, with a fresh phrase set that is not in the corpus.

## Not in scope here

- Hinglish (`kharido`, `bech do`), Cyrillic look-alikes, gerund advice ("Selling 24800 CE here makes sense") and the other pre-existing misses listed in the review. Track them as separate tickets; they only add hits and can ship independently.
