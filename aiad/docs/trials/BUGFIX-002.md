# Trial report: BUGFIX-002, harder bug-fix fixtures and what they exposed (Qwen)

Date: 3 October 2026. Model `qwen3:8b` (Q4_K_M) on an RTX 2060 6 GB host (resident context 4096). No cloud call. Author and reviewer of the loop: Claude. Independent review is still outstanding. Builds on [BUGFIX-001](BUGFIX-001.md).

## What was tested

Four new fixtures (`tests/fixtures/bugfix_hard/*`), each a small repository with its own tests, chosen to find where the 8B model breaks:

| Case | What it stresses |
| --- | --- |
| `multifile` | The symptom shows in `pricing.py`; the bug is in `discount.py`, which the task never names. Needs retrieval of a second file. |
| `largefile` | An 8.6 KB module (259 lines) with the bug buried in the middle, so the model only sees a window of about 60 lines. |
| `misleading` | The task blames "the formatting in `report_summary`"; the bug is an integer division in `stats.mean`. |
| `twobugs` | One function with two independent bugs; both must be fixed. |

Each fixture is proven fair by a test: it fails before a hand-written reference fix and passes after it (`tests/test_bugfix_fixtures.py`). Validation is objective: the patch is applied to a temp copy and the fixture's own tests run (host execution of our synthetic code with an allowlisted environment and no credentials; real project execution stays denied).

## Results, in order, because the sequence is the finding

| Run | Loop | multifile | misleading | largefile | twobugs | Easy 5 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Original: stateless retries, fast mode | pass | pass | **fail** | **fail** | n/a |
| 2 | Retries see their own applied change, and the failing test output is shown up front | pass | **fail** | **fail** | pass (2) | 5/5 |
| 3 | Plus a deeper-reasoning stage after 2 fast failures | pass | pass (3, escalated) | pass (1) | **fail** (timeout, see below) | 5/5 |
| 4 | Plus a longer time limit for deeper attempts (twobugs and misleading only) | n/a | pass (3, escalated) | n/a | pass (2) | n/a |

Numbers in parentheses are attempts used. Easy-case attempts took about 13 s each (fast mode). The deeper-reasoning attempts that passed averaged about 54 s.

## What the failures taught us (mostly about the loop, not only the model)

1. **Stateless retries were a real flaw.** In `twobugs` the model fixed one bug correctly, but every retry started again from the original file, so it never saw its own fix and proposed the same edit three times while being told "7 is not 6". Retries now see the code after their previous change and the new failure output, and the final diff is cumulative against the original.
2. **No failing output at the start.** In `largefile` the first reply was a no-op edit, so no test ever ran and the model never saw a failing assertion. The first prompt now includes the current test output, as a developer would see it.
3. **The model sometimes cannot find the bug in fast mode even when it is on screen.** In `largefile` the line `"m": 6` was inside the window shown, and fast mode explained a nonexistent "regex problem" with identical `old` and `new` text, three times. With thinking on, the same model fixed it.
4. **Deeper reasoning is the lever that worked.** `qwen3:8b` with thinking passed `largefile` (2 attempts, 184 s) and `misleading` (1 attempt, 57 s) in a controlled experiment. `qwen3:14b` could not even be tried: the resource planner refused it (needs about 9.8 GB; 0.1 GB VRAM and 6 GB RAM free after reserves). That refusal is the planner working as designed.
5. **A resource-safety finding.** Thinking needs a larger context (8192), which reloads the loaded model, and a loaded model's own memory looked "unavailable" to the planner. The planner now supports an explicit `allow_reload` that counts the model's own memory as reclaimable, and the loop only attempts deeper reasoning if that plan is admitted; otherwise it says so in the result notes. The reload replaces the loaded instance, which may matter to another application sharing it (see the Athena audit addendum).
6. **A time limit bug looked like a model failure.** In run 3 the deeper attempt on `twobugs` hit the 300 s limit (the model runs partly on the CPU). It was correctly recorded as an infrastructure error, not blamed on the model, and deeper attempts now get 900 s.

## What this does and does not show

- With the final strategy (2 fast attempts, then up to 2 deeper-reasoning attempts), every one of the nine cases has passed. **There was no single clean sweep of all nine with the final code:** the results come from separate runs (run 3 for eight cases, run 4 for the other two after the timeout fix). Do not read this as "9/9 in one go".
- Results are noisy. `largefile` failed three times in each of runs 1 and 2 and passed on the first attempt in run 3, even though sampling is at temperature 0; the prompt changed between runs (baseline output shown), so the cause cannot be separated from variance. More repeated runs are needed before claiming a pass rate.
- These are nine small synthetic tasks. They are better than the first five at exposing weaknesses, but they are still far from real repositories (large dependency graphs, ambiguous reports, no tests to run). Passing the fixture's tests is only as strong as those tests.
- The hard-case diffs from these runs were **not reviewed by a person**; passes are by objective tests only. The earlier review records (five, from BUGFIX-001) are unchanged. Cumulative diffs can also keep an unnecessary earlier edit; the owner reviews every diff before Apply anyway.
- Trust: `simple-bugfix` stays **OBSERVED, not trusted** (5 of 10 reviewed trials, no sign-off). Evidence now records the mode (`fast` or `think`) of every run, because deeper reasoning is a different capability with a different cost.

## Decisions

- The propose flow in the UI and CLI uses fast first, then deeper reasoning, and shows "Trying again with deeper reasoning (slower)" while it happens. Easy tasks pay nothing extra.
- A larger local model is not available on this machine today; if it becomes available (more free memory), the same stage mechanism can use it, and paid providers remain the last step.
- Next evidence to gather: repeat each case several times to measure variance; add a case where the failing test output is unavailable; review the hard-case diffs.
