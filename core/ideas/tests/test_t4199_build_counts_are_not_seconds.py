"""T-4199 / T-3589 (live 21 Nov 2026, Ideas refresh warnings: 'Ideas refresh took 4.373 s; slowest part: building the list 4.08 s,
mostly feed reads 8.00 s'): the monitor build stored how many feed / statistics store reads it made (a COUNT, here 8) among
its step times under ``build.finish.feed_reads``, so the slow line named it as the biggest step, in seconds, and the
Server-Timing steps showed it as 8,000 ms. The count now lives under ``count.`` and no duration reader takes it. A phantom cause
in the one line the owner reads sent every look at the RECURRING slow refresh the wrong way. Temporary store, no network."""
from __future__ import annotations

import asyncio

from ideas import stage_timing
from ideas.ideas import monitor_build
from ideas.ideas.store import IdeaStore
from shared.observability.console_text import sentence


def _build(tmp_path) -> dict:
    store = IdeaStore(tmp_path / "t.sqlite3", "LIVE")
    store.initialize()

    async def annotate(items):
        return None

    async def build():
        stages = stage_timing.start()
        await monitor_build.build_monitor(store, None, (None, None), annotate)
        return stages
    return asyncio.run(build())


def test_the_feed_read_count_is_kept_apart_from_the_seconds_of_the_build_steps(tmp_path):
    stages = _build(tmp_path)
    assert "count.feed_reads" in stages and "build.finish.feed_reads" not in stages   # old code: the count sat among the seconds
    seconds = {k: v for k, v in stages.items() if not k.startswith(stage_timing.COUNT_PREFIX)}
    assert all(v < 5.0 for v in seconds.values())                                       # every duration is a duration


def test_the_slow_refresh_line_never_names_a_count_as_the_slowest_step(tmp_path):
    stages = _build(tmp_path)
    stages["count.feed_reads"] = 8.0                       # eight store reads, all of them quick
    stages["build"], stages["build.finish"] = 4.08, 0.02    # the build itself is slow, the finish is not
    line = "monitor_build_slow total_s=4.373 segment=all " + " ".join(f"{k}={v:.3f}" for k, v in sorted(stages.items()))
    said = sentence(line)
    assert "feed reads" not in said and "8.00 s" not in said
    assert said.startswith("Ideas refresh took 4.373 s (target under 1 s); slowest part: building the list 4.08 s")


def test_the_monitor_read_names_the_untimed_rest_of_the_build_and_never_a_count_as_milliseconds(tmp_path):
    """Live 21 Nov 2026: 'slowest part: building the list 2.22 s' named no step (none was over half of it). The route now adds the part
    no step timed as build.other; the store-read count is not a duration, so it is not a step of Server-Timing."""
    from fastapi.testclient import TestClient

    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3", insight=False))) as client:
        response = client.get("/api/ideas/monitor?mode=live")
        assert response.status_code == 200
        names = [part.split(";")[0].strip() for part in response.headers["Server-Timing"].split(",")]
        assert "last_build_build.other" in names
        assert not any("feed_reads" in name for name in names)
