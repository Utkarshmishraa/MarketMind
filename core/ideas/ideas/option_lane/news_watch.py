"""Owner 12 Dec 2026 ("keep a good eye on the stocks in the news with a sentiment; trust the news for the first few weeks"):
the stocks the paid Drishti news names, with the provider's positive / negative labels since the last session, are watched
through the session beside the price scan. Two ways to a stock watch notice (cash price: entry, stop, targets):

* STRONG: at least STRONG_NET stories net the same way (positives minus negatives): the notice comes at the first candle
  close of the lane's window, whatever the price has done (the news is trusted);
* CONFIRMED: one story net: the notice comes when the price since the open agrees with the label by CONFIRM_PCT.

The notice is the same watch notice as a stock shock's (``paper.watch_plan`` and ``watch_follow`` follow it: target 1, the stop
moved to the entry, target 2 and 3, the stop, the time exit), marked ``origin: NEWS`` with the stories in its words, so the
news-driven plans are measured apart from the price-driven ones. Not a buy call: the provider's labels have no measured
edge yet (the News > Drishti record says so until they do). One notice per stock a session. Reads stored news only (0
credits, no Drishti call). Never stops the lane."""
from __future__ import annotations

import logging
import time as _time
from datetime import date, datetime, timedelta

import shared.session
from ideas import news_sentiment
from ideas.ideas import paper_only
from ideas.ideas.lifecycle import stable_id
from ideas.ideas.option_lane import paper as lane_paper
from ideas.ideas.option_lane.fire import listed_roots
from ideas.inbox import ALERT_ONLY

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

ORIGIN = "NEWS"
ONE_MINUTE = timedelta(minutes=1)
STRONG_NET = 2          # UNCALIBRATED: stories net the same way for the notice at the first close (owner: trust the news)
CONFIRM_PCT = 0.5       # UNCALIBRATED: a single story's notice waits for this % move since the open in its direction
NEW_NOTICE_UNTIL_MIN = 30   # UNCALIBRATED house value: no new notice in the last minutes before the F&O close
REFRESH_S = 600         # how often the stored news is read again (it changes once a day, plus the feeds' stories)
_state: dict = {"day": None, "at": None, "picks": {}, "noticed": set()}


def picks_of(body: dict | None, cutoff: datetime | None) -> dict[str, dict]:
    """{symbol: {"dir": +1/-1, "net": n, "pos": p, "neg": q, "words": ...}} of the names with a net label, from the AI service's
    Drishti reads, keeping the ones whose newest story is after ``cutoff`` (the previous session's close). Pure."""
    out: dict[str, dict] = {}
    for symbol, read in ((body or {}).get("names") or {}).items():
        counts = read.get("counts") or {}
        pos, neg = int(counts.get("positive", 0)), int(counts.get("negative", 0))
        newest = read.get("newest_at")
        if pos == neg or not newest:
            continue
        if cutoff is not None and datetime.fromisoformat(newest) < cutoff:
            continue
        stories = pos + neg + int(counts.get("neutral", 0))
        out[symbol] = {"dir": 1 if pos > neg else -1, "net": abs(pos - neg), "pos": pos, "neg": neg,
                       "words": f"{stories} {'story' if stories == 1 else 'stories'} in the news, {pos} positive, "
                                f"{neg} negative"}
    return out


def decide(pick: dict, spot: float, opened: float) -> str | None:
    """STRONG, CONFIRMED or None (keep watching) for one news name at this close. Pure."""
    if pick["net"] >= STRONG_NET:
        return "STRONG"
    move = (spot / opened - 1) * 100 * pick["dir"]
    return "CONFIRMED" if move >= CONFIRM_PCT else None


def notice(store, day: date, symbol: str, pick: dict, how: str, bars: list, at: datetime):
    """The watch notice of a news name: the cash plan, the session's own extreme on the other side as the invalidation."""
    from shared.contracts.ideas_params import load_params
    sign = pick["dir"]
    spot = float(bars[-1].close)
    extreme = min(float(b.low) for b in bars) if sign > 0 else max(float(b.high) for b in bars)
    plan = lane_paper.watch_plan(spot, extreme, "CE" if sign > 0 else "PE", load_params()["options"]["targets_r"])
    move = (spot / float(bars[0].open) - 1) * 100
    plan.update(origin=ORIGIN, news=pick["words"], trusted=how)
    headline = (f"{paper_only.WATCH_LABEL} · {symbol} in the news ({'positive' if sign > 0 else 'negative'}) · "
                f"{lane_paper.plan_words(plan)}")
    idea_id = stable_id("news_watch", day.isoformat(), symbol)
    body = "\n".join([headline, f"Drishti news since the last session: {pick['words']}. Price since the open: {move:+.2f}%. "
                      "The labels are the news vendor's; no measured edge yet: measured on paper, not a buy call.",
                      "Decision support only: MarketMind places no order."])
    with store.connect() as conn:
        return store.inbox.accept_in(
            conn, event_id=stable_id("news_watch", "notice", idea_id), source="IDEAS", category="STOCK_IDEA", title=headline,
            message=body,
            payload={"idea_id": idea_id, "event_type": paper_only.WATCH_EVENT, "mode": "ALERT", "kind": "EQUITY",
                     "symbol": symbol, "side": plan["side"], "price": plan["entry"],
                     "detail": {"plan": plan, "bar_time": at.isoformat(), "label": paper_only.WATCH_LABEL}},
            symbol=symbol, event_at=at.isoformat(), status=ALERT_ONLY)


async def run(deps, day: date, at: datetime, win, fetch=None, state: dict | None = None) -> int:
    """This close's news notices; returns how many were written. ``fetch(symbols, days)``: the stored news reads (default the
    AI service's); ``state``: the day's picks and notices (default the module's)."""
    state = _state if state is None else state
    store = getattr(deps.recorder, "store", None)
    if store is None or not win.start <= at <= win.close - timedelta(minutes=NEW_NOTICE_UNTIL_MIN):
        return 0
    if state["day"] != day:
        state.update(day=day, at=None, picks={}, noticed=set())
    now = _time.monotonic()
    if state["at"] is None or now - state["at"] >= REFRESH_S:
        schedule = deps.schedule if deps.schedule is not None else shared.session.load()
        previous = shared.session.previous_session(day, schedule=schedule)
        close_t = schedule.close_time(previous, "FO")
        cutoff = schedule.at(previous, close_t) if close_t is not None else None
        stocks = sorted(listed_roots(deps.contracts, day) - set(deps.index_tokens))
        if not stocks:
            return 0
        body = await (fetch or news_sentiment.fetch_reads)(stocks, max((day - previous).days, 1))
        state["at"] = now
        state["picks"] = picks_of(body, cutoff)
        _log.info("news_watch_picks day=%s names=%s", day.isoformat(), len(state["picks"]))
    written = 0
    for symbol, pick in state["picks"].items():
        token = deps.tokens.get(symbol)
        if symbol in state["noticed"] or token is None:
            continue
        try:
            bars = [b for b in await deps.bars(token, "1m", win.opened) if b.ts + ONE_MINUTE <= at]
        except Exception as exc:   # one series that cannot be read waits for a later close
            _log.warning("news_watch_bars_unreadable symbol=%s error=%s", symbol, type(exc).__name__)
            continue
        if not bars:
            continue
        how = decide(pick, float(bars[-1].close), float(bars[0].open))
        if how is None:
            continue
        try:
            notice(store, day, symbol, pick, how, bars, at)
        except ValueError as exc:   # the same notice with another body (a restart's later close): the first stands
            _log.warning("news_watch_notice_conflict symbol=%s error=%s", symbol, exc)
        state["noticed"].add(symbol)
        written += 1
    return written
