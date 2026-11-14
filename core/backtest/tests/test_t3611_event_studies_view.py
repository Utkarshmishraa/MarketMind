"""T-3611 step 8: the event studies' last run as an instrument's side card reads it (backtest.event_studies.view, served by
GET /api/ideas/backtest/event-studies): per group and window the grade row, INSUFFICIENT with its sample size; UNAVAILABLE
with the reason before the first run. Failed before step 8: there was no read of latest.json at all."""
import json

from backtest import event_studies


def test_before_the_first_run_the_view_says_so(tmp_path):
    got = event_studies.view(tmp_path)
    assert got["state"] == "UNAVAILABLE" and "have not run yet" in got["reason"]


def test_the_view_keeps_each_grade_row_and_its_sample_size(tmp_path):
    out = tmp_path / event_studies.OUT
    out.mkdir(parents=True)
    body = {"label": "RESEARCH · NOT CERTIFIED", "status": "NOT CERTIFIED", "version": "v1", "evaluated_at": "2026-12-20",
            "counts": {"units": 41},
            "groups": {"OFFICIAL": {"kind": "magnitude", "units": 41, "windows": {
                "15m": {"n": 41, "return": 0.001, "grade": {"grade": "SMALL_EDGE", "n": 41, "sessions": 22, "mean_excess": 0.0021,
                                                           "t": 2.4, "p": 0.01, "by_q": 0.08}},
                "close": {"n": 12, "grade": {"grade": "INSUFFICIENT", "n": 12, "sessions": 9, "why": "12 events over 9 sessions"}}}}}}
    (out / "latest.json").write_text(json.dumps(body), encoding="utf-8")
    got = event_studies.view(tmp_path)
    assert got["state"] == "OK" and got["units"] == 41 and got["label"].startswith("RESEARCH")
    cell = got["groups"]["OFFICIAL"]["windows"]
    assert cell["15m"] == {"grade": "SMALL_EDGE", "n": 41, "sessions": 22, "mean_excess": 0.0021, "t": 2.4, "why": None}
    assert cell["close"]["grade"] == "INSUFFICIENT" and cell["close"]["n"] == 12 and cell["close"]["why"]
