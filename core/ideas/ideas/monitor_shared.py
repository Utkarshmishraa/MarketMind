"""T-2128 / T-2131: market-wide facts sent ONCE per GET /api/ideas/monitor body (default and view=desk).

Root cause (29 Oct: the default body of 60 pending ideas at 457,700 B over its 450,000 B budget, view=desk at 398,896 of
400,000 B after T-2111 added desk_action / watch_reason / paper): every queue card repeated facts that are the same for
the whole market and the whole build: the India VIX backdrop (~300 B a card), the risk.yaml option_quality limits its
quote was judged on, the risk.yaml config stamp of its gate, the backtest statistics' build stamp, the guardrails.yaml
policy words (advisory, never blocking, on / off), and each results /
RBI / Budget calendar event in its window (the RBI and Budget days are on every card of the window).

The rule (one place, read by core/web/lib/desk-logic/desk-rows.js joinSharedFacts, which puts every card back together):
- ``body.shared.facts[name] = {"path": [...], "key": k, "value": v}``: v is the value most cards carried at
  ``row[path...][k]`` (path [] = the row itself). A card whose block had exactly v leaves the key out; a card with
  another value keeps its own; a block that had no such key carries it as null, so a reader never borrows a fact the
  card did not have. A fact only one card carries stays on that card.
- ``body.shared.events[id]`` = one calendar event; each card's ``event_check.events`` lists the ids of its events.
- T-3115 ``body.shared.checks[name] = {"label": .., "unit": ..}``: the words of one gate check (one rule, ~470 B a card over
  its 11 checks), left out of each check in ``risk_gate.checks`` that had exactly them; a check with another value keeps
  its own, a check with no such key carries it as null.
- ``body.shared.advisories[id]`` = one backtest verdict {text, tone, grade, n} (D-013 put the chip on every card; cards
  of one family and build carry the same verdict, ~240 B a card): a card whose ``backtest_advisory`` two or more cards
  carry sends its id (a string) instead; a verdict only one card carries stays on the card as its dict.
Nothing is dropped: GET /api/ideas/inbox/{event_id} still carries every block whole. Pure on its input apart
from the in-place edit of the freshly encoded body it is given (router.shape_monitor encodes a copy first)."""
from __future__ import annotations

import json
from collections import Counter

QUEUE_LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")
# (name in body.shared.facts, the row block that carries it, its key): facts that are one value per build, never a
# card's own evaluation
SHARED_FACTS = (("vix", (), "vix"),
                ("liquidity_limits", ("liquidity",), "limits"),
                ("risk_config", ("risk_gate",), "config_source"),
                ("backtest_generated_at", ("backtest",), "generated_at"),
                ("backtest_config_version", ("backtest",), "config_version"),
                ("backtest_costs_version", ("backtest",), "costs_version"),
                ("backtest_horizon_sessions", ("backtest",), "horizon_sessions"),
                ("backtest_lots", ("backtest",), "lots"),
                # guardrails.yaml is one file: advisory by rule (D-006), on or off for every card
                ("guardrails_enforcement", ("guardrails",), "enforcement"),
                ("guardrails_blocking", ("guardrails",), "blocking"),
                ("guardrails_enabled", ("guardrails",), "enabled"))
CHECK_WORDS = ("label", "unit")   # T-3115
RULE = ("market-wide facts sent once: a card block without the key reads facts[name].value at path/key (null = the "
        "card has none); event_check.events lists ids of events; a risk_gate check without label / unit reads "
        "checks[its name]; a backtest_advisory that is a string reads advisories[that id]")


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _rows(body: dict) -> list[dict]:
    queue = body.get("queue")
    if not isinstance(queue, dict):
        return []
    return [r for lane in QUEUE_LANES if isinstance(queue.get(lane), list) for r in queue[lane] if isinstance(r, dict)]


def _block(row: dict, path: tuple) -> dict | None:
    block = row
    for part in path:
        block = block.get(part) if isinstance(block, dict) else None
    return block if isinstance(block, dict) else None


def _share_fact(rows: list[dict], path: tuple, key: str):
    """The shared value and whether it was shared (two or more cards carry it); the cards edited in place."""
    blocks = [b for b in (_block(r, path) for r in rows) if b is not None]
    counts = Counter(_canon(b[key]) for b in blocks if b.get(key) is not None)
    if not counts:
        return None, False
    canon, n = counts.most_common(1)[0]
    if n < 2:
        return None, False
    value = None
    for b in blocks:
        if key not in b:
            b[key] = None
        elif b[key] is not None and _canon(b[key]) == canon:
            value = b.pop(key)
    return value, True


def _share_events(rows: list[dict]) -> dict:
    table: dict[str, dict] = {}
    by_canon: dict[str, str] = {}
    for row in rows:
        ev = row.get("event_check")
        if not isinstance(ev, dict) or not isinstance(ev.get("events"), list):
            continue
        ids = []
        for event in ev["events"]:
            canon = _canon(event)
            if canon not in by_canon:
                base = "|".join(str(event.get(k) or "") for k in ("kind", "date", "symbol")) \
                    if isinstance(event, dict) else "event"
                eid, n = base, 1
                while eid in table:
                    n += 1
                    eid = f"{base}#{n}"
                table[eid], by_canon[canon] = event, eid
            ids.append(by_canon[canon])
        ev["events"] = ids
    return table


def _share_checks(rows: list[dict]) -> dict:
    """T-3115: each gate check's words sent once: the module rule's fact rule, per check name."""
    by_name: dict[str, list[dict]] = {}
    for row in rows:
        gate = row.get("risk_gate")
        for check in gate.get("checks") or [] if isinstance(gate, dict) else []:
            if isinstance(check, dict) and isinstance(check.get("name"), str):
                by_name.setdefault(check["name"], []).append(check)
    table: dict[str, dict] = {}
    for name, checks in by_name.items():
        for key in CHECK_WORDS:
            counts = Counter(c[key] for c in checks if isinstance(c.get(key), str))
            if not counts or counts.most_common(1)[0][1] < 2:
                continue
            value = counts.most_common(1)[0][0]
            table.setdefault(name, {})[key] = value
            for check in checks:
                if key not in check:
                    check[key] = None
                elif check[key] == value:
                    del check[key]
    return table


def _share_advisories(rows: list[dict]) -> dict:
    """D-013: each backtest verdict carried by two or more cards sent once (body.shared.advisories, the module rule)."""
    counts = Counter(_canon(r["backtest_advisory"]) for r in rows if isinstance(r.get("backtest_advisory"), dict))
    table: dict[str, dict] = {}
    ids: dict[str, str] = {}
    for row in rows:
        advice = row.get("backtest_advisory")
        if not isinstance(advice, dict) or counts[canon := _canon(advice)] < 2:
            continue
        if canon not in ids:
            ids[canon] = f"a{len(ids)}"
            table[ids[canon]] = advice
        row["backtest_advisory"] = ids[canon]
    return table


def share(body: dict) -> dict:
    """The encoded /monitor body with its market-wide facts in ``body.shared`` (see the module rule)."""
    rows = _rows(body)
    if not rows:
        return body
    facts = {}
    for name, path, key in SHARED_FACTS:
        value, shared = _share_fact(rows, path, key)
        if shared:
            facts[name] = {"path": list(path), "key": key, "value": value}
    events = _share_events(rows)
    checks = _share_checks(rows)
    advisories = _share_advisories(rows)
    if facts or events or checks or advisories:   # a body with nothing market-wide to share keeps its shape
        body["shared"] = {"rule": RULE, "facts": facts, "events": events, "checks": checks, "advisories": advisories}
    return body
