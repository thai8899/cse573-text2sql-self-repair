import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class TRCValidationResult:
    is_valid: bool
    errors: List[str]
    fields: Dict[str, str]


class TRCValidator:
    """
    Validate the intermediate logical plan before SQL synthesis.

    V13.1 fixes:

      - Reject literal prompt placeholders such as:
            <exact requested output expressions>

      - Reject angle-bracket template values generally.

      - Reject vague prose.

      - Require all ten fields.

      - Validate real schema tables/columns.

      - Support aliases declared in TABLES.

      - Reject TABLES fields that contain SQL clauses such as:
            JOIN
            WHERE
            GROUP BY
            ORDER BY

        TABLES must contain table declarations only.
    """

    REQUIRED_FIELDS = (
        "TARGET",
        "TABLES",
        "JOINS",
        "FILTERS",
        "GROUP",
        "HAVING",
        "ORDER",
        "LIMIT",
        "SET_OPERATION",
        "NOTES",
    )

    NULL_VALUES = {
        "",
        "none",
        "n/a",
        "na",
        "null",
        "-",
    }

    def __init__(
        self,
        schema_linker,
    ):
        self.schema_linker = schema_linker

    # ============================================================
    # Generic helpers
    # ============================================================

    @staticmethod
    def _normalize_identifier(
        value: str,
    ) -> str:

        if not value:
            return ""

        return re.sub(
            r"[^a-z0-9]",
            "",
            value.lower(),
        )

    @classmethod
    def _is_none_value(
        cls,
        value: str,
    ) -> bool:

        if value is None:
            return True

        return (
            value.strip().lower()
            in cls.NULL_VALUES
        )

    @staticmethod
    def _contains_placeholder(
        value: str,
    ) -> bool:
        """
        Reject prompt-template values such as:

            <exact requested output expressions>
            <tables or NONE>
        """

        if not value:
            return False

        return bool(
            re.search(
                r"<[^<>]+>",
                value,
            )
        )

    # ============================================================
    # Plan parsing
    # ============================================================

    def parse_plan(
        self,
        plan: str,
    ) -> Dict[str, str]:

        fields: Dict[str, str] = {}

        if not plan:
            return fields

        names = "|".join(
            re.escape(field)
            for field
            in self.REQUIRED_FIELDS
        )

        pattern = re.compile(
            rf"(?im)^\s*"
            rf"({names})"
            rf"\s*:\s*(.*?)\s*$"
        )

        for match in pattern.finditer(
            plan
        ):

            field = (
                match.group(1)
                .upper()
                .strip()
            )

            value = (
                match.group(2)
                .strip()
            )

            if field not in fields:
                fields[field] = value

        return fields

    # ============================================================
    # Schema helpers
    # ============================================================

    def _schema(
        self,
        db_path: str,
    ) -> Dict[str, Any]:

        return (
            self.schema_linker
            .get_schema(
                db_path
            )
        )

    def _find_schema_table(
        self,
        schema: Dict[str, Any],
        proposed: str,
    ) -> Optional[str]:

        wanted = (
            proposed.lower()
        )

        wanted_normalized = (
            self._normalize_identifier(
                proposed
            )
        )

        for table in schema:

            if (
                table.lower()
                == wanted
            ):
                return table

            if (
                self._normalize_identifier(
                    table
                )
                == wanted_normalized
            ):
                return table

        return None

    def _column_exists(
        self,
        schema: Dict[str, Any],
        table: str,
        proposed: str,
    ) -> bool:

        actual_table = (
            self._find_schema_table(
                schema,
                table,
            )
        )

        if actual_table is None:
            return False

        wanted = (
            proposed.lower()
        )

        wanted_normalized = (
            self._normalize_identifier(
                proposed
            )
        )

        for column in (
            schema[actual_table]
            .get(
                "columns",
                [],
            )
        ):

            name = (
                column["name"]
            )

            if (
                name.lower()
                == wanted
            ):
                return True

            if (
                self._normalize_identifier(
                    name
                )
                == wanted_normalized
            ):
                return True

        return False

    # ============================================================
    # TABLES
    # ============================================================

    def _parse_table_declarations(
        self,
        tables_text: str,
    ) -> List[
        Tuple[
            str,
            Optional[str],
        ]
    ]:
        """
        Supported:

            singer

            singer s

            singer AS s

            singer s, concert c

        Not supported:

            singer JOIN concert ...
        """

        if self._is_none_value(
            tables_text
        ):
            return []

        declarations = []

        for piece in re.split(
            r"\s*,\s*",
            tables_text,
        ):

            piece = (
                piece.strip()
            )

            if not piece:
                continue

            match = re.fullmatch(
                r"([A-Za-z_][A-Za-z0-9_]*)"
                r"(?:\s+(?:AS\s+)?"
                r"([A-Za-z_][A-Za-z0-9_]*))?",
                piece,
                flags=re.IGNORECASE,
            )

            if not match:
                continue

            declarations.append(
                (
                    match.group(1),
                    match.group(2),
                )
            )

        return declarations

    def _alias_map(
        self,
        fields: Dict[str, str],
        schema: Dict[str, Any],
    ) -> Dict[str, str]:

        result = {}

        tables_text = (
            fields.get(
                "TABLES",
                "",
            )
        )

        declarations = (
            self._parse_table_declarations(
                tables_text
            )
        )

        for (
            table,
            alias,
        ) in declarations:

            actual = (
                self._find_schema_table(
                    schema,
                    table,
                )
            )

            if actual is None:
                continue

            result[
                actual.lower()
            ] = actual

            result[
                table.lower()
            ] = actual

            if alias:

                result[
                    alias.lower()
                ] = actual

        return result

    # ============================================================
    # Qualified references
    # ============================================================

    @staticmethod
    def _qualified_references(
        text: str,
    ) -> List[
        Tuple[
            str,
            str,
        ]
    ]:

        if not text:
            return []

        return re.findall(
            r"\b"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*|\*)",
            text,
        )

    # ============================================================
    # Structural validation
    # ============================================================

    def _validate_structure(
        self,
        plan: str,
        fields: Dict[str, str],
    ) -> List[str]:

        errors = []

        if not plan or not plan.strip():

            return [
                "Logical plan is empty."
            ]

        normalized = (
            " ".join(
                plan.lower().split()
            )
        )

        vague_markers = [
            (
                "the logical plan is a textual "
                "representation"
            ),
            "logical plan is a representation",
            "this is the logical plan",
        ]

        if any(
            marker in normalized
            for marker
            in vague_markers
        ):

            errors.append(
                (
                    "Planner returned prose instead of "
                    "the required structured logical plan."
                )
            )

        for field in (
            self.REQUIRED_FIELDS
        ):

            if field not in fields:

                errors.append(
                    (
                        "Missing required logical-plan "
                        f"field: {field}."
                    )
                )

        # --------------------------------------------------------
        # V13.1:
        # reject literal prompt placeholders.
        # --------------------------------------------------------

        for (
            field,
            value,
        ) in fields.items():

            if self._contains_placeholder(
                value
            ):

                errors.append(
                    (
                        f"{field} still contains a prompt "
                        f"placeholder instead of a real value: "
                        f"{value}"
                    )
                )

        return errors

    # ============================================================
    # TARGET validation
    # ============================================================

    def _validate_target(
        self,
        target: str,
    ) -> List[str]:

        errors = []

        if self._is_none_value(
            target
        ):

            errors.append(
                "TARGET cannot be NONE."
            )

            return errors

        if self._contains_placeholder(
            target
        ):

            errors.append(
                (
                    "TARGET contains a template placeholder "
                    "instead of concrete requested outputs."
                )
            )

        target_lower = (
            target.lower()
        )

        vague_markers = [
            "requested output",
            "requested outputs",
            "requested column",
            "requested columns",
            "relevant column",
            "relevant columns",
            "exact requested",
            "logical plan",
            "textual representation",
        ]

        if any(
            marker in target_lower
            for marker
            in vague_markers
        ):

            errors.append(
                (
                    "TARGET is vague instead of containing "
                    "concrete schema-grounded outputs."
                )
            )

        return errors

    # ============================================================
    # TABLE validation
    # ============================================================

    def _validate_target_syntax(
        self,
        fields: Dict[str, str],
    ) -> List[str]:
        """
        TARGET must contain real output expressions.
        Reject malformed values such as:
            TARGET: TABLES:
            TARGET: TARGET:
            TARGET: NONE
        Also require simple non-aggregate targets to be qualified
        table.column references.
        """

        errors = []

        if "TARGET" not in fields:
            return errors

        target = fields["TARGET"].strip()

        if self._is_none_value(target):
            return errors

        labels = {
            field.lower()
            for field in self.REQUIRED_FIELDS
        }

        cleaned = (
            target.strip()
            .rstrip(":")
            .strip()
            .lower()
        )

        if cleaned in labels:
            errors.append(
                (
                    "TARGET contains a logical-plan label instead of "
                    f"an output expression: {target}"
                )
            )

        if target.lower() in {
            "tables:",
            "target:",
            "none",
            "tables",
            "target",
        }:
            errors.append(
                (
                    "TARGET is malformed and does not contain a real "
                    "output expression."
                )
            )

        if (
            not re.search(r"[.()]", target)
            and not re.search(r"\b(?:count|max|min|sum|avg|round|abs|lower|upper|length)\s*\(", target, flags=re.IGNORECASE)
            and not re.search(r"\b(?:\d+|[A-Za-z_][A-Za-z0-9_]*)\b", target)
        ):
            errors.append(
                (
                    "TARGET should be a concrete schema-qualified output "
                    "expression, not an unqualified label."
                )
            )

        if (
            not re.search(r"\b[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\b", target)
            and not re.search(r"\b(?:count|max|min|sum|avg|round|abs|lower|upper|length)\s*\(", target, flags=re.IGNORECASE)
            and not re.search(r"^\s*['\"]", target)
        ):
            errors.append(
                (
                    "Simple TARGET values must be qualified as "
                    "table.column references."
                )
            )

        return errors

    def _validate_required_table_usage(
        self,
        fields: Dict[str, str],
    ) -> List[str]:
        """
        If TARGET/FILTERS/etc contain qualified references,
        TABLES cannot be NONE.
        """

        errors = []

        tables = fields.get("TABLES", "")

        if not self._is_none_value(tables):
            return errors

        checked_fields = (
            "TARGET",
            "JOINS",
            "FILTERS",
            "GROUP",
            "HAVING",
            "ORDER",
        )

        for field in checked_fields:
            value = fields.get(field, "")

            if self._is_none_value(value):
                continue

            if re.search(
                r"\b[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\b",
                value,
            ):
                errors.append(
                    (
                        f"{field} references qualified columns but "
                        "TABLES is NONE."
                    )
                )

        return errors

    def _validate_clause_prefixes(
        self,
        fields: Dict[str, str],
    ) -> List[str]:
        """
        The logical plan stores semantic expressions, not SQL clause
        syntax.
        Reject:
            FILTERS: WHERE ...
            GROUP: BY ...
            ORDER: BY ...
            JOINS: JOIN ...
        """

        errors = []
        checks = {
            "FILTERS": (
                r"^\s*WHERE\b",
                "FILTERS must not begin with WHERE.",
            ),
            "GROUP": (
                r"^\s*(?:GROUP\s+)?BY\b",
                "GROUP must contain expressions, not GROUP BY syntax.",
            ),
            "ORDER": (
                r"^\s*(?:ORDER\s+)?BY\b",
                "ORDER must contain expressions, not ORDER BY syntax.",
            ),
            "JOINS": (
                r"^\s*JOIN\b",
                "JOINS must contain relationships, not JOIN syntax.",
            ),
        }

        for field, (pattern, message) in checks.items():
            value = fields.get(field, "")

            if self._is_none_value(value):
                continue

            if re.match(pattern, value, flags=re.IGNORECASE):
                errors.append(message)

        return errors

    def _validate_tables(
        self,
        fields: Dict[str, str],
        schema: Dict[str, Any],
    ) -> List[str]:

        errors = []

        tables_text = (
            fields.get(
                "TABLES",
                "",
            )
        )

        if self._contains_placeholder(
            tables_text
        ):

            return errors

        # --------------------------------------------------------
        # TABLES must not contain SQL clauses.
        # --------------------------------------------------------

        if re.search(
            r"\b"
            r"(JOIN|WHERE|GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT)"
            r"\b",
            tables_text,
            flags=re.IGNORECASE,
        ):

            errors.append(
                (
                    "TABLES contains SQL clauses. TABLES must "
                    "contain only comma-separated table "
                    "declarations."
                )
            )

            return errors

        declarations = (
            self._parse_table_declarations(
                tables_text
            )
        )

        if (
            not self._is_none_value(
                tables_text
            )
            and not declarations
        ):

            errors.append(
                (
                    "TABLES is not in the required table-list "
                    "format."
                )
            )

            return errors

        for (
            table,
            _alias,
        ) in declarations:

            if (
                self._find_schema_table(
                    schema,
                    table,
                )
                is None
            ):

                errors.append(
                    (
                        f"Unknown table '{table}'. "
                        "It does not exist in the schema."
                    )
                )

        return errors

    # ============================================================
    # Schema-reference validation
    # ============================================================

    def _validate_qualified_references(
        self,
        fields: Dict[str, str],
        schema: Dict[str, Any],
    ) -> List[str]:

        errors = []

        aliases = (
            self._alias_map(
                fields,
                schema,
            )
        )

        fields_to_check = (
            "TARGET",
            "JOINS",
            "FILTERS",
            "GROUP",
            "HAVING",
            "ORDER",
        )

        for field in fields_to_check:

            text = (
                fields.get(
                    field,
                    "",
                )
            )

            if (
                self._is_none_value(
                    text
                )
                or self._contains_placeholder(
                    text
                )
            ):

                continue

            for (
                qualifier,
                column,
            ) in (
                self._qualified_references(
                    text
                )
            ):

                table = aliases.get(
                    qualifier.lower()
                )

                # Allow direct schema table qualification even if
                # TABLES formatting itself has another error.
                if table is None:

                    table = (
                        self._find_schema_table(
                            schema,
                            qualifier,
                        )
                    )

                if table is None:

                    errors.append(
                        (
                            f"{field} references unknown table "
                            f"or alias '{qualifier}' in "
                            f"'{qualifier}.{column}'."
                        )
                    )

                    continue

                if column == "*":
                    continue

                if not self._column_exists(
                    schema,
                    table,
                    column,
                ):

                    errors.append(
                        (
                            f"{field} references unknown column "
                            f"'{qualifier}.{column}'. "
                            f"Table '{table}' does not contain "
                            f"column '{column}'."
                        )
                    )

        return errors

    # ============================================================
    # SET_OPERATION validation
    # ============================================================

    def _validate_set_operation(
        self,
        fields: Dict[str, str],
    ) -> List[str]:

        if "SET_OPERATION" not in fields:
            return []

        value = (
            fields[
                "SET_OPERATION"
            ]
            .strip()
            .upper()
        )

        if self._contains_placeholder(
            value
        ):

            return []

        allowed = {
            "NONE",
            "INTERSECT",
            "UNION",
            "EXCEPT",
        }

        if value not in allowed:

            return [
                (
                    "SET_OPERATION must be one of "
                    "NONE, INTERSECT, UNION, EXCEPT."
                )
            ]

        return []

    # ============================================================
    # LIMIT validation
    # ============================================================

    def _validate_limit(
        self,
        fields: Dict[str, str],
    ) -> List[str]:

        if "LIMIT" not in fields:
            return []

        value = (
            fields[
                "LIMIT"
            ]
            .strip()
        )

        if (
            self._is_none_value(
                value
            )
            or self._contains_placeholder(
                value
            )
        ):

            return []

        if not re.fullmatch(
            r"\d+",
            value,
        ):

            return [
                (
                    "LIMIT must be an integer or NONE."
                )
            ]

        return []

    # ============================================================
    # Public API
    # ============================================================

    def _validate_embedded_labels(
        self,
        fields: Dict[str, str],
    ) -> List[str]:
        """
        Reject logical-plan fields that accidentally contain another
        field label.
        Examples:
            JOINS: FILTERS: ...
            GROUP: HAVING:
            ORDER: LIMIT:
        These indicate malformed structured output.
        """

        errors = []
        labels = "|".join(
            re.escape(field)
            for field in self.REQUIRED_FIELDS
        )
        pattern = re.compile(
            rf"\b(?:{labels})\s*:",
            flags=re.IGNORECASE,
        )

        for field, value in fields.items():
            if not value:
                continue

            match = pattern.search(value)
            if match:
                errors.append(
                    (
                        f"{field} contains another logical-plan label "
                        f"inside its value: '{value}'."
                    )
                )

        return errors

    def _validate_plan_minimality(
        self,
        fields: Dict[str, str],
        question: str = "",
    ) -> List[str]:
        """
        Detect obvious planner over-generation.
        This remains conservative.
        We reject operations only when the natural-language question
        provides no reasonable evidence for them.
        """

        errors = []
        q = question.lower() if question else ""

        group_value = fields.get("GROUP", "")
        having_value = fields.get("HAVING", "")
        order_value = fields.get("ORDER", "")
        limit_value = fields.get("LIMIT", "")

        # ------------------------------------------------------------
        # GROUP
        # ------------------------------------------------------------

        grouping_markers = (
            "group",
            "each ",
            "per ",
            "for every",
            "for each",
            "by country",
            "by city",
            "by state",
            "by year",
            "by month",
            "by day",
            "by team",
            "by type",
            "by category",
            "by department",
            "by school",
            "by age",
        )

        aggregate_markers = (
            "count",
            "average",
            "avg",
            "mean",
            "sum",
            "total",
            "maximum",
            "minimum",
            "max",
            "min",
            "largest",
            "smallest",
            "highest",
            "lowest",
            "youngest",
            "oldest",
            "newest",
            "earliest",
            "latest",
        )

        if (
            group_value
            and not self._is_none_value(group_value)
            and not any(marker in q for marker in grouping_markers)
            and not any(marker in q for marker in aggregate_markers)
        ):
            errors.append(
                "GROUP is present without a grouping request in the question."
            )

        if (
            having_value
            and not self._is_none_value(having_value)
            and "having" not in q
            and "group" not in q
        ):
            errors.append(
                "HAVING is present without a matching grouping or aggregate request."
            )

        # ------------------------------------------------------------
        # ORDER
        # ------------------------------------------------------------

        ordering_markers = (
            "order",
            "sort",
            "rank",
            "top",
            "highest",
            "lowest",
            "largest",
            "smallest",
            "maximum",
            "minimum",
            "youngest",
            "oldest",
            "newest",
            "earliest",
            "latest",
            "most",
            "fewest",
            "first",
            "last",
        )

        if (
            order_value
            and not self._is_none_value(order_value)
            and not any(marker in q for marker in ordering_markers)
        ):
            errors.append(
                "ORDER is present without an ordering request in the question."
            )

        # ------------------------------------------------------------
        # LIMIT
        # ------------------------------------------------------------

        limit_markers = (
            "limit",
            "top",
            "first",
            "most",
            "fewest",
            "highest",
            "lowest",
            "largest",
            "smallest",
            "maximum",
            "minimum",
            "youngest",
            "oldest",
            "newest",
            "earliest",
            "latest",
            "max",
            "min",
        )

        if (
            limit_value
            and not self._is_none_value(limit_value)
            and not any(marker in q for marker in limit_markers)
        ):
            errors.append(
                "LIMIT is present without a limit or ranking request in the question."
            )

        return errors

    def validate(
        self,
        plan: str,
        db_path: str,
        question: str = "",
    ) -> TRCValidationResult:

        fields = (
            self.parse_plan(
                plan
            )
        )

        schema = (
            self._schema(
                db_path
            )
        )

        errors = []

        errors.extend(
            self._validate_structure(
                plan,
                fields,
            )
        )

        errors.extend(
            self._validate_embedded_labels(
                fields
            )
        )

        errors.extend(
            self._validate_plan_minimality(
                fields,
                question,
            )
        )

        if "TARGET" in fields:

            errors.extend(
                self._validate_target(
                    fields[
                        "TARGET"
                    ]
                )
            )

        errors.extend(
            self._validate_tables(
                fields,
                schema,
            )
        )

        errors.extend(
            self._validate_target_syntax(
                fields
            )
        )
        errors.extend(
            self._validate_required_table_usage(
                fields
            )
        )
        errors.extend(
            self._validate_clause_prefixes(
                fields
            )
        )

        errors.extend(
            self._validate_qualified_references(
                fields,
                schema,
            )
        )

        errors.extend(
            self._validate_set_operation(
                fields
            )
        )

        errors.extend(
            self._validate_limit(
                fields
            )
        )

        unique_errors = []

        for error in errors:

            if error not in unique_errors:

                unique_errors.append(
                    error
                )

        return TRCValidationResult(
            is_valid=(
                len(unique_errors)
                == 0
            ),
            errors=unique_errors,
            fields=fields,
        )

    @staticmethod
    def feedback_text(
        result: TRCValidationResult,
    ) -> str:

        if result.is_valid:

            return (
                "The logical plan is valid."
            )

        return "\n".join(
            f"- {error}"
            for error
            in result.errors
        )