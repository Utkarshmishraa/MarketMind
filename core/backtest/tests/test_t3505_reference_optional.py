"""T-3505 (owner 13 Nov 2026: the repository is public): the external reference alerts are kept outside Git
(local-data/reference/reference_alerts.json, named by MIA_REFERENCE_ALERTS). Without them the nightly scoreboard and the
replay still succeed and say in plain words that the reference comparison was skipped."""
from __future__ import annotations

import json
import sys

from backtest import reference as ref
from backtest.splits import load_validation
from backtest.tools import scoreboard

CFG = {"validation": load_validation(), "ideas": {"staged": {"idea_expiry": "15:00"}}, "costs": {},
       "versions": {"validation": "v", "ideas": "i", "costs": "c", "costs_as_of": "2026-10-05"}}


class NoBars:
    def get(self, name):
        return [], [], "1minute"


def test_reference_path_comes_from_the_argument_or_the_environment(tmp_path):
    present = tmp_path / "reference_alerts.json"
    present.write_text('{"alerts": []}', encoding="utf-8")
    assert ref.reference_path(env={}) is None
    assert ref.reference_path(env={ref.ENV: str(tmp_path / "absent.json")}) is None
    assert ref.reference_path(env={ref.ENV: str(present)}) == present
    assert ref.reference_path(present, env={}) == present
    assert ref.load_reference(env={}) is None
    assert ref.load_reference(env={ref.ENV: str(present)}) == {"alerts": []}
    assert "skipped" in ref.SKIPPED and "not on this machine" in ref.SKIPPED


def test_scoreboard_without_the_reference_still_scores_and_says_it_was_skipped():
    report = scoreboard.build(["2026-10-05"], [], None, [], NoBars(), CFG, "live")
    assert report["reference_skipped"] == ref.SKIPPED
    assert report["overall"]["coverage"]["reference_alerts"] == 0
    assert "reference comparison skipped" in scoreboard.render(report)
    with_reference = scoreboard.build(["2026-10-05"], [], {"alerts": []}, [], NoBars(), CFG, "live")
    assert with_reference["reference_skipped"] is None
    assert "reference comparison skipped" not in scoreboard.render(with_reference)


def test_nightly_scoreboard_job_succeeds_without_the_reference(tmp_path, monkeypatch, capsys):
    """The jobs container has no local-data: no --reference, no MIA_REFERENCE_ALERTS. The old default
    (core/backtest/reference_alerts.json) is gone from the repository; the job still writes its report."""
    data = tmp_path / "replay-data"
    data.mkdir()
    seen = {}
    monkeypatch.delenv(ref.ENV, raising=False)
    monkeypatch.delenv("MIA_REPORTS_DIR", raising=False)
    monkeypatch.delenv("BATCH_RESULT_FILE", raising=False)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(data))
    monkeypatch.setattr(scoreboard, "load_configs", lambda: CFG)
    monkeypatch.setattr(scoreboard, "load_ideas", lambda db, mode, sessions: [])
    monkeypatch.setattr(scoreboard, "mia_data_sessions", lambda *a: set())
    monkeypatch.setattr(scoreboard, "PremiumBars", lambda data_dir: NoBars())
    real_build = scoreboard.build

    def build(sessions, ideas, reference, *rest):
        seen["reference"] = reference
        return real_build(sessions, ideas, reference, *rest)

    monkeypatch.setattr(scoreboard, "build", build)
    monkeypatch.setattr(sys, "argv", ["scoreboard", "--sessions", "2026-10-16", "--mode", "live", "--data-dir", str(data),
                                      "--out", str(tmp_path / "out")])
    scoreboard.main()
    assert seen["reference"] is None
    assert ref.SKIPPED in capsys.readouterr().out
    written = json.loads((tmp_path / "out" / "scoreboard_2026-10-16_2026-10-16_live.json").read_text(encoding="utf-8"))
    assert written["reference_skipped"] == ref.SKIPPED
    assert "reference comparison skipped" in (tmp_path / "out" / "scoreboard_2026-10-16_2026-10-16_live.md").read_text(
        encoding="utf-8")


def test_replay_reference_comparison_is_skipped_in_plain_words_without_the_file(monkeypatch):
    from backtest import replay_ideas
    monkeypatch.delenv(ref.ENV, raising=False)
    assert replay_ideas.compare_reference([]) == {"skipped": ref.SKIPPED}
    alert = {"id": "r1", "symbol": "AAA", "event": "NEW_IDEA", "session": "2026-10-05", "published": "10:00"}
    assert replay_ideas.compare_reference([], {"alerts": [alert]}) == [
        {"reference": "r1", "symbol": "AAA", "event": "NEW_IDEA", "session": "2026-10-05", "external": "10:00",
         "reproduced": False}]
