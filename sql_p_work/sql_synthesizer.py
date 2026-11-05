import re

import sqlglot
from sqlglot import exp


class SQLSynthesizer:
    """
    SQL generation + conservative deterministic post-processing.
    """

    def __init__(
        self,
        model_runner,
    ):
        self.model_runner = (
            model_runner
        )

    # ============================================================
    # Runner
    # ============================================================

    def _run_model(
        self,
        prompt: str,
        **kwargs,
    ) -> str:

        try:

            return self.model_runner(
                prompt,
                **kwargs,
            )

        except TypeError:

            return self.model_runner(
                prompt
            )

    # ============================================================
    # SQLite sanitizer
    # ============================================================

    def _sanitize_sqlite(
        self,
        sql: str,
    ) -> str:

        if not sql:
            return sql

        sql = re.sub(
            r"\bILIKE\b",
            "LIKE",
            sql,
            flags=re.IGNORECASE,
        )

        cast_types = {
            "text": "TEXT",
            "varchar": "TEXT",
            "char": "TEXT",
            "int": "INTEGER",
            "integer": "INTEGER",
            "float": "REAL",
            "real": "REAL",
            "numeric": "NUMERIC",
        }

        cast_pattern = re.compile(
            r"("
            r"(?:[A-Za-z_][A-Za-z0-9_]*\.)?"
            r"[A-Za-z_][A-Za-z0-9_]*"
            r")"
            r"\s*::\s*"
            r"(text|varchar|char|int|integer|float|real|numeric)"
            r"\b",
            flags=re.IGNORECASE,
        )

        def replace_cast(match):

            expression = (
                match.group(1)
            )

            raw_type = (
                match.group(2)
                .lower()
            )

            return (
                f"CAST("
                f"{expression} "
                f"AS "
                f"{cast_types[raw_type]}"
                f")"
            )

        sql = cast_pattern.sub(
            replace_cast,
            sql,
        )

        sql = re.sub(
            r"\bLIMIT\s*(\d+)\b",
            r"LIMIT \1",
            sql,
            flags=re.IGNORECASE,
        )

        sql = re.sub(
            r"\bOFFSET\s*(\d+)\b",
            r"OFFSET \1",
            sql,
            flags=re.IGNORECASE,
        )

        sql = re.sub(
            r"\bNULLSLAST\b",
            "NULLS LAST",
            sql,
            flags=re.IGNORECASE,
        )

        sql = re.sub(
            r"\bNULLSFIRST\b",
            "NULLS FIRST",
            sql,
            flags=re.IGNORECASE,
        )

        return sql

    # ============================================================
    # Cleaner
    # ============================================================

    def _clean_sql_output(
        self,
        raw_output: str,
    ) -> str:

        if not raw_output:
            return ""

        raw_output = (
            raw_output.strip()
        )

        if not raw_output:
            return ""

        match = re.search(
            r"```(?:sql)?\s*(.*?)```",
            raw_output,
            flags=(
                re.DOTALL
                | re.IGNORECASE
            ),
        )

        if match:

            sql = (
                match.group(1)
                .strip()
            )

        else:

            sql = raw_output

        start = re.search(
            r"\b(SELECT|WITH)\b",
            sql,
            flags=re.IGNORECASE,
        )

        if start:

            sql = sql[
                start.start():
            ]

        sql = re.sub(
            r"```.*$",
            "",
            sql,
            flags=re.DOTALL,
        ).strip()

        if ";" in sql:

            sql = (
                sql.split(
                    ";",
                    1,
                )[0]
            )

        sql = self._sanitize_sqlite(
            sql
        )

        sql = sql.strip()

        if not sql:
            return ""

        if not re.match(
            r"^(SELECT|WITH)\b",
            sql,
            flags=re.IGNORECASE,
        ):
            return ""

        return sql + ";"

    # ============================================================
    # Logical-plan helpers
    # ============================================================

    @staticmethod
    def _plan_field(
        plan: str,
        field: str,
    ) -> str:

        match = re.search(
            rf"(?im)^"
            rf"{re.escape(field)}"
            rf"\s*:\s*(.+)$",
            plan,
        )

        if not match:
            return ""

        return (
            match.group(1)
            .strip()
        )

    @staticmethod
    def _split_plan_list(
        value: str,
    ):

        if not value:
            return []

        if (
            value.lower()
            in {
                "none",
                "infer",
                "unknown",
            }
        ):
            return []

        # Split commas outside parentheses.
        result = []
        current = []
        depth = 0

        for char in value:

            if char == "(":
                depth += 1

            elif char == ")":
                depth = max(
                    0,
                    depth - 1,
                )

            if (
                char == ","
                and depth == 0
            ):

                item = (
                    "".join(current)
                    .strip()
                )

                if item:
                    result.append(item)

                current = []

            else:

                current.append(char)

        final = (
            "".join(current)
            .strip()
        )

        if final:
            result.append(final)

        return result

    @staticmethod
    def _normalize_expression_text(
        text: str,
    ) -> str:

        text = text.lower()

        text = re.sub(
            r"\bas\s+"
            r"[a-z_][a-z0-9_]*",
            "",
            text,
        )

        text = re.sub(
            r"\s+",
            "",
            text,
        )

        # Ignore table qualifiers for matching.
        text = re.sub(
            r"\b[a-z_][a-z0-9_]*\.",
            "",
            text,
        )

        return text

    # ============================================================
    # Projection enforcement
    # ============================================================

    def enforce_projection_from_plan(
        self,
        sql: str,
        plan: str,
    ) -> str:
        """
        Conservative enforcement.

        Example:

        TARGET:
            concert.Year

        SQL:
            SELECT Year, COUNT(*)
            FROM concert
            GROUP BY Year
            ORDER BY COUNT(*) DESC
            LIMIT 1

        becomes:

            SELECT Year
            FROM ...
        """

        if not sql:
            return sql

        target_text = self._plan_field(
            plan,
            "TARGET",
        )

        targets = (
            self._split_plan_list(
                target_text
            )
        )

        if not targets:
            return sql

        try:

            parsed = sqlglot.parse_one(
                sql,
                read="sqlite",
            )

        except Exception:

            return sql

        # Only modify a top-level SELECT.
        select = (
            parsed
            if isinstance(
                parsed,
                exp.Select,
            )
            else parsed.find(
                exp.Select
            )
        )

        if select is None:
            return sql

        existing = list(
            select.expressions
        )

        if not existing:
            return sql

        target_norms = [
            self._normalize_expression_text(
                target
            )
            for target in targets
        ]

        selected = []

        used_indexes = set()

        for target_norm in target_norms:

            best_index = None

            # Exact normalized expression match.
            for index, expression in enumerate(
                existing
            ):

                if index in used_indexes:
                    continue

                expression_text = (
                    expression.this.sql()
                    if isinstance(
                        expression,
                        exp.Alias,
                    )
                    else expression.sql()
                )

                expression_norm = (
                    self._normalize_expression_text(
                        expression_text
                    )
                )

                if (
                    expression_norm
                    == target_norm
                ):

                    best_index = index
                    break

            # Column-name fallback.
            if best_index is None:

                target_column = (
                    target_norm
                    .split(".")[-1]
                )

                for index, expression in enumerate(
                    existing
                ):

                    if index in used_indexes:
                        continue

                    columns = list(
                        expression.find_all(
                            exp.Column
                        )
                    )

                    if (
                        len(columns) == 1
                        and self._normalize_expression_text(
                            columns[0].name
                        )
                        == target_column
                    ):

                        best_index = index
                        break

            if best_index is None:

                # Do not partially rewrite projection if we cannot
                # confidently match every target.
                return sql

            used_indexes.add(
                best_index
            )

            selected.append(
                existing[
                    best_index
                ]
            )

        # Only rewrite when this actually removes/reorders something.
        select.set(
            "expressions",
            selected,
        )

        try:

            return (
                parsed.sql(
                    dialect="sqlite"
                )
                .rstrip(";")
                + ";"
            )

        except Exception:

            return sql

    # ============================================================
    # Synthesis
    # ============================================================

    def synthesize(
        self,
        nl_query: str,
        trc_expression: str,
        schema_ontology: str,
        **kwargs,
    ) -> str:

        prompt = f"""### Task
Generate ONE SQLite query.

Rules:
- Use ONLY exact schema identifiers.
- TARGET is the exact SELECT list.
- Preserve TARGET order exactly.
- Do not SELECT HELPER_AGGREGATION unless TARGET also requests it.
- Use only required tables.
- If target/filter/order columns belong to different tables, join them using the schema.
- Do not add unrelated joins.
- Do not add unrelated filters.
- Use DISTINCT when the plan says YES.
- Preserve INTERSECT / UNION / EXCEPT.
- "both A and B" means the same requested entity satisfies both.
- "both 2014 and 2015" is not IN(2014,2015).
- For exclusion use EXCEPT, NOT EXISTS, NOT IN, or anti-join.
- For independent aggregate subqueries use a fresh inner alias.
- Use LIKE, not ILIKE.
- Do not use PostgreSQL :: casts.
- Return SQL only.

### Schema
{schema_ontology}

### Logical Plan
{trc_expression}

### Question
{nl_query}

### SQL
```sql
"""

        raw = self._run_model(
            prompt,
            **kwargs,
        )

        sql = self._clean_sql_output(
            raw
        )

        sql = (
            self.enforce_projection_from_plan(
                sql,
                trc_expression,
            )
        )

        return sql

    # ============================================================
    # Repair
    # ============================================================

    def repair(
        self,
        bad_sql: str,
        error_feedback: str,
        schema_ontology: str,
        repair_prompt: str = None,
        trc_expression: str = "",
        **kwargs,
    ) -> str:

        if repair_prompt:

            prompt = repair_prompt

        else:

            prompt = f"""### Task
Repair this SQLite query.

Make the smallest necessary change.

### Schema
{schema_ontology}

### Failed SQL
{bad_sql}

### Error
{error_feedback}

### Corrected SQL
```sql
"""

        raw = self._run_model(
            prompt,
            **kwargs,
        )

        sql = self._clean_sql_output(
            raw
        )

        if trc_expression:

            sql = (
                self.enforce_projection_from_plan(
                    sql,
                    trc_expression,
                )
            )

        return sql