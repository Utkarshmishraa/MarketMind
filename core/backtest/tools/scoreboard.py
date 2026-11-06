"""Daily scoreboard: MIA option ideas vs the external reference alerts, on the same rules and costs (T-182).

Per session and overall, for each system: coverage of the reference alerts, timing delta (MIA − reference,
minutes; negative = MIA earlier), accuracy (T1 traded before the stop, user decision 5 Oct 2026) together with
net rupees after costs (config/costs.yaml, 1 lot), worst trade, worst day, noise (no follow-through) and how many
outcomes needed the ambiguous-bar rule (T-053). Outcomes come from backtest/outcomes.py.

Read-only: ideas through ``IdeaStore.ideas()`` (SELECT only); premium bars from the replay/recorder caches under
``replay_lab/data`` — never the broker API. MIA ideas are reported twice: ``notified`` (inside the notification
budget, what the user would receive) and ``all`` (every generated idea, for research).

    python -m backtest.tools.scoreboard --sessions 2026-09-29 2026-09-30 2026-10-01 --mode replay
    python -m backtest.tools.scoreboard --sessions 2026-10-05 --mode live
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR, IDEAS_DATA_DIR   # T-2508: the data keeps its folder
from typing import Any, Iterable

import yaml

from ideas.ideas.series import IST, Bar, bars_from_kite
from backtest import baseline
from backtest.outcomes import label_option_trade
from option_charges import load_costs
from backtest.paths import reports_dir

MIA = Path(__file__).resolve().parents[2]
LAB = MIA / "backtest"
CONFIG = MIA / "config"
STAGED_ENTRY = "ACTIVATED"            # staged ideas enter on activation
DIRECT_ENTRY = "NEW_IDEA"             # intraday option ideas enter when posted
SIGNAL_EVENTS = {"WATCHLIST", "IDEA", "NEW_IDEA", "ACTIVATED"}
STAGE_MATCH = {"WATCHLIST": {"WATCHLIST"}, "IDEA": {"IDEA", "NEW_IDEA"}, "ACTIVATED": {"ACTIVATED", "NEW_IDEA"},
               "NEW_IDEA": {"IDEA", "NEW_IDEA"}}


# ── config ────────────────────────────────────────────────────────────────────────────────────────────────────

def _yaml(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    return yaml.safe_load(raw) or {}, sha256(raw).hexdigest()[:12]


def load_configs() -> dict:
    validation, v_hash = _yaml(CONFIG / "validation.yaml")
    ideas, i_hash = _yaml(CONFIG / "ideas.yaml")
    costs = load_costs()
    return {"validation": validation, "ideas": ideas, "costs": costs,
            "versions": {"validation": v_hash, "ideas": i_hash, "costs": costs["config_version"],
                         "costs_as_of": costs.get("as_of")}}


# ── premium bars (cache only) ────────────────────────────────────────────────────────────────────────────────

class PremiumBars:
    """Option premium bars from the replay/recorder caches, finest first. Never downloads."""

    def __init__(self, data_dir: Path) -> None:
        self.data = Path(data_dir)
        self.memory: dict[str, tuple[list[Bar], list[Bar], str]] = {}

    def _load(self, path: Path) -> list[Bar]:
        if not path.exists():
            return []
        return bars_from_kite(json.loads(path.read_text(encoding="utf-8")).get("candles") or [])

    def get(self, tradingsymbol: str) -> tuple[list[Bar], list[Bar], str]:
        """(bars, one_minute_bars_for_resolution, interval label)."""
        if tradingsymbol not in self.memory:
            minute = (self._load(self.data / "history" / f"{tradingsymbol}_minute.json")
                      or self._load(self.data / "universe" / "options_minute" / f"{tradingsymbol}.json"))
            if minute:
                self.memory[tradingsymbol] = (minute, minute, "1minute")
            else:
                five = (self._load(self.data / "universe" / "options" / f"{tradingsymbol}.json")
                        or self._load(self.data / "history" / f"{tradingsymbol}_5minute.json"))
                self.memory[tradingsymbol] = (five, [], "5minute" if five else "none")
        return self.memory[tradingsymbol]


def horizon_bars(bars: list[Bar], entry_at: datetime, sessions: int) -> tuple[list[Bar], datetime | None]:
    """Bars from the entry session through ``sessions`` trading sessions (as present in the bars)."""
    start = entry_at.astimezone(IST).date()
    days = sorted({b.session for b in bars if b.session >= start})
    keep = set(days[:max(sessions, 1)])
    later = [d for d in days if d not in keep]
    until = datetime.combine(later[0], time(0, 0), IST) if later else None
    return [b for b in bars if b.session in keep], until


# ── trades ────────────────────────────────────────────────────────────────────────────────────────────────────

def _dt(value) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace(" ", "T"))


def _hm(value: datetime | None) -> str | None:
    return value.astimezone(IST).strftime("%H:%M") if value else None


def mia_trades(ideas: Iterable[dict], sessions: set[str]) -> list[dict]:
    """One record per MIA option idea opened in ``sessions`` (payload dicts as ``IdeaStore.ideas()`` returns)."""
    out = []
    for idea in ideas:
        if idea.get("kind") != "OPTION" or str(idea.get("opened_session")) not in sessions:
            continue
        contract = idea.get("contract") or {}
        events = sorted(idea.get("events") or [], key=lambda e: str(e["at"]))
        staged = str(idea.get("family", "")).startswith("STAGED")
        entry_type = STAGED_ENTRY if staged else DIRECT_ENTRY
        entry_event = next((e for e in events if e["type"] == entry_type), None)
        silent = set(idea.get("silent_events") or [])
        signals = [e for e in events if e["type"] in SIGNAL_EVENTS]
        # F9-1 (T-219): a TRADE counts as notified only when its entry event (ACTIVATED for staged, NEW_IDEA for
        # intraday) reached the user. A notified watchlist/idea notice whose entry the budget silenced is coverage
        # (``signal_notified``), not a notified trade.
        notify = bool(idea.get("notify", True))
        signal_notified = notify and any(e.get("event_id") not in silent for e in signals)
        notified = notify and entry_event is not None and entry_event.get("event_id") not in silent
        first_signal = {}
        for e in signals:
            first_signal.setdefault(e["type"], _dt(e["at"]))
        # the payload holds the CURRENT (possibly trailed) stop; the entry event records the levels at entry
        detail = (entry_event or {}).get("detail") or {}
        stop = detail.get("stop", (idea.get("exit_state") or {}).get("initial_stop", idea.get("stop")))
        targets = detail.get("targets") or idea.get("targets") or []
        out.append({"system": "MIA", "id": idea["idea_id"], "session": str(idea["opened_session"]),
                    "symbol": idea.get("symbol"), "option_type": contract.get("option_type"),
                    "tradingsymbol": contract.get("tradingsymbol"), "lot_size": contract.get("lot_size"),
                    "family": idea.get("family"), "notified": notified, "signal_notified": signal_notified,
                    "entered": entry_event is not None,
                    "entry": float(entry_event["price"]) if entry_event and entry_event.get("price") else idea.get("entry"),
                    "entry_at": _dt(entry_event["at"]) if entry_event else None,
                    "stop": stop, "targets": targets,
                    "signals": first_signal, "status": idea.get("status")})
    return out


def _contract_lookup(catalogue: list[dict]) -> dict:
    return {(r["name"], r["expiry"], float(r["strike"]), r["option_type"]): r for r in catalogue}


def reference_signals(reference: dict, sessions: set[str]) -> list[dict]:
    """Reference option alerts that MIA should cover (watchlists, ideas, activations)."""
    rows = []
    for a in reference.get("staged_alerts") or []:
        if a["session"] in sessions and a.get("stage") in {"WATCHLIST", "IDEA", "ACTIVATED"} and a.get("contract"):
            rows.append({"id": a["id"], "session": a["session"], "symbol": a["symbol"], "stage": a["stage"],
                         "option_type": a["contract"]["option_type"], "time": a.get("time")})
    staged_keys = {(r["session"], r["symbol"], r["option_type"]) for r in rows}
    for a in reference.get("alerts") or []:
        if a.get("kind") == "OPTION" and a.get("event") == "NEW_IDEA" and a["session"] in sessions:
            key = (a["session"], a["symbol"], a["contract"]["option_type"])
            if key not in staged_keys:
                rows.append({"id": a["id"], "session": a["session"], "symbol": a["symbol"], "stage": "IDEA",
                             "option_type": key[2], "time": a.get("time")})
    return rows


def reference_trades(reference: dict, sessions: set[str], catalogue: list[dict], bars: PremiumBars,
                     staged_cfg: dict) -> list[dict]:
    """Reference ideas with published entry/stop/targets as trades; entry time = activation.

    Activation: the matching ACTIVATED alert's time; else the idea time for "at" ideas; else the first minute at or
    after the idea (or its watchlist, else the session's CM_CAS open) where the premium traded at the entry, up to
    ideas.yaml ``staged.idea_expiry`` of that session (T-2496 / T-2500: a shared.session anchor resolved per session
    by ``params.staged_time``, the same cut-off MIA applies). Never-traded ideas are NOT_TRIGGERED.
    """
    import shared.session
    from ideas.ideas.params import staged_time
    lookup = _contract_lookup(catalogue)
    staged = [a for a in reference.get("staged_alerts") or [] if a["session"] in sessions]
    trades, seen = [], set()
    candidates = [a for a in staged if a.get("stage") in {"IDEA", "ACTIVATED"} and (a.get("published") or {}).get("stop")]
    candidates += [a for a in reference.get("alerts") or [] if a.get("kind") == "OPTION" and a.get("event") == "NEW_IDEA"
                   and a["session"] in sessions]
    for a in candidates:
        c, p = a["contract"], a["published"]
        name = c.get("underlying") or a["symbol"]
        key = (a["session"], name, c["expiry"], float(c["strike"]), c["option_type"], float(p["entry"]))
        if key in seen:
            continue
        seen.add(key)
        row = lookup.get((name, c["expiry"], float(c["strike"]), c["option_type"]))
        trade = {"system": "REFERENCE", "id": a["id"], "session": a["session"], "symbol": a["symbol"],
                 "option_type": c["option_type"], "tradingsymbol": row["tradingsymbol"] if row else None,
                 "lot_size": row["lot_size"] if row else None, "family": a.get("stage", "IDEA"), "notified": True,
                 "entry": float(p["entry"]), "stop": float(p["stop"]), "targets": [float(t) for t in p["targets"]],
                 "entry_at": None, "entered": False, "signals": {}, "status": None}
        day = date.fromisoformat(a["session"])
        activation = next((s for s in staged if s.get("stage") == "ACTIVATED" and s["symbol"] == a["symbol"]
                           and s.get("time") and (s.get("contract") or {}).get("strike") == c["strike"]
                           and float((s.get("published") or {}).get("entry", -1)) == float(p["entry"])), None)
        if activation:
            trade["entry_at"] = datetime.combine(day, time.fromisoformat(activation["time"]), IST)
            trade["activation_source"] = "published activation"
        elif p.get("condition") == "at" and a.get("time"):
            trade["entry_at"] = datetime.combine(day, time.fromisoformat(a["time"]), IST)
            trade["activation_source"] = "posted 'at' the price"
        elif trade["tradingsymbol"]:
            watch = next((s for s in staged if s.get("stage") == "WATCHLIST" and s["symbol"] == a["symbol"]
                          and s.get("time")), None)
            since = (a.get("time") or (watch or {}).get("time")
                     or shared.session.resolve_time("CM_CAS.open", day).strftime("%H:%M"))
            start = datetime.combine(day, time.fromisoformat(since), IST)
            cut = staged_time(staged_cfg, "idea_expiry", day)
            end, cutoff = datetime.combine(day, cut, IST), cut.strftime("%H:%M")
            series, _, _ = bars.get(trade["tradingsymbol"])
            hit = next((b for b in series if start <= b.ts <= end and b.high >= trade["entry"]), None)
            if hit:
                trade["entry_at"] = hit.ts
                trade["activation_source"] = f"first trade at entry after {since}"
            else:
                trade["activation_source"] = "series missing" if not series else f"never traded at entry {since}–{cutoff}"
        trade["entered"] = trade["entry_at"] is not None
        if a.get("time"):
            trade["signals"][a.get("stage", "IDEA")] = datetime.combine(day, time.fromisoformat(a["time"]), IST)
        trades.append(trade)
    return trades


def label_trades(trades: list[dict], bars: PremiumBars, cfg: dict) -> None:
    lab = cfg["validation"].get("labelling") or {}
    rules_base = {"ambiguous_bar_rule": lab.get("ambiguous_bar_rule", "stop_first")}
    sessions = int(lab.get("horizon_sessions", 1))
    noise_r = float(lab.get("noise_mfe_r", 0.5))
    for t in trades:
        t["label"] = None
        if not t["entered"]:
            t["outcome"] = "NOT_TRIGGERED"
            continue
        if not t.get("tradingsymbol") or not t.get("lot_size"):
            t["outcome"] = "NO_DATA"
            t["label"] = {"reason": "contract not in catalogue"}
            continue
        if t.get("stop") is None or not t.get("entry"):   # T-335: no stop / entry recorded: unlabelled, never guessed
            t["outcome"] = "NO_DATA"
            t["label"] = {"reason": "invalid levels (entry or stop missing)"}
            continue
        series, fine, interval = bars.get(t["tradingsymbol"])
        window, until = horizon_bars(series, t["entry_at"], sessions)
        # T-1342: the contract names the friction-table class; without it (T-3132) every net came back None, unmeasured
        rules = dict(rules_base, fine_bars=fine if interval != "1minute" else [], until=until,
                     bar_interval_minutes={"1minute": 1, "5minute": 5}.get(interval), symbol=t["tradingsymbol"])
        label = label_option_trade(float(t["entry"]), float(t["stop"]), t["targets"], int(t["lot_size"]), window,
                                   t["entry_at"], cfg["costs"], rules)
        label["bar_source"] = interval
        t["label"], t["outcome"] = label, label["outcome"]
        t["noise"] = label["outcome"] != "NO_DATA" and label["outcome"] != "T1_BEFORE_STOP" \
            and (label["mfe_r"] or 0.0) < noise_r


# ── aggregation ───────────────────────────────────────────────────────────────────────────────────────────────

def equity_stats(nets: list[float]) -> dict:
    """Total, expectancy per trade, worst trade and max drawdown (rupees) of a time-ordered net P&L list."""
    peak = cum = drawdown = 0.0
    for n in nets:
        cum += n
        peak = max(peak, cum)
        drawdown = max(drawdown, peak - cum)
    return {"trades": len(nets), "net_rupees": round(cum, 2),
            "expectancy_rupees": round(cum / len(nets), 2) if nets else None,
            "worst_trade_rupees": round(min(nets), 2) if nets else None, "max_drawdown_rupees": round(drawdown, 2)}


def summarise(trades: list[dict]) -> dict:
    """Aggregate labelled trades of one system (any number of sessions)."""
    entered = [t for t in trades if t["entered"]]
    labelled = sorted([t for t in entered if t["label"] and t["outcome"] in {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}],
                      key=lambda t: t["entry_at"])
    outcomes = Counter(t["outcome"] for t in trades)
    t1 = outcomes.get("T1_BEFORE_STOP", 0)
    decided = t1 + outcomes.get("STOP_FIRST", 0)
    stats = equity_stats([t["label"]["net_rupees"] for t in labelled])
    by_day: dict[str, float] = {}
    for t in labelled:
        by_day[t["session"]] = by_day.get(t["session"], 0.0) + t["label"]["net_rupees"]
    worst = min(labelled, key=lambda t: t["label"]["net_rupees"]) if labelled else None
    t1_minutes = sorted(t["label"]["time_to_t1_minutes"] for t in labelled if t["label"]["time_to_t1_minutes"] is not None)
    return {"ideas": len(trades), "entered": len(entered), "labelled": len(labelled), "outcomes": dict(outcomes),
            "accuracy": round(t1 / len(labelled), 3) if labelled else None,
            "accuracy_decided": round(t1 / decided, 3) if decided else None,
            **stats,
            "gross_rupees": round(sum(t["label"]["gross_rupees"] for t in labelled), 2),
            "cost_rupees": round(sum(t["label"]["cost_rupees"] for t in labelled), 2),
            "worst_trade": {"id": worst["id"], "symbol": worst["symbol"], "session": worst["session"],
                            "net_rupees": worst["label"]["net_rupees"]} if worst else None,
            "worst_day": (lambda d: {"session": d, "net_rupees": round(by_day[d], 2)})(min(by_day, key=by_day.get))
            if by_day else None,
            "noise": sum(1 for t in labelled if t.get("noise")),
            "ambiguous": sum(1 for t in labelled if t["label"]["ambiguous"]),
            "median_time_to_t1_minutes": t1_minutes[len(t1_minutes) // 2] if t1_minutes else None,
            # T-293 (additive): n, no-skill and break-even rates, interval, expectancy interval, MAE/MFE
            "baseline": baseline.block_from_trades([_baseline_row(t) for t in labelled])}


def _baseline_row(t: dict) -> dict:
    """Trade -> the shape backtest.baseline expects (risk/reward in rupees for the lot labelled)."""
    label = t["label"]
    qty = int(label.get("lot_size") or 0) * int(label.get("lots") or 1)
    entry, stop, t1 = label.get("entry"), label.get("stop"), label.get("t1")
    ok = qty and entry is not None and stop is not None and t1 is not None
    return {"outcome": t["outcome"], "net_rupees": label.get("net_rupees"), "session": t.get("session"),
            "risk_rupees": (entry - stop) * qty if ok else None, "reward_rupees": (t1 - entry) * qty if ok else None,
            "cost_rupees": label.get("cost_rupees"), "mfe_r": label.get("mfe_r"), "mae_r": label.get("mae_r")}


def coverage(ref_signals: list[dict], mia: list[dict]) -> dict:
    """Share of reference alerts where MIA had an idea on the same underlying/direction/session, plus timing."""
    rows = []
    for r in ref_signals:
        same = [m for m in mia if m["session"] == r["session"] and m["symbol"] == r["symbol"]
                and m["option_type"] == r["option_type"]]
        row = {"id": r["id"], "session": r["session"], "symbol": r["symbol"], "option_type": r["option_type"],
               "stage": r["stage"], "reference_time": r["time"], "covered_any": bool(same),
               "covered_notified": any(m.get("signal_notified", m["notified"]) for m in same)}
        if same and r["time"]:
            ref_at = datetime.combine(date.fromisoformat(r["session"]), time.fromisoformat(r["time"]), IST)
            stage_times = [at for m in same for typ, at in m["signals"].items() if typ in STAGE_MATCH[r["stage"]]]
            any_times = [at for m in same for at in m["signals"].values()]
            if stage_times:
                row["mia_time"] = _hm(min(stage_times))
                row["timing_delta_minutes"] = round((min(stage_times) - ref_at).total_seconds() / 60)
            if any_times:
                row["first_mia_signal"] = _hm(min(any_times))
                row["first_signal_delta_minutes"] = round((min(any_times) - ref_at).total_seconds() / 60)
        rows.append(row)
    deltas = sorted(r["timing_delta_minutes"] for r in rows if "timing_delta_minutes" in r)
    return {"reference_alerts": len(rows), "covered_any": sum(r["covered_any"] for r in rows),
            "covered_notified": sum(r["covered_notified"] for r in rows),
            "coverage_any": round(sum(r["covered_any"] for r in rows) / len(rows), 3) if rows else None,
            "coverage_notified": round(sum(r["covered_notified"] for r in rows) / len(rows), 3) if rows else None,
            "median_timing_delta_minutes": deltas[len(deltas) // 2] if deltas else None,
            "timed_pairs": len(deltas), "rows": rows}


def build(sessions: list[str], ideas: list[dict], reference: dict, catalogue: list[dict], bars: PremiumBars,
          cfg: dict, mode: str, mia_data_sessions: set[str] | None = None) -> dict:
    """``mia_data_sessions``: sessions for which MIA output exists at all (F9-10). Default: sessions with at least
    one stored idea of any kind. Sessions outside it are reported as "no data", never as MIA scoring zero."""
    wanted = set(sessions)
    if mia_data_sessions is None:
        mia_data_sessions = {str(i.get("opened_session")) for i in ideas}
    with_data = [s for s in sessions if s in mia_data_sessions]
    without_data = [s for s in sessions if s not in mia_data_sessions]
    mia = mia_trades(ideas, wanted)
    ref = reference_trades(reference, wanted, catalogue, bars, cfg["ideas"].get("staged") or {})
    label_trades(mia + ref, bars, cfg)
    signals = reference_signals(reference, wanted)
    per_session = {}
    for s in sessions:
        per_session[s] = {
            "mia_notified": summarise([t for t in mia if t["session"] == s and t["notified"]]),
            "mia_all": summarise([t for t in mia if t["session"] == s]),
            "reference": summarise([t for t in ref if t["session"] == s]),
            "coverage": coverage([r for r in signals if r["session"] == s], mia),
            "mia_data": s in mia_data_sessions}
    # Coverage and MIA totals only over sessions where MIA output exists; reference totals over all sessions.
    overall = {"mia_notified": summarise([t for t in mia if t["notified"]]), "mia_all": summarise(mia),
               "reference": summarise(ref), "coverage": coverage([r for r in signals if r["session"] in with_data], mia),
               "mia_data": bool(with_data), "sessions_without_mia_data": without_data,
               "reference_alerts_without_mia_data": sum(1 for r in signals if r["session"] not in mia_data_sessions)}

    def slim(t: dict) -> dict:
        label = t.get("label") or {}
        return {k: v for k, v in {
            "system": t["system"], "id": t["id"], "session": t["session"], "symbol": t["symbol"],
            "option_type": t["option_type"], "tradingsymbol": t["tradingsymbol"], "family": t["family"],
            "notified": t["notified"], "signal_notified": t.get("signal_notified"), "entry": t["entry"], "stop": t["stop"], "targets": t["targets"],
            "entry_at": t["entry_at"].isoformat() if t["entry_at"] else None, "outcome": t["outcome"],
            "activation_source": t.get("activation_source"), "noise": t.get("noise"),
            **{k: label.get(k) for k in ("first_touch_at", "ambiguous", "exit_price", "mfe_r", "mae_r",
                                          "time_to_t1_minutes", "gross_rupees", "cost_rupees", "net_rupees",
                                          "r_multiple", "bar_source", "reason")}}.items()}
    return {"generated_at": datetime.now(IST).isoformat(), "mode": mode.upper(), "sessions": sessions,
            "config_versions": cfg["versions"],
            "definitions": {
                "notified": "MarketMind trades whose entry event (ACTIVATED for staged, NEW_IDEA for intraday) was sent inside "
                            "the notification budget; a notified watchlist/idea notice alone counts as coverage only",
                "no_data": "no MarketMind ideas, events or live-session recording exist for the session; MarketMind is not scored "
                           "there and its reference alerts are left out of coverage",
                "accuracy": "T1 traded before the stop / labelled trades (NEITHER counts against); accuracy_decided "
                            "excludes NEITHER. Always read with net_rupees.",
                "net_rupees": "1 lot, exit at T1 or stop (gap fills at the open), else last close in the horizon; "
                              "costs from config/costs.yaml incl. slippage",
                "timing_delta_minutes": "MarketMind time of the same stage minus reference time (negative = MarketMind earlier)",
                "noise": f"entered, not T1-first, and MFE < {cfg['validation'].get('labelling', {}).get('noise_mfe_r')} R",
                "ambiguous": "a bar touched stop and T1 and finer bars could not order them; counted per "
                             "labelling.ambiguous_bar_rule"},
            "per_session": per_session, "overall": overall, "trades": [slim(t) for t in mia + ref]}


# ── report ────────────────────────────────────────────────────────────────────────────────────────────────────

def _fmt(value, suffix: str = "") -> str:
    return "—" if value is None else f"{value}{suffix}"


def render(report: dict) -> str:
    lines = [f"# Scoreboard — {report['sessions'][0]} to {report['sessions'][-1]} ({report['mode']})", "",
             "Same rules and costs for both systems. Accuracy = T1 before stop; always read it with net rupees "
             "(1 lot, after costs). Small samples are not evidence of edge. Reference alerts are external "
             "observations, not MarketMind recommendations.", "",
             f"Config: costs `{report['config_versions']['costs']}` (as of {report['config_versions']['costs_as_of']}), "
             f"validation `{report['config_versions']['validation']}`, ideas `{report['config_versions']['ideas']}`.", "",
             "| Session | System | Ideas | Entered | Labelled | Accuracy | Acc. decided | Net ₹ | Expectancy ₹ | Worst trade ₹ "
             "| Max DD ₹ | Noise | Ambiguous |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    def row(name, s, title):
        return (f"| {name} | {title} | {s['ideas']} | {s['entered']} | {s['labelled']} | {_fmt(s['accuracy'])} | "
                f"{_fmt(s['accuracy_decided'])} | {s['net_rupees']} | {_fmt(s['expectancy_rupees'])} | "
                f"{_fmt(s['worst_trade_rupees'])} | {s['max_drawdown_rupees']} | {s['noise']} | {s['ambiguous']} |")
    no_data = "| {} | {} | no data | — | — | — | — | — | — | — | — | — | — |"
    for session, block in list(report["per_session"].items()) + [("**All**", report["overall"])]:
        for key, title in (("mia_notified", "MarketMind notified"), ("mia_all", "MarketMind all"), ("reference", "Reference")):
            missing = key != "reference" and not block.get("mia_data", True)
            lines.append(no_data.format(session, title) if missing else row(session, block[key], title))
    lines += ["", "## Reporting baseline (T-293)", "",
              "An accuracy figure is shown only with its n, the no-skill rate for the same stop/target geometry and the "
              "break-even rate after costs; below the minimum n it is withheld.", ""]
    for key, title in (("mia_notified", "MarketMind notified"), ("mia_all", "MarketMind all"), ("reference", "Reference")):
        b = (report["overall"].get(key) or {}).get("baseline")
        lines.append(f"- {title}: " + (b["text"] if b else "no labelled trades"))
    cov = report["overall"]["coverage"]
    absent = report["overall"].get("sessions_without_mia_data") or []
    if absent:
        lines += ["", f"**No MarketMind data** for {', '.join(absent)} (no ideas, events or live-session recording): MarketMind is "
                      f"not scored there, and its {report['overall'].get('reference_alerts_without_mia_data', 0)} "
                      "reference alert(s) are excluded from coverage. This is missing data, not MarketMind missing alerts."]
    lines += ["", "## Coverage and timing", "",
              f"- Reference alerts: {cov['reference_alerts']} · covered by any MarketMind idea {cov['covered_any']} "
              f"({_fmt(cov['coverage_any'])}) · by a notified MarketMind idea {cov['covered_notified']} ({_fmt(cov['coverage_notified'])})",
              f"- Median timing delta (same stage): {_fmt(cov['median_timing_delta_minutes'], ' min')} over {cov['timed_pairs']} pairs", "",
              "| Session | Reference | Symbol | Side | Stage | Ref time | MarketMind same stage | Δ min | First MarketMind signal | Δ min | Notified |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in [r for block in report["per_session"].values() if not block.get("mia_data", True)
              for r in block["coverage"]["rows"]]:
        lines.append(f"| {r['session']} | {r['id']} | {r['symbol']} | {r['option_type']} | {r['stage']} "
                     f"| {_fmt(r['reference_time'])} | — | — | — | — | no data |")
    for r in cov["rows"]:
        lines.append(f"| {r['session']} | {r['id']} | {r['symbol']} | {r['option_type']} | {r['stage']} | {_fmt(r['reference_time'])} "
                     f"| {_fmt(r.get('mia_time'))} | {_fmt(r.get('timing_delta_minutes'))} | {_fmt(r.get('first_mia_signal'))} "
                     f"| {_fmt(r.get('first_signal_delta_minutes'))} | {'yes' if r['covered_notified'] else ('silent' if r['covered_any'] else 'no')} |")
    lines += ["", "## Reference trades", "", "| Session | Id | Contract | Entry | Stop | T1 | Entered | Outcome | Net ₹ | Ambiguous | Activation |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in [t for t in report["trades"] if t["system"] == "REFERENCE"]:
        lines.append(f"| {t['session']} | {t['id']} | {_fmt(t['tradingsymbol'])} | {t['entry']} | {t['stop']} | {t['targets'][0]} "
                     f"| {_fmt((t['entry_at'] or '')[11:16] or None)} | {t['outcome']} | {_fmt(t.get('net_rupees'))} "
                     f"| {_fmt(t.get('ambiguous'))} | {_fmt(t.get('activation_source'))} |")
    notified = [t for t in report["trades"] if t["system"] == "MIA" and t["notified"] and t["entry_at"]]
    lines += ["", "## MarketMind notified trades", "", "| Session | Entry | Contract | Family | Entry ₹ | Stop | T1 | Outcome | Net ₹ | MFE R | Ambiguous | Bars |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in sorted(notified, key=lambda t: t["entry_at"]):
        lines.append(f"| {t['session']} | {t['entry_at'][11:16]} | {_fmt(t['tradingsymbol'])} | {t['family']} | {t['entry']} | {t['stop']} "
                     f"| {t['targets'][0] if t['targets'] else '—'} | {t['outcome']} | {_fmt(t.get('net_rupees'))} | {_fmt(t.get('mfe_r'))} "
                     f"| {_fmt(t.get('ambiguous'))} | {_fmt(t.get('bar_source'))} |")
    lines += ["", "## Definitions", ""] + [f"- **{k}**: {v}" for k, v in report["definitions"].items()]
    return "\n".join(lines) + "\n"


def mia_data_sessions(db: Path, mode: str, sessions: list[str], ideas: list[dict], data_dir: Path) -> set[str]:
    """Sessions with any MIA output (F9-10): an idea opened that day, an idea event dated that day, or (live) a
    live-session recorder log. SELECT-only on the store."""
    import sqlite3
    from ideas.ideas.store import IdeaStore
    found = {str(i.get("opened_session")) for i in ideas} & set(sessions)
    try:
        with IdeaStore(Path(db), "REPLAY" if mode == "replay" else "LIVE").connect() as conn:
            for s in sessions:
                if s not in found and conn.execute("SELECT 1 FROM idea_events WHERE substr(at, 1, 10)=? LIMIT 1",
                                                   (s,)).fetchone():
                    found.add(s)
    except sqlite3.OperationalError:   # store never initialised: no events table yet
        pass
    for s in sessions:
        if (Path(data_dir) / "live_sessions" / s / "session_log.jsonl").exists():
            found.add(s)
    return found


def load_ideas(db: Path, mode: str, sessions: list[str]) -> list[dict]:
    from ideas.ideas.store import IdeaStore
    if not Path(db).exists():
        raise SystemExit(f"idea database not found: {db}")
    store = IdeaStore(Path(db), "REPLAY" if mode == "replay" else "LIVE")  # SELECT-only use; never initialised
    out = []
    for s in sessions:
        out += store.ideas(session=s, limit=100000)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", nargs="+", required=True)
    parser.add_argument("--mode", choices=["replay", "live"], default="replay")
    parser.add_argument("--data-dir", default=str(BACKTEST_DATA_DIR), help="backtest data (bar caches, catalogue)")
    parser.add_argument("--ideas-db", default=None,
                        help="replay: required (a Test-a-day run's sandbox database); live: orchestrator/data/orchestrator.sqlite3")
    parser.add_argument("--reference", default=str(LAB / "reference_alerts.json"))
    parser.add_argument("--out", default=str(reports_dir()), help="default: backtest.paths.reports_dir()")
    args = parser.parse_args()
    sessions = sorted(date.fromisoformat(s).isoformat() for s in args.sessions)
    data = Path(args.data_dir)
    if args.mode == "replay" and not args.ideas_db:
        parser.error("--mode replay needs --ideas-db (the shared replay.sqlite3 is retired, T-1851/T-1857)")
    db = Path(args.ideas_db) if args.ideas_db else IDEAS_DATA_DIR / "orchestrator.sqlite3"
    cfg = load_configs()
    catalogue_path = data / "catalogue" / "nfo_options.json"
    catalogue = json.loads(catalogue_path.read_text(encoding="utf-8"))["rows"] if catalogue_path.exists() else []
    reference = json.loads(Path(args.reference).read_text(encoding="utf-8"))
    ideas = load_ideas(db, args.mode, sessions)
    report = build(sessions, ideas, reference, catalogue, PremiumBars(data), cfg, args.mode,
                   mia_data_sessions(db, args.mode, sessions, ideas, data))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"scoreboard_{sessions[0]}_{sessions[-1]}_{args.mode}"
    (out / f"{stem}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (out / f"{stem}.md").write_text(render(report), encoding="utf-8")
    print(f"written {out / stem}.json and .md")
    # T-252 evidence loop: say how many entered MIA ideas got a label; labelling none of them is a failure, not a
    # success with an empty file (5 Oct: 0 of 67 labelled while the job read SUCCESS).
    entered = [t for t in report["trades"] if t["system"] == "MIA" and t.get("entry_at")]
    labelled = [t for t in entered if t.get("outcome") in {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}]
    detail = f"{len(labelled)} of {len(entered)} entered MarketMind ideas labelled for {', '.join(sessions)}"
    from jobs.result import report as job_report
    job_report(len(labelled), len(labelled), len(entered), detail=detail)
    print(detail)
    if entered and not labelled:
        print("FAILED: no entered idea could be labelled (option minute bars missing: run session_options)",
              file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
