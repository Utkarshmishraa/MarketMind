"""Exchange session schedule: the single reader of core/config/session_schedule.yaml (T-360, decision D-003).

Every core service asks THIS module when the market opens, when continuous trading ends for a segment, when the
official close is known and whether a day is verified. Nothing else may hard-code 15:30 / 375 minutes.

Standalone on purpose (like signal_mode.py): standard library only, no imports from orchestrator, collector,
market_data, trades or server, so every service can use it without importing another service's package.
Services that run with the mia root on PYTHONPATH ``import shared.session``; the server (whose PYTHONPATH does not
contain the mia root) loads this same file by path (see ``server/.../market_state_service.py``).

Behaviour:
  * Effective-dated eras: a date uses the era whose [valid_from, valid_to] covers it, so a replay of a session
    before 3 Aug 2026 keeps the pre-CAS timings and later sessions use the CAS timings.
  * Fail closed: a missing/unparsable file, a date with no era, a year with no verified holiday list or a pending
    special session gives state UNVERIFIED (callers stop NEW alerts and show it in health/status).
  * One trading-day answer (T-956): ``Schedule.day_state`` / ``is_trading_day`` is the only weekday / holiday rule
    in core and the server. A year the calendar does not cover is UNKNOWN (None: never open, shown as unknown); a special
    session with pending timings is SPECIAL_PENDING, NOT a trading day (False) until its times are verified. Session
    COUNTS over a span use ``may_be_session`` (an UNKNOWN weekday counts, so staleness / DTE are never under-stated).
  * Special sessions (T-1613): a ``special_sessions`` row of the schedule (a session on an otherwise closed day, e.g.
    Diwali Muhurat on Sun 8 Nov 2026) is SERVED when it is cited (verified_on, circulars, evidence rows with url, title
    and retrieved date), names all four segments and its declared ``session_span`` equals its windows. That day is then
    OPEN with the special session's OWN windows (``era_for`` returns it), so every consumer of this module (session
    clock, anchors such as ``FO.close``, history fetch bounds, session counts) uses them. A row that fails any check
    leaves its day SPECIAL_PENDING (fail closed) with the problem in ``special_problems``.
  * Breaks (T-2808): a segment may list ``breaks``, [start, end) windows strictly inside its continuous window in which
    it does not trade (the NSE DR-site Saturdays 2 Mar and 18 May 2024 traded 09:15-10:00 and 11:30-12:30,
    NSE/MSD/60677, NSE/MSD/61893). ``continuous`` stays [first open, last close), so open / close / anchors answer as
    before; ``in_continuous`` is False inside a break, ``session_minutes`` leaves the breaks out and
    ``continuous_windows`` gives the trading windows. A segment without breaks answers exactly as before.
  * Day-aware session times (F1, 24 Oct 2026): ``era_for`` / ``window`` / ``open_time`` / ``close_time`` and every other
    "times of this day" method answer None (``in_continuous`` False) on a day that is not a verified trading day
    (WEEKEND, HOLIDAY, SPECIAL_PENDING, UNKNOWN), so a caller can never see a session on a Saturday. The times of the
    ERA of a date are asked for explicitly: ``era_of(day)`` or ``any_day=True`` (replays of recorded bars, contract
    instants, fetch bounds, config times through ``resolve_time``).
  * ``check_observed`` compares observed last-bar times with the schedule and returns contradictions
    (data-contradicts-schedule alert), which is how an unannounced or missed change is caught within a day.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time as _time
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

IST = timezone(timedelta(hours=5, minutes=30), "IST")


class SystemClock:
    """T-2167: the one real clock of every service (it was two: ideas.clock.RealClock and the supervisor's
    SystemClock). The ideas engine reads it through its seam (``ideas.clock``, where a sandbox or a test installs a
    ManualClock instead); a service off the engine path (trades' supervisor) passes ``SYSTEM_CLOCK`` itself."""
    label = "LIVE"

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return _time.monotonic()

    def epoch(self) -> float:
        return _time.time()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


SYSTEM_CLOCK = SystemClock()
SEGMENTS = ("CM_CAS", "CM_NONCAS", "FO", "INDEX")
# T-4042: Schedule.segment_phase answers; SEGMENT_WORDS names a segment on screen (segments_text)
SEGMENT_PHASES = ("unknown", "no_session", "before_open", "pre_open", "continuous", "break", "closing_auction",
                  "post_close", "closed")
SEGMENT_WORDS = {"CM_CAS": "Stocks", "CM_NONCAS": "Other stocks", "FO": "F&O", "INDEX": "Index"}
SCHEDULE_ENV = "MM_SESSION_SCHEDULE_FILE"
DEFAULT_PATH = Path(__file__).resolve().parents[1] / "config" / "session_schedule.yaml"

OPEN, HOLIDAY, WEEKEND, UNVERIFIED = "OPEN", "HOLIDAY", "WEEKEND", "UNVERIFIED"
# T-956: the one trading-day answer (``Schedule.day_state`` / ``is_trading_day``) adds two states to OPEN / HOLIDAY /
# WEEKEND: SPECIAL_PENDING (a special session whose timings are not yet verified: NOT a trading day until they are)
# and UNKNOWN (no verified holiday list or schedule era covers the day: never "open", never "closed").
SPECIAL_PENDING, UNKNOWN = "SPECIAL_PENDING", "UNKNOWN"
_PENDING_REASON = "special session {} has timings pending"


class ScheduleError(ValueError):
    pass


# --- minimal YAML subset reader (block maps, block lists, flow lists of scalars, quoted scalars, comments) -----
def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def _split_flow(text: str) -> list[str]:
    parts, cur, quote = [], "", None
    for ch in text:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return [p.strip() for p in parts]


def _scalar(text: str) -> Any:
    s = text.strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [_scalar(p) for p in _split_flow(inner)] if inner else []
    if s.startswith('"') and s.endswith('"') and len(s) >= 2:
        return json.loads(s)
    if s.startswith("'") and s.endswith("'") and len(s) >= 2:
        return s[1:-1].replace("''", "'")
    if s in ("", "~", "null", "Null", "NULL"):
        return None
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?\d+\.\d*", s):
        return float(s)
    if s[0] in "{&*!|>%@`":
        raise ScheduleError(f"unsupported YAML construct: {s[:30]!r}")
    return s


_KEY = re.compile(r"^([A-Za-z0-9_.\-]+):(?:\s+(.*))?$")


def parse_yaml_subset(text: str) -> Any:
    lines = []
    for raw in text.splitlines():
        body = _strip_comment(raw).rstrip()
        if not body.strip():
            continue
        if "\t" in body[: len(body) - len(body.lstrip())]:
            raise ScheduleError("tabs are not allowed for indentation")
        lines.append((len(body) - len(body.lstrip(" ")), body.strip()))
    if not lines:
        return None
    value, i = _block(lines, 0, lines[0][0])
    if i != len(lines):
        raise ScheduleError(f"unexpected indentation near: {lines[i][1][:40]!r}")
    return value


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _block(lines, i, indent):
    if _is_item(lines[i][1]):
        return _sequence(lines, i, indent)
    return _mapping(lines, i, indent)


def _sequence(lines, i, indent):
    out = []
    while i < len(lines) and lines[i][0] == indent and _is_item(lines[i][1]):
        item = lines[i][1][1:].strip()
        if not item:
            if i + 1 >= len(lines) or lines[i + 1][0] <= indent:
                out.append(None)
                i += 1
            else:
                val, i = _block(lines, i + 1, lines[i + 1][0])
                out.append(val)
        elif _KEY.match(item) and not item.startswith(("\"", "'", "[")):
            sub = [(indent + 2, item)]
            j = i + 1
            while j < len(lines) and lines[j][0] > indent:
                sub.append(lines[j])
                j += 1
            val, k = _mapping(sub, 0, indent + 2)
            if k != len(sub):
                raise ScheduleError(f"bad list item near: {item[:40]!r}")
            out.append(val)
            i = j
        else:
            out.append(_scalar(item))
            i += 1
    return out, i


def _mapping(lines, i, indent):
    out: dict = {}
    while i < len(lines) and lines[i][0] == indent and not _is_item(lines[i][1]):
        m = _KEY.match(lines[i][1])
        if not m:
            raise ScheduleError(f"expected 'key: value' near: {lines[i][1][:40]!r}")
        key, rest = m.group(1), m.group(2)
        if key in out:
            raise ScheduleError(f"duplicate key {key!r}")
        i += 1
        if rest is not None and rest.strip():
            out[key] = _scalar(rest)
        elif i < len(lines) and lines[i][0] > indent:
            out[key], i = _block(lines, i, lines[i][0])
        elif i < len(lines) and lines[i][0] == indent and _is_item(lines[i][1]):
            out[key], i = _sequence(lines, i, indent)
        else:
            out[key] = None
    if i < len(lines) and lines[i][0] > indent:
        raise ScheduleError(f"unexpected indentation near: {lines[i][1][:40]!r}")
    return out, i


# --- schedule model -----------------------------------------------------------------------------------------
def _hm(value: Any) -> time:
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value):
        raise ScheduleError(f"time must be a quoted 'HH:MM' string, got {value!r}")
    return time(int(value[:2]), int(value[3:]))


def _day(value: Any) -> date:
    if not isinstance(value, str):
        raise ScheduleError(f"date must be a quoted 'YYYY-MM-DD' string, got {value!r}")
    return date.fromisoformat(value)


def _window(value: Any) -> tuple[time, time]:
    if not (isinstance(value, list) and len(value) == 2):
        raise ScheduleError(f"window must be [start, end], got {value!r}")
    start, end = _hm(value[0]), _hm(value[1])
    if not start < end:
        raise ScheduleError(f"window start must be before end: {value!r}")
    return start, end


def _minutes(a: time, b: time) -> int:
    return (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)


def _breaks(value: Any, continuous: tuple[time, time], label: str) -> tuple[tuple[time, time], ...]:
    """T-2808: a segment's ``breaks`` (a list of [start, end) windows), each strictly inside ``continuous``, in order
    and not touching each other, so every trading window between them is at least one minute long."""
    if not isinstance(value, list) or not value:
        raise ScheduleError(f"{label}: breaks must be a non-empty list of [start, end] windows, got {value!r}")
    out = tuple(_window(w) for w in value)
    edge = continuous[0]
    for start, end in out:
        if not (edge < start and end < continuous[1]):
            raise ScheduleError(f"{label}: break {start:%H:%M}-{end:%H:%M} must lie inside the continuous window "
                                f"{continuous[0]:%H:%M}-{continuous[1]:%H:%M}, after the previous break")
        edge = end
    return out


def trading_windows(seg: dict) -> list[tuple[time, time]]:
    """T-2808: the [start, end) windows a segment trades in: its continuous window less its breaks (one window when it
    has none)."""
    start, end = seg["continuous"]
    out = []
    for b0, b1 in seg.get("breaks") or ():
        out.append((start, b0))
        start = b1
    out.append((start, end))
    return out


@dataclass(frozen=True)
class Era:
    id: str
    valid_from: date
    valid_to: date | None
    verified_on: str | None
    sources: tuple[str, ...]
    circulars: tuple[str, ...]
    index_option_expiry_instant: time
    segments: dict
    special: bool = False                          # T-1613: a one-day special session, not an effective-dated era
    name: str = ""
    span: tuple[time, time] | None = None          # special session only: earliest pre-open .. latest trading end
    unvalidated: tuple[str, ...] = ()              # T-1546: dated notes on values the primary source does not state
    # T-3595: the pricing instant of a STOCK option expiring on a day of the era (its settlement price is the
    # underlying's, not the index's); None: the era does not state it, so a stock option's expiry fails closed
    stock_option_expiry_instant: time | None = None

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)

    def option_expiry_instant(self, *, index: bool) -> time | None:
        return self.index_option_expiry_instant if index else self.stock_option_expiry_instant


@dataclass(frozen=True)
class DayStatus:
    day: date
    state: str                     # OPEN | HOLIDAY | WEEKEND | UNVERIFIED
    reasons: tuple[str, ...]
    era_id: str | None
    sources: tuple[str, ...] = ()

    @property
    def verified(self) -> bool:
        return self.state != UNVERIFIED

    def as_dict(self) -> dict:
        return {"date": self.day.isoformat(), "state": self.state, "verified": self.verified,
                "reasons": list(self.reasons), "era": self.era_id, "sources": list(self.sources)}


def _parse_segment(body: dict, label: str) -> dict:
    """One segment's windows and close facts (an NSE segment of an era, or a BSE derivatives era, T-3543)."""
    body = body or {}
    seg = {"continuous": _window(body.get("continuous"))}
    if body.get("breaks") is not None:   # T-2808: no trading in these windows (two-window sessions)
        seg["breaks"] = _breaks(body["breaks"], seg["continuous"], label)
    for key in ("preopen", "auction", "postclose", "frozen"):
        if body.get(key) is not None:
            seg[key] = _window(body[key])
    # T-1546: expiring_index_continuous_end = trading end of an EXPIRING index derivative on its expiry day
    # (FO, from 7 Dec 2026, SEBI CAS review para 4.2.4); absent in older eras (the FO continuous end applies)
    for key in ("official_close_known_at", "trade_modification_end", "expiring_index_continuous_end"):
        if body.get(key) is not None:
            seg[key] = _hm(body[key])
    seg["close_method"] = body.get("close_method")
    seg["auction_phases"] = {k: _window(v) for k, v in (body.get("auction_phases") or {}).items()}
    # T-1543: the F&O futures pre-open call auction phases (order entry, limit only, random close, matching,
    # buffer) from 7 Sep 2026 (NSE/FAOP/74970); absent in older eras
    seg["preopen_phases"] = {k: _window(v) for k, v in (body.get("preopen_phases") or {}).items()}
    return seg


def _parse_segments(segs: dict, label: str) -> dict:
    unknown = set(segs) - set(SEGMENTS)
    if unknown:
        raise ScheduleError(f"{label}: unknown segments {sorted(unknown)}")
    parsed = {name: _parse_segment(body, f"{label} {name}") for name, body in segs.items()}
    missing = set(SEGMENTS) - set(parsed)
    if missing:
        raise ScheduleError(f"{label}: missing segments {sorted(missing)}")
    return parsed


def _parse_era(raw: dict) -> Era:
    parsed = _parse_segments(raw.get("segments") or {}, f"era {raw.get('id')}")
    valid_to = raw.get("valid_to")
    era = Era(id=str(raw.get("id") or ""), valid_from=_day(raw.get("valid_from")),
              valid_to=_day(valid_to) if valid_to is not None else None,
              verified_on=raw.get("verified_on"), sources=tuple(raw.get("sources") or ()),
              circulars=tuple(raw.get("circulars") or ()),
              index_option_expiry_instant=_hm(raw.get("index_option_expiry_instant")), segments=parsed,
              unvalidated=tuple(str(u) for u in raw.get("unvalidated") or ()),
              stock_option_expiry_instant=_hm(raw["stock_option_expiry_instant"])
              if raw.get("stock_option_expiry_instant") is not None else None)
    if not era.id:
        raise ScheduleError("era without id")
    if era.valid_to is not None and era.valid_to < era.valid_from:
        raise ScheduleError(f"era {era.id}: valid_to before valid_from")
    return era


def era_json(era: Era) -> dict:
    """An era in the session_schedule.yaml shape (HH:MM strings), for the web client (T-1641)."""
    hm = lambda t: t.strftime("%H:%M")           # noqa: E731
    segments = {}
    for name, seg in era.segments.items():
        out: dict = {}
        for key, value in seg.items():
            if key == "breaks":   # T-2808: a list of windows
                out[key] = [[hm(w[0]), hm(w[1])] for w in value]
            elif isinstance(value, tuple):
                out[key] = [hm(value[0]), hm(value[1])]
            elif isinstance(value, time):
                out[key] = hm(value)
            elif isinstance(value, dict):
                if value:
                    out[key] = {k: [hm(w[0]), hm(w[1])] for k, w in value.items()}
            elif value is not None:
                out[key] = value
        segments[name] = out
    body = {"id": era.id, "valid_from": era.valid_from.isoformat(),
            "valid_to": era.valid_to.isoformat() if era.valid_to else None, "verified_on": era.verified_on,
            "sources": list(era.sources), "circulars": list(era.circulars),
            "index_option_expiry_instant": hm(era.index_option_expiry_instant), "segments": segments}
    if era.unvalidated:
        body["unvalidated"] = list(era.unvalidated)
    if era.special:
        body.update({"special": True, "name": era.name, "session_span": [hm(era.span[0]), hm(era.span[1])]})
    return body


def _trading_end(seg: dict) -> time:
    return seg["auction"][1] if "auction" in seg else seg["continuous"][1]


def session_span(segments: dict) -> tuple[time, time]:
    """[earliest pre-open / continuous start, latest end of continuous trading, closing auction or trade modification]
    over all segments: the span a special session occupies (the change freeze holds it, T-1613)."""
    starts = [min(s["continuous"][0], s["preopen"][0]) if "preopen" in s else s["continuous"][0]
              for s in segments.values()]
    ends = [_trading_end(s) for s in segments.values()]
    ends += [s["trade_modification_end"] for s in segments.values() if s.get("trade_modification_end")]
    return min(starts), max(ends)


def _parse_special(raw: dict, eras: tuple[Era, ...]) -> Era:
    """T-1613: one cited special session -> a one-day Era with its own windows. Raises ScheduleError when anything
    is missing (the caller keeps the day SPECIAL_PENDING). The close facts it does not state (official close time,
    close method, option expiry instant) are taken from the covering era ONLY where the special session ends trading
    at the same time as that era (same closing mechanism); anything else must be stated in the row."""
    sid = str(raw.get("id") or "")
    day = _day(raw.get("date"))
    if not sid:
        raise ScheduleError(f"special session on {day.isoformat()} without id")
    if not raw.get("verified_on") or not raw.get("circulars"):
        raise ScheduleError(f"special session {sid}: verified_on and circulars are required")
    evidence = raw.get("evidence") or []
    if not evidence or any(not (isinstance(e, dict) and str(e.get("url") or "").startswith("https://")
                                and e.get("title") and e.get("retrieved")) for e in evidence):
        raise ScheduleError(f"special session {sid}: every evidence row needs an https url, a title and a retrieved date")
    base = next((e for e in eras if e.covers(day)), None)
    if base is None:
        raise ScheduleError(f"special session {sid}: no era covers {day.isoformat()}")
    segments = _parse_segments(raw.get("segments") or {}, f"special session {sid}")
    for name, seg in segments.items():
        known = base.segments[name]
        if _trading_end(seg) == _trading_end(known):
            for key in ("official_close_known_at", "close_method"):
                if seg.get(key) is None and known.get(key) is not None:
                    seg[key] = known[key]
    if raw.get("index_option_expiry_instant") is not None:
        expiry_instant = _hm(raw["index_option_expiry_instant"])
    elif segments["INDEX"].get("official_close_known_at") == base.segments["INDEX"].get("official_close_known_at"):
        expiry_instant = base.index_option_expiry_instant
    else:
        raise ScheduleError(f"special session {sid}: index_option_expiry_instant is required (index close differs)")
    # T-3595: a stock option's instant is stated in the row, else the era's when the F&O-stock close is the era's; else
    # None (no option expires on a special session, shared.session.expiry_day; a stock expiry there fails closed)
    if raw.get("stock_option_expiry_instant") is not None:
        stock_instant = _hm(raw["stock_option_expiry_instant"])
    elif segments["CM_CAS"].get("official_close_known_at") == base.segments["CM_CAS"].get("official_close_known_at"):
        stock_instant = base.stock_option_expiry_instant
    else:
        stock_instant = None
    span = session_span(segments)
    declared = _window(raw.get("session_span"))
    if declared != span:
        raise ScheduleError(f"special session {sid}: session_span {raw.get('session_span')} does not match its "
                            f"windows ({span[0]:%H:%M}-{span[1]:%H:%M})")
    return Era(id=sid, valid_from=day, valid_to=day, verified_on=str(raw["verified_on"]),
               sources=tuple(str(e["url"]) for e in evidence), circulars=tuple(raw.get("circulars") or ()),
               index_option_expiry_instant=expiry_instant, segments=segments, special=True,
               name=str(raw.get("name") or sid), span=span, stock_option_expiry_instant=stock_instant)


def _parse_specials(rows: list, eras: tuple[Era, ...]) -> tuple[dict, dict]:
    """(ISO date -> served special Era, ISO date -> why a listed special session is not served)."""
    served: dict = {}
    problems: dict = {}
    for raw in rows or []:
        if not isinstance(raw, dict):
            raise ScheduleError("special_sessions rows must be mappings")
        day = _day(raw.get("date")).isoformat()        # an unreadable date invalidates the whole file (fail closed)
        if day in served or day in problems:
            raise ScheduleError(f"two special sessions on {day}")
        try:
            served[day] = _parse_special(raw, eras)
        except (ScheduleError, ValueError, KeyError, TypeError, AttributeError) as exc:
            problems[day] = str(exc)
    return served, problems


# ---- BSE equity derivatives (BFO), T-3543 -------------------------------------------------------------------------
@dataclass(frozen=True)
class BseEra:
    """One dated BSE derivatives schedule (session_schedule.yaml bse_derivatives.eras): its one segment's windows."""
    id: str
    valid_from: date
    valid_to: date
    verified_on: str
    circulars: tuple[str, ...]
    sources: tuple[str, ...]
    segment: dict
    unvalidated: tuple[str, ...] = ()              # T-3555: dated notes on values the BSE sources do not restate

    def covers(self, day: date) -> bool:
        return self.valid_from <= day <= self.valid_to


def _evidence(rows: Any, label: str) -> tuple[str, ...]:
    if not rows or any(not (isinstance(e, dict) and str(e.get("url") or "").startswith("https://")
                            and e.get("title") and e.get("retrieved")) for e in rows):
        raise ScheduleError(f"{label}: every evidence row needs an https url, a title and a retrieved date")
    return tuple(str(e["url"]) for e in rows)


def _parse_bse(raw: Any) -> tuple[tuple[BseEra, ...], dict]:
    """(BSE eras, year -> BSE holiday ISO dates) of the ``bse_derivatives`` block; ((), {}) when absent. ScheduleError
    when a row lacks its source or dates, eras overlap, or an era reaches a year without a verified BSE holiday list."""
    if not raw:
        return (), {}
    if not isinstance(raw, dict) or raw.get("exchange") != "BSE":
        raise ScheduleError("bse_derivatives: a mapping with exchange BSE")
    holidays: dict = {}
    for row in raw.get("holiday_years") or []:
        year = row.get("year") if isinstance(row, dict) else None
        if not isinstance(year, int) or year in holidays or not row.get("verified_on"):
            raise ScheduleError("bse_derivatives.holiday_years: one row per year, with verified_on")
        _evidence(row.get("evidence"), f"bse_derivatives holidays {year}")
        days = {_day(d).isoformat() for d in row.get("holidays") or []}
        if any(not d.startswith(f"{year}-") for d in days):
            raise ScheduleError(f"bse_derivatives holidays {year}: a date of another year")
        holidays[year] = frozenset(days)
    eras = []
    for row in raw.get("eras") or []:
        eid = str((row or {}).get("id") or "")
        if not eid or not row.get("verified_on") or not row.get("circulars") or row.get("valid_to") is None:
            raise ScheduleError(f"bse_derivatives era {eid or '?'}: id, valid_to, verified_on and circulars required")
        era = BseEra(id=eid, valid_from=_day(row.get("valid_from")), valid_to=_day(row["valid_to"]),
                     verified_on=str(row["verified_on"]), circulars=tuple(row["circulars"]),
                     sources=_evidence(row.get("evidence"), f"bse_derivatives era {eid}"),
                     segment=_parse_segment(row, f"bse_derivatives era {eid}"),
                     unvalidated=tuple(str(u) for u in row.get("unvalidated") or ()))
        if era.valid_to < era.valid_from:
            raise ScheduleError(f"bse_derivatives era {eid}: valid_to before valid_from")
        missing = [y for y in range(era.valid_from.year, era.valid_to.year + 1) if y not in holidays]
        if missing:
            raise ScheduleError(f"bse_derivatives era {eid}: no verified BSE holiday list for {missing}")
        eras.append(era)
    eras.sort(key=lambda e: e.valid_from)
    for a, b in zip(eras, eras[1:]):
        if a.valid_to >= b.valid_from:
            raise ScheduleError(f"bse_derivatives eras {a.id} and {b.id} overlap")
    return tuple(eras), holidays


@dataclass
class Schedule:
    eras: tuple[Era, ...] = ()
    holidays: dict = field(default_factory=dict)        # year -> set of ISO dates (verified years only)
    pending_special: frozenset = frozenset()
    holiday_sources: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    path: str = ""
    special: dict = field(default_factory=dict)            # T-1613: ISO date -> served special session (Era)
    special_problems: dict = field(default_factory=dict)   # ISO date -> why a listed special session is not served
    bse_eras: tuple = ()                                   # T-3543: BSE derivatives eras (bse_derivatives.eras)
    bse_holidays: dict = field(default_factory=dict)       # T-3543: year -> BSE holiday ISO dates (verified years)
    bse_problems: tuple[str, ...] = ()                     # T-3543: why the bse_derivatives block is not served

    # ---- BSE equity derivatives (T-3543) ----
    def bse_fo_day_state(self, day: date) -> str:
        """OPEN / WEEKEND / HOLIDAY of the BSE derivatives segment on ``day``, or UNKNOWN: a year without a verified
        BSE holiday list, or a day with an NSE special session (served or pending; no BSE special session is
        modelled, so such a day is never assumed open or closed at BSE)."""
        iso = day.isoformat()
        if iso in self.special or iso in self.pending_special or iso in self.special_problems:
            return UNKNOWN
        if day.weekday() >= 5:
            return WEEKEND
        if day.year not in self.bse_holidays:
            return UNKNOWN
        return HOLIDAY if iso in self.bse_holidays[day.year] else OPEN

    def bse_fo_era(self, day: date) -> BseEra | None:
        """The BSE derivatives era covering ``day`` whether or not it trades (None: no BSE source read for it)."""
        return next((e for e in self.bse_eras if e.covers(day)), None)

    def bse_fo_window(self, day: date, phase: str = "continuous") -> tuple[time, time] | None:
        """[start, end) of a phase of the BSE derivatives session of ``day``; None when the day is not an OPEN BSE day,
        no BSE era covers it, or the era does not state the phase."""
        era = self.bse_fo_era(day)
        if era is None or self.bse_fo_day_state(day) != OPEN:
            return None
        return era.segment.get(phase)

    # ---- lookups ----
    def coverage(self, today: date, warn_days: int = 30) -> dict:
        """T-766 (C-08): how far ahead the verified holiday calendar reaches. NSE publishes next year's list around
        December; until it is added (from the circular, D-004) every later day is UNVERIFIED and fails closed, so the
        operator is warned from ``warn_days`` before that happens (from 1 December for a calendar ending 31 December;
        NSE published the 2026 list on 12 Dec 2025, NSE/CMTR/71775). Pure: no clock of its own."""
        years = sorted(y for y in self.holidays if isinstance(y, int))
        last = date(years[-1], 12, 31) if years else None
        if last is None or today > last or today.year not in self.holidays:
            return {"state": "BLOCK", "through": last.isoformat() if last else None, "days_left": None,
                    "detail": f"{today.year} holiday list is missing: trading days are not verified and no new alerts are sent "
                              f"(add {today.year} from the NSE circular)"}
        days = (last - today).days
        if days <= warn_days:   # T-3373: 31 Dec - 30 days = 1 Dec, so the warning starts on 1 December
            return {"state": "WARN", "through": last.isoformat(), "days_left": days,
                    "detail": f"{last.year + 1} holiday list is missing: from 1 Jan {last.year + 1} no new alerts until it is added "
                              f"({days} days left; add {last.year + 1} from the NSE circular)"}
        return {"state": "OK", "through": last.isoformat(), "days_left": days, "detail": f"holiday calendar verified through {last.isoformat()}"}

    def special_session(self, day: date) -> Era | None:
        """T-1613: the served special session on ``day`` (its own windows), or None."""
        return self.special.get(day.isoformat())

    def session_span(self, day: date) -> tuple[time, time] | None:
        """T-1613: [start, end) a special session occupies on ``day`` (Muhurat 8 Nov 2026: 14:05-15:50); None on any
        other day (a regular session's protected window is each caller's policy)."""
        sp = self.special_session(day)
        return sp.span if sp else None

    def era_of(self, day: date) -> Era | None:
        """The TIMES OF THE ERA (F1, 24 Oct 2026): the served special session of ``day`` or the effective-dated era whose
        [valid_from, valid_to] covers the date, WHETHER OR NOT the day trades. Only for callers that need an era's
        timings of a date on purpose: a replay / backtest of recorded bars (the bars prove the session; a year before
        the first verified holiday list is UNKNOWN), a contract instant (an expiry), fetch bounds, a config time
        (``resolve_time``), configuration display. Never use it to decide the market is in session (``era_for``)."""
        sp = self.special.get(day.isoformat())
        if sp is not None:
            return sp
        for era in self.eras:
            if era.covers(day):
                return era
        return None

    def era_for(self, day: date, *, any_day: bool = False) -> Era | None:
        """The SESSION of ``day`` (F1, 24 Oct 2026): the era whose timings apply because ``day`` is a verified trading
        day (``day_state`` OPEN); None on a WEEKEND, HOLIDAY, SPECIAL_PENDING or UNKNOWN day (fail closed: no session
        times on a day that does not trade or cannot be verified). Every day-time method below (window, open_time,
        close_time, last_bar_open, session_minutes, trading_window, day_bar_end, official_close_known_at,
        minutes_before_close, in_continuous) answers through it. ``any_day=True``: the times of the era (``era_of``)."""
        if any_day:
            return self.era_of(day)
        return self.era_of(day) if self.day_state(day) == OPEN else None

    def _seg(self, day: date, segment: str, any_day: bool = False) -> dict | None:
        if segment not in SEGMENTS:
            raise ValueError(f"unknown segment {segment!r}")
        era = self.era_for(day, any_day=any_day)
        return era.segments[segment] if era else None

    def window(self, day: date, segment: str, phase: str = "continuous", *,
               any_day: bool = False) -> tuple[time, time] | None:
        """[start, end) of a phase of ``day``'s session, or None (not a verified trading day, no era, phase not
        defined). ``any_day``: the era's phase for the date whether or not it trades (``era_of``)."""
        seg = self._seg(day, segment, any_day)
        return seg.get(phase) if seg else None

    def open_time(self, day: date, segment: str, *, any_day: bool = False) -> time | None:
        w = self.window(day, segment, any_day=any_day)
        return w[0] if w else None

    def close_time(self, day: date, segment: str, *, any_day: bool = False) -> time | None:
        """End (exclusive) of CONTINUOUS trading for the segment on that day (None: no session that day)."""
        w = self.window(day, segment, any_day=any_day)
        return w[1] if w else None

    def contract_close_time(self, day: date, expiry: date | None, *, index: bool, any_day: bool = False) -> time | None:
        """T-1546: end of continuous trading of ONE F&O contract on ``day``: the FO continuous end, except on the
        contract's expiry day for an index derivative when the era states an earlier stop (from 7 Dec 2026 expiring
        index contracts stop at 15:30 while F&O trades to 15:45, SEBI CAS review para 4.2.4). Stock derivatives trade
        to the FO end on expiry day too (para 4.2.5). None: no session that day."""
        seg = self._seg(day, "FO", any_day)
        if seg is None:
            return None
        if index and expiry is not None and expiry == day and seg.get("expiring_index_continuous_end"):
            return seg["expiring_index_continuous_end"]
        return seg["continuous"][1]

    def last_bar_open(self, day: date, segment: str, *, any_day: bool = False) -> time | None:
        """Open time of the last continuous-session 1-minute bar."""
        c = self.close_time(day, segment, any_day=any_day)
        return (datetime.combine(day, c) - timedelta(minutes=1)).time() if c else None

    def session_minutes(self, day: date, segment: str, *, any_day: bool = False) -> int | None:
        """Minutes of continuous trading on ``day`` (T-2808: its breaks left out)."""
        windows = self.continuous_windows(day, segment, any_day=any_day)
        return sum(_minutes(*w) for w in windows) if windows else None

    def continuous_windows(self, day: date, segment: str, *, any_day: bool = False) -> list[tuple[time, time]] | None:
        """T-2808: the [start, end) windows of continuous trading on ``day``: one on a normal day (``window``), two on a
        DR-site Saturday; None when there is no session (as ``window``)."""
        seg = self._seg(day, segment, any_day)
        return trading_windows(seg) if seg else None

    def trading_window(self, day: date, *, any_day: bool = False) -> tuple[time, time] | None:
        """[earliest continuous open, latest end of continuous trading or closing auction] over all segments: the
        span in which a user's fill can be valid (CAS era 09:15-15:40: F&O trades to 15:40; pre-CAS 09:15-15:30)."""
        era = self.era_for(day, any_day=any_day)
        if era is None:
            return None
        starts, ends = [], []
        for seg in era.segments.values():
            starts.append(seg["continuous"][0])
            ends.append(seg["continuous"][1])
            if "auction" in seg:
                ends.append(seg["auction"][1])
        return min(starts), max(ends)

    def day_bar_end(self, day: date, *, any_day: bool = False) -> time | None:
        """End of the last phase that trades on ``day`` over all segments (continuous, closing auction, CM post-close
        session): until then the day's volume can still change (CAS era: CM post-close 15:50-16:00). None: no session."""
        era = self.era_for(day, any_day=any_day)
        if era is None:
            return None
        return max(max(_trading_end(s), s["postclose"][1]) if "postclose" in s else _trading_end(s)
                   for s in era.segments.values())

    def official_close_known_at(self, day: date, segment: str, *, any_day: bool = False) -> time | None:
        seg = self._seg(day, segment, any_day)
        return seg.get("official_close_known_at") if seg else None

    def index_option_expiry_instant(self, day: date) -> time | None:
        """A CONTRACT fact of the era (the pricing instant of an index option expiring on ``day``), so it reads the
        times of the era (``era_of``): a listed expiry in a year whose holiday list is not out yet still prices."""
        era = self.era_of(day)
        return era.index_option_expiry_instant if era else None

    def option_expiry_instant(self, day: date, *, index: bool) -> time | None:
        """T-3595: the pricing instant of an option expiring on ``day``: the index one for an index option, the era's
        stock one for a stock option (``index_option_expiry_instant`` alone gave every stock option the index time).
        None when no era covers the day or the era does not state the stock instant (the caller fails closed)."""
        era = self.era_of(day)
        return era.option_expiry_instant(index=index) if era else None

    def at(self, day: date, t: time | None) -> datetime | None:
        return datetime.combine(day, t, IST) if t is not None else None

    def in_continuous(self, ts: datetime, segment: str) -> bool:
        """True while ``segment`` trades continuously at ``ts`` (T-2808: False inside a break)."""
        ist = ts.astimezone(IST) if ts.tzinfo else ts
        windows = self.continuous_windows(ist.date(), segment)
        if not windows:
            return False
        t = ist.time().replace(tzinfo=None)
        return any(w[0] <= t < w[1] for w in windows)

    def segment_phase(self, ts: datetime, segment: str) -> str:
        """T-4042 (17 Nov 2026, 15:25: "Market data Late · 10 min" while stock ticks rightly stopped at the CM_CAS
        continuous close 15:15 and F&O traded on): the phase ``segment`` is in at ``ts``, from its own windows of the
        day's session. One of SEGMENT_PHASES: ``unknown`` (the day is not verified: fail closed, never open or closed),
        ``no_session`` (weekend, holiday, a pending special session), ``before_open``, ``pre_open``, ``continuous``,
        ``break`` (T-2808), ``closing_auction`` (continuous trading has ended, the segment's closing auction runs: CM_CAS
        15:15-15:35 in the CAS era, NSE/CMTR/73362), ``post_close`` and ``closed``. A feed of a segment that is not
        ``continuous`` can not be late; the caller judges a feed only in its own segment's continuous phase."""
        ist = ts.astimezone(IST) if ts.tzinfo else ts.replace(tzinfo=IST)
        day, t = ist.date(), ist.time().replace(tzinfo=None)
        state = self.day_state(day)
        if state == UNKNOWN:
            return "unknown"
        seg = self._seg(day, segment)
        if seg is None:
            return "no_session"
        windows = trading_windows(seg)
        if t < windows[0][0]:
            pre = seg.get("preopen")
            return "pre_open" if pre and pre[0] <= t < pre[1] else "before_open"
        if any(w[0] <= t < w[1] for w in windows):
            return "continuous"
        if t < windows[-1][1]:
            return "break"
        for phase, key in (("closing_auction", "auction"), ("post_close", "postclose")):
            w = seg.get(key)
            if w and w[0] <= t < w[1]:
                return phase
        return "closed"

    def segment_end(self, day: date, segment: str) -> time | None:
        """T-4042: end of the segment's last trading phase on ``day`` (its closing auction when it has one, else its
        continuous close); None when the day has no session (as ``close_time``)."""
        seg = self._seg(day, segment)
        return _trading_end(seg) if seg else None

    def minutes_before_close(self, day: date, segment: str, minutes: int, *, any_day: bool = False) -> time | None:
        """Anchor helper: e.g. 'last new entry = 30 minutes before the F&O stock continuous close'."""
        c = self.close_time(day, segment, any_day=any_day)
        return (datetime.combine(day, c) - timedelta(minutes=int(minutes))).time() if c else None

    # ---- verification ----
    def status(self, day: date) -> DayStatus:
        reasons = list(self.errors)
        era = self.era_of(day)
        if era is not None and era.special:
            pass                                     # T-1613: cited and complete by construction (_parse_special)
        elif era is None:
            reasons.append(f"no session schedule row covers {day.isoformat()}")
        elif not era.verified_on or not era.sources:
            reasons.append(f"schedule era {era.id} has no verified_on/sources")
        if day.year not in self.holidays:
            reasons.append(f"holiday calendar not verified for {day.year}")
        if day.isoformat() in self.pending_special:
            reasons.append(_PENDING_REASON.format(day.isoformat()))
        era_id = era.id if era else None
        sources = (era.sources if era else ()) + self.holiday_sources
        if reasons:
            return DayStatus(day, UNVERIFIED, tuple(reasons), era_id, sources)
        if era is not None and era.special:
            return DayStatus(day, OPEN, (), era_id, sources)
        if day.weekday() >= 5:
            return DayStatus(day, WEEKEND, (), era_id, sources)
        if day.isoformat() in self.holidays[day.year]:
            return DayStatus(day, HOLIDAY, (), era_id, sources)
        return DayStatus(day, OPEN, (), era_id, sources)

    def day_state(self, day: date) -> str:
        """T-956: THE trading-day answer every core service and the server use (no other module decides weekday/holiday).

        OPEN, WEEKEND, HOLIDAY on a verified day; SPECIAL_PENDING when the only gap is a special session whose timings
        are pending (decision: NOT a trading day until the times are verified from the exchange circular, D-004);
        UNKNOWN for a day no verified holiday list / schedule era covers (decision: fail closed, shown as unknown,
        never "open"; the T-766 coverage warning asks for next year's NSE list 30 days ahead)."""
        st = self.status(day)
        if st.state != UNVERIFIED:
            return st.state
        if st.reasons == (_PENDING_REASON.format(day.isoformat()),):
            return SPECIAL_PENDING
        return UNKNOWN

    def is_trading_day(self, day: date) -> bool | None:
        """True on an OPEN day, False on a WEEKEND / HOLIDAY / SPECIAL_PENDING day, None when UNKNOWN (callers fail
        closed: no new alerts, the day is shown as unknown)."""
        state = self.day_state(day)
        return None if state == UNKNOWN else state == OPEN

    def may_be_session(self, day: date) -> bool:
        """For COUNTS of sessions over a span (days to expiry, staleness, the previous session, audit snapshots), where
        under-counting is the risk: a trading day, or an UNKNOWN day that is a weekday not in a known holiday list
        (documented approximation, T-597 / D-22). Never used to say the market is open."""
        answer = self.is_trading_day(day)
        return answer if answer is not None else may_be_session(day, self.closed_days(), self)

    def closed_days(self) -> set[str]:
        """ISO dates known not to be sessions: every verified holiday plus pending special sessions (T-956)."""
        out = set(self.pending_special)
        for days in self.holidays.values():
            out |= set(days)
        return out

    def with_calendar(self, calendar: dict | None) -> "Schedule":
        """This schedule with the holiday calendar replaced by an already-loaded market_calendar.json dict (data
        injected by a service or a test); the rule stays this module's."""
        years, pending, sources, errors = parse_calendar(calendar if isinstance(calendar, dict) else {})
        kept = tuple(e for e in self.errors if not e.startswith("holiday"))
        return Schedule(eras=self.eras, holidays=years,
                        pending_special=_pending(pending, self.special, self.special_problems),
                        holiday_sources=sources or self.holiday_sources, errors=kept + tuple(errors), path=self.path,
                        special=self.special, special_problems=self.special_problems)

    def session_days(self) -> dict:
        """T-1641: this reader's answer for every day of the newest ``SESSION_DAYS_YEARS`` verified calendar years, for the web client (it applies no
        calendar rule of its own): ``days`` ISO date -> day_state, ``special`` ISO date -> the served special session's
        era (its own windows). Written to config/session_days.json by ``python shared/session.py --write``."""
        days: dict = {}
        years = sorted(y for y in self.holidays if isinstance(y, int))
        # T-2496: the past years in market_calendar.json serve the backtest; the client gets the newest two only
        for year in years[-SESSION_DAYS_YEARS:]:
            day = date(year, 1, 1)
            while day.year == year:
                days[day.isoformat()] = self.day_state(day)
                day += timedelta(days=1)
        special = {iso: era_json(era) for iso, era in sorted(self.special.items()) if iso in days}
        return {"generated_by": "python core/shared/session.py write (T-1641); do not edit by hand",
                "inputs": ["config/session_schedule.yaml", "config/market_calendar.json"],
                "days": days, "special": special}

    def health(self, now: datetime | None = None) -> dict:
        now_ist = (now or SYSTEM_CLOCK.now()).astimezone(IST)
        st = self.status(now_ist.date())
        era = self.era_of(now_ist.date())          # the era's facts, shown with the day's state (not a session claim)
        out = st.as_dict()
        out.update({"schedule_file": self.path, "new_alerts_allowed": st.state != UNVERIFIED,
                    "verified_on": era.verified_on if era else None,
                    "circulars": list(era.circulars) if era else [],
                    "unvalidated": list(era.unvalidated) if era else []})
        if era is not None and era.special:
            out["special_session"] = {"id": era.id, "name": era.name,
                                      "span": [era.span[0].strftime("%H:%M"), era.span[1].strftime("%H:%M")]}
        problem = self.special_problems.get(now_ist.date().isoformat())
        if problem:
            out["special_session_problem"] = problem
        if era:
            out["segments"] = {name: {"continuous": [s["continuous"][0].strftime("%H:%M"),
                                                     s["continuous"][1].strftime("%H:%M")],
                                      "close_method": s.get("close_method"),
                                      **({"breaks": [[b[0].strftime("%H:%M"), b[1].strftime("%H:%M")]
                                                     for b in s["breaks"]]} if s.get("breaks") else {})}
                               for name, s in era.segments.items()}
        return out

    def check_observed(self, observations: Iterable[dict], tolerance_minutes: int = 0) -> list[dict]:
        """Data-vs-schedule monitor. Each observation: {symbol, segment, date (date|ISO), last_bar_open
        ('HH:MM'|time)} and optionally ``bars`` (count of continuous-session 1m bars). Returns one HIGH
        contradiction per observation whose last bar (or bar count) disagrees with that day's schedule.
        A bar AFTER the scheduled close, or a full-day series ending early, both mean the schedule (or the data)
        is wrong; neither is ever 'fixed' silently."""
        out = []
        for ob in observations:
            day = ob["date"] if isinstance(ob["date"], date) else date.fromisoformat(str(ob["date"]))
            seg = ob.get("segment") or "CM_CAS"
            last = ob["last_bar_open"]
            last = last if isinstance(last, time) else _hm(str(last))
            expected = self.last_bar_open(day, seg)
            base = {"severity": "HIGH", "code": "DATA_CONTRADICTS_SCHEDULE", "symbol": ob.get("symbol"),
                    "segment": seg, "date": day.isoformat()}
            if expected is None:
                state = self.day_state(day)
                reason = ("no schedule row for this date" if self.era_of(day) is None
                          else f"bars on a day with no verified session ({state})")
                out.append({**base, "reason": reason, "day_state": state,
                            "observed_last_bar": last.strftime("%H:%M"), "expected_last_bar": None})
                continue
            diff = _minutes(expected, last)
            if abs(diff) > int(tolerance_minutes):
                era = self.era_for(day)
                out.append({**base, "observed_last_bar": last.strftime("%H:%M"),
                            "expected_last_bar": expected.strftime("%H:%M"), "era": era.id if era else None,
                            "reason": ("bars after the scheduled continuous close" if diff > 0
                                       else "series ends before the scheduled continuous close")})
                continue
            bars = ob.get("bars")
            want = self.session_minutes(day, seg)
            if bars is not None and want is not None and int(bars) > want:
                out.append({**base, "observed_bars": int(bars), "expected_bars": want,
                            "reason": "more 1m bars than the scheduled continuous session"})
        return out


_ANCHOR = re.compile(r"^(CM_CAS|CM_NONCAS|FO|INDEX)\.(open|close|official_close)(?:\s*([+-])\s*(\d{1,3})m)?$")


def is_anchor(value: Any) -> bool:
    return isinstance(value, str) and bool(_ANCHOR.match(value.strip()))


def resolve_time(value: Any, day: date, schedule: Schedule | None = None) -> time | None:
    """A config time: either a fixed 'HH:MM' (a policy literal) or a schedule anchor such as 'FO.close',
    'CM_CAS.close-30m' or 'CM_CAS.official_close+5m', resolved in the ERA of ``day`` (``Schedule.era_of``: a config
    value's clock time whether or not ``day`` trades; F1: a caller that acts on it asks ``is_trading_day`` /
    ``day_state`` / ``quiet_since`` first). None when no era covers the date (callers fail closed). Raises
    ScheduleError for anything else."""
    text = str(value).strip()
    m = _ANCHOR.match(text)
    if not m:
        return _hm(text)
    sched = schedule or load()
    seg, what, sign, mins = m.groups()
    base = {"open": sched.open_time, "close": sched.close_time,
            "official_close": sched.official_close_known_at}[what](day, seg, any_day=True)
    if base is None:
        return None
    delta = int(mins or 0) * (-1 if sign == "-" else 1)
    return (datetime.combine(day, base) + timedelta(minutes=delta)).time()


def session_open_at(day: date, segment: str = "CM_CAS", schedule: Schedule | None = None, *,
                    any_day: bool = False) -> datetime | None:
    """T-492: IST datetime of the continuous-session open of ``segment`` on ``day`` (09:15 in every era so far).
    None when ``day`` has no session (F1: not a verified trading day, or no era; callers fail closed).
    ``any_day``: the era's open for the date (a replay of recorded bars)."""
    sched = schedule or load()
    return sched.at(day, sched.open_time(day, segment, any_day=any_day))


_GRID_OPEN: dict = {}   # (id(schedule), day, segment) -> (schedule, open): a replay asks for the same day per bar


def grid_open(day: date, segment: str = "CM_CAS", schedule: Schedule | None = None) -> time:
    """T-2607 / T-2613: the anchor of ``day``'s intraday bar grid and of a replay's "as of the open" cut-off: the
    continuous open of ``segment`` from this schedule (the era's times for the date, a special session's own on its
    day). A date no era covers takes the nearest era's open (a grid, not a session claim); no schedule at all fails
    closed (ValueError). The one rule for market-data's bar grid and the backtest engine (was a literal in each)."""
    sched = schedule or load()
    key = (id(sched), day, segment)
    hit = _GRID_OPEN.get(key)
    if hit is not None and hit[0] is sched:
        return hit[1]
    opened = sched.open_time(day, segment, any_day=True)
    if opened is None:
        eras = sorted(sched.eras, key=lambda e: abs((e.valid_from - day).days) if getattr(e, "valid_from", None) else 0)
        opened = next((w[0] for e in eras if (w := (e.segments.get(segment) or {}).get("continuous"))), None)
    if opened is None:
        raise ValueError("no session schedule: the intraday bar grid of this day is unknown")
    if len(_GRID_OPEN) > 8192:
        _GRID_OPEN.clear()
    _GRID_OPEN[key] = (sched, opened)
    return opened


def bar_grid_anchor(day: date, segment: str = "CM_CAS", schedule: Schedule | None = None) -> time:
    """T-4121: the anchor of Kite's intraday 5m / 15m / 60m candle grid on ``day``: the continuous open of the REGULAR
    era covering the date (09:15 in every era so far), a special session left out. Unlike ``grid_open`` a served
    special session does not move it: whether Kite anchors a special session's candles (Muhurat 8 Nov 2026, open
    14:20) on its own open or on the regular grid is unverified (audit F5), so the collector keeps the regular grid
    and reports an off-grid open (collector.bars.grid_note). A date no era covers takes the nearest era's open (a grid,
    not a session claim); no schedule at all fails closed (ValueError)."""
    sched = schedule or load()
    era = next((e for e in sched.eras if e.covers(day)), None)
    if era is None and sched.eras:
        era = min(sched.eras, key=lambda e: abs((e.valid_from - day).days))
    window = (era.segments.get(segment) or {}).get("continuous") if era is not None else None
    if window is None:
        raise ValueError("no session schedule: the intraday candle grid of this day is unknown")
    return window[0]


def fetch_start(day: date, segment: str = "CM_CAS", schedule: Schedule | None = None) -> datetime:
    """T-492: lower bound for a history fetch of ``day``: the era's open of the segment, or 00:00 IST when no era
    covers the date (a wider fetch bound never invents an open; nothing trades before the real open). A bound, not a
    session claim, so it reads the times of the era (a day that did not trade simply returns no bars)."""
    return session_open_at(day, segment, schedule, any_day=True) or datetime.combine(day, time(0, 0), IST)


def fetch_end(day: date, schedule: Schedule | None = None) -> datetime:
    """T-492: upper bound for a history fetch of ``day``: the end of the era's trading window over all segments
    (CAS era 15:40 = F&O close; pre-CAS 15:30), or 23:59 IST when no era covers the date (times of the era, as
    ``fetch_start``)."""
    sched = schedule or load()
    window = sched.trading_window(day, any_day=True)
    return datetime.combine(day, window[1] if window else time(23, 59), IST)


def option_expiry_at(expiry: date, schedule: Schedule | None = None, *, index: bool | None) -> datetime:
    """Pricing instant of an option expiring on ``expiry`` (variance clock end; settlement value fixed by the close).
    ``index``: True for an index option, False for a stock option (T-3595: the era's stock_option_expiry_instant);
    T-3597: no default, every caller states which (shared.contracts.kite_names.option_is_index), and None (the
    contract's underlying is unknown) raises. Raises ScheduleError when the schedule does not state it (fail closed,
    never a guessed time)."""
    if index is None:
        raise ScheduleError(f"index or stock option unknown for the expiry {expiry.isoformat()}: no expiry instant")
    t = (schedule or load()).option_expiry_instant(expiry, index=index)
    if t is None:
        kind = "index" if index else "stock"
        raise ScheduleError(f"no session schedule row states the {kind} option expiry instant of {expiry.isoformat()}")
    return datetime.combine(expiry, t, IST)


# T-2849 (live 5 Nov: Trades "12 sessions left", System "13 trading days counting today" for one expiry): the words
# of the ONE sessions-to-expiry count (trading_sessions_to_expiry) every screen shows next to the number.
SESSIONS_TO_EXPIRY_BASIS = "trading sessions after today, the expiry day counted"


def trading_sessions_to_expiry(day: date, expiry: date, schedule: Schedule | None = None,
                               holidays: dict | set | None = None) -> int:
    """T-597 (decision D-22): NSE trading sessions from ``day`` to ``expiry``. T-2849: the one count every screen shows
    (Trades' carried option, System's coming expiries), labelled ``SESSIONS_TO_EXPIRY_BASIS``.

    Convention (expert panel, docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md §0): the entry day is
    NOT counted and the expiry day IS counted, i.e. the number of trading days d with ``day < d <= expiry``. For a
    Tuesday weekly: Wed = 4, Thu = 3, Fri = 2, Mon = 1, Tue (expiry day) = 0. An expiry on or before ``day`` is 0.
    Same convention as ``sessions_between`` (the one counter) and the stock E-n notation (E-4 = 4 sessions
    before expiry day = 4 here), so T-598's ">= 5 sessions" rule can use this helper too.

    A trading day is a weekday not in the exchange holiday list (``holidays``: year -> ISO dates, default
    config/market_calendar.json through ``load()``). A day in a year WITHOUT a verified holiday list is only judged
    by its weekday: the same documented approximation as ``backtest.core.engine.previous_trading_day``. The
    live service never reaches that case on a new alert, because an unverified day stops new alerts (``status``)."""
    if expiry <= day:
        return 0
    if holidays is None:
        holidays = (schedule or load()).holidays
    return sessions_between(day, expiry, holidays, schedule)


def countdown_day(now: datetime) -> date:
    """T-4269 (live review 20 Nov 2026: Trades "Expires in 1 session", Strategies "in 2 sessions" for one expiry, read at
    04:05 IST before the open): the ONE "today" of every expiry countdown. It is the IST calendar date of the clock, from
    its midnight: the countdown does not change when the market opens, and a pre-open morning counts like the session
    that follows it (today is not counted; the next session is day 1 once today has passed). A weekend or holiday date
    is not a session, so the next session is day 1 from it. Strategies had counted from ``session_of`` (the LAST session
    day until the pre-open began), one more than Trades and System."""
    return (now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)).date()


def sessions_left(now: datetime, expiry: date, schedule: Schedule | None = None, holidays: dict | set | None = None) -> int:
    """T-4269: sessions left to ``expiry`` as every screen counts them (``trading_sessions_to_expiry`` from
    ``countdown_day(now)``: today not counted, the expiry day counted; 0 on or after the expiry day)."""
    return trading_sessions_to_expiry(countdown_day(now), expiry, schedule, holidays)


def sessions_between(start: date, end: date, closed=None, schedule: Schedule | None = None) -> int:
    """The days d with ``start < d <= end`` that ``may_be_session`` counts (the one session-COUNT rule): the entry day
    is not counted, the end day is. ``closed`` as in ``may_be_session`` (a set of ISO dates or year -> ISO dates).

    T-2107: counted from the weekday arithmetic plus the closed and special-session lists, so the cost does not grow
    with the span. The day-by-day walk it replaces cost one ``may_be_session`` per calendar day for every card on every
    Desk build (a contract expiring in 2099 made the first /monitor build 1.1-1.7 s). Without ``closed`` the schedule's
    own per-day rule (``Schedule.may_be_session``, UNKNOWN days included) is walked."""
    if end <= start:
        return 0
    if closed is None:
        sched = schedule or load()
        return sum(1 for n in range(1, (end - start).days + 1) if sched.may_be_session(start + timedelta(days=n)))
    weeks, rest = divmod((end - start).days, 7)
    count = 5 * weeks + sum(1 for n in range(1, rest + 1) if (start + timedelta(days=7 * weeks + n)).weekday() < 5)
    if isinstance(closed, dict):   # a year's list applies to that year's days only, as in may_be_session
        closed_days = {d for year in range(start.year, end.year + 1)
                       for d in (_span_day(iso, start, end) for iso in closed.get(year) or ()) if d and d.year == year}
    else:
        closed_days = {d for d in (_span_day(iso, start, end) for iso in closed) if d}
    count -= sum(1 for d in closed_days if d.weekday() < 5)
    for d in (_span_day(iso, start, end) for iso in (schedule or _current()).special):
        if d and (d.weekday() >= 5 or d in closed_days):
            count += 1   # a served special session counts, also on a weekend or a listed closed day
    return count


def _span_day(iso, start: date, end: date) -> date | None:
    """The date an ISO entry names when it is exactly YYYY-MM-DD (``may_be_session`` compares ISO text) and lies in
    ``(start, end]``; None otherwise."""
    try:
        day = date.fromisoformat(iso) if isinstance(iso, str) else None
    except ValueError:
        return None
    return day if day is not None and day.isoformat() == iso and start < day <= end else None


def may_be_session(day: date, closed=None, schedule: Schedule | None = None) -> bool:
    """The session-COUNT rule (T-956) for spans: a weekday that is not a known closed day. ``closed``: a set of ISO
    dates or a mapping year -> ISO dates (injected data); default: ``Schedule.closed_days()`` of ``load()``. Answers
    whether the day is or may be a session; the trading-day answer itself is ``Schedule.is_trading_day``. A served
    special session (T-1613: Muhurat Sun 8 Nov 2026, Budget Sun 1 Feb 2026) is a session also with injected data."""
    if closed is None:
        return (schedule or load()).may_be_session(day)
    if isinstance(closed, dict):
        closed = closed.get(day.year) or ()
    if day.weekday() < 5 and day.isoformat() not in closed:
        return True
    return day.isoformat() in (schedule or _current()).special


def is_holiday(day: date, closed=None, schedule: Schedule | None = None) -> bool:
    """T-1641: an exchange holiday: a weekday that is not a session (``may_be_session``). A weekend day is not a holiday
    and a served special session (Muhurat Sun 8 Nov 2026) is a session, so neither is one."""
    return day.weekday() < 5 and not may_be_session(day, closed, schedule)


_SESSION_SEARCH_DAYS = 15   # longer than any NSE closure run (weekend + consecutive holidays)
SESSION_DAYS_YEARS = 2      # T-2496: session_days.json covers the newest two verified years (the year turn included)


def previous_session(day: date, closed=None, schedule: Schedule | None = None, *, inclusive: bool = False) -> date:
    """T-1641: the one previous-session walk (``may_be_session``: weekends and closed days skipped, a served special
    session such as Muhurat Sun 8 Nov 2026 counts). ``inclusive``: ``day`` itself when it is a session. The expiry
    holiday shift is ``expiry_day`` (it never lands on a special session). ``closed`` as in ``may_be_session``."""
    cursor = day if inclusive else day - timedelta(days=1)
    for _ in range(_SESSION_SEARCH_DAYS):
        if may_be_session(cursor, closed, schedule):
            return cursor
        cursor -= timedelta(days=1)
    return cursor


def oldest_kept_session(today: date, keep_sessions: int, closed=None, schedule: Schedule | None = None) -> date:
    """T-3028 (owner 6 Nov 2026: raw data stays 5 TRADING days in the live stores): the oldest session a hot window of
    ``keep_sessions`` sessions BEFORE ``today`` still holds (today itself is always held). A day earlier than the
    answer may leave a live store (its archive permitting). Counted with ``previous_session`` (weekends and closed days
    skipped, a served special session counts), so a weekend or a holiday never shortens the window."""
    cursor = today
    for _ in range(max(0, int(keep_sessions))):
        cursor = previous_session(cursor, closed, schedule)
    return cursor


def expiry_day(day: date, closed=None, schedule: Schedule | None = None) -> date:
    """T-1652: the day a derivatives contract scheduled to expire on ``day`` expires: ``day`` itself when it is a
    regular session, else the previous regular session (the T-377 holiday rule). A special session on an otherwise
    closed day (Muhurat) is never an expiry day: NSE moved the NIFTY weekly due Tue 21 Oct 2025 (Diwali Laxmi Pujan
    holiday with that evening's Muhurat session) to Mon 20 Oct 2025, not onto the Muhurat session (NSE F&O bhavcopies
    BhavCopy_NSE_FO_0_0_0_20251017_F_0000.csv.zip / ..._20251023_..., read 29 Oct 2026). For 2026 the NSE F&O bhavcopy
    of 28 Oct 2026 lists the NIFTY weeklies 3, 9, 17, 23 Nov and the monthlies on Mon 23 Nov: none on Sun 8 Nov.
    ``closed`` as in ``may_be_session``."""
    special = (schedule or _current()).special
    cursor = day
    for _ in range(_SESSION_SEARCH_DAYS):
        if cursor.isoformat() not in special and may_be_session(cursor, closed, schedule):
            return cursor
        cursor -= timedelta(days=1)
    return cursor


def next_session(day: date, closed=None, schedule: Schedule | None = None) -> date:
    """T-1641: the first session after ``day`` (same counting rule as ``previous_session``)."""
    cursor = day + timedelta(days=1)
    for _ in range(_SESSION_SEARCH_DAYS):
        if may_be_session(cursor, closed, schedule):
            return cursor
        cursor += timedelta(days=1)
    return cursor


# T-1950: when the day's Kite instrument list exists. A broker fact, not an exchange session time: Kite Connect generates
# the instrument dump "once everyday" and advises fetching it "once a day (ideally at around 08:30 AM)"
# (https://kite.trade/docs/connect/v3/market-quotes/, retrieved 2026-10-26). 08:35 = that plus a 5-minute margin
# (UNVALIDATED: the publish time itself is not documented). The one value for market-data's instrument list
# (market_data.kite.instrument_day) and decisions' contract-facts boundary (ideas.instruments).
INSTRUMENT_LIST_READY = time(8, 35)


def instrument_list_day(now: datetime, schedule: Schedule | None = None) -> date | None:
    """T-1950: the session day whose Kite instrument list is the newest that can exist at ``now``: today on an OPEN day
    from INSTRUMENT_LIST_READY, else the previous session (a weekend, a holiday, or a trading morning before the list is
    published: contracts cannot change while nothing trades). None when today is not verified (UNKNOWN,
    SPECIAL_PENDING): the caller fails closed. Before (T-1767): the quiet-spell day, so 08:35-09:00 still served the
    previous session's list while decisions wanted today's (contract facts EARLY until the 09:00 pre-open)."""
    sched = schedule or load()
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    today, t = ist.date(), ist.time().replace(tzinfo=None)
    state = sched.day_state(today)
    if state == OPEN:
        return today if t >= INSTRUMENT_LIST_READY else previous_session(today, schedule=sched)
    if state in (WEEKEND, HOLIDAY):
        return previous_session(today, schedule=sched)
    return None


# A bar fetched less than this long after its end may still be corrected by Kite (late ticks): it is re-read after
# this long (UNCALIBRATED: no Kite document says when a completed intraday bar is final; the T-1173 bound). The one
# value for market_data's day pieces (history_days.TODAY_TTL_SECONDS) and the server chart's closed-market tail.
BAR_SETTLE_SECONDS = 300.0


def first_bar_final_at(opened: datetime) -> datetime:
    """T-3593: when a session's FIRST 1-minute candle (opening at ``opened``, the schedule's open) counts as final at
    Kite: its end plus BAR_SETTLE_SECONDS (the one bar-finality bound above). The collector reads Kite's settled first
    candle of every stock from then on, in place of its tick-built one."""
    return opened + timedelta(minutes=1, seconds=BAR_SETTLE_SECONDS)


def quiet_since(now: datetime, schedule: Schedule | None = None) -> datetime | None:
    """THE quiet-market rule (T-1690 / T-1716, one function for market_data and the server): the F&O close (IST) that
    began the current quiet spell, i.e. no price can move between it and ``now``. None while prices can move: from the
    earliest pre-open of a trading day (CM pre-open 09:00, quotes move from then) to its F&O close. Fail closed (None)
    when ``now``'s day or any day walked back to the last session is not verified (UNKNOWN, SPECIAL_PENDING) or has no
    schedule row: an unverified weekday is never assumed closed or open here."""
    sched = schedule or load()
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    day, t = ist.date(), ist.time().replace(tzinfo=None)
    for back in range(_SESSION_SEARCH_DAYS + 1):
        state = sched.day_state(day)
        if state == OPEN:
            era, fo = sched.era_for(day), sched.window(day, "FO")
            if era is None or fo is None:
                return None
            if back > 0 or t >= fo[1]:
                return sched.at(day, fo[1])
            if t >= session_span(era.segments)[0]:
                return None                       # pre-open or session: prices can move
        elif state not in (WEEKEND, HOLIDAY):
            return None                           # UNKNOWN / SPECIAL_PENDING: fail closed
        day -= timedelta(days=1)
    return None


def options_quiet_since(now: datetime, schedule: Schedule | None = None) -> datetime | None:
    """T-3263: THE quiet rule of an OPTION price: ``quiet_since``, carried on through the pre-open until the day's F&O
    continuous open (FO.open, 09:15 on a regular day; a special session's own FO open on its day). Options take no part
    in the F&O pre-open call auction (NSE/FAOP/74970 Annexure FAQ Q5: "Spread & Option contracts on Indices and
    stocks" are excluded; Q3: current-month futures only), so no option quote can move between the last F&O close and
    the F&O open. Futures and the index follow ``quiet_since`` (they move from the 09:00 pre-open). None from the F&O
    open to the F&O close, and fail closed (None) on a day ``quiet_since`` cannot verify."""
    sched = schedule or load()
    quiet = quiet_since(now, sched)
    if quiet is not None:
        return quiet
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    fo_open = sched.open_time(ist.date(), "FO")
    if fo_open is None or ist.time().replace(tzinfo=None) >= fo_open:
        return None
    return quiet_since(datetime.combine(ist.date(), time.min, IST), sched)


def bse_fo_in_session(now: datetime, schedule: Schedule | None = None) -> bool | None:
    """T-3543: is the BSE derivatives segment (BFO) in continuous trading at ``now``? True inside the BSE continuous
    window of a verified OPEN BSE day; False on a BSE weekend or holiday or outside that window; None when no BSE
    session is known for the day (no BSE era, no verified BSE holiday list, an NSE special-session day): a caller
    never judges BSE prices quiet or missing on such a day."""
    sched = schedule or load()
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    day, t = ist.date(), ist.time().replace(tzinfo=None)
    state = sched.bse_fo_day_state(day)
    if state in (WEEKEND, HOLIDAY):
        return False
    window = sched.bse_fo_window(day)
    if window is None:
        return None
    return window[0] <= t < window[1]


def bse_fo_contract_trading(now: datetime, expiry: date | None, *, index: bool,
                            schedule: Schedule | None = None) -> bool | None:
    """T-3555: is ONE BSE derivative contract in continuous trading at ``now``? ``bse_fo_in_session``, except that an
    EXPIRING index contract (``index`` and ``expiry`` == today) stops at its era's expiring_index_continuous_end (from
    7 Dec 2026, SEBI CAS review para 4.2.4: 15:30) while the rest of the segment trades on. None as bse_fo_in_session."""
    sched = schedule or load()
    live = bse_fo_in_session(now, sched)
    if live is not True or not index or expiry is None:
        return live
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    era = sched.bse_fo_era(ist.date())
    end = era.segment.get("expiring_index_continuous_end") if era else None
    if expiry == ist.date() and end is not None and ist.time().replace(tzinfo=None) >= end:
        return False
    return True


def no_bar_since(now: datetime, schedule: Schedule | None = None) -> datetime | None:
    """T-3033: THE "no candle can open" rule: the F&O close (IST) after which no history bar has opened up to ``now``.
    ``quiet_since``, carried on through the pre-open until the day's first continuous open over every segment (a special
    session's own open on its day): prices can move from the pre-open, but the first bar opens only then (live 6 Nov:
    Kite still answered yesterday's day candle at 09:12). None from that open to the F&O close, and fail closed (None)
    when ``now``'s day or a day walked back is not verified, as ``quiet_since``."""
    sched = schedule or load()
    quiet = quiet_since(now, sched)
    if quiet is not None:
        return quiet
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    era = sched.era_for(ist.date())
    opens = [seg["continuous"][0] for seg in era.segments.values() if seg.get("continuous")] if era else []
    if not opens or ist.time().replace(tzinfo=None) >= min(opens):
        return None
    return quiet_since(datetime.combine(ist.date(), time.min, IST), sched)


# T-4232 (19 Nov 2026: the BANKEX 1-minute series was read as stopped at 11:14 and nothing said so; the engine's
# health left every stream-only index out): how long an index spot may be silent while its own segment trades
# continuously before it is an incident. UNCALIBRATED: no exchange document states how often an index value is sent; the
# collector's own tick tapes of 17, 18 and 19 Nov 2026 hold every one of the nine indices with a longest gap of 3.4-4.1 s
# in a normal session and 16.1-20.6 s over a WebSocket reconnect, so two minutes is far above both and far below a
# series that is lost for the rest of the day. Measure again before tightening.
INDEX_SILENT_AFTER_S = 120.0
# T-4232: the same for a series: the newest closed 1-minute bar of an index may trail the minute of its newest tick by at
# most this many minutes (a forming minute, the close grace, a bar waiting to be written) before it is "behind". UNCALIBRATED.
INDEX_SERIES_BEHIND_MIN = 3


def index_feed_judged_from(now: datetime, schedule: Schedule | None = None) -> datetime | None:
    """T-4232: the INDEX segment's continuous open (IST) of the day when ``now`` is inside its continuous phase on a
    verified trading day: only then is an index spot judged silent. None before the open, in a break, from the continuous
    close (the index is frozen 15:15-15:35 in the CAS era, a value that does not move is no fault), on a weekend or
    holiday and on a day that is not verified (fail closed: never a false incident)."""
    sched = schedule or load()
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    if sched.segment_phase(ist, "INDEX") != "continuous":
        return None
    return sched.at(ist.date(), sched.open_time(ist.date(), "INDEX"))


def current_or_next_session(now: datetime, schedule: Schedule | None = None) -> date | None:
    """The session a process starting at ``now`` serves: today on an OPEN day until its latest trading end (every
    segment, ``session_span``), else the next session (``next_session``): a weekend, a holiday or a trading day after
    its close serve the coming session (the evening stream list is made for it, ideas/evening_stream_list.py). None
    when today is not verified (UNKNOWN, SPECIAL_PENDING) or has no schedule row: the caller keeps its own answer."""
    sched = schedule or load()
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    today, t = ist.date(), ist.time().replace(tzinfo=None)
    state = sched.day_state(today)
    if state == OPEN:
        era = sched.era_for(today)
        if era is None:
            return None
        if t < session_span(era.segments)[1]:
            return today
    elif state not in (WEEKEND, HOLIDAY):
        return None
    return next_session(today, schedule=sched)


def session_of(at: datetime, schedule: Schedule | None = None) -> date | None:
    """T-2158: the trading session an instant belongs to: the last session that had begun on or before ``at`` (its
    earliest pre-open over every segment, so segment-generic). A fill at 10:54 IST belongs to that day's session; an
    instant at 00:20 or 06:30 IST, a weekend or a holiday belongs to the previous session, never to the calendar date.
    None when ``at``'s day or a day walked back is not verified (UNKNOWN, SPECIAL_PENDING): the caller fails closed."""
    sched = schedule or load()
    ist = at.astimezone(IST) if at.tzinfo else at.replace(tzinfo=IST)
    day, t = ist.date(), ist.time().replace(tzinfo=None)
    for back in range(_SESSION_SEARCH_DAYS + 1):
        state = sched.day_state(day)
        if state == OPEN:
            era = sched.era_for(day)
            if era is None:
                return None
            if back > 0 or t >= session_span(era.segments)[0]:
                return day
        elif state not in (WEEKEND, HOLIDAY):
            return None
        day -= timedelta(days=1)
    return None


def bars_final_at(now: datetime, schedule: Schedule | None = None, *, day_bars: bool = False) -> datetime | None:
    """When prices stopped moving and a read off-market stops changing with the market: the close that began the quiet
    spell (``quiet_since``) plus ``BAR_SETTLE_SECONDS``; for day candles the end of that day's last trading phase
    (``Schedule.day_bar_end``: the CM post-close session changes day volume) plus the same settle. None while prices can
    move or the calendar cannot say (fail closed).

    T-3186: this is the QUIET rule (one read per quiet spell), NOT a promise about the day candle's close. Measured
    6 Nov 2026: read at 16:19 and 16:28 IST, 193 of 223 names held the last price before the closing auction (M&M 3,261;
    final 3,287.20 next morning). A same-evening day candle is PROVISIONAL (``day_close_provisional``)."""
    since = quiet_since(now, schedule)
    if since is None:
        return None
    sched = schedule or load()
    end = sched.day_bar_end(since.date()) if day_bars else since.time().replace(tzinfo=None)
    if end is None:
        return None
    return sched.at(since.date(), end) + timedelta(seconds=BAR_SETTLE_SECONDS)


def settled_since(now: datetime, schedule: Schedule | None = None, *, day_bars: bool = False) -> datetime | None:
    """THE "bars are final now" answer (batch 3, 24 Oct 2026): ``bars_final_at`` only once it has PASSED (<= ``now``),
    else None. ``bars_final_at`` alone is not that answer: right after the F&O close it already returns the instant the
    bars WILL be final (close + settle; for day bars the CM post-close end + settle), which is still in the future.
    Not None: no price can move before the next pre-open, so one read per quiet spell is enough (a same-evening day
    candle may still be corrected by Kite: ``day_close_provisional``, T-3186). None while prices can move, while the bars
    are settling, or when the calendar cannot say."""
    final = bars_final_at(now, schedule, day_bars=day_bars)
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    return final if final is not None and final <= ist else None


# T-3186: when Kite's day candle holds the session's final close. UNCALIBRATED, measured once (6 Nov 2026 session, audit
# local-data/reviews/2026-11-07-capture-audit.txt): still the pre-auction price at 16:28 IST, Kite's final close (the
# owner's chart) at 08:03 IST next morning. No Kite or NSE document gives the time, so this is the earliest instant seen
# good, not a published rule.
DAY_CLOSE_SEEN_FINAL_NEXT_DAY = time(8, 3)


def day_close_settled_at(session: date) -> datetime:
    """T-3186: from this instant a read of ``session``'s day candle counts as settled: the next calendar day at
    ``DAY_CLOSE_SEEN_FINAL_NEXT_DAY``."""
    return datetime.combine(session + timedelta(days=1), DAY_CLOSE_SEEN_FINAL_NEXT_DAY, tzinfo=IST)


def day_close_provisional(session: date, read_at: datetime) -> bool:
    """T-3186: True when a day candle of ``session`` read at ``read_at`` may still hold the pre-auction close."""
    return (read_at.astimezone(IST) if read_at.tzinfo else read_at.replace(tzinfo=IST)) < day_close_settled_at(session)


def day_close_reread_due(now: datetime, schedule: Schedule | None = None) -> date | None:
    """T-3186: the session whose newest day candle may be read again now, or None. Inside the spell after
    ``day_close_settled_at`` and before the next session's earliest pre-open (``session_of`` moves on at that pre-open, so
    a read never takes Kite slots from the live session). None on a day the calendar cannot verify (fail closed)."""
    session = session_of(now, schedule)
    return None if session is None or day_close_provisional(session, now) else session


# ----------------------------------------------------------------------------- holds (the change freeze)
# T-1392: THE hold rule (G9, owner 24 Oct 2026), moved here from scripts/mm_policy.py day_window so the in-app heavy
# jobs (the Test-a-day runner, its jobs-spool worker) ask the same rule as the gate and deploy tools.
FREEZE_FAIL_SAFE = ("00:00", "23:59")   # hold the whole day (hold more, never less)
FREEZE_ENV = ("MM_FREEZE_START", "MM_FREEZE_END")   # deploy/ops.conf FREEZE_START / FREEZE_END, passed by the deploy
LEGACY_FREEZE_ENV = ("MIA_FREEZE_START", "MIA_FREEZE_END")
_HHMM_TEXT = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _hold_end(value: Any, day: date, schedule: Schedule) -> time | None:
    """A window end: 'HH:MM' (a policy literal) or a schedule anchor ('CM_CAS.open-60m'); None when malformed or the
    day's era cannot resolve it."""
    text = str(value if value is not None else "").strip()
    if not (_HHMM_TEXT.match(text) or is_anchor(text)):
        return None
    try:
        return resolve_time(text, day, schedule)
    except ValueError:      # ScheduleError is a ValueError
        return None


def hold_window(day: date, start: Any, end: Any, schedule: Schedule) -> dict:
    """THE hold rule (the change freeze, the nightly-maintenance hold, the hourly safety copy, the watchdog's AI warm
    window, the Test-a-day runner). ``start`` / ``end``: 'HH:MM' or schedule anchors, resolved for ``day``'s era.

    {"state", "session", "verified", "start", "end", "note"}: ``session`` = the day is or may be a session (holds hold
    on it: OPEN, a SPECIAL_PENDING day, an UNKNOWN weekday that is not a known closed day); ``verified`` = an OPEN day of
    the verified calendar. On a served special session the window is widened to its whole span. Fail safe, hold more
    never less: a malformed or unresolvable window, a start not before its end, or a special session whose timings are
    pending holds the whole day (FREEZE_FAIL_SAFE)."""
    state = schedule.day_state(day)
    out = {"state": state, "session": False, "verified": state == OPEN, "start": None, "end": None, "note": ""}
    if state == OPEN:
        out["session"] = True
    elif state == SPECIAL_PENDING:
        out.update(session=True, start=FREEZE_FAIL_SAFE[0], end=FREEZE_FAIL_SAFE[1],
                   note="special session with timings pending: the whole day is held")
        return out
    elif state == UNKNOWN:
        out["session"] = bool(schedule.may_be_session(day))
        out["note"] = "day not covered by the verified calendar (UNKNOWN): held as a session when it may be one"
    if not out["session"]:
        return out
    a, b = _hold_end(start, day, schedule), _hold_end(end, day, schedule)
    if a is None or b is None or a >= b:
        out.update(start=FREEZE_FAIL_SAFE[0], end=FREEZE_FAIL_SAFE[1],
                   note=(out["note"] + "; " if out["note"] else "")
                   + f"no valid window ({start!r}-{end!r}): the whole trading day is held")
        return out
    span = schedule.session_span(day)
    if span is not None:
        a, b = min(a, span[0]), max(b, span[1])
        name = getattr(schedule.special_session(day), "name", "") or "special session"
        out["note"] = f"special session {span[0]:%H:%M}-{span[1]:%H:%M} ({name}, session_schedule.yaml)"
    out.update(start=a.strftime("%H:%M"), end=b.strftime("%H:%M"))
    return out


def freeze_anchors(env: dict | None = None) -> tuple[str | None, str | None]:
    """The change-freeze window ends: MM_FREEZE_START / MM_FREEZE_END (the deploy passes deploy/ops.conf FREEZE_START
    / FREEZE_END to the containers, which hold no ops.conf), else ops.conf itself through its one parser
    (scripts/mm_policy.py load_conf) when this checkout has it. (None, None) = unknown: the whole day is held."""
    env = os.environ if env is None else env
    start = (env.get(FREEZE_ENV[0]) or env.get(LEGACY_FREEZE_ENV[0]) or "").strip() or None
    end = (env.get(FREEZE_ENV[1]) or env.get(LEGACY_FREEZE_ENV[1]) or "").strip() or None
    if start and end:
        return start, end
    policy = Path(__file__).resolve().parents[2] / "scripts" / "mm_policy.py"
    if not policy.is_file():
        return None, None
    import importlib.util
    import sys
    name = "_market_schedule_mm_policy"
    mod = sys.modules.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(name, policy)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    conf = mod.load_conf()
    return conf.get("FREEZE_START"), conf.get("FREEZE_END")


REBUILD_IN_SESSION_ENV = "MIA_REBUILD_IN_SESSION_ON"   # deploy/ops.conf REBUILD_IN_SESSION_ON, passed by the deploy


def rebuild_in_session_today(now: datetime, env: dict | None = None) -> bool:
    """Owner 18 Nov 2026 07:20 ("keep the backtest running ... the setting for the entire day today"): on the one IST date
    named by deploy/ops.conf REBUILD_IN_SESSION_ON (containers: MIA_REBUILD_IN_SESSION_ON, passed by the deploy) the
    backtest stale-cache rebuild may start and keep running inside the session. Any other date, or an empty value: the
    session hold holds it as always. Only the rebuild: no other heavy job, no Kite-heavy read, no deploy rule changes."""
    env = os.environ if env is None else env
    named = (env.get(REBUILD_IN_SESSION_ENV) or "").strip()
    if not named:
        policy = Path(__file__).resolve().parents[2] / "scripts" / "mm_policy.py"
        if policy.is_file():
            freeze_anchors(env)   # loads the one ops.conf parser module
            import sys
            mod = sys.modules.get("_market_schedule_mm_policy")
            named = str((mod.load_conf() if mod else {}).get("REBUILD_IN_SESSION_ON") or "").strip()
    return bool(named) and named == now.astimezone(IST).date().isoformat()


def change_freeze(now: datetime, schedule: Schedule | None = None, anchors: tuple | None = None) -> dict:
    """The change freeze at the instant ``now`` (aware): ``hold_window`` over ``freeze_anchors`` plus held / day / clock
    (IST). Heavy in-app work (a Test-a-day run) refuses while ``held``."""
    sched = schedule or load()
    start, end = anchors if anchors is not None else freeze_anchors()
    ist = now.astimezone(IST)
    w = hold_window(ist.date(), start, end, sched)
    clock = ist.strftime("%H:%M")
    held = bool(w["session"]) and w["start"] is not None and w["start"] <= clock < w["end"]
    return {**w, "held": held, "day": ist.date().isoformat(), "clock": clock}


def live_data_write_refusal(now: datetime, what: str, schedule: Schedule | None = None) -> str | None:
    """T-3001 / T-2980: the one refusal of a one-off repair that writes live data: off-market only (CLAUDE.md change
    freeze). None = allowed now; else the line the tool stops with."""
    f = change_freeze(now, schedule)
    if f["held"]:
        return f"refused: {what} writes live data; the change freeze holds {f['start']}-{f['end']} IST today (now {f['clock']})"
    return None


def _read_calendar(path: Path) -> tuple[dict, frozenset, tuple[str, ...], list[str]]:
    try:
        cal = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, frozenset(), (), [f"holiday calendar unreadable: {type(exc).__name__}"]
    return parse_calendar(cal if isinstance(cal, dict) else {})


def parse_calendar(cal: dict) -> tuple[dict, frozenset, tuple[str, ...], list[str]]:
    """(verified years -> holiday ISO dates, pending special sessions, sources, errors) of a market_calendar.json dict."""
    errors: list[str] = []
    years: dict = {}
    if cal.get("sources") and isinstance(cal.get("year"), int):
        years[cal["year"]] = set(cal.get("holidays") or [])
    for y in cal.get("years") or []:          # optional multi-year form: [{year, holidays, sources}]
        if isinstance(y, dict) and isinstance(y.get("year"), int) and y.get("sources"):
            years[y["year"]] = set(y.get("holidays") or [])
    for y, days in years.items():
        bad = [d for d in days if not str(d).startswith(f"{y}-")]
        if bad:
            errors.append(f"holiday list {y} contains dates of another year: {bad[:3]}")
    pending = frozenset(cal.get("special_sessions_pending_times") or [])
    return years, pending, tuple(cal.get("sources") or ()), errors


def _pending(calendar_pending, served: dict, problems: dict) -> frozenset:
    """T-1613: the calendar's pending days minus served special sessions, plus listed special sessions not served."""
    return frozenset((set(calendar_pending) - set(served)) | set(problems))


def parse_schedule(text: str, calendar_path: Path | None = None, path: str = "") -> Schedule:
    try:
        raw = parse_yaml_subset(text) or {}
        if raw.get("schema_version") != 1:
            raise ScheduleError(f"unsupported schema_version {raw.get('schema_version')!r}")
        eras = tuple(sorted((_parse_era(e) for e in raw.get("eras") or []), key=lambda e: e.valid_from))
        if not eras:
            raise ScheduleError("no eras")
        for a, b in zip(eras, eras[1:]):
            if a.valid_to is None or a.valid_to >= b.valid_from:
                raise ScheduleError(f"eras {a.id} and {b.id} overlap")
            if a.valid_to + timedelta(days=1) != b.valid_from:
                raise ScheduleError(f"gap between eras {a.id} and {b.id}")
        special, problems = _parse_specials(raw.get("special_sessions") or [], eras)
    except (ScheduleError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return _calendar_only(f"session schedule invalid: {exc}", calendar_path, path)
    cal_name = raw.get("holiday_calendar") or "market_calendar.json"
    cal_path = calendar_path or (Path(path).parent / cal_name if path else DEFAULT_PATH.parent / cal_name)
    years, pending, cal_sources, errors = _read_calendar(cal_path)
    try:   # T-3543: a broken BSE block leaves BSE unknown and the NSE schedule served
        bse_eras, bse_holidays, bse_problems = (*_parse_bse(raw.get("bse_derivatives")), ())
    except (ScheduleError, ValueError, KeyError, TypeError, AttributeError) as exc:
        bse_eras, bse_holidays, bse_problems = (), {}, (f"bse_derivatives invalid: {exc}",)
    return Schedule(eras=eras, holidays=years, pending_special=_pending(pending, special, problems),
                    holiday_sources=tuple(raw.get("holiday_sources") or ()) or cal_sources,
                    errors=tuple(errors), path=path, special=special, special_problems=problems,
                    bse_eras=bse_eras, bse_holidays=bse_holidays, bse_problems=bse_problems)


def _calendar_only(error: str, calendar_path: Path | None, path: str) -> Schedule:
    """An unusable schedule file still carries the holiday calendar (T-956: known holidays stay known for session
    counts); every day is UNVERIFIED / UNKNOWN through ``error``."""
    cal_path = calendar_path or ((Path(path).parent if path else DEFAULT_PATH.parent) / "market_calendar.json")
    years, pending, sources, errors = _read_calendar(cal_path)
    return Schedule(holidays=years, pending_special=pending, holiday_sources=sources, errors=(error, *errors), path=path)


def default_path() -> Path:
    env = os.environ.get(SCHEDULE_ENV)
    return Path(env) if env else DEFAULT_PATH


_CACHE: dict = {}
_PINNED: list = []   # T-971: a batch process may freeze the default schedule for one run (see ``pin``)


def pin(schedule: Schedule | None = None) -> Schedule:
    """T-971: freeze the DEFAULT schedule (``load()`` without arguments) for this process until ``unpin``.

    For batch replays only: a 10-year backtest asks for the schedule millions of times and every ``load()`` re-reads
    and stats the file. Within one run the schedule must not change anyway (its bytes are part of the gate cache
    version taken at the start), so the replay pins the schedule it started with. Live services never pin."""
    frozen = schedule or load()
    _PINNED[:] = [frozen]
    return frozen


def unpin() -> None:
    _PINNED.clear()


def _current() -> Schedule:
    """The default schedule already parsed in this process (pinned or cached), else ``load()``: session COUNTS with an
    injected holiday list ask it on every closed day of a span, so they must not stat the file each time (T-927)."""
    if _PINNED:
        return _PINNED[0]
    default = str(default_path())
    for key, hit in _CACHE.items():
        if key[0] == default and key[2] == "None":
            return hit
    return load()


def load(path: Path | str | None = None, calendar_path: Path | str | None = None) -> Schedule:
    """Parse the schedule (cached by file path + mtimes). Never raises: problems yield an UNVERIFIED schedule.

    T-2286: a call with unchanged files only stats them; the schedule text is read only when the key (path, mtimes)
    misses. It used to read the whole file on every call before the cache lookup: ~75k calls in the T-568 + T-267
    passes, ~3.8 ms each from /mnt/d (286 of 404 s under cProfile). An edited schedule or calendar still applies on
    the next call (its mtime changes the key)."""
    if _PINNED and path is None and calendar_path is None:
        return _PINNED[0]
    p = Path(path) if path else default_path()
    cal = Path(calendar_path) if calendar_path else None
    try:
        mtime = p.stat().st_mtime_ns
    except OSError as exc:
        return _calendar_only(f"session schedule unreadable: {type(exc).__name__}", cal, str(p))
    try:
        cal_m = (cal or p.parent / "market_calendar.json").stat().st_mtime_ns
    except OSError:
        cal_m = None
    key = (str(p), mtime, str(cal), cal_m)
    hit = _CACHE.get(key)
    if hit is None:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as exc:
            return _calendar_only(f"session schedule unreadable: {type(exc).__name__}", cal, str(p))
        hit = parse_schedule(text, cal, str(p))
        _CACHE.clear()
        _CACHE[key] = hit
    return hit


SESSION_DAYS_PATH = DEFAULT_PATH.parent / "session_days.json"


def segments_split(now: datetime, schedule: Schedule | None = None, segments: tuple = ("CM_CAS", "FO")) -> bool:
    """T-4042: True when one of ``segments`` trades continuously at ``now`` while another does not (on a normal CAS-era
    day 15:15-15:40: stocks in their closing auction, F&O open). False on an unverified day (fail closed)."""
    sched = schedule or load()
    phases = {sched.segment_phase(now, s) for s in segments}
    return "continuous" in phases and len(phases) > 1 and "unknown" not in phases


def segments_text(now: datetime, schedule: Schedule | None = None, segments: tuple = ("CM_CAS", "FO")) -> str:
    """T-4042: each segment's state at ``now`` in a few words, from its own windows, e.g. "Stocks: continuous trading
    ended 15:15, closing auction to 15:35 · F&O open to 15:40"."""
    sched = schedule or load()
    ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    day, out = ist.date(), []
    for segment in segments:
        label, phase = SEGMENT_WORDS[segment], sched.segment_phase(ist, segment)
        if phase == "unknown":
            out.append(f"{label}: calendar not verified")
            continue
        if phase == "no_session":
            out.append(f"{label}: no session today")
            continue
        windows = sched.continuous_windows(day, segment) or []
        opened, close = windows[0][0], windows[-1][1]
        if phase in ("before_open", "pre_open"):
            out.append(f"{label} {'pre-open, ' if phase == 'pre_open' else ''}opens {opened:%H:%M}")
        elif phase == "continuous":
            out.append(f"{label} open to {close:%H:%M}")
        elif phase == "break":
            nxt = next(w[0] for w in windows if w[0] > ist.time().replace(tzinfo=None))
            out.append(f"{label} in a break, trading again {nxt:%H:%M}")
        elif phase == "closing_auction":
            out.append(f"{label}: continuous trading ended {close:%H:%M}, closing auction to "
                       f"{sched.window(day, segment, 'auction')[1]:%H:%M}")
        else:
            out.append(f"{label} closed at {sched.segment_end(day, segment):%H:%M}")
    return " · ".join(out)


def session_days_text(schedule: Schedule | None = None) -> str:
    """config/session_days.json as this reader writes it (T-1641: the web client's session answer)."""
    return json.dumps((schedule or load()).session_days(), indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    """--write regenerates config/session_days.json after an edit of session_schedule.yaml or market_calendar.json;
    --check exits 1 when the committed file differs from this reader's answer."""
    import argparse
    parser = argparse.ArgumentParser(description="T-1641: the web client's session answer (config/session_days.json)")
    parser.add_argument("mode", choices=("write", "check"))
    mode = parser.parse_args(argv).mode
    text = session_days_text(load(DEFAULT_PATH, DEFAULT_PATH.parent / "market_calendar.json"))
    if mode == "write":
        SESSION_DAYS_PATH.write_text(text, encoding="utf-8", newline="\n")
        return 0
    try:
        current = SESSION_DAYS_PATH.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current != text:
        print(f"{SESSION_DAYS_PATH.name} is stale: run python core/shared/session.py write")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
