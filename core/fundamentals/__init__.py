"""Company research (jobs service, domain company_fundamentals): identity, versioned financial statements, corporate
order books and their reconciliation, deterministic metric and valuation calculators, and the filing intake.

Store: ``fundamentals.sqlite3`` (``fundamentals.store``), opened only through the shared pooled connection (WAL +
busy_timeout). Facts and short evidence quotes only: no document body is kept on disk. Decision support only: nothing
here places, sizes or approves a trade, and every modelled figure is labelled MODELLED with its assumptions apart from
the reported facts.
"""
