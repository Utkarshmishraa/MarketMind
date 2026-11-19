"""T-3852 (found 17 Nov 2026 in session, GET /api/ideas/view/system/readiness): the optional row of the main account
read 'Second Kite account (Account B (main))', its logged-out words said 'every read runs on the main account' (B IS the
main account) and Account A had no row at all, so A's logout never showed. Cause: the rows were chosen by 'not primary'
(which session file an account has), not by its role. Now one row per account by label and role, the main book first,
each with its own verified login. Fails on the old code: no row for Account A, 'Second' in the titles.
Fixture bodies of the broker's accounts read; no network, no Kite."""
from __future__ import annotations

from ideas.system_view import readiness

A = {"account": "primary", "label": "Account A", "primary": True, "role": "tracked", "setUp": True, "hasApiKey": True,
     "connected": True, "tokenExpired": False, "tokenUnverified": False}
B = {"account": "second", "label": "Account B (main)", "primary": False, "role": "book", "setUp": True,
     "hasApiKey": True, "connected": True, "tokenExpired": False, "tokenUnverified": False}
OUT = {"connected": False, "tokenExpired": True}


def rows(*accounts) -> dict:
    found = readiness.optional_sources({"ai": {"health": "OK"}}, {"accounts": list(accounts), "multiple": True}, None)
    return {r["id"]: r for r in found if r["id"] != "ai"}


def test_readiness_accounts_a_out_b_in_is_a_watch_row_for_account_a():
    got = rows({**A, **OUT}, B)
    assert list(got) == ["account_second", "account_primary"]              # the main book first
    a, b = got["account_primary"], got["account_second"]
    assert a["level"] == "watch" and a["glance"] == "Not logged in"
    assert a["title"] == "Kite Account A (tracked)"
    assert a["words"].startswith("Account A not logged in") and a["words"].endswith("every read runs on Account B (main)")
    assert b["level"] == "info" and b["title"] == "Kite Account B (main)"
    assert b["words"] == "Account B (main) logged in (the main book)"
    assert not any("second" in f"{r['title']} {r['words']}".lower() for r in got.values())


def test_readiness_accounts_the_main_book_out_names_the_account_reads_run_on():
    got = rows(A, {**B, **OUT})
    b = got["account_second"]
    assert b["level"] == "watch" and b["title"] == "Kite Account B (main)"
    assert b["words"].endswith("every read runs on Account A")            # old words: 'runs on the main account' (B itself)
    assert got["account_primary"]["level"] == "info"
    both = rows({**A, **OUT}, {**B, "connected": False, "tokenUnverified": True})
    assert both["account_second"]["glance"] == "Not verified"
    assert both["account_second"]["words"].startswith("Account B (main) login could not be verified")
    assert all(r["words"].endswith("no Kite account is logged in") for r in both.values())


def test_readiness_accounts_one_account_or_no_answer_is_one_plain_row():
    one = readiness.kite_account_rows({"accounts": [A]}, None)
    assert [(r["id"], r["level"], r["glance"]) for r in one] == [("kite_accounts", "info", "One account")]
    unread = readiness.kite_account_rows(None, "HTTP 503")
    assert unread[0]["level"] == "watch" and "HTTP 503" in unread[0]["words"]
    assert not any("second" in f"{r['title']} {r['words']}".lower() for r in one + unread)
