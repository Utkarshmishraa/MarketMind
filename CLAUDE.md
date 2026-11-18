# MarketMind v2 (POC) — instructions for all coding agents

v2 is a new proof of concept, built from scratch on the orphan branch `v2` (owner, 18 Nov 2026). The existing system
was too rigid and slow. The owner's requirements prompt comes next; until it arrives, nothing is built here.

## Relation to the existing MarketMind
- The existing MarketMind (`D:\MarketMind`, branches `develop` and `main`, tag `freeze-2026-11-18`) is **frozen and
  must not be disturbed**: no edits, no deploys, no restarts of its live stack (http://127.0.0.1:4000) from v2 work.
- v2 may **read and reuse** anything from it (code, research, data files, docs). Copy what you need into v2 and adapt it;
  never import from the old tree or write into it.
- v2 runs alongside it: own folder (`D:\MarketMind-v2`), own ports, own data folder, own Docker project name. Nothing here
  may use the old stack's ports (4000, 3000), compose projects, volumes or databases.

## Safety rules carried over (non-negotiable)
- **No order execution.** Never call `place_order`, `modify_order` or `cancel_order`; broker access is read-only.
- **No credential exposure.** Never read, print, log or commit secrets (.env files, Kite session or env files).
- **No Kite login on the dev machine.** Kite allows one session per API key; a login here logs the live machine out.
- **Honest data.** Demo, replay and simulated data are always labelled.
- **Market rules from primary sources** (NSE, SEBI, exchange or broker docs) with URL and date.

## Working here
- Branch `v2` only. Commit by explicit path; never `--no-verify`. Push only when the owner says.
- Plain words in reports and on screen; short replies.
