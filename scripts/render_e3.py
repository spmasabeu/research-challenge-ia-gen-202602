"""Producir tablas de E3 desde los resultados versionados y dictámenes humanos."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from run_e3 import ROUTES

from challenge.models import read_rows

NAMES = {"control": "Base", "sft": "SFT", "grpo": "GRPO", "sft-grpo": r"SFT$\to$GRPO",
         "dpo": "DPO", "sft-initial": "SFT inicial (25 %)", "sft-initial-50": "SFT inicial (50 %)",
         "sft-grpo-50": r"SFT$\to$GRPO (50 %)"}
EDITABLE = {"auditor", "reviewer_type", "judgment", "reason"}


def number(value, decimals=2):
    return f"{value:.{decimals}f}".replace(".", ",")


def audit_stats(sample, reviewed):
    by_id = {row["candidate_id"]: row for row in sample}
    if len(by_id) != len(sample) or len(reviewed) != len(sample):
        raise ValueError("muestra de auditoría incompleta o duplicada")
    cells = defaultdict(list)
    for row in reviewed:
        old = by_id.pop(row["candidate_id"])
        if {k: v for k, v in row.items() if k not in EDITABLE} != {k: v for k, v in old.items() if k not in EDITABLE}:
            raise ValueError("cambiaron campos inmutables de auditoría")
        judgment = row["judgment"]
        if judgment is not None and (judgment not in {"keep", "reject", "uncertain"}
                                     or row["reviewer_type"] != "human" or not row["auditor"] or not row["reason"]):
            raise ValueError("dictamen sin auditor humano o motivo")
        cells[row["family"], row["level"]].append(row)
    population = sum(rows[0]["cell_successes"] for rows in cells.values())
    completed = sum(row["judgment"] is not None for row in reviewed)
    if completed != len(sample) or not population:
        return completed, len(sample), None
    lower = sum(rows[0]["cell_successes"] * sum(row["judgment"] == "keep" for row in rows) / len(rows)
                for rows in cells.values()) / population
    upper = sum(rows[0]["cell_successes"] * sum(row["judgment"] != "reject" for row in rows) / len(rows)
                for rows in cells.values()) / population
    return completed, len(sample), (lower, upper)


def read(path):
    return json.loads(path.read_text())


def table(headers, rows):
    parts = [r"\begin{tabular}{l" + "r" * (len(headers) - 1) + "}",
             r"\toprule", " & ".join(headers) + r" \\", r"\midrule"]
    for row in rows:
        parts.append(" & ".join(row) + r" \\")
    return "\n".join([*parts, r"\bottomrule", r"\end{tabular}"])


def poster_contrasts(out, paired):
    import matplotlib.pyplot as plt
    from matplotlib.transforms import blended_transform_factory

    fig, ax = plt.subplots(figsize=(14.6, 3.65))
    fig.subplots_adjust(left=.325, right=.705, bottom=.16, top=.82)
    labels = blended_transform_factory(fig.transFigure, ax.transData)
    groups = [("sft_grpo_minus_grpo", "GRPO directo", 3.5, "#006C5B"),
              ("sft_grpo_minus_sft", "SFT solo", 1.2, "#002F5F")]
    for key, name, first_y, color in groups:
        ax.text(.006, first_y - .5, name, transform=labels, va="center", fontsize=20, weight="bold")
        for k, y in [("1", first_y), ("3", first_y - 1)]:
            delta = 100 * paired[key]["pass_at_k_delta"][k]
            low, high = [100 * value for value in paired[key]["ci95"][k]]
            ax.errorbar(delta, y, xerr=[[delta - low], [high - delta]], color=color,
                        fmt="o", ms=10, capsize=6, elinewidth=3, capthick=2)
            ax.text(.204, y, f"pass@{k}", transform=labels, va="center", fontsize=19)
            estimate = f"{delta:+.2f}".replace(".", ",")
            interval = f"{estimate}  [{number(low)} a {number(high)}]".replace("-", "−")
            ax.text(.73, y, interval, transform=labels, va="center", fontsize=19)
    for x, title in [(.006, "Híbrido frente a"), (.204, "Métrica"), (.325, "Puntos porcentuales"),
                     (.73, "Diferencia [IC 95 %]")]:
        fig.text(x, .93, title, fontsize=17, color="#425968", va="center")
    ax.axvline(0, color="#536570", linewidth=1.4, linestyle="--")
    ax.grid(axis="x", color="#DCE5E9", linewidth=1)
    ax.set_axisbelow(True)
    ax.set_yticks([])
    ax.set_ylim(-.35, 4.05)
    ax.margins(x=.12)
    ax.tick_params(axis="x", labelsize=16, length=0, pad=5, colors="#425968")
    ax.spines[:].set_visible(False)
    fig.savefig(out / "contrastes-poster.pdf")
    plt.close(fig)


def figures(out, scores, training_runs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    family_names = {"density": "Densidad", "energy": "Energía cinética", "luminosity": "Luminosidad",
                    "pressure": "Presión", "speed": "Velocidad", "voltage": "Voltaje"}
    cells = [(family, level) for family in family_names for level in ("easy", "medium", "hard")]
    values = [[100 * scores[name]["family_level"][f"{family}/{level}"]["pass_at_k"]["1"]
               for family, level in cells] for name in ROUTES]
    fig, ax = plt.subplots(figsize=(7.4, 2.65), layout="constrained")
    color = ax.imshow(values, aspect="auto", vmin=0, vmax=100, cmap="YlGnBu")
    ax.set_yticks(range(len(ROUTES)), labels=[NAMES[name].replace(r"$\to$", "→") for name in ROUTES])
    ax.set_xticks(range(1, len(cells), 3), labels=list(family_names.values()), fontsize=8)
    for row, points in enumerate(values):
        for col, value in enumerate(points):
            ax.text(col, row, number(value, 0), ha="center", va="center", fontsize=6.5,
                    color="white" if value >= 68 else "black")
    for boundary in range(3, len(cells), 3):
        ax.axvline(boundary - .5, color="white", linewidth=1)
    fig.colorbar(color, ax=ax, label="pass@1 (%)", shrink=.75)
    fig.savefig(out / "test-cells.pdf")
    plt.close(fig)

    loss_logs = [training_runs[name] / "steps.jsonl" for name in ("sft", "dpo")]
    if all(path.is_file() for path in loss_logs):
        fig, axes = plt.subplots(1, 2, figsize=(4.2, 1.85), layout="constrained")
        for ax, method, path in zip(axes, ("SFT", "DPO"), loss_logs):
            rows = [row for row in read_rows(path) if "loss" in row]
            ax.scatter([row["step"] for row in rows], [row["loss"] for row in rows],
                       s=1.5, alpha=.65, color="#006C5B")
            ax.set(xlabel="Paso", ylabel="Pérdida", title=method)
            ax.tick_params(labelsize=7)
        fig.savefig(out / "training-loss.pdf")
        plt.close(fig)

    grpo_routes = ("grpo", "sft-grpo", "sft-grpo-50")
    if not all((training_runs[name] / "rollouts.jsonl").exists() for name in grpo_routes):
        return
    fig, axes = plt.subplots(1, 3, sharex=True, sharey=True, layout="constrained", figsize=(7.4, 2.25))
    for ax, name in zip(axes, grpo_routes):
        rows = read_rows(training_runs[name] / "rollouts.jsonl")
        prior = read(training_runs[name] / "result.json")["prior_train_seconds"]
        ax.scatter([(prior + row["phase_train_seconds"]) / 60 for row in rows],
                   [sum(row["rewards"]) / len(row["rewards"]) for row in rows], s=5)
        ax.set_title(NAMES[name], fontsize=9)
        ax.set_xlabel("Minutos acumulados", fontsize=8)
    axes[0].set_xlim(-0.5, 21)
    axes[0].set_xticks([0, 5, 10, 15, 20])
    axes[0].set_ylabel("Recompensa media", fontsize=8)
    fig.savefig(out / "training-reward.pdf")
    plt.close(fig)


def render(root, out):
    manifest, scores = read(root / "test-manifest.json"), read(root / "test-summary.json")
    uncertainty, validation = read(root / "test-paired.json"), read(root / "validation.json")
    sensitivity = read(root / "validation-paired.json")
    samples = manifest["evaluation"]["samples"]
    origin = scores["control"]["all"]
    if any(scores[name]["all"]["n"] != samples or scores[name]["all"]["tasks"] != origin["tasks"]
           for name in ROUTES):
        raise ValueError("protocolo desigual entre rutas")
    training_runs = {name: Path(path) for name, path in manifest.get("training_runs", {}).items()}
    if not training_runs:
        training_runs = {name: root / "runs" / name for name in (*ROUTES, "sft-grpo-50")}
    figures(out.parent, scores, training_runs)
    poster_contrasts(out.parent, uncertainty)
    hardware = "RTX 3050" if "training_runs" in manifest else "H100 de Peteroa"
    test_table = table(["Estrategia", "pass@1", "pass@3", "Tiempo (s)"], [
        [NAMES[name], number(scores[name]["all"]["pass_at_k"]["1"] * 100),
         number(scores[name]["all"]["pass_at_k"]["3"] * 100),
         number(read(training_runs[name] / "result.json")["cumulative_train_seconds"] if name != "control" else 0, 1)]
        for name in ROUTES])
    level_table = table(["Estrategia", "Fácil", "Medio", "Difícil"], [
        [NAMES[name], *["/".join(number(scores[name]["level"][level]["pass_at_k"][k] * 100, 1)
                                 for k in ("1", "3")) for level in ("easy", "medium", "hard")]]
        for name in ROUTES])
    test = [f"En {hardware}, el test reúne {origin['tasks']} tareas y {samples} intentos por tarea y ruta.",
            r"\begin{center}\testtable\end{center}", "Pass@1 y pass@3 en porcentaje. Los tiempos corresponden a entrenamiento acumulado.",
            r"\begin{center}\leveltable\end{center}", "Cada celda de dificultad muestra pass@1/pass@3 en porcentaje."]
    delta = uncertainty["sft_grpo_minus_grpo"]
    low, high = delta["ci95"]["1"]
    diff = delta["pass_at_k_delta"]["1"]
    conclusion = (f"El híbrido cambió el pass@1 en {number(diff * 100)} puntos porcentuales frente a GRPO directo "
                  rf"(IC 95\,\% de {number(low * 100)} a {number(high * 100)}). ")
    if low <= 0 <= high:
        conclusion += "El intervalo incluye cero y el resultado no establece una ventaja en las condiciones evaluadas."
    elif low > 0:
        conclusion += "El intervalo favorece al híbrido en las condiciones evaluadas."
    else:
        conclusion += "El intervalo favorece a GRPO directo en las condiciones evaluadas."
    best = max(scores, key=lambda name: scores[name]["all"]["pass_at_k"]["1"])
    conclusion += f" El mayor pass@1 observado fue el de {NAMES[best]}."

    val_rows = []
    for name in ("grpo", "sft-initial", "sft-grpo", "sft-initial-50", "sft-grpo-50", "sft"):
        row = validation[name]["all"]["pass_at_k"]
        val_rows.append([NAMES[name].replace("%", r"\%"), number(row["1"] * 100), number(row["3"] * 100)])
    split = sensitivity["hybrid_50_minus_25"]
    low, high = split["ci95"]["1"]
    comparison = [r"Los cortes se compararon sobre validación completa con tres intentos.",
                  r"\begin{center}\validationtable\end{center}",
                  (rf"El cambio 50\,\% menos 25\,\% fue {number(split['pass_at_k_delta']['1'] * 100)} puntos "
                   rf"en pass@1 (IC 95\,\% de {number(low * 100)} a {number(high * 100)}).")]
    audited_rows = []
    sample_count = reviewed_count = 0
    for name in ROUTES:
        sample = read_rows(root / "audit" / f"{name}.jsonl")
        final = root / "audit-reviewed" / f"{name}.jsonl"
        reviewed = read_rows(final) if final.exists() else sample
        completed, total, interval = audit_stats(sample, reviewed)
        sample_count += total
        reviewed_count += completed
        estimates = "--"
        if interval is not None:
            estimates = number(interval[0] * 100) if interval[0] == interval[1] else "--".join(number(bound * 100) for bound in interval)
        elif total:
            estimates = "Pendiente"
        audited_rows.append([NAMES[name], f"{completed}/{total}", str(sum(row["judgment"] == "keep" for row in reviewed)), estimates])
    audit = [r"\begin{center}", table(["Estrategia", "Revisados", "Válidos", r"Válidos (\%)"], audited_rows), r"\end{center}"]
    fields = {"testtable": test_table, "leveltable": level_table,
              "validationtable": table(["Estrategia", "pass@1", "pass@3"], val_rows),
              "auditsampled": sample_count, "auditreviewed": reviewed_count,
              "testresults": "\n".join(test), "sensitivityresults": "\n".join(comparison),
              "posterresults": "\n".join(test[:3]), "postersensitivity": comparison[-1],
              "auditresults": "\n".join(audit), "conclusions": conclusion}
    out.write_text("".join(f"\\newcommand{{\\{name}}}{{{value}}}\n" for name, value in fields.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    render(args.run, args.out)
