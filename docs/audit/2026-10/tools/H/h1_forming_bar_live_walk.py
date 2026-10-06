"""Agent H, F-002 second pass: drive the PRODUCTION staged engine (simulate_staged, the exact call the live fast pass
makes in service.staged_pass, with now=) minute by minute over a synthetic 1-minute stream, and save every pass into a
throwaway IdeaStore (temp SQLite, mode LIVE) exactly as IdeasService._commit -> store.save_ideas does.

Questions:
  Q1 does a live pass emit IDEA/ACTIVATED from a FORMING 5-minute bucket, stamped later than the pass clock?
  Q2 does the replay of the completed session (same function, all bars) reproduce that entry?
  Q3 when a later pass no longer derives the entry (bucket completed below the level), what happens to the stored
      idea/inbox item (cancellation semantics)?
  Q4 when a LATER genuine breakout re-derives cycle 1 of the same stable idea id with a different entry/time, does
      the store detect the different history (event ids are positional: sha(idea_id, type, index))?
Deterministic: no network, no Kite; AIAD advisory submit is stubbed; backtest gate verdicts are bypassed (shadow).
Run: python docs/audit/2026-10/tools/H/h1_forming_bar_live_walk.py
"""
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator import aiad_validation  # noqa: E402
from orchestrator.ideas import backtest_gate, staged  # noqa: E402
from orchestrator.ideas.equity import DailyContext  # noqa: E402
from orchestrator.ideas.options import Contract, bs_price  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402
from orchestrator.ideas.store import IdeaStore  # noqa: E402

aiad_validation.submit_idea = lambda *a, **k: None   # advisory only; keep the run offline

SESSION = date(2026, 10, 1)
D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
PDH, PDL, ATR = 101.0, 97.0, 2.0
prev = DailyContext("XYZ", SESSION - timedelta(days=1), 99, PDH, PDL, 100, 1e6, 100, 100, 100, 100, 50, ATR, 0, 1.0,
                    1e6, 100.0, PDH, PDH, PDH, PDL, PDL, PDL, PDH, 0.0, 300)
EXPIRY = date(2026, 10, 27)
contracts = [Contract(f"XYZ26OCT{k}CE", 9000 + k, "XYZ", EXPIRY, float(k), "CE", 500) for k in (100, 102, 104, 106)] + \
            [Contract(f"XYZ26OCT{k}PE", 8000 + k, "XYZ", EXPIRY, float(k), "PE", 500) for k in (94, 96, 98, 100)]


def spot_path(minute: int) -> tuple[float, float, float, float, float]:
    """(open, high, low, close, volume) of the underlying 1m bar starting at 09:15 + minute."""
    if minute < 60:                                   # 09:15-10:14 quiet below PDH
        return 100.0, 100.05, 99.95, 100.0, 1000
    if minute == 60:                                  # 10:15 spike on huge volume
        return 100.0, 102.0, 100.0, 101.9, 40000
    if minute == 61:                                  # 10:16
        return 101.9, 102.2, 101.8, 102.1, 40000
    if minute in (62, 63, 64):                        # 10:17-10:19 fade back BELOW PDH: bucket closes 100.6
        return 102.1, 102.1, 100.5, 100.6, 1000
    if minute < 80:                                   # 10:20-10:34 quiet below PDH
        return 100.6, 100.65, 100.55, 100.6, 1000
    if minute < 85:                                   # 10:35-10:39 genuine breakout, closes 101.9 in a full bucket
        return 100.6, 101.95, 100.6, 101.9, 30000
    return 101.9, 101.95, 101.85, 101.9, 1000         # hold just under the 15-minute watch hold until it forms later


def ubar(m: int) -> Bar:
    o, h, l, c, v = spot_path(m)
    return Bar(D + timedelta(minutes=m), o, h, l, c, v)


def premium(contract: Contract, spot: float, at: datetime) -> float:
    years = (datetime.combine(contract.expiry, datetime.min.time(), IST).replace(hour=15, minute=30) - at
             ).total_seconds() / (365 * 86400)
    return round(bs_price(spot, contract.strike, years, 0.30, 0.065, contract.option_type), 2)


def option_bars_upto(n: int):
    def f(contract: Contract) -> list[Bar]:
        out = []
        for m in range(n):
            o, h, l, c, v = spot_path(m)
            ts = D + timedelta(minutes=m)
            ph, pl, pc, po = (premium(contract, x, ts) for x in (h, l, c, o))
            hi, lo = (ph, pl) if contract.option_type == "CE" else (pl, ph)
            out.append(Bar(ts, po, max(hi, po, pc), min(lo, po, pc), pc, 100))
        return out
    return f


params = staged.staged_defaults()
from orchestrator.ideas.params import load_params  # noqa: E402
params = load_params()["staged"]

tmp = Path(tempfile.mkdtemp(prefix="agentH_")) / "ideas.sqlite3"
store = IdeaStore(tmp, "LIVE")
store.initialize()
screen = backtest_gate.Screen(False, {})

print("staged params used: earliest", params["earliest"], "at_volume_ratio", params["at_volume_ratio"],
      "watch_hold_minutes", params["watch_hold_minutes"], "idea_expiry", params["idea_expiry"])
print("\n== live walk: a pass at every minute boundary sees only CLOSED 1m bars (barcache/parse_zerodha_candles) ==")
seen_events = {}
for n in range(62, 101):                              # pass clock = 09:15 + n minutes; bars 0..n-1 are closed
    now = D + timedelta(minutes=n)
    bars = [ubar(m) for m in range(n)]
    ideas = staged.simulate_staged("XYZ", prev, bars, contracts, option_bars_upto(n), params, now=now)
    created = store.save_ideas(ideas, None, screen, now)
    for idea in ideas:
        for e in idea.events:
            key = e.event_id
            if key not in seen_events:
                seen_events[key] = (now, e)
                flag = "  <-- FUTURE-STAMPED (event.at > pass clock)" if e.at > now else ""
                print(f"pass {now:%H:%M}: {idea.side} {idea.family} {e.type:10s} at {e.at:%H:%M} price {e.price}"
                      f" cond={e.detail.get('condition', '')} id={e.event_id[:8]}{flag}")
    if store.last_save["conflicts"]:
        print(f"pass {now:%H:%M}: store CONFLICT (re-simulation disagrees; stored history kept):",
              store.last_save["conflicts"])
    if created:
        print(f"pass {now:%H:%M}: inbox items created:", [c.get("title") for c in created])

print("\n== Q2 replay of the completed session (all bars to 15:30-equivalent) ==")
full = [ubar(m) for m in range(0, 375)]
replay = staged.simulate_staged("XYZ", prev, full, contracts, option_bars_upto(375), params)
for idea in replay:
    for e in idea.events[:3]:
        print(f"replay: {idea.family} {e.type:10s} at {e.at:%H:%M} price {e.price} id={e.event_id[:8]}")
print("find_breakout_at on the full day:", staged.find_breakout_at(prev, full, "CE", params))

print("\n== Q3/Q4 what the store holds at the end ==")
for row in store.ideas(None, 50, None, False, 0, "full"):
    print("stored idea", row["idea_id"][:8], row["status"], "entry", row.get("entry"), "entry_at", row.get("entry_at"))
    for e in row["events"]:
        print("   event", e["type"], e["at"], e["price"], e["event_id"][:8])
items = store.inbox.list(limit=50) if hasattr(store.inbox, "list") else []
for it in items if isinstance(items, list) else []:
    print("inbox", it.get("status"), it.get("category"), it.get("title"), it.get("event_at"))
print("temp db:", tmp)
