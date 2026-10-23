"""THE freshness rule of a price read from the signal engine's Kite WebSocket (T-1148, owner 24 Oct 2026).

Owner, 24 Oct 2026: "lets get data from stream as that's more reliable and fast". Market-data's quote routes and the
decisions readers both read the engine's ``GET /ticks/latest`` view; this module is the one rule both apply to one
token of that view, so the two services can never disagree on what the stream vouches for:

* ``LIVE``: the engine received a packet for the token within ``max_age_s`` (10 s, the existing
  ENGINE_TICK_MAX_AGE / IDEAS_WS_QUOTE_MAX_AGE_SECONDS default). Each caller still checks the fields it needs (an
  option book needs both sides of the book).
* ``QUIET``: no packet for longer than that, but the stream can vouch for "nothing changed since": the socket is
  connected, the engine says the socket holds the token, the last packet is from today's IST date and within the
  engine's own per-symbol liveness window (``ws.symbol_live_after_s``, 180 s; review 23 Oct). Kite's full mode sends a
  packet whenever the trade, book or OI changes (https://kite.trade/docs/connect/v3/websocket/, retrieved
  2026-10-22), so no packet = no trade and no book change. The price is the contract's last price, labelled
  "last trade HH:MM" (the T-1327 rule of the Tracker: the stream's last trade is the price while connected), never
  stale-paused and never re-fetched from REST for DISPLAY. It is never an approval input: approving still needs a
  LIVE book or a fresh REST read (fail closed), which every caller enforces by reading only LIVE for its gate.
* ``None`` (with the reason): not on the stream; the caller asks Kite REST (in the background).

Pure; no I/O, no Kite call, no order API.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

LIVE, QUIET = "LIVE", "QUIET"
LIVE_MAX_AGE_S = 10.0          # existing technical bound (insight_data ENGINE_TICK_MAX_AGE, ws_quotes default)
QUIET_WINDOW_DEFAULT_S = 180.0  # config/signal_engine.yaml ws.symbol_live_after_s when the engine does not send it
IST = timezone(timedelta(hours=5, minutes=30))


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None


def _stamp(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except (TypeError, ValueError):
        return None
    if at is None:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=IST)   # Kite's naive stamps are IST


def state(view: dict | None, token: int, now: datetime, max_age_s: float = LIVE_MAX_AGE_S) -> tuple[str | None, str | None]:
    """(LIVE | QUIET | None, why not on the stream) for ``token`` in one engine ``/ticks/latest`` body."""
    view = view if isinstance(view, dict) else {}
    ticks = view.get("ticks") if isinstance(view.get("ticks"), dict) else {}
    row = ticks.get(str(int(token)))
    if not isinstance(row, dict) or _num(row.get("ltp")) is None or _num(row.get("ltp")) <= 0:
        return None, "no stream packet for this instrument yet"
    age = _num(row.get("age_s"))
    if age is None:
        return None, "the stream packet has no receive age"
    if age <= max_age_s:
        return LIVE, None
    ws = view.get("ws") if isinstance(view.get("ws"), dict) else {}
    if not ws.get("connected"):
        return None, f"stream not connected (last packet {age:.0f}s ago)"
    held = view.get("subscribed")
    if not isinstance(held, list) or int(token) not in {int(t) for t in held if isinstance(t, int)}:
        return None, "the stream cannot confirm it still holds this instrument"
    window = _num(ws.get("symbol_live_after_s")) or QUIET_WINDOW_DEFAULT_S
    if age > window:
        return None, f"no stream packet for {age:.0f}s (beyond the {window:.0f}s liveness window)"
    at = _stamp(row.get("exchange_ts"))
    if at is None or at.astimezone(IST).date() != now.astimezone(IST).date():
        return None, "the last stream packet is not from today's session"
    return QUIET, None


def block(kind: str, row: dict, now: datetime) -> dict:
    """The ``stream`` block a stream-answered quote carries: its state, the plain label, when the stream vouched for it
    (``checked_at``) and the time of the last packet / last trade it shows."""
    traded = _stamp(row.get("last_trade_ts")) or _stamp(row.get("exchange_ts"))
    updated = _stamp(row.get("exchange_ts"))
    when = traded.astimezone(IST).strftime("%H:%M") if traded else "time unknown"
    label = "live · Kite stream" if kind == LIVE else f"last trade {when} · Kite stream (no update since)"
    return {"state": kind, "label": label, "checked_at": now.astimezone(IST).isoformat(),
            "last_update_at": updated.astimezone(IST).isoformat() if updated else None,
            "last_trade_at": traded.astimezone(IST).isoformat() if traded else None,
            "age_s": _num(row.get("age_s"))}
