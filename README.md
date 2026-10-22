# Iterative Self-Repair Text-to-SQL Framework

Text-to-SQL evaluation pipeline targeting the Spider 1.0 benchmark using `defog/sqlcoder-7b-2` and execution-guided verification.

## Repository Structure
- `sql_p_work/`: Core orchestrator, schema linker, TRC generator, synthesizer, and verifier modules.
- `run_eval.py`: Benchmark evaluation driver.
- `parse_log.py`: Metrics extraction script (EX and self-repair recovery rates).
- `submit_full_eval.sh`: Slurm batch execution script for Sol cluster.
- `docs/`: Project proposal and documentation generators.

## Setup Instructions
```bash
conda create -n text2sql python=3.10 -y
conda activate text2sql
pip install -r requirements.txt

