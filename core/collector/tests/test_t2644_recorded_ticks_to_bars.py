"""T-2644 (mandate W2) step ticks -> 1-minute candles on RECORDED data (fixtures/abb_2026-11-04_ticks.json: the ABB
ticks the collector recorded on 4 Nov 2026 09:49-10:00 IST and Kite's 1-minute history of the same minutes).

Checked against the step before it, with an independent computation written here: every bar the collector's
BarBuilder builds equals first / max / min / last traded price of that exchange minute and the cumulative-volume
difference; against Kite: open, close and volume are exact, and the tick high / low never lie outside Kite's (ticks
are ~1 per second snapshots of the trades Kite's candle is built from, so a tick bar can miss an intra-second extreme,
never invent one). A tick that arrives late for a closed minute is never merged into it (no repaint). Fixed data.
"""
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from collector.bars import BarBuilder, to_ist
from collector.types import Tick

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "abb_2026-11-04_ticks.json").read_text(encoding="utf-8"))
DAY = date.fromisoformat(FIXTURE["day"])
IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc


def _ticks():
    out = []
    for seq, hms, lag, ltp, cum, qty in FIXTURE["ticks"]:
        ts = datetime.combine(DAY, time.fromisoformat(hms), IST).astimezone(UTC)
        out.append(Tick(FIXTURE["token"], "ABB", ts, ts + timedelta(seconds=lag), float(ltp), cum, qty, None))
    return out


def _build(ticks):
    b = BarBuilder("ABB")
    bars = [bar for t in ticks for bar in b.on_tick(t)]
    bars += b.flush(datetime.combine(DAY, time(10, 5), IST))
    return {to_ist(x.ts_open).strftime("%H:%M"): x for x in bars}, b


def _independent(ticks):
    groups, out = {}, {}
    for i, t in enumerate(ticks):
        groups.setdefault(to_ist(t.ts_exchange).replace(second=0, microsecond=0), []).append((t.ts_exchange, i, t))
    prev_cum = None
    for minute in sorted(groups):
        g = sorted(groups[minute], key=lambda x: (x[0], x[1]))
        cum = max(t.volume_cum for _, _, t in g)
        first_cum = g[0][2].volume_cum
        volume = cum - (prev_cum if prev_cum is not None else first_cum)
        prev_cum = cum
        prices = [t.ltp for _, _, t in g]
        out[minute.strftime("%H:%M")] = (g[0][2].ltp, max(prices), min(prices), g[-1][2].ltp, volume)
    return out


def test_bars_from_the_recorded_ticks_equal_an_independent_rebuild():
    ticks = _ticks()
    bars, builder = _build(ticks)
    want = _independent(ticks)
    assert sorted(bars) == sorted(want) and len(bars) == 12
    for k, x in bars.items():
        assert (x.o, x.h, x.l, x.c, x.v) == want[k], k
    assert builder.late_ticks == 0 and builder.volume_glitches == 0
    assert sum(x.n_ticks for x in bars.values()) == len(ticks)


def test_bars_from_the_recorded_ticks_agree_with_kite_minute_history():
    bars, _ = _build(_ticks())
    kite = {r[0]: r[1:] for r in FIXTURE["kite_minutes"]}
    assert sorted(kite) == sorted(bars)                      # no minute missing or extra
    for k, x in bars.items():
        o, h, low, c, v = kite[k]
        assert (x.o, x.c, x.v) == (o, c, v), k               # open, close and volume exact
        assert low <= x.l and x.h <= h, k                    # ticks never outside Kite's range
    missed = sorted(k for k, x in bars.items() if (x.h, x.l) != tuple(kite[k][1:3]))
    assert missed == ["09:55", "09:57"]                      # two intra-second highs the 1/s ticks did not carry


def test_a_late_tick_for_a_closed_minute_is_never_merged():
    ticks = _ticks()
    closed_at = next(i for i, t in enumerate(ticks) if to_ist(t.ts_exchange).strftime("%H:%M") == "09:51")
    stale = ticks[closed_at - 1]                             # a 09:50 tick ...
    spike = Tick(stale.token, "ABB", stale.ts_exchange, ticks[closed_at].ts_recv, 9999.0, stale.volume_cum, 1, None)
    replayed = ticks[:closed_at + 1] + [spike] + ticks[closed_at + 1:]   # ... arriving after 09:51 began
    bars, builder = _build(replayed)
    clean, _ = _build(ticks)
    assert builder.late_ticks == 1
    assert (bars["09:50"].h, bars["09:51"].h) == (clean["09:50"].h, clean["09:51"].h) != (9999.0, 9999.0)
