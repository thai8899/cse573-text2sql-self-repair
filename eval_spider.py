import json
import torch
from datasets import load_dataset
from transformers import AutoTokenizer, AutoModelForCausalLM
from tqdm import tqdm

# 1. Load Model and Tokenizer
model_id = "defog/sqlcoder-7b-2"
print(f"Loading {model_id} onto GPU...")

tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModelForCausalLM.from_pretrained(
    model_id,
    torch_dtype=torch.bfloat16,
    device_map="auto"
)

# 2. Load Spider Validation Dataset
print("Loading Spider evaluation split...")
dataset = load_dataset("xlangai/spider", split="validation")

results = []

# 3. Evaluation Loop
print(f"Running inference over {len(dataset)} validation examples...")
for i, item in enumerate(tqdm(dataset.select(range(50)))):  # Evaluates first 50 samples for test
    db_id = item["db_id"]
    question = item["question"]
    gold_sql = item["query"]
    
    # Extract schema details if available in dataset structure
    prompt = f"### Instructions:\nGiven the database schema for '{db_id}':\nGenerate a valid SQL query for: {question}\n\n### Response:"

    inputs = tokenizer(prompt, return_tensors="pt").to("cuda")
    with torch.no_grad():
        outputs = model.generate(
            **inputs, 
            max_new_tokens=150, 
            pad_token_id=tokenizer.eos_token_id
        )
    
    raw_response = tokenizer.decode(outputs[0], skip_special_tokens=True)
    
    # Parse generated SQL out of response
    pred_sql = raw_response.split("### Response:")[-1].strip() if "### Response:" in raw_response else raw_response.strip()

    results.append({
        "index": i,
        "db_id": db_id,
        "question": question,
        "gold_sql": gold_sql,
        "pred_sql": pred_sql
    })

# 4. Save Predictions for Evaluation
output_file = "spider_predictions.json"
with open(output_file, "w") as f:
    json.dump(results, f, indent=2)

print(f"\nEvaluation complete! Saved predictions to {output_file}")
