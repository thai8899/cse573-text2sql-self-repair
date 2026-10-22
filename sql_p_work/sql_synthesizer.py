import re
from typing import Dict, Any

class SQLSynthesizer:
    def __init__(self, model_runner):
        self.model_runner = model_runner

    def _clean_sql_output(self, raw_output: str) -> str:
        """Strips markdown code blocks, conversational text, and trailing artifacts."""
        if not raw_output or not raw_output.strip():
            return ""
            
        match = re.search(r"```(?:sql)?\s*(.*?)\s*```", raw_output, re.DOTALL | re.IGNORECASE)
        if match:
            sql = match.group(1).strip()
        else:
            sql = raw_output.strip()

        sql = re.sub(r"```.*$", "", sql, flags=re.DOTALL).strip()

        if not sql:
            return ""

        sql = sql.rstrip(";") + ";"
        return sql

    def synthesize(self, nl_query: str, trc_expression: str, schema_ontology: Dict[str, Any]) -> str:
        prompt = f"""### Task
Generate a SQL query to answer the following question based on the logical TRC specification and database schema.

### Database Schema
{schema_ontology}

### TRC Logic Blueprint
{trc_expression}

### Question
{nl_query}

### SQL
```sql
"""
        raw_response = self.model_runner(prompt)
        cleaned = self._clean_sql_output(raw_response)
        if cleaned and not cleaned.upper().startswith("SELECT"):
            cleaned = "SELECT " + cleaned.lstrip()
        return cleaned

    def repair(self, bad_sql: str, error_feedback: str, schema_ontology: Dict[str, Any], repair_prompt: str = None) -> str:
        """Executes self-repair generation using database engine diagnostic feedback."""
        if repair_prompt:
            prompt = repair_prompt
        else:
            prompt = f"""### Task
Correct the SQL query to fix the database execution error.

### Database Schema
{schema_ontology}

### Failed Query
{bad_sql}

### Database Error
{error_feedback}

### SQL
```sql
"""
        raw_response = self.model_runner(prompt)
        cleaned = self._clean_sql_output(raw_response)
        if cleaned and not cleaned.upper().startswith("SELECT"):
            cleaned = "SELECT " + cleaned.lstrip()
        return cleaned