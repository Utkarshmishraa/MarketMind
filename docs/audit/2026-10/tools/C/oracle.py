"""Independent indicator ORACLE (Agent C, audit 2026-10). Pure Python, standard library only, NO production imports.

Every function is written from the published definition (Wilder 1978, Appel, Bollinger, Pine reference scripts), not from the
production code. Inputs are plain float lists. NaN is used for 'not defined yet'.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

NAN = float("nan")
IST = timezone(timedelta(hours=5, minutes=30))


# ---------------------------------------------------------------- moving averages
def sma(x, n):
    out = [NAN] * len(x)
    for i in range(n - 1, len(x)):
        out[i] = math.fsum(x[i - n + 1:i + 1]) / n
    return out


def ema_sma_seed(x, n):
    """Convention (i): seed = SMA of the first n values; first output at index n-1."""
    out = [NAN] * len(x)
    if len(x) < n:
        return out
    a = 2.0 / (n + 1)
    cur = math.fsum(x[:n]) / n
    out[n - 1] = cur
    for i in range(n, len(x)):
        cur = cur + a * (x[i] - cur)
        out[i] = cur
    return out


def ema_first_seed(x, n):
    """Convention (ii): seed = first value (pandas ewm(span=n, adjust=False), Pine ta.ema)."""
    out = []
    a = 2.0 / (n + 1)
    for v in x:
        out.append(v if not out else out[-1] + a * (v - out[-1]))
    return out


def rma_sma_seed(x, n):
    """Wilder RMA, alpha=1/n, seed = SMA of first n values (Pine ta.rma)."""
    out = [NAN] * len(x)
    if len(x) < n:
        return out
    cur = math.fsum(x[:n]) / n
    out[n - 1] = cur
    for i in range(n, len(x)):
        cur = (cur * (n - 1) + x[i]) / n
        out[i] = cur
    return out


def rma_first_seed(x, n):
    out = []
    for v in x:
        out.append(v if not out else out[-1] + (v - out[-1]) / n)
    return out


def true_range(h, l, c):
    out = [h[0] - l[0]]
    for i in range(1, len(c)):
        out.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    return out


def atr_wilder(h, l, c, n=14):
    return rma_sma_seed(true_range(h, l, c), n)


def rsi_wilder(c, n=14):
    """Wilder RSI, SMA-seeded; first value at index n. 100 when avg loss == 0."""
    out = [NAN] * len(c)
    if len(c) <= n:
        return out
    g = [max(c[i] - c[i - 1], 0.0) for i in range(1, len(c))]
    s = [max(c[i - 1] - c[i], 0.0) for i in range(1, len(c))]
    ag, al = math.fsum(g[:n]) / n, math.fsum(s[:n]) / n

    def val(ag, al):
        if al == 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + ag / al)
    out[n] = val(ag, al)
    for i in range(n + 1, len(c)):
        ag = (ag * (n - 1) + g[i - 1]) / n
        al = (al * (n - 1) + s[i - 1]) / n
        out[i] = val(ag, al)
    return out


def rsi_cutler(c, n=14):
    out = [NAN] * len(c)
    for i in range(n, len(c)):
        g = [max(c[j] - c[j - 1], 0.0) for j in range(i - n + 1, i + 1)]
        s = [max(c[j - 1] - c[j], 0.0) for j in range(i - n + 1, i + 1)]
        ag, al = sum(g) / n, sum(s) / n
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def adx_wilder(h, l, c, n=14):
    """Wilder ADX with summed smoothing. Returns (adx list aligned to bars, +DI, -DI). First ADX at bar index 2n-1+... (see code)."""
    N = len(c)
    adx = [NAN] * N
    pdi_o = [NAN] * N
    mdi_o = [NAN] * N
    if N < 2 * n + 1:
        return adx, pdi_o, mdi_o
    tr, pdm, mdm = [], [], []
    for i in range(1, N):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    st, sp, sm = sum(tr[:n]), sum(pdm[:n]), sum(mdm[:n])
    dx = {}
    k = n - 1  # index into tr/pdm/mdm; bar index = k+1
    for k in range(n - 1, len(tr)):
        if k > n - 1:
            st = st - st / n + tr[k]
            sp = sp - sp / n + pdm[k]
            sm = sm - sm / n + mdm[k]
        pdi = 100 * sp / st if st else 0.0
        mdi = 100 * sm / st if st else 0.0
        pdi_o[k + 1], mdi_o[k + 1] = pdi, mdi
        dx[k + 1] = 100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0
    idx = sorted(dx)
    a = sum(dx[i] for i in idx[:n]) / n
    adx[idx[n - 1]] = a
    for i in idx[n:]:
        a = (a * (n - 1) + dx[i]) / n
        adx[i] = a
    return adx, pdi_o, mdi_o


def bollinger(c, n=20, k=2.0, ddof=0):
    mid, up, lo = [NAN] * len(c), [NAN] * len(c), [NAN] * len(c)
    for i in range(n - 1, len(c)):
        w = c[i - n + 1:i + 1]
        m = math.fsum(w) / n
        var = math.fsum((v - m) ** 2 for v in w) / (n - ddof)
        sd = math.sqrt(var)
        mid[i], up[i], lo[i] = m, m + k * sd, m - k * sd
    return mid, up, lo


def macd(c, fast=12, slow=26, sig=9, seed="sma"):
    """Returns (line, signal, hist). seed='sma' = TA-Lib style (EMAs SMA-seeded, signal SMA-seeded on the first sig valid line values);
    seed='first' = pandas ewm(adjust=False) on everything."""
    if seed == "first":
        ef, es = ema_first_seed(c, fast), ema_first_seed(c, slow)
        line = [a - b for a, b in zip(ef, es)]
        s = ema_first_seed(line, sig)
        return line, s, [a - b for a, b in zip(line, s)]
    ef, es = ema_sma_seed(c, fast), ema_sma_seed(c, slow)
    line = [a - b if (a == a and b == b) else NAN for a, b in zip(ef, es)]
    first = next((i for i, v in enumerate(line) if v == v), None)
    s = [NAN] * len(c)
    if first is not None and len(c) >= first + sig:
        tail = ema_sma_seed(line[first:], sig)
        s[first:] = tail
    return line, s, [a - b if (a == a and b == b) else NAN for a, b in zip(line, s)]


# ---------------------------------------------------------------- supertrend (two published variants)
def supertrend(h, l, c, period=7, mult=3.0, compare="prev"):
    """Returns (value list, direction list [+1 bullish, -1 bearish], index of first defined bar).
    compare='prev': flip tests the PREVIOUS bar's final band (original TradingView community script).
    compare='cur' : flip tests the CURRENT bar's final band (Pine built-in ta.supertrend).
    ATR = Wilder RMA, SMA-seeded (first ATR at index period-1). First bar with ATR starts the bands; initial direction bullish."""
    N = len(c)
    atr = atr_wilder(h, l, c, period)
    fu, fl, d, val = [NAN] * N, [NAN] * N, [0] * N, [NAN] * N
    start = None
    for i in range(N):
        if atr[i] != atr[i]:
            continue
        hl2 = (h[i] + l[i]) / 2
        bu, bl = hl2 + mult * atr[i], hl2 - mult * atr[i]
        if start is None:
            start = i
            fu[i], fl[i], d[i] = bu, bl, 1
        else:
            pu, pl, pc = fu[i - 1], fl[i - 1], c[i - 1]
            fu[i] = bu if (bu < pu or pc > pu) else pu
            fl[i] = bl if (bl > pl or pc < pl) else pl
            ref_u, ref_l = (pu, pl) if compare == "prev" else (fu[i], fl[i])
            if d[i - 1] == 1:
                d[i] = -1 if c[i] < ref_l else 1
            else:
                d[i] = 1 if c[i] > ref_u else -1
        val[i] = fl[i] if d[i] == 1 else fu[i]
    return val, d, start


# ---------------------------------------------------------------- VWAP
def session_key(ts):
    return ts.astimezone(IST).date()


def vwap_session(ts, h, l, c, v):
    """Cumulative typical-price VWAP reset each IST date. None-> NaN when cumulative volume is 0."""
    out, cur, pv, vol = [], None, 0.0, 0.0
    for t, hh, ll, cc, vv in zip(ts, h, l, c, v):
        k = session_key(t)
        if k != cur:
            cur, pv, vol = k, 0.0, 0.0
        pv += (hh + ll + cc) / 3.0 * vv
        vol += vv
        out.append(pv / vol if vol > 0 else NAN)
    return out


def vwap_sd_bands(ts, h, l, c, v, mult):
    """Volume-weighted std dev bands for the session (population, weights = volume)."""
    out_u, out_l, cur = [], [], None
    pv = vol = pv2 = 0.0
    for t, hh, ll, cc, vv in zip(ts, h, l, c, v):
        k = session_key(t)
        if k != cur:
            cur, pv, vol, pv2 = k, 0.0, 0.0, 0.0
        tp = (hh + ll + cc) / 3.0
        pv += tp * vv
        vol += vv
        pv2 += tp * tp * vv
        if vol > 0:
            m = pv / vol
            sd = math.sqrt(max(pv2 / vol - m * m, 0.0))
            out_u.append(m + mult * sd)
            out_l.append(m - mult * sd)
        else:
            out_u.append(NAN)
            out_l.append(NAN)
    return out_u, out_l


# ---------------------------------------------------------------- aggregation (independent of production bars.py)
def parse_ts(s):
    # '2026-07-01T09:15:00+0530'
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")


def aggregate(rows, minutes):
    """rows: list of (ts, o,h,l,c,v) 1m, sorted. Buckets anchored at 09:15 IST per day. Returns list of tuples for COMPLETE-or-partial buckets
    (partial only at the very end if the last minute is not the bucket's last minute); keeps bucket_start as ts."""
    buckets = defaultdict(list)
    for r in rows:
        t = r[0].astimezone(IST)
        mins = t.hour * 60 + t.minute - (9 * 60 + 15)
        if mins < 0 or mins >= 375:
            continue
        buckets[(t.date(), mins // minutes)].append(r)
    out = []
    for key in sorted(buckets):
        g = sorted(buckets[key], key=lambda r: r[0])
        start = datetime.combine(key[0], datetime.min.time(), IST) + timedelta(minutes=9 * 60 + 15 + key[1] * minutes)
        out.append((start, g[0][1], max(x[2] for x in g), min(x[3] for x in g), g[-1][4], sum(x[5] for x in g), len(g)))
    return out


# ---------------------------------------------------------------- OTT and AlphaTrend (ports of the public Pine scripts)
def ott(src, period=2, percent=1.4):
    """Anil Ozeksi OTT (Pine). VAR = VIDYA(period) with CMO over 9 bars. Seed: VAR[0] = src[0] (Pine nz()=0 would pin to 0)."""
    n = len(src)
    a = 2.0 / (period + 1)
    var, out, lsp, ssp, d = [], [], None, None, 1
    for i in range(n):
        ups = sum(max(src[j] - src[j - 1], 0.0) for j in range(max(1, i - 8), i + 1))
        dns = sum(max(src[j - 1] - src[j], 0.0) for j in range(max(1, i - 8), i + 1))
        cmo = abs(ups - dns) / (ups + dns) if (ups + dns) else 0.0
        prev = var[-1] if var else src[0]
        v = a * cmo * src[i] + (1 - a * cmo) * prev
        var.append(v)
        fark = v * percent * 0.01
        ls, ss = v - fark, v + fark
        lp = ls if lsp is None else lsp
        sp = ss if ssp is None else ssp
        ls = max(ls, lp) if v > lp else ls
        ss = min(ss, sp) if v < sp else ss
        d = 1 if (d == -1 and v > sp) else (-1 if (d == 1 and v < lp) else d)
        mt = ls if d == 1 else ss
        out.append(mt * (200 + percent) / 200 if v > mt else mt * (200 - percent) / 200)
        lsp, ssp = ls, ss
    return var, out


def alphatrend(h, l, c, period=14, mult=1.0):
    """KivancOzbilgic AlphaTrend, no-volume mode (RSI >= 50 test). ATR = SMA(TR, period) per the script. Seed: first line value = band."""
    tr = true_range(h, l, c)
    atr = sma(tr, period)
    rsi = rsi_wilder(c, period)
    line, prev = [NAN] * len(c), None
    for i in range(len(c)):
        if atr[i] != atr[i] or rsi[i] != rsi[i]:
            continue
        up, dn = l[i] - atr[i] * mult, h[i] + atr[i] * mult
        if rsi[i] >= 50:
            v = prev if (prev is not None and up < prev) else up
        else:
            v = prev if (prev is not None and dn > prev) else dn
        line[i], prev = v, v
    return line


# ---------------------------------------------------------------- relative volume (time of day)
def rvol_profile(minute_rows_by_day, day, sessions, min_sessions, open_min=9 * 60 + 15):
    """minute_rows_by_day: {date: [(ts, v), ...]}. Returns list[375] of mean cumulative volume at each minute offset over the last `sessions`
    days before `day` (each day contributes only offsets <= its own last minute; need >= min_sessions contributors)."""
    days = sorted(d for d in minute_rows_by_day if d < day)[-sessions:]
    cums = []
    for d in days:
        rows = minute_rows_by_day[d]
        if not any(v > 0 for _, v in rows):
            continue
        per = [0] * 375
        last = -1
        for t, v in rows:
            tt = t.astimezone(IST)
            off = tt.hour * 60 + tt.minute - open_min
            if 0 <= off < 375:
                per[off] += v
                last = max(last, off)
        cum, acc = [None] * 375, 0
        for i in range(last + 1):
            acc += per[i]
            cum[i] = acc
        cums.append(cum)
    if len(cums) < min_sessions:
        return None
    prof = []
    for i in range(375):
        vals = [x[i] for x in cums if x[i] is not None]
        prof.append(sum(vals) / len(vals) if len(vals) >= min_sessions else None)
    return prof
