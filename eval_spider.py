import argparse
import json
import logging
import os
import sqlite3
from collections import Counter

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from sql_p_work.orchestrator import Text2SQLOrchestrator


logging.basicConfig(level=logging.WARNING)


class EvaluationHFRunner:
    def __init__(self, model_name: str = "defog/sqlcoder-7b-2"):
        print(f"Loading {model_name} onto GPU for evaluation...", flush=True)
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_name,
            dtype=torch.float16,
            device_map="auto",
        )
        print("Model loaded successfully!", flush=True)

    @torch.inference_mode()
    def generate(self, prompt: str, **kwargs) -> str:
        inputs = self.tokenizer(prompt, return_tensors="pt").to("cuda")
        input_length = inputs.input_ids.shape[-1]

        params = {
            "max_new_tokens": 300,
            "do_sample": False,
            "num_beams": 1,
            "eos_token_id": self.tokenizer.eos_token_id,
            "pad_token_id": self.tokenizer.eos_token_id,
        }
        params.update(kwargs)

        # Transformers rejects temperature when sampling is disabled in some versions.
        if not params.get("do_sample", False):
            params.pop("temperature", None)
            params.pop("top_p", None)
            params.pop("top_k", None)

        outputs = self.model.generate(**inputs, **params)
        new_tokens = outputs[0][input_length:]
        return self.tokenizer.decode(new_tokens, skip_special_tokens=True)

    def __call__(self, prompt: str, **kwargs) -> str:
        return self.generate(prompt, **kwargs)


def execute_sql(db_path: str, sql_query: str):
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cursor = conn.cursor()
        cursor.execute(sql_query)
        return cursor.fetchall(), None
    except Exception as exc:
        return None, str(exc)
    finally:
        if conn is not None:
            conn.close()


def has_top_level_order_by(sql_query: str) -> bool:
    """Conservative approximation for order-sensitive gold queries."""
    try:
        import sqlglot
        from sqlglot import exp
        parsed = sqlglot.parse_one(sql_query, read="sqlite")
        return parsed.find(exp.Order) is not None
    except Exception:
        return "order by" in sql_query.lower()


def canonicalize_unordered(rows):
    """Ignore row order while preserving duplicate multiplicity."""
    def key(row):
        return tuple((type(value).__name__, repr(value)) for value in row)
    return sorted(rows, key=key)


def execution_match(pred_sql, gold_sql, pred_rows, gold_rows) -> bool:
    """Local EX approximation. Prefer Spider's official evaluator for final reporting."""
    if pred_rows is None or gold_rows is None:
        return False

    if pred_rows and gold_rows and len(pred_rows[0]) != len(gold_rows[0]):
        return False

    # Gold ORDER BY makes order observable.
    if has_top_level_order_by(gold_sql):
        return pred_rows == gold_rows

    return canonicalize_unordered(pred_rows) == canonicalize_unordered(gold_rows)


def classify_failure(pred_error: str, status_error: str) -> str:
    text = f"{pred_error or ''} {status_error or ''}".lower()
    if "no such column" in text or "no such table" in text or "ambiguous column" in text:
        return "schema"
    if "syntax" in text or "unrecognized token" in text or "incomplete input" in text:
        return "syntax"
    if "aggregate" in text:
        return "aggregate"
    if "semantic" in text:
        return "semantic_verifier"
    return "result_mismatch"


def evaluate_spider(
    dev_json_path="spider/dev.json",
    db_dir="spider/database",
    max_samples=1034,
    start_index=0,
    model_name="defog/sqlcoder-7b-2",
    output_json=None,
):
    if not os.path.exists(dev_json_path):
        raise FileNotFoundError(f"Spider dev file not found: {dev_json_path}")
    if not os.path.isdir(db_dir):
        raise FileNotFoundError(f"Spider database directory not found: {db_dir}")

    with open(dev_json_path, "r", encoding="utf-8") as f:
        all_data = json.load(f)

    if start_index < 0:
        raise ValueError("start_index must be >= 0")
    if start_index >= len(all_data):
        raise ValueError(
            f"start_index={start_index} is outside the dataset of size {len(all_data)}."
        )

    end_index = min(start_index + max_samples, len(all_data))
    dev_data = all_data[start_index:end_index]

    model_runner = EvaluationHFRunner(model_name)
    orchestrator = Text2SQLOrchestrator(model_runner=model_runner, max_retries=3)

    ex_matches = 0
    total_eval = 0
    first_pass_success = 0
    repaired_success = 0
    failure_types = Counter()
    saved_results = []

    print("\n" + "=" * 72, flush=True)
    print(f" Starting Spider Benchmark Evaluation ({len(dev_data)} Samples)", flush=True)
    print(f" Sample Range: {start_index}..{end_index - 1}", flush=True)
    print("=" * 72 + "\n", flush=True)

    for local_i, sample in enumerate(dev_data):
        absolute_i = start_index + local_i
        question = sample["question"]
        db_id = sample["db_id"]
        gold_sql = sample["query"]
        db_path = os.path.join(db_dir, db_id, f"{db_id}.sqlite")

        if not os.path.exists(db_path):
            print(f"[{absolute_i + 1}] SKIP: missing DB {db_path}", flush=True)
            continue

        total_eval += 1
        print(f"[{absolute_i + 1}/{len(all_data)}] Database: {db_id}", flush=True)
        print(f"Question: {question}", flush=True)

        result = orchestrator.process_query(question, db_path)
        pred_sql = result.get("sql", "")

        print(f"Predicted SQL: {pred_sql}", flush=True)
        print(f"Gold SQL:      {gold_sql}", flush=True)

        pred_rows, pred_err = execute_sql(db_path, pred_sql)
        gold_rows, gold_err = execute_sql(db_path, gold_sql)

        matched = execution_match(pred_sql, gold_sql, pred_rows, gold_rows)

        if matched:
            ex_matches += 1
            repairs = result.get("repairs")
            if repairs is None:
                repairs = max(0, int(result.get("attempts", 1)) - 1)
            if repairs == 0:
                first_pass_success += 1
            else:
                repaired_success += 1
            print("--> Result: SUCCESS (EX Match)", flush=True)
        else:
            message = pred_err or "Mismatch in query result set."
            failure_types[classify_failure(pred_err, result.get("error"))] += 1
            print(f"--> Result: FAILED ({message})", flush=True)

        saved_results.append({
            "index": absolute_i,
            "db_id": db_id,
            "question": question,
            "gold_sql": gold_sql,
            "pred_sql": pred_sql,
            "pipeline_status": result.get("status"),
            "attempts": result.get("attempts"),
            "repairs": result.get("repairs"),
            "pipeline_error": result.get("error"),
            "execution_match": matched,
            "prediction_error": pred_err,
            "gold_error": gold_err,
        })

        print("-" * 72, flush=True)

        if total_eval % 20 == 0 and torch.cuda.is_available():
            torch.cuda.empty_cache()

    accuracy = (100.0 * ex_matches / total_eval) if total_eval else 0.0

    print("\n" + "=" * 58, flush=True)
    print(" Evaluation Benchmark Complete", flush=True)
    print(f" Evaluated Queries:       {total_eval}", flush=True)
    print(f" Execution Matches:       {ex_matches}", flush=True)
    print(f" Execution Accuracy:      {accuracy:.2f}%", flush=True)
    print(f" First-pass Successes:    {first_pass_success}", flush=True)
    print(f" Repaired Successes:      {repaired_success}", flush=True)
    print(" Failure Categories:", flush=True)
    for category, count in failure_types.most_common():
        print(f"   {category:22s} {count}", flush=True)
    print("=" * 58 + "\n", flush=True)

    if output_json:
        with open(output_json, "w", encoding="utf-8") as f:
            json.dump(saved_results, f, indent=2)
        print(f"Saved detailed results to {output_json}", flush=True)

    return {
        "evaluated": total_eval,
        "execution_matches": ex_matches,
        "execution_accuracy": accuracy,
        "first_pass_successes": first_pass_success,
        "repaired_successes": repaired_success,
        "failure_categories": dict(failure_types),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate the agentic Text-to-SQL pipeline on Spider dev.")
    parser.add_argument("--dev-json", default="spider/dev.json")
    parser.add_argument("--db-dir", default="spider/database")
    parser.add_argument("--max-samples", type=int, default=1034)
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--model", default="defog/sqlcoder-7b-2")
    parser.add_argument("--output-json", default=None)
    args = parser.parse_args()

    evaluate_spider(
        dev_json_path=args.dev_json,
        db_dir=args.db_dir,
        max_samples=args.max_samples,
        start_index=args.start_index,
        model_name=args.model,
        output_json=args.output_json,
    )
