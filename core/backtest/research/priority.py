"""The paper priority list (owner 12 Nov 2026: "Keep analyzing which strategy is working as per paper trade ... make sure
their alerts reach the Desk on priority and with alerts"). PAPER / SIMULATED, decision support only.

One rule, numbers in config/alerts.yaml ``priority_list`` (UNCALIBRATED: chosen before reading the result, no primary
source). Every night it re-scores every idea family and My strategy setup on its paper record and writes the list, so a
setup is promoted or dropped with no code change:

* the record: the paper ledger's LIVE, CLOSED option rows priced on a recorded quote (the one proof rule,
  shared.contracts.provenance: a MODELLED fill never counts), the newest ``lookback_sessions`` sessions;
* each row is replayed under the STRESS execution model (backtest.research.execution via the lane scorecard's own
  ``simulate``: p90 spread, 2 ticks slippage a side, late entry, T1 only on a 2-tick trade-through, plan exit). A trade
  held past its own session is not covered by that one-session replay and is counted as not judged, never guessed;
* per setup: trades, win rate, paper net after costs, net under stress, the two periods (the earlier and later half of
  its sessions) under stress, the worst day under stress, t of the stress result per trade;
* eligible (PAPER LEADER) when ALL hold: at least ``min_trades`` stress-judged trades over ``min_sessions`` sessions, the
  stress replay covers at least ``min_stress_coverage`` of its paper trades, paper net and stress net both above zero,
  both periods above zero under stress, and its worst stress day loses at most ``max_worst_day_share`` of its stress
  net. PAPER STRONG additionally needs ``proven.min_trades`` trades, ``proven.min_sessions`` sessions and t >= ``proven.min_t``.
  Anything else: NOT LISTED. T-3364 (board review 12 Nov): these are paper-ranking words of their own, never the research
  library's PROVEN / SMALL EDGE (``research_rules.tier_of``, the one grader): this rule has no luck test across the
  setups it compares and re-picks nightly, so the label says how many setups were compared and that luck is not ruled
  out. A setup that cannot be measured fails closed (not listed).

The list (``priority.json`` in the scorecard folder, $MIA_SCORECARD_DIR) carries each entry's evidence and is valid for
``valid_sessions`` sessions after the one it was built on (a list the night did not rebuild stops promoting). The ideas
service reads it (ideas/ideas/priority_list.py): a listed setup's alerts rank first on the Desk, carry the label and
always ring. Priority never passes an alert-quality or approval check: an alert that was not raised is not raised.

Run by the lane_scorecard after-close job (scorecard.main, after the session card), or alone:
    python -m backtest.research.priority --session 2026-11-11 [--ledger L] [--data-dir R] [--out DIR] [--rule F]
Read-only on the stores; the stress replay of each session is kept in ``<out>/stress/<session>.json`` so a night only
replays sessions it has not seen. No Kite, no order, nothing approved.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import yaml

SCHEMA = "paper_priority/1"
FILE_NAME = "priority.json"
STRESS_DIR = "stress"
STRESS_SCHEMA = "paper_stress/1"
LABEL = ("PAPER / SIMULATED: paper trades priced on a recorded quote, 1 lot each, after costs; stress = the execution-aware "
         "replay's stress model (p90 spread, 2 ticks slippage a side, late entry). Decision support only: no order.")
STRONG, LEADER, NOT_LISTED = "PAPER STRONG", "PAPER LEADER", "NOT LISTED"
LISTED = (STRONG, LEADER)
WORDS = {STRONG: "Priority: strong on paper", LEADER: "Priority: paper leader"}
LUCK = "best of {n} setups compared on paper, luck not ruled out"
ALERTS_YAML = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"
RULE_KEYS = ("lookback_sessions", "min_trades", "min_sessions", "min_stress_coverage", "max_worst_day_share",
             "valid_sessions")
OVERNIGHT = "held past its session: the one-session stress replay does not cover it"


def load_rule(path: Path | None = None) -> dict:
    """The validated ``priority_list`` block of config/alerts.yaml. Raises ValueError (the list is then not written)."""
    raw = yaml.safe_load(Path(path or ALERTS_YAML).read_text(encoding="utf-8")) or {}
    block = raw.get("priority_list")
    if not isinstance(block, dict):
        raise ValueError("alerts.yaml priority_list is missing")
    try:
        rule = {k: float(block[k]) for k in RULE_KEYS}
        proven = block["proven"]
        rule["proven"] = {"min_trades": float(proven["min_trades"]), "min_sessions": float(proven["min_sessions"]),
                          "min_t": float(proven["min_t"])}
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"alerts.yaml priority_list invalid: {exc!r}") from exc
    if not (0 < rule["min_stress_coverage"] <= 1 and 0 <= rule["max_worst_day_share"] <= 1
            and min(rule["lookback_sessions"], rule["min_trades"], rule["min_sessions"], rule["valid_sessions"]) >= 1):
        raise ValueError(f"alerts.yaml priority_list out of range: {block!r}")
    return rule


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def is_proof(row: dict) -> bool:
    """A LIVE option row priced on a recorded quote (the one proof rule; a MODELLED fill never counts)."""
    from shared.contracts import provenance
    try:
        kind = provenance.of(provenance.record_label(row, row, None), "paper")
    except KeyError:
        return False
    return provenance.counts_as_paper_proof(kind)


def ledger_rows(ledger_path: Path) -> list[dict]:
    """Every LIVE CLOSED option row with a net after costs, read-only (``[]`` when the ledger is not built)."""
    from backtest.research.scorecard import ReadOnly
    if not Path(ledger_path).is_file():
        return []
    with ReadOnly(ledger_path).connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_ledger'").fetchone():
            return []
        return [dict(r) for r in conn.execute(
            "SELECT * FROM paper_ledger WHERE provenance='LIVE' AND status='CLOSED' AND kind='OPTION'"
            " AND net_rupees_1_lot IS NOT NULL ORDER BY session, entry_at")]


def recent(rows: list[dict], lookback: int) -> list[dict]:
    """The rows of the newest ``lookback`` sessions of the record."""
    keep = set(sorted({r["session"] for r in rows})[-int(lookback):])
    return [r for r in rows if r["session"] in keep]


def overnight(row: dict) -> bool:
    """The trade closed on a later day than its session (a multi-session hold)."""
    return bool(row.get("exit_at")) and str(row["exit_at"])[:10] > str(row["session"])


def as_alert(row: dict) -> dict:
    """A ledger row in the shape the lane scorecard's ``simulate`` reads (the alert's ask = the paper entry fill)."""
    return {"trigger_id": row["idea_id"], "idea_id": row["idea_id"], "symbol": row.get("symbol"),
            "contract": row.get("tradingsymbol"), "fired_at": row.get("entry_at"),
            "entry": _num(row.get("entry_fill")) or _num(row.get("card_entry")), "stop": _num(row.get("stop")),
            "t1": _num(row.get("target_1")), "lot": _num(row.get("lot_size"))}


def stress_of_session(rows: list[dict], session: str, data_dir: Path, cache: Path | None, simulate=None) -> dict:
    """{idea_id: stress net or None} of one session's rows: the cached file's, replaying only rows it does not hold."""
    have: dict = {}
    path = cache / f"{session}.json" if cache else None
    if path and path.is_file():
        body = json.loads(path.read_text(encoding="utf-8"))
        if body.get("schema") == STRESS_SCHEMA:
            have = body.get("rows") or {}
    todo = [r for r in rows if r["idea_id"] not in have]
    if todo:
        if simulate is None:
            from backtest.research.scorecard import simulate
        same_day = [r for r in todo if not overnight(r) and r.get("entry_at")]
        sims = simulate([as_alert(r) for r in same_day], session, Path(data_dir), models=("stress",)) if same_day else {}
        for r in todo:
            got = (sims.get(r["idea_id"]) or {}).get("stress") or {}
            have[r["idea_id"]] = {"net": _num(got.get("net")),
                                  "reason": OVERNIGHT if overnight(r) else got.get("reason") or (
                                      None if got.get("net") is not None else "not replayed")}
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.part")
            tmp.write_text(json.dumps({"schema": STRESS_SCHEMA, "session": session, "rows": have}, sort_keys=True),
                           encoding="utf-8")
            os.replace(tmp, path)
    return {r["idea_id"]: (have.get(r["idea_id"]) or {}).get("net") for r in rows}


def _part(by_day: dict, sessions: set) -> float | None:
    """The stress net of the judged trades of ``sessions``; None when none of them was judged."""
    got = [by_day[s] for s in sessions if s in by_day]
    return round(sum(got), 2) if got else None


def measure(rows: list[dict], stress: dict) -> dict:
    """{family: figures} of the rows (one setup = one paper-ledger family). ``stress``: {idea_id: stress net or None}."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r.get("family") or "UNKNOWN"].append(r)
    out = {}
    for family, mine in groups.items():
        sessions = sorted({r["session"] for r in mine})
        cut = len(sessions) // 2
        first, second = set(sessions[:cut]), set(sessions[cut:])
        nets = [float(r["net_rupees_1_lot"]) for r in mine]
        judged = [(r["session"], stress[r["idea_id"]]) for r in mine if stress.get(r["idea_id"]) is not None]
        by_day: dict[str, float] = defaultdict(float)
        paper_day: dict[str, float] = defaultdict(float)
        for s, n in judged:
            by_day[s] += n
        for r in mine:
            paper_day[r["session"]] += float(r["net_rupees_1_lot"])
        s_nets = [n for _, n in judged]
        mean = sum(s_nets) / len(s_nets) if s_nets else None
        sd = (math.sqrt(sum((x - mean) ** 2 for x in s_nets) / (len(s_nets) - 1)) if len(s_nets) > 1 else None)
        t = round(mean / (sd / math.sqrt(len(s_nets))), 2) if sd else None
        worst = min(by_day.items(), key=lambda kv: kv[1]) if by_day else None
        out[family] = {
            "trades": len(mine), "wins": sum(1 for n in nets if n > 0),
            "win_pct": round(100 * sum(1 for n in nets if n > 0) / len(nets), 1) if nets else None,
            "paper_net": round(sum(nets), 2), "stress_judged": len(s_nets),
            "stress_coverage": round(len(s_nets) / len(mine), 3) if mine else 0.0,
            "stress_net": round(sum(s_nets), 2) if s_nets else None,
            "stress_win_pct": round(100 * sum(1 for n in s_nets if n > 0) / len(s_nets), 1) if s_nets else None,
            "t": t, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
            "periods": {"earlier": {"sessions": sorted(first), "paper": round(sum(paper_day[s] for s in first), 2),
                                    "stress": _part(by_day, first)},
                        "later": {"sessions": sorted(second), "paper": round(sum(paper_day[s] for s in second), 2),
                                  "stress": _part(by_day, second)}},
            "worst_day": {"session": worst[0], "stress": round(worst[1], 2)} if worst else None,
            "worst_paper_day": ({"session": min(paper_day, key=paper_day.get),
                                 "paper": round(min(paper_day.values()), 2)} if paper_day else None)}
    return out


def judge(m: dict, rule: dict) -> dict:
    """{grade, listed, checks, failing} of one setup's figures under the rule (module docstring). Pure."""
    stress, paper = m.get("stress_net"), m.get("paper_net")
    earlier, later = (m.get("periods") or {}).get("earlier") or {}, (m.get("periods") or {}).get("later") or {}
    worst = (m.get("worst_day") or {}).get("stress")
    checks = {
        f"at least {rule['min_trades']:g} trades judged under stress": m.get("stress_judged", 0) >= rule["min_trades"],
        f"at least {rule['min_sessions']:g} sessions": m.get("sessions", 0) >= rule["min_sessions"],
        f"stress replay covers {rule['min_stress_coverage']:.0%} of its trades":
            m.get("stress_coverage", 0) >= rule["min_stress_coverage"],
        "paper net above zero": paper is not None and paper > 0,
        "stress net above zero": stress is not None and stress > 0,
        "both periods above zero under stress": (earlier.get("stress") or 0) > 0 and (later.get("stress") or 0) > 0,
        f"worst day loses at most {rule['max_worst_day_share']:.0%} of the stress net":
            stress is not None and stress > 0 and worst is not None and -min(worst, 0.0) <= rule["max_worst_day_share"] * stress,
    }
    p = rule["proven"]
    proven = {f"at least {p['min_trades']:g} trades": m.get("stress_judged", 0) >= p["min_trades"],
              f"at least {p['min_sessions']:g} sessions": m.get("sessions", 0) >= p["min_sessions"],
              f"t at least {p['min_t']:g}": m.get("t") is not None and m["t"] >= p["min_t"]}
    edge = all(checks.values())
    grade = STRONG if edge and all(proven.values()) else LEADER if edge else NOT_LISTED
    failing = [k for k, ok in checks.items() if not ok] + ([k for k, ok in proven.items() if not ok] if edge else [])
    return {"grade": grade, "listed": grade in LISTED, "checks": {**checks, **{f"proven: {k}": v for k, v in proven.items()}},
            "failing": failing}


def rupees(v: float | None) -> str:
    return "not known" if v is None else f"Rs {v:+,.0f}"


def evidence(family: str, m: dict) -> str:
    """The plain evidence line behind a listed setup's label."""
    e, l = m["periods"]["earlier"], m["periods"]["later"]
    return (f"{m['trades']} paper trades over {m['sessions']} sessions ({m['first']} to {m['last']}), wins {m['win_pct']}%, "
            f"paper {rupees(m['paper_net'])}, under stress {rupees(m['stress_net'])} after costs; earlier half "
            f"{rupees(e['stress'])}, later half {rupees(l['stress'])}; worst day {rupees((m['worst_day'] or {}).get('stress'))}"
            f" ({(m['worst_day'] or {}).get('session')}). 1 lot each, paper, not a promise.")


def valid_until(session: str, sessions: int) -> str:
    """The last session the list counts on: ``sessions`` trading sessions after ``session`` (shared.session)."""
    import shared.session
    day = date.fromisoformat(session)
    for _ in range(int(sessions)):
        day = shared.session.next_session(day)
    return day.isoformat()


def build(rows: list[dict], stress: dict, rule: dict, session: str, until: str) -> dict:
    """The list body: every setup with its figures and verdict, and the listed ones with their evidence."""
    figures = measure(rows, stress)
    setups, listed = [], []
    for family, m in sorted(figures.items(), key=lambda kv: -(kv[1].get("stress_net") or -1e18)):
        verdict = judge(m, rule)
        setups.append({"family": family, **m, **verdict})
        if verdict["listed"]:
            listed.append({"family": family, "grade": verdict["grade"],
                           "label": f"{WORDS[verdict['grade']]} ({LUCK.format(n=len(figures))})",
                           "evidence": evidence(family, m), "trades": m["trades"], "sessions": m["sessions"],
                           "paper_net": m["paper_net"], "stress_net": m["stress_net"]})
    return {"schema": SCHEMA, "label": LABEL, "session": session, "valid_until": until,
            "decision_support": "MarketMind places no order. Priority never passes a quality or approval check.",
            "rule": rule, "listed": listed, "setups": setups}


def write(body: dict, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / FILE_NAME
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return path


def run(session: str, ledger: Path, data_dir: Path, out_dir: Path, rule_path: Path | None = None) -> dict:
    """The night's step: re-score every setup and write the list."""
    rule = load_rule(rule_path)
    rows = recent([r for r in ledger_rows(ledger) if is_proof(r) and r["session"] <= session], rule["lookback_sessions"])
    by_session: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_session[r["session"]].append(r)
    stress: dict = {}
    for s, mine in sorted(by_session.items()):
        stress.update(stress_of_session(mine, s, Path(data_dir), Path(out_dir) / STRESS_DIR))
    body = build(rows, stress, rule, session, valid_until(session, rule["valid_sessions"]))
    write(body, out_dir)
    return body


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The paper priority list (PAPER / SIMULATED; no orders).")
    parser.add_argument("--session", required=True)
    parser.add_argument("--ledger", help="the paper ledger (default MIA_PAPER_LEDGER_DB)")
    parser.add_argument("--data-dir", help="the replay data root (default MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--out", help="the scorecard folder (default $MIA_SCORECARD_DIR)")
    parser.add_argument("--rule", help="the alerts config holding priority_list (default config/alerts.yaml)")
    args = parser.parse_args(argv)
    ledger = args.ledger or os.getenv("MIA_PAPER_LEDGER_DB")
    data_dir = args.data_dir or os.getenv("MIA_BACKTEST_DATA_DIR")
    out_dir = args.out or os.getenv("MIA_SCORECARD_DIR")
    if not ledger or not data_dir or not out_dir:
        print("CONFIG: --ledger, --data-dir and --out (or their environment) are required", file=sys.stderr)
        return 2
    try:
        body = run(args.session, Path(ledger), Path(data_dir), Path(out_dir), Path(args.rule) if args.rule else None)
    except ValueError as exc:
        print(f"CONFIG: {exc}", file=sys.stderr)
        return 2
    print(f"priority list {args.session}: {len(body['listed'])} listed of {len(body['setups'])} setups: "
          + (", ".join(e["family"] for e in body["listed"]) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
