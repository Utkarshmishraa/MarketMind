"""Agent N: differential test of signal_engine.outcomes.evaluate against an independent brute-force oracle written from the
documented rules (stop touched -> stop first, even if a target is touched on the same bar; targets 1R/1.5R on high/low;
time exit at the last close; CE long / PE short). Random bar paths incl. exact-touch prices (integer grid so ties occur).
Run: cd <archive>/mia; PYTHONPATH=. python oracle_outcomes.py [N]"""
import random, sys
from datetime import datetime, timedelta
from signal_engine import outcomes
from signal_engine.bars import IST
from signal_engine.types import Bar

ENTRY_AT = datetime(2026, 10, 6, 10, 0, tzinfo=IST)
EXIT_AT = datetime(2026, 10, 6, 10, 40, tzinfo=IST)


def oracle(side, entry, stop, bars):
    risk = (entry - stop) if side == "CE" else (stop - entry)
    if risk <= 0:
        return {"status": "INVALID_RISK"}
    bars = [b for b in bars if ENTRY_AT <= b.ts_open < EXIT_AT]      # the documented walk window [entry, exit)
    stop_i = r1 = r15 = None
    mae = mfe = 0.0
    last = None
    for i, b in enumerate(bars):
        last = b
        if side == "CE":
            adv, fav = (entry - b.l) / risk, (b.h - entry) / risk
        else:
            adv, fav = (b.h - entry) / risk, (entry - b.l) / risk
        mae = max(mae, adv)
        if adv >= 1.0:
            stop_i = i
            break
        mfe = max(mfe, fav)
        if r1 is None and fav >= 1.0:
            r1 = i
        if r15 is None and fav >= 1.5:
            r15 = i
    if last is None:
        return {"status": "NO_DATA"}
    ended = stop_i is not None or (last.ts_open + timedelta(minutes=1) >= EXIT_AT)
    ev = "R1" if r1 is not None else "STOP" if stop_i is not None else "TIME" if ended else None
    return {"status": "COMPLETE" if ended else "OPEN", "first_event": ev, "hit_1r": int(r1 is not None),
            "hit_1_5r": int(r15 is not None), "mae_r": round(mae, 3), "mfe_r": round(mfe, 3)}


def main(n):
    rng = random.Random(20261006)
    bad = 0
    for k in range(n):
        side = rng.choice(["CE", "PE"])
        entry = 100.0
        stop = entry - 2 if side == "CE" else entry + 2        # risk 2 -> targets at +-2 / +-3 on an integer grid
        bars, px = [], 100.0
        nb = rng.choice([3, 10, 40, 41])
        for i in range(nb):
            o = px
            c = o + rng.choice([-2, -1, 0, 1, 2])
            h = max(o, c) + rng.choice([0, 0, 1, 2, 3])
            l = min(o, c) - rng.choice([0, 0, 1, 2, 3])
            bars.append(Bar("X", "1m", ENTRY_AT + timedelta(minutes=i), o, h, l, c, 10, "TICKS", 3))
            px = c
        got, exp = outcomes.evaluate(side, entry, stop, ENTRY_AT, bars, EXIT_AT), oracle(side, entry, stop, bars)
        for key, v in exp.items():
            if got.get(key) != v:
                bad += 1
                if bad <= 5:
                    print("MISMATCH", k, side, key, "got", got.get(key), "oracle", v)
                break
    print(f"cases={n} mismatches={bad}")


main(int(sys.argv[1]) if len(sys.argv) > 1 else 20000)
