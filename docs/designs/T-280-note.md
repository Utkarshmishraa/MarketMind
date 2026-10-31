# T-280 - INTRADAY_44EMA_PULLBACK family block in strategies.yaml: NOT added (6 Oct 2026)

Decision: the block was **not added**. Adding it changes the backtest-gate cache version, which is exactly what the task forbids.

## How the version is computed (read from the code)

`core/replay_lab/backtest/gate_store.py`:

- `load_strategies()` sets `library["config_version"] = sha256(raw bytes of strategies.yaml)[:12]`.
- `gate_config_version()` hashes, in order, the **raw bytes** of `ideas.yaml` (minus monitoring-only keys, T-229), `strategies.yaml`,
  `costs.yaml`, `validation.yaml`, plus the `risk.backtest_gate`, `backtest.engine` and `backtest.gate_cache` blocks.
- Every cache row and run carries that version; `backtest_gate.evaluate` compares `run.config_version` with the live version and holds
  with `CONFIG_VERSION_MISMATCH` when they differ (`orchestrator/ideas/backtest_gate.py`, "2. cache usable").

So any byte change of `strategies.yaml` (a new family, a comment, whitespace) gives a new version. Until the nightly cache build has
run again, **every** family's gate verdict is `HOLD CONFIG_VERSION_MISMATCH` (shadow mode: shown, nothing blocked, but the Backtest
row of every approval card reads unavailable and the existing cells are not used). The nightly job rebuilds the cache once (never
during 08:45-15:45 IST), after which the new version is current.

## What happens today without the block

`backtest_gate.evaluate` finds no family `INTRADAY_44EMA_PULLBACK`, so engine ideas get `HOLD UNMAPPED_FAMILY` ("not in
config/strategies.yaml"). That is the honest result for an UNPROVEN family and is already shown; the engine stays observe-only.
With the block (`class: UNPROVEN`, `status: UNPROVEN`) the hold would read `UNPROVEN_FAMILY` instead: a clearer label, no change of
outcome (still HOLD, still nothing approvable by the gate's rules).

## Exact consequence of adding it, and the safe way to do it later

1. Edit `core/config/strategies.yaml` (new `families.INTRADAY_44EMA_PULLBACK` with `class: UNPROVEN`, `mapping: none`,
   `status: UNPROVEN`, `vehicle: option_buying`, `direction_filter` omitted until decided).
2. The version changes; the cache goes stale for all families until the nightly gate-cache build has completed once.
3. Therefore ship it in a release where the nightly build runs before the next market open (R-084 / next release, as the board says),
   run `marketmind` backtest gate-cache rebuild (`python -m replay_lab.backtest.cli ...` in `docs/BACKTEST.md`) and confirm
   `gate_config_version()` equals the newest run's `config_version` before 09:15 IST.

Nothing else in the repository was changed for T-280.
