# sql_p_work/prompts/sql_prompts.py

SQL_SYNTHESIS_SYSTEM_PROMPT = """You are an expert SQL translation engine.
Your task is to translate an intermediate Tuple Relational Calculus (TRC) expression into a syntactically correct SQLite query grounded in the provided Database Schema Ontology.

Rules:
1. Generate valid SQLite syntax.
2. Ensure all JOIN conditions align with foreign key relationships specified in the Schema Ontology.
3. Output ONLY executable SQL inside ```sql markdown blocks. Do NOT include explanations.
"""

SQL_REPAIR_SYSTEM_PROMPT = """You are a SQL self-repair agent.
The generated SQL query failed database execution or safety checks. Fix the query using the error feedback provided.

Rules:
1. Fix syntax, invalid column/table names, or join errors indicated in the Error Feedback.
2. Output ONLY the corrected executable SQL inside ```sql markdown blocks.
"""

def build_sql_prompt(trc_expression: str, schema_ontology: str) -> str:
    return f"""{SQL_SYNTHESIS_SYSTEM_PROMPT}

Database Schema Ontology:
{schema_ontology}

Intermediate TRC Expression:
{trc_expression}

Generated SQLite Query:"""

def build_repair_prompt(bad_sql: str, error_feedback: str, schema_ontology: str) -> str:
    return f"""{SQL_REPAIR_SYSTEM_PROMPT}

Database Schema Ontology:
{schema_ontology}

Failed SQL Query:
{bad_sql}

Error Feedback:
{error_feedback}

Corrected SQLite Query:"""