#!/bin/bash
#SBATCH --job-name=iag3-e3-pilot
#SBATCH --partition=peteroa-default
#SBATCH --gres=gpu:h100:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=00:35:00
#SBATCH --output=pilot-%j.log
set -euo pipefail
export PYTHONPATH=src OMP_NUM_THREADS=4 HF_HOME="$PWD/.hf"
echo "GPU asignada: ${CUDA_VISIBLE_DEVICES:?}"
until grep -q 'Installed ' setup.log; do
    if grep -q '^error:' setup.log; then tail -25 setup.log; exit 1; fi
    sleep 5
done
e2=data/units/project-e2
.venv/bin/python -m challenge.train --pilot --config dpo-pilot.json --tasks "$e2/dataset/private/train.jsonl" --dpo "$e2/derived/dpo.jsonl" --out "pilot-${SLURM_JOB_ID}-dpo"
.venv/bin/python -m challenge.evaluate_hf --config evaluation-pilot.json --tasks "$e2/config/eval-curves.jsonl" --out "pilot-${SLURM_JOB_ID}-control"
