"""The provider's token stream (kept for Ask MarketMind's streaming, T-2458) and the router's explicit model choice
(decide_model, used by the analysis runner). T-2458: the old browser chat (POST /v1/chat) and its stream_chat /
trim_history are deleted."""
import json

import httpx
import pytest

from aiad.core.chat import decide_model
from aiad.core.router import PrivacyMode, TaskProfile
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import discover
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


PROFILE = TaskProfile(category="chat", validation_available=False, privacy_mode=PrivacyMode.LOCAL_ONLY)


def registry_of(transport, model=None):
    return build_registry(discover(transport=transport, include_gguf=True, preferred_tags=(model,) if model else ()))


def test_explicit_model_is_used_and_reported(conn):
    d = decide_model("llama3.1:8b", PROFILE, registry_of(two_models_handler(), "llama3.1:8b"), snap(12), conn)
    assert d.action == "run_local" and d.model_id == "llama3.1:8b" and "chosen by you" in d.reason


def test_auto_mode_prefers_qwen_when_nothing_is_loaded(conn):
    d = decide_model(None, PROFILE, registry_of(two_models_handler()), snap(12), conn)
    assert d.model_id == "qwen3:8b"   # preferred family wins over the smaller llama


@pytest.mark.parametrize(("model", "needle"), [
    ("does-not-exist:1b", "not installed"),
    ("nomic-embed-text:v1.5", "not a chat model"),
    ("gpt-oss:120b-cloud", "not a verified local model"),
])
def test_explicit_model_is_refused_when_missing_non_chat_or_cloud(conn, model, needle):
    cloud = [{"name": "gpt-oss:120b-cloud", "digest": "dc", "size": 1, "details": {}}]
    d = decide_model(model, PROFILE, registry_of(two_models_handler(cloud), model), snap(12), conn)
    assert d.action == "blocked" and needle in d.reason


def test_explicit_model_still_obeys_resource_safety(conn):
    huge = [{"name": "huge:70b", "digest": "dh", "size": 40 * 1024**3, "details": {}}]
    d = decide_model("huge:70b", PROFILE, registry_of(two_models_handler(huge), "huge:70b"),
                     snap(6, ram_gb=16, ram_free_gb=12), conn)
    assert d.action == "blocked" and "needs ~" in d.reason
