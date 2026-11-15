"""T-3623: the pullback read's fixed test set is drawn only from development touches with a known outcome, in three
chronological splits, one touch per name and session, with an embargo where outcome windows would cross a split.
Old code: no test set. SIMULATED bench rows, fixed seed."""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pytest

from backtest.tools import pullback_testset as ts
from backtest.tools.pullback_model_bench import FEATURES, META, OUTCOMES, M, Y


def touches(symbol: int, days: list[date], held: list[float]) -> dict[str, np.ndarray]:
    n = len(days)
    meta = np.zeros((n, len(META)), dtype=np.int32)
    meta[:, M["symbol"]], meta[:, M["ord"]], meta[:, M["slot"]], meta[:, M["side"]] = symbol, [d.toordinal() for d in days], 10, 1
    meta[:, M["year"]] = [d.year for d in days]
    y = np.full((n, len(OUTCOMES)), np.nan, dtype=np.float32)
    y[:, Y["held_day"]], y[:, Y["bad"]] = held, 0
    return {"touch_X": np.full((n, len(FEATURES)), 0.5, dtype=np.float32), "touch_Y": y, "touch_M": meta}


def work_dir(tmp_path, rows: dict[str, dict]) -> object:
    (tmp_path / "symbols").mkdir()
    (tmp_path / "symbols.json").write_text(json.dumps([[0, "NIFTY_50"], [10, "SIMSTOCK"]]), encoding="utf-8")
    for name, body in rows.items():
        np.savez(tmp_path / "symbols" / f"{name}.npz", **body)
    return tmp_path


def test_three_chronological_splits_one_touch_per_name_and_session_with_an_embargo(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "_index_names", lambda: ["NIFTY_50"])
    days = [date(y, 3, d) for y in (2019, 2022, 2024) for d in range(2, 21)] + [date(2021, 12, 30), date(2021, 12, 30), date(2019, 3, 5)]
    held = [1.0, 0.0] * (len(days) // 2) + [1.0] * (len(days) % 2)
    work = work_dir(tmp_path, {"NIFTY_50": touches(0, days, held),
                               "SIMSTOCK": touches(10, days, [0.0, float("nan")] * (len(days) // 2) + [0.0] * (len(days) % 2))})
    sizes = {"train": 100, "validation": 100, "held_back": 100}
    items = ts.draw(ts.rows_of(work), sizes)
    assert items == ts.draw(ts.rows_of(work), sizes)
    assert [s for s, _a, _b in ts.SPLITS] == ["train", "validation", "held_back"]
    assert {i["split"] for i in items} == {"train", "validation", "held_back"}
    assert all(i["split"] == ts.split_of(date.fromisoformat(i["date"]).year) for i in items)
    keys = [(i["underlying"], i["date"]) for i in items]
    assert len(keys) == len(set(keys))                       # grouped by event: one touch per name and session
    assert "2021-12-30" not in {i["date"] for i in items}    # its outcome window reaches the validation split's sessions
    assert {i["lane"] for i in items} == {"index", "stock"}
    assert all(i["outcome"]["held_day"] is False for i in items if i["lane"] == "stock")
    first = next(i for i in items if i["date"] == "2019-03-04")
    assert first["time_ist"] == "10:10" and first["side"] == "rises" and first["timeframe"] == "5m" and first["regime"] == "sideways"
    assert first["features"]["depth_atr"] == 0.5
    gone = ts.draw(ts.rows_of(work), sizes, exclude=frozenset({first["id"]}))
    assert first["id"] not in {i["id"] for i in gone}


def test_a_touch_at_or_past_the_development_end_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "_index_names", lambda: ["NIFTY_50"])
    work = work_dir(tmp_path, {"NIFTY_50": touches(0, [date(2024, 4, 30)], [1.0])})
    with pytest.raises(SystemExit, match="development end"):
        ts.rows_of(work)
