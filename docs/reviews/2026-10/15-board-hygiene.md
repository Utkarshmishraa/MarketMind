# 15 - Board hygiene proposal (T-299) - nothing was removed from docs/BOARD.md

Prepared 6 Oct 2026 from `docs/BOARD.md` (251 ticket rows, 38 R-rows). The archive file `docs/board-archive/2026-10.md`
holds the proposed rows verbatim (48 rows). The lead removes the ids below from the board and re-runs
`scripts/board_summary.py`.

## 1. Remove (move to the archive)

No DONE row is older than 3 days (the oldest DONE rows are dated 4 Oct, two days). So:

- **Tier A, superseded / dropped / not a ticket (15, remove):** T-317, T-173, T-107, T-197, T-202, T-204, T-021, T-017,
  T-025, T-011, T-163, T-072, T-018, T-105, T-106
- **Tier B, DONE on 4 Oct (33, remove only if the lead accepts "2 days" for "older than 3"):** T-123, T-135, T-132,
  T-134, T-133, T-062, T-101, T-108, T-103, T-131, T-149, T-139, T-153, T-140, T-141, T-144, T-142, T-085, T-088,
  T-138, T-110, T-125, T-071, T-112, T-115, T-087, T-099, T-127, T-028, T-124, T-098, T-096, T-094
- Not proposed yet (DONE 5 Oct, one day old, about 79 rows): they age out on 8 Oct.

Dangling references after removal (fix the text or keep the id): R-062 ("T-105-T-107, T-099, T-101"), R-063
("T-103, T-108, T-115"), R-064 ("T-120-T-123"), R-092 ("T-316..T-320", T-317 superseded by T-323), the Sprint 2 prose
(T-197, T-202, T-204, T-173, T-107), and the "Cleared on 4 Oct" bullets (T-094, T-096, T-098, T-124 are listed both
there and in the Done table: the table rows are the duplicates, safe to drop with Tier B).

## 2. Stale or doubtful statuses

- **IN PROGRESS with no detail, no work recorded in this checkout:** T-264, T-265 (WS-B), T-274, T-275, T-276 (WS-G):
  the text is only "(single release, WS-x)". T-251 (WS-B) and T-255 (WS-G) are the parent rows and carry the real
  progress text; fold the children into the parents or set IN REVIEW/TODO to match. T-263 has a concrete remainder
  (ADR-9 atomic approval) and is plausible. T-330, T-336 are current work. R-085 itself allows at most 2 IN PROGRESS;
  the board shows 10.
- **Summary block drift:** the generated header says IN REVIEW 71 / DONE 141; the rows parse to IN REVIEW 70 and DONE 139
  plus 1 SUPERSEDED plus 2 DROPPED (T-072, T-018, status words the script may not count). The "In Review" list in the
  header is cut after 16 of 70 ids.
- **DONE contradicts R-086 (DONE needs user acceptance on the live machine):** the 6 Oct rows T-268, T-269, T-271, T-307,
  T-312-T-315, T-326, T-327, T-217, T-243-T-245 are DONE on an independent agent review only; per R-086 they are IN REVIEW
  (waiting for the user). Same for T-209, T-215, T-097, T-198 (reviewer User, no user check recorded).
- **DONE rows living outside the Done section (about 79 rows from the 5 Oct sprint, in P0/P1/P2/Backlog tables):** leave until
  they age out, then archive them from there.

## 3. Duplicate / overlapping rows

- No id appears twice. Overlap by design: umbrella T-250 vs T-260..T-262; T-251 vs T-264/T-265; T-252 vs T-266..T-268;
  T-253 vs T-270/T-271; T-254 vs T-272/T-273; T-255 vs T-274..T-276; T-256 vs T-277..T-279. The pairs say the same
  work twice with different statuses (for example T-251 IN PROGRESS vs T-264 IN PROGRESS). Keep the T-26x..T-27x rows
  and mark T-250..T-256 as umbrella (status derived), or the reverse, but not both.
- T-233/T-234/T-237 say "built inside T-254 / T-252 / T-253": same overlap, three extra IN REVIEW rows for already
  reviewed work.

## 4. Owner / reviewer inconsistencies

- Owner Claude with reviewer "Claude review agent" on 111 rows and "Claude review agent (reassigned from Codex by the
  user, 5 Oct)" on 38: allowed by the user's 5 Oct reassignment, but "Claude review agent" is the same product reviewing
  its own work; AGENTS.md wants a named independent reviewer. Name the review report (e.g. `13-ticket-review-b.md`) in
  the reviewer cell for each IN REVIEW row.
- Reviewer "Claude A" (T-208) and "Claude (coordinator)" (11 rows) are ad-hoc names; "Codex" is reviewer on 21 rows
  although the board says Claude works alone (user, 5 Oct); the open ones are T-143 and T-191: give them a reviewer that exists.
- T-112 (owner User) and T-113 have reviewer "-": a user decision needs no reviewer, mark as such.
- Rows with reviewer User but DONE without any user statement: T-209, T-215, T-198, T-097 (and the superseded T-173,
  T-107, T-197, T-021).
- Requirement status vs tickets: R-083, R-081, R-080, R-077, R-076, R-075, R-074, R-071 are TODO while all their tickets
  are IN REVIEW; R-092 IN REVIEW has a SUPERSEDED ticket; R-061 refers to T-109, which is not on the board.

## 5. Requirements whose tickets are all DONE

- **R-089** (T-313, T-314, T-315 all DONE; status still IN PROGRESS): close or move to "done pending user acceptance".
- **R-070** (T-158, T-159 DONE; ACTIVE): the 7/30-day retention is verified; close.
- **R-062** (T-105..T-107, T-099, T-101 all DONE or superseded; IN PROGRESS): close (Monday readiness was the 5 Oct
  session).
- Near misses: R-087 (T-268 DONE, T-293 IN REVIEW), R-093 (two of four DONE).
