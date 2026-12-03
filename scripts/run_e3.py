"""Entrenar, congelar y evaluar la comparación E3 dentro de una asignación CUDA."""

import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

from report_training import paired_bootstrap
from run_e2 import execute

from challenge.evaluate_hf import file_hashes, score, write_json
from challenge.evaluate_hf import run as evaluate
from challenge.generator import dump
from challenge.harness import check_dataset
from challenge.models import read_rows, sha256
from challenge.verifier import VERSION

ROUTES = ("control", "sft", "grpo", "sft-grpo", "dpo")
BUDGET = 1200
AUDIT_SEED = 7304


def retain_json(path, value):
    if not path.exists():
        write_json(path, value)
    elif json.loads(path.read_text()) != value:
        raise ValueError(f"cambió un artefacto congelado: {path}")


def train(root, e2, name, config, source=None, initial=None):
    output = root / "runs" / name
    cfg = root / "config" / f"{name}.json"
    retain_json(cfg, config)
    tasks = e2 / "dataset/private/train.jsonl"
    result_file = output / "result.json"
    if not result_file.exists():
        args = ["-m", "challenge.train", "--config", cfg, "--tasks", tasks, "--out", output]
        if source:
            args.extend([f"--{config['method']}", source])
        if initial:
            args.extend(["--initial-adapter", initial])
        if output.exists():
            checkpoints = sorted(output.glob("checkpoint-*"), key=lambda p: int(p.name.split("-")[-1]))
            complete = [path for path in checkpoints if (path / "cost.json").is_file()]
            if not complete:
                raise ValueError(f"sin un checkpoint para reanudar {name}")
            args.extend(["--resume", complete[-1]])
        execute(args, root / "logs" / f"{name}.log")
    result = json.loads(result_file.read_text())
    signature = json.loads((output / "metadata.json").read_text())["signature"]
    source_digest = signature.get(f"{config['method']}_sha256")
    if (result["pilot"] or not result["changed_tensors"] or not result["reload_weights_equal"]
            or signature["config"] != config or signature["tasks_sha256"] != sha256(tasks)
            or signature["initial_adapter"] != (file_hashes(initial) if initial else None)
            or source_digest != (sha256(source) if source else None)
            or result["adapter_files"] != file_hashes(output / "final")):
        raise ValueError(f"corrida o adaptador no válidos: {name}")
    return output / "final"


def hybrid(root, e2, grpo, sft, fraction, name):
    checkpoints = [p for p in sft.parent.glob("checkpoint-*") if (p / "cost.json").is_file()]
    costs = {p: json.loads((p / "cost.json").read_text())["cumulative_train_seconds"] for p in checkpoints}
    initial = min(costs, key=lambda p: abs(costs[p] - BUDGET * fraction))
    if abs(costs[initial] - BUDGET * fraction) > BUDGET * .05:
        raise ValueError(f"corte SFT demasiado lejos de la fracción {fraction}: {initial}")
    config = {**grpo, "budget_seconds": BUDGET - costs[initial]}
    return initial, train(root, e2, name, config, initial=initial)


def select_samples(generation_seconds):
    # Cuatro horas de inferencia de test, con margen del 25 % sobre el ritmo de validación.
    return next((n for n in (8, 6, 4) if generation_seconds * n / 3 * 1.25 <= 4 * 3600), 3)


def audit_sample(tasks, labels, responses, route, output):
    if output.exists():
        return
    by_id = {task["id"]: task for task in tasks}
    observed = {(row["task_id"], row["sample_index"]): row for row in responses}
    groups = defaultdict(list)
    for row in labels:
        if row["status"] == "correct":
            groups[row["family"], row["level"]].append(row)
    rng = random.Random(AUDIT_SEED)
    selected = []
    for cell, rows in sorted(groups.items()):
        rows.sort(key=lambda row: (row["task_id"], row["sample_index"]))
        for row in rng.sample(rows, min(2, len(rows))):
            identity = row["task_id"], row["sample_index"]
            task = by_id[identity[0]]
            response = observed[identity]
            candidate_id = hashlib.sha256(f"{route}:{identity[0]}:{identity[1]}".encode()).hexdigest()
            selected.append({"candidate_id": candidate_id, "route": route, "task_id": identity[0], "sample_index": identity[1],
                             "family": cell[0], "level": cell[1], "prompt": task["prompt"],
                             "requested_unit": task["requested_unit"], "reference_si": task["answer_si"],
                             "completion": response["completion"],
                             "completion_sha256": hashlib.sha256(response["completion"].encode()).hexdigest(),
                             "status": "correct", "reward": 1, "verifier": VERSION, "cell_successes": len(rows),
                             "selection_seed": AUDIT_SEED, "auditor": None, "reviewer_type": None,
                             "judgment": None, "reason": None})
    dump(output, selected)


def train_peteroa(root, e2):
    sft_config = {**json.loads((e2 / "config/sft.json").read_text()), "budget_seconds": BUDGET}
    grpo_config = {**json.loads((e2 / "config/grpo.json").read_text()), "budget_seconds": BUDGET, "save_steps": 10}
    dpo_config = {**json.loads(Path("data/units/project-e3/config/dpo.json").read_text()), "budget_seconds": BUDGET}
    sft = train(root, e2, "sft", sft_config, e2 / "derived/sft.jsonl")
    grpo = train(root, e2, "grpo", grpo_config)
    dpo = train(root, e2, "dpo", dpo_config, e2 / "derived/dpo.jsonl")
    initial25, hybrid25 = hybrid(root, e2, grpo_config, sft, .25, "sft-grpo")
    initial50, hybrid50 = hybrid(root, e2, grpo_config, sft, .50, "sft-grpo-50")
    return {"control": None, "sft": sft, "grpo": grpo, "sft-grpo": hybrid25, "dpo": dpo,
            "sft-initial": initial25, "sft-initial-50": initial50, "sft-grpo-50": hybrid50}


def local_adapters(root, e2):
    runs = e2 / "runs"
    sources = {"sft": runs / "sft", "grpo": runs / "grpo", "sft-grpo": runs / "sft-grpo",
               "dpo": root.parent / "rtx-backup/dpo"}
    initial25 = runs / "sft/checkpoint-90"
    tasks_digest = sha256(e2 / "dataset/private/train.jsonl")
    for name, run in sources.items():
        result = json.loads((run / "result.json").read_text())
        signature = json.loads((run / "metadata.json").read_text())["signature"]
        if (result["pilot"] or not result["changed_tensors"] or not result["reload_weights_equal"]
                or result["adapter_files"] != file_hashes(run / "final") or signature["tasks_sha256"] != tasks_digest):
            raise ValueError(f"adaptador RTX de origen no válido: {name}")
        if name in {"sft", "dpo"} and signature[f"{name}_sha256"] != sha256(e2 / "derived" / f"{name}.jsonl"):
            raise ValueError(f"corpus RTX de origen distinto: {name}")
    parent_signature = json.loads((sources["sft-grpo"] / "metadata.json").read_text())["signature"]
    if parent_signature["initial_adapter"] != file_hashes(initial25):
        raise ValueError("cambió el checkpoint SFT inicial del híbrido E2")
    grpo_config = json.loads((e2 / "config/grpo.json").read_text())
    sft = sources["sft"] / "final"
    initial50, hybrid50 = hybrid(root, e2, grpo_config, sft, .50, "sft-grpo-50")
    return {"control": None, **{name: run / "final" for name, run in sources.items()},
            "sft-initial": initial25, "sft-initial-50": initial50, "sft-grpo-50": hybrid50}


def state(root, e2, rtx_backup=False):
    check_dataset(e2 / "dataset")
    for name, digest in json.loads((e2 / "derived/manifest.json").read_text()).items():
        if sha256(e2 / "derived" / name) != digest:
            raise ValueError(f"corpus modificado: {name}")
    if not root.resolve().is_relative_to(Path("data/units/project-e3").resolve()):
        raise ValueError("usar un destino E3 separado")
    (root / "config").mkdir(parents=True, exist_ok=True)

    models = local_adapters(root, e2) if rtx_backup else train_peteroa(root, e2)
    adapters = {name: models[name] for name in ROUTES}
    protocol = json.loads((e2 / "config/evaluation.json").read_text())
    if not rtx_backup:
        protocol["batch_size"] = 24
    validation = e2 / "dataset/private/eval.jsonl"
    reused = {}
    if rtx_backup:
        reused = {name: e2 / "runs" / (name if name == "control" else f"{name}-final-eval")
                  for name in ("control", "sft", "grpo", "sft-grpo")}
    val_results = {}
    validation_labels = {}
    val_seconds = 0.0
    for name, adapter in models.items():
        output = reused.get(name, root / "validation" / name)
        if name in reused:
            metadata = json.loads((output / "metadata.json").read_text())["config"]
            if (any(metadata[key] != value for key, value in protocol.items())
                    or metadata["adapter"] != (file_hashes(adapter) if adapter else None)):
                raise ValueError(f"validación E2 incompatible: {name}")
            val_results[name] = score(validation, output)
        else:
            val_results[name] = evaluate(validation, output, protocol, adapter)
        validation_labels[name] = read_rows(output / "scores" / VERSION / "labels.jsonl")
        if name in ROUTES:
            val_seconds += sum(row["seconds"] for row in read_rows(output / "batches.jsonl"))
    retain_json(root / "validation.json", val_results)
    validation_contrasts = (("grpo_increment_25", "sft-grpo", "sft-initial"),
                            ("grpo_increment_50", "sft-grpo-50", "sft-initial-50"),
                            ("hybrid_50_minus_25", "sft-grpo-50", "sft-grpo"))
    retain_json(root / "validation-paired.json", paired_bootstrap(
        read_rows(validation), validation_labels, additional_contrasts=validation_contrasts))

    test = e2 / "dataset/private/test.jsonl"
    test_hash = json.loads((e2 / "dataset/manifest.json").read_text())["files"]["private/test.jsonl"]
    manifest = {"test_sha256": test_hash, "verifier_version": VERSION,
                "dataset": sha256(e2 / "dataset/manifest.json"), "corpus": sha256(e2 / "derived/manifest.json"),
                "code": {p.name: sha256(p) for p in sorted(Path("src/challenge").glob("*.py"))},
                "runner": sha256(Path(__file__)),
                "validation_sha256": sha256(root / "validation.json"),
                "validation_generation_seconds": val_seconds,
                "evaluation": {**protocol, "samples": 4 if rtx_backup else select_samples(val_seconds)},
                "routes": {name: file_hashes(adapter) if adapter else None for name, adapter in adapters.items()}}
    if rtx_backup:
        manifest["training_runs"] = {name: str(adapter.parent) for name, adapter in models.items()
                                     if adapter and name not in {"sft-initial", "sft-initial-50"}}
        manifest["reused_validation"] = {name: str(path) for name, path in reused.items()}
    retain_json(root / "test-manifest.json", manifest)
    (root / "audit").mkdir(exist_ok=True)
    test_tasks = read_rows(test)
    test_summaries = {}
    labels_by_route = {}
    for name, adapter in adapters.items():
        output = root / "test" / name
        test_summaries[name] = evaluate(test, output, manifest["evaluation"], adapter,
                                        test_sha256=manifest["test_sha256"])
        labels = read_rows(output / "scores" / VERSION / "labels.jsonl")
        labels_by_route[name] = labels
        audit_sample(test_tasks, labels, read_rows(output / "responses.jsonl"), name, root / "audit" / f"{name}.jsonl")
    retain_json(root / "test-summary.json", test_summaries)
    retain_json(root / "test-paired.json", paired_bootstrap(
        test_tasks, labels_by_route, samples=manifest["evaluation"]["samples"],
        additional_contrasts=(("sft_grpo_minus_sft", "sft-grpo", "sft"),)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--rtx-backup", action="store_true", help="reutilizar E2 y DPO local, completar evaluación RTX")
    args = parser.parse_args()
    state(args.root, Path("data/units/project-e2"), rtx_backup=args.rtx_backup)
