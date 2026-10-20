"""T-413: one Kite rate budget across services. Every unit has PrivateTmp=true, so a budget kept in the temp directory
was per service; the units now point MIA_KITE_LIMITER_DIR at /run/mia/kite-limiter. Expected values come from the
documented Kite limits (https://kite.trade/docs/connect/v3/exceptions/, read 8 Oct 2026: quote 1 req/s, historical
candle 3 req/s, all other endpoints 10 req/s) and fixed clocks, not from the production code."""
from __future__ import annotations

import multiprocessing
import time
from pathlib import Path

import pytest

fcntl = pytest.importorskip("fcntl")    # cross-process locking is POSIX (the services run in WSL)

import kite_limiter  # noqa: E402

CLOCK = 1000.0
PER_PROCESS = 6


def _claim(queue, family, count):
    """Child process: claim `count` slots on a frozen clock and report the absolute slot times."""
    queue.put([CLOCK + kite_limiter.reserve(family, lambda: CLOCK) for _ in range(count)])


def _claim_real(queue, family, count):
    """Child process: really wait for each slot and report when each call was allowed to go."""
    # T-994 RECURRING root cause (19 Oct gate: gaps [..., 0.0918, 0.0083]): time.time() read AFTER acquire_sync returned
    # let the OS pause this process between the grant and the read, so a late read made the next gap look 8 ms. The
    # limiter grants under its lock and spaces from the actual grant; the grant time it returns is what is measured.
    queue.put([kite_limiter.acquire_sync(family) for _ in range(count)])


def _run(target, family, count, processes=2):
    ctx = multiprocessing.get_context("fork")
    queue = ctx.Queue()
    workers = [ctx.Process(target=target, args=(queue, family, count)) for _ in range(processes)]
    for w in workers:
        w.start()
    results = [queue.get(timeout=30) for _ in workers]
    for w in workers:
        w.join(timeout=30)
        assert w.exitcode == 0
    return sorted(t for r in results for t in r)


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("MIA_KITE_LIMITER_DIR", "KITE_LIMITER_DIR", "KITE_LIMIT_QUOTE_PER_SECOND",
                 "KITE_LIMIT_HISTORICAL_PER_SECOND", "KITE_LIMIT_OTHER_PER_SECOND"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize("family,limit", [("quote", 1.0), ("historical", 3.0), ("other", 10.0)])
def test_two_processes_sharing_the_dir_get_one_combined_budget(tmp_path, clean_env, family, limit):
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    slots = _run(_claim, family, PER_PROCESS)
    assert len(slots) == 2 * PER_PROCESS
    gaps = [b - a for a, b in zip(slots, slots[1:])]
    # Every pair of calls, whichever process made them, is at least 1/limit apart: the combined rate <= the Kite limit.
    assert min(gaps) >= 1.0 / limit - 1e-9
    assert (tmp_path / f"{family}.next").exists()


def test_two_processes_really_wait_for_the_shared_quote_budget(tmp_path, clean_env):
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    clean_env.setenv("KITE_LIMIT_QUOTE_PER_SECOND", "20")      # short real timing: 50 ms spacing
    went = _run(_claim_real, "quote", 3)
    gaps = [b - a for a, b in zip(went, went[1:])]
    assert min(gaps) >= 0.05 - 1e-3                             # grants a full interval apart (clock resolution only)


def test_separate_dirs_are_separate_budgets_which_was_the_bug(tmp_path, clean_env):
    # The live failure mode: each service saw its own /tmp, so both got "go now" for the same instant.
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "athena-private-tmp"))
    first = kite_limiter.reserve("quote", lambda: CLOCK)
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "insight-private-tmp"))
    second = kite_limiter.reserve("quote", lambda: CLOCK)
    assert (first, second) == (0.0, 0.0)
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "athena-private-tmp"))
    assert kite_limiter.reserve("quote", lambda: CLOCK) == pytest.approx(1.25)   # same dir: spaced (0.8/s target)


def test_env_var_is_honoured_and_wins_over_the_old_name(tmp_path, clean_env):
    clean_env.setenv("KITE_LIMITER_DIR", str(tmp_path / "old"))
    assert kite_limiter.state_dir() == tmp_path / "old"
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "new"))
    assert kite_limiter.state_dir() == tmp_path / "new"
    kite_limiter.reserve("historical", lambda: CLOCK)
    assert (tmp_path / "new" / "historical.next").exists()
    assert not (tmp_path / "old").exists()


def test_unset_falls_back_to_the_temp_dir(tmp_path, clean_env):
    clean_env.setattr(kite_limiter, "SHARED_DIR", tmp_path / "no-run-mia")
    clean_env.setattr(kite_limiter.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert kite_limiter.state_dir() == tmp_path / "tmp" / "marketmind-kite-limit"
    kite_limiter.reserve("quote", lambda: CLOCK)
    assert (tmp_path / "tmp" / "marketmind-kite-limit" / "quote.next").exists()


def test_unset_uses_the_shared_run_dir_when_it_exists(tmp_path, clean_env):
    shared = tmp_path / "run-mia-kite-limiter"
    shared.mkdir()
    clean_env.setattr(kite_limiter, "SHARED_DIR", shared)
    assert kite_limiter.state_dir() == shared


def test_unusable_configured_dir_falls_back_to_the_temp_dir(tmp_path, clean_env):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")                                      # mkdir under a regular file fails (OSError)
    clean_env.setenv("MIA_KITE_LIMITER_DIR", str(blocker / "kite-limiter"))
    clean_env.setattr(kite_limiter.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert kite_limiter.reserve("quote", lambda: CLOCK) == 0.0
    assert kite_limiter.reserve("quote", lambda: CLOCK) == pytest.approx(1.25)
    assert Path(tmp_path / "tmp" / "marketmind-kite-limit" / "quote.next").exists()
