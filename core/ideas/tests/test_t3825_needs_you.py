"""T-3825 / T-3828 (owner 17 Nov 2026, in session): "alert banner and act now are not matching ?" and the owner's
MIDCPNIFTY NOV 14375 CE, bought at 143.28 when its alert price was 134.80, whose card still said Ready again / Act now.

One rule for what needs the owner now (ideas/alerts/needs_you.py). Act now keeps every sent alert until its own exit
(owner 16 Nov 2026, T-3687, tests/test_t3687_sent_alert_stays_act.py unchanged), drawn in two parts: Take now (what
needs you now: the banner and the header's alert count read the same list from the compact /monitor view=alerts
answer) and Sent, still running. Fixed rows, no clock, no store. Each test fails on the code before T-3825:

1. a sent idea past the chase limit sat in Act now as one with the takeable ones, its line not saying it was missed;
2. an idea whose contract the owner already holds said "Ready again" as one to take;
3. the compact alerts answer carried no list of what needs you now (the shell guessed its own from alert events);
4. the KPI line said "Ready" (a status) beside an "Act now" group that counted more rows;
5. the rows were ordered by group and signal candle, not by their last change.
"""
from __future__ import annotations

from ideas import desk_view, desk_view_kpis
from ideas import desk_view_words
from ideas.alerts import needs_you
from ideas.ideas import read_views

CHASE = {"name": "premium_chase", "status": "FAIL", "value": 7.1, "limit": 5}


def _item(ev: str, idea: str, ts: str, *, action: str = "TAKE", life: dict | None = None, checks=None) -> dict:
    return {"event_id": ev, "category": "OPTION_IDEA", "desk_action": action, "symbol": ts[:10],
            "risk_gate": {"verdict": "PASS", "checks": checks or []},
            "payload": {"idea_id": idea, "event_type": "NEW_IDEA", "side": "BUY", "price": 134.8,
                        "detail": {"stop": 111.2, "targets": [158.4]},
                        "contract": {"tradingsymbol": ts, "display_name": "MIDCPNIFTY NOV 14375 CE"}},
            **({"lifecycle": life} if life else {})}


MISSED = _item("e-missed", "I-1", "MIDCPNIFTY26NOV14375CE", action="WATCH", checks=[CHASE],
               life={"state": "NO_LONGER_TAKEABLE", "sent_at": "2026-11-17T10:15:30+05:30",
                     "words": "Was ready at 10:15. No longer takeable since 10:18: Premium already ran: alert price "
                              "134.80, now 144.35 (+7.1%); chase limit 5%"})
READY = _item("e-ready", "I-2", "BSE26NOV4000CE", life={"state": "READY", "episode": 1, "words": "Ready, verified"})
HELD = _item("e-held", "I-3", "MIDCPNIFTY26NOV14375CE", checks=[CHASE],
             life={"state": "READY", "episode": 2, "words": "Ready again, verified at 10:21"})
OWN = {"position_id": "p1", "tradingsymbol": "MIDCPNIFTY26NOV14375CE", "avg_price": 143.28,
       "link": {"idea_id": "I-0"}}   # live 17 Nov: linked to the first episode's idea, not this card's


def _result(*items, active=None) -> dict:
    return {"as_of": "2026-11-17T10:26:00+05:30", "queue": {"items": list(items)}, "alerts": [],
            "active": active or [], "alert_stats": {"total": 137}}


def test_a_sent_idea_past_the_chase_limit_keeps_its_act_place_as_running_and_says_it_was_missed():
    status, band, why, ready, part = desk_view.idea_state(MISSED, "items")
    assert (band, status) == (desk_view_words.ACT, "No longer takeable"), "T-3687: a sent alert stays in Act until its exit"
    assert part == needs_you.RUNNING and not ready, "old code: one Act now group with the takeable ideas"
    assert why == "Missed: price ran 7.1% past the alert price 134.80 (chase limit 5%)"


def test_an_idea_you_already_hold_says_so_as_a_fact_and_runs_without_a_new_entry():
    held = needs_you.held_positions([OWN])
    status, band, why, _, part = desk_view.idea_state(HELD, "items", held)
    assert (status, band, part) == ("You hold this", desk_view_words.ACT, needs_you.RUNNING), "old code: 'Ready again' to take"
    assert why == "You hold this: bought at 143.28, 6.3% above the alert price (chase limit 5%)"


def test_a_watch_or_paper_row_on_a_held_contract_stays_out_of_act_now_with_the_held_line():
    """Owner 16 Nov: a paper row is never in Act now; owner 9 Nov: a held idea lives on Trades. Only a row already in
    Act now (a sent alert) becomes 'You hold this'; any other keeps its band and status, the fact as its line."""
    held = needs_you.held_positions([OWN])
    watch = _item("e-watch", "I-4", "MIDCPNIFTY26NOV14375CE", action="WATCH")
    paper = {**_item("e-paper", "I-5", "MIDCPNIFTY26NOV14375CE", life={"state": "READY", "episode": 1, "words": "x"}),
             "paper_only": {"reason": "measured on paper"}}
    for row, word in ((watch, "Watch"), (paper, "Paper")):
        status, band, why, _, part = desk_view.idea_state(row, "items", held)
        assert (status, band, part) == (word, desk_view_words.WATCH, None), row["event_id"]
        assert why.startswith("You hold this: bought at 143.28")


def test_held_words_below_or_without_prices():
    assert needs_you.held_words(100, 98, 5) == "You hold this: bought at 98.00, 2.0% below the alert price"
    assert needs_you.held_words(None, 98) == "You hold this: bought at 98.00"


def test_what_needs_you_now_is_the_take_now_part_item_for_item():
    result = _result(MISSED, READY, HELD, active=[OWN])
    body = desk_view.build(result)
    act = [(r["key"], r["part"]) for r in body["rows"] if r["band"] == desk_view_words.ACT]
    # T-4054 (owner 17 Nov 2026: one contract = one card): MISSED and HELD are two ideas on MIDCPNIFTY NOV 14375 CE: one
    # running card speaks for the contract (the earlier sent one), never two
    assert act == [("idea:e-ready", "take"), ("idea:e-missed", "running")]
    listed = needs_you.needs_you(result)
    assert [i["key"] for i in listed["items"]] == ["idea:e-ready"] and listed["count"] == 1
    shaped = read_views.alerts_view(result)
    assert shaped["needs_you"]["count"] == 1, "old code: the compact alerts answer had no Act now list"
    assert shaped["needs_you"]["items"][0]["idea_id"] == "I-2"


def _live(ev: str, ts: str, name: str, candle: str, state: str, since: str, *, take: bool = True, chase: bool = False,
          index: bool = False) -> dict:
    """One of the eight Act now rows read live at 10:34 on 17 Nov (lead), with its candle time and its last state change."""
    item = _item(ev, f"I-{ev}", ts, action="TAKE" if take else "WATCH", checks=[CHASE] if chase else [],
                 life={"state": state, "since": f"2026-11-17T{since}:00+05:30", "sent_at": "2026-11-17T09:21:00+05:30",
                       "episode": 2 if state == "READY" and ev == "midcp" else 1,
                       "words": f"Was ready at 09:21. No longer takeable since {since}: Premium already ran" if not take
                       else "Ready, verified"})
    item["event_at"] = f"2026-11-17T{candle}:00+05:30"
    item["category"] = "OPTION_IDEA"
    item["payload"]["contract"]["display_name"] = name
    item["payload"]["symbol"] = name.split()[0]
    return item


EIGHT = [   # the served order at 10:34 (old code): candle time first, a 09:20 card that can no longer be taken second
    _live("midcp", "MIDCPNIFTY26NOV14375CE", "MIDCPNIFTY NOV 14375 CE", "10:15", "READY", "10:21", index=True),
    _live("sensex", "SENSEX26NOV82400CE", "SENSEX NOV 82400 CE", "09:20", "NO_LONGER_TAKEABLE", "10:17", take=False, chase=True),
    _live("niftydec", "NIFTY26D0825400CE", "NIFTY 8th w DEC 25400 CE", "10:00", "READY", "10:32"),
    _live("bse", "BSE26NOV4000CE", "BSE NOV 4000 CE", "10:15", "READY", "10:17"),
    _live("prestige", "PRESTIGE26NOV1700CE", "PRESTIGE NOV 1700 CE", "10:15", "NO_LONGER_TAKEABLE", "10:30"),
    _live("mm", "M&M26NOV3400CE", "M&M NOV 3400 CE", "10:15", "NO_LONGER_TAKEABLE", "10:19", take=False, chase=True),
    _live("indigo", "INDIGO26NOV5650CE", "INDIGO NOV 5650 CE", "10:15", "NO_LONGER_TAKEABLE", "10:25", take=False, chase=True),
    _live("cdsl", "CDSL26NOV1460CE", "CDSL NOV 1460 CE", "10:15", "NO_LONGER_TAKEABLE", "10:28", take=False, chase=True),
]


def test_owner_17nov_the_card_that_changed_last_is_on_top_in_every_group():
    body = desk_view.build(_result(*EIGHT))
    by_band = {b: [r for r in body["rows"] if r["band"] == b and r["key"].startswith("idea:")] for b in ("act", "watch")}
    act = [(r["key"][5:], r["part"], r.get("changed")) for r in by_band["act"]]
    assert act == [("niftydec", "take", "since 10:32"), ("midcp", "take", "since 10:21"), ("bse", "take", "since 10:17"),
                   ("prestige", "running", "at 10:30"), ("cdsl", "running", "at 10:28"), ("indigo", "running", "at 10:25"),
                   ("mm", "running", "at 10:19"), ("sensex", "running", "at 10:17")], \
        "old code: MIDCPNIFTY (10:15 candle) first and the 09:20 SENSEX card that could no longer be taken second"
    assert not by_band["watch"], "T-3687: every sent alert keeps its Act place until its exit"


def test_under_every_filter_the_newest_card_is_first():
    """The page filters the served rows and keeps their order (web components/desk/kinds.js kindSections, onlyMine): so
    under every kind, side and underlying the newest change of each group is first."""
    rows = desk_view.build(_result(*EIGHT))["rows"]
    keys = {("kind", r.get("idea_kind")) for r in rows} | {("side", r.get("side")) for r in rows} \
        | {("under", r.get("underlying")) for r in rows} | {("all", None)}
    for field, value in keys:
        for part in ("take", "running"):
            shown = [r for r in rows if r.get("part") == part and r["key"].startswith("idea:")
                     and (field == "all" or r.get({"kind": "idea_kind", "side": "side", "under": "underlying"}[field]) == value)]
            times = [desk_view_words._parse(r["changed_at"]) for r in shown]
            assert times == sorted(times, reverse=True), (field, value, part, [r["key"] for r in shown])


def test_kpis_say_what_they_count_and_add_up_with_the_groups():
    result = _result(MISSED, READY, HELD, active=[OWN])
    rows = desk_view.build(result)["rows"]
    kpis = {k["key"]: (k["label"], k["value"]) for k in desk_view_kpis.kpis(result, rows)}
    in_band = lambda name: str(sum(1 for r in rows if r["band"] == name))   # noqa: E731
    assert kpis == {"take": ("Take now", "1"), "running": ("Running", "1"), "watch": ("Watch", in_band("watch")),
                    "info": ("Info", in_band("info")), "alerts": ("Alerts and updates recorded today", "137")}   # no split served: the one total
    assert all(k["title"] for k in desk_view_kpis.kpis(result, rows))


def test_reopened_19nov_the_top_line_counts_the_groups_below_it_row_for_row():
    """Live 19 Nov 2026: 'Not ready 0' above 'Watch 45' and 'Info 39' (Not ready counted only the idea cards of those
    groups), and 'Alerts sent today 35' beside an alerts panel of 11 and a delivery record of 22. Old code: no Watch or
    Info figure, a 'Not ready' that matched neither group, and a day's count named as alerts sent."""
    level = {"key": "level:NIFTY", "band": "watch", "group": "index_level", "kind": "level"}
    setup = {"key": "lane:1", "band": "info", "group": "stock_option", "kind": "setup"}
    rows = [level, dict(level, key="level:BANKNIFTY"), setup, dict(setup, key="lane:2"), dict(setup, key="lane:3")]
    kpis = {k["key"]: k for k in desk_view_kpis.kpis({"alert_stats": {"total": 35}}, rows)}
    assert "not_ready" not in kpis
    assert (kpis["watch"]["label"], kpis["watch"]["value"]) == ("Watch", "2")
    assert (kpis["info"]["label"], kpis["info"]["value"]) == ("Info", "3")
    assert kpis["alerts"]["label"] == "Alerts and updates recorded today" and kpis["alerts"]["value"] == "35"
    assert "alerts panel" in kpis["alerts"]["title"] and "delivery record" in kpis["alerts"]["title"]


def test_t4186_the_days_notices_of_setups_not_offered_are_their_own_figure():
    """Live 19 Nov 2026: 'Alerts sent today 213' equalled the System page's 'Not alerted 213', because the day's record is
    mostly the notices of setups the options lane did not offer. Old code: one figure of 213 for both."""
    kpis = {k["key"]: k for k in desk_view_kpis.kpis({"alert_stats": {"total": 213, "not_offered": 189}}, [])}
    assert (kpis["alerts"]["label"], kpis["alerts"]["value"]) == ("Alerts and updates recorded today", "24")
    assert (kpis["not_offered"]["label"], kpis["not_offered"]["value"]) == ("Not offered today", "189")
    assert "counted apart" in kpis["alerts"]["title"]
    # a build that carries no split keeps the one total, never a guess
    only = {k["key"]: k for k in desk_view_kpis.kpis({"alert_stats": {"total": 213}}, [])}
    assert only["alerts"]["value"] == "213" and "not_offered" not in only
    assert {k["key"]: k["value"] for k in desk_view_kpis.kpis({}, [])}["alerts"] == "could not be read"


def test_t4185_a_silent_news_source_notice_is_never_take_now():
    """Live 19 Nov 2026: Ideas said 'Take now 5', the bell 4: the fifth was 'News source silent', a notice T-3738 made silent
    and not act now. Old code: any unseen ACTION-tier alert was Take now."""
    notice = {"alert_id": "A-NS", "kind": "NEWS_SOURCE_SILENT", "severity": "action", "event_type": "NEWS_SOURCE_SILENT",
              "title": "SEBI updates: no good read yet", "fired_at": "2026-11-17T10:00:00+05:30"}
    stop = {"alert_id": "A-STOP", "kind": "QUOTE_STALE", "severity": "critical", "event_type": "QUOTE_STALE",
            "title": "Prices stale", "fired_at": "2026-11-17T10:05:00+05:30"}
    rows = {r["key"]: r for r in desk_view.build({**_result(), "alerts": [notice, stop]})["rows"]}
    assert "alert:A-NS" not in rows   # T-4259: a system alert is the alert strip's, no Ideas row at all (was an info row)
    assert rows["alert:A-STOP"]["band"] == "act" and rows["alert:A-STOP"]["part"] == "take"
    listed = needs_you.needs_you({**_result(), "alerts": [notice, stop]})
    assert [i["alert_id"] for i in listed["items"]] == ["A-STOP"] and listed["count"] == 1
