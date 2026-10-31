# Insight comparison — remote vs Kite (NIFTY, 2026-10-04T22:33:57.635986+05:30)

Remote: `http://137.23.42.11:8000` · Kite-built: `http://127.0.0.1:8004` (T-143). Kite quotes are exchange data via Zerodha;
a difference means the remote disagrees with Kite at capture time (or one side is stale).

## HTTP

| Endpoint | Remote | Kite |
|---|---|---|
| session | 200 (0.06 s) | 200 (0.0 s) |
| indices | 200 (0.07 s) | 200 (0.06 s) |
| chain | 200 (0.12 s) | 200 (0.0 s) |
| oi | 200 (0.06 s) | 200 (0.0 s) |
| active | 200 (0.08 s) | 200 (0.0 s) |
| candles | 200 (0.06 s) | 200 (0.32 s) |
| status | 200 (0.06 s) | 200 (0.01 s) |
| signals | 200 (0.08 s) | 501 (0.0 s) |
| smart_money | 200 (0.07 s) | 501 (0.0 s) |
| confluence | 200 (0.18 s) | 501 (0.0 s) |
| buildup | 200 (0.4 s) | 501 (0.0 s) |

## Indices

| Symbol | Kite | Remote | Diff % | Kite time | Remote time |
|---|---|---|---|---|---|
| NIFTY | 22421.95 | 22421.95 | 0.0 | 2026-10-01T17:35:05+05:30 | — |
| BANKNIFTY | 54450.75 | 54450.75 | 0.0 | 2026-10-01T17:35:05+05:30 | — |
| FINNIFTY | 24556.1 | 24556.1 | 0.0 | 2026-10-01T17:35:05+05:30 | — |
| MIDCPNIFTY | 13562.75 | 13562.75 | 0.0 | 2026-10-01T17:35:05+05:30 | — |

## Option chain

| Field | Kite | Remote |
|---|---|---|
| spot_price | 22421.95 | 23240.8 |
| atm_strike | 22400.0 | 23250.0 |
| expiry | 2026-10-06 | CURRENT |
| pcr | 0.834 | 1.127 |
| pcr_atm_5 | 1.067 | 1.14 |
| max_pain | 22500.0 | 23250.0 |
| source | KITE_CLOSED | MARKET_CLOSED |

Strikes compared: 24 · median |LTP diff| 284.182 % · median |OI diff| 85.137 % (remote OI × lot size 65)

## OI analytics

| Group | Field | Kite | Remote |
|---|---|---|---|
| walls | support_strike | 22000.0 | 23000.0 |
| walls | resistance_strike | 23000.0 | 23500.0 |
| pressure | call_writer_pressure_pct | 54.5 | 47.0 |
| pressure | put_writer_pressure_pct | 45.5 | 53.0 |
| straddle | combined_premium | 260.55 | 281.84 |
| straddle | estimated_open | 320.05 | 310.02 |
| straddle | decay_pct | 18.59 | 9.1 |
| straddle | status | FAST_DECAY | FAST_DECAY |

Signals, smart money, confluence and buildup are phase B on the Kite side (HTTP 501 until recorded intraday snapshots exist); their remote responses are saved under `remote/` for later comparison.
