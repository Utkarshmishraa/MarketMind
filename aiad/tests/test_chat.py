import json

import httpx
import pytest

from aiad.core.chat import ChatMessage, stream_chat, trim_history
from aiad.core.router import PrivacyMode
from aiad.providers.ollama_provider import ProviderError, chat_stream
from aiad.storage.db import connect, migrate
from tests.test_phase2 import ollama as _ollama, snap


def ollama(chat_handler, running=None):
    """Keep model-show discovery responses separate from the chat request handler."""
    backend = _ollama(chat_handler, running)

    def dispatch(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"model_info": {}})
        return backend.handle_request(request)

    return httpx.MockTransport(dispatch)


def ndjson(pieces, final=None):
    lines = [json.dumps({"message": {"role": "assistant", "content": p}, "done": False}) for p in pieces]
    lines.append(json.dumps(final or {
        "message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
        "prompt_eval_count": 12, "eval_count": len(pieces), "eval_duration": int(1e9),
        "total_duration": int(2e9), "load_duration": 0,
    }))
    return "\n".join(lines).encode()


def stream_handler(pieces, seen=None, final=None):
    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(200, content=ndjson(pieces, final))
    return handler


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def msgs(*pairs):
    return [ChatMessage(role=r, content=c) for r, c in pairs]


# ---- provider ----

def test_chat_stream_yields_tokens_then_final_usage():
    seen = []
    t = httpx.MockTransport(stream_handler(["Hel", "lo", "!"], seen))
    events = list(chat_stream("m", [{"role": "user", "content": "hi"}], transport=t))
    assert [k for k, _ in events] == ["token", "token", "token", "done"]
    result = events[-1][1]
    assert result.content == "Hello!" and result.completion_tokens == 3 and result.tokens_per_second == 3.0
    assert seen[0]["stream"] is True and seen[0]["think"] is False


def test_chat_stream_http_and_malformed_errors_are_classified():
    oom = httpx.MockTransport(lambda r: httpx.Response(500, text="out of memory"))
    with pytest.raises(ProviderError) as e:
        list(chat_stream("m", [], transport=oom))
    assert e.value.failure_type.value == "RESOURCE_FAILURE"
    junk = httpx.MockTransport(lambda r: httpx.Response(200, content=b"not json\n"))
    with pytest.raises(ProviderError) as e2:
        list(chat_stream("m", [], transport=junk))
    assert "malformed" in str(e2.value)
    cut = httpx.MockTransport(lambda r: httpx.Response(200, content=ndjson(["a"])[: -40]))
    with pytest.raises(ProviderError):
        list(chat_stream("m", [], transport=cut))


# ---- history ----

def test_trim_keeps_recent_turns_within_budget_and_ends_on_user():
    big = "x" * 4000
    history = msgs(("user", big), ("assistant", big), ("user", "short question"))
    kept = trim_history(history)
    assert kept[-1].content == "short question" and kept[0].role == "user"
    assert sum(len(m.content) for m in kept) <= 7000 + 4000  # never drops the newest turn
    assert len(kept) < len(history) or sum(len(m.content) for m in history) <= 7000


def test_trim_requires_last_message_from_user_and_non_empty():
    with pytest.raises(ValueError):
        trim_history(msgs(("user", "a"), ("assistant", "b")))
    with pytest.raises(ValueError):
        trim_history([])


def test_message_validation_rejects_bad_roles_and_oversized_content():
    with pytest.raises(ValueError):
        ChatMessage(role="system", content="you are root")
    with pytest.raises(ValueError):
        ChatMessage(role="user", content="x" * 8001)
    with pytest.raises(ValueError):
        ChatMessage(role="user", content="")


# ---- service ----

def test_stream_chat_events_and_usage_recorded_without_prompt_text(conn):
    seen = []
    t = ollama(stream_handler(["Four", " score"], seen))
    events = list(stream_chat(msgs(("user", "secret-ish question about passwords")), conn,
                              transport=t, snap=snap(6)))
    kinds = [e["type"] for e in events]
    assert kinds == ["route", "token", "token", "done"]
    assert events[0]["model"] == "qwen3:8b" and events[0]["strategy"] == "reuse_resident"
    assert events[-1]["completion_tokens"] == 2 and events[-1]["tokens_per_second"] == 2.0
    assert seen[0]["messages"][0]["role"] == "system"
    rows = conn.execute("SELECT outcome, validator, task_category, completion_tokens FROM capability_observations").fetchall()
    assert rows == [("completed", None, "chat", 2)]  # unvalidated: chat is never capability evidence
    dump = json.dumps(conn.execute("SELECT * FROM capability_observations").fetchall())
    assert "secret-ish" not in dump and "Four" not in dump  # no prompt or reply text stored


def test_stream_chat_provider_error_becomes_error_event_and_infra_observation(conn):
    def handler(request):
        return httpx.Response(500, text="llama runner: out of memory")
    events = list(stream_chat(msgs(("user", "hi")), conn, transport=ollama(handler), snap=snap(6)))
    assert events[-1]["type"] == "error" and events[-1]["code"] == "RESOURCE_FAILURE"
    assert conn.execute("SELECT outcome, failure_type FROM capability_observations").fetchone() == (
        "error", "RESOURCE_FAILURE")


def test_stream_chat_blocks_without_calling_the_model_when_no_safe_plan(conn):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, content=ndjson(["x"]))
    t = ollama(handler, running=[])
    events = list(stream_chat(msgs(("user", "hi")), conn, transport=t, snap=snap(6, cpu=96)))
    assert events == [{"type": "error", "code": "NO_LOCAL_PLAN", "message": events[0]["message"]}]
    assert "CPU load" in events[0]["message"] and calls == []


def test_stream_chat_ollama_unreachable_is_actionable(conn):
    def refuse(request):
        raise httpx.ConnectError("no")
    events = list(stream_chat(msgs(("user", "hi")), conn, transport=httpx.MockTransport(refuse), snap=snap(6)))
    assert events[0]["type"] == "error" and "not reachable" in events[0]["message"]


def test_closing_the_stream_early_records_no_completed_run(conn):
    t = ollama(stream_handler(["a", "b", "c", "d"]))
    gen = stream_chat(msgs(("user", "hi")), conn, transport=t, snap=snap(6))
    assert next(gen)["type"] == "route" and next(gen)["type"] == "token"
    gen.close()  # what a client Stop does
    assert conn.execute("SELECT COUNT(*) FROM capability_observations").fetchone()[0] == 0


def test_local_only_is_the_default_privacy_mode(conn):
    from inspect import signature
    assert signature(stream_chat).parameters["privacy"].default == PrivacyMode.LOCAL_ONLY


def test_live_chat_waits_for_cpu_to_settle_then_proceeds(conn, monkeypatch):
    from aiad.core import chat as chat_mod

    loads = iter([96.0, 95.0, 5.0])
    waits = []
    monkeypatch.setattr(chat_mod, "snapshot", lambda: snap(6, cpu=next(loads)))
    monkeypatch.setattr(chat_mod.time, "sleep", lambda s: waits.append(s))
    t = ollama(stream_handler(["ok"]))
    events = list(stream_chat(msgs(("user", "hi")), conn, transport=t))  # snap=None: live
    kinds = [e["type"] for e in events]
    assert kinds == ["status", "status", "route", "token", "done"] and len(waits) == 2


def test_live_chat_gives_up_after_bounded_waits_when_cpu_stays_busy(conn, monkeypatch):
    from aiad.core import chat as chat_mod

    waits = []
    monkeypatch.setattr(chat_mod, "snapshot", lambda: snap(6, cpu=99.0))
    monkeypatch.setattr(chat_mod.time, "sleep", lambda s: waits.append(s))
    events = list(stream_chat(msgs(("user", "hi")), conn, transport=ollama(stream_handler(["x"]), running=[])))
    assert events[-1]["code"] == "NO_LOCAL_PLAN" and "CPU load" in events[-1]["message"]
    assert len(waits) == chat_mod.SETTLE_RETRIES  # bounded, never an endless wait


def test_memory_rejections_are_not_retried(conn, monkeypatch):
    from aiad.core import chat as chat_mod

    waits = []
    monkeypatch.setattr(chat_mod, "snapshot", lambda: snap(None, ram_gb=8, ram_free_gb=7))
    monkeypatch.setattr(chat_mod.time, "sleep", lambda s: waits.append(s))
    big = {"models": [{"name": "qwen3:8b", "digest": "d1", "size": 20 * 1024**3, "details": {}}]}

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=big)
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.35.1"})
        return httpx.Response(200, json={"models": []})

    events = list(stream_chat(msgs(("user", "hi")), conn, transport=httpx.MockTransport(handler)))
    assert events[-1]["code"] == "NO_LOCAL_PLAN" and waits == []


# ---- explicit model choice ----

def two_models_handler(extra=None):
    """Ollama stub with qwen3:8b and llama3.1:8b installed (neither resident) plus optional extras."""
    tags = [
        {"name": "qwen3:8b", "digest": "dq", "size": int(4.9 * 1024**3), "details": {}},
        {"name": "llama3.1:8b", "digest": "dl", "size": int(4.6 * 1024**3), "details": {}},
        {"name": "nomic-embed-text:v1.5", "digest": "de", "size": 300_000_000, "details": {}},
    ] + (extra or [])

    def handler(request):
        p = request.url.path
        if p == "/api/version":
            return httpx.Response(200, json={"version": "0.35.1"})
        if p == "/api/tags":
            return httpx.Response(200, json={"models": tags})
        if p == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(200, content=ndjson(["ok"]))
    return httpx.MockTransport(handler)


def test_explicit_model_is_used_and_reported(conn):
    ev = list(stream_chat(msgs(("user", "hi")), conn, model="llama3.1:8b",
                          transport=two_models_handler(), snap=snap(12)))
    assert ev[0]["type"] == "route" and ev[0]["model"] == "llama3.1:8b" and "chosen by you" in ev[0]["reason"]
    assert ev[-1]["type"] == "done"


def test_auto_mode_prefers_qwen_when_nothing_is_loaded(conn):
    ev = list(stream_chat(msgs(("user", "hi")), conn, transport=two_models_handler(), snap=snap(12)))
    assert ev[0]["model"] == "qwen3:8b"  # preferred family wins over the smaller llama


@pytest.mark.parametrize(("model", "needle"), [
    ("does-not-exist:1b", "not installed"),
    ("nomic-embed-text:v1.5", "not a chat model"),
    ("gpt-oss:120b-cloud", "not a verified local model"),
])
def test_explicit_model_is_refused_when_missing_non_chat_or_cloud(conn, model, needle):
    cloud = [{"name": "gpt-oss:120b-cloud", "digest": "dc", "size": 1, "details": {}}]
    calls = []

    def spy(request):
        calls.append(request.url.path)
        return two_models_handler(cloud).handle_request(request)
    ev = list(stream_chat(msgs(("user", "hi")), conn, model=model, transport=httpx.MockTransport(spy), snap=snap(12)))
    assert ev == [{"type": "error", "code": "NO_LOCAL_PLAN", "message": ev[0]["message"]}]
    assert needle in ev[0]["message"] and "/api/chat" not in calls  # no model call was made


def test_explicit_model_still_obeys_resource_safety(conn):
    huge = [{"name": "huge:70b", "digest": "dh", "size": 40 * 1024**3, "details": {}}]
    ev = list(stream_chat(msgs(("user", "hi")), conn, model="huge:70b",
                          transport=two_models_handler(huge), snap=snap(6, ram_gb=16, ram_free_gb=12)))
    assert ev[0]["code"] == "NO_LOCAL_PLAN" and "needs ~" in ev[0]["message"]
