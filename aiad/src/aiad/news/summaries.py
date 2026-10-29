"""T-2151: AI summaries of stored news stories, written by the local model after the close.

MIA's after-close chain job `news_summaries` asks POST /v1/news/summaries (before chain_summary, so before the night
rest stops Ollama). One run takes the newest stories that have no summary yet (store.unsummarised), sends each one's
own title, source text and publishers to the local model (core.local_run.run_task: discovery, the preferred local
Qwen, the resource plan, one bounded chat, an observation row) and stores the answer labelled with provider `local`
and the model id. Grounded: the prompt holds only the story's own text, and the answer is a short plain reading aid,
never a trade signal, a recommendation, a confidence or a size.

T-2227 (live 29 Oct: "Traders might buy if the stock stays above Rs 2,020"): the prompt carries the market explain
path's word rule (market.word_rule) and says no price levels; the one output guard (safety.forbidden_content with the
level rules) is applied when a summary is read (store.with_summaries), so a summary with trade words is shown as
"Summary withheld: it used trade words." and never as itself. A run counts the summaries the guard withholds.

A failed model call (Ollama off, no suitable local model, out of memory, timeout, truncated or empty answer) stores
nothing for that story: it stays "not summarised yet" and the next run tries it again. The run stops at the first
environment failure (the model is not there, so the rest would fail the same way) and says why in `reason`.
"""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

from aiad.intelligence.market import word_rule
from aiad.intelligence.safety import forbidden_content
from aiad.news import store

PROVIDER = "local"
MAX_TEXT = 1200
PROMPT = (
    "Summarise this news story for a market reader in at most two short sentences of plain English. Use only the "
    "text below; do not add facts, prices, forecasts or advice. " + word_rule() + " Never name a price level to "
    "enter, exit, stop or target, and never say what traders or investors might do.\n\n"
    "Title: {title}\nPublisher: {publisher}\nText: {text}\n")
Runner = Callable[[str], tuple[str | None, str | None, str | None]]   # prompt -> (model, text, failure)


def batch_size() -> int:
    try:
        return max(1, min(200, int(os.environ.get("AIAD_NEWS_SUMMARY_BATCH", "40"))))
    except ValueError:
        return 40


def prompt_for(story: dict) -> str:
    prov = story.get("provenance") or {}
    publisher = ", ".join(prov.get("display_sources") or []) or story.get("publisher") or "unknown"
    return PROMPT.format(title=story.get("title") or "", publisher=publisher,
                         text=(story.get("summary") or "(no text from the source)")[:2000])


def local_runner(conn: sqlite3.Connection) -> Runner:
    """The real runner: the existing local provider path (core.local_run.run_task)."""
    from aiad.core.local_run import run_task

    def run(prompt: str) -> tuple[str | None, str | None, str | None]:
        report = run_task(prompt, conn, category="news_summary", max_tokens=160, timeout=120.0)
        if report.outcome == "completed" and report.result is not None:
            return report.model_id, report.result.content, None
        return report.model_id, None, report.message or report.outcome
    return run


def run_once(conn: sqlite3.Connection, runner: Runner, *, now: datetime | None = None,
             limit: int | None = None) -> dict:
    """Summarise up to `limit` unsummarised stories. Never raises on a model failure: the story stays unsummarised."""
    now = now or datetime.now(UTC)
    pending = store.unsummarised(conn, limit or batch_size())
    done, failed, withheld, reason, model = 0, 0, 0, None, None
    for story in pending:
        try:
            model, text, failure = runner(prompt_for(story))
        except Exception as exc:  # noqa: BLE001 - any provider error leaves the story unsummarised, reported below
            model, text, failure = None, None, f"{type(exc).__name__}: {exc}"[:200]
        text = (text or "").strip()[:MAX_TEXT]
        if failure or not text or not model:
            failed += 1
            reason = failure or "the model gave an empty answer"
            if not model:   # no model reachable: the rest would fail the same way
                break
            continue
        store.save_summary(conn, story["dedup_key"], text, provider=PROVIDER, model=model, now=now)
        done += 1
        withheld += bool(forbidden_content(text, levels=True))   # stored as evidence; read back as withheld
    status = "OK" if not failed else ("PARTIAL" if done else "FAILED")
    if not pending:
        status = "OK"
    return {"status": status, "pending": len(pending), "summarised": done, "failed": failed, "withheld": withheld,
            "provider": PROVIDER, "model": model, "reason": reason}
