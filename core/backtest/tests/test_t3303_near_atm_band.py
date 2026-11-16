"""T-3303 (owner 11-12 Nov 2026): every evening, the 1-minute bars of the near-the-money options of EVERY F&O underlying (two
nearest expiries) are fetched from Kite history before they expire; indices first, then the most traded stocks, at most a
fixed number of requests. Fixed data; no network.

Old behaviour these tests fail on: watch_band fetched only the roots the options lane watched (its picks, the index roots,
My strategies) and only the lane chooser's expiry, so a stock option the lane never watched had no stored bars once it
expired; there was no cap or order for a wider fetch and no job ran it.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import yaml

import shared.session
from backtest.tools import fetch_watch_band as band_tool
from jobs.jobs import load_settings

try:
    from .test_t3291_capture import CORE, SESSION, _band_fixture, _listing
except ImportError:                                                     # pragma: no cover
    from test_t3291_capture import CORE, SESSION, _band_fixture, _listing


def _stock_day(data: Path, day: date, name: str, price: float, volume: int) -> None:
    folder = data / "minute_history" / "minute"
    opened = shared.session.session_open_at(day)
    rows = [[(opened + timedelta(minutes=i)).isoformat(), price, price + 1, price - 1, price, volume] for i in range(3)]
    (folder / f"{name}.json").write_text(json.dumps({"candles": rows}), encoding="utf-8")


def _fixture(tmp_path: Path):
    state, data, out, _params = _band_fixture(tmp_path, [SESSION])
    rows = []
    for name, base, token in (("RELIANCE", 1400, 7000), ("INFY", 1500, 8000)):
        for k, strike in enumerate(range(base - 100, base + 120, 20)):
            for kind in ("CE", "PE"):
                for expiry, tag, off in (("2026-11-24", "NOV", 0), ("2026-12-29", "DEC", 500)):
                    rows.append((token + off + 2 * k + (kind == "PE"), f"{name}26{tag}{strike}{kind}", name, expiry,
                                 strike, 500, kind))
    gz = state / f"instruments-NFO-{SESSION.isoformat()}.csv.gz"
    import gzip
    with gzip.open(gz, "rt", encoding="utf-8") as handle:
        nifty = [line.split(",") for line in handle.read().splitlines()[1:]]
    _listing(state, SESSION, [tuple(r) for r in nifty] + rows)
    _stock_day(data, SESSION, "RELIANCE", 1401.0, 1000)        # traded value ~4.2 M
    _stock_day(data, SESSION, "INFY", 1501.0, 9000)            # traded value ~40 M: the more liquid stock
    return state, data, out


def test_the_fno_scope_takes_every_underlying_near_the_money_on_its_two_nearest_expiries(tmp_path):
    state, data, out = _fixture(tmp_path)
    planned = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                             scope="fno", n_expiries=2)
    names = list(planned["todo"])
    roots = [n.split("26")[0] for n in names]
    # indices first, then stocks by traded value (INFY before RELIANCE); every underlying with recorded bars
    assert roots.index("NIFTY") < roots.index("INFY") < roots.index("RELIANCE")
    assert names.index(next(n for n in names if n.startswith("INFY"))) < \
        names.index(next(n for n in names if n.startswith("RELIANCE")))
    # both nearest expiries: NIFTY's 10 Nov weekly and 24 Nov monthly; INFY's November and December
    assert any(n.startswith("NIFTY26N10") for n in names) and any(n.startswith("NIFTY26NOV") for n in names)
    assert any(n.startswith("INFY26DEC") for n in names) and any(n.startswith("INFY26NOV") for n in names)
    # the band: strikes inside the day's low-high (1500-1502) plus 3 listed strikes each side
    infy = sorted({int(n[len("INFY26NOV"):-2]) for n in names if n.startswith("INFY26NOV")})
    assert infy == [1440, 1460, 1480, 1500, 1520, 1540, 1560]
    assert {n[-2:] for n in names} == {"CE", "PE"} and planned["counts"]["over_cap"] == 0


def test_the_request_cap_keeps_the_most_liquid_first_and_names_the_rest(tmp_path):
    state, data, out = _fixture(tmp_path)
    full = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data, scope="fno")
    cut = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data, scope="fno",
                         max_requests=20)
    assert len(cut["todo"]) == 20 and list(cut["todo"]) == list(full["todo"])[:20]
    assert cut["counts"]["over_cap"] == len(full["todo"]) - 20 and set(cut["over_cap"]) == set(list(full["todo"])[20:])
    assert all(n.startswith("NIFTY") for n in cut["todo"])         # the indices come first


def test_near_atm_band_runs_after_watch_band_before_the_archive_and_holds_the_heavy_work_lock():
    jobs = {j.name: j for j in load_settings(CORE / "config" / "batches.yaml").jobs}
    names = list(jobs)
    assert names.index("watch_band") < names.index("near_atm_band") < names.index("kite_archive")
    job = jobs["near_atm_band"]
    assert job.module == "backtest.tools.fetch_watch_band" and job.kite_heavy and job.require_output
    assert job.args[job.args.index("--scope") + 1] == "fno" and int(job.args[job.args.index("--max-requests") + 1]) > 0
    assert names.index("raw_retention") < names.index("kite_archive")
    registry = yaml.safe_load((CORE / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    declared = [j["name"] for j in next(e for e in registry["settings"] if e.get("id") == "ops.batch_jobs")["default"]]
    assert "near_atm_band" in declared and "raw_retention" in declared
