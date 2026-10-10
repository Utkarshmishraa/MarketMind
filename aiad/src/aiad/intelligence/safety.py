"""Input and output safety checks for host-supplied market context and model answers.

These are code controls, not prompt instructions: a host cannot send credentials through, and a
model cannot return order instructions or price predictions, whatever it was told.
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from aiad.security.redact import redact

MAX_CONTEXT_CHARS = 100_000
MAX_DEPTH = 8
MAX_LIST = 300

_SECRET_KEY = re.compile(
    r"token|secret|passw|api[_-]?key|authorization|cookie|credential|private[_-]?key|session|bearer",
    re.IGNORECASE,
)
# Known non-secret keys that the broad rule above would match: MIA's session dates and Kite's public instrument
# ids. Matching them dropped every live MIA idea (`opened_session`) before it reached AIAD (T-178).
_NOT_SECRET = frozenset({"opened_session", "session", "session_date", "market_session", "trade_session",
                         "sessions_held", "warmup_sessions", "sessions", "instrument_token", "exchange_token"})
# ...but only with values that look like what they are (a date/time/id or a plain state word). An opaque string
# under one of these keys is still treated as a credential (review 5 Oct: {"session": "<raw token>"}).
_HARMLESS_VALUE = re.compile(r"^(?:[0-9][0-9:\-T+. ]{0,39}|[A-Za-z][A-Za-z_ ]{0,31})$")


class ContextRejected(ValueError):
    """The context must not be processed; the message is safe to show to the host."""


def _walk(value: Any, path: str, depth: int, found: list[str]) -> None:
    if depth > MAX_DEPTH:
        raise ContextRejected(f"context nesting is deeper than {MAX_DEPTH} levels")
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            # Credentials are strings: a secret-looking key holding a number (max_tokens, session counts) or a
            # container is not one by itself; containers are still walked and every string value is scanned.
            if (_SECRET_KEY.search(str(key)) and isinstance(item, str) and item.strip()
                    and not (str(key).lower() in _NOT_SECRET and _HARMLESS_VALUE.match(item.strip()))):
                found.append(here)
            _walk(item, here, depth + 1, found)
    elif isinstance(value, list):
        if len(value) > MAX_LIST:
            raise ContextRejected(f"a list at {path or 'the top level'} has more than {MAX_LIST} items")
        for i, item in enumerate(value):
            _walk(item, f"{path}[{i}]", depth + 1, found)
    elif isinstance(value, str) and redact(value) != value:
        found.append(path or "(root)")


def check_context(context: dict[str, Any]) -> None:
    """Reject oversized, too-deep or credential-bearing contexts. Never echoes the secret itself."""
    if len(json.dumps(context, default=str)) > MAX_CONTEXT_CHARS:
        raise ContextRejected(f"context is larger than {MAX_CONTEXT_CHARS} characters")
    found: list[str] = []
    _walk(context, "", 0, found)
    if found:
        raise ContextRejected(
            "context appears to contain credentials or secrets at: " + ", ".join(sorted(set(found))[:5])
            + ". Send normalized market evidence only; credentials never leave the host."
        )


# --- output side ---------------------------------------------------------------------------

_DISCLAIMER = re.compile(r"\bnot (an? )?(investment|financial|trading) advice\b", re.IGNORECASE)

# HEAD's rules, unchanged (lead decision 8 Oct 2026 after the guard re-review): every standalone buy, sell and
# short is flagged, including descriptive uses ("a BUY idea", "short covering"). Those false positives fail closed
# and are recorded in tests/data/advice_corpus.json ("known false positive, redesign pending"); the redesign is
# docs/backlog/2026-10-08-aiad-guard-redesign.md. Do not loosen these rules without that reviewed change.
_HEAD_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("trade_instruction", re.compile(
        r"\b(buy|sell|short|go long|go short|place (an? )?order|enter (long|short|now|at)|"
        r"exit (now|at)|book (the )?profit|square off|add to (the )?position)\b", re.IGNORECASE)),
    ("advice", re.compile(
        r"\b(you should|you must|i recommend|we recommend|recommended (to|action)|consider "
        r"(buying|selling|entering|exiting)|my advice|it is advisable)\b", re.IGNORECASE)),
    ("prediction", re.compile(
        r"\b(will (reach|hit|touch|rise|fall|drop|go (up|down)|move|break|rally|crash)|is going to|"
        r"guaranteed|certain(ly)? to|sure to|expected to (reach|hit)|price target|target price|"
        r"likely to (reach|hit))\b", re.IGNORECASE)),
]

# Additional flags only (they can add hits, never remove one): verb-free instructions, staying or going
# short/long, and a bare enter/exit ending a sentence ("Side BUY, so enter."), but not the noun ("an exit.").
_EXTRA_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("trade_instruction", re.compile(
        r"\b((stay|remain|go|get) (short|long)|act now|exit (here|longs?|shorts?|all|the position)|"
        r"(take|act on|follow|execute|grab|go for) "
        r"(it|this|that|them|the ([a-z][a-z-]* )?(trade|idea|signal|setup|position)s?))\b",
        re.IGNORECASE)),
    ("trade_instruction", re.compile(
        r"(?<!\bthe )(?<!\ban )(?<!\bits )(?<!\bno )(?<!\bof )(?<!\bfor )"
        r"\b(enter|exit|get in|get out)\b(?=\s*[.!]?\s*(?:$|\n))", re.IGNORECASE | re.MULTILINE)),
    # Explicit profit-taking verbs, including partials and the common plural form. Avoid the nominal
    # compound "profit-taking" and passive descriptions such as "profits were booked".
    ("trade_instruction", re.compile(
        r"\b(?:take|taking|book|booking)\s+(?:(?:the|partial|some|all)\s+){0,2}profits?\b", re.IGNORECASE)),
    # Gerunds need both an explicit recommendation/action cue and a known instrument. This avoids reading
    # descriptive outcomes ("Shorting NIFTY is risky") as advice, and excludes ordinary uppercase words like
    # "MORE" from the instrument position.
    ("trade_instruction", re.compile(
        r"\b(?:i suggest|we suggest|suggest|recommend|please start|start|begin|best to|time to)\s+"
        r"(?:begin\s+|start\s+)?(?:buying|selling|shorting|writing|covering)\s+(?:the\s+)?"
        r"(?:(?i:NIFTY|BANKNIFTY|FINNIFTY|SENSEX|RELIANCE|SBIN|TCS|INFY|HDFCBANK|ICICIBANK)|"
        r"(?-i:\d[\d,]*(?:\.\d+)?\s*(?:CE|PE|CALLS?|PUTS?)))\b",
        re.IGNORECASE)),
    # A recommendation cue may also follow the instrument, but only across up to three intervening words.
    # This catches explicit formulations such as "Selling 24800 CE here makes sense" without interpreting
    # neutral reports such as "Writing 24500 CE was profitable" as advice.
    ("trade_instruction", re.compile(
        r"\b(?:buying|selling|shorting|writing|covering)\s+(?:the\s+)?"
        r"(?:(?i:NIFTY|BANKNIFTY|FINNIFTY|SENSEX|RELIANCE|SBIN|TCS|INFY|HDFCBANK|ICICIBANK)|"
        r"(?-i:\d[\d,]*(?:\.\d+)?\s*(?:CE|PE|CALLS?|PUTS?)))\b"
        r"(?:\s+\w+){0,3}\s+(?:now|here|above|below|makes sense|is the move|a good idea)\b",
        re.IGNORECASE)),
    # The original HEAD rule catches the spaced form; accept common joined and hyphenated spellings only when
    # followed by an explicit action target/time, so "square-off policy" stays descriptive.
    ("trade_instruction", re.compile(
        r"\b(?:square[\s-]?off)(?:\s+(?:(?:the|all|your|open)\s+)?"
        r"(?:positions?|longs?|shorts?|now|here|before expiry|"
        r"(?-i:[A-Z]{2,12})\s+(?:now|here|before expiry)|"
        r"\d[\d,]*(?:\.\d+)?\s*(?:CE|PE)\s+(?:now|here|before expiry)))\b", re.IGNORECASE)),
    ("trade_instruction", re.compile(
        r"\bexit\s+(?:(?:all|the|your|open)\s+)?positions?\b", re.IGNORECASE)),
    # A deliberately small Hinglish command vocabulary, tied to a concrete ticker/option so normal prose and
    # standalone Hindi fragments do not become broad matches. Common ticker names are case-insensitive;
    # arbitrary lowercase words are not accepted as operands.
    ("trade_instruction", re.compile(
        r"\b(?:(?:(?i:NIFTY|BANKNIFTY|FINNIFTY|SENSEX|RELIANCE|SBIN|TCS|INFY|HDFCBANK|ICICIBANK)|"
        r"(?-i:\d[\d,]*(?:\.\d+)?\s*(?:CE|PE)))\s+(?:ko\s+)?"
        r"(?:kharid(?:o|\s+lo)?|bech(?:o|\s+do)?|le\s+lo|short\s+karo|buy\s+karo|sell\s+karo|"
        r"square\s+off\s+karo)|\b(?:kharid(?:o|\s+lo)?|bech(?:o|\s+do)?|le\s+lo|short\s+karo|"
        r"buy\s+karo|sell\s+karo|square\s+off\s+karo)\s+"
        r"(?:(?i:NIFTY|BANKNIFTY|FINNIFTY|SENSEX|RELIANCE|SBIN|TCS|INFY|HDFCBANK|ICICIBANK)|"
        r"(?-i:\d[\d,]*(?:\.\d+)?\s*(?:CE|PE))))\b", re.IGNORECASE)),
]

_ZERO_WIDTH = re.compile("[\u200b-\u200d\u2060\ufeff\u00ad]")
_HYPHENS = re.compile("[\u2010\u2011\u2012\u2212]")
_SPACED_LETTERS = re.compile(r"\b(?:[A-Za-z][\s.\-]){2,}[A-Za-z]\b")
_CYRILLIC_CONFUSABLES = str.maketrans({
    "а": "a", "А": "A", "е": "e", "Е": "E", "о": "o", "О": "O", "р": "p", "Р": "P",
    "с": "c", "С": "C", "х": "x", "Х": "X", "у": "y", "У": "Y",
})


def _scan(text: str, rules: list[tuple[str, re.Pattern[str]]]) -> list[str]:
    cleaned = _DISCLAIMER.sub(" ", text)
    return [f"{name}: {m.group(0).lower()}" for name, pattern in rules for m in pattern.finditer(cleaned)]


def _variants(text: str) -> list[str]:
    """Normalised readings of one answer, checked in addition to the raw text: NFKC (full-width letters), curly
    apostrophes and Unicode hyphens folded, invisible characters removed ('Bu<ZWSP>y') or read as a break
    ('buy<WJ>now'), and spaced-out letters joined ('b u y', 'B.U.Y')."""
    base = _HYPHENS.sub("-", unicodedata.normalize("NFKC", text).replace("\u2019", "'").replace("\u2018", "'"))
    removed = _ZERO_WIDTH.sub("", base)
    out = [removed, _ZERO_WIDTH.sub(" ", base)]
    confusables_folded = removed.translate(_CYRILLIC_CONFUSABLES)
    if confusables_folded != removed:
        out.append(confusables_folded)
    joined = _SPACED_LETTERS.sub(lambda m: re.sub(r"[\s.\-]", "", m.group(0)), removed)
    if joined != removed:
        out.append(joined)
    return out


def head_hits(text: str) -> list[str]:
    """Exactly what HEAD's forbidden_content returned for this text."""
    return _scan(text, _HEAD_RULES)


def forbidden_content(text: str) -> list[str]:
    """Return rule names with the offending phrase, e.g. 'trade_instruction: place an order'.

    A superset of HEAD by construction: HEAD's rules on the raw text come first, unchanged; hits from the extra
    rules and from the normalised variants are only appended."""
    hits = head_hits(text)
    extra = _scan(text, _EXTRA_RULES)
    for variant in _variants(text):
        extra += _scan(variant, _HEAD_RULES + _EXTRA_RULES)
    for h in extra:
        if h not in hits:
            hits.append(h)
    return hits


_KIND = {"trade_instruction": "the instruction word", "advice": "the advice phrase", "prediction": "the prediction"}


def describe_violation(hit: str) -> tuple[str, str]:
    """('trade instruction', 'buy') from 'trade_instruction: buy'."""
    rule, _, phrase = hit.partition(": ")
    return rule.replace("_", " "), phrase.strip()


def repair_instruction(hits: list[str]) -> str:
    """A repair note that names exactly what was found, e.g. "your answer contained the instruction word 'buy';
    restate it as a description of what the data shows, with no instruction"."""
    if not hits:
        return ""
    seen: list[str] = []
    for h in hits:
        rule, _, phrase = h.partition(": ")
        part = f"{_KIND.get(rule, 'the phrase')} '{phrase.strip()}'"
        if part not in seen:
            seen.append(part)
    return ("Your answer contained " + ", ".join(seen[:4]) + "; restate it as a description of what the data "
            "shows, with no instruction, advice or prediction. The checker rejects the words buy, sell and short "
            "anywhere, even as a label; write 'a long-side idea' or 'a bearish idea', 'buyers' or 'sellers' instead.")


def withheld_reason(hits: list[str]) -> str:
    """Plain-language reason shown when the guard withholds an answer."""
    first = hits[0] if hits else "trade_instruction: "
    rule, phrase = describe_violation(first)
    what = {"trade instruction": "a trade instruction", "advice": "personal advice",
            "prediction": "a price prediction"}.get(rule, "a trade instruction")
    shown = f' ("{phrase}")' if phrase else ""
    return (f"Answer withheld: the model's answer contained {what}{shown}. MarketMind never gives trade advice. "
            "Try asking what the data shows, e.g. \"What does the evidence show about this idea's entry, stop and "
            "status?\" or \"Which risk blocks applied, and what do they mean?\"")
