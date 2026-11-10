"""Owner 10 Nov 2026 (System fixes): "1-minute bars: Data lost on Mon 9 Nov: 1 stock not stored ... not recovered yet". A
session with NO stored minute was not in the series report, so the archive file passed as covering the day and was skipped
on every pass. Now that file does not cover the day, and the recovery forces its lost names through the read. Each test
fails on the old code. A fixed clock, the real session calendar, tmp folders; no Kite."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

from backtest.tools import capture_recover as job
from backtest.tools import fetch_minute_history as archive


def _stored(days_minutes: dict[str, int]) -> dict:
    rows = []
    for day, n in days_minutes.items():
        start = datetime.fromisoformat(f"{day}T09:15:00+05:30")
        rows += [[(start + timedelta(minutes=i)).isoformat(), 1, 1, 1, 1, 1] for i in range(n)]
    return {"from": "2026-11-03", "to": "2026-11-09", "candles": rows}


def test_a_file_without_any_minute_of_a_session_does_not_cover_that_session():
    full = 375
    held = _stored({"2026-11-06": full})                    # Fri 6 Nov held, Mon 9 Nov absent, span says to 9 Nov
    assert archive.covers(held, date(2026, 11, 9), date(2026, 11, 9), "STOCK") is False
    assert archive.covers(_stored({"2026-11-09": full}), date(2026, 11, 9), date(2026, 11, 9), "STOCK") is True


def test_the_recovery_forces_its_lost_names_through_the_read(tmp_path):
    folder = tmp_path / "reconcile"
    folder.mkdir()
    (folder / "capture-2026-11-09.json").write_text(json.dumps({
        "session": "2026-11-09", "verdict": "LOSS", "plain": "Mon 9 Nov: 1 stocks not stored.",
        "indices": {"absent": [], "lost": {}}, "stocks": {"absent": ["ABCSTOCK"], "lost": {}},
        "stream_only": {"absent": [], "in_outage": []}}), encoding="utf-8")
    seen = []

    async def nightly(first, last, _days, **kw):
        seen.append(kw.get("force"))
    evening = datetime(2026, 11, 9, 17, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    asyncio.run(job.recover(tmp_path, "2026-11-09", clock=lambda: evening, nightly=nightly))
    assert seen == [frozenset({"ABCSTOCK"})]
