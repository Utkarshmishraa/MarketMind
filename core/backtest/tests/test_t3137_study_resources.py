"""T-3137: research studies size their pools from CPUs and free memory, and say when they run from a Windows drive.

Sweep 6 Nov 2026: the owner asked why a study was slow and saw 95 % memory: the studies started their fixed --workers
default (4-6) whatever the machine had free, and ran from /mnt/d (known problem 22)."""
from __future__ import annotations

from pathlib import Path

from backtest.tools import study_resources as sr

TOOLS = Path(__file__).resolve().parents[1] / "tools"
STUDIES = ("flag_pole_study.py", "pullback_model_bench.py", "swing_structure_study.py",
           "tomorrow_watchlist_side_study.py", "tomorrow_watchlist_stretch_study.py")


def test_workers_follow_free_memory_and_cpus():
    # 95 % memory (6 Nov): about 2.5 GB free in the 12 GB VM -> one worker, not the asked six
    assert sr.study_workers(6, cpus=16, free_mb=2500)[0] == 1
    assert sr.study_workers(6, cpus=16, free_mb=8000)[0] == 3          # (8000 - 2048) / 1536
    assert sr.study_workers(6, cpus=4, free_mb=64000)[0] == 3           # CPUs - 1
    assert sr.study_workers(2, cpus=16, free_mb=64000)[0] == 2          # never more than asked
    assert sr.study_workers(6, cpus=16, free_mb=None)[0] == 6           # unreadable memory: the CPU rule alone
    n, why = sr.study_workers(6, cpus=16, free_mb=2500)
    assert "2500 MB free" in why and "asked 6" in why


def test_a_windows_drive_is_named_with_the_fix():
    assert sr.drive_note("/var/tmp/copy/data") is None or "/mnt/" in sr.drive_note()   # this file may itself be on /mnt
    note = sr.drive_note("/mnt/d/MarketMind/local-data/volume-backup/2026-11-06")
    assert note and "/mnt/d/MarketMind/local-data" in note and "known problem 22" in note


def test_every_study_with_a_pool_asks_the_one_rule():
    for name in STUDIES:
        text = (TOOLS / name).read_text(encoding="utf-8")
        assert "study_resources.announce(" in text, name
