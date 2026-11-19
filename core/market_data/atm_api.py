"""GET /api/signals/atm-signals: the live ATM +- 2 signal table at the top of the Signal Radar tab.

Shape (from atm_signals_table.js): {"success", "data": [one entry per index]} with technical_indicators, atm_corridor_summary,
strikes_matrix rows (call / put / signal) and best_buyer_trade / best_seller_trade / top_recommendation. The original used
PineScript OTT and ADX; here OTT is Anil Ozeksi's published Optimized Trend Tracker and ADX is Wilder's (see signals.py).
Signals are decision support computed from recorded Kite snapshots; they are not orders and not approvals.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from fastapi import FastAPI

from market_data import signals as sg
from shared.contracts import indicators as MI
from market_data.signals_api import labels
from shared.observability.incidents import IncidentLog

log = logging.getLogger(__name__)
SYMBOLS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
BADGE = {1: "badge-bull", -1: "badge-bear", 0: "badge-neutral"}
# T-2904: how long a read of an answer past the stale limit waits for its refresh (live 6 Nov: the refresh took 0.2 s).
# T-3354 (perf probe 12-13 Nov in session: the Options page's atm-signals read 1,057-1,353 ms against its 500 ms read
# budget while the route answered a quiet read in 13-35 ms): the 1 s wait WAS the read. A refresh of the four index
# models takes up to ~2.2 s (market-data's warm-up log), so a 1 s wait mostly ran out and served the old answer anyway.
# 0.25 s still gets a fast refresh's new answer and keeps the read inside the 500 ms budget
# (core/config/ui/perf-budget.json defaults.readMs); a slower refresh serves the last answer labelled (as_of,
# age_seconds, refreshing). UNCALIBRATED, a load control; changes no reading.
STALE_READ_WAIT_S = 0.25


def spot_adx(bars, period: int) -> float | None:
    """The last spot bar's Wilder ADX (rows [t, high, low, close]), 2 decimals; None before bar 2n-1. T-2494 / T-2495:
    the maths is the one shared module's (TA-Lib's first value at bar 2n-1); signals.adx_value, a copy that needed
    2n+1 bars, is deleted."""
    if not bars:
        return None
    last = MI.adx([b[1] for b in bars], [b[2] for b in bars], [b[3] for b in bars], period)[-1]
    return None if last is None else round(last, 2)


def _side(model, k, side, ott_cfg):
    c = model["_ch"][k][side]
    r = sg.READING.get((side, c["buildup"]))
    bars = model["_opt_bars"].get((k, side), [])
    st = sg.ott_state([b[3] for b in bars], ott_cfg["period"], ott_cfg["percent"], ott_cfg["min_bars"]) if bars else {"above": None}
    return {"ltp": c["ltp"], "pchange": c["price_pct"], "oi": c["oi"], "oi_formatted": sg.fmt_qty(c["oi"]), "oi_chg": c["oi_chg"],
            "oi_chg_formatted": sg.fmt_qty(c["oi_chg"], True), "buildup": c["buildup"],
            "buildup_badge": BADGE[r[0] if r else 0], "reading": r[1] if r else None, "iv": c["iv"],
            "opt_above_ott": st["above"], "opt_distance": st["distance"] if st["above"] else None,
            "ott_state": st.get("state")}


# T-898 (audit M25a / M25b, lead decision 17 Oct 2026): the rule outcome keeps its internal key (`action`, read by the
# filters) but is SHOWN as a neutral pattern reading, never "BUY CE 25000" / "SELL PE 24900", and carries no target, stop
# or credit. Every cut-off here has no primary source: UNCALIBRATED, shown with that word.
SCORE_BAND_HIGH = 85      # UNCALIBRATED
SCORE_BAND_MEDIUM = 70    # UNCALIBRATED
PATTERN = {"BUY_CE": ("call", "CE", "LONG_BUILDUP"), "BUY_PE": ("put", "PE", "LONG_BUILDUP"),
           "SELL_PE": ("put", "PE", "SHORT_BUILDUP"), "SELL_CE": ("call", "CE", "SHORT_BUILDUP")}
BUILDUP_WORDS = {"LONG_BUILDUP": "long build-up", "SHORT_BUILDUP": "short build-up"}


def pattern_label(action: str, k: float, tqs) -> str:
    """'pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up': what the rule saw, no verb."""
    side, leg, cls = PATTERN[action]
    return f"pattern: {side}-side confluence {tqs:g} ({sg.UNCALIBRATED}) · {k:g} {leg} {BUILDUP_WORDS[cls]}"


def cutoffs(cfg) -> dict:
    a = cfg["atm_signals"]
    return {"rule_score_min": a["buy_score_min"], "short_buildup_score_min": a["sell_score_min"],
            "band_high_at_least": SCORE_BAND_HIGH, "band_medium_at_least": SCORE_BAND_MEDIUM, "status": sg.UNCALIBRATED}


def _signal(model, cfg, k, call, put, sm):
    a = cfg["atm_signals"]
    score, spot = sm["score"], model["spot"]
    bull_min, bear_max = a["buy_score_min"], 100 - a["buy_score_min"]
    action = "NEUTRAL"
    # T-372: a long build-up rule needs FRESH buying (OI rising with the premium); covering is closing, not agreement
    if call["opt_above_ott"] and score >= bull_min and call["buildup"] == "LONG_BUILDUP":
        action = "BUY_CE"
    elif put["opt_above_ott"] and score <= bear_max and put["buildup"] == "LONG_BUILDUP":
        action = "BUY_PE"
    elif score >= a["sell_score_min"] and k < spot and put["buildup"] == "SHORT_BUILDUP":
        action = "SELL_PE"
    elif score <= 100 - a["sell_score_min"] and k > spot and call["buildup"] == "SHORT_BUILDUP":
        action = "SELL_CE"
    # T-3980 / T-3981: no rule match from a chain that is not live in session, or from a strike whose own call or put
    # did not trade today (fail closed); the reason says why
    quiet = sg.no_word(model, k)
    if quiet:
        action = "NEUTRAL"
    tqs = score if action in ("NEUTRAL", "BUY_CE", "SELL_PE") else round(100 - score, 1)
    band = "NEUTRAL" if action == "NEUTRAL" else "HIGH" if tqs >= SCORE_BAND_HIGH else "MEDIUM" if tqs >= SCORE_BAND_MEDIUM else "LOW"
    out = {"action": action, "tqs_score": tqs, "strike_score": score,
           # T-372: a score band, not conviction. The key `conviction` stays for the unmodified frontend.
           "score_band": band, "conviction": band,
           "meaning": "`conviction` is an alias of `score_band` (a band of the uncalibrated score); it is not conviction and not a probability",
           "label": "Rule match (unvalidated)" if action != "NEUTRAL" else "No rule match",
           "score_note": "Score (uncalibrated): the strike score aligned with the pattern side; not a probability or conviction",
           "cutoffs": cutoffs(cfg)}
    if action == "NEUTRAL":
        out["reason"] = quiet["reason"] if quiet else f"No rule met (strike score {score})"
        return out
    leg = call if action.endswith("CE") else put
    # `role` keeps its legacy values for the filters: BUYER = a long build-up pattern, SELLER = a short build-up pattern
    out.update(role="BUYER" if action.startswith("BUY") else "SELLER", action_label=pattern_label(action, k, tqs),
               pattern_label=pattern_label(action, k, tqs),
               reason=f"Strike score {score}; {leg['reading'] or leg['buildup']}; option "
                      f"{'above' if leg['opt_above_ott'] else 'under'} its OTT")
    return out


def symbol_entry(model: dict, cfg: dict) -> dict:
    head = labels(model, cfg)
    base = {"symbol": model["symbol"], "spot_price": model.get("spot"), "atm_strike": model.get("atm"),
            "lot_size": model.get("lot_size"), "technical_indicators": {"ott_state": "INSUFFICIENT_DATA"},
            "atm_corridor_summary": {}, "strikes_matrix": [], "best_buyer_trade": None, "best_seller_trade": None,
            "top_recommendation": {},
            "excluded_strikes": [], **{k: head[k] for k in ("provider", "source", "computed", "status", "reason", "note",
                                                              "snapshot_first", "snapshot_last", "snapshots_used", "timestamp",
                                                              "window_start", "change_basis", "change_window")},
            "cutoffs": cutoffs(cfg)}
    if "_last" not in model:
        return base
    ott_cfg, adx_cfg = cfg["ott"], cfg["adx"]
    last, step, atm, spot = model["_last"], model["step"], model["atm"], model["spot"]
    u = sg.ott_state([b[3] for b in model["_spot_bars"]], ott_cfg["period"], ott_cfg["percent"], ott_cfg["min_bars"])
    adx = spot_adx(model["_spot_bars"], adx_cfg["period"])
    tech = {"ott_state": u["state"] or "INSUFFICIENT_DATA", "ott_value": None if u["state"] is None else round(u["ott"], 2),
            "adx": adx, "velocity": None if adx is None else "STRONG" if adx >= adx_cfg["strong_at"] else
            "MODERATE" if adx >= adx_cfg["moderate_at"] else "WEAK",
            "bars": len(model["_spot_bars"]), "adx_status": "OK" if adx is not None else
            f"INSUFFICIENT_DATA: needs {2 * adx_cfg['period']} bars, have {len(model['_spot_bars'])}",
            "ott_status": "OK" if u["state"] else f"INSUFFICIENT_DATA: needs {u.get('needed')} bars, have {u['bars']}"}
    rows, excluded, ratio = [], [], cfg["atm_signals"]["writer_ratio"]
    n = int(cfg["atm_signals"]["steps"])
    keys = sorted(k for k in last.rows if abs(k - atm) <= n * step + 1e-9)
    for k in keys:
        call, put = _side(model, k, "CE", ott_cfg), _side(model, k, "PE", ott_cfg)
        sm = sg.strike_model(model, k, cfg)
        ce_oi, pe_oi = call["oi"], put["oi"]
        if None in (call["ltp"], put["ltp"], call["pchange"], put["pchange"], sm["score"]) or not ce_oi or pe_oi is None:
            excluded.append({"strike": k, "reason": "needs LTP and window price change on both legs, call OI > 0 and a score"})
            continue
        d_ce, d_pe = call["oi_chg"], put["oi_chg"]
        pcr = round(pe_oi / ce_oi, 2)
        row = {"strike": k, "step_tag": "ATM" if k == atm else f"ATM{round((k - atm) / step):+d}", "dist_from_spot": round(k - spot, 1),
               "call": call, "put": put, "oi_diff": pe_oi - ce_oi, "oi_diff_formatted": sg.fmt_qty(pe_oi - ce_oi, True),
               "oi_chg_diff": None if d_ce is None or d_pe is None else d_pe - d_ce,
               "oi_chg_diff_formatted": sg.fmt_qty(None if d_ce is None or d_pe is None else d_pe - d_ce, True),
               "strike_pcr": pcr, "writer_bias": "BULLISH_SUPPORT" if pcr >= ratio else "BEARISH_RESISTANCE" if pcr <= 1 / ratio else "BALANCED",
               "dominant_writer": "PUT OI SHARE HIGHER" if pcr >= ratio else "CALL OI SHARE HIGHER" if pcr <= 1 / ratio else "BALANCED OI",
               "writer_bias_note": "Legacy key name (the frontend colours by it): it means put-OI-heavy / call-OI-heavy, not support or resistance", "dominant_writer_note": "Strike PCR (put OI / call OI) only; it does not observe who wrote the options",
               "signal": _signal(model, cfg, k, call, put, sm)}
        rows.append(row)
    base.update(strikes_matrix=rows, excluded_strikes=excluded, technical_indicators=tech)
    if rows:
        ce_t, pe_t = sg._sum(r["call"]["oi"] for r in rows), sg._sum(r["put"]["oi"] for r in rows)
        dce, dpe = sg._sum(r["call"]["oi_chg"] for r in rows), sg._sum(r["put"]["oi_chg"] for r in rows)
        base["atm_corridor_summary"] = {
            "total_corridor_oi_formatted": sg.fmt_qty((ce_t or 0) + (pe_t or 0)), "total_call_oi_chg": dce, "total_put_oi_chg": dpe,
            "total_call_oi_chg_formatted": sg.fmt_qty(dce, True), "total_put_oi_chg_formatted": sg.fmt_qty(dpe, True),
            "corridor_oi_diff": pe_t - ce_t, "corridor_oi_diff_formatted": sg.fmt_qty(pe_t - ce_t, True),
            "corridor_oi_chg_diff": None if dce is None or dpe is None else dpe - dce,
            "corridor_oi_chg_diff_formatted": sg.fmt_qty(None if dce is None or dpe is None else dpe - dce, True),
            "corridor_pcr": sg._ratio(pe_t, ce_t), "corridor_pcr_window": f"ATM+-{n} strikes"}
        base["pcr_by_window"] = sg.pcr_windows(last.rows, atm, step)
    for key, role in (("best_buyer_trade", "BUYER"), ("best_seller_trade", "SELLER")):
        matched = [r for r in rows if r["signal"].get("role") == role]
        if matched:
            r = max(matched, key=lambda x: x["signal"]["tqs_score"])
            ce = r["signal"]["action"].endswith("CE")
            leg = r["call"] if ce else r["put"]
            # T-898: what the rule saw at that strike; no target, stop, credit or theta (no strategy suggestion)
            base[key] = {"strike": r["strike"], "strike_label": f"{r['strike']:g} {'CE' if ce else 'PE'}", "option_type": "CE" if ce else "PE",
                         "oi_formatted": leg["oi_formatted"], "oi_chg": leg["oi_chg"], "oi_chg_formatted": leg["oi_chg_formatted"],
                         # T-4052: the leg's OTT fact (above / under / None = not enough option bars) and a rule-match
                         # label that states nothing about the OTT (it said 'above its OTT line' on every match)
                         "option_ott_confirmed": leg["opt_above_ott"] is True, "option_above_ott": leg["opt_above_ott"],
                         "rule_match": "Rule match (unvalidated; not a confirmation)",
                         "ltp": leg["ltp"], "pattern_label": r["signal"]["pattern_label"], "tqs_score": r["signal"]["tqs_score"]}
    picks = [t for t in (base["best_buyer_trade"], base["best_seller_trade"]) if t]
    if picks:
        top = max(picks, key=lambda t: t["tqs_score"])
        base["top_recommendation"] = {"role": "BUYER" if top is base["best_buyer_trade"] else "SELLER", "strike": top["strike_label"],
                                      "label": "Highest-scoring rule match (unvalidated; the score is uncalibrated, not a probability)"}
    return base


def board_body(models: list[dict], cfg: dict) -> dict:
    """The whole atm-signals answer from the four symbols' models (pure; runs off the event loop)."""
    entries = [symbol_entry(m, cfg) for m in models]
    ok = [e for e in entries if e["status"] != "INSUFFICIENT_DATA"]
    return {"success": True, "data": entries, "provider": "KITE", "computed": True,
            "source": "KITE_LIVE" if any(e["source"] == "KITE_LIVE" for e in ok) else "KITE_CLOSED",
            "status": "OK" if len(ok) == len(entries) else "PARTIAL" if ok else "INSUFFICIENT_DATA",
            "timestamp": max((e["timestamp"] for e in ok if e.get("timestamp")), default=None),
            "definitions": "docs/OPERATIONS.md#insight-computed-analytics"}


class AtmBoard:
    """The atm-signals answer, computed once per input and served from memory (T-1973 / T-1985).

    Live 26-28 Oct: the read took 3.1-5.3 s in session against its 500 ms budget (web-server, 128 requests): every request
    formatted all four symbols' strike tables on the event loop, and every 3-second window recomputed every model, so a
    page's reads queued behind each other's computation. Now:
    - the answer is keyed on the four models' versions (``signals_api.model_versions``: the recorded-snapshot version,
      plus the quote batch and the snapshot minute in session); the same versions are answered from memory;
    - one computation at a time (single flight): concurrent misses share it, and it runs off the event loop;
    - a read never waits for a new version once an answer is held (T-2409: off-market too): the last answer is served
      at once, labelled with its ``as_of`` and ``refreshing``, while ONE refresh runs; only the very first answer, or a
      held KITE_LIVE answer after the close (shared.session via chain.market_session), is waited for;
    - a failed refresh keeps the last good answer, labelled with ``refresh_error``; with none held the error is raised.
    ``served`` says which: computed (this read waited for it), cached (same inputs), previous (an older batch)."""

    def __init__(self, model_for, model_versions, cfg: dict, symbols=SYMBOLS, clock=None):
        self._model_for, self._model_versions, self._cfg, self._symbols = model_for, model_versions, cfg, tuple(symbols)
        self._clock = clock or (lambda: datetime.now(sg.IST))
        self._held: tuple | None = None          # (versions, body, as_of datetime)
        self._task: asyncio.Task | None = None
        self._reading: asyncio.Task | None = None   # the versions read in flight, shared by concurrent reads
        self.last_error: str | None = None
        self._models: dict[str, dict] = {}      # T-2904: each index's last good model
        self._incidents = IncidentLog(log, "atm_board_symbol_failed")
        self.counters = {"reads": 0, "cached": 0, "previous": 0, "computed": 0, "refreshes": 0, "joined": 0,
                         "refresh_errors": 0}

    async def _versions(self) -> tuple:
        if self._reading is None or self._reading.done():
            self._reading = asyncio.ensure_future(self._model_versions(self._symbols))
        return await asyncio.shield(self._reading)

    async def _compute(self, versions: tuple) -> None:
        """T-2904 (owner 5 Nov 12:04, Options in session: 'Change in positions today' and 'Near-price signals' STALE
        15 min): the four index models were one all-or-nothing gather, so ONE index whose model raised kept the whole
        board (all four indices) at its last good answer, read after read, and the failure was logged nowhere (only a
        counter on /health). Now each index is its own: a failed one keeps its last good model (its own timestamp says
        how old; ``symbol_errors`` says why), the others refresh, and the failure is ONE warning per incident (with a
        recovery line). An index with no good model yet, or every index failing, still fails the computation as before
        (the last answer is served labelled with ``refresh_error``)."""
        results = await asyncio.gather(*[self._model_for(s, 2, version=v) for s, v in zip(self._symbols, versions)],
                                       return_exceptions=True)
        models, errors = [], {}
        for symbol, result in zip(self._symbols, results):
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                raise result                                 # cancelled: the refresh stops
            if isinstance(result, Exception):
                errors[symbol] = f"{type(result).__name__}: {result}"[:200]
                self._incidents.failed(symbol, type(result).__name__, detail=f'"{errors[symbol][:120]}"')
                if symbol not in self._models or len(errors) == len(self._symbols):
                    raise result                             # nothing new to show: the last answer stays, labelled
                models.append(self._models[symbol])
            else:
                self._incidents.recovered(symbol)
                self._models[symbol] = result
                models.append(result)
        body = await asyncio.to_thread(board_body, models, self._cfg)
        if errors:
            body = {**body, "symbol_errors": errors}
        self._held, self.last_error = (versions, body, self._clock()), None

    def _refresh(self, versions: tuple) -> asyncio.Task:
        if self._task is not None and not self._task.done():
            self.counters["joined"] += 1
            return self._task
        self.counters["refreshes"] += 1
        task = self._task = asyncio.ensure_future(self._compute(versions))

        def _done(t):
            if not t.cancelled() and t.exception() is not None:
                self.counters["refresh_errors"] += 1
                self.last_error = f"{type(t.exception()).__name__}: {t.exception()}"[:200]
        task.add_done_callback(_done)
        return task

    def _serve(self, served: str, refreshing: bool = False) -> dict:
        versions, body, as_of = self._held
        self.counters[served] += 1
        age = max(0.0, (self._clock() - as_of).total_seconds())
        return {**body, "as_of": as_of.isoformat(), "served": served, "age_seconds": round(age, 1),
                "refreshing": refreshing, **({"refresh_error": self.last_error} if self.last_error else {})}

    async def read(self) -> dict:
        self.counters["reads"] += 1
        versions = await self._versions()
        held = self._held
        if held is not None and held[0] == versions:
            return self._serve("cached")
        task = self._refresh(versions)
        in_session = any(v and v[0] == "open" for v in versions)
        # T-2409 (live 30 Oct: 1.4-2.4 s, p95 3.0 s): off-market a changed version (the date turning, a snapshot pruned
        # or restored, the close) made every read wait for all four index models. The last answer is now served at once
        # there too, labelled (as_of, refreshing), while the ONE refresh runs; only an answer that still says KITE_LIVE
        # once the market has closed is waited for, so a closed market is never shown a live label.
        if held is not None and (in_session or held[1].get("source") != "KITE_LIVE"):
            age = (self._clock() - held[2]).total_seconds()
            if not in_session or age <= float(self._cfg["stale_after_seconds"]):
                return self._serve("previous", refreshing=True)
            # T-2904 (live 6 Nov 12:13: nobody had read the board since 12:04, so the first read was answered with
            # timestamp 12:04:01, age 557 s, and the Options page drew 'Change in positions today' and 'Near-price
            # signals' STALE until its next poll; that refresh took 0.2 s). The board refreshes only on a read, so
            # after any quiet spell the "answer at once" rule served a whole quiet spell's age. An answer past the stale
            # limit now gets a bounded wait for the refresh; a slow one still falls back to the old answer, labelled.
            await asyncio.wait({task}, timeout=STALE_READ_WAIT_S)
            if self._held is not None and self._held[0] == versions:
                return self._serve("computed")
            return self._serve("previous", refreshing=not task.done())
        try:
            await asyncio.shield(task)
        except Exception:
            if self._held is None:
                raise
            return self._serve("previous")
        if self._held is not None and self._held[0] == versions:
            return self._serve("computed")
        return self._serve("previous", refreshing=self._task is not None and not self._task.done())


def install(app: FastAPI, model_for, model_versions, cfg: dict) -> None:
    board = app.state.atm_board = AtmBoard(model_for, model_versions, cfg)

    @app.get("/api/signals/atm-signals")
    async def atm_signals():
        return await board.read()
