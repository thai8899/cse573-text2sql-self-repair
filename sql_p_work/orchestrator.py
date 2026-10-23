import logging
from typing import Dict, Any

from .schema_linker import SchemaLinker
from .trc_generator import TRCGenerator
from .sql_synthesizer import SQLSynthesizer
from .verifier import SQLVerifier
from ast_verifier import ASTVerifier

logger = logging.getLogger(__name__)

class Text2SQLOrchestrator:
    def __init__(self, model_runner, max_retries: int = 3):
        self.schema_linker = SchemaLinker()
        self.trc_generator = TRCGenerator(model_runner)
        self.sql_synthesizer = SQLSynthesizer(model_runner)
        self.verifier = SQLVerifier()
        self.ast_verifier = ASTVerifier()
        self.max_retries = max_retries

    def format_repair_prompt(
        self, 
        nl_query: str, 
        schema_ontology: Any, 
        trc_str: str, 
        failed_sql: str, 
        parsed_error: str
    ) -> str:
        """
        Constructs a minimal repair prompt aligned with sqlcoder-7b-2 native fine-tuning distribution.
        """
        return (
            "### Task\n"
            "Fix the SQL query so it executes correctly on SQLite 3.\n\n"
            f"### Database Schema\n{schema_ontology}\n\n"
            f"### Question\n{nl_query}\n\n"
            f"### Failed SQL\n```sql\n{failed_sql}\n```\n\n"
            f"### SQLite Execution / Semantic Error\n{parsed_error}\n\n"
            "### Corrected SQL\n```sql\n"
        )

    def process_query(self, nl_query: str, db_path: str) -> Dict[str, Any]:
        # Step 1: Extract Schema Ontology
        schema_ontology = self.schema_linker.extract_schema(db_path, nl_query)

        # Step 2: Generate TRC Logic Blueprint
        trc_expression = self.trc_generator.generate(nl_query, schema_ontology)

        # Step 3: Synthesize Initial SQL
        sql_candidate = self.sql_synthesizer.synthesize(
            nl_query=nl_query,
            trc_expression=trc_expression,
            schema_ontology=schema_ontology
        )

        # Step 4: Verification & Interactive Self-Repair Loop
        attempts = 0
        while attempts < self.max_retries:
            verification = self.verifier.verify(sql_candidate, db_path)

            if verification["is_valid"]:
                result_rows = verification.get("result", [])
                row_count = len(result_rows) if isinstance(result_rows, list) else -1

                # GATING RULE: Only check for silent AST semantic errors if query executed with 0 rows
                ast_mismatches = []
                if row_count == 0:
                    ast_mismatches = self.ast_verifier.detect_nl_ast_mismatch(sql_candidate, nl_query)

                if not ast_mismatches:
                    return {
                        "status": "success",
                        "sql": sql_candidate,
                        "trc": trc_expression,
                        "attempts": attempts + 1,
                        "error": None
                    }

                error_feedback = ast_mismatches[0]
                logger.warning(f"Attempt {attempts + 1} semantic mismatch (empty result set): {error_feedback}")
            else:
                error_feedback = verification["error"]
                logger.warning(f"Attempt {attempts + 1} runtime error: {error_feedback}")

            repair_prompt = self.format_repair_prompt(
                nl_query=nl_query,
                schema_ontology=schema_ontology,
                trc_str=trc_expression,
                failed_sql=sql_candidate,
                parsed_error=error_feedback
            )

            sql_candidate = self.sql_synthesizer.repair(
                bad_sql=sql_candidate,
                error_feedback=error_feedback,
                schema_ontology=schema_ontology,
                repair_prompt=repair_prompt
            )
            attempts += 1

        return {
            "status": "failed",
            "sql": sql_candidate,
            "trc": trc_expression,
            "attempts": attempts,
            "error": "Exceeded max repair retries"
        }