"""Owner 14 Nov 2026 ("if batch jobs are running I am seeing no logs"): the one progress-line helper of long batch jobs
rate-limits (every N items or every S seconds, always the last item) and writes plain, readable, redacted lines.
Fixed fake clock; lines captured through the ``write`` seam."""
from __future__ import annotations

from shared.observability.progress import Progress, count_words, minutes_words, size_words


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def make(**kw):
    clock, lines = Clock(), []
    return Progress(write=lines.append, clock=clock, **kw), clock, lines


def test_start_line_names_the_total_and_detail():
    p, _, lines = make(label="fo_eod load", total=2196, unit="file")
    p.start("store fo_eod.sqlite3")
    assert lines == ["fo_eod load: start, 2,196 files, store fo_eod.sqlite3"]


def test_a_step_line_reads_like_the_owner_example():
    p, clock, lines = make(label="fo_eod load", total=2196, unit="file", every_n=100)
    p.start()
    clock.t += 340 / 2196 * 60 * 48.5          # 340 files in about 7.5 min: about 41 min left
    assert p.step(340, "2018-07-12", ["rows " + count_words(4_100_000), "store " + size_words(4.3e9)]) == (
        "fo_eod load: file 340 of 2,196 (2018-07-12), rows 4.1 M, store 4.3 GB, about 41 min left")
    assert lines[-1].startswith("fo_eod load: file 340 of 2,196")


def test_steps_are_rate_limited_by_count_and_by_time():
    p, clock, lines = make(label="job", total=1000, every_n=100, every_s=60)
    p.start()
    for n in range(1, 100):
        clock.t += 0.1
        assert p.step(n) is None                 # under 100 items and under 60 s: silent
    assert p.step(100) is not None               # the 100th item
    clock.t += 59
    assert p.step(101) is None
    clock.t += 1
    assert p.step(102) is not None               # 60 s since the last line
    assert len(lines) == 3                        # start + two steps


def test_the_last_item_always_writes_once_and_force_writes():
    p, _, lines = make(label="job", total=3, every_s=3600)
    p.start()
    assert p.step(1) is None
    assert p.step(2, force=True) is not None
    assert p.step(3) is not None and "of 3" in lines[-1]
    assert p.step(3) is None                      # never twice for the same last item
    assert "left" not in lines[-1] and lines[-1].endswith("in")


def test_costly_extras_are_read_only_when_a_line_is_written():
    p, _, _ = make(label="job", total=10, every_s=3600)
    reads = []
    p.start()
    p.step(1, extras=lambda: reads.append(1) or ["x"])
    assert reads == []
    p.step(10, extras=lambda: reads.append(1) or ["x"])
    assert reads == [1]


def test_no_total_counts_and_finish_says_how_long():
    p, clock, lines = make(label="research loop", unit="family", every_s=60)
    p.start("session 2026-11-13")
    clock.t += 61
    assert p.step(2) == "research loop: 2 families, 1 min in"
    clock.t += 30 * 60
    assert p.finish("12 rules") == "research loop: done, 12 rules, took 31 min"
    assert lines[0] == "research loop: start, session 2026-11-13"


def test_lines_are_redacted():
    p, _, lines = make(label="job")
    p.say("access_token=abc123 read")
    assert "abc123" not in lines[-1]


def test_word_formats():
    assert count_words(950) == "950" and count_words(12_500) == "12.5 K" and count_words(2_000_000) == "2 M"
    assert size_words(52e6) == "52 MB" and size_words(10) == "10 bytes"
    assert minutes_words(0.4) == "under a minute" and minutes_words(41.2) == "41 min"
