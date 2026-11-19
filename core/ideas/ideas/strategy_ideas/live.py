"""Stage 4: the Strategy ideas at a bar close (T-3612). The options lane's live loop (option_lane/live.py) calls
``LiveStrategyIdeas.start`` at every 1-minute close; it runs only at the closes of the ``every_minutes`` grid of the
session (my_strategies.latest_close: the one candle grid) while the F&O market trades (shared.session).

``run_close`` holds the logic over injected reads (so a fixture chain with a fixed clock drives it in tests):

1. the NIFTY trend side (intraday_regime.current on the live regime snapshot): directional templates only on it;
2. per underlying with a listed chain: its spot (the last closed 1-minute bar), the at-the-money call's live book (the
   implied volatility a DELTA strike rule reads), every template's legs (strike_rules.choose_legs), ONE quote read of
   all chosen legs, then ``propose`` per template not yet posted this session;
3. per proposal: the Kite basket margin CALCULATION (strategy_math.read_margin through market-data, read-only), the
   events before expiry (event_check.for_card), the Room and free cash (risk_budget_router.budget_fit_inputs, advisory),
   the research grade; T-3611 step 6: the event risk (shared.contracts.event_risk over event_risk_read.inputs: the
   scheduled events to expiry with a modelled gap scenario, linked news, past same-type moves, what the market already
   moved); owner 16 Nov 2026: the family's certification (the jobs-written report of backtest multileg_certify: the
   paper record in words, takeable only with the owner's approval); then the card and the one write (post.report).

Owner 16 Nov 2026 (the paper record): every due close also hands the legs of the earlier Strategy ideas not yet expired
to the lane's followed contracts (``deps.follow``), so the quote tape records them at every close until their exit.
Owner 16 Nov 2026 night (4 NIFTY ideas did not form on the record): every leg a template EVALUATES at a close (and the
at-the-money call its IV reads) is handed to the followed contracts at once (``follow``), so the tape holds its quotes
from the decision on, not only from the next grid close after the idea was posted.

A failure is logged and kept in the service state; it never stops the lane. Decision support only: never an order.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable

import shared.session
from config_cache import load_yaml
from ideas.ideas.strategy_ideas import card as card_mod, post, propose as pp
from shared.contracts import event_risk as er
from shared.industry_members import IndustryMembers
from ideas.server_address import broker_base_url
from shared.contracts import strategy_math as sm
from shared.contracts import structure_names as sn
from shared.contracts.kite_names import option_is_index
from shared.contracts.strike_rules import choose_legs
from shared.session import IST

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup
INDUSTRY = IndustryMembers()   # T-4230: the NSE industry read, once a day, for the event scope rule
CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
RESEARCH = Path("backtest") / "multileg_research" / "latest.json"   # under the backtest data root (multileg_research.OUT)
CERTIFICATION = Path("backtest") / "multileg_quotes" / "certification.json"   # the same root (multileg_certify.REPORT)


def load_config(path: Path | None = None) -> dict:
    """config/strategy_ideas.yaml ``proposer``; unreadable -> {} (then nothing is proposed, said in the state)."""
    try:
        raw = load_yaml(path or CONFIG_DIR / "strategy_ideas.yaml") or {}
    except Exception as exc:  # noqa: BLE001 - nothing is proposed; the state names it
        _log.warning("strategy_ideas_config_unreadable error=%s", type(exc).__name__)
        return {}
    block = raw.get("proposer") if isinstance(raw, dict) else None
    return dict(block) if isinstance(block, dict) else {}


def load_templates(path: Path | None = None) -> dict:
    """The research templates (config/multileg_research.yaml ``templates``): the one definition of each setup."""
    raw = load_yaml(path or CONFIG_DIR / "multileg_research.yaml") or {}
    return dict(raw.get("templates") or {})


def read_research(root: Path | None) -> dict | None:
    """The multi-leg research report (None: none written yet, or unreadable: every grade then reads NOT TESTED)."""
    if root is None:
        return None
    try:
        return json.loads((Path(root) / RESEARCH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def certification_reader(root: Path | None) -> Callable[[str, str], dict]:
    """(template, underlying) -> the family's certification as the jobs-written report states it (backtest
    multileg_certify: written by the after-close paper record and again by every owner go-live press, so a withdrawal
    counts at once). Takeable only when the report says TAKEABLE with ``takeable`` true; no report: Not certified."""
    body = None
    if root is not None:
        try:
            body = json.loads((Path(root) / CERTIFICATION).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            body = None   # none written yet: every family reads Not certified, never takeable

    def read(template: str, underlying: str) -> dict:
        cell = ((body or {}).get("cells") or {}).get(f"{template}|{underlying}") or {}
        ok = cell.get("state") == pp.TAKEABLE and cell.get("takeable") is True
        status = cell.get("status") if isinstance(cell.get("status"), dict) else {}
        return {"state": cell.get("state") or "NOT_CERTIFIED", "words": cell.get("words")
                or "Not certified: no paper record yet", "takeable": ok, "as_of": (body or {}).get("generated_at"),
                "earliest": status.get("earliest"), "earliest_words": status.get("earliest_words")}
    return read


def due(at: datetime, every: int, schedule=None) -> datetime | None:
    """The grid close ``at`` falls on (within its first minute) while the F&O market trades; None otherwise."""
    from ideas.ideas.my_strategies import latest_close
    sched = schedule or shared.session.load()
    close = latest_close(int(every), at, sched)
    if close is None or at - close >= timedelta(minutes=1) or not sched.in_continuous(close - timedelta(seconds=1), "FO"):
        return None
    return close


def books_of(answers: dict) -> dict:
    """{TRADINGSYMBOL: propose.Book} from a lane quote read ({ts: (quote | None, why)})."""
    out = {}
    for name, pair in (answers or {}).items():
        quote = pair[0] if isinstance(pair, (tuple, list)) else pair
        if not isinstance(quote, dict):
            continue
        leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
        try:
            at = datetime.fromisoformat(str(quote.get("timestamp")))
        except ValueError:
            at = None
        out[str(name).upper()] = pp.Book(leg.get("bidprice"), leg.get("askPrice"), at)
    return out


def _payload(contract) -> dict:
    from ideas.ideas.simulate import contract_payload
    return contract_payload(contract)


async def run_close(at: datetime, *, contracts: dict, spots: Callable[[str], Awaitable[float | None]],
                    quote_reader: Callable[[list[dict]], Awaitable[dict]], margin: Callable[[list], Awaitable[dict]],
                    events: Callable[[str, Any], Awaitable[dict]], room: Callable[[], Awaitable[dict]],
                    direction: int | None, research: dict | None, connect: Callable, cfg: dict, templates: dict,
                    rate: float, stale_after: float | None, schedule=None, bus=None,
                    event_inputs: Callable[[str, date], Awaitable[dict | None]] | None = None,
                    model: dict | None = None, certification: Callable[[str, str], dict] | None = None,
                    follow: Callable[[list[dict]], Any] | None = None, exit_cfg: dict | None = None) -> dict:
    """Propose, attach and post every due Strategy idea of this close; returns {posted, skipped, state}.
    ``event_inputs`` (T-3611 step 6): (underlying, expiry) -> that underlying's event_risk_inputs entry; ``model``: the
    strategy math config (strategy_math.load_config); ``certification``: (template, underlying) -> the family's state
    (``certification_reader``; None: Not certified, never takeable); ``follow``: the lane's followed contracts (every
    evaluated leg is taped from this close on); ``exit_cfg``: the paper exits (multileg_exits.load; None: read once)."""
    from shared.contracts import multileg_exits as mx
    exit_cfg = mx.load() if exit_cfg is None else exit_cfg
    lots, min_days = int(cfg.get("lots", 1)), int(cfg.get("min_days_to_expiry", 4))
    share = float(cfg.get("max_loss_share_of_room", 1.0))
    names = [n for n in cfg.get("templates") or [] if n in templates and pp.wanted(templates[n], direction)]
    day = at.astimezone(IST).date()
    posted, skipped, budget = [], [], None
    for underlying in cfg.get("underlyings") or []:
        chain = [c for c in contracts.get(underlying) or [] if c.expiry >= day]
        if not chain:
            skipped.append({"underlying": underlying, "reason": "no chain listed today"})
            continue
        with connect() as conn:
            todo = [n for n in names if not post.posted(conn, underlying, n, at)]
        if not todo:
            continue
        spot = await spots(underlying)
        if not spot:
            skipped.append({"underlying": underlying, "reason": "no closed bar for the spot"})
            continue
        atm, _ = choose_legs(pp.ATM_CALL, chain, underlying, day, at, spot, None, rate, min_days)
        first = books_of(await quote_reader([_payload(c) for c in atm or []]))
        iv, iv_why = pp.atm_iv(underlying, chain, first, session=day, now=at, spot=spot, rate=rate, min_days=min_days,
                               stale_after=stale_after, schedule=schedule)
        legs = {}
        for name in todo:
            picked, _ = choose_legs(templates[name], chain, underlying, day, at, spot, iv, rate, min_days)
            legs.update({c.tradingsymbol: c for c in picked or []})
        if follow is not None:
            follow([_payload(c) for c in [*(atm or []), *legs.values()]])
        books = {**first, **books_of(await quote_reader([_payload(c) for c in legs.values()]))} if legs else first
        for name in todo:
            idea = pp.propose(name, templates[name], underlying=underlying, spot=spot, contracts=chain, books=books,
                              now=at, rate=rate, min_days=min_days, lots=lots, stale_after=stale_after, iv=iv,
                              schedule=schedule, exit_cfg=exit_cfg)
            if idea["state"] != "PROPOSED":
                reason = idea["reason"] if idea["reason"] != "NO_MODELLED_IV" else f"no implied volatility ({iv_why})"
                skipped.append({"underlying": underlying, "template": name, "reason": reason})
                continue
            if budget is None:
                budget = await room()
            attached = pp.attach(idea, margin=await margin(idea["_legs"]), room=(budget or {}).get("room"),
                                 free_cash=(budget or {}).get("free_cash"), research=research, share=share,
                                 events=await events(underlying, date.fromisoformat(idea["expiry"])),
                                 certification=certification(name, underlying) if certification else None)
            attached["trend"] = direction   # the day's NIFTY trend side that let a directional setup through (card: why now)
            if event_inputs is not None:
                attached["event_risk"] = await risk_of(idea, at, event_inputs, model or sm.load_config(), schedule)
            with connect() as conn:
                out = post.report(conn, attached, card_mod.card(attached), at, bus)
            posted.append({"underlying": underlying, "template": name, "decision": out.get("decision")})
    return {"at": at.isoformat(), "posted": posted, "skipped": skipped, "direction": direction}


def scope_events(body: dict, at: datetime) -> dict:
    """T-4230: the event inputs cut to the events that move each name (``event_risk.moves_name``, the rule Portfolio risk and
    the carry check use): an industry-scoped release is not an event of a bank's or a financial index's strategy. One
    HTTP read of the broker's member list a day (never in a loop on the event loop: call from a thread)."""
    day = at.astimezone(IST).date()
    return er.scope_inputs(body, lambda name: INDUSTRY.of(name, day, broker_base_url(), 3.0))   # a bounded read; no member list = no cut


async def risk_of(idea: dict, at: datetime, event_inputs, model: dict, schedule) -> dict:
    """The event risk of one proposal: its legs priced at the live book they were proposed on (their IV is solved from
    it), the underlying at the proposal's spot, no entry yet (news since the read's own start)."""
    expiry = date.fromisoformat(idea["expiry"])
    priced = datetime.fromisoformat(idea["priced_at"]) if idea.get("priced_at") else at
    legs = [dataclasses.replace(leg, quote=sm.Quote(leg.price, priced)) for leg in idea["_legs"]]
    try:
        inputs = await event_inputs(idea["underlying"], expiry)
    except Exception as exc:   # noqa: BLE001 - said unavailable on the card, never "no event"
        _log.warning("strategy_ideas_event_risk_failed error=%s", type(exc).__name__)
        inputs = {"reason": f"the event read failed ({type(exc).__name__})"}
    iv = idea.get("iv")
    return er.context(what=sn.name_of(sn.structure_of_template(idea["template"]), "strategy"), underlying=idea["underlying"], legs=legs,
                      quote=sm.Quote(float(idea["spot"]), at), now=at, index=option_is_index(idea["underlying"]),
                      entry_at=None, expiry=expiry, inputs=inputs, cfg=model, schedule=schedule,
                      iv_now=round(float(iv) * 100, 2) if iv else None)


class LiveStrategyIdeas:
    """The service side: builds the reads ``run_close`` takes from the options lane's deps (one task at a time)."""

    def __init__(self, service) -> None:
        self.service = service
        self.task: asyncio.Future | None = None
        self.last: datetime | None = None

    def start(self, at: datetime, deps) -> asyncio.Future | None:
        """Start this grid close's run (None: not due, already run, or one still running). Never raises: the options
        lane that calls it carries on whatever happens here."""
        try:
            return self._start(at, deps)
        except Exception as exc:   # noqa: BLE001 - the lane carries on; the state names it
            _log.warning("strategy_ideas_start_failed error=%s", type(exc).__name__, exc_info=True)
            self.service.state["strategy_ideas"] = {"at": at.isoformat(), "state": f"failed: {type(exc).__name__}"}
            return None

    def _start(self, at: datetime, deps) -> asyncio.Future | None:
        if deps is None:
            return None
        cfg = load_config()
        if not cfg.get("enabled"):
            return None
        close = due(at, int(cfg.get("every_minutes") or 15), deps.schedule)
        if close is None or close == self.last or (self.task is not None and not self.task.done()):
            return None
        self.last = close

        async def run() -> None:
            try:
                state = await self._run(close, deps, cfg)
            except Exception as exc:   # noqa: BLE001 - this close proposes nothing; the next grid close carries on
                state = {"at": close.isoformat(), "state": f"failed: {type(exc).__name__}: {exc}"[:300]}
                _log.warning("strategy_ideas_close_failed error=%s", type(exc).__name__, exc_info=True)
            self.service.state["strategy_ideas"] = state
        self.task = asyncio.ensure_future(run())
        return self.task

    async def _run(self, at: datetime, deps, cfg: dict) -> dict:
        from ideas.ideas.backtest_gate import verdict_root
        svc = self.service
        model = await asyncio.to_thread(sm.load_config)
        templates = await asyncio.to_thread(load_templates)
        research = await asyncio.to_thread(read_research, verdict_root())
        since = shared.session.fetch_start(at.astimezone(IST).date(), schedule=deps.schedule)

        async def spots(root: str) -> float | None:
            token = deps.index_tokens.get(root)
            bars = await deps.bars(token, "1m", since) if token is not None else []
            return float(bars[-1].close) if bars else None

        async def margin(legs: list) -> dict:
            import httpx

            def read() -> dict:
                with httpx.Client(timeout=httpx.Timeout(8.0, connect=1.0)) as client:
                    return sm.read_margin(client, legs)
            return await asyncio.to_thread(read)

        async def events(root: str, expiry) -> dict:
            from ideas.ideas.event_check import for_card
            return await asyncio.to_thread(for_card, underlying=root, kind="OPTION", expiry=expiry, horizon=None, now=at)

        async def event_inputs(root: str, expiry) -> dict | None:
            from ideas.forward_events_router import IV_READ_TIMEOUT_S
            from ideas.ideas import event_risk_read as rd
            start = shared.session.fetch_start(shared.session.previous_session(at.astimezone(IST).date(),
                                                                               schedule=deps.schedule),
                                               schedule=deps.schedule)
            body = await asyncio.to_thread(rd.inputs, [root], expiry, start, at, daily_bars=svc.store.daily_bars,
                                           news=rd.news_reader(at), iv_before=rd.iv_reader(IV_READ_TIMEOUT_S),
                                           cfg=model, schedule=deps.schedule)
            # T-4230: the same one rule as Portfolio risk (event_risk.moves_name): an industry-scoped release (the EIA's
            # petroleum report) is not an event of a bank's or a financial index's strategy
            body = await asyncio.to_thread(scope_events, body, at)
            return body["symbols"].get(root.upper())

        await asyncio.to_thread(self._follow_open, at, deps)
        certification = await asyncio.to_thread(certification_reader, verdict_root())
        from ideas.risk_budget_router import budget_fit_inputs   # the Room and free cash: a label only (D-006)
        return await run_close(at, contracts=deps.contracts, spots=spots, quote_reader=deps.quote_reader, margin=margin,
                               events=events, room=budget_fit_inputs, direction=self._direction(at), research=research,
                               connect=svc.store.connect, cfg=cfg, templates=templates, rate=model["risk_free_rate"],
                               stale_after=model["quote_stale_seconds"], schedule=deps.schedule,
                               event_inputs=event_inputs, model=model, certification=certification,
                               follow=getattr(deps, "follow", None))

    def _follow_open(self, at: datetime, deps) -> int:
        """Hand the open Strategy ideas' legs to the lane's followed contracts (taped at every close); returns how many
        were found in today's chain. A leg no longer listed is skipped."""
        if getattr(deps, "follow", None) is None:
            return 0
        try:
            with self.service.store.connect() as conn:
                legs = post.open_legs(conn, at)
        except Exception as exc:   # noqa: BLE001 - this close tapes no open legs; proposals carry on (logged)
            _log.warning("strategy_ideas_open_legs_unreadable error=%s", type(exc).__name__)
            return 0
        listed = {c.tradingsymbol.upper(): c for chain in (deps.contracts or {}).values() for c in chain or []}
        found = [_payload(listed[x["tradingsymbol"]]) for x in legs if x["tradingsymbol"] in listed]
        if found:
            deps.follow(found)
        return len(found)

    def _direction(self, at: datetime) -> int | None:
        """+1 / -1 / 0 from the live NIFTY regime snapshot (intraday_regime.current); None when not known."""
        from ideas.ideas import intraday_regime
        source = getattr(self.service.store, "regime_source", None)
        try:
            snapshot = source() if source else None
            return intraday_regime.current(snapshot, at, intraday_regime.settings()).get("direction")
        except Exception as exc:   # noqa: BLE001 - unknown trend: neutral templates only
            _log.warning("strategy_ideas_regime_unreadable error=%s", type(exc).__name__)
            return None
