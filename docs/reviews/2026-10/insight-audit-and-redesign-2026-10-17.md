# Market Insight: authenticity audit and redesign specification (17 Oct 2026)

**Status:** read-only research for the lead (Claude, product owner). No code, test, baseline or `docs/BOARD.md` change was made.
**Owner's complaint (16–17 Oct):** the Market Insight page "never got reviewed and re-designed; most details are too lengthy text and
hardly any visuals; unnecessary waste of space… verify that all the details are correct as we copied it from a friend's website, so
authenticity is required."
**Rule applied (CLAUDE.md, D-004):** a market rule, formula or threshold is accepted only from a primary source (NSE, SEBI, the
exchange, the broker's docs) or the standard textbook definition, with the URL and the date it was read. The copied site, its code
comments and the owner's word are not sources.

**Surfaces audited**
| Surface | Files | Served? |
|---|---|---|
| Next.js Market Insight page (`/market-insight`, :3300) | `mia/athena/app/client/app/market-insight/page.jsx` → `components/market-insight/MarketInsightSwitch.jsx` → `v2/MarketInsightV2.jsx`, `v2/ContextBand.jsx`, `v2/Questions.jsx`, `v2/parts.jsx`, `v2/model.js`, `v2/teach.js`, `v2/oi-format.js`, `v2/TickValue.jsx`; panels it embeds: `SmartMoneyTab.jsx` (`SmartMoneyBlock`), `SignalRadarTab.jsx` (`SignalBlock`), `TickerBar.jsx`, `OiAnalyticsTab.jsx`, `AtmSignalsTable.jsx`, `ui.jsx` (`BuildupPill`), `lib/labels.js` | Yes (Docker client :3300) |
| Insight data service (:8004) | `mia/insight_data/options.py`, `chain.py`, `signals.py`, `signals_api.py`, `atm_api.py`, `history_api.py`, `providers.py`; config `mia/config/insight_signals.yaml`, `market_context.yaml`, `market_rates.yaml`, `session_schedule.yaml`; config route `app/api/market-insight/context` → `lib/server/market-insight/context-*.js` | Yes (Docker `insight-data`) |
| "Project insight" copy of the friend's site | `mia/Project insight/index.html` (title "Project Insight \| mybullandbear"), `source/app.js`, `source/components/*.js`, `server.cjs` (:4173 proxy to :8004), `readme.txt` (525 KB: concatenated component source, not a readme) | **Not in the Docker stack** (`deploy/docker/compose.yaml` has no :4173 service; only the legacy `mia/scripts/bootstrap-wsl.sh:263-273` starts it). `curl 127.0.0.1:4173` → no answer (17 Oct). |

**How the evidence was gathered (17 Oct, Saturday, market closed).**
1. Code read of every file above, with file:line for every metric.
2. The live page `http://127.0.0.1:3300/market-insight` in the built-in browser, read-only. Live state: weekend, **Kite session
   expired** (Kite was not touched). The page showed the recorded snapshot data (PCR 0.55, build-up counts, "Flow agreement 100 / 100")
   next to an UNAVAILABLE spot and OI.
3. To measure the full layout, the same live page was fed the **SIMULATED fixture shapes of `tests/market-insight-fixtures.js`**
   (21 strikes ±10 around 25,000, 5 ATM ±2 rows) by overriding `window.fetch` in that tab only, then reloaded back to live. One
   artefact of that injection: a 31 px "DATED" banner appeared (the fixture session date was 16 Oct, the stamps 17 Oct); the
   measurements below include it. Only question-tab clicks were made; nothing was submitted or changed.
4. Primary / standard sources fetched with WebFetch / WebSearch on 17 Oct 2026 (several NSE PDFs timed out; noted where so).

Sources used (all read 17 Oct 2026 unless stated):
- [S1] Zerodha Varsity, Futures Trading, ch. "Open Interest" — https://zerodha.com/varsity/chapter/open-interest/ — the four-way price/OI
  table (long build-up, short build-up, long unwinding, short covering); stated for **futures** OI; the author says in comments it
  "largely" applies to options; the chapter gives **no bullish/bearish label** to the OI table and no PCR thresholds.
- [S2] NSE India VIX product page — https://www.nseindia.com/products-services/indices-indiavix-index (fetch timed out; content via
  search snippets of that page and https://nseindia.com/products/content/equities/indices/india_vix.htm): expected volatility over the
  **next 30 calendar days**, annualised, from the best bid/ask of near and next-month NIFTY options, CBOE method adapted, time to expiry
  in minutes, NSE MIBOR as the rate.
- [S3] NSE option chain page notes — https://www.nseindia.com/option-chain (fetch timed out; quoted by search): "10% interest rate is
  applied while computing implied volatility", "IV displayed for reference purpose only… computed at fixed time intervals using… LTP,
  Underlying Value".
- [S4] Kite Connect v3 market quotes — https://kite.trade/docs/connect/v3/market-quotes/ — `oi` "The Open Interest for a futures or
  options contract", `volume` "Volume traded today", depth `quantity` "Net quantity from the pending orders". **No unit is stated.**
- [S5] SEBI/NSE expiry day: NSE equity derivatives expire on **Tuesday** for contracts expiring on or after 1 Sep 2025 (secondary:
  https://www.5paisa.com/index.php/news/sebi-gives-green-light-for-nses-weekly-fo-expiry-shift-to-tuesday ,
  https://www.businesstoday.in/…/nses-tuesday-derivative-expiry…). The "holiday ⇒ previous trading day" rule was found only on a
  broker page (https://www.bajajfinserv.in/nse-revises-nifty-expiry-day); the circular text was not opened. The code cites
  NSE/FAOP/68747 (not re-opened).
- [S6] NSE/CMTR/73362 (18 Mar 2026, closing auction SOP) — https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf — fetch
  timed out today; it was opened by the project's W4 audit on 6 Oct 2026 (`docs/audit/2026-10/W4-EXPERT-decisions.md:11`,
  `docs/designs/T-360-session-schedule.md:14`: published index frozen 15:15 until the official close, §6.5).
- [S7] RBI 91-day T-bill auction (risk-free rate) — https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63554, read by the
  project 7 Oct 2026 (`mia/config/market_rates.yaml`): 5.2089 % → 0.052.
- [S8] Hull, *Options, Futures, and Other Derivatives* (11th ed.): ch. 15 Black-Scholes-Merton; ch. 17 options on stock indices
  (continuous dividend yield q: S replaced by S·e^(−qT)); ch. 19 Greeks (delta = ∂c/∂S; theta per calendar day = annual theta / 365);
  ch. 20 implied volatility. Textbook, not re-opened today; used for the standard definitions only.
- [S9] Max pain: no exchange definition exists. Standard practitioner definition (strike that minimises the total intrinsic value of
  open options at expiry): https://optionalpha.com/learn/max-pain-options , https://flashalpha.com/articles/max-pain-options-explained-complete-guide .
  Pinning evidence: Ni, Pearson & Poteshman (2005), "Stock price clustering on option expiration dates", *Journal of Financial
  Economics* 78(1) — single stocks, expiry day (not re-opened today).
- [S10] IV rank / IV percentile conventions (52-week window): tastylive —
  https://www.tastylive.com/shows/options-jive/episodes/difference-between-iv-rank-and-iv-percentile-02-19-2016 ; IG —
  https://ig.com/uk/help-and-support/us-options-and-futures-cf57eec3/faqs-d3eab104/what-is-implied-volatility-iv-rank-ivr-and-percenti-a0d50ca6 .
  No Cboe page was found.
- [S11] PCR: no NSE glossary entry was found. Standard definition (put OI ÷ call OI; volume variant) from brokers, e.g.
  https://www.kotaksecurities.com/investing-guide/futures-and-options/what-is-put-call-ratio . No primary source publishes bullish /
  bearish PCR cut-offs; brokers describe it as contrarian and "not to be used alone".
- [S12] Wilder, *New Concepts in Technical Trading Systems* (1978): ADX(14) definition (textbook, not re-opened).

---

## Part A — Authenticity audit

Verdicts: **CORRECT**; **WRONG** (what is wrong, impact); **UNSOURCED** (a cut-off with no primary source: must be labelled
UNCALIBRATED or removed); **MISLEADING** (the number may be right, the words or colours say more than the data supports).

### A.1 Data provenance and honesty labels

| # | What the page shows / does | Code (file:line) | Finding | Verdict |
|---|---|---|---|---|
| P1 | "Kite-derived: not independent confirmation" chip, `PROVIDER_NOTE` "Kite via MIA Insight data (:8004)" in the header and on every answer | `v2/MarketInsightV2.jsx:158,164`; `lib/labels.js:10`; `v2/Questions.jsx:147` | Hard-coded. The service can serve the option chain and indices from the **remote Insight server (Fyers-backed, the friend's server)** when `INSIGHT_REMOTE` is selected (`insight_data/providers.py:38,108-111,302`). The payload carries `provider` / `source_selection`, but the page never reads them for this label, so remote data would still be called "Kite". Default selection is KITE, so not wrong today. | MISLEADING (conditional) |
| P2 | Demo / simulated data withheld (`NO LIVE DATA` banner) | `v2/model.js:145-146`; `v2/MarketInsightV2.jsx:146-148,184`; `lib/test-mode.js` `demoPolicy` | Hiding demo data is honest. But only `indices.source`, `oi.source` and `atm.source` are tested; `smartMoney`, `decision` and `chain` are not, so a DEMO/REPLAY payload on those three would render unlabelled. | MISLEADING (gap) |
| P3 | Band age "closed · 15:30 · 14 h 23 min"; panel state "closed · last 15:30" | `lib/labels.js:87`; `v2/ContextBand.jsx:22` | The words "last 15:30" are a constant. A KITE_CLOSED payload can be an earlier snapshot (the recorder stopped, or the session ended early); the real stamp is only in the tooltip. | MISLEADING |
| P4 | PCR card "1.13 · 1.12" with **one** age | `v2/ContextBand.jsx:90-93`; `v2/model.js:190-199` | The first number is the ATM ±2 corridor from the **recorded-snapshot model** (`atm_api.py:116-124`); the second is the ±20 window from the **live chain** (`options.py:241`). Two sources, two stamps; the card shows the age of the ATM payload only. Seen live on 17 Oct: "0.55 · —" next to an UNAVAILABLE spot. | MISLEADING |
| P5 | Stale limit | `MarketInsightV2.jsx:113`; `market_context.yaml:18` (180 s); service `chain.py:197-202` and `insight_signals.yaml stale_after_seconds: 120` | Two limits (page 180 s, service 120 s for `KITE_LIVE`). The page checks `source === 'KITE_CLOSED'` first (`labels.js:89`), so a payload the service calls not-live is never shown LIVE. Honest; the two numbers should still be one. | CORRECT (note) |
| P6 | The live page on 17 Oct (weekend, Kite expired) | screenshot | Band showed build-up counts, PCR 0.55 and "Flow agreement 100 / 100" from yesterday's recorded snapshots, labelled `closed · 15:30 · 14 h 23 min`; spot / OI / expiry UNAVAILABLE. Labelled, but a reader sees "100 / 100" as the largest number on screen (see M24). | (evidence) |

### A.2 Metrics, definitions, thresholds and wording

| # | Metric as shown | What the code computes (file:line; formula; inputs; units) | Primary / standard definition | Verdict |
|---|---|---|---|---|
| M1 | PCR | Σ put OI ÷ Σ call OI over a named strike window; volume variant likewise (`options.py:186-193`; `signals.py:304-313`; `atm_api.py:124`) | Put OI ÷ call OI [S11] | CORRECT |
| M2 | PCR window names ("ATM ±2 strikes corridor", "recorded ATM ±20 window") | `labels.js:52-62`; `options.py:242` ("not every listed strike") | A PCR without its window is under-specified [S11]; the page names it | CORRECT |
| M3 | PCR micro-scale under the band value, 0.5 → 1.5 with a marker | `ContextBand.jsx:92` `(pcr − 0.5) × 100`, clamped 0–100 % | No source for a 0.5–1.5 scale; it implies 1.0 is "neutral" and clamps PCR 0.4 and 0.5 to the same spot | UNSOURCED |
| M4 | PCR votes ≥ 1.2 bullish / ≤ 0.8 bearish (inside the confluence score shown in Q4 "Factor scores", "Direction · state", and the rule readings) | `signals.py:64,710-715`; `insight_signals.yaml votes.pcr_bullish_above/bearish_below` ("conventional") | No primary source publishes PCR cut-offs [S11]; Varsity's OI chapter has none [S1]. The same repo uses **0.7** elsewhere (`market_context.yaml:24-25`), so even "the convention" is not one number. | UNSOURCED |
| M5 | Strike PCR (Q2 table) | put OI ÷ call OI at one strike (`atm_api.py:104`) | Arithmetic of M1 at one strike | CORRECT |
| M6a | Column header "Dominant writer" and Kv "Dominant writer at ATM" with values "PUT OI SHARE HIGHER / CALL OI SHARE HIGHER / BALANCED OI" | `Questions.jsx:252,261,277`; `atm_api.py:110` from strike PCR | Every open contract has one writer and one holder; OI cannot say which side opened it (the code's own note, `atm_api.py:111`). The header asserts "writer". | MISLEADING |
| M6b | …the cut-off strike PCR ≥ 1.15 / ≤ 1/1.15 | `insight_signals.yaml atm_signals.writer_ratio: 1.15` | none | UNSOURCED |
| M7a | "Writer pressure (OI share) 52.8 % PE : 47.2 % CE" and "Dominant side: Call writers / Put writers / Balanced" | `options.py:219-225`: share of total open OI (levels, not changes) in the ±20 window; `Questions.jsx:273-280` | OI share is not writing (same reason as M6a); the card's own caveat says "who holds or wrote it is not observable" right under a title that says "writer". (The signals-model "writer pressure" `signals.py:21,652` is a different formula, (ΔPE − ΔCE)/(\|ΔPE\|+\|ΔCE\|), under the same name.) | MISLEADING |
| M7b | …"dominant" when the two shares differ by ≥ 10 points | `options.py:224` | none | UNSOURCED |
| M8 | Max pain value | min over strikes k of Σ_s [CE_OI(s)·max(0, k − s) + PE_OI(s)·max(0, s − k)] (`options.py:138-146`; `signals.py:288-294`) | Strike minimising the total intrinsic value of open options at expiry [S9] | CORRECT |
| M9 | Max pain text "the summed intrinsic value of **all** open options" | `Questions.jsx:229`; `teach.js:277` | Computed over the recorded ±20 strike window only (`options.py:155-156` says so; the UI drops it). Far OTM strikes with large OI can move the true value. | MISLEADING |
| M10 | "Max pain: descriptive only; no evidence it attracts price" | `options.py:157-158`; `Questions.jsx:225,229` | Pinning is documented for single stocks at expiry [S9, Ni-Pearson-Poteshman], not as an index target | CORRECT |
| M11 | Max-pain **vote** in the confluence: max pain ≥ 1 strike above spot = +1 (bullish), below = −1 | `signals.py:749-753`; weight 0.5 (`insight_signals.yaml component_weights.max_pain_gravity`) | Contradicts M10, the code's own caveat printed in the same detail string. It feeds the "wall proximity" group (15 %), the overall score, "Direction BULLISH/BEARISH" (Q4) and the BUY/SELL rule readings (`atm_api.py:41-48`). | **WRONG** (a disclaimed effect is used as a directional vote) |
| M12 | Largest OI per side ("walls"): strike, OI, runner-up, margin % | `options.py:165-183`: top OI strike per side, margin = (top − runner-up) ÷ top × 100 | Arithmetic; no exchange definition; correct as described | CORRECT |
| M13 | "WEAK" wall when the margin < 15 % | `options.py:162`; `insight_signals.yaml walls.weak_margin_pct` | none (no "UNCALIBRATED" label on the page) | UNSOURCED |
| M14 | "· near" when spot is within 0.3 % of a wall | `v2/model.js:213`; `market_context.yaml:33` | none (yaml says uncalibrated; the page does not) | UNSOURCED |
| M15 | "Put support floor (largest put OI)" / "Call resistance (largest call OI)" with green / red tones (Q2, `SmartMoneyBlock`); Q3 "Largest OI **in the way**"; drawer "Service tag: Bullish/Bearish" | `SmartMoneyTab.jsx:44-45`; `Questions.jsx:319-321`; `v2/model.js:322-328` | The code's own caveat: "no evidence that largest OI by strike is support or resistance" (`options.py:160-161`), printed in the same panel. "In the way" presumes a barrier. | MISLEADING |
| M16 | Wall-position **vote**: spot in the lowest quarter of the support–resistance corridor = bullish, top quarter = bearish | `signals.py:744-748`; `votes.wall_near: 0.25` | Contradicts M15's caveat; drives the score as in M11 | **WRONG** |
| M17 | Build-up classes: long build-up (price ↑ OI ↑), short build-up (price ↓ OI ↑), long unwinding (↓↓), short covering (price ↑ OI ↓) | `options.py:75-94` | Matches the four-way table [S1] (futures; "largely" options) | CORRECT |
| M18 | Build-up counts and ΔOI labelled **"vs previous session (16 Oct)"**: band card "Build-up ATM ±2 … calls \| puts · vs previous session", Q2 card title "Build-up near the money · ATM ±2 · vs previous session", Q2 answer "Near the money vs previous session…", Q2 ΔOI cells, every answer's meta "Δ vs previous session" | UI label: `MarketInsightV2.jsx:139-140`, `ContextBand.jsx:100`, `Questions.jsx:147,247`, `model.js:345`. Data: `atm_api.py:23-32` → `signals.py:613` `side_change(first, last)` where **first = the first recorded snapshot of the same session day** (`signals.py:578-590`, `insight_signals.yaml change_window: session`); the payload even says "since the window start" (`signals_api.py:170`) | The ATM ±2 classes and ΔOI are an **intraday** change (since ≈09:15 today), not a change vs the previous session. Only the Q1 table's ΔOI (live chain, previous-session closing OI from Kite daily candles, `chain.py:301-314`) is truly vs the previous session. Impact: a reader compares the wrong baseline; after the close the label names yesterday's date for a today-only change. | **WRONG** |
| M19 | Build-up "Unclassified" when a change is 0 (sign-only rule, no materiality) | `insight_signals.yaml buildup_materiality: {mode: fixed, 0, 0}` (owner decision D-B, 9 Oct) | No published materiality threshold [S1] | CORRECT |
| M20 | Build-up pill colours: Long build-up = "bull" (green/blue), Short build-up = "bear" (red/orange), on **both** CE and PE legs | `lib/labels.js:25-30`; `ui.jsx:44-47`; band dots `ContextBand.jsx:101` | The colour speaks for the **underlying** while the class describes the **option's** own price. PE short build-up is "consistent with put writing" and read as bullish for the index by the service itself (`signals.py:93`), yet is painted bearish. Varsity gives the OI table no bullish/bearish colour at all [S1]. | MISLEADING |
| M21 | "Consistent with call buying / put writing…", closing positions non-directional | `signals.py:89-96` | The "consistent with, not proof" wording matches [S1] (OI changes show strength, not direction) | CORRECT |
| M22 | Q1 ΔOI (L) per strike "vs previous session" | `options.py:104` `oi − prev_oi`; prev_oi = previous session's closing OI (`chain.py:307-314`) | Correct baseline; `oi_change_status` LOADING shown while it is fetched | CORRECT |
| M23 | "OI-change premium flow" (₹ Cr), "Net classed premium flow", "Flow bias BULLISH" and the band "Flow agreement · data 40 / 100" (live 17 Oct: **100 / 100**) | `signals.py:653-675`: Σ \|ΔOI\| × LTP per class, fresh classes only; `signals_api.py:327-337`: agreement = \|bull − bear\| ÷ (bull + bear) × 100 | Not a published market statistic (the friend's "smart money" metric, renamed). \|ΔOI\| × LTP is units × premium, not money that flowed. Labelled "not a probability" and "uncalibrated" on the page. | UNSOURCED (metric) |
| M24 | …Flow bias BULLISH / BEARISH at \|dominance\| ≥ 0.2 | `signals_api.py:325-326`; `votes.balance_threshold: 0.2` | none | UNSOURCED |
| M25a | Rule readings (Q4): BUY CE / BUY PE / SELL PE / SELL CE when strike score ≥ 65 (≤ 35) or ≥ 55, option above OTT, matching build-up; score bands HIGH ≥ 85, MEDIUM ≥ 70, else LOW; "Top rule match" | `atm_api.py:35-70`; `insight_signals.yaml atm_signals` | No source for any cut-off; labelled "Score (uncalibrated)" and "Rule match (unvalidated)" | UNSOURCED |
| M25b | …shown as "Rule match (unvalidated): **BUY CE 25000**", "**SELL PE 24900**"; Reference shows "Sell 24900 PE and 25200 CE; buy 24700 PE and 25400 CE" with target, stop and "Model POP 61.4 %" | `Questions.jsx:432`; `SignalRadarTab.jsx:33`; `signals_api.py:216-224,250-256` | Advice verbs on a decision-support page whose product is long options only (`teach.js:315` says so). "Unvalidated" in small print does not neutralise "BUY CE 25000". | MISLEADING |
| M26 | Confluence score, group weights 35 / 30 / 15 / 20, component weights, "Rule agreement index" = \|score − 50\| × 2 | `signals.py:434-457,757-760`; yaml `confluence_weights` | Proprietary; labelled uncalibrated, "not a probability" | UNSOURCED |
| M27 | "Direction BULLISH" at score ≥ 60, BEARISH ≤ 40; per-strike bias bands 65 / 55 / 45 / 35; regime BUYER at agreement ≥ 50 and straddle decay ≤ 2 % | `signals.py:460-471,756-765`; yaml `direction_bands`, `bias_bands`, `regime` | none | UNSOURCED |
| M28 | AlphaTrend, OTT, TrendDir (inputs to the score and to "option above OTT") | `signals.py:175-246,276-284` | Named TradingView community indicators (Kivanç Özbilgiç; Anıl Özekşi) with author defaults; not exchange or textbook definitions. Fidelity to the published Pine scripts was **not verified** in this audit. | (not verified) |
| M29 | ADX(14) and "velocity" WEAK / MODERATE / STRONG at 20 / 25 | `signals.py:249-273`; `atm_api.py:86-92` | ADX formula matches Wilder [S12]; the 20 / 25 bands are folklore, no source | UNSOURCED (bands) |
| M30a | "ATM straddle ₹215.4 · decay 3.2 % · Stable" (Q1), same in `SmartMoneyBlock` | `options.py:207-218`: (CE open + PE open) − (CE LTP + PE LTP), ÷ that open; the two "opens" are each leg's first trade, possibly at different times and spots | The basis ("vs each leg's day open") is not shown, and the signals model computes a **different** decay (vs the first recorded snapshot, `signals.py:695-704`) under the same label | MISLEADING |
| M30b | …"Fast decay" ≥ 5 %, "Expanding" ≤ −5 % | `options.py:218`; yaml `straddle.fast_decay_pct: 5` | none | UNSOURCED |
| M31 | "IV 11.8 %" (Q3) | Black-Scholes on **spot**, r = 0.052 (RBI 91-day T-bill [S7], `options.py:19`), **q = 0** (no dividend yield), T = calendar seconds to the 15:30 settlement instant ÷ 365 days, bisection (`options.py:41-72`); payload marks it `iv_source: MODELLED_FROM_QUOTE` (`options.py:118`) | BSM IV is standard [S8]; for an index Hull uses S·e^(−qT) [S8 ch. 17]. NSE's own chain uses a **10 % rate** and calls its IV "reference only" [S3], so this IV will not match NSE's or Kite's. The page shows a bare "IV" with no "model" label; the payload's `MODELLED_FROM_QUOTE` flag is dropped. Effect of q = 0 is small (NIFTY yield ≈ 1.2–1.4 %: forward off by ≈ 27 pts at 30 days, ≈ 0.5 vol point at the money) but systematic. | MISLEADING |
| M32 | Time to expiry | ACT/365 in seconds to the session schedule's settlement instant, floor 60 s (`options.py:67-72`) | Calendar-time, minute-level, as India VIX does [S2] | CORRECT |
| M33 | Risk-free rate in **delta** (Reference buyer card) and **POP** (Reference seller card) | `signals.py:474` `pop_between(..., rate=0.065)`, `signals.py:485` `delta_of(..., rate=0.065)` — hard-coded; callers pass no rate (`signals_api.py:211,245`) | The single dated source is 0.052 (`market_rates.yaml`, T-875 "was a hard-coded 0.065"); IV is solved at 0.052 and then delta / POP are evaluated at 0.065 — inconsistent inputs in one card | **WRONG** (small numbers, broken single source) |
| M34 | "Model POP (risk-neutral)" | lognormal N-probability between breakevens (`signals.py:474-482`) | Risk-neutral, not real-world probability [S8]; labelled so | CORRECT (apart from M33) |
| M35 | Theta per day | BS price today − BS price one calendar day later (`signals.py:493-498`) | Theta per calendar day [S8 ch. 19] | CORRECT |
| M36 | Glossary "Delta: premium change per index point. Theta: premium lost per day" | `teach.js:285` | [S8 ch. 19] | CORRECT |
| M37 | "IV · percentile n/a until 20 sessions (T-320)"; glossary "IV percentile reads n/a until 20 sessions are recorded" | `Questions.jsx:316`; `teach.js:286` | Nothing on this page or in `insight_data` computes an IV percentile; it exists only in the Orchestrator (`orchestrator/option_guide.py:262`). The convention is a **52-week** window [S10]; 20 sessions is a minimum, not the definition. The text promises a value that never comes. | MISLEADING |
| M38 | Glossary "India VIX: the market's 30-day implied volatility for NIFTY"; "context only (D-005)" | `teach.js:289-290`; `Questions.jsx:474` | [S2]: expected volatility over the next 30 calendar days from NIFTY option quotes | CORRECT |
| M39 | "Index VWAP UNAVAILABLE (an index has no volume, D-002)" | `Questions.jsx:477` | An index trades no volume; VWAP needs volume | CORRECT |
| M40 | "Spot frozen 15:15–15:35 (closing auction); spot-based values UNAVAILABLE" | `model.js:136-143`; `session_schedule.yaml:98-103` | NSE/CMTR/73362 §6.5 [S6] (opened 6 Oct by W4; re-fetch timed out today) | CORRECT |
| M41 | EXPIRY DAY banner: "OI is extinguished at settlement and **often builds intraday from same-day writing**. IV and theta are unstable…" | `MarketInsightV2.jsx:178-181` | "Often builds intraday from same-day writing" is a market-colour claim with no source (and OI cannot show writing, M6a) | UNSOURCED |
| M42 | Expiry card "holiday shift: Tue 20 Oct is an exchange holiday" | `model.js:115-127`: shift is inferred whenever **the calendar day after** the listed expiry is a weekday holiday | NSE moves an expiry that **falls on** a holiday to the previous trading day [S5]. The inference is right for "Mon 19 Oct because Tue 20 Oct is a holiday", but it also fires for a normal Tuesday expiry followed by a Wednesday holiday, and it would miss a shift that skipped a weekend. The expiry date itself is Kite's (correct); only the explanation is guessed. | **WRONG** (edge cases) |
| M43 | "N trading sessions incl. today" | `model.js:103-108` with `market_calendar.json` holidays; "n/a" when the year's list is unverified | Arithmetic over the verified holiday list | CORRECT |
| M44 | ATM strike = round(spot ÷ step) × step; step from the listed strikes | `options.py:251-252`; `chain.py:259-267` | Nearest strike to spot | CORRECT |
| M45 | Spread ₹, % of mid, ₹/lot; PASS / FAIL vs `risk.yaml option_quality`; verdict OK / THIN / NO QUOTE | `model.js:261-319`; best bid/ask with quantity > 0 (`options.py:28-34`) | (ask − bid) ÷ mid is the standard relative quoted spread. The limits are labelled UNVALIDATED on the page. | CORRECT (formula); limits UNSOURCED but labelled |
| M46 | OI / volume "in units" shown as lots = units ÷ lot size | `model.js:171-175`; `signals_api.py:41` | Kite's docs give **no unit** for `oi` / `volume` [S4]. The live values (e.g. 1.20 Cr at one NIFTY strike ÷ 65 ≈ 1.8 lakh lots) are consistent with units, but this was not verified against a primary source. | (not verified) |
| M47 | Cost of 1 lot = premium × lot size; "at the ask"; "charges and slippage UNAVAILABLE" | `model.js:313-318`; `Questions.jsx:397-410` | Arithmetic | CORRECT |
| M48 | Breadth "31 up / 19 down · 50 quoted" (NIFTY 50) | `chain.py:180-195`; official constituent list (T-377) | Advances / declines vs previous close | CORRECT |
| M49 | OI drawer "Service tag: Bullish / Bearish / Neutral" per strike at PE OI > 1.2 × CE OI | `options.py:237`; `OiAnalyticsTab.jsx:165` | none; and "bullish" from a put-heavy strike is the contested contrarian reading [S11] | UNSOURCED |
| M50 | Spot, change and % vs previous close; day-range marker | `ContextBand.jsx:65-79`; `chain.py:179` | Kite quote `ohlc.close` = previous close | CORRECT |
| M51 | Expiry date | Kite instrument list, never a weekday rule (`model.js:110-127`; `chain.py:255-258`) | Contract's own listed expiry | CORRECT |
| M52 | "Previous session H / L / C: UNAVAILABLE / UNAVAILABLE / close" | `Questions.jsx:472` | Honest: the feed has only the close | CORRECT |

### A.3 The "Project insight" copy (`mia/Project insight/`)

| # | What it shows | File:line | Verdict |
|---|---|---|---|
| C1 | "CERTAINTY: 40 %", "CONFIDENCE / CERTAINTY: 72 % (High Conviction)" at ≥ 65 | `source/components/signal_radar.js:71,142-143,269-272` — it prints `market_certainty_pct`, which the service sends only as an alias of the uncalibrated agreement index (`signals_api.py:296-298`) | **WRONG** (a split index printed as certainty / conviction) |
| C2 | "⭐ AI Top Picks", "AI Top Pick" | `atm_signals_table.js:9`; `signal_radar.js:8,238` | MISLEADING (no AI: the highest rule score) |
| C3 | "Institutional Smart Money & Defense Walls", "Institutional Capital Flow", "institutional accumulation/unwinding curves" | `smart_money.js:2,43,99,135-140`; `oi_charts.js:7` | MISLEADING (OI cannot identify institutions) |
| C4 | Page title "Project Insight \| mybullandbear", Google Fonts, 12 emoji tabs; `readme.txt` is 525 KB of concatenated source | `index.html:7-28` | MISLEADING (third-party branding inside MarketMind); not served by Docker, but `bootstrap-wsl.sh` can still start it on a WSL machine |

The Next.js page already corrected C1–C3 wording (`SignalRadarTab.jsx:12`, `labels.js:2-8`); the copy did not. **Recommendation:**
archive the copy out of `mia/` (or delete it; it remains in git history) and drop the `bootstrap-wsl.sh:263-273` block.

### A.4 Counts and the six most serious problems

| Verdict | Count | Items |
|---|---|---|
| CORRECT | 26 | P5, M1, M2, M5, M8, M10, M12, M17, M19, M21, M22, M32, M34, M35, M36, M38, M39, M40, M43, M44, M45 (formula), M47, M48, M50, M51, M52 |
| WRONG | 6 | M11, M16, M18, M33, M42, C1 |
| UNSOURCED | 15 | M3, M4, M6b, M7b, M13, M14, M23, M24, M25a, M26, M27, M29, M30b, M41, M49 (plus M45's limits, already labelled UNVALIDATED) |
| MISLEADING | 16 | P1, P2, P3, P4, M6a, M7a, M9, M15, M20, M25b, M30a, M31, M37, C2, C3, C4 |
| Not verified | 2 (+2 sources) | M28 (AlphaTrend / OTT fidelity), M46 (Kite OI unit); the expiry holiday rule [S5] and CMTR/73362 [S6] were not re-opened today |

**Top six, by harm to a reader:**
1. **M18 – wrong baseline label.** The ATM ±2 build-up and ΔOI (band card, Q2 table, Q2 answer, every answer's meta line) say
   "vs previous session (16 Oct)" but are computed since the first recorded snapshot of the same day.
2. **M11 + M16 – the score votes on effects the page itself disclaims.** Max-pain "pull" and "near the put wall = bullish" feed the
   confluence score, "Direction BULLISH/BEARISH" and the BUY/SELL rule readings, next to captions that say there is no evidence for
   either effect.
3. **M20 – colours contradict the reading.** Short build-up is red on the PE leg, where the service itself reads it as consistent with
   put writing (bullish for the index). The colour of a class must not imply an index direction.
4. **M6a / M7a / M15 – "writer", "support floor", "resistance", "in the way".** OI levels and shares cannot identify writers or
   barriers; these labels sit beside the page's own caveat that says so.
5. **M25b – advice verbs.** "Rule match (unvalidated): BUY CE 25000 / SELL PE 24900", and an iron condor "Sell … buy …" with target,
   stop and POP in Reference, built on M25a / M26 / M27 thresholds that have no source. MarketMind's ideas are long options only.
6. **M33 + M31 – Black-Scholes inputs.** Delta and POP use a hard-coded 6.5 % rate while IV uses the dated 5.2 % (single source
   broken), and the bare "IV" is a spot-based, no-dividend model value that will not match NSE's chain (10 % rate) or Kite.

---

## Part B — Redesign specification

### B.1 Findings (layout; severity per `docs/missions/2026-10-ui-quality-mission.md` §6)

Measured in the built-in browser on 17 Oct with the fixture shapes injected (see "How the evidence was gathered"), unless "live".
The page itself never scrolls (`document.scrollingElement` 0 px of overflow); everything overflows **inside** the question panel.

| # | Finding | Evidence (measured) | Where | Sev |
|---|---|---|---|---|
| L1 | **The answer area is a 286 px letterbox.** At 1366x768 the question panel's visible height is 286 px; its content is 673–1,715 px, so a question needs 2.4–6.0 panel-heights of inner scrolling. | 1366x768: visible 286 px; content q1 1,111 (825 hidden), **q2 1,715 (1,429 hidden)**, q3 934 (648), q4 953 (667), q5 673 (387), ref 286 (0). 1673x908: visible 450; q1 1,006 (556), q2 1,523 (1,073), q3 835 (385), q4 832 (382), q5 601 (151). | `MarketInsightV2.module.css` `.view`; `MarketInsightV2.jsx:192-205` | P1 |
| L2 | **Prose instead of values.** Words per question view: q1 404, q2 597, q3 408, q4 346, q5 239. Text blocks over 12 words: q1 11 (longest 101 words), q2 13 (longest 155), q3 11 (40), q4 10 (90), q5 5 (24). Every band card holds 14–36 words in a 146–170 px box. | 1366x768 text-node walk | `model.js:331-369` (answers), `teach.js`, `Questions.jsx:217,229,267,280,324,440,452,497,503`, `ContextBand.jsx:79,98,106` | P1 |
| L3 | **Band sub-lines are cut.** 5 of 6 band cards overflow their sub-line (ellipsis): spot, PCR, walls, build-up, flow. The cut part is the window or the caveat (e.g. "VIX — context only · source n/a · stale limit 180 s · Kite-derived"). | `scrollWidth > clientWidth` on 5 `.bandSub` | `ContextBand.jsx:26-50`; CSS `.bandSub` | P2 |
| L4 | **Same data twice, side by side.** Q1 shows the OI butterfly (ATM ±4, left) and a table of the same ATM ±4 OI (right). "Kite-derived" appears 4 times on one screen, the decision-support sentence twice, "vs previous session" 4 times. | 1366 and 1673 screenshots | `MarketInsightV2.jsx:188-191,208-211`; `Questions.jsx:182-219` | P2 |
| L5 | **The visual column is blank when data is missing.** Live (Kite expired): the 393 x 367 px OI panel shows one line "UNAVAILABLE"; ≈ 100 % of the panel is empty. With data the butterfly uses 88 % (1366) / 92 % (1673) of its panel but shows only ±4 strikes, no spot line, no wall or max-pain marker. | live screenshot; fixture | `Questions.jsx:161-180` | P2 |
| L6 | **Header strip wraps.** 111 px (2 rows) live at 1366 with the Kite status text; 67 px with a short status. Band starts at y = 181–183. | live / fixture | `MarketInsightV2.jsx:160-170` | P2 |
| L7 | **Seven font sizes** in the page: 12, 12.5, 13, 13.5, 14, 14.5, 17 px (live 1366). | computed styles | `MarketInsightV2.module.css` passim | P3 |
| L8 | **Freshness is per card but not per number.** The PCR card mixes two sources under one age (P4); "closed · last 15:30" is a constant (P3). | code + live | see P3, P4 | P1 (honest data) |
| L9 | **Advice-like and unsourced readings sit in the main tabs** (Q4 "Rule readings", Q2 "Writer pressure", band "Flow agreement"), not behind a "reference" fold. | §A | §A M23-M27 | P0 (trading meaning) |

What works and is kept: the page fits the window (no page scroll, no sideways scroll, T-608); demo data is withheld; the stale limit
is shared with the Desk; drawers load nothing until opened (T-640); the Q3 liquidity visual (checks with limit meters, bid/ask bar,
lot-cost bar) is already the right kind of visual; tokens already match the Desk (`--up #79b8ff`, `--down #f0883e`, same crit / act /
ok values as `desk-v2.css`).

### B.2 Principles
1. **Numbers and pictures first; one line of words at most.** A visible string is ≤ 12 words; longer text moves to an ⓘ tooltip.
2. **Only Part A CORRECT metrics are kept on the main screen.** UNSOURCED ones are removed from the main screen or carry an
   `UNCALIBRATED` chip; WRONG ones are fixed before they return (§B.9 steps 1-3).
3. **No index direction from colour.** Blue / orange (`--up` / `--down`) mean a price went up / down, nothing else. Build-up classes use
   four neutral glyph shapes, never green / red.
4. **Every number carries its window and its own age**; a value from another source is shown as its own chip with its own age.
5. **No advice verbs, no P&L, decision support only**, demo / modelled labelled (`MODEL`, `TEST`), as everywhere in MarketMind.

### B.3 Target layout

Grid (desktop ≥ 1280 px): rows `[strip 40] [band 72] [main 1fr]`; `main` columns `[ladder minmax(380px, 34%)] [panel 1fr]`.
The question tabs stay (6 tabs → 5: Q4 "Rule readings" merges into **Reference**, §B.5). The panel shows **one** row of key facts
(fixed 64 px) and then **one** visual or table that fits the remaining height; detail goes to a drawer.

**1366x768**
```
y=0   ┌ app header 49 ─────────────────────────────────────────────────────────────────────────────────────────────────┐
y=49  │ NIFTY▾ BANKNIFTY │ ● LIVE 8s │ Kite ACTIVE │ ⓘ Kite-derived  (or REMOTE · Fyers when provider≠KITE)  │ Learn │ ? │ 40px
y=89  ├──────────┬──────────┬──────────┬───────────────┬──────────────┬──────────────────────────────────────────────┤
      │ SPOT     │ EXPIRY   │ PCR (OI) │ LARGEST OI    │ MAX PAIN     │ BUILD-UP since 09:15 (ATM ±2)               │ 72px band
      │ 25,010.50│ Tue 20 Oct│ 1.13 ±2 │ PE 24,900     │ 24,950       │ CE ◆3 ▼1 ◇1   PE ▼2 ◆1 ◇1 □1                │ value 20px
      │ ▲+60.25 +0.24% │ 2 sess │ 1.12 ±20 │ CE 25,200 WEAK│ descriptive  │ ● 8s                                      │ 12px meta
y=161 ├──────────────────────────────────┬───────────────────────────────────────────────────────────────────────────┤
      │ OI LADDER · ±10 · units → lots ⓘ │ [OI concentration][Who is building][Liquidity & cost][Index][Reference]   │ 36px tabs
      │  CE OI          strike    PE OI  ├───────────────────────────────────────────────────────────────────────────┤
      │  ░░░░████ ·····25,500·····█      │ KEY FACTS (64px, one row of label/value cells, per tab §B.5)              │
      │   ░░██████      25,450   ██      ├───────────────────────────────────────────────────────────────────────────┤
      │  …                               │ ONE VISUAL / TABLE that fits (≈ 440 px at 1366)                           │
      │ ┄┄┄┄┄┄┄┄┄┄ spot 25,010.5 ┄┄┄┄┄┄┄ │   Q1: ΔOI by strike, mirrored bars (vs previous session, chain)           │
      │   ████  ▶ 25,000 ATM ◀  ████     │   Q2: build-up grid 5 strikes × CE/PE (glyph cells) + flow chip (Ref)    │
      │   ██   ◇ 24,950 max pain  ██████ │   Q3: liquidity visual (as today) + IV smile mini-chart (MODEL)           │
      │        ■ 24,900 largest PE ██████│   Q5: day-range bar, VIX, breadth bar                                     │
      │  ░ = runner-up  ■ = largest      │                                                                           │
y=768 └──────────────────────────────────┴───────────────────────────────────────────────────────────────────────────┘
```
Budget at 1366x768: header 49 + strip 40 + band 72 + gaps 24 = 185; main 583 px → ladder 21 strike rows × 24 px = 504 + head 36 +
legend 24 = 564 ✓; panel tabs 36 + facts 64 + visual 440 + gaps 24 = 564 ✓. **No inner scroll for Q1, Q3, Q5; Q2 grid 5 rows × 48 px = 240 ✓.**
Tables that need more (the full chain, the old ±20 OI table) open in the existing drawers.

**1673x908**
```
┌ header 49 ┐ strip 40 ┐ band 72 (6 cards + an "as of" cell) ─────────────────────────────────────────────────────────┐
├ OI LADDER ±10 (34 %, 569 px) ───────────┬ tabs ─────────────────────────────────────────────────────────────────────┤
│ 21 rows × 28 px, labels in the bars     │ KEY FACTS (64)                                                            │
│ spot line, ATM, max pain, largest ±     ├───────────────────────────────────────┬───────────────────────────────────┤
│ runner-up markers                       │ PRIMARY VISUAL (≈ 60 %)               │ SECONDARY (≈ 40 %)                │
│                                         │ Q1 ΔOI mirrored bars                  │ Q1 PCR by window: 4 bars ±2/±5/   │
│                                         │ Q2 build-up grid                      │   ±10/±20 (no bands)              │
│                                         │ Q3 liquidity visual                   │ Q3 IV smile (MODEL, r 5.2 %, q 0) │
│                                         │ Q5 day range + breadth                │ Q5 all-indices ticker             │
└─────────────────────────────────────────┴───────────────────────────────────────┴───────────────────────────────────┘
```
At ≥ 1600 px the panel splits into primary / secondary visuals instead of growing blank space. Target: the question view's
`scrollHeight − clientHeight` ≤ 0 for q1, q3, q5 and ref, and ≤ 120 px for q2, at both sizes (today 151–1,429 px).

### B.4 Visuals that replace text (each built only from Part A CORRECT data)

| Visual | Data (CORRECT items) | Replaces | Labels on it |
|---|---|---|---|
| **OI ladder** (left column): mirrored horizontal bars, CE left / PE right, ±10 strikes, a dashed spot line at its true position between strikes, ▶ATM◀, ◇ max pain, ■ largest per side, ░ runner-up, `WEAK` chip only with `UNCALIBRATED` tooltip (M13) | M8, M12, M44, M50; OI units → lots (M46 caveat) | the butterfly ±4 + the Q1 ±4 table + the Q1 answer sentence + the "Largest OI per side" Kv | "largest OI", never "support / resistance / wall / in the way" |
| **ΔOI bars** (Q1 primary): same strike axis, ΔOI vs previous session | M22 | ΔOI columns of the Q1 table | "ΔOI vs prev session close (16 Oct)" |
| **PCR by window** (Q1 secondary at ≥ 1600; tooltip at 1366): 4 short bars ±2 / ±5 / ±10 / ±20 with a thin reference line at 1.00 (arithmetic parity, not a signal) | M1, M2 | the PCR micro-scale 0.5–1.5 (M3) | each bar names its window; **no bullish / bearish bands** (none is sourced, M4) |
| **Build-up grid** (Q2): 5 rows (ATM ±2) × 2 columns (CE, PE); each cell a glyph ◆ long build-up, ▼ short build-up, ◇ short covering, △ long unwinding, □ unclassified, in one neutral colour; tooltip "consistent with call buying" etc. | M17, M19, M21 | the band text "C LB 3 · SB 2…", the Q2 table's pills, the 155-word caveat | header "since 09:15 snapshot" (fixes M18), never "vs previous session" |
| **Liquidity visual** (Q3): keep as today (checks + meters + bid/ask bar + lot cost) | M45, M47 | — | limits chip `UNVALIDATED` (exists) |
| **IV smile mini-chart** (Q3 secondary): model IV per strike, CE and PE dots, ATM marker | M31 fixed as `MODEL` | the bare "IV 11.8 %" line and the IV-percentile promise (M37) | `MODEL · BS on spot · r 5.2 % (RBI 91-day, 7 Oct) · q 0 · differs from NSE's IV` in the ⓘ |
| **Day range bar + breadth bar** (Q5) | M48, M50, M38 | the Q5 Kv text | VIX "context only" |
| **Expiry dots** (band): one dot per trading session to expiry (exists) | M43, M51 | "2 trading sessions incl. today" sentence | holiday-shift text only when the fixed rule (step 3) says so |

### B.5 What each tab keeps (old → new)

| Tab | Keep (main) | Move to Reference (folded, `UNCALIBRATED` chip on each) | Remove |
|---|---|---|---|
| OI concentration | ladder, ΔOI bars, PCR by window, max pain (descriptive) | — | "ATM straddle decay / Fast decay" (M30), "Movement through the day UNAVAILABLE" row |
| Who is building | build-up grid (since 09:15), strike PCR column, OI-share bar labelled "share of open OI" | flow ₹ / flow agreement / flow bias (M23, M24) | "Writer pressure", "Dominant side … writers", "Dominant writer" (M6a, M7a); "Put support floor / Call resistance" (M15) |
| Liquidity & cost | as today + IV smile (MODEL) | — | "Largest OI in the way" (M15), "percentile n/a until 20 sessions" (M37), "Delta/theta UNAVAILABLE" and "Lots the Kite cash allows UNAVAILABLE" rows (say nothing) |
| Index move | day range, VIX, breadth, all-indices ticker | — | the three UNAVAILABLE rows (FUT basis, VWAP, event) collapse into one ⓘ "not in this feed" |
| Reference | rule readings table (strike, "call-side rule met / put-side rule met / none", score `UNCALIBRATED`, reason) | confluence factors, direction, regime (M25a, M26, M27); AlphaTrend / OTT / ADX (M28, M29) | the seller iron-condor card and the buyer card with BUY / SELL verbs, targets, stops and POP (M25b, M33) — lead decision, see B.10 |

### B.6 Content rewrite (old visible text → new)

| Where (file:line) | Old | New |
|---|---|---|
| `MarketInsightV2.jsx:158-159` header purpose | "What the market is doing near the money, then one question at a time. Open interest (OI) is reported by Kite in units and shown in lots too; every PCR names its strike window. Decision support only…" (45 words) | Removed; `PageHeader` title only. The DECISION_SUPPORT line goes to the ⓘ beside the title. |
| `MarketInsightV2.jsx:164` | "Kite-derived: not independent confirmation" | `ⓘ Kite-derived` (or `REMOTE · <provider>` from `payload.provider`, fixes P1) |
| `MarketInsightV2.jsx:180` expiry banner | "The expiring series' OI is extinguished at settlement and often builds intraday from same-day writing. IV and theta are unstable…" | `EXPIRY DAY · settles 15:30 · next series Tue 27 Oct` (M41 claim removed; IV note → ⓘ) |
| `MarketInsightV2.jsx:208-211` footer | "The Orchestrator desk's Market context card reads the same Insight data… Context, never confirmation…" | Removed (ⓘ on the strip) |
| `ContextBand.jsx:79` spot sub | "▲ +60.25 (+0.24%) vs previous close · ATM 25000 · step 50" | `▲ +60.25 +0.24%` (ATM is on the ladder) |
| `ContextBand.jsx:91` PCR | "1.13 · 1.12" + "ATM ±2 strikes corridor · recorded ATM ±20 window" | two lines `1.13 ±2` / `1.12 ±20`, each with its own age chip when the sources differ (P4) |
| `ContextBand.jsx:97` walls sub | "put −110.5 pts · call +189.5 pts (WEAK, margin 6.1%) · near" | `PE 24,900 · CE 25,200 WEAK` (WEAK tooltip "margin 6.1 % < 15 %, UNCALIBRATED") |
| `ContextBand.jsx:100` build-up | "C LB 3 · SB 2 \| P SB 2 · SC 1 · LU 1 · UN 1" + "calls \| puts · vs previous session (16 Oct)" | glyph strip `CE ◆3 ▼2  PE ▼2 ◇1 △1 □1` + `since 09:15` (fixes M18) |
| `ContextBand.jsx:103-107` flow card | "Flow agreement · data 40 / 100 … flow index, not a probability · VIX … · stale limit 180 s · Kite-derived" | card replaced by **Max pain** `24,950 descriptive`; flow moves to Reference |
| `model.js:333-340` answerQ1 | "Put OI is largest at 24900 (1.20 Cr, margin 22.5% over 24850) and call OI at 25200 (1.10 Cr, margin 6.1% over 25250: WEAK, it can flip). Spot is 189.5 points under the call concentration and 110.5 points over the put concentration. Max pain 24950 (descriptive)." | Key facts row: `Largest PE 24,900 (−110 pts)` · `Largest CE 25,200 (+190 pts) WEAK` · `Max pain 24,950` · `PCR ±20 1.12` |
| `model.js:343-345` answerQ2 | "Near the money vs previous session (16 Oct): calls 3 long buildup (24900, 24950, 25000), …; puts …. Consistent with, not proof of, who traded." | Key facts: `CE: 3 long build-up · 2 short build-up` · `PE: 2 short build-up · 1 short covering` · `since 09:15` |
| `model.js:348-353` answerQ3 | "NIFTY 25000 CE: premium ₹120.50, spread ₹0.20 (0.17% of the bid/ask mid), 1 lot ₹7,832.50." | Key facts: `Premium 120.50` · `Spread 0.17 %` · `1 lot ₹7,833` · verdict chip `OK` |
| `model.js:356-361` answerQ4 | "3 of 5 ATM ±2 strikes meet a rule condition (unvalidated). Rule agreement index 25 / 100: not a probability. No rule here has a measured edge." | (Reference) `Rules met 3/5 · UNVALIDATED` |
| `model.js:363-368` answerQ5 | "NIFTY is +60.25 (+0.24%) vs the previous close, between the largest OI strikes 24900 and 25200; India VIX 11.20 (−0.88%), context only." | Key facts: `NIFTY 25,010.50 ▲+0.24 %` · `Range 24,940–25,040` · `VIX 11.20 ▼0.88 %` · `Breadth 31 / 19` |
| `Questions.jsx:229` | "No evidence that the largest-OI strike acts as support or resistance. Max pain: the strike where the summed intrinsic value of all open options at expiry is smallest; no evidence it attracts price." | ⓘ on the ladder legend: "Largest OI ≠ support/resistance. Max pain over the ±20 window, descriptive." (fixes M9) |
| `Questions.jsx:252,261,277` | "Dominant writer", "PUT OI SHARE HIGHER" | column `Strike PCR` only; values `1.40`, no label (M6a) |
| `Questions.jsx:275-276` | "Writer pressure (OI share) 52.8% PE : 47.2% CE", "Dominant side Balanced" | bar `Share of open OI  PE 52.8 % │ CE 47.2 %` (M7a; no "dominant") |
| `SmartMoneyTab.jsx:44-45` | "Put support floor (largest put OI)", "Call resistance (largest call OI)" | `Largest PE OI`, `Largest CE OI`, neutral tone (M15) |
| `Questions.jsx:316` | "11.8% · percentile n/a until 20 sessions (T-320)" | IV smile chip `MODEL IV ATM 11.8 %` (M31, M37) |
| `Questions.jsx:319-321` | "call 25200 (WEAK) · 200 pts above the strike" ("Largest OI in the way") | Removed (the ladder shows the strike and the largest OI together) |
| `Questions.jsx:432` | "Rule match (unvalidated): BUY CE 25000" | (Reference) `call-side rule met` + `UNVALIDATED` |
| `Questions.jsx:226` | "ATM straddle ₹215.4 · decay 3.2% · Stable" | Removed from the main tab (M30) |
| `teach.js:276,286` glossary | wall "Shown with its runner-up, and WEAK when its margin…"; IV "IV percentile reads n/a until 20 sessions are recorded" | "WEAK = margin < 15 % (UNCALIBRATED)"; IV "Model IV: Black-Scholes on spot, r 5.2 % (RBI 91-day T-bill, 7 Oct 2026), no dividend; NSE's chain uses 10 %, so values differ." |
| `ui.jsx:44-47` + `labels.js:25-30` tones | Long build-up `bull`, Short build-up `bear` | one neutral tone, four glyphs (M20) |
| `lib/labels.js:87` | "closed · last 15:30" | `CLOSED · as of <HH:MM of the payload stamp>` (P3) |

### B.7 Design tokens (shared with the Desk spec §4 where sensible)

The page already uses the Desk palette (`MarketInsightV2.module.css:4-11` = `desk-v2.css` values). Add, scoped to `.root`:
- **Type scale (4 sizes, replaces 12 / 12.5 / 13 / 13.5 / 14 / 14.5 / 17):** `--fs-meta 12/16` (labels, chips, ages, caps +0.05em),
  `--fs-body 14/20`, `--fs-title 16/22 700`, `--fs-value 20/26 600 mono tabular` (band values, key facts) — the Desk names
  `--dv-fs-*` with the same numbers.
- **Spacing:** 4 · 8 · 12 · 16 · 24 only.
- **Colour meanings:** `--up` / `--down` = price change sign only (with ▲ / ▼). Build-up glyph colour `--info` for all four classes.
  `--act` = stale / ageing / UNCALIBRATED chip; `--crit` = UNAVAILABLE; `--demo` stripes = TEST; new `--model` (= `--dec` #c9b3ff
  dark / #5b34a3 light) for `MODEL` chips (IV, POP if kept). Ladder bars: CE `--down` 60 % alpha, PE `--up` 60 % alpha (side, not
  direction: legend "CE left · PE right"); largest = 100 % alpha; runner-up = hatched.
- **Freshness:** `● 8s` fresh (`--ok` dot), `● 140s` ageing (> 50 % of the limit, presentation only), `⏸ STALE 4m` (`--act`),
  `CLOSED · as of 15:29` (neutral). Same rules as Desk §4; never colour alone.
- **Numbers:** prices 2 decimals en-IN; ₹ whole rupees ≥ 100; percent 1 decimal no space; OI in lots with units in the tooltip;
  ages `Ns / Nm / Nh Mm` (replace `fmtAge`'s "42 s", "10 min").

### B.8 Interaction and states

- Tabs: unchanged keys (arrows, Home, End; `onTabKey`). New: `[` / `]` switch NIFTY ↔ BANKNIFTY; `Esc` closes a drawer or popover.
- Hover / focus on a ladder row shows a tooltip `24,900 · CE 30.43 L (46,815 lots) · PE 97.36 L (1,49,791 lots) · ΔOI −0.75 L`.
  Clicking a ladder row in Q3 selects that strike's CE / PE in the contract picker (read-only selection).
- Deep link `?index&q&strike` unchanged (`model.js:65-75`); `q=q4` maps to `ref`.

| State | Band | Ladder | Panel |
|---|---|---|---|
| Loading | fixed-height skeleton cells (exists) | 21 skeleton rows of 24 px | key-facts skeleton (64 px); CLS 0 |
| Live | `● Ns` per card | spot line moves; no layout shift | — |
| Stale | `⏸ STALE Nm` chip per card, value `--mu` | bars 50 % alpha + `STALE` in the head | same |
| Closed (KITE_CLOSED) | `CLOSED · as of HH:MM` (real stamp) | normal, head shows `as of` | same |
| Two sources in one card | second value gets its own age chip | — | — |
| Remote provider | strip chip `REMOTE · <provider>` instead of "Kite-derived" | — | — |
| Demo / replay / simulated (any of the 6 payloads) | whole page `NO LIVE DATA` (exists) — extend the test to smartMoney, decision, chain (P2) | — | — |
| Error / unavailable | card value `UNAVAILABLE` + reason in ⓘ | one line `OI UNAVAILABLE · <reason>` **and** the ladder area collapses to 48 px so the panel takes the width (fixes L5) | — |
| Kite expired (live 17 Oct) | as Error, plus the recorded snapshot values labelled `CLOSED · as of` | — | — |

### B.9 Constraints (each tested in §B.11)
1. No P&L figure anywhere on the page (no position data is read; keep it so).
2. No advice verbs in visible text: no `/\b(buy|sell|enter|exit|short|go long)\b/i` outside the Reference fold's tooltips; no
   `<button>` with buy / sell / order text.
3. Decision support only: nothing approves, sizes or orders; GETs only (exists).
4. Demo / replay / simulated withheld or labelled `TEST`; modelled values carry `MODEL`; unsourced cut-offs carry `UNCALIBRATED`.
5. Every number shows its window and age; no colour-only meaning; fonts ≥ 12 px (T-583); WCAG AA text contrast; no page or
   sideways scroll at 1280x720 and up (T-608 holds).
6. Every kept metric is Part A CORRECT or fixed per §B.12 steps 1-4.
7. Server contract changes are limited to step 1-4 fixes (labels / basis fields); no new analytic is computed in the client.

### B.10 Acceptance

Sizes: 1280x720, 1366x768, 1536x730, 1673x908, 1920x1080; fixture `tests/market-insight-fixtures.js` (extended), clock fixed
(`F.NOW`, 10:05 IST, a trading day).

**FUNCTIONAL**
- F-1 Band and Q2 build-up labels read `since HH:MM` from the payload's `snapshot_first` / `window_start`; no element whose text
  contains "previous session" sits in the band's build-up card or the Q2 view (M18).
- F-2 Q1 ΔOI header reads `vs prev session close` and its values equal `strike_comparison[].ce_oi_chg / pe_oi_chg` (M22).
- F-3 The ladder shows 21 strike rows (±10), one ATM, one max-pain marker at `oi.max_pain`, one largest marker per side at
  `walls.support_strike` / `walls.resistance_strike`, the spot line between the right two strikes.
- F-4 IV shows the `MODEL` chip and the ⓘ names r and q; no "percentile" text on the page (M31, M37).
- F-5 When `provider` is `INSIGHT_REMOTE` in the chain payload, the strip shows `REMOTE` and no "Kite-derived" text (P1).
- F-6 A `source: 'DEMO'` on smartMoney, decision or chain alone shows `NO LIVE DATA` (P2).
- F-7 The PCR card shows two ages when the ATM and OI stamps differ by more than the stale limit (P4).
- F-8 (service) `delta_of` / `pop_between` use `market_rates.risk_free_rate()`; confluence has no `max_pain_gravity` or
  `wall_position` vote; holiday-shift text only when the listed expiry ≠ the regular Tuesday of that week and that Tuesday is a
  holiday (pytest, §B.11.2).

**UX** (a trader finds the signal fast and tells fresh from stale)
- U-1 Question view `scrollHeight − clientHeight` ≤ 0 px for q1, q3, q5, ref and ≤ 120 px for q2 at 1366x768 and 1673x908
  (today 151–1,429).
- U-2 No visible text node in the band and the question view has more than 12 words (today up to 155).
- U-3 No band sub-line is cut (`scrollWidth ≤ clientWidth`) (today 5 of 6).
- U-4 Computed font sizes ⊂ {12, 14, 16, 20} px (today 7 sizes).
- U-5 Header strip one row (≤ 40 px) at 1280, 1366, 1536.
- U-6 Each band card and the ladder head shows a freshness cue with a glyph and a word (`● Ns`, `⏸ STALE`, `CLOSED · as of`).
- U-7 Build-up cells have no `--up` / `--down` / bull / bear tone; Long and Short build-up on PE render the same colour as on CE.
- U-8 With OI unavailable, the ladder area is ≤ 48 px high and the panel spans the width (no ≥ 300 px empty panel).

### B.11 Tests to add

#### B.11.1 Playwright: `mia/athena/app/client/tests/e2e/t9xx-market-insight-redesign.spec.ts`
Pattern: `t608-market-insight-layout.spec.ts` (its `mockInsight` route table, catch-all 503 for anything unmocked, GETs only) and
`t552-dashboard-single-screen.spec.ts` (sizes, `page.clock.setFixedTime`). Fixture additions in `tests/market-insight-fixtures.js`:
`OI.strike_comparison` widened to 21 strikes; `ATM.data[0].snapshot_first = '2026-10-07T09:15:30+05:30'`; `CHAIN_REMOTE` (provider
`INSIGHT_REMOTE`); `SMART_MONEY_DEMO` (`source: 'DEMO'`); `OI_UNAVAILABLE` (503).

| Case | Asserts | Fails on the current page because |
|---|---|---|
| R1 build-up baseline | F-1 | band and Q2 read "vs previous session (06 Oct)" (M18) |
| R2 ladder markers | F-3 | butterfly has 9 rows, no spot line, no max-pain or largest markers |
| R3 IV labelled model | F-4 | "IV 11.8% · percentile n/a until 20 sessions" (M31, M37) |
| R4 remote provider | F-5 | "Kite-derived" is hard-coded (P1) |
| R5 demo on any payload | F-6 | smartMoney DEMO renders (P2) |
| R6 two ages in PCR | F-7 | one age for both numbers (P4) |
| R7 no inner scroll | U-1 at 1366x768 and 1673x908 for every tab | q2 hides 1,429 / 1,073 px |
| R8 short text | U-2 | 101-, 155-, 90-word blocks |
| R9 band not cut | U-3 | 5 of 6 sub-lines overflow |
| R10 type scale | U-4 | 7 sizes |
| R11 strip one row | U-5 | 67–111 px |
| R12 freshness cues | U-6; `CLOSED · as of 10:04` from the stamp | "closed · last 15:30" constant (P3) |
| R13 neutral build-up colour | U-7 | PE short build-up has `data-tone="bear"` (M20) |
| R14 unavailable collapses | U-8 with `OI_UNAVAILABLE` | 393x342 panel with one line |
| R15 wording guard | no visible "writer", "support floor", "resistance", "in the way", "BUY CE", "SELL PE", "Sell …", "certainty", "conviction", "AI" in `[data-testid=market-insight-screen]` outside `[data-fold=reference]` tooltips (M6a, M7a, M15, M25b) | "Dominant writer", "Put support floor", "BUY CE 25000" are visible |
| R16 constraints (regression guard) | no P&L text, no non-GET request, no sideways scroll, CLS 0 across 3 polls | passes today; must keep passing |

Visual baselines: replace `tests/e2e/__screenshots__/t608-market-insight-layout.spec.ts/market-insight-v2-{1366x768,1673x908}-linux.png`
**with the stated reason** "T-9xx redesign: new layout approved by the owner" and the lead's review (mission §4; fixture data only).
Add `market-insight-redesign-{1366x768,1673x908}-{q1,q2,q3}-linux.png`.

#### B.11.2 Service tests (pytest, `mia/insight_data/tests/`)
- `test_t9xx_rates.py`: `signals.delta_of` and `signals.pop_between` with no `rate` equal the value at `market_rates.risk_free_rate()`
  (fails today: 0.065).
- `test_t9xx_no_disclaimed_votes.py`: `compute()` components contain no `max_pain_gravity` / `wall_position` with a non-zero vote (or
  they are `directional=False`) (fails today).
- `test_t9xx_window_basis.py`: `atm_api.symbol_entry` carries `change_basis` ("since the first recorded snapshot of the session")
  next to the `snapshot_first` it already copies from the model (`atm_api.py:79-80`) (fails today: no `change_basis` key in the entry;
  the client ignores `snapshot_first`).
Unit tests (vitest, `tests/market-insight-v2.test.jsx`): `expiryInfo` returns no shift for a Tuesday expiry followed by a Wednesday
holiday and a shift for Monday-because-Tuesday (fails today: M42).

### B.12 Steps (each separately committable, with its test)

**Authenticity fixes first (Claude lane: service + data correctness)**
1. **M18 baseline label.** `atm_api.symbol_entry` adds `change_basis` (it already has `snapshot_first`); the client builds the build-up label from them
   (`model.js` new `windowText(entry)`), keeps `baselineText` only for the chain ΔOI. Tests: pytest window_basis, R1.
2. **M11 / M16 disclaimed votes.** Mark `max_pain_gravity` and `wall_position` `directional=False` (shown, not voted) in
   `signals.py:744-753`; config weights untouched. Re-run `pytest mia/insight_data/tests`. Test: no_disclaimed_votes.
3. **M33 rate + M42 expiry.** `delta_of` / `pop_between` default to `RISK_FREE_RATE` from `market_rates`; `expiryInfo` infers a shift
   only when the listed expiry is not the week's Tuesday and that Tuesday is in the holiday list. Tests: rates, vitest expiry.
4. **Wording (M6a, M7a, M9, M15, M20, M25b, M37, M41, P3).** Strings in `Questions.jsx`, `SmartMoneyTab.jsx`, `teach.js`,
   `labels.js` (tones), `MarketInsightV2.jsx`; per §B.6. Test: R15, R13, R12.
5. **Provenance (P1, P2, P4).** Provider chip from payload `provider`; demo test over all six payloads; per-source age in the PCR card.
   Tests: R4, R5, R6.
6. **Project insight copy.** Move `mia/Project insight/` out of the product tree (archive) and remove `bootstrap-wsl.sh:263-273`.
   Test: `rg -l mybullandbear mia` empty; bootstrap script syntax check.

**Redesign (Codex lane: Next.js UI, with Claude review)**
7. **Red tests.** Add the spec with R1–R16, fixture additions; mark R7–R14 `test.fixme` with `KNOWN-RED (T-9xx)` so the gate stays
   green; R15/R16 green after step 4.
8. **Tokens + formats.** Four-size type scale, `--model`, freshness chips, `fmtAge` → `Ns/Nm/Nh Mm`. Test: R10, R12.
9. **Strip + band.** One-row strip; band 72 px with six value cells (spot, expiry, PCR, largest OI, max pain, build-up glyphs).
   Test: R9, R11.
10. **OI ladder.** Replace `OiButterfly` with `OiLadder` (±10, spot line, markers, unavailable collapse). Test: R2, R14.
11. **Key-facts row + panel visuals.** Per tab: key facts (64 px) + one visual (Q1 ΔOI bars, Q2 build-up grid, Q3 liquidity + IV smile,
    Q5 range/breadth); move the ±20 OI table and the chain to drawers; merge Q4 into Reference with the `UNCALIBRATED` fold. Test: R3,
    R7, R8.
12. **Finish.** Un-fixme R7–R14, update the T-608 baselines with the stated reason, run the full Insight unit + e2e suites, and take
    before / after screenshots at 1366x768 and 1673x908 (fixture only) into `docs/designs/screens/2026-10-17-insight-redesign/`.

**Files**
- Change: `mia/insight_data/atm_api.py`, `mia/insight_data/signals.py`, `mia/athena/app/client/components/market-insight/v2/{MarketInsightV2.jsx,
  ContextBand.jsx, Questions.jsx, parts.jsx, model.js, teach.js, MarketInsightV2.module.css}`, `components/market-insight/{SmartMoneyTab.jsx,
  ui.jsx, OiAnalyticsTab.jsx, lib/labels.js}`, `mia/scripts/bootstrap-wsl.sh`.
- New: `v2/OiLadder.jsx`, `v2/BuildupGrid.jsx`, `v2/IvSmile.jsx`, `tests/e2e/t9xx-market-insight-redesign.spec.ts`,
  `mia/insight_data/tests/test_t9xx_{rates,no_disclaimed_votes,window_basis}.py`.
- Edit tests: `tests/market-insight-fixtures.js`, `tests/market-insight-v2.test.jsx`, `tests/market-insight-views.test.jsx`,
  `tests/market-insight-fields.test.jsx` (field LOCATIONS move with the tabs; every move named in the commit), `t608` / `t640` specs only
  where they assert the removed butterfly or Q4 tab.
- Do not change: Desk files, `orchestrator/**`, `docs/BOARD.md` (lead adds the tickets).

**Commands (WSL, repo root; outside 08:15–15:45 IST and, per the owner's 16 Oct memory, no full suites over the weekend)**
```bash
pytest mia/insight_data/tests -q
cd mia/athena/app/client && npx vitest run tests/market-insight-v2.test.jsx tests/market-insight-views.test.jsx tests/market-insight-fields.test.jsx tests/market-insight-lib.test.js
PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t9xx-market-insight-redesign t608-market-insight-layout t640-market-insight-drawers
bash scripts/precheck.sh client && bash scripts/precheck.sh python
```

**Proposed tickets (lead assigns IDs and owners on the board):** (a) Insight data correctness: steps 1-3 (Claude); (b) Insight wording
and provenance: steps 4-5 (Claude, UI strings reviewed by Codex); (c) archive the Project insight copy: step 6 (Claude); (d) Insight
redesign: steps 7-12 (Codex, Claude review); (e) out of this page: `market_context.yaml:21-25` says "puts written as support" and uses
PCR 0.7 — the Desk's market-context card repeats M4 / M15 (Claude).

---

## Not verified / open
- **Kite OI / volume unit (M46).** Kite's quote docs state no unit [S4]. The lots conversion assumes units (quantity); one live
  cross-check of a strike's Kite OI against NSE's chain on a trading day settles it.
- **AlphaTrend / OTT fidelity (M28)** to the published TradingView scripts was not checked line by line.
- **NSE primary texts not re-opened today:** the expiry "holiday ⇒ previous trading day" rule (only secondary sources found, [S5];
  the code's NSE/FAOP/68747 not opened), NSE/CMTR/73362 (timed out; relied on the 6 Oct W4 reading), NSE's option-chain IV note
  ([S3], quoted by search, page timed out), the India VIX white paper ([S2], via search).
- **Hull and Wilder** were cited from the textbooks, not re-opened (no URL; D-004 asks for one: the lead may accept the standard
  textbook as the source, as CLAUDE.md allows).
- **Live layout with real rows** was not seen: the page was live but Kite was logged out on a Saturday; all layout numbers use the
  fixture shapes injected into the live page. Re-measure on the owner's 1673x908 after the build on a trading day.
- **Lead decisions needed (product owner, not owner rules):** whether the Reference seller / buyer strategy cards stay at all (they
  carry advice verbs and a model POP; MarketMind ideas are long options only); whether the flow ₹ metric (the friend's "smart money")
  stays even in Reference.
