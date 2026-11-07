"""T-2908: the GIFT NIFTY gap study on fixed synthetic history (no Kite): rows through shared.contracts.gift_nifty.score_history, the
pre-registered tuning finds a gap-down under-call, and the holdout is read once."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from backtest.core import holdout_once
from backtest.tools import gift_gap_study as study
from shared.contracts import gift_nifty as g

import shared.session

IST = g.IST
CFG = g.load_config()
PREREG = json.loads(study.PREREG.read_text(encoding="utf-8"))


def _sessions(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if shared.session.load().is_trading_day(d) is True and not shared.session.load().special_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def synthetic(n: int = 470):
    """NIFTY closes at 20,000; GIFT tracks the next open exactly on gap-ups and UNDER-calls gap-downs by 0.3 pp
    (GIFT implies -0.7 % when NIFTY opens -1.0 %), with a +25 basis."""
    days = _sessions(date(2024, 1, 1), n)
    nifty, minutes = {}, []
    sched = shared.session.load()
    for i, s in enumerate(days):
        up = i % 2 == 0
        actual = 0.8 if up else -1.0 - 0.05 * (i % 3)
        implied = actual if up else actual + 0.3
        nifty[s] = (round(20000 * (1 + actual / 100), 2), 20000.0)
        if i == 0:
            continue
        p = days[i - 1]
        close = datetime.combine(p, sched.close_time(p, "INDEX", any_day=True), IST)
        for k in range(-30, 30):                                     # bars around P's index close: GIFT = 20,025
            t = close + timedelta(minutes=k)
            minutes.append([t, 20025.0, 20025.0, 20025.0, 20025.0, 0])
        gift = 20025.0 + 20000 * implied / 100
        for t in [datetime.combine(p, datetime.min.time(), IST).replace(hour=21, minute=m) for m in range(0, 60)] + \
                 [datetime.combine(s, datetime.min.time(), IST).replace(hour=8, minute=m) for m in range(0, 60)] + \
                 [datetime.combine(s, datetime.min.time(), IST).replace(hour=9, minute=m) for m in range(0, 15)] + \
                 [datetime.combine(s, datetime.min.time(), IST).replace(hour=h, minute=m) for h in (2, 6) for m in range(30, 60)]:
            minutes.append([t, gift, gift, gift, gift, 0])
    minutes.sort(key=lambda c: c[0])
    return minutes, {"NIFTY": nifty, "BANKNIFTY": nifty}


def test_rows_score_up_and_down_gaps_and_the_tuning_finds_the_down_side_bias(tmp_path):
    minutes, days = synthetic()
    prereg = PREREG
    rows = study.session_rows(minutes, days, prereg, CFG)
    assert len(rows) > 450 and {r["actual_side"] for r in rows} == {"UP", "DOWN"}    # pairs around a special session skipped
    pre = study.scored(rows, "INDEX.close", "preopen")
    assert len(pre) == len(rows)                                                     # every session scored, up and down
    dev, hold = study.split(rows, prereg)
    assert dev[-1]["session"] <= "2025-10-31" and hold[0]["session"] >= "2025-11-03"
    tuned = study.tune(dev, "INDEX.close", prereg, CFG)
    # implied - actual = +0.3 pp on every gap-down: a kept bias; gap-ups are exact: no bias
    assert (tuned["preopen"]["DOWN"]["bias_kept"], tuned["preopen"]["DOWN"]["bias_pct"]) == (True, 0.3)
    assert tuned["preopen"]["DOWN"]["error_p10_pct"] == tuned["preopen"]["DOWN"]["error_p90_pct"] == 0.0
    assert tuned["preopen"]["UP"]["bias_pct"] == 0.0
    asym = study.asymmetry(pre, prereg, CFG)
    assert asym["median_error_down_minus_up_pct"] == 0.3


def test_the_holdout_is_read_once(tmp_path):
    minutes, days = synthetic()
    prereg = PREREG
    rows = study.session_rows(minutes, days, prereg, CFG)
    # the real pre-registration was read on 7 Nov 2026 (T-2908), so this exercises a copy no ledger row names
    copy = tmp_path / "unread_copy.json"
    copy.write_text(json.dumps({**json.loads(study.PREREG.read_text(encoding="utf-8")), "test_copy": str(tmp_path)}), encoding="utf-8")
    first = study.study(rows, prereg, copy, tmp_path, True, CFG)
    assert "holdout" in first and (tmp_path / "result_holdout.json").is_file()
    assert study.study(rows, prereg, copy, tmp_path, True, CFG)["status"] == study.REFUSED_SPENT_HOLDOUT
    assert study.study(rows, prereg, study.PREREG, tmp_path / "again", True, CFG)["status"] == study.REFUSED_SPENT_HOLDOUT
    dev_only = study.study(rows, prereg, copy, tmp_path, False, CFG)
    assert "holdout" not in dev_only and dev_only["holdout_sessions_held_back"] > 0


def _copy(tmp_path, prereg):
    copy = tmp_path / "prereg_copy.json"
    copy.write_text(json.dumps({**prereg, "trial": "t3189"}), encoding="utf-8")   # another digest than the spent one
    return copy


def test_t3189_a_holdout_with_nothing_to_score_is_refused_and_not_spent(tmp_path):
    prereg = json.loads(study.PREREG.read_text(encoding="utf-8"))
    copy = _copy(tmp_path, prereg)
    empty = study.study([], prereg, copy, tmp_path, True, CFG)
    assert empty["status"] == study.REFUSED_NO_SCORED_SESSIONS and "not spent" in empty["detail"]
    assert not holdout_once.marker(copy, tmp_path).exists() and not (tmp_path / "result_holdout.json").exists()


def test_t3189_a_holdout_whose_ledger_cannot_be_written_stops_before_the_read_and_can_run_again(tmp_path, monkeypatch):
    prereg = json.loads(study.PREREG.read_text(encoding="utf-8"))
    copy, rows = _copy(tmp_path, prereg), study.session_rows(*synthetic(), prereg, CFG)
    blocked = tmp_path / "read-only-image"
    blocked.mkdir()                                  # a folder at the ledger's path: open() fails, also for root
    monkeypatch.setattr(holdout_once, "LEDGER", blocked)
    first = study.study(rows, prereg, copy, tmp_path, True, CFG)
    assert first["status"] == study.REFUSED_LEDGER_NOT_WRITABLE and "not spent" in first["detail"]
    assert "holdout" not in first and not (tmp_path / "result_holdout.json").exists()
    monkeypatch.setattr(holdout_once, "LEDGER", tmp_path / "ledger.jsonl")
    assert "holdout" in study.study(rows, prereg, copy, tmp_path, True, CFG)      # old code: refused every rerun
