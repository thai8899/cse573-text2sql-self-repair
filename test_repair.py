import logging
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from sql_p_work.orchestrator import Text2SQLOrchestrator
from sql_p_work.verifier import SQLVerifier

logging.basicConfig(level=logging.INFO)

class StandaloneHFRunner:
    def __init__(self, model_name: str = "defog/sqlcoder-7b-2"):
        print(f"Loading {model_name} onto GPU...")
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_name,
            torch_dtype=torch.float16,
            device_map="auto"
        )
        print("Model loaded successfully!")

    def generate(self, prompt: str) -> str:
        inputs = self.tokenizer(prompt, return_tensors="pt").to("cuda")
        input_length = inputs.input_ids.shape[-1]
        
        outputs = self.model.generate(
            **inputs,
            max_new_tokens=250,
            do_sample=False,
            num_beams=1,
            eos_token_id=self.tokenizer.eos_token_id,
            pad_token_id=self.tokenizer.eos_token_id
        )
        
        new_tokens = outputs[0][input_length:]
        decoded = self.tokenizer.decode(new_tokens, skip_special_tokens=True)
        return decoded

    def __call__(self, prompt: str) -> str:
        return self.generate(prompt)

def test_forced_repair():
    print("=== 1. Testing Standalone SQLVerifier Error Parser ===")
    verifier = SQLVerifier(db_path="shop.sqlite")

    bad_col_sql = "SELECT invalid_column_name FROM customers;"
    result = verifier.verify(bad_col_sql)
    print(f"Verification Result: {result}")
    print(f"Parsed Error Message: {result['error']}\n")

    print("=== 2. Testing End-to-End Orchestrator Pipeline ===")
    model_runner = StandaloneHFRunner(model_name="defog/sqlcoder-7b-2")
    orchestrator = Text2SQLOrchestrator(model_runner=model_runner, max_retries=3)

    query = "List customer names and their total order amounts."
    res = orchestrator.process_query(query, db_path="shop.sqlite")
    print("\n=== Pipeline Repair Result ===")
    print(res)

if __name__ == "__main__":
    test_forced_repair()