import json
import logging
import os
import sqlite3
import sys
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from sql_p_work.orchestrator import Text2SQLOrchestrator

logging.basicConfig(level=logging.WARNING)


class EvaluationHFRunner:

  def __init__(self, model_name: str = "defog/sqlcoder-7b-2"):
    print(
        f"Loading {model_name} onto GPU for evaluation...",
        flush=True,
    )
    self.tokenizer = AutoTokenizer.from_pretrained(model_name)
    self.model = AutoModelForCausalLM.from_pretrained(
        model_name, torch_dtype=torch.float16, device_map="auto"
    )
    print("Model loaded successfully!", flush=True)

  @torch.inference_mode()  # Prevents autograd memory leaks across 1034 queries
  def generate(self, prompt: str) -> str:
    inputs = self.tokenizer(prompt, return_tensors="pt").to("cuda")
    input_length = inputs.input_ids.shape[-1]

    outputs = self.model.generate(
        **inputs,
        max_new_tokens=250,
        do_sample=False,
        num_beams=1,
        eos_token_id=self.tokenizer.eos_token_id,
        pad_token_id=self.tokenizer.eos_token_id,
    )

    new_tokens = outputs[0][input_length:]
    return self.tokenizer.decode(new_tokens, skip_special_tokens=True)

  def __call__(self, prompt: str) -> str:
    return self.generate(prompt)


def execute_sql(db_path: str, sql_query: str):
  try:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    cursor = conn.cursor()
    cursor.execute(sql_query)
    results = cursor.fetchall()
    conn.close()
    return set(results), None
  except Exception as e:
    return None, str(e)


def evaluate_spider(
    dev_json_path="spider/dev.json",
    db_dir="spider/database",
    max_samples=1034,
):
  if not os.path.exists(dev_json_path):
    print(f"Error: {dev_json_path} not found.", flush=True)
    return

  with open(dev_json_path, "r") as f:
    dev_data = json.load(f)[:max_samples]

  model_runner = EvaluationHFRunner("defog/sqlcoder-7b-2")
  orchestrator = Text2SQLOrchestrator(model_runner=model_runner, max_retries=3)

  ex_matches = 0
  total_eval = 0

  print(
      "\n========================================================================",
      flush=True,
  )
  print(
      f" Starting Spider Benchmark Evaluation ({len(dev_data)} Samples)",
      flush=True,
  )
  print(
      "========================================================================\n",
      flush=True,
  )

  for i, sample in enumerate(dev_data):
    question = sample["question"]
    db_id = sample["db_id"]
    gold_sql = sample["query"]
    db_path = os.path.join(db_dir, db_id, f"{db_id}.sqlite")

    if not os.path.exists(db_path):
      continue

    total_eval += 1
    print(f"[{i+1}/{len(dev_data)}] Database: {db_id}", flush=True)
    print(f"Question: {question}", flush=True)

    res = orchestrator.process_query(question, db_path)
    pred_sql = res["sql"]

    print(f"Predicted SQL: {pred_sql}", flush=True)
    print(f"Gold SQL:      {gold_sql}", flush=True)

    pred_res, pred_err = execute_sql(db_path, pred_sql)
    gold_res, gold_err = execute_sql(db_path, gold_sql)

    if pred_res is not None and gold_res is not None and pred_res == gold_res:
      ex_matches += 1
      print("--> Result: SUCCESS (EX Match)", flush=True)
    else:
      err_msg = pred_err if pred_err else "Mismatch in query result set."
      print(f"--> Result: FAILED ({err_msg})", flush=True)

    print("-" * 72, flush=True)

    # Periodically release PyTorch memory cache
    if (i + 1) % 20 == 0:
      torch.cuda.empty_cache()

  ex_accuracy = (ex_matches / total_eval * 100) if total_eval > 0 else 0
  print("\n==================================================", flush=True)
  print(" Evaluation Benchmark Complete", flush=True)
  print(f" Evaluated Queries:   {total_eval}", flush=True)
  print(f" Execution Matches:   {ex_matches}", flush=True)
  print(f" Execution Accuracy:  {ex_accuracy:.2f}%", flush=True)
  print("==================================================\n", flush=True)


if __name__ == "__main__":
  evaluate_spider(max_samples=1034)