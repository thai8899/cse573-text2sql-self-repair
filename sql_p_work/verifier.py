import sqlite3
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)

class SQLVerifier:
    def __init__(self, flag_empty_results: bool = False):
        self.flag_empty_results = flag_empty_results

    def verify(self, sql_query: str, db_path: str) -> Dict[str, Any]:
        """
        Executes query against SQLite database and checks for syntax, schema, and semantic errors.
        """
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cursor = conn.cursor()
            cursor.execute(sql_query)
            results = cursor.fetchall()
            conn.close()

            # Heuristic 1: Flag empty result sets as potential silent semantic failures
            if self.flag_empty_results and len(results) == 0:
                # Exclude queries that explicitly ask for non-existence or count=0
                if not any(k in sql_query.lower() for k in ["not in", "not exists", "count("]):
                    return {
                        "is_valid": False,
                        "error": "EMPTY RESULT: Query executed but returned 0 rows. Verify JOIN ON conditions and WHERE filter values.",
                        "results": []
                    }

            return {
                "is_valid": True,
                "error": None,
                "results": results
            }

        except sqlite3.Error as e:
            err_msg = str(e)
            err_lower = err_msg.lower()

            if "no such column" in err_lower or "no such table" in err_lower:
                error_type = f"SCHEMA ERROR: {err_msg}"
            elif "syntax error" in err_lower or "near" in err_lower:
                error_type = f"SYNTAX ERROR: {err_msg}"
            else:
                error_type = f"EXECUTION ERROR: {err_msg}"

            return {
                "is_valid": False,
                "error": error_type,
                "results": None
            }