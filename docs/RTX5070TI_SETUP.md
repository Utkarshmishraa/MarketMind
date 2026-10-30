# RTX 5070 Ti analysis machine — install and AI providers

This machine runs the live analysis. It uses local **Qwen3 14B** (12 GB VRAM) and, while local quality is
being proven, may also ask **Claude** and **Codex** through their official command-line tools using your
subscriptions. Whichever is not at its usage limit answers. Every answer records which provider gave it,
and local Qwen can answer the same questions in the background so we can measure when to switch Claude and
Codex off (user decision, 4 Oct 2026).

What leaves the machine when cloud providers are on: only the evidence package AIAD builds for one
decision or one text task (prices, indicators, reasons — never credentials, tokens or account data;
AIAD rejects those before any model call). Nothing is sent while `AIAD_ANALYSIS_PROVIDERS=local`.

## 1. Install (once)

Windows PowerShell **as administrator**, in a folder of your choice:

```powershell
git clone https://github.com/Utkarshmishraa/MarketMind.git
cd MarketMind
git checkout main        # or develop until the release PR is merged
.\bootstrap.ps1 -AnalysisProviders "claude,codex,local" -LocalShadow -InstallCloudCli
```

The installer sets up WSL + MIA + AIAD + Ollama, pulls `qwen3.5:9b` and `qwen3.5:9b-q8_0` (12 GB GPU), sets
`AIAD_PREFERRED_LOCAL_MODEL=qwen3.5:9b-q8_0` (fully on the 12 GB GPU; qwen3.5:9b is the fast fallback; 8 Oct benchmark) and `AIAD_NUM_THREAD` (half the WSL CPUs), upgrades Ollama to the latest stable release and sets the idle keep-alive (`AIAD_KEEP_ALIVE=30m`: outside the market session an unused model unloads after 30 minutes; inside a told session it stays until the session end, owner decision 30 Oct 2026, T-2459), installs the two CLIs and creates the **MarketMind** desktop icon.
Plain `.\Launch-MarketMind.cmd` works too; it installs local-only (no cloud providers).

## 2. Log the CLIs in (once, as the service user)

AIAD runs as the Linux user `mia`, so the CLIs must be logged in as that user:

```powershell
wsl -u root -- runuser -u mia -- env HOME=/var/lib/mia claude      # then type /login, follow the link, then /exit
wsl -u root -- runuser -u mia -- env HOME=/var/lib/mia codex login
wsl -u root -- marketmind ai check                                  # claude OK / codex OK / RATE_LIMITED
```

## 3. Daily use

- MIA → **Session control** (top of the sidebar): Zerodha login, health, SHADOW/forwarding, recorder, notes, Liquide screenshots.
- The live-session recorder starts by itself every weekday at 08:50 IST (`mia-recorder.timer`) and stops at 15:35.
- After the close: `python -m replay_lab.tools.session_review --date <YYYY-MM-DD>` (from `/opt/mia`) summarises decisions, ideas, AI statuses and outcomes.
- `wsl -u root -- marketmind ai check` — which providers answer right now.
- `wsl -u root -- marketmind ai compare` — how often local Qwen agrees with the cloud answers it shadowed.

## 4. Change the order or switch cloud off

Edit `/etc/aiad/aiad.env` (or re-run `bash scripts/install-suite.sh --analysis-providers ...` inside WSL):

| Setting | Meaning |
|---|---|
| `AIAD_ANALYSIS_PROVIDERS=claude,codex,local` | Claude first; if limited, Codex; then local Qwen |
| `AIAD_ANALYSIS_PROVIDERS=local,claude,codex` | Local first; cloud only when local fails validation |
| `AIAD_ANALYSIS_PROVIDERS=local` | Local only — the end state once `ai compare` is good enough |
| `AIAD_PREFERRED_LOCAL_MODEL=qwen3.5:9b-q8_0` | The session model on a 10 GB+ GPU (installer sets it when unset or `auto`). `auto`: largest installed instruct Qwen that fits the GPU fully; a tag pins one. Used when it fits in free memory |
| `AIAD_NUM_THREAD=6` | CPU threads for model layers that do not fit on the GPU: half the CPUs WSL sees (`processors=` in `.wslconfig`), so MIA keeps CPU headroom |
| Retired AIAD market-window override | No longer read (G9, 24 Oct 2026): the host watchdog tells AIAD the session end (`ai-router warm --until HH:MM`) when it loads the model once at the window start; no request keeps the model beyond that end. The former keep-alive override is not read either |
| `AIAD_KEEP_ALIVE=30m` | How long the model stays after a request outside a told market session; in session it stays until the told session end (T-2459) (Ollama's default is 5 minutes) |

Then `wsl -u root -- systemctl restart aiad-api`.

## 5. Cut-over plan to local only

1. Week 1: `claude,codex,local` + shadow. Review `marketmind ai compare` and sample answers daily (board T-122).
2. When local agreement is consistently high and the after-market reviews show no important misses: `local,claude,codex`.
3. Then `local`, and uninstall the CLIs if you like (`npm uninstall -g @anthropic-ai/claude-code @openai/codex`).
