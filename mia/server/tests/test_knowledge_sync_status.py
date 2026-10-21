"""The publish to AIAD runs in the background; its status route reports the real counts (5 Oct: the page showed
'accepted Unavailable · rejected Unavailable' because the POST returns before any count exists)."""
from src.controllers import knowledge_controller as kc


def test_status_reports_counts_of_the_last_publish(monkeypatch):
    monkeypatch.setitem(kc._knowledge_sync_state, "running", False)
    monkeypatch.setitem(kc._knowledge_sync_state, "lastStatus", "ok")
    monkeypatch.setitem(kc._knowledge_sync_state, "lastResult", {"status": "ok", "published": 42, "rejected": 1,
                                                                 "snapshotDocumentsIndexed": 30})
    state = kc.knowledge_sync_status()
    assert state["running"] is False and state["published"] == 42 and state["rejected"] == 1


def test_status_while_running_and_on_error(monkeypatch):
    monkeypatch.setitem(kc._knowledge_sync_state, "running", True)
    monkeypatch.setitem(kc._knowledge_sync_state, "lastResult", None)
    assert kc.knowledge_sync_status()["running"] is True
    monkeypatch.setitem(kc._knowledge_sync_state, "running", False)
    monkeypatch.setitem(kc._knowledge_sync_state, "lastResult", {"status": "error", "detail": "AIAD unavailable"})
    assert kc.knowledge_sync_status()["detail"] == "AIAD unavailable"
