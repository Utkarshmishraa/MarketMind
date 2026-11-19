"""T-3623 (owner 15 Nov 2026): the QLoRA run's data path. Old code: ``pullback_lora`` had only a dry-run slice, no full export, and
no training script existed. The export writes every train and validation example and never the held-back split; the training
script refuses a held-back row, masks the prompt from the loss and trains on the prompt the live read sends (thinking off)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from aiad.intelligence import pullback_lora, pullback_lora_train


def test_the_export_writes_train_and_validation_only(tmp_path):
    manifest = pullback_lora.export(tmp_path)
    assert manifest["rows"] == {"train": 240, "validation": 160} and manifest["held_back_written"] is False
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data_manifest.json", "train.jsonl", "validation.jsonl"]
    rows = pullback_lora_train.rows(tmp_path / "validation.jsonl", None)
    assert len(rows) == 160 and {r["split"] for r in rows} == {"validation"}
    assert all(not r["errors"] and r["messages"][1]["role"] == "assistant" for r in rows)


def test_the_shared_test_knowledge_store_never_lives_in_a_tests_own_folder(tmp_path):
    """T-4135: conftest's per-test knowledge store sits outside tmp_path, so a store opened by any code (or by a
    background thread of an earlier test, e.g. test_t3207's queued pullback read looking up news) never lands among the
    files a test lists, as it did in the export test under the gate's load."""
    store = Path(os.environ["AIAD_KNOWLEDGE_DB"])
    assert tmp_path not in store.parents and store.parent.name.startswith("knowledge")


def test_a_held_back_row_is_refused_by_the_training_script(tmp_path):
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps({"id": "x", "split": "held_back", "messages": []}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="held-back"):
        pullback_lora_train.rows(path, None)


class FakeTok:
    """Qwen3's template with thinking off, one token per character."""

    def apply_chat_template(self, msgs, tokenize, add_generation_prompt, enable_thinking):
        assert not tokenize and add_generation_prompt and enable_thinking is False
        return f"<|im_start|>user\n{msgs[0]['content']}<|im_end|>\n<|im_start|>assistant\n" + pullback_lora_train.THINK_OFF

    def __call__(self, text, add_special_tokens):
        return {"input_ids": [ord(c) for c in text]}


def test_encode_masks_the_prompt_and_sends_no_think_like_ollama():
    row = {"id": "r", "messages": [{"role": "user", "content": "facts"}, {"role": "assistant", "content": '{"read":"FAILING"}'}]}
    enc = pullback_lora_train.encode(FakeTok(), row, 4096)
    text = "".join(chr(i) for i in enc["input_ids"])
    assert "facts /no_think<|im_end|>" in text and text.endswith('{"read":"FAILING"}<|im_end|>\n')
    learned = "".join(chr(i) for i, lab in zip(enc["input_ids"], enc["labels"]) if lab != -100)
    assert learned == '{"read":"FAILING"}<|im_end|>\n'
    with pytest.raises(ValueError, match="over max_length"):
        pullback_lora_train.encode(FakeTok(), row, 10)
