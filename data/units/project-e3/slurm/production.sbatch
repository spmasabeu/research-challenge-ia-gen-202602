#!/bin/bash
#SBATCH --job-name=iag3-e3-final
#SBATCH --partition=peteroa-default
#SBATCH --gres=gpu:h100:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32G
#SBATCH --time=10:00:00
#SBATCH --output=production-%j.log
set -euo pipefail
export PYTHONPATH=src OMP_NUM_THREADS=4 HF_HOME="$PWD/.hf" HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
echo "GPU asignada: ${CUDA_VISIBLE_DEVICES:?}"
exec flock -n .e3-run.lock .venv/bin/python -u scripts/run_e3.py --root data/units/project-e3/peteroa-v1
