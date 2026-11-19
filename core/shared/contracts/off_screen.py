"""The off-screen alert interface (T-3734: "alerts reach the owner off-screen"). DRY RUN ONLY: nothing here sends anything.

An alert that matters reaches the owner when MarketMind is not on screen (a phone push, e-mail or chat message). That
is an external send and the owner has not chosen a channel, so this module builds only the shape of it:

* ``Message``: the plain text of one alert (the approval inbox's own formatter, credentials redacted, bounded).
* ``Channel``: what a channel is (a name, whether it is external, ``deliver``). ``DryRunChannel`` is the only one built:
  it writes the text it WOULD send into the service log (event ``off_screen_dry_run``, visible on the Logs page) and
  returns status DRY_RUN with ``sent`` False.
* ``Dispatcher``: runs the channels for one event. An EXTERNAL channel is refused (status REFUSED, said why) unless
  the owner has switched that channel on (``external_enabled``) AND the event was approved by a person in the inbox
  (``approved``). No external channel is implemented: the refusal is the contract a future adapter plugs into.

Pure: the time comes in as an argument; no network, no clock, no broker, no order. The approval inbox stays the one
gate: an unapproved event reaches only the dry-run log.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Protocol

from shared.contracts.notify_format import format_message
from shared.observability.redact import redact_text

_log = logging.getLogger("off_screen")

DRY_RUN = "DRY_RUN"
SENT = "SENT"
REFUSED = "REFUSED"
FAILED = "FAILED"
MAX_TEXT_CHARS = 600

REFUSED_UNAPPROVED = "not approved in the inbox: an external channel sends only an alert a person approved"
REFUSED_SWITCHED_OFF = "the owner has not switched this channel on"


@dataclass(frozen=True)
class Message:
    event_id: str
    kind: str
    title: str
    text: str
    at: str


@dataclass(frozen=True)
class Delivery:
    channel: str
    status: str
    sent: bool
    reason: str
    event_id: str
    at: str

    def as_dict(self) -> dict:
        return asdict(self)


class Channel(Protocol):
    """A way to reach the owner off-screen."""
    name: str
    external: bool

    def deliver(self, message: Message) -> Delivery: ...


def build_message(event: dict[str, Any], at: str) -> Message:
    """The message of one inbox / trade event: the formatter every alert text already uses, with credentials redacted
    and the length bounded. ``at`` = the moment it is built (ISO, passed in)."""
    kind = str(event.get("event_type") or event.get("decision") or event.get("category") or "EVENT")
    subject = str(event.get("underlying") or event.get("instrument") or event.get("symbol") or "")
    text = redact_text(format_message(event), MAX_TEXT_CHARS)
    return Message(event_id=str(event.get("event_id") or event.get("id") or ""), kind=kind,
                   title=redact_text(f"{kind} {subject}".strip(), 120), text=text, at=at)


class DryRunChannel:
    """Writes what would be sent into the log and sends nothing."""
    name = "dry_run"
    external = False

    def deliver(self, message: Message) -> Delivery:
        _log.info("off_screen_dry_run", extra={"event_id": message.event_id, "kind": message.kind,
                                               "title": message.title, "text": message.text,
                                               "would_send": True, "sent": False})
        return Delivery(self.name, DRY_RUN, False, "dry run: logged, nothing sent", message.event_id, message.at)


class Dispatcher:
    """Runs the channels for one event. ``external_enabled`` = the names of external channels the owner switched on
    (empty until the owner picks one); an external channel needs that AND ``approved``."""

    def __init__(self, channels: Iterable[Channel], external_enabled: Iterable[str] = ()):
        self.channels = list(channels)
        self.external_enabled = frozenset(external_enabled)

    def dispatch(self, event: dict[str, Any], *, approved: bool, at: str) -> list[Delivery]:
        message = build_message(event, at)
        out: list[Delivery] = []
        for channel in self.channels:
            if channel.external:
                if channel.name not in self.external_enabled:
                    out.append(Delivery(channel.name, REFUSED, False, REFUSED_SWITCHED_OFF, message.event_id, at))
                    continue
                if not approved:
                    out.append(Delivery(channel.name, REFUSED, False, REFUSED_UNAPPROVED, message.event_id, at))
                    continue
            try:
                out.append(channel.deliver(message))
            except Exception as exc:   # a channel failing never stops the others, and is said in the log (type only)
                _log.warning("off_screen_channel_failed", extra={"channel": channel.name,
                                                                  "error_class": type(exc).__name__,
                                                                  "event_id": message.event_id})
                out.append(Delivery(channel.name, FAILED, False, f"channel failed ({type(exc).__name__})",
                                    message.event_id, at))
        return out
