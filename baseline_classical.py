import json
import re
from datasets import load_dataset
from huggingface_hub import hf_hub_download

def load_schema_catalog():
    """
    Downloads tables.json via Hugging Face Hub API (which is open on Sol).
    """
    try:
        print("Fetching Spider database schemas via Hugging Face Hub...")
        file_path = hf_hub_download(repo_id="xlangai/spider", filename="tables.json", repo_type="dataset")
        with open(file_path, "r") as f:
            tables_data = json.load(f)
            return {db["db_id"]: db["table_names_original"] for db in tables_data}
    except Exception as e:
        print(f"HF Hub catalog fetch failed ({e}). Falling back to heuristic entity extractor.")
        return {}

db_schemas = load_schema_catalog()

def classical_text2sql(question, db_id):
    """
    Classical rule-based baseline:
    1. Matches question tokens against database table names if catalog is present.
    2. Fallback: Extracts target entity nouns directly from the natural language question.
    """
    tables = db_schemas.get(db_id, [])
    
    if tables:
        matched = [t for t in tables if t.lower() in question.lower()]
        target_table = matched[0] if matched else tables[0]
    else:
        # Heuristic fallback: strip stop words and pick the first entity noun
        stopwords = {'how', 'many', 'what', 'is', 'are', 'the', 'of', 'in', 'do', 'we', 'have', 'list', 'show', 'all', 'find', 'get'}
        words = [w for w in re.findall(r'\b[a-zA-Z_]+\b', question.lower()) if w not in stopwords]
        target_table = words[0] if words else db_id

    return f"SELECT * FROM {target_table};"

# Test classical baseline on Spider validation set
print("Loading Spider validation dataset...")
dataset = load_dataset("xlangai/spider", split="validation")

sample = dataset[0]
db_id = sample["db_id"]
question = sample["question"]

pred_sql = classical_text2sql(question, db_id)

print("\n--- CLASSICAL BASELINE EVALUATION ---")
print(f"Database ID : {db_id}")
print(f"Question    : {question}")
print(f"Baseline SQL: {pred_sql}")
print(f"Gold SQL    : {sample['query']}\n")
