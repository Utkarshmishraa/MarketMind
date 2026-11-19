"""The small records of the channel watch: a post as received, and what the parser made of it."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30), "IST")


@dataclass(frozen=True)
class Post:
    """One channel message as the source received it. ``at`` is timezone-aware (converted to IST by the source)."""
    post_id: str
    at: datetime
    text: str
    reply_to: str | None = None
    has_image: bool = False

    def to_dict(self) -> dict[str, Any]:
        """A JSON-safe copy (the store keeps it raw so a better parser can be re-run over it)."""
        return {"post_id": self.post_id, "at": self.at.astimezone(IST).isoformat(timespec="seconds"), "text": self.text,
                "reply_to": self.reply_to, "has_image": self.has_image}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Post":
        """Rebuild a post from ``to_dict`` (or a recorded file row)."""
        at = datetime.fromisoformat(str(raw["at"]))
        if at.tzinfo is None:
            at = at.replace(tzinfo=IST)
        return cls(post_id=str(raw["post_id"]), at=at.astimezone(IST), text=str(raw.get("text") or ""),
                   reply_to=(str(raw["reply_to"]) if raw.get("reply_to") not in (None, "") else None),
                   has_image=bool(raw.get("has_image")))


@dataclass
class Contract:
    """An option (or future) as a post names it: underlying, strike, side CE / PE / FUT and as much of the expiry as it said."""
    underlying: str
    side: str
    strike: float | None = None
    month: str | None = None          # JAN..DEC as posted
    expiry_day: int | None = None     # the day of month when the post names one ("15 SEP")

    def key(self) -> tuple[str, float | None, str]:
        """What links an update to its idea: underlying, strike and side."""
        return (self.underlying, self.strike, self.side)

    def to_dict(self) -> dict[str, Any]:
        """A JSON-safe copy."""
        return {"underlying": self.underlying, "side": self.side, "strike": self.strike, "month": self.month,
                "expiry_day": self.expiry_day}


@dataclass
class Parsed:
    """What the parser made of one post. ``kind``: idea | watchlist | update | other | unknown. An ``unknown`` post is kept
    raw and flagged, never guessed (the owner reads the unknown share to see whether the formats changed)."""
    kind: str
    contract: Contract | None = None
    contracts: list[Contract] = field(default_factory=list)   # a watchlist's
    action: str | None = None
    entry_type: str | None = None     # at_price | trigger_above | trigger_below
    entry: float | None = None
    targets: list[float] = field(default_factory=list)
    stop: float | None = None
    event_kinds: list[str] = field(default_factory=list)      # an update's kinds, as the audit names them
    price: float | None = None
    stop_to: Any = None               # 'cost' or a number
    target_n: int | None = None
    flags: list[str] = field(default_factory=list)
