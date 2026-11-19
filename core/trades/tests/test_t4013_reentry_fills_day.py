"""T-4013 (reopened, live 19 Nov 2026 09:37-10:30 IST, Account B, NIFTY 25150 Call): 195 carried in, sold at 09:29,
bought again at 09:37 and added to. From the second read after the re-entry the leg read "entry fills unknown for this
leg", so 'Today after charges', 'Net P&L from entry' and 'Open P&L' were "Not available" for the rest of the session,
while the broker's trade journal held every fill of the day.

Root cause: ``_read_day`` took a record of today's session that is not carried, on a Kite row with an overnight
quantity, as proof that Kite's book had been reset for the NEXT session (the sync line said book day 20 Nov on 19 Nov).
But Kite keeps ``overnight_quantity`` on the row all day (kite.trade/docs/connect/v3/portfolio, T-2810), so a contract
carried in, sold flat and bought again the same day looks exactly like that. The fills were then asked for the next
session (none, no call), and the leg lost its fills. Fixed: the overnight quantity proves a reset only while the row
still holds it (``carry_still_open``); and that rule reads Kite's ``sell_quantity`` / ``buy_quantity`` of the row, which
is what the broker's read passes (the day fields never arrive: broker_positions.normalise_position).

Anonymised shapes of the test_personal_trades fixtures; fixed clock, no network."""
import json
from datetime import datetime

from trades import fills_basis, view_parts
from trades.personal_config import carry_still_open
from trades.personal_trades import IST
from trades.tests.test_personal_trades import fill, kite_row
from trades.tests.test_t2168_carry_in_realised import env, read  # noqa: F401  (fixture)

SYMBOL = "APLAPOLLO26OCT2140PE"
D4 = datetime(2026, 11, 4, tzinfo=IST)
D5 = datetime(2026, 11, 5, tzinfo=IST)


def at(day, h, m):
    return day.replace(hour=h, minute=m)


def reentered_row():
    """Carried 350 in, sold 350 at 09:16, bought 350 again at 09:18, as the broker's read passes Kite's net row: the
    overnight quantity stays all day and sits in buy_quantity (live 19 Nov: overnight 195, buy_quantity 1040 = 195 +
    the day's 845 bought, sell_quantity 780 = the day's sales); no day_buy_quantity / day_sell_quantity."""
    return {**kite_row(350, 118.0, 121.0, overnight=350, close=110.0), "tradingsymbol": SYMBOL,
            "buy_quantity": 700, "sell_quantity": 350}


def stored(repo) -> dict:
    """The one OPEN record (the carried leg the day's fills closed is a closed record beside it)."""
    with repo.connect() as conn:
        rows = [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM personal_positions").fetchall()]
    rows = [r for r in rows if r["status"] == "OPEN"]
    assert len(rows) == 1, rows
    return rows[0]


FILLS = [fill("SELL", 350, 112.0, at(D4, 9, 16), "s1", SYMBOL), fill("BUY", 350, 118.0, at(D4, 9, 18), "b1", SYMBOL)]


def test_the_rows_own_sold_quantity_says_the_carry_is_gone():
    assert carry_still_open(reentered_row()) is False                       # old: True (no day fields -> carried)
    assert carry_still_open({**reentered_row(), "sell_quantity": 175}) is True   # half the carry still held
    assert carry_still_open({"overnight_quantity": -350, "sell_quantity": 700, "buy_quantity": 350}) is False   # a short
    assert carry_still_open({"overnight_quantity": 350, "buy_quantity": 350, "sell_quantity": 0}) is True   # after a reset


def test_a_same_day_reentry_keeps_its_fills_on_every_later_read(env):  # noqa: F811
    tracker, upstream, repo = env
    read(upstream, tracker, at(D4, 9, 20), [reentered_row()], FILLS)
    first = stored(repo)
    assert first["pnl_basis"] == fills_basis.BASIS and first["carried"] is False and first["leg_no"] == 2
    read(upstream, tracker, at(D4, 9, 25), [reentered_row()], FILLS)        # the second read lost the fills
    pos = stored(repo)
    assert tracker.state["book_day"] == "2026-11-04"                        # old: 2026-11-05 (a reset that never was)
    assert upstream.journal_reads[-1] == "2026-11-04"                       # old: no journal read (next session: [])
    assert pos["pnl_basis"] == fills_basis.BASIS                            # old: KITE_NET_AVERAGE_NO_FILLS
    assert pos["avg_price"] == 118.0 and pos["unrealised"] == 350 * (121.0 - 118.0)
    assert [f["price"] for f in pos["fill_list"] if f["effect"] == "OPEN"] == [118.0]


def test_the_morning_reset_after_such_a_day_is_still_seen(env):  # noqa: F811
    tracker, upstream, repo = env
    read(upstream, tracker, at(D4, 9, 20), [reentered_row()], FILLS)
    read(upstream, tracker, at(D4, 15, 40), [reentered_row()], FILLS)
    # 5 Nov 06:55: Kite's book is the new session's: the 350 held are the overnight quantity, nothing sold yet
    reset = {**kite_row(350, 118.0, 121.0, overnight=350, close=121.0), "tradingsymbol": SYMBOL,
             "buy_quantity": 350, "sell_quantity": 0}
    read(upstream, tracker, at(D5, 6, 55), [reset], [])
    assert tracker.state["book_day"] == "2026-11-05"
    assert stored(repo)["carried_into"] == "2026-11-05"


# ── the reason on the page (live 19 Nov: "No price read yet" beside "Now 208.20 live"; Open P&L "Not available") ──
NO_FILLS_LEG = {"id": "x1", "status": "OPEN", "name": "NIFTY NOV 25150 CE", "tradingsymbol": "NIFTY26NOV25150CE",
                "side": "BUY", "quantity": 260, "avg_price": 200.76, "pnl": None, "ltp": 204.75,
                "price": {"ltp": 204.75, "state": "live", "label": "live · Kite stream"}}


def test_an_open_row_with_a_price_never_says_no_price_read():
    row = view_parts.open_row(NO_FILLS_LEG)
    assert row["now"]["price"] == 204.75 and row["pnl"] is None
    assert "fills" in row["pnl_help"] and "No price" not in row["pnl_help"]       # old: "No price read yet, so no P&L."
    assert view_parts.open_row({**NO_FILLS_LEG, "price": {}, "ltp": None})["pnl_help"] == "No price read yet, so no P&L."
    assert view_parts.open_row({**NO_FILLS_LEG, "pnl": 12.0})["pnl_help"] is None


def test_the_open_total_names_the_position_that_is_not_known():
    body = {"day": {"date": "2026-11-19", "view": {"session": "2026-11-19", "words": "Today", "is_today": True},
                    "day_net": {"value": None, "charges": None}}, "items": [NO_FILLS_LEG]}
    today = view_parts.totals(body, [])["today"]
    assert today["open"] is None
    assert today["open_reason"] == "NIFTY NOV 25150 CE: its Kite fills are not read yet."   # old: no reason served
    known = view_parts.totals({**body, "items": [{**NO_FILLS_LEG, "pnl": 12.0}]}, [])["today"]
    assert known["open"] == 12.0 and known["open_reason"] is None
