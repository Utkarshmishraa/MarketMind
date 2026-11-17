"""Stage 3 (T-1552 / T-1553): decisions lease the option contracts of active ideas and open positions into the stream.

docs/architecture/market-data-owner.md section 2. Every fast pass renews ``POST {SIGNAL_ENGINE_URL}/leases`` with
the contracts it will read next (the engine's lease lasts ``leases.ttl_s``, 5 minutes, after the last renewal):

* tier D (never evicted by C): contracts of open positions (idea position links ENTERED) and of option ideas whose
  position is open (picks_rows.OPEN_STATUSES: TRIGGERED / ACTIVE / T1 / T2 / T3; T-1148: T1..T3 and TRIGGERED were missing,
  so a card past its first target lost its stream quote);
* tier C: today's option ideas still waiting for their entry (the service's ENTRY_PENDING_STATUSES; T-1148: WATCH_ONLY
  was missing). These are the Desk's cards and what its quick view opens, so every contract a reader quotes is held.
  T-2981: also open paper trial ideas (paper_trials.is_trial), so their quotes are recorded and a position still wins.

T-2430: with ``ideas.option_bars_lease_picks`` on (default off) and ``ideas.option_bars_source`` measure or stream, the
fast pass also leases (tier P, ``PICK_LEASE_TTL_S``) the contracts it is about to read for its hot symbols (the staged
picks: one option-series read per pick per minute, 30 Oct 4,966 rate-limited history requests), right before reading
them (``lease_picks``), so their bars come from the stream and the live measure compares them. At most
``ideas.option_bars_pick_lease_max`` picks are held at once (no code default: unset or invalid = no pick lease), so
picks never take most of the engine's lease cap (leases.max_contracts). T-2526: picks are their own lowest tier P, so
when that cap is full the engine evicts the oldest pick for an idea's C or a position's D lease instead of refusing it.

T-3195 (owner 7 Nov): the collector reads its stream-only stocks at start (evening_stream_list), so a stock the morning's
settled scan adds has no tick tape or stream bars that day. Every fast pass leases those few stocks too (tier C,
``lease_stocks``, at most ``STOCK_LEASE_MAX``), which puts them on the socket with no collector restart. A stock the
collector already carries answers UNIVERSE and is not asked for again that day. Its reader asks the engine with
``leased=true`` (``EngineBars.leased_stocks``).

The engine then subscribes them on its one Kite WebSocket, records their tick tape (so a replay can prove stage 3)
and builds their 1-minute bars. Reading those bars is a separate switch (``ideas.option_bars_source``, default
kite_history): leasing changes no idea, no entry and no exit. Lease failures are logged at most once a minute and never
fail a pass. Off with ``ideas.option_bars_lease: false``. No Kite call here, no order API.
"""
from __future__ import annotations

import logging
import os
import re

from ideas import clock as clk
from shared import collector_state
from ideas.ideas import paper_trials
from ideas.ideas.picks_rows import OPEN_STATUSES
from shared.observability.service_token import service_headers   # T-2502: the engine's POST /leases needs the token

_log = logging.getLogger(__name__)

ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
TIMEOUT_S = 1.5
LEASE_TTL_S = 300.0                 # the engine's default (config/signal_engine.yaml leases.ttl_s)
# T-2430: a fast-pass pick is renewed by every pass that picks it (one a minute); two missed passes end it, so a strike
# the pass moved away from frees its room (leases.max_contracts) sooner than an idea's. UNCALIBRATED, a load control.
PICK_LEASE_TTL_S = 150.0
PICK_RENEW_S = 45.0                 # a pick renewed this recently is not posted again within the pass (chunks repeat)
MAX_PER_CALL = 200                  # the engine's per-request limit
# T-3195: stocks new on the morning scan held on leases at once, out of the engine's leases.max_contracts (400). The evening
# list holds what the scan held the night before, so this is the day's changes, a few names. UNCALIBRATED, a load control.
STOCK_LEASE_MAX = 100
STOCK_SETTLED = ("UNIVERSE", "BAD_SYMBOL")   # the engine's refusals a retry cannot change today (UNIVERSE: already streamed)
OPTION_EXCHANGES = ("NFO", "BFO")
WAITING = ("PENDING", "APPROACHING", "WATCH")
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,39}$")


def _contract(item: dict) -> tuple[int, str] | None:
    contract = item.get("contract") if isinstance(item.get("contract"), dict) else {}
    token, symbol = contract.get("instrument_token"), str(contract.get("tradingsymbol") or "").upper()
    exchange = contract.get("exchange")
    if isinstance(token, bool) or not isinstance(token, int) or token <= 0 or not _SYMBOL.match(symbol):
        return None
    if exchange is not None and exchange not in OPTION_EXCHANGES:
        return None
    return token, symbol


def lease_targets(active_ideas: list[dict], today_ideas: list[dict], entered_links: list[dict],
                  waiting_statuses=WAITING, desk_cards: list[dict] | None = None) -> dict[str, dict[int, str]]:
    """{"D": {token: tradingsymbol}, "C": {...}}: what the next passes read. A token in D is never also in C.
    T-1314 / T-2112 (live 29 Oct): ``desk_cards`` = today's Desk queue rows (inbox PENDING_APPROVAL / HELD_BACKTEST,
    newest first): an option card the Desk shows is leased in C too, even when its idea is no longer waiting or open
    (a held card of a closed or withdrawn idea), so its display quote comes from the stream. A card that leaves the
    Desk is no longer renewed, so its lease ends after the engine's TTL (leases.ttl_s)."""
    held: dict[int, str] = {}
    waiting: dict[int, str] = {}
    for link in entered_links:
        token, symbol = link.get("instrument_token"), str(link.get("tradingsymbol") or "").upper()
        if (link.get("state") == "ENTERED" and isinstance(token, int) and not isinstance(token, bool) and token > 0
                and _SYMBOL.match(symbol) and (link.get("exchange") or "NFO") in OPTION_EXCHANGES):
            held[token] = symbol
    trials: dict[int, str] = {}
    for item in [*active_ideas, *today_ideas]:
        if item.get("kind") == "OPTION" and item.get("status") in OPEN_STATUSES and (c := _contract(item)):
            (trials if paper_trials.is_trial(item.get("family")) else held)[c[0]] = c[1]
    for item in today_ideas:
        if item.get("kind") == "OPTION" and item.get("status") in waiting_statuses and (c := _contract(item)) and c[0] not in held:
            waiting[c[0]] = c[1]
    # T-2981: an open paper trial is leased in C, never D: it records its quotes, and a position's D lease can evict it
    waiting.update({token: symbol for token, symbol in trials.items() if token not in held})
    for card in desk_cards or []:
        pay = card.get("payload") if isinstance(card.get("payload"), dict) else {}
        option = card.get("category") == "OPTION_IDEA" or pay.get("kind") == "OPTION"
        if option and (c := _contract(pay)) and c[0] not in held and c[0] not in waiting:
            waiting[c[0]] = c[1]
    return {"D": held, "C": waiting}


def scan_stock_targets(watchlist, tokens: dict[str, int], on_stream: set[str]) -> dict[int, str]:
    """T-3195: {token: symbol} of the scan's stocks, best first, that the collector did not take at start: not an F&O stock
    or a stream-only stock of today's list (``on_stream``) and with a token in the catalogue."""
    out: dict[int, str] = {}
    for name in watchlist or []:
        symbol, token = str(name).upper(), tokens.get(name)
        if (symbol not in on_stream and isinstance(token, int) and not isinstance(token, bool) and token > 0
                and _SYMBOL.match(symbol)):
            out[token] = symbol
    return out


def _on(value) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "yes", "on")


def enabled(params: dict | None) -> bool:
    return _on((params or {}).get("option_bars_lease", True))


def pick_lease_max(params: dict | None) -> int:
    """T-2430: how many fast-pass picks may hold a lease at once. 0 (no pick lease) unless
    ``ideas.option_bars_lease_picks`` is on and ``ideas.option_bars_pick_lease_max`` is a whole number >= 0 (no code
    default: a missing or invalid value fails closed)."""
    params = params or {}
    value = params.get("option_bars_pick_lease_max")
    if not _on(params.get("option_bars_lease_picks", False)) or isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, value)


class StreamLeases:
    """Renews the engine's bar leases. Holds only counters and the log throttle; the HTTP client is the caller's."""

    def __init__(self, base: str | None = None, clock=clk.monotonic, rest=None) -> None:
        self._base, self._clock = base, clock
        # T-3475: while the collector rests for the night (shared.collector_state) no lease is posted and nothing is
        # logged; what was held stays as it was (the engine's leases end with the collector anyway)
        self.resting = rest or (lambda: collector_state.resting(clk.now(), reader="ideas.stream_leases"))
        self._logged_at = -1e18
        self.counters = {"renewals": 0, "leased": 0, "refused": 0, "failed": 0, "last_tokens": 0,
                         "pick_leased": 0, "pick_refused": 0, "pick_over_max": 0, "pick_displaced": 0,
                         "stock_leased": 0, "stock_refused": 0, "stock_on_stream": 0, "stock_over_max": 0,
                         "read_leased": 0, "read_refused": 0, "read_over_max": 0, "resting_skipped": 0}
        self.last_refused: dict[str, str] = {}
        self._picked: dict[int, float] = {}          # T-2430: pick token -> when its lease was last posted
        self._last_pick: dict[int, float] = {}       # T-2892: pick token -> when a pass last picked it
        self._pick_symbol: dict[int, str] = {}       # T-2892: a held pick's symbol (renewed while not picked)
        self._stock_day = None                       # T-3195: the session the two sets below are about
        self._stock_settled: set[int] = set()        # the engine will not lease these today (already on the stream)
        self.stock_tokens: set[int] = set()          # held after the last answer: read with leased=true
        self._held: set[int] = set()                 # T-2892: the D / C contracts the last renewal held
        self._read: dict[int, float] = {}            # T-2892: read-leased token -> when its lease was last posted

    def base(self) -> str:
        if self._base:
            return self._base.rstrip("/")
        from ideas.loopback_url import require_loopback
        return require_loopback(os.getenv(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

    def _skip(self, client) -> bool:
        """No client, or the collector rests for the night (counted, never logged as a failure)."""
        if client is None:
            return True
        if self.resting():
            self.counters["resting_skipped"] += 1
            return True
        return False

    def _warn(self, text: str, *args) -> None:
        now = self._clock()
        if now - self._logged_at >= 60:
            self._logged_at = now
            _log.warning(text, *args)

    async def _post(self, client, tier: str, contracts: dict[int, str], ttl_s: float, out: dict) -> None:
        """POST ``contracts`` as ``tier`` leases (MAX_PER_CALL a request) into ``out``. Never raises."""
        rows = [{"token": t, "symbol": s} for t, s in sorted(contracts.items())]
        for i in range(0, len(rows), MAX_PER_CALL):
            try:
                response = await client.post(f"{self.base()}/leases", timeout=TIMEOUT_S, headers=service_headers(),
                                             json={"contracts": rows[i:i + MAX_PER_CALL], "tier": tier, "ttl_s": ttl_s})
                body = response.json() if getattr(response, "status_code", 0) == 200 else None
            except Exception as exc:   # noqa: BLE001 - leasing is an optimisation; a pass never fails on it
                body, error = None, type(exc).__name__
            else:
                error = f"HTTP {getattr(response, 'status_code', 0)}"
            if not isinstance(body, dict):
                out["failed"] += 1
                self._warn("stream_lease_failed tier=%s error=%s", tier, error)
                continue
            out["leased"] += len(body.get("started") or []) + len(body.get("renewed") or [])
            out["refused"].update({str(k): str(v) for k, v in (body.get("refused") or {}).items()})

    async def renew(self, client, targets: dict[str, dict[int, str]], ttl_s: float = LEASE_TTL_S) -> dict:
        """One POST per tier (D first, so it is never refused for room a C lease took). Never raises."""
        out = {"leased": 0, "refused": {}, "failed": 0}
        if self._skip(client):
            return out
        for tier in ("D", "C"):
            await self._post(client, tier, targets.get(tier) or {}, ttl_s, out)
        self.counters["renewals"] += 1
        self.counters["leased"] = out["leased"]
        self.counters["refused"] = len(out["refused"])
        self.counters["failed"] += out["failed"]
        self.counters["last_tokens"] = sum(len(v) for v in targets.values())
        self.last_refused = dict(list(out["refused"].items())[:20])
        self._held = {t for tier in ("D", "C") for t in (targets.get(tier) or {}) if str(t) not in out["refused"]}
        if out["refused"]:
            self._warn("stream_lease_refused count=%d reasons=%s", len(out["refused"]),
                       ",".join(sorted(set(out["refused"].values()))))
        return out

    async def lease_stocks(self, client, stocks: dict[int, str], day) -> dict:
        """T-3195: lease or renew the morning scan's new stocks (tier C), best first, at most STOCK_LEASE_MAX. A refusal for
        room (CAP, WATCH_CAP) is asked again next pass, and until then its bars keep coming from history. Never raises."""
        out = {"leased": 0, "refused": {}, "failed": 0}
        if day != self._stock_day:
            self._stock_day, self._stock_settled, self.stock_tokens = day, set(), set()
        due = {t: s for t, s in stocks.items() if t not in self._stock_settled}
        self.counters["stock_over_max"] = max(0, len(due) - STOCK_LEASE_MAX)
        due = dict(list(due.items())[:STOCK_LEASE_MAX])
        if not due or self._skip(client):
            self.stock_tokens = set()
            return out
        await self._post(client, "C", due, LEASE_TTL_S, out)
        if out["failed"]:
            return out               # no answer: what was held stays what it was until a lease runs out
        refused = {int(t): why for t, why in out["refused"].items()}
        settled = {t for t, why in refused.items() if why in STOCK_SETTLED}
        self._stock_settled |= settled
        self.stock_tokens = set(due) - set(refused)
        self.counters["stock_leased"] = len(self.stock_tokens)
        self.counters["stock_on_stream"] = len(self._stock_settled)
        self.counters["stock_refused"] = len(refused) - len(settled)
        if len(refused) > len(settled):
            self._warn("stream_stock_lease_refused count=%d reasons=%s", len(refused) - len(settled),
                       ",".join(sorted({why for why in refused.values() if why not in STOCK_SETTLED})))
        return out

    async def lease_picks(self, client, picks: dict[int, str], max_leases: int) -> dict:
        """T-2430: lease the fast pass's picked contracts (tier P, PICK_LEASE_TTL_S) before the pass reads their bars;
        a pick posted within PICK_RENEW_S is skipped. At most ``max_leases`` picks are held at once.
        T-2892 (live 5 Nov: ~520 option history reads 09:30-10:30 in stream mode): a pick was held only while passes
        kept picking it, so a strike a pass skipped for two passes (a spot near a strike edge, a symbol dropping out of
        the staged list for a moment) lost its lease after PICK_LEASE_TTL_S, the engine dropped its series, and the next
        pick started from nothing: no tick yet, no back-fill, so its first read and the read after it went to Kite
        history again. Now the ``max_leases`` most recently picked contracts stay leased (renewed whether picked this
        pass or not) and a new pick takes the room of the least recently picked one (``pick_displaced``) instead of
        being refused while the room is held (the old ``pick_over_max``, now only for more new picks in one call than
        the max). The held set never exceeds the max, so the engine's lease room is unchanged; no Kite call here.
        Never raises; a pick not leased, or refused (CAP, WATCH_CAP), only means its bars keep coming from history
        (labelled history_fallback in stream mode)."""
        out = {"leased": 0, "refused": {}, "failed": 0}
        now = self._clock()
        self._picked = {t: at for t, at in self._picked.items() if now - at < PICK_LEASE_TTL_S}
        self._last_pick = {t: at for t, at in self._last_pick.items() if t in self._picked}
        limit = max(0, int(max_leases))
        fresh = sorted(picks.items())
        if len(fresh) > limit:                          # more new picks than the max in one call: the rest not sent
            self.counters["pick_over_max"] += len(fresh) - limit
            fresh = fresh[:limit]
        for token, symbol in fresh:
            self._last_pick[token], self._pick_symbol[token] = now, symbol
        held = sorted(set(self._picked) | {t for t, _ in fresh}, key=lambda t: (-self._last_pick.get(t, 0.0), t))
        for token in held[limit:]:                       # the least recently picked give their room to new picks
            self._picked.pop(token, None)
            self._last_pick.pop(token, None)
            self._pick_symbol.pop(token, None)
            self.counters["pick_displaced"] += 1
        due = {t: self._pick_symbol[t] for t in held[:limit]
               if t in self._pick_symbol and (t not in self._picked or now - self._picked[t] >= PICK_RENEW_S)}
        if not due or self._skip(client):
            return out
        await self._post(client, "P", due, PICK_LEASE_TTL_S, out)   # T-2526: below C and D
        if not out["failed"]:
            self._picked.update(dict.fromkeys(due, now))
        self.counters["pick_leased"] += out["leased"]
        self.counters["pick_refused"] += len(out["refused"])
        if out["refused"]:
            self._warn("stream_pick_lease_refused count=%d reasons=%s", len(out["refused"]),
                       ",".join(sorted(set(out["refused"].values()))))
        return out

    async def lease_read(self, client, token: int, symbol: str, max_leases: int) -> bool:
        """T-2892 (live 12 Nov: 88 of 90 option history reads in session were contracts no lease held): lease (tier P, the
        lowest, so a position's D or an idea's C lease evicts it; LEASE_TTL_S) an option contract a reader outside the
        pass's targets is about to read (the signal router's premium, the option lane's open-alert cap, an idea's bar view,
        the watch chart) when no D / C renewal or pick holds it, so its next reads come from the stream instead of Kite
        history. Renewed by its reads at most every PICK_RENEW_S; at most ``max_leases`` (the pick max,
        ideas.option_bars_pick_lease_max) held at once. True when the engine accepted it just now (the reader asks the
        engine again at once). Never raises; a contract not leased keeps reading history (labelled history_fallback)."""
        now = self._clock()
        self._read = {t: at for t, at in self._read.items() if now - at < LEASE_TTL_S}
        symbol = str(symbol or "").upper()
        if token in self._held or token in self._picked or not _SYMBOL.match(symbol) or self._skip(client):
            return False
        at = self._read.get(token)
        if at is not None and now - at < PICK_RENEW_S:
            return False
        if at is None and len(self._read) >= max(0, int(max_leases)):
            self.counters["read_over_max"] += 1
            return False
        self._read[token] = now                  # held before the POST: concurrent reads of it do not post again
        out = {"leased": 0, "refused": {}, "failed": 0}
        await self._post(client, "P", {token: symbol}, LEASE_TTL_S, out)
        if out["failed"]:
            self._read.pop(token, None)
            return False
        if out["refused"]:
            self.counters["read_refused"] += 1
            self._warn("stream_read_lease_refused reasons=%s", ",".join(sorted(set(out["refused"].values()))))
            return False
        self.counters["read_leased"] += 1
        return True
