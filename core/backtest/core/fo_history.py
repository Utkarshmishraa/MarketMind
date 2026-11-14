"""T-3448: the point-in-time F&O stock membership history, built from NSE F&O bhavcopy files (the same files as the monthly
list, ``backtest.tools.fo_monthly_list``, and kept in the same file, ``backtest/data/fo_list_monthly.json`` "history").

Survivorship (13 Nov 2026): the research rules took TODAY's F&O stocks for 2016-2026, so every stock crossover looked
"confirmed" until compared with a no-signal control. This module answers "which stocks were F&O stocks on date D".

Two meanings, never mixed (NSE exclusion circulars, e.g. NSE/FAOP/70954 of 24 Oct 2025: "no new expiry months; existing
contracts trade till expiry"):

* MEMBER: NSE still issued new contracts for the stock. In a day's file that is a stock holding the day's farthest
  expiry of its instrument (every member gets the new far month; a stock on its way out does not).
* TRADABLE: the stock had any live contract that day; a removed stock stays tradable until its last contract expires
  (``last_tradable_expiry``). The live app lists every stock with a live contract, so research picks on TRADABLE.

Each row: symbol, instrument (FUTSTK / OPTSTK), announced (a circular's date, else None), effective_from, effective_to
(last member day; None = still a member at the data's end), last_tradable_expiry, tradable_to, reason {in, out},
source, and a BRACKET wherever the files cannot date a change exactly (two file days with a trading day between them,
the data's first day, a continuous-series exit): the date fields hold only what a file showed, the bracket the span in
which the change happened, never an invented day. A day inside a bracket is UNCERTAIN (``History.uncertain_on``).

Sources, in order of trust: NSE circulars (``apply_circulars``: a URL, title and retrieved date each, D-004; they set a
bracketed date, they never move an exact one); NSE F&O bhavcopy files (``derive``, complete: every stock with a contract);
Kite's continuous futures store (``from_continuous``: the CURRENT F&O stocks only, so SURVIVORS ONLY: it sees a
stock's exits and re-entries but never a stock that left for good; used only where no bhavcopy file covers a date and
labelled so). SEBI/HO/MRD/MRD-PoD-2/P/CIR/2024/116 (30 Aug 2024) is a cross-check of dates after it only, never applied
backwards.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Iterable

from shared import session

FUTSTK, OPTSTK = "FUTSTK", "OPTSTK"
INSTRUMENTS = (FUTSTK, OPTSTK)
MEMBER, TRADABLE = "member", "tradable"
BHAVCOPY, CONTINUOUS = "NSE_FO_BHAVCOPY", "KITE_CONTINUOUS_SURVIVORS"
UDIFF = {"STF": FUTSTK, "STO": OPTSTK}          # FinInstrmTp, checked on the real file of 6 Nov 2026 (T-3448)
LEGACY = {"FUTSTK": FUTSTK, "OPTSTK": OPTSTK}   # INSTRUMENT of fo<DD><MON><YYYY>bhav.csv (to 5 Jul 2024)
UNVERIFIED = ("legacy F&O bhavcopy columns INSTRUMENT / SYMBOL / EXPIRY_DT / TIMESTAMP (dd-Mon-yyyy) checked on the real "
              "fo01FEB2018bhav.csv.zip, 14 Nov 2026 (T-3524); UDiFF columns TradDt / FinInstrmTp / TckrSymb / XpryDt "
              "checked on BhavCopy_NSE_FO_0_0_0_20261106_F_0000.csv.zip, 13 Nov 2026. Membership is read from each "
              "file's contracts; a month with no file is UNKNOWN")
SEBI_2024 = {"circular": "SEBI/HO/MRD/MRD-PoD-2/P/CIR/2024/116", "date": "2024-08-30",
             "url": "https://www.sebi.gov.in/legal/circulars/aug-2024/review-of-eligibility-criteria-for-entry-exit-of-"
                    "stocks-in-derivatives-segment_86373.html",
             "use": "cross-check of membership changes after its date only; never applied to an earlier date"}


# ------------------------------------------------------------------------------------------------- reading files

def _day(text: str) -> date:
    text = str(text).strip()
    for fmt, part in (("%Y-%m-%d", text[:10]), ("%d-%b-%Y", text.title())):
        try:
            return datetime.strptime(part, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable bhavcopy date {text!r}")


def day_contracts(rows: Iterable[dict], renames: dict[str, str] | None = None) -> tuple[date, dict[str, dict[str, frozenset]]]:
    """One F&O bhavcopy (UDiFF or legacy rows) -> (trade date, {instrument: {symbol (today's name): expiries}}). Index
    contracts are left out; more than one trade date refuses the file."""
    renames = renames or {}
    out: dict[str, dict[str, set]] = {i: {} for i in INSTRUMENTS}
    days: set[date] = set()
    for raw in rows:
        row = {str(k).strip(): str(v or "").strip() for k, v in raw.items() if k is not None}
        if "FinInstrmTp" in row:
            inst, sym, exp, day = UDIFF.get(row["FinInstrmTp"]), row.get("TckrSymb"), row.get("XpryDt"), row.get("TradDt")
        elif "INSTRUMENT" in row:
            inst, sym, exp, day = LEGACY.get(row["INSTRUMENT"]), row.get("SYMBOL"), row.get("EXPIRY_DT"), row.get("TIMESTAMP")
        else:
            raise ValueError(f"not an F&O bhavcopy (header {sorted(row)[:6]}...)")
        if day:
            days.add(_day(day))
        if not inst or not sym:
            continue
        held = out[inst].setdefault(renames.get(sym, sym), set())
        if exp:
            held.add(_day(exp))
    if len(days) != 1:
        raise ValueError(f"expected one trade date in a bhavcopy file, found {sorted(days)[:3]}")
    return next(iter(days)), {i: {s: frozenset(e) for s, e in by.items()} for i, by in out.items()}


# ------------------------------------------------------------------------------------------------- deriving the rows

def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def adjacent(a: date, b: date, sessions: frozenset | set | None = None) -> bool:
    """No trading day strictly between file days ``a`` and ``b``: with the exchange's ``sessions``, none of them; without,
    no day that is or may be a session by shared.session (an unlisted holiday then reads as a gap: uncertain, never
    wrongly exact)."""
    d = a + timedelta(days=1)
    while d < b:
        if (d in sessions) if sessions is not None else session.may_be_session(d):
            return False
        d += timedelta(days=1)
    return True


def derive(days: Iterable[tuple[date, dict]], sessions: set | frozenset | None = None) -> dict:
    """Rows of every stock and instrument from per-day contracts (``day_contracts``), any order, one entry per day."""
    by_day = dict(sorted(days))
    files = list(by_day)
    rows: list[dict] = []
    for inst in INSTRUMENTS:
        far = {d: max((e for ex in by_day[d][inst].values() for e in ex), default=None) for d in files}
        symbols = sorted({s for d in files for s in by_day[d][inst]})
        for sym in symbols:
            held = [by_day[d][inst].get(sym) for d in files]
            member = [bool(h) and far[d] in h for d, h in zip(files, held)]
            rows += _rows_of(sym, inst, files, held, member, sessions)
    first, last = (files[0], files[-1]) if files else (None, None)
    return {"rows": rows, "coverage": {BHAVCOPY: {"first": _iso(first), "last": _iso(last), "files": len(files),
                                                  "gaps": _gaps(files, sessions)}}}


UNKNOWN, COMPLETE, FILES_WITH_GAPS = "UNKNOWN", "COMPLETE", "FILES_WITH_GAPS"


def month_coverage(files: list[date], first_month: str, sessions: set | frozenset | None = None) -> dict[str, dict]:
    """T-3524: every month from ``first_month`` (YYYY-MM) to the last file's month: its file count and status. UNKNOWN = no
    file in the month (its days get no answer, ``History.covered``; never filled in from the files around it); COMPLETE =
    a file on every day that is or may be a session (``adjacent``'s rule); FILES_WITH_GAPS = some such days have none
    (listed: an unlisted exchange holiday reads as one, so they are a check list, not proof of a missing file)."""
    if not files:
        return {}
    have = set(files)
    last = max(files)
    y, m = (int(x) for x in first_month.split("-"))
    out: dict[str, dict] = {}
    while (y, m) <= (last.year, last.month):
        start = date(y, m, 1)
        end = min(date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1), last)
        got = sorted(d for d in have if start <= d <= end)
        if not got:
            out[f"{y:04d}-{m:02d}"] = {"files": 0, "status": UNKNOWN}
        else:
            missing, d = [], start
            while d <= end:
                if d not in have and ((d in sessions) if sessions is not None else session.may_be_session(d)):
                    missing.append(_iso(d))
                d += timedelta(days=1)
            out[f"{y:04d}-{m:02d}"] = {"files": len(got), "status": FILES_WITH_GAPS if missing else COMPLETE,
                                       **({"no_file": missing} if missing else {})}
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def rename_candidates(rows: list[dict]) -> list[dict]:
    """T-3524: a stock gone at once with open contracts (VANISHED_WITH_OPEN_CONTRACTS) and another stock of the same
    instrument first seen on the next file day: maybe a rename. UNCONFIRMED and never applied: a rename joins two names
    only with its NSE circular (``RENAMES`` of backtest.tools.fo_monthly_list, D-004)."""
    starts: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        if r.get("member_span") and r["reason"].get("in") == "INCLUDED" and r["effective_from"]:
            starts.setdefault((r["instrument"], r["effective_from"]), []).append(r["symbol"])
    out = []
    for r in rows:
        if r["reason"].get("out") != "VANISHED_WITH_OPEN_CONTRACTS" or not r["effective_to"]:
            continue
        nxt = (r["to_bracket"] or [None, r["effective_to"]])[1]
        day = date.fromisoformat(nxt) + timedelta(days=1)
        for k in range(10):               # the next file day: at most a long holiday span later
            hit = starts.get((r["instrument"], _iso(day + timedelta(days=k))))
            if hit:
                out += [{"old": r["symbol"], "new": s, "instrument": r["instrument"], "last_day": r["effective_to"],
                         "first_day": _iso(day + timedelta(days=k)), "status": "UNCONFIRMED"} for s in hit]
                break
    return out


def _gaps(files: list[date], sessions) -> list[list[str]]:
    """Spans with no file although trading days fell in them: their changes carry a bracket."""
    return [[_iso(a + timedelta(days=1)), _iso(b - timedelta(days=1))] for a, b in zip(files, files[1:]) if not adjacent(a, b, sessions)]


def _rows_of(sym, inst, files, held, member, sessions) -> list[dict]:
    out, n, k = [], len(files), 0
    source = {"kind": BHAVCOPY}
    if held[0] and not member[0]:          # already on its way out on the first file day: tradable only
        j = 0
        while j + 1 < n and held[j + 1] and not member[j + 1]:
            j += 1
        out.append({"symbol": sym, "instrument": inst, "member_span": False, "announced": None, "effective_from": None,
                    "from_bracket": None, "effective_to": None, "to_bracket": [None, _iso(files[0])],
                    "tradable_from": _iso(files[0]), "last_tradable_expiry": _iso(max(held[0])),
                    "tradable_to": _iso(max(held[0])), "tradable_to_bracket": None,
                    "reason": {"in": "IN_FO_BEFORE_DATA_START", "out": "EXCLUDED_BEFORE_DATA_START"}, "source": source})
    while k < n:
        if not member[k]:
            k += 1
            continue
        i = k
        while k + 1 < n and member[k + 1]:
            k += 1
        j = k
        row = {"symbol": sym, "instrument": inst, "member_span": True, "announced": None,
               "effective_from": _iso(files[i]), "from_bracket": None, "effective_to": None, "to_bracket": None,
               "tradable_from": _iso(files[i]), "last_tradable_expiry": None, "tradable_to": None,
               "tradable_to_bracket": None, "reason": {"in": "INCLUDED", "out": None}, "source": source}
        if i == 0:
            row["from_bracket"], row["reason"]["in"] = [None, _iso(files[0])], "IN_FO_AT_DATA_START"
        elif not adjacent(files[i - 1], files[i], sessions):
            row["from_bracket"] = [_iso(files[i - 1] + timedelta(days=1)), _iso(files[i])]
        if j < n - 1:
            row["effective_to"] = _iso(files[j])
            if not adjacent(files[j], files[j + 1], sessions):
                row["to_bracket"] = [_iso(files[j]), _iso(files[j + 1] - timedelta(days=1))]
            if held[j + 1]:                  # still listed after its last member day: a wind-down, contracts trade to expiry
                row["last_tradable_expiry"] = row["tradable_to"] = _iso(max(held[j]))
                row["reason"]["out"] = "EXCLUDED"
            else:                            # gone at once with unexpired contracts: a rename, merger or suspension
                row["tradable_to"] = _iso(files[j])
                row["tradable_to_bracket"] = row["to_bracket"]
                row["reason"]["out"] = "VANISHED_WITH_OPEN_CONTRACTS"
        out.append(row)
        k = j + 1
    return out


def from_continuous(underlying: str, segments: list[tuple[date, date]], entry_seen: bool, windup_days: int) -> list[dict]:
    """FUTSTK rows of one CURRENT F&O stock from its Kite continuous futures segments (first, last session of each; split
    at F&O holes, backtest.core.continuous). TRADABLE is exact (a bar = a live future); MEMBER ends at an unknown day up
    to ``windup_days`` before the segment's last bar (contracts trade to expiry after an exclusion): bracketed. The
    first segment's start is bracketed unless ``entry_seen`` (cash bars before it: the F&O entry is in the store)."""
    out, source = [], {"kind": CONTINUOUS, "store": f"backtest/futures_continuous/{underlying}"}
    for k, (first, last) in enumerate(segments):
        final = k == len(segments) - 1
        row = {"symbol": underlying, "instrument": FUTSTK, "member_span": True, "announced": None,
               "effective_from": _iso(first), "from_bracket": None if (k or entry_seen) else [None, _iso(first)],
               "effective_to": None if final else _iso(last),
               "to_bracket": None if final else [_iso(last - timedelta(days=windup_days)), _iso(last)],
               "tradable_from": _iso(first), "last_tradable_expiry": None, "tradable_to": None if final else _iso(last),
               "tradable_to_bracket": None,
               "reason": {"in": "RE_ENTERED" if k else ("ENTERED" if entry_seen else "IN_STORE_AT_START"),
                          "out": None if final else "LEFT_FO"},
               "source": source}
        out.append(row)
    return out


def apply_circulars(rows: list[dict], circulars: list[dict]) -> list[dict]:
    """NSE circulars set a bracketed date (D-004: each needs url, title and retrieved). An entry: symbol, action INCLUDE
    (effective_from) or EXCLUDE (effective_to and / or last_tradable_expiry), announced, optional instrument. A date
    outside the row's bracket, an exact date it contradicts, or no matching row is returned as a conflict, not applied."""
    conflicts = []
    for c in circulars:
        if not all(c.get(k) for k in ("url", "title", "retrieved")):
            conflicts.append({**c, "conflict": "no url / title / retrieved date (D-004)"})
            continue
        cite = {"kind": "NSE_CIRCULAR", "url": c["url"], "title": c["title"], "retrieved": c["retrieved"]}
        hit = False
        for r in rows:
            if r["symbol"] != c["symbol"] or (c.get("instrument") and r["instrument"] != c["instrument"]):
                continue
            ok = _set(r, c, cite)
            if ok is None:
                continue
            hit = True
            if ok is not True:
                conflicts.append({**c, "conflict": ok, "row_instrument": r["instrument"]})
        if not hit:
            conflicts.append({**c, "conflict": "no row of this symbol has a change in the circular's span"})
    return conflicts


def _inside(day: str, exact: str | None, bracket: list | None) -> bool | None:
    if bracket:
        lo, hi = bracket
        return (lo is None or lo <= day) and (hi is None or day <= hi)
    return None if exact is None else day == exact


def _set(r: dict, c: dict, cite: dict):
    """True when applied, a reason string when it contradicts this row, None when the row is not about this change."""
    if c["action"] == "INCLUDE":
        day = c["effective_from"]
        fit = _inside(day, r["effective_from"], r["from_bracket"])
        if fit is None or (not fit and _far(day, r["from_bracket"] or [r["effective_from"]])):
            return None
        if not fit:
            return f"circular date {day} outside the files' span {r['from_bracket'] or r['effective_from']}"
        r.update(effective_from=day, from_bracket=None, tradable_from=day)
    else:
        if r["effective_to"] is None and r["to_bracket"] is None:
            return None
        anchor = [a for a in (r["to_bracket"] or [r["effective_to"]]) if a]
        if c.get("effective_to"):
            if not _inside(c["effective_to"], r["effective_to"], r["to_bracket"]):
                return None if _far(c["effective_to"], anchor) else f"circular date {c['effective_to']} outside the files' span {anchor}"
            r.update(effective_to=c["effective_to"], to_bracket=None)
        elif _far(c["announced"], anchor):    # an exclusion is announced within weeks of the last new contract
            return None
        if c.get("last_tradable_expiry"):
            if r["last_tradable_expiry"] and r["last_tradable_expiry"] != c["last_tradable_expiry"]:
                return f"circular last expiry {c['last_tradable_expiry']}, the files show {r['last_tradable_expiry']}"
            r.update(last_tradable_expiry=c["last_tradable_expiry"], tradable_to=c["last_tradable_expiry"], tradable_to_bracket=None)
    r["announced"] = c.get("announced") or r["announced"]
    r["source"] = {**r["source"], "confirmed_by": [*(r["source"].get("confirmed_by") or []), cite]}
    return True


def _far(day: str, anchor: list, days: int = 40) -> bool:
    """``day`` more than ``days`` from every anchor date: the circular is about another change of this stock (a stock
    can leave and come back); 40 days is about one monthly contract's life, a matching heuristic, not a market rule."""
    d = date.fromisoformat(day)
    near = [date.fromisoformat(a) for a in anchor if a]
    return not near or min(abs((d - a).days) for a in near) > days


# ------------------------------------------------------------------------------------------------- the resolver

def _d(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


class History:
    """The rows of one file, read once. ``members_on(day)`` -> the stocks certainly in F&O that day (None when no source
    covers the day: the caller fails closed); ``uncertain_on(day)`` -> those inside a bracket; ``covered(day)`` -> the
    source that answers it (bhavcopy: complete; continuous: survivors only)."""

    def __init__(self, payload: dict) -> None:
        self.coverage = payload.get("coverage") or {}
        self.rows = payload.get("rows") or []
        self.months = payload.get("months") or {}     # T-3524: month_coverage of the bhavcopy files
        b = self.coverage.get(BHAVCOPY) or {}
        c = self.coverage.get(CONTINUOUS) or {}
        self._b = (_d(b.get("first")), _d(b.get("last")))
        self._c = (_d(c.get("first")), _d(c.get("last")))
        self._spans: dict[tuple[str, str, str], list[tuple]] = {}
        for r in self.rows:
            kind = (r.get("source") or {}).get("kind", BHAVCOPY)
            for basis in (MEMBER, TRADABLE):
                span = _span(r, basis)
                if span:
                    self._spans.setdefault((kind, r["instrument"], basis), []).append((r["symbol"], *span))
        self._memo: dict = {}

    def month_status(self, day: date) -> str | None:
        """T-3524: the bhavcopy month table's status of ``day``'s month (UNKNOWN before the table's first month too);
        None when the history carries no month table."""
        if not self.months:
            return None
        return (self.months.get(f"{day.year:04d}-{day.month:02d}") or {}).get("status", UNKNOWN)

    def covered(self, day: date) -> str | None:
        for kind, (lo, hi) in ((BHAVCOPY, self._b), (CONTINUOUS, self._c)):
            if lo and lo <= day <= hi:
                if kind == BHAVCOPY and self.month_status(day) == UNKNOWN:
                    return None           # T-3524: a month without any file is UNKNOWN, never bridged
                return kind
        return None

    def _status(self, day: date, instrument: str, basis: str):
        key = (day, instrument, basis)
        if key not in self._memo:
            kind = self.covered(day)
            if kind is None:
                self._memo[key] = None
            else:
                sure, maybe = set(), set()
                for sym, lo_in, hi_in, lo_out, hi_out in self._spans.get((kind, instrument, basis), ()):
                    if (hi_in is None or hi_in <= day) and (lo_out is None or day <= lo_out):
                        sure.add(sym)
                    elif (lo_in is None or lo_in <= day) and (hi_out is None or day <= hi_out):
                        maybe.add(sym)
                if len(self._memo) > 4096:
                    self._memo.clear()
                self._memo[key] = (frozenset(sure), frozenset(maybe - sure))
        return self._memo[key]

    def members_on(self, day: date, basis: str = TRADABLE, instrument: str = FUTSTK) -> frozenset | None:
        got = self._status(day, instrument, basis)
        return None if got is None else got[0]

    def uncertain_on(self, day: date, basis: str = TRADABLE, instrument: str = FUTSTK) -> frozenset | None:
        got = self._status(day, instrument, basis)
        return None if got is None else got[1]

    def ever(self, first: date, last: date, basis: str = TRADABLE, instrument: str = FUTSTK, sure: bool = False) -> set[str]:
        """Every stock possibly (``sure``: certainly) in F&O on some covered day of [first, last]."""
        out = set()
        for (kind, inst, b), spans in self._spans.items():
            lo, hi = self._b if kind == BHAVCOPY else self._c
            if inst != instrument or b != basis or not lo or hi < first or lo > last:
                continue
            a, z = max(first, lo), min(last, hi)
            for sym, lo_in, hi_in, lo_out, hi_out in spans:
                start, end = (hi_in, lo_out) if sure else (lo_in, hi_out)
                if sure and start is not None and end is not None and start > end:
                    continue
                if (start is None or start <= z) and (end is None or a <= end):
                    out.add(sym)
        return out


def _span(r: dict, basis: str) -> tuple | None:
    """(earliest in, surely in from, surely in to, latest in) of a row on ``basis``; None = never on that basis."""
    if basis == MEMBER and not r.get("member_span"):
        return None
    start, fb = r.get("effective_from") or r.get("tradable_from"), r.get("from_bracket")
    lo_in, hi_in = (_d(fb[0]), _d(fb[1])) if fb else (_d(start), _d(start))
    if basis == MEMBER:
        tb, end = r.get("to_bracket"), r.get("effective_to")
    elif r.get("tradable_to") or r.get("tradable_to_bracket"):
        tb, end = r.get("tradable_to_bracket"), r.get("tradable_to")
    else:
        tb, end = r.get("to_bracket"), r.get("effective_to")
    if tb:
        lo_out, hi_out = _d(tb[0]), _d(tb[1])
        if lo_out is None:                 # ended before the data: never surely in on the covered days
            lo_out = (hi_in or lo_in or date.min) - timedelta(days=1)
    else:
        lo_out = hi_out = _d(end)
    if not r.get("member_span") and basis == TRADABLE:
        lo_in = hi_in = _d(r.get("tradable_from"))
    return lo_in, hi_in, lo_out, hi_out


# ------------------------------------------------------------------------------------------------- the report

def report(history: History, have_bars: set[str] | None = None, instrument: str = FUTSTK) -> dict:
    """Stocks per year (certain on some day / only uncertain), names that left, names with no stored bars, the coverage."""
    years: dict[int, dict] = {}
    for kind, (lo, hi) in ((BHAVCOPY, history._b), (CONTINUOUS, history._c)):
        if not lo:
            continue
        for y in range(lo.year, hi.year + 1):
            a, z = max(lo, date(y, 1, 1)), min(hi, date(y, 12, 31))
            if y in years:
                continue
            got = history.ever(a, z, TRADABLE, instrument, sure=True)
            maybe = history.ever(a, z, TRADABLE, instrument) - got
            gaps = _year_gaps(history.months, a, z) if kind == BHAVCOPY else None
            years[y] = {"stocks": len(got), "uncertain_only": len(maybe), "source": kind, "complete": gaps == {},
                        "incomplete_months": gaps, "from": _iso(a), "to": _iso(z)}
    left = sorted(({"symbol": r["symbol"], "effective_to": r["effective_to"], "to_bracket": r["to_bracket"],
                    "last_tradable_expiry": r["last_tradable_expiry"], "reason": r["reason"]["out"],
                    "uncertain": bool(r["to_bracket"]), "source": r["source"]["kind"]}
                   for r in history.rows if r["instrument"] == instrument and r["reason"].get("out")),
                  key=lambda x: (x["effective_to"] or "", x["symbol"]))
    ever = {r["symbol"] for r in history.rows if r["instrument"] == instrument}
    return {"instrument": instrument, "per_year": years, "left": left, "left_count": len(left),
            "uncertain_rows": sum(1 for r in history.rows if r["from_bracket"] or r["to_bracket"] or r["tradable_to_bracket"]),
            "missing_data": sorted(ever - have_bars) if have_bars is not None else None,
            "months": month_summary(history.months), "coverage": history.coverage, "sebi_2024": SEBI_2024}


def _year_gaps(months: dict[str, dict], first: date, last: date) -> dict[str, str] | None:
    """T-3577: the months of ``first``..``last`` whose bhavcopy status is not COMPLETE (month -> UNKNOWN / FILES_WITH_GAPS;
    a month missing from the table is UNKNOWN). {} = every month complete; None = no month table, so never complete."""
    if not months:
        return None
    out, (y, m) = {}, (first.year, first.month)
    while (y, m) <= (last.year, last.month):
        key = f"{y:04d}-{m:02d}"
        status = (months.get(key) or {}).get("status", UNKNOWN)
        if status != COMPLETE:
            out[key] = status
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def month_summary(months: dict[str, dict]) -> dict:
    """T-3524: month counts per status, the UNKNOWN months, and the first month from which no later month is UNKNOWN."""
    keys = sorted(months)
    unknown = [k for k in keys if months[k]["status"] == UNKNOWN]
    after = [k for k in keys if not unknown or k > unknown[-1]]
    return {"from": keys[0] if keys else None, "to": keys[-1] if keys else None,
            "count": {s: sum(1 for k in keys if months[k]["status"] == s) for s in (COMPLETE, FILES_WITH_GAPS, UNKNOWN)},
            "unknown": unknown, "known_without_break_from": after[0] if after else None,
            "no_file_days": sum(len(months[k].get("no_file") or []) for k in keys)}


def merge(bhavcopy: dict | None, continuous_rows: list[dict] | None, continuous_span: tuple[date, date] | None) -> dict:
    """One history payload: the bhavcopy rows (complete) and the continuous rows (survivors only), each answering only the
    dates its own coverage holds (``History.covered``: bhavcopy first)."""
    out = {"rows": list((bhavcopy or {}).get("rows") or []), "coverage": dict((bhavcopy or {}).get("coverage") or {}),
           "months": dict((bhavcopy or {}).get("months") or {}),
           "meaning": {MEMBER: "NSE still issued new contracts (the day's farthest expiry held)",
                       TRADABLE: "any live contract that day (an excluded stock's contracts trade to expiry)"},
           "unverified": UNVERIFIED, "sebi_2024": SEBI_2024}
    if continuous_rows and continuous_span:
        out["rows"] += continuous_rows
        out["coverage"][CONTINUOUS] = {"first": _iso(continuous_span[0]), "last": _iso(continuous_span[1]),
                                       "label": "survivors only: today's F&O stocks' Kite continuous futures; a stock that "
                                                "left F&O for good is not in it"}
    return out
