"""History views computed from the recorded Kite snapshots: Smart OI trend, Strike Buildup Lab, Price vs OI, tracker stub.

Shapes follow smart_oi_view.js, strike_lab.js and price_vs_oi.js (the original Insight UI, removed by T-901; see git history). Everything is an
aggregate of recorded snapshot rows (market_data.snapshots): nothing is interpolated or invented. Where a day, a strike
or enough history is missing the payload says INSUFFICIENT_DATA with a reason (HTTP 200) and empty series.

Definitions
- Change columns are measured from the first recorded snapshot of the session day (the same window as the confluence views).
- Smart OI (per candle)   = change in (sum PE OI - sum CE OI) over the candle, in contracts (units).
- OI trend                = cumulative change since the first snapshot of the summed CE / PE OI, in Cr (units / 1e7).
- PCR trend               = sum PE / sum CE for OI and for the day's cumulative traded volume.
- Candle volume           = option contracts traded in the candle (change of the day's cumulative CE + PE volume): indices have no volume.
- Strike set              = ATM +- N of the day's last snapshot (fixed for the whole day so the sums do not jump), or all recorded strikes.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import FastAPI, Query

from market_data import signals as sg
from market_data.chain import market_session
from market_data.options import IST, buildup
from shared.contracts import engine_bars
from shared.contracts.strikes import atm_from_strikes

DOC = "docs/OPERATIONS.md#insight-computed-analytics"


def _stamp(at: str) -> datetime:
    return datetime.fromisoformat(at)


def _head(symbol: str, day: str | None, status: str, reason: str | None, heads=None, **extra) -> dict:
    now_open = market_session()["is_market_open"]
    last = heads[-1]["at"] if heads else None
    fresh = bool(last and now_open and (datetime.now(IST) - _stamp(last)).total_seconds() <= 120)
    # T-2585 (honest data): a recorded source that is not Kite (SIMULATED sample, a REPLAY copy) keeps its own label;
    # only Kite snapshots are ever called KITE_LIVE / KITE_CLOSED, and nothing else is ever live
    stored = {str(h.get("source") or "KITE").upper() for h in heads or []}
    own = sorted(stored - {"KITE", "KITE_LIVE", "KITE_CLOSED"})   # SIMULATED wins over REPLAY by name order
    provider, label = (("KITE", "KITE_LIVE" if fresh else "KITE_CLOSED") if not own else
                       ("REPLAY" if "REPLAY" in own[-1] else own[-1].split("_")[0], own[-1]))
    return {"symbol": symbol, "trade_date": day, "provider": provider, "computed": True,
            "source": label, "status": status, "reason": reason,
            "snapshot_first": heads[0]["at"] if heads else None, "snapshot_last": last,
            "snapshots_used": len(heads or []), "timestamp": last, "definitions": DOC, **extra}


def _heads(store, symbol: str, day: str | None):
    """(day, heads, expiry, days) for one recorded session; heads are the snapshots of the last expiry (headers only: no
    option rows are read)."""
    days = store.recorded_days(symbol, 60)
    if day is None and days:
        day = days[0]
    if day not in days:
        return day, [], None, days
    heads = [h for h in store.chain_headers(symbol, [day]) if h["spot"] and h["expiry"]]
    if not heads:
        return day, [], None, days
    latest_at = max(h["at"] for h in heads)
    # The recorder keeps two expiries per minute. Use the nearest expiry at the
    # last captured minute for default history so analytics never mix weeklies.
    expiry = min(h["expiry"] for h in heads if h["at"] == latest_at)
    return day, [h for h in heads if h["expiry"] == expiry], expiry, days


def _load(store, symbol: str, day: str | None, strikes=None):
    """(day, heads, rows_by_id, expiry, days) for one recorded session, with EVERY option row of the day (or the
    strike range ``strikes``): ~30,000 rows per index by the close. A view that needs less reads less (T-4145 follow-up:
    ``_heads`` and ``store.chain_rows(ids=...)`` / ``strikes=`` / ``store.chain_totals``)."""
    day, heads, expiry, days = _heads(store, symbol, day)
    if not heads:
        return day, [], {}, None, days
    return day, heads, store.chain_rows(symbol, days=[day], expiry=expiry, strikes=strikes), expiry, days


def _rows_of(store, symbol: str, *snapshot_ids: int) -> dict:
    """{snapshot_id: rows} of just these snapshots (a few dozen legs each)."""
    return store.chain_rows(symbol, ids=list(snapshot_ids))


def _step(rows: dict):
    return sg._step(list(rows)) if rows else None


def _atm(head, rows):
    if head["atm"] is not None:
        return head["atm"]
    # T-964: the one ATM tie rule (shared.contracts.strikes.atm_from_strikes: equidistant -> higher strike), not dict order.
    return atm_from_strikes(head["spot"], rows) if rows else None


def _totals(rows: dict, keep) -> dict | None:
    got = {"ce_oi": [], "pe_oi": [], "ce_vol": [], "pe_vol": []}
    for k, v in rows.items():
        if not keep(k):
            continue
        for side, s in (("CE", "ce"), ("PE", "pe")):
            leg = v.get(side) or {}
            got[f"{s}_oi"].append(leg.get("oi"))
            got[f"{s}_vol"].append(leg.get("volume"))
    out = {k: sg._sum(v) for k, v in got.items()}
    return out if out["ce_oi"] is not None and out["pe_oi"] is not None else None


def _bucket(at: str, interval: int) -> datetime:
    """The open of the ``interval`` bucket holding a recorded stamp (IST): T-3248, the one grid owner on the IST clock."""
    return engine_bars.bucket_open(_stamp(at), interval, engine_bars.CLOCK)


def _empty(symbol, day, reason, days, **extra):
    return {**_head(symbol, day, "INSUFFICIENT_DATA", reason), "available_dates": days, **extra}


def _no_day(symbol, day, days):
    if not days:
        return f"no recorded snapshots for {symbol} (the recorder stores only INSIGHT_SNAPSHOT_SYMBOLS)"
    return f"no recorded snapshots for {symbol} on {day}; recorded days: {', '.join(days[:5])}"


# ── Smart OI ─────────────────────────────────────────────────────────────────────────────────────────────────
def smart_oi(store, symbol: str, interval: int, day: str | None, range_mode: str) -> dict:
    day, heads, expiry, days = _heads(store, symbol, day)
    if not heads:
        return _empty(symbol, day, _no_day(symbol, day, days), days, candles=[], oi_trend=[], pcr_trend=[], expiries=[],
                      interval=interval, range_mode=range_mode)
    last = _rows_of(store, symbol, heads[-1]["id"]).get(heads[-1]["id"], {})
    step = _step(last)
    atm = _atm(heads[-1], last)
    n = int(range_mode) if range_mode.isdigit() else None
    keep = (lambda k: True) if n is None or step is None or atm is None else (lambda k: abs(k - atm) <= n * step + 1e-9)
    # T-4145 follow-up: the totals of every snapshot summed by SQLite (the strike range fixed by the day's last snapshot),
    # not a dict of every option row of the day
    band = None if n is None or step is None or atm is None else (atm - n * step - 1e-6, atm + n * step + 1e-6)
    totals = store.chain_totals(symbol, day, expiry, band)
    series = [(h, totals[h["id"]]) for h in heads if h["id"] in totals]
    if not series:
        return _empty(symbol, day, "recorded snapshots carry no open interest", days, candles=[], oi_trend=[], pcr_trend=[],
                      expiries=[expiry], interval=interval, range_mode=range_mode)
    base = series[0][1]
    candles, oi_trend, pcr_trend = [], [], []
    prev = base
    buckets: list[list] = []
    for h, t in series:
        key = _bucket(h["at"], interval)
        if buckets and buckets[-1][0] == key:
            b = buckets[-1]
            b[2], b[3], b[4], b[5] = max(b[2], h["spot"]), min(b[3], h["spot"]), h["spot"], t
        else:
            buckets.append([key, h["spot"], h["spot"], h["spot"], h["spot"], t])
    for key, o, hi, lo, c, t in buckets:
        label = f"{key:%H:%M}"
        vol = None if t["ce_vol"] is None or t["pe_vol"] is None or prev["ce_vol"] is None or prev["pe_vol"] is None else \
            (t["ce_vol"] + t["pe_vol"]) - (prev["ce_vol"] + prev["pe_vol"])
        candles.append({"time": label, "open": o, "high": hi, "low": lo, "close": c, "volume": vol,
                        "smart_oi": int((t["pe_oi"] - t["ce_oi"]) - (prev["pe_oi"] - prev["ce_oi"]))})
        oi_trend.append({"time": label, "call_oi_chg": round((t["ce_oi"] - base["ce_oi"]) / 1e7, 3),
                         "put_oi_chg": round((t["pe_oi"] - base["pe_oi"]) / 1e7, 3),
                         "pe_minus_ce": round(((t["pe_oi"] - base["pe_oi"]) - (t["ce_oi"] - base["ce_oi"])) / 1e7, 3)})
        pcr_trend.append({"time": label, "oi_pcr": sg._ratio(t["pe_oi"], t["ce_oi"]), "vol_pcr": sg._ratio(t["pe_vol"], t["ce_vol"])})
        prev = t
    ks = sorted(k for k in last if keep(k))
    status, reason = ("OK", None) if len(buckets) > 1 else ("INSUFFICIENT_DATA", "only one candle recorded so far")
    return {**_head(symbol, day, status, reason, [s[0] for s in series]), "current_spot": heads[-1]["spot"], "atm_strike": atm,
            "interval": interval, "range_mode": range_mode, "expiries": [expiry], "available_dates": days,
            "strike_bounds": {"low": ks[0], "high": ks[-1], "label": f"Strikes {ks[0]:g} - {ks[-1]:g} ({len(ks)})"} if ks else {},
            "volume_basis": "option contracts traded in the candle (CE + PE)", "change_basis": "since first snapshot of the session",
            "candles": candles, "oi_trend": oi_trend, "pcr_trend": pcr_trend}


# ── Strike Buildup Lab ───────────────────────────────────────────────────────────────────────────────────────
def _materiality(store, symbol: str, day: str | None, cfg: dict | None) -> dict:
    """Thresholds for both axes (signals.materiality_for): median absolute change of the sessions before `day`."""
    return sg.materiality_for(store, symbol, cfg or sg.load_config(), exclude_day=day)


def _entries(rows: dict, first: dict, atm, step, n: int, mat: dict) -> tuple[list, int]:
    out, skipped = [], 0
    for k in sorted(rows):
        if atm is None or step is None or abs(k - atm) > n * step + 1e-9:
            continue
        for side in ("CE", "PE"):
            c = sg.side_change((first.get(k) or {}).get(side), rows[k].get(side), mat)
            f = (first.get(k) or {}).get(side) or {}
            if None in (c["ltp"], c["oi"], c["price_pct"], c["oi_chg"]) or not f.get("oi"):
                skipped += 1
                continue
            r = sg.READING.get((side, c["buildup"]))
            out.append({"strike": k, "option_type": side, "is_atm": k == atm, "ltp": c["ltp"], "price_pchange": c["price_pct"],
                        "oi": c["oi"], "oi_chg": c["oi_chg"], "oi_pchange": round(c["oi_chg"] / f["oi"] * 100, 2),
                        "volume": c["volume"], "buildup_type": c["buildup"], "sentiment_label": r[1] if r else None})
    return out, skipped


def buildup_strikes(store, symbol: str, n: int, time_str: str | None, day: str | None, cfg: dict | None = None) -> dict:
    day, heads, expiry, days = _heads(store, symbol, day)
    if not heads:
        return {**_empty(symbol, day, _no_day(symbol, day, days), days, strikes=[]), "success": True}
    mat = _materiality(store, symbol, day, cfg)
    pick = [h for h in heads if not time_str or h["at"][11:16] <= time_str] or heads[:1]
    h = pick[-1]
    held = _rows_of(store, symbol, h["id"], heads[0]["id"])   # T-4145 follow-up: the two snapshots it compares, not the day
    cur, first = held.get(h["id"], {}), held.get(heads[0]["id"], {})
    atm = _atm(h, cur)
    entries, skipped = _entries(cur, first, atm, _step(cur), n, mat)
    status, reason = ("OK", None) if entries and h["id"] != heads[0]["id"] else \
        ("INSUFFICIENT_DATA", "needs a snapshot later than the first of the session to measure price and OI change")
    if h["id"] == heads[0]["id"]:
        entries = []
    return {**_head(symbol, day, status, reason, heads[:heads.index(h) + 1]), "success": True, "spot_price": h["spot"],
            "atm_strike": atm, "time": h["at"][11:16], "expiry": expiry, "range": n, "strikes": entries,
            "skipped_contracts": skipped, "change_basis": "since first snapshot of the session", "available_dates": days,
            "buildup_materiality": mat}


def buildup_timeline(store, symbol: str, n: int, day: str | None, every: int, cfg: dict | None = None) -> dict:
    day, heads, rows, expiry, days = _load(store, symbol, day)
    if not heads:
        return {**_empty(symbol, day, _no_day(symbol, day, days), days, timeline=[])}
    mat = _materiality(store, symbol, day, cfg)
    first, timeline = rows.get(heads[0]["id"], {}), []
    for i, h in enumerate(heads[1:], start=1):
        t = _stamp(h["at"])
        if engine_bars.bucket_open(t, every, engine_bars.CLOCK) != t.replace(second=0, microsecond=0) and i != len(heads) - 1:
            continue                          # not a slot minute (a multiple of ``every`` on the IST clock), nor the last
        cur = rows.get(h["id"], {})
        atm = _atm(h, cur)
        entries, _ = _entries(cur, first, atm, _step(cur), n, mat)
        if entries:
            timeline.append({"time": h["at"][11:16], "spot_price": h["spot"], "atm_strike": atm, "strikes": entries})
    status, reason = ("OK", None) if timeline else ("INSUFFICIENT_DATA", "needs at least two snapshots in the session")
    return {**_head(symbol, day, status, reason, heads), "success": True, "expiry": expiry, "range": n, "timeline": timeline,
            "timeline_minutes": every, "available_dates": days, "buildup_materiality": mat}


# ── Price vs OI ──────────────────────────────────────────────────────────────────────────────────────────────
def price_vs_oi(store, symbol: str, strike: float | None, day: str | None, interval: int) -> dict:
    day, heads, expiry, days = _heads(store, symbol, day)
    if not heads:
        return _empty(symbol, day, _no_day(symbol, day, days), days, series=[], latest={}, available_strikes=[], expiry_dates=[],
                      spot_price=None, atm_strike=None)
    cur_last = _rows_of(store, symbol, heads[-1]["id"]).get(heads[-1]["id"], {})
    atm = _atm(heads[-1], cur_last)
    k = strike if strike is not None else atm
    available = [{"strike": s, "is_atm": s == atm} for s in sorted(cur_last)]
    if k not in cur_last:
        return {**_empty(symbol, day, f"strike {k:g} is not in the recorded window for {day}" if k is not None else "no ATM strike",
                         days, series=[], latest={}, expiry_dates=[expiry], spot_price=heads[-1]["spot"], atm_strike=atm),
                "available_strikes": available, "strike": k}
    pts, base = [], None
    # T-4145 follow-up: the one strike's legs over the day (2 rows a snapshot), not every row of the day
    rows = store.chain_rows(symbol, days=[day], expiry=expiry, strikes=(k, k))
    for h in heads:
        r = (rows.get(h["id"]) or {}).get(k)
        if not r or any((r.get(s) or {}).get(f) is None for s in ("CE", "PE") for f in ("ltp", "oi")):
            continue
        row = {"at": h["at"], "ce_price": r["CE"]["ltp"], "pe_price": r["PE"]["ltp"], "ce_oi": r["CE"]["oi"], "pe_oi": r["PE"]["oi"]}
        base = base or row
        pts.append(row)
    by_bucket: dict = {}
    for p in pts:
        by_bucket[_bucket(p["at"], interval)] = p
    series = []
    for opened, p in by_bucket.items():
        series.append({"time": f"{opened:%H:%M}", "ce_price": p["ce_price"], "pe_price": p["pe_price"], "ce_oi": p["ce_oi"],
                       "pe_oi": p["pe_oi"], "ce_oi_chg": p["ce_oi"] - base["ce_oi"], "pe_oi_chg": p["pe_oi"] - base["pe_oi"],
                       "straddle_price": round(p["ce_price"] + p["pe_price"], 2), "pcr": sg._ratio(p["pe_oi"], p["ce_oi"])})
    latest = {"straddle_price": series[-1]["straddle_price"], "pcr": series[-1]["pcr"]} if series else {}
    status, reason = ("OK", None) if len(series) > 1 else ("INSUFFICIENT_DATA", f"fewer than two points recorded for strike {k:g}")
    return {**_head(symbol, day, status, reason, heads), "success": True, "strike": k, "atm_strike": atm, "spot_price": heads[-1]["spot"],
            "interval": interval, "expiry_dates": [expiry], "available_dates": days, "available_strikes": available,
            "series": series, "latest": latest, "change_basis": "OI change since first snapshot of the session"}


def dates(store, symbol: str) -> dict:
    days = store.recorded_days(symbol, 60)
    return {**_head(symbol, days[0] if days else None, "OK" if days else "INSUFFICIENT_DATA",
                    None if days else _no_day(symbol, None, days)), "dates": days}


# T-895 / R-107 (17 Oct 2026): the placeholder paper-bot tracker routes were removed with the client fold.


def install(app: FastAPI, store, cfg: dict) -> None:
    h = cfg["history"]

    def sym(s: str) -> str:
        return s.strip().upper()

    @app.get("/api/smart-oi/trend/{symbol}")
    async def smart_oi_trend(symbol: str, interval: int = Query(5, ge=1, le=60), date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                             range_mode: str = Query("ALL", pattern=r"^(ALL|\d{1,2})$")):
        return await asyncio.to_thread(smart_oi, store, sym(symbol), interval, date, range_mode)

    @app.get("/api/smart-oi/dates/{symbol}")
    async def smart_oi_dates(symbol: str):
        return await asyncio.to_thread(dates, store, sym(symbol))

    @app.get("/api/buildup-lab/strikes/{symbol}")
    async def lab_strikes(symbol: str, range: int = Query(h["default_range"], ge=1, le=20), time_str: str | None = Query(None, pattern=r"^\d{2}:\d{2}$"),
                          trade_date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        return await asyncio.to_thread(buildup_strikes, store, sym(symbol), range, time_str, trade_date, cfg)

    @app.get("/api/buildup-lab/timeline/{symbol}")
    async def lab_timeline(symbol: str, range: int = Query(h["default_range"], ge=1, le=20), trade_date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        return await asyncio.to_thread(buildup_timeline, store, sym(symbol), range, trade_date, int(h["timeline_minutes"]), cfg)

    @app.get("/api/buildup-lab/dates/{symbol}")
    async def lab_dates(symbol: str):
        return await asyncio.to_thread(dates, store, sym(symbol))

    @app.get("/api/price-vs-oi/data/{symbol}")
    async def pvo_data(symbol: str, interval: int = Query(1, ge=1, le=60), mode: str = Query("AUTO"), strike: float | None = None,
                       trade_date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        return await asyncio.to_thread(price_vs_oi, store, sym(symbol), strike, trade_date, interval)

    @app.get("/api/price-vs-oi/dates/{symbol}")
    async def pvo_dates(symbol: str):
        return await asyncio.to_thread(dates, store, sym(symbol))

