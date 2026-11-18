"""QLoRA training run for the pullback read (T-3623, owner 15 Nov 2026: fine-tuning allowed, off-market only, development data only).

Runs in its own training venv (``ai/requirements/lora-train.lock.txt``; torch, transformers, peft, bitsandbytes), never in the app's
venv, so it imports nothing of aiad and its heavy imports sit inside the functions. Input: the folder ``pullback_lora --export``
writes (``train.jsonl``, ``validation.jsonl``; the held-back split is never there) and the base model's full safetensors weights at a
recorded revision. Output: a NEW folder (refused when it exists; artifacts are immutable) with the best adapter by validation loss,
its checkpoints and ``manifest.json`` (every hyperparameter, the seed, versions, base revision, data hashes, train and validation
loss per evaluation, peak VRAM, step time, duration). Loss is on the answer tokens only. The prompt is the read's own prompt in
the base model's chat template with thinking off, the way the live read asks Ollama (``/api/chat``, ``think`` false).

Clock: ``--stop-before`` (an IST instant the caller takes from shared.session, the next change-freeze start) makes the run save a
checkpoint and stop before it; ``--resume`` continues from the newest checkpoint in the same folder after the freeze.

    python pullback_lora_train.py --data <export folder> --base <weights folder> --revision <sha> --out <new folder> [--smoke]
    python pullback_lora_train.py --merge <run folder> --base <weights folder> --out <new folder>   # adapter merged, bf16
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_words  # noqa: E402  T-3647: the run's lines in plain words (standard library only, beside this file)

TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
THINK_OFF = "<think>\n\n</think>\n\n"
NO_THINK = " /no_think"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rows(path: Path, limit: int | None) -> list[dict[str, Any]]:
    out = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if any(r.get("split") not in ("train", "validation") for r in out):
        raise ValueError(f"{path}: a row outside train / validation (the held-back split never enters training)")
    return out[:limit] if limit else out


def encode(tok: Any, row: dict[str, Any], max_length: int) -> dict[str, list[int]]:
    """Prompt tokens masked (-100), answer tokens and the end-of-turn learned. Refused when it would be cut."""
    user, answer = row["messages"][0], row["messages"][1]["content"]
    # Ollama's qwen3 template with think false appends " /no_think" to the last user turn: train on what the live read sends
    user = {"role": "user", "content": user["content"] + NO_THINK}
    prompt = tok.apply_chat_template([user],tokenize=False, add_generation_prompt=True, enable_thinking=False)
    if not prompt.endswith(THINK_OFF):
        raise ValueError("chat template: the prompt does not end in the empty think block (thinking off)")
    p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
    a_ids = tok(answer + "<|im_end|>\n", add_special_tokens=False)["input_ids"]
    ids = p_ids + a_ids
    if len(ids) > max_length:
        raise ValueError(f"{row['id']}: {len(ids)} tokens over max_length {max_length}")
    return {"input_ids": ids, "attention_mask": [1] * len(ids), "labels": [-100] * len(p_ids) + a_ids}


def versions() -> dict[str, str]:
    import importlib.metadata as md
    return {p: md.version(p) for p in ("torch", "transformers", "peft", "bitsandbytes", "accelerate", "datasets", "safetensors")}


def train(a: argparse.Namespace) -> dict[str, Any]:
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model
    from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, DataCollatorForSeq2Seq,
                              EarlyStoppingCallback, PrinterCallback, ProgressCallback, Trainer, TrainerCallback,
                              TrainingArguments, set_seed)

    out = Path(a.out)
    if out.exists() and not a.resume:
        raise FileExistsError(f"{out} exists: a run folder is written once (use --resume to continue a stopped run)")
    out.mkdir(parents=True, exist_ok=True)
    # T-3647: plain lines on the console and progress.txt; every raw number in debug.log
    say = train_words.Progress(out / "progress.txt", out / "debug.log", out.name)
    words = train_words.TrainerWords(say, every=a.eval_every, check_every=a.eval_every)
    random.seed(a.seed)
    set_seed(a.seed)
    stop_before = datetime.fromisoformat(a.stop_before) if a.stop_before else None
    if stop_before and datetime.now(timezone.utc) >= stop_before:
        raise SystemExit(f"refused: {a.stop_before} has passed (change freeze); resume after it")
    # Cap the caching allocator under the card's memory: uncapped, its reserve reached 16.2 GiB on the 12 GB card in the 15 Nov
    # pilot (spilled into shared memory, steps 8 s -> 24 s); capped, it frees cached blocks and retries before it grows past
    total = torch.cuda.get_device_properties(0).total_memory
    torch.cuda.set_per_process_memory_fraction(min(1.0, a.vram_cap_gib * 2**30 / total), 0)
    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=False)
    data = Path(a.data)
    enc = {s: [encode(tok, r, a.max_length) for r in rows(data / f"{s}.jsonl", lim)]
           for s, lim in (("train", a.limit_train), ("validation", a.limit_validation))}
    lengths = {s: {"n": len(v), "max_tokens": max(len(e["input_ids"]) for e in v),
                   "mean_tokens": round(sum(len(e["input_ids"]) for e in v) / len(v))} for s, v in enc.items()}
    say.raw({"tokens": lengths})
    say.line(f"{lengths['train']['n']} practice examples and {lengths['validation']['n']} check examples read "
             f"(longest {max(v['max_tokens'] for v in lengths.values())} tokens)")
    model = AutoModelForCausalLM.from_pretrained(
        a.base, trust_remote_code=False, use_safetensors=True, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                               bnb_4bit_compute_dtype=torch.bfloat16))
    # Not peft's prepare_model_for_kbit_training: it casts the unquantized embeddings and lm_head (2 x 1.2 GB in bf16) to fp32,
    # which spilled 4.8 GB past the 12 GB GPU into shared memory on 15 Nov (no step finished in 5 minutes)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model.config.use_cache = False
    loaded = round(torch.cuda.memory_allocated() / 2**30, 2)
    say.raw({"vram_after_load_gib": loaded})
    say.line(f"model loaded, {loaded:g} GB of graphics memory in use")
    lora = LoraConfig(r=a.r, lora_alpha=a.alpha, lora_dropout=a.dropout, target_modules=TARGETS, bias="none", task_type="CAUSAL_LM")
    model = get_peft_model(model, lora)
    timing: dict[str, Any] = {"steps": [], "stopped_for_clock": False}

    class Clock(TrainerCallback):
        def on_step_begin(self, args, state, control, **kw):
            timing["t0"] = time.monotonic()

        def on_step_end(self, args, state, control, **kw):
            timing["steps"].append(time.monotonic() - timing["t0"])
            if stop_before and datetime.now(timezone.utc) >= stop_before:
                timing["stopped_for_clock"] = True
                control.should_save = True
                control.should_training_stop = True
            if state.global_step % 5 == 0:
                say.raw({"step": state.global_step, "step_s": round(timing["steps"][-1], 2),
                         "vram_peak_gib": round(torch.cuda.max_memory_allocated() / 2**30, 2)})

        def on_log(self, args, state, control, logs=None, **kw):
            words.on_log(state.global_step, state.max_steps, dict(logs or {}), time.monotonic() - started)

    args = TrainingArguments(
        output_dir=str(out / "checkpoints"), seed=a.seed, data_seed=a.seed, num_train_epochs=a.epochs, max_steps=a.max_steps or -1,
        per_device_train_batch_size=1, per_device_eval_batch_size=1, gradient_accumulation_steps=a.accum,
        learning_rate=a.lr, lr_scheduler_type="cosine", warmup_steps=a.warmup, weight_decay=0.0, max_grad_norm=1.0,
        bf16=True, optim="paged_adamw_8bit", gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        eval_strategy="steps", eval_steps=a.eval_every, save_strategy="steps", save_steps=a.eval_every, save_total_limit=3,
        load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False,
        logging_steps=1, report_to=[], dataloader_num_workers=0, remove_unused_columns=False, disable_tqdm=True)
    callbacks = [Clock()] + ([EarlyStoppingCallback(early_stopping_patience=a.patience)] if a.patience else [])
    trainer = Trainer(model=model, args=args, train_dataset=Dataset.from_list(enc["train"]),
                      eval_dataset=Dataset.from_list(enc["validation"]),
                      data_collator=DataCollatorForSeq2Seq(tok, label_pad_token_id=-100, padding=True), callbacks=callbacks)
    for raw_printer in (PrinterCallback, ProgressCallback):   # T-3647: their dicts and bars were the owner's log
        trainer.remove_callback(raw_printer)
    torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    trainer.train(resume_from_checkpoint=True if a.resume else None)
    seconds = time.monotonic() - started
    words.finished(trainer.state.global_step, trainer.state.max_steps, seconds, clock=timing["stopped_for_clock"])
    history = trainer.state.log_history
    manifest = {
        "label": "EXPERIMENTAL tuned adapter (T-3623), not in production use", "created_utc": datetime.now(timezone.utc).isoformat(),
        "base_model": "Qwen/Qwen3-8B", "base_revision": a.revision, "base_files_sha256": {p.name: sha256(p) for p in sorted(Path(a.base).glob("*.safetensors"))},
        "data": {p.name: sha256(p) for p in sorted(data.glob("*.json*"))}, "tokens": lengths,
        "hyperparameters": {"method": "QLoRA nf4 double-quant, bf16 compute", "r": a.r, "alpha": a.alpha, "dropout": a.dropout,
                            "targets": TARGETS, "lr": a.lr, "scheduler": "cosine", "warmup_steps": a.warmup, "epochs": a.epochs,
                            "max_steps": a.max_steps, "batch": 1, "grad_accum": a.accum, "effective_batch": a.accum,
                            "max_length": a.max_length, "optimizer": "paged_adamw_8bit", "eval_every": a.eval_every,
                            "early_stopping_patience": a.patience, "vram_cap_gib": a.vram_cap_gib,"loss": "answer tokens only", "chat_template": "thinking off"},
        "seed": a.seed, "versions": versions(), "gpu": torch.cuda.get_device_name(0),
        "vram_peak_gib": round(torch.cuda.max_memory_allocated() / 2**30, 2),
        "vram_reserved_peak_gib": round(torch.cuda.max_memory_reserved() / 2**30, 2),
        "step_seconds_mean": round(sum(timing["steps"]) / len(timing["steps"]), 2) if timing["steps"] else None,
        "optimizer_steps": trainer.state.global_step, "train_seconds": round(seconds), "stopped_for_clock": timing["stopped_for_clock"],
        "best_checkpoint": trainer.state.best_model_checkpoint, "best_validation_loss": trainer.state.best_metric,
        "train_loss": [{"step": h["step"], "loss": h["loss"]} for h in history if "loss" in h],
        "validation_loss": [{"step": h["step"], "loss": h["eval_loss"]} for h in history if "eval_loss" in h],
        "held_back_read": False}
    if not timing["stopped_for_clock"]:
        trainer.model.save_pretrained(out / "adapter")
        tok.save_pretrained(out / "adapter")
        manifest["adapter_sha256"] = {p.name: sha256(p) for p in sorted((out / "adapter").iterdir()) if p.is_file()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def merge(a: argparse.Namespace) -> dict[str, Any]:
    """The adapter folded into the bf16 weights, one shard at a time (W += B A * alpha / r), saved as safetensors."""
    import shutil

    import torch
    from safetensors.torch import load_file, save_file

    run, out = Path(a.merge), Path(a.out)
    if out.exists():
        raise FileExistsError(f"{out} exists")
    out.mkdir(parents=True)
    cfg = json.loads((run / "adapter" / "adapter_config.json").read_text())
    scale = cfg["lora_alpha"] / cfg["r"]
    lora = load_file(str(run / "adapter" / "adapter_model.safetensors"))
    pairs: dict[str, dict[str, Any]] = {}
    for k, v in lora.items():   # base_model.model.<name>.lora_A.weight -> <name>.weight
        name = k.removeprefix("base_model.model.").replace(".lora_A.weight", ".weight").replace(".lora_B.weight", ".weight")
        pairs.setdefault(name, {})["A" if ".lora_A." in k else "B"] = v.to(torch.float32)
    done = 0
    for shard in sorted(Path(a.base).glob("*.safetensors")):
        tensors = load_file(str(shard))
        for name, w in tensors.items():
            if name in pairs:
                p = pairs[name]
                tensors[name] = (w.to(torch.float32) + (p["B"] @ p["A"]) * scale).to(w.dtype)
                done += 1
        save_file(tensors, str(out / shard.name), metadata={"format": "pt"})
    if done != len(pairs):
        raise RuntimeError(f"merged {done} of {len(pairs)} adapted weights")
    for f in Path(a.base).iterdir():
        if f.suffix != ".safetensors" and f.is_file() and f.name not in ("README.md",):
            shutil.copy2(f, out / f.name)
    info = {"merged_weights": done, "scale": scale, "from_run": str(run), "label": "EXPERIMENTAL merged weights (T-3623)"}
    (out / "merge.json").write_text(json.dumps(info, indent=1))
    return info


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data")
    p.add_argument("--base", required=True)
    p.add_argument("--revision")
    p.add_argument("--out", required=True)
    p.add_argument("--merge", help="a finished run folder: merge its adapter into the base weights")
    p.add_argument("--seed", type=int, default=3623)
    p.add_argument("--r", type=int, default=16)
    p.add_argument("--alpha", type=int, default=32)
    p.add_argument("--dropout", type=float, default=0.05)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--epochs", type=float, default=2)
    p.add_argument("--max-steps", type=int, default=0)
    p.add_argument("--accum", type=int, default=4)
    p.add_argument("--warmup", type=int, default=6)
    p.add_argument("--max-length", type=int, default=3072)
    p.add_argument("--eval-every", type=int, default=10)
    p.add_argument("--patience", type=int, default=2)
    p.add_argument("--limit-train", type=int)
    p.add_argument("--limit-validation", type=int)
    p.add_argument("--stop-before", help="ISO instant with offset (the next change-freeze start, from shared.session)")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--vram-cap-gib", type=float, default=10.5, help="the most GPU memory this run may reserve")
    a = p.parse_args(argv)
    if a.merge:
        info = merge(a)   # its numbers are in merge.json beside the weights
        print(f"merged {info['merged_weights']} adapted weights into the base model (scale {info['scale']:g}); "
              f"written to {a.out}", flush=True)
        return 0
    if not (a.data and a.revision):
        p.error("--data and --revision are needed to train")
    m = train(a)   # the run's own plain lines are already said; its numbers are in manifest.json
    print(summary_line(m, a.out), flush=True)
    return 0 if math.isfinite(m["best_validation_loss"] or float("nan")) else 1


def summary_line(m: dict[str, Any], out: str) -> str:
    """T-3647: the run's closing line in words (manifest.json keeps every number)."""
    best = m.get("best_validation_loss")
    best_text = f"best check error {train_words.error_text(best)}" if best is not None else "no practice check made"
    step_s = m.get("step_seconds_mean")
    return (f"training run {Path(out).name}: {m['optimizer_steps']} steps in {round(m['train_seconds'] / 60)} min"
            f"{f' ({step_s:g} s a step)' if step_s is not None else ''}, {best_text}, peak graphics memory "
            f"{m['vram_peak_gib']:g} GB{', stopped before the change freeze' if m.get('stopped_for_clock') else ''}; "
            f"details in {Path(out) / 'manifest.json'}")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
