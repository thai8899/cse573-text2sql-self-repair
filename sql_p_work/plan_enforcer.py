import re
from typing import Dict, List, Optional, Tuple

from .aggregate_intent import AggregateIntentAnalyzer


class PlanEnforcer:
    """
    Deterministically enforce high-confidence logical-plan
    requirements that are already proven by natural-language
    analysis.

    This module is deliberately conservative.

    It DOES:
      - preserve explicitly requested AVG / MIN / MAX / SUM
      - preserve explicitly requested COUNT
      - preserve explicit grouping when the plan already grounds it
      - reuse an already-grounded aggregate argument
      - avoid duplicate target expressions

    It DOES NOT:
      - guess arbitrary schema columns
      - map ordinary NL phrases such as "name" to schema columns
      - invent joins
      - invent filters
      - invent ranking semantics
      - inspect gold SQL
      - generate SQL

    Example:

        Question:
            What is the average, minimum, and maximum age
            of all singers from France?

        Planner:
            TARGET: AVG(singer.Age)

        Deterministic aggregate analysis:
            AVG, MIN, MAX

        Enforcer:
            TARGET:
                AVG(singer.Age),
                MIN(singer.Age),
                MAX(singer.Age)

    This is safe because singer.Age was already grounded by the
    planner. We are restoring requested aggregate operators, not
    inventing a schema mapping.
    """

    AGGREGATE_FUNCTIONS = (
        "AVG",
        "MIN",
        "MAX",
        "SUM",
        "COUNT",
    )

    def __init__(
        self,
        aggregate_analyzer: Optional[
            AggregateIntentAnalyzer
        ] = None,
    ):

        self.aggregate_analyzer = (
            aggregate_analyzer
            if aggregate_analyzer is not None
            else AggregateIntentAnalyzer()
        )

    # ============================================================
    # Generic helpers
    # ============================================================

    @staticmethod
    def _is_none(
        value: str,
    ) -> bool:

        if value is None:
            return True

        return (
            value.strip().lower()
            in {
                "",
                "none",
                "null",
                "n/a",
                "na",
                "-",
            }
        )

    @staticmethod
    def _normalize_space(
        value: str,
    ) -> str:

        if value is None:
            return ""

        return re.sub(
            r"\s+",
            " ",
            str(value),
        ).strip()

    @staticmethod
    def _normalize_expression_key(
        expression: str,
    ) -> str:

        return re.sub(
            r"\s+",
            "",
            expression.lower(),
        )

    # ============================================================
    # Comma-aware expression splitting
    # ============================================================

    @staticmethod
    def _split_expressions(
        value: str,
    ) -> List[str]:
        """
        Split a comma-separated logical expression list while
        respecting parentheses.

        Example:

            singer.Country, COUNT(*)

        ->

            [
                "singer.Country",
                "COUNT(*)",
            ]

        Also handles:

            ROUND(AVG(x), 2), MAX(x)
        """

        if not value:
            return []

        result = []
        current = []
        depth = 0
        quote = None

        for char in value:

            if quote:

                current.append(
                    char
                )

                if char == quote:
                    quote = None

                continue

            if char in {
                "'",
                '"',
            }:

                quote = char

                current.append(
                    char
                )

                continue

            if char == "(":

                depth += 1

                current.append(
                    char
                )

                continue

            if char == ")":

                depth = max(
                    0,
                    depth - 1,
                )

                current.append(
                    char
                )

                continue

            if (
                char == ","
                and depth == 0
            ):

                piece = (
                    "".join(
                        current
                    )
                    .strip()
                )

                if piece:
                    result.append(
                        piece
                    )

                current = []

                continue

            current.append(
                char
            )

        piece = (
            "".join(
                current
            )
            .strip()
        )

        if piece:
            result.append(
                piece
            )

        return result

    @classmethod
    def _deduplicate_expressions(
        cls,
        expressions: List[str],
    ) -> List[str]:

        result = []
        seen = set()

        for expression in expressions:

            expression = (
                expression.strip()
            )

            if not expression:
                continue

            key = (
                cls._normalize_expression_key(
                    expression
                )
            )

            if key in seen:
                continue

            seen.add(
                key
            )

            result.append(
                expression
            )

        return result

    # ============================================================
    # Aggregate parsing
    # ============================================================

    @staticmethod
    def _aggregate_expression(
        expression: str,
    ) -> Optional[
        Tuple[
            str,
            str,
        ]
    ]:
        """
        Return:

            (function_name, argument)

        for a simple aggregate expression.

        Examples:

            AVG(singer.Age)
                -> ("AVG", "singer.Age")

            COUNT(*)
                -> ("COUNT", "*")

            MAX(stadium.Capacity)
                -> ("MAX", "stadium.Capacity")

        Aliases are tolerated:

            AVG(singer.Age) AS average_age
        """

        if not expression:
            return None

        match = re.match(
            r"^\s*"
            r"(AVG|MIN|MAX|SUM|COUNT)"
            r"\s*\("
            r"\s*(.*?)\s*"
            r"\)"
            r"(?:\s+AS\s+"
            r"[A-Za-z_][A-Za-z0-9_]*)?"
            r"\s*$",
            expression,
            flags=re.IGNORECASE,
        )

        if not match:
            return None

        return (
            match.group(1).upper(),
            match.group(2).strip(),
        )

    @classmethod
    def _find_grounded_aggregate_argument(
        cls,
        target_expressions: List[str],
    ) -> Optional[str]:
        """
        Find an aggregate argument that has already been grounded
        by the planner.

        We deliberately ignore COUNT(*) because '*' cannot ground
        AVG/MIN/MAX/SUM.
        """

        for expression in target_expressions:

            parsed = (
                cls._aggregate_expression(
                    expression
                )
            )

            if not parsed:
                continue

            function_name, argument = (
                parsed
            )

            if (
                function_name
                in {
                    "AVG",
                    "MIN",
                    "MAX",
                    "SUM",
                }
                and argument
                and argument != "*"
            ):

                return argument

        return None

    @classmethod
    def _present_aggregate_functions(
        cls,
        target_expressions: List[str],
    ) -> List[str]:

        functions = []

        for expression in target_expressions:

            parsed = (
                cls._aggregate_expression(
                    expression
                )
            )

            if not parsed:
                continue

            function_name, _argument = (
                parsed
            )

            if (
                function_name
                not in functions
            ):

                functions.append(
                    function_name
                )

        return functions

    # ============================================================
    # Group grounding
    # ============================================================

    @classmethod
    def _group_expressions(
        cls,
        fields: Dict[str, str],
    ) -> List[str]:

        group_value = (
            fields.get(
                "GROUP",
                "",
            )
            or ""
        )

        if cls._is_none(
            group_value
        ):

            return []

        return (
            cls._split_expressions(
                group_value
            )
        )

    @staticmethod
    def _simple_qualified_column(
        expression: str,
    ) -> bool:

        return bool(
            re.fullmatch(
                r"\s*"
                r"[A-Za-z_][A-Za-z0-9_]*"
                r"\."
                r"[A-Za-z_][A-Za-z0-9_]*"
                r"\s*",
                expression,
            )
        )

    # ============================================================
    # Explicit aggregate enforcement
    # ============================================================

    def _enforce_requested_aggregates(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> Tuple[
        Dict[str, str],
        List[str],
    ]:

        result = dict(
            fields
        )

        changes = []

        intent = (
            self.aggregate_analyzer
            .analyze(
                question
            )
        )

        requested = list(
            intent.requested_functions
        )

        if not requested:

            return (
                result,
                changes,
            )

        target_value = (
            result.get(
                "TARGET",
                "",
            )
            or ""
        )

        target_expressions = (
            []
            if self._is_none(
                target_value
            )
            else self._split_expressions(
                target_value
            )
        )

        present_functions = (
            self._present_aggregate_functions(
                target_expressions
            )
        )

        # --------------------------------------------------------
        # AVG / MIN / MAX / SUM
        # --------------------------------------------------------

        requested_value_aggregates = [
            function
            for function
            in requested
            if function
            in {
                "AVG",
                "MIN",
                "MAX",
                "SUM",
            }
        ]

        if requested_value_aggregates:

            grounded_argument = (
                self._find_grounded_aggregate_argument(
                    target_expressions
                )
            )

            # ----------------------------------------------------
            # IMPORTANT:
            #
            # If Qwen has not grounded any aggregate argument, we
            # do not invent one.
            # ----------------------------------------------------

            if grounded_argument:

                rebuilt = []

                # Preserve non-aggregate requested outputs.
                for expression in (
                    target_expressions
                ):

                    parsed = (
                        self._aggregate_expression(
                            expression
                        )
                    )

                    if not parsed:

                        rebuilt.append(
                            expression
                        )

                # Preserve aggregate order from the question.
                for function_name in (
                    requested_value_aggregates
                ):

                    rebuilt.append(
                        (
                            f"{function_name}"
                            f"({grounded_argument})"
                        )
                    )

                # COUNT can coexist with other explicitly
                # requested aggregates, although uncommon.
                if (
                    "COUNT"
                    in requested
                    and "COUNT"
                    in present_functions
                ):

                    for expression in (
                        target_expressions
                    ):

                        parsed = (
                            self._aggregate_expression(
                                expression
                            )
                        )

                        if (
                            parsed
                            and parsed[0]
                            == "COUNT"
                        ):

                            rebuilt.append(
                                expression
                            )

                rebuilt = (
                    self._deduplicate_expressions(
                        rebuilt
                    )
                )

                new_target = (
                    ", ".join(
                        rebuilt
                    )
                )

                if (
                    new_target
                    and new_target
                    != target_value
                ):

                    result[
                        "TARGET"
                    ] = new_target

                    changes.append(
                        (
                            "restored explicit aggregate "
                            "projection: "
                            + ", ".join(
                                requested_value_aggregates
                            )
                        )
                    )

        # --------------------------------------------------------
        # COUNT
        # --------------------------------------------------------

        if "COUNT" in requested:

            current_target = (
                result.get(
                    "TARGET",
                    "",
                )
                or ""
            )

            current_expressions = (
                []
                if self._is_none(
                    current_target
                )
                else self._split_expressions(
                    current_target
                )
            )

            present_functions = (
                self._present_aggregate_functions(
                    current_expressions
                )
            )

            if (
                "COUNT"
                not in present_functions
            ):

                group_expressions = (
                    self._group_expressions(
                        result
                    )
                )

                # ------------------------------------------------
                # Grouped count:
                #
                # "How many singers are from each country?"
                #
                # If GROUP is already grounded, use it as the
                # non-aggregate output and append COUNT(*).
                # ------------------------------------------------

                if (
                    intent.grouping_phrase
                    and group_expressions
                ):

                    rebuilt = []

                    for expression in (
                        group_expressions
                    ):

                        if (
                            self._simple_qualified_column(
                                expression
                            )
                        ):

                            rebuilt.append(
                                expression
                            )

                    # Preserve any non-aggregate target expressions
                    # not already represented by GROUP.
                    for expression in (
                        current_expressions
                    ):

                        if (
                            self._aggregate_expression(
                                expression
                            )
                        ):

                            continue

                        rebuilt.append(
                            expression
                        )

                    rebuilt = (
                        self._deduplicate_expressions(
                            rebuilt
                        )
                    )

                    rebuilt.append(
                        "COUNT(*)"
                    )

                    result[
                        "TARGET"
                    ] = ", ".join(
                        self._deduplicate_expressions(
                            rebuilt
                        )
                    )

                    changes.append(
                        "restored explicit grouped COUNT"
                    )

                # ------------------------------------------------
                # Ungrouped count:
                #
                # "How many singers do we have?"
                #
                # COUNT(*) is safe because COUNT itself is
                # explicitly requested and no grouping output is
                # required.
                # ------------------------------------------------

                elif (
                    not intent.grouping_phrase
                ):

                    # If target contains only obviously erroneous
                    # non-aggregate planner material, COUNT(*) is
                    # still the explicit requested answer.
                    result[
                        "TARGET"
                    ] = "COUNT(*)"

                    changes.append(
                        "restored explicit COUNT"
                    )

        return (
            result,
            changes,
        )

    # ============================================================
    # Group consistency
    # ============================================================

    def _enforce_group_consistency(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> Tuple[
        Dict[str, str],
        List[str],
    ]:

        result = dict(
            fields
        )

        changes = []

        intent = (
            self.aggregate_analyzer
            .analyze(
                question
            )
        )

        if (
            "COUNT"
            not in intent.requested_functions
            or not intent.grouping_phrase
        ):

            return (
                result,
                changes,
            )

        group_expressions = (
            self._group_expressions(
                result
            )
        )

        # --------------------------------------------------------
        # We do not invent GROUP when it is missing because mapping
        # "country" -> singer.Country is schema-linking work.
        #
        # We only preserve an already-grounded group.
        # --------------------------------------------------------

        if not group_expressions:

            return (
                result,
                changes,
            )

        clean_groups = [
            expression
            for expression
            in group_expressions
            if self._simple_qualified_column(
                expression
            )
        ]

        if not clean_groups:

            return (
                result,
                changes,
            )

        new_group = ", ".join(
            self._deduplicate_expressions(
                clean_groups
            )
        )

        if (
            new_group
            and new_group
            != result.get(
                "GROUP",
                "",
            )
        ):

            result[
                "GROUP"
            ] = new_group

            changes.append(
                "normalized explicit grouping"
            )

        return (
            result,
            changes,
        )

    # ============================================================
    # Public API
    # ============================================================

    def enforce(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> Tuple[
        Dict[str, str],
        bool,
        List[str],
    ]:
        """
        Return:

            enforced_fields,
            changed,
            reasons
        """

        result = dict(
            fields
        )

        reasons = []

        (
            result,
            aggregate_changes,
        ) = (
            self._enforce_requested_aggregates(
                question,
                result,
            )
        )

        reasons.extend(
            aggregate_changes
        )

        (
            result,
            group_changes,
        ) = (
            self._enforce_group_consistency(
                question,
                result,
            )
        )

        reasons.extend(
            group_changes
        )

        # Deduplicate reasons.
        unique_reasons = []

        for reason in reasons:

            if reason not in unique_reasons:

                unique_reasons.append(
                    reason
                )

        return (
            result,
            bool(
                unique_reasons
            ),
            unique_reasons,
        )