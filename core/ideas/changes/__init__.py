"""What changed (T-3755, V-01 of the awareness design): a feed of what moved for the trader's positions, then the watch
names, then the market, each line with how often that kind of change mattered before. INFORMATION ONLY: it never
sounds, gates, sizes, approves or silences an idea.

config.py     the one reader of core/config/changes.yaml (UNCALIBRATED)
detectors.py  pure functions on closed 1-minute bars and stored snapshots: LEVEL_BREAK, RANGE_UNUSUAL, VIX_JUMP,
              OI_WALL_SHIFT, POSITION_STATE (no clock, no I/O: the caller passes closed bars and the time)
feed.py       the headline guard, the score, the 30-minute dedupe, the pinned top 5, the item shape
grading.py    did the move follow (against time-matched random minutes) and the per-class record with its n

Slice 1 of the ticket: the pure core. The store (a new domain row in docs/architecture/owners.yaml), the route and the
card come next, as the ticket's test line lists.
"""
