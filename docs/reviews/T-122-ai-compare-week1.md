# T-122 — Weekly review of `marketmind ai compare`, week 1 (5 Oct 2026)

Reviewer: Claude (agent), read-only. Machine reviewed: the RTX 2060 machine (this one). The RTX 5070 Ti
analysis machine was not reachable from here.

## Verdict

**Not enough data for a provider-order recommendation.** There are no cloud-vs-local comparisons on this
machine, and by design there cannot be any here: comparisons are only recorded when a cloud provider answered
and `AIAD_LOCAL_SHADOW=1`, and this machine runs `AIAD_ANALYSIS_PROVIDERS=local` (cloud off).

## Where the data lives and what was found

| Source | Location | Finding |
|---|---|---|
| Comparisons (`marketmind ai compare` = `ai-router providers compare`) | table `provider_comparisons` in `/var/lib/aiad/AIAD/aiad.sqlite3`, written by `intelligence/comparison.record` from `runner._shadow_local` | Not readable by the reviewing user (directory owned by `mia`; reading it needs `sudo marketmind ai compare`). Expected empty: `/etc/aiad/aiad.env` has `AIAD_ANALYSIS_PROVIDERS=local` and no `AIAD_LOCAL_SHADOW`. |
| Request log (T-134) | same database, read through the AIAD web proxy `GET /api/aiad/data/requests?limit=200` (read-only) | 27 requests, 4 Oct 17:33 → 21:10 UTC, all from `mia`, **0 answered by a cloud provider** |

Request log breakdown (all local):

| Capability | Status | Count | Why |
|---|---|---|---|
| text/generate | unavailable | 21 | admission refused every local model (below) |
| market/answer_question | unavailable | 3 | same |
| text/generate | rejected | 2 | T-155 (`max_tokens` matched the credential rule; fixed since) |
| text/generate | ok (qwen3:8b, 16.8 s) | 1 | the T-155 live check |

Admission reason recorded on 24 of 27 requests (verbatim, shortened): *qwen3:8b needs ~6.0 GB; free VRAM
4.2 GB, free RAM 0.0 GB after reserves* (same for llama3.1:8b ~5.7 GB and qwen3:14b ~9.8 GB). The RAM side is
the blocker: the planner keeps 6 GB of RAM in reserve and WSL had about that much available, so partial GPU/CPU
offload was never allowed. This is visible now in AIAD → Overview → Model admission (T-117).

Sampled answer (the only successful one, request #3): purpose `finance_forecast_explain`, a SIMULATED test
prompt ("T-155 live check"); qwen3:8b answered correctly that the forecast was a test and not real data. One
sample says nothing about quality.

## What is needed for a real week-1 review

1. On the **RTX 5070 Ti** machine: `AIAD_ANALYSIS_PROVIDERS=claude,codex,local` (or the order in use) **and**
   `AIAD_LOCAL_SHADOW=1` in `/etc/aiad/aiad.env`, then a normal market week so MIA's WATCH/ARMED/ALERT
   validations and idea activations produce paired answers.
2. Then run `sudo marketmind ai compare` there and export a sample: for ~20 rows, the cloud and local
   `contradictions`, `missing_information` and `risk_flags`, plus local answer rate and seconds. The current
   summary only measures *agreement on presence* and word overlap; a reviewer must read samples before cutting
   cloud (agreement between two advisory explanations is not trading accuracy).
3. Decision rule to propose once data exists (for the user to accept or change): move `local` first for a
   capability when, over ≥ 50 paired requests, local answers ≥ 95 % of the time, presence agreement on
   contradictions ≥ 0.9, and a sampled read finds no case where local missed a contradiction the cloud found.
4. On **this** machine the comparison is moot until local answers at all: either lower the RAM reserve for this
   machine (planner `Reserves.ram_bytes`, currently 6 GB) after measuring what Windows + MIA need, give WSL more
   memory, or use a smaller model for `text/generate` here. That is a separate decision (not made in this review).

## Provider-order recommendation

None yet. Keep the current orders: `local` on the RTX 2060 machine, `claude,codex,local` (with shadow on) on the
RTX 5070 Ti until the numbers in point 3 exist.
