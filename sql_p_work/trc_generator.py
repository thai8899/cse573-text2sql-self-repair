# sql_p_work/trc_generator.py
import logging
from .prompts.trc_prompts import build_trc_prompt

logger = logging.getLogger(__name__)

class TRCGenerator:
    def __init__(self, model_runner=None):
        self.model_runner = model_runner

    def generate(self, nl_query: str, schema_ontology: str) -> str:
        prompt = f"""### Task
Translate the Natural Language query into an explicit Extended Tuple Relational Calculus (E-TRC) logical blueprint.

### Database Schema Ontology
{schema_ontology}

### Question
{nl_query}

### Rules for E-TRC Generation
1. Express logic as: {{ t | ∃ e ∈ Table ( Predicates ∧ t.attr = e.attr ) }}
2. Explicitly bind foreign key equality constraints for joins.
3. State explicit aggregate terms: COUNT, SUM, AVG, MIN, MAX.

### E-TRC Expression
```trc
"""
        if self.model_runner:
            raw_response = self.model_runner(prompt)
            # Extract content inside ```trc ... ``` if present
            if "```" in raw_response:
                trc = raw_response.split("```")[1].replace("trc", "").strip()
                return trc
            return raw_response.strip()
            
        # Standard structural fallback blueprint
        return f"{{ t | ∃ e ∈ database_tables ( P(e) ∧ t.result = e.attribute ) }}"