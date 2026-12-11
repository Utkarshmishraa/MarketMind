"""T-3812 (owner 17 Nov 2026: "verify content on ui, many places still weird wording and data seems incorrect"): the Ideas
page's served rows in plain words, each fact once. Old code: an index the option alerts do not watch said "recorded for
the options lane yet"; every untested pick said "Grade Not tested" on its row and its waits line twice in its case; a
holding said "Odds 34% within 252 sessions (199 of 582 past starts)", "Horizon: median 233 sessions" and
"Reviewed after the close of 2026-11-16"; a stock held in both accounts was listed twice. Fixed data, no clock."""
from __future__ import annotations

from ideas import desk_view, desk_view_case
import pytest

@pytest.fixture(autouse=True)
def _holding_config(monkeypatch):
    """The wording of a held level, on the file as it was while the holds were on (the shipped one lifts them, owner 11 Dec 2026)."""
    from pathlib import Path
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(Path(__file__).parent / "fixtures" / "family_standing_holds.yaml"))

REVIEW = {"symbol": "ARE&M", "state": "OK", "action_text": "Reduce on strength", "account": "second",
          "account_label": "Account B (main)", "session": "2026-11-16", "price": 738.8,
          "stop": {"price": 699.88}, "targets": [{"price": 929.64, "kind": "BREAK_EVEN"}],
          "horizon": {"state": "OK", "median": 233, "p75": 494, "odds_year": 0.342, "reached_year": 199, "starts": 582,
                      "year_sessions": 252},
          "short": {"stop": "699.88 (5.3% under)", "target": "929.64 (break-even, +25.8%)",
                    "odds": "34% within 252 sessions (199 of 582 past starts)", "horizon": "median 233 sessions, 75% within 494"},
          "reasons": ["price 738.80 is below its 200-day average"]}


def test_an_index_the_alerts_do_not_watch_says_so_by_its_name():
    row = desk_view.not_recorded_row("NIFTYFPI")
    assert row["status"] == "Not watched" and row["numbers"] == []
    assert "NIFTY FPI 150" in row["why"] and "options lane" not in row["why"] and "can alert once" in row["why"]


def test_an_untested_pick_says_what_that_means_once_in_its_case():
    live = {"call": "CE, bullish", "grade": "Not tested", "word": "Waits for Tue 17 Nov to open",
            "triggers": [{"level": 296.15, "side": "CE"}], "price": 295.1}
    row = desk_view.next_pick_row("ITC", live, "Waits for Tue 17 Nov open")
    assert [n["name"] for n in row["numbers"]] == ["CE above"]
    why = row["case"]["why"]
    assert desk_view_case.UNTESTED_LINE in why and "Backtest grade: Not tested" not in why
    assert sum(w.startswith("Waits for") for w in why) == 1
    assert "ITC closing above 296.15 is paper only: no CE alert." in why
    tested = desk_view.next_pick_row("ITC", {**live, "grade": "Paper proven"}, "Waits for Tue 17 Nov open")
    assert {"name": "Grade", "value": "Paper proven"} in tested["numbers"]


def test_a_pick_whose_note_says_when_it_waits_does_not_say_it_twice():
    live = {"call": "CE, bullish", "note": "Waits for Thu 10 Dec to open", "triggers": [{"level": 405.65, "side": "CE"}]}
    why = desk_view.next_pick_row("ETERNAL", live, "Waits for Thu 10 Dec open")["case"]["why"]
    assert sum(w.startswith("Waits for") for w in why) == 1


def test_a_holding_review_reads_in_plain_words():
    row = desk_view.review_row(REVIEW)
    nums = {n["name"]: n["value"] for n in row["numbers"]}
    assert nums == {"Stop": "699.88 (5.3% below the price)", "Target": "929.64 (your average cost, +25.8%)",
                    "How often in its past": "34% within about 1 year"}   # T-4267: never labelled a Chance
    assert row["lines"] == ["In this stock's past, 199 of 582 days like today went on to reach the target within about 1 year.",
                            "Neighbouring days share one path, so these are far fewer separate cases than the count.",
                            "Rises this size took about 11 months at the median; 3 in 4 came within about 2 years.",
                            "Reviewed after the close of Mon 16 Nov"]
    assert not any("sessions" in x or "2026-11-16" in x for x in row["lines"] + list(nums.values()))


def test_a_holding_that_was_not_reviewed_does_not_say_it_was_reviewed():
    """T-4266 (live review 20 Nov 2026): 'Not reviewed' beside 'Reviewed after the close of Thu 19 Nov'."""
    row = desk_view.review_row({"symbol": "SHIPWAVES", "state": "NOT_REVIEWED", "session": "2026-11-19", "reasons": ["no day bars stored for SHIPWAVES"]})
    assert row["status"] == "Not reviewed"
    assert not any("Reviewed after" in x for x in row["lines"])
    assert "no day bars stored for SHIPWAVES" in row["why"]


def test_time_words():
    assert desk_view._time_words(3, 252) == "3 trading days"
    assert desk_view._time_words(59, 252) == "about 3 months"
    assert desk_view._time_words(494, 252) == "about 2 years"


def test_a_stock_held_in_both_accounts_is_one_row_naming_both():
    a = {"symbol": "SHIPWAVES", "state": "NO_HISTORY", "reasons": ["no day bars stored for SHIPWAVES"],
         "session": "2026-11-16"}
    rows = desk_view.merge_reviews([desk_view.review_row({**a, "account": "primary", "account_label": "Account A"}),
                                    desk_view.review_row(REVIEW),
                                    desk_view.review_row({**a, "account": "second", "account_label": "Account B (main)"})])
    assert [r["underlying"] for r in rows] == ["SHIPWAVES", "ARE&M"]
    assert rows[0]["lines"][0] == "Held in Account A and Account B" and rows[0]["key"] == "review:all:SHIPWAVES"
    assert {r["fold"] for r in rows} == {"Your holding reviews"}   # T-4398: folded into one closed line
    # reviews that differ (another average cost) stay apart, each naming its account
    other = desk_view.review_row({**REVIEW, "account": "primary", "account_label": "Account A",
                                  "targets": [{"price": 800.0, "kind": "BREAK_EVEN"}]})
    split = desk_view.merge_reviews([desk_view.review_row(REVIEW), other])
    assert [r["label"] for r in split] == ["Your holding · ARE&M · Account B", "Your holding · ARE&M · Account A"]
