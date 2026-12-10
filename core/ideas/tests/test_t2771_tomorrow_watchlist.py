"""T-2771: Tomorrow's watchlist. Old code: nothing picked stocks for the next session (the backtest scores idea types on
history; the live scanner ranks only from 09:15), so the Morning brief and the Desk had no list before the open.

Fixed SIMULATED day bars, fixed clocks, the real session schedule (Wed 4 Nov 2026 -> Thu 5 Nov 2026): the ranking and
its plain reasons, the evidence attached per idea type, the schedule window (shown before 09:15 only), the start-up /
one-off build (no list for the next session -> built from the latest stored close; an existing list is not rebuilt)
and the next session's fired record."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_read as twr
from ideas.ideas import card_readiness
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.paper_ledger import PaperLedger, ledger_path

IST = shared.session.IST
SESSION = date(2026, 11, 4)          # Wed: the close ranked
TARGET = date(2026, 11, 5)           # Thu: the list's session
CFG = tw.Settings(top_n=2)
PARAMS = load_params()
REAL_PROOF = card_readiness.type_proof   # read at import, before the conftest's autouse patch


def _days(n: int, last: date = SESSION) -> list[date]:
    out, day = [], last
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


def _bars(closes, *, last=None, volume=1_000_000.0, spread=1.0) -> list[Bar]:
    days = _days(len(closes))
    out = []
    for i, (d, c) in enumerate(zip(days, closes)):
        out.append(Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c - 0.2, c + spread, c - spread, c, volume))
    if last:
        out[-1] = Bar(out[-1].ts, *last)
    return out


FLAT = [100.0] * 30
# MOVER: gaps 3% up on 3x volume and closes at its high, 3% stronger than a flat NIFTY
MOVER = _bars(FLAT, last=(103.0, 104.0, 102.5, 104.0, 3_000_000.0))
# SQUEEZE: the narrowest range of 7 sessions and a close near its high
SQUEEZE = _bars(FLAT, last=(100.0, 100.2, 99.9, 100.2, 1_000_000.0))
QUIET = _bars(FLAT, last=(100.0, 101.0, 99.0, 100.0, 1_000_000.0))   # nothing to say
NIFTY = _bars([24000.0] * 30, spread=50.0)


def _rank(events=None, cfg=CFG):
    return tw.rank({"MOVER": MOVER, "SQUEEZE": SQUEEZE, "QUIET": QUIET, "NIFTY_50": NIFTY}, SESSION,
                   events_by_name=events or {}, params=PARAMS, cfg=cfg)


def test_ranking_orders_by_score_with_plain_reasons_and_keeps_top_n():
    out = _rank()
    names = [p["symbol"] for p in out["picks"]]
    assert names[0] == "MOVER" and len(names) == 2 and "QUIET" not in names
    mover = out["picks"][0]
    text = " | ".join(mover["reasons"])
    assert "opened 3.0% higher today" in text and "volume 3.0x its usual today" in text
    assert "closed above the previous day's high" in text and "stronger than NIFTY today" in text
    assert "closed near the day's high 104.00" in text
    assert mover["rank"] == 1 and out["universe"] == 4 and out["nifty_change_pct"] == 0.0
    assert not any("_" in r for p in out["picks"] for r in p["reasons"])   # no internal codes in the words


def test_squeeze_and_next_session_events_are_reasons():
    out = _rank(events={"SQUEEZE": [{"event_type": "RESULTS", "symbol": "SQUEEZE", "date": "2026-11-05"}]},
                cfg=tw.Settings(top_n=5))
    squeeze = next(p for p in out["picks"] if p["symbol"] == "SQUEEZE")
    assert "narrowest day range in 7 sessions (a squeeze)" in squeeze["reasons"]
    assert "results due next session" in squeeze["reasons"]


def test_the_idea_type_and_level_follow_the_close_index_uses_the_staged_rule():
    mover = _rank()["picks"][0]
    first = mover["types"][0]
    assert (first["family"], first["side"], first["kind"], first["level"]) == ("INTRADAY_BREAKOUT", "BUY", "OPTION", 104.0)
    assert first["words"] == "option buy (CE) on a break above 104.00"
    low_close = _bars([24000.0] * 30, last=(24000.0, 24100.0, 23700.0, 23710.0, 1.0))
    pick = tw.score_close("NIFTY_50", low_close, nifty_change=None, events=[], params=PARAMS, cfg=CFG)
    assert pick["symbol"] == "NIFTY" and pick["segment"] == "INDEX"
    assert (pick["types"][0]["family"], pick["types"][0]["level"]) == ("STAGED_BREAKDOWN", 23700.0)


def test_evidence_attaches_backtest_paper_and_the_one_lifecycle_stage(monkeypatch):
    monkeypatch.setattr(card_readiness, "type_proof", REAL_PROOF)   # conftest reads every type as proven
    picks = _rank()["picks"]
    families = [{"family": "INTRADAY_BREAKOUT", "side": "CE", "trades": 120, "expectancy_rs": 45.5,
                 "certification": "NOT_CERTIFIED"}]
    records = {("INTRADAY_BREAKOUT", "BUY", "OPTION"): {"n": 4, "mean_net_rupees": 310.0}}
    from ideas.ideas.type_lifecycle import rule as proof_rule
    rule = proof_rule()   # the loaded T-2688 rule (card_readiness.settings), never a copy
    tw.attach_evidence(picks, families, records, rule)
    ev = picks[0]["types"][0]["evidence"]
    assert ev["stage"] == "PAPER TESTING"
    assert ev["stage_text"].startswith(f"Paper testing: 4 of {rule['type_proof_min_ideas']} ideas")
    assert ev["backtest"]["trades"] == 120 and ev["backtest_text"] == "Backtest: 120 modelled trades, ₹45.5 per trade after costs, not certified"
    assert ev["paper_text"] == "Paper: 4 ideas, ₹310 avg"
    tw.attach_evidence(picks, None, None, rule)
    ev = picks[0]["types"][0]["evidence"]
    assert ev["stage"] is None and ev["backtest_text"] == "Backtest: could not be read"
    assert ev["paper_text"] == "Paper: could not be read"


def _body(n=2):
    return {"target_session": TARGET.isoformat(), "built_from": SESSION.isoformat(), "built_at": "2026-11-04T16:20:00+05:30",
            "picks": [{"symbol": f"S{i}", "daily_key": f"S{i}", "reasons": ["r"],
                       "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 10.0,
                                  "words": "option buy (CE) on a break above 10.00"}]} for i in range(n)]}


def test_owner_7_nov_the_heading_names_the_session_and_the_close_it_comes_from():
    body = {**_body(12), "target_session": "2026-11-08", "built_from": "2026-11-06"}
    out = twr.view({"body": body, "fired": None}, None, None, datetime(2026, 11, 7, 7, 40, tzinfo=IST))
    assert out["heading"] == "For Sun 8 Nov, from Fri 6 Nov's close: 12 picks"
    no_close = {k: v for k, v in body.items() if k != "built_from"}
    assert twr.view({"body": {**no_close, "picks": no_close["picks"][:1]}, "fired": None}, None, None,
                    datetime(2026, 11, 7, 7, 40, tzinfo=IST))["heading"] == "For Sun 8 Nov: 1 pick"


def test_schedule_window_shown_before_the_open_only_with_the_gift_gap_of_its_session():
    row = {"body": _body(12), "fired": None}
    gift = {"status": "OK", "target_session": "2026-11-05", "implied_gap_pct": 0.42, "line": "GIFT NIFTY: +0.42%"}
    evening = twr.view(row, None, None, datetime(2026, 11, 4, 18, 0, tzinfo=IST))
    assert evening["state"] == "UPCOMING" and evening["desk_visible"]
    assert evening["text"] == "Tomorrow's watchlist: 12 picks" and evening["label"] == "RESEARCH"
    morning = twr.view(row, None, gift, datetime(2026, 11, 5, 9, 14, tzinfo=IST))
    assert morning["desk_visible"] and morning["text"] == "Tomorrow's watchlist: 12 picks for today"
    assert morning["gap"]["implied_gap_pct"] == 0.42 and "higher open" in morning["picks"][0]["gap_note"]
    # live 9 Dec 2026: a gap of +0.02% (0.0% on screen) said "higher open (+0.0%)"; it points neither way
    flat = twr.view(row, None, {**gift, "implied_gap_pct": 0.021}, datetime(2026, 11, 5, 9, 14, tzinfo=IST))
    assert all("gap_note" not in p for p in flat["picks"])
    other = twr.view(row, None, {**gift, "target_session": "2026-11-06"}, datetime(2026, 11, 5, 9, 0, tzinfo=IST))
    assert other["gap"] is None
    opened = twr.view(row, None, gift, datetime(2026, 11, 5, 9, 15, tzinfo=IST))
    assert opened["state"] == "PAST" and not opened["desk_visible"]
    assert opened["title"] == "Today's watchlist (picked at the last close)"
    assert twr.view(None, None, None, datetime(2026, 11, 4, 18, 0, tzinfo=IST))["state"] == "NONE"
    assert twr.view_of({"error": "OperationalError"}, None, datetime(2026, 11, 4, 18, 0, tzinfo=IST))["state"] == "UNAVAILABLE"


def _stores(tmp_path, with_session=True):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    nifty = NIFTY if with_session else NIFTY[:-1]
    for key, bars in (("MOVER", MOVER), ("QUIET", QUIET), ("NIFTY_50", nifty)):
        store.upsert_daily_bars(key, bars)
    return store, PaperLedger(ledger_path(tmp_path / "orchestrator.sqlite3"))


def _inputs(at):
    return {"now": at, "cfg": CFG, "params": PARAMS, "fno": {"MOVER", "QUIET"}, "events": ({}, None),
            "evidence_inputs": (None, None, None)}


def test_no_list_for_the_next_session_is_built_from_the_latest_close_and_an_existing_one_is_kept(tmp_path):
    store, ledger = _stores(tmp_path)
    first = datetime(2026, 11, 5, 6, 40, tzinfo=IST)
    state, body = tw.ensure(store, ledger, SESSION, **_inputs(first))
    assert state == "BUILT" and body["target_session"] == "2026-11-05" and body["built_from"] == "2026-11-04"
    assert [p["symbol"] for p in body["picks"]] == ["MOVER"]
    assert body["picks"][0]["types"][0]["evidence"]["stage_text"].startswith("Stage unknown")
    again, kept = tw.ensure(store, ledger, SESSION, **_inputs(datetime(2026, 11, 5, 7, 0, tzinfo=IST)))
    assert again == "KEPT" and kept["built_at"] == body["built_at"]
    forced, rebuilt = tw.ensure(store, ledger, SESSION, force=True, **_inputs(datetime(2026, 11, 5, 7, 5, tzinfo=IST)))
    assert forced == "BUILT" and rebuilt["built_at"] != body["built_at"]
    rows = twr.read_rows(tmp_path / "orchestrator.sqlite3")   # the premarket plan's read of the same ledger file
    assert rows["row"]["body"]["built_at"] == rebuilt["built_at"] and rows["previous"] is None


def test_the_one_off_build_uses_the_newest_stored_close_and_is_idempotent(tmp_path, monkeypatch, capsys):
    """The command the lead runs right after a deploy (docs/COMMANDS.md): no --session = the newest stored close."""
    monkeypatch.setattr(tw.clk, "now", lambda *a, **k: datetime(2026, 11, 5, 6, 45, tzinfo=IST))
    monkeypatch.setattr(tw, "fno_names", lambda: {"MOVER", "QUIET"})
    monkeypatch.setattr(tw, "type_evidence_inputs", lambda db: (None, None, None))
    monkeypatch.setattr(tw, "next_events", lambda target, now: ({}, None))
    _stores(tmp_path)
    db = str(tmp_path / "orchestrator.sqlite3")
    assert tw.main(["build", "--db", db]) == 0
    assert "tomorrow's watchlist 2026-11-05 from 2026-11-04 closes: 1 picks (built)" in capsys.readouterr().out
    assert tw.main(["build", "--db", db]) == 0
    assert "(kept, already built)" in capsys.readouterr().out
    assert tw.main(["night", "--session", "2026-11-05", "--db", db]) == 1   # 5 Nov closes not stored yet: retried


def test_no_list_while_the_session_closes_are_not_stored(tmp_path):
    store, ledger = _stores(tmp_path, with_session=False)
    assert tw.ensure(store, ledger, SESSION, **_inputs(datetime(2026, 11, 4, 16, 5, tzinfo=IST))) == ("NO_CLOSES", None)
    assert tw.read(ledger) is None


def test_next_session_records_which_picks_fired_and_how_they_ended():
    body = _body(3)
    ideas = [{"idea_id": "a", "symbol": "S0", "family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION"},
             {"idea_id": "b", "symbol": "S1", "family": "PULLBACK", "side": "BUY", "kind": "EQUITY"},
             {"idea_id": "c", "symbol": "OTHER", "family": "BREAKOUT", "side": "BUY", "kind": "EQUITY"}]
    records = [{"idea_id": "a", "kind": "OPTION", "state": "TARGET_HIT", "net_rupees_1_lot": 900.0},
               {"idea_id": "b", "kind": "EQUITY", "state": "STOP_HIT", "net_rupees_1_lot": -400.0}]
    out = tw.fired(body, ideas, records)
    assert (out["count"], out["fired"], out["matched"], out["won"], out["lost"]) == (3, 2, 1, 1, 1)
    assert out["text"] == "2 of 3 picks became ideas; 1 ended in profit, 1 in a loss (₹500 per lot, paper)"
    s0 = out["picks"][0]
    assert s0["fired"] and s0["ideas"][0]["matched"] and s0["ideas"][0]["state"] == "TARGET_HIT"
    assert out["picks"][2] == {"symbol": "S2", "fired": False, "ideas": []}


def test_the_fired_record_is_stored_and_shown_as_the_last_watchlist(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.sqlite3")
    tw.write(ledger, _body(2))
    tw.save_fired(ledger, TARGET.isoformat(), tw.fired(_body(2), [], []), "2026-11-05T16:30:00+05:30")
    row = tw.read(ledger, TARGET.isoformat())
    assert row["fired"]["text"] == "0 of 2 picks became ideas"
    shown = twr.view(row, row, None, datetime(2026, 11, 5, 17, 0, tzinfo=IST))
    assert shown["previous"]["text"] == "Thu 5 Nov list: 0 of 2 shares became ideas."


def test_the_settings_file_loads():
    cfg = tw.load_settings()
    assert cfg.top_n >= 1 and set(cfg.scores) == {"near_level", "narrow_range", "setup", "high52", "results", "expiry"}


@pytest.mark.parametrize("bad", ["top_n: 0", "narrow_range_sessions: 1"])
def test_a_bad_settings_file_is_a_config_error(tmp_path, bad):
    text = tw.CONFIG_FILE.read_text(encoding="utf-8")
    key = bad.split(":")[0]
    lines = [f"  {bad}" if line.strip().startswith(f"{key}:") else line for line in text.splitlines()]
    path = tmp_path / "w.yaml"
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError):
        tw.load_settings(path)
