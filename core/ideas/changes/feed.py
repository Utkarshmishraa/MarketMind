"""The what-changed feed's items: the headline guard, the score, the 30-minute dedupe and the pinned top 5 (T-3755).

Pure: times come in as aware datetimes, thresholds from core/config/changes.yaml (UNCALIBRATED). The feed never sounds.

score = tier weight x magnitude (capped) x the class's lift (1.0 until the class has min_n graded items), and
``why_ranked`` says that in plain words so a trader can see why one line sits above another.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

PROVENANCE = "LIVE"
TIER_WORDS = {"position": "your position", "watch": "a name you watch", "market": "the market"}
_CODE = re.compile(r"\bT-\d+\b|\b[A-Za-z0-9]+_[A-Za-z0-9_]+\b")
_ORDER_WORDS = re.compile(r"\b(buy|sell|bought|sold)\b", re.IGNORECASE)
NO_RECORD_LABEL = "Not enough history yet"


class HeadlineRejected(ValueError):
    """A headline carried an internal code or an order word, or was too long (nothing is shown instead of a bad line)."""


def check_headline(text: str, cfg: dict) -> str:
    """The headline guard: plain words only, at most ``feed.headline_max_chars``, no ticket number, no snake_case or
    CODE_WORD, no Buy / Sell. Returns the text; raises HeadlineRejected."""
    text = str(text or "").strip()
    if not text:
        raise HeadlineRejected("empty headline")
    if len(text) > int(cfg["feed"]["headline_max_chars"]):
        raise HeadlineRejected(f"headline over {cfg['feed']['headline_max_chars']} characters: {text!r}")
    if _CODE.search(text):
        raise HeadlineRejected(f"headline carries an internal code: {text!r}")
    if _ORDER_WORDS.search(text):
        raise HeadlineRejected(f"headline carries an order word: {text!r}")
    return text


def subject_key(subject: dict) -> str:
    return str(subject.get("position_id") or subject.get("symbol") or subject.get("root") or subject.get("name"))


def dedupe_key(item: dict) -> tuple[str, str, str]:
    return (subject_key(item["subject"]), item["class"], str(item["level"]))


def default_record(cls: str) -> dict:
    return {"class_key": cls, "n": 0, "followed": 0, "base_followed": 0, "lift": None, "label": NO_RECORD_LABEL}


def _lift_used(record: dict, cfg: dict) -> float:
    if int(record.get("n") or 0) >= int(cfg["record"]["min_n"]) and record.get("lift") is not None:
        return float(record["lift"])
    return 1.0


def build_item(candidate: dict, cfg: dict, record: dict | None = None, *, as_of: datetime | None = None) -> dict:
    """A candidate of ``detectors`` made an item: guarded headline, score and why it ranks where it does, its class's
    record (n, followed, base, lift, label), source and as-of, provenance LIVE."""
    headline = check_headline(candidate["headline"], cfg)
    tier = candidate["tier"]
    weight = float(cfg["tiers"]["weights"][tier])
    magnitude = min(float(candidate["magnitude"]), float(cfg["tiers"]["magnitude_cap"]))
    record = record or default_record(candidate["class"])
    lift = _lift_used(record, cfg)
    measured = int(record.get("n") or 0) >= int(cfg["record"]["min_n"]) and record.get("lift") is not None
    at = candidate["at"]
    raw_id = f"{subject_key(candidate['subject'])}|{candidate['class']}|{candidate['level']}|{at.isoformat()}"
    return {
        "id": hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:12],
        "at": at.isoformat(),
        "tier": tier,
        "subject": candidate["subject"],
        "class": candidate["class"],
        "level": candidate["level"],
        "direction": candidate["direction"],
        "magnitude": magnitude,
        "headline": headline,
        "facts": candidate["facts"],
        "score": round(weight * magnitude * lift, 3),
        "why_ranked": (f"{TIER_WORDS[tier].capitalize()} (weight {weight:g}) x size {magnitude:g} x its record "
                       f"{lift:g} ({'measured' if measured else 'no record yet'})"),
        "record": record,
        "source": candidate["source"],
        "as_of": (as_of or at).isoformat(),
        "provenance": PROVENANCE,
        "label": "UNCALIBRATED",
    }


def dedupe(items: list[dict], recent: list[dict], cfg: dict) -> list[dict]:
    """Drop an item whose (subject, class, level) was already said inside ``feed.dedupe_minutes`` in the same direction.
    The other direction (a reversal) is kept. ``recent`` = items said before (any order); items inside ``items`` also
    count against each other, oldest first."""
    window = timedelta(minutes=float(cfg["feed"]["dedupe_minutes"]))
    last: dict[tuple, tuple[datetime, int]] = {}
    for old in sorted(recent, key=lambda i: i["at"]):
        last[dedupe_key(old)] = (datetime.fromisoformat(old["at"]), old["direction"])
    kept = []
    for item in sorted(items, key=lambda i: i["at"]):
        key = dedupe_key(item)
        at = datetime.fromisoformat(item["at"])
        seen = last.get(key)
        if seen is not None and at - seen[0] < window and item["direction"] == seen[1]:
            continue
        last[key] = (at, item["direction"])
        kept.append(item)
    return kept


def folded_by_record(item: dict, cfg: dict) -> bool:
    """A class whose lift stayed under ``record.fold_below_lift`` after ``record.fold_after_n`` graded items is folded
    away (said so on screen, never silenced: it stays in the list's fold)."""
    rec = item.get("record") or {}
    return (int(rec.get("n") or 0) >= int(cfg["record"]["fold_after_n"]) and rec.get("lift") is not None
            and float(rec["lift"]) < float(cfg["record"]["fold_below_lift"]))


def rank(items: list[dict], cfg: dict, limit: int | None = None) -> dict:
    """{"pinned": top N by score (newest first on a tie), "folded": the rest}. A class folded by its record is never
    pinned."""
    limit = int(limit or cfg["feed"]["default_limit"])
    ordered = sorted(items, key=lambda i: (i["score"], i["at"]), reverse=True)[:limit]
    eligible = [i for i in ordered if not folded_by_record(i, cfg)]
    pinned = eligible[: int(cfg["feed"]["pinned"])]
    pinned_ids = {i["id"] for i in pinned}
    return {"pinned": pinned, "folded": [i for i in ordered if i["id"] not in pinned_ids]}
