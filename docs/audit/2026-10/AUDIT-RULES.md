# MarketMinds forensic audit: rules every audit agent follows (6 Oct 2026)

Lead Audit Orchestrator: Claude (main session). Question the audit answers: DOES THIS SYSTEM DESERVE TRUST? Evidence wins.

## Scope and limits
- Repo D:\Projects\MarketMind, branch product-review-2026-10. Audit the COMMITTED state (HEAD c2a4309; use `git show c2a4309:<path>` / `git ls-tree`); uncommitted working-tree edits are UI work in flux: ignore them unless your scope is the UI.
- READ-ONLY on production code. You may write ONLY: your report file under docs/audit/2026-10/ (named in your assignment) and throwaway validation utilities under docs/audit/2026-10/tools/<agent-letter>/ (never imported by production; never edit mia/, scripts/, config, deploy/). No commits, no pushes, no deploys, no restarts of services, no Kite calls or logins, no reading .env/token files. The live 5070 Ti machine is not reachable.
- To read root-only data (replay data, DBs) use the pattern: write a one-line script scripts/.tmp_<letter>.sh, run `wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/Projects/MarketMind/scripts/.tmp_<letter>.sh` from PowerShell (Git Bash mangles /mnt paths), delete the script after. Read-only queries only.
- Do NOT silently redesign trading logic. Propose changes as DECISION ITEMS (a finding with RECOMMENDED ACTION); the lead collects them for the user.

## Zero-assumption policy
User history, earlier Claude recommendations, existing code, existing tests and a successful deployment are NOT evidence of correctness. Judge against market mechanics, mathematics, exchange/broker specifications (NSE, SEBI, Zerodha Kite docs), statistics, reproducible tests and data. If an implementation contradicts those, flag it.

## Independent reference FIRST
Before reading the implementation of your area, write section 'REFERENCE EXPECTATIONS' in your report: what correct behaviour looks like from first principles (formulas, specifications, literature, with source URLs; WebSearch/WebFetch allowed; mark UNVERIFIED what you could not open). Only then read the code and compare. Do not let the code define the standard.

## Evidence standard
Acceptable: file:line, function, config value, a test you ran, a deterministic reproduction you ran, an independent oracle calculation (write it under tools/<letter>/ and run it), a spec citation, a replay or data result. NOT acceptable: 'looks correct', 'industry standard', 'common practice', 'seems reasonable', 'probably safe'.
CRITICAL/BLOCKER findings require a reproduction or a second independent verification (say how you verified it).

## Finding format (one block per finding; keep each field short but complete)
FINDING ID (<letter>-NNN) | AGENT | DOMAIN | SEVERITY (BLOCKER/CRITICAL/HIGH/MEDIUM/LOW/OBSERVATION) | CLAIM | CURRENT IMPLEMENTATION (file:line) | REFERENCE EXPECTATION | EVIDENCE | REPRODUCTION METHOD | FAILURE MODE | DEPENDENT COMPONENTS | USER IMPACT | CONFIDENCE (high/med/low) | RECOMMENDED ACTION | ALTERNATIVES | TRADE-OFFS | TEST REQUIRED | STATUS (OPEN / VERIFIED / REFUTED / NEEDS-SECOND-PASS).
BLOCKER findings suspend certification of dependent components.

## Trust levels (assign per component, never globally)
T0 UNKNOWN, T1 DOCUMENTED, T2 CODE INSPECTED, T3 MATHEMATICALLY VERIFIED, T4 TEST VERIFIED, T5 HISTORICAL REPLAY VERIFIED, T6 LIVE SHADOW VERIFIED, T7 EMPIRICALLY VALIDATED FOR CONTROLLED DECISION SUPPORT. End your report with a table: component | purpose | implementation (file) | reference principle | evidence | tests | replay | failure modes | severity | trust level | action.

## Foundational findings
Data, time, candle, instrument/expiry and option-price correctness are FOUNDATIONAL. If you find a material one, put a line `[FOUNDATIONAL <ID>]` at the TOP of your report immediately (write the report incrementally, do not wait to finish) and list what it invalidates (backtests, indicators, signals, replay, gates, reported win rates).

## Report conventions
Markdown, English, concise. Sections: 0 Scope and method; 1 REFERENCE EXPECTATIONS; 2 What I inspected (files/data) and what remains UNVERIFIED; 3 Findings; 4 Cross-examination questions for other agents (what evidence would prove my conclusions wrong?); 5 Component trust table. Final message to the lead: under 250 words: counts by severity, the top 3 findings, unverified areas.
