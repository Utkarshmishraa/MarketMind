"""T-4055 (the Ideas page, live 19 Nov 2026, NIFTY Next 50 card): the mood's record sentence said 'So far NIFTYNXT50 closed
higher on 0 of 2' (the exchange root) while the row, the chips and the head said 'NIFTY Next 50'. The record names an index
by its plain name; the stored reads are still looked up by the root. Fixture store and a fixed clock; fails on the old code."""
from __future__ import annotations

from ideas.mood import record as rec
from ideas.tests.test_mood_service import MON_LIVE, service

DAY = "2026-11-12"


def _mood(label="Bullish"):
    return {"label": label, "label_word": label, "score": 0.5, "confidence": "3 of 5 parts",
            "parts": [{"key": "news", "name": "News flow", "reading": 0, "status": "OK", "reason": "x"}]}


def test_the_record_sentence_names_an_index_by_its_plain_name(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    for i, day in enumerate(("2026-11-10", DAY)):
        svc.store.put_read(day=day, point="15:00", symbol="NIFTYNXT50", basis=rec.LIVE, read_at="t", mood=_mood(), spot=100.0)
        svc.store.set_close(day, "NIFTYNXT50", 101.0 if i == 0 else 99.0)
    lines = svc._record_lines("NIFTYNXT50", _mood(), "15:00")
    assert "NIFTY Next 50 closed higher on 1 of 2" in lines["label"]["text"]
    assert "NIFTYNXT50" not in lines["label"]["text"]
    assert "NIFTY Next 50" in lines["parts"]["news"]["text"] and "NIFTYNXT50" not in lines["parts"]["news"]["text"]
