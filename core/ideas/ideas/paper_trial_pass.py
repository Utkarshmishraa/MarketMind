"""The fast pass's forward paper trials (IdeasService mixin, moved from ideas/service.py on 8 Nov 2026): plan and
advance each pre-registered trial on the index bars the pass holds, lease and read its contract's 1-minute bars, tape
its quotes and save a changed trial idea (ideas/ideas/paper_trials.py holds the trials themselves)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ideas.ideas import liquidity
from ideas.ideas.bar_reads import five_minute_start
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import contract_payload


class PaperTrialPass:
    async def _paper_trials(self, at: datetime, index_list: list, contracts: dict[str, list[Contract]],
                            session_start: datetime, deadline: float, params: dict, open_ids) -> int:
        """T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): the pre-registered forward paper trials on the
        index bars this pass already holds (ideas/ideas/paper_trials.py). Each trade is saved as its own idea of the
        trial's family with notify off (reason paper_trial): shown on the Desk as Being tested on paper, never an
        alert, never Ready to take. An exits-only pass advances the open trial ideas only. Returns ideas saved."""
        from ideas.ideas import paper_trials as pt
        today = at.astimezone(IST).date()
        by_root = {t.root: t for t in index_list}   # the followed indices by option root (NIFTY, BANKNIFTY)
        nifty = by_root.get("NIFTY")
        if nifty is None:
            return 0
        nifty1 = self.cache.bars(nifty.token, "1m", session_start)
        nifty5 = pt.five_minute(nifty1, at)
        state: dict[str, str] = {}
        plans, waiting = [], []
        for trial in pt.TRIALS:
            target = by_root.get(trial.root)
            if target is None:
                state[trial.ticket] = f"{trial.symbol} is not an index followed today"
                continue
            try:
                p = pt.params_of(trial)
            except (OSError, ValueError, KeyError) as exc:
                state[trial.ticket] = f"not run: {exc}"[:200]
                continue
            one = nifty1 if target is nifty else self.cache.bars(target.token, "1m", session_start)
            day = nifty5 if target is nifty else pt.five_minute(one, at)
            closed = [b for b in one if b.ts + timedelta(minutes=1) <= at]

            def first_open(start, rows=closed):
                inside = [b for b in rows if start <= b.ts < start + pt.STEP]
                return float(min(inside, key=lambda b: b.ts).open) if inside else None
            history = None
            if trial.kind == "supertrend":
                five_start = five_minute_start(today)
                await self._warm_earlier_sessions([target.token], today, deadline)
                grouped: dict[date, list[Bar]] = {}
                for b in self.cache.bars(target.token, "5m", five_start):
                    if b.session < today:
                        grouped.setdefault(b.session, []).append(b)
                history = [sorted(v, key=lambda b: b.ts) for _, v in sorted(grouped.items())]
            prev = self._prev_context(target.symbol, today)
            pl, why = pt.plan(trial, p, params, day, first_open, contracts.get(trial.root, []), at, nifty=nifty5,
                              prev_low=getattr(prev, "low", None), history=history)
            if pl is None:
                state[trial.ticket] = why
                if why == pt.WAITING_ENTRY and open_ids is None and (c := pt.waiting_contract(
                        trial, p, params, day, contracts.get(trial.root, []), nifty=nifty5,
                        prev_low=getattr(prev, "low", None), history=history)) is not None:
                    waiting.append(c)
                continue
            plans.append((pl, p, day))
        planned = {pl.contract.instrument_token: pl.contract.tradingsymbol for pl, _, _ in plans}
        # T-2430 / T-2981: on the stream from the signal on, when ideas.option_bars_lease_picks is on
        if planned or waiting:
            await self._lease_picks({**planned, **{c.instrument_token: c.tradingsymbol for c in waiting}}, params)
        if planned:
            await self._prefetch([(token, "1m", session_start) for token in planned], at, False, deadline)
        ideas, quoted = [], list(waiting)
        for pl, p, day in plans:
            idea, why = pt.idea_of(pl, p, params, day, self.cache.bars(pl.contract.instrument_token, "1m", session_start),
                                   contract_payload)
            state[pl.trial.ticket] = why or ("open" if idea.status == "ACTIVE" else "closed")
            if idea is None or idea.status == "ACTIVE":
                quoted.append(pl.contract)
            if idea is not None and (open_ids is None or idea.idea_id in open_ids):
                ideas.append(idea)
        self.state["paper_trials"] = {"at": at.isoformat(), "trials": state,
                                      "quotes": await self._tape_trial_quotes(quoted)}
        # saved only when a trial idea changed since the last pass (a new event or status): no whole-day commit a minute
        seen = self.state.setdefault("paper_trials_saved", {})
        changed = [i for i in ideas if seen.get(i.idea_id) != (len(i.events), i.status)]
        if not changed:
            return 0
        saved = await self._commit(changed, at, params)
        seen.update({i.idea_id: (len(i.events), i.status) for i in changed})
        return saved

    async def _tape_trial_quotes(self, contracts: list[Contract]) -> dict[str, str]:
        """T-2981 (owner decision 6 Nov 2026 05:40 IST): a trial idea has no inbox card, so no card quote prices its
        paper entry; only the recorded tape can (paper_ledger.entry_fill TAPE), and the stream's ticks alone never reach
        that tape. The waiting read (stream first, else one REST batch; live quotes only, nothing while the market is
        quiet) tapes what it got, so the fill is a recorded price only when a real quote existed then, otherwise it
        stays FALLBACK = MODELLED. Evidence only: nothing reads this answer to decide anything. -> {tradingsymbol:
        "recorded" or the reason} for the pass state. Never raises."""
        if not contracts:
            return {}
        answers = await liquidity.prefetch_contract_quotes([contract_payload(c) for c in contracts]) or {}
        out = {}
        for c in contracts:
            quote, why = answers.get(c.tradingsymbol.upper()) or (None, "no quote was returned")
            out[c.tradingsymbol] = "recorded" if quote else str(why)[:120]
        return out
