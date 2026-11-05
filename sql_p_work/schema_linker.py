import re
import sqlite3
from collections import deque
from difflib import SequenceMatcher
from typing import Dict, Any, List, Optional, Tuple


class SchemaLinker:
    """
    SQLite schema grounding and schema-repair support.

    Responsibilities:
      - exact tables and columns
      - PK/FK metadata
      - value grounding
      - safe identifier normalization:
            pet_id -> PetID
            stu_id -> StuID
      - cross-table column ownership:
            CARS_DATA.Model -> CAR_NAMES.Model
      - foreign-key path discovery between tables
    """

    def __init__(
        self,
        exact_value_limit: int = 5,
        fuzzy_value_limit: int = 3,
        max_distinct_values_for_fuzzy: int = 80,
    ):
        self.exact_value_limit = exact_value_limit
        self.fuzzy_value_limit = fuzzy_value_limit
        self.max_distinct_values_for_fuzzy = (
            max_distinct_values_for_fuzzy
        )

    # ============================================================
    # Identifier helpers
    # ============================================================

    @staticmethod
    def _quote_identifier(identifier: str) -> str:
        return '"' + identifier.replace('"', '""') + '"'

    @staticmethod
    def _normalize_identifier(identifier: str) -> str:
        """
        Used ONLY for matching.

        PetID  -> petid
        pet_id -> petid
        StuID  -> stuid
        """
        return re.sub(
            r"[^a-z0-9]",
            "",
            identifier.lower(),
        )

    # ============================================================
    # Schema introspection
    # ============================================================

    def _get_database_schema(
        self,
        db_path: str,
    ) -> Dict[str, Any]:

        conn = sqlite3.connect(
            f"file:{db_path}?mode=ro",
            uri=True,
        )

        try:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            )

            tables = [
                row[0]
                for row in cursor.fetchall()
            ]

            schema: Dict[str, Any] = {}

            for table in tables:

                quoted_table = self._quote_identifier(
                    table
                )

                # ------------------------------------------------
                # Columns
                # ------------------------------------------------

                cursor.execute(
                    f"PRAGMA table_info({quoted_table});"
                )

                columns = []

                for row in cursor.fetchall():

                    columns.append(
                        {
                            "name": row[1],
                            "type": row[2] or "UNKNOWN",
                            "not_null": bool(row[3]),
                            "default": row[4],
                            "pk": bool(row[5]),
                        }
                    )

                # ------------------------------------------------
                # Foreign keys
                # ------------------------------------------------

                cursor.execute(
                    f"PRAGMA foreign_key_list({quoted_table});"
                )

                foreign_keys = []

                for row in cursor.fetchall():

                    foreign_keys.append(
                        {
                            "from_column": row[3],
                            "to_table": row[2],
                            "to_column": row[4],
                        }
                    )

                schema[table] = {
                    "columns": columns,
                    "foreign_keys": foreign_keys,
                }

            return schema

        finally:
            conn.close()

    def get_schema(
        self,
        db_path: str,
    ) -> Dict[str, Any]:

        return self._get_database_schema(
            db_path
        )

    # ============================================================
    # Table / column lookup
    # ============================================================

    def _find_table_case_insensitive(
        self,
        schema: Dict[str, Any],
        table_name: str,
    ) -> Optional[str]:

        wanted = table_name.lower()

        for table in schema:

            if table.lower() == wanted:
                return table

        return None

    def _get_columns(
        self,
        schema: Dict[str, Any],
        table: str,
    ) -> List[str]:

        actual_table = (
            self._find_table_case_insensitive(
                schema,
                table,
            )
        )

        if actual_table is None:
            return []

        return [
            column["name"]
            for column
            in schema[actual_table]["columns"]
        ]

    def _resolve_column_on_table(
        self,
        schema: Dict[str, Any],
        table: str,
        proposed_column: str,
    ) -> Optional[str]:
        """
        Resolve harmless formatting differences only.

        pet_id -> PetID

        Does NOT move a column between tables.
        """

        actual_table = (
            self._find_table_case_insensitive(
                schema,
                table,
            )
        )

        if actual_table is None:
            return None

        columns = self._get_columns(
            schema,
            actual_table,
        )

        # Exact case-insensitive match.
        for column in columns:

            if (
                column.lower()
                == proposed_column.lower()
            ):
                return column

        wanted = self._normalize_identifier(
            proposed_column
        )

        matches = [
            column
            for column in columns
            if self._normalize_identifier(
                column
            ) == wanted
        ]

        if len(matches) == 1:
            return matches[0]

        return None

    # ============================================================
    # Global column ownership
    # ============================================================

    def find_column_owners(
        self,
        schema: Dict[str, Any],
        proposed_column: str,
    ) -> List[Tuple[str, str]]:
        """
        Find every table that owns a column matching the proposed
        identifier.

        Priority:
          1. exact case-insensitive match
          2. normalized identifier match

        Example:
            Model -> [("CAR_NAMES", "Model")]
        """

        exact_matches = []
        normalized_matches = []

        wanted_norm = self._normalize_identifier(
            proposed_column
        )

        for table, metadata in schema.items():

            for column in metadata["columns"]:

                column_name = column["name"]

                if (
                    column_name.lower()
                    == proposed_column.lower()
                ):

                    exact_matches.append(
                        (
                            table,
                            column_name,
                        )
                    )

                elif (
                    self._normalize_identifier(
                        column_name
                    )
                    == wanted_norm
                ):

                    normalized_matches.append(
                        (
                            table,
                            column_name,
                        )
                    )

        if exact_matches:
            return exact_matches

        return normalized_matches

    # ============================================================
    # Foreign-key graph
    # ============================================================

    def _build_fk_graph(
        self,
        schema: Dict[str, Any],
    ) -> Dict[str, List[Dict[str, str]]]:
        """
        Build an undirected traversal graph.

        Every FK can be traversed in either direction for join-path
        discovery.
        """

        graph: Dict[
            str,
            List[Dict[str, str]]
        ] = {
            table: []
            for table in schema
        }

        for table, metadata in schema.items():

            for fk in metadata[
                "foreign_keys"
            ]:

                target = (
                    self._find_table_case_insensitive(
                        schema,
                        fk["to_table"],
                    )
                )

                if target is None:
                    continue

                # Forward:
                # table.from_column = target.to_column
                graph[table].append(
                    {
                        "to_table": target,
                        "left_table": table,
                        "left_column": (
                            fk["from_column"]
                        ),
                        "right_table": target,
                        "right_column": (
                            fk["to_column"]
                        ),
                    }
                )

                # Reverse traversal.
                graph[target].append(
                    {
                        "to_table": table,
                        "left_table": target,
                        "left_column": (
                            fk["to_column"]
                        ),
                        "right_table": table,
                        "right_column": (
                            fk["from_column"]
                        ),
                    }
                )

        return graph

    def find_join_path(
        self,
        schema: Dict[str, Any],
        start_table: str,
        target_table: str,
    ) -> List[Dict[str, str]]:
        """
        BFS shortest FK path between two tables.

        Returns edges describing valid equality joins.
        """

        start = (
            self._find_table_case_insensitive(
                schema,
                start_table,
            )
        )

        target = (
            self._find_table_case_insensitive(
                schema,
                target_table,
            )
        )

        if start is None or target is None:
            return []

        if start == target:
            return []

        graph = self._build_fk_graph(
            schema
        )

        queue = deque(
            [
                (
                    start,
                    [],
                )
            ]
        )

        visited = {
            start
        }

        while queue:

            current, path = queue.popleft()

            for edge in graph.get(
                current,
                [],
            ):

                next_table = (
                    edge["to_table"]
                )

                if next_table in visited:
                    continue

                next_path = (
                    path
                    + [edge]
                )

                if next_table == target:
                    return next_path

                visited.add(
                    next_table
                )

                queue.append(
                    (
                        next_table,
                        next_path,
                    )
                )

        return []

    # ============================================================
    # SQL alias parsing
    # ============================================================

    def _extract_alias_map(
        self,
        sql: str,
        schema: Dict[str, Any],
    ) -> Dict[str, str]:

        alias_map: Dict[str, str] = {}

        pattern = re.compile(
            r"\b(?:FROM|JOIN)\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*))?",
            flags=re.IGNORECASE,
        )

        reserved = {
            "where",
            "join",
            "left",
            "right",
            "inner",
            "outer",
            "full",
            "cross",
            "on",
            "group",
            "order",
            "limit",
            "having",
            "union",
            "intersect",
            "except",
        }

        for match in pattern.finditer(sql):

            raw_table = match.group(1)
            raw_alias = match.group(2)

            actual_table = (
                self._find_table_case_insensitive(
                    schema,
                    raw_table,
                )
            )

            if actual_table is None:
                continue

            alias_map[
                raw_table.lower()
            ] = actual_table

            alias_map[
                actual_table.lower()
            ] = actual_table

            if (
                raw_alias
                and raw_alias.lower()
                not in reserved
            ):

                alias_map[
                    raw_alias.lower()
                ] = actual_table

        return alias_map

    # ============================================================
    # Safe deterministic identifier correction
    # ============================================================

    def correct_identifier_variants(
        self,
        sql: str,
        db_path: str,
    ) -> str:
        """
        Correct only formatting variants on the SAME table.

        p.pet_id -> p.PetID
        s.stu_id -> s.StuID

        Does not rewrite:
            cars_data.Model

        because Model belongs to another table.
        """

        if not sql:
            return sql

        schema = self._get_database_schema(
            db_path
        )

        alias_map = self._extract_alias_map(
            sql,
            schema,
        )

        pattern = re.compile(
            r"\b"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\b"
        )

        def replace(match):

            qualifier = match.group(1)
            column = match.group(2)

            table = alias_map.get(
                qualifier.lower()
            )

            if table is None:
                return match.group(0)

            resolved = (
                self._resolve_column_on_table(
                    schema,
                    table,
                    column,
                )
            )

            if resolved is None:
                return match.group(0)

            return (
                f"{qualifier}.{resolved}"
            )

        return pattern.sub(
            replace,
            sql,
        )

    # ============================================================
    # Schema repair analysis
    # ============================================================

    def build_schema_error_context(
        self,
        db_path: str,
        sql: str,
        error_message: str,
    ) -> str:
        """
        Produce highly explicit repair context.

        Example:

        INVALID:
            c.Model

        ALIAS:
            c = CARS_DATA

        Model does not exist on CARS_DATA.

        EXACT OWNER:
            CAR_NAMES.Model

        JOIN PATH:
            CAR_NAMES.MakeId = CARS_DATA.Id
        """

        schema = self._get_database_schema(
            db_path
        )

        alias_map = self._extract_alias_map(
            sql,
            schema,
        )

        lines = [
            "SCHEMA ERROR ANALYSIS:",
        ]

        # --------------------------------------------------------
        # Missing column
        # --------------------------------------------------------

        column_match = re.search(
            r"no such column:\s*"
            r"([A-Za-z_][A-Za-z0-9_]*"
            r"(?:\.[A-Za-z_][A-Za-z0-9_]*)?)",
            error_message,
            flags=re.IGNORECASE,
        )

        if column_match:

            invalid = (
                column_match.group(1)
            )

            lines.append(
                f"INVALID IDENTIFIER: "
                f"{invalid}"
            )

            qualifier = None
            bad_column = invalid

            if "." in invalid:

                qualifier, bad_column = (
                    invalid.split(
                        ".",
                        1,
                    )
                )

            source_table = None

            if qualifier:

                source_table = (
                    alias_map.get(
                        qualifier.lower()
                    )
                )

                if source_table:

                    lines.append(
                        f"ALIAS MAPPING: "
                        f"{qualifier} = "
                        f"{source_table}"
                    )

                    legal_columns = (
                        self._get_columns(
                            schema,
                            source_table,
                        )
                    )

                    lines.append(
                        f"LEGAL COLUMNS ON "
                        f"{source_table}: "
                        + ", ".join(
                            legal_columns
                        )
                    )

                    same_table_match = (
                        self._resolve_column_on_table(
                            schema,
                            source_table,
                            bad_column,
                        )
                    )

                    if same_table_match:

                        lines.append(
                            "EXACT SAME-TABLE "
                            "REPLACEMENT: "
                            f"{qualifier}."
                            f"{same_table_match}"
                        )

                        return "\n".join(
                            lines
                        )

                    lines.append(
                        f"{bad_column} DOES NOT "
                        f"EXIST ON {source_table}."
                    )

            # ----------------------------------------------------
            # Find actual owner(s)
            # ----------------------------------------------------

            owners = self.find_column_owners(
                schema,
                bad_column,
            )

            if owners:

                lines.append(
                    "COLUMN OWNER CANDIDATES:"
                )

                for (
                    owner_table,
                    owner_column,
                ) in owners:

                    lines.append(
                        f"  - "
                        f"{owner_table}."
                        f"{owner_column}"
                    )

                    if (
                        source_table
                        and owner_table
                        != source_table
                    ):

                        path = (
                            self.find_join_path(
                                schema,
                                source_table,
                                owner_table,
                            )
                        )

                        if path:

                            lines.append(
                                "    JOIN PATH:"
                            )

                            for edge in path:

                                lines.append(
                                    "      "
                                    f"{edge['left_table']}."
                                    f"{edge['left_column']} "
                                    "="
                                    " "
                                    f"{edge['right_table']}."
                                    f"{edge['right_column']}"
                                )

                        else:

                            lines.append(
                                "    No FK path "
                                "was discovered."
                            )

            else:

                # Fuzzy fallback.
                candidates = []

                bad_norm = (
                    self._normalize_identifier(
                        bad_column
                    )
                )

                for (
                    table,
                    metadata,
                ) in schema.items():

                    for column in metadata[
                        "columns"
                    ]:

                        column_name = (
                            column["name"]
                        )

                        score = (
                            SequenceMatcher(
                                None,
                                bad_norm,
                                self._normalize_identifier(
                                    column_name
                                ),
                            ).ratio()
                        )

                        if score >= 0.60:

                            candidates.append(
                                (
                                    score,
                                    table,
                                    column_name,
                                )
                            )

                candidates.sort(
                    reverse=True
                )

                if candidates:

                    lines.append(
                        "SIMILAR SCHEMA COLUMNS:"
                    )

                    for (
                        _,
                        table,
                        column,
                    ) in candidates[:10]:

                        lines.append(
                            f"  - "
                            f"{table}.{column}"
                        )

        # --------------------------------------------------------
        # Missing table
        # --------------------------------------------------------

        table_match = re.search(
            r"no such table:\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)",
            error_message,
            flags=re.IGNORECASE,
        )

        if table_match:

            bad_table = (
                table_match.group(1)
            )

            lines.append(
                f"INVALID TABLE: "
                f"{bad_table}"
            )

            lines.append(
                "LEGAL TABLES: "
                + ", ".join(
                    schema.keys()
                )
            )

            scored_tables = []

            for table in schema:

                score = (
                    SequenceMatcher(
                        None,
                        self._normalize_identifier(
                            bad_table
                        ),
                        self._normalize_identifier(
                            table
                        ),
                    ).ratio()
                )

                if score >= 0.45:

                    scored_tables.append(
                        (
                            score,
                            table,
                        )
                    )

            scored_tables.sort(
                reverse=True
            )

            if scored_tables:

                lines.append(
                    "SIMILAR TABLES:"
                )

                for _, table in (
                    scored_tables[:5]
                ):

                    lines.append(
                        f"  - {table}"
                    )

        # --------------------------------------------------------
        # Complete compact ownership map
        # --------------------------------------------------------

        lines.append(
            "EXACT COLUMN OWNERSHIP:"
        )

        for table, metadata in schema.items():

            columns = ", ".join(
                column["name"]
                for column
                in metadata["columns"]
            )

            lines.append(
                f"  {table}: "
                f"{columns}"
            )

        # --------------------------------------------------------
        # FK relationships
        # --------------------------------------------------------

        fk_lines = []

        for table, metadata in schema.items():

            for fk in metadata[
                "foreign_keys"
            ]:

                fk_lines.append(
                    f"  {table}."
                    f"{fk['from_column']} "
                    f"= "
                    f"{fk['to_table']}."
                    f"{fk['to_column']}"
                )

        if fk_lines:

            lines.append(
                "FOREIGN KEY RELATIONSHIPS:"
            )

            lines.extend(
                fk_lines
            )

        return "\n".join(lines)

    # ============================================================
    # Value grounding
    # ============================================================

    def _extract_question_terms(
        self,
        nl_query: str,
    ) -> List[str]:

        tokens = re.findall(
            r"[A-Za-z0-9]+",
            nl_query.lower(),
        )

        stopwords = {
            "what",
            "which",
            "who",
            "where",
            "when",
            "how",
            "show",
            "find",
            "list",
            "give",
            "get",
            "the",
            "a",
            "an",
            "of",
            "for",
            "to",
            "from",
            "in",
            "on",
            "at",
            "by",
            "with",
            "and",
            "or",
            "is",
            "are",
            "was",
            "were",
            "be",
            "been",
            "do",
            "does",
            "did",
            "have",
            "has",
            "had",
            "all",
            "every",
            "each",
            "any",
            "that",
            "this",
            "these",
            "those",
            "than",
            "their",
        }

        result = []

        for token in tokens:

            if len(token) < 3:
                continue

            if token in stopwords:
                continue

            if token not in result:
                result.append(token)

        return result

    @staticmethod
    def _is_text_column(
        column_type: str,
    ) -> bool:

        upper = (
            column_type or ""
        ).upper()

        return any(
            marker in upper
            for marker in (
                "TEXT",
                "CHAR",
                "CLOB",
                "VARCHAR",
            )
        )

    @staticmethod
    def _normalize_value(
        value: str,
    ) -> str:

        return re.sub(
            r"[^a-z0-9]",
            "",
            str(value).lower(),
        )

    def _similarity(
        self,
        term: str,
        value: str,
    ) -> float:

        term_norm = (
            self._normalize_value(
                term
            )
        )

        value_norm = (
            self._normalize_value(
                value
            )
        )

        if not term_norm or not value_norm:
            return 0.0

        if term_norm == value_norm:
            return 1.0

        ratio = SequenceMatcher(
            None,
            term_norm,
            value_norm,
        ).ratio()

        prefix = 0

        for a, b in zip(
            term_norm,
            value_norm,
        ):

            if a != b:
                break

            prefix += 1

        prefix_ratio = (
            prefix
            / max(
                len(term_norm),
                len(value_norm),
            )
        )

        return max(
            ratio,
            prefix_ratio,
        )

    def _find_exact_matches(
        self,
        cursor,
        table: str,
        column: str,
        terms: List[str],
    ) -> List[str]:

        qt = self._quote_identifier(
            table
        )

        qc = self._quote_identifier(
            column
        )

        matches = []

        for term in terms:

            try:

                cursor.execute(
                    f"""
                    SELECT DISTINCT {qc}
                    FROM {qt}
                    WHERE {qc} IS NOT NULL
                      AND LOWER(
                          CAST({qc} AS TEXT)
                      ) LIKE ?
                    LIMIT ?
                    """,
                    (
                        f"%{term.lower()}%",
                        self.exact_value_limit,
                    ),
                )

                rows = cursor.fetchall()

            except sqlite3.Error:
                continue

            for row in rows:

                if row[0] is None:
                    continue

                value = str(
                    row[0]
                )

                if value not in matches:
                    matches.append(value)

                if (
                    len(matches)
                    >= self.exact_value_limit
                ):
                    return matches

        return matches

    def _find_fuzzy_matches(
        self,
        cursor,
        table: str,
        column: str,
        terms: List[str],
    ) -> List[str]:

        qt = self._quote_identifier(
            table
        )

        qc = self._quote_identifier(
            column
        )

        try:

            cursor.execute(
                f"""
                SELECT DISTINCT {qc}
                FROM {qt}
                WHERE {qc} IS NOT NULL
                LIMIT ?
                """,
                (
                    self.max_distinct_values_for_fuzzy
                    + 1,
                ),
            )

            rows = cursor.fetchall()

        except sqlite3.Error:
            return []

        if (
            len(rows)
            > self.max_distinct_values_for_fuzzy
        ):
            return []

        scored = []

        for row in rows:

            if row[0] is None:
                continue

            value = str(
                row[0]
            )

            score = 0.0

            for term in terms:

                score = max(
                    score,
                    self._similarity(
                        term,
                        value,
                    ),
                )

            if score >= 0.72:

                scored.append(
                    (
                        score,
                        value,
                    )
                )

        scored.sort(
            key=lambda x: x[0],
            reverse=True,
        )

        result = []

        for _, value in scored:

            if value not in result:
                result.append(value)

            if (
                len(result)
                >= self.fuzzy_value_limit
            ):
                break

        return result

    def _match_cell_values(
        self,
        db_path: str,
        nl_query: str,
        schema: Dict[str, Any],
    ) -> Dict[str, Dict[str, List[str]]]:

        terms = (
            self._extract_question_terms(
                nl_query
            )
        )

        matches = {}

        conn = sqlite3.connect(
            f"file:{db_path}?mode=ro",
            uri=True,
        )

        try:

            cursor = conn.cursor()

            for table, metadata in schema.items():

                for column in metadata[
                    "columns"
                ]:

                    column_name = (
                        column["name"]
                    )

                    if not self._is_text_column(
                        column["type"]
                    ):
                        continue

                    exact = (
                        self._find_exact_matches(
                            cursor,
                            table,
                            column_name,
                            terms,
                        )
                    )

                    fuzzy = []

                    if not exact:

                        fuzzy = (
                            self._find_fuzzy_matches(
                                cursor,
                                table,
                                column_name,
                                terms,
                            )
                        )

                    if exact or fuzzy:

                        matches[
                            f"{table}."
                            f"{column_name}"
                        ] = {
                            "exact": exact,
                            "fuzzy": fuzzy,
                        }

            return matches

        finally:
            conn.close()

    # ============================================================
    # Prompt serialization
    # ============================================================

    def extract_schema(
        self,
        db_path: str,
        nl_query: str,
    ) -> str:

        schema = (
            self._get_database_schema(
                db_path
            )
        )

        values = (
            self._match_cell_values(
                db_path,
                nl_query,
                schema,
            )
        )

        lines = [
            "DATABASE SCHEMA:",
            "Use ONLY exact identifiers below.",
        ]

        for table, metadata in schema.items():

            lines.append(
                f"TABLE {table}:"
            )

            for column in metadata[
                "columns"
            ]:

                suffix = ""

                annotations = []

                if column["pk"]:
                    annotations.append(
                        "PRIMARY KEY"
                    )

                if column["not_null"]:
                    annotations.append(
                        "NOT NULL"
                    )

                if annotations:

                    suffix = (
                        " ["
                        + ", ".join(
                            annotations
                        )
                        + "]"
                    )

                lines.append(
                    f"  - "
                    f"{column['name']} "
                    f"{column['type']}"
                    f"{suffix}"
                )

        fk_lines = []

        for table, metadata in schema.items():

            for fk in metadata[
                "foreign_keys"
            ]:

                fk_lines.append(
                    f"  - "
                    f"{table}."
                    f"{fk['from_column']} "
                    f"= "
                    f"{fk['to_table']}."
                    f"{fk['to_column']}"
                )

        if fk_lines:

            lines.append(
                "FOREIGN KEYS:"
            )

            lines.extend(
                fk_lines
            )

        if values:

            lines.append(
                "RELEVANT DATABASE VALUES:"
            )

            for ref, info in values.items():

                chosen = (
                    info["exact"]
                    or info["fuzzy"]
                )

                if chosen:

                    lines.append(
                        f"  - {ref}: "
                        + ", ".join(
                            repr(value)
                            for value
                            in chosen
                        )
                    )

        return "\n".join(
            lines
        )