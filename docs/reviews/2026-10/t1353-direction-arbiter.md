# T-1353 direction arbiter: replay comparison for the owner's decision

Date: 23 Oct 2026 (night, before the open). Author: Claude (engine agent). Status: label ON, rule OFF, owner decides.
REPLAY DATA and RECORDED LIVE DATA, research only. No config was switched on by this work.

## What was wrong

Live 22 Oct (engine review 14:51-15:15): a bullish idea and a bearish idea on the same stock could both be live
(DRREDDY NOV 1250 CE and 1220 PE). The staged breakout and breakdown lanes, the intraday lane and the equity lane
decide independently and nothing owned "one direction per underlying"; the Desk only said "Conflict: engines disagree".

## What is built

One arbiter in the idea store (`mia/orchestrator/ideas/store.py`, the owner of idea state, next to the T-1352
one-idea-per-contract rule; helpers in `mia/orchestrator/ideas/direction_arbiter.py`).

* **Always on (a label, changes no routing).** When an idea POSTS (IDEA / NEW_IDEA) while an idea of the opposite
  direction on the same stock is live the same session (PENDING, APPROACHING or ACTIVE, counted from its first notice),
  the pair is recorded once in `idea_direction_conflicts` and:
  * the new idea's entry alert starts with a plain line, e.g. "CONFLICT: a CE idea (bullish) on the same stock (DRREDDY
    NOV 1250 CE) is live since 11:25; this PE idea (bearish) posted at 12:53. The two disagree." and its inbox title
    gets "· CONFLICT with CE idea (bullish)"; the fact is on its entry evidence (`direction_conflict`);
  * the older idea carries it on the idea read (`direction_conflicts`, role OLDER, "a PE idea ... posted at 12:53").
* **The rule, OFF** (`mia/config/ideas.yaml direction_arbiter.rule`, default `"off"`):
  * `withdraw_older`: the older side is withdrawn (IDEA_WITHDRAWN, labelled, its pending inbox rows lapse) when the
    newer side posts, only while the older one is still PENDING / APPROACHING; an ACTIVE older idea is never
    withdrawn. A withdrawn idea gets no successor (it stays withdrawn when the lane re-derives it).
  * `hold_newer`: the newer side's entries are shown as information, not approvable, while the older side is live.
  * Routing only: the block is left out of the backtest gate cache version, so setting it does not invalidate the cache.

## Evidence 1: recorded live ideas, 15, 16, 19, 21, 22 Oct (all lanes)

Read-only copy of the orchestrator database (LIVE ideas and their recorded events and outcomes). The same arbiter
logic applied to every idea that posted (440 ideas with a notice, 177 option ideas on 22 Oct):

| Session | Stock | Older side (live when the newer posted) | Newer side | withdraw_older | hold_newer |
|---|---|---|---|---|---|
| 15 Oct | GMRAIRPORT | OCT 89 PE, APPROACHING 09:50, never an IDEA, expired | OCT 91 CE, IDEA 10:33, activated 11:06, trailing stop, -0.27 R | withdraws a notice that never traded | holds an entry that lost 0.27 R |
| 16 Oct | BDL | OCT 1140 CE, APPROACHING 10:25, never an IDEA, expired | OCT 1100 PE, IDEA + activated 15:00, no outcome recorded | withdraws a notice that never traded | holds an entry (no outcome) |
| 22 Oct | COFORGE | stock BREAKOUT (bullish), NEW_IDEA 09:45, ACTIVE all day | NOV 1900 PE, IDEA 12:28, activated 12:42, T1 then trailing stop, -0.10 R | nothing (older side ACTIVE) | holds an entry that reached T1 (realised -0.10 R) |
| 22 Oct | DRREDDY | NOV 1250 CE, APPROACHING 11:25, never an IDEA, still APPROACHING at the close | NOV 1220 PE, IDEA 12:53, expired 15:00 untriggered | withdraws a notice that never traded | nothing traded |

Totals: 4 conflicts in five sessions (3 with a pending older side, 1 with an active one).
* `withdraw_older` would have withdrawn 3 ideas, none of which ever posted an entry or traded: it changes no trade
  outcome on these sessions; it removes stale APPROACHING notices.
* `hold_newer` would have held 3 entries that activated: 1 stop (trailing, -0.27 R), 1 reached T1 (-0.10 R after the
  trailing stop), 1 without an outcome; recorded net -0.38 R on the two with a result.

The other 22 Oct names in the review were not overlaps under this rule: INFY CE was cancelled 11:48 before INFY PE
posted 12:15; LTM CE was stopped 14:08 before LTM PE's APPROACHING at 14:10 (which never posted an IDEA); MANKIND PE was
a watchlist only. The Desk's "Conflict" label counts ideas over the whole day, not only those live at the same time.

## Evidence 2: staged-lane replay, 16, 19, 21, 22 Oct

`python -m replay_lab.tools.direction_rules_study --data-dir /var/tmp/t1353data --sessions 2026-10-16 2026-10-19
2026-10-21 2026-10-22` (data copy as the T-1342 pre-registration: minute history, merged option minutes, catalogue
snapshots before 09:15; shipped staged config; one lot; candle fills; costs `config/costs.yaml`; no idea budget).
237 staged ideas (182 breakdown, 55 breakout), 167 activations, CURRENT net -60,493 (-362 per trade, T1 51 %).

Run note: this run (04:41-04:50) counted the older side from its IDEA; the tool was then changed to count it from its
first notice (APPROACHING included, as the store does, after the live DRREDDY case). The rerun at 05:05 failed for lack
of memory in WSL (the VM shared with live Docker) and was not repeated before the open; the rerun can only add pairs
whose older side was an APPROACHING notice.

The replayed staged lane produced **no** overlapping opposite-side pair: in the 5 stock-sessions with both sides
(CGPOWER, FEDERALBNK, GRASIM 16 Oct; COFORGE, INFY 22 Oct) the first side had ended before the other posted. Neither
rule changes any replayed trade. The live conflicts above came from APPROACHING notices that never ended (DRREDDY CE was
still APPROACHING at the close) and from the equity lane (COFORGE), which the replay does not run.

## Reading

* Conflicts are rare (4 in five recorded sessions). The label alone answers the review's complaint (both cards say so).
* `withdraw_older` has no trade cost on the recorded sessions; it would only have retired APPROACHING notices that
  were never followed by an IDEA. Its effect on real entries is untested (no case in the data).
* `hold_newer` would have held 3 real entries (one reached T1); too few to say it helps (n = 3).
* Every number is from five live sessions and four replayed ones: PROVISIONAL.

## Decision for the owner

1. Keep the conflict label on (it is on; no routing change). Recommended.
2. Rule: choose `off` (keep as is), `withdraw_older` (retire the older side while it is still pending/approaching) or
   `hold_newer`. My recommendation: `withdraw_older` is the safer rule if you want one (no trade it would have removed on
   the recorded sessions; it never touches an active trade), `hold_newer` needs more data. Nothing changes until you say so.

Found along the way (new ticket, not fixed here): an APPROACHING-only staged idea never ends (DRREDDY NOV 1250 CE was
still APPROACHING at the close on 22 Oct); it should expire like a pending idea.
