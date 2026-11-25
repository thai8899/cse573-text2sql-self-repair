#!/usr/bin/env python3
"""Command-line wrapper around run_eval.evaluate_spider().

This wrapper adds no model or pipeline behavior. It only exposes the
existing evaluate_spider() arguments on the command line so that runs
(including resumable chunks) do not require editing run_eval.py.

Examples:
    # 20-question smoke evaluation of the final architecture
    python scripts/run_experiment.py --experiment E_NO_PLAN --max-samples 20

    # Resumable chunk: questions 547..746
    python scripts/run_experiment.py --experiment E_NO_PLAN \
        --start-index 547 --max-samples 200 | tee logs/e_no_plan_547_746.log

Note: `python run_eval.py` with no arguments runs experiment "E"
(textual planner) over all 1,034 questions; use this wrapper instead.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sql_p_work.experiment_config import EXPERIMENTS  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--experiment", default="E_NO_PLAN",
                        help=f"one of: {', '.join(EXPERIMENTS)} (default: E_NO_PLAN)")
    parser.add_argument("--max-samples", type=int, default=20,
                        help="number of questions to evaluate (default: 20)")
    parser.add_argument("--start-index", type=int, default=0,
                        help="first dev.json index to evaluate (default: 0)")
    parser.add_argument("--dev-json", default="spider/dev.json")
    parser.add_argument("--db-dir", default="spider/database")
    args = parser.parse_args()

    from run_eval import evaluate_spider  # heavy imports (torch) happen here

    evaluate_spider(
        dev_json_path=args.dev_json,
        db_dir=args.db_dir,
        max_samples=args.max_samples,
        start_index=args.start_index,
        experiment=args.experiment,
    )


if __name__ == "__main__":
    main()
