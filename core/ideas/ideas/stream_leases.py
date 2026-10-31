"""Stage 3 (T-1552 / T-1553): decisions lease the option contracts of active ideas and open positions into the stream.

docs/architecture/market-data-owner.md section 2. Every fast pass renews ``POST {SIGNAL_ENGINE_URL}/leases`` with
the contracts it will read next (the engine's lease lasts ``leases.ttl_s``, 5 minutes, after the last renewal):

* tier D (never evicted by C): contracts of open positions (idea position links ENTERED) and of option ideas whose
  position is open (picks.OPEN_STATUSES: TRIGGERED / ACTIVE / T1 / T2 / T3; T-1148: T1..T3 and TRIGGERED were missing,
  so a card past its first target lost its stream quote);
* tier C: today's option ideas still waiting for their entry (the service's ENTRY_PENDING_STATUSES; T-1148: WATCH_ONLY
  was missing). These are the Desk's cards and what its quick view opens, so every contract a reader quotes is held.

T-2430: with ``ideas.option_bars_lease_picks`` on (default off) and ``ideas.option_bars_source`` measure or stream, the
fast pass also leases (tier P, ``PICK_LEASE_TTL_S``) the contracts it is about to read for its hot symbols (the staged
picks: one option-series read per pick per minute, 30 Oct 4,966 rate-limited history requests), right before reading
them (``lease_picks``), so their bars come from the stream and the live measure compares them. At most
``ideas.option_bars_pick_lease_max`` picks are held at once (no code default: unset or invalid = no pick lease), so
picks never take most of the engine's lease cap (leases.max_contracts). T-2526: picks are their own lowest tier P, so
when that cap is full the engine evicts the oldest pick for an idea's C or a position's D lease instead of refusing it.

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
from ideas.ideas.picks import OPEN_STATUSES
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
    for item in [*active_ideas, *today_ideas]:
        if item.get("kind") == "OPTION" and item.get("status") in OPEN_STATUSES and (c := _contract(item)):
            held[c[0]] = c[1]
    for item in today_ideas:
        if item.get("kind") == "OPTION" and item.get("status") in waiting_statuses and (c := _contract(item)) and c[0] not in held:
            waiting[c[0]] = c[1]
    for card in desk_cards or []:
        pay = card.get("payload") if isinstance(card.get("payload"), dict) else {}
        option = card.get("category") == "OPTION_IDEA" or pay.get("kind") == "OPTION"
        if option and (c := _contract(pay)) and c[0] not in held and c[0] not in waiting:
            waiting[c[0]] = c[1]
    return {"D": held, "C": waiting}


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

    def __init__(self, base: str | None = None, clock=clk.monotonic) -> None:
        self._base, self._clock = base, clock
        self._logged_at = -1e18
        self.counters = {"renewals": 0, "leased": 0, "refused": 0, "failed": 0, "last_tokens": 0,
                         "pick_leased": 0, "pick_refused": 0, "pick_over_max": 0}
        self.last_refused: dict[str, str] = {}
        self._picked: dict[int, float] = {}          # T-2430: pick token -> when its lease was last posted

    def base(self) -> str:
        if self._base:
            return self._base.rstrip("/")
        from ideas.loopback_url import require_loopback
        return require_loopback(os.getenv(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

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
        if client is None:
            return out
        for tier in ("D", "C"):
            await self._post(client, tier, targets.get(tier) or {}, ttl_s, out)
        self.counters["renewals"] += 1
        self.counters["leased"] = out["leased"]
        self.counters["refused"] = len(out["refused"])
        self.counters["failed"] += out["failed"]
        self.counters["last_tokens"] = sum(len(v) for v in targets.values())
        self.last_refused = dict(list(out["refused"].items())[:20])
        if out["refused"]:
            self._warn("stream_lease_refused count=%d reasons=%s", len(out["refused"]),
                       ",".join(sorted(set(out["refused"].values()))))
        return out

    async def lease_picks(self, client, picks: dict[int, str], max_leases: int) -> dict:
        """T-2430: lease the fast pass's picked contracts (tier P, PICK_LEASE_TTL_S) before the pass reads their bars;
        a pick posted within PICK_RENEW_S is skipped. At most ``max_leases`` picks are held at once (a pick counts until
        its lease can have run out): a held pick is renewed, a new one only while there is room; the rest are not sent
        (``pick_over_max``). Never raises; a pick not leased, or refused (CAP, WATCH_CAP), only means its bars keep
        coming from history (labelled history_fallback in stream mode)."""
        out = {"leased": 0, "refused": {}, "failed": 0}
        now = self._clock()
        self._picked = {t: at for t, at in self._picked.items() if now - at < PICK_LEASE_TTL_S}
        room = max(0, int(max_leases) - len(self._picked))
        due: dict[int, str] = {}
        for token, symbol in sorted(picks.items()):
            if token in self._picked:
                if now - self._picked[token] >= PICK_RENEW_S:
                    due[token] = symbol
            elif room > 0:
                due[token], room = symbol, room - 1
            else:
                self.counters["pick_over_max"] += 1
        if client is None or not due:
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
