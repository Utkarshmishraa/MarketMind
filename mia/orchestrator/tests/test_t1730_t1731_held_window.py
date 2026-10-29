"""T-1730 / T-1731 (research docs/designs/T-1722-held-card-lapse.md, 24 Oct 2026).

T-1730 root cause: the HELD_BACKTEST branch of router.approval_decision added the "approve with a written reason" line
for ANY event type of a held row, and only APPROACHING (idea_gate.not_approvable_events) was refused, so a held idea's
STOP_HIT / TARGET_HIT / TRAILING_STOP_HIT / EXPIRED / CANCELLED notice was approvable (115 of 144 held rows live on
24 Oct). Now only a held ENTRY card is approvable with a reason.

T-1731 (lead decision, option C): a held card keeps HELD_BACKTEST but gets the pending card's approval window
(monitor.cutoff_for, via monitor.held_window_passed), computed at read / approve time and written nowhere. Past it the
card is REFUSED with a plain reason and the inbox list carries it in the light shape, like a lapsed row. The held
paper track still finds the idea as held (it reads the stored status).

Fixed clock; synthetic cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing
places orders.
"""
from datetime import datetime

from fastapi.testclient import TestClient

from orchestrator import held_track
from orchestrator.api import create_app
from orchestrator.ideas.read_views import HELD_PREFIX
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import daily, gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401

REASON = "SIMULATED: owner takes the negative family knowingly"
WINDOW = "held card's window passed (age (30 min after new idea))"


def at(monkeypatch, *when):
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(*when, tzinfo=IST))


def case_file(client, event_id):
    r = client.get(f"/api/orchestrator/inbox/{event_id}", params={"fresh": "true"})
    assert r.status_code == 200, r.text
    return r.json()["item"]


def setup(tmp_path, stop=False):
    store = negative_store(tmp_path / "live.sqlite3")
    return store, by_key(store.save_ideas(scenario(stop=stop)))


def test_a_fresh_held_entry_stays_approvable_with_a_reason_inside_the_window(tmp_path, cells, monkeypatch):  # noqa: F811
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the held window; the essentials are verified
    at(monkeypatch, 2026, 10, 1, 11, 10)   # NEW_IDEA bar 10:50, window 30 min -> 11:20
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    _store, created = setup(tmp_path)
    held = created["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        approval = case_file(client, held["event_id"])["approval"]
        assert approval["state"] == "OVERRIDE", approval
        assert approval["override"][0].startswith(HELD_PREFIX) and not approval["never"]
        row = next(i for i in client.get("/api/orchestrator/inbox").json()["items"]
                   if i["event_id"] == held["event_id"])
        assert row["status"] == "HELD_BACKTEST" and row["approval"]["state"] == "OVERRIDE"
        assert row["risk_gate"].get("view") != "light" and "held_window_passed" not in row


def test_the_same_held_entry_after_the_window_is_refused_and_stays_held(tmp_path, cells, monkeypatch):  # noqa: F811
    at(monkeypatch, 2026, 10, 1, 11, 21)
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store, created = setup(tmp_path)
    held = created["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        approval = case_file(client, held["event_id"])["approval"]
        assert approval["state"] == "REFUSED", approval
        assert any(n.startswith(WINDOW) for n in approval["never"]), approval["never"]
        r = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve", json={"override_reason": REASON})
        assert r.status_code == 409 and WINDOW in r.text, r.text
    # nothing was rewritten: the row is still held, so the held paper track and the day review still see it as held
    assert store.inbox.get(held["event_id"])["status"] == "HELD_BACKTEST"
    assert "neg1" in held_track.held_ideas(store, ["neg1"])


def test_fridays_held_entry_is_refused_on_monday_at_the_open(tmp_path, cells, monkeypatch):  # noqa: F811
    at(monkeypatch, 2026, 10, 5, 9, 16)   # Thu 1 Oct card, next sessions: Fri 2 Oct, Mon 5 Oct
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    _store, created = setup(tmp_path)
    held = created["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        approval = case_file(client, held["event_id"])["approval"]
        assert approval["state"] == "REFUSED"
        assert any(n.startswith(WINDOW) for n in approval["never"]), approval["never"]


def test_held_exit_notices_are_never_approvable(tmp_path, cells, monkeypatch):  # noqa: F811
    at(monkeypatch, 2026, 10, 1, 11, 31)   # STOP_HIT at 11:30: inside its own end-of-session window
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    _store, created = setup(tmp_path, stop=True)
    notice = created["neg1:STOP_HIT"]
    assert notice["status"] == "HELD_BACKTEST"
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        approval = case_file(client, notice["event_id"])["approval"]
        # old code: OVERRIDE ("Held by the backtest gate ... approve only with a written reason")
        assert approval["state"] == "REFUSED", approval
        assert "STOP_HIT is a notice of a held idea, not an entry: it cannot be approved" in approval["never"]
        assert not any(o.startswith(HELD_PREFIX) for o in approval["override"])
        r = client.post(f"/api/orchestrator/inbox/{notice['event_id']}/approve", json={"override_reason": REASON})
        assert r.status_code == 409 and "not an entry" in r.text, r.text


def test_out_of_window_held_rows_list_in_the_light_shape(tmp_path, cells, monkeypatch):  # noqa: F811
    at(monkeypatch, 2026, 10, 1, 11, 21)
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    _store, created = setup(tmp_path)
    held = created["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        row = next(i for i in client.get("/api/orchestrator/inbox").json()["items"]
                   if i["event_id"] == held["event_id"])
        detail = case_file(client, held["event_id"])
    assert row["status"] == "HELD_BACKTEST"
    assert row["held_window_passed"].startswith(WINDOW)
    # the hold keeps its plain reason and code in the list; its figures stay on the case-file read
    hold = row["payload"]["backtest_hold"]
    assert hold["view"] == "compact" and hold["code"] == "NEGATIVE_EXPECTANCY_AFTER_COSTS" and hold["reason"]
    assert "figures" not in hold and detail["payload"]["backtest_hold"]["figures"]["n"] == 406
    # the lapsed row's shape (router._light_annotate): no full gate run, no quote, no sizing, no history
    assert row["risk_gate"]["view"] == "light" and row["risk_gate"]["verdict"] == "N/A"
    assert row["approval"] == {"state": "REFUSED", "never": [row["held_window_passed"]],
                               "why": [row["held_window_passed"]]}
    for key in ("sizing", "liquidity", "quote_display", "history"):
        assert key not in row, key
