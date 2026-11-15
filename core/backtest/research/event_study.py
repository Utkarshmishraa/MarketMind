"""T-3611 step 7: EVENT STUDIES on what the system knew at the time. RESEARCH ONLY: every row is NOT CERTIFIED and
information only; nothing here alerts, gates, sizes or orders, and nothing in the live pipeline reads it.

Pre-registered in backtest/studies/t3611_event_studies_preregistration.json (groups, windows, metrics, controls, the
decision rule), fixed before any result was read. Pure functions; the runner (backtest.event_studies) reads the stores.

Availability, never publication. ``visible_units`` walks known-before SNAPSHOTS: at each snapshot time T (a 5-minute bar
start on the NIFTY 50 clock) the AI news store's read of what it had first seen by T (aiad.news.history.known_before:
each article as the version, labels and event state available at T). A news UNIT (its event, else the lone article)
becomes visible at the first snapshot that holds it, labelled with what that snapshot held; an item whose first_seen_at
is after T is dropped here too (a store slip can never leak a later article into T). A scheduled macro release becomes
visible at the first snapshot at or after its market_events known_at (the first sight of the issuer's announcement).
published_at, the scheduled instant and any later correction never move a unit. ``latency_diagnostic`` re-measures the
same units anchored at their publication time, labelled LATENCY_DIAGNOSTIC: never graded, never a try.

Measures (``measure``): from the anchor (the close of the last bar ended by T; the previous close when T is a session
open), per window: return, MFE / MAE in the group's direction, realised volatility, volume change against the same
clock slots of earlier sessions, plus the off-market gap, the reaction latency and the reversal against the reference
window. Each unit is set against matched quiet moments (``control_moments``: the same instrument and clock time on other
forward sessions, an OK store read and no relevant news in the quiet hours before), so a row reports its excess, not its
raw move. ``grade`` scores every group x window try: below the pre-registered minimum it is INSUFFICIENT (sample sizes
shown); above it the day-clustered t (research_rules), Benjamini-Yekutieli over every registered try and the whole-search
correction (backtest.research.search_correction, T-3446) decide NO_EDGE / SMALL_EDGE / CONFIRMED. Labels only.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from bisect import bisect_left
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

PREREGISTRATION = Path(__file__).resolve().parents[1] / "studies" / "t3611_event_studies_preregistration.json"
TICKET = "T-3611"
STATUS = "NOT CERTIFIED"
TRIAL_SOURCE, TRIAL_LAYER = "EVENT_STUDY", "EVENT_STUDY_FORWARD"
INSUFFICIENT, NO_EDGE, SMALL_EDGE, CONFIRMED = "INSUFFICIENT", "NO_EDGE", "SMALL_EDGE", "CONFIRMED"
DIAGNOSTIC = "LATENCY_DIAGNOSTIC"
INDEX = "NIFTY 50"
INDEX_KEY = "INDEX:NIFTY 50"
PENDING, UNKNOWN = "PENDING", "UNKNOWN"
_DIRECTIONAL = {"POSITIVE": "LABEL_POSITIVE", "NEGATIVE": "LABEL_NEGATIVE"}


def load_preregistration(path: Path | None = None) -> dict:
    return json.loads(Path(path or PREREGISTRATION).read_text(encoding="utf-8"))


def version(prereg_bytes: bytes | None = None, source: bytes | None = None) -> str:
    """This module and the pre-registration: any change is a new version and new tries."""
    digest = hashlib.sha256()
    for part in (source if source is not None else Path(__file__).read_bytes(),
                 prereg_bytes if prereg_bytes is not None else PREREGISTRATION.read_bytes()):
        digest.update(part.replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def tries(prereg: dict) -> list[str]:
    """Every registered try: group x window (descriptive groups and controls are none)."""
    return [f"{g}|{w}" for g in prereg["groups"] for w in prereg["windows"]]


def parse_when(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


# ── what was visible when ──────────────────────────────────────────────────────────────────────────────────────────
def _labels(item: dict) -> dict | None:
    c = item.get("classification")
    return (c.get("labels") or {}) if c else None


def _instrument(items: list[dict]) -> str | None:
    """The event's own company, else NIFTY 50 for a market / macro scope, an index subject or an event reaching it."""
    for it in items:
        subject = str((it.get("event") or {}).get("subject") or "")
        if subject.startswith("SYM:") and len(subject) > 4:
            return subject[4:]
        if subject == INDEX_KEY:
            return INDEX
    for it in items:
        scope = (_labels(it) or {}).get("scope")
        links = (it.get("exposure") or {}).get("links") or []
        if scope in ("MARKET", "MACRO") or any(x.get("entity") == INDEX_KEY for x in links):
            return INDEX
    return None


def _relevant(item: dict, instrument: str) -> bool:
    key = INDEX_KEY if instrument == INDEX else f"SYM:{instrument}"
    if (item.get("event") or {}).get("subject") == key:
        return True
    if any(x.get("entity") == key for x in (item.get("exposure") or {}).get("links") or []):
        return True
    return instrument == INDEX and (_labels(item) or {}).get("scope") in ("MARKET", "MACRO")


def news_groups(items: list[dict]) -> tuple[set[str], str]:
    """The groups of one news unit from the items one snapshot held (UNSCHEDULED added later), and its label word."""
    groups = {"OFFICIAL" if any(it.get("official") or (it.get("event") or {}).get("status") == "CONFIRMED"
                                for it in items) else "REPORTED"}
    words = {PENDING if _labels(it) is None else (_labels(it).get("sentiment") or UNKNOWN) for it in items}
    contradicted = any((it.get("event") or {}).get("status") == "CONTRADICTED" for it in items)
    if contradicted or "MIXED" in words or {"POSITIVE", "NEGATIVE"} <= words:
        groups.add("CONFLICTING")
        label = "CONFLICTING"
    else:
        label = next((w for w in ("POSITIVE", "NEGATIVE", "NEUTRAL", UNKNOWN) if w in words), PENDING)
        groups.add(_DIRECTIONAL.get(label) or f"LABEL_{label}")
    if any((_labels(it) or {}).get("severity") == "HIGH" for it in items):
        groups.add("HIGH_SEVERITY")
    return groups, label


def visible_units(snapshots: list[tuple[datetime, dict]], releases: list[dict], prereg: dict) -> dict:
    """{"units": [...], "counts": {...}} from ``snapshots`` [(T, known_before body)] in time order and ``releases``
    (market_events RELEASE_PUBLISHED rows). Each unit: key, kind (NEWS / MACRO), visible_at (a snapshot T), instrument,
    groups, side per directional group, published_at (diagnostic only), first_seen_at."""
    times = [t for t, _ in snapshots]
    units: dict[str, dict] = {}
    counts = {"items_seen": 0, "dropped_first_seen_after_T": 0, "no_instrument": 0, "truncated_reads": 0,
              "releases_seen": 0, "releases_after_last_snapshot": 0, "label_pending": 0}
    for t, body in snapshots:
        if (body.get("returned") or 0) >= (body.get("limit") or 10 ** 9):
            counts["truncated_reads"] += 1
        fresh: dict[str, list[dict]] = {}
        for it in body.get("items") or []:
            seen = parse_when(it.get("first_seen_at"))
            if seen is None or seen > t:
                counts["dropped_first_seen_after_T"] += 1
                continue
            event = it.get("event") or {}
            key = f"event:{event['event_id']}" if event.get("event_id") else f"article:{it.get('article_id')}"
            if key not in units:
                fresh.setdefault(key, []).append(it)
        for key, items in fresh.items():
            counts["items_seen"] += len(items)
            groups, label = news_groups(items)
            counts["label_pending"] += label == PENDING
            instrument = _instrument(items)
            if instrument is None:
                counts["no_instrument"] += 1
            published = min(filter(None, (parse_when(i.get("published_at")) for i in items)), default=None)
            units[key] = {"key": key, "kind": "NEWS", "visible_at": t, "instrument": instrument, "groups": groups,
                          "label": label, "scope_macro": any((_labels(i) or {}).get("scope") == "MACRO" for i in items),
                          "first_seen_at": min(parse_when(i["first_seen_at"]) for i in items), "published_at": published,
                          "status": body.get("status")}
    release_group = prereg["scheduled_macro_releases"]
    overlap = timedelta(minutes=float(prereg["scheduled_overlap_minutes"]))
    macro_times = []
    for r in releases:
        group = release_group.get(str((r.get("details") or {}).get("release") or ""))
        known = parse_when(r.get("known_at"))
        if group is None or known is None:
            continue
        counts["releases_seen"] += 1
        k = bisect_left(times, known)
        if k >= len(times):
            counts["releases_after_last_snapshot"] += 1
            continue
        actual = parse_when((r.get("details") or {}).get("actual_at"))
        key = f"release:{r['details']['release']}:{r.get('date')}"
        units[key] = {"key": key, "kind": "MACRO", "visible_at": times[k], "instrument": INDEX,
                      "groups": {"SCHEDULED_MACRO", group}, "label": None, "scope_macro": True, "first_seen_at": known,
                      "published_at": actual, "status": "OK"}
        macro_times.append(times[k])
    for u in units.values():
        if u["kind"] == "NEWS" and not (u["scope_macro"] and any(abs(u["visible_at"] - m) <= overlap for m in macro_times)):
            u["groups"].add("UNSCHEDULED")
    return {"units": sorted(units.values(), key=lambda u: (u["visible_at"], u["key"])), "counts": counts}


def quiet_moments(snapshots: list[tuple[datetime, dict]], instrument: str, quiet_hours: float) -> list[datetime]:
    """Snapshot times with an OK read and no item relevant to ``instrument`` first seen in the quiet hours before."""
    span = timedelta(hours=float(quiet_hours))
    seen = sorted(s for _, body in snapshots for it in body.get("items") or []
                  if _relevant(it, instrument) and (s := parse_when(it.get("first_seen_at"))) is not None)
    out = []
    for t, body in snapshots:
        if body.get("status") != "OK":
            continue
        k = bisect_left(seen, t - span)
        if k >= len(seen) or seen[k] > t:
            out.append(t)
    return out


def control_moments(unit: dict, pool: list[datetime], draws: int, seed) -> list[datetime]:
    """``draws`` quiet moments at the unit's clock time on other sessions, seeded per unit (reproducible)."""
    v = unit["visible_at"]
    same = [t for t in pool if t.time() == v.time() and t.date() != v.date()]
    if not same:
        return []
    rng = random.Random(f"{seed}|{unit['key']}|{unit['instrument']}")
    return sorted(rng.sample(same, min(int(draws), len(same))))


# ── measuring one moment ───────────────────────────────────────────────────────────────────────────────────────────
def _sigma(bars: list, session) -> float | None:
    closes = [b.close for b in bars if b.session == session]
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 2:
        return None
    m = sum(rets) / len(rets)
    return math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1))


def _slot_volume(bars: list, session, start, end) -> float:
    return sum(b.volume for b in bars if b.session == session and start <= b.ts.time() < end)


def measure(bars: list, at: datetime, prereg: dict, next_session: Callable, side: int = 1) -> dict | None:
    """Every metric of one moment on ``bars`` (5-minute, time order). None when no bar is before or after ``at``."""
    times = [b.ts for b in bars]
    i = bisect_left(times, at)
    if i == 0 or i >= len(bars):
        return None
    anchor, first = bars[i - 1].close, bars[i]
    if not anchor:
        return None
    start_session = first.session
    off_market = bars[i - 1].session != start_session
    start = first.ts if off_market else at
    step = timedelta(minutes=int(prereg["bar_minutes"]))
    sessions = sorted({b.session for b in bars})
    before = [s for s in sessions if s < start_session][-int(prereg["volume_baseline_sessions"]):]
    sigma = _sigma(bars, sessions[sessions.index(start_session) - 1]) if sessions.index(start_session) else None
    out = {"gap": round(first.open / anchor - 1, 6) if off_market else None, "off_market": off_market, "windows": {}}

    def stats(rows: list, minutes: tuple | None) -> dict:
        closes = [first.open if off_market else anchor] + [b.close for b in rows]
        rv = math.sqrt(sum(math.log(b / a) ** 2 for a, b in zip(closes, closes[1:]) if a > 0 and b > 0))
        hi, lo = max(b.high for b in rows) / anchor - 1, min(b.low for b in rows) / anchor - 1
        vol = sum(b.volume for b in rows)
        if minutes is not None:
            base = [_slot_volume(bars, s, minutes[0], minutes[1]) for s in before]
        else:
            days = sorted({b.session for b in rows})
            vol = vol / len(days)
            base = [sum(b.volume for b in bars if b.session == s) for s in before]
        base_mean = sum(base) / len(base) if base else 0
        r = rows[-1].close / anchor - 1
        return {"return": round(r, 6), "mfe": round(hi if side > 0 else -lo, 6), "mae": round(lo if side > 0 else -hi, 6),
                "realised_vol": round(rv, 6), "volume_change": round(vol / base_mean - 1, 6) if vol and base_mean > 0 else None}

    for name, spec in prereg["windows"].items():
        if "minutes" in spec:
            end = start + timedelta(minutes=int(spec["minutes"]))
            rows = [b for b in bars[i:] if b.session == start_session and b.ts < end]
            if not rows or rows[-1].ts + step < end:
                out["windows"][name] = None     # past the close: not measured
                continue
            out["windows"][name] = stats(rows, (start.time(), end.time()))
        else:
            target = start_session
            for _ in range(int(spec["sessions"])):
                target = next_session(target)
            rows = [b for b in bars[i:] if b.session <= target]
            out["windows"][name] = stats(rows, None) if rows and rows[-1].session == target else None
    within = start + timedelta(minutes=float(prereg["latency_within_minutes"]))
    k_sigma = float(prereg["latency_sigmas"])
    out["latency_minutes"] = None
    if sigma:
        for b in bars[i:]:
            if b.session != start_session or b.ts >= within:
                break
            if abs(math.log(b.close / anchor)) >= k_sigma * sigma:
                out["latency_minutes"] = round(((b.ts + step) - start).total_seconds() / 60, 1)
                break
    ref = (out["windows"].get(prereg["reversal_reference"]) or {}).get("return")
    out["reversal"] = {name: (w["return"] * ref < 0) for name, w in out["windows"].items()
                       if w is not None and ref and name != prereg["reversal_reference"]}
    return out


# ── the study ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _summary(rows: list[dict], window: str) -> dict:
    got = [r["m"]["windows"][window] for r in rows if r["m"] and r["m"]["windows"].get(window)]

    def avg(key):
        xs = [g[key] for g in got if g.get(key) is not None]
        return round(_mean(xs), 6) if xs else None
    rev = [r["m"]["reversal"][window] for r in rows if r["m"] and window in r["m"]["reversal"]]
    return {"n": len(got), "return": avg("return"), "abs_return": round(_mean([abs(g["return"]) for g in got]), 6) if got else None,
            "mfe": avg("mfe"), "mae": avg("mae"), "realised_vol": avg("realised_vol"), "volume_change": avg("volume_change"),
            "reversal_frequency": round(sum(rev) / len(rev), 4) if rev else None, "reversal_n": len(rev)}


def _excess(unit_row: dict, window: str, kind: str, side: int) -> float | None:
    w = (unit_row["m"] or {}).get("windows", {}).get(window)
    ctl = [c["windows"][window]["return"] for c in unit_row["controls"] if c and c["windows"].get(window)]
    if w is None or not ctl:
        return None
    if kind == "directional":
        return side * w["return"] - _mean(ctl)
    return abs(w["return"]) - _mean([abs(x) for x in ctl])


def grade(results: dict, prereg: dict, search: dict | None) -> dict:
    """Each try's grade from its excess series {try: {"values", "days"}} (see ``study``) and the whole-search result."""
    from backtest.research.search_correction import benjamini_yekutieli
    from backtest.research_rules import clustered_se, day_mean, one_sided_p
    rule = prereg["decision_rule"]
    pvals, out = {}, {}
    for key, s in results.items():
        n, days = len(s["values"]), len(set(s["days"]))
        if n < int(rule["min_events"]) or days < int(rule["min_sessions"]):
            out[key] = {"grade": INSUFFICIENT, "n": n, "sessions": days, "why": f"{n} events over {days} sessions: below "
                        f"the pre-registered {rule['min_events']} events / {rule['min_sessions']} sessions"}
            pvals[key] = None
            continue
        mean, se = day_mean(s["values"], s["days"]), clustered_se(s["values"], s["days"])
        t = round(mean / se, 4) if mean is not None and se else None
        pvals[key] = one_sided_p(t)
        out[key] = {"n": n, "sessions": days, "mean_excess": mean, "t": t, "p": None if pvals[key] is None else round(pvals[key], 6)}
    q = benjamini_yekutieli(pvals, m=len(tries(prereg)))
    per = (search or {}).get("per_try") or {}
    for key, row in out.items():
        if row.get("grade") == INSUFFICIENT:
            continue
        row["by_q"] = q.get(key)
        q_key = 1.0 if q.get(key) is None else q[key]
        small = (row["mean_excess"] or 0) > 0 and (row["t"] or 0) >= float(rule["t_min"]) and q_key <= float(rule["fdr_q"])
        confirmed = small and (search or {}).get("state") == "OK" and bool(search.get("significant")) and \
            bool((per.get(key) or {}).get("beats_search"))
        row["grade"] = CONFIRMED if confirmed else SMALL_EDGE if small else NO_EDGE
    return out


def study(snapshots: list[tuple[datetime, dict]], releases: list[dict], bars_of: Callable[[str], list], prereg: dict,
          next_session: Callable, search_fn: Callable | None = None) -> dict:
    """The whole forward study: units, their measures and controls, per group x window summaries, the excess series,
    grades, the no-relevant-news control row and the latency diagnostic (never graded)."""
    seen = visible_units(snapshots, releases, prereg)
    ctl_cfg = prereg["control"]
    pools: dict[str, list] = {}
    rows, no_bars = [], 0
    for u in seen["units"]:
        bars = bars_of(u["instrument"]) if u["instrument"] else []
        if u["instrument"] and not bars:
            no_bars += 1
        sides = {g: int(spec.get("side", 1)) for g, spec in prereg["groups"].items() if g in u["groups"]}
        side = next((s for g, s in sides.items() if prereg["groups"][g]["kind"] == "directional"), 1)
        m = measure(bars, u["visible_at"], prereg, next_session, side) if bars else None
        controls = []
        if bars:
            if u["instrument"] not in pools:
                pools[u["instrument"]] = quiet_moments(snapshots, u["instrument"], ctl_cfg["quiet_hours"])
            controls = [measure(bars, t, prereg, next_session, side)
                        for t in control_moments(u, pools[u["instrument"]], ctl_cfg["draws_per_unit"], ctl_cfg["seed"])]
        diag = measure(bars, u["published_at"], prereg, next_session, side) if bars and u["published_at"] else None
        rows.append({"u": u, "m": m, "controls": [c for c in controls if c], "diag": diag})
    series, groups = {}, {}
    for g, spec in prereg["groups"].items():
        mine = [r for r in rows if g in r["u"]["groups"]]
        groups[g] = {"kind": spec["kind"], "units": len(mine), "measured": sum(1 for r in mine if r["m"]),
                     "with_controls": sum(1 for r in mine if r["controls"]), "windows": {}}
        for w in prereg["windows"]:
            vals = [(e, r["u"]["visible_at"].date().isoformat()) for r in mine
                    if (e := _excess(r, w, spec["kind"], int(spec.get("side", 1)))) is not None]
            series[f"{g}|{w}"] = {"values": [v for v, _ in vals], "days": [d for _, d in vals]}
            groups[g]["windows"][w] = {**_summary(mine, w), "excess_n": len(vals)}
        lat = [r["m"]["latency_minutes"] for r in mine if r["m"] and r["m"]["latency_minutes"] is not None]
        gaps = [r["m"]["gap"] for r in mine if r["m"] and r["m"]["gap"] is not None]
        groups[g].update({"latency_minutes_median": sorted(lat)[len(lat) // 2] if lat else None, "latency_n": len(lat),
                          "reacted_share": round(len(lat) / groups[g]["measured"], 4) if groups[g]["measured"] else None,
                          "gap_mean": round(_mean(gaps), 6) if gaps else None, "gap_n": len(gaps)})
    rule = prereg["decision_rule"]
    graded = {k: v for k, v in series.items() if len(v["values"]) >= int(rule["min_events"])
              and len(set(v["days"])) >= int(rule["min_sessions"])}
    search = None
    if graded and search_fn is not None:
        daily = {}
        for k, v in graded.items():
            per: dict[str, list] = {}
            for x, d in zip(v["values"], v["days"]):
                per.setdefault(d, []).append(x)
            daily[k] = {d: sum(xs) / len(xs) for d, xs in per.items()}
        search = search_fn(daily)
    grades = grade(series, prereg, search)
    for key, row in grades.items():
        g, w = key.split("|")
        groups[g]["windows"][w]["grade"] = row
    control_rows = [{"m": c, "controls": []} for r in rows for c in r["controls"]]
    control_row = {"units": len(control_rows), "windows": {w: _summary(control_rows, w) for w in prereg["windows"]},
                   "descriptive_only": True}
    pending = [r for r in rows if r["u"]["label"] == PENDING]
    diag = {}
    for g in prereg["groups"]:
        mine = [r for r in rows if g in r["u"]["groups"] and r["diag"]]
        lags = sorted((r["u"]["first_seen_at"] - r["u"]["published_at"]).total_seconds() / 60 for r in mine)
        diag[g] = {"units": len(mine), "first_seen_lag_minutes_median": round(lags[len(lags) // 2], 1) if lags else None,
                   "published_after_first_seen": sum(1 for x in lags if x < 0),
                   "windows": {w: _summary([{"m": r["diag"]} for r in mine], w) for w in prereg["windows"]}}
    return {"label": prereg["label"], "ticket": TICKET, "status": STATUS, "registered": prereg["registered"],
            "counts": {**seen["counts"], "units": len(rows), "no_bars": no_bars, "snapshots": len(snapshots)},
            "groups": groups, "no_relevant_news": control_row,
            "label_pending": {"units": len(pending), "descriptive_only": True},
            "search": {k: v for k, v in (search or {}).items() if k != "per_try"} or None,
            "latency_diagnostic": {"label": DIAGNOSTIC + ": anchored at publication time; never graded, never a try",
                                   "groups": diag}}


def trial_rows(prereg: dict, study_version: str, evaluated_at: str) -> list[dict]:
    """One try per group x window per version (backtest.trial_ledger; a re-run of the same version adds none)."""
    from backtest import trial_ledger
    rows = []
    for g in prereg["groups"]:
        rows += trial_ledger.study_rows_for(TICKET, f"backtest.research.event_study:{g}", [TRIAL_LAYER], evaluated_at,
                                            study_version, g, list(prereg["windows"]))
    return [{**r, "source": TRIAL_SOURCE} for r in rows]
