"""T-3021 (owner 6 Nov 2026; T-2953 verified only alert; no shadow mode): a 44 EMA signal is a real, stored PAPER idea, so
the paper ledger and the proof rule can read it; it is visible. D-013 (owner 12 Nov 2026: no alert blocked for proof
reasons): it raises a labelled PAPER TRIAL alert, information only (ALERT_ONLY), like the forward trials.

Old code: gateway.mode observe recorded the signal in engine_signals only: no idea, so no paper record, and no walk would
have ended one (only STAGED / INTRADAY / TRIAL families were followed). Mocked catalogue and premium, fixed clock; nothing
reaches Kite and nothing places orders."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

import httpx

from ideas import paper_ledger as pl
from ideas import paper_scores, signal_router
from ideas.ideas import liquidity, own_levels, paper_trials, policy
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.idea_rows import idea_from_stored
from ideas.ideas.untracked import TRIAL_FAMILIES
from ideas.signal_router import FAMILY
from ideas.tests.test_signal_router import CONTRACT, PUT, Harness, cfg_file, no_gate_block, payload  # noqa: F401 - fixtures
from option_charges import load_costs
from shared.contracts.provenance import record_label
import pytest

@pytest.fixture(autouse=True)
def _holding_config(monkeypatch):
    """The mechanics of the holds, on the file as it was while they were on (the shipped one lifts them, owner 11 Dec 2026)."""
    from pathlib import Path
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(Path(__file__).parent / "fixtures" / "family_standing_holds.yaml"))


def test_the_family_is_paper_only_with_its_ticket():
    assert paper_trials.is_trial(FAMILY) and FAMILY in TRIAL_FAMILIES
    assert FAMILY not in paper_trials.FAMILIES   # no pre-registered Trial row: the service's trial loop never runs it
    assert paper_trials.silent_reason(FAMILY) == {"reason": paper_trials.SILENT_REASON, "cap": None, "ticket": "T-3021"}


def _paper_alerts(h) -> list[dict]:
    rows = h.inbox()
    assert rows and all(r["status"] == "ALERT_ONLY" and paper_trials.LABEL in r["title"] for r in rows), rows
    return rows


def test_an_observed_signal_is_a_paper_idea_with_a_labelled_alert(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"]
    assert len(_paper_alerts(h)) == 1   # D-013: old code had no inbox row
    stored = h.live.ideas(limit=10)
    assert len(stored) == 1 and stored[0]["idea_id"] == body["idea_id"]
    idea = stored[0]
    assert idea["family"] == FAMILY and idea["kind"] == "OPTION" and idea["side"] == "BUY" and idea["notify"] is False
    assert idea["silent_reasons"]["*"]["reason"] == paper_trials.SILENT_REASON
    assert idea["reasons"][0].startswith("PAPER:")
    row = h.call("GET", "/api/ideas/signals").json()["signals"][0]
    assert row["status"] == "observed" and row["idea_id"] == body["idea_id"]    # the observed board keeps it
    assert h.post(payload()).json()["status"] == "duplicate" and len(h.live.ideas(limit=10)) == 1


def test_a_blocked_or_a_research_signal_stores_no_idea(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"), contracts={"NIFTY": []})
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] is None and body["would_be"]["status"] == "blocked"
    assert h.live.ideas(limit=10) == []
    h2 = Harness(tmp_path / "research", cfg_file("observe"))
    assert h2.post(payload(family="S01_ORB")).json()["idea_id"] is None and h2.live.ideas(limit=10) == []


def test_a_refused_submit_also_stays_a_paper_idea_with_a_labelled_alert(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"), submit_allowed=lambda family: (False, "not certified"))
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["reason"].startswith("SUBMIT_REFUSED") and body["idea_id"]
    assert len(_paper_alerts(h)) == 1


def test_the_entry_quote_is_read_so_the_ledger_can_count_the_idea_as_live_evidence(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    assert h.post(payload()).json()["idea_id"]
    assert h.entry_quotes == [h.live.ideas(limit=10)[0]["contract"]["tradingsymbol"]]


def test_a_blocked_signal_reads_no_entry_quote(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"), contracts={"NIFTY": []})
    h.post(payload())
    assert h.entry_quotes == []


def test_a_failed_entry_quote_keeps_the_idea_and_the_signal(tmp_path, cfg_file, no_gate_block, caplog):
    h = Harness(tmp_path, cfg_file("observe"))
    h.quote_error = OSError("no quote")
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] and len(h.live.ideas(limit=10)) == 1
    assert any("signal_paper_idea_failed" in r.getMessage() for r in caplog.records)


def test_a_failed_paper_save_still_records_the_signal(tmp_path, cfg_file, no_gate_block, monkeypatch, caplog):
    h = Harness(tmp_path, cfg_file("observe"))

    def broken(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(h.live, "save_ideas", broken)
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] is None
    assert h.call("GET", "/api/ideas/signals").json()["counts"]["observed"] == 1
    assert any("signal_paper_idea_failed" in r.getMessage() for r in caplog.records)


def test_the_notification_budget_keeps_it_silent_and_takes_no_slot(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    h.post(payload())
    idea = idea_from_stored(h.live.ideas(limit=10, events="full")[0])
    idea.notify = True
    params = load_params()
    policy.apply_notification_budget([idea], params)
    assert idea.notify is False and idea.silent_reasons["*"]["ticket"] == "T-3021"


def test_the_open_paper_idea_is_walked_to_its_exit_on_its_own_levels(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    h.post(payload())
    rows = h.live.own_levels_open()
    assert [r["family"] for r in rows] == [FAMILY]
    idea = idea_from_stored(rows[0])
    after = idea.events[-1].at
    start = after.replace(second=0, microsecond=0)
    fall = Bar(start, idea.stop + 1, idea.stop + 2, idea.stop - 2, idea.stop - 1, 100)
    events = own_levels.advance(idea, [fall], 5, start + timedelta(minutes=10), load_params(), (), None)
    assert idea.status == "CLOSED" and [e.type for e in events] == ["STOP_HIT"]
    h.live.save_ideas([idea], None, None, start + timedelta(minutes=10), own_levels=frozenset({idea.idea_id}))
    assert h.live.own_levels_open() == []
    assert len(_paper_alerts(h)) == 2   # the stop is a labelled information row too, never approvable


def test_a_replay_store_never_reads_a_paper_idea_as_open(tmp_path):
    from ideas.ideas.store import IdeaStore
    store = IdeaStore(tmp_path / "r.sqlite3", "REPLAY")
    store.initialize()
    assert store.own_levels_open() == []


# -- T-3074: the entry quote is read outside the router's write lock, bounded, and these paper ideas are capped ---------
class PostsWhileQuoting(Harness):
    """The first signal's quote read posts a second signal: it can only finish if the write lock is free."""
    second = None
    second_status = None

    async def quoted_entry(self, contract):
        await super().quoted_entry(contract)
        if self.second is not None:
            body, self.second = self.second, None
            transport = httpx.ASGITransport(app=self.app, client=(self.host, 50000))
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as c:
                reply = await c.post("/api/ideas/signals", json=body)
            self.second_status = reply.json()["status"]


class QuoteNeverAnswers(Harness):
    async def quoted_entry(self, contract):
        await asyncio.Event().wait()


def caps(h, per_session, per_symbol):
    real = load_params()
    real["monitoring"]["engine_paper"] = {"max_per_session": per_session, "max_per_symbol": per_symbol}
    h.service.params = lambda: real


def earlier(minutes, **over):
    """The same signal ``minutes`` earlier: another bar, so another signal and another idea."""
    start = datetime(2026, 10, 6, 10, 20, tzinfo=IST) - timedelta(minutes=minutes)
    base = payload()
    return payload(signal_id=f"{minutes + 1:016x}", trigger_bar={**base["trigger_bar"], "ts_open": start.isoformat()}, **over)


def test_t3074_the_write_lock_is_free_during_the_entry_quote(tmp_path, cfg_file, no_gate_block):
    h = PostsWhileQuoting(tmp_path, cfg_file("observe", max_signal_age_min=60))
    h.second = earlier(5)
    body = h.post(earlier(0)).json()
    assert body["status"] == "observed" and body["idea_id"]
    assert h.second_status == "observed"    # old code: the second post waits on the lock until the read is cancelled
    assert len(h.live.ideas(limit=10)) == 2


def test_t3074_the_signal_is_recorded_before_its_quote_is_read(tmp_path, cfg_file, no_gate_block):
    seen = []

    class Looks(Harness):
        async def quoted_entry(self, contract):
            with self.live.connect() as conn:
                seen.extend(tuple(r) for r in conn.execute("SELECT status, idea_id FROM engine_signals"))
    h = Looks(tmp_path, cfg_file("observe"))
    body = h.post(payload()).json()
    assert seen == [("observed", body["idea_id"])]


def test_t3074_the_entry_read_is_the_no_wait_path(monkeypatch):
    asked = []

    async def spy(contracts, *a, **k):
        asked.append((contracts, k))
        return {}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", spy)
    contract = {"tradingsymbol": "NIFTY26OCT24600CE", "instrument_token": 111}
    asyncio.run(signal_router.read_entry_quote(contract))
    assert asked == [([contract], {"background": True})]


def test_t3074_a_quote_miss_answers_inside_the_bound_and_the_fill_stays_modelled(tmp_path, cfg_file, no_gate_block, caplog):
    h = QuoteNeverAnswers(tmp_path, cfg_file("observe"))

    async def bounded():
        transport = httpx.ASGITransport(app=h.app, client=(h.host, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as c:
            return await asyncio.wait_for(c.post("/api/ideas/signals", json=payload()), 3.0)   # old code: held 5 s
    body = asyncio.run(bounded()).json()
    assert body["status"] == "observed" and body["idea_id"]
    assert any("signal_paper_idea_failed" in r.getMessage() for r in caplog.records)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(h.live, ledger, date(2026, 10, 6), load_costs(), tape_roots=[str(tmp_path / "no-tape")])
    with ledger.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger")]
    assert [r["entry_fill_basis"] for r in rows] == ["FALLBACK"]
    assert record_label(rows[0], rows[0], None) == "MODELLED"
    assert paper_scores.type_records(rows) == {}     # never counts toward the proof rule


def test_t3074_the_session_cap_holds_and_a_capped_signal_is_still_recorded_and_counted(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe", max_signal_age_min=60))
    caps(h, per_session=2, per_symbol=9)
    answers = [h.post(earlier(m)).json() for m in (0, 5, 10)]
    assert [bool(b["idea_id"]) for b in answers[:2]] == [True, True]
    capped = answers[2]
    assert capped["status"] == "observed" and capped["idea_id"] is None and "PAPER_CAPPED" in capped["reason"]
    assert capped["would_be"]["status"] == "accepted"
    assert len(h.live.ideas(limit=10)) == 2 and len(h.entry_quotes) == 2     # no idea and no quote read when capped
    listing = h.call("GET", "/api/ideas/signals").json()
    assert listing["counts"]["observed"] == 3 and listing["counts"]["paper_capped"] == 1
    assert h.post(earlier(10)).json()["status"] == "duplicate"


def test_t3074_the_symbol_cap_holds_and_leaves_other_symbols_alone(tmp_path, cfg_file, no_gate_block):
    other = Contract("RELIANCE26OCT24600CE", 211, "RELIANCE", date(2026, 10, 13), 24600.0, "CE", 75)
    h = Harness(tmp_path, cfg_file("observe", max_signal_age_min=60), contracts={"NIFTY": [CONTRACT, PUT], "RELIANCE": [other]})
    caps(h, per_session=9, per_symbol=1)
    assert h.post(earlier(0)).json()["idea_id"]
    assert h.post(earlier(5)).json()["idea_id"] is None
    assert h.post(earlier(10, symbol="RELIANCE", underlying_label=None)).json()["idea_id"]
    assert h.call("GET", "/api/ideas/signals").json()["counts"]["paper_capped"] == 1


def test_t3074_an_unreadable_cap_stores_no_paper_idea(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    h.service.params = lambda: {k: v for k, v in load_params().items() if k != "monitoring"}
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] is None and "PAPER_CAPPED" in body["reason"]
    assert signal_router.paper_limits(None) == (0, 0)


def test_t3074_the_committed_caps_are_read():
    assert signal_router.paper_limits(load_params()) == (10, 2)


def test_a_paper_only_family_keeps_its_paper_idea_but_raises_no_alert_at_all(tmp_path, cfg_file, no_gate_block):
    """Owner 19 Nov 2026 21:00: 44 EMA is paper only. Recorded and scored as before, labelled, no PAPER TRIAL alert."""
    h = Harness(tmp_path, cfg_file("observe"), paper_only=None)   # None: the shipped list (config/family_standing.yaml)
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"]
    assert h.inbox() == []                                           # no alert: no sound, no notification, no row to take
    (idea,) = h.live.ideas(limit=10)
    assert idea["idea_id"] == body["idea_id"] and idea["family"] == FAMILY and idea["notify"] is False
    assert idea["reasons"][0].startswith("PAPER ONLY: no edge yet")
    reason = idea["silent_reasons"]["*"]
    assert reason["reason"] == paper_trials.SILENT_REASON and reason["paper_only"] is True   # still measured as a paper idea
    assert h.entry_quotes == [idea["contract"]["tradingsymbol"]]     # the ledger still counts it as live evidence


def test_a_family_not_paper_only_keeps_the_labelled_paper_trial_alert(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"), paper_only=lambda family: False)
    assert h.post(payload()).json()["idea_id"] and len(_paper_alerts(h)) == 1
