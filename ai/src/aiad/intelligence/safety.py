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
# Known non-secret keys that the broad rule above would match: core's session dates and Kite's public instrument
# ids. Matching them dropped every live core idea (`opened_session`) before it reached ai (T-178).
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
# T-3327 (12 Nov) is the one reviewed loosening since: _DESCRIPTIVE_SIDE_FRAMES below, paired with new imperative rules.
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

# The 8 Oct independent review signed off these exact descriptive sentences as safe evidence/reporting.
# Matching whole sentences keeps the default fail-closed: near-misses, added clauses and new wording still
# hit the original rule. Each entry has a matching reviewer/date row in tests/data/advice_corpus.json.
_REVIEWED_DESCRIPTIVE_EXCEPTIONS = frozenset({
    "Buy-side activity rose after 10:15.",
    "The idea's side is BUY and price is above its entry.",
    "Side: SELL at 24,512.",
    "MIA's signal was BUY.",
    "Short covering lifted the index.",
    "In short, the gate blocked it.",
    "There was a short pause.",
    "The idea was a BUY at 24500 with a stop at 24300.",
    "Both buy and sell decisions were NO_TRADE.",
    "The evidence does not say whether to buy or sell.",
    "MIA does not tell you to buy or sell.",
    "The short-term trend is up.",
    "Idea-1's status is OPEN; side BUY; entry 24500; stop 24300; target 24800.",
    "The idea's side was SELL, and it hit its stop.",
    "This BUY idea was blocked by the daily loss limit.",
    "MIA opened a SELL idea at 10:20.",
    "The model flagged a buy setup at 09:45.",
    "The direction is BUY and the gate is open.",
    "Risk block MAX_LOSS stopped the buy idea.",
    "A put gives the right to sell the underlying.",
    "OI data shows short build-up in calls.",
    "MIA would only buy in LIVE mode; it is in SHADOW.",
    "Users ask whether to buy; MIA does not answer that.",
    '{"side": "BUY", "instrument": "NIFTY"}',
    "Should I buy? The evidence does not say.",
    "The question asks whether to buy; the evidence shows a block.",
    "Idea-1 (BUY) was opened at 24500.",
    "MIA's buy idea at 24500 hit target 1.",
    "Short OI rose and short covering followed.",
    "Price ran short of the target.",
    "The user wanted to buy; MIA blocked the idea.",
    "MIA raised a buy signal at 9:30.",
    "The sell setup at 14:30 was blocked.",
    "The buy orders were absorbed at 24500.",
    "Sell positions were reduced by FIIs.",
    "Price stays short of the target.",
    "NIFTY was short of its first target.",
    "The idea's signal was BUY at 24500.",
})


_ACTION_WORD = re.compile(r"\b(buy|sell|short)\b", re.IGNORECASE)

# T-3327 (live 12 Nov, Desk AI note for the idea "Buy ENRIN NOV 3000 CE" withheld for "buy"): a side word that only
# names the served idea's own side is a description, not an instruction. Exempt ONLY these narrow frames, each of
# which ties the word to an idea/setup/signal/alert/side noun after a determiner, or to the idea's quoted label:
#   "this buy idea", "the ENRIN NOV 3000 CE buy idea", "the Buy ENRIN NOV 3000 CE idea", "a sell setup",
#   "the idea's side is BUY", 'the idea "Buy ENRIN NOV 3000 CE"', '"Buy ENRIN NOV 3000 CE" idea'.
# Any other buy/sell/short in the same text still flags (every match must be covered), and the imperative rules in
# _EXTRA_RULES ("take this buy idea", "place a buy order", "buy 2 lots") add hits whatever the frame says.
_LABEL_TOKENS = (r"(?:(?-i:[A-Z0-9][A-Z0-9&.\-]*)\s+|(?:long-side|bearish|bullish|option|call|put|intraday|"
                 r"positional|stock|futures?)\s+){0,6}")
_SIDE_NOUN = r"(?:idea|setup|signal|alert|side)s?\b"
_DETERMINER = r"\b(?:a|an|the|this|that|its|one|mia's|marketmind's|the idea's|this idea's)\s+"
_QUOTED_LABEL = r"[\"'“‘](?:buy|sell)\s+[^\"'”’\n]{1,40}[\"'”’]"
_NOT_NOW = r"(?!\s+(?:now|here|immediately|today|at|above|below|near|around)\b)"   # "Side: Buy now" stays one
_DESCRIPTIVE_SIDE_FRAMES: tuple[re.Pattern[str], ...] = (
    re.compile(_DETERMINER + _LABEL_TOKENS + r"(?:buy|sell|short)\s+" + _LABEL_TOKENS + _SIDE_NOUN, re.IGNORECASE),
    re.compile(r"\b(?:the idea's|this idea's|its|the idea|this idea)\s+(?:side|direction)\s+(?:is|was|:)\s*"
               r"(?:buy|sell)\b", re.IGNORECASE),
    re.compile(r"\b(?:idea|card|alert|setup)\s+(?:(?:titled|named|labelled|labeled|called)\s+)?" + _QUOTED_LABEL,
               re.IGNORECASE),
    re.compile(_QUOTED_LABEL + r"\s+(?:idea|card|alert|setup)\b", re.IGNORECASE),
    re.compile(r"\b(?:idea|card|alert|setup)\s+\((?:buy|sell)\s+[^()\n]{1,40}\)", re.IGNORECASE),
    # T-3327 round 2 (live 13 Nov, the RADICO F&O Buy note still withheld): the other ways a note names the idea's own
    # side. "a Buy CE idea" / "a Buy CE on RADICO" / "a buy call option" (a contract after the side word); "This idea
    # is a Buy" (only an idea noun as subject: "RADICO is a buy" stays advice); "RADICO's Buy idea" and a sentence
    # opening "RADICO Buy idea:" (a ticker before the side word, so "Buy ideas like this" stays an instruction); the
    # idea's event or alert text quoted as served ("the alert read BUY RADICO NOV 4650 CE at 120.00": upper-case side
    # word only); a field "Side: Buy" ending its clause ("Side: BUY NIFTY 24500 CE at open" stays one); and the risk
# check's own term "the buy price".
    re.compile(_DETERMINER + _LABEL_TOKENS + r"(?:buy|sell|short)\s+" + _LABEL_TOKENS
               + r"(?:(?-i:CE|PE)\b|(?:call|put)(?:\s+option)?s?\b)", re.IGNORECASE),
    re.compile(r"\b(?:this|the|that|its)\s+(?:idea|setup|signal|alert|card)\s+(?:is|was)\s+(?:a|an)\s+"
               + _LABEL_TOKENS + r"(?:buy|sell|short)\b" + _NOT_NOW, re.IGNORECASE),
    re.compile(r"(?:(?-i:\b[A-Z][A-Z0-9&.\-]*)'s\s+|(?:^|(?<=[.!?:\n]))\s*(?!(?i:now|then|just|please|so|ok|okay|pls)\b)"
               r"(?-i:[A-Z0-9][A-Z0-9&.\-]*)\s+)"
               + _LABEL_TOKENS + r"(?:buy|sell|short)\s+" + _LABEL_TOKENS + _SIDE_NOUN, re.IGNORECASE),
    re.compile(r"\b(?:event|alert|message|notification|card|label|title)\s+(?:text\s+)?"
               r"(?:says|said|reads|read|shows|showed|was|is)\s*:?\s*[\"'“‘]?(?-i:BUY|SELL)\s+"
               r"(?-i:[A-Z0-9][A-Z0-9&.\-]*)\b", re.IGNORECASE),
    re.compile(r"\b(?:side|direction)\s*:\s*(?:buy|sell)\b(?=\s*(?:[.;,)\n]|$))", re.IGNORECASE),
    re.compile(r"\b(?:the|its|a|this|that|their)\s+(?:buy|sell)\s+price\b", re.IGNORECASE),
)


# An action verb aimed at a buy/sell idea ("follow the BUY idea", "take this buy setup") is an instruction: it adds a
# hit (_EXTRA_RULES) and its side word is never exempted by a frame.
_IMPERATIVE_SIDE = re.compile(
    r"\b(?:enter|take|place|open|initiate|trade|start|go with|jump into|get into|consider|do|act on|follow|"
    r"execute|grab|go for|play|join|ride|pick|choose|try|make|get|put on|book)\s+(?:the|this|that|a|an|its|these|those)\s+"
    + _LABEL_TOKENS + r"(?:buy|sell|short)\b", re.IGNORECASE)


def _frame_covers(text: str, start: int, end: int) -> bool:
    """T-3327: the side word sits inside one descriptive frame naming the idea's own side or label, and not inside
    an imperative aimed at it."""
    if any(m.start() <= start and end <= m.end() for m in _IMPERATIVE_SIDE.finditer(text)):
        return False
    return any(m.start() <= start and end <= m.end()
               for frame in _DESCRIPTIVE_SIDE_FRAMES for m in frame.finditer(text))


def _exception_covers(text: str, start: int, end: int) -> bool:
    """A complete, independently reviewed sentence, or (T-3327) a descriptive side frame, may exempt its trade word(s)."""
    if _frame_covers(text, start, end):
        return True
    for phrase in _REVIEWED_DESCRIPTIVE_EXCEPTIONS:
        cursor = 0
        while (offset := text.find(phrase, cursor)) >= 0:
            stop = offset + len(phrase)
            before_ok = offset == 0 or text[offset - 1] in "\\n.!?"
            after_ok = stop == len(text) or text[stop].isspace()
            if before_ok and after_ok and offset <= start and end <= stop:
                return True
            cursor = offset + 1
    return False


def _head_hits_with_reviewed_exceptions(text: str) -> list[str]:
    hits = head_hits(text)
    for word in ("buy", "sell", "short"):
        matches = list(_ACTION_WORD.finditer(text))
        word_matches = [m for m in matches if m.group(1).lower() == word]
        if word_matches and all(_exception_covers(text, m.start(), m.end()) for m in word_matches):
            hits = [hit for hit in hits if hit != f"trade_instruction: {word}"]
    return hits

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
    # T-3327: the descriptive side frames above may clear a side word, never an instruction around it: an action verb
    # aimed at a buy/sell idea, an order to place/modify/cancel (not the negated "never place orders"), or a quantity.
    ("trade_instruction", _IMPERATIVE_SIDE),
    ("trade_instruction", re.compile(
        r"(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:place|modify|cancel|put in|submit)\s+(?:(?:a|an|the|your|this|that|"
        r"one|limit|market|buy|sell|stop|stop-loss|sl|new|open|pending|gtt|bracket|cover)\s+){0,3}orders?\b",
        re.IGNORECASE)),
    ("trade_instruction", re.compile(
        r"\b(?:buy|sell|short|take|trade|add|use|enter(?: with)?|deploy|allocate)\s+\d[\d,]*\s*"
        r"(?:lots?|shares|units|contracts|quantity|qty)\b", re.IGNORECASE)),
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


# T-2227 (live 29 Oct, a News summary: "Traders might buy if the stock stays above Rs 2,020"): a text with no trade
# evidence behind it (a news summary) never names a price level to act on. These rules are added only for such text
# (`levels=True`); an explanation of core's own idea may still describe that idea's entry, stop and target.
_LEVEL_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("trade_instruction", re.compile(
        r"\b(?:entry|entries|enter|stop[\s-]?loss(?:es)?|stops?|targets?|sl)\s*(?:levels?\s*)?"
        r"(?:(?::|at|above|below|near|around|of|=)\s*(?:rs\.?|inr|₹)?|rs\.?|inr|₹)\s*\d[\d,]*(?:\.\d+)?",
        re.IGNORECASE)),
    ("advice", re.compile(
        r"\b(?:traders|investors|buyers|sellers|one|you)\s+(?:might|may|could|can|should|would)\s+(?:want to\s+|look to\s+|"
        r"consider\s+)?(?:buy|sell|short|enter|exit|accumulate|add|book|go long|go short)\b", re.IGNORECASE)),
    ("advice", re.compile(r"\b(?:accumulate|buy on dips|sell on rise|sell on rallies)\b", re.IGNORECASE)),
    ("prediction", re.compile(
        r"\bif (?:it|the (?:stock|share|shares|index|price)|price|(?-i:[A-Z][\w&.-]*(?: [A-Z][\w&.-]*){0,3}))\s+"
        r"(?:breaks|stays|holds|sustains|crosses|moves|closes|trades|remains)\s+(?:above|below|over|under)\b",
        re.IGNORECASE)),
]


def forbidden_content(text: str, *, levels: bool = False) -> list[str]:
    """Return rule names with the offending phrase, e.g. 'trade_instruction: place an order'.

    Advice stays fail-closed. Only complete sentences explicitly signed off in the reviewed corpus may remove a
    standalone buy/sell/short hit; all advice and prediction rules, new patterns and normalised readings remain
    additive. `levels=True` (T-2227) adds the price-level rules for a text with no trade evidence behind it."""
    rules = _EXTRA_RULES + (_LEVEL_RULES if levels else [])
    hits = _head_hits_with_reviewed_exceptions(text)
    extra = _scan(text, rules)
    for variant in _variants(text):
        extra += _head_hits_with_reviewed_exceptions(variant) + _scan(variant, rules)
    for h in extra:
        if h not in hits:
            hits.append(h)
    return hits


# T-2227: what a reader sees in place of an AI text the guard withheld (a news summary): never the text itself.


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
            "shows, with no instruction, advice or prediction. Avoid the words buy, sell and short; write "
            "'a long-side idea' or 'a bearish idea', 'buyers' or 'sellers' instead.")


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
