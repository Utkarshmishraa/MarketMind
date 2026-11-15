"""T-3623: the pullback read's fixed test set is drawn only from development touches with a known outcome, split by year.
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


def test_development_touches_split_by_year_with_a_fixed_draw(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "_index_names", lambda: ["NIFTY_50"])
    days = [date(y, 3, d) for y in (2019, 2022, 2023, 2024) for d in range(1, 21)]
    work = work_dir(tmp_path, {"NIFTY_50": touches(0, days, [1.0, 0.0] * 40),
                               "SIMSTOCK": touches(10, days, [0.0, float("nan")] * 40)})   # an unknown outcome is never drawn
    sizes = {"train": 10, "validation": 10, "lora_holdout": 10, "test": 10}
    items = ts.draw(ts.rows_of(work), sizes)
    assert items == ts.draw(ts.rows_of(work), sizes)
    assert {i["split"] for i in items} == {"train", "validation", "lora_holdout", "test"}
    assert all(i["split"] == ts.split_of(date.fromisoformat(i["date"]).year) for i in items)
    assert {i["lane"] for i in items} == {"index", "stock"}
    assert all(i["outcome"]["held_day"] is False for i in items if i["lane"] == "stock")
    first = items[0]
    assert first["time_ist"] == "10:10" and first["side"] == "rises" and first["features"]["depth_atr"] == 0.5


def test_a_touch_at_or_past_the_development_end_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "_index_names", lambda: ["NIFTY_50"])
    work = work_dir(tmp_path, {"NIFTY_50": touches(0, [date(2024, 4, 30)], [1.0])})
    with pytest.raises(SystemExit, match="development end"):
        ts.rows_of(work)
