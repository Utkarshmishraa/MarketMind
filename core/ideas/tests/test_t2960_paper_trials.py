"""T-2960 / T-2965 / T-2782 (owner 5 Nov 2026 16:10: no shadow mode): pre-registered forward paper trials run on the live
index bars as visible paper ideas (ideas/ideas/paper_trials.py): each trade is its own idea of the trial's family,
stored with notify off (reason paper_trial), so it is shown under Being tested on paper and is never Ready to take. T-3110
(owner 6 Nov 2026): it also raises an alert labelled PAPER TRIAL, never approvable.

Fails on the old code: there was no paper_trials module, the notification budget notified every option idea it had a
slot for, and nothing turned a pre-registered research rule into a live paper idea. Fixed clock and fixture bars only
(every price SIMULATED); no Kite, no network, no orders."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from ideas.ideas import paper_trials as pt
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from ideas.ideas.policy import apply_notification_budget
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import contract_payload

DAY = date(2026, 11, 6)        # Fri, an NSE trading session (regular hours, plan exit 15:15)
PREV = date(2026, 11, 5)
ORB, GAP, ST = pt.TRIALS
PARAMS = load_params()


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST)


def minute_bars(day: date, closes: list[float], start: float) -> list[Bar]:
    """1-minute bars from 09:15, open = the previous close, high / low 1 point beyond (SIMULATED)."""
    out, prev = [], start
    for m, c in enumerate(closes):
        out.append(Bar(at(day, 9, 15) + timedelta(minutes=m), prev, max(prev, c) + 1, min(prev, c) - 1, c, 0))
        prev = c
    return out


def option_bars(index: list[Bar], strike_spot: float, base: float = 100.0) -> list[Bar]:
    """The CE premium moving by 0.5 per index point (SIMULATED)."""
    return [Bar(b.ts, base + 0.5 * (b.open - strike_spot), base + 0.5 * (b.high - strike_spot),
                base + 0.5 * (b.low - strike_spot), base + 0.5 * (b.close - strike_spot), 10) for b in index]


def contracts(root: str, strikes, kind: str = "CE") -> list[Contract]:
    near, far = date(2026, 11, 10), date(2026, 11, 17)
    out = [Contract(f"{root}26N10{s}{k}", 100000 + s, root, near, float(s), k, 75) for s in strikes for k in ("CE", "PE")]
    out += [Contract(f"{root}26N17{s}{k}", 200000 + s, root, far, float(s), k, 75) for s in strikes for k in ("CE", "PE")]
    return out


def orb_day(minutes: int) -> list[Bar]:
    """NIFTY: up 0.7 a minute for the opening hour (range ~23999-24042), up 2 a minute to 11:35, then down 3 a minute."""
    closes, c = [], 24000.0
    for m in range(minutes):
        c = 24000 + 0.7 * m if m < 60 else (c + 2 if m <= 140 else c - 3)
        closes.append(round(c, 2))
    return minute_bars(DAY, closes, 24000.0)


def run(trial, one: list[Bar], now: datetime, chain, option=None, prev_low=None, history=None, nifty=None):
    p = pt.params_of(trial)
    day = pt.five_minute(one, now)
    closed = [b for b in one if b.ts + timedelta(minutes=1) <= now]

    def first_open(start):
        inside = [b for b in closed if start <= b.ts < start + pt.STEP]
        return inside[0].open if inside else None
    pl, why = pt.plan(trial, p, PARAMS, day, first_open, chain, now, nifty=nifty if nifty is not None else day,
                      prev_low=prev_low, history=history)
    if pl is None:
        return None, why, None
    series = option(pl.contract) if option else []
    idea, why = pt.idea_of(pl, p, PARAMS, day, [b for b in series if b.ts + timedelta(minutes=1) <= now],
                           contract_payload)
    return idea, why, pl


# ── the pre-registrations ─────────────────────────────────────────────────────────────────────────────────────────
def test_each_trial_reads_its_committed_preregistration_and_refuses_a_changed_one(tmp_path):
    for trial in pt.TRIALS:
        p = pt.params_of(trial)
        assert p["entry_until_minutes_before_exit"] == 45 and p["min_days_to_expiry"] == 2, trial.ticket
        changed = tmp_path / trial.prereg
        changed.write_text((pt.STUDIES / trial.prereg).read_text(encoding="utf-8").replace('"option_delta": 0.5',
                                                                                          '"option_delta": 0.6'),
                           encoding="utf-8")
        with pytest.raises(ValueError, match="not the pre-registered"):
            pt.params_of(trial, tmp_path)
    assert {t.family for t in pt.TRIALS} == {"TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30"}


def test_a_crlf_checkout_of_the_file_still_matches(tmp_path):
    raw = (pt.STUDIES / ORB.prereg).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    (tmp_path / ORB.prereg).write_bytes(raw)
    pt._read.cache_clear()
    assert pt.params_of(ORB, tmp_path)["or_minutes"] == 60


# ── T-2960: NIFTY ORB(60) + NIFTY day + chop filter + 1 R trail ───────────────────────────────────────────────────
def test_orb_trial_opens_a_paper_idea_at_the_next_open_and_trails_to_cost():
    one = orb_day(200)
    chain = contracts("NIFTY", range(23900, 24300, 50))
    option = lambda c: option_bars(one, 24071.0)   # noqa: E731
    idea, why, pl = run(ORB, one, at(DAY, 11, 0), chain, option)
    assert why == "" and idea is not None
    assert pl.signal.side == 1 and DAY == idea.opened_session
    assert idea.entry_at == at(DAY, 10, 30)                   # the first 15-minute close above the range: 10:30
    assert pl.contract.strike == 24050 and pl.contract.expiry == date(2026, 11, 10)   # ATM, nearest >= 2 days
    assert (idea.family, idea.symbol, idea.kind, idea.side) == ("TRIAL_NIFTY_ORB60", "NIFTY", "OPTION", "BUY")
    assert idea.notify is False and idea.silent_reasons["*"] == {"reason": "paper_trial", "cap": None, "ticket": "T-2960"}
    assert [e.type for e in idea.events] == ["NEW_IDEA"] and idea.status == "ACTIVE"
    assert idea.reasons[0].startswith("PAPER TRIAL T-2960") and "never Ready to take" in idea.reasons[0]
    assert idea.stop < idea.entry < idea.targets[0]
    # later: the best close passed 1 R, the stop moved to the entry, then the fall hit it
    idea, _, _ = run(ORB, one, at(DAY, 13, 30), chain, option)
    types = [e.type for e in idea.events]
    assert types[0] == "NEW_IDEA" and "STOP_TRAILED" in types and types[-1] == "TRAILING_STOP_HIT"
    assert idea.status == "CLOSED"
    trailed = next(e for e in idea.events if e.type == "STOP_TRAILED")
    assert trailed.detail["index_stop"] == pytest.approx(pl.entry)    # 1 R reached: stop at entry + 0 R


def test_orb_trial_ids_and_events_are_the_same_on_every_pass():
    one = orb_day(200)
    chain = contracts("NIFTY", range(23900, 24300, 50))
    option = lambda c: option_bars(one, 24071.0)   # noqa: E731
    early, _, _ = run(ORB, one, at(DAY, 11, 40), chain, option)
    late, _, _ = run(ORB, one, at(DAY, 13, 30), chain, option)
    assert early.idea_id == late.idea_id
    assert [e.event_id for e in early.events] == [e.event_id for e in late.events][:len(early.events)]


def test_orb_trial_needs_the_nifty_day_and_a_trending_session():
    one = orb_day(120)
    chain = contracts("NIFTY", range(23900, 24300, 50))
    falling_nifty = pt.five_minute(minute_bars(DAY, [24000 - 0.5 * m for m in range(120)], 24000.0), at(DAY, 11, 0))
    idea, why, _ = run(ORB, one, at(DAY, 11, 0), chain, nifty=falling_nifty)
    assert idea is None and why == "first close beyond the range not with the NIFTY day"
    # a choppy session: big swings both ways, then a small close above the range
    zig = [24000 + (30 if m % 2 else -30) for m in range(60)] + [24000 + (30 if m % 2 else -30) + 0.9 * m
                                                                 for m in range(60, 120)]
    idea, why, _ = run(ORB, minute_bars(DAY, zig, 24000.0), at(DAY, 11, 0), chain)
    assert idea is None and why in ("first close beyond the range on a choppy session",
                                    "first close beyond the range not with the NIFTY day")


def test_no_trial_trade_before_its_entry_bar_or_without_an_option_price():
    one = orb_day(76)
    chain = contracts("NIFTY", range(23900, 24300, 50))
    idea, why, _ = run(ORB, one, at(DAY, 10, 30), chain)        # the signal closed, the entry minute has not
    assert idea is None and why == "waiting for the entry bar"
    idea, why, _ = run(ORB, one, at(DAY, 10, 31), chain, option=lambda c: [])
    assert idea is None and why == "the option has no traded price in the entry slot yet"


# ── T-2965: gap-down NIFTY continuation ──────────────────────────────────────────────────────────────────────────
def gap_day(minutes: int) -> list[Bar]:
    """Opens 24000 (below the previous low 24100); a flat opening half hour, then down 2 a minute."""
    closes = [24000 + (5 if m % 2 else -5) for m in range(30)] + [23995 - 2 * (m - 29) for m in range(30, minutes)]
    return minute_bars(DAY, closes, 24000.0)


def test_gap_down_trial_buys_the_pe_below_the_range_and_books_2r():
    one = gap_day(120)
    chain = contracts("NIFTY", range(23700, 24200, 50))
    put = lambda c: [Bar(b.ts, 100 - 0.5 * (b.open - 23960), 100 - 0.5 * (b.low - 23960), 100 - 0.5 * (b.high - 23960),   # noqa: E731
                         100 - 0.5 * (b.close - 23960), 10) for b in one]
    idea, why, pl = run(GAP, one, at(DAY, 11, 15), chain, put, prev_low=24100.0)
    assert why == "" and pl.signal.side == -1 and pl.contract.option_type == "PE"
    assert idea.family == "TRIAL_NIFTY_GAPDOWN_GO" and idea.silent_reasons["*"]["ticket"] == "T-2965"
    assert idea.entry_at == at(DAY, 9, 50)                       # the first 5-minute close below the range: 09:50
    assert [e.type for e in idea.events][-1] == "TARGET_1_HIT" and idea.status == "CLOSED"
    assert idea.events[-1].detail["final"] is True
    assert "gap down" in idea.reasons[1]


def test_gap_down_trial_does_nothing_on_a_normal_day():
    idea, why, _ = run(GAP, gap_day(80), at(DAY, 10, 30), contracts("NIFTY", range(23700, 24200, 50)),
                       prev_low=23900.0)
    assert idea is None and why == "not a gap-down session"


def test_trials_flatten_by_the_plan_exit():
    one = gap_day(375)
    chain = contracts("NIFTY", range(23000, 24200, 50))
    # a 2 R target out of reach: no target, the stop never hit -> flat at the close of the bar ending 15:15
    p = dict(pt.params_of(GAP), target_r=50.0)
    day = pt.five_minute(one, at(DAY, 15, 30))
    sig, _ = pt.gap_down_signal(day, 24100.0, p, pt.times_of(DAY, p, PARAMS))
    w = pt.walk(day, sig, day[sig.i + 1].open, p, at(DAY, 15, 15))
    assert w.steps[-1][:2] == ("TIME_EXIT", at(DAY, 15, 15))


# ── T-2782: NIFTY BANK Supertrend(7,4) 30m ───────────────────────────────────────────────────────────────────────
def test_supertrend_trial_signals_the_first_flip_inside_the_window_and_exits_on_the_opposite_flip():
    history = []
    for k, d in enumerate((date(2026, 11, 3), date(2026, 11, 4), PREV)):   # three falling sessions
        start = 52000 - 600 * k
        history.append(pt.five_minute(minute_bars(d, [start - 1.6 * m for m in range(375)], start),
                                      at(d, 15, 30)))
    # today: a strong rise to 13:00, then a hard fall
    closes = [50200 + 4 * m for m in range(225)] + [50200 + 4 * 224 - 9 * (m - 224) for m in range(225, 375)]
    day = pt.five_minute(minute_bars(DAY, closes, 50200.0), at(DAY, 15, 30))
    p = pt.params_of(ST)
    times = pt.times_of(DAY, p, PARAMS)
    sig, why = pt.supertrend_signal(history, day, p, times)
    assert why == "" and sig.side == 1
    close = day[sig.i].ts + pt.STEP
    assert times[0] <= close <= times[1]
    assert sig.exits and min(sig.exits) > sig.i                  # the later flip down is the exit
    w = pt.walk(day, sig, day[sig.i + 1].open, p, at(DAY, 15, 15))
    assert w.steps[-1][0] in ("SIGNAL_EXIT", "STOP_HIT")


# ── never an alert ──────────────────────────────────────────────────────────────────────────────────────────────
def test_the_notification_budget_never_notifies_a_trial_idea():
    one = orb_day(120)
    idea, _, _ = run(ORB, one, at(DAY, 11, 0), contracts("NIFTY", range(23900, 24300, 50)),
                     lambda c: option_bars(one, 24071.0))
    idea.notify = True
    idea.silent_reasons.clear()
    apply_notification_budget([idea], PARAMS)
    assert idea.notify is False and idea.silent_reasons["*"]["reason"] == "paper_trial"


def test_a_saved_trial_idea_is_stored_as_before_and_its_only_inbox_row_is_a_labelled_alert(tmp_path):
    from ideas.ideas.store import IdeaStore
    one = orb_day(120)
    idea, _, _ = run(ORB, one, at(DAY, 11, 0), contracts("NIFTY", range(23900, 24300, 50)),
                     lambda c: option_bars(one, 24071.0))
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    routed = store.save_ideas([idea], detected_at=at(DAY, 11, 0), live_session=DAY)
    assert [r["status"] for r in routed] == ["ALERT_ONLY"] and "PAPER TRIAL" in routed[0]["title"]   # T-3110
    rows = store.ideas(None, 50, DAY.isoformat(), False, 0, "full")
    assert [(r["idea_id"], r["family"], r["notify"]) for r in rows] == [(idea.idea_id, "TRIAL_NIFTY_ORB60", False)]
    with store.connect() as conn:
        logged = conn.execute("SELECT shown, reason FROM idea_notify_log").fetchall()
    assert [tuple(r) for r in logged] == [(0, "paper_trial")]


def test_the_paper_ledger_records_a_closed_trial_idea_under_its_own_type(tmp_path):
    """T-2782 test line: the paper ledger records it (the record the owner's proof rule reads); never ready to take."""
    from ideas import paper_ledger as pl
    from ideas.ideas.store import IdeaStore
    from option_charges import load_costs
    one = orb_day(200)
    idea, _, _ = run(ORB, one, at(DAY, 13, 30), contracts("NIFTY", range(23900, 24300, 50)),
                     lambda c: option_bars(one, 24071.0))
    assert idea.status == "CLOSED"
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    store.save_ideas([idea], detected_at=at(DAY, 13, 30), live_session=DAY)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(store, ledger, DAY, load_costs(), tape_roots=[])
    with ledger.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger")]
    assert [(r["idea_id"], r["family"], r["provenance"], r["status"]) for r in rows] == [
        (idea.idea_id, "TRIAL_NIFTY_ORB60", "LIVE", "CLOSED")]
    assert rows[0]["net_r"] is not None


def test_the_fast_pass_step_saves_the_trial_ideas_through_the_one_commit():
    """IdeasService._paper_trials on the bars the pass holds: plans, fetches the chosen contract's bars, commits."""
    import asyncio
    from types import SimpleNamespace

    from ideas.ideas import service
    one = orb_day(120)
    chain = contracts("NIFTY", range(23900, 24300, 50))
    nifty = SimpleNamespace(symbol="NIFTY 50", token=256265, root="NIFTY")
    committed, fetched = [], []

    class Cache:
        def bars(self, token, interval, start):
            if token == nifty.token and interval == "1m":
                return one
            return option_bars(one, 24071.0) if token == 100000 + 24050 and interval == "1m" else []

    async def prefetch(requests, now, urgent, deadline=None):
        fetched.extend(requests)
        return [True] * len(requests)

    async def lease(picks, params):
        return None

    async def commit(ideas, now, params, bars_for=None):
        committed.extend(ideas)
        return len(ideas)

    async def tape(chosen):      # T-2981: the quote read itself is test_t2981_trial_recorded_fills.py
        return {}

    fake = SimpleNamespace(cache=Cache(), _prefetch=prefetch, _lease_picks=lease, _commit=commit, state={},
                           _tape_trial_quotes=tape, _prev_context=lambda symbol, today: SimpleNamespace(low=23000.0))
    saved = asyncio.run(service.IdeasService._paper_trials(fake, at(DAY, 11, 0), [nifty], {"NIFTY": chain},
                                                         at(DAY, 9, 15), 1e18, PARAMS, None))
    assert saved == 1 and [i.family for i in committed] == ["TRIAL_NIFTY_ORB60"]
    assert committed[0].notify is False
    assert [r[0] for r in fetched] == [100000 + 24050]          # the chosen contract's 1-minute bars
    trials = fake.state["paper_trials"]["trials"]
    assert trials["T-2960"] == "open" and trials["T-2965"] == "not a gap-down session"
    assert "is not an index followed today" in trials["T-2782"]  # NIFTY BANK not among this pass's targets
    # the next pass with nothing new commits nothing (no whole-day save every minute)
    again = asyncio.run(service.IdeasService._paper_trials(fake, at(DAY, 11, 1), [nifty], {"NIFTY": chain},
                                                         at(DAY, 9, 15), 1e18, PARAMS, None))
    assert again == 0 and len(committed) == 1


def test_the_trials_find_their_index_by_the_staged_targets_option_root():
    from ideas.ideas.index_targets import NIFTY
    assert {t.root for t in pt.TRIALS} == {"NIFTY", "BANKNIFTY"} and NIFTY.root == "NIFTY"


def test_the_service_keeps_trial_ideas_same_session_only():
    from ideas.ideas import untracked
    assert untracked.TRIAL_FAMILIES == pt.PAPER_FAMILIES and pt.FAMILIES < pt.PAPER_FAMILIES   # T-3021: the 44 EMA ideas too
    assert Path(pt.STUDIES / ST.prereg).is_file()
