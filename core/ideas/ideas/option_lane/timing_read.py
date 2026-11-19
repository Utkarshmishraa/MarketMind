"""T-4012 (owner 19 Nov 2026: alert time 113 s at p95 against a 10 s target, 20 s hard): where the seconds of a lane alert
go, read from what the lane stored, for the System page's lane card.

One alert's chain: signal candle close -> the lane run began (``wait``) -> bars and triggers read (``detected``) -> quote read
(first read and the short re-reads) -> gates (contract choice, qualification, fire-time checks) -> the decision written ->
the confirmation step (decision written to the alert sent: alerts/lifecycle) -> the alert stored -> shown in a tab (the
delivery record). The first part is the per-stage record every decision stores (option_lane/stages.py, lane log quote_json
``stages``); the last three come from the alert and its audit trail. A stage the store has no value for is left out of its
percentiles, never counted as zero. Read only; nothing here decides anything.

The budget is the lane's own (config/ideas.yaml option_lane target_delay_s 10 s typical, hard_delay_s 20 s; UNCALIBRATED
engineering targets, registry rows rules.option_lane_*): the card shows the last session's p50 and p95 against them.
"""
from __future__ import annotations

import json
from datetime import datetime

from shared.observability.percentile import nearest_rank

# the stage groups of the chain, in order, each the sum of the lane's recorded stages (stages.py) it covers
GROUPS = (("wait", "Waiting for the run", ("wait",)), ("detected", "Bars and triggers read", ("bars", "triggers")),
          ("quote", "Quote read and re-reads", ("quotes", "reread")),
          ("gates", "Contract, qualification and checks", ("choose", "qualify", "checks")),
          ("write", "Decision written", ("write",)))
LABEL = "UNCALIBRATED budget: 10 s typical, 20 s hard (config/ideas.yaml option_lane)"


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile (``p`` in percent) through the one shared helper; None when there are no values."""
    got = nearest_rank(values, p / 100)
    return None if got is None else round(got, 1)


def _spread(values: list[float]) -> dict:
    return {"n": len(values), "p50_s": percentile(values, 50), "p95_s": percentile(values, 95),
            "max_s": round(max(values), 1) if values else None}


def _seconds(later: str | None, earlier: str | None) -> float | None:
    try:
        return round((datetime.fromisoformat(str(later)) - datetime.fromisoformat(str(earlier))).total_seconds(), 1) \
            if later and earlier else None
    except ValueError:
        return None


def alert_rows(store, session: str) -> list[dict]:
    """The session's lane alerts (ALERTED rows, one per trigger) with what each stored: the candle close, the decision
    time, the stage record, and the time its alert was sent and first shown in a tab (None where there is none)."""
    from ideas.alerts.service import ENTRY_KINDS, NOTIFY_SHOWN
    kinds = ",".join("?" * len(ENTRY_KINDS))
    with store.connect() as conn:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alerts'").fetchone() is not None
        alert = (f"(SELECT MIN(a.first_fired_at) FROM alerts a WHERE a.idea_id=l.idea_id AND a.session=l.session AND"
                 f" a.kind IN ({kinds}) AND a.test=0)") if has else "NULL"
        shown = (f"(SELECT MIN(e.at) FROM alert_events e JOIN alerts a ON a.alert_id=e.alert_id WHERE a.idea_id=l.idea_id"
                 f" AND a.session=l.session AND a.kind IN ({kinds}) AND e.action=? AND e.at>=a.first_fired_at)") if has else "NULL"
        args = (*ENTRY_KINDS, *ENTRY_KINDS, NOTIFY_SHOWN) if has else ()
        rows = conn.execute(f"SELECT l.trigger_id, l.bar_close_at, l.fired_at, json_extract(l.quote_json, '$.stages'),"
                            f" {alert}, {shown} FROM option_lane_log l WHERE l.mode=? AND l.session=? AND l.state='ALERTED'"
                            f" GROUP BY l.trigger_id ORDER BY l.fired_at", (*args, store.mode, session)).fetchall()
    out = []
    for trigger_id, candle, decided, stages, sent, seen in rows:
        try:
            stages = json.loads(stages) if isinstance(stages, str) else None
        except ValueError:
            stages = None
        out.append({"trigger_id": trigger_id, "candle_close": candle, "decided_at": decided, "stages": stages,
                    "sent_at": sent, "shown_at": seen})
    return out


def build(rows: list[dict], session: str | None, target_s: float, hard_s: float) -> dict:
    """The card's body: p50 / p95 of every part of the chain and of the whole (candle close to alert sent), and how many
    alerts were over the target and the hard limit."""
    totals, parts = [], {key: [] for key, _, _ in GROUPS}
    decision, confirm, shown = [], [], []
    for r in rows:
        if (d := _seconds(r["decided_at"], r["candle_close"])) is not None:
            decision.append(d)
        if (c := _seconds(r["sent_at"], r["decided_at"])) is not None:
            confirm.append(max(0.0, c))
        if (t := _seconds(r["sent_at"], r["candle_close"])) is not None:
            totals.append(t)
        if (s := _seconds(r["shown_at"], r["sent_at"])) is not None:
            shown.append(max(0.0, s))
        seconds = ((r.get("stages") or {}).get("seconds") or {})
        for key, _, names in GROUPS:
            got = [seconds[n] for n in names if isinstance(seconds.get(n), (int, float))]
            if got:
                parts[key].append(sum(got))
    chain = [{"key": key, "label": label, **_spread(parts[key])} for key, label, _ in GROUPS]
    chain += [{"key": "confirmation", "label": "Confirmation step", **_spread(confirm)},
              {"key": "shown", "label": "Shown in a tab", **_spread(shown)}]
    over = lambda limit: sum(1 for t in totals if t > limit)   # noqa: E731
    text = (f"{len(totals)} alert(s): half arrived within {percentile(totals, 50):g} s of the candle close, 95 % within "
            f"{percentile(totals, 95):g} s (target {target_s:g} s, hard {hard_s:g} s)") if totals else \
        "no alert with a recorded time in this session yet"
    return {"status": "ok", "session": session, "label": LABEL, "target_s": target_s, "hard_s": hard_s,
            "alerts": len(rows), "candle_to_decision": _spread(decision), "candle_to_alert": _spread(totals),
            "over_target": over(target_s), "over_hard": over(hard_s), "chain": chain, "text": text,
            "stage_records": sum(1 for r in rows if r.get("stages"))}
