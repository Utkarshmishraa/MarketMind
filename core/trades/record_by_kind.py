"""Your record per kind of trade (T-3760): ONE shared read of the owner's own closed trades, grouped by kind.

A kind is any combination of six plain facts of a closed leg (segment-generic: options, futures and shares alike):

* ``instrument``  index or stock (shared.contracts.kite_names: the underlying, else the contract's own name);
* ``contract``    call, put, future or shares;
* ``direction``   bought or sold (the leg's opening side);
* ``entry``       when it was entered: the first hour after the open, the middle of the day, or the last part of the
                  day (minutes after that day's open from the session owner, shared.session; never a clock literal);
* ``expiry``      calendar days from the entry day to the contract's expiry: under 4, 4 to 10, over 10;
* ``hold``        under 30 minutes, 30 minutes to 2 hours, 2 hours or more the same day, or held overnight.

Each group carries its count, wins and losses, the net after charges in rupees (the Tracker's own per-leg net after its
charges and any expiry settlement charge, ``net_after_settlement``; no cost is invented here), the average and the
median, the average hold, the worst loss, the time of its last exit and the read's as-of time. A group under the
reporting minimum (config/validation.yaml ``reporting.min_n``, 30) never carries a win rate or an interval: it shows
counts and rupees and says "not enough trades yet to read a rate". From the minimum on, the win rate carries its Wilson
interval and the average its fixed-seed bootstrap interval (``reporting.ci_level`` / ``bootstrap_samples`` /
``bootstrap_seed``).

Each Kite account is its own record (owner 12 Nov 2026: never one mixed total); every record names its account.

This is the owner's OWN record of what happened, labelled so: not advice, not a prediction, never a gate (D-006). Other
code imports the pure functions (``group_legs``, ``record_for``, ``kind_key``, ``parse_kind``); the ideas service may
not import trades, so it reads ``GET /api/trades/personal/record`` (owner-only through the front door). Read-only:
nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import asyncio
import math
import random
import statistics
import threading
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path
from typing import Any, Callable, Iterable

from fastapi import APIRouter, HTTPException, Query

import shared.session
from shared.contracts.kite_names import option_is_index
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_ids, account_meta, account_scope, item_account
from shared.contracts.numeric import parse_number
from shared.session import IST

DIMENSIONS = ("instrument", "contract", "direction", "entry", "expiry", "hold")
# When an exact kind has too few trades, its record_for names the nearest wider kind: the dimensions are dropped in
# this order (the most specific first) until a kind has enough trades.
WIDEN_ORDER = ("hold", "expiry", "entry", "direction", "contract", "instrument")
VALUES = {"instrument": ("index", "stock"), "contract": ("call", "put", "future", "shares"),
          "direction": ("bought", "sold"), "entry": ("first_hour", "midday", "late"),
          "expiry": ("under_4", "4_to_10", "over_10"), "hold": ("under_30m", "30m_to_2h", "2h_plus", "overnight")}

# Band edges (reporting buckets of the owner's own record; nothing is decided on them). UNCALIBRATED.
FIRST_HOUR_MINUTES = 60       # entry band: up to this many minutes after the day's open is "the first hour"
MIDDAY_END_MINUTES = 225      # ... up to this many minutes after the open is "the middle of the day" (09:15 -> 13:00)
EXPIRY_NEAR_DAYS = 4          # expiry band: fewer calendar days than this from entry to expiry is "under 4 days"
EXPIRY_FAR_DAYS = 10          # ... up to this many is "4 to 10 days"; more is "over 10 days"
HOLD_SHORT_MINUTES = 30       # hold band: under this many minutes is a short hold
HOLD_LONG_MINUTES = 120       # ... from this many minutes the same day is a long hold

_CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
# validation.yaml reporting (T-293): the one reporting minimum and interval settings, read from the file only
REPORTING_KEYS = ("min_n", "ci_level", "bootstrap_samples", "bootstrap_seed")

LABEL = "Your own record: what your closed trades did, after charges. Not advice and not a prediction."
NOT_ENOUGH = "Not enough trades yet to read a rate"
RECORD_PATH = "/api/trades/personal/record"


def reporting(config_dir: Path | None = None) -> dict:
    """``validation.yaml: reporting`` (min_n, ci_level, bootstrap_samples, bootstrap_seed). No copy of its values here:
    a file that cannot be read or lacks one of them raises, and the read says it could not be built (never a guessed
    minimum)."""
    import yaml
    data = yaml.safe_load(((config_dir or _CONFIG_DIR) / "validation.yaml").read_text(encoding="utf-8")) or {}
    own = (data.get("reporting") if isinstance(data, dict) else None) or {}
    missing = [k for k in REPORTING_KEYS if k not in own]
    if missing:
        raise ValueError(f"validation.yaml reporting lacks {', '.join(missing)}")
    return {k: own[k] for k in REPORTING_KEYS}


# ── one leg's kind ───────────────────────────────────────────────────────────────────────────────────────────────

def _ist(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(IST)


def leg_net(leg: dict) -> float | None:
    """The leg's net after charges (and after its expiry settlement charge): the Tracker's own figure, else None."""
    if leg.get("expiry_settlement") is not None or "net_after_settlement" in leg:
        return parse_number(leg.get("net_after_settlement"))
    value = parse_number(leg.get("net_since_entry"))
    return value if value is not None else parse_number(leg.get("net_pnl"))


def _contract(leg: dict) -> str | None:
    kind = str(leg.get("kind") or "").upper()
    option = str(leg.get("option_type") or "").upper()
    if kind == "OPTION" or (not kind and option in ("CE", "PE")):
        return {"CE": "call", "PE": "put"}.get(option)
    return {"FUTURE": "future", "EQUITY": "shares"}.get(kind)


def _instrument(leg: dict) -> str | None:
    index = option_is_index(leg.get("underlying"), leg.get("tradingsymbol"))
    if index is None and str(leg.get("kind") or "").upper() == "EQUITY" and leg.get("tradingsymbol"):
        index = False   # shares of a company
    return None if index is None else "index" if index else "stock"


def _entry(entered: datetime | None, open_at: Callable[[date], datetime | None]) -> str | None:
    if entered is None:
        return None
    opened = open_at(entered.date())
    if opened is None:
        return None   # no verified session that day: the band is unknown, never guessed
    minutes = (entered - opened).total_seconds() / 60
    return "first_hour" if minutes < FIRST_HOUR_MINUTES else "midday" if minutes < MIDDAY_END_MINUTES else "late"


def _expiry(leg: dict, entered: datetime | None) -> str | None:
    if entered is None or not leg.get("expiry"):
        return None
    try:
        days = (date.fromisoformat(str(leg["expiry"])[:10]) - entered.date()).days
    except ValueError:
        return None
    return "under_4" if days < EXPIRY_NEAR_DAYS else "4_to_10" if days <= EXPIRY_FAR_DAYS else "over_10"


def _hold(leg: dict, entered: datetime | None, exited: datetime | None) -> str | None:
    if leg.get("carried") or (entered and exited and entered.date() != exited.date()):
        return "overnight"
    minutes = parse_number(leg.get("hold_minutes"))
    if minutes is None:
        return None
    return "under_30m" if minutes < HOLD_SHORT_MINUTES else "30m_to_2h" if minutes < HOLD_LONG_MINUTES else "2h_plus"


def kind_of(leg: dict, open_at: Callable[[date], datetime | None] | None = None) -> dict[str, str | None]:
    """The six facts of one closed leg (None where the leg does not say)."""
    open_at = open_at or shared.session.session_open_at
    entered, exited = _ist(leg.get("entry_at")), _ist(leg.get("exit_at"))
    side = str(leg.get("side") or "").upper()
    return {"instrument": _instrument(leg), "contract": _contract(leg),
            "direction": {"BUY": "bought", "SELL": "sold"}.get(side),
            "entry": _entry(entered, open_at), "expiry": _expiry(leg, entered), "hold": _hold(leg, entered, exited)}


# ── kind keys ────────────────────────────────────────────────────────────────────────────────────────────────────

def kind_key(dims: dict[str, str | None]) -> str:
    """The one spelling of a kind: ``dimension=value`` pairs in DIMENSIONS order, comma-joined ('' = all trades)."""
    return ",".join(f"{d}={dims[d]}" for d in DIMENSIONS if dims.get(d))


def parse_kind(text: str | None) -> dict[str, str]:
    """A kind key (any order, partial) -> its dimensions; ValueError for an unknown dimension or value."""
    out: dict[str, str] = {}
    for part in filter(None, (p.strip() for p in str(text or "").split(","))):
        name, _, value = part.partition("=")
        name, value = name.strip().lower(), value.strip().lower()
        if name not in VALUES:
            raise ValueError(f"unknown kind dimension {name!r}; one of {', '.join(DIMENSIONS)}")
        if value not in VALUES[name]:
            raise ValueError(f"unknown {name} {value!r}; one of {', '.join(VALUES[name])}")
        out[name] = value
    return out


def entry_words(day: date | None = None, open_at: Callable[[date], datetime | None] | None = None) -> dict[str, str]:
    """The entry bands in words, with the clock times of ``day``'s open when the session owner knows it."""
    opened = (open_at or shared.session.session_open_at)(day) if day else None
    if opened is None:
        return {"first_hour": "entered in the first hour after the open", "midday": "entered in the middle of the day",
                "late": "entered in the last part of the day"}
    first, mid = opened + timedelta(minutes=FIRST_HOUR_MINUTES), opened + timedelta(minutes=MIDDAY_END_MINUTES)
    return {"first_hour": f"entered before {first:%H:%M}", "midday": f"entered {first:%H:%M} to {mid:%H:%M}",
            "late": f"entered from {mid:%H:%M}"}


_WORDS = {"expiry": {"under_4": f"expiry under {EXPIRY_NEAR_DAYS} days away",
                     "4_to_10": f"expiry {EXPIRY_NEAR_DAYS} to {EXPIRY_FAR_DAYS} days away",
                     "over_10": f"expiry over {EXPIRY_FAR_DAYS} days away"},
          "hold": {"under_30m": f"held under {HOLD_SHORT_MINUTES} min",
                   "30m_to_2h": f"held {HOLD_SHORT_MINUTES} min to {HOLD_LONG_MINUTES // 60} h",
                   "2h_plus": f"held {HOLD_LONG_MINUTES // 60} h or more the same day", "overnight": "held overnight"}}
_CONTRACT = {"call": "calls", "put": "puts", "future": "futures", "shares": "shares"}


def kind_words(dims: dict[str, str], entry: dict[str, str] | None = None) -> str:
    """A kind in plain words: 'Index calls bought · entered from 13:00 · held under 30 min'."""
    words = [{"index": "index", "stock": "stock"}.get(dims.get("instrument") or ""),
             _CONTRACT.get(dims.get("contract") or "", "trades"), dims.get("direction")]
    head = " ".join(w for w in words if w)
    rest = [(entry or entry_words()).get(dims["entry"]) if dims.get("entry") else None,
            _WORDS["expiry"].get(dims.get("expiry") or ""), _WORDS["hold"].get(dims.get("hold") or "")]
    rest = [r for r in rest if r]
    if head == "trades" and not rest:
        return "All your closed trades"
    return " · ".join([head[:1].upper() + head[1:], *rest])


# ── the grouping ─────────────────────────────────────────────────────────────────────────────────────────────────

def _bootstrap_mean(values: list[float], samples: int, seed: int, level: float) -> list[float] | None:
    if len(values) < 2:
        return None
    rng, n = random.Random(seed), len(values)
    means = sorted(math.fsum(rng.choices(values, k=n)) / n for _ in range(samples))
    tail = (1 - level) / 2
    return [round(means[int(tail * (samples - 1))], 2), round(means[int((1 - tail) * (samples - 1))], 2)]


def _wilson(k: int, n: int, level: float) -> list[float]:
    z = statistics.NormalDist().inv_cdf(0.5 + level / 2)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def _stats(key: str, members: list[tuple], settings: dict, as_of: str) -> dict:
    nets = [m[0] for m in members if m[0] is not None]
    holds = [m[1] for m in members if m[1] is not None]
    wins, losses = sum(1 for v in nets if v > 0), sum(1 for v in nets if v < 0)
    n, min_n = len(nets), int(settings["min_n"])
    worst = min(nets) if nets else None
    out = {"kind": key, "trades": len(members), "n": n, "unknown_net": len(members) - n, "wins": wins,
           "losses": losses, "net_total": round(math.fsum(nets), 2) if nets else None,
           "avg_net": round(statistics.fmean(nets), 2) if nets else None,
           "median_net": round(statistics.median(nets), 2) if nets else None,
           "avg_hold_min": round(statistics.fmean(holds), 1) if holds else None,
           "worst_loss": round(worst, 2) if worst is not None and worst < 0 else None,
           "last_exit_at": max((m[2] for m in members if m[2]), default=None),
           "as_of": as_of, "min_n": min_n, "enough": n >= min_n}
    if out["enough"]:
        level = float(settings["ci_level"])
        out["win_rate"] = round(wins / n, 4)
        out["win_rate_interval"] = _wilson(wins, n, level)
    else:   # under the minimum: counts and rupees only, never a rate or an edge
        out["note"] = f"{NOT_ENOUGH} ({n} of {min_n} trades)."
    return out


def group_legs(legs: Iterable[dict], now: datetime, settings: dict | None = None,
               open_at: Callable[[date], datetime | None] | None = None) -> dict:
    """ONE account's closed legs -> its record: every kind any of its legs belongs to (each subset of the six facts a
    leg states), keyed by ``kind_key``. Pure: the legs, a clock and the reporting settings."""
    settings = settings or reporting()
    as_of = now.astimezone(timezone.utc).isoformat()
    buckets: dict[str, list[tuple]] = {}
    count = 0
    for leg in legs:
        count += 1
        dims = kind_of(leg, open_at)
        known = [d for d in DIMENSIONS if dims.get(d)]
        member = (leg_net(leg), parse_number(leg.get("hold_minutes")), leg.get("exit_at"))
        for size in range(len(known) + 1):
            for subset in combinations(known, size):
                buckets.setdefault(kind_key({d: dims[d] for d in subset}), []).append(member)
    return {"as_of": as_of, "trades": count, "min_n": int(settings["min_n"]), "label": LABEL, "settings": settings,
            "groups": {key: _stats(key, members, settings, as_of) for key, members in buckets.items()},
            # each kind's known nets, for the average's interval: computed only for a kind that is read (a bootstrap
            # of every kind would cost seconds on a long record)
            "nets": {key: [m[0] for m in members if m[0] is not None] for key, members in buckets.items()}}


def _shown(record: dict, group: dict, words: str) -> dict:
    """A kind as read: its figures, its words and, from the minimum on, the average's bootstrap interval."""
    out = {**group, "words": words}
    if group.get("enough"):
        settings = record["settings"]
        out["avg_net_interval"] = _bootstrap_mean((record.get("nets") or {}).get(group["kind"]) or [],
                                                  int(settings["bootstrap_samples"]), int(settings["bootstrap_seed"]),
                                                  float(settings["ci_level"]))
    return out


def record_for(record: dict, kind: str | dict) -> dict:
    """The record of one kind (a key or its dimensions, partial allowed) from ``group_legs``' result. Under the minimum
    it also names the nearest wider kind that has enough trades (dimensions dropped in WIDEN_ORDER), said as a wider
    kind, never as this kind's rate. A kind none of the trades belongs to has ``record`` None."""
    dims = parse_kind(kind) if isinstance(kind, str) else {d: v for d, v in kind.items() if v}
    key = kind_key(dims)
    groups = record.get("groups") or {}
    exact = groups.get(key)
    wider = None
    if exact is None or not exact.get("enough"):
        rest = dict(dims)
        for dim in WIDEN_ORDER:
            if dim not in rest:
                continue
            rest.pop(dim)
            found = groups.get(kind_key(rest))
            if found is not None and found.get("enough"):
                wider = _shown(record, found, kind_words(rest))
                break
    return {"kind": key, "words": kind_words(dims), "as_of": record.get("as_of"), "label": record.get("label", LABEL),
            "min_n": record.get("min_n"), "record": None if exact is None else _shown(record, exact, kind_words(dims)),
            "wider": wider,
            "wider_note": None if wider is None else
            "Not enough trades of this exact kind yet; the nearest wider kind with enough trades is shown."}


def card_rows(record: dict, entry: dict[str, str] | None = None) -> list[dict]:
    """The Trades card's table: all trades, then each base kind (index or stock, contract, bought or sold), busiest
    first, each with its rows by entry time, days to expiry and hold length."""
    groups = record.get("groups") or {}
    base_dims = ("instrument", "contract", "direction")
    out = []
    if "" in groups:
        out.append({**_shown(record, groups[""], "All your closed trades"), "parts": []})
    bases = [(k, g) for k, g in groups.items() if k and set(parse_kind(k)) == set(base_dims)]
    bases.sort(key=lambda kg: (-kg[1]["trades"], kg[0]))
    for key, group in bases:
        dims = parse_kind(key)
        parts = []
        for dim in ("entry", "expiry", "hold"):
            for value in VALUES[dim]:
                found = groups.get(kind_key({**dims, dim: value}))
                if found is not None:
                    parts.append({**_shown(record, found, kind_words({dim: value}, entry).removeprefix("Trades · ")),
                                  "by": dim})
        out.append({**_shown(record, group, kind_words(dims, entry)), "parts": parts})
    return out


# ── the service's kept read ───────────────────────────────────────────────────────────────────────────────────────

class RecordByKind:
    """Each account's record, kept in memory and rebuilt only when the closed trades change (the tracker's closed-trades
    change marker) or the IST day turns. The legs are the Tracker's own closed-trades read (the figures the closed list
    shows: fills basis, charges, settlement)."""

    FIRST_DAY = date(2000, 1, 1)

    def __init__(self, tracker, clock: Callable[[], datetime] | None = None,
                 settings: Callable[[], dict] = reporting, accounts: Callable[[], Iterable[str]] | None = None):
        self.tracker = tracker
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.settings = settings
        self.accounts = accounts
        self._kept: tuple[tuple, dict] | None = None
        self._lock = threading.Lock()
        self.builds = 0

    def _account_ids(self) -> list[str]:
        return list(self.accounts() if self.accounts is not None else account_ids())

    def records(self) -> dict:
        """{"as_of", "entry_words", "by_account": {account id: group_legs result}, "rows": {account id: card_rows}}
        for every registered account."""
        with self._lock:
            now = self.clock()
            today = now.astimezone(IST).date()
            key = (self.tracker._closed_marker(), today)
            if self._kept is not None and self._kept[0] == key:
                return self._kept[1]
            legs = self.tracker.closed_trades(self.FIRST_DAY, today).get("items") or []
            settings = self.settings()
            words = entry_words(today)
            by_account = {a: group_legs([leg for leg in legs if item_account(leg) == a], now, settings)
                          for a in self._account_ids()}
            body = {"as_of": now.astimezone(timezone.utc).isoformat(), "entry_words": words, "by_account": by_account,
                    "rows": {a: card_rows(record, words) for a, record in by_account.items()}}   # the card's, once
            self._kept = (key, body)
            self.builds += 1
            return body

    def served(self, ids: tuple[str, ...], kind: str | None = None) -> dict:
        """The route's answer for the chosen accounts: each account's own block, named (never one mixed record)."""
        dims = parse_kind(kind) if kind else None   # ValueError for a bad kind, before any build
        body = self.records()
        min_n = int(self.settings()["min_n"])
        blocks = []
        for a in ids:
            record = body["by_account"].get(a) or group_legs([], self.clock(), self.settings())
            block = {"account": account_meta(a), "trades": record["trades"], "as_of": record["as_of"]}
            if dims is None:
                block["rows"] = body["rows"].get(a) or card_rows(record, body["entry_words"])
            else:
                block["kind"] = record_for(record, dims)
            blocks.append(block)
        return {"as_of": body["as_of"], "label": LABEL, "source": "PERSONAL",
                "min_n": min_n,
                "help": (f"Your closed trades of every day the Tracker has, net after charges, grouped by kind. "
                         f"A rate is shown only for a kind with at least {min_n} trades."),
                "accounts": blocks}


def record_router(read: RecordByKind) -> APIRouter:
    router = APIRouter()

    @router.get(RECORD_PATH)
    async def personal_record(account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN),
                              kind: str | None = Query(default=None, max_length=200)) -> dict[str, Any]:
        """Your record per kind of trade (T-3760). No ``kind``: the Trades card's table; ``kind`` (e.g.
        ``instrument=index,contract=call,entry=late``): that kind's record and, under the minimum, the nearest wider
        kind. ``account`` a | b | both: each account's own record. Owner-only through the front door."""
        try:
            ids = account_scope(account)
            if kind:
                parse_kind(kind)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return await asyncio.to_thread(read.served, ids, kind)

    return router
