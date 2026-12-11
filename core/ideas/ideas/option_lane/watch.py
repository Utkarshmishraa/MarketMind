"""Stage 1: what the lane watches this session (owner 8 Nov 2026).

* The evening watchlist for the session (ideas/tomorrow_watchlist_read: the picks and their levels): a CE above the
  previous day's high, a PE below its low, on the sides the pick names.
* The index roots of ``option_lane.index_roots`` (every index with listed options), both sides, on the previous session's
  high and low (a pick of the list on the same root and side keeps the list's level).
* The live My strategies (my_strategies.load().live()): their candles are judged by my_strategies.scan in fire.py.

A row carries its grade as a label only (the pick's research stage, the strategy's grade): nothing here filters on it.
Pure: the caller passes the list body, the index rows and the previous session's high and low.
"""
from __future__ import annotations

from dataclasses import dataclass

from ideas import tomorrow_watchlist_result as result
from ideas.tomorrow_watchlist_read import KEY_TO_ROOT

SIDE_OF_WAY = {"up": "CE", "down": "PE"}
WATCHLIST, INDEX = "watchlist", "index"
SCANNER = "scanner"   # owner 12 Nov 2026: a Next up shortlist row (ideas/ideas/next_up.py), only with option_lane.scanner_feed
# T-3704 (owner 16 Nov 2026): a range and volume expansion through a level in any F&O stock (option_lane/shock.py, found
# by the Next up scan of every F&O stock), only with option_lane.shock enabled; EXPERIMENTAL
SHOCK = "shock"
# owner 16 Nov 2026: a range expansion through an intraday level on an index, judged on its own trend
# (option_lane/expansion.py), only with option_lane.index_expansion enabled; EXPERIMENTAL
INDEX_EXPANSION = "index_expansion"
# 17 Nov 2026 (the 16 Nov index replay: 23 of 32 moves caught, the 6 priced alerts all missed T1): each source of its own
# rule has a ``mode`` in its config block. ``alert`` = its decisions alert as every lane row; ``paper`` = a decision that
# passes every check is recorded and tracked exactly as an alert (idea, paper ledger, lane log) but raises no alert,
# takes no budget or cap and is shown on Ideas as a Paper Watch row (ideas/ideas/paper_only.py). One switch flips it.
ALERT_MODE, PAPER_MODE = "alert", "paper"
MODES = (ALERT_MODE, PAPER_MODE)
DEFAULT_MODE = {SHOCK: ALERT_MODE, INDEX_EXPANSION: PAPER_MODE}   # a block without ``mode``: alert / paper first


def source_mode(block: dict, source: str) -> str | None:
    """The block's ``mode`` (its source's default when absent); None when it is not one of MODES (the caller's config
    check then fails closed)."""
    mode = block.get("mode", DEFAULT_MODE[source])
    return mode if mode in MODES else None


def paper_sources(*cfgs: tuple[str, dict | None]) -> frozenset[str]:
    """The sources of ``(source, its checked settings)`` switched to paper (a source switched off is none)."""
    return frozenset(source for source, cfg in cfgs if cfg is not None and cfg.get("mode") == PAPER_MODE)
# the family of a level row: the evening list's own names (ideas/tomorrow_watchlist.LEVEL_FAMILY), so the list's
# record of what fired matches the lane's ideas
INDEX_FAMILY = {"CE": "STAGED_BREAKOUT", "PE": "STAGED_BREAKDOWN"}


@dataclass(frozen=True)
class Row:
    root: str            # the option root (NIFTY, BANKNIFTY, a stock)
    token: int           # the underlying's instrument token (its 1-minute bars)
    side: str            # CE | PE
    family: str
    level: float         # the previous day's high (CE) or low (PE): the candle close must be beyond it
    grade: str           # a label only
    source: str          # WATCHLIST | INDEX | SCANNER


def _grade(pick_type: dict) -> str:
    evidence = pick_type.get("evidence") if isinstance(pick_type.get("evidence"), dict) else {}
    return str(evidence.get("label") or evidence.get("stage") or "Not graded")


def pick_rows(body: dict | None, session: str, tokens: dict[str, int], index_tokens: dict[str, int]) -> list[Row]:
    """The option rows of the evening list built for ``session`` (a list for another session gives none). A stock
    needs its token in the catalogue; an index root its row in ``index_tokens``."""
    if not isinstance(body, dict) or body.get("target_session") != session:
        return []
    out: list[Row] = []
    for pick in body.get("picks") or []:
        if not isinstance(pick, dict):
            continue
        root = KEY_TO_ROOT.get(str(pick.get("daily_key") or "")) or str(pick.get("symbol") or "").upper()
        token = index_tokens.get(root) if root in index_tokens else tokens.get(root)
        if not root or token is None:
            continue
        types = [t for t in pick.get("types") or [] if isinstance(t, dict) and t.get("level") is not None
                 and str(t.get("kind")) == "OPTION"]
        for way in result.ways(pick):
            chosen = next((t for t in types if result.direction(t) == way), None)
            if chosen is None:
                continue
            out.append(Row(root, int(token), SIDE_OF_WAY[way], str(chosen["family"]), float(chosen["level"]),
                           _grade(chosen), WATCHLIST))
    return out


def index_rows(index_tokens: dict[str, int], prev: dict[str, tuple[float, float]], have: set[tuple[str, str]]) -> list[Row]:
    """Both sides of every index root with a previous-session (high, low) in ``prev``, unless the list already holds
    that root and side (``have``)."""
    out: list[Row] = []
    for root, token in index_tokens.items():
        levels = prev.get(root)
        if levels is None:
            continue
        high, low = levels
        for side, level in (("CE", high), ("PE", low)):
            if (root, side) not in have:
                out.append(Row(root, int(token), side, INDEX_FAMILY[side], float(level), "Not graded", INDEX))
    return out


# the label of a stock row no evening list named (owner 11 Dec 2026: every F&O stock is watched)
EVERY_STOCK_GRADE = "Not on the evening list"
STOCK_FAMILY = {"CE": "INTRADAY_BREAKOUT", "PE": "INTRADAY_BREAKDOWN"}


def stock_rows(stocks, tokens: dict[str, int], prev: dict[str, tuple[float, float]], have: set[tuple[str, str]]) -> list[Row]:
    """Both sides of every F&O stock in ``stocks`` with a token and a previous-session (high, low), unless already watched."""
    out: list[Row] = []
    for root in sorted(stocks):
        levels, token = prev.get(root), tokens.get(root)
        if levels is None or token is None:
            continue
        for side, level in zip(("CE", "PE"), levels):
            if (root, side) not in have:
                out.append(Row(root, int(token), side, STOCK_FAMILY[side], float(level), EVERY_STOCK_GRADE, WATCHLIST))
    return out


def with_scanner(rows: list[Row], shortlist: list[Row]) -> list[Row]:
    """``rows`` plus the scanner's shortlist rows (option_lane.scanner_feed, experimental) on a root and side the list
    or the index rows do not already watch: such a row fires and is judged exactly as a list row."""
    have = {(r.root, r.side) for r in rows}
    return rows + [r for r in shortlist if (r.root, r.side) not in have]


def build(body: dict | None, session: str, tokens: dict[str, int], index_tokens: dict[str, int],
          prev: dict[str, tuple[float, float]], roots: tuple[str, ...], stocks: tuple = ()) -> list[Row]:
    """Every level row of the session: the list's picks, then the configured index ``roots`` it does not already name
    (``index_tokens``: every index root the catalogue can quote, for an index pick too)."""
    picks = pick_rows(body, session, tokens, index_tokens)
    watched = {r: t for r, t in index_tokens.items() if r in roots}
    rows = picks + index_rows(watched, prev, {(r.root, r.side) for r in picks})
    return rows + stock_rows(stocks, tokens, prev, {(r.root, r.side) for r in rows})
