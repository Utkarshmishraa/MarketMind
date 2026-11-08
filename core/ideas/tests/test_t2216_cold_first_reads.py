"""T-2216 / T-2510 (slow list 31 Oct, off-market, eight deploys in a day): the ideas reads that were over budget for the
browser were 11-150 ms warm; the slow answers were each start's first reads. These tests pin the causes found on the
request path. Each failed on the old code. Fixed clock, counters of the expensive calls (no timing, no sleeps), SIMULATED
rows, no network."""
from __future__ import annotations

from ideas import startup_warm


def test_the_system_batch_health_is_a_prepared_part_and_not_warmed_twice():
    """T-3274: System's batch-health is built by the System views' own worker (when a job ends), so the start-up warm
    no longer builds it a second time. Old code: the warm read it on every start."""
    from ideas.system_view.parts import ROUTES, VIEWS
    assert all(path != "/api/ideas/batch-health" for _, path in startup_warm.WARM_READS)
    assert ROUTES["jobs"][0] == "/api/ideas/batch-health" and "jobs" in VIEWS["jobs"]
