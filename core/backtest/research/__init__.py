"""Research layer of the options-lane backtest (owner MVP items MM-MVP-020 to 027, 11 Nov 2026). SIMULATED only.

* ``costs``       the backtest-side reader of config/costs.yaml: the fee schedule of a trade date and where each rate
                  comes from (primary source with URL and date, else UNVALIDATED);
* ``execution``   execution-aware outcome of one alert (fills at bid / ask with measured spread, three models, stop gaps,
                  limit fills only on a trade-through, time-exit variants, missing data counted);
* ``portfolio``   the chronological portfolio simulator (position caps, allocation policies, group caps, risk sizing);
* ``metrics``     the one drawdown definition, the day-clustered bootstrap and P&L concentration;
* ``scenarios``   the scenario report tables;
* ``registry``    the strategy register and the experiment registry (write-once versioned JSON under local-data);
* ``rerun``       the command that re-runs the execution models and portfolios on an existing matrix CSV.

Decision support only: nothing here places, modifies or cancels an order, and nothing here is read by a live gate.
"""
