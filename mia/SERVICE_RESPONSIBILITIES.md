# Service Responsibilities

> Version: 1.0 | Date: 2026-10-02

## Responsibility Matrix

| Domain | Owning Service | Inputs | Outputs | Notes |
|--------|---------------|--------|---------|-------|
| Kite session / Zerodha auth | Athena (:8000) | Kite credentials in `.env.local` | Live prices, portfolio, holdings | Orchestrator reads via HTTP adapter |
| Option-chain data | Insight data service (:8004, Kite; UI at :4173) | Kite session file (read-only) | OI, option chain, bid/ask, IV, OI analytics | Orchestrator reads option evidence via `INSIGHT_OPTION_BASE_URL`; the original remote Insight (UI :4174) stays the independent index-price check until replaced |
| NIFTY 5m candles | Orchestrator (:8001) | Zerodha Kite historical API | `CandleManager` ring buffer | `fetch_zerodha_candles()` |
| Technical indicators | Orchestrator (:8001) | Closed 5m candles | `TechnicalSnapshot` | EMA/ATR/Supertrend/RSI/VWAP/Bollinger |
| Market regime | Orchestrator (:8001) | TechnicalSnapshot + breadth stub | `RegimeEvidence` | classify_regime() |
| Direction bias | Orchestrator (:8001) | RegimeEvidence + tech + breadth | `DirectionEvidence` | determine_direction() |
| Forecast state machine | Orchestrator (:8001) | DirectionEvidence + regime + levels | `ForecastResult` | ForecastEngine; NO_SETUP→ENTRY_TRIGGERED |
| Risk gate | Orchestrator (:8001) | RiskContext (from all above) | `RiskResult` | RiskEngine; BLOCKED forces NO_TRADE |
| Provider agreement | Orchestrator (:8001) | CanonicalMarketSnapshots | bool | ≥2 independent live sources required |
| Decision creation | Orchestrator (:8001) | analysis + provider results | `CanonicalDecision` | DecisionEngine._map_decision() |
| Decision persistence | Orchestrator (:8001) | CanonicalDecision | SQLite `decisions` table | Repository.save_decision() |
| Market session calendar | Orchestrator (:8001) | UTC time | Session open/close/expiry | MarketSessionEngine |
| Instrument registry | Orchestrator (:8001) | `config/instruments.yaml` | symbol↔token mapping | InstrumentRegistry; single source of truth |
| Support/resistance levels | Orchestrator (:8001) | Candles, session data | `LevelTracker` | Unwired; support=None currently |
| Market breadth | Orchestrator (:8001) | NIFTY-50 constituent quotes | `BreadthMetrics` | Unwired; stubbed NEUTRAL until feed available |
| Dashboard | Orchestrator (:8001) | All of the above via polling | HTML/CSS/JS page | served at / and /dashboard |
| Paper trade log | Trade Tracker (:8002) | Decision tokens | Trade lifecycle records | Not built |
| Alert delivery | Telegram Bot (:8003) | Decision tokens | Telegram messages | Deferred |

## What Each Service MUST NOT Do

| Service | Must NOT |
|---------|---------|
| Orchestrator | Place orders, call Athena DB directly, import Athena Python packages, log credentials, serve fabricated prices as live |
| Athena | Own candle analysis for Orchestrator, expose Kite session tokens to browser |
| Project Insight | Serve as authoritative independent provider (its data is Fyers-backed, not independent of Fyers) |
| Dashboard JS | Call broker APIs directly, store sensitive data in localStorage |
| Any service | Place, modify, or cancel real broker orders |

## Communication Patterns

```
Orchestrator ← HTTP GET ← Athena (/zerodha/live-prices, /broker/kite/status)
Orchestrator ← HTTP GET ← Insight (/api/fyers/status, /api/market/indices)
Orchestrator → HTTP GET → Zerodha Kite API (candles, direct, own adapter)
Dashboard  ← HTTP poll (30s) ← Orchestrator API
Trade Tracker ← HTTP POST ← Orchestrator (future, when ALERT tokens fire)
Telegram Bot  ← HTTP POST ← Orchestrator (future, deferred)
```
