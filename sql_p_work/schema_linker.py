import sqlite3
import re
from typing import Dict, Any, List

class SchemaLinker:
    def __init__(self):
        pass

    def _get_database_schema(self, db_path: str) -> Dict[str, List[str]]:
        """Retrieves table and column mapping from SQLite database."""
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [row[0] for row in cursor.fetchall() if row[0] != 'sqlite_sequence']
        
        schema = {}
        for table in tables:
            cursor.execute(f"PRAGMA table_info({table});")
            cols = [row[1] for row in cursor.fetchall()]
            schema[table] = cols
        conn.close()
        return schema

    def _match_cell_values(self, db_path: str, nl_query: str, schema: Dict[str, List[str]]) -> Dict[str, List[str]]:
        """Scans string columns in SQLite for exact or partial matches to question keywords."""
        words = [w.strip("?,.'\"") for w in nl_query.split() if len(w) > 3]
        matched_values = {}

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cursor = conn.cursor()

        for table, cols in schema.items():
            for word in words:
                for col in cols:
                    try:
                        cursor.execute(f"SELECT DISTINCT {col} FROM {table} WHERE {col} LIKE ? LIMIT 3;", (f"%{word}%",))
                        rows = cursor.fetchall()
                        if rows:
                            key = f"{table}.{col}"
                            matched_values[key] = [str(r[0]) for r in rows if r[0] is not None]
                    except Exception:
                        continue
        conn.close()
        return matched_values

    def extract_schema(self, db_path: str, nl_query: str) -> str:
        """Constructs schema ontology including database cell-value groundings."""
        schema = self._get_database_schema(db_path)
        cell_matches = self._match_cell_values(db_path, nl_query, schema)

        schema_str = "DATABASE SCHEMA ONTOLOGY:\n"
        for table, cols in schema.items():
            schema_str += f"Table: {table}\n  Columns: {', '.join(cols)}\n"

        if cell_matches:
            schema_str += "\nCELL-VALUE GROUNDINGS (Sample Database Matches):\n"
            for col_ref, val_list in cell_matches.items():
                schema_str += f"  - Column {col_ref} contains values: {val_list}\n"

        return schema_str