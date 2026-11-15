"""One alert per dip at the 20 EMA line (owner's review 7 Nov 2026, final report 15 Nov section 7 B): a stop alert inside
the line's band carries the pullback read; further stop hits in that dip and the read's own first alert stay in History.
Fixed clock, the BANKNIFTY 58000 CE sequence of 6 Nov (ema-pullback-stops.txt), SIMULATED prices; mocked collector and ai/.
Old code: the first trailing hit and the read were two alerts, a hit at a new level in the dip a third, and the stop alert
said nothing of the read. Stops away from the line are unchanged. No Kite, no orders."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import yaml

from shared.contracts.session_date import IST
from trades import plan_restart, position_state
from trades import pullback_read as pr
from trades.tests.test_pullback_read import MON, Services, ce, events_of, hold, near_leg, run, serve, watch  # noqa: F401

CFG = {"deeper_r": 0.5}
DAY = "2026-11-06"
LINE = "5m"
ALERTS = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"


def play(events, memory=None):
    """(kind, level, at_line) events through the rule: which sounded."""
    out = []
    for kind, level, line in events:
        sounds, _why, memory = position_state.decide(memory, kind, level, DAY, at_line=line, cfg=CFG)
        out.append(sounds)
    return out


def test_banknifty_6_nov_four_trailing_hits_on_the_5m_line_and_the_read_are_one_alert():
    """09:15 STOP_HIT away from the line (z5 -3.59), 09:30 STOP_NEAR, then 10:40, 11:05, 11:21 and 11:52 trailing hits on the
    5m line (-0.01 to -0.38 ATR) with restarts between and the read's first alert at 10:40."""
    morning = [("STOP_HIT", 473.2, None), ("STOP_NEAR", 501.0, None), (plan_restart.PLAN_RESTARTED, 473.2, None),
               ("TRAIL_MOVED", 583.7, None), ("TRAIL_MOVED", 653.85, None)]
    dip = [("TRAILING_STOP_HIT", 653.85, LINE), (pr.PULLBACK_READ, None, None)]
    for _ in range(3):
        dip += [(plan_restart.PLAN_RESTARTED, 653.85, None), ("TRAILING_STOP_HIT", 653.85, LINE)]
    sounded = play(morning + dip)
    assert sounded[:2] == [True, True]                       # away from the line: as before
    assert sounded[len(morning):].count(True) == 1           # old: the trailing hit and the read, two alerts
    assert sounded[len(morning)] is True                     # the first hit at the line is the one, and carries the read


def test_a_new_level_inside_the_dip_is_folded_and_a_stop_away_from_the_line_still_sounds():
    assert play([("TRAILING_STOP_HIT", 650.0, LINE), ("TRAILING_STOP_HIT", 655.0, LINE)]) == [True, False]
    # away from the line: unchanged, and it ends the dip, so the next hit at the line sounds again
    assert play([("TRAILING_STOP_HIT", 650.0, LINE), ("STOP_HIT", 600.0, None), ("TRAILING_STOP_HIT", 655.0, LINE)]) == \
        [True, True, True]
    assert play([("STOP_HIT", 600.0, None), ("STOP_HIT", 590.0, None)]) == [True, True]


def test_a_target_ends_the_dip_and_a_real_fall_still_sounds():
    assert play([("TRAILING_STOP_HIT", 650.0, LINE), ("TARGET_1_HIT", 700.0, None),
                 ("TRAILING_STOP_HIT", 690.0, LINE)]) == [True, True, True]
    memory = play_memory([("TRAILING_STOP_HIT", 650.0, LINE)])
    sounds, _why, _ = position_state.decide(memory, "TRAILING_STOP_HIT", 650.0, DAY, deeper=True, at_line=LINE, cfg=CFG)
    assert sounds is True                                    # 'deeper' is never folded by the dip


def test_the_read_alone_sounds_as_before_and_a_new_session_starts_afresh():
    assert play([(pr.PULLBACK_READ, None, None)]) == [True]
    memory = play_memory([("TRAILING_STOP_HIT", 650.0, LINE)])
    assert position_state.decide(memory, pr.PULLBACK_READ, None, "2026-11-09", cfg=CFG)[0] is True


def play_memory(events):
    memory = None
    for kind, level, line in events:
        _s, _w, memory = position_state.decide(memory, kind, level, DAY, at_line=line, cfg=CFG)
    return memory


# ── through the tracker ──
def delivered(watch, kind):
    with watch.tracker.repo.connect() as conn:
        return [r[0] for r in conn.execute("SELECT delivered FROM personal_events WHERE type=? ORDER BY at, rowid", (kind,))]


def test_the_stop_alert_at_the_line_opens_the_dip_and_folds_a_second_hit(watch):
    pos = ce()
    line = {"at_the_line": {"timeframe": LINE, "text": "SIMULATED at its 5-minute 20 EMA."}}
    with watch.tracker.repo.connect() as conn:
        watch.tracker._emit(conn, pos, "TRAILING_STOP_HIT", "a", 30.0, MON, "hit", {"level": 31.0, **line})
        watch.tracker._emit(conn, pos, "TRAILING_STOP_HIT", "b", 29.0, MON, "hit", {"level": 32.0, **line})
        watch.tracker._emit(conn, pos, "STOP_HIT", "c", 20.0, MON, "hit", {"level": 25.0})
    assert delivered(watch, "TRAILING_STOP_HIT") == [0, position_state.FOLDED]   # old: [0, 0]
    assert delivered(watch, "STOP_HIT") == [0]                                    # away from the line: unchanged


def test_the_reads_first_alert_stays_in_history_inside_a_dip(watch):
    services = serve(watch, Services())
    leg = near_leg(services)
    hold(watch, {**leg, "alert_memory": {"day": MON.date().isoformat(), "stops": ["31.00"], "dip": LINE}})
    assert run(watch) == 1
    assert [k for k, _ in events_of(watch)] == [pr.PULLBACK_READ]                 # kept in the position's History
    assert delivered(watch, pr.PULLBACK_READ) == [position_state.FOLDED]          # old: delivered (a second alert)


def test_the_stop_alert_carries_the_read_labelled_ai(watch):
    with watch.tracker.repo.connect() as conn:
        words, extra = pr.stop_read_words(conn, ce(), MON)
        assert "Pullback read (AI): it follows" in words and extra["pullback"]["label"] == "AI"
        at = datetime(2026, 11, 9, 10, 40, tzinfo=IST)
        conn.execute("INSERT INTO personal_pullback_reads (read_id, position_id, session, timeframe, candle_at, at, facts, "
                     "state, read, ai, record_line) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     ("r1", "p1", "2026-11-09", LINE, at.isoformat(), at.isoformat(),
                      json.dumps({"proves_it_wrong": {"words": "A 5m close below 990.00"}}), "READY", "HOLDING",
                      json.dumps({"confidence": "low"}), "AI record: 1 of 2 right"))
        words, extra = pr.stop_read_words(conn, ce(), MON)
    assert words == (" Pullback read (AI) 10:40: HOLDING (low). Proved wrong by a 5m close below 990.00. "
                     "AI record: 1 of 2 right.")
    assert extra == {"pullback": {"read_id": "r1", "read": "HOLDING", "label": "AI"}}


def test_a_stop_alert_ends_the_open_read_alert():
    supersedes = yaml.safe_load(ALERTS.read_text(encoding="utf-8"))["service"]["supersedes"]
    for stop in ("STOP_HIT", "TRAILING_STOP_HIT"):
        assert {"PULLBACK_READ", "PULLBACK_HOLDING", "PULLBACK_FAILING", "PULLBACK_UNCLEAR"} <= set(supersedes[stop])
