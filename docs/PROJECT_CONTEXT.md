# Project context

Written 7 Oct 2026 for a fresh agent on a new machine. It uses the code at `5b3d17e` and the board, audit and ops
docs as sources. Where an older document disagrees with the code, the code wins. Known disagreements are listed in
`CURRENT_STATE.md`.

## 1. What the product is for
The user trades Indian index and stock options intraday on Zerodha. MarketMind has **two jobs** (user, 6 Oct 2026):

1. **Create alerts.** Find intraday setups, mainly NIFTY options first, with stock ideas on paper. Each setup goes
   to an Orchestrator approval inbox with entry, stop and targets, honest evidence and live-quote checks.
2. **Track the user's own trades.** Read the user's real fills from Kite (read-only), compute P&L, charges,
   R-multiples and outcomes, warn on stops and early exits, and build a personal analytics, or "intelligence",
   page.

It is **decision support only**. It never places orders, and the user executes every trade manually in Kite.
The user compares it against a commercial alert app ("Liquide", see `LIQUIDE_PLAN.md`). The goal moved from
"mimic Liquide" (2 Oct) to "beat it on accuracy and timing with nothing hard-coded" (5 Oct).

## 2. The system in one paragraph
Everything runs inside WSL Ubuntu-22.04 on a Windows PC, as systemd services from one clone in `/opt/marketmind`.

- **Server** (`:8000`, Python/FastAPI) owns the Kite session, quotes, portfolio, news and research services.
- **The web client** (Next.js; `:3000` inside its container, published on 127.0.0.1:4000 live) is the main UI. It has a dashboard, an Orchestrator tab, personal
  trades, portfolio, live charts, Market Insight, session control and settings.
- **The Orchestrator** (`:8001`) is the only decision authority. It runs the NIFTY decision pipeline, the
  idea engine (staged/equity/intraday-option families), risk and alert-quality gates, the approval inbox, alert
  budget and history, early-exit warnings, picks and observed signals. It also serves its own desk dashboard at
  `/dashboard`.
- **The Trade Tracker** (`:8002`) holds trade lifecycles, the user's personal trades from fills, personal stops
  and analytics.
- **Insight data** (`:8004`) builds option-chain and OI analytics from Kite; the app's Market insights page shows them (the old `:4173` UI was retired 17 Oct, T-899).
- **The signal engine** (`mia-collector :8005`) is a 44/200-EMA pullback collector in observe-only mode.
- **Batch jobs** (16:00–20:00 IST) build history, the backtest, the scoreboard and the session bundle.
- **AIAD** (`:8766` API, inside the stack; its screens are the MIA app's AI tab) is the AI app, with local Qwen via Ollama. It explains, and never decides.
- **A watchdog** heals services. The Windows launcher, Update, Repair and Tools `.cmd` scripts are the only
  interface on the live machine.

## 3. Machines
- **RTX 5070 Ti laptop** (`LAPTOP-33V4IGM1`, Windows account `vasun`, checkout `C:\DONOTDELETE\MarketMind`)
  - The only live machine. It owns the Kite login and runs the market session, the nightly batches and all
    acceptance testing.
  - WSL uses mirrored networking.
  - Two Windows users share it (`vasun`, `utkarsh`), and the shared data lives in `C:\ProgramData\MarketMind`.
- **RTX 2060 desktop** (checkout `D:\Projects\MarketMind`)
  - Development only. It never logs in to Kite, so "Kite expired" there is normal.
  - It reaches the live machine read-only over the home LAN at `http://192.168.1.14:3010`.

## 4. What has been built (high level, newest last)
- **2–3 Oct:** MIA stabilised on WSL/systemd. The Orchestrator approval inbox and idea engine landed, and Liquide
  staged alerts were reverse-engineered and replayed (`replay_lab/reference_alerts.json`).
- **4 Oct:** MarketMind bundle (MIA + AIAD in one repo), single board `docs/BOARD.md`, Insight rebuilt on Kite
  (`insight_data`), AI responsibility moved to AIAD (`AI_MIGRATION_PLAN.md`).
- **5 Oct:** first live SHADOW session. The release gate runs on every push, and the batch chain, backtest, ban
  list and morning go/no-go were added.
- **6 Oct:** **Milestone M1**, the first live session on the deployed build ("helpful"). That day also brought
  the product review, the trader-coach and Learn mode, Today's picks, Observed signals, Rules and limits, the
  crash report tool and the header navigation UI. It also brought the **forensic audit** (`docs/audit/2026-10/`,
  verdict PREVIEW ONLY) and Tailscale scripts.
- **7 Oct night batch** (`bc562e9` … `5b3d17e`):
  - **Audit fixes:** session schedule (T-360), fail-closed gates (T-362), provenance stamps (T-365),
    indicators (T-369), Insight definitions (T-372), reliability (T-374), tests (T-375) and rules fixes (T-377).
  - **UI:** layered header, Orchestrator desk alert cap and history, personal trades fixes and analytics,
    dashboard rework and live chart ranges/levels.
  - **Access:** LAN read-only access working in WSL mirrored mode on port 3010.
  - **Research:** the index-options 10-year test (no profitable setup found).

## 5. Why the big decisions were made (short; full list in `DECISIONS.md`)
- **Decision support only:** a hard safety rule from day one. The user executes manually.
- **One live machine:** Kite allows one session per API key, and coordinating two live machines failed.
- **WSL + systemd, scripts only on the live machine:** the Claude session on the live machine cannot run root WSL
  commands, so every operation must be a one-click script.
- **Honest labels, PREVIEW ONLY:** the audit found no measured edge. The option families are net-negative after
  costs, and the signal engine has no edge. Anything shown is an observation, not a recommendation, until a clean
  out-of-sample test shows positive after-cost expectancy.
- **Primary-source rule (D-004):** several "facts" turned out wrong when checked, such as the 15:30 close after
  the NSE closing-auction change of 3 Aug 2026.
- **No paid services:** the user's choice (6 Oct). Tailscale is the free off-network path. Cloudflare and paid
  data vendors were rejected.
