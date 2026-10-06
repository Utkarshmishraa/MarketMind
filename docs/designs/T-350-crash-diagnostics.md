# T-350: live-laptop crash diagnostics

Status: proposal. Nothing here changes a live setting. User report (6 Oct): the live laptop (RTX 5070 Ti, Windows,
WSL2 Ubuntu-22.04, Ollama qwen3:14b on the GPU, many services, 12 timers, signal-engine collector, dashboard panels
polling every 10 to 60 s) "crashed twice during the live session"; the user relaunched it. We do not know whether
Windows rebooted, WSL died, or only the MIA stack/page restarted.

## Evidence tool (this task)

`Crash-Report.cmd` (or the MarketMind Tools menu, entry "crash") runs `scripts/Collect-CrashReport.ps1`, which is
read-only. It prints about 30 lines of plain words and writes the details to
`%LOCALAPPDATA%\MarketMind\crash-report-<time>.txt`, with secrets redacted. Inside WSL it runs
`scripts/crash_report_wsl.sh` as root. Run it right after a crash, before rebooting again if possible.

## Likely causes for this setup, ranked

1. **WSL memory pressure (OOM) or Windows memory starvation.** WSL2 defaults to about half of RAM with no cap
   behind it; a 14B model, the stack, builds and the browser can push Windows into paging, after which vmmem is
   killed or the whole UI freezes. Evidence: OOM lines in `dmesg`, vmmem at the top of the process list, low free RAM.
2. **GPU VRAM exhaustion or a driver reset (TDR, 4101/4116 nvlddmkm).** qwen3:14b plus a display and a browser
   leaves little headroom on 16 GB; a long context or a second loaded model can tip it. Evidence: TDR events,
   nvidia-smi memory near total, throttling reasons, high temperature.
3. **Sleep / Modern Standby / hibernate or a power plan switching on battery.** Laptops sleep on lid or idle; WSL
   and Ollama do not survive well. Evidence: Kernel-Power 42, `powercfg /lastwake`, `powercfg /requests`.
4. **Windows Update restart or active-hours miss** (events 19/20/43/1074). Evidence in the same log.
5. **Thermal or power fault, kernel crash** (Kernel-Power 41 without 1074, 6008, BugCheck 1001, WHEA). Evidence:
   the report lists these first and names the next step.
6. **MIA service restarts** (`NRestarts`, watchdog heals) that look like a crash from the browser: the page loses
   its API for a few seconds. Evidence: unit restart counts, `journalctl -p err`, watchdog log.
7. **Browser tab or page closed or discarded** (many polling panels in one tab, memory saver). Evidence: no other
   finding. The report then says "No crash evidence found".

## What a mitigation PR could contain (proposals, to be decided after the report)

- Windows-side `.wslconfig` template written by the installer only on an explicit user action: leave 8 GB for
  Windows (`memory=` total minus 8 GB), `swap=` modest (8 GB), `processors=` leave 2 to 4 cores, optional
  `autoMemoryReclaim=gradual`. Needs `wsl --shutdown` to take effect, so it is applied only after the close.
- VRAM headroom: AIAD sets Ollama `keep_alive` short (for example 5 m, not forever) outside the committee window,
  caps context length, refuses to load a second large model, and records loaded model and VRAM into the heartbeat.
  AIAD owns this; MIA only reads the status.
- Power: documented one-time steps or an opt-in script to set Sleep and Hibernate to Never on AC, disable USB
  selective suspend and Modern Standby network connectivity, and set Windows Update active hours/pause on trading days.
- Observability: a lightweight "last known good" breadcrumb (boot id, WSL uptime, GPU memory) every minute to the
  existing watchdog log so the next crash report can show the minute before failure.
- Polling: stagger the 10 to 60 s dashboard polls and back off when a request fails, to lower load during a restart.

None of these is implemented by T-350. Each needs its own task, a user decision for live settings and a review.
