"""Write Qwen3 safetensors weights (base or adapter-merged) as one GGUF file Ollama can import (T-3623, owner 15 Nov 2026).

Why: the installed Ollama (0.40.16, Windows) imports only GGUF (a LoRA adapter: "no longer supported"; safetensors: "MLX runtime
is not available", measured 15 Nov). The owner approved the ``gguf`` package from PyPI (0.19.0) for this, in the training venv
only. Every metadata key (architecture numbers, tokenizer, chat template) is copied from the production qwen3:8b GGUF, so only
the tensors differ. gguf-py 0.19.0 cannot quantise Q4_K / Q6_K (NotImplementedError), so the 2-D weights are written Q8_0 and
the norms F32: NOT the production Q4_K_M mix. Score a tuned file only against the base written the same way (``--base-only``).

    python pullback_lora_gguf.py --weights <safetensors folder> --like <production qwen3 GGUF> --out <file.gguf> --name <label>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LAYER = {"input_layernorm": "attn_norm", "post_attention_layernorm": "ffn_norm", "self_attn.q_proj": "attn_q",
         "self_attn.k_proj": "attn_k", "self_attn.v_proj": "attn_v", "self_attn.o_proj": "attn_output",
         "self_attn.q_norm": "attn_q_norm", "self_attn.k_norm": "attn_k_norm", "mlp.gate_proj": "ffn_gate",
         "mlp.up_proj": "ffn_up", "mlp.down_proj": "ffn_down"}
TOP = {"model.embed_tokens.weight": "token_embd.weight", "lm_head.weight": "output.weight", "model.norm.weight": "output_norm.weight"}
SKIP_KEYS = ("GGUF.", "general.file_type", "general.name")
FILE_TYPE_Q8_0 = 7   # llama.cpp LLAMA_FTYPE_MOSTLY_Q8_0


def gguf_name(hf: str) -> str:
    if hf in TOP:
        return TOP[hf]
    m = re.fullmatch(r"model\.layers\.(\d+)\.(.+)\.weight", hf)
    if not m or m.group(2) not in LAYER:
        raise KeyError(f"no GGUF name for {hf}")
    return f"blk.{m.group(1)}.{LAYER[m.group(2)]}.weight"


def write(weights: Path, like: Path, out: Path, name: str) -> dict:
    import numpy as np
    import torch
    from gguf import GGMLQuantizationType as T, GGUFReader, GGUFValueType as V, GGUFWriter, quants
    from safetensors.torch import load_file

    if out.exists():
        raise FileExistsError(f"{out} exists")
    ref = GGUFReader(str(like))
    expected = {t.name: [int(x) for x in t.shape] for t in ref.tensors}
    w = GGUFWriter(str(out), arch=str(ref.fields["general.architecture"].contents()), use_temp_file=True)
    for key, field in ref.fields.items():
        if key.startswith(SKIP_KEYS) or key == "general.architecture":
            continue
        vtype = field.types[0]
        w.add_key_value(key, field.contents(), vtype, sub_type=field.types[-1] if vtype == V.ARRAY else None)
    w.add_name(name)
    w.add_file_type(FILE_TYPE_Q8_0)
    seen = {}
    for shard in sorted(weights.glob("*.safetensors")):
        for hf, t in load_file(str(shard)).items():
            g = gguf_name(hf)
            a = t.to(torch.float32).numpy()
            if list(reversed(a.shape)) != expected.get(g):
                raise ValueError(f"{hf} -> {g}: shape {list(a.shape)} does not match the production file's {expected.get(g)}")
            if a.ndim == 2:
                w.add_tensor(g, quants.quantize(a, T.Q8_0), raw_dtype=T.Q8_0)
                seen[g] = "Q8_0"
            else:
                w.add_tensor(g, a.astype(np.float32))
                seen[g] = "F32"
    missing = sorted(set(expected) - set(seen))
    if missing:
        raise ValueError(f"tensors missing against the production file: {missing[:5]}")
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_tensors_to_file()
    w.close()
    return {"out": str(out), "tensors": len(seen), "types": {k: sum(1 for v in seen.values() if v == k) for k in set(seen.values())},
            "metadata_from": str(like), "bytes": out.stat().st_size, "label": name}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--weights", type=Path, required=True)
    p.add_argument("--like", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", required=True)
    a = p.parse_args(argv)
    print(json.dumps(write(a.weights, a.like, a.out, a.name), indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
