# External evidence for S01-S03 and the market facts they depend on (accessed 15 Oct 2026)

Summary of a web research pass. Items reached only through secondary sources are marked UNVERIFIED. **No
peer-reviewed, cost-inclusive, out-of-sample study of these strategies on NSE index options or F&O stocks was found;
treat all three as unproven hypotheses until MarketMind's own walk-forward tests pass.**

## Strategy evidence

| Strategy | Supporting | Counter-evidence | India |
|---|---|---|---|
| S01 opening-range breakout | Zarattini & Aziz 2023 (SSRN 4416622): 5-min ORB on QQQ, ~+0.13R/trade, commission only, no out-of-sample; Gao, Han, Li & Zhou (JFE 2018): first half-hour return predicts the last half-hour on SPY (out-of-sample R² ~0.02), replicated in 12 of 16 developed markets | Independent replication on index CFDs: net of costs no market distinguishable from zero | No academic NSE study; MarketMind's own NIFTY ORB: gross +0.08R over 10 years, below costs after 2026 STT |
| S02 trend pullback | Time-series momentum (Moskowitz-Ooi-Pedersen JFE 2012; Hurst-Ooi-Pedersen JPM 2017) at 1-12 month horizons only | Sullivan-Timmermann-White 1999: no technical rule survives a data-snooping correction on 100 years of DJIA | Muruganandan 2020 (Sensex 2000-2018): RSI/MACD not profitable after risk/costs |
| S03 volatility compression | Some practitioner tests (StockCharts 2017, with extra filters) | Fang-Jacobsen-Qin (JPM 2017): Bollinger breakout/squeeze failed after the mid-1980s on 14 indices; Lento et al. 2007: no edge after costs | None found |

Base rate: SEBI's FY25 study (press coverage, UNVERIFIED primary PDF) reports ~91% of individual F&O traders lost money.

## Market facts (check against the instrument master and circulars before use)

- Index contract size: SEBI circular 1 Oct 2024: Rs 15-20 lakh per contract. Lot sizes come from the Kite instrument
  master each day (never hard-coded); the PC's catalogue on 15 Oct shows NIFTY 65, BANKNIFTY 30, FINNIFTY 60,
  MIDCPNIFTY 120.
- Weekly expiry: one benchmark index per exchange (NSE: NIFTY only) since 20 Nov 2024; NSE expiry weekday Tuesday from
  1 Sep 2025 (UNVERIFIED on nseindia.com); a holiday moves it to the previous trading day (MarketMind shows NIFTY weekly
  Mon 19 Oct because Tue 20 Oct is a holiday). BANKNIFTY is monthly-only.
- Costs: already in `core/config/costs.yaml` from primary sources: options STT 0.15% of premium on the sell side (NSE
  FATAX73524, from 1 Apr 2026), NSE transaction charge 0.03553%, stamp 0.003% buy side, GST 18%.
- Session: derivatives close 15:40 and F&O stocks' closing auction 15:15-15:35 from 3 Aug 2026 (already in
  `config/session_schedule.yaml` from NSE CMTR/74466 and FAOP/74467).
- Kite historical: expired option tokens are not retrievable unless cached; expired options history is not available
  (forum). A multi-year option-level backtest therefore needs recorded live chains or a licensed vendor.

## Backtesting rules adopted for the strategy lab

1. Underlying results and option results are reported separately; no option profitability claim from underlying moves.
2. Option fills at the ask (entry) and bid (exit); quoted spread, not mid. Stops fill through the trigger (gap-through).
3. Results per underlying and per days-to-expiry bucket (weekly NIFTY vs monthly BANKNIFTY decay differ).
4. Pre-registered variants (15 vs 30-min range, breakout vs retest, etc.), walk-forward, one untouched holdout, and a
   multiple-testing correction across every variant tried.
5. Structural-break flags: lot changes (Nov 2024, Oct-Dec 2025), weekly-expiry cut (20 Nov 2024), Tuesday expiry
   (1 Sep 2025), STT change (1 Apr 2026), 15:40 close and closing auction (3 Aug 2026).

Sources: see the research report in the session of 15 Oct 2026; key primary links: SEBI circular
https://www.sebi.gov.in/legal/circulars/oct-2024/measures-to-strengthen-equity-index-derivatives-framework-for-increased-investor-protection-and-market-stability_87208.html,
Kite historical https://kite.trade/docs/connect/v3/historical/, Zerodha charges https://zerodha.com/charges/,
STT https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/how-is-the-securities-transaction-tax-stt-calculated.
