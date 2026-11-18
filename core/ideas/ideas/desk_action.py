"""T-2111 / T-2112 (owner 28 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md section A): the Desk's ONE take-or-watch
rule. Every Desk queue row gets ``desk_action``:

* TAKE  only when every check passes: the card is a live PENDING entry (not a test, paper-only, notice, watch or update
        row), the time checks of the risk
        gate pass (market session, last entry time, contract expiry), the live quote is liquid, the risk gate says PASS,
        the entry is triggered (side-signed: a long at or above its entry, a short at or below it) and the price is not
        already through the stop. A TAKE row carries ``why_take`` (the passing checks, short), ``risk_1_lot`` (the loss
        at the stop for one lot, from the card's sizing) and ``ready_since`` (when it became TAKE: the first firing of
        its READY_TO_TAKE alert in the one alert service).
* WATCH everything else, with ``watch_reason``: the ONE blocking reason in plain words, first failing check in the
        order above. Held-by-backtest ideas are WATCH rows with that reason, never hidden.

T-2261 (owner 29 Oct 2026, D-011) and D-013 (owner 12 Nov 2026: "going forward i dont want any alerts to be blocked
now since we have data for backtesting"): no backtest, certification or proof result ever keeps a card out of Ready to
take, whatever risk.yaml backtest_gate.mode says. Every row carries ``backtest_advisory`` {text, tone, grade, n}: the
verdict in plain words ("Backtest (managed exit): loses ₹186 / lot after costs (604 past trades, T1 58% vs 64%
needed) - advisory, not a block"; T-2421: the exit the figure judges is named), tone ``warn`` (amber) unless the
expectancy after costs is above zero (``good``, green), and its chip ``grade`` (PROVEN / POSITIVE SO FAR / NO EDGE /
NOT TESTED) with the sample size ``n``. An idea type not yet proven on paper (card_readiness ``unproven``) and an index
family with no backtest support (``no_backtest_support``) are lines on the card and its alert, never a block. A card
stored HELD_BACKTEST before 29 Oct stays Watch only: stored statuses are history and are never rewritten.

T-2121 (live 29 Oct: every verdict of the day rested on a previous build, yet 97 held cards read "Backtest loses:
-Rs 634/lot after costs" and new cards "no figure yet (<family> is UNPROVEN ...)"): a verdict with no figure of the
running code because of missing or faulty data reads "Backtest not available: <plain reason>" (backtest_gate.
unavailable_text, the one wording), a previous build's figure only labelled as such; it still never passes a check.

T-2112: a WATCH row also carries ``paper``: the paper result "if bought at the trigger" (side-signed, per lot, from
the live exit-side price, labelled PAPER, never mixed with real P&L) and the distance of the live price to the entry,
stop and T1. Kinds whose result is not modelled say so.

Segment-generic: the side comes from the card (``payload.side`` / ``payload.position``), so a short (option selling,
futures short, cash short) is judged with the signs reversed. The live price is the side's own fill price (the ask to
buy, the bid to sell) for an option or future, the last price for cash.

Pure except ``ready_alerts`` / ``report_ready`` (the alert service read and the worker-pass report). Decision support
only: nothing here approves, sizes or orders anything; the approve route keeps its own checks.
"""
from __future__ import annotations

from datetime import date, datetime

from ideas import clock as clk
from ideas.clock import ist_hhmm
from shared.session import IST
from shared.contracts.money import rupees
from shared.contracts.numeric import finite_number as _num


TAKE, WATCH = "TAKE", "WATCH"
READY_KIND, PRODUCER = "READY_TO_TAKE", "DESK_ACTION"
WINDOW_CHECKS = ("market_session", "last_entry_time", "expiry")
QUOTED_KINDS = ("OPTION", "FUTURE")   # judged on the live bid / ask of their contract
MODELLED_KINDS = ("OPTION", "FUTURE", "EQUITY")
LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")


def _price(value: float) -> str:
    return f"{value:,.2f}"


def _hhmm(value) -> str | None:
    """HH:MM IST of an ISO time (ideas.clock.ist_hhmm, the one formatter); None when it is not one."""
    try:
        return ist_hhmm(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def kind_of(item: dict) -> str:
    """OPTION / FUTURE / EQUITY / the card's own kind word (upper case); '' when the card names none."""
    pay = _pay(item)
    kind = str(pay.get("kind") or "").upper()
    if kind.startswith("OPTION") or item.get("category") in ("OPTION_IDEA", "OPTION_SELL_IDEA"):
        return "OPTION"
    if item.get("category") == "STOCK_IDEA" or kind in ("STOCK", "EQUITY", "CASH"):
        return "EQUITY"
    return kind


# T-2951 (T-2737 owner-vs-system study 5 Nov: 19 index option ideas among 824 stock-option ideas in 1,853 records, and
# the owner's profit came from NIFTY): every Desk row says its asset lane, so index option ideas get their own group in
# the Ideas list and their own why-none counts and are never buried under stock options.
INDEX_OPTION, STOCK_OPTION, STOCK, OTHER = "INDEX_OPTION", "STOCK_OPTION", "STOCK", "OTHER"
ASSET_LANES = (INDEX_OPTION, STOCK_OPTION, STOCK, OTHER)
ASSET_LANE_WORDS = {INDEX_OPTION: "index options", STOCK_OPTION: "stock options", STOCK: "stocks", OTHER: "other"}


def asset_lane(item: dict) -> str:
    """INDEX_OPTION / STOCK_OPTION (an option or future idea on an index or a stock: its underlying, else its symbol,
    through the one index-name home shared.contracts.kite_names), STOCK (an equity idea) or OTHER (an index plan, a
    notice)."""
    from shared.contracts.kite_names import is_index
    kind = kind_of(item)
    if kind == "EQUITY":
        return STOCK
    if kind not in QUOTED_KINDS:
        return OTHER
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    name = contract.get("underlying") or pay.get("symbol") or item.get("symbol")
    return INDEX_OPTION if is_index(str(name or "")) else STOCK_OPTION


def sign_of(item: dict) -> int:
    """+1 for a long (BUY), -1 for a short (SELL / SHORT / an option-selling marker): every distance is side-signed."""
    pay = _pay(item)
    short = (str(pay.get("position") or "").upper() == "SHORT" or item.get("category") == "OPTION_SELL_IDEA"
             or str(pay.get("kind") or "").upper() == "OPTION_SELL" or str(pay.get("side") or "").upper() in ("SELL", "SHORT"))
    return -1 if short else 1


def contract_key(item: dict) -> str | None:
    """T-4054 (owner 17 Nov 2026: one contract = one card and one alert): the key of an idea row's contract and side,
    'SAGILITY26NOV45CE:BUY' (a cash idea: its symbol). None when the row names no contract (nothing is merged on a guess)."""
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    top = item.get("contract") if isinstance(item.get("contract"), dict) else {}
    name = contract.get("tradingsymbol") or top.get("tradingsymbol")
    if not name and kind_of(item) == "EQUITY":
        name = pay.get("symbol") or item.get("symbol")
    return f"{str(name).upper()}:{'SELL' if sign_of(item) < 0 else 'BUY'}" if name else None


def _quote(item: dict) -> dict | None:
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    return q if q and q.get("verdict") in ("OK", "THIN") else None


DISPLAY_PRICED = ("LIVE", "STALE", "LAST_TRADE", "MARKET_CLOSED")   # liquidity.display_quote states that carry a price


def _display(item: dict) -> dict | None:
    """T-2112 / T-2190: the card's display-only premium (item["quote_display"], liquidity.attach_display_quotes: held,
    watch and notice option cards, which have no gate quote) when it carries a price. MARKET_CLOSED: the last premium
    only (its ltp), never a book. For the PAPER line only: TAKE never reads it (it needs the gate's item["liquidity"])."""
    q = item.get("quote_display") if isinstance(item.get("quote_display"), dict) else None
    if not q or q.get("state") not in DISPLAY_PRICED:
        return None
    if q["state"] == "MARKET_CLOSED":
        return {"ltp": q.get("ltp")} if _num(q.get("ltp")) else None
    return q if any(_num(q.get(k)) for k in ("bid", "ask", "ltp")) else None


def _paper_basis(item: dict) -> str | None:
    """How the paper line's price was read, when it is not the live gate quote or a LIVE display quote (one short
    phrase on the same line): a stale copy with its age, the last trade, or the market-closed last premium."""
    if _quote(item) is not None or kind_of(item) not in QUOTED_KINDS:
        return None
    q = _display(item)
    if q is None:
        return None
    shown = item["quote_display"]
    state, at = shown.get("state"), _hhmm(shown.get("as_of"))
    if state == "MARKET_CLOSED":
        return f"market closed: last premium{f' {at}' if at else ''}"
    if state == "LAST_TRADE":
        return f"last trade{f' {at}' if at else ''}, no update since"
    if state == "STALE":
        age = _num(shown.get("age_s"))
        return f"price {age:.0f} s old" if age is not None else "stale price"
    return None


def live_prices(item: dict, display: bool = False) -> tuple[float | None, float | None]:
    """(entry-side price, exit-side price): what a new position would fill at now and what it would close at now.
    Option / future: the ask and the bid (reversed for a short); cash: the last price for both. ``display`` (the paper
    line only, T-2190): a card without a gate quote reads its display quote (_display); TAKE never passes it."""
    sign = sign_of(item)
    if kind_of(item) in QUOTED_KINDS:
        q = _quote(item) or (_display(item) if display else None) or {}
        bid, ask, ltp = _num(q.get("bid")), _num(q.get("ask")), _num(q.get("ltp"))
        buy, sell = (ask or ltp), (bid or ltp)
        return (buy, sell) if sign > 0 else (sell, buy)
    eq = item.get("equity_quote") if isinstance(item.get("equity_quote"), dict) else {}
    ltp = _num(eq.get("ltp"))
    return ltp, ltp


def levels_of(item: dict) -> dict:
    pay = _pay(item)
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    pos = lambda v: v if v is not None and v > 0 else None  # noqa: E731 - an unset level is stored as 0
    targets = detail.get("targets") if isinstance(detail.get("targets"), list) else []
    lot = _num(contract.get("lot_size")) if kind_of(item) in QUOTED_KINDS else 1.0
    return {"entry": pos(_num(pay.get("price"))), "stop": pos(_num(detail.get("stop"))),
            "t1": pos(_num(targets[0])) if targets else None, "lot": lot}


def _check(item: dict, name: str) -> dict | None:
    gate = item.get("risk_gate") if isinstance(item.get("risk_gate"), dict) else {}
    return next((c for c in gate.get("checks") or [] if isinstance(c, dict) and c.get("name") == name), None)


def _backtest_inputs(item: dict) -> tuple[dict | None, dict, dict]:
    """(hold, verdict, figures of the RUNNING code's build): T-2121, a hold that rests on a previous build's cells
    (backtest_gate.previous_build_hold) contributes no figure, so its old numbers never read as a current result."""
    from ideas.ideas.backtest_gate import previous_build_hold
    pay = _pay(item)
    hold = pay.get("backtest_hold") if isinstance(pay.get("backtest_hold"), dict) else None
    verdict = pay.get("backtest_gate") if isinstance(pay.get("backtest_gate"), dict) else {}
    figures = hold.get("figures") if hold and isinstance(hold.get("figures"), dict) else {}
    return hold, verdict, ({} if previous_build_hold(hold) else figures)


def _no_evidence_why(verdict: dict) -> str:
    """The plain reason a verdict without a data fault has no figure (no regime-matched cell, too few trades)."""
    from ideas.ideas.backtest_gate import TEXT
    reasons = [r for r in verdict.get("reasons") or [] if isinstance(r, dict)]
    first = next((r for r in reasons if r.get("code") in ("NO_CELL", "INSUFFICIENT_TRADES")), None)
    if first is not None:
        return TEXT.get(first["code"], first["code"])
    return verdict.get("reason") or verdict.get("code") or "no backtest verdict on this card"


def backtest_figure(item: dict) -> tuple[bool, str]:
    """(passes, words): ELIGIBLE or a positive expectancy after costs passes; a negative or missing figure blocks.
    T-2121: a card whose verdict rests on missing or faulty data says "Backtest not available: <why>" (still blocks:
    unknown stays unknown), never a loss or a hold reason that reads like a strategy result."""
    from ideas.ideas.backtest_gate import previous_build_hold, unavailable_text
    hold, verdict, figures = _backtest_inputs(item)
    exp = _num(figures.get("expectancy"))
    if exp is None and not previous_build_hold(hold):
        exp = _num((hold or {}).get("expectancy_after_costs"))
    if exp is None:
        exp = _num(verdict.get("expectancy"))
    if hold is None and verdict.get("verdict") == "ELIGIBLE":
        return True, "Backtest eligible" + (f" ({rupees(exp, signed=True)}/lot)" if exp is not None else "")
    if exp is not None and exp < 0:
        return False, f"Backtest loses: {rupees(exp)}/lot after costs"
    if exp is None and (text := unavailable_text(verdict, hold)) is not None:
        return False, text
    if hold is not None:
        return False, f"Backtest held it: {hold.get('reason') or hold.get('code') or 'no reason recorded'}"
    if exp is not None and exp > 0:
        return True, f"Backtest {rupees(exp, signed=True)}/lot after costs"
    return False, f"Backtest unproven: {_no_evidence_why(verdict)}"


def _rate(value) -> float | None:
    """A rate as a fraction (the gate stores fractions; a value above 1 is a percent); None when not a number."""
    v = _num(value)
    return None if v is None else v / 100 if v > 1 else v


# D-013 (owner 12 Nov 2026): the one backtest chip of a card, beside its plain line; never a gate. Review C F-7: its words
# are the research library's (shared.contracts.edge_grade: one definition); a card cell is never SMALL EDGE (no t, n or
# false-discovery check ran on it): positive after costs reads POSITIVE SO FAR
from shared.contracts.edge_grade import NO_EDGE, NOT_TESTED, POSITIVE_SO_FAR, PROVEN, card_grade  # noqa: E402


def backtest_grade(verdict: dict, expectancy: float | None) -> str:
    """D-013 / review C F-7: edge_grade.card_grade on the card's frozen verdict (PROVEN only when ELIGIBLE) and its
    expectancy after costs. A label only."""
    return card_grade(verdict.get("verdict") == "ELIGIBLE", expectancy)


def backtest_advisory(item: dict) -> dict:
    """T-2261: the card's backtest verdict as one advisory line {text, tone, grade, n}: expectancy after costs per lot,
    the number of past trades, T1 against the break-even T1 rate and the double-cost (stressed) figure, each only when
    the card has it (never invented). tone ``good`` when the expectancy after costs is above zero, else ``warn``.
    D-013: ``grade`` is the chip (backtest_grade) and ``n`` its sample size (None when unknown); never a block.
    T-2421: the line names the exit the figure judges ("Backtest (managed exit): ...", backtest_gate.judged_exit_words).
    T-2121: with no figure of the running code the line is "Backtest not available: <plain reason>" when a data fault
    caused it (a previous build's figure follows, labelled), else "Backtest: no past evidence (<why>)"."""
    from ideas.ideas.backtest_gate import FAULT_TEXT, judged_exit_words, unavailable_text, verdict_faults
    hold, gate, figures = _backtest_inputs(item)

    def fig(key):
        value = figures.get(key)
        return value if value is not None else gate.get(key)
    exp, n, stressed = _num(fig("expectancy")), _num(fig("n")), _num(fig("stressed_expectancy"))
    t1, be = _rate(fig("t1_rate")), _rate(fig("break_even_t1_rate"))
    chip = {"grade": backtest_grade(gate, exp), "n": int(n) if n is not None else None}
    facts = []
    if n is not None:
        facts.append(f"{n:,.0f} past trade{'' if n == 1 else 's'}")
    if t1 is not None:
        facts.append(f"T1 {t1:.0%}" + (f" vs {be:.0%} needed" if be is not None else ""))
    if stressed is not None:
        facts.append(f"with double costs {rupees(stressed, signed=True)}")
    if exp is not None and (faults := verdict_faults(gate)):   # T-2121: a figure resting on a faulty input says so
        facts.append(f"data note: {FAULT_TEXT.get(faults[0], faults[0])}")
    detail = f" ({', '.join(facts)})" if facts else ""
    if exp is None:   # T-2121: a data fault is "not available", never worded like a strategy result
        text = unavailable_text(gate, hold) or f"Backtest: no past evidence ({_no_evidence_why(gate)})"
        return {"text": f"{text} — advisory, not a block", "tone": "warn", **chip}
    head = f"Backtest ({gate.get('judged_exit') or judged_exit_words()})"   # T-3591: the exit the night judged
    if exp > 0:
        return {"text": f"{head}: makes {rupees(exp, signed=True)} / lot after costs{detail} — advisory", "tone": "good",
                **chip}
    if exp < 0:
        return {"text": f"{head}: loses {rupees(abs(exp))} / lot after costs{detail} — advisory, not a block",
                "tone": "warn", **chip}
    return {"text": f"{head}: breaks even after costs{detail} — advisory, not a block", "tone": "warn", **chip}


def liquidity_check(item: dict) -> tuple[bool, str]:
    """(passes, words) for the card's live quote; cash is judged on its live price only."""
    if kind_of(item) not in QUOTED_KINDS:
        eq = item.get("equity_quote") if isinstance(item.get("equity_quote"), dict) else {}
        return (True, "Live price") if _num(eq.get("ltp")) else (False, f"No live price: {eq.get('reason') or 'no quote'}")
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    if not q or q.get("verdict") == "NO_QUOTE":
        why = "; ".join((q or {}).get("reasons") or []) or "no live quote on this card"
        return False, f"No live quote: {why}"
    spread, lim = _num(q.get("spread_pct")), q.get("limits") if isinstance(q.get("limits"), dict) else {}
    if q.get("verdict") == "THIN":
        max_spread, min_vol, min_oi = (_num(lim.get(k)) for k in ("max_spread_pct", "min_volume_lots", "min_oi_lots"))
        if spread is not None and max_spread is not None and spread > max_spread:
            return False, f"Spread too wide: {spread:g} % (max {max_spread:g} %)"
        vol, oi = _num(q.get("volume_lots")), _num(q.get("oi_lots"))
        if vol is not None and min_vol is not None and vol < min_vol:
            return False, f"Too little volume: {vol:,.0f} lots (min {min_vol:,.0f})"
        if oi is not None and min_oi is not None and oi < min_oi:
            return False, f"Open interest too low: {oi:,.0f} lots (min {min_oi:,.0f})"
        return False, f"Hard to exit: {'; '.join(q.get('reasons') or []) or 'thin quote'}"
    if q.get("verdict") != "OK":   # T-2497: only liquidity.OK passes; a missing or unknown verdict fails closed
        return False, f"No live quote: liquidity verdict {q.get('verdict') or 'missing'}"
    return True, f"Liquid (spread {spread:g} %)" if spread is not None else "Liquid"


def _window(item: dict) -> str | None:
    """The blocking time check of the risk gate (it reads the one session owner, shared.session), else None."""
    for name in WINDOW_CHECKS:
        c = _check(item, name)
        if c and c.get("status") == "FAIL":
            label = {"market_session": "Market closed", "last_entry_time": "Entry window closed",
                     "expiry": "Contract expiring"}[name]
            return f"{label}: {c.get('reason') or c.get('label') or name}"
    return None


def _window_group(item: dict) -> str:
    """The why group of the blocking time check _window names (the same first FAIL, same order)."""
    name = next(n for n in WINDOW_CHECKS if (_check(item, n) or {}).get("status") == "FAIL")
    return {"market_session": "market_closed", "last_entry_time": "too_late", "expiry": "expiry"}[name]


def _gate(item: dict) -> str | None:
    gate = item.get("risk_gate") if isinstance(item.get("risk_gate"), dict) else {}
    verdict = gate.get("verdict")
    if verdict == "PASS":
        return None
    if verdict == "BLOCK":
        first = next(iter(gate.get("reasons") or []), None)
        return f"Risk check fails: {first or 'see the case file'}"
    if verdict == "UNAVAILABLE":
        names = [c.get("label") or c.get("name") for c in gate.get("checks") or []
                 if isinstance(c, dict) and c.get("status") == "UNAVAILABLE"]
        return f"Risk checks could not run: {', '.join(n for n in names if n) or 'no live inputs'}"
    return "Risk checks have not run on this card"


def _refused(item: dict) -> str | None:
    """T-2497 (risk audit 31 Oct 2026): the first reason the approve route can never release, from the card's own
    annotation: a blocked_by code (INVALID_LEVELS: stop on the wrong side of the entry, target behind it; GATE_ERROR) or
    the approval decision's ``never`` list (event time missing, a stock's live-price line, ...). Before, a card the
    approve route refuses could still read Ready to take and sound READY_TO_TAKE (desk_action never read either field)."""
    blocked = [str(b) for b in item.get("blocked_by") or [] if b]
    if "INVALID_LEVELS" in blocked:
        return f"Card levels are not coherent: {item.get('levels_issue') or 'entry, stop and targets disagree'}"
    approval = item.get("approval") if isinstance(item.get("approval"), dict) else {}
    never = [str(n) for n in approval.get("never") or [] if n]
    if never:
        return f"Not approvable: {never[0]}"
    if blocked:
        return f"Not approvable: {', '.join(blocked)}"
    return None


def _trigger(item: dict, lv: dict) -> tuple[bool, str]:
    """(passes, words): the entry reached and the stop not passed, side-signed, at the side's own live fill price."""
    sign = sign_of(item)
    entry, stop = lv["entry"], lv["stop"]
    now_in, _ = live_prices(item)
    if entry is None:
        return False, "No entry level on this card"
    if now_in is None:
        return False, f"No live price: cannot confirm the entry {_price(entry)}"
    if stop is not None and sign * (now_in - stop) <= 0:
        return False, f"Price is through the stop {_price(stop)}: the setup failed"
    if sign * (now_in - entry) < 0:
        return False, f"Entry not triggered: wait for {_price(entry)}"
    return True, f"Entry reached ({_price(now_in)} {'≥' if sign > 0 else '≤'} {_price(entry)})"


def _trigger_group(item: dict, lv: dict) -> str:
    """The why group of a failing _trigger (the same tests, same order)."""
    now_in, _ = live_prices(item)
    if lv["entry"] is None:
        return "waiting"
    if now_in is None:
        return "no_price"
    return "stopped" if lv["stop"] is not None and sign_of(item) * (now_in - lv["stop"]) <= 0 else "waiting"


def risk_1_lot(item: dict, lv: dict) -> dict | None:
    """The loss at the stop for one lot: the card's sizing (costs and slippage in) else entry-to-stop x lot (before
    costs). None when the card has neither."""
    sizing = item.get("sizing") if isinstance(item.get("sizing"), dict) else {}
    all_in, at_stop = _num(sizing.get("loss_per_lot_all_in")), _num(sizing.get("loss_per_lot_at_stop"))
    if all_in is not None or at_stop is not None:
        value = all_in if all_in is not None else at_stop
        basis = "costs and slippage in" if all_in is not None else "before costs"
    elif lv["entry"] is not None and lv["stop"] is not None and lv["lot"]:
        value, basis = abs(lv["entry"] - lv["stop"]) * lv["lot"], "entry to stop, before costs"
    else:
        return None
    unit = "1 lot" if kind_of(item) in QUOTED_KINDS else "1 share"
    return {"rupees": round(abs(value), 2), "text": f"Risk {unit}: {rupees(abs(value))} ({basis})"}


def plan_cost(item: dict, costs: dict | None = None) -> list[int] | None:
    """T-3153 (owner 6 Nov 2026): [rupees, share %, sessions]: what one lot pays to go in and out at T1 (charges plus crossing the
    spread on both sides, the cost filter's one formula on the measured friction table, never this row's own quote), its share of
    the T1 gain, and the sessions behind the cell read. Numbers only (T-3115: a day holds 180 alert rows; the words are
    lib/position-levels.js ideaCostText). ``costs``: costs.yaml, read once by a list. None: not an option, no T1 yet, or no
    measurement of its own class."""
    from shared.contracts import trade_costs
    from ideas.risk_budget import load_costs
    if kind_of(item) != "OPTION":
        return None
    lv = levels_of(item)
    reward = abs(lv["t1"] - lv["entry"]) * lv["lot"] if lv["t1"] and lv["entry"] and lv["lot"] else 0.0
    if reward <= 0:
        return None
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    symbol, at = contract.get("underlying") or pay.get("symbol") or item.get("symbol"), item.get("event_at")
    costs = load_costs() if costs is None else costs
    read = trade_costs.cost_basis(lv["entry"], symbol, costs, at, None)
    cost = trade_costs.round_trip_cost(lv["entry"], lv["t1"], int(lv["lot"]), costs, contract.get("exchange"), symbol,
                                        _num(contract.get("tick_size")), at=at)
    if cost is None or read.get("basis") != "FRICTION_TABLE" or read.get("sparse"):
        return None
    return [round(cost), round(100 * cost / reward), int(read["sessions"])]


def expiry_line(item: dict) -> str | None:
    """T-3153: an index option's card and alert say which expiry it picked and the calendar days left on the idea's own IST day
    (time decay eats an index move; the contract's Kite expiry). None: another kind, or no date to read."""
    if kind_of(item) != "OPTION" or asset_lane(item) != INDEX_OPTION:
        return None
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    try:
        expiry = date.fromisoformat(str(contract.get("expiry") or "")[:10])
        day = datetime.fromisoformat(str(item.get("event_at")).replace("Z", "+00:00")).astimezone(IST).date()
    except (TypeError, ValueError):
        return None
    left = (expiry - day).days
    if left < 0:
        return None
    named = f"{expiry:%a} {expiry.day} {expiry:%b}"
    return f"Expiry {named}: expires today" if left == 0 else f"Expiry {named}: {left} day{'' if left == 1 else 's'} left"


def paper_block(item: dict, lv: dict | None = None) -> str | None:
    """T-2112: the paper result if entered at the trigger (side-signed, exit-side live price) and the distance of the
    live price to the entry, stop and T1, as one line ("(paper)" is in it, so it is never read as real P&L; one string
    keeps the T-566 view=desk budget). None when the card has no entry level."""
    lv = lv or levels_of(item)
    kind, sign, entry = kind_of(item), sign_of(item), lv["entry"]
    if entry is None:
        return None
    if kind not in MODELLED_KINDS:
        return f"Paper result not modelled for {kind.lower() or 'this kind'} (paper)"
    now_in, now_out = live_prices(item, display=True)
    ref = now_in if now_in is not None else now_out
    if ref is None:   # the card's quote_display carries the reason (one short string keeps the T-566 budget)
        return "Paper result unknown: no live price (paper)"
    unit = "lot" if kind in QUOTED_KINDS else "share"
    verb = "bought" if sign > 0 else "sold"

    def away(level):
        return None if level is None else round(sign * (level - ref) / ref * 100, 2)
    dist = {"entry": away(entry), "stop": None if lv["stop"] is None else round(sign * (ref - lv["stop"]) / ref * 100, 2),
            "t1": away(lv["t1"])}
    parts = [f"{k.upper() if k == 't1' else k} {abs(v):.1f} % {'away' if v > 0 else 'passed'}"
             for k, v in dist.items() if v is not None]
    triggered = sign * (ref - entry) >= 0
    per_lot = None
    if triggered and now_out is not None and lv["lot"]:
        per_lot = round(sign * (now_out - entry) * lv["lot"], 2)
        head = f"If {verb} at the trigger: {rupees(per_lot, signed=True)} / {unit} (paper)"
    elif triggered:
        head = f"If {verb} at the trigger: result unknown (lot size or exit price missing) (paper)"
    else:
        head = "Not triggered yet (paper)"
    basis = _paper_basis(item)
    return " · ".join([head, *parts, *([basis] if basis else [])])


def readiness_reason(item: dict) -> tuple[str, str] | None:
    """(plain reason, why group) when an entry card may not be Ready to take for a reason of the 2 Nov review, first
    in this order: rules unreadable (fails closed), target already hit (T-2690), against the market now or market
    direction unknown (T-2689: the entry's ``detail.market_now``, stamped at its bar close), contradicted by trend now
    (T-2642: the entry's ``detail.confirmation``, stamped at signal time), an option
    card not with the NIFTY day (T-2952). None when none applies (or the card carries none of these facts). D-013: backtest
    and proof facts are never a reason here.
    T-3110: an entry stamped late at save (``detail.missed_entry``) leads with how late it is, before the market check."""
    from ideas.ideas import card_readiness, market_now
    from ideas.ideas.messages import MISSED_DETAIL_KEY
    pay = _pay(item)
    now = item.get(card_readiness.NOW_KEY) if isinstance(item.get(card_readiness.NOW_KEY), dict) else {}
    if now.get("unreadable"):
        return str(now["unreadable"]), "unreadable"
    if now.get("target_hit"):
        return str(now["target_hit"]), "target_hit"
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    late = detail.get(MISSED_DETAIL_KEY)
    if isinstance(late, dict):
        return str(late.get("message") or "Late"), "missed"
    market = detail.get(market_now.KEY)
    if isinstance(market, dict) and market.get("held"):
        return str(market.get("label") or "Against the market now"), "against_market"
    from ideas.ideas.confirmation import watch_reason   # T-2642 / T-2763: the direction group contradicts (or was not checked)
    if (trend := watch_reason(detail)) is not None:
        return trend, "against_trend"
    if now.get("against_day"):   # T-2952: an option card not with the NIFTY day (H4) is never Ready - verified
        return str(now["against_day"]), "against_day"
    # D-013 (owner 12 Nov 2026): "no backtest support" (T-2961) and "type not proven on paper" (T-2688) are lines on the
    # card and its alert (idea_lines / backtest_support), never a reason to keep it out of Ready to take
    return None


def near_exit_reason(item: dict) -> str | None:
    """T-2690 (live 2 Nov: KEI re-offered at 15:00, 15 min before the 15:15 plan exit): never Ready this close to the plan
    exit, card_readiness.near_plan_exit at read time. T-3110: the idea still alerts and states the minutes left."""
    from ideas.ideas.card_readiness import NOW_KEY
    now = item.get(NOW_KEY) if isinstance(item.get(NOW_KEY), dict) else {}
    return str(now["near_plan_exit"]) if now.get("near_plan_exit") else None


def idea_lines(item: dict) -> list[str]:
    """T-3110 (owner 6 Nov 2026: verification informs, it does not silence): the plain lines a row states whatever its
    verdict: what the store stamped on it (stock score, another idea type agrees, PAPER TRIAL) and the minutes left to the
    plan exit (card_readiness.near_plan_exit at read time). T-3153: an index option's expiry and days left."""
    from ideas.ideas.card_readiness import NOW_KEY
    from ideas.ideas.messages import IDEA_LINES_KEY
    stamped = _pay(item).get(IDEA_LINES_KEY)
    now = item.get(NOW_KEY) if isinstance(item.get(NOW_KEY), dict) else {}
    expiry = expiry_line(item)
    return [*(str(x) for x in (stamped if isinstance(stamped, list) else [])),
            *([expiry] if expiry else []),
            *([str(now["unproven"])] if now.get("unproven") else []),   # D-013: the type's proof, a line only
            *([str(now["near_plan_exit"])] if now.get("near_plan_exit") else [])]


def chase_reason(item: dict, lv: dict) -> str | None:
    """T-2690 (live 2 Nov: the chase check read N/A on every card; KEI bought +5.2% over its alert price): 'Premium
    already ran: alert price X, now Y (+z%; chase limit L%)' when the risk gate's premium_chase check FAILs (risk.yaml
    entry.max_premium_chase_percent, the one chase limit, judged on the live ask at read / approve time)."""
    check = _check(item, "premium_chase")
    if not check or check.get("status") != "FAIL":
        return None
    now_in, _ = live_prices(item)
    pct, limit = _num(check.get("value")), _num(check.get("limit"))
    parts = [f"alert price {_price(lv['entry'])}" if lv.get("entry") is not None else "alert price unknown"]
    if now_in is not None:
        parts.append(f"now {_price(now_in)}" + (f" ({pct:+.1f}%)" if pct is not None else ""))
    tail = f"; chase limit {limit:g}%" if limit is not None else ""
    return f"{_ran_word(item)} already ran: {', '.join(parts)}{tail}"


def _ran_word(item: dict) -> str:
    """T-2889: a stock card's chase is its share price, not a premium (the one premium_chase rule judges both)."""
    return "Premium" if kind_of(item) in QUOTED_KINDS else "Price"


# T-2690: the card's plain marker when it must look non-actionable in Ideas (greyed, no take wording)
NOT_ACTIONABLE = {"target_hit": "Target already hit", "against_market": "Against the market now", "missed": "Missed",
                  "near_exit": "Close to the plan exit", "chased": "Premium already ran",
                  "watch_card": "Watch card - no entry yet", "unreadable": "Not takeable",
                  "against_trend": "Contradicted by direction now", "against_day": "Not with the NIFTY day"}


def verdict(item: dict, lane: str) -> dict:
    """{desk_action, watch_reason | why_take, risk_1_lot} for one queue row in ``lane`` (a monitor queue lane).
    D-013: the backtest never blocks TAKE; the row carries ``backtest_advisory`` (its chip and plain line)."""
    return _judge(item, lane)[0]


def _judge(item: dict, lane: str, costs: dict | None = None) -> tuple[dict, str | None]:
    """(verdict, why group): the group (a NOT_READY_WORDS key, "take", or None for a row that is no setup) is the step
    of the one rule that decided the row; it is never sent with the row (T-2431: why_none counts it)."""
    out, group = _verdict(item, lane)
    if group in NOT_ACTIONABLE:   # T-2690: the Desk greys the card and names why in a few words
        out["not_actionable"] = (f"{_ran_word(item)} already ran" if group == "chased" else NOT_ACTIONABLE[group])
    if group == "watch_card":
        group = None   # a watch row is no setup (why_none)
    if (lines := idea_lines(item)):
        out["idea_lines"] = lines
    if (cost := plan_cost(item, costs)):
        out["idea_cost"] = cost
    from ideas.ideas.card_readiness import NOW_KEY
    now = item.get(NOW_KEY) if isinstance(item.get(NOW_KEY), dict) else {}
    if isinstance(now.get("levels"), dict) and now["levels"].get("stale"):   # T-2690: "levels are N min old"
        out["levels_age"] = now["levels"]["text"]
    if isinstance(now.get("nifty_day"), dict):   # T-2952: the card's verification line "With the NIFTY day: yes / no"
        day = now["nifty_day"]   # {ok, detail}: the Desk builds "yes / no / unknown" from ok (desk-rows niftyDayOf)
        out["nifty_day"] = {"ok": day.get("ok"), "detail": str(day.get("detail") or "")}
    if now.get("no_backtest_support"):   # T-2961: the card's visible line, whatever else holds it
        out["backtest_support"] = str(now["no_backtest_support"])
    status = str(item.get("status") or "").upper()
    if not item.get("test") and lane != "held" and status != "HELD_BACKTEST":
        out["backtest_advisory"] = backtest_advisory(item)
    return out, group


def _verdict(item: dict, lane: str) -> tuple[dict, str | None]:
    from ideas.ideas import paper_only
    pay, lv = _pay(item), levels_of(item)
    status = str(item.get("status") or "").upper()

    def watch(reason: str, group: str | None) -> tuple[dict, str | None]:
        return {"desk_action": WATCH, "watch_reason": reason}, group
    if item.get("test"):
        return watch("Test data: never a trade", None)
    if paper_only.applies(item):
        return watch(paper_only.reason(item), paper_only.group(item))
    if isinstance(pay.get(LANE_KEY), dict):   # T-3266: the options alert lane decides its own rows (four checks)
        return lane_verdict(item, pay[LANE_KEY], status)
    if lane == "watch":   # an index plan / watchlist row: information, no setup (never counted by why_none)
        return watch("Plan levels only: no entry yet", "watch_card")
    if lane == "notices":
        level = _num((pay.get("detail") or {}).get("level")) if isinstance(pay.get("detail"), dict) else None
        return watch(f"Entry not set yet: approaching its trigger{f' {_price(level)}' if level else ''}", "waiting")
    if isinstance(item.get("already_approved"), dict):
        at = _hhmm(item["already_approved"].get("approved_at"))
        return watch(f"Already approved{f' at {at}' if at else ''}: this is its update, not a second trade", "approved")
    if lane == "held" and isinstance(item.get("after_close"), dict) and item["after_close"].get("text"):
        return watch(str(item["after_close"]["text"]), "market_closed")   # T-2049: after the close, held idea on paper
    if (late := readiness_reason(item)) is not None:   # T-2689 / T-2690 / T-2692 alert-quality rules (fail closed)
        return watch(*late)
    # T-2261: a card stored HELD_BACKTEST before 29 Oct stays Watch only (history, never rewritten); D-013: the backtest
    # figure itself never blocks
    if lane == "held" or status == "HELD_BACKTEST":
        return watch(backtest_figure(item)[1], "backtest")
    if status != "PENDING_APPROVAL":
        return watch(f"Status {status.lower().replace('_', ' ') or 'unknown'}: not open", "not_open")
    if item.get("held_window_passed"):
        return watch(str(item["held_window_passed"]), "too_late")
    if (why := _window(item)) is not None:
        return watch(why, _window_group(item))
    if (why := near_exit_reason(item)) is not None:
        return watch(why, "near_exit")
    liquid, liq_words = liquidity_check(item)
    if not liquid:
        return watch(liq_words, "liquidity")
    if (why := chase_reason(item, lv)) is not None:   # T-2690: the premium already ran past the chase limit
        return watch(why, "chased")
    if (why := _gate(item)) is not None:
        return watch(why, "risk")
    if (why := _refused(item)) is not None:
        return watch(why, "risk")
    triggered, trig_words = _trigger(item, lv)
    if not triggered:
        return watch(trig_words, _trigger_group(item, lv))
    from ideas.ideas.card_readiness import NOW_KEY
    facts = item.get(NOW_KEY) if isinstance(item.get(NOW_KEY), dict) else {}
    proven = [str(facts["proven"])] if facts.get("proven") else []   # owner 5 Nov: the type's paper record first
    day = _day_words(facts["nifty_day"]) if isinstance(facts.get("nifty_day"), dict) else {}
    with_day = [str(day["text"])] if day.get("ok") is True else []   # T-2952
    out = {"desk_action": TAKE, "why_take": " · ".join([*proven, *with_day, "Risk checks pass",
                                                         liq_words, trig_words, "Inside the entry window"])}
    risk = risk_1_lot(item, lv)
    if risk is not None:
        out["risk_1_lot"] = risk
    return out, "take"


LANE_KEY = "option_lane"   # = ideas.ideas.option_lane.record.PAYLOAD_KEY (the lane's facts on its inbox rows)
LANE_GROUP = {"price": "no_price", "spread": "liquidity", "oi": "liquidity", "time": "too_late",
              "paper": "paper"}   # 17 Nov 2026: a lane source in paper mode (option_lane fire.PAPER, paper_only.LANE_GROUP)


def lane_verdict(item: dict, facts: dict, status: str, now: datetime | None = None) -> tuple[dict, str | None]:
    """T-3266 (owner 8 Nov 2026: four trading checks and nothing else): an options alert lane row is Ready to take while
    its check passed and its entry window is open; a refused row stays Watch with the check's words and quote.
    T-3842: and while its own signal still holds on closed candles (option_lane.signal_hold.desk_check: the level it
    broke, or its moving averages; a re-check that stopped or could not run is a data row, fails closed)."""
    words = str(facts.get("words") or "")
    label = str(facts.get("label") or "")
    if facts.get("state") == "MISSED":   # first seen too long after its candle: shown, never a late alert
        return {"desk_action": WATCH, "watch_reason": words}, "missed"
    if facts.get("check") != "passed":
        return {"desk_action": WATCH, "watch_reason": words}, LANE_GROUP.get(str(facts.get("failed_check")), "liquidity")
    if status != "PENDING_APPROVAL":
        return {"desk_action": WATCH, "watch_reason": f"Status {status.lower().replace('_', ' ') or 'unknown'}"}, "not_open"
    try:
        end = datetime.fromisoformat(str(facts.get("window_end")))
    except (TypeError, ValueError):
        return {"desk_action": WATCH, "watch_reason": "Entry window could not be read"}, "too_late"
    now = now or clk.now()
    if now >= end:
        return {"desk_action": WATCH, "watch_reason": f"Entry window closed {_hhmm(end.isoformat())}"}, "too_late"
    from ideas.ideas.option_lane import signal_hold
    if (gone := signal_hold.desk_check(item, facts, now)) is not None:   # T-3842: the signal's own condition, again
        return {"desk_action": WATCH, "watch_reason": gone[0]}, gone[1]
    if (live := _lane_live(item)) is not None:   # T-3489: the four checks judged again on this pass's live quote
        return {"desk_action": WATCH, "watch_reason": live[0]}, live[1]
    return {"desk_action": TAKE, "why_take": " · ".join(p for p in (words, label) if p)}, "take"


def _lane_live(item: dict) -> tuple[str, str] | None:
    """T-3489 (review 13 Nov: a lane row stayed TAKE on its firing-time quote for up to 30 min): (reason, why group) when
    THIS Desk pass's live quote no longer passes the lane's own price checks, else None. TAKE needs a fresh OK quote
    (card_annotation re-reads item["liquidity"] every pass; only liquidity.OK passes), the live premium strictly between
    the stop and T1, and the gate's premium_chase PASS on that quote (its age rule refuses a stale or future quote).
    Anything missing fails closed."""
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    if not q or q.get("verdict") != "OK":
        ok, why = liquidity_check(item)
        return (why if not ok else "No live quote this pass"), ("no_price" if not q or q.get("verdict") == "NO_QUOTE"
                                                                 else "liquidity")
    lv, sign = levels_of(item), sign_of(item)
    bid, ask, ltp = _num(q.get("bid")), _num(q.get("ask")), _num(q.get("ltp"))
    price = ltp if ltp else (round((bid + ask) / 2, 2) if bid and ask else None)
    if price is None or lv.get("stop") is None or lv.get("t1") is None:
        return "Live price or the alert's stop / T1 missing: not checked", "no_price"
    if sign * (price - lv["stop"]) <= 0:
        return f"Premium {_price(price)} is through the stop {_price(lv['stop'])}", "stopped"
    if sign * (price - lv["t1"]) >= 0:
        return f"Premium {_price(price)} already reached T1 {_price(lv['t1'])}", "target_hit"
    chase = _check(item, "premium_chase")
    if not chase or chase.get("status") != "PASS":
        if chase and chase.get("status") == "FAIL":
            return chase_reason(item, lv) or "Premium already ran", "chased"
        why = (chase or {}).get("reason") or "not judged on this pass"
        return f"Chase check not passed: {why}", "no_price"
    return None


def _day_words(day: dict) -> dict:
    """{ok, answer, detail, text} of a row's stored {ok, detail} NIFTY-day check (market_now.day_fact: one wording)."""
    from ideas.ideas.market_now import day_fact
    return day_fact(day.get("ok"), str(day.get("detail") or ""))


def stamp(lanes: dict[str, list[dict]], ready: dict[str, dict] | None = None,
          seen: list | None = None) -> list[dict]:
    """Stamp every queue row of ``lanes`` in place (desk_action and its fields; a WATCH row its paper block; a TAKE row
    its ready_since / ready_alert_key from ``ready`` {idea_id: {at, alert_key}}). Returns the TAKE rows. ``seen`` (T-2431): a list that receives (row, why
    group) for every stamped row, for why_none."""
    from ideas.risk_budget import load_costs
    costs = load_costs()   # T-3153: once per build (a parse and a hash per card would add up)
    checked = clk.now().isoformat()
    takes = []
    for lane in LANES:
        for item in lanes.get(lane) or []:
            if not isinstance(item, dict):
                continue
            for key in ("desk_action", "watch_reason", "why_take", "risk_1_lot", "ready_since", "ready_alert_key", "paper",
                        "backtest_advisory", "not_actionable", "levels_age", "nifty_day", "backtest_support",
                        "asset_lane", "idea_lines", "idea_cost", "lifecycle", "checked_at"):
                item.pop(key, None)
            out, group = _judge(item, lane, costs)
            item.update(out)
            if asset_lane(item) == INDEX_OPTION:   # T-2951: only the index rows say it (the Desk body stays in budget)
                item["asset_lane"] = INDEX_OPTION
            if seen is not None:
                seen.append((item, group))
            if item["desk_action"] == TAKE:
                hit = (ready or {}).get(str(_pay(item).get("idea_id") or ""))
                item["ready_since"] = hit["at"] if hit else None
                item["ready_alert_key"] = hit["alert_key"] if hit else None
                item["checked_at"] = checked   # T-3842: the time of this passing re-check ("checked 11:17")
                takes.append(item)
            elif (paper := paper_block(item)) is not None:
                item["paper"] = paper
    return takes


# T-3092 (owner decision 6 Nov 2026, docs/DECISIONS.md): an idea's alert always states its verification status in these
# words. It never silences the alert; the Desk's one rule above still decides what is Ready to take.
READY_WORDS = "Ready, verified"
NOT_VERIFIED = "Not verified: "
NO_LONGER_READY = "No longer ready: "
CHECKS_RUNNING = "live checks have not finished yet"
NO_CARD = "its card is no longer in Ideas"
CHECKS_UNREADABLE = "the live checks could not be read"
VERIFIED_ALERT_KINDS = ("IDEA", "NEW_IDEA", "ACTIVATED", READY_KIND)


SETTING_UP_WORDS = "Setting up, not ready yet"   # T-3549: the intake alert says it is not a "take it" alert


def intake_verification(item: dict) -> dict:
    """{ready, text, lifecycle} of a new entry row before its live checks ran (monitor pass): a reason stamped on the
    row, else that the checks have not finished. Never Ready: only the Desk's rule (READY_TO_TAKE) says that.
    T-3549: owner decision T-3092 stands (every new entry alerts at intake); its words say plainly that it is setting
    up and not ready (lifecycle SETTING_UP), so a later "not takeable" is never a reversal of a "take it"."""
    pay = _pay(item)
    late = readiness_reason(item)
    reason = ((late[0] if late else "")
              or ("held by the backtest" if pay.get("backtest_hold") is not None else "")
              or CHECKS_RUNNING)
    lines = idea_lines(item)
    return {"ready": False, "text": _with_lines(f"{NOT_VERIFIED}{reason.rstrip('.')}. {SETTING_UP_WORDS}", lines),
            "lifecycle": "SETTING_UP", **({"lines": lines} if lines else {})}


def _with_lines(status: str, lines: list[str]) -> str:
    """T-3110: the alert's one line of text: its plain lines first, its verification status last."""
    return ". ".join([*(x.rstrip(".") for x in lines), status])


def alert_verification(kind: str, row: dict | None, stored: dict | None) -> dict | None:
    """{ready, text} an idea alert shows now. ``row``: the idea's stamped Desk row (None: no card today), ``stored``:
    the alert's own detail.verification, whose lines it keeps (T-3110)."""
    if row is None:
        # T-3114: Ready is only ever said from a Desk row judged now (fails closed): no card, so no longer Ready
        if kind == READY_KIND or (isinstance(stored, dict) and stored.get("ready")):
            return {"ready": False, "text": f"{NO_LONGER_READY if kind == READY_KIND else NOT_VERIFIED}{NO_CARD}"}
        return stored if isinstance(stored, dict) and stored.get("text") else None
    lines = list(dict.fromkeys([*(stored.get("lines") or [] if isinstance(stored, dict) else []),
                                *(row.get("idea_lines") or [])]))
    if row.get("desk_action") == TAKE:
        return {"ready": True, "text": _with_lines(READY_WORDS, lines)}
    reason = str(row.get("watch_reason") or CHECKS_RUNNING)
    return {"ready": False, "text": _with_lines(f"{NO_LONGER_READY if kind == READY_KIND else NOT_VERIFIED}{reason}", lines)}


def lifecycle_verification(life: dict | None, stored: dict | None) -> dict | None:
    """T-3549: {ready, text} of an idea alert whose idea's alert was sent or has ended: the lifecycle's own line ("Was
    ready at 10:02. No longer takeable since 10:08: ...", "Ended 10:40: the stop was hit"), the alert's plain lines
    first. None while the idea is still confirming or setting up (the Desk row then speaks, as before)."""
    from ideas.alerts import lifecycle
    if not isinstance(life, dict) or life.get("state") not in (*lifecycle.SENT, *lifecycle.TERMINAL) or not life.get("words"):
        return None
    lines = list(stored.get("lines") or []) if isinstance(stored, dict) else []
    out = {"ready": life["state"] in lifecycle.TAKEABLE, "text": _with_lines(str(life["words"]), lines),
           "lifecycle": life["state"]}
    return {**out, "lines": lines} if lines else out


def stamp_alert_verification(alerts: list[dict], lanes: dict[str, list[dict]]) -> None:
    """T-3092: every idea alert of the feed says its idea's verification status now, from the Desk row just judged.
    T-3549: once the idea's alert was sent (or the idea ended) the lifecycle's line is the status: an update on the
    alert the user already has, never a silent change of its words."""
    rows = {str(_pay(item).get("idea_id")): item for lane in LANES for item in lanes.get(lane) or []
            if isinstance(item, dict) and _pay(item).get("idea_id")}
    from ideas.ideas import my_strategies
    for alert in alerts:
        kind = str(alert.get("event_type") or "").upper()
        if kind in VERIFIED_ALERT_KINDS and alert.get("idea_id"):
            stored = (alert.get("alert_detail") or {}).get("verification")
            said = lifecycle_verification(alert.get("lifecycle"), stored)
            row = rows.get(str(alert["idea_id"]))
            if said is not None and said["ready"] and (row is None or row.get("desk_action") != TAKE):
                said = None   # Ready is only ever said from a Desk row judged now (T-3114, fails closed)
            said = said or alert_verification(kind, row, stored)
            if said is not None:
                alert["verification"] = said
                name = my_strategies.name_in_lines(said.get("lines") or (stored or {}).get("lines"))
                if name is None and rows.get(str(alert["idea_id"])) is not None:
                    name = my_strategies.name_in_lines(rows[str(alert["idea_id"])].get("idea_lines"))
                if name:   # T-3144: the setup's name on the alert row
                    alert["my_strategy"] = name


def stamp_unverified(alerts: list[dict]) -> None:
    """T-3114: the stamping failed: every idea alert says so, never Ready (fails closed); the feed still loads."""
    for alert in alerts:
        if str(alert.get("event_type") or "").upper() in VERIFIED_ALERT_KINDS:
            alert["verification"] = {"ready": False, "text": f"{NOT_VERIFIED}{CHECKS_UNREADABLE}"}


def _alert_card(row: dict) -> dict:
    """T-3114: what the rail needs of an idea's Desk row, whatever its lane (view=alerts lists queue.items only): the card to
    open in Ideas and its "Entry · Stop · Risk 1 lot" line (lib/position-levels.js levelsOfItem / riskText)."""
    pay = _pay(row)
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    risk = row.get("risk_1_lot")
    from ideas.ideas.messages import EXIT_PLAN_PREFIX
    plan = next((str(x) for x in row.get("idea_lines") or [] if str(x).startswith(EXIT_PLAN_PREFIX)), None)   # owner 7 Nov: the alert states its exit and levels
    return {"event_id": row.get("event_id"), **({"plan_line": plan} if plan else {}),
            "payload": {"event_type": pay.get("event_type"), "price": pay.get("price"), "detail": {"stop": detail.get("stop")}},
            **({"risk_1_lot": {"text": risk["text"]}} if isinstance(risk, dict) and isinstance(risk.get("text"), str) else {}),
            **_record_of(row)}


def _record_of(row: dict) -> dict:
    """How past alerts of the idea's kind did (ideas/alert_record.py): the chips' words only, [] for "no record yet" (the
    full sentences are the Ideas card's chip title; the /monitor body keeps its T-566 size budget with 180 alerts).
    Nothing when the record could not be read. Never the alert's tier, rank or sound."""
    from ideas import alert_record
    got = alert_record.current_view(row)
    return {"record": [] if got["empty"] else [c["text"] for c in got["chips"]]} if got else {}


def stamp_idea_flow(alerts: list[dict], lanes: dict[str, list[dict]], exposure: dict[str, dict], flow: dict | None,
                    priority: dict[str, dict] | None = None) -> None:
    """T-3092 / T-3093: every card and idea alert states its direction exposure (information, never a gate); every idea
    alert carries its direction and rank for the flow control (alerts-fx applyFlow). ``flow``: alert_budget's idea_flow, None
    when alerts.yaml is invalid (no rank: the browser then rings every idea). Owner 12 Nov 2026: an alert whose idea's setup
    is on the night's paper priority list (``priority``, ideas/ideas/priority_list.py) carries ``priority`` {label, evidence}
    and the list's rank weight: it is shown first and always rings (alerts-fx applyFlow). Only an alert that was raised is
    stamped: priority never raises one, passes a quality check or approves anything."""
    from ideas.alerts import signal_groups
    from ideas.ideas import idea_rank
    from ideas.ideas.priority_list import entry_for
    signal_groups.stamp_feed(alerts)
    rows = {}
    for lane in LANES:
        for item in lanes.get(lane) or []:
            if isinstance(item, dict) and _pay(item).get("idea_id"):
                idea_id = str(_pay(item)["idea_id"])
                rows[idea_id] = item
                if idea_id in exposure:   # T-3114: its own key; item["exposure"] is the correlated-exposure block (card_risk)
                    item["direction_exposure"] = exposure[idea_id]["text"]
    for alert in alerts:
        idea_id = str(alert.get("idea_id") or "")
        if str(alert.get("event_type") or "").upper() not in VERIFIED_ALERT_KINDS or not idea_id:
            continue
        fact = exposure.get(idea_id)
        if fact is not None:
            alert["direction_exposure"], alert["direction"] = fact["text"], fact["direction"]
        else:
            suffix = str(alert.get("tradingsymbol") or "").upper()[-2:]
            alert["direction"] = {"CE": "bullish", "PE": "bearish"}.get(suffix)
        row = rows.get(idea_id)
        if row is not None:
            alert["card"] = _alert_card(row)
        listed = entry_for(row, priority)
        if listed:
            alert["priority"] = {"label": listed["label"], "evidence": listed["evidence"]}
        fired = (alert.get("alert_detail") or {}).get("fired") or {}   # as stamped when it fired, when no card is listed
        stamp = (idea_rank.fired_stamp(row, row.get("event_at") or alert.get("event_at"), "action", flow,
                                       verified=row.get("desk_action") == TAKE, priority=bool(listed))
                 if flow is not None and row is not None else fired)
        if stamp.get("rank") is not None:
            alert["rank"] = stamp["rank"]
        cost = (row or {}).get("idea_cost") or fired.get("cost")
        if cost:
            alert["idea_cost"] = cost
        if stamp.get("note"):
            alert["order_note"] = stamp["note"]


def _fired_stamp(item: dict, now: datetime) -> dict:
    """T-3092: the READY_TO_TAKE alert's tier and rank when it fires (alerts.yaml invalid: the tier alone)."""
    from ideas import alert_budget
    from ideas.ideas.idea_rank import fired_detail
    try:
        flow = alert_budget.load_config()["idea_flow"]
    except alert_budget.AlertConfigError:
        flow = None
    return fired_detail(item, item.get("event_at") or now, "action", flow, verified=True)


def fact_of(item: dict, now: datetime, track: dict | None = None):
    """The one alert service fact of a TAKE row: READY_TO_TAKE, one per idea, IST session and lifecycle episode (its
    producer_ref is per idea and session, so a repeat report is a DUPLICATE and the transition sounds once).
    T-3554: a later episode (``track`` episode >= 2: the setup qualified again after its alert stopped holding) is a NEW
    alert of its own (its own subject and ref), linked to the previous one and saying so: never the old alert revived."""
    from ideas.alerts import lifecycle
    from ideas.alerts.model import Fact
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    idea_id = str(pay.get("idea_id"))
    session = now.astimezone(IST).date().isoformat()
    name = contract.get("display_name") or contract.get("label") or contract.get("tradingsymbol") or pay.get("symbol") or item.get("symbol")
    episode = int((track or {}).get("episode") or 1)
    detail = {"why_take": item.get("why_take"), "event_id": item.get("event_id"), "label": name,
              "verification": {"ready": True, "text": READY_WORDS}, "fired": _fired_stamp(item, now)}
    subject, ref, title = f"idea:{idea_id}", f"ready:{idea_id}:{session}", f"Ready to take: {name}"
    if episode > 1:
        again = lifecycle.again_words(track)
        subject, ref = f"{subject}:episode:{episode}", f"{ref}:{episode}"
        title = f"{lifecycle.READY_AGAIN}: {name} ({again})"
        detail["episode"] = {"number": episode, "previous_alert_id": track.get("prev_alert_id"),
                             "first_at": track.get("first_sent_at"), "words": f"{lifecycle.READY_AGAIN}: {again}"}
    return Fact(kind=READY_KIND, subject=subject, severity="action", producer=PRODUCER, producer_ref=ref, at=now,
                symbol=pay.get("symbol") or item.get("symbol"), title=title, category=item.get("category"),
                idea_id=idea_id, tradingsymbol=contract.get("tradingsymbol"), detail=detail)


# T-3554: a failing Desk pass whose check could not run on its data (no live quote, an unjudged or stale quote, the
# readiness rules unreadable) is DATA_UNAVAILABLE in the alert lifecycle, never NO_LONGER_TAKEABLE
DATA_GROUPS = ("no_price", "unreadable", "signal_unchecked")   # T-3842: = option_lane.signal_hold.UNCHECKED_GROUP


def data_fault(item: dict, group: str | None) -> bool:
    """True when this WATCH row's reason is missing or unusable data, not the setup: its why group is a data group, or
    its liquidity step failed for want of a quote (NO_QUOTE, a missing or unknown verdict; a cash row with no live
    price). A THIN quote is the market's answer, so it is a setup failure."""
    if group in DATA_GROUPS:
        return True
    if group != "liquidity":
        return False
    if kind_of(item) not in QUOTED_KINDS:
        eq = item.get("equity_quote") if isinstance(item.get("equity_quote"), dict) else {}
        return not _num(eq.get("ltp"))
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    return not q or q.get("verdict") not in ("OK", "THIN")


def sent_evidence(item: dict, track: dict, now: datetime, cfg: dict) -> dict:
    """T-3554: what the user was told a READY alert rests on, stored once with the alert (alert_sent_messages): the
    checks that passed, the judged quote and its time, the contract (and legs), the strategy and rule version, the
    confirmation it held through and how long it is valid. Read from the stamped Desk row; nothing is computed anew."""
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    lane = pay.get(LANE_KEY) if isinstance(pay.get(LANE_KEY), dict) else {}
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else {}
    gate = item.get("risk_gate") if isinstance(item.get("risk_gate"), dict) else {}
    checks = [{"name": str(c.get("name")), "status": c.get("status"), "reason": c.get("reason")}
              for c in gate.get("checks") or [] if isinstance(c, dict) and c.get("status") == "PASS"]
    lv = levels_of(item)
    keys = ("tradingsymbol", "display_name", "instrument_token", "exchange", "expiry", "strike", "option_type",
            "lot_size", "tick_size")
    return {
        "why_take": [p for p in str(item.get("why_take") or "").split(" · ") if p],
        "checks_passed": checks,
        "quote": {k: q.get(k) for k in ("verdict", "bid", "ask", "ltp", "spread_pct", "oi_lots", "volume_lots",
                                        "as_of", "source") if q.get(k) is not None},
        "equity_quote": ({k: v for k, v in item["equity_quote"].items() if k in ("ltp", "as_of", "source")}
                         if isinstance(item.get("equity_quote"), dict) else None),
        "levels": {"entry": lv["entry"], "stop": lv["stop"], "targets": detail.get("targets") or [],
                   "t1": lv["t1"]},
        "contract": {k: contract.get(k) for k in keys if contract.get(k) is not None},
        "legs": pay.get("legs") if isinstance(pay.get("legs"), list) else None,
        "strategy": {"family": pay.get("family") or item.get("family"),
                     "rule_version": item.get("rule_version") or pay.get("rule_version"),
                     "source": lane.get("source"), "my_strategy": detail.get("my_strategy") or None,
                     "lines": item.get("idea_lines") or pay.get("idea_lines") or None},
        "confirmation": {"passes": track.get("passes"), "ok_since": track.get("ok_since"), "confirmed_at": now.isoformat(),
                         "confirm_passes": cfg.get("confirm_passes"), "confirm_seconds": cfg.get("confirm_seconds")},
        "valid_until": lane.get("window_end") or detail.get("valid_until") or None,
        "valid_until_basis": "entry window" if lane.get("window_end") else (
            "idea" if detail.get("valid_until") else None),
        "decision_support": "Decision support only: no order was or will be placed, modified or cancelled.",
        # T-3611 step 5: what the alert's news context reads (ideas/alerts/news_context.py): its instrument, its side and
        # core's event window as the card had it when sent (a scheduled event before expiry / within the hold)
        "underlying": pay.get("symbol") or contract.get("underlying") or item.get("symbol"),
        "direction": _direction_of(pay, contract),
        "event_window": _event_window(item),
    }


def _direction_of(pay: dict, contract: dict) -> int | None:
    """+1 bullish / -1 bearish / None of the idea (direction_arbiter.direction; an option idea without a side is a
    bought option, as the level check reads it). A multi-leg idea has no one side: None."""
    from ideas.ideas.direction_arbiter import direction
    if isinstance(pay.get("legs"), list) and pay["legs"]:
        return None
    kind = "OPTION" if contract.get("option_type") else str(pay.get("kind") or "").upper() or None
    side = str(pay.get("side") or "").upper()
    side = side if side in ("BUY", "SELL") else "BUY" if kind == "OPTION" else None
    return direction(kind, side, contract)


def _event_window(item: dict) -> dict | None:
    """The card's event annotation as it was when sent (event_check.for_card's state, detail and window)."""
    check = item.get("event_check") if isinstance(item.get("event_check"), dict) else None
    if check is None:
        return None
    return {k: check.get(k) for k in ("state", "flag", "detail", "window") if check.get(k) is not None}


# T-2431 (owner 30 Oct 2026): why no card is Ready to take, counted by the step of the one rule above that stopped each
# of today's setups. The ONE place these groups are put in words (T-1474: plain words, no codes); equal counts are
# listed in this order.
NOT_READY_WORDS = {
    "backtest": "held by the backtest", "paper_only": "paper only (options are being rebuilt)",
    "paper": "on paper (the rule is measured before it alerts)",
    "near_exit": "too close to the plan exit", "approved": "already approved", "not_open": "no longer open",
    "too_late": "too late to enter", "market_closed": "market closed", "expiry": "contract expiring",
    "liquidity": "failed liquidity", "risk": "failed a risk check", "no_price": "no live price",
    "stopped": "already through the stop", "waiting": "entry not reached yet",
    "against_market": "against the market now", "missed": "missed (arrived late)", "chased": "premium already ran",
    "target_hit": "target already hit",
    "unreadable": "readiness rules unreadable",
    "against_trend": "contradicted by direction now", "against_day": "not with the NIFTY day",
    "ended": "alerted and already ended", "no_contract": "no contract or levels",
    "not_sent": "decided but not sent (did not hold on the re-check)",
    "signal_failed": "its own signal no longer holds", "signal_unchecked": "its own signal not re-checked",   # T-3842
}
# T-3405: a lane trigger with no row in the queue now, by its logged decision (an alert's row lapses when its idea ends)
LANE_STATE_GROUP = {"ALERTED": "ended", "MISSED": "missed", "NO_CONTRACT": "no_contract", "NO_LEVELS": "no_contract"}
NOT_SENT_GROUP = "not_sent"   # review A F-1: an ALERTED decision held for confirmation that ended never sent


def _held_unsent(t: dict) -> bool:
    """A lane trigger decided ALERTED whose held alert ended never sent (record.session_setups: sent / held)."""
    return t.get("state") == "ALERTED" and t.get("sent") is False and t.get("held") == "NOT_CONFIRMED"


def lane_setups(triggers: list | None, seen: list) -> list:
    """T-3405 (live 12 Nov: 'No setups today yet' while 6 My strategy signals had fired): the options lane's triggers of
    the session (record.session_setups: My strategy, index and watchlist alerts, and those not alerted for a trading
    check) that have no row among ``seen``, as (row, why group) pairs for why_none. The queue holds only rows still
    open, so an alert whose idea ended and a not-alerted row were never counted."""
    shown = {item.get("event_id") for item, _group in seen if isinstance(item, dict)}
    out = []
    for t in triggers or []:
        if t.get("event_id") and t["event_id"] in shown:
            continue
        group = (NOT_SENT_GROUP if _held_unsent(t) else LANE_STATE_GROUP.get(str(t.get("state")))
                 or LANE_GROUP.get(str(t.get("failed_check")), "liquidity"))
        out.append(({"category": "OPTION_IDEA", "symbol": t.get("symbol"), "event_at": t.get("bar_close_at"),
                     "event_id": t.get("event_id"), LANE_ROW_KEY: _lane_row(t)}, group))
    return out


LANE_ROW_KEY = "lane_row"
LANE_STATE_WORD = {"ALERTED": "Ended", "MISSED": "Missed", "REFUSED": "Not alerted", "NO_CONTRACT": "Not alerted",
                   "NO_LEVELS": "Not alerted"}


def _lane_row(t: dict) -> dict:
    """T-3472 (owner 13 Nov 2026: "index and stock options shows 0 since long time"): the facts the Desk shows for a lane
    trigger that has no queue row (an alert whose idea ended, a missed or refused one): what, when, and its own words."""
    state = str(t.get("state") or "")
    words = str(t.get("words") or "")
    status = LANE_STATE_WORD.get(state, "Not alerted")
    if state == "ALERTED" and t.get("sent") is False:
        # review A F-1 (P0): decided at the close, held for the confirmation step, never sent: never "Alert sent"
        decided_at = _hhmm(t.get("fired_at") or t.get("bar_close_at")) or "the close"
        if t.get("held") == "NOT_CONFIRMED":
            why = str(t.get("held_reason") or "").strip().rstrip(".") or "it did not hold on the re-check"
            status, words = "Not alerted", f"Decided at {decided_at}, not sent: {why}"
        else:
            status, words = "Confirming", f"Decided at {decided_at}, not sent yet: confirming on a fresh quote"
    elif state == "ALERTED":
        words = f"Alerted; the idea has ended. {words}".strip()
    elif t.get("failed_check") == "paper":   # 17 Nov 2026: a lane source in paper mode: recorded, never alerted
        status = "Paper"
    from ideas.ideas.option_lane.agree import MY_STRATEGY, rule_name, strategy_names
    mine = t.get("source") == MY_STRATEGY
    return {"trigger_id": t.get("trigger_id"), "symbol": t.get("symbol"), "tradingsymbol": t.get("tradingsymbol"),
            "side": t.get("side"), "status": status, "words": words,
            "at": t.get("bar_close_at"), "idea_id": t.get("idea_id"),
            # T-4054: the rule's plain name: one card per contract names the rules that fired on it
            "rule": rule_name(t.get("source"), t.get("family"), strategy_names() if mine else None)}


def _row_day(item: dict):
    """The IST date of a row's event (event_at, else received_at); None when it has neither."""
    for key in ("event_at", "received_at"):
        try:
            return datetime.fromisoformat(str(item.get(key)).replace("Z", "+00:00")).astimezone(IST).date()
        except (TypeError, ValueError):
            continue
    return None


def why_none(seen: list, now: datetime, lane: list | None = None) -> dict:
    """{setups, ready, counts [{reason, count}], text}: today's setups (the IST session date of ``now``, from
    ideas.clock) of every segment, counted by why group from ``seen`` (stamp). A row with no group (test data,
    an index plan) is no setup; one card per idea is already the queue's rule. ``text`` is the one plain line ("12
    setups today: 9 held by the backtest, 2 too late to enter, 1 failed liquidity"; "No setups today yet." when there
    were none). The Desk shows it only while nothing is Ready to take. ``lane`` (T-3405): the session's options lane
    triggers (record.session_setups); those with no queue row are counted too (lane_setups)."""
    today = now.astimezone(IST).date()
    todays = [(item, group) for item, group in [*seen, *lane_setups(lane, seen)]
              if group is not None and _row_day(item) == today]
    out = _why_none_of(todays)
    # T-2951: the same count per asset lane (index options first), so the index ideas' reasons are never buried
    lanes = {}
    for lane in ASSET_LANES:
        rows = [(item, group) for item, group in todays if (item.get("asset_lane") or asset_lane(item)) == lane]
        if rows:
            lanes[lane] = {**_why_none_of(rows), "label": ASSET_LANE_WORDS[lane]}
    out["by_lane"] = lanes
    # T-3472: today's lane setups with no queue row, for the Desk's info rows under the option buttons
    rows = [item[LANE_ROW_KEY] for item, _group in todays if isinstance(item.get(LANE_ROW_KEY), dict)]
    if rows:
        out["lane_rows"] = sorted(rows, key=lambda r: str(r.get("at") or ""), reverse=True)   # newest first; a session has a few dozen
    return out




def _why_none_of(rows: list) -> dict:
    """``why_none``'s count of (row, group) pairs already cut to today's setups."""
    tally: dict[str, int] = {}
    ready = 0
    for _item, group in rows:
        if group == "take":
            ready += 1
        else:
            tally[group] = tally.get(group, 0) + 1
    setups = ready + sum(tally.values())
    if not setups:
        return {"setups": 0, "ready": 0, "counts": [], "text": "No setups today yet."}
    order = list(NOT_READY_WORDS)
    counts = [{"reason": NOT_READY_WORDS[g], "count": n}
              for g, n in sorted(tally.items(), key=lambda kv: (-kv[1], order.index(kv[0])))]
    parts = ([f"{ready} ready to take"] if ready else []) + [f"{c['count']} {c['reason']}" for c in counts]
    return {"setups": setups, "ready": ready, "counts": counts,
            "text": f"{setups} setup{'' if setups == 1 else 's'} today: {', '.join(parts)}"}
