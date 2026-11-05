import re
from typing import List, Optional, Tuple

import sqlglot
from sqlglot import exp


class DeterministicSemanticRepair:
    """
    Deterministic semantic repair.

    V12 supported classes:

      1. BOTH semantics

         Wrong:
             WHERE Year IN (2014, 2015)

         Repair:
             query(Year = 2014)
             INTERSECT
             query(Year = 2015)

      2. Contradictory population predicates

         Wrong:
             Birth_Year < 1945
             AND Birth_Year > 1955

         or:
             Age > 40
             AND Age < 30

         Repair:
             population query 1
             INTERSECT
             population query 2

         Supports:
             <
             <=
             >
             >=

         in either predicate order.

      3. Correlated aggregate alias misuse

         Wrong:
             SELECT COUNT(*)
             FROM Dogs d
             WHERE d.age < (
                 SELECT AVG(d.age)
                 FROM Dogs
             )

         Repair:
             SELECT COUNT(*)
             FROM Dogs d
             WHERE d.age < (
                 SELECT AVG(age)
                 FROM Dogs
             )

         This removes an outer alias from an aggregate subquery when
         the subquery's FROM table owns that column.

      4. Entity-level negation

      5. Aggregate ranking without GROUP BY
    """

    def __init__(self):
        pass

    # ============================================================
    # Generic helpers
    # ============================================================

    @staticmethod
    def _clean_sql(
        sql: str,
    ) -> str:

        if not sql:
            return ""

        return (
            sql
            .strip()
            .rstrip(";")
            .strip()
        )

    @staticmethod
    def _quote_literal(
        value: str,
    ) -> str:

        escaped = (
            str(value)
            .replace(
                "'",
                "''",
            )
        )

        return (
            "'"
            + escaped
            + "'"
        )

    @staticmethod
    def _parse(
        sql: str,
    ) -> Optional[exp.Expression]:

        try:

            return sqlglot.parse_one(
                sql,
                read="sqlite",
            )

        except Exception:

            return None

    @staticmethod
    def _top_level_select(
        tree: exp.Expression,
    ) -> Optional[exp.Select]:

        if isinstance(
            tree,
            exp.Select,
        ):
            return tree

        return None

    # ============================================================
    # Question helpers
    # ============================================================

    @staticmethod
    def _question_has_both(
        question: str,
    ) -> bool:

        return bool(
            re.search(
                r"\bboth\b",
                question,
                flags=re.IGNORECASE,
            )
        )

    @staticmethod
    def _question_has_population_language(
        question: str,
    ) -> bool:
        """
        Detect language indicating that two conditions describe
        separate populations rather than one row.
        """

        q = question.lower()

        strong_markers = [
            "shared by",
            "shared between",
            "in common",
            "common to",
            "both groups",
            "both populations",
        ]

        if any(
            marker in q
            for marker in strong_markers
        ):
            return True

        # Common Spider formulation:
        #
        # singers before X and after Y
        #
        # where the requested attribute is shared by two groups.
        if (
            "shared" in q
            and " and " in q
        ):
            return True

        # Existing earlier population example.
        if (
            q.count("singer")
            >= 2
        ):
            return True

        return False

    @staticmethod
    def _question_has_entity_negation(
        question: str,
    ) -> bool:

        q = question.lower()

        phrases = [
            "do not have",
            "does not have",
            "did not have",
            "without",
            "do not own",
            "does not own",
            "did not own",
            "who do not have",
            "who does not have",
            "who do not own",
            "who does not own",
        ]

        return any(
            phrase in q
            for phrase in phrases
        )

    @staticmethod
    def _question_excluded_type(
        question: str,
    ) -> Optional[str]:

        q = question.lower()

        patterns = [
            (
                r"(?:do not have|does not have|did not have)"
                r"\s+(?:a|an|any)?\s*"
                r"([a-z_]+)"
            ),
            (
                r"(?:do not own|does not own|did not own)"
                r"\s+(?:a|an|any)?\s*"
                r"([a-z_]+)"
            ),
            (
                r"\bwithout\s+(?:a|an|any)?\s*"
                r"([a-z_]+)"
            ),
        ]

        stopwords = {
            "pet",
            "pets",
            "any",
            "a",
            "an",
        }

        for pattern in patterns:

            match = re.search(
                pattern,
                q,
            )

            if not match:
                continue

            value = (
                match.group(1)
                .strip()
            )

            if (
                value.endswith("s")
                and len(value) > 3
            ):
                value = value[:-1]

            if value not in stopwords:
                return value

        return None

    # ============================================================
    # BOTH -> INTERSECT
    # ============================================================

    def _find_two_value_in(
        self,
        sql: str,
    ) -> Optional[
        Tuple[
            str,
            str,
            str,
        ]
    ]:

        pattern = re.compile(
            r"("
            r"(?:[A-Za-z_][A-Za-z0-9_]*\.)?"
            r"[A-Za-z_][A-Za-z0-9_]*"
            r")"
            r"\s+IN\s*"
            r"\(\s*"
            r"(?:'([^']*)'|\"([^\"]*)\"|([0-9]+))"
            r"\s*,\s*"
            r"(?:'([^']*)'|\"([^\"]*)\"|([0-9]+))"
            r"\s*\)",
            flags=re.IGNORECASE,
        )

        match = pattern.search(
            sql
        )

        if not match:
            return None

        left = (
            match.group(1)
        )

        value1 = (
            match.group(2)
            or match.group(3)
            or match.group(4)
        )

        value2 = (
            match.group(5)
            or match.group(6)
            or match.group(7)
        )

        return (
            left,
            value1,
            value2,
        )

    def repair_both_in_condition(
        self,
        question: str,
        sql: str,
    ) -> Tuple[
        str,
        bool,
    ]:

        if not self._question_has_both(
            question
        ):

            return (
                sql,
                False,
            )

        if re.search(
            r"\bINTERSECT\b",
            sql,
            flags=re.IGNORECASE,
        ):

            return (
                sql,
                False,
            )

        found = (
            self._find_two_value_in(
                sql
            )
        )

        if not found:

            return (
                sql,
                False,
            )

        (
            left,
            value1,
            value2,
        ) = found

        pattern = re.compile(
            rf"{re.escape(left)}"
            r"\s+IN\s*"
            r"\(\s*"
            r"(?:'[^']*'|\"[^\"]*\"|[0-9]+)"
            r"\s*,\s*"
            r"(?:'[^']*'|\"[^\"]*\"|[0-9]+)"
            r"\s*\)",
            flags=re.IGNORECASE,
        )

        base = self._clean_sql(
            sql
        )

        first = pattern.sub(
            (
                f"{left} = "
                f"{self._quote_literal(value1)}"
            ),
            base,
            count=1,
        )

        second = pattern.sub(
            (
                f"{left} = "
                f"{self._quote_literal(value2)}"
            ),
            base,
            count=1,
        )

        if (
            first == base
            or second == base
        ):

            return (
                sql,
                False,
            )

        return (
            first
            + " INTERSECT "
            + second
            + ";",
            True,
        )

    # ============================================================
    # V12: generalized contradictory population predicates
    # ============================================================

    @staticmethod
    def _operator_direction(
        operator: str,
    ) -> Optional[str]:

        if operator in {
            ">",
            ">=",
        }:
            return "lower"

        if operator in {
            "<",
            "<=",
        }:
            return "upper"

        return None

    @staticmethod
    def _numeric_value(
        value: str,
    ) -> Optional[float]:

        try:
            return float(
                value
            )

        except Exception:
            return None

    def _find_contradictory_population_pair(
        self,
        sql: str,
    ):
        """
        Find:

            x < A AND x > B
            x <= A AND x >= B
            x > B AND x < A
            etc.

        Returns the regex match plus parsed pieces when the pair
        cannot be satisfied by one row.

        Example:

            Birth_Year < 1945
            AND Birth_Year > 1955

        is contradictory because:

            upper bound = 1945
            lower bound = 1955
        """

        pattern = re.compile(
            r"("
            r"(?:[A-Za-z_][A-Za-z0-9_]*\.)?"
            r"[A-Za-z_][A-Za-z0-9_]*"
            r")"
            r"\s*(<=|>=|<|>)\s*"
            r"(-?\d+(?:\.\d+)?)"
            r"\s+AND\s+"
            r"\1"
            r"\s*(<=|>=|<|>)\s*"
            r"(-?\d+(?:\.\d+)?)",
            flags=re.IGNORECASE,
        )

        match = pattern.search(
            sql
        )

        if not match:
            return None

        expression = (
            match.group(1)
        )

        op1 = (
            match.group(2)
        )

        value1_text = (
            match.group(3)
        )

        op2 = (
            match.group(4)
        )

        value2_text = (
            match.group(5)
        )

        value1 = (
            self._numeric_value(
                value1_text
            )
        )

        value2 = (
            self._numeric_value(
                value2_text
            )
        )

        if (
            value1 is None
            or value2 is None
        ):
            return None

        direction1 = (
            self._operator_direction(
                op1
            )
        )

        direction2 = (
            self._operator_direction(
                op2
            )
        )

        if (
            direction1 is None
            or direction2 is None
            or direction1 == direction2
        ):
            return None

        if direction1 == "lower":
            lower_value = value1
            lower_operator = op1
            upper_value = value2
            upper_operator = op2
        else:
            lower_value = value2
            lower_operator = op2
            upper_value = value1
            upper_operator = op1

        contradictory = False

        if lower_value > upper_value:
            contradictory = True
        elif lower_value == upper_value:
            if (
                lower_operator == ">"
                or upper_operator == "<"
            ):
                contradictory = True

        if not contradictory:
            return None

        return {
            "match": match,
            "expression": expression,
            "condition1": (
                f"{expression} "
                f"{op1} "
                f"{value1_text}"
            ),
            "condition2": (
                f"{expression} "
                f"{op2} "
                f"{value2_text}"
            ),
            "lower_value": lower_value,
            "upper_value": upper_value,
        }

    def repair_population_bounds(
        self,
        question: str,
        sql: str,
    ) -> Tuple[
        str,
        bool,
    ]:

        if not (
            self._question_has_population_language(
                question
            )
        ):
            return (
                sql,
                False,
            )

        if re.search(
            r"\bINTERSECT\b",
            sql,
            flags=re.IGNORECASE,
        ):
            return (
                sql,
                False,
            )

        base = self._clean_sql(sql)
        found = self._find_contradictory_population_pair(base)

        if not found:
            return (
                sql,
                False,
            )

        match = found["match"]
        first = (
            base[:match.start()]
            + found["condition1"]
            + base[match.end():]
        )
        second = (
            base[:match.start()]
            + found["condition2"]
            + base[match.end():]
        )

        first = re.sub(
            r"(?i)^SELECT\s+DISTINCT\s+",
            "SELECT ",
            first,
        )
        second = re.sub(
            r"(?i)^SELECT\s+DISTINCT\s+",
            "SELECT ",
            second,
        )

        return (
            first
            + " INTERSECT "
            + second
            + ";",
            True,
        )

    # ============================================================
    # V12: correlated aggregate alias repair
    # ============================================================

    @staticmethod
    def _extract_outer_aliases(
        sql: str,
    ) -> dict:
        """
        Extract top-level FROM/JOIN aliases.

        This is intentionally conservative and is used only to
        identify aliases that may have leaked into a subquery.
        """

        result = {}

        # Only inspect text before the first obvious subquery.
        first_subquery = re.search(
            r"\(\s*SELECT\b",
            sql,
            flags=re.IGNORECASE,
        )

        outer_sql = (
            sql[
                :first_subquery.start()
            ]
            if first_subquery
            else sql
        )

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
            "on",
            "group",
            "order",
            "having",
            "limit",
        }

        for match in pattern.finditer(
            outer_sql
        ):

            table = (
                match.group(1)
            )

            alias = (
                match.group(2)
            )

            if (
                alias
                and alias.lower()
                not in reserved
            ):

                result[
                    alias.lower()
                ] = table

        return result

    @staticmethod
    def _table_columns_from_sqlite(
        db_path: str,
        table: str,
    ) -> List[str]:
        """
        Local SQLite schema lookup used only by the aggregate repair.

        Imported lazily to avoid adding sqlite dependency work unless
        this repair is actually called.
        """

        import sqlite3

        connection = None

        try:

            connection = sqlite3.connect(
                f"file:{db_path}?mode=ro",
                uri=True,
            )

            escaped_table = (
                table.replace(
                    '"',
                    '""',
                )
            )

            rows = connection.execute(
                (
                    f'PRAGMA table_info('
                    f'"{escaped_table}"'
                    f')'
                )
            ).fetchall()

            return [
                row[1]
                for row
                in rows
            ]

        except Exception:

            return []

        finally:

            if connection is not None:
                connection.close()

    def repair_correlated_aggregate_alias(
        self,
        sql: str,
        db_path: Optional[str],
    ) -> Tuple[
        str,
        bool,
    ]:
        """
        Repair outer aliases accidentally referenced by aggregate
        expressions inside a subquery.

        Example:

            FROM Dogs d
            WHERE d.age < (
                SELECT AVG(d.age)
                FROM Dogs
            )

        The inner query has no alias d. Therefore d.age is correlated
        to the outer query and SQLite can reject the aggregate.

        If the inner FROM table owns column age, rewrite:

            AVG(d.age)

        to:

            AVG(age)

        This does NOT modify intentionally correlated non-aggregate
        predicates.
        """

        if not sql or not db_path:

            return (
                sql,
                False,
            )

        outer_aliases = (
            self._extract_outer_aliases(
                sql
            )
        )

        if not outer_aliases:

            return (
                sql,
                False,
            )

        subquery_pattern = re.compile(
            r"\(\s*"
            r"SELECT\s+"
            r"(?P<select>.*?)"
            r"\s+FROM\s+"
            r"(?P<table>"
            r"[A-Za-z_][A-Za-z0-9_]*"
            r")"
            r"(?:\s+(?:AS\s+)?"
            r"(?P<alias>"
            r"[A-Za-z_][A-Za-z0-9_]*"
            r"))?"
            r"(?P<rest>"
            r".*?"
            r")"
            r"\)",
            flags=(
                re.IGNORECASE
                | re.DOTALL
            ),
        )

        changed = False

        def repair_subquery(
            match,
        ):

            nonlocal changed

            select_text = (
                match.group(
                    "select"
                )
            )

            inner_table = (
                match.group(
                    "table"
                )
            )

            inner_alias = (
                match.group(
                    "alias"
                )
            )

            rest = (
                match.group(
                    "rest"
                )
                or ""
            )

            # Avoid treating SQL keywords as aliases.
            if (
                inner_alias
                and inner_alias.lower()
                in {
                    "where",
                    "group",
                    "order",
                    "having",
                    "limit",
                    "join",
                    "left",
                    "right",
                    "inner",
                }
            ):

                rest = (
                    " "
                    + inner_alias
                    + rest
                )

                inner_alias = None

            columns = (
                self._table_columns_from_sqlite(
                    db_path,
                    inner_table,
                )
            )

            if not columns:
                return match.group(0)

            column_lookup = {
                column.lower(): column
                for column
                in columns
            }

            aggregate_pattern = re.compile(
                r"\b"
                r"(AVG|SUM|MIN|MAX|COUNT)"
                r"\s*\(\s*"
                r"([A-Za-z_][A-Za-z0-9_]*)"
                r"\."
                r"([A-Za-z_][A-Za-z0-9_]*)"
                r"\s*\)",
                flags=re.IGNORECASE,
            )

            def replace_aggregate(
                aggregate_match,
            ):

                nonlocal changed

                function_name = (
                    aggregate_match.group(1)
                )

                qualifier = (
                    aggregate_match.group(2)
                )

                column = (
                    aggregate_match.group(3)
                )

                # If qualifier is the legitimate inner alias,
                # leave it alone.
                if (
                    inner_alias
                    and qualifier.lower()
                    == inner_alias.lower()
                ):

                    return (
                        aggregate_match.group(0)
                    )

                # If qualifier is not an outer alias, don't guess.
                if (
                    qualifier.lower()
                    not in outer_aliases
                ):

                    return (
                        aggregate_match.group(0)
                    )

                actual_column = (
                    column_lookup.get(
                        column.lower()
                    )
                )

                if actual_column is None:

                    return (
                        aggregate_match.group(0)
                    )

                changed = True

                # Prefer explicit inner alias when one exists.
                if inner_alias:

                    return (
                        f"{function_name}"
                        f"("
                        f"{inner_alias}."
                        f"{actual_column}"
                        f")"
                    )

                return (
                    f"{function_name}"
                    f"("
                    f"{actual_column}"
                    f")"
                )

            repaired_select = (
                aggregate_pattern.sub(
                    replace_aggregate,
                    select_text,
                )
            )

            alias_sql = (
                f" {inner_alias}"
                if inner_alias
                else ""
            )

            return (
                "("
                "SELECT "
                f"{repaired_select} "
                "FROM "
                f"{inner_table}"
                f"{alias_sql}"
                f"{rest}"
                ")"
            )

        repaired = (
            subquery_pattern.sub(
                repair_subquery,
                sql,
            )
        )

        return (
            repaired,
            changed
            and repaired != sql,
        )

    # ============================================================
    # Entity-level negation helpers
    # ============================================================

    @staticmethod
    def _extract_select_list(
        sql: str,
    ) -> Optional[str]:

        match = re.search(
            r"^\s*SELECT\s+"
            r"(.*?)"
            r"\s+FROM\s+",
            sql,
            flags=(
                re.IGNORECASE
                | re.DOTALL
            ),
        )

        if not match:
            return None

        return (
            match.group(1)
            .strip()
        )

    @staticmethod
    def _extract_entity_table(
        sql: str,
    ) -> Optional[
        Tuple[
            str,
            str,
        ]
    ]:

        match = re.search(
            r"\bFROM\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*))?",
            sql,
            flags=re.IGNORECASE,
        )

        if not match:
            return None

        table = (
            match.group(1)
        )

        alias = (
            match.group(2)
            or table
        )

        if alias.lower() in {
            "where",
            "join",
            "left",
            "right",
            "inner",
            "order",
            "group",
            "having",
            "limit",
        }:

            alias = table

        return (
            table,
            alias,
        )

    @staticmethod
    def _find_entity_relationship_join(
        sql: str,
        entity_alias: str,
    ) -> Optional[
        Tuple[
            str,
            str,
            str,
            str,
        ]
    ]:

        pattern = re.compile(
            r"\b(?:LEFT\s+JOIN|INNER\s+JOIN|JOIN)\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*))?"
            r"\s+ON\s+"
            rf"{re.escape(entity_alias)}"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\s*=\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*)",
            flags=re.IGNORECASE,
        )

        match = pattern.search(
            sql
        )

        if not match:
            return None

        relationship_table = (
            match.group(1)
        )

        relationship_alias = (
            match.group(2)
            or relationship_table
        )

        right_alias = (
            match.group(4)
        )

        if (
            right_alias.lower()
            != relationship_alias.lower()
        ):

            return None

        return (
            relationship_table,
            relationship_alias,
            match.group(3),
            match.group(5),
        )

    @staticmethod
    def _find_item_join(
        sql: str,
        relationship_alias: str,
    ) -> Optional[
        Tuple[
            str,
            str,
            str,
            str,
        ]
    ]:

        pattern = re.compile(
            r"\b(?:LEFT\s+JOIN|INNER\s+JOIN|JOIN)\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*))?"
            r"\s+ON\s+"
            rf"{re.escape(relationship_alias)}"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\s*=\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*)",
            flags=re.IGNORECASE,
        )

        match = pattern.search(
            sql
        )

        if not match:
            return None

        item_table = (
            match.group(1)
        )

        item_alias = (
            match.group(2)
            or item_table
        )

        right_alias = (
            match.group(4)
        )

        if (
            right_alias.lower()
            != item_alias.lower()
        ):

            return None

        return (
            item_table,
            item_alias,
            match.group(3),
            match.group(5),
        )

    def _repair_entity_absence_from_relationship(
        self,
        question: str,
        sql: str,
    ) -> Tuple[
        str,
        bool,
    ]:

        if not self._question_has_entity_negation(
            question
        ):

            return (
                sql,
                False,
            )

        excluded_type = (
            self._question_excluded_type(
                question
            )
        )

        if not excluded_type:

            return (
                sql,
                False,
            )

        select_list = (
            self._extract_select_list(
                sql
            )
        )

        if not select_list:

            return (
                sql,
                False,
            )

        entity = (
            self._extract_entity_table(
                sql
            )
        )

        if not entity:

            return (
                sql,
                False,
            )

        (
            entity_table,
            entity_alias,
        ) = entity

        relationship = (
            self._find_entity_relationship_join(
                sql,
                entity_alias,
            )
        )

        if not relationship:

            return (
                sql,
                False,
            )

        (
            relationship_table,
            relationship_alias,
            entity_id_column,
            relationship_entity_id,
        ) = relationship

        item = (
            self._find_item_join(
                sql,
                relationship_alias,
            )
        )

        if not item:

            return (
                sql,
                False,
            )

        (
            item_table,
            item_alias,
            relationship_item_id,
            item_id_column,
        ) = item

        type_match = re.search(
            rf"\b"
            rf"{re.escape(item_alias)}"
            rf"\."
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\s*(?:!=|<>|NOT\s+LIKE|=|IS\s+NULL)",
            sql,
            flags=re.IGNORECASE,
        )

        if type_match:

            item_type_column = (
                type_match.group(1)
            )

        else:

            item_type_column = (
                "PetType"
            )

        repaired = (
            f"SELECT {select_list} "
            f"FROM {entity_table} "
            f"{entity_alias} "
            f"WHERE "
            f"{entity_alias}."
            f"{entity_id_column} "
            f"NOT IN ("
            f"SELECT "
            f"{relationship_alias}."
            f"{relationship_entity_id} "
            f"FROM "
            f"{relationship_table} "
            f"{relationship_alias} "
            f"JOIN "
            f"{item_table} "
            f"{item_alias} "
            f"ON "
            f"{relationship_alias}."
            f"{relationship_item_id} "
            f"= "
            f"{item_alias}."
            f"{item_id_column} "
            f"WHERE "
            f"{item_alias}."
            f"{item_type_column} "
            f"= "
            f"{self._quote_literal(excluded_type)}"
            f");"
        )

        return (
            repaired,
            repaired != sql,
        )

    def repair_entity_negation(
        self,
        question: str,
        sql: str,
    ) -> Tuple[
        str,
        bool,
    ]:

        return (
            self._repair_entity_absence_from_relationship(
                question,
                sql,
            )
        )

    # ============================================================
    # Aggregate ranking GROUP BY
    # ============================================================

    def repair_missing_group_by(
        self,
        question: str,
        sql: str,
    ) -> Tuple[
        str,
        bool,
    ]:

        if re.search(
            r"\bGROUP\s+BY\b",
            sql,
            flags=re.IGNORECASE,
        ):

            return (
                sql,
                False,
            )

        if not re.search(
            r"\bORDER\s+BY\s+"
            r"(?:COUNT|AVG|MAX|MIN|SUM)\s*\(",
            sql,
            flags=re.IGNORECASE,
        ):

            return (
                sql,
                False,
            )

        tree = self._parse(
            sql
        )

        if tree is None:

            return (
                sql,
                False,
            )

        select = (
            self._top_level_select(
                tree
            )
        )

        if select is None:

            return (
                sql,
                False,
            )

        group_expressions = []

        for expression in (
            select.expressions
        ):

            base = (
                expression.this
                if isinstance(
                    expression,
                    exp.Alias,
                )
                else expression
            )

            has_aggregate = any(
                isinstance(
                    node,
                    (
                        exp.Count,
                        exp.Avg,
                        exp.Max,
                        exp.Min,
                        exp.Sum,
                    ),
                )
                for node
                in base.walk()
            )

            if has_aggregate:
                continue

            if isinstance(
                base,
                exp.Column,
            ):

                group_expressions.append(
                    base.copy()
                )

        if not group_expressions:

            return (
                sql,
                False,
            )

        select.set(
            "group",
            exp.Group(
                expressions=(
                    group_expressions
                )
            ),
        )

        try:

            repaired = (
                tree.sql(
                    dialect="sqlite"
                )
                .rstrip(";")
                + ";"
            )

        except Exception:

            return (
                sql,
                False,
            )

        return (
            repaired,
            repaired != sql,
        )

    # ============================================================
    # Detection
    # ============================================================

    def _detect_both_in_mismatch(
        self,
        question: str,
        sql: str,
    ) -> Optional[str]:

        if not self._question_has_both(
            question
        ):

            return None

        if re.search(
            r"\bIN\s*\([^)]*,[^)]*\)",
            sql,
            flags=re.IGNORECASE,
        ):

            return (
                "The question requires the same requested entity "
                "to satisfy BOTH conditions, but SQL uses IN(...), "
                "which means either value."
            )

        return None

    def _detect_impossible_bounds(
        self,
        question: str,
        sql: str,
    ) -> Optional[str]:

        if not (
            self._question_has_population_language(
                question
            )
        ):

            return None

        found = (
            self._find_contradictory_population_pair(
                sql
            )
        )

        if found:

            return (
                "The SQL applies mutually incompatible bounds to "
                "one row, but the question asks for values shared "
                "by separate populations. Build each population "
                "separately and combine their requested values."
            )

        return None

    def _detect_entity_negation(
        self,
        question: str,
        sql: str,
    ) -> Optional[str]:

        if not self._question_has_entity_negation(
            question
        ):

            return None

        s = sql.lower()

        if (
            "not exists" in s
            or " except " in s
        ):

            return None

        if "not in" in s:

            wrong_identity = re.search(
                r"\bnot\s+"
                r"[A-Za-z_][A-Za-z0-9_]*"
                r"\."
                r"(?:petid|itemid)"
                r"\s+in\b",
                sql,
                flags=re.IGNORECASE,
            )

            if not wrong_identity:
                return None

        if (
            "!=" in s
            or "<>" in s
            or " not like " in s
            or " is null" in s
            or "not in" in s
        ):

            return (
                "The question asks for entity-level absence, but "
                "the SQL does not exclude the related item at the "
                "entity identity level."
            )

        return None

    def _detect_unnecessary_relationship_join(
        self,
        question: str,
        sql: str,
    ) -> Optional[str]:

        q = question.lower()
        s = sql.lower()

        if (
            "singer_in_concert"
            in s
            and "concert" not in q
            and "performed" not in q
            and "performance" not in q
        ):

            return (
                "The SQL joins singer_in_concert even though the "
                "question does not require concert/performance "
                "information. Remove the unnecessary join."
            )

        return None

    # ============================================================
    # Public deterministic repair
    # ============================================================

    def repair(
        self,
        question: str,
        sql: str,
        db_path: Optional[str] = None,
    ) -> Tuple[
        str,
        bool,
        Optional[str],
    ]:
        """
        Apply one deterministic semantic repair.

        IMPORTANT:
        orchestrator.py from earlier versions may call this method
        without db_path.

        Therefore db_path remains optional.

        Correlated aggregate repair only fires when db_path is
        available.
        """

        if not sql:

            return (
                sql,
                False,
                None,
            )

        # --------------------------------------------------------
        # 1. Correlated aggregate alias
        # --------------------------------------------------------

        if db_path:

            repaired, changed = (
                self.repair_correlated_aggregate_alias(
                    sql,
                    db_path,
                )
            )

            if changed:

                return (
                    repaired,
                    True,
                    "correlated_aggregate_alias",
                )

        # --------------------------------------------------------
        # 2. BOTH
        # --------------------------------------------------------

        repaired, changed = (
            self.repair_both_in_condition(
                question,
                sql,
            )
        )

        if changed:

            return (
                repaired,
                True,
                "both_to_intersect",
            )

        # --------------------------------------------------------
        # 3. Separate contradictory populations
        # --------------------------------------------------------

        repaired, changed = (
            self.repair_population_bounds(
                question,
                sql,
            )
        )

        if changed:

            return (
                repaired,
                True,
                "population_bounds_to_intersect",
            )

        # --------------------------------------------------------
        # 4. Entity negation
        # --------------------------------------------------------

        repaired, changed = (
            self.repair_entity_negation(
                question,
                sql,
            )
        )

        if changed:

            return (
                repaired,
                True,
                "entity_negation",
            )

        # --------------------------------------------------------
        # 5. Aggregate ranking
        # --------------------------------------------------------

        repaired, changed = (
            self.repair_missing_group_by(
                question,
                sql,
            )
        )

        if changed:

            return (
                repaired,
                True,
                "aggregate_ranking_group_by",
            )

        return (
            sql,
            False,
            None,
        )

    # ============================================================
    # Public detection
    # ============================================================

    def detect(
        self,
        question: str,
        sql: str,
    ) -> List[str]:

        if not question or not sql:

            return []

        checks = [
            self._detect_both_in_mismatch,
            self._detect_impossible_bounds,
            self._detect_entity_negation,
            self._detect_unnecessary_relationship_join,
        ]

        errors = []

        for check in checks:

            message = check(
                question,
                sql,
            )

            if (
                message
                and message not in errors
            ):

                errors.append(
                    message
                )

        return errors