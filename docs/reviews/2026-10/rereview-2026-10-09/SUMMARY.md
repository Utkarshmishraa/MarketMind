# Re-review 9 Oct 2026 (T-511) — summary of the Claude areas (Codex areas A/B pending)

| Area | File | CRIT | HIGH | MED | LOW | Covered by open tickets |
|---|---|---|---|---|---|---|
| C. Trading + risk | trading-claude.md | 0 | 3 | 6 | 6 | 6 |
| D. Data integrity | data-claude.md | 0 | 3 | 8 | 5 | 4 |
| E. AI / AIAD | ai-claude.md | 0 | 2 | 8 | 7 | 4 |
| F. Platform / security | platform-claude.md | 0 | 3 | 8 | 8 | 7 |

## HIGH findings and their tickets
| Finding | Ticket |
|---|---|
| D-01 trade R from the first lot, not the average entry (+1.48 R shown vs about -5.3 account R at the stop; 28 of 51 closed legs wrong, 4 with the wrong sign) | T-512 |
| D-02 Dashboard v2 "Daily budget used" reads a field the API never sends (always UNAVAILABLE) / D-03 three different "risk at the stop" figures for one position | T-513 |
| C-01 stock SELL (cash short) ideas labelled POSITIONAL and carried overnight; SEBI requires same-day square-off for retail cash shorts | T-514 |
| C-02 previous-day ban-list fallback lets the non-overridable fo_ban check PASS on yesterday's list | D-35 (user) |
| C-03 staged option T1 0.66-0.83 R, T2 below 1.5 on ~95 % of cards (evidence for T-347) | T-347 (evidence updated) |
| E-01 one failed AI answer pauses the desk assistant for every row for 120 s and shows the raw error | T-515 |
| E-02 grounding skips numbers with letters attached (24500CE, Rs900, 3R) | T-516 |
| F-01 root timers run scripts the service user can rewrite | T-517 |
| F-02 Windows watchdog task does not run on battery / F-03 Repair can stop WSL and never restore the keep-alive (cause of the 04:05 outage) | T-507 (scope added) |
| F-05 a Windows ollama.exe holds :11434, the WSL ollama.service crash-loops (3361 restarts) while health says PASS | T-518 |

MEDIUM / LOW findings stay in the area files; each is ticketed in the 15:45 merge with the Codex areas.
