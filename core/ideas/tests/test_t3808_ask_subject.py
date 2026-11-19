"""T-3808 Ask answers the question asked. Live 17 Nov: "tell me about target and sl" (the panel's About box still held
SBIN from an earlier page) was answered with an SBIN market card (price, 'no option levels', ban list, ETF news) and
nothing about the owner's two open trades. Old code: the card was always the subject symbol's (or NIFTY's) market
facts; no open position or live idea was read, and no clarifying question existed. SIMULATED data, fixed clock; no
model, no Kite, no orders."""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import ask_contract, ask_subject
from ideas import ask_evidence_router as router_mod
from ideas.clock import IST

DAY = "2026-11-17"
NOW = datetime(2026, 11, 17, 10, 5, tzinfo=IST)
OWNER = {ask_contract.OWNER_READ_HEADER: "1"}
NIFTY_ROW = {"id": "p1", "name": "NIFTY 17th w NOV 25200 CE", "symbol": "NIFTY26N1725200CE", "underlying": "NIFTY",
             "side": "BUY", "qty": 75, "lots": 1, "entry": 100.81,
             "now": {"price": 150.2, "at": "2026-11-17T04:12:00+00:00", "word": "live", "help": "Kite stream"},
             "stop": 125.25, "target": 168.6, "word": "hold",
             "risk": {"state": "keeps", "value": -1620.0, "text": "Stop keeps ₹1,620", "r_now": 1.8},
             "keep": None, "opened_at": "2026-11-17T03:50:00+00:00",
             "file": {"targets": [{"n": 1, "price": 145.3, "hit_at": "2026-11-17T04:01:00+00:00"},
                                  {"n": 2, "price": 168.6, "hit_at": None}, {"n": 3, "price": 191.9, "hit_at": None}],
                      "events": [{"type": "OPENED"}]}}
PAGE_ROW = {"id": "p2", "name": "PAGEIND NOV 32000 CE", "symbol": "PAGEIND26NOV32000CE", "underlying": "PAGEIND",
            "side": "BUY", "qty": 15, "lots": 1, "entry": 302.4,
            "now": {"price": 185.0, "at": "2026-11-17T04:11:30+00:00", "word": "live"},
            "stop": 189.6, "target": 588.15, "word": "stop hit",
            "risk": {"state": "at_risk", "value": 1773.0, "text": "₹1,773 to stop", "r_now": -1.0},
            "file": {"targets": [{"n": 1, "price": 588.15, "hit_at": None}]}}
EXPIRED_ROW = {"name": "SENSEX OLD", "symbol": "SENSEXOLD", "expired": {"text": "settled"}}
IDEA = {"idea_id": "sim-1", "symbol": "TATASTEEL", "status": "ACTIVE", "side": "BUY", "entry": 4.1, "stop": 3.2,
        "targets": [5.0, 5.8], "updated_at": "2026-11-17T09:40:00+05:30", "family": "SIMFAM",
        "contract": {"tradingsymbol": "TATASTEEL26NOV160CE", "display_name": "TATASTEEL NOV 160 CE", "option_type": "CE"}}
ENDED = {"idea_id": "sim-2", "symbol": "INFY", "status": "STOPPED", "entry": 1.0, "stop": 0.5, "targets": [2.0]}


def view(*rows, state="ok"):
    return {"rev": "1-1", "built_at": "2026-11-17T04:12:05+00:00",
            "parts": {"open": {"state": state, "rows": list(rows), "reason": "the tracker did not answer"}}}


class Ideas:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def ideas(self, status=None, limit=200, session=None, events="full"):
        return list(self.rows)

    def idea(self, idea_id, events="full"):
        return {}


class Ban:
    def load_for(self, day):
        return {"as_of_date": DAY, "names": ["SAIL"], "count": 1}


def client(rows=(NIFTY_ROW, PAGE_ROW), ideas=(), calls=None, view_state="ok"):
    calls = calls if calls is not None else []

    async def trades_view_fn():
        calls.append("view")
        return view(*rows, state=view_state)

    async def context_fn(symbol):
        calls.append(f"context:{symbol}")
        return {"available": True, "spot": 1090.5, "as_of": "2026-11-17T04:10:00+00:00", "source": "KITE"}

    async def family_fn():
        return {"families": {}}

    async def news_fn(symbol):
        calls.append(f"news:{symbol}")
        return {"results": []}

    async def nifty_fn():
        return None

    async def ask_fn(request):
        calls.append(("ask", request))
        return {"available": True, "sentences": ["SIMULATED"], "provider": {"label": "Local AI (sim)"}}

    async def ask_stream_fn(request):
        calls.append(("stream", request))
        yield {"type": "done", "available": True}
    app = FastAPI()
    app.include_router(router_mod.build_router(
        Ideas(ideas), Ban(), context_fn=context_fn, family_fn=family_fn, news_fn=news_fn, nifty_fn=nifty_fn,
        today_fn=lambda: DAY, now_fn=lambda: NOW, trades_view_fn=trades_view_fn, ask_fn=ask_fn,
        ask_stream_fn=ask_stream_fn, known_root_fn=lambda root: root in ("SBIN", "PAGEIND", "TATASTEEL", "IDEA")))
    return TestClient(app), calls


def card(c, question, symbol=None, headers=OWNER):
    params = {"question": question, **({"symbol": symbol} if symbol else {})}
    return c.get("/api/ideas/ask/evidence", params=params, headers=headers).json()


# ---- the subject the question gives ------------------------------------------------------------------------------

def test_sl_is_stop_loss_and_small_words_are_words_never_symbols():
    known = lambda root: root in ("SBIN", "IDEA")
    assert ask_subject.named_symbol("tell me about target and sl", known) is None
    assert ask_subject.named_symbol("what is my idea's SL?", known) is None
    assert ask_subject.named_symbol("sl of nifty", known) == "NIFTY"
    assert ask_subject.named_symbol("tell me about SBIN", known) == "SBIN"
    assert ask_subject.named_symbol("how is sbin", known) == "SBIN"
    assert ask_subject.named_symbol("how is IDEA today", known) == "IDEA"
    assert ask_subject.asks_about_own("tell me about target and sl")
    assert ask_subject.asks_about_own("what does my stop keep?") and ask_subject.asks_about_own("at 1.5R now?")
    assert not ask_subject.asks_about_own("tell me about SBIN")
    assert not ask_subject.asks_about_own("how is the market today")


def test_target_and_sl_lists_each_open_position_as_the_trades_page_says_it_not_the_carried_symbol():
    c, calls = client()
    got = card(c, "tell me about target and sl", symbol="SBIN")   # the About box still held SBIN
    assert got["subject"] == "own" and got["symbol"] is None and got["ai"] is False
    assert set(got["items"]) == {"positions"}             # no price, levels, trend, idea, backtest, ban or news rows
    rows = got["items"]["positions"]["rows"]
    assert [r["symbol"] for r in rows] == ["NIFTY26N1725200CE", "PAGEIND26NOV32000CE"]
    nifty = rows[0]
    assert (nifty["entry"], nifty["stop"], nifty["target"], nifty["word"]) == (100.81, 125.25, 168.6, "hold")
    assert nifty["now"] == NIFTY_ROW["now"] and nifty["risk"]["text"] == "Stop keeps ₹1,620"
    assert [t["price"] for t in nifty["targets"]] == [145.3, 168.6, 191.9] and nifty["targets"][0]["hit_at"]
    assert "id" not in nifty and "file" not in nifty      # the served fields an answer needs, as served
    assert rows[1]["word"] == "stop hit" and rows[1]["risk"]["text"] == "₹1,773 to stop"
    assert got["items"]["positions"]["source"] == ask_subject.POSITION_SOURCE
    assert got["items"]["positions"]["as_of"] == "2026-11-17T04:12:05+00:00"
    assert "clarify" not in got and "not_answered" not in got
    assert not any(str(x).startswith(("context:", "news:")) for x in calls)   # no SBIN market read at all


def test_the_ai_gets_the_positions_card_and_the_stream_sends_it_first():
    c, calls = client()
    r = c.post("/api/ideas/ask/stream", json={"question": "tell me about target and sl", "symbol": "SBIN"}, headers=OWNER)
    events = [json.loads(line[5:]) for line in r.text.split("\n\n") if line.startswith("data:")]
    assert events[0]["type"] == "facts" and events[0]["facts"]["subject"] == "own"
    sent = next(x[1] for x in calls if isinstance(x, tuple) and x[0] == "stream")
    assert sent["symbol"] is None and set(sent["facts"]["items"]) == {"positions"}


def test_no_open_trade_and_one_live_idea_lists_the_idea_with_its_levels():
    c, _ = client(rows=(), ideas=(IDEA, ENDED))
    got = card(c, "tell me about target and sl")
    assert set(got["items"]) == {"live_ideas"}
    idea = got["items"]["live_ideas"]["rows"]
    assert len(idea) == 1 and idea[0]["name"] == "TATASTEEL NOV 160 CE"
    assert (idea[0]["entry"], idea[0]["stop"], idea[0]["targets"]) == (4.1, 3.2, [5.0, 5.8])


def test_nothing_open_gets_one_clarifying_question_and_no_ai_turn():
    c, calls = client(rows=(EXPIRED_ROW,), ideas=(ENDED,))
    got = card(c, "tell me about target and sl")
    assert got["clarify"] == {"question": ask_subject.CLARIFY_NONE, "choices": []} and got["items"] == {}
    out = c.post("/api/ideas/ask", json={"question": "tell me about target and sl"}, headers=OWNER).json()
    assert out["answer"]["clarify"] is True and out["answer"]["sentences"] == []
    r = c.post("/api/ideas/ask/stream", json={"question": "tell me about target and sl"}, headers=OWNER)
    events = [json.loads(line[5:]) for line in r.text.split("\n\n") if line.startswith("data:")]
    assert [e["type"] for e in events] == ["facts", "done"] and events[1]["clarify"] is True
    assert not any(isinstance(x, tuple) for x in calls)   # the AI was never asked


def test_a_question_naming_nothing_asks_which_one_with_the_open_positions_and_ideas_as_choices():
    c, _ = client(ideas=(IDEA,))
    got = card(c, "what about this one?")
    assert got["clarify"]["question"] == ask_subject.CLARIFY_PICK
    assert [x["symbol"] for x in got["clarify"]["choices"]] == ["NIFTY26N1725200CE", "PAGEIND26NOV32000CE",
                                                                 "TATASTEEL26NOV160CE"]
    assert card(c, "how is the market today?")["market_symbol"] == "NIFTY"   # the market's words keep the market read


def test_sl_of_nifty_answers_for_the_nifty_position_only():
    c, _ = client(ideas=(IDEA,))
    got = card(c, "sl of nifty")
    assert got["symbol"] == "NIFTY" and set(got["items"]) == {"positions"}
    assert [r["symbol"] for r in got["items"]["positions"]["rows"]] == ["NIFTY26N1725200CE"]


def test_sl_of_a_share_with_nothing_open_gives_its_facts_and_says_so_once():
    c, _ = client()
    got = card(c, "sl of sbin")
    assert got["symbol"] == "SBIN" and got["not_answered"] == "You have no open trade or live idea on SBIN."
    assert "positions" not in got["items"] and got["items"]["price"]["last"] == 1090.5


def test_tell_me_about_sbin_is_about_sbin_and_reads_no_positions():
    c, calls = client()
    got = card(c, "tell me about SBIN")
    assert got["symbol"] == "SBIN" and "subject" not in got and "positions" not in got["items"]
    assert "view" not in calls


def test_the_question_s_own_name_wins_over_the_carried_subject():
    c, _ = client()
    assert card(c, "how is PAGEIND doing?", symbol="SBIN")["symbol"] == "PAGEIND"


def test_unread_positions_are_said_once_and_anyone_but_the_owner_gets_no_position():
    c, _ = client(view_state="failed", ideas=(IDEA,))
    got = card(c, "my stop?")
    assert set(got["items"]) == {"live_ideas"}
    assert got["not_answered"] == "Your open positions could not be read (the tracker did not answer)."
    c2, calls2 = client(ideas=(IDEA,))
    other = card(c2, "tell me about target and sl", headers={})
    assert "view" not in calls2 and set(other["items"]) == {"live_ideas"}


def _on(row: dict, letter: str, label: str) -> dict:
    return {**row, "account": {"id": letter.lower(), "letter": letter, "label": label, "role": "book"}}


def test_t4188_every_kite_accounts_open_leg_is_listed_and_names_its_account():
    """Live 19 Nov 2026: 'target and sl' listed only Account B's open leg and left out Account A's, naming no account. Old
    code: the Trades view was read for the main book alone, and rows never carried an account."""
    served = [_on(NIFTY_ROW, "A", "Account A (tracked)"), _on(PAGE_ROW, "B", "Account B (main)")]
    rows, why = ask_subject.position_rows(view(*served))
    assert why is None and [r["account"] for r in rows] == ["Account A (tracked)", "Account B (main)"]
    # a one-account machine serves no account on its rows: none is invented
    assert "account" not in ask_subject.position_rows(view(NIFTY_ROW))[0][0]


def test_t4188_the_ask_reads_the_trades_view_of_every_account(monkeypatch):
    seen = {}

    class Reply:
        def raise_for_status(self):
            return None

        def json(self):
            return {"parts": {}}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, params=None):
            seen.update(url=url, params=params)
            return Reply()

    import ideas.loopback_url as loopback
    monkeypatch.setattr(loopback, "service_client", lambda *_a, **_k: Client())
    app = FastAPI()
    app.include_router(router_mod.build_router(Ideas(), Ban(), today_fn=lambda: DAY, now_fn=lambda: NOW,
                                               tracker_url="http://trades.test"))
    TestClient(app).get("/api/ideas/ask/evidence", params={"question": "tell me about target and sl"}, headers=OWNER)
    assert seen["url"].endswith("/api/trades/personal/view") and seen["params"] == {"account": "both"}   # old: no account asked


def test_t4188_a_contract_with_two_episodes_is_one_live_idea_its_newest():
    """Live 19 Nov 2026: 'MUTHOOTFIN Dec 2600 Put' twice with different entry and stop (two episodes of one contract)."""
    def episode(idea_id, entry, stop, at):
        return {**IDEA, "idea_id": idea_id, "entry": entry, "stop": stop, "updated_at": at}
    rows = ask_subject.idea_rows([episode("new", 94.15, 77.65, "2026-11-19T11:07:00+05:30"),
                                  episode("old", 89.35, 88.25, "2026-11-19T10:15:00+05:30")])
    assert [(r["idea_id"], r["entry"], r["stop"]) for r in rows] == [("new", 94.15, 77.65)]
