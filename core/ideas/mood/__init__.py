"""Market mood (T-3747 / T-3748): a labelled, transparent read per index and per F&O stock. INFORMATION ONLY.

parts.py      the measurable parts, each a small pure function (fixture-tested)
compose.py    the label: a weighted vote of the parts' readings, with the parts that drove it and those that disagree
config.py     the one reader of core/config/mood.yaml (UNCALIBRATED) and the read points (shared.session anchors)
record.py     the measured record: fixed-time reads, what followed, the base-rate sentence
service.py    the inputs (market-data, the AI news store, stored day bars), the per-minute cache and the routes
recorder.py   the supervised worker that stores the fixed-time reads and fills their outcomes
history_job.py the after-close job that rebuilds past reads from the archived option chains (off-market, one at a time)

Nothing here gates, sizes, approves or silences an idea.
"""
