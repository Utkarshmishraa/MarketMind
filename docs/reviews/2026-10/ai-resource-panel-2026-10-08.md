# AI resource panel — live laptop, 8 Oct 2026

Panel roles: systems performance engineer (local LLM inference), WSL2/Windows platform engineer, SRE for a
latency-sensitive decision-support app. Claude session, **review only**: no code, config or service was changed,
nothing was restarted. Date: 8 Oct 2026, ~21:00–21:45 IST, market closed. Secrets were not read (only the AIAD
keys `AIAD_PREFERRED_LOCAL_MODEL`, `AIAD_NUM_THREAD`, `AIAD_KEEP_ALIVE`, `AIAD_SESSION_KEEP_ALIVE`,
the former AIAD market-window variable was read from `/etc/aiad/aiad.env`).

Nothing here is built until the user decides (section 8) and the work is on the board.

## 0. What was measured on the live machine (LAPTOP-33V4IGM1)

| Item | Value (8 Oct, ~21:19 IST) | How |
|---|---|---|
| CPU | Intel Core Ultra 9 275HX: 24 cores / 24 threads (8 P-cores + 16 E-cores, no Hyper-Threading) | `Win32_Processor`; P/E split from [S12] |
| RAM | 31.4 GB total; Windows free 5.7 GB; `vmmemWSL` 12.8 GB; Windows Memory Compression 5.6 GB | `Win32_OperatingSystem`, `Get-Process` |
| WSL (old config still active) | 12 CPUs, 17 GB, swap 4 GB (1 GB used); **used 1 GB, buff/cache 15 GB** | `nproc`, `free -g` |
| WSL working set | llama-server RSS 1.8 GB; all MIA + AIAD Python/Node processes together ~1.2 GB | `ps -eo rss` |
| CPU pressure | PSI `some avg300=0.30 %`, load average 1.3–3.8 on 12 CPUs (evening, market closed) | `/proc/pressure/cpu`, `uptime` |
| GPU | RTX 5070 Ti Laptop, 12 227 MiB; 10 733 MiB used (model 8 563 MiB + **~2.1 GiB used by Windows/desktop**), driver 610.62 | `nvidia-smi` |
| Ollama | 0.40.1; `qwen3.5:9b-q8_0` resident, 100 % GPU, `context_length 4096`, expires 21:45 (30 m) | `/api/ps` |
| Model architecture | `qwen35`, 32 blocks, `full_attention_interval 4` (8 attention layers), 4 KV heads × 256 dim; vision projector (`--mmproj`) also loaded | `/api/show`, journal |
| KV cache at 4096 | **128 MiB** (8 layers, K f16 64 MiB + V f16 64 MiB); flash attention **already enabled** (`flash_attn = auto` → "Flash Attention enabled") | `journalctl -u ollama` |
| Ollama server env | `OLLAMA_NUM_PARALLEL:1`, `OLLAMA_MAX_LOADED_MODELS:0` (= default 3/GPU), `OLLAMA_KV_CACHE_TYPE:` (f16), `OLLAMA_FLASH_ATTENTION:false` (auto still turns it on), `OLLAMA_KEEP_ALIVE:5m0s`, `OLLAMA_GPU_OVERHEAD:0`, `OLLAMA_VULKAN:true` | "server config" journal line |
| Systemd limits | `ollama`, `aiad-api`, `mia-athena`, `mia-orchestrator`, `mia-tracker`: CPUWeight not set, CPUQuota infinity, Nice 0, MemoryMax infinity; cgroup v2 (`cgroup2fs`), systemd 249 | `systemctl show`, `stat -f` |
| AIAD prompt sizes (history) | `qwen3:14b`, 71 calls: max prompt 2 901 tokens, mean 549, max completion 1 494, mean 38.8 tok/s; no call above 3 500 prompt+completion | `capability_observations` (read-only) |

### Findings that change the picture

- **F1. Model reloads tonight alternated between `-t 6` and no `-t` (= 12 threads).** llama-server was started at
  20:59 (`-t 6`), 21:08 (default), 21:09 (`-t 6`), 21:10 (default), 21:15 (default). `num_thread` is a load option
  (`RUNTIME_OPTION_KEYS`, `ollama_provider.py:21`), so a caller that does not send AIAD's value forces a full reload
  (several seconds) and the next AIAD request reloads again. Tonight's extra callers were manual benchmarks (only
  health checks hit Ollama from MIA), but any `ollama run`/curl during the session would do the same. The resident
  model right now runs with 12 threads, not 6.
- **F2. `num_ctx` also ping-pongs.** Normal requests use 4096 (`router.py:46`); the thinking retry uses
  `THINK_CTX = 8192` with `allow_reload=True` (`core/staging.py:15,27`). Every thinking retry during the session
  reloads the model twice (to 8192 and back to 4096).
- **F3. AIAD's VRAM planner over-estimates KV by ~5× for this model.** `KV_BYTES_PER_TOKEN = 160 KiB`
  (`hardware/planner.py:35`); the real figure for qwen3.5:9b is 2 × 8 layers × 4 heads × 256 × 2 B = **32 KiB/token**
  (confirmed by the 128 MiB log line). The planner therefore thinks 8k context costs 1.25 GiB when it costs 256 MiB,
  and can refuse thinking or larger contexts that fit easily.
- **F4. Page cache, not services, fills WSL memory.** WSL working set is ~3–4 GB; the rest of `memory=` becomes page
  cache. `autoMemoryReclaim` only acts **after the VM has been idle for 5 minutes** [S2], and with the Tracker polling
  every 3 s and the collector on a WebSocket the VM is never idle in market hours. So during the session
  `memory=` is effectively the amount Windows loses.
- **F5. `AIAD_NUM_THREAD` will not become 12.** The installer only writes it when the key is missing
  (`install-suite.sh:255`, `grep -q ... ||`). It is already `6`, so it stays 6 after the WSL restart unless someone
  edits it.
- **F6. Context overflow is not graceful on this model.** The journal says "KV cache shifting is not supported for this
  context". `trade_desk` prompts are cut at 12 000 characters (`intelligence/runner.py:351`, ≈3–4k tokens for mixed
  English/numbers) plus up to 700–900 output tokens, which can exceed 4096.

## 1. Sources (all checked 8 Oct 2026)

| # | Source | Used for |
|---|---|---|
| S1 | Microsoft Learn, *Advanced settings configuration in WSL* (page date 2026-04-15, updated 2026-09-16) — https://learn.microsoft.com/en-us/windows/wsl/wsl-config | `memory` default 50 %, `processors` default = all logical CPUs, `swap` default 25 %, `autoMemoryReclaim` values (`disabled`/`gradual`/`dropCache`, **default now `dropCache`**), `sparseVhd` (new VHDs only), `vmIdleTimeout`, `.wslconfig` needs a VM restart |
| S2 | Microsoft Command Line blog, *WSL September 2023 update* — https://devblogs.microsoft.com/commandline/windows-subsystem-for-linux-september-2023-update/ | `gradual`: starts "after being idle for 5 minutes", empties a full cache in ~30 min; `dropCache` drops all cache on idle; needs cgroup v2; `wsl --manage <distro> --set-sparse true` |
| S3 | Ollama FAQ — https://docs.ollama.com/faq | `OLLAMA_FLASH_ATTENTION`, `OLLAMA_KV_CACHE_TYPE` (q8_0 ≈ ½ of f16 "very small loss"; high-GQA models may see larger impact), `OLLAMA_NUM_PARALLEL` default 1 and memory scales with parallel × context, `OLLAMA_MAX_LOADED_MODELS` default 3 × GPUs, `OLLAMA_MAX_QUEUE` 512, `keep_alive` semantics, default context 4096, systemd `Environment=` drop-ins, `ollama ps` processor column |
| S4 | llama.cpp server README — https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md | `-t/--threads`, `-tb`, `-ngl`, `-fa auto`, `-ctk/-ctv` (default f16), `-np`, `--prio` |
| S5 | llama.cpp *Token generation performance tips* — https://github.com/ggml-org/llama.cpp/blob/master/docs/development/token_generation_performance_tips.md | Even with **all layers on the GPU**, too many threads hurts: example `-t 1` 5.5, `-t 4` 9.1, `-t 7` 8.7 tok/s; "start with 1 and double" |
| S6 | Qwen3.5-9B model card — https://huggingface.co/Qwen/Qwen3.5-9B | Hybrid layout 8 × (3 × Gated DeltaNet + 1 × Gated Attention), 4 KV heads × 256; 262 144 native context; MMLU-Pro 82.5, GPQA-D 81.7, IFEval 91.5, LCB v6 65.6 vs Qwen3-30B 80.9 / 73.4 / 88.9 / 66.0; instruct sampling temp 0.7, top_p 0.8, top_k 20, presence_penalty 1.5 |
| S7 | Qwen3.5-27B model card — https://huggingface.co/Qwen/Qwen3.5-27B | 27B: MMLU-Pro 86.1, GPQA-D 85.5, IFEval 95.0; 35B-A3B: 85.3 / 84.2 / 91.9; family list (27B, 35B-A3B, 122B-A10B, …) |
| S8 | llama.cpp k-quants PR #1684 — https://github.com/ggml-org/llama.cpp/pull/1684 | Perplexity vs F16 (LLaMA 7B): F16 5.9066, Q6_K 5.9110, Q5_K_M 5.9208, Q4_K_M 5.9601 (+0.9 %); 13B: Q4_K_M +0.9 %, Q6_K +0.05 %. Quality is a smooth function of size; Q8_0 is closer to F16 than Q6_K |
| S9 | llama.cpp quantize README — https://github.com/ggml-org/llama.cpp/blob/master/tools/quantize/README.md | bits/weight (Q4_K_M 4.89 bpw) |
| S10 | systemd.resource-control(5) — https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html (fetch returned 403 tonight; semantics from systemd 249 man page on the machine: `man systemd.resource-control`) | `CPUWeight=` (1–10000, default 100, proportional, only under contention), `CPUQuota=` (hard cap, % of one CPU), `AllowedCPUs=` |
| S11 | Live machine journal/`/api/show`/`nvidia-smi`/AIAD DB (section 0) | Measured values |
| S12 | Notebookcheck, *Intel Core Ultra 9 275HX* — https://www.notebookcheck.net/Intel-Core-Ultra-9-275HX-Processor-Benchmarks-and-Specs.943094.0.html (secondary; Intel ARK not fetched) | 8 P-cores + 16 E-cores, 24 threads, 55 W base |

## 2. Item 1 — `.wslconfig`

| Key | Recommendation | Why | Risk | Measure |
|---|---|---|---|---|
| `memory` | **16GB** (acceptable up to 20GB; **not 24GB**) | WSL's working set is ~3–4 GB (F4, section 0). Everything above that becomes page cache that is not returned during the session [S2]. With 24 GB, Windows keeps ~7 GB for the OS, Defender, Chrome with the desk/dashboards, VS Code, Claude Code and the GPU driver's shared memory; tonight Windows was already compressing 5.6 GB with 12.8 GB in WSL. The model is 100 % on the GPU, so extra WSL RAM does not make the AI faster or better. 16 GB still gives MIA 4× its working set for batch/replay jobs | If a replay/backtest job ever needs >12 GB, it swaps; then raise to 20 GB | Windows: `Get-Counter '\Memory\Available MBytes'` ≥ 6 000 during the session; `vmmemWSL` working set; WSL: `cat /proc/pressure/memory` `some avg60` ≈ 0 |
| `processors` | **16** (20 acceptable; 24 not recommended) | WSL needs little CPU (load ≤4, PSI ≈0 on 12 CPUs). The vCPU count is a **cap**, not a reservation: 16 means WSL can never take more than ⅔ of the machine, so Windows (the browser you trade from, the GPU driver path, Defender) always has ≥8 cores even if a WSL job runs away. 24 = WSL can starve the desktop. On this hybrid CPU, WSL vCPUs float across P- and E-cores under Windows' scheduler, so more vCPUs does not mean more P-core time | Long CPU-only batch jobs take somewhat longer | WSL `nproc`=16; PSI `cpu some avg10` < 5 % in the session; Windows Task Manager CPU < 80 % |
| `swap` | **4GB** (keep) | Default would be 25 % of RAM ≈ 8 GB [S1]; 4 GB is enough with a 16 GB VM and a 4 GB working set; it absorbs spikes instead of OOM-kills | Heavy swapping would hide a leak | `free -g` swap used; alert if >2 GB |
| `autoMemoryReclaim` | **gradual** (keep) | Both modes only act after 5 min idle [S2], so neither helps in market hours; overnight `gradual` returns cache over ~30 min without throwing away the SQLite/model-file cache all at once. Needs cgroup v2 (present). Note the default is now `dropCache` [S1] | None material | `vmmemWSL` falls in the evening when WSL is quiet |
| `sparseVhd` | **Leave off now**; optional later: `wsl --manage Ubuntu-22.04 --set-sparse true` in a weekend window after `wsl --export` | Disk space only, no performance gain; the `[experimental] sparseVhd=true` key affects **new** VHDs only [S1]; converting the live disk needs WSL stopped | Converting a live distro without a backup | `DISK_*` thresholds in `deploy/ops.conf` already watch free space |
| `vmIdleTimeout=-1`, `networkingMode=mirrored` | Keep | Required by the current DNS/Ollama fixes and always-on stack | — | — |

Apply only outside the freeze (`wsl --shutdown` is forbidden 08:15–15:45 on trading days, `deploy/ops.conf`).

## 3. Item 2 — `AIAD_NUM_THREAD` and the "50 % CPU" rule

- **Does `num_thread` matter at 100 % GPU?** Little for speed, but not zero: llama.cpp still runs a CPU thread pool
  for graph scheduling/sampling, and its own guidance shows more threads can be *slower* even with every layer on the
  GPU [S5]. On a hybrid CPU, threads that land on E-cores make the pool wait on the slowest thread.
- **Recommendation: a fixed `AIAD_NUM_THREAD=6`** (current value; do not tie it to `processors`). Test 4 vs 6 vs 8
  off-hours and keep the fastest; expect ±5 %. The bigger issue is F1: **every caller must load with the same value**
  or the model reloads. Two options (user decision D3): (a) keep sending `num_thread` from AIAD and never run manual
  `ollama run`/curl against the session model in market hours; or (b) stop sending `num_thread` at all (Ollama's
  default) and put the CPU guard in systemd instead, so any caller matches the loaded instance.
- **Is "50 % CPU via num_thread" the right guard? No.** `num_thread` limits only llama.cpp's compute threads; the
  Ollama server, HTTP threads (`using 11 threads for HTTP server`), the vision projector and aiad-api are unbounded,
  and it does nothing for any other process. The correct guard for trading-service headroom is the kernel scheduler:
  - `ollama.service`, `aiad-api.service`, `aiad-web.service`: **`CPUWeight=20`** (default 100) and **`Nice=10`**.
    Weight is work-conserving: the AI can still use idle CPU at night, but under contention MIA gets 5× the share [S10].
  - Optional hard cap, if the user wants "never more than half": **`CPUQuota=800%`** on `ollama.service` (= 50 % of
    16 vCPUs). Hard quotas throttle in 100 ms periods, so AI latency gets spikier; use only if weights prove insufficient.
  - Do **not** use `AllowedCPUs=` pinning: WSL vCPU numbers do not map to fixed P/E cores.
  - MIA units stay at default weight 100 (optionally 200 for `mia-tracker`, `mia-orchestrator`, `mia-collector`,
    `mia-athena`).
- **Measure:** `systemctl show ollama -p CPUWeight,Nice`; PSI `cpu some avg10` during an AIAD thinking request;
  Tracker poll latency (`curl -w '%{time_total}' http://127.0.0.1:8002/health`) p95 with and without an AI request
  running.

## 4. Item 3 — Ollama settings

| Setting | Recommendation | Why | Risk | Measure |
|---|---|---|---|---|
| `num_ctx` | **8192 for every request and the warm load** (one value; removes F2 reloads) | KV for this model is 32 KiB/token (F3): 4k = 128 MiB, **8k = 256 MiB, 16k = 512 MiB, 32k = 1 GiB** (f16). Free VRAM tonight ≈1.5 GiB with the desktop holding ~2.1 GiB, so 8k is +128 MiB and safe; 16k fits but leaves <1 GiB for desktop growth. Observed prompts peak ~2.9k tokens, but `trade_desk` can reach ~4k + output (F6) and thinking already needs 8k | 8k raises prompt-processing time only for long prompts; nothing for short ones | `ollama ps` CONTEXT 8192, `nvidia-smi` used < 11 000 MiB; journal shows no reload between normal and thinking requests |
| Flash attention | **No change** (already on via `auto`) | Journal: "Flash Attention enabled" [S11]; Ollama/llama.cpp default is auto [S3, S4] | — | journal line on each load |
| KV cache type | **Keep f16** (do not set `OLLAMA_KV_CACHE_TYPE=q8_0`) | Saves only 64 MiB at 4k / 128 MiB at 8k on this model; FAQ warns high-GQA models can lose more quality [S3] (this one is 4:1 GQA) | — | — |
| `keep_alive` in market hours | **Keep `-1` 08:55–15:45 (current)**; 30 m outside | Residency costs 8.4 GiB VRAM that nothing else in the trading stack needs; a cold load is several seconds plus TTFT vs 1.7 s warm | If the desktop grows into VRAM, Windows pages GPU memory → slower AI, not a trading outage | `nvidia-smi --query-gpu=memory.used --format=csv -l 30` in the session |
| `OLLAMA_NUM_PARALLEL` | **1 (keep)** | One GPU; two slots split throughput and add per-slot KV/recurrent state [S3]. A long thinking answer (2 500 tokens ≈ 90 s at 27 tok/s) does block a desk question queued behind it — fix that in AIAD scheduling (priority for desk questions) before adding slots | Queue wait during long answers | AIAD request latency minus generation time |
| `OLLAMA_MAX_LOADED_MODELS` | **1** (drop-in on `ollama.service`) | Default is 3 per GPU [S3]. q8 (8.4 GiB) + Q4 fallback (~6.6 GiB) cannot both fit in 12 GiB; a second model would either evict the session model or load partly on the CPU (the 3–6 tok/s regime). One model makes behaviour deterministic: the fallback replaces the session model, it never co-resides | A fallback switch costs one reload | `ollama ps` shows exactly one model all session |
| `OLLAMA_GPU_OVERHEAD` | Optional **1 GiB** (`1073741824`) | Makes Ollama's fit check reserve room for the desktop's share of VRAM so a reload never chooses a partial CPU split; listed in the server config (S11), not documented in the FAQ | Could push a borderline model to partial offload | `ollama ps` stays 100 % GPU after reloads |
| `OLLAMA_VULKAN=true` | Investigate, no change yet | Journal shows "GPU discovery watchdog timed out" on the Vulkan path at start-up; CUDA is the path in use | — | Ollama start-up time in journal |

## 5. Item 4 — Is `qwen3.5:9b-q8_0` the right "best results" model?

**Yes, for market hours.**

- Within what fits 100 % on a 12 GiB laptop GPU next to a ~2 GiB desktop, Qwen3.5-9B is the strongest published
  option we found: the model card puts it **above Qwen3-30B** on MMLU-Pro (82.5 vs 80.9), GPQA-Diamond (81.7 vs 73.4)
  and IFEval (91.5 vs 88.9) [S6]. A "14B-class" model from the previous generation (Qwen3-14B, which ran here at
  ~39 tok/s) is not on that card; since it is smaller than Qwen3-30B, our inference is that it would not beat
  Qwen3.5-9B. Treat that as inference, not a published head-to-head.
- **q8 vs Q4:** published llama.cpp data shows Q4_K_M ≈ +0.9 % perplexity vs F16 and Q6_K ≈ +0.05–0.07 % [S8];
  Q8_0 is closer still. So q8 buys a small but real quality margin, and it fits with room for 8–16k context because
  this hybrid model's KV is tiny (F3). "Q4 with a larger context" gains nothing: context is already cheap on q8.
- **Bigger models:** Qwen3.5-27B is clearly better on paper (86.1 / 85.5 / 95.0 [S7]) but needs ~16 GB at Q4 and
  measured 3–6 tok/s here with 37–45 % on the CPU — that also burns CPU the trading services need. The MoE
  35B-A3B (85.3 / 84.2 / 91.9 [S7]) only runs here with experts in system RAM on the CPU; it is an **evening/after-
  market experiment**, not a market-hours model.
- "~90 % GPU, rest RAM" does not apply to a model that fits fully: putting layers in RAM is exactly what made 27B slow.
- **Sampling (user decision D5):** AIAD sends `temperature 0` (greedy) for analysis. The card recommends temp 0.7,
  top_p 0.8, top_k 20, presence_penalty 1.5 for instruct use [S6]. Greedy is good for reproducible validator checks;
  if answers show repetition or loops, move to the card's values for free-text tasks only.

## 6. Item 5 — Protecting market-hours latency

1. CPU weights/nice on the AI units (section 3) — the main protection; the trading services keep priority under any
   AI load.
2. One model, one context, one thread count (sections 3–4) — no surprise reloads mid-session.
3. No manual `ollama run`, benchmarks or model pulls 08:15–15:45 (a pull also saturates disk and network). Add to
   `docs/PROCESS.md` if accepted.
4. GPU contention with the desktop: ~2.1 GiB of VRAM is used outside WSL. Set Chrome/Edge (the desk) to the
   integrated GPU in Windows *Settings → System → Display → Graphics* ("Power saving") if the laptop's display path
   allows it; this frees VRAM headroom and keeps browser compositing off the GPU the model uses. Windows setting —
   user decision D6.
5. Power: on AC and the Windows "Best performance" power mode during the session, so Windows does not steer WSL
   vCPU threads to E-cores or down-clock (hybrid scheduling). User decision D6.
6. Watch: add GPU memory used, `ollama ps` processor split, and PSI cpu/memory to the session recorder or `mia doctor`
   (follow-up ticket if wanted).

## 7. Apply list (exact settings; outside the freeze only)

`%UserProfile%\.wslconfig` — then `wsl --shutdown` after 15:45 / before 08:15:

```ini
[wsl2]
memory=16GB
processors=16
swap=4GB
vmIdleTimeout=-1
networkingMode=mirrored

[experimental]
autoMemoryReclaim=gradual
```

`/etc/systemd/system/ollama.service.d/zz-resources.conf` (new; keeps the existing `marketmind.conf` netdns drop-in):

```ini
[Service]
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_CONTEXT_LENGTH=8192"
CPUWeight=20
Nice=10
```

`/etc/systemd/system/aiad-api.service.d/zz-resources.conf` and the same for `aiad-web.service`:

```ini
[Service]
CPUWeight=20
Nice=10
```

Then `systemctl daemon-reload && systemctl restart ollama aiad-api aiad-web` (outside the freeze).
Note: `OLLAMA_CONTEXT_LENGTH` only sets the default for callers that send no `num_ctx` (the warm load, manual calls);
AIAD's chat requests send `num_ctx=4096` explicitly, so 8192 everywhere also needs the code change below.

`/etc/aiad/aiad.env`: `AIAD_NUM_THREAD=6` (unchanged; fixed, not derived from `processors`),
`AIAD_SESSION_KEEP_ALIVE=-1`, `AIAD_KEEP_ALIVE=30m` (unchanged).

Code changes (tickets, not config): make the router's default `num_ctx` and `THINK_CTX` the same value (8192) and
send it on the warm load too; replace the fixed 160 KiB/token KV estimate with one computed from the GGUF metadata
(`attention layers × kv_heads × (key+value length) × bytes`); make the installer not derive `AIAD_NUM_THREAD` from
`nproc` on GPU machines. These need tests and go through the board; the installer should write the drop-ins above
so they survive reinstall.

Not to apply: `OLLAMA_KV_CACHE_TYPE=q8_0`, `processors=24`, `memory=24GB`, `AllowedCPUs=` pinning, a second resident model.

## 8. Decisions for the user

| # | Decision | Panel recommendation |
|---|---|---|
| D1 | `memory` 16 GB vs 20 GB vs 24 GB | 16 GB (20 GB if you run big replay jobs on this laptop) |
| D2 | `processors` 16 vs 20 vs 24 | 16 |
| D3 | CPU guard: systemd `CPUWeight`/`Nice` (soft) and optionally `CPUQuota=800%` (hard), versus `num_thread` alone | Weights + nice now; add the hard quota only if PSI shows MIA waiting during AI requests. Then choose (a) keep sending `num_thread` or (b) stop sending it |
| D4 | Context 8192 everywhere (+128 MiB VRAM) vs 16384 (+384 MiB) | 8192 |
| D5 | Keep greedy decoding vs the model card's instruct sampling for free-text tasks | Keep greedy for validated analysis; card values for chat/free text if repetition appears |
| D6 | Windows-side: browser on integrated GPU; AC power + "Best performance" in market hours | Yes, if the display path allows it |
| D7 | After-market experiment with Qwen3.5-35B-A3B (experts on CPU) | Optional, evenings only; never in market hours |

## 9. Specialist decision (8 Oct, ~22:00 IST) — CPU guard (D3) and the user's other decisions

User decisions 8 Oct ~21:35: D1 16 GB / D2 16 threads (`.wslconfig` written by the lead), D3 "check with specialist",
D4 8192 everywhere, session rules, Morning Check power reminder, D7 as a follow-up.

**D3 decision: option (a) — `CPUWeight=20` + `Nice=10` on `ollama`, `aiad-api`, `aiad-web`, a fixed
`AIAD_NUM_THREAD=6`, and no hard `CPUQuota`.**

Reasoning (sources checked 8 Oct 2026):

- cgroup v2 `cpu.weight` is proportional and **work-conserving**: "only children which can make use of the resource
  at the moment participate in the distribution" (Linux kernel, *Control Group v2*,
  https://docs.kernel.org/admin-guide/cgroup-v2.html). With weight 20 against the MIA units' default 100 in the same
  `system.slice`, MIA wins every contended period (≥5:1 per unit), while the AI still uses idle CPU in the evening.
- systemd: `CPUWeight=` splits CPU "among all units within one slice relative to their CPU time weight", and setting
  it makes systemd enable the `cpu` controller on demand; `CPUQuota=` is an absolute cap "relative to the total CPU
  time available on one CPU" (systemd.resource-control(5), source
  https://github.com/systemd/systemd/blob/main/man/systemd.resource-control.xml; the freedesktop.org page returned
  403). The live machine runs cgroup v2 with systemd 249 (section 0), which supports both.
- A quota (`cpu.max`) throttles a group whenever it exceeds its budget in a period, even on an idle machine
  (kernel doc, `cpu.max`, `nr_throttled`). The session model is **100 % on the GPU**, so Ollama's CPU use is small
  (sampling, scheduling, HTTP); a quota would only bind in a bad case (a model spilling to the CPU) and would then
  add latency spikes to the AI without giving MIA anything the weight does not already give it. Not chosen; it stays
  available (`CPUQuota=800%` in the same drop-in) if PSI shows MIA waiting during AI requests.
- `Nice=10` (systemd.exec(5), https://github.com/systemd/systemd/blob/main/man/systemd.exec.xml: -20..19, larger =
  fewer resources) only orders threads *within* a cgroup once the cpu controller is on; it is the fallback if the
  controller were ever not enabled. Cheap, no downside.
- `num_thread`: llama.cpp's guidance shows more threads can be slower even with every layer on the GPU
  (https://github.com/ggml-org/llama.cpp/blob/master/docs/development/token_generation_performance_tips.md, `-t 4`
  9.1 vs `-t 7` 8.7 tok/s). A fixed 6 bounds the compute pool if a model ever spills to the CPU (6 of 16 vCPUs) and
  keeps one load option for every caller. Sub-choice: AIAD **keeps sending** `num_thread` (D3 option (a)); manual
  `ollama run`/benchmarks are banned in the session (below), which removes the F1 reloads.
- Not used: `AllowedCPUs=` (WSL vCPUs do not map to fixed P/E cores).

**Implemented (installer, idempotent; tests in `tests/ops/test_ai_resource_guard.py`, `aiad/tests/test_session_context.py`):**

- `/etc/systemd/system/ollama.service.d/zz-resources.conf`: `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`,
  `OLLAMA_CONTEXT_LENGTH=8192`, `CPUWeight=20`, `Nice=10`. Ollama restarts only when the file changes, and never
  inside the freeze (then the values apply at the next restart). The netdns `marketmind.conf` drop-in is unchanged.
- `/etc/systemd/system/aiad-{api,web}.service.d/zz-resources.conf`: `CPUWeight=20`, `Nice=10` (both units are
  restarted by the installer's "start AIAD" step).
- `AIAD_NUM_THREAD=6` is written on every install. **Override:** add `AIAD_NUM_THREAD_PINNED=1` to
  `/etc/aiad/aiad.env` next to your own `AIAD_NUM_THREAD=N`; the installer then keeps N.
- Context: one `SESSION_CTX = 8192` (`aiad/src/aiad/hardware/planner.py`) for the router default, the thinking retry
  (`THINK_CTX`) and the warm load (which now sends `num_ctx` 8192 with `num_thread`), so a thinking retry reuses the
  loaded model. A resource-failure retry still halves it (4096).
- KV estimate: measured per-model value `KV_BYTES_BY_PREFIX` (`qwen3.5:9b*` = 32 KiB/token, from the live 128 MiB at
  4096); unknown models keep the conservative 160 KiB. Used by the planner, the auto model pick and the admission view.
- Session rule: `scripts/ollama-upgrade.sh` refuses inside the 08:15–15:45 trading-day freeze (reads
  `deploy/ops.conf` through `scripts/mm_policy.py state`), also when run by hand or by a forced hotfix-lane Update;
  the installer skips model checks/pulls then. Manual `ollama run`/benchmarks in the freeze remain a process rule
  (add to `docs/PROCESS.md`).
- Morning Check prints: "Reminder: Windows on AC power and 'Best performance' power mode during market hours (not
  checked)". Never part of the verdict. Not checked because `powercfg` shows the power *plan*, not the Windows 11
  power-mode slider, so a read from WSL would not be reliable.

**Measure after the change:** `systemctl show ollama aiad-api -p CPUWeight,Nice` (20 / 10);
`cat /sys/fs/cgroup/system.slice/ollama.service/cpu.weight` (20); `ollama ps` CONTEXT 8192, one model;
PSI `cpu some avg10` during a thinking request; Tracker `/health` p95 with and without an AI request.

### Follow-ups (board-ready)

- **Optional after-market Qwen3.5-35B-A3B experiment (D7), evenings only.** Owner: Claude. Outside 08:15–15:45 only;
  pull and test after 16:00, unload (`keep_alive 0`) before 22:00. Measure tok/s, `ollama ps` GPU/CPU split, PSI cpu,
  Windows available memory, and quality on 10 saved desk questions vs `qwen3.5:9b-q8_0`. Acceptance: a written result
  in `docs/reviews/`; never becomes the session model without a separate user decision; delete the model if not
  adopted (disk). Needs `OLLAMA_MAX_LOADED_MODELS=1` (already set) so it replaces, never co-resides with, the
  session model.
- KV estimate from GGUF metadata (`/api/show`: attention layers × kv heads × (key+value length) × 2 B) instead of the
  per-prefix table, so new hybrid models need no code change.
- `docs/PROCESS.md`: add "no manual `ollama run`, benchmarks or pulls 08:15–15:45 on trading days".
- Consider the same CPU guard for `aiad-knowledge-intake` / `aiad-reference-daily` if they run in market hours.
