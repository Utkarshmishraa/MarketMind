"""Owner 20 Oct (jobs container at 400% CPU): one backtest replay at a time per data root."""
from replay_lab.backtest.cli import single_run_lock


def test_a_second_run_is_refused_while_the_first_holds_the_lock_and_allowed_after(tmp_path):
    first = single_run_lock(tmp_path)
    assert first is not None
    assert single_run_lock(tmp_path) is None          # a concurrent run (another deploy, the nightly) does not start
    first.close()                                      # the first run ended (or crashed: the OS releases it)
    again = single_run_lock(tmp_path)
    assert again is not None
    again.close()


def test_a_run_refused_by_the_lock_is_a_real_failure_with_its_reason(tmp_path, monkeypatch, capsys):
    # T-2098 (prod 26 Oct 19:39 IST): the nightly backtest_run met the deploy's stale-cache rebuild holding the lock,
    # exited 0 without a result and was recorded "job exited 0 but reported no result". Old code: return 0, stdout only.
    from replay_lab.backtest import cli
    from batch_scheduler import retry_policy
    monkeypatch.setattr(cli, "_root", lambda config: tmp_path)
    held = single_run_lock(tmp_path)
    try:
        assert cli.main(["run", "--gate"]) == 1
    finally:
        held.close()
    err = capsys.readouterr().err
    assert "another backtest run" in err and ".backtest-run.lock" in err and "this run did nothing" in err
    assert retry_policy.classify(1, err, (2,), ())[0] == retry_policy.TRANSIENT     # retried after the back-off
    assert "another backtest run" in retry_policy.last_error_line(err)              # the reason the state records
