"""Numeric grounding: every number a model states must come from the evidence it was given.

The model may only restate figures present in the context (or the deterministic `derived` facts the
plugin computed from it). A figure that appears nowhere in the evidence fails validation. This
catches the most damaging failure for market text: a fluent, confident, invented price or level.
It does not catch wrong reasoning about correct numbers; that is measured separately.
"""
from __future__ import annotations

import re
from typing import Any

# Numbers that are structural rather than market facts (list sizes, indicator periods, clock parts).
TRIVIAL_INTEGERS = frozenset(set(range(11)) | {14, 20, 44, 200})

_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?\b")
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_TOKEN_WITH_DIGITS = re.compile(r"\b(?:[A-Z_]{2,}\d+[A-Z_\d]*|[tT]\d+)\b")  # e.g. EMA20, NIFTY25OCT, t1
# T-508 (9 Oct 2026, live): a date written in words ("9 Oct 2026", "Oct 9, 2026", "13th Oct", "October 2026") is a
# calendar reference, not a market figure; only numbers glued to a month name are removed, a bare "2026" still counts.
_MONTH = (r"(?:Jan(?:uary)?|JAN(?:UARY)?|Feb(?:ruary)?|FEB(?:RUARY)?|Mar(?:ch)?|MAR(?:CH)?|"
          r"Apr(?:il)?|APR(?:IL)?|May|MAY|June?|JUNE?|July?|JULY?|Aug(?:ust)?|AUG(?:UST)?|"
          r"Sep(?:t(?:ember)?)?|SEP(?:T(?:EMBER)?)?|Oct(?:ober)?|OCT(?:OBER)?|"
          r"Nov(?:ember)?|NOV(?:EMBER)?|Dec(?:ember)?|DEC(?:EMBER)?)")
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_WORD_DATE = re.compile(
    rf"\b{_DAY}[ -]{_MONTH}\b(?:[-, ]+20[23]\d\b)?"
    rf"|\b{_MONTH}\s+{_DAY}\b(?:,?\s+20[23]\d\b)?"
    rf"|\b{_MONTH}\s+20[23]\d\b")
_NUMERIC_DATE = re.compile(r"\b(?:0?[1-9]|[12]\d|3[01])([./-])(?:0?[1-9]|1[0-2])\1(?:20[23]\d)\b")
_CURRENCY = re.compile(r"(?i)\b(?:Rs\.?|INR)(?=\s*\d)|₹(?=\s*\d)")
_PRICE_CONTEXT = re.compile(r"(?i)(?:\b(?:stop|target|entry|premium|at|level)\b|\b(?:Rs\.?|INR)\s*$|₹)")
_PERCENT_AFTER = re.compile("[   ]?%")
_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


class Figure:
    __slots__ = ("decimals", "percent", "price_context", "raw", "start", "value")

    def __init__(self, raw: str, value: float, decimals: int, percent: bool, price_context: bool,
                 start: int = 0) -> None:
        self.raw, self.value, self.decimals, self.percent, self.price_context = raw, value, decimals, percent, price_context
        self.start = start   # T-3540: where it stands in the cleaned text (_scan), to read the words before it


def figures_in(text: str) -> list[Figure]:
    """Numbers stated in free text, after removing dates, clock times, ids and word-attached digits."""
    return _scan(text)[1]


def _scan(text: str) -> tuple[str, list[Figure]]:
    """(the cleaned text, its figures): each figure's ``start`` is its position in that cleaned text."""
    cleaned = _UUID.sub(" ", text)
    cleaned = _ISO.sub(" ", cleaned)
    cleaned = _WORD_DATE.sub(" ", cleaned)
    cleaned = _NUMERIC_DATE.sub(" ", cleaned)
    cleaned = _CLOCK.sub(" ", cleaned)
    cleaned = _CURRENCY.sub(lambda m: m.group(0) + " ", cleaned)
    cleaned = _TOKEN_WITH_DIGITS.sub(" ", cleaned)
    out: list[Figure] = []
    for m in _NUMBER.finditer(cleaned):
        raw = m.group(0)
        plain = raw.replace(",", "")
        decimals = len(plain.split(".")[1]) if "." in plain else 0
        # "36.0%" and the house style "36.0 %" (one space, also a no-break or narrow no-break space) are both a percent
        percent = _PERCENT_AFTER.match(cleaned, m.end()) is not None
        try:
            prefix = cleaned[max(0, m.start() - 24):m.start()]
            attached_unit = m.end() < len(cleaned) and cleaned[m.end()].isalpha()
            price_context = attached_unit or bool(_PRICE_CONTEXT.search(prefix))
            scale = 1000 if cleaned[m.end():m.end() + 1].lower() == "k" else 1
            out.append(Figure(raw, float(plain) * scale, decimals, percent, price_context, m.start()))
        except ValueError:
            continue
    return cleaned, out


def context_numbers(value: Any) -> list[float]:
    """Every numeric value in the evidence: real numbers plus numbers written inside its strings."""
    found: list[float] = []

    def walk(v: Any) -> None:
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            found.append(float(v))
        elif isinstance(v, dict):
            for item in v.values():
                walk(item)
        elif isinstance(v, (list, tuple)):
            for item in v:
                walk(item)
        elif isinstance(v, str):
            found.extend(f.value for f in figures_in(v))

    walk(value)
    return found


def _matches(fig: Figure, candidates: list[float], strict: bool = False) -> bool:
    tol = 1e-9 if strict else 0.5 * 10 ** (-fig.decimals) + 1e-9  # ordinary figures may be rounded
    for c in candidates:
        if abs(abs(fig.value) - abs(c)) <= tol:
            return True
        if fig.percent and abs(abs(fig.value) - abs(c) * 100) <= tol:  # evidence 0.04 shown as 4%
            return True
    return False


def supported_figures(text: str, evidence: Any) -> list[str]:
    """T-2458: the figures stated in ``text`` (trivial small integers left out) that ``evidence`` holds: what a
    sentence's citation of that evidence rests on."""
    candidates = context_numbers(evidence)
    return [fig.raw for fig in figures_in(text)
            if not (fig.decimals == 0 and not fig.percent and abs(fig.value) in TRIVIAL_INTEGERS)
            and _matches(fig, candidates)]


def ungrounded(texts: list[str], evidence: Any) -> list[str]:
    """Figures stated in `texts` that no evidence value supports. Empty list means fully grounded.

    T-3540 (review 14 Nov 2026): a figure is supported only by an evidence value it can be bound to, not by any equal
    number anywhere in the evidence. Each evidence value carries what it is about: its instrument (the nearest
    ``symbol`` / ``instrument`` / ``underlying`` / ``subject`` ... field around it, or the name written just before it
    in an evidence string), its metric (high, low, open, close, price, volume, OI, stop, target, entry: the words of
    its key), its time (previous session or today: the words of its path) and its unit (a ``_pct`` key is a percent).
    The figure reads the same from the words before it in the text. A value whose instrument, metric, time or unit
    contradicts the figure's does not support it: "BANKNIFTY spot 24,000" is not grounded by NIFTY's previous high
    24,000. Nothing known on one side means no contradiction (an unnamed value still supports a figure)."""
    leaves = _leaves(evidence)
    names = _names(leaves)
    bad: list[str] = []
    for text in texts:
        cleaned, figs = _scan(text)
        mentions = _mentions(cleaned, names)
        for fig in figs:
            is_int = fig.decimals == 0 and not fig.percent
            if is_int and abs(fig.value) in TRIVIAL_INTEGERS and not fig.price_context:
                continue
            strict_small_price = is_int and abs(fig.value) in TRIVIAL_INTEGERS and fig.price_context
            claim = _claim(fig, cleaned, mentions)
            if not any(_matches(fig, [leaf.value], strict=strict_small_price) and _fits(claim, leaf, fig)
                       for leaf in leaves):
                bad.append(fig.raw)
    seen: dict[str, None] = {}
    for b in bad:
        seen.setdefault(b, None)
    return list(seen)


# ---- T-3540: what a number is about (instrument, metric, time, unit) ----------------------------------------------

# Fields that name the instrument the values around them belong to. A dict key starting with "market" holds
# market-wide facts (Ask's market_trend), so the subject's name does not reach inside it.
_INSTRUMENT_FIELDS = ("symbol", "symbols", "instrument", "tradingsymbol", "underlying", "ticker", "subject")
# The index names an answer writes in words, each to one canonical name (spellings of names, not a market rule).
_INDEX_NAMES = {"NIFTY": ("NIFTY", "NIFTY 50"), "BANKNIFTY": ("BANKNIFTY", "BANK NIFTY", "NIFTY BANK"),
                "FINNIFTY": ("FINNIFTY", "FIN NIFTY", "NIFTY FIN SERVICE", "NIFTY FINANCIAL SERVICES"),
                "MIDCPNIFTY": ("MIDCPNIFTY", "MIDCAP NIFTY", "NIFTY MID SELECT", "NIFTY MIDCAP SELECT"),
                "SENSEX": ("SENSEX",), "BANKEX": ("BANKEX",)}
_ALIAS = {name: canon for canon, names in _INDEX_NAMES.items() for name in names}
_INDEX_RE = re.compile(r"(?<![\w&])(?:" + "|".join(re.escape(n).replace(r"\ ", r"\s+")
                                                   for n in sorted(_ALIAS, key=len, reverse=True)) + r")(?![\w&])",
                       re.IGNORECASE)
_SYMBOLISH = re.compile(r"^[A-Z][A-Z0-9&_.-]{1,29}$")
_METRIC_WORDS = (("oi", re.compile(r"(?i)\b(?:open\s+interest|oi)\b")),
                 ("high", re.compile(r"(?i)\bhighs?\b|\bpdh\b")), ("low", re.compile(r"(?i)\blows?\b|\bpdl\b")),
                 ("open", re.compile(r"(?i)\bopen(?:ed|ing)?\b")), ("close", re.compile(r"(?i)\bclos(?:e|ed|ing)\b")),
                 ("price", re.compile(r"(?i)\b(?:spot|ltp|price|quoted|trad(?:es|ed|ing)\s+at)\b")),
                 ("volume", re.compile(r"(?i)\bvolumes?\b")), ("stop", re.compile(r"(?i)\bstop(?:-?loss)?\b")),
                 ("target", re.compile(r"(?i)\btargets?\b")), ("entry", re.compile(r"(?i)\bentry\b")))
_KEY_METRIC = {"high": "high", "pdh": "high", "low": "low", "pdl": "low", "open": "open", "close": "close",
               "ltp": "price", "last": "price", "spot": "price", "price": "price", "volume": "volume", "oi": "oi",
               "stop": "stop", "target": "target", "entry": "entry"}
_LEVEL_METRICS = frozenset({"high", "low", "open", "close", "price", "stop", "target", "entry"})
# off-market the last price is the close; a position "opened at" its entry
_SAME_METRIC = {"price": {"price", "close"}, "close": {"close", "price"}, "open": {"open", "entry"}}
_PREV_KEY = frozenset({"prev", "previous", "prior", "yesterday", "pdh", "pdl"})
_TODAY_KEY = frozenset({"today", "day", "intraday"})
_PREV_WORDS = re.compile(r"(?i)\b(?:previous|prior|yesterday(?:'s)?|last\s+session(?:'s)?|pdh|pdl)\b")
_TODAY_WORDS = re.compile(r"(?i)\b(?:today(?:'s)?|this\s+session(?:'s)?|intraday)\b")
_PCT_KEY = frozenset({"pct", "percent", "percentage", "ratio"})
_WINDOW = 40   # characters before a figure whose words say what it is (about the 4-6 words before it)


class _Leaf:
    __slots__ = ("instruments", "metrics", "pct", "time", "value")

    def __init__(self, value: float, instruments: frozenset, path: tuple[str, ...]) -> None:
        last = _key_words(path[-1]) if path else set()
        every = set().union(*(_key_words(k) for k in path)) if path else set()
        self.value, self.instruments = value, instruments
        self.pct = bool(last & _PCT_KEY)
        self.metrics = frozenset() if self.pct else frozenset(_KEY_METRIC[w] for w in last if w in _KEY_METRIC)
        self.time = "prev" if every & _PREV_KEY else "today" if every & _TODAY_KEY else None


def _key_words(key: str) -> set[str]:
    return set(re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", str(key)).lower())) - {""}


def _instrument(value: Any) -> str | None:
    """The canonical instrument a field names: an index name in words, or a symbol-like code (a subject may add a
    description after ' (')."""
    text = " ".join(str(value or "").split())
    head = text.split(" (", 1)[0].strip()
    alias = _ALIAS.get(head.upper())
    if alias:
        return alias
    return head if _SYMBOLISH.match(head) else None


def _mentions(cleaned: str, names: frozenset) -> list[tuple[int, str]]:
    """(position, canonical name) of each instrument the cleaned text names: index names in any case, other symbols
    of the evidence only as written in capitals (a symbol like IDEA is also an English word)."""
    found = [(m.start(), _ALIAS[" ".join(m.group(0).upper().split())]) for m in _INDEX_RE.finditer(cleaned)]
    taken = [(m.start(), m.end()) for m in _INDEX_RE.finditer(cleaned)]
    for name in names - set(_INDEX_NAMES):
        for m in re.finditer(rf"(?<![\w&]){re.escape(name)}(?![\w&])", cleaned):
            if not any(a <= m.start() < b for a, b in taken):
                found.append((m.start(), name))
    return sorted(found)


def _named_at(mentions: list[tuple[int, str]], at: int) -> str | None:
    """The instrument a figure at ``at`` is about: the nearest name before it, else the first after it."""
    before = [name for pos, name in mentions if pos < at]
    if before:
        return before[-1]
    return mentions[0][1] if mentions else None


def _leaves(evidence: Any) -> list[_Leaf]:
    out: list[_Leaf] = []

    def walk(v: Any, instruments: frozenset, path: tuple[str, ...]) -> None:
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            out.append(_Leaf(float(v), instruments, path))
        elif isinstance(v, dict):
            own: set[str] = set()
            for field in _INSTRUMENT_FIELDS:
                raw = v.get(field)
                for item in raw if isinstance(raw, (list, tuple)) else [raw]:
                    name = _instrument(item) if isinstance(item, str) else None
                    if name:
                        own.add(name)
            here = frozenset(own) or instruments
            for key, item in v.items():
                key = str(key)
                inner = here
                if key.upper() in _ALIAS:
                    inner = frozenset({_ALIAS[key.upper()]})
                elif key.lower().startswith("market") and not own:
                    inner = frozenset()
                walk(item, inner, (*path, key))
        elif isinstance(v, (list, tuple)):
            for item in v:
                walk(item, instruments, path)
        elif isinstance(v, str):
            # a figure inside an evidence string (a headline, a note) is about the index named just before it there,
            # else about what the fields around the string name
            cleaned, figs = _scan(v)
            mentions = _mentions(cleaned, frozenset()) if figs else []
            for fig in figs:
                named = _named_at([m for m in mentions if m[0] < fig.start], fig.start)
                out.append(_Leaf(fig.value, frozenset({named}) if named else instruments, path))

    walk(evidence, frozenset(), ())
    return out


def _names(leaves: list[_Leaf]) -> frozenset:
    return frozenset(name for leaf in leaves for name in leaf.instruments)


class _Claim:
    __slots__ = ("instrument", "metrics", "time")

    def __init__(self, instrument: str | None, metrics: set[str], time: str | None) -> None:
        self.instrument, self.metrics, self.time = instrument, metrics, time


def _claim(fig: Figure, cleaned: str, mentions: list[tuple[int, str]]) -> _Claim:
    """What the text says the figure is: the instrument named nearest before it, the metric and time words just
    before it."""
    window = cleaned[max(0, fig.start - _WINDOW):fig.start]
    window = re.split(r"[.;:!?]|\band\b|\bwhile\b|\bbut\b|,\s", window)[-1]   # only this figure's own clause
    metrics: set[str] = set()
    rest = window
    for name, pattern in _METRIC_WORDS:
        if pattern.search(rest):
            metrics.add(name)
            rest = pattern.sub(" ", rest)   # "open interest" is OI, not open
    time = "prev" if _PREV_WORDS.search(window) else "today" if _TODAY_WORDS.search(window) else None
    return _Claim(_named_at(mentions, fig.start), metrics, time)


def _same_instrument(said: str, held: str) -> bool:
    """One instrument, or a contract and its underlying (NIFTY and NIFTY25NOV24000CE)."""
    if said == held:
        return True
    short, long_ = sorted((said, held), key=len)
    return long_.startswith(short) and long_[len(short)].isdigit()


def _fits(claim: _Claim, leaf: _Leaf, fig: Figure) -> bool:
    """False only when something known about the evidence value contradicts what the text says the figure is."""
    if claim.instrument and leaf.instruments and not any(_same_instrument(claim.instrument, held)
                                                         for held in leaf.instruments):
        return False
    if claim.metrics and leaf.metrics:
        wanted = set().union(*(_SAME_METRIC.get(m, {m}) for m in claim.metrics))
        if not wanted & leaf.metrics:
            return False
    if claim.time and leaf.time and claim.time != leaf.time:
        return False
    if fig.percent and leaf.metrics and leaf.metrics <= _LEVEL_METRICS:
        return False   # 2.4% is not a price level of 2.4
    return not (not fig.percent and leaf.pct and claim.metrics & _LEVEL_METRICS)
