"""Measure frozen DPO checkpoints on the same held-out pairs, in CPU BF16."""

import argparse
import json
import random
import re
from collections import defaultdict
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from challenge.evaluate_hf import render_prompt, write_json
from challenge.models import read_rows, sha256

CHECKPOINTS = ("checkpoint-10", "checkpoint-40", "checkpoint-100", "checkpoint-150", "checkpoint-300", "final")


def validation_pairs(run):
    rows = {(row["task_id"], row["sample_index"]): row for row in read_rows(run / "responses.jsonl")}
    grouped = defaultdict(dict)
    for label in read_rows(run / "scores/verifier-11/labels.jsonl"):
        if label["status"] in {"correct", "numeric"}:
            grouped[label["family"], label["task_id"]].setdefault(
                label["status"], rows[label["task_id"], label["sample_index"]])
    families = defaultdict(list)
    for (family, task_id), pair in sorted(grouped.items()):
        if set(pair) == {"correct", "numeric"}:
            families[family].append((task_id, pair))
    rng = random.Random(7305)
    return [(family, task_id, pair) for family, candidates in sorted(families.items())
            for task_id, pair in rng.sample(candidates, 2)]


@torch.inference_mode()
def logprob(model, tokens, prefix_len):
    labels = torch.tensor(tokens[prefix_len:])
    logits = model(torch.tensor([tokens]), use_cache=False).logits[0, prefix_len - 1:-1].float()
    selected = logits.gather(1, labels[:, None]).squeeze(1)
    return (selected - logits.logsumexp(dim=-1)).sum().item()


def probe(root, out, config_path):
    config = json.loads(config_path.read_text())
    revision = config["revision"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("se requiere un commit inmutable del modelo")
    tokenizer = AutoTokenizer.from_pretrained(config["model"], revision=revision, local_files_only=True)
    control = root / "validation/control"
    pairs = validation_pairs(control)
    inputs = []
    for family, task_id, pair in pairs:
        for label, row in pair.items():
            prompt = render_prompt(tokenizer, row["prompt"])
            prefix = tokenizer.encode(prompt, add_special_tokens=False)
            full = tokenizer.encode(prompt + row["completion"], add_special_tokens=False)
            if full[:len(prefix)] != prefix:
                raise ValueError(f"tokenización cruza frontera en {task_id}")
            inputs.append((family, task_id, label, row["sample_index"], [*full, tokenizer.eos_token_id], len(prefix)))
    base = AutoModelForCausalLM.from_pretrained(
        config["model"], dtype=torch.bfloat16, device_map="cpu", revision=revision, local_files_only=True).eval()
    run = root / "runs/dpo"
    policy = PeftModel.from_pretrained(base, run / CHECKPOINTS[0], adapter_name=CHECKPOINTS[0]).eval()

    def measure():
        return [{"family": family, "task_id": task_id, "label": label, "sample_index": index,
                 "logp": logprob(policy, tokens, prefix_len)}
                for family, task_id, label, index, tokens, prefix_len in inputs]

    with policy.disable_adapter():
        results = {"base": measure()}
    for checkpoint in CHECKPOINTS:
        if checkpoint != CHECKPOINTS[0]:
            policy.load_adapter(run / checkpoint, adapter_name=checkpoint)
        policy.set_adapter(checkpoint)
        results[checkpoint] = measure()
        print(checkpoint, "completo", flush=True)
    write_json(out, {"precision": "CPU BF16, sin NF4", "selection_seed": 7305,
                     "validation_responses": sha256(control / "responses.jsonl"), "model": config,
                     "adapter_sha256": {k: sha256(run / k / "adapter_model.safetensors") for k in CHECKPOINTS},
                     "sequence_logprobs": results})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    probe(args.run, args.out, args.config)
