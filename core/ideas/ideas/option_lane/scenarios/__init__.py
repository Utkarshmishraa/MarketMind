"""The options lane's scenario registry (owner MVP backlog MM-MVP-001, 003, 012-019, 11 Nov 2026).

Regime is the ENVIRONMENT (NIFTY's state: uptrend, downtrend, sideways, bullish / bearish transition, uncertain;
``regime_state``); a scenario is an OPPORTUNITY inside it (``rules``: B1-B3 bullish, S1-S3 bearish, R1-R3 range, T1 the
transition policy). One authoritative config, ``option_lane.scenarios`` of config/ideas.yaml (``registry``): every
scenario has a strategy id, a scenario id, a version, a config hash, an enabled flag and a maturity (experimental /
shadow-validated / approved), and nothing else holds a default for it (the live lane and the Test-a-day replay run the
same runner on the same config).

The BASELINE is the live regime router (option_lane.qualification, hash ``baseline.config_hash``): B1 = its uptrend
rule, R = its sideways rule, a downtrend stays vetoed. The baseline lane's decisions are unchanged by this package: it
only labels them (strategy id, scenario, config hash) in the audit. Every new scenario starts experimental and switched
off; one the owner switches on alerts labelled EXPERIMENTAL. ``evaluate`` runs one scenario at a time: a scenario that
fails (bad data, an error) refuses with its reason and never stops another one. Decision support only: nothing here
places an order.
"""
