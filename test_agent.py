import torch
import json
from transformers import AutoTokenizer, AutoModelForCausalLM

from sql_p_work.orchestrator import Text2SQLOrchestrator

def main():
    print("Loading defog/sqlcoder-7b-2 onto A100 GPU...")
    model_id = "defog/sqlcoder-7b-2"
    
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        torch_dtype=torch.float16,
        device_map="auto"
    )
    print("Model loaded successfully!")

    def hf_model_runner(prompt: str) -> str:
        inputs = tokenizer(prompt, return_tensors="pt").to("cuda")
        outputs = model.generate(**inputs, max_new_tokens=300, do_sample=False)
        full_output = tokenizer.decode(outputs[0], skip_special_tokens=True)
        return full_output[len(prompt):]

    orchestrator = Text2SQLOrchestrator(model_runner=hf_model_runner, max_retries=3)

    test_db_path = "shop.sqlite"
    test_query = "What is the total order amount for Alice?"

    print(f"\nProcessing Query: '{test_query}'")
    result = orchestrator.process_query(nl_query=test_query, db_path=test_db_path)

    print("\n--- Pipeline Result ---")
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()