"""T-3451: the CUSUM decay monitor on synthetic signal-minus-control series (fixed seeds, no clock, no files outside tmp_path)."""
from __future__ import annotations

import json
import logging
import random
from datetime import date, timedelta

from backtest import research_rules
from backtest.research import decay

CFG = {"vix_edges": [13.0, 18.0, 24.0], "min_bucket_days": 20, "min_dev_days": 30, "k": 0.5, "h": 5.0,
       "mask_event_types": ["RBI_MPC_DECISION", "RBI_POLICY", "BUDGET", "EXPIRY"], "expiry_underlyings": ["NIFTY", "BANKNIFTY"]}


def _days(start: str, n: int) -> list[str]:
    d0 = date.fromisoformat(start)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def _series(days, mu, sd, seed) -> dict:
    rng = random.Random(seed)
    return {d: rng.gauss(mu, sd) for d in days}


DEV = _days("2020-01-01", 300)
FWD = _days("2026-01-01", 60)


def test_committed_settings_load():
    cfg = decay.load_settings()
    assert cfg["h"] > 0 and cfg["vix_edges"] == sorted(cfg["vix_edges"])


def test_no_breach_on_a_stable_series():
    both = _series(DEV + FWD, 0.2, 1.0, 1)
    dev, fwd = {d: both[d] for d in DEV}, {d: both[d] for d in FWD}
    got = decay.monitor(dev, fwd, {}, set(), None, CFG)
    assert got["state"] == decay.OK and got["breach_on"] is None and got["days"] == 60


def test_breach_on_a_planted_decay():
    dev = _series(DEV, 0.2, 1.0, 1)
    fwd = {**_series(FWD[:20], 0.2, 1.0, 3), **_series(FWD[20:], -1.0, 1.0, 4)}   # the edge falls 1.2 sigma from day 21
    got = decay.monitor(dev, fwd, {}, set(), None, CFG)
    assert got["state"] == decay.DECAY
    assert FWD[20] <= got["breach_on"] <= FWD[35]


def test_masked_event_days_are_ignored():
    both = _series(DEV + FWD, 0.2, 1.0, 1)
    dev, fwd = {d: both[d] for d in DEV}, {d: both[d] for d in FWD}
    events = set(FWD[10:20])
    hit = {**fwd, **{d: -30.0 for d in events}}   # huge losses only on event days
    assert decay.monitor(dev, hit, {}, set(), None, CFG)["state"] == decay.DECAY
    got = decay.monitor(dev, hit, {}, events, None, CFG)
    assert got["state"] == decay.OK and got["masked"] == 10 and got["days"] == 50


def test_baseline_never_reads_the_holdout():
    dev = {**_series(DEV, 0.2, 1.0, 1), **{d: 50.0 for d in _days("2021-06-01", 40)}}
    base = decay.baseline(dev, {}, set(), "2021-06-01", CFG)
    assert base["span"][1] < "2021-06-01" and abs(base["mu"] - 0.2) < 0.3


def test_vix_bucket_baseline_uses_the_previous_close():
    vix = {d: (11.0 if i % 2 else 26.0) for i, d in enumerate(_days("2019-12-31", 400))}
    buckets = decay.vix_buckets(DEV + FWD, vix, CFG["vix_edges"])
    assert buckets[DEV[0]] == 3   # 2019-12-31 close 26 -> at or above the last edge
    dev = {d: (2.0 if buckets[d] == 3 else -2.0) + random.Random(i).gauss(0, 0.3) for i, d in enumerate(DEV)}
    base = decay.baseline(dev, buckets, set(), None, CFG)
    assert set(base["buckets"]) == {0, 3} and base["buckets"][3]["mu"] > 1.5 > -1.5 > base["buckets"][0]["mu"]
    calm = {d: -2.0 for d in FWD if buckets[d] == 0}   # low-VIX days at their own bucket's mean: no breach
    assert decay.cusum(calm, base, buckets, set(), CFG)["state"] == decay.OK


def test_portfolio_weights_are_inverse_variance():
    got = decay.combine([({"d": 1.0}, 1.0), ({"d": 4.0}, 4.0), ({"e": 2.0}, 1.0)])
    assert abs(got["d"] - (1.0 * 1 + 4.0 * 0.25) / 1.25) < 1e-9 and got["e"] == 2.0


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")


def test_run_warns_once_never_switches_off_and_the_view_carries_it(tmp_path, caplog, monkeypatch):
    out = tmp_path / "backtest" / "research_rules"
    k = "bull\tprimary"
    sig_dev, ctl_dev = _series(DEV, 0.3, 1.0, 5), _series(DEV, 0.1, 0.1, 6)
    sig_fwd = {**_series(FWD[:10], 0.3, 1.0, 7), **_series(FWD[10:], -1.5, 1.0, 8)}
    ctl_fwd = _series(FWD, 0.1, 0.1, 9)
    rules = [{"name": "R1", "universe": ["NIFTY"], "tiers": {"bull": {"tier": "NO EDGE", "control": "CONTROL_X"}},
              "forward": {"series": {"bull": sig_fwd}}},
             {"name": "R2", "universe": ["FNO_STOCKS"], "tiers": {"bull": {"tier": "NO EDGE"}}, "forward": {"series": {}}},
             {"name": "CONTROL_X", "universe": ["NIFTY"], "tiers": {}, "forward": {"series": {"bull": ctl_fwd}}}]
    _write(out / "latest.json", {"schema": research_rules.SCHEMA, "rules": rules})
    _write(out / "dev" / "R1.json", {"series": {k: sig_dev}, "development": {"holdout_from": "2021-01-01"}})
    _write(out / "dev" / "CONTROL_X.json", {"series": {k: ctl_dev}, "development": {"holdout_from": "2021-01-01"}})
    with caplog.at_level(logging.WARNING, logger=decay.__name__):
        body = decay.run("2026-03-01", out, CFG, {}, set(), {})
    line = body["rules"]["R1"]["bull"]
    assert line["state"] == decay.DECAY and line["control"] == "CONTROL_X" and line["baseline"]["span"][1] < "2021-01-01"
    assert body["rules"]["R2"]["bull"]["state"] == decay.NO_CONTROL
    assert body["portfolio"]["lines"] == 1 and body["portfolio"]["state"] == decay.DECAY
    warns = [r.getMessage() for r in caplog.records if "strategy_decay_warning" in r.getMessage()]
    assert len(warns) == 2 and all("nothing switched off" in w for w in warns)
    assert rules[0]["tiers"]["bull"]["tier"] == "NO EDGE"   # the grade is untouched: a label only
    _write(out / decay.FILE_NAME, body)
    view = research_rules.view(tmp_path)
    r1 = next(r for r in view["rules"] if r["name"] == "R1")
    assert r1["tiers"]["bull"]["decay"]["state"] == decay.DECAY and r1["tiers"]["bull"]["tier"] == "NO EDGE"
    assert view["decay"]["citation"]["url"] == "https://doi.org/10.1093/biomet/41.1-2.100"


def test_masked_days_read_the_stored_sources(tmp_path):
    store = tmp_path / "events"
    _write(store / "rbi_mpc.json", {"events": [
        {"event_type": "RBI_MPC_DECISION", "symbol": None, "date": "2026-02-06", "known_at": "2026-01-01T00:00:00+05:30"},
        {"event_type": "EXPIRY", "symbol": "NIFTY", "date": "2026-02-10", "known_at": "2026-01-01T00:00:00+05:30"},
        {"event_type": "EXPIRY", "symbol": "RELIANCE", "date": "2026-02-24", "known_at": "2026-01-01T00:00:00+05:30"},
        {"event_type": "RESULTS", "symbol": None, "date": "2026-02-12", "known_at": "2026-01-01T00:00:00+05:30"}]})
    cal = tmp_path / "event_calendar.yaml"
    cal.write_text('events:\n  - {date: "2026-02-20", kind: BUDGET, label: b, symbols: [], source: "https://x", retrieved: "2026-01-01"}\n',
                   encoding="utf-8")
    days, counts = decay.masked_days("2026-01-01", "2026-03-31", CFG, events_dir=store, calendar=cal)
    assert {"2026-02-06", "2026-02-10", "2026-02-20"} <= days and "2026-02-24" not in days and "2026-02-12" not in days
    assert counts["market_events"] == 2 and counts["event_calendar"] == 1
