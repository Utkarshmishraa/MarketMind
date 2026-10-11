# T-297 certification standard validation

Date: 11 Oct 2026

The certification code now applies the approved 200-trade, 40-session and session-level t >= 3 minimums to both development and holdout. Each session contributes its mean trade return in initial-risk units, so multiple trades in one session do not inflate the effective sample count. The strategy library labels published literature as `PUBLISHED_PRIOR`; only a separately recorded cell certification can carry the MIA evidence verdict. Holdout use is checked across config versions, and every attempted family/regime/layer cell is appended to `backtest/trials.jsonl` with a cumulative trial number. The existing embargo and point-in-time catalogue checks remain fail-closed.

The new regression file failed all four assertions against the old implementation: 30 rather than 200 minimum trades; missing session/t-statistic metrics; no session/t threshold reasons; and literature classes still labelled `PROVEN`. After the change, the focused replay, catalogue, gate, cache and enforcement suites passed: **98 passed**, with two dependency deprecation warnings.

Shadow re-certification was **not run**. Neither configured replay root contains `backtest/trades.jsonl` or `backtest/gate.sqlite3` in this environment. Therefore the number of cells that would pass is unknown; this report does not interpret missing evidence as zero surviving cells. Re-run `python -m replay_lab.backtest.certify` against the documented, point-in-time replay dataset after it is available, then record the surviving-cell count here.
