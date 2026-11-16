"""Workstream A8 (review C, 17 Nov 2026): the replay-against-live comparison of the options lane. Before this change no
command compared a replay's alerts with the alerts the live lane recorded. A fixture lane log and a fixture run folder;
no Kite, no live store.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from backtest.sandbox import replay_vs_live as rvl

SESSION = "2026-11-16"


class Store:
    mode = "LIVE"

    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path)
        try:
            yield conn
        finally:
            conn.close()


def live_store(tmp_path, rows):
    path = tmp_path / "ideas.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE option_lane_log (id INTEGER PRIMARY KEY, mode TEXT, session TEXT, trigger_id TEXT, state TEXT,"
                 " failed_check TEXT, words TEXT, source TEXT, family TEXT, symbol TEXT, side TEXT, bar_close_at TEXT,"
                 " fired_at TEXT, tradingsymbol TEXT)")
    for r in rows:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, bar_close_at, fired_at, tradingsymbol) VALUES ('LIVE', ?, 't', ?, ?, ?, 'index', ?, ?,"
                     " ?, ?, ?, ?)", (SESSION, r["state"], r.get("failed"), r.get("words", "Alert sent"), r["family"],
                                      r["symbol"], r["side"], r["candle"], r["at"], r.get("contract")))
    conn.commit()
    conn.close()
    return Store(path)


def run_dir(tmp_path, rows):
    out = tmp_path / "run"
    out.mkdir()
    lines = [json.dumps({"label": "SIMULATED"})]
    for r in rows:
        lines.append(json.dumps({"label": "SIMULATED", "symbol": r["symbol"], "side": r["side"], "family": r["family"],
                                 "source": "index", "bar_close_at": r["candle"], "fired_at": r["at"], "state": r["state"],
                                 "contract": r.get("contract"), "tape": r.get("tape", "TAPE"),
                                 "check": {"failed_check": r.get("failed"), "words": r.get("words", "Alert sent")}}))
    (out / "lane.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def t(hm, s=5):
    return f"{SESSION}T{hm}:{s:02d}+05:30"


def test_each_live_alert_is_matched_or_explained_and_replay_only_alerts_are_listed(tmp_path):
    live = [{"symbol": "NIFTY", "side": "CE", "family": "F", "candle": t("09:45", 0), "at": t("09:45"), "state": "ALERTED",
             "contract": "NIFTY25NOV26000CE"},
            {"symbol": "BANKNIFTY", "side": "PE", "family": "F", "candle": t("10:00", 0), "at": t("10:00"), "state": "ALERTED",
             "contract": "BANKNIFTY25NOV52000PE"},
            {"symbol": "FINNIFTY", "side": "CE", "family": "F", "candle": t("10:30", 0), "at": t("10:30"), "state": "ALERTED",
             "contract": "FINNIFTY25NOV24000CE"},
            {"symbol": "SBIN", "side": "CE", "family": "F", "candle": t("11:00", 0), "at": t("11:00"), "state": "REFUSED",
             "failed": "spread", "words": "Not alerted: spread 1.4% (max 1%)", "contract": "SBIN25NOV800CE"}]
    replay = [{**live[0], "at": t("09:45", 50)},                                         # 45 s later: one close
              {**live[1], "at": t("10:03")},                                             # three closes later
              {**live[2], "state": "REFUSED", "failed": "spread", "words": "Not alerted: spread 3.5% (max 1%)"},
              {**live[3], "state": "ALERTED", "words": "Alert sent", "tape": "BARS"},
              {"symbol": "TCS", "side": "PE", "family": "F", "candle": t("12:00", 0), "at": t("12:00"), "state": "ALERTED",
               "contract": "TCS25NOV3000PE"}]
    result = rvl.compare(rvl.live_rows(live_store(tmp_path, live), SESSION), rvl.replay_rows(run_dir(tmp_path, replay)))
    by = {r["trigger"].split()[0]: r for r in result["rows"]}
    assert by["NIFTY"]["status"] == rvl.MATCHED
    assert by["BANKNIFTY"]["status"] == rvl.DIFFERENT and "180 s apart" in by["BANKNIFTY"]["why"]
    assert by["FINNIFTY"]["status"] == rvl.LIVE_ONLY and "spread 3.5%" in by["FINNIFTY"]["why"]
    only = {r["trigger"].split()[0]: r for r in result["replay_only"]}
    assert "spread 1.4%" in only["SBIN"]["why"] and only["TCS"]["why"] == "the live lane never logged this trigger"
    assert result["counts"] == {rvl.MATCHED: 1, rvl.DIFFERENT: 1, rvl.LIVE_ONLY: 1, rvl.REPLAY_ONLY: 2, "live_alerts": 3,
                                "replay_alerts": 4, "replay_bar_priced": 1}
    md = rvl.markdown(SESSION, result)
    assert "Live alerts 3: matched 1, different 1, live only 1" in md and "bar-priced, checks estimated" in md


def test_the_command_writes_the_plain_word_report(tmp_path, capsys):
    live = [{"symbol": "NIFTY", "side": "CE", "family": "F", "candle": t("09:45", 0), "at": t("09:45"), "state": "ALERTED",
             "contract": "NIFTY25NOV26000CE"}]
    store = live_store(tmp_path, live)
    run = run_dir(tmp_path, live)
    assert rvl.main(["--session", SESSION, "--run", str(run), "--db", str(store.path), "--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / f"{SESSION}-replay-vs-live.md").read_text(encoding="utf-8").startswith("# Replay against live")
    assert "matched 1" in capsys.readouterr().out
    assert rvl.main(["--session", SESSION, "--run", str(tmp_path), "--db", str(store.path)]) == 2   # no lane.jsonl
