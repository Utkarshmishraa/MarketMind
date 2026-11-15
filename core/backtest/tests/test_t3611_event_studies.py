"""T-3611 step 7: news and macro event studies on what the system knew at the time (backtest.research.event_study,
runner backtest.event_studies). Synthetic snapshots, releases and 5-minute bars on a fixed calendar; no store, no Kite.

Old code: there was no event study: no availability-based visibility (first_seen, never published_at), no matched
no-news control, no INSUFFICIENT grade for thin rows, no publication-time diagnostic kept apart from the grades."""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta

from backtest import event_studies as runner
from backtest import trial_ledger
from backtest.research import event_study as es
from shared.session import IST
from shared.contracts.bar import Bar

PREREG = es.load_preregistration()
DAYS = [date(2026, 11, 16) + timedelta(days=k) for k in range(40) if (date(2026, 11, 16) + timedelta(days=k)).weekday() < 5]


def _next(day: date) -> date:
    return DAYS[DAYS.index(day) + 1]


def _at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def _session_bars(day: date, price: float, jump_at: tuple | None = None, jump: float = 0.0, volume: float = 100.0) -> list[Bar]:
    out, p = [], price
    t = _at(day, 9, 15)
    for k in range(75):
        o = p
        if jump_at and (t.hour, t.minute) == jump_at:
            p = p * (1 + jump)
        p = p * (1 + (0.0002 if k % 2 else -0.0002))
        out.append(Bar(t, o, max(o, p), min(o, p), p, volume))
        t += timedelta(minutes=5)
    return out


def _bars(days=DAYS, jumps: dict | None = None) -> list[Bar]:
    out, price = [], 100.0
    for d in days:
        j = (jumps or {}).get(d)
        rows = _session_bars(d, price, *(j or (None, 0.0)))
        out += rows
        price = rows[-1].close
    return out


def _item(article: str, first_seen: datetime, *, published: datetime | None = None, sentiment: str | None = "POSITIVE",
          subject: str = "SYM:AAA", official: bool = False, severity: str = "LOW", scope: str = "COMPANY",
          event: str | None = None, status: str = "DEVELOPING") -> dict:
    return {"article_id": article, "first_seen_at": first_seen.isoformat(),
            "published_at": published.isoformat() if published else None, "official": official,
            "classification": None if sentiment is None else
            {"labels": {"sentiment": sentiment, "severity": severity, "scope": scope}},
            "event": {"event_id": event or f"ev-{article}", "subject": subject, "status": status}, "exposure": None}


def _snaps(days, items: list[dict], status: str = "OK") -> list[tuple[datetime, dict]]:
    """One snapshot per bar start; each holds the items first seen in (previous snapshot, T] (as the runner hands them)."""
    times = [b.ts for d in days for b in _session_bars(d, 100.0)]
    out, prev = [], None
    for t in times:
        held = [i for i in items if (prev is None or datetime.fromisoformat(i["first_seen_at"]) > prev)
                and datetime.fromisoformat(i["first_seen_at"]) <= t]
        out.append((t, {"status": status, "items": held, "returned": len(held), "limit": 2000}))
        prev = t
    return out


# ── no look-ahead ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_an_article_published_before_but_first_seen_after_the_signal_is_not_visible_at_the_signal():
    day = DAYS[0]
    late = _item("a1", _at(day, 10, 12), published=_at(day, 9, 0))
    seen = es.visible_units(_snaps([day], [late]), [], PREREG)
    unit = seen["units"][0]
    assert unit["visible_at"] == _at(day, 10, 15)          # the first snapshot after its first sight, never 09:00
    assert unit["visible_at"] > _at(day, 10, 10)
    assert unit["published_at"] == _at(day, 9, 0)          # kept for the latency diagnostic only


def test_an_item_the_store_hands_back_first_seen_after_T_is_dropped():
    day = DAYS[0]
    slip = _item("a2", _at(day, 11, 0))
    seen = es.visible_units([(_at(day, 10, 0), {"status": "OK", "items": [slip]})], [], PREREG)
    assert seen["units"] == [] and seen["counts"]["dropped_first_seen_after_T"] == 1


def test_a_later_label_never_moves_a_unit_to_another_group():
    day = DAYS[0]
    first = _item("a3", _at(day, 10, 1), sentiment=None, event="ev1")              # pending at its first sight
    later = _item("a4", _at(day, 11, 1), sentiment="NEGATIVE", event="ev1")        # same event, labelled later
    unit = es.visible_units(_snaps([day], [first, later]), [], PREREG)["units"][0]
    assert unit["label"] == es.PENDING and "LABEL_NEGATIVE" not in unit["groups"]


def test_unknown_stays_apart_from_neutral_and_conflicting_is_its_own_group():
    g_unknown, _ = es.news_groups([_item("u", _at(DAYS[0], 10, 0), sentiment="UNKNOWN")])
    g_neutral, _ = es.news_groups([_item("n", _at(DAYS[0], 10, 0), sentiment="NEUTRAL")])
    g_both, label = es.news_groups([_item("p", _at(DAYS[0], 10, 0), sentiment="POSITIVE"),
                                    _item("q", _at(DAYS[0], 10, 0), sentiment="NEGATIVE")])
    assert "LABEL_UNKNOWN" in g_unknown and "LABEL_NEUTRAL" not in g_unknown
    assert "LABEL_NEUTRAL" in g_neutral and "LABEL_UNKNOWN" not in g_neutral
    assert label == "CONFLICTING" and "CONFLICTING" in g_both and not {"LABEL_POSITIVE", "LABEL_NEGATIVE"} & g_both


def test_a_scheduled_release_is_visible_at_its_first_sight_not_its_scheduled_time_and_its_news_is_not_unscheduled():
    day = DAYS[0]
    release = {"event_type": "RELEASE_PUBLISHED", "date": day.isoformat(), "known_at": _at(day, 10, 7).isoformat(),
               "details": {"release": "IN_RBI_MPC", "actual_at": _at(day, 10, 0).isoformat()}}
    macro_news = _item("m1", _at(day, 10, 8), subject="", scope="MACRO", official=True)
    other = _item("o1", _at(day, 13, 0))
    units = {u["key"]: u for u in es.visible_units(_snaps([day], [macro_news, other]), [release], PREREG)["units"]}
    rbi = units[f"release:IN_RBI_MPC:{day.isoformat()}"]
    assert rbi["visible_at"] == _at(day, 10, 10) and {"SCHEDULED_MACRO", "MACRO_RBI"} <= rbi["groups"]
    assert units["event:ev-m1"]["instrument"] == es.INDEX and "UNSCHEDULED" not in units["event:ev-m1"]["groups"]
    assert "OFFICIAL" in units["event:ev-m1"]["groups"] and "UNSCHEDULED" in units["event:ev-o1"]["groups"]


# ── measures ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_measure_starts_at_the_bar_after_T_and_windows_past_the_close_are_not_measured():
    day = DAYS[1]
    bars = _bars(DAYS[:7], {day: ((10, 15), 0.01)})
    m = es.measure(bars, _at(day, 10, 15), PREREG, _next)
    anchor = next(b for b in bars if b.ts == _at(day, 10, 10)).close
    after15 = next(b for b in bars if b.ts == _at(day, 10, 25)).close
    assert m["gap"] is None and not m["off_market"]
    assert abs(m["windows"]["15m"]["return"] - (after15 / anchor - 1)) < 1e-6
    assert m["windows"]["15m"]["return"] > 0.009 and m["latency_minutes"] == 5.0
    late = es.measure(bars, _at(day, 15, 0), PREREG, _next)
    assert late["windows"]["60m"] is None and late["windows"]["close"] is not None
    assert m["windows"]["s5"] is not None


def test_off_market_visibility_reports_the_gap_and_session_windows_follow_the_calendar():
    bars = _bars(DAYS[:3])
    first = [b for b in bars if b.session == DAYS[1]][0]
    shifted = [Bar(b.ts, b.open * 1.02, b.high * 1.02, b.low * 1.02, b.close * 1.02, b.volume) if b.session >= DAYS[1] else b
               for b in bars]
    m = es.measure(shifted, first.ts, PREREG, _next)
    assert m["off_market"] and abs(m["gap"] - 0.02) < 0.001
    assert m["windows"]["next_session"] is not None and m["windows"]["s3"] is None   # no bars on the 3rd session


def test_volume_change_reads_the_same_clock_slots_of_earlier_sessions():
    days = DAYS[:7]
    bars = []
    for k, d in enumerate(days):
        bars += _session_bars(d, 100.0, volume=300.0 if k == 6 else 100.0)
    m = es.measure(bars, _at(days[6], 10, 0), PREREG, _next)
    assert abs(m["windows"]["30m"]["volume_change"] - 2.0) < 1e-6


# ── the study and its grades ───────────────────────────────────────────────────────────────────────────────────────
def _study(prereg, sessions: int = 24, events_every: int = 2):
    days = DAYS[:sessions]
    event_days = days[::events_every]
    jumps = {d: ((10, 0), 0.01 + 0.001 * k) for k, d in enumerate(event_days)}
    items = [_item(f"x{k}", _at(d, 9, 58), published=_at(d, 9, 30)) for k, d in enumerate(event_days)]
    bars = _bars(days + DAYS[sessions:sessions + 6], jumps)
    return es.study(_snaps(days, items), [], lambda s: bars if s == "AAA" else [], prereg, _next,
                    search_fn=lambda daily: {"state": "OK", "significant": True,
                                             "per_try": {k: {"beats_search": True} for k in daily}})


def test_thin_rows_are_insufficient_with_their_sample_size():
    body = _study(PREREG, sessions=10)
    row = body["groups"]["LABEL_POSITIVE"]["windows"]["15m"]["grade"]
    assert row["grade"] == es.INSUFFICIENT and row["n"] == 5 and row["sessions"] == 5
    assert all(w["grade"]["grade"] == es.INSUFFICIENT for g in body["groups"].values() for w in g["windows"].values())


def test_a_clear_reaction_over_the_minimum_is_graded_against_its_quiet_controls():
    prereg = copy.deepcopy(PREREG)
    prereg["decision_rule"].update({"min_events": 10, "min_sessions": 10})
    prereg["control"]["quiet_hours"] = 1
    body = _study(prereg)
    win = body["groups"]["LABEL_POSITIVE"]["windows"]["15m"]
    assert win["grade"]["grade"] == es.CONFIRMED and win["grade"]["mean_excess"] > 0.009
    assert body["groups"]["LABEL_POSITIVE"]["with_controls"] == 12
    assert body["groups"]["LABEL_NEGATIVE"]["windows"]["15m"]["grade"]["grade"] == es.INSUFFICIENT
    assert body["no_relevant_news"]["descriptive_only"] and body["no_relevant_news"]["units"] > 0


def test_the_publication_time_run_is_a_labelled_diagnostic_never_a_grade_or_a_try():
    body = _study(PREREG, sessions=10)
    diag = body["latency_diagnostic"]
    assert diag["label"].startswith(es.DIAGNOSTIC)
    assert diag["groups"]["LABEL_POSITIVE"]["first_seen_lag_minutes_median"] == 28.0
    assert all("grade" not in w for g in diag["groups"].values() for w in g["windows"].values())
    keys = es.tries(PREREG)
    assert len(keys) == len(PREREG["groups"]) * len(PREREG["windows"]) and not any("NO_RELEVANT" in k for k in keys)


def test_each_group_window_is_one_try_per_version(tmp_path):
    ledger = tmp_path / "trials.jsonl"
    rows = es.trial_rows(PREREG, "v1", "2026-11-16")
    assert trial_ledger.register(rows, ledger) == len(es.tries(PREREG))
    assert trial_ledger.register(rows, ledger) == 0
    assert es.version(b"a") != es.version(b"b")


# ── runner: forward only, one read per moment ─────────────────────────────────────────────────────────────────────
def test_the_runner_reads_nothing_first_seen_on_or_before_the_registered_day_and_caches_each_moment(tmp_path):
    day = DAYS[0]
    old = _item("old", datetime(2026, 11, 15, 20, 0, tzinfo=IST))
    new = _item("new", _at(day, 9, 0))
    calls = []

    def read(at, hours):
        calls.append((at, hours))
        return {"status": "OK", "items": [i for i in (old, new) if datetime.fromisoformat(i["first_seen_at"]) <= at]}
    times = [_at(day, 9, 15), _at(day, 9, 20)]
    since = runner.registered_end(PREREG["registered"])
    got = runner.snapshots(times, read, tmp_path / "s.jsonl", since)
    assert [i["article_id"] for i in got[0][1]["items"]] == ["new"] and got[1][1]["items"] == []
    again = runner.snapshots(times, read, tmp_path / "s.jsonl", since)
    assert len(calls) == 2 and json.dumps(again[0][1], sort_keys=True) == json.dumps(got[0][1], sort_keys=True)
    assert runner.snapshot_times(_bars([date(2026, 11, 13), day]), PREREG["registered"])[0] == _at(day, 9, 15)
