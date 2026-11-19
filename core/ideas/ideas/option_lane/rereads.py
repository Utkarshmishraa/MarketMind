"""T-3658 / T-4012: a contract whose price could not be read is read again INSIDE the same decision, never on the next
one-minute close.

Live 19 Nov 2026 (scorecard section 5): 24 % of lane decisions took over 20 s, in two clusters at 65 s and 125 s = one and
two one-minute closes of waiting for a price read that failed (a quote not yet on the stream, a quote older than the
limit, no depth yet); and the single re-read ten seconds later (T-3658) was itself the 10 s a busy close spent asleep.
Now a failing contract is read again every ``QUOTE_REREAD_S`` seconds while its decision budget lasts (its candle close +
``option_lane.hard_delay_s``; always at least one re-read), and a read that still fails when the budget is spent ENDS
there: a final refusal ("could not read the quote within N s") that the lane log keeps with its levels (refused_paper),
not a RETRY that comes back a minute later. A trigger that fails closed this way is tried again only by a later candle
(fire.RETRIED_AFTER holds ``price``), exactly as a read that ended after ``max_retry_closes`` always was.

The waits are counted (``stages``: rereads, seconds waited), so the next measurement shows them. Not used where the lane
has no sleep (``deps.sleep`` None: a replay, a test): the next close retries as before.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ideas.ideas.option_lane import check, stages as st
from ideas.ideas.option_lane.types import LaneDeps

# technical, no trading value: the wait between two reads of a contract whose quote has not come yet (a new contract's
# first ticks, the stream's next frame), and the most reads one decision makes whatever the clock says
QUOTE_REREAD_S = 2.0
MAX_REREADS = 8


def _failing(deps: LaneDeps, p: dict, answers: dict, read_at: dict, close_at, cfg: dict) -> bool:
    name = str(p["tradingsymbol"]).upper()
    verdict = check.judge(answers.get(name), p, read_at[name], close_at, cfg)
    return verdict.failed == check.PRICE and not verdict.final


def deadlines_of(chosen: dict, fresh: dict, graded_ok, cfg: dict) -> dict[str, datetime]:
    """{TRADINGSYMBOL: the moment its decision budget ends}: the earliest candle close of the triggers that picked it
    + ``hard_delay_s`` (``graded_ok(trigger id)``: the trigger is one whose quote is read)."""
    out: dict[str, datetime] = {}
    for tid, (contract, _) in chosen.items():
        if contract is None or not graded_ok(tid):
            continue
        end = fresh[tid].bar_close_at + timedelta(seconds=float(cfg["hard_delay_s"]))
        name = contract.tradingsymbol.upper()
        out[name] = min(end, out.get(name, end))
    return out


async def read_again(deps: LaneDeps, wanted: list[dict], answers: dict, close_at, cfg: dict, deadlines: dict,
                     stages: st.Stages) -> tuple[dict, dict]:
    """(answers, {symbol: read time}): every contract failing a retryable price check (check.judge) is read again every
    ``QUOTE_REREAD_S`` seconds until it reads, or its deadline passes (after at least one re-read), or ``MAX_REREADS``.
    Review A F-4: only a re-read contract takes the later read time, so a good quote is never aged by another's wait.
    Nothing when ``deps.sleep`` is None (a replay, a test)."""
    now = deps.clock()
    read_at = {str(p["tradingsymbol"]).upper(): now for p in wanted}
    again = [] if deps.sleep is None else [p for p in wanted if _failing(deps, p, answers, read_at, close_at, cfg)]
    tries = 0
    while again and tries < MAX_REREADS:
        if tries >= 1 and not any(deps.clock() + timedelta(seconds=QUOTE_REREAD_S) <= deadlines.get(
                str(p["tradingsymbol"]).upper(), deps.clock()) for p in again):
            break   # the budget of every contract still failing is spent
        await deps.sleep(QUOTE_REREAD_S)
        fresh, at = await deps.quote_reader(again), deps.clock()
        answers = {**answers, **fresh}
        read_at = {**read_at, **{str(p["tradingsymbol"]).upper(): at for p in again}}
        tries += 1
        stages.count("rereads")
        stages.lap(st.REREAD)
        again = [p for p in again if _failing(deps, p, answers, read_at, close_at, cfg)]
    return answers, read_at


def settle(verdict: check.Verdict, deps: LaneDeps, bar_close_at: datetime, now: datetime, cfg: dict) -> check.Verdict:
    """A price read still failing after the re-reads: on a live lane (``deps.sleep``) it ENDS here, final, in words that
    say how long was tried; without a sleep (replay, test) the one-minute retry as before (check.retry_over)."""
    if deps.sleep is None:
        return check.retry_over(verdict, bar_close_at, now, cfg)
    if verdict.failed != check.PRICE or verdict.final:
        return verdict
    return check.ended(verdict, f"Not alerted: could not read the quote within {max(0, round((now - bar_close_at).total_seconds()))} s", cfg)
