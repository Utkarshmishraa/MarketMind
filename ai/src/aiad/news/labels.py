"""T-3611 step 3: the rule-based labels of one article version (no model): event types, sentiment, directional bias,
severity, credibility, novelty, horizon and scope.

UNKNOWN is never NEUTRAL: NEUTRAL (sentiment) and NONE (bias) are said only when a neutral rule matched (a routine filing,
"in line with estimates", "keeps rates unchanged"); no rule matched = UNKNOWN. The words and the per-type table are config
(label_rules.json); CLASSIFIER_VERSION names that file's version with the filing-topic table's, so a changed rule is a
new classification version (aiad.news.history keeps every version with classified_at and available_at). Directional
bias is the article's own stated lean for its subject, never a market forecast.

Novelty is not read from the text: it is the article's place in its event (aiad.news.events: NEW opens one, REPEAT joins
one, CORRECTION / CONTRADICTION link to one, REVISED is a later version of the same article), UNKNOWN without an event.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from aiad.news import taxonomy

RULES_PATH = Path(__file__).with_name("label_rules.json")
UNKNOWN = "UNKNOWN"
SENTIMENTS = ("POSITIVE", "NEGATIVE", "MIXED", "NEUTRAL", UNKNOWN)
BIASES = ("UP", "DOWN", "MIXED", "NONE", UNKNOWN)
SEVERITIES = ("HIGH", "MEDIUM", "LOW", UNKNOWN)
CREDIBILITY = ("OFFICIAL", "REPORTED", "UNVERIFIED")
NOVELTY = ("NEW", "REPEAT", "CORRECTION", "CONTRADICTION", "REVISED", UNKNOWN)
HORIZONS = ("DAYS", "WEEKS", "MONTHS", UNKNOWN)
SCOPES = ("COMPANY", "SECTOR", "MARKET", "MACRO", UNKNOWN)
_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
_SPAN = {"DAYS": 1, "WEEKS": 2, "MONTHS": 3}


@lru_cache(maxsize=4)
def _rules(path: str = str(RULES_PATH)) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    word = lambda p: re.compile(rf"(?<![a-z0-9])(?:{p})(?![a-z0-9])")   # noqa: E731
    return {**data, "_event": [(t, word(p)) for t, p in data["event_keywords"]],
            "_re": {k: word(data[k]) for k in ("hedge", "correction", "denial", "sector")},
            "_sent": {k: word(v) for k, v in data["sentiment"].items()},
            "_bias": {k: word(v) for k, v in data["bias"].items()}}


def classifier_version() -> str:
    return f"{_rules()['version']}+{taxonomy.TAXONOMY_VERSION}"


def event_type_info(event_type: str) -> dict:
    """The per-type table row ({category, severity, horizon, window_hours}); an unknown type: category UNKNOWN, no window."""
    return _rules()["event_types"].get(event_type, {"category": UNKNOWN, "severity": UNKNOWN, "horizon": UNKNOWN,
                                                     "window_hours": 0})


def _text(title: str, lede: str) -> str:
    return re.sub(r"\s+", " ", f"{title or ''} {lede or ''}").strip().lower()


def _polarity(text: str, up, down, none, labels: tuple[str, str, str]) -> str:
    """labels = (up, down, neutral): both directions = MIXED, a neutral rule = the neutral label, nothing = UNKNOWN."""
    is_up, is_down = bool(up.search(text)), bool(down.search(text))
    if is_up and is_down:
        return "MIXED"
    if is_up or is_down:
        return labels[0] if is_up else labels[1]
    return labels[2] if none.search(text) else UNKNOWN


def classify(*, title: str, lede: str, topic: dict | None, source_class: str, aggregator: bool, entity: dict) -> dict:
    """The labels of one article version (novelty is set by aiad.news.events). Deterministic."""
    rules = _rules()
    text = _text(title, lede)
    types: list[str] = []
    if topic and topic.get("topic") not in (None, "", "OTHER"):
        types.append(topic["topic"])          # a filing: its subject line's topic (aiad.news.taxonomy) comes first
    if not topic:                              # a report: the config's words (the filing table reads subject lines only)
        types += [t for t, rx in rules["_event"] if rx.search(text) and t not in types]
    routine = bool(types) and all(t in rules["neutral_topics"] for t in types)
    sentiment = "NEUTRAL" if routine else _polarity(text, *(rules["_sent"][k] for k in ("positive", "negative", "neutral")),
                                                          ("POSITIVE", "NEGATIVE", "NEUTRAL"))
    bias = "NONE" if routine else _polarity(text, *(rules["_bias"][k] for k in ("up", "down", "none")), ("UP", "DOWN", "NONE"))
    infos = [event_type_info(t) for t in types]
    severity = max((i["severity"] for i in infos if i["severity"] in _RANK), key=_RANK.get, default=UNKNOWN)
    horizon = max((i["horizon"] for i in infos if i["horizon"] in _SPAN), key=_SPAN.get, default=UNKNOWN)
    if source_class == "OFFICIAL":
        credibility = "OFFICIAL"
    elif aggregator or rules["_re"]["hedge"].search(text):
        credibility = "UNVERIFIED"
    else:
        credibility = "REPORTED"
    categories = {i["category"] for i in infos}
    if entity.get("status") == "RESOLVED":
        scope = "COMPANY"
    elif "MACRO" in categories:
        scope = "MACRO"
    elif rules["_re"]["sector"].search(text):
        scope = "SECTOR"
    elif entity.get("status") == "MARKET":
        scope = "MARKET"
    else:
        scope = UNKNOWN
    stance = ("DENIAL" if rules["_re"]["denial"].search(text) else
              "CORRECTION" if rules["_re"]["correction"].search(text) else "REPORT")
    return {"event_types": types or [UNKNOWN], "sentiment": sentiment, "directional_bias": bias, "severity": severity,
            "credibility": credibility, "novelty": UNKNOWN, "horizon": horizon, "scope": scope, "stance": stance,
            "entity": {k: entity.get(k) for k in ("status", "symbol", "candidates", "where", "confidence")}}
