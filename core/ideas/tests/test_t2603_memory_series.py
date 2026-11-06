"""T-2603: System > Services' memory line per service, from the host watchdog's hourly samples (watchdog folder
memory.jsonl, read-only). Before this the reliability read had no memory measure at all, so a service growing through a
session (ideas 432 MiB -> 1.3 GB, 14-21 Oct) was invisible. Fixed clock (Thu 29 Oct 2026, 13:00 IST), fixture files."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from ideas import reliability_day as rd
from ideas.clock import IST

DAY = date(2026, 10, 29)
NOW = datetime(2026, 10, 29, 13, 0, tzinfo=IST).astimezone(timezone.utc)
STARTED = "2026-10-29T03:40:00.123456789Z"     # ideas started 09:10 IST today


def at(d, h, m):
    return datetime(2026, 10, d, h, m, tzinfo=IST).astimezone(timezone.utc).isoformat()


def write(folder, rows, limits=(75, 50)):
    (folder / "memory.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n", encoding="utf-8")
    if limits:
        (folder / "status.json").write_text(json.dumps({"memory_series_limits": {
            "warn_pct": limits[0], "growth_mb_per_hour": limits[1]}}), encoding="utf-8")


def sample(svc, when, used, limit=4096.0, started=STARTED):
    return {"at": when, "service": svc, "name": f"marketmind-prod-{svc}", "used_mb": used, "limit_mb": limit,
            "started_at": started, "why": "hourly"}


def test_now_high_day_start_and_growth_since_the_container_started(tmp_path):
    write(tmp_path, [
        sample("ideas", at(28, 14, 0), 900.0, started="2026-10-28T03:00:00Z"),   # yesterday's container
        sample("ideas", at(29, 9, 10), 300.0), sample("ideas", at(29, 10, 20), 400.0),
        sample("ideas", at(29, 11, 20), 520.0), sample("ideas", at(29, 12, 20), 610.0), sample("ideas", at(29, 12, 50), 580.0),
        sample("ideas", at(29, 13, 30), 999.0),                                    # after now: not counted
        sample("web", at(29, 12, 0), 200.0, limit=1024.0, started="2026-10-27T03:00:00Z"),
        sample("web", at(27, 12, 0), 100.0, limit=1024.0, started="2026-10-27T03:00:00Z"),
        sample("web", at(27, 13, 0), 150.0, limit=1024.0, started="2026-10-27T03:00:00Z"),
    ])
    out = rd.memory(tmp_path, DAY, NOW)
    assert out["status"] == "measured" and out["limits_status"] == "UNCALIBRATED"
    by = {s["service"]: s for s in out["services"]}
    ideas = by["ideas"]
    assert (ideas["now_mb"], ideas["high_mb"], ideas["day_start_mb"], ideas["limit_mb"]) == (580.0, 610.0, 300.0, 4096.0)
    assert ideas["since_start_mb"] == 180.0 and ideas["since_at"] == at(29, 10, 20)   # the warm-up does not count
    assert ideas["per_hour_mb"] == 72.0                       # 180 MB over 2.5 h: above the 50 MB/h limit
    assert ideas["level"] == "watch" and ideas["why"] == ["growing"] and out["level"] == "watch"
    web = by["web"]                                           # the same container since 27 Oct: growth counts from then
    assert web["since_start_mb"] == 50.0 and web["since_at"] == at(27, 13, 0) and web["level"] == "info"


def test_t3071_the_morning_warm_up_is_not_growth(tmp_path):
    """T-3071: the collector read 65 MB/h from its 08:30 start: the opening fills its caches, then it is flat. Old code:
    (now - first sample) / hours = watch 'growing'."""
    write(tmp_path, [sample("collector", at(29, 8, 40), 200.0), sample("collector", at(29, 9, 40), 400.0),
                     sample("collector", at(29, 10, 40), 440.0), sample("collector", at(29, 11, 40), 442.0),
                     sample("collector", at(29, 12, 40), 445.0)])
    svc = rd.memory(tmp_path, DAY, NOW)["services"][0]
    assert svc["since_at"] == at(29, 10, 40) and svc["since_start_mb"] == 5.0 and svc["per_hour_mb"] == 2.5
    assert svc["why"] == [] and svc["level"] == "info" and svc["day_start_mb"] == 200.0


def test_a_container_still_warming_has_no_rate(tmp_path):
    write(tmp_path, [sample("ideas", at(29, 8, 40), 200.0), sample("ideas", at(29, 9, 40), 400.0)])
    svc = rd.memory(tmp_path, DAY, NOW)["services"][0]
    assert svc["per_hour_mb"] is None and svc["why"] == [] and svc["since_at"] == at(29, 8, 40)


def test_above_the_share_of_its_limit_is_watch_and_under_an_hour_has_no_rate(tmp_path):
    write(tmp_path, [sample("broker", at(29, 12, 0), 800.0, limit=1024.0), sample("broker", at(29, 12, 30), 810.0, limit=1024.0)])
    svc = rd.memory(tmp_path, DAY, NOW)["services"][0]
    assert svc["why"] == ["above_limit_share"] and svc["per_hour_mb"] is None and svc["share"] == 0.791


def test_without_the_watchdogs_limits_nothing_is_judged(tmp_path):
    write(tmp_path, [sample("broker", at(29, 12, 0), 1000.0, limit=1024.0)], limits=None)
    out = rd.memory(tmp_path, DAY, NOW)
    assert out["limits"] is None and out["level"] == "info" and out["services"][0]["level"] == "info"


def test_no_series_or_no_folder_says_so(tmp_path):
    assert rd.memory(tmp_path, DAY, NOW)["status"] == "not_measured"
    assert rd.memory(None, DAY, NOW)["status"] == "not_available"
    write(tmp_path, [sample("ideas", at(27, 12, 0), 400.0)])   # samples, but none on this day
    assert rd.memory(tmp_path, DAY, NOW)["status"] == "not_measured"
