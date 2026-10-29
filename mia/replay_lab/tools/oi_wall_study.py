"""T-2323 (research only, report only): do OI walls hold? Pre-registered in docs/reviews/2026-10-30-oi-wall-study.md
(Part 1, committed before any result); every constant below is the pre-registered value.

Data: market-data's recorded option chains and index prices (snapshot store tables chain_snapshots, chain_rows,
index_snapshots), opened read-only (SQLite mode=ro) in a throwaway container with the volume mounted read-only and no
network. Optional robustness: the archived index minute bars (archive/<day>/minute_bars.jsonl.gz). Never writes, no
Kite call, never a gate or a live number.

Market fact (D-004): open interest = contracts not yet offset, closed or fulfilled, one side counted (NSE F&O Trading
Regulations 1.3.37, https://archives.nseindia.com/global/content/regulations/NSEFOregulations.pdf, retrieved
2026-10-25). It does not say who wrote the options or that anyone defends a strike.

Method (summary): at each 5-minute mark, put wall = strike below spot with the largest put OI, call wall = strike above
spot with the largest call OI (nearest expiry, KITE_LIVE chain). A touch = price within 0.1 % of spot of the level in
the next 5 minutes; HELD = price moves 0.2 % away from the touch price before BROKE = price 0.1 % past the level,
within 30 / 60 minutes. Placebo = a random listed strike on the same side at 0.5-1.5x the wall's distance (20 seeded
draws), scored the same way. Wall vs placebo hold rate, session-bootstrap interval of the difference.

    python -m replay_lab.tools.oi_wall_study --db <snapshot store file> [--archive <archive dir>] [--format md|json]
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
from datetime import date
from pathlib import Path
from typing import NamedTuple

import market_schedule

from market_contracts.kite_names import INDEX_SPOT_NAMES
from replay_lab.baseline import wilson_interval
from replay_lab.selection.news_features import open_read_only   # the replay_lab read-only SQLite opener

INDICES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
TOUCH_PCT, HOLD_PCT, BREAK_PCT = 0.001, 0.002, 0.001
HORIZONS = (30, 60)
COOLDOWN, MARK_EVERY = 30, 5
PLACEBO_SEEDS = tuple(range(2323, 2343))
BOOTSTRAP, SEED = 2000, 2323
LIVE = "KITE_LIVE"
SIDES = {"put": "PE", "call": "CE"}


def minute_of(stamp: str) -> int:
    """'2026-10-22T09:15:00+05:30' (or +0530) -> 555 (IST minutes since midnight)."""
    hh, mm = stamp[11:13], stamp[14:16]
    return int(hh) * 60 + int(mm)


class Window(NamedTuple):
    """One session's clock in IST minutes: first scored minute, open-hour end, last-hour start, last mark, last minute."""
    first: int
    open_end: int
    last_hour: int
    last_mark: int
    last_min: int


# Every clock time comes from market_schedule anchors (the one session owner), resolved per session date.
# registered = Part 1 as written (to the 15:30 non-CAS close); amended = amendment 1: the four indices are made only of
# closing-auction stocks and the published index is frozen from INDEX.close (NSE/CMTR/73362 sec. 6.5).
WINDOWS = {"registered": ("INDEX.open", "INDEX.open+60m", "CM_NONCAS.close-60m", "CM_NONCAS.close-5m",
                          "CM_NONCAS.close-1m"),
           "amended": ("INDEX.open", "INDEX.open+60m", "INDEX.close-60m", "INDEX.close-5m", "INDEX.close-1m")}


def window(day: str, name: str) -> Window:
    times = [market_schedule.resolve_time(anchor, date.fromisoformat(day)) for anchor in WINDOWS[name]]
    if any(x is None for x in times):
        raise SystemExit(f"{day}: no session era in market_schedule; not scored (fail closed)")
    return Window(*(x.hour * 60 + x.minute for x in times))


def phase(minute: int, w: Window) -> str:
    if minute < w.open_end:
        return "open hour"
    return "mid" if minute < w.last_hour else "last hour"


def lead_bucket(lead: float | None) -> str:
    if lead is None:
        return "n/a"
    return "<1.25" if lead < 1.25 else "1.25-2" if lead < 2 else ">=2"


# ── data ────────────────────────────────────────────────────────────────────────────────────────────────────────
def sessions(conn) -> list[str]:
    """IST dates with chain snapshots of every index."""
    rows = conn.execute("SELECT substr(captured_at, 1, 10), COUNT(DISTINCT symbol) FROM chain_snapshots "
                        "WHERE symbol IN (?, ?, ?, ?) GROUP BY 1 ORDER BY 1", INDICES).fetchall()
    return [d for d, n in rows if n == len(INDICES)]


def prices(conn, symbol: str, day: str, w: Window) -> dict[int, tuple[float, float, float]]:
    """minute -> (low, high, close); one index last per minute, so all three are the same."""
    out = {}
    for stamp, last in conn.execute("SELECT captured_at, last FROM index_snapshots WHERE symbol = ? AND source = ? "
                                    "AND captured_at LIKE ?", (symbol, LIVE, f"{day}%")):
        m = minute_of(stamp)
        if last and w.first <= m <= w.last_min:
            out[m] = (float(last), float(last), float(last))
    return out


def bar_prices(archive: Path | None, symbol: str, day: str, w: Window) -> dict[int, tuple[float, float, float]] | None:
    """Robustness path: minute -> (low, high, close) from the archived index minute bars, None without a file."""
    path = archive / day / "minute_bars.jsonl.gz" if archive else None
    if not path or not path.exists():
        return None
    name = INDEX_SPOT_NAMES[symbol]
    with gzip.open(path, "rt") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("symbol") == name and rec.get("kind") == "INDEX" and rec.get("interval") == "minute":
                return {minute_of(c[0]): (float(c[3]), float(c[2]), float(c[4])) for c in rec["candles"]
                        if w.first <= minute_of(c[0]) <= w.last_min}
    return None


def chains(conn, symbol: str, day: str, w: Window, skipped: dict) -> dict[int, dict]:
    """mark minute -> {expiry, PE: {strike: oi}, CE: {strike: oi}} of the nearest-expiry KITE_LIVE snapshot."""
    nearest: dict[int, tuple] = {}
    for sid, stamp, expiry, source in conn.execute(
            "SELECT id, captured_at, expiry, source FROM chain_snapshots WHERE symbol = ? AND captured_at LIKE ? "
            "AND expiry >= ?", (symbol, f"{day}%", day)):
        m = minute_of(stamp)
        if m % MARK_EVERY or not w.first <= m <= w.last_mark:
            continue
        if m not in nearest or expiry < nearest[m][1]:
            nearest[m] = (sid, expiry, source)
    out = {}
    for m in range(w.first, w.last_mark + 1, MARK_EVERY):
        if m not in nearest:
            skipped["no_chain"] += 1
            continue
        sid, expiry, source = nearest[m]
        if source != LIVE:
            skipped["not_live"] += 1
            continue
        book = {"expiry": expiry, "PE": {}, "CE": {}}
        for strike, side, oi in conn.execute("SELECT strike, side, oi FROM chain_rows WHERE snapshot_id = ?", (sid,)):
            if oi is not None and side in ("PE", "CE"):
                book[side][float(strike)] = int(oi)
        out[m] = book
    return out


# ── levels ──────────────────────────────────────────────────────────────────────────────────────────────────────
def wall(book: dict, side: str, spot: float) -> tuple[float, float | None, list[float]] | None:
    """(wall strike, OI lead over the next-largest strike, same-side strikes) or None with < 3 strikes."""
    opt = SIDES[side]
    strikes = [k for k in book[opt] if (k < spot if side == "put" else k > spot)]
    if len(strikes) < 3:
        return None
    ranked = sorted(strikes, key=lambda k: (-book[opt][k], abs(k - spot)))
    top, second = book[opt][ranked[0]], book[opt][ranked[1]]
    lead = top / second if second else None
    return ranked[0], lead, strikes


def placebo(strikes: list[float], wall_strike: float, spot: float, rng: random.Random) -> float | None:
    """A random same-side strike (not the wall) at 0.5-1.5x the wall's distance, else the nearest-distance one."""
    d = abs(spot - wall_strike)
    others = [k for k in strikes if k != wall_strike]
    if not others:
        return None
    band = sorted(k for k in others if 0.5 * d <= abs(spot - k) <= 1.5 * d)
    if band:
        return rng.choice(band)
    return min(others, key=lambda k: (abs(abs(spot - k) - d), k))


# ── touch and outcome ───────────────────────────────────────────────────────────────────────────────────────────
def touch(path: dict, side: str, level: float, x: float, start: int) -> int | None:
    """First minute in [start, start + 5) where price is within x of the level on the near side."""
    for m in range(start, start + MARK_EVERY):
        if m not in path:
            continue
        low, high, _ = path[m]
        if (side == "put" and low <= level + x) or (side == "call" and high >= level - x):
            return m
    return None


def outcome(path: dict, side: str, level: float, m: int, horizon: int, last_min: int) -> str:
    """HELD / BROKE / NEITHER / CENSORED for a touch at minute m (pre-registered thresholds, close prices)."""
    ref = path[m][2]
    for t in range(m + 1, min(m + horizon, last_min) + 1):
        if t not in path:
            continue
        close = path[t][2]
        if side == "put":
            if close >= ref * (1 + HOLD_PCT):
                return "HELD"
            if close <= level * (1 - BREAK_PCT):
                return "BROKE"
        else:
            if close <= ref * (1 - HOLD_PCT):
                return "HELD"
            if close >= level * (1 + BREAK_PCT):
                return "BROKE"
    return "CENSORED" if m + horizon > last_min else "NEITHER"


def session_events(day: str, symbol: str, book_by_mark: dict, path: dict, mark_prices: dict, skipped: dict,
                   w: Window) -> list[dict]:
    """All wall and placebo events of one index-session. ``mark_prices`` gives S_t (index last at the mark)."""
    events, last_event = [], {}
    rngs = {seed: random.Random(f"{seed}:{day}:{symbol}") for seed in PLACEBO_SEEDS}
    for m in sorted(book_by_mark):
        if m not in mark_prices:
            skipped["no_price"] += 1
            continue
        spot, book = mark_prices[m][2], book_by_mark[m]
        x = TOUCH_PCT * spot
        for side in SIDES:
            found = wall(book, side, spot)
            if not found:
                skipped["thin_side"] += 1
                continue
            strike, lead, strikes = found
            levels = [("wall", None, strike)]
            levels += [("placebo", seed, placebo(strikes, strike, spot, rngs[seed])) for seed in PLACEBO_SEEDS]
            for kind, draw, level in levels:
                if level is None:
                    continue
                hit = touch(path, side, level, x, m)
                key = (kind, draw, side, level)
                if hit is None or (key in last_event and hit - last_event[key] < COOLDOWN):
                    continue
                last_event[key] = hit
                events.append({"session": day, "symbol": symbol, "side": side, "kind": kind, "draw": draw,
                               "level": level, "minute": hit, "phase": phase(hit, w), "lead": lead_bucket(lead),
                               "expiry_day": book["expiry"] == day,
                               **{f"h{h}": outcome(path, side, level, hit, h, w.last_min) for h in HORIZONS}})
    return events


# ── scoring ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _counts(events: list[dict], h: int) -> dict:
    c = {"events": len(events), "HELD": 0, "BROKE": 0, "NEITHER": 0, "CENSORED": 0}
    for e in events:
        c[e[f"h{h}"]] += 1
    return c


def _rate(c: dict, scale: float = 1.0) -> dict:
    held, resolved = c["HELD"] / scale, (c["HELD"] + c["BROKE"]) / scale
    return {"rate": round(held / resolved, 4) if resolved else None,
            "ci": wilson_interval(held, int(round(resolved))) if resolved >= 1 else None,
            "held_of_events": round(c["HELD"] / c["events"], 4) if c["events"] else None}


def _diff_interval(events: list[dict], h: int) -> list[float] | None:
    """Session bootstrap 95 % interval of wall hold rate - placebo hold rate (ratio of sums per resample)."""
    per: dict[str, list[float]] = {}
    for e in events:
        s = per.setdefault(e["session"], [0.0, 0.0, 0.0, 0.0])
        out = e[f"h{h}"]
        if out not in ("HELD", "BROKE"):
            continue
        i = 0 if e["kind"] == "wall" else 2
        s[i] += out == "HELD"
        s[i + 1] += 1
    groups = list(per.values())
    if len(groups) < 2:
        return None
    rng, diffs = random.Random(SEED), []
    for _ in range(BOOTSTRAP):
        tot = [0.0, 0.0, 0.0, 0.0]
        for _ in groups:
            g = groups[rng.randrange(len(groups))]
            tot = [a + b for a, b in zip(tot, g)]
        if tot[1] and tot[3]:
            diffs.append(tot[0] / tot[1] - tot[2] / tot[3])
    if len(diffs) < BOOTSTRAP // 2:
        return None
    diffs.sort()
    return [round(diffs[int(0.025 * len(diffs))], 4), round(diffs[int(0.975 * len(diffs)) - 1], 4)]


def cell(events: list[dict], h: int) -> dict:
    walls = [e for e in events if e["kind"] == "wall"]
    plac = [e for e in events if e["kind"] == "placebo"]
    wc, pc = _counts(walls, h), _counts(plac, h)
    wr, pr = _rate(wc), _rate(pc, len(PLACEBO_SEEDS))
    diff = round(wr["rate"] - pr["rate"], 4) if wr["rate"] is not None and pr["rate"] is not None else None
    return {"wall": {**wc, **wr}, "placebo": {**{k: round(v / len(PLACEBO_SEEDS), 1) for k, v in pc.items()}, **pr},
            "diff": diff, "diff_ci": _diff_interval(events, h), "sessions": len({e["session"] for e in walls})}


def verdict(primary: dict, secondary: dict) -> str:
    w = primary["wall"]
    resolved = w["HELD"] + w["BROKE"]
    ok = (resolved >= 100 and primary["diff"] is not None and primary["diff"] >= 0.10 and primary["diff_ci"]
          and primary["diff_ci"][0] > 0 and secondary["diff"] is not None and secondary["diff"] > 0)
    return "PASS" if ok else "NOT SHOWN"


def score(events: list[dict]) -> dict:
    out: dict = {"pooled": {f"h{h}": cell(events, h) for h in HORIZONS}}
    out["verdict"] = verdict(out["pooled"]["h30"], out["pooled"]["h60"])
    splits = {"index": lambda e: e["symbol"], "side": lambda e: e["side"], "phase": lambda e: e["phase"],
              "oi_lead": lambda e: e["lead"], "expiry_day": lambda e: "expiry day" if e["expiry_day"] else "other day"}
    for name, key in splits.items():
        groups: dict[str, list] = {}
        for e in events:
            groups.setdefault(key(e), []).append(e)
        out[name] = {g: {f"h{h}": cell(v, h) for h in HORIZONS} for g, v in sorted(groups.items())}
    return out


def run_window(conn, days: list[str], archive: Path | None, name: str) -> dict:
    skipped = {"no_chain": 0, "not_live": 0, "no_price": 0, "thin_side": 0}
    primary, robust, robust_days, marks = [], [], set(), {}
    for day in days:
        w = window(day, name)
        for symbol in INDICES:
            books = chains(conn, symbol, day, w, skipped)
            marks[f"{day} {symbol}"] = len(books)
            path = prices(conn, symbol, day, w)
            primary += session_events(day, symbol, books, path, path, skipped, w)
            bars = bar_prices(archive, symbol, day, w)
            if bars:
                robust_days.add(day)
                robust += session_events(day, symbol, books, bars, path, {k: 0 for k in skipped}, w)
    return {"anchors": WINDOWS[name], "usable_marks": marks, "skipped": skipped, "primary": score(primary),
            "robustness_minute_bars": {"sessions": sorted(robust_days), **(score(robust) if robust else {})}}


def run(db: str, archive: Path | None) -> dict:
    conn, mode = open_read_only(Path(db))
    days = sessions(conn)
    result = {"sessions": days, "store_open": mode,
              "windows": {name: run_window(conn, days, archive, name) for name in WINDOWS}}
    verdicts = [v["primary"]["verdict"] for v in result["windows"].values()]
    result["verdict"] = "PASS" if all(v == "PASS" for v in verdicts) else "NOT SHOWN"
    return result


# ── report ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _pct(v) -> str:
    return "-" if v is None else f"{100 * v:.1f}%"


def _ci(ci) -> str:
    return "-" if not ci else f"{100 * ci[0]:.1f} to {100 * ci[1]:.1f}"


def _row(label: str, c: dict) -> str:
    w, p = c["wall"], c["placebo"]
    return (f"| {label} | {w['events']} | {w['HELD']} / {w['BROKE']} / {w['NEITHER']} / {w['CENSORED']} | "
            f"{_pct(w['rate'])} ({_ci(w['ci'])}) | {p['events']} | {_pct(p['rate'])} ({_ci(p['ci'])}) | "
            f"{_pct(c['diff'])} ({_ci(c['diff_ci'])}) | {c['sessions']} |")


HEADER = ("| cell | wall touches | held / broke / neither / censored | wall hold rate (95 %) | placebo touches "
          "(per draw) | placebo hold rate (95 %) | wall - placebo (session bootstrap 95 %) | sessions |\n"
          "|---|---|---|---|---|---|---|---|")


def markdown(result: dict) -> str:
    lines = [f"Overall verdict (weaker of the two windows): {result['verdict']}", ""]
    for wname, res in result["windows"].items():
        lines += [f"## Window: {wname} ({' / '.join(res['anchors'])})", "",
                  f"Usable marks: {sum(res['usable_marks'].values())}; skipped: {res['skipped']}", ""]
        for name, block in (("Primary (index last once a minute)", res["primary"]),
                            ("Robustness (archived minute bars, high/low touch)", res["robustness_minute_bars"])):
            if "pooled" not in block:
                continue
            lines.append(f"### {name}" + (f": verdict {block['verdict']}" if name.startswith("Primary") else ""))
            if block.get("sessions"):
                lines.append(f"Sessions: {', '.join(block['sessions'])}")
            for h in HORIZONS:
                lines += ["", f"**{h} minutes**", "", HEADER, _row("all", block["pooled"][f"h{h}"])]
                for split in ("index", "side", "phase", "oi_lead", "expiry_day"):
                    for g, cells in block[split].items():
                        lines.append(_row(f"{split}: {g}", cells[f"h{h}"]))
            lines.append("")
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True, help="the market-data snapshot store file (opened read-only)")
    ap.add_argument("--archive", type=Path, help="archive folder with <day>/minute_bars.jsonl.gz (robustness)")
    ap.add_argument("--format", choices=("md", "json"), default="md")
    args = ap.parse_args(argv)
    result = run(args.db, args.archive)
    if args.format == "json":
        print(json.dumps(result, indent=1, default=str))
    else:
        print(f"Sessions ({len(result['sessions'])}): {', '.join(result['sessions'])}")
        print(markdown(result))


if __name__ == "__main__":
    main()
