"""T-3747 (the measured record per mood label, per index): for each label the mood read at one time of day, on how many
stored sessions the index closed higher and the next session's first hour was higher, beside every session's rate; a label
is MEASURED from the floor and has an EDGE only when its interval leaves the base rate. Old behaviour: only the sentence
for the label read NOW existed (no table of the labels the index has read, no base rate, no edge flag).
Fixture reads, no clock, no network."""
from __future__ import annotations

from ideas.mood import compose as comp
from ideas.mood import config as mood_config
from ideas.mood import record as rec

CFG = mood_config.load()


def read(day, label, close, nxt=None, point="10:15", score=None):
    return {"day": day, "point": point, "symbol": "NIFTYNXT50", "basis": "live", "label": label, "score": score,
            "close_move_pct": close, "next_hour_move_pct": nxt, "parts": {}}


def sessions(label, ups, downs, start=1):
    return [read(f"2026-11-{d:02d}", label, 0.4 if i < ups else -0.4, 0.1 if i % 2 else -0.1)
            for i, d in enumerate(range(start, start + ups + downs))]


def test_one_row_per_label_with_its_counts_next_to_every_session():
    reads = sessions("Bullish", 2, 1) + sessions("Bearish", 0, 2, start=10) + [read("2026-11-20", "Bullish", 0.2, point="09:30")]
    t = rec.record_table(reads, symbol="NIFTYNXT50", point="10:15", min_sessions=40)
    assert [r["label"] for r in t["rows"]] == ["Bullish", "Bearish"]            # the scale's order, only labels read
    bull, bear = t["rows"]
    assert (bull["sessions"], bull["closed_higher"]) == (3, 2) and (bear["sessions"], bear["closed_higher"]) == (2, 0)
    assert (t["sessions"], t["closed_higher"]) == (5, 2)                         # the other time of day is not counted
    assert "NIFTY Next 50 closed higher on 2 of 3 sessions" in bull["text"]      # a trader's name, never the exchange root
    assert "(every session: 2 of 5)" in bull["text"] and bull["text"].startswith("Not measured yet (3 of the 40 sessions needed)")
    assert t["status"] == "UNCALIBRATED" and t["label"] == "RESEARCH" and t["information_only"] is True


def test_below_the_floor_nothing_has_an_edge_even_when_every_session_went_one_way():
    t = rec.record_table(sessions("Bullish", 5, 0) + sessions("Bearish", 0, 5, start=10), symbol="NIFTY", point="10:15", min_sessions=40)
    assert all(not r["measured"] and not r["edge"] and r["vs_every_session"] is None for r in t["rows"])


def test_an_edge_needs_the_interval_to_leave_the_base_rate():
    # 60 sessions Bullish: 58 up (interval from 0.89); 20 Mixed: 10 up; every session 68 of 80 = 0.85: Bullish is above it
    bull = sessions("Bullish", 58, 2)
    mixed = sessions("Mixed", 10, 10, start=1)
    t = rec.record_table(bull + mixed, symbol="NIFTY", point="10:15", min_sessions=40)
    b = next(r for r in t["rows"] if r["label"] == "Bullish")
    assert b["measured"] and b["vs_every_session"] == "above" and b["edge"] is True
    m = next(r for r in t["rows"] if r["label"] == "Mixed")
    assert not m["measured"] and not m["edge"]
    # the same rate as every session: measured, no edge
    flat = rec.record_table(sessions("Bullish", 25, 25) + sessions("Bearish", 25, 25, start=1), symbol="NIFTY", point="10:15", min_sessions=40)
    assert all(r["measured"] and r["vs_every_session"] == "same" and not r["edge"] for r in flat["rows"])
    # a label that did worse than every session is 'below'
    low = rec.record_table(sessions("Bearish", 5, 45) + sessions("Bullish", 50, 0, start=1), symbol="NIFTY", point="10:15", min_sessions=40)
    assert next(r for r in low["rows"] if r["label"] == "Bearish")["vs_every_session"] == "below"


def test_an_old_row_is_counted_by_its_raw_score_under_todays_cut_offs():
    old = read("2026-11-10", "Strongly bullish", 0.3, score=1.0)                 # +1.00 is 'Bullish' now (T-3834)
    t = rec.record_table([old], symbol="NIFTY", point="10:15", min_sessions=40,
                         word_of=lambda r: comp.word_for(r.get("score"), r.get("label"), CFG))
    assert [r["label"] for r in t["rows"]] == ["Bullish"]


def test_the_service_serves_the_table_in_every_mood_record(tmp_path):
    from ideas.tests.test_mood_service import MON_LIVE, service
    svc = service(tmp_path, MON_LIVE)
    mood = {"label": "Bullish", "label_word": "Bullish", "score": 0.5, "confidence": "3 of 5 parts",
            "parts": [{"key": "news", "name": "News flow", "reading": 0, "status": "OK", "reason": "x"}]}
    for day, close in (("2026-11-10", 101.0), ("2026-11-12", 99.0)):
        svc.store.put_read(day=day, point="15:00", symbol="NIFTYNXT50", basis=rec.LIVE, read_at="t", mood=mood, spot=100.0)
        svc.store.set_close(day, "NIFTYNXT50", close)
    table = svc._record_lines("NIFTYNXT50", mood, "15:00")["table"]
    assert [(r["label"], r["sessions"], r["closed_higher"]) for r in table["rows"]] == [("Bullish", 2, 1)]
    assert "NIFTY Next 50 closed higher on 1 of 2" in table["rows"][0]["text"]
    assert rec.record_table([], symbol="NIFTY", point="10:15", min_sessions=40)["rows"] == []
