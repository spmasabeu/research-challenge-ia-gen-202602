"""Tablas y curvas sin suavizar desde artefactos; sin inferencia."""

import argparse
import csv
import json
import random
from collections import defaultdict
from math import comb
from pathlib import Path
from statistics import mean, quantiles

from challenge.evaluate_hf import write_json
from challenge.models import read_rows, sha256
from challenge.train import grpo_rewards
from challenge.verifier import VERSION, load_tasks


def rollout_summary(tasks, rows):
    load_tasks(tasks)
    by_prompt = {t["prompt"]: t for t in tasks}
    prompt_map = {p: p for p in by_prompt}
    cells = defaultdict(list)
    for row in rows:
        if len(set(row["prompts"])) != 1 or len(row["rewards"]) != len(row["prompts"]):
            raise ValueError("resumen espera un grupo completo por rollout")
        values = grpo_rewards(row["prompts"], row["completions"], prompt_map)
        groups = {"groups_zero": int(all(v == 0 for v in values)),
                  "groups_one": int(all(v == 1 for v in values)), "groups_mixed": int(len(set(values)) > 1)}
        if values != row["rewards"] or any(row[k] != v for k, v in groups.items()):
            raise ValueError("recompensa o clasificación de grupo no reproducible")
        task = by_prompt[row["prompts"][0]]
        cells[task["family"], task["level"]].append((task, row))
    result = []
    for cell in sorted({(t["family"], t["level"]) for t in tasks}):
        pairs = cells[cell]
        values = [v for _, r in pairs for v in r["rewards"]]
        result.append({"cell": "/".join(cell), "groups": len(pairs),
                       "tasks": len({t["id"] for t, _ in pairs}),
                       "physical_problems": len({t["physical_key"] for t, _ in pairs}),
                       "responses": len(values), "mean_train_reward": mean(values) if values else None,
                       **{k: sum(r[k] for _, r in pairs) for k in ("groups_zero", "groups_one", "groups_mixed")}})
    return result


def cumulative_tokens(adapter, sources):
    if adapter is None:
        return 0
    path = adapter / "cost.json"
    sources[str(path)] = sha256(path)
    cost = json.loads(path.read_text())
    if "cumulative_train_tokens" in cost:
        return cost["cumulative_train_tokens"]
    # GRPO previo al contador explícito ya preserva el total en TrainerState.
    if cost["method"] == "grpo" and cost["prior_train_seconds"] == 0:
        path = adapter / "trainer_state.json"
        if not path.exists():
            path = adapter.parent / f"checkpoint-{cost['step']}" / "trainer_state.json"
        sources[str(path)] = sha256(path)
        return json.loads(path.read_text())["num_input_tokens_seen"]
    return None


def paired_bootstrap(tasks, labels_by_route, repetitions=2000, seed=7305, samples=3, additional_contrasts=()):
    """IC percentil pareado por problema, estratificado por familia/estructura."""
    by_id = {t["id"]: t for t in tasks}
    if samples < 3:
        raise ValueError("bootstrap requiere al menos tres muestras")
    expected = {(t["id"], i) for t in tasks for i in range(samples)}
    strata = defaultdict(set)
    groups = defaultdict(list)
    for task in tasks:
        groups[task["physical_key"]].append(task["id"])
        strata[task["family"], task["structure"]].add(task["physical_key"])
    if not tasks or any(len(ids) != 3 for ids in groups.values()) or "control" not in labels_by_route:
        raise ValueError("bootstrap requiere tríos físicos completos y control")
    scores = {}
    for route, labels in labels_by_route.items():
        if len(labels) != len(expected) or {(r["task_id"], r["sample_index"]) for r in labels} != expected:
            count = "tres" if samples == 3 else str(samples)
            raise ValueError(f"bootstrap requiere las mismas tareas y {count} respuestas completas")
        successes = defaultdict(int)
        for row in labels:
            successes[row["task_id"]] += row["status"] == "correct"
        scores[route] = {key: {"1": mean(successes[t] / samples for t in ids),
                              "3": mean(successes[t] > 0 if samples == 3 else
                                        1 - comb(samples - successes[t], 3) / comb(samples, 3) for t in ids)}
                         for key, ids in groups.items()}
    rng = random.Random(seed)
    draws = {route: {k: [] for k in ("1", "3")} for route in scores}
    differences = {route: {k: [] for k in ("1", "3")} for route in scores}
    for _ in range(repetitions):
        selected = [key for cell in sorted(strata) for key in rng.choices(sorted(strata[cell]), k=len(strata[cell]))]
        sample = {route: {k: mean(points[key][k] for key in selected) for k in ("1", "3")}
                  for route, points in scores.items()}
        for route in scores:
            for k in ("1", "3"):
                draws[route][k].append(sample[route][k])
                differences[route][k].append(sample[route][k] - sample["control"][k])

    def interval(values):
        cuts = quantiles(values, n=40, method="inclusive")
        return [cuts[0], cuts[-1]]

    result = {"physical_problems": len(groups), "tasks": len(by_id), "responses_per_route": len(expected),
            "seed": seed, "repetitions": repetitions, "method": "percentile 95%, paired physical blocks, family/structure strata",
            "limits": "Incertidumbre sobre problemas; no mide variación entre semillas de entrenamiento ni certifica pasos de razonamiento.",
            "routes": {route: {"pass_at_k": {k: mean(p[k] for p in points.values()) for k in ("1", "3")},
                               "ci95": {k: interval(draws[route][k]) for k in ("1", "3")},
                               "delta_control_ci95": {k: interval(differences[route][k]) for k in ("1", "3")}}
                       for route, points in scores.items()}}
    if {"grpo", "sft-grpo"} <= scores.keys():
        result["sft_grpo_minus_grpo"] = {
            "pass_at_k_delta": {k: mean(p[k] for p in scores["sft-grpo"].values())
                                - mean(p[k] for p in scores["grpo"].values()) for k in ("1", "3")},
            "ci95": {k: interval([hybrid - grpo for hybrid, grpo in
                                  zip(draws["sft-grpo"][k], draws["grpo"][k])]) for k in ("1", "3")}}
    for name, left, right in additional_contrasts:
        result[name] = {
            "pass_at_k_delta": {k: result["routes"][left]["pass_at_k"][k]
                                - result["routes"][right]["pass_at_k"][k] for k in ("1", "3")},
            "ci95": {k: interval([a - b for a, b in zip(draws[left][k], draws[right][k])]) for k in ("1", "3")}}
    return result


def report(runs, out, include_pilots=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out.mkdir(parents=True, exist_ok=False)
    training, evaluation, sources = [], [], {}
    curve_points, checkpoints = [], {}
    comparable, protocols = {}, set()
    signals = {}
    fig, axes = plt.subplots(2, 1, figsize=(8, 7), layout="constrained")
    plotted = [False, False]
    for run in sorted(runs.iterdir()):
        if not include_pilots and run.name not in {"control", "sft", "grpo", "sft-grpo"} and not (run / "training-point.json").exists():
            continue
        result = run / "result.json"
        if result.exists():
            sources[str(result)] = sha256(result)
            data = json.loads(result.read_text())
            if not include_pilots and data["pilot"]:
                raise ValueError("piloto con nombre de corrida reportable")
            checkpoints[run.name] = {p.name: json.loads((p / "cost.json").read_text())
                                     for p in sorted(run.glob("checkpoint-*")) if (p / "cost.json").exists()}
            training.append({"run": run.name, **{k: data[k] for k in (
                "method", "pilot", "steps", "changed_tensors", "phase_train_seconds",
                "prior_train_seconds", "cumulative_train_seconds", "peak_allocated_bytes", "termination")},
                "cumulative_train_tokens": cumulative_tokens(run / "final", sources)})
            steps = read_rows(run / "steps.jsonl")
            sources[str(run / "steps.jsonl")] = sha256(run / "steps.jsonl")
            if data["method"] == "grpo" and not data["pilot"]:
                tasks_path = runs.parent / "dataset/private/train.jsonl"
                metadata = json.loads((run / "metadata.json").read_text())
                if metadata["signature"]["tasks_sha256"] != sha256(tasks_path) or metadata["verifier"] != VERSION:
                    raise ValueError("rollouts de otros datos o verificador")
                for path in (tasks_path, run / "metadata.json", run / "rollouts.jsonl"):
                    sources[str(path)] = sha256(path)
                rollouts = read_rows(run / "rollouts.jsonl")
                # shortcut: conciliar intentos descartados antes de comparar una reanudación que los contenga.
                if len(rollouts) != data["steps"] or any(len(r["prompts"]) != metadata["signature"]["config"]["group_size"] for r in rollouts):
                    raise ValueError("rollouts incompletos o de varios intentos; conciliación requerida")
                signals[run.name] = rollout_summary(read_rows(tasks_path), rollouts)
            index = int(data["method"] == "grpo")
            field = "reward" if index else "loss"
            points = [r for r in steps if field in r]
            if points:
                label = run.name + (" (sin actualización)" if not data["changed_tensors"] else "")
                axes[index].plot([r["step"] for r in points], [r[field] for r in points], "o-", label=label)
                plotted[index] = True
        for summary in sorted((run / "scores").glob("*/summary.json")):
            sources[str(summary)] = sha256(summary)
            data = json.loads(summary.read_text())
            raw_path, labels_path = run / "responses.jsonl", summary.parent / "labels.jsonl"
            for path in (raw_path, labels_path):
                sources[str(path)] = sha256(path)
            raw = {(r["task_id"], r["sample_index"]): r for r in read_rows(raw_path)}
            lengths = defaultdict(list)
            for label in read_rows(labels_path):
                row = raw[label["task_id"], label["sample_index"]]
                for cell in ("all", f"{label['family']}/{label['level']}"):
                    lengths[cell].append(row)
            route_names = {"control": "control", "sft-final-eval": "sft", "grpo-final-eval": "grpo", "sft-grpo-final-eval": "sft-grpo"}
            if run.name in route_names and summary.parent.name == VERSION:
                for path in (run / "metadata.json", summary.parent / "metadata.json", summary.parent / "labels.jsonl"):
                    sources[str(path)] = sha256(path)
                metadata = json.loads((run / "metadata.json").read_text())
                cfg = metadata["config"]
                scoring = json.loads((summary.parent / "metadata.json").read_text())
                signature = {k: cfg[k] for k in ("model", "revision", "quantization", "samples", "generation",
                                               "max_context", "batch_size", "tasks_sha256", "runner_sha256")}
                protocols.add(json.dumps({**signature, "versions": metadata["versions"],
                                           "verifier": scoring["verifier_sha256"], "metrics": scoring["metrics_sha256"]}, sort_keys=True))
                comparable[route_names[run.name]] = read_rows(summary.parent / "labels.jsonl")
            point_path = run / "training-point.json"
            if point_path.exists() and data["all"]["n"] == 1:
                point = json.loads(point_path.read_text())
                tokens = cumulative_tokens(Path(point["adapter"]) if point["adapter"] else None, sources)
                if tokens is None:
                    raise ValueError("curva sin costo total de tokens, incluido SFT previo")
                curve_points.append({**point, "run": run.name, "pass_at_1": data["all"]["pass_at_k"]["1"],
                                     "cumulative_train_tokens": tokens})
                sources[str(point_path)] = sha256(point_path)
            for cell, m in {"all": data["all"], **data["family_level"]}.items():
                assert sum(m["statuses"].values()) == m["responses"]
                assert len(lengths[cell]) == m["responses"]
                evaluation.append({"run": run.name, "verifier": summary.parent.name, "cell": cell,
                    "tasks": m["tasks"], "responses": m["responses"], "samples": m["n"],
                    "pass_at_1": m["pass_at_k"]["1"], "pass_at_3": m["pass_at_k"].get("3"),
                    "coverage": m["coverage"], "truncated": m["truncated"],
                    "equivalent_si_rate": m["equivalent_si_rate"], "requested_unit_rate": m["requested_unit_rate"],
                    "mean_output_tokens": mean(r["output_tokens"] for r in lengths[cell]),
                    "mean_completion_characters": mean(len(r["completion"]) for r in lengths[cell]),
                    "generation_seconds": sum(r["seconds"] for r in lengths[cell]),
                    **{s: m["statuses"].get(s, 0) for s in ("correct", "numeric", "unit", "unparsed", "too_long")}})
    for index, label in enumerate(("Pérdida SFT (train)", "Recompensa GRPO (train)")):
        axes[index].set(xlabel="Paso del optimizador", ylabel=label)
        if plotted[index]:
            axes[index].legend(fontsize=7)
        else:
            axes[index].text(.5, .5, "Sin datos ejecutados", ha="center", transform=axes[index].transAxes)
    axes[1].set_ylim(-.02, 1.02)
    fig.savefig(out / "training-curves.png", dpi=160)
    plt.close(fig)
    if curve_points:
        if len({(p["tasks_sha256"], p["config_sha256"]) for p in curve_points}) != 1:
            raise ValueError("no comparar curvas con muestra/protocolo distinto")
        control = [p for p in curve_points if p["run"] == "control-curves"]
        for field, divisor, unit, filename in (("cumulative_train_seconds", 3600, "Horas", "compute"),
                                               ("cumulative_train_tokens", 1e6, "Millones de tokens", "tokens")):
            fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
            for route in ("sft", "grpo", "sft-grpo"):
                points = [p for p in curve_points if p["run"].startswith(route + "-")
                          and not (route == "sft" and p["run"].startswith("sft-grpo-"))]
                if points:
                    points = sorted(control + points, key=lambda p: p[field])
                    ax.plot([p[field] / divisor for p in points],
                            [p["pass_at_1"] for p in points], "o-", label=route)
            if control:
                ax.axhline(control[0]["pass_at_1"], color="gray", linestyle="--", label="control")
            ax.set(xlabel=f"{unit} de entrenamiento acumulado (incluye SFT previo)", ylabel="pass@1 en eval fijo", ylim=(0, 1))
            ax.legend()
            fig.savefig(out / f"validation-vs-{filename}.png", dpi=160)
            plt.close(fig)
        write_json(out / "validation-points.json", curve_points)
    write_json(out / "checkpoints.json", checkpoints)
    if signals:
        write_json(out / "grpo-signal-by-cell.json", signals)
    if "control" in comparable:
        if len(protocols) != 1:
            raise ValueError("comparación con protocolos, código o bibliotecas distintos")
        tasks_path = runs.parent / "dataset/private/eval.jsonl"
        sources[str(tasks_path)] = sha256(tasks_path)
        if json.loads(next(iter(protocols)))["tasks_sha256"] != sha256(tasks_path):
            raise ValueError("evaluación ajena al dataset")
        estimate = paired_bootstrap(read_rows(tasks_path), comparable)
        estimate["missing_routes"] = sorted({"control", "sft", "grpo", "sft-grpo"} - comparable.keys())
        write_json(out / "paired-uncertainty.json", estimate)
    for name, rows in (("training", training), ("evaluation", evaluation)):
        if rows:
            with (out / f"{name}.csv").open("x") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    if evaluation:
        all_rows = [r for r in evaluation if r["cell"] == "all" and (include_pilots or r["samples"] == 3)]
        fig, ax = plt.subplots(figsize=(9, 4), layout="constrained")
        bottom = [0.0] * len(all_rows)
        for status in ("correct", "numeric", "unit", "unparsed", "too_long"):
            values = [r[status] / r["responses"] for r in all_rows]
            ax.bar([r["run"] for r in all_rows], values, bottom=bottom, label=status)
            bottom = [a + b for a, b in zip(bottom, values)]
        ax.set(ylabel="Fracción de todas las respuestas", ylim=(0, 1))
        ax.tick_params(axis="x", labelrotation=20)
        ax.legend()
        fig.savefig(out / "evaluation-errors.png", dpi=160)
        plt.close(fig)
        complete_routes = sorted({r["run"] for r in evaluation if r["samples"] == 3})
        if complete_routes:
            fig, axes = plt.subplots(len(complete_routes), 1, figsize=(12, 3 * len(complete_routes)),
                                     squeeze=False, sharex=True, layout="constrained")
            for route, ax in zip(complete_routes, axes[:, 0]):
                cells = sorted((r for r in evaluation if r["run"] == route and r["cell"] != "all"),
                               key=lambda r: (r["cell"].split("/")[0],
                                              ("easy", "medium", "hard").index(r["cell"].split("/")[1])))
                bottom = [0.0] * len(cells)
                for status in ("correct", "numeric", "unit", "unparsed", "too_long"):
                    values = [r[status] / r["responses"] for r in cells]
                    ax.bar([r["cell"] for r in cells], values, bottom=bottom, label=status)
                    bottom = [a + b for a, b in zip(bottom, values)]
                ax.set(title=route, ylabel="Fracción de respuestas", ylim=(0, 1))
            axes[0, 0].legend(ncol=5, fontsize=8, loc="lower center", bbox_to_anchor=(.5, 1.15))
            axes[-1, 0].tick_params(axis="x", labelrotation=55)
            fig.savefig(out / "errors-by-family-level.png", dpi=160)
            plt.close(fig)
    (out / "report-source.py").write_bytes(Path(__file__).read_bytes())
    write_json(out / "manifest.json", {"sources": sources, "report_source_sha256": sha256(Path(__file__)),
               "include_pilots": include_pilots,
               "artifacts": {p.name: sha256(p) for p in sorted(out.iterdir()) if p.is_file()},
               "limits": "Pilotos no son comparación de rutas. Pérdida/recompensa train no equivalen a validación. Sin suavizado."})
    return training, evaluation


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--include-pilots", action="store_true", help="diagnóstico de infraestructura; no comparación experimental")
    args = parser.parse_args()
    report(args.runs, args.out, args.include_pilots)
