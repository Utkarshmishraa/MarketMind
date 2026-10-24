## Batch 2 (started 24 Oct ~16:10; batch 1 = PR #92)

Ten groups: market-data perf (T-1711/1712/1713); server history + nits (T-1714/1734); orchestrator reads + rule version (T-1736/1723/1729); backtest freshness (T-1740/1746/1741/1743); web shell weight, words, selector (T-1724/1727/1728/1720/1166); Desk follow-ups (T-1745/1524/1528/1529/1184/1281); test quality (T-1732/1733/1496/1498); ops decisions (T-1527/1558 + restart plan); one candle owner behind a switch (T-1176); one fact one builder (T-1525/1478/1635/1595).

# Next release plan — batch 1 of 4–5 (written 24 Oct 2026, for the release after PR #91)

Owner, 24 Oct: "i want 50 task batch to be done so in 4-5 batches we finish everything". Batch 1 runs on 10 parallel
agents with disjoint file areas: A1 React Desk default (+ T-1710 plan), A2 decisions list reads, A3 System reads +
T-1669, A4 market-data reads + T-968, A5 server reads, A6 web shell/Charts/front door, A7 gate guards/incremental/timing,
A8 deploy evidence/regen/smoke/rollback watch, A9 machine health + security, A10 old code out + cited rules.
Added from the board for this batch: T-1627 (front door 503), T-1614 (option tick floor), T-1642 (Muhurat MIS), T-1538
(docs follow Docker). Held for batch 2 (they touch the Desk while A1 rebuilds it): T-966, T-1524, T-1528, T-1710.

Owner, 24 Oct: "choose 50 tickets". This release's focus: performance, latency, lag bugs, and keeping the machine and
the process from piling up. Claude does the heavy work; Codex takes the three minor fixes marked (Codex).
This file is replaced at each release; the board stays the record of each ticket.

## 1. Slow reads raised by the live probe (21) — re-measure on the new release, fix what is still over budget
T-1672 atm-signals API · T-1673 inbox API · T-1674 today · T-1675 history · T-1676 quotes · T-1677 premarket-plan ·
T-1678 board · T-1679 catalogue · T-1680 ideas · T-1681 inbox · T-1682 atm-signals · T-1683 families · T-1684 risk-day ·
T-1685 settings-overview · T-1686 batch-health · T-1689 news · T-1690 NIFTY OI analytics (8.8 s cold) ·
T-1693 server session/today · T-1696 slow-list cold read 3.4 s · T-1701 market indices · T-1703 decisions monitor

## 2. Speed by design (6)
T-1697 shared shell ~270 KB on every page · T-1698 Charts 651 KB (Desk inbox/ideas full reads) ·
T-1669 backtest-fingerprinted settings reads (with a planned rebuild) · T-966 Desk takes ~15 s to fill ·
T-968 market context kept warm in session · T-1649 VACUUM the observability database

## 3. Gates and releases (7) — from the architect review
T-1704 guard manifest + `mm guards` · T-1705 generated files never hand-edited (pre-commit regen, one token CSS) ·
T-1706 text guards ignore comments and ticket ids · T-1707 gate evidence by git tree + deploy reuses gate images ·
T-1708 incremental gate (unchanged suites skipped) · T-1709 timing tests found automatically ·
T-1699 local copy `dev up` false failure

## 4. System in check and security (5)
T-1083 Docker kept lean, clean start before the open · T-1134 services responsive under market-hours load ·
T-1493 post-deploy decisions watch with automatic rollback on errors · T-1500 AI container's open internet access ·
T-1449 encrypted backups

## 5. Old code out, one version of each thing (11)
T-1710 delete the old framed Desk (after Monday's live check of the React Desk as default) ·
T-1529 delete old levels fallbacks · T-1629 delete the held-card quote workaround · T-1166 remove the data-source
selector (Kite only) · T-1524 one clock hook and one age rule for web and Desk · T-1523 one price-state word ·
T-1528 NIFTY plan id/window defined once · T-1471 log POSITION_CLOSED, not CONDITION_CLEARED ·
T-1325 Desk popover pushes the page sideways (Codex) · T-1667 851 px leftovers (Codex) ·
T-1633 repair_carried_legs.py WSL paths (Codex)

## How it ships
Targeted tests while building; one lean gate on the batch; deploy outside 08:15–15:45; live check in Chrome; tickets to
DONE only with live evidence; one develop -> main PR for the owner.
