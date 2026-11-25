import json
import logging
import os
import sqlite3

import torch

from collections import Counter

from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
)

from sql_p_work.experiment_config import (
    get_experiment,
)

from sql_p_work.orchestrator import (
    Text2SQLOrchestrator,
)

from sql_p_work.planner_runner import (
    PlannerHFRunner,
)


logging.basicConfig(
    level=logging.WARNING
)


# ================================================================
# SQLCoder runner
# ================================================================

class EvaluationHFRunner:
    """
    SQL generation / SQL repair model.

    This remains SQLCoder.

    It is intentionally separate from the logical planner.
    """

    def __init__(
        self,
        model_name: str = (
            "defog/sqlcoder-7b-2"
        ),
    ):
        print(
            (
                f"Loading {model_name} "
                f"onto GPU for evaluation..."
            ),
            flush=True,
        )

        self.tokenizer = (
            AutoTokenizer
            .from_pretrained(
                model_name
            )
        )

        self.model = (
            AutoModelForCausalLM
            .from_pretrained(
                model_name,
                torch_dtype=torch.float16,
                device_map="auto",
            )
        )

        self.model.eval()

        print(
            "SQL model loaded successfully!",
            flush=True,
        )

    @torch.inference_mode()
    def generate(
        self,
        prompt: str,
        **kwargs,
    ) -> str:

        inputs = (
            self.tokenizer(
                prompt,
                return_tensors="pt",
            )
        )

        inputs = {
            key: value.to(
                self.model.device
            )
            for (
                key,
                value,
            )
            in inputs.items()
        }

        input_length = (
            inputs[
                "input_ids"
            ]
            .shape[-1]
        )

        generation_params = {
            "max_new_tokens": 250,
            "do_sample": False,
            "num_beams": 1,
            "eos_token_id": (
                self.tokenizer
                .eos_token_id
            ),
            "pad_token_id": (
                self.tokenizer
                .eos_token_id
            ),
        }

        generation_params.update(
            kwargs
        )

        outputs = (
            self.model.generate(
                **inputs,
                **generation_params,
            )
        )

        new_tokens = (
            outputs[0][
                input_length:
            ]
        )

        return (
            self.tokenizer
            .decode(
                new_tokens,
                skip_special_tokens=True,
            )
        )

    def __call__(
        self,
        prompt: str,
        **kwargs,
    ) -> str:

        return (
            self.generate(
                prompt,
                **kwargs,
            )
        )


# ================================================================
# SQLite execution
# ================================================================

def execute_sql(
    db_path: str,
    sql_query: str,
):
    """
    Execute SQL against Spider database in read-only mode.
    """

    if not sql_query:
        return (
            None,
            "Empty SQL prediction.",
        )

    if not sql_query.strip():
        return (
            None,
            "Empty SQL prediction.",
        )

    connection = None

    try:

        connection = (
            sqlite3.connect(
                (
                    f"file:{db_path}"
                    f"?mode=ro"
                ),
                uri=True,
            )
        )

        cursor = (
            connection.cursor()
        )

        cursor.execute(
            sql_query
        )

        results = (
            cursor.fetchall()
        )

        return (
            results,
            None,
        )

    except Exception as exc:

        return (
            None,
            str(exc),
        )

    finally:

        if connection is not None:

            connection.close()


# ================================================================
# Execution-result comparison
# ================================================================

def compare_results(
    pred_res,
    gold_res,
    gold_sql,
    pred_sql,
):
    """
    Compare execution results.

    Rules:

      - empty SQL never matches
      - runtime failure never matches
      - output widths must match when observable
      - ordered gold SQL requires exact sequence
      - otherwise compare multisets
    """

    if not pred_sql:
        return False

    if not pred_sql.strip():
        return False

    if pred_res is None:
        return False

    if gold_res is None:
        return False

    # ------------------------------------------------------------
    # One empty and one non-empty.
    # ------------------------------------------------------------

    if bool(pred_res) != bool(
        gold_res
    ):
        return False

    # ------------------------------------------------------------
    # Observable column width.
    # ------------------------------------------------------------

    if pred_res and gold_res:

        if (
            len(pred_res[0])
            != len(gold_res[0])
        ):
            return False

    # ------------------------------------------------------------
    # ORDER BY means sequence matters.
    # ------------------------------------------------------------

    if (
        "order by"
        in gold_sql.lower()
    ):

        return (
            pred_res
            == gold_res
        )

    # ------------------------------------------------------------
    # Otherwise order does not matter,
    # but duplicates do.
    # ------------------------------------------------------------

    return (
        Counter(pred_res)
        == Counter(gold_res)
    )


# ================================================================
# Benchmark
# ================================================================

def evaluate_spider(
    dev_json_path=(
        "spider/dev.json"
    ),
    db_dir=(
        "spider/database"
    ),
    max_samples=1034,
    start_index=0,
    sql_model_name=(
        "defog/sqlcoder-7b-2"
    ),
    planner_model_name=(
        "Qwen/Qwen2.5-1.5B-Instruct"
    ),
    experiment="E",
):
    """
    Evaluate the hybrid planner + SQL specialist architecture.

    Planner:
        Qwen2.5-1.5B-Instruct

    SQL synthesis / repair:
        SQLCoder-7B-2
    """

    experiment_config = (
        get_experiment(
            experiment
        )
    )

    if not os.path.exists(
        dev_json_path
    ):

        print(
            (
                f"Error: "
                f"{dev_json_path} "
                f"not found."
            ),
            flush=True,
        )

        return

    with open(
        dev_json_path,
        "r",
    ) as file:

        all_dev_data = (
            json.load(
                file
            )
        )

    # ============================================================
    # Evaluation range
    # ============================================================

    if start_index < 0:
        raise ValueError(
            "start_index must be >= 0"
        )

    if start_index >= len(
        all_dev_data
    ):
        raise ValueError(
            (
                f"start_index={start_index} "
                f"is outside the dataset "
                f"of size {len(all_dev_data)}."
            )
        )

    end_index = min(
        start_index + max_samples,
        len(
            all_dev_data
        ),
    )

    dev_data = (
        all_dev_data[
            start_index:end_index
        ]
    )

    # ============================================================
    # Load SQL specialist first.
    # ============================================================

    sql_runner = (
        EvaluationHFRunner(
            sql_model_name
        )
    )

    # ============================================================
    # Load lightweight planner only when the experiment needs it.
    # ============================================================

    planner_runner = None

    if (
        experiment_config.use_plan
    ):
        planner_runner = (
            PlannerHFRunner(
                planner_model_name
            )
        )

    orchestrator = (
        Text2SQLOrchestrator(
            model_runner=sql_runner,
            planner_runner=planner_runner,
            max_retries=3,
            experiment=experiment_config,
        )
    )

    execution_matches = 0

    first_pass_successes = 0
    repaired_successes = 0

    deterministic_repair_successes = 0
    llm_repair_successes = 0

    empty_predictions = 0
    runtime_failures = 0
    column_width_mismatches = 0
    missing_dbs = 0

    valid_plans = 0
    repaired_plans = 0
    invalid_final_plans = 0
    plan_evaluated = 0

    total_eval = 0

    print(
        "\n"
        + "=" * 72,
        flush=True,
    )

    print(
        (
            " Starting Spider Benchmark Evaluation "
            f"({len(dev_data)} Samples)"
        ),
        flush=True,
    )

    print(
        (
            f" Sample Range: "
            f"{start_index}.."
            f"{end_index - 1}"
        ),
        flush=True,
    )

    print(
        (
            f" Experiment: "
            f"{experiment_config.key} — "
            f"{experiment_config.name}"
        ),
        flush=True,
    )

    print(
        (
            " Planner: "
            + (
                planner_model_name
                if experiment_config.use_plan
                else "DISABLED"
            )
        ),
        flush=True,
    )

    print(
        (
            f" SQL Model: {sql_model_name}"
        ),
        flush=True,
    )

    print(
        "=" * 72
        + "\n",
        flush=True,
    )

    # ============================================================
    # Evaluation loop
    # ============================================================

    for (
        index,
        sample,
    ) in enumerate(
        dev_data
    ):

        question = (
            sample[
                "question"
            ]
        )

        db_id = (
            sample[
                "db_id"
            ]
        )

        gold_sql = (
            sample[
                "query"
            ]
        )

        db_path = os.path.join(
            db_dir,
            db_id,
            f"{db_id}.sqlite",
        )

        if not os.path.exists(
            db_path
        ):

            missing_dbs += 1
            continue

        total_eval += 1

        print(
            (
                f"[{index + 1}/"
                f"{len(dev_data)}] "
                f"Database: {db_id}"
            ),
            flush=True,
        )

        print(
            f"Question: {question}",
            flush=True,
        )

        # --------------------------------------------------------
        # Pipeline
        # --------------------------------------------------------

        try:

            result = (
                orchestrator
                .process_query(
                    question,
                    db_path,
                )
            )

            pred_sql = (
                result.get(
                    "sql",
                    "",
                )
                or ""
            )

        except Exception as exc:

            runtime_failures += 1

            print(
                (
                    "Pipeline Error: "
                    f"{exc}"
                ),
                flush=True,
            )

            print(
                (
                    "--> Result: FAILED "
                    "(Pipeline exception)"
                ),
                flush=True,
            )

            print(
                "-" * 72,
                flush=True,
            )

            continue

        # --------------------------------------------------------
        # Plan metrics
        # --------------------------------------------------------

        trc_valid = (
            result.get(
                "trc_valid"
            )
        )

        plan_repairs = (
            result.get(
                "plan_repairs",
                0,
            )
            or 0
        )

        if trc_valid is True:
            valid_plans += 1
            plan_evaluated += 1

        elif trc_valid is False:
            invalid_final_plans += 1
            plan_evaluated += 1

        if plan_repairs > 0:
            repaired_plans += 1

        # --------------------------------------------------------
        # Prediction
        # --------------------------------------------------------

        if (
            not pred_sql
            or not pred_sql.strip()
        ):

            empty_predictions += 1

        print(
            (
                "Predicted SQL: "
                f"{pred_sql}"
            ),
            flush=True,
        )

        print(
            (
                "Gold SQL:      "
                f"{gold_sql}"
            ),
            flush=True,
        )

        # --------------------------------------------------------
        # Execute prediction and gold.
        # --------------------------------------------------------

        (
            pred_res,
            pred_err,
        ) = execute_sql(
            db_path,
            pred_sql,
        )

        (
            gold_res,
            gold_err,
        ) = execute_sql(
            db_path,
            gold_sql,
        )

        # --------------------------------------------------------
        # Width diagnostics.
        # --------------------------------------------------------

        width_mismatch = False

        if (
            pred_res is not None
            and gold_res is not None
            and pred_res
            and gold_res
        ):

            pred_width = (
                len(
                    pred_res[0]
                )
            )

            gold_width = (
                len(
                    gold_res[0]
                )
            )

            if (
                pred_width
                != gold_width
            ):

                width_mismatch = True
                column_width_mismatches += 1

                print(
                    (
                        "DEBUG COLUMN WIDTH MISMATCH: "
                        f"pred={pred_width}, "
                        f"gold={gold_width}"
                    ),
                    flush=True,
                )

                print(
                    (
                        "DEBUG PRED RESULT: "
                        f"{pred_res[:3]}"
                    ),
                    flush=True,
                )

                print(
                    (
                        "DEBUG GOLD RESULT: "
                        f"{gold_res[:3]}"
                    ),
                    flush=True,
                )

        # --------------------------------------------------------
        # Match.
        # --------------------------------------------------------

        matched = (
            compare_results(
                pred_res,
                gold_res,
                gold_sql,
                pred_sql,
            )
        )

        if matched:

            execution_matches += 1

            deterministic_repairs = (
                result.get(
                    "deterministic_repairs",
                    0,
                )
                or 0
            )

            llm_repairs = (
                result.get(
                    "repairs",
                    0,
                )
                or 0
            )

            if (
                deterministic_repairs == 0
                and llm_repairs == 0
            ):

                first_pass_successes += 1

            else:

                repaired_successes += 1

                if (
                    deterministic_repairs
                    > 0
                ):

                    deterministic_repair_successes += 1

                if llm_repairs > 0:
                    llm_repair_successes += 1

            print(
                "--> Result: SUCCESS (EX Match)",
                flush=True,
            )

            if (
                deterministic_repairs
                or llm_repairs
                or plan_repairs
            ):

                print(
                    (
                        "    Repair path: "
                        f"plan={plan_repairs}, "
                        f"deterministic="
                        f"{deterministic_repairs}, "
                        f"llm={llm_repairs}"
                    ),
                    flush=True,
                )

        else:

            if (
                not pred_sql
                or not pred_sql.strip()
            ):

                error_message = (
                    "Empty SQL prediction."
                )

            elif pred_err:

                runtime_failures += 1

                error_message = (
                    "Prediction execution error: "
                    f"{pred_err}"
                )

            elif gold_err:

                error_message = (
                    "Gold query execution error: "
                    f"{gold_err}"
                )

            elif width_mismatch:

                error_message = (
                    "Output column count mismatch."
                )

            else:

                error_message = (
                    "Mismatch in query result set."
                )

            print(
                (
                    "--> Result: FAILED "
                    f"({error_message})"
                ),
                flush=True,
            )

        print(
            "-" * 72,
            flush=True,
        )

        if (
            index + 1
        ) % 20 == 0:

            torch.cuda.empty_cache()

    # ============================================================
    # Summary
    # ============================================================

    accuracy = (
        execution_matches
        / total_eval
        * 100
        if total_eval
        else 0.0
    )

    first_pass_accuracy = (
        first_pass_successes
        / total_eval
        * 100
        if total_eval
        else 0.0
    )

    repaired_accuracy = (
        repaired_successes
        / total_eval
        * 100
        if total_eval
        else 0.0
    )

    plan_validity = (
        valid_plans
        / plan_evaluated
        * 100
        if plan_evaluated
        else None
    )

    print(
        "\n"
        + "=" * 60,
        flush=True,
    )

    print(
        " Evaluation Benchmark Complete",
        flush=True,
    )

    print(
        "=" * 60,
        flush=True,
    )

    print(
        (
            f" Evaluated Queries:       "
            f"{total_eval}"
        ),
        flush=True,
    )

    print(
        (
            f" Execution Matches:       "
            f"{execution_matches}"
        ),
        flush=True,
    )

    print(
        (
            f" Execution Accuracy:      "
            f"{accuracy:.2f}%"
        ),
        flush=True,
    )

    print(
        (
            f" First-Pass Successes:    "
            f"{first_pass_successes} "
            f"({first_pass_accuracy:.2f}%)"
        ),
        flush=True,
    )

    print(
        (
            f" Repaired Successes:      "
            f"{repaired_successes} "
            f"({repaired_accuracy:.2f}%)"
        ),
        flush=True,
    )

    print(
        (
            " Deterministic Repair Successes: "
            f"{deterministic_repair_successes}"
        ),
        flush=True,
    )

    print(
        (
            " LLM Repair Successes:   "
            f"{llm_repair_successes}"
        ),
        flush=True,
    )

    print(
        (
            f" Empty Predictions:       "
            f"{empty_predictions}"
        ),
        flush=True,
    )

    print(
        (
            f" Runtime Failures:        "
            f"{runtime_failures}"
        ),
        flush=True,
    )

    print(
        (
            f" Column Width Mismatches: "
            f"{column_width_mismatches}"
        ),
        flush=True,
    )

    print(
        (
            f" Missing DBs Skipped:     "
            f"{missing_dbs}"
        ),
        flush=True,
    )

    print(
        "-" * 60,
        flush=True,
    )

    if plan_evaluated:
        print(
            (
                f" Valid Final Plans:       "
                f"{valid_plans} "
                f"({plan_validity:.2f}%)"
            ),
            flush=True,
        )
    else:
        print(
            " Valid Final Plans:       N/A",
            flush=True,
        )

    print(
        (
            f" Queries with Plan Repair:"
            f" {repaired_plans}"
        ),
        flush=True,
    )

    if plan_evaluated:
        print(
            (
                f" Invalid Final Plans:     "
                f"{invalid_final_plans}"
            ),
            flush=True,
        )
    else:
        print(
            " Invalid Final Plans:     N/A",
            flush=True,
        )

    print(
        "=" * 60
        + "\n",
        flush=True,
    )


if __name__ == "__main__":

    evaluate_spider(
        max_samples=1034
    )