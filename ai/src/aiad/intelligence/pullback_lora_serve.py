"""An Ollama-shaped stand-in that answers with the base model and, optionally, a tuned adapter (T-3623). Evaluation only.

Why: the installed Ollama (0.40.16 on Windows, measured 15 Nov 2026) imports neither a LoRA adapter ("no longer supported") nor
safetensors weights ("MLX runtime is not available"), so a tuned model cannot be scored through Ollama without a GGUF converter.
This server lets the REAL read path (aiad runner, prompt, grounding checks, scoring) score the base model and the tuned adapter
under the same conditions: the same 4-bit nf4 base, greedy decoding (the read asks temperature 0), the prompt the way Ollama's
qwen3 template sends it with ``think`` false. It binds 127.0.0.1 only, serves one model, and is never a production model.

Runs in the training venv (``ai/requirements/lora-train.lock.txt``); imports nothing of aiad.

    python pullback_lora_serve.py --base <weights folder> --tag <name> [--adapter <run folder>/adapter] [--port 11436]
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

NO_THINK = " /no_think"


def load(base: str, adapter: str | None) -> tuple[Any, Any]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    tok = AutoTokenizer.from_pretrained(base, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(
        base, trust_remote_code=False, use_safetensors=True, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                               bnb_4bit_compute_dtype=torch.bfloat16))
    if adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    return tok, model


def prompt_of(tok: Any, messages: list[dict[str, str]], think: bool) -> str:
    """Ollama's qwen3 template: with ``think`` set false the last user turn ends ' /no_think' and the answer starts after an
    empty think block (the HF template's enable_thinking=False writes the same block)."""
    msgs = [dict(m) for m in messages]
    last = max(i for i, m in enumerate(msgs) if m["role"] == "user")
    msgs[last]["content"] += "" if think else NO_THINK
    return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=think)


def make_handler(tok: Any, model: Any, tag: str, size: int) -> type[BaseHTTPRequestHandler]:
    import torch
    lock = threading.Lock()
    entry = {"name": tag, "model": tag, "size": size, "size_vram": size, "digest": tag,
             "details": {"family": "qwen3", "parameter_size": "8.2B", "quantization_level": "nf4", "format": "safetensors"}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # one line per request is noise at 640 requests
            return

        def reply(self, code: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            routes = {"/api/version": {"version": "lora-eval-shim"}, "/api/tags": {"models": [entry]}, "/api/ps": {"models": [entry]}}
            self.reply(200, routes[self.path]) if self.path in routes else self.reply(404, {"error": "not found"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path != "/api/chat" or body.get("stream"):
                self.reply(404, {"error": "only non-streaming /api/chat"})
                return
            started = time.monotonic()
            text = prompt_of(tok, body["messages"], bool(body.get("think")))
            ids = tok(text, return_tensors="pt", add_special_tokens=False).to(model.device)
            limit = int((body.get("options") or {}).get("num_predict") or 512)
            with lock, torch.no_grad():
                out = model.generate(**ids, max_new_tokens=limit, do_sample=False, pad_token_id=tok.eos_token_id)
            new = out[0][ids["input_ids"].shape[1]:]
            content = tok.decode(new, skip_special_tokens=True)
            took = time.monotonic() - started
            self.reply(200, {"model": tag, "message": {"role": "assistant", "content": content}, "done": True,
                             "done_reason": "length" if len(new) >= limit else "stop", "prompt_eval_count": ids["input_ids"].shape[1],
                             "eval_count": len(new), "total_duration": int(took * 1e9), "eval_duration": int(took * 1e9),
                             "load_duration": 0})

    return Handler


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", required=True)
    p.add_argument("--adapter")
    p.add_argument("--tag", required=True)
    p.add_argument("--port", type=int, default=11436)
    a = p.parse_args(argv)
    import torch
    tok, model = load(a.base, a.adapter)
    size = torch.cuda.memory_allocated()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(tok, model, a.tag, size))
    print(json.dumps({"serving": a.tag, "port": a.port, "vram_gib": round(size / 2**30, 2)}), flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
