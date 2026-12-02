import torch
from transformers import AutoTokenizer, AutoModelForCausalLM

model_id = "defog/sqlcoder-7b-2"

print(f"Loading model {model_id} onto A100...")
tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModelForCausalLM.from_pretrained(
    model_id,
    torch_dtype=torch.bfloat16,
    device_map="auto"
)

# Example Schema + Question
schema = """
CREATE TABLE students (
    student_id INT PRIMARY KEY,
    first_name VARCHAR(50),
    last_name VARCHAR(50),
    gpa DECIMAL(3, 2),
    major VARCHAR(50)
);
"""

question = "Find all students majoring in Computer Science who have a GPA higher than 3.5."

prompt = f"### Instructions:\nGiven the database schema:\n{schema}\nGenerate a valid SQL query to answer: {question}\n\n### Response:"

inputs = tokenizer(prompt, return_tensors="pt").to("cuda")
outputs = model.generate(**inputs, max_new_tokens=150, temperature=0.1)

print("\n--- Generated SQL Query ---")
print(tokenizer.decode(outputs[0], skip_special_tokens=True))
