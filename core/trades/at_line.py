"""T-3194 (owner 7 Nov 2026: "this fall to 20ema line is mostly hitting stop loss"): when a stop event of a held position
happens at the underlying's 5 or 15 minute 20 EMA, in a trend the position's way, the alert adds the line's level and the plain
fact. Information only, UNCALIBRATED: it says it is not a reason to hold, and nothing here adds to, sizes or holds anything:
the tested results do not support that (local-data reviews 7 Nov), and AI never sizes (CLAUDE.md).

The definitions are the study's, fixed before its results were read: EMA of closes, last CLOSED bar; near = within ``band_atr``
ATR of the line; trend the position's way = EMA fast beyond EMA slow, and EMA fast beyond its value ``trend_lookback_bars``
ago. Mirrored for puts and for a sold contract. Values and words: config/ideas.yaml exits.at_the_line.
Pure. Unknown bars or a config fault give no fact, never a guess, and never hold up the stop alert.
"""
from __future__ import annotations

import logging
from pathlib import Path

from shared.contracts import indicators, same_bet
from shared.contracts.numeric import parse_number

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "ideas.yaml"
TIMEFRAMES = {"5m": ("5minute", 5), "15m": ("15minute", 15)}
log = logging.getLogger(__name__)


def load_config(path: Path | str | None = None) -> dict | None:
    from config_cache import load_yaml_view
    try:
        raw = ((load_yaml_view(path or CONFIG_PATH) or {}).get("exits") or {}).get("at_the_line") or {}
    except (OSError, ValueError) as exc:
        log.warning("at_the_line config unreadable (no fact on alerts): %s", exc)
        return None
    keys = ("band_atr", "trend_lookback_bars", "ema_fast", "ema_slow", "atr_period", "history_days_5m", "history_days_15m",
            "read_timeout_seconds")
    cfg = {k: parse_number(raw.get(k)) for k in keys}
    words = raw.get("measured_words")
    if any(v is None or v <= 0 for v in cfg.values()) or not isinstance(words, str) or not words.strip():
        log.warning("at_the_line config invalid (no fact on alerts): %r", raw)
        return None
    return {**cfg, "measured_words": words.strip()}


def direction_of(pos: dict) -> int | None:
    """+1 when the position gains as the underlying rises (a bought call, a sold put, a long future), -1 when it gains as it
    falls, None when its side cannot be told (the one rule: shared.contracts.same_bet.direction; no fact then)."""
    option_type = pos.get("option_type")
    return same_bet.direction("OPTION" if option_type else "EQUITY", option_type, pos.get("side"))


def _line(bars: list[tuple[float, float, float]], spot: float, direction: int, cfg: dict) -> dict | None:
    """``bars`` = closed (high, low, close), oldest first. The line when ``spot`` is near it in a trend the position's way."""
    fast, slow, look, period = (int(cfg[k]) for k in ("ema_fast", "ema_slow", "trend_lookback_bars", "atr_period"))
    if len(bars) < max(slow, fast + look, period + 1):
        return None
    highs, lows, closes = zip(*bars)
    ema_fast, ema_slow = indicators.ema(closes, fast), indicators.ema(closes, slow)
    atr = indicators.atr(highs, lows, closes, period)[-1]
    line, before, other = ema_fast[-1], ema_fast[-1 - look], ema_slow[-1]
    if None in (line, before, other, atr) or atr <= 0:
        return None
    if direction * (line - other) <= 0 or direction * (line - before) <= 0:
        return None
    distance = abs(spot - line) / atr
    return None if distance > cfg["band_atr"] else {"line": round(line, 2), "atr": round(atr, 2),
                                                    "distance_atr": round(distance, 2)}


def fact(symbol: str | None, spot, direction: int, series: dict, cfg: dict | None) -> dict | None:
    """The at-the-line fact of a stop event: the nearest line of 5 and 15 minutes, or None."""
    price = parse_number(spot)
    if cfg is None or price is None or not series:
        return None
    found = [(tf, hit) for tf, bars in series.items() if bars
             for hit in (_line(bars, price, direction, cfg),) if hit is not None]
    if not found:
        return None
    tf, hit = min(found, key=lambda row: row[1]["distance_atr"])
    trend = "rising" if direction > 0 else "falling"
    minutes = TIMEFRAMES[tf][1]
    text = (f"{symbol} {price:,.2f} is at its {minutes}-minute {int(cfg['ema_fast'])} EMA {hit['line']:,.2f} "
            f"({hit['distance_atr']:g} ATR away) in a {trend} trend. {cfg['measured_words']} This is not a reason to hold.")
    return {"timeframe": tf, "trend": trend, "status": "UNCALIBRATED", "text": text, **hit}
