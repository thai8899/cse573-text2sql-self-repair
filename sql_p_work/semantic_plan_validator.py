import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from .aggregate_intent import AggregateIntentAnalyzer


@dataclass
class SemanticPlanValidationResult:
    is_valid: bool
    errors: List[str]


class SemanticPlanValidator:
    """
    Validate high-confidence semantic coverage between the natural
    language question and a structurally valid logical plan.

    This validator does NOT:
      - generate SQL
      - inspect gold SQL
      - invent schema mappings
      - attempt broad semantic interpretation

    It only checks requirements that can be recovered from the
    question with high confidence.

    Initial coverage checks:

      1. Explicit aggregate functions are preserved in TARGET.

      2. Explicit grouped COUNT requests preserve COUNT and GROUP.

      3. Explicit DISTINCT intent is preserved.

      4. High-confidence numeric comparison filters are not silently
         dropped.

    Requested ordinary output columns are deliberately NOT checked
    here yet because mapping phrases such as:

        "name" -> stadium.Name
        "song name" -> singer.Song_Name

    requires schema-aware semantic linking rather than simple
    deterministic validation.
    """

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
    def _function_present(
        target: str,
        function_name: str,
    ) -> bool:

        if not target:
            return False

        return bool(
            re.search(
                rf"\b"
                rf"{re.escape(function_name)}"
                rf"\s*\(",
                target,
                flags=re.IGNORECASE,
            )
        )

    @staticmethod
    def _contains_distinct_requirement(
        fields: Dict[str, str],
    ) -> bool:

        notes = (
            fields.get(
                "NOTES",
                "",
            )
            or ""
        )

        target = (
            fields.get(
                "TARGET",
                "",
            )
            or ""
        )

        return (
            bool(
                re.search(
                    r"\bDISTINCT\b",
                    notes,
                    flags=re.IGNORECASE,
                )
            )
            or bool(
                re.search(
                    r"\bDISTINCT\b",
                    target,
                    flags=re.IGNORECASE,
                )
            )
        )

    # ============================================================
    # Aggregate coverage
    # ============================================================

    def _validate_aggregate_coverage(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> List[str]:

        errors = []

        intent = (
            self.aggregate_analyzer
            .analyze(
                question
            )
        )

        if (
            not intent.aggregate_requested_as_output
            or not intent.requested_functions
        ):
            return errors

        target = (
            fields.get(
                "TARGET",
                "",
            )
            or ""
        )

        for function_name in (
            intent.requested_functions
        ):
            # COUNT has additional grouping semantics and is
            # validated exclusively by _validate_grouped_count().
            if function_name == "COUNT":
                continue

            if not self._function_present(
                target,
                function_name,
            ):

                errors.append(
                    (
                        "Semantic coverage failure: "
                        f"question explicitly requests "
                        f"{function_name}, but TARGET "
                        f"does not contain "
                        f"{function_name}(...)."
                    )
                )

        return errors

    # ============================================================
    # Grouped COUNT coverage
    # ============================================================

    def _validate_grouped_count(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> List[str]:

        errors = []

        intent = (
            self.aggregate_analyzer
            .analyze(
                question
            )
        )

        if (
            "COUNT"
            not in intent.requested_functions
        ):
            return errors

        target = (
            fields.get(
                "TARGET",
                "",
            )
            or ""
        )

        if not self._function_present(
            target,
            "COUNT",
        ):

            errors.append(
                (
                    "Semantic coverage failure: "
                    "question explicitly requests a count, "
                    "but TARGET does not contain COUNT(...)."
                )
            )

        # --------------------------------------------------------
        # Only require GROUP when deterministic NL analysis found
        # an explicit grouping phrase such as:
        #
        # each country
        # every department
        # per category
        # --------------------------------------------------------

        if intent.grouping_phrase:

            group_value = (
                fields.get(
                    "GROUP",
                    "",
                )
                or ""
            )

            if self._is_none(
                group_value
            ):

                errors.append(
                    (
                        "Semantic coverage failure: "
                        "question explicitly requests COUNT "
                        f"for each/per "
                        f"'{intent.grouping_phrase}', "
                        "but GROUP is NONE."
                    )
                )

        return errors

    # ============================================================
    # DISTINCT coverage
    # ============================================================

    def _validate_distinct(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> List[str]:

        q = (
            question.lower()
        )

        explicit_distinct = bool(
            re.search(
                r"\b"
                r"(?:distinct|different|unique)"
                r"\b",
                q,
                flags=re.IGNORECASE,
            )
        )

        if not explicit_distinct:
            return []

        if self._contains_distinct_requirement(
            fields
        ):
            return []

        return [
            (
                "Semantic coverage failure: "
                "question explicitly requests distinct/"
                "different/unique results, but the logical "
                "plan does not preserve DISTINCT intent."
            )
        ]

    # ============================================================
    # High-confidence filter coverage
    # ============================================================

    @staticmethod
    def _question_has_numeric_filter(
        question: str,
    ) -> bool:
        """
        Detect only explicit numeric filtering language.

        Examples:

            above age 20
            older than 30
            capacity between 5000 and 10000
            before 2014
            after 2015
            less than 10
            greater than 5

        Ranking phrases such as "highest" are intentionally excluded.
        """

        q = question.lower()

        patterns = (
            r"\bbetween\s+\d+(?:\.\d+)?"
            r"\s+and\s+\d+(?:\.\d+)?\b",

            r"\b(?:above|below|over|under)"
            r"\s+(?:[A-Za-z_]+\s+)*"
            r"\d+(?:\.\d+)?\b",

            r"\b(?:older|younger)"
            r"\s+than\s+\d+(?:\.\d+)?\b",

            r"\b(?:greater|less|fewer)"
            r"\s+than\s+\d+(?:\.\d+)?\b",

            r"\b(?:before|after)"
            r"\s+\d+(?:\.\d+)?\b",

            r"\b(?:at\s+least|at\s+most)"
            r"\s+\d+(?:\.\d+)?\b",
        )

        return any(
            re.search(
                pattern,
                q,
                flags=re.IGNORECASE,
            )
            for pattern
            in patterns
        )

    def _validate_numeric_filter(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> List[str]:

        if not self._question_has_numeric_filter(
            question
        ):
            return []

        filters = (
            fields.get(
                "FILTERS",
                "",
            )
            or ""
        )

        having = (
            fields.get(
                "HAVING",
                "",
            )
            or ""
        )

        # A numeric condition may legitimately live in HAVING for
        # aggregate/group questions.
        if (
            not self._is_none(
                filters
            )
            or not self._is_none(
                having
            )
        ):
            return []

        return [
            (
                "Semantic coverage failure: "
                "question contains an explicit numeric "
                "filter, but both FILTERS and HAVING are NONE."
            )
        ]

    # ============================================================
    # Public API
    # ============================================================

    def validate(
        self,
        question: str,
        fields: Dict[str, str],
    ) -> SemanticPlanValidationResult:

        errors = []

        checks = (
            self._validate_aggregate_coverage,
            self._validate_grouped_count,
            self._validate_distinct,
            self._validate_numeric_filter,
        )

        for check in checks:

            for error in check(
                question,
                fields,
            ):

                if error not in errors:
                    errors.append(
                        error
                    )

        return SemanticPlanValidationResult(
            is_valid=(
                len(errors)
                == 0
            ),
            errors=errors,
        )

    @staticmethod
    def feedback_text(
        result: SemanticPlanValidationResult,
    ) -> str:

        if result.is_valid:

            return (
                "The logical plan preserves all "
                "high-confidence semantic requirements."
            )

        return "\n".join(
            f"- {error}"
            for error
            in result.errors
        )