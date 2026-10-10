from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from replay_lab.backtest import engine
from orchestrator.ideas.options import Contract
from orchestrator.ideas.series import Bar, IST


def test_modelled_replay_records_emitted_staged_idea_rejected_as_not_activated(monkeypatch, tmp_path):
    session = date(2026, 10, 2)
    daily = [Bar(datetime.combine(session - timedelta(days=i), time(15, 30), IST),
                 100, 101, 99, 100, 1) for i in range(30, 0, -1)]
    intraday = [Bar(datetime.combine(session, time(9, 15), IST), 100, 101, 99, 100, 10)]
    contract = Contract("TEST26OCT100CE", 1, "TEST", date(2026, 10, 29), 100, "CE", 50)
    emitted = SimpleNamespace(
        idea_id="idea-1", kind="OPTION", horizon="OPTION", opened_session=session,
        family="STAGED_BREAKOUT", side="BUY", entry_at=intraday[0].ts,
        entry=101.0, stop=90.0, targets=[120.0], status="WATCH", reasons=["fixture"],
        contract={"tradingsymbol": contract.tradingsymbol},
        events=[SimpleNamespace(event_id="event-1", type="WATCHLIST", at=intraday[0].ts,
                                price=100.0, detail={"level": 101.0})])

    class Cache:
        root = tmp_path

        def bars(self, interval, symbol):
            return intraday if interval == "5minute" else []

        def daily(self, symbol):
            return daily

        def contracts(self, as_of=None):
            return {"TEST": [contract]}

    ctx = SimpleNamespace(
        cache=Cache(), model={}, config={}, staged={}, families={"STAGED_BREAKOUT"}, horizon=2,
        params={}, costs={}, labelling={}, lots=1, rate=0.0)
    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "strike_step", lambda contracts, spot: 1.0)
    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, bars: [
        SimpleNamespace(session=bar.session, atr=1.0) for bar in bars
    ])
    monkeypatch.setattr(engine, "realised_vol", lambda bars, model: 0.2)
    monkeypatch.setattr(engine, "modelled_contracts", lambda *args: [contract])
    monkeypatch.setattr(engine, "_staged_ideas", lambda *args: [emitted])

    # Existing callers may omit the optional collector and still get the same list return type.
    assert engine.modelled_trades(ctx, "TEST", "5minute", lambda _: None) == []
    rejected = []
    trades = engine.modelled_trades(ctx, "TEST", "5minute", lambda _: None, rejected)

    assert trades == []
    assert len(rejected) == 1
    row = rejected[0]
    assert row["candidate_id"]
    assert row == {
        "candidate_id": row["candidate_id"], "layer": "MODELLED", "interval": "5minute", "symbol": "TEST",
        "family": "STAGED_BREAKOUT", "side": "BUY", "session": "2026-10-02",
        "at": intraday[0].ts.isoformat(), "record_type": "CANDIDATE_REJECTED", "status": "REJECTED",
        "reason_code": "NOT_ACTIVATED",
        "reason": "staged simulator emitted an idea without an ACTIVATED event",
        "inputs": {"idea_id": "idea-1", "kind": "OPTION", "horizon": "OPTION", "opened_session": session,
                   "entry_at": intraday[0].ts, "entry": 101.0, "stop": 90.0, "targets": [120.0], "status": "WATCH",
                   "contract": {"tradingsymbol": "TEST26OCT100CE"}, "reasons": ["fixture"],
                   "events": [{"event_id": "event-1", "type": "WATCHLIST", "at": intraday[0].ts,
                               "price": 100.0, "detail": {"level": 101.0}}]},
    }
    repeated = []
    engine.modelled_trades(ctx, "TEST", "5minute", lambda _: None, repeated)
    assert repeated == rejected

    path = tmp_path / "backtest" / "rejected_candidates.jsonl"
    engine.write_rejected_candidates(rejected, path)
    import json
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(json.dumps(row, default=str))
