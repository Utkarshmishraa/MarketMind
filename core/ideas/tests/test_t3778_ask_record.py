"""T-3778 (slice): a question about your own RECORD ("what is my win rate on index calls") is answered from the trades
service's record read (GET /api/trades/personal/record), owner only; the ideas service builds the card, ai words it and
checks every figure. A kind under the reporting minimum carries its own note and no rate. Old code: the question fell to
the market card of the symbol the panel carried (or NIFTY). SIMULATED data, fixed clock; no model, no Kite, no orders."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import ask_contract, ask_subject
from ideas import ask_evidence_router as router_mod
from ideas.tests.test_t3808_ask_subject import DAY, NOW, OWNER, Ban, Ideas

ALL = {"kind": "", "words": "All your closed trades", "trades": 41, "n": 41, "wins": 19, "losses": 22, "net_total": -4210.5,
       "avg_net": -102.7, "median_net": -80.0, "avg_hold_min": 42.0, "worst_loss": 3100.0, "last_exit_at": "2026-11-18T09:50:00+00:00",
       "as_of": "2026-11-19T10:00:00+00:00", "min_n": 30, "enough": True, "win_rate": 0.4634, "win_rate_interval": [0.32, 0.61],
       "avg_net_interval": [-300.0, 90.0], "parts": []}
CALLS = {"kind": "instrument=index,contract=call,direction=bought", "words": "Index calls bought", "trades": 12, "n": 12,
         "wins": 7, "losses": 5, "net_total": 1830.25, "avg_net": 152.5, "enough": False, "min_n": 30,
         "note": "Not enough trades yet to read a rate (12 of 30 trades).", "parts": []}


def record_body(accounts=1):
    block = {"account": {"id": "a", "letter": "A", "label": "Account A"}, "trades": 41, "as_of": "2026-11-19T10:00:00+00:00",
             "rows": [ALL, CALLS]}
    other = {"account": {"id": "b", "letter": "B", "label": "Account B"}, "trades": 3, "rows": [{**CALLS, "trades": 3}]}
    return {"as_of": "2026-11-19T10:00:00+00:00", "label": "Your own record: what your closed trades did, after charges.",
            "source": "PERSONAL", "min_n": 30, "accounts": [block, other][:accounts]}


def client(body=None, fail=False, calls=None):
    calls = calls if calls is not None else []

    async def trades_record_fn():
        calls.append("record")
        if fail:
            raise RuntimeError("the tracker did not answer")
        return body if body is not None else record_body()

    async def trades_view_fn():
        calls.append("view")
        return {"parts": {"open": {"state": "ok", "rows": []}}}

    async def context_fn(symbol):
        calls.append(f"context:{symbol}")
        return {"available": True, "spot": 1090.5}

    async def ask_fn(request):
        calls.append(("ask", request))
        return {"available": True, "sentences": ["SIMULATED"], "provider": {"label": "Local AI (sim)"}}

    async def nothing(*a):
        return {"families": {}} if not a else {"results": []}
    app = FastAPI()
    app.include_router(router_mod.build_router(
        Ideas(), Ban(), context_fn=context_fn, family_fn=lambda: nothing(), news_fn=lambda s: nothing(s), nifty_fn=lambda: nothing(),
        today_fn=lambda: DAY, now_fn=lambda: NOW, trades_view_fn=trades_view_fn, trades_record_fn=trades_record_fn, ask_fn=ask_fn,
        known_root_fn=lambda root: root in ("SBIN",)))
    return TestClient(app), calls


def test_the_words_of_a_question_about_your_record():
    for q in ("what is my win rate on index calls", "how have I done this month", "show my track record", "what's my hit rate",
              "how did I perform on puts", "my losses by kind"):
        assert ask_subject.asks_about_record(q), q
    for q in ("tell me about target and sl", "how is SBIN", "how is the market today", "what does my stop keep?"):
        assert not ask_subject.asks_about_record(q), q


def test_a_record_question_gets_the_trades_services_record_not_the_carried_symbols_market_card():
    c, calls = client()
    got = c.get("/api/ideas/ask/evidence", params={"question": "what is my win rate on index calls", "symbol": "SBIN"},
                headers=OWNER).json()
    assert got["subject"] == "record" and got["symbol"] is None and set(got["items"]) == {"record"}
    part = got["items"]["record"]
    assert part["available"] and part["source"] == ask_subject.RECORD_SOURCE and part["min_n"] == 30
    [account] = part["accounts"]
    assert "account" not in account and [r["words"] for r in account["rows"]] == ["All your closed trades", "Index calls bought"]
    assert account["rows"][0]["win_rate"] == 0.4634 and account["rows"][0]["enough"] is True
    calls_row = account["rows"][1]
    assert "win_rate" not in calls_row and calls_row["note"].startswith("Not enough trades yet")   # no rate under the minimum
    assert not {"parts", "win_rate_interval", "kind", "last_exit_at"} & set(account["rows"][0])     # the figures an answer needs
    assert calls == ["record"]                                                                       # no market read at all


def test_two_accounts_are_two_records_each_named():
    c, _ = client(body=record_body(accounts=2))
    part = c.get("/api/ideas/ask/evidence", params={"question": "my record"}, headers=OWNER).json()["items"]["record"]
    assert [a["account"] for a in part["accounts"]] == ["Account A", "Account B"]


def test_only_the_owner_has_a_record_to_ask_about():
    c, calls = client()
    got = c.get("/api/ideas/ask/evidence", params={"question": "what is my win rate"}).json()
    assert got["subject"] == "record" and got["items"]["record"]["available"] is False and got["items"]["record"]["private"]
    assert got["not_answered"] == ask_contract.PRIVATE_LINE and calls == []                            # nothing was read
    assert router_mod.needs_ai(got) is False


def test_a_record_that_cannot_be_read_is_said_once_and_the_ai_is_not_asked():
    c, calls = client(fail=True)
    got = c.get("/api/ideas/ask/evidence", params={"question": "what is my win rate"}, headers=OWNER).json()
    assert got["items"]["record"]["available"] is False and "Your record could not be read" in got["not_answered"]
    assert router_mod.needs_ai(got) is False
    answer = c.post("/api/ideas/ask", json={"question": "what is my win rate"}, headers=OWNER).json()
    assert answer["answer"]["clarify"] is True and not any(isinstance(x, tuple) for x in calls)       # no AI turn


def test_the_ai_gets_the_record_card_and_an_empty_record_is_said_not_made_up():
    c, calls = client()
    answer = c.post("/api/ideas/ask", json={"question": "what is my win rate on index calls"}, headers=OWNER).json()
    [asked] = [x[1] for x in calls if isinstance(x, tuple)]
    assert asked["facts"]["subject"] == "record" and asked["symbol"] is None and answer["answer"]["available"]
    c, _ = client(body={"as_of": "2026-11-19T10:00:00+00:00", "accounts": []})
    empty = c.get("/api/ideas/ask/evidence", params={"question": "my record"}, headers=OWNER).json()
    assert empty["items"]["record"]["available"] is False and "no record" in empty["not_answered"]
