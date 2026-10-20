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
