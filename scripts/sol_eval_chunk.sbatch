#!/bin/bash
# Template Slurm job for one resumable evaluation chunk on ASU Sol.
# Edit the account (-A) and partition to match your allocation.
#
# Usage (from the repository root):
#   sbatch --export=ALL,EXPERIMENT=E_NO_PLAN,START=547,COUNT=200 scripts/sol_eval_chunk.sbatch
#
#SBATCH -A <your_class_account>
#SBATCH -p gpu
#SBATCH --gres=gpu:a100:1
#SBATCH -c 4
#SBATCH --mem=32G
#SBATCH -t 04:00:00
#SBATCH -o logs/%x_%j.out
#SBATCH -e logs/%x_%j.err

set -euo pipefail

EXPERIMENT="${EXPERIMENT:-E_NO_PLAN}"
START="${START:-0}"
COUNT="${COUNT:-200}"

module load mamba cuda-12.1.1-gcc-12.1.0
source activate text2sql
export LD_LIBRARY_PATH="$CONDA_PREFIX/lib:${LD_LIBRARY_PATH:-}"
export PATH="$CONDA_PREFIX/bin:$PATH"
hash -r

mkdir -p logs
echo "python: $(which python)"
nvidia-smi

python scripts/run_experiment.py \
    --experiment "$EXPERIMENT" \
    --start-index "$START" \
    --max-samples "$COUNT" \
    2>&1 | tee "logs/${EXPERIMENT}_${START}_$((START + COUNT - 1)).log"
