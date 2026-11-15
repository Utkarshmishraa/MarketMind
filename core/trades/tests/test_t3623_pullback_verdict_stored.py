"""T-3623: the trades side of the verdict by numbers. Old code: the read shown and alerted on was the AI's own call, the AI was
not told the lane, and the first alert said only "AI read coming". Now ai/ sends the verdict (numeric model or base rate) at once;
this service only stores and shows it, and keeps the AI's call apart. SIMULATED bars and positions, mocked services, fixed clock;
nothing here reaches an order, a gate or a size."""
from __future__ import annotations

import json

import httpx

from trades import pullback_read as pr
from trades.tests.test_pullback_read import CFG, Services, events_of, hold, near_leg, rows_of, run, serve, watch  # noqa: F401

VERDICT = {"read": "FAILING", "confidence": "moderate", "probability": 0.31, "source": "numeric model", "label": "MODEL",
           "words": "Numeric model, not AI: 31 % hold the failure level the rest of today (every touch 29 %), so FAILING"}


class WithVerdict(Services):
    def __call__(self, request: httpx.Request) -> httpx.Response:
        got = super().__call__(request)
        if request.url.path == "/v1/pullback/reads" and request.method == "POST" and self.ai == "up":
            return httpx.Response(202, json={**json.loads(got.content), "verdict": VERDICT,
                                             "verdict_record_line": "Verdict record: no record yet"})
        return got


def test_the_context_names_the_lane_and_the_underlying(watch):  # noqa: F811
    services = serve(watch, WithVerdict())
    hold(watch, near_leg(services))
    run(watch)
    context = services.posted[0]["context"]
    assert context["lane"] == "stock" and context["underlying"] == services.posted[0]["underlying"]


def test_the_verdict_is_the_read_at_once_and_leads_the_first_alert(watch):  # noqa: F811
    services = serve(watch, WithVerdict())
    hold(watch, near_leg(services))
    run(watch)
    row = rows_of(watch)[0]
    assert row["state"] == "PENDING" and row["read"] == "FAILING" and json.loads(row["ai"])["verdict"] == VERDICT
    [(_, message)] = events_of(watch)
    assert VERDICT["words"] in message and "AI explanation coming" in message


def test_the_ai_call_is_kept_apart_and_never_replaces_the_verdict(watch):  # noqa: F811
    services = serve(watch, WithVerdict())
    hold(watch, near_leg(services))
    run(watch)
    read_id = rows_of(watch)[0]["read_id"]
    services.reads = [{"read_id": read_id, "state": "READY", "read": "HOLDING", "confidence": "high", "why": [], "provider": "local",
                       "trigger_at": read_id, "verdict": VERDICT, "record_line": "AI right 0 of 1; saying 'fails' every time: 1 of 1"}]
    run(watch)
    row = rows_of(watch)[0]
    ai = json.loads(row["ai"])
    assert row["state"] == "READY" and row["read"] == "FAILING" and ai["ai_read"] == "HOLDING"
    with watch.tracker.repo.connect() as conn:
        shown = pr.panel(conn, row["position_id"], CFG)["reads"][0]
    assert shown["read"] == "FAILING" and shown["ai_read"] == "HOLDING" and shown["verdict"]["label"] == "MODEL"


def test_a_change_of_verdict_names_its_source_not_the_ai():
    pos = {"underlying": "SIMULATED"}
    facts = {"proves_it_wrong": {"words": "A 5m close below 990.00"}}
    assert pr.change_alert_text(pos, "HOLDING", "FAILING", facts, "r", "numeric model").startswith(
        "SIMULATED Read by the numeric model changed: HOLDING to FAILING")
    assert pr.change_alert_text(pos, "HOLDING", "FAILING", facts, "r").startswith("SIMULATED AI read changed")
