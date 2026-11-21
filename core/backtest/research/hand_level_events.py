"""T-4331 RESEARCH, NOT CERTIFIED: what price does at a marked level inside a session, and the trade rules built on it. Pure: arrays in,
events and trades out; no file, no clock, no network. Every number is a key of the pre-registration's ``events`` / ``trade`` blocks.

Bars are COMPLETED bars; a decision is taken at the close of a bar and filled at the open of the next one (never inside the bar).

ZONE    the owner's levels are zones: half width ``w`` = ``zone.atr`` x the bar's ATR(14) (mode ATR) or ``zone.pct`` percent of the level
        (mode PCT: 0.1, 0.25, 0.5 %, as the same level differs by 6 to 166 points between his charts). Everything below is relative to
        the zone's far edge (L -/+ w), never to the line alone.
TOUCH   a bar whose range reaches within ``w`` of the level. One EPISODE per level: a touch with no touch of that level in the
        ``episode_gap_bars`` bars before it (inside the session). ORIGIN side ``s`` = side of the previous bar's close (+1 above the
        level: the level acts as support; -1 below: resistance).
OUTCOME (a label read from the bars AFTER the touch, never a decision): within ``K`` bars, HOLD = a close back on the origin side beyond
        the zone by ``outcome_atr`` ATR before any break; BREAK = a close beyond the zone by ``outcome_atr`` ATR that the next
        ``stay_bars`` closes do not give back; CHOP = neither; INCOMPLETE = the session ends before K bars.
FADE    (reject) signal at the first of the touch bar and the next ``fade.confirm_bars - 1`` bars that closes on the origin side beyond the
        zone by ``confirm_atr`` ATR with no close beyond the level before it. Direction = ``s``.
RETEST  (break and retest) a close beyond the zone by ``confirm_atr`` ATR within ``break_bars`` bars of the touch, then within
        ``retest_bars`` bars a bar that returns to the zone (range reaches within ``w``) and closes beyond it by ``confirm_atr`` ATR;
        a close back on the origin side first cancels it. Direction = ``-s``.
CHOP-THEN-CONFIRM (the owner's own words, 21 Nov: price turns choppy at the level, then 2 or 3 same-colour candles verify the direction)
        a CHOP of ``chop_min_bars`` consecutive bars (the touch bar may be the first) whose closes stay within ``band_atr`` ATR of the
        level and whose ranges overlap, then ``m`` (2 or 3) consecutive candles of one colour (green = close above open) each closing on
        that colour's side of the level, the last closing beyond the chop's whole range (above its highest high for green, below its lowest
        low for red). Signal at the close of the m-th candle, direction = the colour; HOLD when the direction is the origin side, BREAK
        when it is the other. The watch gives up ``watch_bars`` after the touch, and when a bar before the chop closed farther than
        ``giveup_atr`` ATR from the level (price left without the pattern). Entry = next bar open; stop beyond the far side of the chop
        range by ``ctc_stop_atr`` ATR. The reading "a bar closes through the stop side" is taken as the trade's own stop (the direction is
        unknown before the confirmation).
STOP    FADE and RETEST: beyond the zone's far edge by ``stop_atr`` ATR on the side opposite to the trade. TARGET ``target_r`` x the risk (``NL``
        variants: the next level in the direction at least ``nl_min_r`` R away and at most ``nl_max_r`` R, else the R target).
EXIT    stop, target, or the last bar closing by the exit minute (the plan exit read from shared.session by the runner). A bar that holds
        both stop and target counts as the stop; a gap through a stop fills at the open. One position at a time per session. Costs: the
        futures fee schedule of the entry day (percent of the entry price) plus ``slippage_points`` per side; R = points / risk.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from shared.contracts import indicators as ind


@dataclass
class Intra:
    """One bar size's completed bars of every loaded session, with the indicators every filter reads (all causal)."""
    minutes: int
    close_ts: np.ndarray              # epoch minutes of each bar's close
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    atr: np.ndarray
    sess: np.ndarray                  # index of the bar's session in the run's session list
    first: np.ndarray                 # per session index: first bar index or -1
    last: np.ndarray                  # per session index: last bar index or -1
    last_signal: np.ndarray           # per session: the last bar index whose close is by the last-entry minute
    last_exit: np.ndarray             # per session: the last bar index whose close is by the exit minute
    ha_color: np.ndarray = None       # +1 green, -1 red Heikin Ashi candle of the bar
    ha_run: np.ndarray = None         # consecutive HA candles of that colour ending at the bar
    ha_nw_up: np.ndarray = None       # green HA candle with no lower wick
    ha_nw_dn: np.ndarray = None       # red HA candle with no upper wick
    st: dict = field(default_factory=dict)   # (period, multiplier, "15m") -> direction (+1 / -1 / 0 unknown) per bar


def build_intra(minutes: int, close_ts, o, h, l, c, sess, n_sessions: int, open_min, exit_minute: int, last_signal_minute: int,
                cfg: dict) -> Intra:
    """Arrays of completed bars (ascending) -> Intra with ATR, Heikin Ashi, and the per-session first / last / cut-off bar indexes."""
    o, h, l, c = (np.asarray(x, dtype=float) for x in (o, h, l, c))
    sess = np.asarray(sess, dtype=int)
    atr = np.array([np.nan if v is None else v for v in ind.atr(list(h), list(l), list(c), int(cfg["atr_period"]))], dtype=float)
    first, last = np.full(n_sessions, -1), np.full(n_sessions, -1)
    last_signal, last_exit = np.full(n_sessions, -1), np.full(n_sessions, -1)
    close_min = np.asarray(open_min, dtype=int) + minutes
    for i in range(len(c)):
        k = sess[i]
        if first[k] < 0:
            first[k] = i
        last[k] = i
        if close_min[i] <= last_signal_minute:
            last_signal[k] = i
        if close_min[i] <= exit_minute:
            last_exit[k] = i
    it = Intra(minutes, np.asarray(close_ts, dtype=np.int64), o, h, l, c, atr, sess, first, last, last_signal, last_exit)
    ho, hh, hl, hc = ind.heikin_ashi(list(o), list(h), list(l), list(c))
    ho, hh, hl, hc = (np.array(x, dtype=float) for x in (ho, hh, hl, hc))
    color = np.where(hc > ho, 1, np.where(hc < ho, -1, 0))
    run = np.ones(len(color), dtype=int)
    for i in range(1, len(color)):
        run[i] = run[i - 1] + 1 if color[i] == color[i - 1] and color[i] != 0 else 1
    eps = float(cfg["ha_wick_atr"]) * np.nan_to_num(atr, nan=0.0)
    it.ha_color, it.ha_run = color, run
    it.ha_nw_up = (color == 1) & (hl >= ho - eps)
    it.ha_nw_dn = (color == -1) & (hh <= ho + eps)
    return it


def add_supertrend(it: Intra, period: int, mult: float, tf: str = "15m") -> np.ndarray:
    """Supertrend direction per bar from the repo's one implementation (shared.contracts.indicators.supertrend), 0 before it is defined."""
    d = ind.supertrend(list(it.h), list(it.l), list(it.c), int(period), float(mult))[1]
    arr = np.array([0 if v is None else int(v) for v in d], dtype=int)
    it.st[(int(period), float(mult), tf)] = arr
    return arr


def map_to_base(base: Intra, other: Intra, arr: np.ndarray) -> np.ndarray:
    """``arr`` (per bar of ``other``) as seen from each bar of ``base`` at its close: the value of the last ``other`` bar closed by then."""
    idx = np.searchsorted(other.close_ts, base.close_ts, side="right") - 1
    return np.where(idx >= 0, arr[np.clip(idx, 0, None)], 0)


# --------------------------------------------------------------------------------------------------------------------------- touches
def zone_w(cfg: dict, atr_i: float, level: float) -> float:
    """The half width of a level's ZONE in price units: ``zone.mode`` ATR = ``atr`` x the bar's ATR(14); PCT = ``pct`` percent of the level.
    The owner's levels are zones (the same level read on two of his charts differs by 6 to 166 points)."""
    z = cfg["zone"]
    return float(z["pct"]) / 100.0 * level if z["mode"] == "PCT" else float(z["atr"]) * atr_i


def touch_events(it: Intra, k: int, prices: np.ndarray, cfg: dict) -> list[tuple[int, int, int]]:
    """(bar index, level index, origin side) of each touch episode of session ``k``'s bars."""
    a, b = int(it.first[k]), int(it.last[k])
    if a < 1 or len(prices) == 0:
        return []
    z = cfg["zone"]
    tol = (float(z["pct"]) / 100.0 * prices[None, :]) if z["mode"] == "PCT" else float(z["atr"]) * it.atr[a:b + 1][:, None]
    hit = (it.l[a:b + 1][:, None] <= prices[None, :] + tol) & (it.h[a:b + 1][:, None] >= prices[None, :] - tol)
    gap = int(cfg["touch"]["episode_gap_bars"][str(it.minutes)])
    cs = np.vstack([np.zeros((1, hit.shape[1]), dtype=int), np.cumsum(hit, axis=0)])
    rows = np.arange(hit.shape[0])
    recent = cs[rows] - cs[np.clip(rows - gap, 0, None)]          # touches in the `gap` bars before each bar
    start = hit & (recent == 0)
    out = []
    for i, j in zip(*np.nonzero(start)):
        side = 1 if it.c[a + i - 1] >= prices[j] else -1
        out.append((a + int(i), int(j), side))
    return out


def classify(it: Intra, t: int, level: float, s: int, b_last: int, cfg: dict) -> str:
    """HOLD / BREAK / CHOP / INCOMPLETE of the touch at bar ``t`` (a label from later bars; never a trade decision)."""
    oc = cfg["outcome"]
    kk, stay = int(oc["K"][str(it.minutes)]), int(oc["stay_bars"])
    if t + kk > b_last:
        return "INCOMPLETE"
    x = zone_w(cfg, it.atr[t], level) + float(oc["outcome_atr"]) * it.atr[t]      # beyond the zone's far edge by outcome_atr ATR
    for m in range(t, t + kk + 1):
        dist = s * (it.c[m] - level)
        if dist >= x:
            return "HOLD"
        if dist <= -x and all(s * (it.c[q] - level) < 0 for q in range(m + 1, min(m + stay, b_last) + 1)):
            return "BREAK"
    return "CHOP"


# --------------------------------------------------------------------------------------------------------------------------- signals
def fade_signal(it: Intra, t: int, level: float, s: int, limit: int, cfg: dict):
    fc = cfg["fade"]
    for m in range(t, min(t + int(fc["confirm_bars"]), limit + 1)):
        dist = s * (it.c[m] - level)
        if dist < 0:
            return None
        w = zone_w(cfg, it.atr[m], level)
        if dist >= w + float(fc["confirm_atr"]) * it.atr[m]:
            return {"i": m, "d": s, "stop": level - s * (w + float(cfg["trade"]["stop_atr"]) * it.atr[m]), "kind": "FADE"}
    return None


def retest_signal(it: Intra, t: int, level: float, s: int, limit: int, cfg: dict):
    rc = cfg["retest"]
    conf = float(rc["confirm_atr"])
    brk = None
    for b in range(t, min(t + int(rc["break_bars"][str(it.minutes)]), limit + 1)):
        if s * (it.c[b] - level) <= -(zone_w(cfg, it.atr[b], level) + conf * it.atr[b]):
            brk = b
            break
    if brk is None:
        return None
    for r in range(brk + 1, min(brk + 1 + int(rc["retest_bars"][str(it.minutes)]), limit + 1)):
        if s * (it.c[r] - level) > 0:
            return None                                        # closed back on the origin side: the break failed
        w = zone_w(cfg, it.atr[r], level)
        back = it.h[r] >= level - w if s == 1 else it.l[r] <= level + w
        if back and s * (it.c[r] - level) <= -(w + conf * it.atr[r]):
            return {"i": r, "d": -s, "stop": level + s * (w + float(cfg["trade"]["stop_atr"]) * it.atr[r]), "kind": "RETEST"}
    return None


def ctc_signal(it: Intra, t: int, level: float, s: int, m: int, limit: int, cfg: dict):
    """Chop then confirm with ``m`` same-colour candles; see the module text."""
    cc = cfg["ctc"]
    n_chop = int(cc["chop_min_bars"])
    band = max(float(cc["band_atr"]) * it.atr[t], zone_w(cfg, it.atr[t], level))      # the chop band is at least the level's zone
    giveup = float(cc["giveup_atr"]) * it.atr[t]
    for j in range(t + n_chop + m - 1, min(t + int(cc["watch_bars"][str(it.minutes)]), limit) + 1):
        conf = range(j - m + 1, j + 1)
        chop = range(j - m - n_chop + 1, j - m + 1)
        if any(abs(it.c[q] - level) > giveup for q in range(t, chop[0])):
            return None                                        # price left the level before any chop: no pattern
        d = 1 if it.c[j] > it.o[j] else -1 if it.c[j] < it.o[j] else 0
        if d == 0 or not all((1 if it.c[q] > it.o[q] else -1 if it.c[q] < it.o[q] else 0) == d and d * (it.c[q] - level) > 0 for q in conf):
            continue
        if not all(abs(it.c[q] - level) <= band and (q == chop[0] or min(it.h[q], it.h[q - 1]) > max(it.l[q], it.l[q - 1])) for q in chop):
            continue
        hi, lo = max(it.h[q] for q in chop), min(it.l[q] for q in chop)
        if (d == 1 and it.c[j] <= hi) or (d == -1 and it.c[j] >= lo):
            continue
        far = lo if d == 1 else hi
        return {"i": j, "d": d, "stop": far - d * float(cc["ctc_stop_atr"]) * it.atr[j], "kind": f"CTC{m}",
                "result": "HOLD" if d == s else "BREAK"}
    return None


def continuation(it: Intra, sig: dict, b_last: int, cfg: dict) -> str:
    """RIGHT / WRONG / NEITHER / INCOMPLETE: from the confirming close, price moves ``outcome_atr`` ATR with the direction before the same
    against it, within ``K`` bars (a bar holding both counts as WRONG). A label of the confirmation, not a trade."""
    oc = cfg["outcome"]
    kk = int(oc["K"][str(it.minutes)])
    j = sig["i"]
    if j + kk > b_last:
        return "INCOMPLETE"
    x, d, c0 = float(oc["outcome_atr"]) * it.atr[j], sig["d"], it.c[j]
    for q in range(j + 1, j + kk + 1):
        fav = d * ((it.h[q] if d == 1 else it.l[q]) - c0) >= x
        adv = d * ((it.l[q] if d == 1 else it.h[q]) - c0) <= -x
        if adv:
            return "WRONG"
        if fav:
            return "RIGHT"
    return "NEITHER"


def scan_session(it: Intra, k: int, prices: np.ndarray, ranks: np.ndarray, confs: np.ndarray, cfg: dict) -> dict:
    """Every touch episode of session ``k`` against the level set, its outcome label, and the signals of the four rules (FADE, RETEST, CTC2,
    CTC3). A signal's bar must be a bar whose close is by the last-entry minute (``last_signal``) and has a next bar to fill at."""
    events, signals = [], []
    b_last, limit = int(it.last[k]), int(it.last_signal[k])
    limit = min(limit, b_last - 1)
    for t, j, s in touch_events(it, k, prices, cfg):
        level, rank, conf = float(prices[j]), int(ranks[j]), int(confs[j])
        if np.isnan(it.atr[t]):
            continue
        ev = {"k": k, "t": t, "level": level, "rank": rank, "conf": conf, "s": s, "outcome": classify(it, t, level, s, b_last, cfg), "ctc": {}}
        sigs = [fade_signal(it, t, level, s, limit, cfg), retest_signal(it, t, level, s, limit, cfg)]
        for m in (2, 3):
            sg = ctc_signal(it, t, level, s, m, limit, cfg)
            if sg is not None:
                sg["cont"] = continuation(it, sg, b_last, cfg)
                ev["ctc"][m] = {"result": sg["result"], "cont": sg["cont"]}
            sigs.append(sg)
        for sg in sigs:
            if sg is not None and not np.isnan(it.atr[sg["i"]]):
                sg.update(k=k, level=level, rank=rank, conf=conf)
                signals.append(sg)
        events.append(ev)
    return {"events": events, "signals": signals}


# --------------------------------------------------------------------------------------------------------------------------- filters
def passes(flt: tuple | None, sig: dict, it: Intra, day_ctx: dict) -> bool:
    """The variant's filter at the signal bar, from completed bars only. ``flt``: None, ("ST", period, mult, tf, "AGREE"|"DISAGREE") or
    ("HA", "COLOR"|"RUN"|"NOWICK"|"DAILY")."""
    if flt is None:
        return True
    i, d = sig["i"], sig["d"]
    if flt[0] == "ST":
        way = day_ctx["st"][(flt[1], flt[2])][sig["k"]] if flt[3] == "D" else it.st[(flt[1], flt[2], "15m")][i]
        if way == 0:
            return False
        return (way == d) if flt[4] == "AGREE" else (way == -d)
    mode = flt[1]
    if mode == "DAILY":
        return int(day_ctx["ha"][sig["k"]]) == d
    if it.ha_color[i] != d:
        return False
    if mode == "RUN":
        return bool(it.ha_run[i] >= day_ctx["ha_run_min"])
    if mode == "NOWICK":
        return bool(it.ha_nw_up[i] if d == 1 else it.ha_nw_dn[i])
    return True


# --------------------------------------------------------------------------------------------------------------------------- trades
def walk(it: Intra, sig: dict, k: int, fee_pct: float, cfg: dict, level_prices: np.ndarray | None = None, next_level: bool = False):
    """Fill at the next bar's open and walk to the exit. Returns a trade tuple or None (no valid fill)."""
    tc = cfg["trade"]
    i0, d, stop = sig["i"] + 1, sig["d"], sig["stop"]
    end = int(it.last_exit[k])
    if i0 > end:
        return None
    slip = float(tc["slippage_points"])
    entry = float(it.o[i0]) + d * slip
    risk = d * (entry - stop)
    atr = float(it.atr[sig["i"]])
    if risk < float(tc["min_risk_atr"]) * atr:
        return None
    rr = float(tc["target_r"])
    target = entry + d * rr * risk
    if next_level and level_prices is not None and len(level_prices):
        ahead = [p for p in level_prices if d * (p - entry) >= float(tc["nl_min_r"]) * risk and d * (p - entry) <= float(tc["nl_max_r"]) * risk]
        if ahead:
            target = min(ahead) if d == 1 else max(ahead)
    hi, lo = it.h[i0:end + 1], it.l[i0:end + 1]
    stop_hit = lo <= stop if d == 1 else hi >= stop
    tgt_hit = hi >= target if d == 1 else lo <= target
    si = int(np.argmax(stop_hit)) if stop_hit.any() else 10 ** 9
    ti = int(np.argmax(tgt_hit)) if tgt_hit.any() else 10 ** 9
    if si <= ti and si < 10 ** 9:
        q = i0 + si
        px = min(float(it.o[q]), stop) if d == 1 else max(float(it.o[q]), stop)   # a gap through the stop fills at the open
        reason, ex_i = "STOP", q
    elif ti < 10 ** 9:
        q = i0 + ti
        px = max(float(it.o[q]), target) if d == 1 else min(float(it.o[q]), target)
        reason, ex_i = "TARGET", q
    else:
        px, reason, ex_i = float(it.c[end]), "TIME", end
    px -= d * slip
    gross = d * (px - entry)
    fee = fee_pct / 100.0 * entry
    return (k, sig["i"], d, entry, px, risk, gross / risk, (gross - fee) / risk, reason, sig["rank"], sig["kind"], ex_i)


def run_variant(it: Intra, signals: list[dict], kinds: tuple, ranks: tuple, flt, day_ctx: dict, fee_pct: np.ndarray, cfg: dict,
                prices_of: dict | None = None, next_level: bool = False, min_conf: int = 1) -> list[tuple]:
    """The trades of one variant: signals of ``kinds`` and ``ranks`` (and at least ``min_conf`` confirming timeframes) that pass the filter, one
    position at a time per session, in order; of two signals on one bar the stronger level first (rank + the confluence bonus)."""
    bonus = float(cfg["levels"]["confluence_rank_bonus"])
    todo = [s for s in signals if s["kind"] in kinds and s["rank"] in ranks and s["conf"] >= min_conf and passes(flt, s, it, day_ctx)]
    todo.sort(key=lambda s: (s["k"], s["i"], -(s["rank"] + bonus * (s["conf"] - 1))))
    out, cur, free = [], -1, -1
    for s in todo:
        if s["k"] != cur:
            cur, free = s["k"], -1
        if s["i"] < free:
            continue
        tr = walk(it, s, s["k"], float(fee_pct[s["k"]]), cfg, None if prices_of is None else prices_of.get(s["k"]), next_level)
        if tr is not None:
            out.append(tr)
            free = tr[11]
    return out
