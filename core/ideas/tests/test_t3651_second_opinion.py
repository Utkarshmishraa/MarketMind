"""T-3651: the market-data second opinion on every sent alert. Its fact log is written after the alert is out, in the
background (the alert, the Desk pass and the card never wait); a missing source is UNKNOWN, never 0; the badge says
agree / disagree / measuring from a precomputed score; the Act now order tilts by it; the weekly retrain runs off-market
only, after the week's last session. Fixed instants, SIMULATED contracts, chain and score answers (fakes), a real ideas
store (migrations included). Every test fails on the code before T-3651 (no second_opinion module, no fact log, no badge,
no tilt, no retrain job).

Perf note (Ideas card read unchanged): GET /api/ideas/desk/view serves the monitor build as before; the badge is attached
in the monitor pass (_stamp_lifecycle) by one indexed read of alert_fact_log beside the news context's, so the card read
itself does no new query, and a missing score never makes it wait (``measuring``). Measured 15 Nov 2026 (WSL, /dev/shm):
the monitor pass's badge read of 40 alerts over 5,000 fact rows takes 0.15 ms."""
from __future__ import annotations

import sqlite3
import threading
import time
from datetime import date, datetime

import pytest

from ideas import desk_view
from ideas.alerts import news_context, second_opinion as so, service
from ideas.clock import IST
from ideas.second_opinion_job import retrain_due, trained_through
from ideas.tests import test_t3611_alert_news_context as base
from ideas.tests.test_t3611_alert_news_context import SESSION, _setup, at, store  # noqa: F401 - its fixtures

CHAIN_OK = {"status": "OK", "symbol": "NIFTY", "as_of": "2026-11-16T10:01:00+05:30", "pcr": 1.12, "pcr_change": 0.04,
            "ce_oi_change_pct": 1.5, "pe_oi_change_pct": 3.0, "atm_iv": 12.4, "atm_iv_change": "UNKNOWN",
            "max_pain_distance_pct": -0.3}


def score(p, base_rate=0.4, beats=True):
    return {"label": "MODEL", "words": "small data, measuring", "probability": p, "base_rate": base_rate,
            "beats_base": beats, "skill_state": "BEATS_BASE_RATE" if beats else "DOES_NOT_BEAT_BASE_RATE", "version": "so-test", "n": 1118, "span": {"first": "2026-10-15", "last": "2026-11-05"}}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(so, "_tried", {})
    monkeypatch.setattr(so, "settings", lambda: {"enabled": True, "agree_margin": 0.05})


def _run(store, now, chain=lambda s, a: dict(CHAIN_OK, symbol=s), scorer=lambda f: score(0.5), mono=0.0, table=None):
    with store.connect() as conn:
        return so.attach_in(conn, SESSION, now, chain=chain, score=scorer, table=table, mono=mono)


def _rows(store, aid):
    with store.connect() as conn:
        return so.rows_of(conn, [aid]).get(aid, [])


def test_the_alert_is_sent_and_shown_before_and_whatever_the_second_opinion(store):
    aid = base._ready(store)                                   # sent by the lifecycle: nothing of T-3651 ran yet
    assert _rows(store, aid) == []
    with store.connect() as conn:
        shown = service.read(conn, open_only=False, ids=[aid], now=at("10:03:00"))[0]
        assert so.views(conn, [aid])[aid]["state"] == so.MEASURING   # the card shows "measuring" until a score is in
    assert shown["lifecycle"]["state"] == "READY"
    _run(store, at("10:13:00"), chain=lambda s, a: None, scorer=lambda f: None)   # every source down
    with store.connect() as conn:
        again = service.read(conn, open_only=False, ids=[aid], now=at("10:14:00"))[0]
    assert again["lifecycle"]["state"] == "READY" and again["state"] == shown["state"]   # never blocked or changed


def test_kick_returns_at_once_while_the_reads_hang(store):
    base._ready(store)
    release, finished = threading.Event(), threading.Event()

    def hangs(*args):
        release.wait(5)
        finished.set()
        return None
    started = time.monotonic()
    assert so.kick(store, at("10:13:00"), chain=hangs, score=hangs) is True
    assert time.monotonic() - started < 1.0 and not finished.is_set()   # the Desk pass is not held
    assert so.kick(store, at("10:13:01"), chain=hangs, score=hangs) is False   # one run at a time
    release.set()
    assert so._run_lock.acquire(timeout=10)
    so._run_lock.release()


def test_the_switch_off_records_and_shows_nothing(store, monkeypatch):
    aid = base._ready(store)
    monkeypatch.setattr(so, "settings", lambda: {"enabled": False, "agree_margin": 0.05})
    assert so.kick(store, at("10:13:00")) is False
    with store.connect() as conn:
        assert so.views(conn, [aid]) == {}


def test_facts_wait_for_the_at_send_news_then_record_unknown_never_zero(store):
    aid = base._ready(store)
    assert _run(store, at("10:03:00"))["waiting"] == 1 and _rows(store, aid) == []   # news read not in yet
    _run(store, at("10:13:00"), chain=lambda s, a: None, scorer=lambda f: None)   # past the wait, market-data down
    [row] = _rows(store, aid)
    facts = row["body"]["facts"]
    assert facts["schema"] == so.FACTS_SCHEMA and facts["symbol"] == "SBIN" and facts["side"] == "CE"
    assert facts["market_chain"] == {"status": "UNKNOWN", "reason": "market-data did not answer", "symbol": "NIFTY"}
    assert facts["own_chain"]["status"] == "UNKNOWN" and "stocks" in facts["own_chain"]["reason"]
    assert facts["news"] == {"status": "UNKNOWN", "reason": "news check not done"}
    assert facts["similar"]["status"] == "UNKNOWN"
    assert row["body"]["score"] is None and row["source"] == so.LIVE
    blocks = [facts[k] for k in ("market_chain", "own_chain", "news", "similar")]
    assert not any(v == 0 for b in blocks for v in b.values())   # nothing missing was written as a zero


def test_the_facts_are_read_for_the_alerts_own_moment_and_news_known_before_it(store):
    aid = base._ready(store)
    with store.connect() as conn:
        [msg] = service.sent_messages(conn, alert_ids=[aid])
        news_context.attach_in(conn, SESSION, at("10:02:30"),
                               fetch=lambda *a: base.answer(["CONFLICTING_CATALYST"], base.MISS), mono=0.0)
    asked = []

    def chain(symbol, when):
        asked.append((symbol, when))
        return dict(CHAIN_OK, symbol=symbol)
    _run(store, at("10:03:00"), chain=chain, scorer=lambda f: score(0.62))
    assert asked == [("NIFTY", msg["sent_at"])]                  # T = the sent time; a stock's own chain is not asked
    [row] = _rows(store, aid)
    facts = row["body"]["facts"]
    assert facts["news"]["status"] == "OK" and facts["news"]["labels"] == ["CONFLICTING_CATALYST"]
    assert facts["market_chain"]["pcr"] == 1.12 and facts["market_chain"]["atm_iv_change"] == "UNKNOWN"
    assert row["body"]["score"]["probability"] == 0.62
    assert _run(store, at("10:04:00"), chain=chain)["facts"] == 0 and len(_rows(store, aid)) == 1   # once per alert


def test_a_late_score_is_an_appended_row_and_the_log_is_append_only(store):
    aid = base._ready(store)
    _run(store, at("10:13:00"), scorer=lambda f: None, mono=0.0)
    assert _run(store, at("10:14:00"), scorer=lambda f: score(0.7), mono=10.0)["scores"] == 0   # not asked again at once
    assert _run(store, at("10:20:00"), scorer=lambda f: score(0.7), mono=400.0)["scores"] == 1
    assert [r["phase"] for r in _rows(store, aid)] == ["FACTS", "SCORE"]
    with store.connect() as conn:
        assert so.views(conn, [aid])[aid]["state"] == so.AGREE
        for sql in ("UPDATE alert_fact_log SET phase='SCORE'", "DELETE FROM alert_fact_log"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(sql)


def test_the_outcome_joins_when_the_idea_closes_and_feeds_the_training_rows(store):
    aid = base._ready(store)
    _run(store, at("10:13:00"))
    with store.connect() as conn:
        assert so.join_outcomes(conn, at("10:20:00")) == 0 and so.training_rows(conn) == []   # still open
        conn.execute("INSERT INTO idea_outcomes (idea_id, mode, session, family, symbol, first_outcome, closed, updated_at,"
                     " exit_type, realised_r, exit_at) VALUES (?, 'LIVE', ?, 'X', 'SBIN', 'T1', 1, ?, 'TARGET_1_HIT', 1.2, ?)",
                     (base.IDEA, SESSION, at("11:00:00").isoformat(), at("11:00:00").isoformat()))
        assert so.join_outcomes(conn, at("11:05:00")) == 1
        assert so.join_outcomes(conn, at("11:06:00")) == 0          # once
        [row] = so.training_rows(conn)
    assert row["alert_id"] == aid and row["label"] == 1 and row["facts"]["schema"] == so.FACTS_SCHEMA


@pytest.mark.parametrize(("got", "state"), [
    (score(0.52), so.AGREE), (score(0.30), so.DISAGREE), (score(0.42), so.MEASURING),
    (score(0.70, beats=False), so.MEASURING),                     # a model not beating the base rate never says agree
    (score(None), so.MEASURING), (None, so.MEASURING)])
def test_badge_states(got, state):
    rows = [] if got is None else [{"phase": "FACTS", "body": {"facts": {}, "score": got}}]
    v = so.view(rows, 0.05)
    assert v["state"] == state and v["text"] == so.WORDS[state] and v["rank"] == so.TILT[state]
    assert "never blocks, delays or silences" in v["note"] and "Small data, measuring" in v["basis"]
    assert not any(ch in v["text"] + v["basis"] for ch in "_{}")   # plain words, no codes


def test_the_card_row_shows_the_badge_apart_from_its_status_and_the_act_band_tilts_by_it():
    def row(key, state, band="act"):
        r = {"key": key, "band": band, "group": "stock_option", "at": "2026-11-16T10:02:00+05:30", "chips": []}
        desk_view.opinion_row(r, so.view([{"phase": "FACTS", "body": {"score": {
            so.AGREE: score(0.6), so.DISAGREE: score(0.2), so.MEASURING: None}[state]}}], 0.05))
        return r
    agree, disagree, measuring = row("a", so.AGREE), row("d", so.DISAGREE), row("m", so.MEASURING)
    plain = {"key": "p", "band": "act", "group": "stock_option", "at": "2026-11-16T10:02:00+05:30"}   # no badge; T-3825: same time
    # T-3825: one change time: agree first, disagree last; measuring and no badge tie (served order kept)
    assert [r["key"] for r in desk_view.rank([disagree, measuring, plain, agree])] == ["a", "m", "p", "d"]
    assert agree["chips"][-1]["text"] == "Numbers + market data agree" and agree["chips"][-1]["tone"] == "ok"
    assert disagree["second_opinion"]["text"] == "Numbers + market data disagree"
    assert "status" not in agree and agree["band"] == "act"      # the badge never sets a status or a band
    # outside Act now there is no tilt: newest first as before
    w1, w2 = row("w1", so.DISAGREE, "watch"), row("w2", so.AGREE, "watch")
    w1["at"] = "2026-11-16T10:05:00+05:30"
    assert [r["key"] for r in desk_view.rank([w2, w1])] == ["w1", "w2"]
    # a higher rank key still wins over the tilt (it only breaks ties)
    stock = row("s", so.AGREE)
    index = row("i", so.DISAGREE)
    index["group"] = "index_option"
    assert [r["key"] for r in desk_view.rank([stock, index])] == ["i", "s"]


def test_similar_record_known_before_the_session():
    seed = {"cells": {"engine *|all|stock|CE": {f"2026-10-{d:02d}": [10, 4, 100.0] for d in range(15, 31)}}}
    before = so.similar_before(seed, "2026-10-19")
    assert before["last"] == "2026-10-18"                          # no session on or after the alert's own day
    fact = so.similar_fact(before, "BREAKOUT", False, "CE")
    assert fact["status"] == "UNKNOWN"                             # 50 alerts over 5 sessions needed; 40 over 4 held
    later = so.similar_fact(so.similar_before(seed, "2026-10-25"), "BREAKOUT", False, "CE")
    assert later["status"] == "OK" and later["win_pct"] == 40.0
    assert so.similar_fact(None, "BREAKOUT", False, "CE")["status"] == "UNKNOWN"


# ── the weekly retrain: off-market only, after the week's last session (shared.session) ──

def ist(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


@pytest.mark.parametrize(("now", "through", "due"), [
    (ist(2026, 11, 13, 16, 30), None, True),                      # Fri after the close: the week's last session
    (ist(2026, 11, 14, 10, 0), date(2026, 11, 6), True),          # Saturday: still that week's run
    (ist(2026, 11, 13, 11, 0), None, False),                      # Friday in session: never
    (ist(2026, 11, 12, 16, 30), date(2026, 11, 6), False),        # Thursday: not the week's last session
    (ist(2026, 11, 13, 16, 30), date(2026, 11, 13), False),       # already trained through it
    (ist(2026, 11, 12, 16, 30), date(2026, 11, 2), True),         # a missed week catches up
])
def test_retrain_timing(now, through, due):
    got, reason = retrain_due(now, through)
    assert got is due, reason


def test_trained_through_reads_the_models_session():
    assert trained_through({"trained_at": "2026-11-13T11:30:00+00:00"}) == date(2026, 11, 13)   # 17:00 IST Friday
    assert trained_through({}) is None and trained_through(None) is None


def test_the_retrain_job_posts_the_labelled_log_off_market_only(store, monkeypatch):
    import asyncio
    import json

    import httpx

    from ideas import second_opinion_job as job
    aid = base._ready(store)
    _run(store, at("10:13:00"))
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_outcomes (idea_id, mode, session, family, symbol, first_outcome, closed, updated_at)"
                     " VALUES (?, 'LIVE', ?, 'X', 'SBIN', 'STOP', 1, ?)", (base.IDEA, SESSION, at("11:00:00").isoformat()))
        so.join_outcomes(conn, at("11:05:00"))
    posted = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"trained_at": "2026-11-06T11:00:00+00:00"})
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"activated": True, "version": "so-x", "n": 1})
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "test-token")

    def run(now):
        return asyncio.run(job.run(store.database_path, now, transport=httpx.MockTransport(handler)))
    assert run(ist(2026, 11, 20, 11, 0))["status"] == "NOT_DUE" and not posted   # Friday in session: nothing sent
    got = run(ist(2026, 11, 20, 16, 30))                                         # Friday after the close
    assert got["status"] == "TRAINED" and got["examples"] == 1
    [body] = posted
    assert body["off_market"] is True and body["examples"][0]["alert_id"] == aid and body["examples"][0]["label"] == 0
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "")
    assert run(ist(2026, 11, 20, 16, 30))["status"] == "AI_OFF"


def test_review_c_f6_a_score_without_measured_skill_shows_no_verdict_and_no_chip():
    """Review C F-4 / F-6 (17 Nov 2026): a score logged by a model with no walk-forward skill (no skill_state, as every
    score before the rule) keeps the badge measuring and the note says Not measured yet, never WORKS / FAILS."""
    old = {k: v for k, v in score(0.2).items() if k != "skill_state"}       # beats_base True, the old in-sample flag
    assert so.state_of(old, 0.05) == so.MEASURING and so.numeric_verdict(old) is None
    snap = {"alert_id": "a1", "facts": {}, "score": old}
    block = so.explainer_block(snap, {"status": "ok", "why": [{"text": "x"}], "validation": {"passed": True}})
    assert block["verdict"] is None and block["ai"]["status"] == "unavailable"
    assert block["ai"]["words"] == "Not measured yet: 1118 past alerts, base rate 40 %"
    assert so.numeric_verdict(score(0.2))["read"] == "FAILS"               # with measured skill the word is shown
