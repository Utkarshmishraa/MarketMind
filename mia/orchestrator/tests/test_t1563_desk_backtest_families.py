"""T-1563: view=desk sends each family's backtest values once (backtest_families) instead of on every held card.

Root cause (data-architecture review 24 Oct 2026, live 23 Oct close): /monitor?view=desk was 719 KB with 125 held cards,
and each held card repeated its family's stored backtest_gate record (~2.4 KB: reasons, regime, older-version figures,
cache keys) and its backtest_hold record (~0.9 KB), about 410 KB of the body. The Desk reads only a few of those fields
on a held card; the full records are on the case-file read (GET /inbox/{event_id}).

Fixture: 125 held cards in 3 families, shaped like the live 23 Oct records, every value SIMULATED. No Kite, no network."""
from __future__ import annotations

import copy
import json

from fastapi.encoders import jsonable_encoder
from orchestrator.ideas import read_views

BUDGET_BYTES = 300_000          # the old code sent ~620 KB for this fixture; the 450 KB monitor test does not cover it
FAMILIES = (("STAGED_BREAKDOWN", "PE", 104), ("INTRADAY_BREAKDOWN", "PE", 17), ("STAGED_BREAKOUT", "CE", 4))


def _figures(sym, side, family, n):
    return {"as_of": "2026-10-22", "break_even_t1_rate": 0.6602, "ci_low": -330.35, "config_version": "8f2e4cd3b817",
            "evidence": "MODELLED", "expectancy": -223.54 - n % 7, "family": family, "kind": "OPTION",
            "layer": "MODELLED|5minute", "n": 1011 + n % 5, "peer_source": f"PEER:sector=SIMULATED-{n % 6} (n 1011)",
            "regime_key": "RANGE|NORMAL_VOL|ALIGNED", "run_id": "de16db750986466381a11952695d8061", "sessions": 475.0,
            "side": side, "source": "PEER", "stressed_expectancy": -475.8, "symbol": sym, "t1_rate": 0.5836}


def held_card(i: int, family: str, side: str) -> dict:
    sym = f"SIM{i:03d}"
    figures = _figures(sym, side, family, i)
    gate = {"cache_age_sessions": 1, "cache_config_version": "8f2e4cd3b817", "cache_covered_through": "2026-10-22",
            "cell": {"own": None, "peer": None, "peer_source": None, "real_option": None, "source": None},
            "certification": None, "ci_level": 0.9, "code": "UNPROVEN_FAMILY", "config_version": "cd93d6882a68",
            "evaluated_at": f"2026-10-23T09:{i % 60:02d}:15+00:00", "event_id": f"g{i:05d}", "event_type": "ACTIVATED",
            "evidence": "MODELLED", "family": family, "kind": "OPTION", "layer": "MODELLED|5minute",
            "mode": "enforce_negative", "older_version": {**figures, "code": "UNPROVEN_FAMILY", "verdict": "HOLD"},
            "reason": f"{family} is UNPROVEN (class UNPROVEN)",
            "reasons": [{"code": "UNPROVEN_FAMILY", "detail": f"{family} is UNPROVEN (class UNPROVEN)"},
                        {"code": "REGIME_INELIGIBLE", "detail": f"{family} {side} not eligible in RANGE|NORMAL_VOL"},
                        {"code": "CONFIG_VERSION_MISMATCH", "detail": "cache 8f2e4cd3b817 vs live cd93d6882a68"},
                        {"code": "MODELLED_SCREEN_ONLY", "detail": "MODELLED|5minute is modelled evidence; only "
                                                                   "real-option evidence can make an option idea ELIGIBLE"}],
            "regime": {"alignment": "ALIGNED", "as_of_previous_close": "2026-10-22", "basis": "PREVIOUS_CLOSE",
                       "intraday": {"age_minutes": round(0.1 * (i % 9), 1), "as_of": f"2026-10-23T09:{i % 60:02d}:53+00:00",
                                    "basis": "PREVIOUS_CLOSE", "canonical": "UNMAPPED", "confidence": "WEAK",
                                    "direction": 0, "max_age_minutes": 15.0, "native": "LOW_VOLATILITY",
                                    "previous_session": "2026-10-22", "qualifier": None,
                                    "source": "live regime snapshot (NIFTY 5m)", "stale": True,
                                    "stale_reason": "live regime LOW_VOLATILITY has no trend in the backtest vocabulary",
                                    "trend": "RANGE"},
                       "intraday_disagrees": False, "market_regime": "RANGE|NORMAL_VOL", "market_trend": "RANGE",
                       "market_vol": "NORMAL_VOL", "regime_key": "RANGE|NORMAL_VOL|ALIGNED", "s1_direction": -1,
                       "vix_percentile": 0.7529880478087649},
            "routing": "HELD_BACKTEST", "run_id": "de16db750986466381a11952695d8061", "schema": 1,
            "session": "2026-10-23", "side": side, "symbol": sym, "thresholds": "UNCALIBRATED", "verdict": "HOLD"}
    hold = {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "figures": figures, "gate": "BACKTEST",
            "held_by_event_id": f"h{i:05d}", "mode": "enforce_negative",
            "older_version": {"as_of": "2026-10-22", "config_version": "8f2e4cd3b817",
                              "label": "built for older version 8f2e4cd3b817 (as of 2026-10-22)"},
            "reason": (f"SIMULATED backtest expectancy after costs {figures['expectancy']:.0f} rupees per lot is negative "
                       f"(n {figures['n']}, T1 58% vs break-even 66%); built for older version 8f2e4cd3b817"),
            "status": "HELD_BACKTEST"}
    return {"event_id": f"e{i:05d}", "received_at": "2026-10-23T09:22:15+00:00", "event_at": "2026-10-23T09:22:00+00:00",
            "source": "IDEAS", "category": "OPTION_IDEA", "symbol": sym, "test": False,
            "title": f"ACTIVATED · {sym} 26OCT {side} (SIMULATED)", "status": "HELD_BACKTEST", "decided_at": None,
            "decision_note": None, "segment": "FNO", "decision_snapshot": None, "provenance": {"source": "SIMULATED"},
            "payload": {"backtest_gate": gate, "backtest_hold": hold, "event_type": "ACTIVATED", "idea_id": f"i{i:05d}",
                        "kind": "OPTION", "mode": "ALERT", "price": 10.0 + i % 4, "side": "BUY", "symbol": sym,
                        "contract": {"tradingsymbol": f"{sym}26OCT100{side}", "option_type": side, "underlying": sym,
                                     "lot_size": 100, "instrument_token": 1000 + i},
                        "detail": {"stop": 8.0, "targets": [11.0, 12.0], "reasons": ["SIMULATED breakdown"]}},
            "earlier_events": []}


def result_with_held() -> dict:
    held, i = [], 0
    for family, side, count in FAMILIES:
        for _ in range(count):
            held.append(held_card(i, family, side))
            i += 1
    return {"mode": "LIVE", "as_of": "2026-10-23T18:10:00+00:00", "active": [], "waiting": [], "alerts": [],
            "queue": {"items": [], "blocked": [], "hard_to_exit": [], "held": held, "notices": [], "watch": []}}


def body_bytes(view_body: dict) -> int:
    body, _etag = read_views.encode_monitor(jsonable_encoder(view_body), "desk")
    return len(body)


def join(body: dict) -> list[dict]:
    """The Desk's join (desk-model.js joinBacktestFamilies) in Python: {...family part, ...card part}."""
    fams = body["backtest_families"]
    out = []
    for row in body["queue"]["held"]:
        pay = dict(row["payload"])
        fam = fams.get(pay.pop("backtest_family", None)) or {}
        for part in ("backtest_gate", "backtest_hold"):
            if part in fam:
                own = pay.get(part, {})
                pay[part] = {**fam[part], **own, **{k: {**fam[part][k], **v} for k, v in own.items()
                                                   if isinstance(v, dict) and isinstance(fam[part].get(k), dict)}}
        out.append({**row, "payload": pay})
    return out


def test_the_desk_body_fits_the_budget_with_125_held_cards():
    """Old code: every held card carried both full records (~620 KB here); new: one map entry per family."""
    result = result_with_held()
    desk = read_views.desk_view(copy.deepcopy(result))
    size = body_bytes(desk)
    print(f"T-1563 view=desk with 125 held cards: {size} B")
    assert size < BUDGET_BYTES, size
    assert set(desk["backtest_families"]) == {f for f, _s, _n in FAMILIES}
    assert all(r["payload"]["backtest_family"] in desk["backtest_families"] for r in desk["queue"]["held"])


def test_the_joined_cards_are_the_old_cards_for_every_field_the_desk_reads():
    """Side-by-side: each held card put back together equals the old card on DESK_HELD_BACKTEST_KEYS, and every other
    field of the card is unchanged."""
    result = result_with_held()
    # T-2243: the held list form also leaves out DESK_HELD_LIST_CUT (pinned by test_t2243_desk_held_list)
    old = [read_views.held_list_row(read_views.desk_row(r)) for r in copy.deepcopy(result)["queue"]["held"]]
    joined = join(read_views.desk_view(copy.deepcopy(result)))
    assert len(joined) == len(old) == 125
    for was, now in zip(old, joined):
        assert {k: v for k, v in now.items() if k != "payload"} == {k: v for k, v in was.items() if k != "payload"}
        for k in was["payload"]:
            if k not in read_views.DESK_HELD_BACKTEST_KEYS:
                assert now["payload"][k] == was["payload"][k], k
        for part, keys in read_views.DESK_HELD_BACKTEST_KEYS.items():
            assert now["payload"][part] == {k: was["payload"][part][k] for k in keys if k in was["payload"][part]}, part


def test_the_full_view_and_the_input_are_unchanged():
    result = result_with_held()
    before = json.dumps(result, sort_keys=True)
    read_views.desk_view(result)
    assert json.dumps(result, sort_keys=True) == before                # the shared build is never changed in place
    assert "backtest_families" not in read_views.shape_monitor(result, None)


def test_a_card_without_a_family_or_alone_in_it_keeps_its_cut_records():
    alone = {"event_id": "z", "payload": {"backtest_hold": {"family": "F", "code": "C", "reason": "SIMULATED", "x": 1}}}
    rows, families = read_views.backtest_families([{"event_id": "x", "payload": {"backtest_hold": {"code": "C", "x": 1}}},
                                                     {"event_id": "y", "payload": {"symbol": "S"}}, alone])
    assert families == {}
    assert rows[0]["payload"] == {"backtest_hold": {"code": "C"}}
    assert rows[1] == {"event_id": "y", "payload": {"symbol": "S"}}
    assert rows[2]["payload"] == {"backtest_hold": {"family": "F", "code": "C", "reason": "SIMULATED"}}


def test_figures_share_their_family_values_one_level_down():
    held = result_with_held()["queue"]["held"][:3]
    rows, families = read_views.backtest_families([read_views.desk_row(r) for r in held])
    shared = families["STAGED_BREAKDOWN"]["backtest_hold"]["figures"]
    assert shared["run_id"] == "de16db750986466381a11952695d8061" and "symbol" not in shared
    assert set(rows[0]["payload"]["backtest_hold"]["figures"]) >= {"symbol", "n"}
    assert "run_id" not in rows[0]["payload"]["backtest_hold"]["figures"]
