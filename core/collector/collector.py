"""Async tick collector (design D6, 3.2, 3.9): one KiteTicker connection -> thread-safe queue -> spool (write
ahead) -> sink -> ack. It never logs in, never writes the token file, never logs or returns credentials, and
never imports an order API. Ticks are not replayable, so every connection loss is turned into a ``GapEvent``
for the REST back-fill.
"""
from __future__ import annotations

import asyncio
import csv
import json
import logging
import math
import queue
import random
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Protocol, Sequence, Set, Tuple

import shared.session
from shared.contracts import evening_stream_list
from shared.contracts.kite_names import INDEX_EXCHANGE, INDEX_SPOT_NAMES, index_spot_name
from shared.contracts.kite_session import active_session_credentials
from shared.contracts.minute_universe import master_fno_underlyings
import shared.data_dirs   # T-2519: the one list of the data folders

from . import loop_slice
from .bars import IST, SEGMENT, current_schedule, in_session, minute_floor
from .leases import FO, STREAM_INDEX_SEGMENT, STREAM_STOCK_SEGMENT
from .spool import SpoolCursor, SpoolWriter, read_ack, tape_open
from .tiers import RANK as RANK_OF, eviction_victim, instrument_capacity, normalise, report as tier_report   # DF-4 / T-808
from .types import Tick
from .telemetry import emitter

log = logging.getLogger("collector.collector")
UTC = timezone.utc
FUT_SUFFIX = "::FUT"                      # symbol of an index's volume-carrying future: "NIFTY 50::FUT"
SESSION_INVALID = "KITE_SESSION_INVALID"
MARKET_QUIET = "MARKET_QUIET"             # reason while the ticker is off: no price can move until the next pre-open lead

# "You can subscribe for up to 3000 instruments on a single WebSocket connection" (Kite Connect v3 WebSocket,
# https://kite.trade/docs/connect/v3/websocket/, retrieved 22 Oct 2026; also read 8 Oct 2026).
KITE_INSTRUMENTS_PER_CONNECTION = 3000
# T-1314: the watch cap (leased contracts on top of the pinned universe) is config ws.watch_max, clamped in the
# collector to 3000 - |universe| so the connection is never asked for more than Kite documents.
# A watched token is dropped this long after its last reader renewed it. T-1967 (live 26 Oct 2026): it was 30 s, but
# its readers come back once a minute (decisions' liquidity check through market-data /option-quotes) or once per 5-minute
# pass (the Desk's contract reads, ~300 contracts): every lease lapsed before the next read, so each read re-subscribed a
# contract that had no tick yet and fell to Kite REST (3,688 subscribe/unsubscribe changes in the session; 2,664 REST
# /quote calls for 2,673 option-quotes reads, p50 1.65 s). 330 s = the 5-minute pass + 30 s margin (a load control inside
# ws.watch_max, no trading value; UNCALIBRATED).
WATCH_LEASE_S = 330.0
STREAM_LEAD_S = 900.0                     # the ticker starts this long before the next session's earliest pre-open
_SECRET = re.compile(r"(?i)((?:access_token|api_key|enctoken|token)=)[^&\s'\"]+")
# T-1552 / T-1553 (stage 3): a BAR lease puts an option contract on the same connection AND into the spool (tick tape) and
# the engine's 1m builder. Defaults for a config without a ``leases`` block (unit-test configs); the engine's yaml sets
# them (config/signal_engine.yaml ``leases``).
BAR_LEASE_MAX_DEFAULT = 400
BAR_LEASE_TTL_S = 300.0                   # design: a lease expires 5 minutes after its last renewal
BAR_LEASE_MAX_TTL_S = 900.0
# T-2892 (live 16 Nov 2026, 10:00-11:20 IST): a reader that renews once per 5-minute pass with ttl_s 300 lost its lease at
# the very moment it came back (94 of 117 leases EXPIRED, each re-leased within 0.1-3 s at :00/:05). Every re-lease
# started a new series with no bars, so that read fell to Kite history and the lease cost one more back-fill call. A
# lease is therefore held this long past its ttl, as the watch lease is (WATCH_LEASE_S): a renewal arriving on its
# cadence finds the series it built. A load control inside leases.max_contracts, no trading value; UNCALIBRATED.
BAR_LEASE_RENEW_MARGIN_S = 60.0
# a Kite tradingsymbol (no spaces, no path characters). T-2892: a dot only before a digit: half-rupee strikes such as
# WIPRO26NOV202.5CE were refused their lease, so their bars came from Kite history every minute (451 reads on 6 Nov)
_CONTRACT_SYMBOL = re.compile(r"^[A-Z0-9](?:[A-Z0-9&_-]|\.(?=[0-9])){0,39}$")
# T-1552 item 5: order updates from the WebSocket (KiteTicker ``on_order_update(ws, data)``: pykiteconnect ticker.py
# ``_parse_text_message``, a text message ``{"type": "order", "data": {...}}``; Kite Connect v3 WebSocket "Postbacks and
# non-binary updates", https://kite.trade/docs/connect/v3/websocket/). Passed through read-only for the trade tracker,
# kept in memory only, never logged. Only these fields are kept (no user id, app id, checksum or guid).
ORDER_UPDATE_FIELDS = ("order_id", "exchange_order_id", "parent_order_id", "status", "status_message",
                       "status_message_raw", "order_timestamp", "exchange_timestamp", "exchange_update_timestamp",
                       "variety", "exchange", "tradingsymbol", "instrument_token", "order_type", "transaction_type",
                       "validity", "product", "quantity", "disclosed_quantity", "price", "trigger_price",
                       "average_price", "filled_quantity", "pending_quantity", "cancelled_quantity", "market_protection",
                       "tag", "tags")
ORDER_UPDATES_KEPT = 500
# T-3584: Kite's text "message" / "error" lines logged per minute at most (a load bound, no trading value; UNCALIBRATED)
BROKER_TEXT_PER_MINUTE = 20
# T-2067: restart recovery reads the spool off the event loop in batches of this many ticks and applies each batch on the
# loop between yields (a few microseconds per tick: tens of ms per batch), so HTTP reads and the live drain keep running.
RECOVER_BATCH = 5000
# T-2669: the reconnect back-off doubles per failed attempt: ws.reconnect_interval_s, x2, ... up to ws.reconnect_max_s,
# each delay shortened by a random share of up to ws.reconnect_jitter (so restarts never line up). A connect that has
# neither opened nor failed after CONNECT_TIMEOUT_S is treated as failed (pykiteconnect's own TCP connect timeout is 30 s,
# kiteconnect/ticker.py CONNECT_TIMEOUT; this is a safety net in case the library reports nothing).
BACKOFF_FACTOR = 2.0
CONNECT_TIMEOUT_S = 45.0
GAP_SAMPLE = 5                            # T-2669: gap-open symbols named in stats / the /health reason
# T-4046: the segments of config/session_schedule.yaml the engine's socket carries: the engine's F&O stocks and index
# spots (bars.SEGMENT, CM_CAS), the stream-only stocks and index spots (leases: CM_NONCAS, INDEX), and futures and
# options (FO: the index futures, every leased contract). Capture is judged while ANY of them trades continuously; a
# bar, a hole or a refill is judged in its own segment only.
STREAM_SEGMENTS = (SEGMENT, STREAM_STOCK_SEGMENT, STREAM_INDEX_SEGMENT, FO)
# T-3864 / T-4075: the silence watchdog counts only time it was awake to see. Between two of its checks at most this
# much silence is counted, and a longer pause between them is one ``collector_stalled`` line: the process (or its event
# loop) was not running, which says nothing about Kite. Technical bounds, no trading value; UNCALIBRATED.
SILENCE_STEP_MAX_S = 1.0
STALL_REPORT_S = 2.0


def reconnect_delay(attempt: int, base_s: float, cap_s: float, jitter: float, u: float) -> float:
    """T-2669 (pure): seconds before reconnect ``attempt`` (1 = the first retry). ``u`` in [0, 1) is the random draw:
    min(cap, base * 2^(attempt-1)) * (1 - jitter * u). The cap is a ceiling; jitter only ever shortens a delay."""
    raw = min(float(cap_s), float(base_s) * BACKOFF_FACTOR ** max(0, int(attempt) - 1))
    return raw * (1.0 - max(0.0, min(1.0, float(jitter))) * max(0.0, min(1.0, float(u))))


def order_update_view(data) -> Optional[dict]:
    """The kept fields of one order update (None for anything that is not an object with an order id)."""
    if not isinstance(data, dict) or not data.get("order_id"):
        return None
    out = {k: data[k] for k in ORDER_UPDATE_FIELDS if k in data}
    for k, v in list(out.items()):
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif not isinstance(v, (str, int, float, bool, list, type(None))):
            out[k] = str(v)
    return out


class NoUniverse(RuntimeError):
    """No minute-history files found: engine DISABLED NO_UNIVERSE (run marketmind data bootstrap)."""


_emit = emitter(log)


def redact(text) -> str:
    return _SECRET.sub(r"\1[REDACTED]", str(text))[:300]


# --- universe -------------------------------------------------------------------------------------
@dataclass
class Universe:
    tokens: Dict[str, int]                 # symbol -> instrument_token (stocks and indices)
    volume_token: Dict[str, int]           # index symbol -> nearest-expiry FUT token (volume source)
    kinds: Dict[str, str]                  # symbol -> "STOCK" | "INDEX"
    # T-1314: pinned quote-only instruments outside ``tokens`` (symbol -> token): subscribed at connect with the
    # universe and never leased or unsubscribed; their ticks keep the latest packet only (no spool, bars or scanner)
    core: Dict[str, int] = field(default_factory=dict)
    # T-3050: stream-only stocks (symbol -> token, turnover order): pinned like the rest, their ticks reach the spool and a
    # bars-only runtime (leases.StreamStockRuntime), never warm-up, rules or the scanner. ``stream_wanted``: how many
    # passed the ranking before the instrument ceiling
    stream_stocks: Dict[str, int] = field(default_factory=dict)
    stream_wanted: int = 0
    # owner 7 Nov 2026: which list chose them (source evening | turnover, for which day, why not the evening list), for health
    stream_list: Dict[str, object] = field(default_factory=dict)
    # T-3709: every index spot of shared.contracts.kite_names.INDEX_SPOT_NAMES outside ``tokens`` (spot name -> token):
    # pinned, ticks stored and 1m bars built (leases.StreamIndexRuntime), never warm-up, rules or the scanner
    stream_indices: Dict[str, int] = field(default_factory=dict)

    def subscribe_tokens(self) -> List[int]:
        return sorted(set(self.tokens.values()) | set(self.volume_token.values()) | set(self.core.values())
                      | set(self.stream_stocks.values()) | set(self.stream_indices.values()))

    def token_symbols(self) -> Dict[int, str]:
        m = {tok: sym for sym, tok in self.stream_stocks.items()}
        m.update({tok: sym for sym, tok in self.stream_indices.items()})
        m.update({tok: sym for sym, tok in self.tokens.items()})
        for sym, tok in self.volume_token.items():
            m[tok] = sym + FUT_SUFFIX
        return m


_HEADER = {k: re.compile(rb'"%s"\s*:\s*("[^"]*"|\d+)' % k.encode()) for k in ("symbol", "kind", "instrument_token")}
_HEADER_TO = re.compile(rb'"to"\s*:\s*"([^"]*)"')      # T-1442: last day in the file (optional; picks a renamed symbol)
# T-896; T-905 / SSOT-02: spot tradingsymbol -> F&O root, from the one index-name home (shared.contracts.kite_names)
_INDEX_FUT_NAME = {spot: root for root, spot in INDEX_SPOT_NAMES.items()}


def _history_header(path: Path) -> Optional[dict]:
    """symbol/kind/instrument_token without parsing the (large) candle array: the writer puts them first."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(600)
        found = {}
        for k, rx in _HEADER.items():
            m = rx.search(head)
            if not m:
                raise ValueError
            found[k] = m.group(1).decode().strip('"')
        to = _HEADER_TO.search(head)
        return {"symbol": found["symbol"], "kind": found["kind"], "instrument_token": int(found["instrument_token"]),
                "to": to.group(1).decode() if to else ""}
    except (OSError, ValueError):
        try:
            meta = json.loads(Path(path).read_text(encoding="utf-8"))
            return {"symbol": meta["symbol"], "kind": meta["kind"], "instrument_token": int(meta["instrument_token"]),
                    "to": str(meta.get("to") or "")}
        except (OSError, ValueError, KeyError, TypeError):
            return None


def _nearest_fut_tokens(insight_cache: Optional[Path], today: date) -> Dict[str, int]:
    """name -> instrument_token of the nearest-expiry NFO-FUT from Insight's cached instruments CSV."""
    if not insight_cache or not Path(insight_cache).is_dir():
        return {}
    files = sorted(Path(insight_cache).glob("instruments-NFO-*.csv"))
    if not files:
        return {}
    best: Dict[str, Tuple[str, int]] = {}
    with open(files[-1], newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("segment") != "NFO-FUT":
                continue
            name, expiry = row.get("name", ""), row.get("expiry", "")
            if name not in _INDEX_FUT_NAME.values() or not expiry or expiry < today.isoformat():
                continue
            if name not in best or expiry < best[name][0]:
                best[name] = (expiry, int(row["instrument_token"]))
    return {n: tok for n, (_e, tok) in best.items()}


def _latest_master(insight_cache: Optional[Path], exchange: str) -> Optional[Path]:
    """The newest cached Kite instrument master of one exchange (market-data writes instruments-<EXCHANGE>-<day>.csv)."""
    if not insight_cache or not Path(insight_cache).is_dir():
        return None
    files = sorted(Path(insight_cache).glob(f"instruments-{exchange}-*.csv"))
    return files[-1] if files else None


def _nse_master_tokens(insight_cache: Optional[Path]) -> Dict[Tuple[str, str], int]:
    """(segment, tradingsymbol) -> token of the newest cached NSE instrument master (segments INDICES and NSE)."""
    nse: Dict[Tuple[str, str], int] = {}
    path = _latest_master(insight_cache, "NSE")
    if path is not None:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("segment") in ("INDICES", "NSE") and row.get("instrument_token"):
                    nse[(row["segment"], row.get("tradingsymbol", ""))] = int(row["instrument_token"])
    return nse


def _bse_index_tokens(insight_cache: Optional[Path]) -> Dict[Tuple[str, str], int]:
    """("INDICES", tradingsymbol) -> token of the newest cached BSE instrument master's index rows (SENSEX, BANKEX). Owner
    13 Nov 2026: the BSE indices with options join the core set. market-data caches the BSE list when it is read (a BSE
    position, a chart) and keeps the newest file; an index token does not change, so an older file still answers. Empty
    when no BSE list was ever cached (the names are then a core_instrument_missing WARN, never a guess)."""
    out: Dict[Tuple[str, str], int] = {}
    path = _latest_master(insight_cache, "BSE")
    if path is not None:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("segment") == "INDICES" and row.get("instrument_token"):
                    out[("INDICES", row.get("tradingsymbol", ""))] = int(row["instrument_token"])
    return out


def without_nse_equity(names, insight_cache: Optional[Path], nse: Optional[Dict[Tuple[str, str], int]] = None) -> frozenset:
    """T-3347: the F&O underlyings among ``names`` that have no NSE equity row in the newest cached NSE master, so the
    collector never pins them as stocks (core_instruments) and Kite has no stock minutes for them. Kite's NFO dump lists
    some index roots under their own name: NIFTYFPI (FUT + CE/PE, lot 1100) whose spot is the NSE index "NIFTY FPI 150"
    (segment INDICES, token 418825; cached masters 2-11 Nov 2026), not an equity. Empty when the NSE master cannot be
    read: nothing is dropped on a guess, so a real stock missing still counts as lost."""
    nse = _nse_master_tokens(insight_cache) if nse is None else nse
    if not nse:
        return frozenset()
    return frozenset(n for n in names if ("NSE", n) not in nse)


def stream_indices(insight_cache: Optional[Path], tokens: Dict[str, int]) -> Dict[str, int]:
    """T-3709: {spot name: token} of every index of the one index-name home (``INDEX_SPOT_NAMES``) that is not already
    an engine-universe symbol (``tokens``: NIFTY 50 ... from minute history). Their ticks are stored and their 1m bars
    built like NIFTY's (leases.StreamIndexRuntime); before, only ``universe.indices`` were, and the rest were quote-only
    core instruments whose ticks were skipped. Tokens from the cached Kite masters only (no Kite call, D6): segment INDICES
    of the NSE master, of the BSE master for a BSE index (``INDEX_EXCHANGE``: SENSEX, BANKEX, SENSEX50 = SNSX50). A spot
    missing from its master is a WARN, never a guessed token."""
    nse = bse = None
    held = set(tokens.values())
    out: Dict[str, int] = {}
    missing: List[str] = []
    for root, spot in INDEX_SPOT_NAMES.items():
        if spot in tokens:
            continue
        if INDEX_EXCHANGE.get(root) == "BSE":
            bse = _bse_index_tokens(insight_cache) if bse is None else bse
            tok = bse.get(("INDICES", spot))
        else:
            nse = _nse_master_tokens(insight_cache) if nse is None else nse
            tok = nse.get(("INDICES", spot))
        if tok is None:
            missing.append(spot)
        elif tok not in held:
            out[spot] = tok
    if missing:
        log.warning("stream_index_missing", extra={"log_event": "stream_index_missing", "log_fields": {
            "missing": len(missing), "symbols": missing}})
    return out


def core_instruments(cfg, insight_cache: Optional[Path], tokens: Dict[str, int], today: date) -> Dict[str, int]:
    """T-1314: the pinned CORE instruments outside the universe ``tokens`` (symbol -> token), from the cached Kite
    instrument master only (no Kite call, D6). ``universe.core_indices``: F&O roots or NSE index names, resolved by the
    one index-name home (``index_spot_name``: MIDCPNIFTY -> "NIFTY MID SELECT"), matched to segment INDICES rows of the
    NSE master, else (owner 13 Nov 2026: SENSEX, BANKEX) of the BSE master.
    ``universe.core_fno_underlyings``: every F&O stock underlying (``shared.contracts.minute_universe``, T-2280) of the
    live NFO master that is an NSE equity, i.e. the stocks the ideas option lane can scan (its candidates are the catalogue's option underlyings with an NSE token).
    A core name already in the universe stays there (pinned with it); a name missing from the master is a WARN."""
    ucfg = cfg.universe
    roots = tuple(getattr(ucfg, "core_indices", ()) or ())
    want_fno = bool(getattr(ucfg, "core_fno_underlyings", False))
    if not roots and not want_fno:
        return {}
    nse = _nse_master_tokens(insight_cache)
    bse = _bse_index_tokens(insight_cache) if roots else {}
    wanted: List[Tuple[str, str]] = [("INDICES", index_spot_name(r) or r) for r in roots]
    if want_fno and nse:   # T-2280: the one F&O-underlying definition, over today's live master (not the catalogue)
        path = _latest_master(insight_cache, "NFO")
        names = master_fno_underlyings(path, today) if path is not None else frozenset()
        wanted += [("NSE", n) for n in sorted(names - without_nse_equity(names, insight_cache, nse))]
    held = set(tokens.values())
    core: Dict[str, int] = {}
    missing: List[str] = []
    for segment, name in wanted:
        if name in tokens or name in core:
            continue
        tok = nse.get((segment, name), bse.get((segment, name)))
        if tok is None:
            missing.append(name)
        elif tok not in held:
            core[name] = tok
    if missing:
        log.warning("core_instrument_missing", extra={"log_event": "core_instrument_missing", "log_fields": {
            "missing": len(missing), "symbols": missing[:10], "master": "found" if nse else "absent"}})
    return core


def _drop_left_fno(tokens: Dict[str, int], kinds: Dict[str, str], paths: Dict[str, Path],
                   insight_cache: Optional[Path], day: date) -> None:
    """T-3596: ``fno_all`` means today's F&O stocks (``master_fno_underlyings`` of the newest cached NFO master), not
    every STOCK file in minute_history: a stock that left F&O keeps its file (BAJAJHLDNG, out from 28 Oct 2026, NSE F&O
    bhavcopy; core/backtest/data/fo_list_monthly.json) and was warmed, scanned and health-counted as a universe stock, so
    a thinly traded one read STALE and the engine DEGRADED all session. Such a name may still reach the stream-only tier
    (bars only; a quiet one never degrades health). No master, or one with no stock options: nothing dropped on a guess."""
    path = _latest_master(insight_cache, "NFO")
    fno = master_fno_underlyings(path, day) if path is not None else frozenset()
    if not fno:
        return
    gone = sorted(s for s, k in kinds.items() if k == "STOCK" and s not in fno)
    for sym in gone:
        for d in (tokens, kinds, paths):
            d.pop(sym, None)
    if gone:
        _emit("universe_not_fno", dropped=len(gone), symbols=gone[:10])


def load_universe(cfg, mia_root: Path, insight_cache: Optional[Path] = None, history_dir: Optional[Path] = None,
                  today: Optional[date] = None, now: Optional[datetime] = None) -> Universe:
    """Subscription list without any Kite call (D6). Raises ``NoUniverse``. ``now``: the start instant (default: the
    start of ``today``, else the wall clock); it picks the session the evening stream list must be made for."""
    replay = shared.data_dirs.under(mia_root, shared.data_dirs.BACKTEST_DATA_DIR)
    hist = Path(history_dir) if history_dir else replay / "minute_history" / "minute"
    files = sorted(hist.glob("*.json")) if hist.is_dir() else []
    wanted_indices = set(cfg.universe.indices)
    want_stocks = cfg.universe.stocks == "fno_all"
    tokens: Dict[str, int] = {}
    kinds: Dict[str, str] = {}
    paths: Dict[str, Path] = {}
    # T-1442 (live 23 Oct): Kite renames a stock and keeps its instrument_token (ICICIPRULI -> ICICILIFE), so the history
    # folder holds two files for one token. One token must map to one symbol (token_symbols() and stats() key on it):
    # the file with the newest last day is the current name.
    by_token: Dict[int, Tuple[str, str]] = {}                 # token -> (last day, symbol)
    for f in files:
        h = _history_header(f)
        if not h:
            continue
        sym, kind, tok = h["symbol"], h["kind"], h["instrument_token"]
        if (kind == "STOCK" and want_stocks) or (kind == "INDEX" and sym in wanted_indices):
            prev = by_token.get(tok)
            if prev is not None:
                if (prev[0], prev[1]) >= (h["to"], sym):
                    _emit("universe_renamed", token=tok, kept=prev[1], dropped=sym)
                    continue
                _emit("universe_renamed", token=tok, kept=sym, dropped=prev[1])
                for d in (tokens, kinds, paths):
                    d.pop(prev[1], None)
            by_token[tok] = (h["to"], sym)
            tokens[sym] = tok
            kinds[sym] = kind
            paths[sym] = f
    if want_stocks:
        _drop_left_fno(tokens, kinds, paths, insight_cache, today or datetime.now(IST).date())
    if not tokens:
        raise NoUniverse("NO_UNIVERSE (run marketmind data bootstrap)")
    # indices first, then stocks alphabetically, cap at max_symbols (indices always kept)
    idx = [s for s in tokens if kinds[s] == "INDEX"]
    stocks = sorted(s for s in tokens if kinds[s] == "STOCK")[: max(0, cfg.universe.max_symbols - len(idx))]
    ucfg = getattr(getattr(cfg, "scanner", None), "universe", None)
    if want_stocks and ucfg is not None and ucfg.mode == "liquidity_top_n":          # T-306 (default mode is fno_all: unchanged)
        from .universe_rank import rank_files
        ranked = rank_files({s: paths[s] for s in tokens if kinds[s] == "STOCK"}, ucfg.top_n, ucfg.lookback_sessions, ucfg.min_sessions)
        if ranked["selected"]:
            stocks = [r["symbol"] for r in ranked["selected"]]
            _emit("universe_ranked", version=ranked["version"], selected=len(stocks), pool=ranked["pool"],
                  excluded=len(ranked["excluded"]))
        else:                                                                         # nothing rankable: keep the current list, say so
            _emit("universe_rank_fallback", reason="no stock has volume history", pool=ranked["pool"])
    # T-862: the dict order IS the warm-up order: indices first (the context row and its PDH / PDL within the first
    # seconds of a restart), then the stocks in their sorted / ranked order (was the file order: NIFTY 50 ~9.5 min in)
    keep = set(idx) | set(stocks)
    tokens = {s: tokens[s] for s in [*idx, *stocks]}
    kinds = {s: k for s, k in kinds.items() if s in keep}
    day = today or datetime.now(IST).date()
    futs = _nearest_fut_tokens(insight_cache, day)
    volume_token = {s: futs[_INDEX_FUT_NAME[s]] for s in idx if _INDEX_FUT_NAME.get(s) in futs}
    indices = stream_indices(insight_cache, tokens)    # T-3709: before the core set, which then skips them
    core = core_instruments(cfg, insight_cache, {**tokens, **indices}, day)
    pinned = set(tokens.values()) | set(volume_token.values()) | set(core.values()) | set(indices.values())
    at = now or (datetime(day.year, day.month, day.day, tzinfo=IST) if today else datetime.now(IST))
    extra, wanted, chosen_by = (stream_stocks(cfg, replay, insight_cache, pinned, {**tokens, **indices}, core, day, at)
                                if want_stocks else ({}, 0, {}))
    return Universe(tokens, volume_token, kinds, core, extra, wanted, chosen_by, indices)


def stream_stock_room(cfg, pinned: int) -> int:
    """T-3050: how many stream-only stocks fit: the ceiling less everything pinned and the WHOLE lease room, so at the
    limit these go first and held contracts, indices and F&O stocks keep their place. Never above max_stocks."""
    room = int(cfg.ws.instrument_ceiling) - int(pinned) - int(cfg.ws.watch_max)
    return max(0, min(int(cfg.universe.stream_stocks.max_stocks), room))


def stream_stocks(cfg, replay: Path, insight_cache: Optional[Path], pinned: set, tokens: Dict[str, int],
                  core: Dict[str, int], day: date, at: Optional[datetime] = None
                  ) -> Tuple[Dict[str, int], int, Dict[str, object]]:
    """T-3050: ({symbol: token} of the stream-only stocks, how many were wanted, which list chose them). No Kite call: the
    evening list or daily bars on the data volume, tokens from the cached master. Any failure leaves the tier empty with a
    WARN: the core stream never depends on it. Owner, 7 Nov 2026: the list the evening job wrote for exactly today when
    there is one (what ideas will watch today); the turnover ranking when it is missing, broken or stale. The list is
    compared with the session the stream serves (``shared.session.current_or_next_session`` of ``at``): on a weekend,
    a holiday or after a close that is the NEXT session, the one the evening job made the list for (owner log Sat 14
    Nov 2026: the list made for Mon 16 Nov read as stale on Sat 14 Nov, a false fallback)."""
    ucfg = getattr(cfg.universe, "stream_stocks", None)
    if ucfg is None or not ucfg.enabled:
        return {}, 0, {}
    from .universe_rank import stream_stock_ranking
    try:
        listed = {name: tok for (segment, name), tok in _nse_master_tokens(insight_cache).items()
                  if segment == "NSE" and tok not in pinned}
        skip = set(tokens) | set(core)
        list_day = shared.session.current_or_next_session(at, current_schedule()) if at else None
        list_day = list_day or day
        evening, why_not = (evening_stream_list.names_for(replay, list_day) if getattr(ucfg, "evening_list", False)
                            else ([], "switched off"))
        names = [s for s in evening if s in listed and s not in skip][:int(ucfg.max_stocks)]
        chosen_by: Dict[str, object] = {"source": "evening", "for_day": list_day.isoformat(), "listed": len(evening)}
        ranked = {"pool": len(evening), "ranked": len(names), "unreadable": 0, "version": None}
        if not names:
            ranked = stream_stock_ranking(replay / "universe" / "day", listed, skip, ucfg, day)
            names = [r["symbol"] for r in ranked["selected"]]
            chosen_by = {"source": "turnover", "for_day": list_day.isoformat(),
                         "evening_list": why_not or "no stock of it is listed"}
            if getattr(ucfg, "evening_list", False):
                log.warning("stream_list_fallback", extra={"log_event": "stream_list_fallback", "log_fields": chosen_by})
    except (OSError, ValueError, csv.Error) as exc:
        log.warning("stream_stocks_unavailable", extra={"log_event": "stream_stocks_unavailable", "log_fields": {
            "error": type(exc).__name__}})
        return {}, 0, {}
    kept = names[:stream_stock_room(cfg, len(pinned))]
    _emit("universe_stream_stocks", wanted=len(names), kept=len(kept), pool=ranked["pool"], ranked=ranked["ranked"],
          unreadable=ranked["unreadable"], version=ranked["version"], source=chosen_by["source"])
    if not names or len(kept) < len(names):
        log.warning("stream_stocks_trimmed", extra={"log_event": "stream_stocks_trimmed", "log_fields": {
            "wanted": len(names), "kept": len(kept), "pinned": len(pinned), "ceiling": cfg.ws.instrument_ceiling,
            "first_left_out": names[len(kept):len(kept) + 5]}})
    return {s: listed[s] for s in kept}, len(names), chosen_by


# --- ports ----------------------------------------------------------------------------------------
class TickerPort(Protocol):
    def start(self, tokens: List[int], on_tick: Callable[[List[dict]], None],
              on_state: Callable[[str, str], None]) -> None: ...
    def stop(self) -> None: ...


# T-3585: pykiteconnect ``KiteTicker._parse_text_message`` calls ``_on_error(self, 0, data)`` for every text frame
# {"type": "error"} (websocket code 0 = "Custom error", the socket stays open) and ``_on_error`` logs ERROR
# "Connection error: 0 - <text>". A real socket error comes from ``onClose`` with the close code, followed by on_close.
_TEXT_ERROR_LINE = "Connection error: 0 - "


class _OwnCloseFilter(logging.Filter):
    """T-2065 (live 26 Oct 15:40 IST): pykiteconnect's ``KiteTicker._on_close`` always logs ERROR "Connection closed:
    <code> - <reason>", so our own close at the market-quiet stop reached Operations as the day's only live-signals
    ERROR. Armed by ``KiteTickerAdapter.stop`` for that one close: the next such record is dropped (once) and the filter
    disarms; ``start`` disarms it, so a close on a running connection keeps its ERROR line."""
    LOGGER = "kiteconnect.ticker"

    def __init__(self) -> None:
        super().__init__()
        self._armed = threading.Event()
        logging.getLogger(self.LOGGER).addFilter(self)

    def arm(self) -> None:
        self._armed.set()

    def disarm(self) -> None:
        self._armed.clear()

    def filter(self, record: logging.LogRecord) -> bool:
        if str(record.msg).startswith(_TEXT_ERROR_LINE):
            return False   # T-3585: a Kite text "error" frame; ``kite_ws_error_message`` already logs it, redacted
        if self._armed.is_set() and str(record.msg).startswith("Connection closed"):
            self._armed.clear()
            return False
        return True


_QUIET_CLOSE = _OwnCloseFilter()


def _fingerprint(token: str) -> str:
    """A one-way prefix of a token (never logged, never the token): which session a rejection belongs to."""
    import hashlib
    return hashlib.sha256(str(token).encode()).hexdigest()[:16]


# T-3408 (owner 12 Nov 2026 21:00, two Kite keys): which key each WebSocket connection runs on. Kite allows "upto 3
# websocket connections" per API key and 3000 instruments on each (https://kite.trade/docs/connect/v3/websocket/,
# retrieved 2026-11-12). The engine's own connection stays on ONE key all day: the first logged-in key in
# kite_session.key_order (the book's) when it first connects, kept on every reconnect while that key is logged in and its
# token was not refused; only a refused or removed session moves it. Its extra capture connections (capture
# .extra_connections, at most 2) run on the same key; the second key's capture connections (capture
# .other_key_connections, at most 3) run on any OTHER logged-in key, never the engine's, so no key ever holds more
# than 3 connections and no contract is on two keys (the plan's lists are disjoint, collector.instruments.split).
# A refused token is skipped for STREAM_REJECT_RECHECK_S (as market-data's REJECTED_TOKEN_RECHECK_S), then tried again.
# Committee review 13 Nov 2026 (market data P2, action 10): when the engine moves key, the capture connections are stopped
# BEFORE the engine's connection opens on its new key (``on_engine_move``, RawCapture.release_key), not on the pool's next
# loop step: with 3 capture connections on the other key the move would otherwise put a 4th connection on it.
STREAM_REJECT_RECHECK_S = 300.0


class StreamKeys:
    """The key picker of the collector's WebSocket connections (module note above). Answers (account, api_key, token)
    to the caller only; values are never logged or kept here (only the account id and a token fingerprint)."""

    def __init__(self, reader: Optional[Callable[[], list]] = None, clock: Callable[[], float] = time.monotonic):
        from shared.contracts.kite_session import logged_in_keys
        self._reader = reader or logged_in_keys
        self._clock = clock
        self.engine_account: Optional[str] = None
        self._rejected: Dict[Tuple[Optional[str], str], float] = {}
        # called with the new account before engine() hands the engine a different key (the capture pool stops its
        # connections there first); set by the service once the pool exists
        self.on_engine_move: Optional[Callable[[str], None]] = None

    def reject(self, account: Optional[str], fingerprint: str) -> None:
        self._rejected[(account, fingerprint)] = self._clock()

    def _usable(self) -> list:
        now = self._clock()
        self._rejected = {k: at for k, at in self._rejected.items() if now - at < STREAM_REJECT_RECHECK_S}
        return [r for r in self._reader() if (r[0], _fingerprint(r[2])) not in self._rejected]

    def engine(self) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """The engine's key: the one it ran on while still usable, else the first usable in key order."""
        rows = self._usable()
        row = next((r for r in rows if r[0] == self.engine_account), None) or (rows[0] if rows else None)
        if row is None:
            return None, None, None
        if self.engine_account is not None and row[0] != self.engine_account and self.on_engine_move is not None:
            self.on_engine_move(row[0])      # the capture connections leave first: never 4 on one key
        self.engine_account = row[0]
        return row

    def engine_extra(self) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """An extra capture connection on the engine's own key (never another key: that one's 3 are counted apart)."""
        return next((r for r in self._usable() if r[0] == self.engine_account), (None, None, None)) \
            if self.engine_account else (None, None, None)

    def other(self) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """A capture connection on a logged-in key that is NOT the engine's (none while the engine has no key)."""
        if not self.engine_account:
            return None, None, None
        return next((r for r in self._usable() if r[0] != self.engine_account), (None, None, None))

    def other_ready(self) -> bool:
        return self.other()[0] is not None


# States a port may report through on_state(state, detail):
#   connected | disconnected (library will retry itself) | reconnecting | noreconnect (library gave up)
#   | session_invalid (403/token problem) | error
class KiteTickerAdapter:
    """Real port over ``kiteconnect.KiteTicker`` (Twisted, threaded). One instance = one connection.
    Credentials are re-read on every ``start`` so a fresh the server login is picked up; they are never logged.
    T-3391: the default reader is the key that runs the app now (the book's key, else a tracked one that is logged in),
    so the stream runs on whichever single key is logged in.
    T-2669: the library's own reconnect is OFF (``reconnect=False``, pykiteconnect KiteTicker parameter "reconnect:
    Enable/disable auto reconnect", https://kite.trade/docs/pykiteconnect/v4/, retrieved 2 Nov 2026). With it on, its
    retries were capped at 5 s and hammered Kite with 19 handshakes in 2 minutes (2 Nov 11:03-11:05 IST); a closed
    connection is now reported once and the Collector reconnects with its jittered, capped back-off."""

    def __init__(self, credentials: Callable[[], Tuple[Optional[str], ...]] = active_session_credentials,
                 mode: str = "full", ticker_factory: Optional[Callable[..., object]] = None,
                 on_rejected: Optional[Callable[[Optional[str], str], None]] = None, missing: str = ""):
        # T-3408: ``credentials`` may answer (api_key, token) or (account, api_key, token) (StreamKeys); the account
        # the open connection runs on is ``self.account`` (an id only). ``on_rejected(account, fingerprint)`` hears a
        # 403 / TokenException close, so the key picker stops offering that token; ``missing`` names why no key came.
        self._credentials = credentials
        self._on_rejected = on_rejected
        self._missing = missing or "no access token in the session file"
        self.account: Optional[str] = None
        self._mode = mode
        self._factory = ticker_factory
        self._kt = None
        self._closing = None             # T-2669: the connection ``stop`` is closing; its close is still reported
        self._on_state: Callable[[str, str], None] = lambda *_: None
        # Price watch (live position prices): extra tokens on the SAME connection, re-subscribed on every connect.
        self._extra: Set[int] = set()
        self._core: Set[int] = set()     # T-1314: the universe passed to start(); the watch never unsubscribes it
        self._connected = False
        self._on_order: Optional[Callable[[dict], None]] = None   # T-1552: order updates of the connected user
        self._text_window: List[float] = [0.0, 0]   # T-3584: [window start (monotonic), lines in it]
        self._text_dropped = 0
        self.last_frame_at: Optional[float] = None   # T-4075 (4): epoch of the newest frame on the open connection

    def _broker_text(self, payload) -> None:
        """T-3584: Kite's own text messages on the stream into the operations log (shared.observability, through
        ``_emit`` / the logger's handlers). Kite Connect v3 WebSocket (https://kite.trade/docs/connect/v3/websocket/,
        retrieved 2026-11-14): text messages are JSON ``{"type": ..., "data": ...}``; ``message`` = "Messages and alerts
        from the broker" and ``error`` = "Error responses", each with the text in ``data``; ``order`` is the order
        postback (kept by ``_on_order_update``, never logged: account data). The text is redacted and cut to 300
        characters; at most BROKER_TEXT_PER_MINUTE lines a minute, the rest counted on the next line."""
        try:
            body = json.loads(payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload)
        except (ValueError, TypeError, AttributeError):
            return
        kind = body.get("type") if isinstance(body, dict) else None
        if kind not in ("message", "error"):
            return
        now = time.monotonic()
        if now - self._text_window[0] >= 60.0:
            self._text_window = [now, 0]
        self._text_window[1] += 1
        if self._text_window[1] > BROKER_TEXT_PER_MINUTE:
            self._text_dropped += 1
            return
        dropped, self._text_dropped = self._text_dropped, 0
        fields = {"kind": kind, "account": self.account, "text": redact(body.get("data")), "dropped_before": dropped}
        if kind == "error":
            log.warning("kite_ws_error_message", extra={"log_event": "kite_ws_error_message", "log_fields": fields})
        else:
            _emit("kite_ws_message", **fields)

    def set_order_listener(self, listener: Optional[Callable[[dict], None]]) -> None:
        """Receive KiteTicker order updates (read-only; this port never sends anything about orders)."""
        self._on_order = listener

    def start(self, tokens, on_tick, on_state) -> None:
        _QUIET_CLOSE.disarm()  # a close on the new connection is not ours: the library's ERROR line stays
        self._on_state = on_state
        self._closing = None
        self.last_frame_at = None
        creds = tuple(self._credentials())
        account, api_key, token = creds if len(creds) == 3 else (None, *creds)
        self.account = account if api_key and token else None
        if not api_key or not token:
            on_state("session_invalid", self._missing)
            return
        fingerprint = _fingerprint(token)
        rejected = self._on_rejected

        def session_ended(state_detail: str) -> None:
            if rejected is not None:
                try:
                    rejected(account, fingerprint)
                except Exception:                            # noqa: BLE001 - bookkeeping never stops a close
                    pass
            on_state("session_invalid", state_detail)
        factory = self._factory
        if factory is None:
            from kiteconnect import KiteTicker               # lazy: only the live machine needs it
            factory = KiteTicker
        kt = factory(api_key, token, reconnect=False)
        del api_key, token, creds
        tokens = [int(t) for t in tokens]
        self._core = set(tokens)

        def mine() -> bool:
            # T-2669: a late callback of an earlier connection (closed and replaced) must never move the new one's state
            return self._kt is kt or self._closing is kt

        def on_ticks(_ws, ticks):
            on_tick(list(ticks))

        def on_connect(ws, _response):
            if not mine():
                return
            every = tokens + sorted(t for t in self._extra if t not in set(tokens))
            ws.subscribe(every)
            ws.set_mode(getattr(ws, "MODE_" + self._mode.upper(), self._mode), every)
            self._connected = True
            on_state("connected", "")

        def on_close(_ws, code, reason):
            if not mine():
                return
            self._connected = False
            text = redact(reason)
            if "403" in text or "Forbidden" in text or "TokenException" in text:
                session_ended(f"{code} {text}")
            else:
                on_state("disconnected", f"{code} {text}")

        def on_error(_ws, code, reason):
            if not mine():
                return
            text = redact(reason)
            if "403" in text or "TokenException" in text:
                session_ended(f"{code} {text}")
            elif code == 0 and not isinstance(code, bool):   # the library's text-frame code (comment above)
                return   # T-3585: a text "error" frame on an open socket (logged by ``_broker_text``), not a lost link
            else:
                on_state("error", f"{code} {text}")

        def on_order_update(_ws, data):
            listener = self._on_order
            if listener is not None:
                listener(data)

        def on_noreconnect(_ws):
            if mine():
                on_state("noreconnect", "connection failed")

        def on_message(_ws, payload, is_binary):
            # T-4075 (4): every frame the library hands over, market data or not (a keep-alive frame too, when Kite
            # sends one; how often it does is not asserted here): the receive side of a later silence
            self.last_frame_at = time.time()
            if not is_binary and mine():   # market data is binary: a tick costs one bool test here
                self._broker_text(payload)

        kt.on_ticks, kt.on_connect, kt.on_close, kt.on_error = on_ticks, on_connect, on_close, on_error
        kt.on_order_update = on_order_update
        kt.on_message = on_message
        kt.on_noreconnect = on_noreconnect   # a failed connect (no socket opened, so no on_close) ends here
        self._kt = kt
        self._connect(kt)

    @staticmethod
    def _connect(kt) -> None:
        try:
            from twisted.internet import reactor
        except ImportError:                                  # fake ticker factories in tests
            kt.connect(threaded=True)
            return
        if getattr(reactor, "running", False):               # reactor thread already up: hop onto it
            reactor.callFromThread(kt.connect, threaded=True)
        else:
            kt.connect(threaded=True)

    # -- price watch: add/remove tokens on the live connection (Kite: subscribe/unsubscribe at any time) ---------------
    @staticmethod
    def _call(fn, *args) -> None:
        try:
            from twisted.internet import reactor
        except ImportError:                                  # fake ticker factories in tests
            fn(*args)
            return
        if getattr(reactor, "running", False):               # the socket belongs to the reactor thread
            reactor.callFromThread(fn, *args)
        else:
            fn(*args)

    def subscribed(self) -> Set[int]:
        """What this port has asked Kite for on the open socket (empty while not connected)."""
        return (self._core | self._extra) if self._connected else set()

    def subscribe(self, tokens) -> None:
        new = [int(t) for t in tokens if int(t) not in self._extra and int(t) not in self._core]
        self._extra.update(new)
        kt = self._kt
        if new and kt is not None and self._connected:
            self._call(kt.subscribe, new)
            self._call(kt.set_mode, getattr(kt, "MODE_" + self._mode.upper(), self._mode), new)

    def unsubscribe(self, tokens) -> None:
        gone = [int(t) for t in tokens if int(t) in self._extra and int(t) not in self._core]   # T-1314
        self._extra.difference_update(gone)
        kt = self._kt
        if gone and kt is not None and self._connected and hasattr(kt, "unsubscribe"):
            self._call(kt.unsubscribe, gone)

    def stop(self) -> None:
        self._connected = False
        kt, self._kt = self._kt, None
        if kt is None:
            return
        self._closing = kt
        _QUIET_CLOSE.arm()    # T-2065: our own close is not a library ERROR (ws_disconnected still says it, as INFO)
        try:
            kt.close()                                       # never reactor.stop(): it cannot be restarted
        except Exception as exc:                             # noqa: BLE001
            _emit("ws_stop_error", error=type(exc).__name__)


# --- tick conversion --------------------------------------------------------------------------------
def _utc(dt) -> Optional[datetime]:
    if not isinstance(dt, datetime):
        return None
    return (dt.astimezone(UTC) if dt.tzinfo is None else dt.astimezone(UTC))     # naive = host local (KiteTicker)


def _pos(v) -> Optional[float]:
    """T-1149: the one packet-number check - a real, finite, positive number (never a bool, NaN or infinity)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else None


def _count(v) -> Optional[int]:
    """T-1149: a finite, non-negative whole number (Kite volume / quantity / token), else None."""
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0 or v != int(v):
        return None
    return int(v)


_VOLUME_KEYS = ("volume_traded", "volume")
_QUANTITY_KEYS = ("last_traded_quantity", "last_quantity")


def _first(d: dict, keys):
    return next((d[k] for k in keys if d.get(k) is not None), None)


def tick_reject_reason(d) -> Optional[str]:
    """T-1149: why a raw Kite packet cannot become a Tick (bad_token / bad_ltp / bad_volume / bad_quantity), or None.
    Checked per packet before any watch, spool or freshness update, so one bad packet never stops its batch."""
    if not isinstance(d, dict) or not _count(d.get("instrument_token")):
        return "bad_token"
    if _pos(d.get("last_price")) is None:
        return "bad_ltp"
    vol = _first(d, _VOLUME_KEYS)
    if vol is not None and _count(vol) is None:
        return "bad_volume"
    ltq = _first(d, _QUANTITY_KEYS)
    if ltq is not None and _count(ltq) is None:
        return "bad_quantity"
    return None


def _book(d: dict) -> dict:
    """DF-4 / T-808 phase 2: the best bid / ask, day volume and open interest of a full-mode packet (KiteTicker keys
    ``depth.buy[0]`` / ``depth.sell[0]``, ``volume_traded``, ``oi``; https://kite.trade/docs/connect/v3/websocket/).
    A missing or non-positive value is left out, never guessed: an ltp-mode packet adds nothing."""
    pos = _pos
    out = {}
    depth = d.get("depth") if isinstance(d.get("depth"), dict) else {}
    for side, key in (("buy", "bid"), ("sell", "ask")):
        levels = depth.get(side)
        top = levels[0] if isinstance(levels, list) and levels and isinstance(levels[0], dict) else {}
        if (price := pos(top.get("price"))) is not None and (qty := pos(top.get("quantity"))) is not None:
            out[key] = price
            out[f"{key}_qty"] = qty   # T-3514: the best level's quantity (the options lane's depth check)
    for src, key in (("volume_traded", "volume"), ("oi", "oi")):
        v = d.get(src)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < float("inf"):
            out[key] = v
    # T-1314: the previous close (Kite tick ohlc.close), so market-data's option quote from a tick has change / pChange
    ohlc = d.get("ohlc") if isinstance(d.get("ohlc"), dict) else {}
    if (close := pos(ohlc.get("close"))) is not None:
        out["prev_close"] = close
    # T-1148: the day's open / high / low (full-mode ohlc), so market-data's /quotes answers a stock or index from the
    # stream with every field its readers use (Kite /quote ohlc)
    for key in ("open", "high", "low"):
        if (value := pos(ohlc.get(key))) is not None:
            out[f"day_{key}"] = value
    return out


def tick_from_kite(d: dict, symbol: str, recv: datetime) -> Optional[Tick]:
    if tick_reject_reason(d) is not None:
        return None
    ohlc = d.get("ohlc") if isinstance(d.get("ohlc"), dict) else {}
    return Tick(token=_count(d["instrument_token"]), symbol=symbol,
                ts_exchange=_utc(d.get("exchange_timestamp")) or _utc(d.get("last_trade_time")),
                ts_recv=recv, ltp=_pos(d["last_price"]), volume_cum=_count(_first(d, _VOLUME_KEYS)),
                ltq=_count(_first(d, _QUANTITY_KEYS)), prev_close=_pos(ohlc.get("close")),
                # T-2275: Kite full-mode tick "last_trade_time" (quote packet bytes 44-48, "Last traded timestamp";
                # https://kite.trade/docs/connect/v3/websocket/ and pykiteconnect ticker.py, retrieved 29 Oct 2026)
                last_trade_time=_utc(d.get("last_trade_time")))


# --- gap tracking -----------------------------------------------------------------------------------
def stream_minute(ts_ist: datetime) -> bool:
    """T-4046: True when ``ts_ist`` lies in the continuous session of a segment the socket carries (STREAM_SEGMENTS):
    on a regular CAS-era day 09:15-15:40, stocks to 15:15 and futures and options to 15:40 (each from the schedule)."""
    return any(in_session(ts_ist, segment) for segment in STREAM_SEGMENTS)


def market_open(now_epoch: float) -> bool:
    """Verified trading day AND a segment of the stream in its continuous session (T-360 schedule; was weekday-only
    09:15-15:30, so the watchdog recycled a silent socket on holidays, E-016). T-4046: it was the stocks' session
    alone, so from the stocks' close (15:15) to the F&O close (15:40) the feed was not watched and a break left no gap."""
    t = datetime.fromtimestamp(now_epoch, IST)
    return current_schedule().is_trading_day(t.date()) is True and stream_minute(t)


def stream_due(now_epoch: float, lead_s: float = STREAM_LEAD_S) -> bool:
    """Time-awareness audit #18: True when the Kite ticker is worth running. While prices can move
    (``shared.session.quiet_since`` is None: pre-open and session of a trading day, or a day the calendar cannot
    verify, where it fails toward streaming as before) and from ``lead_s`` before the next session's earliest pre-open
    (regular day 08:45; Muhurat 8 Nov 2026 13:50). False through a quiet evening, night, weekend or holiday: no
    websocket handshakes against an expired token and no idle socket open all evening."""
    sched = current_schedule()
    now = datetime.fromtimestamp(now_epoch, IST)
    if shared.session.quiet_since(now, sched) is None:
        return True
    day = now.date()
    era = sched.era_for(day) if sched.is_trading_day(day) is True else None
    if era is None or now >= datetime.combine(day, shared.session.session_span(era.segments)[0], IST):
        day = shared.session.next_session(day, schedule=sched)
        era = sched.era_for(day)
    if era is None:
        return True                                      # no schedule row: cannot say, keep the old behaviour
    start = datetime.combine(day, shared.session.session_span(era.segments)[0], IST)
    return now >= start - timedelta(seconds=lead_s)


@dataclass(frozen=True)
class GapEvent:
    start: datetime                     # UTC, last time data was known good
    end: datetime                       # UTC, connection restored
    seconds: float
    minutes: Tuple[datetime, ...]       # IST 1m bucket opens touched by the outage, in session for ANY stream segment
    #                                     (T-4046: a reader keeps the minutes of its own segment, bars.in_session)
    symbols: Tuple[str, ...]            # symbols that had ticked before the loss
    cause: str = "ws_outage"            # T-1174: "queue_overflow" = ticks dropped by the full queue (drop-oldest)


class GapTracker:
    def __init__(self, in_session: Callable[[float], bool] = market_open):
        self._in_session = in_session
        self._lost_at: Optional[float] = None
        self.open_symbols: Set[str] = set()

    @property
    def lost(self) -> bool:
        return self._lost_at is not None

    def mark_lost(self, last_good_epoch: float) -> None:
        if self._lost_at is None:
            self._lost_at = last_good_epoch

    def mark_restored(self, now_epoch: float, symbols_seen: Sequence[str]) -> Optional[GapEvent]:
        start, self._lost_at = self._lost_at, None
        if start is None or not (self._in_session(start) or self._in_session(now_epoch)):
            return None
        s = datetime.fromtimestamp(start, UTC)
        e = datetime.fromtimestamp(now_epoch, UTC)
        mins: List[datetime] = []
        m = minute_floor(s.astimezone(IST))
        while m <= e.astimezone(IST) and len(mins) < 400:
            if stream_minute(m):
                mins.append(m)
            m += timedelta(minutes=1)
        syms = tuple(sorted(symbols_seen))
        self.open_symbols |= set(syms)
        return GapEvent(s, e, max(0.0, now_epoch - start), tuple(mins), syms)

    def clear(self, symbols: Sequence[str]) -> None:
        self.open_symbols -= set(symbols)


# --- collector --------------------------------------------------------------------------------------
class Collector:
    """Supervises one port: (re)connect with back-off, spool-then-sink-then-ack, gap events, stats."""

    def __init__(self, cfg, port: TickerPort, spool: SpoolWriter, universe: Universe,
                 clock: Callable[[], float] = time.time, *,
                 credentials: Callable[[], Tuple[Optional[str], Optional[str]]] = active_session_credentials,
                 sleep: Callable[[float], "asyncio.Future"] = asyncio.sleep,
                 on_gap: Optional[Callable[[GapEvent], None]] = None,
                 in_session: Callable[[float], bool] = market_open,
                 max_queue: int = 50_000, poll_s: float = 0.05,
                 session_retry_s: float = 60.0,
                 idle_retry_s: Optional[float] = None,
                 retry_window: Optional[Callable[[float], bool]] = None,
                 tape_open: Callable[[float], bool] = tape_open,
                 stream_due: Optional[Callable[[float], bool]] = None,
                 rand: Callable[[], float] = random.random, raw=None):
        if int(cfg.ws.connections) > 1:
            raise ValueError("signal engine uses exactly one WebSocket connection (ws.connections <= 1)")
        self.cfg, self.port, self.spool, self.universe = cfg, port, spool, universe
        self._clock, self._credentials, self._sleep = clock, credentials, sleep
        self._on_gap, self._in_session = on_gap, in_session
        self._max_queue, self._poll = max_queue, poll_s
        self._session_retry = session_retry_s
        # T-2669: the one reconnect back-off (the library's own retries are off): settings registry engine.ws
        self._backoff_max = float(cfg.ws.reconnect_max_s)
        self._jitter = float(cfg.ws.reconnect_jitter)
        self._rand = rand
        self._attempt = 0                  # failed connects since data last flowed (0: none)
        self._port_started_at: Optional[float] = None
        # R-095: with no valid Kite session the 60 s retry only matters near a trading session. Outside
        # `retry_window` (pre-open .. just after close on a trading day) retry every `idle_retry_s` instead of
        # hammering all night / on holidays. None keeps the single fixed interval.
        self._idle_retry, self._retry_window = idle_retry_s, retry_window
        # Audit #18: off-market (``stream_due`` False) the port is neither started nor kept open. None = always due.
        self._stream_due = stream_due
        # T-1606: only ticks received inside the day's tick-tape window (session calendar + schedule era) are spooled
        self._tape_open = tape_open
        self.off_tape_ticks = 0
        # MVP-004 (owner 11 Nov 2026): every received packet, raw, before validation (capture_pool.RawCapture or None)
        self.raw = raw
        self._base_backoff = float(cfg.ws.reconnect_interval_s)
        self._stale_after = float(cfg.ws.stale_after_s)
        self._symbol_live_after = float(cfg.ws.symbol_live_after_s)
        self._token_symbol = universe.token_symbols()
        self._q: "queue.SimpleQueue" = queue.SimpleQueue()
        self._depth = 0
        self._lock = threading.Lock()
        self._state = "idle"
        self._reason = "OK"
        self._port_started = False
        self._next_start = 0.0
        self._retry_reason = ""
        self._connected_at: Optional[float] = None
        self._ever_connected = False
        self._last_tick_at: Optional[float] = None          # epoch of the last received batch
        # T-4075 / T-3864: the receive side, apart from what the loop has fed. ``_recv_at``: when the ticker thread last
        # queued packets; ``_watched_at`` / ``_quiet_s``: the silence watchdog's last check and the silence it has seen
        # while awake; ``stalls``: pauses of this process between two checks (never read as a silent feed).
        self._recv_at: Optional[float] = None
        self._watched_at: Optional[float] = None
        self._watched_ref = 0.0
        self._quiet_s = 0.0
        self.stalls = 0
        self.last_stall: Optional[dict] = None
        self._last_drain: Tuple[float, int] = (0.0, 0)      # (seconds, ticks) of the newest drain that fed ticks
        # T-4046: the newest accepted packet per schedule segment (STREAM_SEGMENTS), for the per-segment update age
        self._segment_at: Dict[str, float] = {}
        self._token_segment: Dict[int, str] = {
            tok: (FO if sym.endswith(FUT_SUFFIX) else STREAM_STOCK_SEGMENT if sym in universe.stream_stocks
                  else STREAM_INDEX_SEGMENT if sym in universe.stream_indices else SEGMENT)
            for tok, sym in universe.token_symbols().items()}
        self._seen: Set[str] = set()
        self._live_ticks: Dict[str, Tick] = {}
        self._gaps = GapTracker(in_session)
        self.gaps: List[GapEvent] = []
        self.reconnects = 0
        self.dropped = 0
        self.unknown_tokens = 0
        self.bad_ticks = 0
        self.bad_tick_reasons: Dict[str, int] = {}             # T-1149: rejected packets by reason
        # T-2124: the same counts for ONE IST day (System > Data collection "ticks today"); the totals run since start
        self._day_ticks: dict = {"session": None, "accepted": 0, "rejected": 0, "reasons": {}}
        self.ticks_in = 0
        # T-2067: a full queue (loop busy) spills its oldest batches straight to the spool from the ticker thread, so no
        # tick is lost before disk; ``dropped`` counts only ticks that could not even be written there.
        self.spilled = 0
        self.consumer_errors = 0                    # exceptions raised by the tick consumer (bars/strategies), counted
        self._spool_lock = threading.Lock()        # order: _spool_lock before _lock (drain and spill both take both)
        # T-2067: while held (warm-up and restart recovery) drained ticks are spooled but kept from the bar path: they
        # reach ``_held`` (display price, leased contracts) and are replayed from the spool by ``recover`` in seq order.
        self._held: Optional[Callable[[Tick], None]] = None
        self._unfed: Dict[str, int] = {}                      # T-3864: the drain in progress's ticks not fed yet
        self._fed_waiters: Dict[str, asyncio.Event] = {}      # reads waiting for a symbol's unfed ticks (wait_fed)
        self.acked_seq = 0                          # the newest seq whose tick reached the bar path (this process)
        self._down_since: Optional[float] = clock()   # review 26 Oct #3: since when the ticker is not connected
        self._stopping = False
        self._pending_state: List[Tuple[str, str]] = []
        self._last_emit: Dict[str, float] = {}
        # T-1174 (W1-E E-006): ticks dropped by the full queue are a gap, not silent loss. The ticker thread only
        # widens a per-token [first, last] epoch range here; the supervisor turns closed ranges into GapEvents.
        self._overflow_raw: Dict[int, List[float]] = {}
        self._overflow_pending: Dict[str, Tuple[datetime, datetime]] = {}   # symbol -> IST minute range, merged
        self._overflow_refill: Dict[str, Tuple[datetime, datetime]] = {}    # emitted, awaiting clear_gap
        self.overflow_gaps = 0
        # Price watch (live position prices for the Tracker, 8 Oct 2026): instrument tokens leased by a local reader
        # (token -> lease end, epoch) are added to the SAME connection; their ticks update `latest` only (never the
        # spool, bars or signals). Kite: 3000 instruments per connection, 3 connections per API key
        # (https://kite.trade/docs/connect/v3/websocket/, read 8 Oct 2026); the watch stays inside 3000 - universe.
        self._watch_lease: Dict[int, float] = {}
        # DF-4 / T-808: each lease's tier (D positions, C contracts) and start, for priority eviction and the tier report
        self._watch_tier: Dict[int, tuple] = {}
        self.tier_refused: Dict[str, int] = {}
        self.tier_evicted: Dict[str, int] = {}
        self._watch_on: Set[int] = set()
        # T-1314 (T-1303 / T-1308, live 22 Oct: NIFTY 50 went STALE at 11:21 one tick before "watch changed: 1
        # dropped"): the universe tokens (indices, their FUTs, the stocks) are PINNED. A read of a pinned token is
        # answered from its ticks but is never leased, never counts against the watch cap and never subscribes or
        # unsubscribes anything, so a lease expiring can no longer remove a universe instrument from the socket.
        self._pinned: Set[int] = set(universe.subscribe_tokens())
        self._pinned_read: Dict[int, float] = {}            # pinned token -> read-lease end (latest kept while read)
        self.watch_max = max(0, min(int(cfg.ws.watch_max), KITE_INSTRUMENTS_PER_CONNECTION - len(self._pinned)))
        self.watch_refused = 0
        self.latest: Dict[int, dict] = {}
        self.watch_seq = 0
        self._watch_event: Optional[asyncio.Event] = None
        # T-1552 / T-1553 stage 3: BAR leases (option contracts of active ideas and open positions). A bar-leased token
        # is also a watch lease (same connection, same cap room); unlike a plain watch its ticks go to the spool (the
        # day's tick tape, compacted per symbol at the close like the universe's) and to the sink (the engine's 1m
        # builder). token -> {"symbol", "tier", "end", "since"}. Cap: leases.max_contracts, never above the watch room.
        lcfg = getattr(cfg, "leases", None)
        self.bar_lease_enabled = bool(getattr(lcfg, "enabled", True))
        self.bar_lease_max = max(0, min(int(getattr(lcfg, "max_contracts", BAR_LEASE_MAX_DEFAULT)), self.watch_max))
        self.bar_lease_ttl = float(getattr(lcfg, "ttl_s", BAR_LEASE_TTL_S))
        self.bar_lease_max_ttl = float(getattr(lcfg, "max_ttl_s", BAR_LEASE_MAX_TTL_S))
        self._bar_lease: Dict[int, dict] = {}
        self._bar_symbol: Dict[int, str] = {}                # token -> contract symbol, while bar-leased
        self.bar_lease_refused: Dict[str, int] = {}
        self.bar_lease_evicted: Dict[str, int] = {}          # T-2526: by the evicted lease's tier
        self.bar_lease_expired = 0
        self.on_bar_lease_end: Optional[Callable[[int, str, str], None]] = None   # (token, symbol, reason)
        # T-1552 item 5: order updates (ticker thread -> list under the lock -> ring buffer on the loop)
        self._order_pending: List[Tuple[float, dict]] = []
        self.order_updates_kept: "deque" = deque(maxlen=ORDER_UPDATES_KEPT)
        self.order_seq = 0
        self.order_updates_in = 0
        self._order_event: Optional[asyncio.Event] = None
        if hasattr(port, "set_order_listener"):
            port.set_order_listener(self._on_order_update)

    # -- thread-side callbacks (ticker thread) -------------------------------------------------
    def _on_tick(self, raws: List[dict]) -> None:
        now = self._clock()
        with self._lock:
            self._q.put((now, raws))
            self._depth += len(raws)
            self._recv_at = now                 # T-4075: when Kite last handed packets to this process (ticker thread)
            over = self._depth > self._max_queue
        if over:
            self._spill()

    def _spill(self) -> None:
        """Ticker thread, queue over ``max_queue`` (the loop is not draining): write the oldest batches straight to the
        spool, so every tick reaches disk (T-2067; it used to drop them, a hole in the tick tape for good). They skip the
        live bar path, so their minutes become a queue_overflow gap that the REST refill repairs (T-1174)."""
        with self._spool_lock:
            batches = []
            with self._lock:
                while self._depth > self._max_queue:
                    try:
                        batch = self._q.get_nowait()
                    except queue.Empty:
                        break
                    self._depth -= len(batch[1])
                    self._note_dropped(*batch)
                    batches.append(batch)
            if not batches:
                return
            if self.raw is not None:
                self.raw.record(batches)                    # MVP-004: raw first, before any validation
            ticks, _watched = self._accept(batches, note_watch=False)
            tape = [t for t in ticks if self._tape_open(t.ts_recv.timestamp())]
            self.off_tape_ticks += len(ticks) - len(tape)
            refused = getattr(self.spool, "refused_disk", 0)
            try:
                if tape:
                    self.spool.append_many(tape)
            except Exception as exc:                            # disk failure: these ticks are lost, counted and logged
                self.dropped += len(tape)
                self._emit_limited("queue_overflow", 60, dropped=self.dropped, error=type(exc).__name__)
                return
            if getattr(self.spool, "refused_disk", 0) > refused:   # T-3536: refused (disk nearly full): lost, counted
                self.dropped += len(tape)
                self._emit_limited("queue_overflow", 60, dropped=self.dropped, error="disk_low")
                return
            self.spilled += len(tape)
            self.ticks_in += len(ticks)
            self._emit_limited("queue_spilled", 60, spilled=self.spilled)

    def _note_dropped(self, recv_epoch: float, raws: List[dict]) -> None:
        """Ticker thread, lock held: widen each dropped token's [first, last] tick time. No I/O, no allocation per
        tick beyond a two-float range per instrument, so the callback stays non-blocking."""
        for d in raws:
            tok = d.get("instrument_token") if isinstance(d, dict) else None
            if tok not in self._token_symbol and tok not in self._bar_symbol:
                continue                                    # unknown or watch-only token: feeds no bar
            ts = _utc(d.get("exchange_timestamp")) or _utc(d.get("last_trade_time"))
            epoch = ts.timestamp() if ts is not None else recv_epoch
            rng = self._overflow_raw.get(tok)
            if rng is None:
                self._overflow_raw[tok] = [epoch, epoch]
            elif epoch < rng[0]:
                rng[0] = epoch
            elif epoch > rng[1]:
                rng[1] = epoch

    def _flush_overflow(self) -> List[GapEvent]:
        """Supervisor side: merge the dropped ranges per symbol (an index FUT maps to its index, whose refill also
        fetches the FUT) and, once a range's last minute has closed, hand it to ``on_gap`` like a reconnect gap so
        the existing REST refill (and its rate limiter) repairs those minutes. A range already handed out and not yet
        cleared is not requested again."""
        with self._lock:
            raw, self._overflow_raw = self._overflow_raw, {}
        for tok, (first, last) in raw.items():
            sym = self._token_symbol.get(tok) or self._bar_symbol.get(tok)
            if sym is None:
                continue                                    # a bar lease that ended since the drop: nothing to repair
            sym = sym[:-len(FUT_SUFFIX)] if sym.endswith(FUT_SUFFIX) else sym
            s = minute_floor(datetime.fromtimestamp(first, IST))
            e = minute_floor(datetime.fromtimestamp(last, IST))
            held = self._overflow_refill.get(sym)
            if held is not None and held[0] <= s and e <= held[1]:
                continue                                    # inside a refill already requested
            cur = self._overflow_pending.get(sym)
            self._overflow_pending[sym] = (min(s, cur[0]), max(e, cur[1])) if cur else (s, e)
        if not self._overflow_pending:
            return []
        now = self._clock()
        groups: Dict[Tuple[datetime, datetime], List[str]] = {}
        for sym, (s, e) in list(self._overflow_pending.items()):
            if now < e.timestamp() + 60:
                continue                                    # last affected minute still forming: refill later
            del self._overflow_pending[sym]
            groups.setdefault((s, e), []).append(sym)
        events = []
        for (s, e), syms in sorted(groups.items()):
            mins: List[datetime] = []
            m = s
            while m <= e and len(mins) < 400:
                if stream_minute(m):
                    mins.append(m)
                m += timedelta(minutes=1)
            if not mins:
                continue
            ev = GapEvent(s.astimezone(UTC), (e + timedelta(minutes=1)).astimezone(UTC), (e - s).total_seconds() + 60,
                          tuple(mins), tuple(sorted(syms)), cause="queue_overflow")
            for sym in syms:
                self._overflow_refill[sym] = (s, e)
            self._gaps.open_symbols |= set(syms)
            self.gaps.append(ev)
            self.overflow_gaps += 1
            events.append(ev)
            if self._on_gap:   # spec 16: the gap handler logs gap_detected once (collector/service._on_gap)
                self._on_gap(ev)
            else:
                _emit("gap_detected", cause="queue_overflow", symbols=len(ev.symbols), minutes=len(ev.minutes))
        return events

    def _on_state(self, state: str, detail: str) -> None:
        with self._lock:
            self._pending_state.append((state, detail))

    def _on_order_update(self, data) -> None:
        """Ticker thread: keep only the allowed fields, hand them to the loop. Never logged (account data)."""
        view = order_update_view(data)
        if view is None:
            return
        with self._lock:
            self._order_pending.append((self._clock(), view))
            if len(self._order_pending) > ORDER_UPDATES_KEPT:      # a stalled loop never grows this without bound
                del self._order_pending[:-ORDER_UPDATES_KEPT]

    def _drain_orders(self) -> int:
        with self._lock:
            pending, self._order_pending = self._order_pending, []
        for epoch, view in pending:
            self.order_seq += 1
            self.order_updates_in += 1
            self.order_updates_kept.append({"seq": self.order_seq,
                                            "received_at": datetime.fromtimestamp(epoch, UTC).isoformat(),
                                            "order": view})
        if pending:
            ev, self._order_event = self._order_event, None
            if ev is not None:
                ev.set()
        return len(pending)

    def order_updates(self, after_seq: int = 0, limit: int = 200) -> dict:
        """Order updates with ``seq`` > ``after_seq`` (oldest first, at most ``limit``). ``first_seq`` is the oldest
        still kept: a reader whose ``after_seq`` is older than ``first_seq - 1`` missed updates (``missed`` true)."""
        rows = [r for r in self.order_updates_kept if r["seq"] > after_seq][: max(1, int(limit))]
        first = self.order_updates_kept[0]["seq"] if self.order_updates_kept else self.order_seq + 1
        return {"seq": self.order_seq, "first_seq": first, "missed": after_seq < first - 1,
                "updates": rows, "ws": self.watch_state(), "kept": ORDER_UPDATES_KEPT,
                "source": "KITE_WEBSOCKET_ORDER_UPDATE"}

    async def wait_orders(self, after_seq: int, timeout: float) -> int:
        if self.order_seq > after_seq:
            return self.order_seq
        if self._order_event is None:
            self._order_event = asyncio.Event()
        try:
            await asyncio.wait_for(self._order_event.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        return self.order_seq

    def _emit_limited(self, event: str, every_s: float, **fields) -> None:
        now = self._clock()
        if now - self._last_emit.get(event, -1e18) >= every_s:
            self._last_emit[event] = now
            _emit(event, **fields)

    # -- supervisor ------------------------------------------------------------------------------
    def _apply_states(self) -> None:
        with self._lock:
            states, self._pending_state = self._pending_state, []
        now = self._clock()
        for state, detail in states:
            if state == "connected":
                if self._ever_connected:
                    self.reconnects += 1
                self._state, self._reason = "connected", "OK"
                self._connected_at = now
                self._ever_connected = True
                _emit("ws_connected", subscribed=len(self.universe.tokens), watch=len(self._watch_on),
                      reconnects=self.reconnects, pinned=len(self._pinned))   # T-1188: once per connect, never per tick
                ev = self._gaps.mark_restored(now, self._gap_symbols())
                if ev is not None:
                    self.gaps.append(ev)
                    _emit("ws_reconnected", gap_seconds=round(ev.seconds, 1), minutes=len(ev.minutes),
                          symbols=len(ev.symbols))
                    if self._on_gap:   # spec 16: one gap_detected line per gap, from the handler
                        self._on_gap(ev)
                    else:
                        _emit("gap_detected", symbols=len(ev.symbols), minutes=len(ev.minutes))
            elif state in ("disconnected", "error"):
                self._state = state if state != "error" else self._state
                self._gaps.mark_lost(self._last_tick_at or now)
                self._retry_reason = detail or state
                self._emit_limited("ws_disconnected", 60, state=state, detail=redact(detail))
            elif state in ("noreconnect", "session_invalid"):
                self._state = state
                self._gaps.mark_lost(self._last_tick_at or now)
                if state == "session_invalid":
                    self._reason = SESSION_INVALID
                    self._emit_limited("kite_session_invalid", 600)
                else:
                    self._retry_reason = detail or state
                    self._emit_limited("ws_disconnected", 60, state=state, detail=redact(detail))

    def _gap_symbols(self) -> List[str]:
        """T-2669: the symbols a socket outage leaves gap-open: every symbol seen, with an index FUT ("NIFTY 50::FUT")
        folded into its index (the index refill also fetches the FUT's minutes, as ``_flush_overflow`` does). The FUT
        used to be gap-open on its own; no refill ever cleared it, so /health stayed DEGRADED "DATA_GAP: 3 symbols"
        for the rest of the session after a multi-minute outage (2 Nov 2026 11:03-11:05 IST)."""
        return sorted({s[:-len(FUT_SUFFIX)] if s.endswith(FUT_SUFFIX) else s for s in self._seen})

    def _stop_port(self) -> None:
        try:
            self.port.stop()
        except Exception as exc:                                # noqa: BLE001
            _emit("ws_stop_error", error=type(exc).__name__)
        self._port_started = False
        self._port_started_at = None

    def _schedule_retry(self, now: float, reason: str) -> None:
        """T-2669: the one reconnect timer. The port is already stopped; the next start waits ``reconnect_delay`` and
        each attempt is logged once with why the previous connection ended (never a secret: ``redact``)."""
        self._attempt += 1
        delay = reconnect_delay(self._attempt, self._base_backoff, self._backoff_max, self._jitter, self._rand())
        self._next_start = now + delay
        _emit("ws_reconnect_scheduled", attempt=self._attempt, delay_s=round(delay, 1), reason=redact(reason)[:200])

    def _invalid_retry_delay(self, now: float) -> float:
        if self._idle_retry is None or self._retry_window is None or self._retry_window(now):
            return self._session_retry
        return max(self._session_retry, self._idle_retry)

    def _silent_for(self, now: float, ref: float) -> float:
        """T-3864 / T-4075 (live 19 Nov 2026 09:33: this process stood still for 20 s at its memory limit, the first
        check after it read "no ticks for 20 s", closed a healthy socket and lost 24.5 s of ticks on 516 symbols): the
        silence the watchdog has SEEN since ``ref`` (the newest packet or connect). Each check adds the time since the
        previous one, at most SILENCE_STEP_MAX_S, and packets or a connect since then start the count again; so a real
        silence is found after ``ws.stale_after_s`` as before (the loop checks every ``poll_s``), while a pause of this
        process, however long, adds one step. Such a pause is counted and said once a minute (``collector_stalled``)."""
        last, self._watched_at = self._watched_at, now
        if last is None:
            self._watched_ref, self._quiet_s = ref, 0.0
            return 0.0
        step = max(0.0, now - last)
        if step > STALL_REPORT_S:
            self.stalls += 1
            self.last_stall = {"at": datetime.fromtimestamp(now, UTC).isoformat(), "seconds": round(step, 1),
                               **self._receive_view(now)}
            self._emit_limited("collector_stalled", 60, seconds=round(step, 1), count=self.stalls,
                               **self._receive_view(now))
        seen = min(step, SILENCE_STEP_MAX_S)
        if ref != self._watched_ref:
            self._watched_ref, self._quiet_s = ref, min(seen, max(0.0, now - ref))
        else:
            self._quiet_s += seen
        return self._quiet_s

    def _receive_view(self, now: float) -> dict:
        """T-4075 (4): the receive side of a silence, so its cause can be told apart. ``frame_age_s``: the newest
        WebSocket frame of any kind (a keep-alive frame included; None: the port does not report it); ``packet_age_s``:
        the newest market packet handed to this process; ``fed_age_s``: the newest tick the loop has fed. Frames
        arriving without packets: Kite keeps the socket open and sends no market data. No frame at all: the link or
        Kite's end. Packets newer than what was fed: this process is behind."""
        frame = getattr(self.port, "last_frame_at", None)
        age = lambda at: None if at is None else round(max(0.0, now - at), 1)   # noqa: E731
        return {"frame_age_s": age(frame), "packet_age_s": age(self._recv_at), "fed_age_s": age(self._last_tick_at),
                "queued": self._depth, "last_drain_s": self._last_drain[0], "last_drain_ticks": self._last_drain[1]}

    def _supervise(self) -> None:
        now = self._clock()
        if self._stream_due is not None and not self._stream_due(now):
            if self._port_started:
                self._stop_port()
                _emit("ws_idle_market_quiet")
            self._state, self._reason = "idle", MARKET_QUIET     # /health: idle by design, not broken
            self._next_start = 0.0                             # connect at once when the pre-open lead begins
            return
        if self._port_started and self._state == "session_invalid":
            self._stop_port()
            self._next_start = now + self._invalid_retry_delay(now)
        elif self._port_started and self._state in ("noreconnect", "disconnected"):
            # T-2669: the library no longer retries by itself; a closed or failed connection is re-created here
            self._stop_port()
            self._schedule_retry(now, self._retry_reason or self._state)
        elif (self._port_started and self._state == "connecting" and self._port_started_at is not None
              and now - self._port_started_at > CONNECT_TIMEOUT_S):
            self._stop_port()
            self._state = "disconnected"
            self._gaps.mark_lost(self._last_tick_at or now)
            self._schedule_retry(now, f"no connection after {CONNECT_TIMEOUT_S:.0f} s")
        # tick-age watchdog: connected but silent during the session -> treat as lost, re-create the port
        if self._port_started and self._state == "connected" and self._in_session(now):
            ref = max(self._last_tick_at or 0.0, self._connected_at or 0.0, self._recv_at or 0.0)
            if self._silent_for(now, ref) > self._stale_after:
                self._emit_limited("ws_stale", 60, age_s=round(now - ref, 1), **self._receive_view(now))
                self._gaps.mark_lost(self._last_tick_at or self._connected_at or now)
                self._stop_port()
                self._state = "stale"
                self._schedule_retry(now, f"no ticks for {now - ref:.0f} s")
        else:
            self._watched_at = None             # not judged now: the next judged check starts a fresh count
        if not self._port_started and now >= self._next_start and not self._stopping:
            api_key, token = self._credentials()               # re-read on every (re)connect
            ok = bool(api_key and token)
            del api_key, token
            if not ok:
                self._state, self._reason = "session_invalid", SESSION_INVALID
                self._emit_limited("kite_session_invalid", 600)
                self._next_start = now + self._invalid_retry_delay(now)
                return
            self._state, self._reason = "connecting", "OK"
            self._port_started = True
            self._port_started_at = now
            self.port.start(self.universe.subscribe_tokens(), self._on_tick, self._on_state)

    # -- price watch -------------------------------------------------------------------------------
    def want(self, tokens, lease_s: float = WATCH_LEASE_S, tier: str = "D") -> List[int]:
        """Lease `tokens` for `lease_s` seconds (renewed by every read). Returns the tokens refused by the cap.
        DF-4 / T-808: ``tier`` D (open positions, the Tracker), C (Desk contracts) or V (chart / page prices). When the
        cap is full a request evicts a strictly lower-tier lease (lowest tier, least recently read first); otherwise it
        is refused. T-1314: a pinned (universe) token is never leased: it is always subscribed."""
        tier = normalise(tier)
        now, refused = self._clock(), []
        tokens = list(tokens)
        keep = getattr(self.raw, "keep", None)
        if keep is not None:
            keep.note(tokens, tier, now)   # T-3302: a held contract's raw ticks are kept forever (memory only)
        for t in tokens:
            t = int(t)
            if t in self._pinned:
                self._pinned_read[t] = now + lease_s
                continue
            if t not in self._watch_lease and len(self._watch_lease) >= self.watch_max:
                victim = eviction_victim(self._watch_tier, tier)
                if victim is None:
                    refused.append(t)
                    self.tier_refused[tier] = self.tier_refused.get(tier, 0) + 1
                    continue
                gone = self._watch_tier.pop(victim, ("C", 0.0))[0]
                self._watch_lease.pop(victim, None)
                self.tier_evicted[gone] = self.tier_evicted.get(gone, 0) + 1
            held = self._watch_tier.get(t)
            # a higher tier upgrades the lease; every read renews its last-use time (T-1314: eviction is LRU)
            best = tier if held is None or RANK_OF.get(tier, 9) < RANK_OF.get(held[0], 9) else held[0]
            self._watch_tier[t] = (best, now)
            # T-1552: never shortened by a shorter reader (a 30 s price read must not cut a 5-minute bar lease)
            self._watch_lease[t] = max(self._watch_lease.get(t, 0.0), now + lease_s)
        if refused:
            self.watch_refused += len(refused)
            self._emit_limited("watch_cap", 60, refused=len(refused), cap=self.watch_max)
        return refused

    # -- bar leases (T-1552 / T-1553 stage 3) ------------------------------------------------------
    def lease_bars(self, contracts: Dict[int, str], ttl_s: Optional[float] = None, tier: str = "C") -> dict:
        """Lease option contracts ``{token: tradingsymbol}`` into the stream for ``ttl_s`` (renewed by every call):
        subscribed on the one connection (a watch lease of ``tier``), their ticks spooled to the day's tick tape and
        built into 1m bars by the engine. Returns ``{"started": [...], "renewed": [...], "refused": {token: reason}}``.
        Refusal reasons: DISABLED, UNIVERSE (a pinned universe token already has bars), BAD_SYMBOL, SYMBOL_TAKEN,
        CAP (leases.max_contracts), WATCH_CAP (the shared watch room).
        T-2526: the cap is tier-aware (D open positions > C ideas and Desk cards > P fast-pass picks). When it is full
        a new lease evicts the lowest-tier, oldest bar lease of a strictly lower tier (ended EVICTED_BY_TIER) and is
        refused CAP only when none is held, so a D lease is never refused while a C or P lease holds the room."""
        ttl = min(max(1.0, float(ttl_s if ttl_s is not None else self.bar_lease_ttl)), self.bar_lease_max_ttl)
        ttl += BAR_LEASE_RENEW_MARGIN_S          # T-2892: a renewal on its own cadence keeps the series
        tier = normalise(tier, default="C")
        now = self._clock()
        out: dict = {"started": [], "renewed": [], "refused": {}}
        taken = {s: t for t, s in self._bar_symbol.items()}
        universe = set(self._token_symbol.values())

        def refuse(token: int, why: str) -> None:
            out["refused"][token] = why
            self.bar_lease_refused[why] = self.bar_lease_refused.get(why, 0) + 1

        for token, symbol in sorted(contracts.items()):
            token, symbol = int(token), str(symbol or "").strip().upper()
            victim = None
            if not self.bar_lease_enabled:
                refuse(token, "DISABLED")
            elif token in self._pinned:
                refuse(token, "UNIVERSE")
            elif not _CONTRACT_SYMBOL.match(symbol) or symbol in universe:
                refuse(token, "BAD_SYMBOL")
            elif taken.get(symbol, token) != token or self._bar_symbol.get(token, symbol) != symbol:
                refuse(token, "SYMBOL_TAKEN")
            elif token not in self._bar_lease and len(self._bar_lease) >= self.bar_lease_max and (
                    victim := eviction_victim({t: (r["tier"], r["since"]) for t, r in self._bar_lease.items()}, tier)
            ) is None:
                refuse(token, "CAP")
            else:
                if victim is not None:
                    taken.pop(self._bar_lease[victim]["symbol"], None)
                    self._evict_bar_lease(victim)
                if self.want([token], ttl, tier):
                    refuse(token, "WATCH_CAP")
                    continue
                held = self._bar_lease.get(token)
                if held is None:
                    self._bar_lease[token] = {"symbol": symbol, "tier": tier, "end": now + ttl, "since": now}
                    self._bar_symbol[token] = symbol
                    taken[symbol] = token
                    out["started"].append(token)
                else:
                    held["end"] = max(held["end"], now + ttl)
                    if RANK_OF.get(tier, 9) < RANK_OF.get(held["tier"], 9):
                        held["tier"] = tier
                    out["renewed"].append(token)
        if out["refused"]:
            self._emit_limited("bar_lease_refused", 60, refused=len(out["refused"]), cap=self.bar_lease_max,
                               reasons=sorted(set(out["refused"].values())))
        if out["started"]:   # spec 16: one line per change (a renewal changes nothing)
            _emit("bar_lease_started", started=len(out["started"]), leased=len(self._bar_lease), cap=self.bar_lease_max)
        return out

    def bar_leased(self, token: int) -> bool:
        return int(token) in self._bar_lease

    def bar_lease_view(self) -> dict:
        now = self._clock()
        rows = [{"token": t, "symbol": r["symbol"], "tier": r["tier"], "expires_in_s": round(r["end"] - now, 1),
                 "since": datetime.fromtimestamp(r["since"], UTC).isoformat()} for t, r in sorted(self._bar_lease.items())]
        return {"leases": rows, "count": len(rows), "cap": self.bar_lease_max, "enabled": self.bar_lease_enabled,
                "ttl_s": self.bar_lease_ttl, "max_ttl_s": self.bar_lease_max_ttl,
                "refused": dict(self.bar_lease_refused), "expired": self.bar_lease_expired,
                "evicted": dict(self.bar_lease_evicted),
                "cap_source": "leases.max_contracts, inside ws.watch_max; Kite allows 3000 instruments per WebSocket "
                              "connection (https://kite.trade/docs/connect/v3/websocket/, retrieved 2026-10-22)"}

    def _evict_bar_lease(self, token: int) -> None:
        """T-2526: a higher-tier bar lease takes this one's place in the cap. Its watch lease goes too unless a reader
        holds the token at a higher tier than the bar lease (that reader's lease is not this lease's to end)."""
        tier = self._bar_lease[token]["tier"]
        self.bar_lease_evicted[tier] = self.bar_lease_evicted.get(tier, 0) + 1
        watched = self._watch_tier.get(token)
        if watched is not None and RANK_OF.get(watched[0], 9) >= RANK_OF.get(tier, 9):
            self._watch_tier.pop(token, None)
            self._watch_lease.pop(token, None)
        self._end_bar_lease(token, "EVICTED_BY_TIER")

    def _end_bar_lease(self, token: int, reason: str) -> None:
        row = self._bar_lease.pop(token)
        symbol = self._bar_symbol.pop(token, row["symbol"])
        self.bar_lease_expired += 1
        _emit("bar_lease_ended", token=token, reason=reason, leased=len(self._bar_lease))
        if self.on_bar_lease_end is not None:
            self.on_bar_lease_end(token, symbol, reason)

    def _end_bar_leases(self, now: float) -> None:
        """A bar lease ends when its time runs out or its watch lease is gone (evicted by a higher tier)."""
        for token in list(self._bar_lease):
            row = self._bar_lease[token]
            reason = "EXPIRED" if row["end"] < now else "EVICTED" if token not in self._watch_lease else None
            if reason is not None:
                self._end_bar_lease(token, reason)

    def _apply_watch(self) -> None:
        now = self._clock()
        for t in [t for t, end in self._watch_lease.items() if end < now]:
            del self._watch_lease[t]
            self._watch_tier.pop(t, None)
        self._end_bar_leases(now)
        for t in [t for t, end in self._pinned_read.items() if end < now]:
            del self._pinned_read[t]   # T-1148: its latest packet stays (pinned tokens are always on the socket)
        want = set(self._watch_lease) - self._pinned
        add, drop = sorted(want - self._watch_on), sorted(self._watch_on - want - self._pinned)
        if add and hasattr(self.port, "subscribe"):
            self.port.subscribe(add)
        if drop and hasattr(self.port, "unsubscribe"):
            self.port.unsubscribe(drop)
        for t in drop:
            self.latest.pop(t, None)
        self._watch_on = want
        if add or drop:   # spec 16: a subscription change is one line (a lease renewal changes nothing)
            _emit("watch_subscription_changed", added=len(add), dropped=len(drop), watching=len(want),
                  cap=self.watch_max)
        self._check_pinned()
        self._warn_capacity()

    def _check_pinned(self) -> None:
        """T-1314: one WARN a minute while the connected port does not hold every pinned (universe) token."""
        held = getattr(self.port, "subscribed", None)
        if self._state != "connected" or not callable(held):
            return
        missing = self._pinned - set(held())
        if missing:
            now = self._clock()
            if now - self._last_emit.get("pinned_subscription_missing", -1e18) >= 60:
                self._last_emit["pinned_subscription_missing"] = now
                log.warning("pinned_subscription_missing", extra={
                    "log_event": "pinned_subscription_missing",
                    "log_fields": {"missing": len(missing), "tokens": sorted(missing)[:10]}})

    def watch_state(self) -> dict:
        connected = self._state == "connected"
        ref = self._last_tick_at
        return {"state": self._state, "connected": connected, "reason": self._reason,
                "last_tick_age_s": None if ref is None else round(self._clock() - ref, 3),
                "watched": len(self._watch_on), "cap": self.watch_max, "seq": self.watch_seq,
                # T-1148: the per-symbol liveness window readers apply to a quiet token (stream_quote.QUIET)
                "symbol_live_after_s": self._symbol_live_after}

    def symbol_live(self, symbol: str) -> bool:
        """T-1317: this symbol itself ticked within its liveness window (the socket ticking for other symbols proves
        nothing about one whose subscription was evicted or went silent). Review 23 Oct: the window is
        ws.symbol_live_after_s (minutes), not the 10 s socket stale limit: a minute with no trade is >10 s quiet, so the
        idle-minute completion in bars_read never applied."""
        tick = self._live_ticks.get(symbol)
        return tick is not None and self._clock() - tick.ts_recv.timestamp() <= self._symbol_live_after

    def watch_view(self, tokens) -> dict:
        now = self._clock()
        out = {}
        for t in tokens:
            row = self.latest.get(int(t))
            if row is not None:
                out[str(int(t))] = {**row, "age_s": round(now - row["recv_epoch"], 3)}
        # Review 23 Oct: which of these tokens the connected socket holds, so a reader can tell "no trade since" from
        # "subscription gone silent" (None: the port cannot say).
        held = getattr(self.port, "subscribed", None)
        subscribed = None
        if callable(held) and self._state == "connected":
            have = set(held())
            subscribed = sorted(int(t) for t in tokens if int(t) in have)
        return {"ws": self.watch_state(), "ticks": out, "subscribed": subscribed}

    async def wait_watch(self, after_seq: int, timeout: float) -> int:
        """Wait until a watched tick arrives after `after_seq` (or `timeout`); returns the current sequence."""
        if self.watch_seq > after_seq:
            return self.watch_seq
        if self._watch_event is None:
            self._watch_event = asyncio.Event()
        try:
            await asyncio.wait_for(self._watch_event.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        return self.watch_seq

    def _note_watch(self, d: dict, epoch: float) -> bool:
        """Keep the latest packet of a watched token. T-1148: a pinned (universe) token's latest packet is kept ALWAYS
        (it is always subscribed), so market-data's first quote read of NIFTY 50 or a universe stock is answered from the
        stream instead of Kite REST; only a read-leased token wakes the watch readers (returns True)."""
        tok = d.get("instrument_token")
        read = tok in self._watch_on or tok in self._pinned_read
        if not read and tok not in self._pinned:
            return False
        if tick_reject_reason(d) is not None:              # T-1149: a bad packet never updates the quote
            return read
        ts = _utc(d.get("exchange_timestamp")) or _utc(d.get("last_trade_time"))
        traded = _utc(d.get("last_trade_time"))   # T-976: the contract's own last trade (full mode), for the card
        self.latest[int(tok)] = {"ltp": _pos(d["last_price"]), "exchange_ts": ts.isoformat() if ts else None,
                                 "last_trade_ts": traded.isoformat() if traded else None,
                                 "recv_ts": datetime.fromtimestamp(epoch, UTC).isoformat(), "recv_epoch": epoch,
                                 **_book(d)}
        return read

    def _day_of(self, epoch: float) -> dict:
        """T-2124: this IST day's tick counts, started afresh by the first packet of a new day."""
        day = datetime.fromtimestamp(epoch, IST).date().isoformat()
        if self._day_ticks["session"] != day:
            self._day_ticks = {"session": day, "accepted": 0, "rejected": 0, "reasons": {}}
        return self._day_ticks

    def _reject(self, reason: str, epoch: float) -> None:
        self.bad_ticks += 1
        self.bad_tick_reasons[reason] = self.bad_tick_reasons.get(reason, 0) + 1
        today = self._day_of(epoch)
        today["rejected"] += 1
        today["reasons"][reason] = today["reasons"].get(reason, 0) + 1

    def ticks_today(self) -> dict:
        """T-2124: packets accepted / rejected (by reason) on the clock's IST day; zeros on a day without a packet yet,
        never the previous day's numbers."""
        day = datetime.fromtimestamp(self._clock(), IST).date().isoformat()
        cur = self._day_ticks
        if cur["session"] != day:
            return {"session": day, "accepted": 0, "rejected": 0, "reasons": {}}
        return {"session": day, "accepted": cur["accepted"], "rejected": cur["rejected"], "reasons": dict(cur["reasons"])}

    # -- drain: spool first, then sink, then ack ---------------------------------------------------
    def _accept(self, batches, note_watch: bool = True) -> Tuple[List[Tick], bool]:
        """Validate raw packets into Ticks (bad ones counted by reason). ``note_watch``: keep watched tokens' latest
        quote (loop only: the spill path in the ticker thread skips it). Returns (ticks, a watched token ticked)."""
        ticks: List[Tick] = []
        watched = False
        for epoch, raws in batches:
            recv = datetime.fromtimestamp(epoch, UTC)
            for d in raws:
                reason = tick_reject_reason(d)                   # T-1149: drop one bad packet, keep the batch
                if reason == "bad_token":
                    self._reject(reason, epoch)
                    continue
                if note_watch:
                    watched = self._note_watch(d, epoch) or watched
                tok = d.get("instrument_token")
                sym = self._token_symbol.get(tok) or self._bar_symbol.get(tok)
                if reason is not None:
                    self._reject(reason, epoch)
                    continue
                if sym is None:
                    if tok not in self._watch_on and tok not in self._pinned:   # T-1314: a core quote is known
                        self.unknown_tokens += 1
                    continue
                # T-4046: the newest packet of each segment (a token outside the universe is a leased contract: FO)
                self._segment_at[self._token_segment.get(tok, FO)] = epoch
                ticks.append(tick_from_kite(d, sym, recv))
                self._day_of(epoch)["accepted"] += 1
        return ticks, watched

    def _consume(self, fn: Callable[[Tick], None], t: Tick) -> None:
        """Architecture review 26 Oct #2: hand one spooled tick to the bar/strategy/scanner/research code. An exception
        there is that consumer's bug: counted, logged with its traceback at most once a minute, and the tick stays on
        disk. It used to propagate out of the drain, and ``run`` stopped the WebSocket (a gap every 5 min if it
        repeated at each 5m close)."""
        try:
            fn(t)
        except Exception as exc:
            self.consumer_errors += 1
            now = self._clock()
            if now - self._last_emit.get("tick_consumer_failed", -1e18) >= 60:
                self._last_emit["tick_consumer_failed"] = now
                log.error("tick_consumer_failed", exc_info=True, extra={"log_event": "tick_consumer_failed", "log_fields": {
                    "error": type(exc).__name__, "symbol": t.symbol, "count": self.consumer_errors}})

    def _take(self) -> Tuple[List[Tick], Optional[int]]:
        """Everything queued, validated and spooled (durable BEFORE anything else sees it): (ticks, spool seq)."""
        with self._spool_lock:                  # spool order = queue order, also against a concurrent spill
            batches = []
            with self._lock:
                while True:
                    try:
                        batches.append(self._q.get_nowait())
                    except queue.Empty:
                        break
                self._depth = 0
            if self.raw is not None and batches:
                self.raw.record(batches)                    # MVP-004: every packet raw, before any validation
            ticks, watched = self._accept(batches)
            # T-1606: a tick outside the day's tape window (weekend, holiday, night) is not market evidence: never
            # spooled. It still reaches the sink as before (display price, live-tick reads); bars keep their session rule.
            tape = [t for t in ticks if self._tape_open(t.ts_recv.timestamp())]
            self.off_tape_ticks += len(ticks) - len(tape)
            seq = None
            try:
                if tape:
                    seq = self.spool.append_many(tape)           # durable BEFORE anything else sees them
            except Exception as exc:                             # spec 16: logged once, then the run stops as before
                log.warning("tick_persist_failed", extra={"log_event": "tick_persist_failed",
                                                          "log_fields": {"error": type(exc).__name__, "ticks": len(tape)}})
                # T-2494: these packets left the queue and reached neither disk nor the bar path. They used to vanish
                # with no gap (the run restarts and the next drain carries on); now they are counted and their minutes
                # become a queue_overflow gap, so the REST refill repairs the bars like a spill that failed.
                self.dropped += len(tape)
                with self._lock:
                    for batch in batches:
                        self._note_dropped(*batch)
                raise
        if watched:
            self.watch_seq += 1
            ev, self._watch_event = self._watch_event, None
            if ev is not None:
                ev.set()
        if ticks:
            self.ticks_in += len(ticks)
        return ticks, seq

    def _feed(self, t: Tick, fn: Callable[[Tick], None]) -> None:
        """One spooled tick to the bar / strategy / scanner path (``fn``: the sink, or the hold's display-only path)."""
        self._seen.add(t.symbol)
        # Only validated, durably spooled live packets establish freshness.
        # Spool replay deliberately does not populate this map.
        previous = self._live_ticks.get(t.symbol)
        if previous is None or t.ts_recv >= previous.ts_recv:
            self._live_ticks[t.symbol] = t
        received = t.ts_recv.timestamp()
        self._last_tick_at = max(self._last_tick_at or received, received)
        self._consume(fn, t)

    def _settle(self, seq: Optional[int], held) -> None:
        """The ack of a drain, written only when no hold was in force at any point of it (``held``: the hold the drain
        fed through, None if none) nor is now: a held tick is replayed by ``recover`` from the checkpoint, so acking it
        here would skip it in the replay."""
        if seq is not None and held is None and self._held is None:
            self.spool.ack(seq)                                  # only now: processed
            self.acked_seq = seq
        self._attempt = 0                                        # data flows: reset the back-off (T-2669)

    async def _drain(self, sink: Callable[[Tick], None]) -> int:
        """The run loop's drain: spool first (``_take``), then each tick to the sink in order, then the ack.
        T-3864 (live 17 Nov 2026: market-data's tick reads and broker's chart reads of this service gave up after
        0.25-0.3 s at 5-minute closes, 09:20:02, 10:05:02, 10:15:02, 10:50:02, 11:05:04): the ticks of a bar close (each
        stock's first tick of the new minute) closed ~220 bars and ran their 5-minute evaluations in ONE synchronous
        step, and every read of this service (/ticks/latest, /bars) waited for all of it on the one event loop. Now,
        between two ticks, once a slice has run ``loop_slice.SLICE_S``, the loop answers the reads that came meanwhile.
        Capture is unchanged: the ticks are spooled first exactly as before, they reach the bar path one at a time in
        the same order (each tick's work stays whole), the next drain starts only after this one, and the ack still
        follows the last tick. What may change during a pause (review 17 Nov):
        * a hold that starts (start_session) takes the rest of the batch, exactly as if it had started before this drain,
          and the drain writes no ack (the replay feeds every tick after the checkpoint);
        * a hold the drain started under stays its path to the end (``recover`` ends it once it has replayed the spool's
          tip, which holds this whole batch: those ticks must not reach the bar path a second time);
        * a cancel (shutdown) feeds the rest of the batch at once, acks, and then ends the run: no tick is left fed but
          unacked, so a restart never replays one the bar path already had."""
        ticks, seq = self._take()
        if not ticks:
            return 0
        held = self._held                       # T-2067: held = spooled, kept from the bar path, replayed by recover
        pause = loop_slice.Slicer()
        began = time.perf_counter()
        unfed = self._unfed
        for t in ticks:                         # the batch's spooled ticks not fed yet, per symbol (wait_fed)
            unfed[t.symbol] = unfed.get(t.symbol, 0) + 1
        i = 0
        try:
            while i < len(ticks):
                if held is None and self._held is not None:
                    held = self._held
                self._feed_one(ticks[i], held or sink)
                i += 1
                if i < len(ticks):
                    await pause.maybe()
        except asyncio.CancelledError:
            if held is None and self._held is not None:
                held = self._held
            for t in ticks[i:]:
                self._feed_one(t, held or sink)
            self._settle(seq, held)
            raise
        finally:
            unfed.clear()
            for ev in self._fed_waiters.values():   # nothing of this batch is left unfed (or the run ends)
                ev.set()
            self._fed_waiters.clear()
            self._last_drain = (round(time.perf_counter() - began, 3), len(ticks))
        self._settle(seq, held)
        return len(ticks)

    def _feed_one(self, t: Tick, fn: Callable[[Tick], None]) -> None:
        self._feed(t, fn)
        left = self._unfed.get(t.symbol, 0) - 1
        if left > 0:
            self._unfed[t.symbol] = left
            return
        self._unfed.pop(t.symbol, None)
        ev = self._fed_waiters.pop(t.symbol, None)
        if ev is not None:
            ev.set()

    async def wait_fed(self, symbols, bound_s: float = loop_slice.READ_WAIT_S) -> bool:
        """T-3864 review 2: a read of ``symbols``' bars waits (at most ``bound_s``) until every tick already spooled for
        them in the drain in progress has reached the bar path. Mid-drain (a paused bar close) a stock whose first tick
        of the new minute is not fed yet still holds its last minute open, and its /bars answer would lack that minute's
        closed bar although the tick that closes it is already here (ideas' bar_source then saw the candle one close
        late). True: nothing of theirs is unfed now; False: the bound passed first (the read answers as it stands)."""
        names = [s for s in symbols if self._unfed.get(s)]
        if not names:
            return True
        events = [self._fed_waiters.setdefault(s, asyncio.Event()) for s in names]
        try:
            await asyncio.wait_for(asyncio.gather(*(ev.wait() for ev in events)), bound_s)
            return True
        except asyncio.TimeoutError:
            return False

    async def run(self, sink: Callable[[Tick], None]) -> None:
        self._stopping = False
        try:
            while not self._stopping:
                self._apply_states()
                self._drain_orders()
                self._flush_overflow()
                # Validate queued receipts before the silence watchdog evaluates age.
                await self._drain(sink)
                self._supervise()
                self._apply_watch()
                if self.raw is not None:                     # MVP-004: the extra capture connections and their writes
                    held = getattr(self.port, "subscribed", None)
                    self.raw.step(self._clock(), self._state, set(held()) if callable(held) else set(),
                                  self.reconnects, main_account=getattr(self.port, "account", None))
                if self._state == "connected":
                    self._down_since = None
                elif self._down_since is None:
                    self._down_since = self._clock()
                await self._sleep(self._poll)
        finally:
            self._stop_port()
            self.spool.sync()
            if self.raw is not None:
                self.raw.close()

    def stop(self) -> None:
        self._stopping = True

    def hold(self, on_held: Callable[[Tick], None]) -> None:
        """T-2067: keep drained ticks from the bar path (they are still spooled first) until ``recover`` catches up;
        each held tick goes to ``on_held`` instead (display-only work). No ack is written while held."""
        self._held = on_held

    @property
    def held(self) -> bool:
        return self._held is not None

    def checkpoint(self, day: date) -> int:
        """The spool's ack of ``day``: the newest seq whose tick reached the bar path (0: none)."""
        return read_ack(self.spool.root, day)

    async def recover(self, sink: Callable[[Tick], None], day: date, after_seq: int = 0,
                      batch: int = RECOVER_BATCH) -> int:
        """T-2067: feed ``day``'s spooled ticks after ``after_seq`` to ``sink`` in seq order, then release the hold.
        Reading and decoding run in a worker thread, ``batch`` ticks at a time; each batch is applied on the loop and
        the loop is yielded between batches, so the live drain keeps spooling (held) and HTTP keeps answering. The
        cursor follows the spool while live ticks are appended; once it has reached the spool's tip the hold ends in the
        same loop step, so the next drained tick follows the last replayed one with no gap and no duplicate. Returns the
        ticks replayed. It used to replay the whole day synchronously on the loop (26 Oct: 3.95 M ticks, 27 s blocked)."""
        cursor = SpoolCursor(self.spool.root, day, after_seq)
        n = 0
        try:
            while True:
                chunk = await asyncio.to_thread(cursor.read, batch)
                for _seq, t in chunk:
                    self._consume(sink, t)
                    self._seen.add(t.symbol)
                n += len(chunk)
                if chunk:
                    self.spool.ack(chunk[-1][0], day)
                    self.acked_seq = chunk[-1][0]
                if len(chunk) < batch and cursor.last >= self.spool.tip(day):
                    return n                                     # caught up: the hold ends below, in this loop step
                # the next read (to_thread) suspends this task: the drain and HTTP run between batches
        finally:
            self._held = None

    def clear_gap(self, symbols: Sequence[str]) -> None:
        """Called by the lead's back-fill code once REST minutes are merged."""
        self._gaps.clear(symbols)
        for sym in symbols:
            self._overflow_refill.pop(sym, None)   # spec 16: the refill caller logs one gap_refilled line per refill

    def stats(self) -> dict:
        now = self._clock()
        age = None if self._last_tick_at is None else round(now - self._last_tick_at, 3)
        instruments = {}
        for symbol in self._token_symbol.values():
            if symbol in self.universe.stream_stocks or symbol in self.universe.stream_indices:
                continue   # T-3050 / T-3709: counted in ``capacity``; a bars-only series never degrades health
            tick = self._live_ticks.get(symbol)
            received = None if tick is None else tick.ts_recv
            exchange = None if tick is None else tick.ts_exchange
            receive_age = None if received is None else round(now - received.timestamp(), 3)
            exchange_age = None if exchange is None else round(now - exchange.timestamp(), 3)
            stale = (receive_age is not None and receive_age > self._stale_after
                     or exchange_age is not None and exchange_age > self._stale_after)
            instruments[symbol] = {
                "state": "MISSING" if tick is None else "STALE" if stale else "LIVE",
                "last_receive_at": received.isoformat() if received else None,
                "last_exchange_at": exchange.isoformat() if exchange else None,
                "receive_age_s": receive_age, "exchange_age_s": exchange_age,
                "source": "WEBSOCKET" if tick else None,
            }
        return {"ws": {"state": self._state, "connections": 1 if self._port_started else 0,
                       "reconnects_today": self.reconnects,
                       # T-3856: the Kite account whose key the engine's own connection runs on (an id, never a key)
                       "account": getattr(self.port, "account", None) if self._port_started else None},
                "reason": self._reason, "last_tick_age_s": age,
                # T-4046: each segment's own newest update (None: none yet), so F&O is judged by F&O packets
                "segments": {seg: {"last_update_age_s": (None if self._segment_at.get(seg) is None
                                                         else round(max(0.0, now - self._segment_at[seg]), 3)),
                                   "instruments": (sum(1 for s in self._token_segment.values() if s == seg)
                                                   + (len(self._bar_symbol) if seg == FO else 0))}
                             for seg in STREAM_SEGMENTS},
                # T-4075 (4) / T-3864: the receive side and this process's own pauses (never read as a silent feed)
                "receive": {**self._receive_view(now), "stalls": self.stalls, "last_stall": self.last_stall},
                "symbols": {"subscribed": len(self.universe.tokens),
                            "ticking": sum(instruments[s]["state"] == "LIVE" for s in self.universe.tokens),
                            "seen": len(self._seen),
                            "gap_open": len(self._gaps.open_symbols),
                            "gap_sample": sorted(self._gaps.open_symbols)[:GAP_SAMPLE]},   # T-2669: /health names them
                "instruments": instruments,
                "queue": {"depth": self._depth, "dropped": self.dropped, "spilled": self.spilled,
                          "overflow_gaps": self.overflow_gaps},
                "gaps": len(self.gaps), "unknown_tokens": self.unknown_tokens, "bad_ticks": self.bad_ticks,
                "consumer_errors": self.consumer_errors,
                # review 26 Oct #3: is capture running? ticker connected, for how long not, and the spooled ticks the
                # bar path has not taken yet (held during warm-up / restart replay)
                "capture": {"connected": self._state == "connected",
                            "down_s": None if self._down_since is None else round(max(0.0, now - self._down_since), 1),
                            "held": self.held, "spool_seq": self.spool.last_seq, "acked_seq": self.acked_seq,
                            "spool_lag_ticks": max(0, self.spool.last_seq - self.acked_seq)},
            "bad_tick_reasons": dict(self.bad_tick_reasons), "ticks_today": self.ticks_today(),
            "ticks_latest_day": ({**self._day_ticks, "reasons": dict(self._day_ticks["reasons"])}   # off-market: last good
                                 if self._day_ticks["session"] else None),
                "off_tape_ticks": self.off_tape_ticks, "ticks_in": self.ticks_in,
                "watch": {"subscribed": len(self._watch_on), "cap": self.watch_max, "refused": self.watch_refused},
                # T-1314: everything pinned at connect (universe, index FUTs, the quote-only core), outside the cap
                "pinned": {"subscribed": len(self._pinned), "core": sorted(self.universe.core)},
                "bar_leases": {"leased": len(self._bar_lease), "cap": self.bar_lease_max, "enabled": self.bar_lease_enabled,
                               "refused": dict(self.bar_lease_refused), "expired": self.bar_lease_expired,
                               "evicted": dict(self.bar_lease_evicted)},
                "order_updates": {"seq": self.order_seq, "received": self.order_updates_in,
                                  "kept": len(self.order_updates_kept)},
                "subscriptions": tier_report(len(self.universe.tokens), self._watch_tier, KITE_INSTRUMENTS_PER_CONNECTION,
                                             self.tier_refused, self.tier_evicted, connections=1 if self._port_started else 0,
                                             stream_stocks=len(self.universe.stream_stocks)),
                "capacity": self._capacity(),
                # MVP-008: the raw capture plane's health and the subscribed-vs-intended coverage (None: not built)
                "raw_capture": self._raw_stats(now)}

    def _raw_stats(self, now: float) -> Optional[dict]:
        """MVP-008: the raw capture block; a bug in it never fails /health (it says so instead)."""
        if self.raw is None:
            return None
        try:
            return self.raw.stats(now)
        except Exception as exc:
            self._emit_limited("raw_capture_stats_failed", 60, error=type(exc).__name__)
            return {"level": "check", "word": "Unknown", "text": f"raw capture health could not be read ({type(exc).__name__})"}

    def _capacity(self) -> dict:
        """T-3050: the instruments on the one socket against Kite's limit (``tiers.instrument_capacity``)."""
        extra = len(self.universe.stream_stocks)
        return {**instrument_capacity(
            core=len(self._pinned) - extra, stream_stocks=extra, stream_wanted=max(extra, self.universe.stream_wanted),
            watching=len(self._watch_on), limit=KITE_INSTRUMENTS_PER_CONNECTION,
            ceiling=int(getattr(self.cfg.ws, "instrument_ceiling", KITE_INSTRUMENTS_PER_CONNECTION)),
            warn_pct=float(getattr(self.cfg.ws, "instrument_warn_pct", 100.0))),
            "stream_list": self.universe.stream_list}

    def _warn_capacity(self) -> None:
        """T-3050: one WARN a minute while the socket is near Kite's limit, before anything is refused."""
        cap = self._capacity()
        if cap["level"] == "warn" and self._clock() - self._last_emit.get("instrument_capacity_warn", -1e18) >= 60:
            self._last_emit["instrument_capacity_warn"] = self._clock()
            log.warning("instrument_capacity_warn", extra={"log_event": "instrument_capacity_warn", "log_fields": cap})

    @property
    def gap_open_symbols(self) -> Set[str]:
        return set(self._gaps.open_symbols)
