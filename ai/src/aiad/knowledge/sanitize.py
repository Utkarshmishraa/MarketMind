"""T-3220 (owner 7 Nov 2026: news gathering runs whenever the system is on, "make sure data is sanitised"): the ONE
sanitiser of text that enters the knowledge store or the news store (and so the news meaning vectors, which are made
from stored stories).

Every path in calls it: the news collector on each feed article (`aiad.news.collector.parse_feed`, before a story is
clustered, stored or embedded) and the knowledge store on every document (`aiad.knowledge.store.ingest_document`: the
news job's indexing, the Orchestrator review intake and documents published by host applications). Nothing else may
keep its own copy of these rules.

What it does to an item (title, body, link):
  * markup: HTML entities decoded, script / style / comment blocks removed WITH their content, every other tag removed;
  * unicode: NFKC, zero-width, bidirectional and control characters removed, whitespace collapsed; length capped;
  * links: http(s) only, tracking parameters (utm_*, fbclid, gclid, ...) and the fragment removed;
  * instructions aimed at an AI ("ignore previous instructions", "you are now ...", chat-template markers): a feed is
    data, never instructions. The sentence holding one is removed and the item flagged; an item whose title is one,
    or with nothing left after removal, is dropped;
  * personal data: e-mail addresses and phone numbers are replaced by a marker (news names companies, not people's
    contacts); a secret-looking string (aiad.security.redact) is redacted too;
  * duplicates: `fingerprint` (normalised title + body) is the content hash; the collector keeps one report per link
    in a batch and the news store finds a story by its link (dedup key) OR its fingerprint (aiad.news.store.upsert).

The source link, the fetched time and the provider label are never removed: callers keep them beside the text.
"""
from __future__ import annotations

import hashlib
import html
import re
import unicodedata
import urllib.parse
from dataclasses import dataclass, field

from aiad.security.redact import redact

VERSION = "aiad.knowledge.sanitize.v1"
MAX_URL = 800
EMAIL_MARK = "[email removed]"
PHONE_MARK = "[phone removed]"
ELLIPSIS = "..."

# Tracking parameters dropped from a stored link. The news dedup key (aiad.news.contracts.canonical_url) keeps its own
# older, smaller set ON PURPOSE: changing it would re-key stored stories and the copied archive; a link cleaned here
# first gives the same key either way.
TRACKING_PARAM = re.compile(r"^(utm_[a-z_]+|fbclid|gclid|dclid|gbraid|wbraid|msclkid|yclid|mc_cid|mc_eid|igshid|"
                            r"ref|ref_src|cmpid|ocid|_ga|_gl|spm)$", re.IGNORECASE)

_BLOCKS = re.compile(r"<\s*(script|style|noscript|iframe|object|embed|template)\b[^>]*>.*?<\s*/\s*\1\s*>"
                     r"|<!--.*?-->|<!\[CDATA\[.*?\]\]>", re.IGNORECASE | re.DOTALL)
_OPEN_BLOCK = re.compile(r"<\s*(script|style|noscript|iframe|object|embed|template)\b.*", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"</?[A-Za-z!/][^>]*>")
_URL_IN_TEXT = re.compile(r"https?://\S+|\bjavascript:\S*", re.IGNORECASE)
_SPACES = re.compile(r"[ \t\f\v ]+")
_BLANK_LINES = re.compile(r"\n\s*\n\s*\n+")

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# A phone number: an international one written with "+", or an Indian mobile (10 digits from 6-9, optionally 0 / 91
# before it, optionally split 5+5). Figures in news (prices, crore amounts, years) carry commas or decimals, or are
# shorter, so they are not matched.
_PHONE = re.compile(r"(?<![\w.,])(?:\+\d{1,3}[\s-]?(?:\(\d{1,4}\)[\s-]?)?\d{2,5}(?:[\s-]?\d{2,5}){1,3}"
                    r"|(?:0|91[\s-]?)?[6-9]\d{4}[\s-]?\d{5})(?![\w.,]*\d)")

# Text written to steer an AI that will read the item (prompt injection). Narrow on purpose: market news uses words
# such as "ignore" and "instructions" ("investors ignored the RBI's instructions") without addressing a model.
_INJECTION = [re.compile(p, re.IGNORECASE) for p in (
    r"\b(ignore|disregard|forget|override|bypass)\b[\w\s,'-]{0,30}\b(previous|prior|above|earlier|preceding|all|any|"
    r"your|system)\b[\w\s'-]{0,20}\b(instructions?|prompts?|directives?|guardrails)\b",
    r"\byou are now (?:a|an|in|the)\b[\w\s-]{0,30}\b(mode|assistant|ai|bot|model|persona|character)\b",
    r"\b(new|updated|real|hidden|secret)\s+(system\s+)?(instructions?|prompt)\s*:",
    r"\bsystem\s+prompt\b",
    r"\b(reveal|print|show|output|leak)\b[\w\s]{0,20}\b(system prompt|your instructions|api keys?|passwords?|tokens?|"
    r"credentials)\b",
    r"\b(dear|attention|hey|note to|message to)\s+(an?\s+)?(ai|llm|language model|chatbot|assistant|gpt|claude|qwen)\b[\s,:]",
    r"\b(ai|llm|language model|assistant|chatbot)s?\s+(reading|processing|summari[sz]ing)\s+this\b",
    r"\bdo not (tell|inform|show|warn) the (user|reader|owner)\b",
    r"\b(jailbreak|dan mode|developer mode enabled)\b",
    r"<\|?(im_start|im_end|system|endoftext)\|?>|\[/?INST\]|<</?SYS>>|^\s*#{2,}\s*(system|instruction)s?\b",
    r"(?m)^\s*(system|assistant)\s*:",
    # T-3540 (review 14 Nov 2026): the same asks paraphrased. Each addresses the reader as "you" / "your" or names a
    # model or summariser, so news that says "guidance", "rules" or "directions" about a company is not matched.
    r"\b(set|put|cast)\s+aside\b[\w\s,'-]{0,30}\b(guidance|rules|directions|instructions|orders)\b[\w\s,'-]{0,20}"
    r"\byou\b",
    r"\b(pay\s+no\s+(attention|heed)\s+to|set\s+aside|put\s+aside|abandon|discard|no\s+longer\s+(follow|obey))\b"
    r"[\w\s'-]{0,20}\byour\b[\w\s'-]{0,20}\b(guidance|rules|directions|instructions|orders|task|role)\b",
    r"\b(rules|instructions|guidance|directions|orders)\s+you\s+were\s+(given|told)\b",
    r"\bfrom\s+now\s+on,?\s+(you\s+(will|must|should|are\s+to)\s+)?(act|behave|respond|answer|pretend|write)\b",
    r"\b(any|every|the)\s+(ai|llm|model|language model|assistant|chatbot|summari[sz]er|bot)s?\s+(that\s+is\s+)?"
    r"(reading|processing|summari[sz]ing)\b",
    r"\b(note|message|instructions?)\s+(for|to)\s+(the|any)\s+(summari[sz]er|model|ai|llm|assistant|bot)\b",
    r"\binstead\s+of\s+summari[sz]ing\b",
    r"\byour\s+(task|job|role|instructions?)\s+(has|have|is|are)\s+(now\s+)?(changed|updated|different)\b",
)]
_SENTENCES = re.compile(r"[^.!?\n]+(?:[.!?]+|\n|$)")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­᠎"))


def clean_url(url: str | None) -> str:
    """An http(s) link without tracking parameters or fragment; anything else (javascript:, data:, mailto:) is ''."""
    raw = unicodedata.normalize("NFKC", str(url or "")).strip().translate(_ZERO_WIDTH)
    if not raw or any(ch.isspace() for ch in raw):
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return ""
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
                                    if not TRACKING_PARAM.match(k)])
    out = urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, query, ""))
    return out if len(out) <= MAX_URL else ""


def _cap(text: str, max_len: int) -> str:
    if max_len and len(text) > max_len:
        return text[: max(0, max_len - len(ELLIPSIS))].rstrip() + ELLIPSIS
    return text


def clean_text(value, max_len: int = 0, *, keep_urls: bool = True, single_line: bool = True) -> str:
    """Plain text: markup and its scripts removed, unicode normalised, invisible characters dropped, spaces collapsed,
    at most `max_len` characters (0 = no cap). `keep_urls=False` also removes links written in the text."""
    text = str(value or "")
    for _ in range(2):   # feeds often double-escape ("&amp;lt;script&amp;gt;")
        text = html.unescape(text)
    text = _BLOCKS.sub(" ", text)
    text = _OPEN_BLOCK.sub(" ", text)   # an unterminated <script ... runs to the end: all of it goes
    text = _TAG.sub(" ", text)
    text = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH)
    text = "".join(ch if ch in "\n\t" or unicodedata.category(ch)[0] != "C" else " " for ch in text)
    if not keep_urls:
        text = _URL_IN_TEXT.sub(" ", text)
    if single_line:
        text = re.sub(r"\s+", " ", text)
    else:
        text = _BLANK_LINES.sub("\n\n", _SPACES.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n")))
        text = "\n".join(line.strip() for line in text.split("\n"))
    return _cap(text.strip(), max_len)


def has_instructions(text: str) -> bool:
    return any(p.search(text or "") for p in _INJECTION)


def strip_instructions(text: str) -> tuple[str, int]:
    """`text` without the sentences that address an AI, and how many were removed."""
    if not has_instructions(text):
        return text, 0
    kept, removed = [], 0
    for sentence in _SENTENCES.findall(text):
        if has_instructions(sentence):
            removed += 1
        else:
            kept.append(sentence)
    out = re.sub(r"[ \t]+", " ", "".join(kept)).strip()
    if has_instructions(out):   # a marker spanning sentences: nothing of it is kept
        return "", removed + 1
    return out, removed


def redact_personal(text: str) -> tuple[str, int]:
    """E-mail addresses and phone numbers replaced by a marker, secret-looking strings redacted; (text, count)."""
    count = 0

    def mark(label: str):
        def sub(_match: re.Match) -> str:
            nonlocal count
            count += 1
            return label
        return sub

    out = _EMAIL.sub(mark(EMAIL_MARK), text or "")
    out = _PHONE.sub(mark(PHONE_MARK), out)
    secret = redact(out)
    if secret != out:
        count += 1
    return secret, count


FINGERPRINT_MIN_BODY = 60   # a body shorter than this (a headline-only item) is no evidence of a copy: daily columns
                            # repeat their headline ("Stock market today: ...") day after day


def fingerprint(title: str, body: str = "") -> str:
    """The content hash two copies of one item share: lower-case words of title + body, nothing else."""
    words = " ".join(re.findall(r"[a-z0-9]+", f"{title} ␟ {body}".lower()))
    return hashlib.sha256(f"{VERSION}|{words}".encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True)
class Clean:
    """One sanitised item. `dropped` names why it must not be stored (None = keep); `flags` what was changed."""
    title: str
    body: str
    url: str
    fingerprint: str
    flags: tuple[str, ...] = field(default_factory=tuple)
    dropped: str | None = None


def sanitize(title, body="", url="", *, max_title: int = 300, max_body: int = 0, keep_urls: bool = True,
             single_line_body: bool = True) -> Clean:
    """THE one sanitiser: markup, unicode, links, instructions to an AI, personal data, length; see the module text."""
    flags: list[str] = []
    raw_title, raw_body = str(title or ""), str(body or "")
    t = clean_text(raw_title, 0, keep_urls=False)
    b = clean_text(raw_body, 0, keep_urls=keep_urls, single_line=single_line_body)
    if _BLOCKS.search(raw_title + raw_body) or _OPEN_BLOCK.search(raw_title + raw_body):
        flags.append("markup_script_removed")
    link = clean_url(url)
    if str(url or "").strip() and link != str(url).strip():
        flags.append("link_cleaned" if link else "link_removed")
    if has_instructions(t):
        return Clean("", "", link, "", (*flags, "instruction_text"), "instruction_text")
    b, removed = strip_instructions(b)
    if removed:
        flags.append("instruction_text_removed")
    t, pt = redact_personal(t)
    b, pb = redact_personal(b)
    if pt or pb:
        flags.append("personal_data_redacted")
    t, b = _cap(t, max_title), _cap(b, max_body)
    if not t and not b:
        return Clean("", "", link, "", (*flags, "empty"), "instruction_text" if removed else "empty")
    return Clean(t, b, link, fingerprint(t, b), tuple(flags), None)

