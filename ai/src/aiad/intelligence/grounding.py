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
_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


class Figure:
    __slots__ = ("decimals", "percent", "price_context", "raw", "value")

    def __init__(self, raw: str, value: float, decimals: int, percent: bool, price_context: bool) -> None:
        self.raw, self.value, self.decimals, self.percent, self.price_context = raw, value, decimals, percent, price_context


def figures_in(text: str) -> list[Figure]:
    """Numbers stated in free text, after removing dates, clock times, ids and word-attached digits."""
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
        percent = cleaned[m.end(): m.end() + 1] == "%"
        try:
            prefix = cleaned[max(0, m.start() - 24):m.start()]
            attached_unit = m.end() < len(cleaned) and cleaned[m.end()].isalpha()
            price_context = attached_unit or bool(_PRICE_CONTEXT.search(prefix))
            scale = 1000 if cleaned[m.end():m.end() + 1].lower() == "k" else 1
            out.append(Figure(raw, float(plain) * scale, decimals, percent, price_context))
        except ValueError:
            continue
    return out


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
    """Figures stated in `texts` that no evidence value supports. Empty list means fully grounded."""
    candidates = context_numbers(evidence)
    bad: list[str] = []
    for text in texts:
        for fig in figures_in(text):
            is_int = fig.decimals == 0 and not fig.percent
            if is_int and abs(fig.value) in TRIVIAL_INTEGERS and not fig.price_context:
                continue
            strict_small_price = is_int and abs(fig.value) in TRIVIAL_INTEGERS and fig.price_context
            if not _matches(fig, candidates, strict=strict_small_price):
                bad.append(fig.raw)
    seen: dict[str, None] = {}
    for b in bad:
        seen.setdefault(b, None)
    return list(seen)
