"""T-3374 (board review 12 Nov 2026): the header said "Capture gap: Ticks ... missing Fri 30 Oct, Mon 2 Nov, Tue 3 Nov"
while those sessions were captured and archived. The tick keep rule (T-3028) moves a day older than 5 sessions off the
live volume once its Kite archive day verifies, and Data collection read only the live volume. Now a session in the
archive (``<outbox>/date=D/manifest.json`` listing the dataset with rows) is stored; a day in neither still is a gap.
Fails on the old code (read_live took no archive; the rows listed the archived days as gaps). Fixed clock, the real session
calendar (shared.session: Dussehra 20 Oct is no session), temporary folders; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import shared.session

from ideas import data_collection as dc
from ideas import header_facts
from ideas.clock import IST

SCHEDULE = shared.session.load()
CLOSED = datetime(2026, 11, 12, 20, 0, tzinfo=IST)      # Thu 12 Nov, after the close
WINDOW = dc.window_of(date(2026, 11, 12), SCHEDULE)
ARCHIVED = ("2026-10-30", "2026-11-02", "2026-11-03")
HOT = WINDOW[-5:]                                        # the 5 sessions the keep rule leaves on the live volume


def _hive(base: Path, days) -> None:
    for symbol in ("AAA", "BBB"):
        for day in days:
            (base / f"symbol={symbol}" / f"date={day}").mkdir(parents=True)


def _archive(outbox: Path, day: str, *, ticks: int = 5_000_000, receipt: bool = True) -> None:
    folder = outbox / f"date={day}"
    folder.mkdir(parents=True)
    files = [{"dataset": "ticks", "file": "ticks.parquet", "rows": ticks, "sha256": "x"},
             {"dataset": "bars_1m_live", "file": "bars_1m_live.parquet", "rows": 79_000, "sha256": "y"}]
    (folder / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    if receipt:
        (folder / "mirrored.json").write_text("{}", encoding="utf-8")


def _live(tmp_path: Path, archived=ARCHIVED, **kw) -> dict:
    store = tmp_path / "data" / "market_minds"
    _hive(store / "ticks", [WINDOW[0], *HOT])              # older days pruned off the volume
    _hive(store / "bars_1m", WINDOW)
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    for day in archived:
        _archive(outbox, day, **kw)
    return dc.read_live(tmp_path / "data", None, outbox)


def _ticks(live: dict) -> dict:
    return dc.live_row("ticks", live["ticks"], WINDOW, "closed", None)


def test_archived_tick_days_are_stored_not_gaps(tmp_path):
    archived_all = [d for d in WINDOW[1:-5]]
    row = _ticks(_live(tmp_path, archived=archived_all))
    assert row["gaps"] == [] and row["word"] == "Healthy" and row["tone"] == "ok"
    assert set(archived_all) <= set(row["archived"])
    assert "kept in the archive on D: and the external drive" in row["text"]


def test_only_a_day_in_neither_store_is_a_gap(tmp_path):
    row = _ticks(_live(tmp_path))
    assert set(row["gaps"]).isdisjoint(ARCHIVED)
    assert set(row["gaps"]) == set(WINDOW[1:-5]) - set(ARCHIVED)


def test_a_day_without_its_external_copy_says_so(tmp_path):
    archived_all = [d for d in WINDOW[1:-5]]
    row = _ticks(_live(tmp_path, archived=archived_all, receipt=False))
    assert row["tone"] == "ok" and "not yet copied to the external drive" in row["text"]


def test_an_archive_without_ticks_or_a_broken_manifest_holds_nothing(tmp_path):
    outbox = tmp_path / "outbox"
    _archive(outbox, "2026-10-30", ticks=0)
    (outbox / "date=2026-11-02").mkdir()
    (outbox / "date=2026-11-02" / "manifest.json").write_text("{not json", encoding="utf-8")
    got = dc.archived_sessions(outbox)
    assert "2026-10-30" not in got["ticks"] and "2026-10-30" in got["bars_1m"]
    assert "2026-11-02" not in got["ticks"]
    assert dc.archived_sessions(None) == {k: {} for k in dc.ARCHIVE_DATASET}


def test_the_header_raises_no_capture_gap_for_archived_days(tmp_path):
    live = _live(tmp_path, archived=[d for d in WINDOW[1:-5]])
    view = dc.build_view(CLOSED, schedule=SCHEDULE, live=live, record=None, record_error="none", engine=None,
                         engine_error="ConnectError", night=date(2026, 11, 12))
    fresh = header_facts.data_freshness(cards=[], rest=None, collection=view, collection_error=None,
                                        market_open=False, budget_seconds=30.0, now=CLOSED)
    assert "Ticks" not in (fresh["capture_reason"] or "")
