"""T-4015 / T-3930 (live 13 Nov 2026, account B: 'SENSEX 12 Nov 82600 Call ... In 15.40, Out 0.05, 60 qty ... Fri 13 Nov
08:51 ... Net not known'; live 18 Nov: NIFTY 17 Nov 25000 CE and 25350 CE the same).

Root cause: a leg held into its expiry has no exit fill. The Tracker kept it OPEN while Kite listed it and, when Kite
dropped it the next morning, closed it like any leg that left the account: at its last polled price, dated that
morning, P&L unknown. The index's close of the expiry day (the final settlement price on the INDEX_CLOSE basis,
config/derivatives_settlement.yaml) was read only from the leg's live underlying quote, which never carried it.

Fixed: after the expiry day's close is known (shared.session) the Tracker reads the index's official close from
market-data's recorded day bar and, when the expired leg leaves the account, BOOKS it at its settlement: closed at the
end of the contract's trading on its expiry day, exit = the settlement price (0 when worthless, the intrinsic value
when exercised), net = (settlement - entry) x quantity minus the entry orders' charges and the exercise STT.
trades.repair_expiry_settlement books the stored legs the same way (dry run by default, refused in the change
freeze, idempotent); their fills were not kept, so their entry charges are an estimate, labelled.

Fixture legs of the live shapes on fixed dates; mocked market-data (its recorded day bars), fixed clock, temporary
database; never live data."""
import json
from datetime import datetime, timezone

import httpx
import pytest

import shared.session
from trades import expiry_settlement as es
from trades import fills_basis, repair_expiry_settlement
from trades.personal_config import PersonalConfig, contract_expired
from trades.personal_trades import IST, PersonalTracker
from trades.personal_views import ViewsMixin
from trades.storage import TradeRepository

CLOSES = {("SENSEX", "2026-11-12"): 82410.35, ("NIFTY", "2026-11-17"): 25391.6}
MORNING_AFTER = {"sensex": datetime(2026, 11, 13, 8, 51, tzinfo=IST), "nifty": datetime(2026, 11, 18, 9, 0, tzinfo=IST)}


class MarketData:
    """market-data's GET /api/market/recorded: the recorded day bar of an index (its official close), nothing else."""

    def __init__(self):
        self.closes, self.asked = dict(CLOSES), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/market/recorded":
            return httpx.Response(404)
        root, day = request.url.params["symbol"], request.url.params["from"][:10]
        self.asked.append((root, day))
        close = self.closes.get((root, day))
        day_bars = [[f"{day}T00:00:00+0530", close - 40, close + 25, close - 90, close, 0]] if close else []
        # a minute bar is always held: it must never stand in for the official close
        return httpx.Response(200, json={"state": "RECORDED", "bars": {
            "day": day_bars, "minute": [[f"{day}T15:29:00+0530", 1, 1, 1, 99999.0, 0]], "5minute": []}})


@pytest.fixture()
def env(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    md = MarketData()
    tracker = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(md.handler))
    tracker.initialize()
    return tracker, md


def _sensex(**extra):
    """The live account B leg: 60 bought at 15.40 on its expiry day, last price 0.05, never sold."""
    return {"id": "b1", "position_key": "second|BFO|SENSEX26N1282600CE|NRML", "account_id": "second", "status": "OPEN",
            "kind": "OPTION", "exchange": "BFO", "tradingsymbol": "SENSEX26N1282600CE", "underlying": "SENSEX",
            "product": "NRML", "option_type": "CE", "strike": 82600.0, "expiry": "2026-11-12", "side": "BUY",
            "quantity": 60, "lot_size": 20, "avg_price": 15.4, "entry_price": 15.4, "ltp": 0.05, "realised": 0.0,
            "first_seen": "2026-11-12T08:26:50+00:00", "opened_at": "2026-11-12T08:26:46+00:00",
            "session_date": "2026-11-12", "leg_no": 1,
            "session_realised": {"session": "2026-11-12", "open_quantity": 60, "realised": 0.0},
            "fill_list": [{"time": "2026-11-12T08:26:46+00:00", "side": "BUY", "qty": 60, "price": 15.4,
                           "trade_id": "e1", "order_id": "o1", "effect": "OPEN"}],
            "order_values": [924.0], "buy_value": 924.0, "sell_value": 0.0, **extra}


def _nifty(**extra):
    """The live shape of NIFTY 17 Nov 25000 CE: 130 at 454.8125, in the money at the close (25,391.60)."""
    return _sensex(**{**dict(
        id="n1", position_key="second|NFO|NIFTY26N1725000CE|NRML", exchange="NFO", tradingsymbol="NIFTY26N1725000CE",
        underlying="NIFTY", strike=25000.0, expiry="2026-11-17", quantity=130, lot_size=65, avg_price=454.8125,
        entry_price=454.8125, ltp=387.8, first_seen="2026-11-17T08:53:05+00:00", opened_at="2026-11-17T08:53:00+00:00",
        session_date="2026-11-17", session_realised={"session": "2026-11-17", "open_quantity": 130, "realised": 0.0},
        fill_list=[{"time": "2026-11-17T08:53:00+00:00", "side": "BUY", "qty": 130, "price": 454.8125,
                    "trade_id": "e2", "order_id": "o2", "effect": "OPEN"}],
        order_values=[59125.63], buy_value=59125.63, sell_value=0.0), **extra})


def _expiry_end(pos):
    """The end of the contract's trading on its expiry day as the session owner states it (never a time of the test's
    own), in the UTC form the record stores."""
    ended = contract_expired(pos, datetime(2026, 11, 19, 12, 0, tzinfo=IST), PersonalConfig())["ended_at"]
    return datetime.fromisoformat(ended).astimezone(timezone.utc).isoformat()


def _store(tracker, pos, at):
    with tracker.repo.connect() as conn:
        tracker._save(conn, pos, at)


def _closed(tracker, pid, start="2026-11-01", end="2026-11-19"):
    items = tracker.closed_trades(datetime.fromisoformat(start).date(), datetime.fromisoformat(end).date())["items"]
    return next(i for i in items if i["id"] == pid)


def _entry_charges(pos):
    return fills_basis.charges("OPTION", "NRML", pos["buy_value"], 0.0, pos["order_values"], ViewsMixin._costs_cfg(),
                               exchange=pos["exchange"], tradingsymbol=pos["tradingsymbol"])["total"]


def test_a_worthless_expired_leg_is_booked_at_its_settlement_dated_at_the_expiry_close(env):
    tracker, md = env
    pos = _sensex()
    _store(tracker, pos, datetime(2026, 11, 12, 15, 0, tzinfo=IST))
    tracker._close(pos, None, MORNING_AFTER["sensex"])            # Kite stopped listing it the morning after
    leg = _closed(tracker, "b1")
    # old code: exit_at 2026-11-13T03:21 (08:51 IST), exit 0.05 LAST_POLLED_LTP, net None "no fills-based P&L"
    assert leg["exit_at"] == _expiry_end(pos) and leg["exit_at"].startswith("2026-11-12T")   # the expiry day's end
    assert (leg["exit_price"], leg["exit_price_basis"], leg["close_kind"]) == (0.0, "EXPIRY_SETTLEMENT", "EXPIRY_SETTLEMENT")
    assert leg["gross_since_entry"] == -924.0                      # (0 - 15.40) x 60
    charges = _entry_charges(pos)
    assert charges > 0 and leg["charges_since_entry"] == charges and leg["charges_since_entry_note"] is None
    assert leg["net_since_entry"] == round(-924.0 - charges, 2) == leg["net_after_settlement"] == leg["net_pnl"]
    rec = leg["expiry_settlement"]
    assert rec["state"] == es.EXPIRED_WORTHLESS and rec["final_price"] == 82410.35
    assert rec["final_price_source"] == es.OFFICIAL_CLOSE_SOURCE and rec["final_price_basis"] == "BSE INDEX_CLOSE"
    assert md.asked == [("SENSEX", "2026-11-12")]                  # one read, the recorded day bar; never the minute bar
    assert [f["trade_id"] for f in leg["fills"]] == ["e1"]         # its entry fill stays listed


def test_an_exercised_leg_nets_its_intrinsic_less_entry_charges_and_exercise_stt(env):
    tracker, _ = env
    pos = _nifty()
    _store(tracker, pos, datetime(2026, 11, 17, 15, 0, tzinfo=IST))
    tracker._close(pos, None, MORNING_AFTER["nifty"])
    leg = _closed(tracker, "n1")
    intrinsic = round(25391.6 - 25000.0, 2)                        # 391.60 a unit
    gross = round((intrinsic - 454.8125) * 130, 2)
    stt = leg["expiry_settlement"]["charges"]
    assert leg["exit_at"] == _expiry_end(pos) and leg["exit_price"] == intrinsic
    assert leg["gross_since_entry"] == gross and leg["expiry_settlement"]["state"] == es.CASH_EXERCISED
    assert stt == round(0.15 / 100 * intrinsic * 130, 2)           # exercise STT at the dated rate (costs.yaml)
    charges = round(_entry_charges(pos) + stt, 2)
    assert leg["charges_since_entry"] == charges and leg["charges_since_entry_parts"]["exercise_stt"] == stt
    assert leg["net_since_entry"] == round(gross - charges, 2) == leg["net_after_settlement"]


def test_the_close_is_read_after_the_expiry_days_close_and_kept_on_the_open_leg(env):
    tracker, md = env
    pos = _sensex()
    assert tracker._read_expiry_close(pos, datetime(2026, 11, 12, 15, 20, tzinfo=IST)) is False   # still trading
    assert md.asked == [] and "expiry_close" not in pos
    md.closes.pop(("SENSEX", "2026-11-12"))                        # market-data has not recorded the day bar yet
    evening = datetime(2026, 11, 12, 16, 30, tzinfo=IST)
    assert tracker._read_expiry_close(pos, evening) is False and len(md.asked) == 1
    assert tracker._read_expiry_close(pos, evening.replace(minute=32)) is False and len(md.asked) == 1   # not asked every pass
    md.closes[("SENSEX", "2026-11-12")] = 82410.35
    assert tracker._read_expiry_close(pos, evening.replace(minute=36)) is True and len(md.asked) == 2
    assert pos["expiry_close"]["price"] == 82410.35 and pos["expiry_close"]["session"] == "2026-11-12"
    assert pos["expiry_close"]["source"] == "MARKET_DATA_RECORDED_DAY_BAR"


def test_without_the_index_close_the_leg_closes_unknown_as_before_never_at_a_made_up_figure(env):
    tracker, md = env
    md.closes.clear()
    pos = _sensex()
    _store(tracker, pos, datetime(2026, 11, 12, 15, 0, tzinfo=IST))
    tracker._close(pos, None, MORNING_AFTER["sensex"])
    leg = _closed(tracker, "b1")
    assert leg["close_kind"] == "NOT_IN_ACCOUNT" and leg["net_since_entry"] is None and leg["exit_price"] == 0.05


# ── the repair of the stored legs ──

def _old_record(tracker, md, pos, morning):
    """The leg as the code before the fix stored it: closed at its last price the morning after, P&L unknown, no fills."""
    kept, md.closes = md.closes, {}
    _store(tracker, pos, morning)
    tracker._close(pos, None, morning)
    md.closes = kept
    tracker._expiry_closes.clear()   # a fresh process


def _payloads(tracker):
    with tracker.repo.connect() as conn:
        return {r["id"]: json.loads(r["payload"]) for r in conn.execute("SELECT id, payload FROM personal_positions")}


def _main(tmp_path, tracker, *extra):
    return repair_expiry_settlement.main(["--db", str(tmp_path / "tracker.sqlite3"), "--out", str(tmp_path / "out"),
                                          *extra], tracker=tracker)


def _plan(tmp_path):
    return json.loads(sorted((tmp_path / "out").glob(repair_expiry_settlement.PLAN_PREFIX + "-*.json"))[-1]
                      .read_text(encoding="utf-8"))


_REFUSAL = shared.session.live_data_write_refusal


def _clock(monkeypatch, hour):
    now = datetime(2026, 11, 19, hour, 0, tzinfo=IST)
    monkeypatch.setattr(shared.session, "live_data_write_refusal",
                        lambda _now, what, schedule=None: _REFUSAL(now, what, schedule))


def test_the_repair_books_the_stored_legs_dry_run_first_then_once(env, tmp_path, monkeypatch, capsys):
    tracker, md = env
    _old_record(tracker, md, _sensex(), MORNING_AFTER["sensex"])
    _old_record(tracker, md, _nifty(), MORNING_AFTER["nifty"])
    old = _closed(tracker, "b1")
    assert old["net_since_entry"] is None and old["exit_at"].startswith("2026-11-13T03:21")   # the live symptom
    before = _payloads(tracker)
    assert _main(tmp_path, tracker) == 0
    assert _payloads(tracker) == before                                   # the dry run never writes
    plan = _plan(tmp_path)
    assert sorted(c["id"] for c in plan["changes"]) == ["b1", "n1"]
    out = capsys.readouterr().out
    assert "before: closed 2026-11-13T03:21" in out and "net None" in out and "DRY RUN" in out
    assert "[entry charges are an estimate]" in out
    _clock(monkeypatch, 10)
    with pytest.raises(SystemExit, match="change freeze"):
        _main(tmp_path, tracker, "--apply", "--plan", "latest")
    assert _payloads(tracker) == before
    _clock(monkeypatch, 20)
    assert _main(tmp_path, tracker, "--apply", "--plan", "latest") == 0
    assert list((tmp_path / "out").glob("tracker-before-*.sqlite3"))      # backup first
    leg = _closed(tracker, "b1")
    assert leg["exit_at"] == _expiry_end(_sensex()) and leg["exit_price"] == 0.0
    assert leg["gross_since_entry"] == -924.0 and leg["close_kind"] == "EXPIRY_SETTLEMENT"
    # the stored leg kept no fills: its entry is charged as one order, and says it is an estimate
    estimate = fills_basis.charges("OPTION", "NRML", 924.0, 0.0, [924.0], ViewsMixin._costs_cfg(), exchange="BFO",
                                   tradingsymbol="SENSEX26N1282600CE")["total"]
    assert leg["charges_since_entry"] == estimate and leg["net_since_entry"] == round(-924.0 - estimate, 2)
    assert leg["charges_since_entry_basis"] == es.ENTRY_CHARGES_ESTIMATE
    assert leg["charges_since_entry_note"].startswith("Entry charges are an estimate")
    nifty = _closed(tracker, "n1")
    assert nifty["exit_price"] == 391.6 and nifty["net_since_entry"] is not None
    stored = _payloads(tracker)["b1"]
    audit = stored["repair_history"][-1]
    assert audit["type"] == "EXPIRY_SETTLEMENT_BOOKED" and audit["previous"]["exit_price"] == 0.05
    assert audit["previous"]["closed_at"].startswith("2026-11-13T03:21") and audit["final_price"] == 82410.35
    # idempotent: the same plan again changes nothing, a new dry run finds nothing left
    repaired = _payloads(tracker)
    capsys.readouterr()
    assert _main(tmp_path, tracker, "--apply", "--plan", "latest") == 0
    assert "applied 0, already applied 2" in capsys.readouterr().out and _payloads(tracker) == repaired
    assert _main(tmp_path, tracker) == 0 and _plan(tmp_path)["changes"] == []


def test_the_repair_leaves_a_leg_alone_when_its_close_or_its_part_exits_are_not_known(env, tmp_path):
    tracker, md = env
    _old_record(tracker, md, _sensex(), MORNING_AFTER["sensex"])
    # the last fills read of its expiry day held another quantity than the leg: what it sold that day is unknown
    _old_record(tracker, md, _nifty(session_realised={"session": "2026-11-17", "open_quantity": 195, "realised": 10.0}),
                MORNING_AFTER["nifty"])
    md.closes.pop(("SENSEX", "2026-11-12"))
    assert _main(tmp_path, tracker) == 0
    plan = _plan(tmp_path)
    why = {leg["id"]: leg["reason"] for leg in plan["legs"] if not leg["ok"]}
    assert "no recorded day bar of SENSEX" in why["b1"] and "part exits" in why["n1"] and plan["changes"] == []
