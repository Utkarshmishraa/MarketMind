"""Jump risk per index and F&O stock (T-3801, Research > Jump risk). INFORMATION ONLY: no alert, gate, size or approval
reads it.

store.py   jobs-state ``jump_risk/jump_risk.sqlite3``: one row per underlying of the newest run (the job writes, the
           ideas service reads it read-only, like the mood's rebuilt record)
job.py     the after-close job ``jump_risk`` (batches.yaml): the measured figures of backtest.quant.jump_risk from the
           stored day bars (no Kite call, no web fetch), the Merton P law only where the pricing review found it stable
router.py  GET /api/ideas/jump-risk (owner only at the front door): the ranked rows, or what is missing and which job
           fills it
"""
