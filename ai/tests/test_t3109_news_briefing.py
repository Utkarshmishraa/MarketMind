"""T-3109 (owner 6 Nov 2026): a news story's briefing by local RAG. Fixture stories (SIMULATED), MOCKED model answers and
embeddings, a fixed clock; nothing reaches Ollama. Fails on the old code: no vectors, no briefing, no citation check."""
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.news import briefing, store, vectors
from aiad.news.contracts import dedup_key
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

NOW = datetime(2026, 11, 6, 14, 0, tzinfo=UTC)


def report(n, title, hours_ago, text="", publisher="Mint", url=None):
    url = url or f"https://example.invalid/{n}"
    key = dedup_key(url, title)
    return ({"dedup_key": key, "source_id": "et-markets", "url": url, "title": title, "publisher": publisher,
             "published_at": (NOW - timedelta(hours=hours_ago)).isoformat(), "ingested_at": NOW.isoformat(),
             "last_seen_at": NOW.isoformat(), "region": "IN", "summary": text,
             "provenance": {"sources": [publisher], "display_sources": [publisher], "source_count": 1}}, [key])


FRAUD = "CBI books Kishore Biyani in Rs 904.32 crore bank fraud case"
TEXT = "The CBI has booked the founder in an alleged Rs 904.32 crore bank fraud case following a complaint from the lender."


@pytest.fixture
def news(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AIAD_NEWS_EMBED_BESIDE_MODEL", raising=False)
    monkeypatch.setattr(briefing, "_work", lambda: None)   # no real worker thread; a test runs a task by hand
    briefing._related_cache.clear()
    while not briefing._queue.empty():
        briefing._queue.get_nowait()
    briefing._waiting.clear()
    conn = store.connect()
    store._WINDOWS.clear()
    yield conn
    store._WINDOWS.clear()
    conn.close()


def add(conn, *rows):
    return store.upsert(conn, list(rows), NOW)


def fake_embed(texts):
    """A stored vector by subject: stories on the same subject point the same way."""
    out = []
    for text in texts:
        low = text.lower()
        vector = [0.0] * vectors.DIMENSIONS
        vector[0 if "fraud" in low else 1 if "oil" in low else 2] = 1.0
        vector[3] = 0.1
        out.append(vector)
    return out


def group_of(conn, key):
    return store.story_group(conn, key, NOW)


# ---- the programmatic citation and figure check ----

def reports():
    return [{"ref": "R1", "dedup_key": "a" * 32, "publisher": "Mint", "url": "https://mint.example/1", "published_at": "2026-11-06T10:00:00+00:00",
             "title": FRAUD, "summary": TEXT},
            {"ref": "R2", "dedup_key": "b" * 32, "publisher": "NDTV Profit", "url": "https://ndtv.example/2", "published_at": "2026-11-06T11:00:00+00:00",
             "title": "Search carried out at premises in Mumbai", "summary": "The agency searched premises in Mumbai on Thursday."}]


def test_a_cited_sentence_is_kept_with_its_reports_links():
    kept, dropped = briefing.check_lines("The CBI booked the founder in an alleged Rs 904.32 crore bank fraud case [R1]. "
                                         "The agency searched premises in Mumbai [R2].", reports())
    assert [line["citations"][0]["url"] for line in kept] == ["https://mint.example/1", "https://ndtv.example/2"]
    assert kept[0]["text"] == "The CBI booked the founder in an alleged Rs 904.32 crore bank fraud case."
    assert "[R" not in kept[0]["text"] and not dropped


def test_a_sentence_without_a_citation_is_dropped():
    kept, dropped = briefing.check_lines("The CBI booked the founder in a bank fraud case.", reports())
    assert not kept and dropped[0]["why"] == "cites no report"


def test_a_citation_of_a_report_that_does_not_exist_is_dropped():
    kept, dropped = briefing.check_lines("The CBI booked the founder [R7].", reports())
    assert not kept and "does not exist" in dropped[0]["why"]


def test_a_figure_not_in_the_cited_reports_drops_the_line():
    kept, dropped = briefing.check_lines("The CBI booked the founder in a Rs 950 crore bank fraud case [R1]. "
                                         "The agency searched premises in Mumbai [R2].", reports())
    assert len(kept) == 1 and "Mumbai" in kept[0]["text"]
    assert "950" in dropped[0]["why"]


def test_a_figure_from_another_report_than_the_one_cited_is_dropped():
    kept, dropped = briefing.check_lines("The agency searched premises in a Rs 904.32 crore bank fraud case [R2].", reports())
    assert not kept and "904.32" in dropped[0]["why"]


def test_the_same_number_with_another_unit_is_dropped_and_small_numbers_are_checked_too():
    kept, dropped = briefing.check_lines("The CBI booked the founder in a Rs 904.32 lakh bank fraud case [R1]. "
                                         "The CBI searched 3 premises [R2].", reports())
    assert not kept and len(dropped) == 2


def test_a_rounded_source_figure_stays():
    kept, _ = briefing.check_lines("The CBI booked the founder in a Rs 904 crore bank fraud case [R1].", reports())
    assert len(kept) == 1


def test_words_the_reports_do_not_hold_are_dropped():
    kept, dropped = briefing.check_lines("Regulators worldwide fear contagion spreading through emerging currency markets [R1].", reports())
    assert not kept and "do not say" in dropped[0]["why"]


def test_a_trade_word_is_dropped_by_the_one_output_guard():
    kept, dropped = briefing.check_lines("Investors should sell the bank fraud case founder [R1].", reports())
    assert not kept and dropped


def test_a_price_level_a_report_mentions_is_not_repeated():
    rows = [{**reports()[0], "summary": "Traders are watching resistance near 23,500 and support around 22,800."}]
    kept, dropped = briefing.check_lines("Traders are watching resistance near 23,500 and support around 22,800 [R1].", rows)
    assert not kept and dropped[0]["why"] == "uses trade words"


# ---- writing one briefing ----

def test_only_a_headline_writes_nothing_and_asks_no_model(news):
    key = add(news, report(1, FRAUD, 2))[0]
    calls = []
    assert briefing.write_one(news, group_of(news, key), lambda p: calls.append(p), now=NOW) == {"status": "HEADLINE_ONLY"}
    assert not calls
    body = briefing.view(news, key, now=NOW, ask=False)
    assert body["known"]["status"] == "HEADLINE_ONLY" and body["known"]["note"] == "Only the headline was captured"
    assert body["known"]["lines"] == [] and body["known"]["label"] is None


def test_the_prompt_holds_only_this_storys_reports(news):
    key, other = add(news, report(1, FRAUD, 2, TEXT), report(2, "Oil prices slide as supply worries ease", 3, "Brent fell."))
    seen = []
    def runner(prompt):
        seen.append(prompt)
        return "qwen3:8b", f"The CBI booked the founder in a bank fraud case [R1].", None
    assert briefing.write_one(news, group_of(news, key), runner, now=NOW)["status"] == "READY"
    assert TEXT in seen[0] and "Brent" not in seen[0] and "no fact" in seen[0]


def test_a_stored_briefing_reads_back_labelled_with_provider_and_model(news):
    key = add(news, report(1, FRAUD, 2, TEXT))[0]
    briefing.write_one(news, group_of(news, key), lambda p: ("qwen3:8b", "The CBI booked the founder [R1].", None), now=NOW)
    known = briefing.view(news, key, now=NOW, ask=False)["known"]
    assert known["status"] == "READY" and known["label"] == "AI summary, local model"
    assert known["provider"] == "local" and known["model"] == "qwen3:8b"
    assert known["lines"][0]["citations"][0]["url"] == "https://example.invalid/1"


def test_every_line_failing_its_checks_shows_nothing_of_it(news):
    key = add(news, report(1, FRAUD, 2, TEXT))[0]
    out = briefing.write_one(news, group_of(news, key), lambda p: ("qwen3:8b", "Profit rose 99% this year [R1].", None), now=NOW)
    assert out["status"] == "CHECKS_FAILED" and out["dropped"] == 1
    known = briefing.view(news, key, now=NOW, ask=False)["known"]
    assert known["status"] == "CHECKS_FAILED" and known["lines"] == [] and "99" not in json.dumps(known)


@pytest.mark.parametrize("answer", [(None, None, "Ollama is not reachable"), ("qwen3:8b", None, "timeout"), ("qwen3:8b", "  ", None)])
def test_no_model_means_no_briefing_yet_never_an_error(news, answer):
    key = add(news, report(1, FRAUD, 2, TEXT))[0]
    assert briefing.write_one(news, group_of(news, key), lambda p: answer, now=NOW)["status"] == "NOT_YET"
    known = briefing.view(news, key, now=NOW, ask=False)["known"]
    assert known["status"] == "NOT_YET" and known["note"] == "No briefing yet"


def test_a_raising_model_call_is_no_briefing_yet(news):
    key = add(news, report(1, FRAUD, 2, TEXT))[0]
    def boom(prompt):
        raise RuntimeError("out of memory")
    assert briefing.write_one(news, group_of(news, key), boom, now=NOW)["status"] == "NOT_YET"


def test_a_new_report_with_text_asks_for_the_briefing_again(news):
    key = add(news, report(1, FRAUD, 5, TEXT))[0]
    briefing.write_one(news, group_of(news, key), lambda p: ("qwen3:8b", "The CBI booked the founder [R1].", None), now=NOW)
    briefing.view(news, key, now=NOW)
    assert briefing._queue.empty()
    store._WINDOWS.clear()
    add(news, report(2, FRAUD, 2, "Fresh text about the same case.", publisher="BW"))
    body = briefing.view(news, key, now=NOW)
    assert body["known"]["status"] == "READY"          # the old one stays on screen meanwhile
    assert not briefing._queue.empty()


# ---- the bounded queue: a story with no briefing still opens at once ----

def test_opening_a_story_never_waits_and_a_full_queue_is_only_not_yet(news):
    keys = add(news, *[report(n, f"Separate company {n} reports different earnings {n}", n, f"Text {n}.") for n in range(1, briefing.QUEUE_MAX + 4)])
    answers = [briefing.view(news, k, now=NOW) for k in keys]
    assert all(a["known"]["status"] == "NOT_YET" for a in answers)
    assert briefing._queue.qsize() == briefing.QUEUE_MAX


def test_a_drawers_story_goes_before_those_written_ahead(news):
    assert briefing.enqueue("a" * 32, briefing._AHEAD, start=False) and briefing.enqueue("b" * 32, briefing._DRAWER, start=False)
    assert briefing._take() == "b" * 32 and briefing._take() == "a" * 32


def test_the_same_story_is_queued_once(news):
    briefing.enqueue("a" * 32, briefing._AHEAD, start=False)
    briefing.enqueue("a" * 32, briefing._AHEAD, start=False)
    assert briefing._queue.qsize() == 1


# ---- generate ahead ----

def wide(n, hours, text="Text about the deal."):
    title = f"Company {n} signs deal in the energy sector today"
    rows = []
    for i, outlet in enumerate(("Mint", "BW", "NDTV")):
        rows.append(report(f"{n}-{i}", title, hours + i * 0.01, text, publisher=outlet))
    return rows


def test_ahead_takes_stories_with_three_outlets_or_on_the_watch_list_and_skips_headline_only(news):
    rows = wide(1, 1) + [report(5, "Tata Motors plant expansion gathers pace in Pune", 2, "Plant text.")]
    add(news, *rows, report(6, "Maruti rolls out a new plant in Gujarat this year", 3, ""),
        report(7, "One outlet alone wrote about Hindustan Copper results", 4, "Copper text."))
    story = json.loads(news.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", (rows[-1][1][0],)).fetchone()[0])
    news.execute("UPDATE news_items SET payload_json = ? WHERE dedup_key = ?", (json.dumps({**story, "symbols": ["TATAMOTORS"], "symbol_evidence": [{"symbol": "TATAMOTORS", "where": "headline"}]}), rows[-1][1][0]))
    news.commit()
    store._WINDOWS.clear()
    assert briefing.save_watch(news, ["tatamotors", "NOPE;DROP", "MARUTI"], NOW) == 2
    keys = briefing.ahead_keys(news, NOW, in_session=False)
    assert keys and keys[0] == rows[-1][1][0]                            # the watch list first
    assert len(keys) == 2                                                # one wide, one watched; not the lone one, not the headline
    assert briefing.ahead_keys(news, NOW, in_session=True) == [rows[-1][1][0]]   # in a session: the watch list only


def test_ahead_is_bounded_and_skips_what_is_written(news):
    add(news, *[r for n in range(1, 13) for r in wide(n, n)])
    keys = briefing.ahead_keys(news, NOW, in_session=False)
    assert len(keys) == briefing.AHEAD_PER_RUN
    for key in keys:
        briefing.write_one(news, group_of(news, key), lambda p: ("qwen3:8b", "A deal was signed [R1].", None), now=NOW)
    assert not set(keys) & set(briefing.ahead_keys(news, NOW, in_session=False))


# ---- meaning search, in the store ----

class Clock:
    def __init__(self, step=0.0):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


def test_embedding_is_bounded_resumable_and_stores_in_the_news_file(news):
    add(news, *[report(n, f"Fraud case number {n}", n, f"Text {n}.") for n in range(1, 8)])
    first = vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW, limit=3)
    assert first["status"] == "OK" and first["embedded"] == 3
    assert vectors.counts(news, NOW)["waiting"] == 4
    second = vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW)
    assert second["embedded"] == 4 and vectors.counts(news, NOW) == {"vectors": 7, "waiting": 0, "model": "nomic-embed-text", "keep_days": 30}
    assert vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW)["embedded"] == 0


def test_embedding_stops_at_its_time_limit_and_the_next_run_goes_on(news):
    add(news, *[report(n, f"Fraud case number {n}", n, "x" * 1000) for n in range(1, 40)])
    out = vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW, seconds=2.5, clock=Clock(1.0))
    assert out["status"] == "PARTIAL" and 0 < out["embedded"] < 39


def test_a_request_never_exceeds_the_models_context():
    stories = [report(n, "t", 1, "y" * 1100)[0] for n in range(10)]
    parts = vectors.batches(stories)
    assert sum(len(p) for p in parts) == 10
    assert all(sum(len(vectors.document_text(s)) for s in p) <= vectors.BATCH_CHARS for p in parts)


def test_embedding_never_pushes_a_resident_model_off_the_gpu(news):
    add(news, report(1, FRAUD, 1, TEXT), report(2, "Oil slides", 2, "Oil text."))
    calls = []
    out = vectors.embed_pending(news, embed=lambda t: calls.append(t) or fake_embed(t), resident=lambda: "qwen3:8b", now=NOW)
    assert out["status"] == "WAITING" and out["embedded"] == 0 and not calls and "qwen3:8b" in out["reason"]


def test_embedding_stops_when_an_ask_loads_the_model_mid_pass(news):
    add(news, *[report(n, f"Fraud {n}", n, "z" * 1100) for n in range(1, 12)])
    seen = iter([None, "qwen3:8b"])
    out = vectors.embed_pending(news, embed=fake_embed, resident=lambda: next(seen), now=NOW)
    assert out["status"] == "WAITING" and 0 < out["embedded"] < 11


def test_two_models_allowed_or_the_after_close_chain_embed_beside_a_resident_model(news, monkeypatch):
    add(news, report(1, FRAUD, 1, TEXT))
    assert vectors.embed_pending(news, embed=fake_embed, resident=lambda: "qwen3:8b", now=NOW, after_close=True)["embedded"] == 1
    add(news, report(2, "Oil slides", 2, "Oil text."))
    monkeypatch.setenv("AIAD_NEWS_EMBED_BESIDE_MODEL", "1")
    assert vectors.embed_pending(news, embed=fake_embed, resident=lambda: "qwen3:8b", now=NOW)["embedded"] == 1


def ps_transport(models):
    return httpx.MockTransport(lambda request: httpx.Response(200, json={"models": models}))


def test_who_may_be_pushed_out(news):
    soon = (NOW + timedelta(minutes=5)).isoformat().replace("+00:00", ".123456789Z")
    later = (NOW + timedelta(minutes=29)).isoformat().replace("+00:00", "Z")
    resident = lambda models: vectors.other_model_resident(now=NOW, transport=ps_transport(models))
    assert resident([]) is None
    assert resident([{"name": "nomic-embed-text:latest", "expires_at": later}]) is None
    assert resident([{"name": "qwen3:8b", "expires_at": later}]) == "qwen3:8b"            # in use lately
    assert resident([{"name": "qwen3:8b", "expires_at": soon}]) is None                   # idle for 10 minutes or more
    assert resident([{"name": "qwen3:8b", "expires_at": "not a time"}]) == "qwen3:8b"     # cannot say: stays


def test_in_a_told_session_no_model_may_be_pushed_out(news, monkeypatch):
    monkeypatch.setattr("aiad.core.warm.session_end", lambda now=None: NOW + timedelta(hours=1))
    soon = (NOW + timedelta(minutes=5)).isoformat()
    assert vectors.other_model_resident(now=NOW, transport=ps_transport([{"name": "qwen3:8b", "expires_at": soon}])) == "qwen3:8b"


def test_ollama_resting_is_logged_and_changes_nothing(news, caplog):
    add(news, report(1, FRAUD, 1, TEXT))
    def off(_texts):
        raise vectors.EmbedUnavailable("Ollama is not reachable (ConnectError)")
    out = vectors.embed_pending(news, embed=off, resident=lambda: None, now=NOW)
    assert out["status"] == "UNAVAILABLE" and out["embedded"] == 0 and "news_embed_failed" in caplog.text
    def refuse(request):
        raise httpx.ConnectError("refused")
    with pytest.raises(vectors.EmbedUnavailable):
        vectors.ollama_embed(["x"], transport=httpx.MockTransport(refuse))


def test_the_embedding_request_asks_for_every_layer_on_the_gpu():
    bodies = []
    def answer(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[0.1] * vectors.DIMENSIONS]})
    vectors.ollama_embed(["x"], transport=httpx.MockTransport(answer))
    assert bodies[0]["options"]["num_gpu"] == 999 and bodies[0]["model"] == "nomic-embed-text"


def test_search_finds_by_meaning_and_only_within_the_window_and_before_the_story(news):
    old, recent, late, oil, ancient = add(news, report(1, "Fraud probe widens at a lender", 72, "t1"), report(2, "Loan fraud charges filed", 48, "t2"),
                                          report(3, "Fraud found later", 1, "t3"), report(4, "Oil slides on supply", 49, "t4"),
                                          report(5, "An old fraud story", 24 * 40, "t5"))
    vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW, limit=100)
    question = fake_embed(["fraud"])[0]
    size = sum(x * x for x in question) ** 0.5
    found = vectors.search(news, [x / size for x in question], now=NOW, before_ts=(NOW - timedelta(hours=2)).timestamp())
    keys = [k for k, _ in found]
    assert keys[:2] == [recent, old] or keys[:2] == [old, recent]
    assert late not in keys and ancient not in keys            # no story after this one, nothing past the 30 days
    assert keys.index(oil) > 1


def test_retention_takes_vectors_and_briefings_with_the_story(news, monkeypatch):
    key = add(news, report(1, FRAUD, 1, TEXT))[0]
    vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW)
    briefing.write_one(news, group_of(news, key), lambda p: ("qwen3:8b", "The CBI booked the founder [R1].", None), now=NOW)
    monkeypatch.setenv("AIAD_NEWS_RETENTION_DAYS", "1")
    store.prune(news, NOW + timedelta(days=5))
    assert news.execute("SELECT COUNT(1) FROM news_vectors").fetchone()[0] == 0
    assert news.execute("SELECT COUNT(1) FROM news_briefings").fetchone()[0] == 0


def test_vectors_go_after_thirty_days_while_the_story_stays(news):
    add(news, report(1, FRAUD, 1, TEXT))
    vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW)
    later = NOW + timedelta(days=31)
    news.execute("UPDATE news_items SET last_seen_at = ?", (later.isoformat(),))
    news.commit()
    store.prune(news, later)
    assert news.execute("SELECT COUNT(1) FROM news_items").fetchone()[0] == 1
    assert news.execute("SELECT COUNT(1) FROM news_vectors").fetchone()[0] == 0


# ---- earlier related stories ----

def test_related_lists_earlier_stories_with_dates_and_links_not_itself_and_not_later_ones(news):
    key, earlier, same, later, oil = add(news, report(1, FRAUD, 10, TEXT),
                                         report(2, "Bank loan fraud probe widens to three lenders", 72, "t"),
                                         report(3, FRAUD, 9, "Another outlet's text.", publisher="BW"),
                                         report(4, "New fraud arrests made today in another case", 1, "t"),
                                         report(5, "Oil slides on supply hopes", 70, "t"))
    vectors.embed_pending(news, embed=fake_embed, resident=lambda: None, now=NOW, limit=100)
    body = briefing.related(news, group_of(news, key), now=NOW)
    assert body["how"] == "meaning" and [r["key"] for r in body["items"]] == [earlier]
    assert body["items"][0]["url"] == "https://example.invalid/2" and body["items"][0]["published_at"]
    assert body["note"] is None


def test_a_high_score_alone_is_not_related(news):
    key, unrelated, named = add(news, report(1, "Lenskart investors cheer fraud-free growth plan", 10, "t"),
                                report(2, "Rupee hits five-day high", 70, "fraud"),
                                report(3, "Lenskart shares gain after quarterly numbers", 72, "fraud"))
    vectors.embed_pending(news, embed=lambda texts: fake_embed(["fraud"] * len(texts)), resident=lambda: None, now=NOW, limit=100)
    body = briefing.related(news, group_of(news, key), now=NOW)
    assert [r["key"] for r in body["items"]] == [named]


def test_related_falls_back_to_keyword_search_labelled_when_a_story_has_no_vector(news, monkeypatch):
    key, earlier = add(news, report(1, FRAUD, 10, TEXT), report(2, "Biyani bank case: earlier hearing on fraud", 72, "t"))
    found = {"results": [{"documentId": f"news:{earlier}"}, {"documentId": f"news:{key}"}, {"documentId": "news:missing"}]}
    asked = {}
    def search(query, **kw):
        asked.update(query=query, **kw)
        return found
    monkeypatch.setattr("aiad.knowledge.store.search_knowledge", search)
    body = briefing.related(news, group_of(news, key), now=NOW)
    assert body["how"] == "keyword" and [r["key"] for r in body["items"]] == [earlier]
    assert "not reached meaning search" in body["note"]
    assert asked["query"] == FRAUD and asked["as_of"]          # nothing after the first report


def test_a_failed_search_is_an_empty_list_with_a_note(news, monkeypatch):
    key = add(news, report(1, FRAUD, 10, TEXT))[0]
    def broken(query, **kw):
        raise OSError("locked")
    monkeypatch.setattr("aiad.knowledge.store.search_knowledge", broken)
    body = briefing.related(news, group_of(news, key), now=NOW)
    assert body["status"] == "UNAVAILABLE" and body["items"] == [] and body["note"]


# ---- the news job's step, the routes ----

def test_the_jobs_step_embeds_then_queues_and_a_failure_changes_nothing(news, monkeypatch):
    add(news, *wide(1, 1))
    monkeypatch.setattr(vectors, "ollama_embed", fake_embed)
    monkeypatch.setattr(vectors, "other_model_resident", lambda: None)
    out = briefing.after_run(news, NOW)
    assert out["status"] == "OK" and out["embedding"]["embedded"] == 3 and out["ahead_queued"] == 1


def test_a_task_of_the_queue_writes_the_briefing_and_the_store_survives_ollama_off(news):
    key = add(news, report(1, FRAUD, 1, TEXT))[0]
    assert briefing.run_task_key(key, runner=lambda p: (None, None, "Ollama is not reachable"), now=NOW)["status"] == "NOT_YET"
    assert briefing.run_task_key(key, runner=lambda p: ("qwen3:8b", "The CBI booked the founder [R1].", None), now=NOW)["status"] == "READY"
    assert briefing.run_task_key(key, runner=lambda p: pytest.fail("written once"), now=NOW)["already"] is True
    assert briefing.run_task_key("c" * 32, runner=lambda p: None, now=NOW) == {"status": "GONE"}


@pytest.fixture
def api(tmp_path, news):
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    tokens = {"all": create_client(c, "mia"), "reader": create_client(c, "reader", capabilities=["news/read"]),
              "search": create_client(c, "narrow", capabilities=["knowledge/search"])}
    c.close()
    return TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766"), tokens


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_briefing_route_answers_at_once_with_no_model_and_needs_news_read(api, news):
    client, tokens = api
    key = add(news, report(1, FRAUD, 1, TEXT))[0]
    assert client.get(f"/v1/news/items/{key}/briefing").status_code == 401
    assert client.get(f"/v1/news/items/{key}/briefing", headers=auth(tokens["search"])).status_code == 403
    body = client.get(f"/v1/news/items/{key}/briefing", headers=auth(tokens["reader"])).json()
    assert body["schema_version"] == "aiad.news.briefing.v1" and body["known"]["status"] == "NOT_YET"
    assert client.get("/v1/news/items/not-a-key/briefing", headers=auth(tokens["reader"])).status_code == 404
    assert client.get(f"/v1/news/items/{'d' * 32}/briefing", headers=auth(tokens["reader"])).status_code == 404


def test_the_watch_route_needs_the_run_grant_and_takes_symbols_only(api, news):
    client, tokens = api
    assert client.post("/v1/news/briefings/watch", json={"symbols": ["SBIN"]}, headers=auth(tokens["reader"])).status_code == 403
    out = client.post("/v1/news/briefings/watch", json={"symbols": ["SBIN", "RELIANCE"]}, headers=auth(tokens["all"]))
    assert out.json() == {"status": "OK", "symbols": 2}
    assert briefing.watch_symbols(news) == {"SBIN", "RELIANCE"}
    assert client.post("/v1/news/briefings/watch", json={"symbols": "SBIN"}, headers=auth(tokens["all"])).status_code == 422


def test_t3747_the_watch_names_are_readable_with_news_read(api, news):
    """T-3747: core's extraction over the stored news stream reads the watch names (symbols only)."""
    client, tokens = api
    assert client.get("/v1/news/briefings/watch").status_code == 401
    assert client.get("/v1/news/briefings/watch", headers=auth(tokens["reader"])).json() == {
        "status": "OK", "symbols": [], "updated_at": None, "age_minutes": None, "kept": []}
    client.post("/v1/news/briefings/watch", json={"symbols": ["SBIN", "RELIANCE"]}, headers=auth(tokens["all"]))
    body = client.get("/v1/news/briefings/watch", headers=auth(tokens["reader"])).json()
    assert body["symbols"] == ["RELIANCE", "SBIN"] and body["kept"] == [] and body["age_minutes"] == 0


def test_t4079_a_kept_part_is_served_with_its_age(api, news):
    """T-4079: the broker kept a part it could not read; the watch read says which part and how old its names are."""
    client, tokens = api
    as_of = (datetime.now(UTC) - timedelta(minutes=47)).isoformat()
    sent = client.post("/v1/news/briefings/watch", json={"symbols": ["SBIN"], "kept": [{"part": "positions", "as_of": as_of}]},
                       headers=auth(tokens["all"]))
    assert sent.status_code == 200
    kept = client.get("/v1/news/briefings/watch", headers=auth(tokens["reader"])).json()["kept"]
    assert [(k["part"], k["age_minutes"]) for k in kept] == [("positions", 47)]
    assert "47 min ago" in kept[0]["note"]
    assert client.post("/v1/news/briefings/watch", json={"symbols": [], "kept": [{"part": "orders", "as_of": as_of}]},
                       headers=auth(tokens["all"])).status_code == 422
    client.post("/v1/news/briefings/watch", json={"symbols": ["SBIN"]}, headers=auth(tokens["all"]))
    assert client.get("/v1/news/briefings/watch", headers=auth(tokens["reader"])).json()["kept"] == []