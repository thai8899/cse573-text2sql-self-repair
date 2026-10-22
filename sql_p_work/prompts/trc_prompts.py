# sql_p_work/prompts/trc_prompts.py

TRC_SYSTEM_PROMPT = """You are a logic engine specializing in formal database query languages. 
Your task is to translate a Natural Language query into an explicit Tuple Relational Calculus (TRC) expression based on the provided database schema ontology.

Rules for TRC Generation:
1. Express queries using formal TRC notation: { t | P(t) }, where t is the result tuple and P(t) is a logical predicate.
2. Explicitly bind all entity variables (e.g., ∃s ∈ singers) and state join conditions as equality predicates (e.g., s.stadium_id = t.stadium_id).
3. Explicitly state filter conditions, projection attributes, and aggregations (e.g., COUNT, SUM, AVG, MIN, MAX).
4. Do NOT output SQL syntax. Only generate the TRC logical expression.

Example Input:
Natural Language: "How many singers are from France?"
Schema Ontology:
├── Entity: singers
│   * singer_id [Type: Numeric Identifier/Quantity]
│   * name [Type: String/Categorical]
│   * country [Type: String/Categorical]

Example Output:
TRC: { t | ∃s ∈ singers (s.country = 'France' ∧ t.count = COUNT(s.singer_id)) }
"""

def build_trc_prompt(nl_query: str, schema_ontology: str) -> str:
    return f"""{TRC_SYSTEM_PROMPT}

Database Schema Ontology:
{schema_ontology}

Natural Language Query:
"{nl_query}"

Generated TRC Expression:"""