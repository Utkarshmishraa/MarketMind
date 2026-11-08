"""The options alert lane (owner decision 8 Nov 2026): an option setup reaches the Desk and the phone within seconds of
its candle close, on every session including special ones; four trading checks and nothing else.

Five stages, one module each: ``watch`` (what to watch this session), ``fire`` (which closed candles trigger),
``contract`` (the contract and its levels from the live ask), ``check`` (the four checks) and ``record`` (the one write:
the alert service, the idea row and the lane log). ``runner.run_bar_close`` runs them once per 1-minute close; the
ideas service only hands it its reads. Stages 1-4 are pure. Decision support only: nothing here places an order.
"""
