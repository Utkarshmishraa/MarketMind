"""T-866 (live 16 Oct: a /monitor rebuild took 0.7-4.7 s against 0.01 s inside the 2 s reuse window): every build over
MONITOR_SLOW_SECONDS logs ONE monitor_build_slow line with each stage's seconds (build, annotate.*, quote_feed, render),
so the slow step is named from the live log instead of guessed. The body is unchanged. SIMULATED; no Kite, no orders."""
from __future__ import annotations

import logging
import re

from orchestrator import stage_timing
from orchestrator.ideas.router import monitor_view
from orchestrator.tests.test_t262_monitor_load import MONITOR, client  # noqa: F401 - the shared fixture


# T-442 (17 Oct): a GET /monitor no longer runs the lapse sweep (only the worker pass writes), so the
# build.prepare.sweep stage is not part of a read any more.
def test_t866_slow_build_logs_every_stage(client, monkeypatch, caplog):  # noqa: F811
    c, _store, _tracker = client
    monkeypatch.setattr(monitor_view, "MONITOR_SLOW_SECONDS", 0.0)   # every build counts as slow
    with caplog.at_level(logging.WARNING, logger=monitor_view.__name__):
        assert c.get(MONITOR).status_code == 200
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("monitor_build_slow")]
    assert len(lines) == 1, lines                                    # old code: no timing line at all
    line = lines[0]
    assert re.search(r"total_s=\d+\.\d{3}", line)
    for stage in ("build=", "build.prepare=", "build.read=", "build.finish=", "build.tracker=",
                  "quote_feed="):   # step 2: the build itself is split (live 16 Oct: build was 0.5 s of 0.52)
        assert stage in line, line
    # T-1380: rendering moved out of the build into the snapshot (once per build and view), so a slow render is its
    # own line with the same threshold
    renders = [r.getMessage() for r in caplog.records if r.getMessage().startswith("monitor_render_slow")]
    assert len(renders) == 1, renders
    for stage in ("view=", "render=", "encode=", "bytes="):
        assert stage in renders[0], renders[0]
    assert re.search(r"total_s=\d+\.\d{3}", renders[0])


def test_t866_fast_build_logs_nothing_and_stages_never_leak(client, monkeypatch, caplog):  # noqa: F811
    c, _store, _tracker = client
    monkeypatch.setattr(monitor_view, "MONITOR_SLOW_SECONDS", 3600.0)
    with caplog.at_level(logging.WARNING, logger=monitor_view.__name__):
        assert c.get(MONITOR).status_code == 200
    assert not [r for r in caplog.records if r.getMessage().startswith(("monitor_build_slow", "monitor_render_slow"))]
    assert stage_timing._STAGES.get() is None                      # the test's own context: no build dict left behind
