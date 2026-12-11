"""Selection model pipeline (T-184 / T-188 / T-014): leakage, regime, news as-of, model and validation protocol."""
from __future__ import annotations

import json
import math
import random
import sqlite3
from datetime import date, datetime, time, timedelta

import pytest

from shared.session import IST
from shared.contracts.bar import Bar
from backtest.selection import load_config
from backtest.selection.dataset import MarketCache, build_dataset, read_dataset, save_dataset
from backtest.selection.features import Signal, UniverseSession, known_bars
from backtest.selection.model import fit, score_rows
from backtest.selection.news_features import NO_COVERAGE, OK, UNAVAILABLE, NewsFeatures
from backtest.selection.regime import session_regime
from shared.contracts.daily_trend import trend
from backtest.selection.walkforward import run

SESSION = date(2026, 10, 1)
SIGNAL_AT = datetime(2026, 10, 1, 11, 0, tzinfo=IST)
SYMBOLS = ["AAA", "BBB", "CCC", "DDD"]


@pytest.fixture()
def config():
    cfg = load_config()
    cfg["features"]["breadth_min_symbols"] = 2
    cfg["features"]["sector_min_peers"] = 1
    return cfg


def _weekdays(end: date, count: int) -> list[date]:
    days, day = [], end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return sorted(days)


def _daily(seed: int, end: date = SESSION, count: int = 90) -> list[list]:
    rnd, price, rows = random.Random(seed), 100.0 + seed, []
    for day in _weekdays(end, count):
        move = rnd.uniform(-1.5, 1.8)
        o, c = price, price + move
        rows.append([f"{day.isoformat()}T00:00:00+0530", o, max(o, c) + 0.8, min(o, c) - 0.8, c, 100000 + seed])
        price = c
    return rows


def _minutes(seed: int, base: float, session: date = SESSION) -> list[list]:
    rnd, price, rows = random.Random(seed), base, []
    start = datetime.combine(session, time(9, 15), IST)
    for i in range(375):
        o = price
        price = max(1.0, price + rnd.uniform(-0.3, 0.35))
        ts = (start + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530")
        rows.append([ts, o, max(o, price) + 0.1, min(o, price) - 0.1, price, 1000 + rnd.randint(0, 500)])
    return rows


def _write(path, candles):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"candles": candles}), encoding="utf-8")


@pytest.fixture()
def cache(tmp_path, config):
    for i, symbol in enumerate(SYMBOLS):
        daily = _daily(i)
        _write(tmp_path / "universe" / "day" / f"{symbol}.json", daily)
        _write(tmp_path / "minute_history" / "minute" / f"{symbol}.json", _minutes(i, daily[-2][4]))
    nifty = _daily(42)
    _write(tmp_path / "history" / "NIFTY_50_day.json", nifty)
    _write(tmp_path / "history" / "NIFTY_50_minute.json", _minutes(42, nifty[-2][4]))
    aaa_prev_close = json.loads((tmp_path / "universe" / "day" / "AAA.json").read_text())["candles"][-2][4]
    premium = max(aaa_prev_close - 110.0, 0.0) + 6.0       # intrinsic + time value, so IV is solvable
    _write(tmp_path / "universe" / "options_minute" / "AAA26OCT110CE.json", _minutes(7, premium))
    (tmp_path / "catalogue").mkdir()
    (tmp_path / "catalogue" / "nifty_total_market.json").write_text(json.dumps(
        {"rows": [{"symbol": s, "industry": "Banks" if s in ("AAA", "BBB", "CCC") else "IT"} for s in SYMBOLS]}))
    return MarketCache(tmp_path, config)


def _idea(idea_id="I1", activated=True, at=SIGNAL_AT):
    events = [{"event_id": f"{idea_id}w", "type": "WATCHLIST", "at": (at - timedelta(minutes=20)).isoformat(),
               "price": 4.0, "detail": {"level": 100.0}},
              {"event_id": f"{idea_id}i", "type": "IDEA", "at": at.isoformat(), "price": 5.5,
               "detail": {"stop": 4.5, "targets": [6.5, 7.0, 8.0], "spot": 101.0}}]
    if activated:
        events.append({"event_id": f"{idea_id}a", "type": "ACTIVATED", "at": (at + timedelta(minutes=3)).isoformat(),
                       "price": 5.5, "detail": {}})
    return {"idea_id": idea_id, "symbol": "AAA", "side": "BUY", "family": "STAGED_BREAKOUT",
            "opened_session": SESSION.isoformat(), "entry": 5.5, "stop": 4.5, "targets": [6.5, 7.0, 8.0],
            "notify": True, "silent_events": [], "events": events,
            "contract": {"tradingsymbol": "AAA26OCT110CE", "expiry": "2026-10-27", "strike": 110.0,
                         "option_type": "CE", "lot_size": 500}}


def _labeller(calls):
    def label(entry, stop, targets, lot_size, bars, entry_at, lots=1, symbol=None):
        calls.append({"bars": len(bars), "entry_at": entry_at})
        return {"outcome": "T1_BEFORE_STOP", "net_rupees": 400.0, "r_multiple": 1.0}
    return label


def _features(row: dict) -> dict:
    skip = {"outcome", "label", "net_rupees", "r_multiple", "label_status"}
    return {k: v for k, v in row.items() if k not in skip}


def _shift_future(root, at: datetime):
    """Overwrite every bar complete after ``at`` and every daily bar from the signal session on."""
    for path in root.rglob("*.json"):
        if path.parent.name == "catalogue":
            continue
        candles = json.loads(path.read_text())["candles"]
        changed = []
        for c in candles:
            stamp = datetime.fromisoformat(c[0][:-2] + ":" + c[0][-2:])
            daily = stamp.time() == time(0, 0)
            future = stamp.date() >= at.date() if daily else stamp + timedelta(minutes=1) > at
            changed.append([c[0], c[1] * 3, c[2] * 3, c[3] * 0.2, c[4] * 2.5, c[5] * 40] if future else c)
        _write(path, changed)


# ---- leakage -------------------------------------------------------------------------------------------

def test_known_bars_excludes_the_bar_still_forming():
    start = datetime(2026, 10, 1, 10, 58, tzinfo=IST)
    bars = [Bar(start + timedelta(minutes=i), 1, 1, 1, 1, 1) for i in range(4)]   # 10:58 .. 11:01
    assert [b.ts.minute for b in known_bars(bars, SIGNAL_AT)] == [58, 59]       # 11:00 bar ends 11:01


def test_features_unchanged_when_future_data_is_rewritten(cache, config):
    news = NewsFeatures.unavailable(config, "test")
    rows, _ = build_dataset(config, [SESSION], ideas=[_idea()], market=cache, news=news, labeller=_labeller([]))
    before = _features(rows[0])
    assert before["breakout_strength_atr"] is not None and before["option_iv"] is not None
    assert before["breadth_above_vwap"] is not None and before["rs_vs_nifty_pct"] is not None
    _shift_future(cache.root, SIGNAL_AT)
    shifted, _ = build_dataset(config, [SESSION], ideas=[_idea()], market=MarketCache(cache.root, config),
                               news=news, labeller=_labeller([]))
    assert _features(shifted[0]) == before


def test_features_change_when_past_data_changes(cache, config):
    """Control for the test above: the features really read the data up to the signal."""
    news = NewsFeatures.unavailable(config, "test")
    rows, _ = build_dataset(config, [SESSION], ideas=[_idea()], market=cache, news=news, labeller=_labeller([]))
    path = cache.root / "minute_history" / "minute" / "AAA.json"
    candles = json.loads(path.read_text())["candles"]
    candles[100][4] *= 1.05   # 10:55 bar, complete before 11:00
    candles[100][5] *= 50
    _write(path, candles)
    again, _ = build_dataset(config, [SESSION], ideas=[_idea()], market=MarketCache(cache.root, config), news=news,
                             labeller=_labeller([]))
    assert again[0]["volume_pace"] != rows[0]["volume_pace"]


def test_universe_breadth_reads_only_completed_minutes(config):
    open_at = datetime.combine(SESSION, time(9, 15), IST)
    minutes = {s: [Bar(open_at + timedelta(minutes=i), 10, 10, 10, 10 + (i if s == "A" else -i), 100) for i in range(60)]
               for s in ("A", "B")}
    grid = UniverseSession(SESSION, minutes, {"A": 10.0, "B": 10.0}, config)
    at = open_at + timedelta(minutes=30)
    first = grid.breadth(at)
    for bars in minutes.values():
        bars[40:] = [Bar(b.ts, 99, 99, 99, 99, 1) for b in bars[40:]]
    assert UniverseSession(SESSION, minutes, {"A": 10.0, "B": 10.0}, config).breadth(at) == first
    assert first["breadth_above_prev_close"] == 0.5


def test_regime_uses_only_sessions_before_the_signal(config):
    from shared.contracts.bar import bars_from_kite
    bars = bars_from_kite(_daily(3, count=120))
    record = session_regime(SESSION, bars, [], {"X": bars}, config)
    spoiled = [b if b.session < SESSION else Bar(b.ts, 1, 1000, 1, 999, 1) for b in bars]
    assert session_regime(SESSION, spoiled, [], {"X": spoiled}, config) == record
    assert record["vix_status"] == "UNAVAILABLE" and record["nifty_trend"] in {"TREND_UP", "TREND_DOWN", "RANGE"}


def test_trend_detects_a_steady_uptrend(config):
    start = datetime(2026, 1, 1, tzinfo=IST)
    bars = [Bar(start + timedelta(days=i), 100 + i, 101.5 + i, 99.5 + i, 101 + i, 1) for i in range(80)]
    assert trend(bars, config)["trend"] == "TREND_UP"


# ---- news as-of ------------------------------------------------------------------------------------------

def _at(day, h, m=0):
    return datetime(2026, 10, day, h, m, tzinfo=IST).astimezone().isoformat()


def _news_store(path, stories, runs=(), prunes=()):
    """A fixture of the AI news store (aiad.news.store schema subset): stories = (key, ingested_at, symbols)."""
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE news_items (dedup_key TEXT PRIMARY KEY, published_at TEXT, ingested_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL, region TEXT NOT NULL, source_count INTEGER NOT NULL,
            market_cap_bucket TEXT NOT NULL, rag_indexed INTEGER NOT NULL DEFAULT 0, payload_json TEXT NOT NULL);
        CREATE TABLE news_runs (run_at TEXT PRIMARY KEY, status TEXT NOT NULL, source_ok INTEGER NOT NULL,
            source_total INTEGER NOT NULL, raw INTEGER NOT NULL, stored INTEGER NOT NULL, new INTEGER NOT NULL,
            errors_json TEXT NOT NULL);
        CREATE TABLE news_retention_runs (run_at TEXT PRIMARY KEY, window_days INTEGER NOT NULL,
            rows_before INTEGER NOT NULL, rows_after INTEGER NOT NULL, pruned INTEGER NOT NULL,
            kept_company_events INTEGER NOT NULL);""")
    conn.executemany("INSERT INTO news_items VALUES (?, NULL, ?, ?, 'IN', 1, 'LARGE', 0, ?)",
                     [(k, at, at, json.dumps({"dedup_key": k, "symbols": list(s)})) for k, at, s in stories])
    conn.executemany("INSERT INTO news_runs VALUES (?, ?, 1, 1, 1, 1, 1, '[]')", list(runs))
    conn.executemany("INSERT INTO news_retention_runs VALUES (?, ?, 10, 9, ?, 0)", list(prunes))
    conn.commit()
    conn.close()


def _store_config(config, db, monkeypatch):
    monkeypatch.delenv("AI_NEWS_DB", raising=False)
    config["news"]["databases"] = [str(db)]
    return config


def test_news_counts_only_stories_captured_by_the_signal(tmp_path, config, monkeypatch):
    db = tmp_path / "news.sqlite3"
    _news_store(db, [("x0", _at(1, 0, 5), ["OTHER"]),
                     ("a1", _at(1, 10, 0), ["AAA", "BBB"]),
                     ("a2", _at(1, 10, 59), ["aaa"]),
                     ("a3", _at(1, 11, 1), ["AAA"]),           # captured after the signal: never used
                     ("z9", _at(1, 15, 0), [])])
    news = NewsFeatures.from_store(_store_config(config, db, monkeypatch))
    out = news.features("AAA", SIGNAL_AT)
    assert out["news_status"] == OK and out["news_count_short"] == 2.0
    assert out["news_count_long"] is None          # 24 h window starts before coverage -> incomplete, not zero
    assert news.features("CCC", SIGNAL_AT)["news_count_short"] == 0.0     # covered and quiet: a real zero
    assert news.features("AAA", datetime(2026, 9, 30, 15, 0, tzinfo=IST))["news_status"] == NO_COVERAGE
    assert out["news_sentiment"] is None
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM news_items").fetchone()[0] == 5   # never written


def test_t2780_a_signal_after_the_store_stopped_is_not_covered_never_zero(tmp_path, config, monkeypatch):
    """T-2780: the old store stopped on 22 Oct and every later signal read '0 stories, OK'. After the store's last
    capture (newest story or successful run) a signal is NOT_COVERED with no counts."""
    db = tmp_path / "news.sqlite3"
    _news_store(db, [("a1", _at(20, 10), ["AAA"]), ("a2", _at(22, 9, 30), ["BBB"])],
                runs=[(_at(22, 10, 0), "OK"), (_at(22, 10, 15), "ERROR")])
    news = NewsFeatures.from_store(_store_config(config, db, monkeypatch))
    assert news.coverage_end == datetime(2026, 10, 22, 10, 0, tzinfo=IST)   # the last OK run, after the last story
    late = news.features("AAA", datetime(2026, 10, 26, 11, 0, tzinfo=IST))
    assert late == {"news_count_short": None, "news_count_long": None, "news_status": "NOT_COVERED",
                    "news_sentiment": None}
    assert news.features("BBB", datetime(2026, 10, 22, 9, 59, tzinfo=IST))["news_count_short"] == 1.0


def test_news_coverage_starts_after_a_retention_prune_that_removed_stories(tmp_path, config, monkeypatch):
    db = tmp_path / "news.sqlite3"
    _news_store(db, [("a1", _at(1, 9), ["AAA"]), ("a2", _at(20, 9), ["AAA"])],
                prunes=[(_at(25, 10), 10, 1), (_at(26, 10), 3, 0)])    # only a prune that removed rows counts
    news = NewsFeatures.from_store(_store_config(config, db, monkeypatch))
    assert news.coverage_start == datetime(2026, 10, 15, 10, tzinfo=IST)
    assert news.features("AAA", datetime(2026, 10, 10, 11, tzinfo=IST))["news_status"] == NO_COVERAGE


def test_the_old_server_news_db_and_a_missing_store_are_unavailable(tmp_path, config, monkeypatch):
    old = tmp_path / "news.db"
    conn = sqlite3.connect(old)
    conn.execute("CREATE TABLE news_history (id INTEGER PRIMARY KEY, item_id TEXT, captured_at TEXT, ticker_tags TEXT)")
    conn.commit()
    conn.close()
    for path in (old, tmp_path / "absent.sqlite3"):
        out = NewsFeatures.from_store(_store_config(config, path, monkeypatch)).features("AAA", SIGNAL_AT)
        assert out["news_status"] == UNAVAILABLE and out["news_count_short"] is None


def test_the_news_store_override_is_the_ai_store_env(tmp_path, config, monkeypatch):
    db = tmp_path / "elsewhere.sqlite3"
    _news_store(db, [("a1", _at(1, 10), ["AAA"])])
    config["news"]["databases"] = [str(tmp_path / "absent.sqlite3")]
    monkeypatch.setenv("AI_NEWS_DB", str(db))
    assert NewsFeatures.from_store(config).features("AAA", datetime(2026, 10, 1, 10, 0, tzinfo=IST))["news_status"] == OK


# ---- dataset ------------------------------------------------------------------------------------------

def test_dataset_rows_labels_and_files(cache, config, tmp_path):
    calls = []
    ideas = [_idea("I1"), _idea("I2", activated=False, at=SIGNAL_AT + timedelta(minutes=30))]
    rows, meta = build_dataset(config, [SESSION], ideas=ideas, market=cache,
                               news=NewsFeatures.unavailable(config, "t"), labeller=_labeller(calls))
    by_id = {r["idea_id"]: r for r in rows}
    assert by_id["I1"]["label"] == 1 and by_id["I1"]["net_rupees"] == 400.0
    assert by_id["I2"]["label"] is None and by_id["I2"]["label_status"] == "NOT_ACTIVATED"
    assert len(calls) == 1 and calls[0]["bars"] > 0
    assert by_id["I1"]["baseline_order"] == 1 and by_id["I2"]["baseline_order"] == 2
    assert by_id["I1"]["reward_risk_t1"] == pytest.approx(1.0) and by_id["I1"]["risk_rupees"] == pytest.approx(500)
    assert by_id["I1"]["sector"] == "Banks" and by_id["I1"]["sector_peers"] == 2
    paths = save_dataset(rows, meta, tmp_path / "out", "ds")
    assert read_dataset(paths["jsonl"])[0]["idea_id"] == rows[0]["idea_id"] and paths["csv"].is_file()
    assert meta["labelled_rows"] == 1 and "SHADOW" in meta["mode"]


# ---- model + validation -------------------------------------------------------------------------------

def _synthetic(sessions: int, per_session: int = 6, seed: int = 1) -> list[dict]:
    rnd, rows, start = random.Random(seed), [], date(2026, 9, 1)
    days = _weekdays(start + timedelta(days=sessions * 2), sessions)
    for s, day in enumerate(days):
        for j in range(per_session):
            strength = rnd.gauss(0, 1)
            win = rnd.random() < 1 / (1 + math.exp(-2.5 * strength))
            rows.append({"idea_id": f"{s}-{j}", "session": day.isoformat(), "family": "STAGED_BREAKOUT",
                         "breakout_strength_atr": strength, "volume_pace": rnd.gauss(1, 0.3),
                         "label": int(win), "net_rupees": 600.0 if win else -450.0, "baseline_order": j + 1,
                         "nifty_trend_aligned": rnd.choice([-1, 0, 1]), "own_trend_aligned": 1, "regime": "RANGE"})
    return rows


def test_logistic_model_learns_sign_and_ev(config):
    rows = _synthetic(20)
    model = fit(rows, ["breakout_strength_atr", "volume_pace"], config)
    assert model.coef[0] > 0.5
    assert model.avg_win == pytest.approx(600.0) and model.avg_loss == pytest.approx(450.0)
    scored = score_rows(model, rows[:5], config)
    for row in scored:
        p = row["p_t1_before_stop"]
        assert 0 < p < 1 and row["expected_value_rupees"] == pytest.approx(p * 600 - (1 - p) * 450, abs=0.1)


def test_scaling_is_fitted_on_training_rows_only(config):
    train, test = _synthetic(10, seed=2), _synthetic(4, seed=3)
    for row in test:
        row["breakout_strength_atr"] += 100
    model = fit(train, ["breakout_strength_atr"], config)
    assert abs(model.mean[0]) < 1.0                       # unaffected by the shifted test rows


def test_walk_forward_never_touches_holdout_and_holdout_runs_once(config, tmp_path):
    rows = _synthetic(24)
    sessions = sorted({r["session"] for r in rows})
    report = run(rows, config, tmp_path)
    holdout = report["split"]["holdout_sessions"]
    assert holdout == sessions[-6:]                      # most recent 25 %
    for fold in report["walk_forward"]["folds"]:
        assert not set(fold["train_sessions"] + fold["test_sessions"]) & set(holdout)
        assert max(fold["train_sessions"]) < min(fold["test_sessions"])
    assert report["holdout"]["evaluation_number"] == 1
    assert {"model_top_k", "baseline_top_k"} <= set(report["holdout"])
    assert all(r["family"] for r in report["regime_development"])
    again = run(rows, config, tmp_path)
    assert "already evaluated" in again["holdout"]["skipped"]
    ranking = json.loads(open(report["ranking_file"], encoding="utf-8").read())
    assert "SHADOW" in ranking["mode"] and "outcome" not in ranking["ideas"][0]


def test_small_sample_is_reported_not_hidden(config, tmp_path):
    rows = _synthetic(3)
    report = run(rows, config, tmp_path, min_train=1)
    text = " ".join(report["status"])
    assert "INSUFFICIENT_SAMPLE" in text and "DIAGNOSTIC" in text


def test_pipeline_has_no_order_or_remote_calls():
    import pathlib
    package = pathlib.Path(__file__).resolve().parents[2] / "backtest" / "selection"
    source = " ".join(p.read_text(encoding="utf-8") for p in package.glob("*.py"))
    for forbidden in ("place_order", "modify_order", "cancel_order", "httpx", "requests.", "openai", "anthropic"):
        assert forbidden not in source


def test_coarse_option_bars_are_for_labels_only(cache, config):
    _write(cache.root / "universe" / "options" / "ZZZ26OCT100PE.json", _minutes(9, 5.0))
    fresh = MarketCache(cache.root, config)
    assert fresh.option_minutes("ZZZ26OCT100PE") == []           # features never read the 5-minute cache
    assert len(fresh.option_label_bars("ZZZ26OCT100PE")) == 375
