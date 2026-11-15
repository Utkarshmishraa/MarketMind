"""T-2642 (owner mandate Part 4.1-4.2: no alert just because one indicator flashes; independent dimensions, no double
counting). Every new entry card carries a confirmation block: its entry trigger, ONE verdict per independent indicator
group (config/confirmation.yaml), the contradictions and the missing / stale data, stored with the idea at signal time
so outcome_records / performance read it. It does not change Ready to take by itself; only a direction that contradicts the
card (or confirmation rules that cannot be read: fails closed) makes it Watch only, "Contradicted by direction now"
(T-2763, owner 12 Nov 2026: price structure, trend, momentum and participation are ONE direction group, one vote).

Every bar, quote, VIX figure and idea here is SIMULATED on a fixed clock (5 Oct 2026, 10:05 IST); no Kite, no network,
no orders. Each test fails on the code before the change (there was no grouping, no block and no trend watch reason)."""
from __future__ import annotations

import copy
import math
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest

from ideas import outcome_records
from ideas.ideas import confirmation as cf, desk_action
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.test_monitor_links import DAY, at, make_idea
from ideas.tests.test_t2014_side_cap_and_direction import _config, _save, store  # noqa: F401
from ideas.tests.test_t2111_desk_action import take_card

AT = at("10:05")
PREV = SimpleNamespace(high=1235.0, low=1205.0)   # the previous session's high / low (SIMULATED)
OPTION = {"tradingsymbol": "SIM26OCT1250CE", "option_type": "CE", "strike": 1250.0, "expiry": "2026-10-27",
          "lot_size": 100, "underlying": "SIM"}
QUOTE = {"ltp": 24.0, "bid": 23.9, "ask": 24.1, "spread_pct": 0.83, "volume_lots": 600.0, "oi_lots": 1500.0,
         "limits": {"max_spread_pct": 2.0, "min_volume_lots": 50.0, "min_oi_lots": 100.0}}
VIX = {"state": "OK", "close": 13.4, "percentile_1y": 41.0}


def _bar(ts: datetime, i: float, slope: float, step: float, volume: float) -> Bar:
    mid = 1000.0 + slope * step * i + 1.5 * math.sin(i * 0.9)
    o, c = mid - slope * step / 2, mid + slope * step / 2
    return Bar(ts, o, max(o, c) + 0.6, min(o, c) - 0.6, c, volume)


def history(slope: float = 1.0, volume: float = 1000.0, sessions: int = 4) -> tuple[list[Bar], list[Bar]]:
    """(5-minute bars of the earlier sessions, today's 1-minute bars to 10:04) of a steady trend with swings."""
    five, i = [], 0.0
    for k in range(sessions, 0, -1):
        start = datetime.combine(DAY - timedelta(days=k), time(9, 15), IST)
        for n in range(75):
            five.append(_bar(start + timedelta(minutes=5 * n), i, slope, 0.8, volume * (1 + n % 5 * 0.1)))
            i += 1
    base = i   # today opens where the trend left off
    one = [_bar(datetime.combine(DAY, time(9, 15), IST) + timedelta(minutes=n), base + n / 5, slope, 0.8,
                volume / 5 * (1 + n % 3 * 0.1)) for n in range(50)]
    return five, one


def inputs(direction: int = 1, slope: float = 1.0, **over) -> cf.Inputs:
    cfg = cf.settings()
    five, one = history(slope, over.pop("volume", 1000.0))
    kw = dict(direction=direction, at=AT, bars=cf.merge_bars(five, one, AT, cfg["bar_minutes"], cfg["history_bars"]),
              prev=PREV, kind="OPTION", contract=OPTION, quote=QUOTE, quote_state="fresh", quote_age_s=4.0, vix=VIX,
              rate=0.0552, sessions_to_expiry=lambda day, expiry: 15)
    kw.update(over)
    return cf.Inputs(**kw)


@pytest.fixture(scope="module")
def cfg() -> dict:
    out = cf.settings()
    assert out is not None, "config/confirmation.yaml must be enabled"
    return out


# ── grouping ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_indicators_are_organised_into_four_independent_groups_one_of_them_the_direction(cfg):
    # T-2763 (owner 12 Nov 2026; old code: seven groups, four of them reading the one direction of the move)
    assert list(cfg["groups"]) == ["direction", "volatility", "derivatives", "execution"]
    assert cfg["groups"]["direction"]["indicators"] == ["orb", "prev_day_levels", "swing_structure", "retest",
                                                        "ema_alignment", "ema_slope", "supertrend", "adx", "rsi", "roc",
                                                        "vwap_side", "relative_volume", "breadth"]
    assert cfg["groups"]["direction"]["qualifiers"] == ["adx"]
    every = [k for g in cfg["groups"].values() for k in g["indicators"]]
    assert sorted(every) == sorted(cf.INDICATORS) and len(every) == len(set(every))   # each in exactly one group
    assert cfg["watch_on_contradiction"] == ["direction"]


def test_a_config_that_puts_one_indicator_in_two_groups_is_refused():
    import yaml
    raw = yaml.safe_load(cf.CONFIG_PATH.read_text(encoding="utf-8"))
    twice = copy.deepcopy(raw)
    twice["groups"]["volatility"]["indicators"].append("ema_slope")   # the direction already counts it
    with pytest.raises(ValueError, match="ema_slope is in both direction and volatility"):
        cf.parse_settings(twice)
    unknown = copy.deepcopy(raw)
    unknown["groups"]["direction"]["indicators"].append("macd_flash")
    with pytest.raises(ValueError, match="unknown indicator"):
        cf.parse_settings(unknown)
    assert cf.parse_settings({**raw, "enabled": False}) is None


# ── one vote per group ─────────────────────────────────────────────────────────────────────────────────────────────
def _r(vote):
    return {"vote": vote, "state": cf.OK, "text": f"vote {vote}"}


def test_a_group_counts_once_however_many_of_its_indicators_agree():
    one = cf.group_verdict({"ema_alignment": _r(1)})
    three = cf.group_verdict({"ema_alignment": _r(1), "ema_slope": _r(1), "supertrend": _r(1)})
    assert one[0] == three[0] == cf.CONFIRMS
    assert cf.group_verdict({"rsi": _r(1), "roc": _r(-1)})[0] == cf.MIXED
    assert cf.group_verdict({"rsi": _r(-1), "roc": _r(-1)})[0] == cf.CONTRADICTS
    # ADX is a strength qualifier, not a side: a weak trend never confirms
    weak = {"ema_alignment": _r(1), "ema_slope": _r(1), "supertrend": _r(1), "adx": _r(0)}
    assert cf.group_verdict(weak, ["adx"])[0] == cf.MIXED
    assert cf.group_verdict({**weak, "adx": _r(1)}, ["adx"])[0] == cf.CONFIRMS


def test_the_block_counts_groups_not_indicators(cfg):
    block = cf.build(inputs(1), cfg, "Entry trigger: activated at 24 on the 10:05 bar (staged breakout)")
    direction = block["groups"]["direction"]
    assert direction["verdict"] == cf.CONFIRMS
    agreeing = [k for k, r in direction["indicators"].items() if r["vote"] == 1 and k != "adx"]
    assert len(agreeing) >= 2                           # several direction readings agree ...
    assert block["confirms"].count("Direction") == 1    # ... and the direction is still one confirming group
    assert block["summary"].startswith(f"{len(block['confirms'])} of 4 groups confirm")
    assert block["entry_trigger"].startswith("Entry trigger: activated at 24")
    assert "watch" not in block                     # a bullish card on a rising trend is not held


# ── the direction contradiction watch reason ───────────────────────────────────────────────────────────────────────────
def test_a_direction_that_contradicts_the_card_makes_it_watch_only(cfg):
    put = {**OPTION, "option_type": "PE", "tradingsymbol": "SIM26OCT1000PE"}
    block = cf.build(inputs(-1, contract=put), cfg)   # a bearish card while the market rises
    assert block["groups"]["direction"]["verdict"] == cf.CONTRADICTS
    assert "Direction" in block["contradicts"]
    assert block["watch"].startswith("Contradicted by direction now: ")
    card = take_card(payload__detail={**take_card()["payload"]["detail"], cf.KEY: block})
    assert desk_action.verdict(take_card(), "items")["desk_action"] == desk_action.TAKE   # baseline
    out = desk_action.verdict(card, "items")
    assert out["desk_action"] == desk_action.WATCH
    assert out["watch_reason"] == block["watch"]
    assert out["not_actionable"] == "Contradicted by direction now"


def test_a_trend_alone_against_the_card_no_longer_holds_it_when_the_direction_agrees(cfg):
    """T-2763: old code held the card when the trend group contradicted, although price structure, momentum and
    participation (the same direction, counted apart) were for it. Now the direction readings cast one vote."""
    group = cfg["groups"]["direction"]
    raw = {k: _r(1) for k in ("orb", "prev_day_levels", "swing_structure", "retest", "rsi", "roc", "vwap_side")}
    raw.update({k: _r(-1) for k in ("ema_alignment", "ema_slope", "supertrend")}, adx=_r(1))
    assert set(raw) <= set(group["indicators"])
    assert cf.group_verdict(raw, group["qualifiers"])[0] == cf.CONFIRMS
    assert "trend" not in cfg["groups"] and cfg["watch_on_contradiction"] == ["direction"]


def test_another_group_contradicting_is_information_only(cfg):
    block = cf.build(inputs(1), cfg)
    block["groups"]["volatility"]["verdict"] = cf.CONTRADICTS   # volatility against: shown, never a hold by itself
    block["contradicts"] = ["Volatility"]
    card = take_card(payload__detail={**take_card()["payload"]["detail"], cf.KEY: block})
    assert desk_action.verdict(card, "items")["desk_action"] == desk_action.TAKE


def test_unreadable_rules_hold_every_new_entry(store, monkeypatch):  # noqa: F811
    idea = make_idea("sim-unread", "SIM26OCT1000CE", 9901, "10:05")
    assert cf.stamp([idea], set(), None, lambda i, e: None, "config/confirmation.yaml could not be read (OSError)") == 1
    block = idea.events[0].detail[cf.KEY]
    assert block["watch"].startswith("Not ready: the direction check could not be done")
    card = take_card(payload__detail={**take_card()["payload"]["detail"], cf.KEY: block})
    assert desk_action.verdict(card, "items")["desk_action"] == desk_action.WATCH
    # a failing check of one card holds that card, the pass goes on
    other = make_idea("sim-fail", "SIM26OCT1000CE", 9902, "10:05")
    cf.stamp([other], set(), cf.settings(), lambda i, e: 1 / 0)
    assert other.events[0].detail[cf.KEY]["watch"] == "Not ready: the direction check could not be done (it failed: " \
                                                     "ZeroDivisionError)"


# ── missing and stale data are named ───────────────────────────────────────────────────────────────────────────────
def test_an_index_without_volume_names_vwap_and_relative_volume_as_no_data(cfg):
    block = cf.build(inputs(1, volume=0.0), cfg)
    part = block["groups"]["direction"]
    assert part["indicators"]["vwap_side"]["state"] == cf.NO_DATA
    assert "no traded volume" in part["indicators"]["vwap_side"]["text"]
    assert part["indicators"]["breadth"]["text"] == "market breadth is not recorded at signal time"
    assert part["verdict"] == cf.CONFIRMS   # the price readings still judge the direction
    assert any(m.startswith("Direction: VWAP (no traded volume") for m in block["missing"])


def test_no_live_quote_and_a_stale_quote_are_labelled(cfg):
    none = cf.build(inputs(1, quote=None, quote_state=None), cfg)
    assert none["groups"]["execution"]["verdict"] == cf.NO_DATA
    assert none["groups"]["execution"]["indicators"]["spread"]["text"] == "no live quote of the contract at the signal"
    stale = cf.build(inputs(1, quote=None, quote_state="stale", quote_age_s=95.0), cfg)
    assert stale["groups"]["execution"]["verdict"] == cf.STALE
    assert "Execution quality: bid/ask spread (the last live quote is 95 s old)" in stale["stale"]
    fresh = cf.build(inputs(1), cfg)
    assert fresh["groups"]["execution"]["verdict"] == cf.CONFIRMS
    assert fresh["groups"]["derivatives"]["indicators"]["implied_volatility"]["state"] == cf.OK
    assert fresh["groups"]["derivatives"]["indicators"]["open_interest"]["state"] == cf.NO_DATA


def test_old_bars_make_the_bar_groups_stale_never_judged(cfg):
    late = AT + timedelta(minutes=30)   # the last bar closed 10:05, the signal is 10:35
    block = cf.build(inputs(1, at=late), cfg)
    assert block["groups"]["direction"]["verdict"] == cf.STALE
    assert any("the last bar closed 10:05, 30 min before the signal" in s for s in block["stale"])
    # T-3466 (was: "stale is information"): bars that are not today's leave the direction unchecked, so the card is held
    assert block["watch"] == ("Not ready: the direction check could not be done (the last bar closed 10:05, 30 min "
                              "before the signal (limit 10 min))")
    assert block["unchecked"].startswith("Direction: the last bar closed 10:05")


def test_a_stock_card_has_no_derivatives_data(cfg):
    block = cf.build(inputs(1, kind="EQUITY", contract=None, quote=None, quote_state=None), cfg)
    assert block["groups"]["derivatives"]["verdict"] == cf.NO_DATA
    assert block["groups"]["derivatives"]["indicators"]["delta"]["text"] == "not an option"
    assert block["groups"]["execution"]["indicators"]["spread"]["text"].startswith("a stock")


# ── stored with the idea at signal time ────────────────────────────────────────────────────────────────────────────
def test_the_block_is_stored_with_the_entry_and_read_by_the_outcome_records(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    idea = make_idea("sim-conf", "SIM26OCT1000CE", 9903, "10:05")
    seen = []

    def inputs_for(i, event):
        seen.append(event.at)
        return inputs(1)
    assert cf.stamp([idea], set(), cf.settings(), inputs_for) == 1
    assert seen == [AT]                                   # judged at the entry's own bar close
    assert cf.stamp([idea], set(), cf.settings(), inputs_for) == 0   # never re-judged later
    _save(store, idea, when="10:06")
    stored = store.ideas(limit=5, idea_ids=["sim-conf"], events="full")[0]
    entry = next(e for e in stored["events"] if e["type"] == "IDEA")
    block = entry["detail"][cf.KEY]
    assert block["version"] == cf.VERSION and block["groups"]["direction"]["verdict"] == cf.CONFIRMS
    checks = outcome_records.confirmations(entry)
    assert checks["group:direction"]["passed"] is True
    assert all(not k.startswith("group:") or block["groups"][k[6:]]["verdict"] in (cf.CONFIRMS, cf.CONTRADICTS, cf.MIXED)
               for k in checks)   # no data / stale groups are not measured as a pass or a fail
    # a known event (already stored) is never stamped again
    again = make_idea("sim-conf", "SIM26OCT1000CE", 9903, "10:05")
    assert cf.stamp([again], {e.event_id for e in again.events}, cf.settings(), inputs_for) == 0


def test_the_live_pass_stamps_from_the_bars_it_already_holds(monkeypatch):
    """IdeasService._stamp_confirmation: the underlying's cached 5-minute and 1-minute bars, the loaded previous
    session and the contract's last live quote; no Kite request (the fake cache and store answer everything)."""
    from ideas.ideas import liquidity
    from ideas.ideas.service import IdeasService
    five, one = history(1.0)
    asked = []

    class Cache:
        def bars(self, token, interval, start):
            asked.append((token, interval))
            return {"5m": five, "1m": one}.get(interval, []) if token == 4242 else []

    class Store:
        def daily_bars(self, key):
            raise OSError("no VIX table in this fake")
    stamp = (AT - timedelta(seconds=3)).isoformat()
    monkeypatch.setitem(liquidity.CACHE, liquidity._live_key(OPTION["tradingsymbol"]), (0.0, {"timestamp": stamp}))
    monkeypatch.setattr(liquidity, "chain_from_contract_quote", lambda q, u: {"q": q})
    monkeypatch.setattr(liquidity, "build_quote", lambda chain, contract, limits, now=None: dict(QUOTE))
    fake = SimpleNamespace(cache=Cache(), store=Store(), _prev={("SIM", DAY): PREV},
                           _catalogue_memo=(None, ({"SIM": 4242}, {})))
    idea = make_idea("sim-live", "SIM26OCT1250CE", 9905, "10:05")
    idea.symbol, idea.contract = "SIM", dict(OPTION)
    IdeasService._stamp_confirmation(fake, [idea], set(), AT, {"options": {"risk_free_rate": 0.0552}, "staged": {}})
    block = idea.events[0].detail[cf.KEY]
    assert "unreadable" not in block and "watch" not in block
    assert block["groups"]["direction"]["verdict"] == cf.CONFIRMS
    assert block["groups"]["execution"]["verdict"] == cf.CONFIRMS, block["groups"]["execution"]   # fresh quote judged
    assert block["groups"]["volatility"]["indicators"]["vix_regime"]["text"] == "India VIX not read (OSError)"
    assert (4242, "5m") in asked and (4242, "1m") in asked


def test_the_overlap_helper_reports_within_and_between_group_correlation(tmp_path, cfg):
    import json
    from ideas import confirmation_overlap as ov
    five, one = history(1.0)
    minutes = [b for b in one]   # today's 1-minute bars plus earlier sessions as 1-minute bars of the same path
    for b in five:
        minutes += [Bar(b.ts + timedelta(minutes=k), b.open, b.high, b.low, b.close, b.volume / 5) for k in range(5)]
    rows = [[b.ts.isoformat(), b.open, b.high, b.low, b.close, b.volume] for b in sorted(minutes, key=lambda x: x.ts)]
    (tmp_path / "SIM.json").write_text(json.dumps({"symbol": "SIM", "candles": rows}), encoding="utf-8")
    out = tmp_path / "overlap.txt"
    assert ov.main(["--history", str(tmp_path), "--out", str(out), "--sessions", "3", "--every", "30",
                    "--min-pairs", "5"]) == 0
    text = out.read_text(encoding="utf-8")
    assert "Mean |r| of indicator pairs WITHIN a group" in text and "BETWEEN groups" in text
    assert "Not measured here: derivatives" in text
    assert ov.pearson([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0) and ov.pearson([1, 1], [1, 2]) is None


def test_a_contradicting_trend_is_a_stored_watch_reason_for_the_record():
    event = {"type": "ACTIVATED", "detail": {cf.KEY: {"watch": "Contradicted by trend now: EMA 20 / 50: ...",
                                                      "groups": {"trend": {"label": "Trend", "verdict": cf.CONTRADICTS,
                                                                           "text": "EMA 20 / 50: ..."}}}}}
    assert outcome_records.watch_reason(event, None) == "Contradicted by trend now: EMA 20 / 50: ..."
    checks = outcome_records.confirmations(event)
    assert checks["group:trend"]["passed"] is False
    assert outcome_records.contradictions(event, checks) == ["group:trend: Trend contradicts: EMA 20 / 50: ..."]
