"""Round-3 scoring and generation with a saved adapter (T-3623, owner 15 Nov 2026 night plan). Training venv only.

``score`` (Track B): P(hold) of every row from one forward pass (``round3_train.p_hold``) for the base model or a checkpoint
adapter; writes the per-row file and the metric table against the numeric reader, the base rate and FAILS every time.
``generate`` (Track A): greedy explanations in left-padded batches, the answer's token cap from the prompt, one JSON line per
row, appended as it comes (a stopped run resumes); ``explainer_check score`` scores them.

    python round3_infer.py score --base <weights> --adapter <dir|base> --rows <file> --out <stem> --name "audit, run D step 200"
    python round3_infer.py generate --base <weights> --adapter <dir> --rows <file> [<file> ...] --out <answers.jsonl>
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import round3_train  # noqa: E402
import train_words  # noqa: E402


def load(base: str, adapter: str | None) -> tuple[Any, Any]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    tok = AutoTokenizer.from_pretrained(base)
    tok.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(
        base, use_safetensors=True, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                               bnb_4bit_compute_dtype=torch.bfloat16))
    if adapter and adapter != "base":
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    return model, tok


def generate(model: Any, tok: Any, rows: list[dict[str, Any]], out: Path, batch: int, max_new: int, say: train_words.Progress,
             stop_before: datetime | None) -> int:
    import torch
    done = {json.loads(x)["id"] for x in out.read_text(encoding="utf-8").splitlines() if x.strip()} if out.exists() else set()
    todo = [r for r in rows if r["id"] not in done]
    enc = sorted(((r["id"], round3_train.prompt_ids(tok, r["messages"][0]["content"])) for r in todo), key=lambda e: len(e[1]))
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    started, made = time.monotonic(), 0
    with out.open("a", encoding="utf-8") as f, torch.no_grad():
        for k in range(0, len(enc), batch):
            if stop_before and datetime.now(timezone.utc) >= stop_before:
                say.line(f"stopped before the morning deadline after {made} of {len(enc)} explanations")
                break
            chunk = enc[k:k + batch]
            n = max(len(e[1]) for e in chunk)
            ids = torch.tensor([[pad] * (n - len(e[1])) + e[1] for e in chunk], device="cuda")
            mask = torch.tensor([[0] * (n - len(e[1])) + [1] * len(e[1]) for e in chunk], device="cuda")
            gen = model.generate(input_ids=ids, attention_mask=mask, max_new_tokens=max_new, do_sample=False, pad_token_id=pad)
            for (rid, _), g in zip(chunk, gen[:, n:].tolist()):
                f.write(json.dumps({"id": rid, "content": tok.decode(g, skip_special_tokens=True)}) + "\n")
            f.flush()
            made += len(chunk)
            el = time.monotonic() - started
            say.line(f"{made + len(done)} of {len(rows)} explanations written, about {round(el / made * (len(enc) - made) / 60)} min left")
    return made


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cmd", choices=["score", "generate"])
    p.add_argument("--base", required=True)
    p.add_argument("--adapter", required=True)
    p.add_argument("--rows", type=Path, nargs="+", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", default="scoring")
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--max-new", type=int, default=260)
    p.add_argument("--limit", type=int)
    p.add_argument("--stop-before")
    a = p.parse_args(argv)
    rows = [r for f in a.rows for r in round3_train.read(f)]
    rows = rows[: a.limit] if a.limit else rows
    say = train_words.Progress(a.out.with_suffix(".progress.txt"), a.out.with_suffix(".debug.log"), a.name)
    stop = datetime.fromisoformat(a.stop_before) if a.stop_before else None
    model, tok = load(a.base, a.adapter)
    if a.cmd == "generate":
        generate(model, tok, rows, a.out, a.batch, a.max_new, say, stop)
        return 0
    labels = round3_train.label_ids(tok)
    ps = round3_train.p_hold(model, tok, rows, labels, a.batch)
    a.out.with_suffix(".jsonl").write_text("".join(json.dumps({"id": k, "p_hold": v}) + "\n" for k, v in ps.items()))
    parts = round3_train.score_parts(rows, ps)
    table = parts.pop("all")
    a.out.with_suffix(".json").write_text(json.dumps({"name": a.name, "adapter": a.adapter, "rows": len(rows), "table": table,
                                                      **parts}, indent=1))
    o = table["overall"]["model"]
    say.line(f"right {o['right']} of {o['n']} ({round(100 * o['accuracy'])} %), balanced {round(100 * (o['balanced_accuracy'] or 0))} %, "
             f"Brier {o['brier']:.3f}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
