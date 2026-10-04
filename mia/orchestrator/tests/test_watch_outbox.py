from orchestrator.storage import Repository


def test_watch_outbox_is_durable_and_same_forecast_deduplicates(tmp_path):
    path=tmp_path/'orchestrator.db'
    repo=Repository(path)
    repo.initialize()
    for ident in ('d1','d2'):
        repo.save_decision({'decision_id':ident,'created_at':'2026-10-02T06:00:00+00:00',
            'instrument':'NIFTY','decision':'WATCH_CE','data_conflict':False,
            'data_confidence':'HIGH','forecast_id':'forecast1','mode':'PAPER'})
    restarted=Repository(path)
    restarted.initialize()
    pending=restarted.pending_deliveries()
    assert len(pending)==1
    restarted.accept_delivery(pending[0]['event_id'])
    assert restarted.pending_deliveries()==[]
