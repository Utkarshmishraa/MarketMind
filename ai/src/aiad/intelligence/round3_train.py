"""Round-3 QLoRA runs of both tracks (T-3623, owner 15 Nov 2026 night plan). Off-market, development data only, EXPERIMENTAL.

Runs in the training venv (torch, transformers, peft, bitsandbytes), never the app's: it imports nothing of aiad except the
standard-library ``round3_metrics`` and ``train_words`` beside it. Data: a ``round3_data`` folder (train / panel / audit). The
prompt is the read's own prompt in the base model's chat template, thinking off (``pullback_lora_train``'s way); the loss is on
the answer tokens only.

Track A (explainer): plain answer-token loss; the adapter is saved at each checkpoint step and at the end.
Track B (classifier): the answer's FIRST token is the one-token label H or F (checked to be one token each, and to come out
as that single token after the prompt). Its cross-entropy is weighted ``--verdict-weight`` (x ``--hold-weight`` on an H row)
and logged apart from the reasons' cross-entropy. At every checkpoint step (25 / 50 / 100 / 200 / 400 / end; step 0 = the
base model) P(hold) = softmax over the H and F logits of the next token after the prompt, from one forward pass in batches,
is scored on the dev panel; the audit is scored only at ``--audit-steps``. Every run writes plain-words progress lines
(``progress.txt`` and the console), the raw numbers to ``debug.log``, and its results file for the AI page
(``--results``).

    python round3_train.py --track B --data <dir> --base <weights> --revision <sha> --out <new run dir> --name "run D" ...
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import round3_metrics  # noqa: E402
import train_words  # noqa: E402

TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
THINK_OFF = "<think>\n\n</think>\n\n"
NO_THINK = " /no_think"
CHECKPOINTS = (50, 100, 200, 350, 470)   # owner review 15 Nov night
END = "<|im_end|>\n"


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def prompt_ids(tok: Any, user: str) -> list[int]:
    p = tok.apply_chat_template([{"role": "user", "content": user + NO_THINK}], tokenize=False, add_generation_prompt=True,
                                enable_thinking=False)
    if not p.endswith(THINK_OFF):
        raise ValueError("chat template: the prompt does not end in the empty think block (thinking off)")
    return tok(p, add_special_tokens=False)["input_ids"]


def label_ids(tok: Any) -> dict[str, int]:
    """H and F: each must be exactly one token, and the same token the model writes first after the prompt."""
    out = {}
    for s in ("H", "F"):
        ids = tok(s, add_special_tokens=False)["input_ids"]
        if len(ids) != 1 or tok.decode(ids) != s:
            raise ValueError(f"label {s!r} is not one token: {ids}")
        out[s] = ids[0]
    if out["H"] == out["F"]:
        raise ValueError("H and F share a token")
    return out


def encode(tok: Any, row: dict[str, Any], track: str, labels: dict[str, int]) -> dict[str, Any]:
    p = prompt_ids(tok, row["messages"][0]["content"])
    answer = row["messages"][1]["content"]
    if track == "B":
        head, rest = answer[0], answer[1:]
        a = [labels[head]] + tok(rest + END, add_special_tokens=False)["input_ids"]
    else:
        a = tok(answer + END, add_special_tokens=False)["input_ids"]
    return {"ids": p + a, "answer_len": len(a), "hold": bool(row.get("positive"))}


def lr_at(step: int, total: int, warmup: int, peak: float) -> float:
    if step < warmup:
        return peak * (step + 1) / warmup
    return peak * 0.5 * (1 + math.cos(math.pi * min(1.0, (step - warmup) / max(1, total - warmup))))


def p_hold(model: Any, tok: Any, rows: list[dict[str, Any]], labels: dict[str, int], batch: int) -> dict[str, float]:
    """P(hold) per row: softmax over the H and F logits of the first answer token, one forward pass, left-padded batches."""
    import torch
    out: dict[str, float] = {}
    model.eval()
    enc = [(r["id"], prompt_ids(tok, r["messages"][0]["content"])) for r in rows]
    enc.sort(key=lambda e: len(e[1]))
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    with torch.no_grad():
        for k in range(0, len(enc), batch):
            chunk = enc[k:k + batch]
            n = max(len(e[1]) for e in chunk)
            ids = torch.tensor([[pad] * (n - len(e[1])) + e[1] for e in chunk], device="cuda")
            mask = torch.tensor([[0] * (n - len(e[1])) + [1] * len(e[1]) for e in chunk], device="cuda")
            pos = (mask.cumsum(-1) - 1).clamp(min=0)
            logits = model(input_ids=ids, attention_mask=mask, position_ids=pos, logits_to_keep=1).logits[:, -1, :].float()
            two = torch.stack([logits[:, labels["H"]], logits[:, labels["F"]]], -1).softmax(-1)[:, 0]
            for (rid, _), v in zip(chunk, two.tolist()):
                out[rid] = v
    model.train()
    return out


def score(rows: list[dict[str, Any]], ps: dict[str, float]) -> dict[str, Any]:
    readers = {"model": ps, **round3_metrics.fixed_readers(rows)}
    return round3_metrics.table(rows, readers)


def score_parts(rows: list[dict[str, Any]], ps: dict[str, float]) -> dict[str, Any]:
    """The panel over-samples hard cases: the natural-mix estimate (its representative group) apart from the hard groups,
    and the date-clustered paired bootstrap of the model against the numeric reader."""
    out: dict[str, Any] = {"all": score(rows, ps)}
    for name, keep in (("natural_mix", lambda r: r.get("group") == "representative"),
                       ("hard", lambda r: r.get("group") not in (None, "representative"))):
        part = [r for r in rows if keep(r)]
        if part:
            out[name] = score(part, ps)["overall"]
    out["vs_numeric"] = round3_metrics.paired([ps[r["id"]] for r in rows], [float(r["numeric_p"]) for r in rows],
                                              [bool(r["positive"]) for r in rows], [r["date"] for r in rows])
    return out


def stalled(checkpoints: list[dict[str, Any]], patience: int) -> bool:
    """True after ``patience`` evaluations in a row with no gain on the best so far (outcome metrics, never the loss)."""
    keys = [round3_metrics.rank_key(c["panel"]) for c in checkpoints if c["step"] and "panel" in c]
    if not patience or len(keys) <= patience:
        return False
    best_before = min(keys[:-patience])
    return all(k >= best_before for k in keys[-patience:])


def run(a: argparse.Namespace) -> dict[str, Any]:
    import bitsandbytes as bnb
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    out = Path(a.out)
    if out.exists():
        raise FileExistsError(f"{out} exists: a run folder is written once")
    out.mkdir(parents=True)
    say = train_words.Progress(out / "progress.txt", out / "debug.log", a.name)
    random.seed(a.seed)
    torch.manual_seed(a.seed)
    stop_before = datetime.fromisoformat(a.stop_before) if a.stop_before else None
    total_mem = torch.cuda.get_device_properties(0).total_memory
    torch.cuda.set_per_process_memory_fraction(min(1.0, a.vram_cap_gib * 2**30 / total_mem), 0)
    tok = AutoTokenizer.from_pretrained(a.base)
    tok.padding_side = "left"
    labels = label_ids(tok) if a.track == "B" else {}
    data = Path(a.data)
    train_rows = read(data / "train.jsonl")
    panel, audit = read(data / "panel.jsonl"), read(data / "audit.jsonl")
    enc = [encode(tok, r, a.track, labels) for r in train_rows]
    if a.track == "B":   # the label must be the token right after the prompt, as scoring reads it
        e0 = enc[0]
        first = e0["ids"][len(e0["ids"]) - e0["answer_len"]]
        if tok.decode([first]) not in ("H", "F"):
            raise ValueError("the label is not the first answer token")
    say.raw({"labels": labels, "train_rows": len(enc), "max_tokens": max(len(e["ids"]) for e in enc)})
    model = AutoModelForCausalLM.from_pretrained(
        a.base, use_safetensors=True, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                               bnb_4bit_compute_dtype=torch.bfloat16))
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(r=a.r, lora_alpha=a.alpha or 2 * a.r, lora_dropout=0.05, target_modules=TARGETS, bias="none",
                                             task_type="CAUSAL_LM"))
    params = [p for p in model.parameters() if p.requires_grad]
    opt = bnb.optim.PagedAdamW8bit(params, lr=a.lr, weight_decay=0.0)
    order = list(range(len(enc)))
    random.Random(a.seed).shuffle(order)
    total = a.max_steps or max(1, int(len(order) * a.epochs) // a.accum)
    checkpoints = sorted({s for s in (a.checkpoints or CHECKPOINTS) if s < total} | {total})
    results: dict[str, Any] = {"run": a.name, "track": a.track, "label": "AI round 3 (T-3623), EXPERIMENTAL, not in production use",
                               "created_utc": datetime.now(timezone.utc).isoformat(), "base_model": "Qwen/Qwen3-8B",
                               "base_revision": a.revision,
                               "settings": {"r": a.r, "alpha": a.alpha or 2 * a.r, "lr": a.lr, "epochs": a.epochs, "grad_accum": a.accum,
                                            "verdict_weight": a.verdict_weight, "hold_weight": a.hold_weight, "warmup": a.warmup,
                                            "seed": a.seed, "max_steps": a.max_steps, "patience": a.patience, "method": "QLoRA nf4, answer tokens only, thinking off"},
                               "data": json.loads((data / "data_manifest.json").read_text()), "steps_total": total,
                               "checkpoints": [], "loss": [], "stopped_for_clock": False}
    started = time.monotonic()

    def checkpoint(step: int) -> None:
        entry: dict[str, Any] = {"step": step}
        if step:
            model.save_pretrained(out / f"step-{step}")
        if a.track == "B":
            ps = p_hold(model, tok, panel, labels, a.batch)
            (out / f"panel.step-{step}.jsonl").write_text("".join(json.dumps({"id": k, "p_hold": v}) + "\n" for k, v in ps.items()))
            parts = score_parts(panel, ps)
            entry["panel"] = parts.pop("all")
            entry["panel_parts"] = parts
            if step in a.audit_steps:
                pa = p_hold(model, tok, audit, labels, a.batch)
                (out / f"audit.step-{step}.jsonl").write_text("".join(json.dumps({"id": k, "p_hold": v}) + "\n" for k, v in pa.items()))
                entry["audit"] = score(audit, pa)
                entry["audit_vs_numeric"] = score_parts(audit, pa)["vs_numeric"]
            o = entry["panel"]["overall"]["model"]
            say.line(f"practice check at step {step}: right {o['right']} of {o['n']} ({round(100 * o['accuracy'])} %), "
                     f"balanced {round(100 * (o['balanced_accuracy'] or 0))} %, Brier {o['brier']:.3f} "
                     f"(numeric {entry['panel']['overall']['numeric reader']['brier']:.3f})")
        results["checkpoints"].append(entry)
        (Path(a.results)).write_text(json.dumps(results, indent=1), encoding="utf-8")

    if a.track == "B" and a.score_base:
        checkpoint(0)
    model.train()
    step, micro, sums = 0, 0, {"verdict": [], "reasons": [], "loss": []}
    vw, hw = a.verdict_weight, a.hold_weight
    for idx in [order[i % len(order)] for i in range(total * a.accum)]:
        e = enc[idx]
        ids = torch.tensor([e["ids"]], device="cuda")
        k = e["answer_len"]
        logits = model(input_ids=ids, logits_to_keep=k + 1).logits[0, :-1].float()
        target = ids[0, -k:]
        ce = torch.nn.functional.cross_entropy(logits, target, reduction="none")
        w = torch.ones_like(ce)
        if a.track == "B":
            w[0] = vw * (hw if e["hold"] else 1.0)
            sums["verdict"].append(ce[0].item())
            sums["reasons"].append(ce[1:].mean().item())
        loss = (ce * w).sum() / k
        sums["loss"].append(ce.mean().item())
        (loss / a.accum).backward()
        micro += 1
        if micro % a.accum:
            continue
        for g in opt.param_groups:
            g["lr"] = lr_at(step, total, a.warmup, a.lr)
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)
        step += 1
        if step % 10 == 0 or step == total:
            last = lambda v: sum(v[-40:]) / max(1, len(v[-40:]))  # noqa: E731
            point = {"step": step, "loss": round(last(sums["loss"]), 4)}
            if a.track == "B":
                point.update(verdict_ce=round(last(sums["verdict"]), 4), reasons_ce=round(last(sums["reasons"]), 4))
            results["loss"].append(point)
            nxt = next((c for c in checkpoints if c > step), None)
            say.step(step, total, time.monotonic() - started, point, nxt)
            say.raw({**point, "lr": lr_at(step, total, a.warmup, a.lr), "vram_peak_gib": round(torch.cuda.max_memory_allocated() / 2**30, 2)})
        if step in checkpoints:
            checkpoint(step)
            if a.track == "B" and stalled(results["checkpoints"], a.patience):
                results["stopped_no_gain"] = step
                say.line(f"stopped at step {step}: {a.patience} practice checks in a row without a gain")
                break
        if stop_before and datetime.now(timezone.utc) >= stop_before:
            results["stopped_for_clock"] = True
            if step not in checkpoints:
                checkpoint(step)
            say.line(f"stopped at step {step} before the morning deadline; saved")
            break
        if step >= total:
            break
    results["train_seconds"] = round(time.monotonic() - started)
    results["vram_peak_gib"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
    if a.track == "B":
        best = min((c for c in results["checkpoints"] if c["step"]), key=lambda c: round3_metrics.rank_key(c["panel"]))
        results["best_step"] = best["step"]
        o = best["panel"]["overall"]["model"]
        say.line(f"finished: best practice check at step {best['step']}, Brier {o['brier']:.3f}, balanced "
                 f"{round(100 * (o['balanced_accuracy'] or 0))} %")
    else:
        say.line(f"finished: {step} steps in {round(results['train_seconds'] / 60)} min")
    Path(a.results).write_text(json.dumps(results, indent=1), encoding="utf-8")
    return results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--track", choices=["A", "B"], required=True)
    p.add_argument("--name", required=True, help="plain name for the progress lines, e.g. 'Track B run D'")
    p.add_argument("--data", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--results", required=True, help="the run's results file for the AI page (local-data/models/eval/...)")
    p.add_argument("--seed", type=int, default=3623)
    p.add_argument("--r", type=int, default=16)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--epochs", type=float, default=1.0)
    p.add_argument("--max-steps", type=int, default=0, help="optimizer steps (overrides --epochs)")
    p.add_argument("--patience", type=int, default=2, help="Track B: stop after this many checks in a row without a gain")
    p.add_argument("--checkpoints", type=int, nargs="*", help="practice-check steps (default CHECKPOINTS); owner 15 Nov night: "
                   "25 50 100 under a 100-step cap")
    p.add_argument("--alpha", type=int, default=0, help="LoRA alpha (0 = 2 x r)")
    p.add_argument("--accum", type=int, default=4)
    p.add_argument("--warmup", type=int, default=20)
    p.add_argument("--verdict-weight", type=float, default=1.0)
    p.add_argument("--hold-weight", type=float, default=1.0)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--score-base", action="store_true", help="score the untuned base model first (step 0)")
    p.add_argument("--audit-steps", type=int, nargs="*", default=[])
    p.add_argument("--stop-before", help="ISO instant with offset: save and stop before it (the morning GPU deadline)")
    p.add_argument("--vram-cap-gib", type=float, default=10.5)
    a = p.parse_args(argv)
    run(a)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
