"""T-2873 (owner decision 6 Nov 2026): the owner go-live button of one idea family x side (Backtest > My strategies,
the "Rules and strategies" card). A press turns the owner go-live switch (backtest.core.manifest.go_live_switch) ON or
OFF through the SAME writes as the owner's command line, never a second engine:

* ON (``APPROVE``): refused unless the family x side has a CERTIFIED holdout verdict for the rules in force. A
  certification that carries no approval yet gets one through ``approvals.approve_cell`` (GateStore.record_approval and
  the ledger line, the writes of ``certify approve``);
  its approval reference IS this press's audit row ("owner go-live press #<id> ..."). A certification the owner
  withdrew or suspended earlier is resumed through ``approvals.act`` (RESUME), the reason naming the audit row. A
  rolled-back approval is left to the command line (it names an earlier manifest).
* OFF (``WITHDRAW``): refused unless the switch is ON; ``approvals.act`` (WITHDRAW), the reason naming the audit row.

Every press, refused ones included, appends one row to the gate store's append-only ``go_live_presses`` table: who,
when, family, side, certificate id (layer@config version@evaluated time of each CERTIFIED certification), action,
outcome and detail. The switch only feeds what ``owner_go_live`` / the approval reference already feed (the backtest
gate's ELIGIBLE route, which applies its own manifest and mode checks); nothing here places, modifies or cancels an
order, sizes a trade or changes an alert gate's settings.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from backtest.core.gate_rules import ALL_MARKETS
from backtest.core.manifest import go_live_switch

ACTIONS = ("APPROVE", "WITHDRAW")
NOT_CERTIFIED = "Not certified yet: needs a passing backtest certificate"
RESUMABLE = ("WITHDRAWN", "SUSPENDED")


class Refused(ValueError):
    """A press the rules refuse; the message is the plain reason shown on the card."""


def _certified(store, family: str, side: str, layers, version: str) -> list[tuple[str, dict]]:
    out = []
    for lay in sorted(set(layers)):
        cert = store.certification(family, side, ALL_MARKETS, lay, version)
        if cert and cert.get("verdict") == "CERTIFIED":
            out.append((lay, cert))
    return out


def certificate_id(certs: list[tuple[str, dict]]) -> str | None:
    """The certificate(s) a press acts on: layer@config version@evaluated time, comma separated; None when none."""
    return ",".join(f"{lay}@{c.get('config_version')}@{c.get('evaluated_at')}" for lay, c in certs) or None


def switch_of(store, family: str, side: str, layers, version: str) -> dict:
    """The go-live switch of one family x side now: the first CERTIFIED deciding layer's (the family row's reading)."""
    certs = _certified(store, family, side, layers, version)
    if not certs:
        return go_live_switch(None)
    lay, cert = certs[0]
    return go_live_switch(cert, store.latest_approval_action(family, side, ALL_MARKETS, lay))


def press(store, layers, family: str, side: str, action: str, who: str, version: str, ledger: Path | None,
          now: datetime | None = None, now_parts: dict | None = None) -> dict:
    """One owner press (see the module doc). Returns {"press": audit row, "owner_go_live": the switch after}; raises
    :class:`Refused` (after recording the refused press) when the rules refuse it."""
    from backtest.core import approvals
    action = str(action or "").upper()
    if action not in ACTIONS:
        raise Refused(f"action must be one of {', '.join(ACTIONS)}")
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    certs = _certified(store, family, side, layers, version)
    base = {"at": stamp, "who": str(who or "owner"), "family": family, "side": side, "action": action,
            "certificate_id": certificate_id(certs), "config_version": version}

    def refuse(why: str):
        store.record_go_live_press({**base, "outcome": "REFUSED", "detail": why})
        raise Refused(why)

    if not certs:
        refuse(NOT_CERTIFIED)
    switches = {lay: go_live_switch(c, store.latest_approval_action(family, side, ALL_MARKETS, lay)) for lay, c in certs}
    if action == "APPROVE":
        fresh = [lay for lay, c in certs if not str(c.get("approval_ref") or "").strip()]
        held = [lay for lay in switches if switches[lay]["owner_hold"] in RESUMABLE]
        if not fresh and not held:
            rolled = [lay for lay in switches if switches[lay]["switch"] == "OFF"]
            refuse("Rolled back: change it with python -m backtest.core.approvals" if rolled else "Already live")
        row = store.record_go_live_press({**base, "outcome": "ACCEPTED",
                                          "detail": f"approve {', '.join(fresh) or '-'}; resume {', '.join(held) or '-'}"})
        ref = f"owner go-live press #{row['id']} by {base['who']} at {stamp}"
        done, errors = (approvals.approve_cell(store, family, side, ref, version, fresh, ledger, now=now,
                                             now_parts=now_parts) if fresh else ([], []))
        if held:
            resumed, more = approvals.act(store, {lay: lay for lay in held}, family, side, "RESUME", ref, None, ledger)
            done, errors = done + resumed, errors + more
    else:
        live = [lay for lay in switches if switches[lay]["switch"] == "ON"]
        if not live:
            refuse("Not live: nothing to withdraw")
        row = store.record_go_live_press({**base, "outcome": "ACCEPTED", "detail": f"withdraw {', '.join(live)}"})
        ref = f"owner go-live press #{row['id']} by {base['who']} at {stamp}"
        done, errors = approvals.act(store, {lay: lay for lay in live}, family, side, "WITHDRAW", ref, None, ledger)
    if errors:
        store.record_go_live_press({**base, "outcome": "PARTLY_FAILED" if done else "FAILED",
                                    "detail": f"press #{row['id']}: {'; '.join(errors)}"})
        if not done:
            raise Refused(f"Not recorded: {'; '.join(errors)}")
    return {"press": {**row, "reference": ref}, "owner_go_live": switch_of(store, family, side, layers, version)}
