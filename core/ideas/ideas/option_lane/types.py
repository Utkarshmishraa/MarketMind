"""The options alert lane's stable interface (owner 8 Nov 2026): what ``runner.run_bar_close(at, deps)`` needs and what it
gives back. The live service (IdeasService.option_lane_deps) and the Test-a-day replay both build a ``LaneDeps``; the
replay reads the ``LaneResult`` list of every close. Plain data and call signatures only: no I/O here.

    results: list[LaneResult] = await runner.run_bar_close(at, deps)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Awaitable, Callable, Protocol

# ``bars(token, interval, since)``: the closed bars of one instrument from ``since`` (aware datetime) up to the clock;
# interval "1m" for the list and index rows. Each item has ``ts`` (bar open, aware), open, high, low, close, volume.
BarsReader = Callable[[int, str, datetime], Awaitable[list]]
# ``quote_reader(contracts)``: one live read for every contract of this close. ``contracts`` are contract payloads
# (``simulate.contract_payload``: tradingsymbol, instrument_token, lot_size, ...; the token lets the live reader answer
# from the stream first). Returns {TRADINGSYMBOL: (quote | None, why | None)}; a quote carries ``source``,
# ``timestamp`` (aware ISO) and ``leg`` {bidprice, askPrice, openInterest, ...}, as market-data's option-quotes gives it.
QuoteReader = Callable[[list[dict]], Awaitable[dict]]
# ``signals(at)``: the My strategies signals of the candles closed by ``at`` (my_strategies.scan's dicts).
SignalsReader = Callable[[datetime], Awaitable[list]]


class Recorder(Protocol):
    """The lane's one writer (record.StoreRecorder on the ideas store): the alert service, the idea row, the lane log."""

    def decided(self, session: date) -> dict[str, str]:
        """{trigger id: failed check when refused, else the state} of ``session``'s final decisions (record.decided_ids)."""

    def retrying(self, session: date) -> dict[str, datetime]:
        """The trigger ids of ``session`` still being retried, each with its FIRST candle close (survives a restart)."""

    def record(self, decision: Any) -> dict:
        """Write one decision (record.Decision); returns {state, idea_id, event_id, inbox}."""

    def alerted(self, session: date) -> int:
        """How many lane alerts ``session`` already holds (the short list's count, T-3291)."""

    def alerted_family(self, session: date, family: str, root: str, side: str) -> int:
        """How many lane alerts of one family ``session`` holds on one underlying and side (a scenario's risk budget,
        MM-MVP-014; per underlying and side, T-3693)."""

    def alerts(self, session: date) -> list[dict]:
        """``session``'s lane alerts with their contract and levels (record.alerts_of; the open cap, owner 12 Nov)."""


@dataclass
class LaneDeps:
    params: dict                                    # config/ideas.yaml (load_params): option_lane, options
    tokens: dict                                    # NSE symbol -> instrument token (the catalogue)
    contracts: dict                                 # option root -> [Contract]
    index_tokens: dict                              # index option root (NIFTY, BANKNIFTY) -> its spot token
    bars: BarsReader
    quote_reader: QuoteReader
    watchlist: Callable[[date], dict | None]        # the evening list's body for the session (None: no list)
    prev_levels: Callable[[date, tuple], dict]      # (session, roots) -> {root: (previous high, previous low)}
    signals: SignalsReader
    clock: Callable[[], datetime]                   # aware now (the service clock / the replay's simulated clock)
    monotonic: Callable[[], float]                  # seconds, for the lane's own work time
    recorder: Recorder
    schedule: object = None                         # shared.session.Schedule (None: the loaded one)
    pending: dict = field(default_factory=dict)     # trigger_id -> Trigger whose price read failed (kept across closes)
    mine: object = None                             # my_strategies.Settings (None: read config/my_strategies.yaml)
    # T-3588: {family: my_strategies.library_grade} of the setups (priority_list.setup_grades, the priority list's one grade
    # source). None: no setup is graded (a replay, a test): its alerts say Not graded, never an assumed grade
    grades: dict | None = None
    # T-3291 capture: called each close with every contract the lane picked (contract payloads); the live lane keeps
    # their quotes taped for the rest of the session. None: nothing followed (a replay, a test)
    follow: Callable[[list[dict]], None] | None = None
    # owner 12 Nov 2026 (option_lane.scanner_feed, experimental): the session's Next up shortlist as watch rows
    # (ideas/ideas/next_up.NextUpScanner.lane_rows). None: no scanner (a replay, a test)
    scanner: Callable[[date], list] | None = None
    # T-3704 (option_lane.shock, experimental): the session's F&O shocks {(symbol, side): [shock.Shock, oldest first]}
    # (ideas/ideas/next_up.NextUpScanner.shock_rows, found on its scan of every F&O stock). None: no scanner (a test)
    shock: Callable[[date], dict] | None = None
    # T-3362: the session's F&O ban status (ideas.ideas.ban_gate.status on the service's ban list store; called on a
    # worker thread). None: no ban store (a replay, a test): the ban check is not judged, as ban_gate says
    ban: Callable[[date], dict | None] | None = None
    # T-3594: (instrument token, session) -> the underlying's GET /bars first_bar block (ideas.bar_source.first_bar). None:
    # not known (a replay, a test): no opening range is labelled provisional
    first_bar: Callable[[int, date], dict | None] | None = None
    # T-3658: an index root with no stored day candle takes the previous session's high and low from its complete
    # 1-minute bars (runner._bar_levels). The live lane (live and replay) sets it; False: stored day candles only (a test)
    bar_levels: bool = False
    # T-3658: waits seconds (the live lane: ideas.clock.sleep); a failed price read is read once more within the close
    # (runner._read_again). None: no second read, the next close retries (a replay, a test)
    sleep: Callable[[float], Awaitable[Any]] | None = None
    # T-4012: called with the baseline pass's results the moment they are written, before the scenarios run and before
    # the close's re-check of sent alerts: the live lane wakes the Desk's confirmation step for them (live.confirm_soon),
    # so that step runs beside the rest of the close, not after it. None: nothing woken (a replay, a test)
    alerted: Callable[[list], Any] | None = None
    # owner 19 Nov 2026 21:00: the families that are paper only now (ideas/family_standing.paper_families): a decision of
    # one is recorded and tracked as an alert would be, silent (option_lane/paper.mark). Called on a worker thread (it
    # reads the paper ledger file). None: none (a replay, a test)
    paper_families: Callable[[], frozenset] | None = None
    # owner 9 Dec 2026 ("fewer, better ideas"): (family, grade word) -> why this decision may NOT be a live idea (plain words), None when it
    # may (ideas/family_standing.edge_hold: only a graded edge or an owner-listed family). A held ALERTED decision is turned PAPER like
    # a paper only family's (option_lane/paper.without_edge). None: no such rule (a replay, a test)
    edge_gate: Callable[[str, str], str | None] | None = None


@dataclass(frozen=True)
class LaneResult:
    """One decision of one close (also written to option_lane_log)."""
    symbol: str                  # the option root (NIFTY, RELIANCE, ...)
    side: str                    # CE | PE
    family: str
    source: str                  # watchlist | index | scanner | shock | my_strategy
    level: float | None          # the row's level (None for a My strategy)
    bar_close_at: datetime       # the trigger candle's close
    contract: str | None         # the chosen tradingsymbol (None: no listed contract)
    quote: dict                  # bid, ask, mid, half_spread_pct, oi_lots, quote_age_s, minutes_left, source, quote_at
    check: dict                  # {passed: bool, failed_check: price | spread | oi | time | None, words: str}
    state: str                   # ALERTED | REFUSED | RETRY | MISSED | NO_CONTRACT | NO_LEVELS | DUPLICATE
    fired_at: datetime           # when the decision was written
    delay_s: float               # fired_at - bar_close_at
    work_s: float                # this close's own work seconds up to the write
    entry: float | None = None
    stop: float | None = None
    targets: tuple = ()
    idea_id: str | None = None
    event_id: str | None = None
