import sqlite3
import re
from typing import Dict, Any

class SQLVerifier:
    def __init__(self, flag_empty_results: bool = False):
        self.flag_empty_results = flag_empty_results

    @staticmethod
    def _classify_error(error_message: str) -> str:
        lower = error_message.lower()
        if any(phrase in lower for phrase in ("no such column", "no such table", "ambiguous column", "has no column named")):
            return "schema"
        if any(phrase in lower for phrase in ("syntax error", "incomplete input", "unrecognized token", "near ")):
            return "syntax"
        if "misuse of aggregate" in lower:
            return "aggregate"
        return "execution"

    def verify(self, sql_query: str, db_path: str) -> Dict[str, Any]:
        if not sql_query or not sql_query.strip():
            return {
                "is_valid": False,
                "error_type": "syntax",
                "error": "Empty SQL query.",
                "results": None,
            }

        conn = None
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cursor = conn.cursor()
            cursor.execute(sql_query)
            results = cursor.fetchall()
            
            return {
                "is_valid": True,
                "error_type": None,
                "error": None,
                "results": results
            }
        except Exception as e:
            err_msg = str(e)
            return {
                "is_valid": False,
                "error_type": self._classify_error(err_msg),
                "error": err_msg,
                "results": None
            }
        finally:
            if conn is not None:
                conn.close()