#!/bin/bash
#SBATCH --job-name=iag3-dpo-diagnostico
#SBATCH --partition=peteroa-default
#SBATCH --account=curso-iagenerativa
#SBATCH --qos=cpu-only
#SBATCH --cpus-per-task=8
#SBATCH --mem=16G
#SBATCH --time=00:15:00
#SBATCH --output=dpo-probe-%j.log
#SBATCH --comment=IIC3694_compara_likelihood_DPO_por_checkpoint_en_pares_de_validacion_sin_gpu
set -euo pipefail
export PYTHONPATH=src HF_HOME="$PWD/.hf" HF_HUB_OFFLINE=1 OMP_NUM_THREADS=8 MKL_NUM_THREADS=8 TOKENIZERS_PARALLELISM=false
.venv/bin/python -u scripts/probe_dpo_e3.py --run data/units/project-e3/peteroa-v1 --config data/units/project-e3/config/dpo.json --out dpo-validation-probe.json
