"""Broker events reach the central log store (live Mon 16 Nov 2026: broker 0 rows there in an hour, 27 lines in
docker logs). Root cause: ServerLoggerAdapter inherited LoggerAdapter.process, which on Python < 3.13 replaces the
call's ``extra`` with the adapter's own, so ``event()`` lost log_event / log_fields and shared.observability's
CentralHandler dropped the record as a plain INFO line. Fails on the old code. No clock involved: the record path only.
"""
import logging

from shared.observability.client import CentralHandler
from src.core.logging_config import get_logger


class _Client:
    def __init__(self):
        self.sent = []

    def emit(self, event, **data):
        self.sent.append((event, data))


def _wired(name):
    client = _Client()
    log = get_logger(name, component="STARTUP")
    log.logger.handlers[:] = [CentralHandler(client)]
    log.logger.propagate = False
    log.logger.setLevel(logging.INFO)
    return log, client


def test_event_reaches_the_central_handler_with_its_fields():
    log, client = _wired("test.broker.events.store")
    log.event("application_ready", routes_registered=True)
    assert [event for event, _ in client.sent] == ["application_ready"]
    fields = client.sent[0][1]["fields"]
    assert fields["routes_registered"] is True and fields["component"] == "STARTUP"


def test_plain_info_still_stays_out_of_the_store():
    log, client = _wired("test.broker.events.plain")
    log.info("kite_margins_read status=OK")
    assert client.sent == []
