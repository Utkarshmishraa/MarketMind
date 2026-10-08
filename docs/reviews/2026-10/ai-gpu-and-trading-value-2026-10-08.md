# GPU memory limits and the trading value of the local AI — 8 Oct 2026

Panel: (A) GPU / LLM-inference engineer, (B) Indian F&O trader-coach who knows MarketMind. Claude session,
**review only**: no code, config or service was changed, nothing was restarted, no secret was read. Builds on
`docs/reviews/2026-10/ai-resource-panel-2026-10-08.md` (measurements, section 0) and the code at HEAD `6325b9e`.
Everything in section 3 is a **proposal**: nothing gets built until the user approves it and it is on the board.

Setup under review: RTX 5070 Ti Laptop, 12 227 MiB VRAM; `qwen3.5:9b-q8_0` at `num_ctx` 8192, 100 % GPU, one model
loaded (`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`), `CPUWeight=20` / `Nice=10` on the AI units. Ollama
runs inside WSL 2; MIA's trading services run on the CPU and use no GPU.

## Sources (checked 8 Oct 2026)

| # | Source | Used for |
|---|---|---|
| G1 | Microsoft DirectX blog, *GPUs in the Task Manager* — https://devblogs.microsoft.com/directx/gpus-in-the-task-manager/ | Dedicated = VRAM; shared = normal system RAM the GPU may use, capped at half of physical memory; VidMm pages GPU memory dynamically when demand exceeds dedicated memory |
| G2 | Microsoft Learn, *GPU Segments* (WDDM 2.0) — https://learn.microsoft.com/en-us/windows-hardware/drivers/display/gpu-segments | WDDM's video memory manager (VidMm) manages VRAM as pages and copies data in and out of it with paging operations; allocations can live in VRAM or in system memory |
| G3 | Microsoft Learn, *GPU Virtual Memory in WDDM 2.0* — https://learn.microsoft.com/en-us/windows-hardware/drivers/display/gpu-virtual-memory-in-wddm-2-0 | Segments are shared across applications and over-committed; residency is managed per process |
| G4 | Microsoft DirectX blog, *DirectX ❤ Linux* — https://devblogs.microsoft.com/directx/directx-heart-linux/ | GPU in WSL 2 is a paravirtualised Windows WDDM device (dxgkrnl), so the Windows memory manager also governs Ollama's VRAM |
| G5 | NVIDIA, *System Memory Fallback for Stable Diffusion* — https://nvidia.custhelp.com/app/answers/detail/a_id/5490 | Since driver 536.40, CUDA on Windows can fall back to shared (system) memory when VRAM is exhausted; apps keep running "at lower speeds"; "Prefer No Sysmem Fallback" (546.01+) keeps speed stable but risks a crash/out-of-memory instead |
| G6 | NVIDIA, *CUDA on WSL User Guide* — https://docs.nvidia.com/cuda/wsl-user-guide/index.html | Windows driver is stubbed into WSL as `libcuda.so`; pinned memory is limited; managed memory not fully supported |
| G7 | Ollama FAQ — https://docs.ollama.com/faq | `ollama ps` PROCESSOR column (`100% GPU`, `100% CPU`, or a split such as `48%/52% CPU/GPU`); `OLLAMA_MAX_LOADED_MODELS` default 3 × GPUs; memory scales with `OLLAMA_NUM_PARALLEL × OLLAMA_CONTEXT_LENGTH` |
| G8 | llama.cpp server README — https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md | `-ngl` = max layers kept in VRAM (default auto); `--fit` adjusts unset options to fit device memory (default on); layers not in VRAM run on the CPU |
| G9 | llama.cpp *Token generation performance tips* — https://github.com/ggml-org/llama.cpp/blob/master/docs/development/token_generation_performance_tips.md | Speed depends on how many layers are on the GPU |
| G10 | Windows 11 Settings → System → Display → Graphics, per-app "GPU preference" (Microsoft DirectX blog, *Navigating the redesigned graphics settings page*) — https://devblogs.microsoft.com/directx/navigating-the-redesigned-graphics-settings-page | Run the browser on the power-saving (integrated) GPU |
| L1 | Live measurements, `docs/reviews/2026-10/ai-resource-panel-2026-10-08.md` section 0 | 12 227 MiB total; 10 733 MiB used = model 8 563 MiB (at 4096 ctx, includes the vision projector) + ~2.1 GiB Windows/desktop; KV = 32 KiB/token |

---

## Q1. "What if we use up all 12 GB of GPU memory — will we face any issue?"

**Short answer: yes, but the issue is a slow or failed AI answer and possibly a stuttering screen — not a
trading outage.** MIA's data, Orchestrator, risk and Tracker run on the CPU and do not use the GPU.

### What fills the 12 GB today

| Item | Size | Notes |
|---|---|---|
| Model weights `qwen3.5:9b-q8_0` (+ vision projector) | ~8.4 GiB | Fixed while loaded |
| KV cache at 8192 context | 256 MiB | 32 KiB/token for this hybrid model (L1). 16k = 512 MiB, 32k = 1 GiB |
| CUDA context + llama.cpp compute buffers | a few hundred MiB | Included in the measured 8 563 MiB at 4096; grows a little with context |
| Windows desktop, DWM, browser with hardware acceleration, other GPU apps | **~1–2.1 GiB, variable** | 2.1 GiB measured 8 Oct evening (L1). Grows with more Chrome/Edge tabs, video, multiple monitors, waking the display |
| **Total now** | **≈10.8–11.0 GiB of 11.9 GiB** | **≈1.0–1.3 GiB free** — thin but adequate |

(Estimate for 8192: the measured 8 563 MiB at 4096 + 128 MiB extra KV + some buffer growth ≈ 8.7–8.9 GiB. Confirm
with `nvidia-smi` after the next restart.)

### What happens at the limit

1. **At model load time (Ollama decides).** Ollama/llama.cpp check what fits and put the rest of the layers on
   the CPU (G7, G8). `ollama ps` then shows e.g. `20%/80% CPU/GPU` instead of `100% GPU`. Speed falls from
   ~26–29 tok/s to the single-digit regime (we measured 3–6 tok/s for a 27B model with ~40 % on the CPU, L1), and
   the CPU work competes with MIA (bounded by `CPUWeight=20`).
2. **After the model is loaded (Windows decides).** If something else (a browser video, a game) then asks for VRAM,
   Windows' video memory manager can over-commit and page GPU allocations to shared system memory (G1–G4), and
   the NVIDIA driver's sysmem fallback lets CUDA keep running from system RAM at much lower speed (G5). Result:
   AI answers that normally take seconds take far longer, and the desktop (your Kite/dashboard browser) can stutter
   while pages move over PCIe.
3. **If fallback is disabled or memory is truly exhausted.** The load or the request fails with an out-of-memory
   error (G5). AIAD then returns `unavailable` with the reason; MIA's deterministic output does not depend on it
   (`mia/orchestrator/aiad_text.py`, `aiad_validation.py`).
4. Whether NVIDIA's sysmem fallback applies to CUDA inside WSL exactly as on native Windows is **not documented**
   by NVIDIA's WSL guide (G6); treat case 2 as "likely slow, possibly fail".

### What would push it over

- A larger context (16k: +256 MiB more; 32k: +768 MiB more) or a second parallel slot (`NUM_PARALLEL` 2 doubles the
  KV/state, G7).
- A second model loaded at the same time (prevented: `OLLAMA_MAX_LOADED_MODELS=1`).
- A bigger model (27B, 35B-A3B) — does not fit; it spills to the CPU by design.
- Desktop growth: YouTube/video in the browser, many hardware-accelerated tabs, games, screen recording, an
  external 4K monitor, other GPU apps (image tools, another Ollama/LM Studio).
- Manual `ollama run` / benchmarks during the session (they can force reloads with other settings).

### How much headroom to keep: **at least 1 GiB free (nvidia-smi "used" ≤ ~11 200 MiB); warn at 11 000 MiB**

Why 1 GiB: the desktop's share varies by ~1 GiB in normal use (1 GB to 2.1 GiB observed); a reload needs the full
estimate to fit before it chooses 100 % GPU; and it matches AIAD's own planner reserve (`AIAD_RESERVE_VRAM_GIB`,
default 1 GiB, `aiad/src/aiad/hardware/planner.py`). Below 1 GiB free, one more browser video can tip the
system into paging.

### How MarketMind protects against it today, and the gaps

| Protection | Where | Limit |
|---|---|---|
| One model resident; fallback replaces, never co-resides | `/etc/systemd/system/ollama.service.d/zz-resources.conf` (`OLLAMA_MAX_LOADED_MODELS=1`) | — |
| One fixed context (8192) for every request, the thinking retry and the warm load | `SESSION_CTX`, `hardware/planner.py` | — |
| One request at a time | `OLLAMA_NUM_PARALLEL=1` | Long answers queue desk questions |
| Planner admission with 1 GiB VRAM reserve and a measured KV figure | `hardware/planner.py` `plan()` | **Not a hard stop:** when VRAM is short it admits `hybrid` (partial CPU) or `cpu` rather than refusing; and for an already-loaded model it returns `reuse_resident` without re-checking memory. It protects new loads, not a desktop that grows later |
| AI cannot slow trading CPU work | `CPUWeight=20`, `Nice=10` on ollama/aiad units | — |
| No model pulls/upgrades in the 08:15–15:45 freeze | `scripts/ollama-upgrade.sh` | Manual `ollama run` remains a process rule |
| Failure is visible, never silent | AIAD returns `unavailable` + reasons; Requests tab logs model, seconds, warnings | No GPU-memory alarm yet |

### Safe operating rule (market hours)

1. Keep one model, 8192 context, one request at a time — do not change these in the session.
2. Keep nvidia-smi "used" under ~11 GB (≥1 GB free). Check once in the Morning Check: `ollama ps` must say
   `100% GPU`.
3. On the trading laptop, no games, no video streaming, no other AI/GPU tools 08:15–15:45. Put Chrome/Edge on the
   integrated (power-saving) GPU in Windows Graphics settings if the display path allows it (G10).
4. If `ollama ps` ever shows a CPU/GPU split or answers get slow: close GPU-heavy apps first; do not restart services
   inside the freeze; trading data is unaffected, only the AI is slower.

---

## Q2. "How will this new AI model help me in trading, and how?"

### What the local model actually does today (code read at HEAD)

| # | Feature / screen | What happens | Code |
|---|---|---|---|
| 1 | **AIAD → Market tab → Trade desk** | Lists today's (or a chosen date's) ideas and non-NO_TRADE decisions, with a "Why decisions were NO_TRADE" summary. You type a question or press **Ask** on an idea/decision row, or a suggested question ("Summarise today's session", "Which risk blocks stopped NIFTY setups today", "Which ideas hit their stop or target"). AIAD pulls the evidence from MIA (read-only allowlist), trims it to 9 000 chars, and the model answers in ≤180 words, only from that evidence. Shows checks (not empty, no advice, every number found in the evidence), the model name, attempts and seconds, and the exact evidence JSON. Live or Replay (test) mode. Deep links from MIA (`?idea=` / `?decision=`) | `aiad/apps/web/components/TradeDesk.tsx`; `aiad/src/aiad/intelligence/trade_desk.py`; `api/app.py` `/v1/market/desk`, `/v1/market/ask`; `intelligence/runner.py` `_run_desk` |
| 2 | **AIAD → Market tab → "Explain with local AI"** (latest MIA decision) | Data quality is computed in code (LIVE_FRESH / DEGRADED / STALE / CONFLICT / NON_LIVE / UNKNOWN) and the model cannot upgrade it. The model returns a strict structure: summary, drivers (each tied to evidence), contradictions, risk flags, missing information, uncertainty — there is deliberately no field for action, target, stop or size. Then a label: SUPPORTED / CONTRADICTED / INCONCLUSIVE (how the explanation relates to the evidence, not a signal) | `aiad/src/aiad/intelligence/market.py`, `assessment.py`; `/v1/market/explain` |
| 3 | **Background check of every WATCH / ARMED / ALERT** | After MIA's decision is final and saved, MIA queues it to AIAD (`market/explain_decision`), at most once per 15 min per setup, max 8 pending; results — including failures — are stored in `ai_validations` for post-market review. Never delays or changes the decision | `mia/orchestrator/aiad_validation.py`, `engine.py:427` |
| 4 | **Idea review narrative** (MIA, closed idea) | MIA computes the review deterministically; on request AIAD writes a plain-words narrative of why the idea opened, what happened and what the review shows, every figure checked | `mia/orchestrator/ideas/router.py` `/ideas/{id}/review?narrative=true`, `orchestrator/explain.py` |
| 5 | **MIA research text** (Athena) | News summary / deep dive, holding commentary, allocation and forecast explanations via AIAD `text/generate` | `mia/athena/app/ai/src/services/ai_gateway.py`, `ai_orchestrator/skills/*` |
| 6 | **AIAD → Requests tab** | Audit of every request: client, capability, model/provider, time, warnings, evidence sent and the answer | `aiad/apps/web/components/Requests.tsx`, `/v1/data/requests` |
| — | **Trade analytics** (Market tab) and **reference-alert comparison** | **No model involved** — deterministic statistics with sample sizes | `aiad/src/aiad/analytics/trades.py`, `reference/*` |

Safety around every answer (code, not prompt): input refused if it carries credential-like data
(`intelligence/safety.py` `check_context`); output refused if it contains a trade instruction, advice or price
prediction (`forbidden_content`, including disguised spellings) — the answer is then **withheld** with the reason
and the provider shown; numbers must be grounded in the evidence (`grounding.py`); greedy decoding (temperature 0);
local-only by default, Claude/Codex CLIs only if the machine sets `AIAD_ANALYSIS_PROVIDERS`, and the answering model
is always shown (`providers/cli_agents.py`, `runner.py` `_cloud_chain`, `model_path`).

### How a trader uses it during the day (coach's view)

- **Pre-open (before 09:15):** Trade desk, set the date to yesterday: "Which ideas hit their stop or target, and
  when?" and "Which risk blocks stopped setups?" — a two-minute recap instead of scrolling tables. Read MIA's news
  summaries for your watchlist. Check the Morning Check line that the model is `100% GPU`.
- **During a trade / when an alert fires:** press **Ask** on the ALERT/ARMED row: "Explain this decision and every
  reason that blocked or allowed it." Use it to *understand* the alert — regime, direction, data-quality warnings,
  which blocks were close — not to decide. Watch for STALE / NON_LIVE / CONFLICT warnings: that is the most useful
  thing it can tell you in the moment. Do not wait on the AI for a time-critical entry: an answer takes seconds to
  tens of seconds and only one request runs at a time.
- **After close (15:45+):** idea review narratives for each closed idea; filter the background checks for
  CONTRADICTED or INCONCLUSIVE and read why; Trade analytics for the numbers (with sample sizes). Write your own
  journal note next to it: what you did vs what the system showed.

### What it cannot do

- It **never approves, sizes or executes** a trade; MIA's deterministic Orchestrator and your own judgement decide.
  There is no code path from an AIAD answer to an order (CLAUDE.md non-negotiables; MIA never calls
  `place_order`/`modify_order`/`cancel_order`).
- **No edge is proven.** Nothing measures whether reading AI explanations improves your P&L. The local-vs-cloud
  comparison (`intelligence/comparison.py`) measures agreement between two explanations, explicitly "not a measure of
  trading accuracy".
- **It can be wrong.** Grounding checks that numbers come from the evidence, not that the reasoning is right; a
  9B local model can misread which block mattered or miss context outside the 9 000-char evidence window.
- **It only sees what MIA sends**: Orchestrator decisions, ideas, events, reviews. Not your broker positions, not
  the option chain beyond what a decision carries, not news inside the desk.
- **The advice guard is strict on purpose** and currently withholds some harmless answers (any use of "buy",
  "sell", "short", even "a BUY idea") — known false positives, redesign in `docs/backlog/2026-10-08-aiad-guard-redesign.md`.

### Where it adds real value

1. **Faster reading of evidence** — a session of hundreds of NO_TRADE decisions becomes "most were blocked by X, Y".
2. **Explaining why an alert fired or was blocked** — block codes in plain words (`trade_desk.GLOSSARY`), data
   quality stated honestly.
3. **Review and journaling** — closed-idea narratives and CONTRADICTED checks give a structured place to look for
   mistakes and system faults after the close.
4. **Teaching** — asking "what does HOURLY_CONTEXT_CONFLICT mean for this idea?" builds the trader's own rule
   understanding, which is where discipline comes from.

### Suggested next features — PROPOSALS, need the user's approval, ranked by value

1. **Post-market session debrief (one click, saved).** At 15:45 build a debrief from deterministic numbers (ideas,
   outcomes, top blocks, CONTRADICTED checks) and let the model write the plain-words summary; store it as a dated
   journal entry. Value: makes the daily review a habit. Low risk (after close, no GPU contention).
2. **Personal-trade review: "my trade vs the system".** Add a read-only feed of your own recorded trades (MIA
   already reads broker positions read-only) to the desk evidence; compute rule checks in code (entered while a
   block was active, after the cutoff, risk above the 1 % advisory limit, stop moved) and let the model explain them.
   Personal limits stay advisory (D-006). Value: finds behavioural mistakes, the biggest leak for most F&O traders.
   Needs a new allowlisted MIA endpoint and a privacy review.
3. **Desk questions first.** Give interactive Trade desk questions priority over background validations so a
   question during an alert is not stuck behind a long answer (noted in the resource panel). Value: usable in the
   session. Technical, small.
4. **GPU health line in the Morning Check / doctor.** VRAM used, free, `ollama ps` processor split; warn under 1 GiB
   free or on any CPU split. Value: turns the Q1 rule into a check. Small.
5. **Measured usefulness before trust.** A weekly scorecard: share of answers withheld, CONTRADICTED rate, and your
   own thumbs-up/down on desk answers, so whether the AI helps is measured, not assumed. Also land the guard redesign
   to cut false withholds.

Market-rule logic in any of these (cutoffs, expiry rules, lot sizes) must be taken from NSE/SEBI/broker primary
sources with URL and date (D-004), and none of them may give the AI a role in approving, sizing or executing trades.
