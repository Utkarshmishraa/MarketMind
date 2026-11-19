"""T-3552 (owner 14 Nov 2026): the forward event calendar of open strategies. Fixed clock (Mon 16 Nov 2026 10:00 IST),
mocked sources (tmp event store, instrument-master fixture, a fake ban-list store); no network.

Fails on the code before T-3552: there was no forward event feed (event_check.forward_feed, forward_events), the
forward view listed results, corporate actions and the ban thresholds as "not checked", its horizon was the strategy's
own last expiry, and market_events read no corporate actions."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import shared.session
from ideas.ideas import event_check
from market_events import sources as src
from market_events.dto import IST
from market_events.service import merge_events
from shared.contracts import forward_events as fe
from shared.contracts import forward_view

NOW = datetime(2026, 11, 16, 10, 0, tzinfo=IST)
MON = NOW.date()
FRESH = "2026-11-13T17:00:00+05:30"   # after the previous session's close (Fri 13 Nov 15:30 IST)
SBIN_CE = {"instrument_type": "OPTION", "option_right": "CE", "strike": 800.0, "expiry": "2026-11-24", "lot_size": 750,
           "underlying": "SBIN", "transaction_side": "SELL", "tradingsymbol": "SBIN26NOV800CE"}
NIFTY_PE = {"instrument_type": "OPTION", "option_right": "PE", "strike": 25000.0, "expiry": "2026-11-24", "lot_size": 75,
            "underlying": "NIFTY", "transaction_side": "BUY", "tradingsymbol": "NIFTY26N2425000PE"}
# The master fixture lists NIFTY's next expiry on WEDNESDAY 18 Nov (a weekday rule would say Tue 17 Nov).
MASTER = {"fetched_at": "2026-11-13T12:00:00+00:00", "rows": [
    {"tradingsymbol": "NIFTY26N1825000PE", "name": "NIFTY", "expiry": "2026-11-18", "strike": 25000.0, "lot_size": 75},
    {"tradingsymbol": "NIFTY26N2425000PE", "name": "NIFTY", "expiry": "2026-11-24", "strike": 25000.0, "lot_size": 75},
    {"tradingsymbol": "SBIN26NOV800CE", "name": "SBIN", "expiry": "2026-11-24", "strike": 800.0, "lot_size": 750},
]}


class FakeBanStore:
    def __init__(self, lists: dict[date, list[str]], levels: dict[str, dict]):
        self.lists, self.levels = lists, levels

    def load_for(self, as_of):
        names = self.lists.get(as_of)
        return None if names is None else {"names": names, "fetched_at": "2026-11-15T18:00:00+00:00",
                                           "source_url": "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"}

    def mwpl_level(self, symbol, today):
        return self.levels.get(symbol)


def _level(pct: float, *, no_fresh: bool = False) -> dict:
    return {"as_of_date": "2026-11-13", "mwpl": 1000.0, "futeq_oi": pct * 10, "no_fresh_positions": no_fresh}


def _store(tmp_path, **payloads) -> object:
    directory = tmp_path / "events"
    directory.mkdir(exist_ok=True)
    for name, events in payloads.items():
        (directory / f"{name}.json").write_text(json.dumps({"source": name, "status": "OK", "last_success_at": FRESH,
                                                            "events": events}), encoding="utf-8")
    return directory


def _calendar(tmp_path):
    path = tmp_path / "event_calendar.yaml"
    path.write_text("schema_version: 1\nevents:\n  - date: '2026-12-04'\n    kind: RBI_POLICY\n    label: RBI MPC policy "
                    "decision\n    symbols: []\n    source: https://www.rbi.org.in/x\n    retrieved: '2026-11-04'\n"
                    "  - date: '2027-02-05'\n    kind: RBI_POLICY\n    label: RBI MPC policy decision (Feb)\n"
                    "    symbols: []\n    source: https://www.rbi.org.in/x\n    retrieved: '2026-11-04'\n", encoding="utf-8")
    return path


def _feed(tmp_path, *, symbols=("SBIN", "NIFTY"), until=date(2026, 11, 24), ban_store=None, master=MASTER, **payloads):
    catalogue = tmp_path / "nfo.json"
    if master is not None:
        catalogue.write_text(json.dumps(master), encoding="utf-8")
    return event_check.forward_feed(symbols, until, now=NOW, ban_store=ban_store, tradingsymbols=["SBIN26NOV800CE"],
                                    events_dir=_store(tmp_path, **payloads), calendar_path=_calendar(tmp_path),
                                    catalogue_path=catalogue)


def test_an_unread_source_is_unknown_never_no_event(tmp_path):
    out = _feed(tmp_path, master=None)   # no downloads, no master, no ban store
    status = {s["source"]: s["status"] for s in out["sources"]}
    for name in ("results", "corporate_actions", "instrument_master", "fo_ban", "mwpl", "rbi_mpc"):
        assert status[name] == fe.UNKNOWN, name
    assert status["index_rebalances"] == fe.NOT_COVERED
    view = forward_view.forward(MON, [SBIN_CE], feed=out)
    text = "\n".join(view["lines"])
    assert "Company results and board meetings (NSE filings): UNKNOWN" in text
    assert "Corporate actions (NSE): UNKNOWN" in text and "F&O ban list (NSE): UNKNOWN" in text
    assert "no event" not in text.lower() and view["act_now"] == []
    # the read itself unreachable: every source said UNKNOWN
    gone = forward_view.forward(MON, [SBIN_CE], feed=fe.unreachable("the event read could not be reached", as_of="x"))
    assert sum("UNKNOWN (the event read could not be reached)" in line for line in gone["lines"]) >= 5


def test_expiries_come_from_the_instrument_master_not_a_weekday_rule(tmp_path):
    out = _feed(tmp_path, symbols=("NIFTY",))
    nifty = [e for e in out["events"] if e["kind"] == "EXPIRY" and e["symbol"] == "NIFTY"]
    assert [e["effective_at"] for e in nifty] == ["2026-11-18", "2026-11-24"]
    assert nifty[0]["retrieved_at"] == MASTER["fetched_at"] and nifty[0]["source_url"]
    view = forward_view.forward(MON, [NIFTY_PE], feed=out)
    assert "Next NIFTY expiry Wed 18 Nov (instrument list)" in view["lines"]
    # the horizon reaches at least the next listed expiry, even for a leg set with none
    assert fe.horizon_end(MON, [[{"instrument_type": "EQUITY"}]], next_expiry=fe.next_master_expiry(out["events"], MON)) \
        == date(2026, 11, 18)


def test_ban_entry_above_95_and_exit_at_80_or_below():
    nxt = date(2026, 11, 17)
    events, sources = fe.ban_events(MON, nxt, ["AAA", "BBB", "CCC", "DDD", "EEE", "NIFTY"],
                                    today_list={"names": ["BBB", "CCC"]}, next_list=None,
                                    mwpl={"AAA": _level(95.5), "BBB": _level(80.0), "CCC": _level(80.1),
                                          "DDD": _level(95.0), "EEE": _level(50)},
                                    ban_url="u", mwpl_url="m")
    kinds = {(e["symbol"], e["kind"]) for e in events}
    assert ("AAA", "BAN_ENTRY") in kinds, "above 95% of MWPL: enters the ban next session"
    assert ("DDD", "BAN_ENTRY") not in kinds, "exactly 95% is not above it"
    assert {("BBB", "BAN"), ("BBB", "BAN_EXIT")} <= kinds, "in the ban and at 80%: normal trading resumes"
    assert ("CCC", "BAN_STAYS") in kinds and ("CCC", "BAN_EXIT") not in kinds
    assert not any(e["symbol"] in ("EEE", "NIFTY") for e in events), "an index has no MWPL; 50% is nothing"
    entry = next(e for e in events if e["kind"] == "BAN_ENTRY")
    assert entry["effective_at"] == "2026-11-17" and entry["details"]["entry_pct"] == fe.BAN_ENTRY_PCT == 95.0
    assert fe.BAN_EXIT_PCT == 80.0 and all(s["status"] == fe.KNOWN for s in sources)
    # NSE's own list for the next day is the fact; a list not loaded is UNKNOWN
    events, sources = fe.ban_events(MON, nxt, ["AAA"], today_list=None, next_list={"names": ["AAA"]}, mwpl=None,
                                    ban_url="u", mwpl_url="m")
    assert [e["kind"] for e in events] == ["BAN_ENTRY"]
    assert {s["source"]: s["status"] for s in sources} == {"fo_ban": fe.UNKNOWN, "mwpl": fe.UNKNOWN}


def test_ban_lines_reach_the_forward_view_of_a_stock_strategy(tmp_path):
    store = FakeBanStore({MON: ["SBIN"]}, {"SBIN": _level(79.0)})
    out = _feed(tmp_path, ban_store=store)
    lines = forward_view.forward(MON, [SBIN_CE], feed=out)["lines"]
    assert any("SBIN is in today's F&O ban" in line for line in lines)
    assert any("at or below 80% normal trading resumes" in line for line in lines)
    assert forward_view.BAN_NOT_READ not in lines


def test_a_corporate_action_on_an_open_leg_is_an_act_now_line(tmp_path):
    bonus = src.parse_corporate_actions([
        {"symbol": "SBIN", "comp": "State Bank of India", "series": "EQ", "subject": "Bonus 1:1",
         "exDate": "20-Nov-2026", "recDate": "20-Nov-2026", "caBroadcastDate": None},
        {"symbol": "SBIN", "comp": "State Bank of India", "series": "EQ", "subject": "Interim Dividend - Rs 4 Per Share",
         "exDate": "19-Nov-2026", "recDate": "19-Nov-2026", "caBroadcastDate": None},
        {"symbol": "771GS2066", "series": "GS", "subject": "Interest Payment", "exDate": "17-Nov-2026"}],
        fetched_at=datetime(2026, 11, 13, 17, 0, tzinfo=IST), source_url="https://www.nseindia.com/x")
    assert [(e["symbol"], e["date"]) for e in bonus] == [("SBIN", "2026-11-20"), ("SBIN", "2026-11-19")]
    out = _feed(tmp_path, nse_corporate_actions=bonus)
    view = forward_view.forward(MON, [SBIN_CE], feed=out)
    assert len(view["act_now"]) == 1 and view["act_now"][0].startswith("SBIN: Bonus 1:1, ex-date Fri 20 Nov")
    assert "SBIN26NOV800CE will change" in view["act_now"][0]
    assert view["lines"][0] == view["act_now"][0][:1].upper() + view["act_now"][0][1:], "act-now is said first"
    assert next(it for it in view["items"] if it["kind"] == "ACT_NOW")["urgency"] == "act-now"
    dividend = next(line for line in view["lines"] if "Interim Dividend" in line)
    assert "only at 2% of the price or more" in dividend, "a dividend not judged is said, never an adjustment"
    # an index strategy does not get the stock's action
    assert forward_view.forward(MON, [NIFTY_PE], feed=out)["act_now"] == []


def test_a_leg_the_master_lists_with_another_lot_is_an_act_now_line(tmp_path):
    master = {**MASTER, "rows": [dict(r, lot_size=1500, strike=400.0) if r["name"] == "SBIN" else r for r in MASTER["rows"]]}
    out = _feed(tmp_path, master=master)
    assert out["contracts"]["SBIN26NOV800CE"]["lot_size"] == 1500
    act = forward_view.forward(MON, [SBIN_CE], feed=out)["act_now"]
    assert act == ["SBIN26NOV800CE: the instrument list now shows lot 750 -> 1500, strike 800 -> 400 (a corporate-action "
                   "adjustment): your leg's figures are out of date"]


def test_the_horizon_covers_a_60_session_strategy(tmp_path):
    end = MON
    for _ in range(60):
        end = shared.session.next_session(end)
    assert shared.session.trading_sessions_to_expiry(MON, end) >= 60
    far = {**SBIN_CE, "expiry": end.isoformat(), "tradingsymbol": "SBIN27FEB800CE"}
    horizon = fe.horizon_end(MON, [[SBIN_CE], [far]], next_expiry=date(2026, 11, 18))
    assert horizon == end and (end - MON).days > 21, "beyond the premarket plan's 21-day display"
    out = _feed(tmp_path, until=horizon)
    assert any(e["effective_at"] == "2027-02-05" for e in out["events"]), "the Feb RBI decision is read"
    # the short strategy is read over the common horizon, not only to its own expiry
    view = forward_view.forward(MON, [SBIN_CE], feed=out, horizon=horizon)
    assert view["horizon_end"] == end.isoformat()
    assert "RBI MPC policy decision (Feb) on Fri 05 Feb" in view["lines"]
    assert not any(line.startswith("RBI MPC policy decision (Feb)") for line in
                   forward_view.forward(MON, [SBIN_CE], feed=out)["lines"]), "without the horizon: its own expiry only"


def test_a_moved_corporate_action_is_revised_not_doubled():
    first = {"event_type": "CORP_ACTION", "symbol": "SBIN", "date": "2026-11-20", "title": "Bonus 1:1", "source_url": "u",
             "known_at": "2026-11-10T10:00:00+05:30", "fetched_at": "2026-11-10T10:00:00+05:30"}
    moved = {**first, "date": "2026-11-27", "known_at": "2026-11-14T10:00:00+05:30",
             "fetched_at": "2026-11-14T10:00:00+05:30"}
    [row] = merge_events(merge_events([], [first], today=date(2026, 11, 10)), [moved], today=date(2026, 11, 14))
    assert row["date"] == "2026-11-27" and row["version"] == 2
    assert row["revisions"] == [{"effective_at": "2026-11-20", "title": "Bonus 1:1",
                                 "retrieved_at": "2026-11-10T10:00:00+05:30"}]
    record = fe.corporate_action_events([row])[0]
    assert record["version"] == 2 and record["revisions"][0]["effective_at"] == "2026-11-20"
    assert record["event_id"].startswith("CORP_ACTION:SBIN:") and record["source_url"] == "u"
    for field in ("published_at", "retrieved_at", "effective_at", "verified"):
        assert field in record
    # a past event is history: never revised
    old = {**first, "date": "2026-10-01"}
    rows = merge_events(merge_events([], [old], today=date(2026, 9, 1)), [moved], today=date(2026, 11, 14))
    assert len(rows) == 2


def test_the_shipped_config_reads_nse_corporate_actions():
    from market_events.repository import load_config
    cfg = load_config()["sources"]["nse_corporate_actions"]
    assert cfg["enabled"] and cfg["url"].startswith("https://www.nseindia.com/api/corporates-corporateActions")
    assert timedelta(0) <= NOW - datetime.fromisoformat(FRESH)
