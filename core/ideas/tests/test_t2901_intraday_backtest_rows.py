"""T-2901 (owner proof rule 5 Nov 2026): the INTRADAY_BREAKOUT / INTRADAY_BREAKDOWN option families are replayed by
the backtest with the live rule functions, but since T-2735's point-in-time F&O list every one of their trades falls in
the holdout sessions (stock sessions count from the first NFO catalogue snapshot, 14 Oct 2026; index sessions have no
volume for the INTRADAY rules). The family table is built from development cells only, so they had no row and the one
proof verdict (card_readiness.type_proof) read "no backtest of this type" for ever. Now the page read adds one
RECENT_ONLY row per such family (the deciding layer's last-60-session figure), the type evidence reads it, and the
proof rule judges it against the certification minimum (fails closed below it).
SIMULATED trades and records on a fixed calendar; no clock, no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, timedelta

from backtest.core import engine, regime_report
from ideas import backtest_summary as bs
from ideas.ideas import card_readiness, options, simulate
from ideas.ideas import type_lifecycle as L
from ideas.tests.proof_fixtures import with_days
from ideas.tests.test_t2688_idea_type_proof import cfg  # noqa: F401  (fixture)

MIN = {"min_trades": 200, "min_sessions": 40}
BREAKDOWN = ("INTRADAY_BREAKDOWN", "BUY", "OPTION")
RECORDS = {BREAKDOWN: with_days({"n": 48, "mean_net_rupees": 350.64, "mean_net_r": 0.2033})}   # the live 5 Nov paper record
STAGED_ROW = {"family": "STAGED_BREAKDOWN", "side": "PE", "trades": 1389, "expectancy_rs": -186.68,
              "certification": "NOT_CERTIFIED"}


def _sessions(n: int) -> list[str]:
    day, out = date(2026, 9, 1), []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _trade(session: str, net: float, family: str = "INTRADAY_BREAKDOWN", side: str = "PE", layer: str = "MODELLED",
           interval: str = "5minute") -> dict:
    return {"family": family, "side": side, "layer": layer, "interval": interval, "session": session,
            "entry_at": f"{session}T10:00:00+05:30", "symbol": "SBIN", "outcome": "T1_BEFORE_STOP" if net > 0
            else "STOP_FIRST", "net_rupees": net, "risk_rupees": 1000.0, "regime": "RANGE"}


def _book(n_sessions: int, per_session: int = 5) -> tuple[list[dict], list[str]]:
    days = _sessions(n_sessions)
    trades = []
    for d in days:
        for i in range(per_session):
            net = 700.0 if i < 3 else -500.0   # +220 per trade (+40 after T-3009's ₹180 modelled-price haircut)
            trades += [_trade(d, net), _trade(d, net, interval="minute"),   # the same signal on both intervals
                       _trade(d, net, layer="REAL_OPTION", interval="minute")]
    return trades, days


def _row(trades: list[dict], days: list[str], long_run: list[dict] | None = None) -> list[dict]:
    recent = bs.recent_report(trades, [], days, None, {}, MIN, ("MODELLED|5minute",))
    return bs.recent_only_rows(long_run or [], recent)


def test_the_engine_replays_the_intraday_families_with_the_live_rule_functions():
    # one copy of the rules: the backtest's INTRADAY path calls the functions the live simulator calls
    for name in ("find_intraday_signal", "choose_contract", "premium_levels", "same_day_exit_due"):
        assert getattr(engine, name) is getattr(options, name) is getattr(simulate, name)
    assert set(engine.INTRADAY.values()) == {"INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"}
    assert set(engine.INTRADAY.values()) <= set(engine.load_config()["engine"]["families"])


def test_a_family_with_only_recent_trades_gets_its_own_row():
    trades, days = _book(14)
    rows = _row(trades, days, [STAGED_ROW])
    assert [(r["family"], r["side"], r["basis"]) for r in rows] == [("INTRADAY_BREAKDOWN", "PE", L.RECENT_ONLY)]
    row = rows[0]
    # the deciding layer only: the 1-minute replay of the same signals is not counted a second time
    assert row["layer"] == "MODELLED|5minute" and row["trades"] == 70 and row["sessions"] == 14
    assert row["expectancy_rs"] == 220.0 and row["enough"] is False and row["minimum"] == MIN
    assert row["real_option"]["trades"] == 70 and row["certification"] == "NOT_CERTIFIED"
    assert row["text"].startswith("Recent sessions only: 70 modelled trades over 14 sessions")


def test_a_family_with_a_long_run_row_gets_no_recent_only_row():
    trades, days = _book(14)
    long_run = [{"family": "INTRADAY_BREAKDOWN", "side": "PE", "trades": 900, "expectancy_rs": -20.0}]
    assert _row(trades, days, long_run) == []
    assert bs.recent_only_rows([], {"state": "UNAVAILABLE", "families": {}}) == []


def test_the_page_read_hands_the_recent_only_rows_to_the_proof_rule(tmp_path):
    trades, days = _book(14)
    t, r = tmp_path / "trades.jsonl", tmp_path / "rejected.jsonl"
    t.write_text("".join(json.dumps(x) + "\n" for x in trades), encoding="utf-8")
    r.write_text("", encoding="utf-8")
    summary = {"state": "OK", "families": [dict(STAGED_ROW)], "run": {}}
    out = bs.attach_recent(summary, None, files=lambda: (t, r, {}), minimum=lambda: MIN,
                           deciding=lambda: ("MODELLED|5minute",))
    assert [f["family"] for f in out["families"]] == ["STAGED_BREAKDOWN"]   # the long-run table is unchanged
    evidence = L.families_of(out)
    assert [(f["family"], f.get("basis")) for f in evidence] == [("STAGED_BREAKDOWN", None),
                                                                 ("INTRADAY_BREAKDOWN", L.RECENT_ONLY)]
    assert L.backtest_evidence(BREAKDOWN, evidence)["basis"] == L.RECENT_ONLY


def test_a_thin_recent_only_backtest_does_not_prove_the_type(cfg):  # noqa: F811
    trades, days = _book(14)
    families = [STAGED_ROW] + _row(trades, days)
    proof = card_readiness.type_proof(BREAKDOWN, RECORDS, families, cfg)
    assert proof["proven"] is False
    assert proof["why"] == ("Type not proven yet: 48 paper ideas, +0.20 R, +₹351 avg, but the backtest does not "
                            "support it yet (recent sessions only: 70 modelled trades over 14 sessions, needs 200 "
                            "trades over 40 sessions)")
    stage = L.stage(BREAKDOWN, families, RECORDS, cfg)
    assert stage["state"] == L.WATCH and stage["backtest_trades"] == 70


def test_t2756_a_recent_only_row_counts_its_labelled_trades_apart(cfg):  # noqa: F811
    trades, days = _book(45)
    for t in trades:
        t["fo_membership_basis"] = "FO_LIST_MONTHLY" if t["session"] < days[20] else "NFO_CATALOGUE_SNAPSHOT"
    families = _row(trades, days)
    assert families[0]["evidence_basis"] == {"FO_LIST_MONTHLY": 100, "NFO_CATALOGUE_SNAPSHOT": 125}   # 5 trades a session
    assert families[0]["enough"] is True and families[0]["certification"] == "NOT_CERTIFIED"
    proof = card_readiness.type_proof(BREAKDOWN, RECORDS, families, cfg)
    assert proof["proven"] is True and "100 on a monthly F&O list" in proof["line"]


def test_a_recent_only_backtest_that_reaches_the_minimum_proves_the_type(cfg):  # noqa: F811
    trades, days = _book(45)
    families = _row(trades, days)
    assert families[0]["enough"] is True and families[0]["sessions"] == 45
    proof = card_readiness.type_proof(BREAKDOWN, RECORDS, families, cfg)
    # T-2997: the row's deciding layer is MODELLED, so the line also says the figure is an upper bound; T-3009: and
    # it counts after the modelled-price haircut
    assert proof["proven"] is True and proof["line"].endswith(
        "backtest (modelled prices, ₹180/trade haircut) supports it: +₹40 per trade after the haircut over 225 "
        f"modelled trades (recent sessions only). {families[0]['upper_bound']['text']}")
    assert families[0]["upper_bound"]["text"].startswith("Modelled option prices: an upper bound")
    losing = [{**families[0], "expectancy_rs": -5.0}]
    assert card_readiness.type_proof(BREAKDOWN, RECORDS, losing, cfg)["proven"] is False
    unknown = [{**families[0], "enough": None, "minimum": None}]
    assert "the sample minimum is unknown" in card_readiness.type_proof(BREAKDOWN, RECORDS, unknown, cfg)["why"]


def test_the_deciding_layers_are_the_risk_gates_layers():
    assert regime_report.deciding_layers() == ("MODELLED|5minute", "EQUITY|15minute")
