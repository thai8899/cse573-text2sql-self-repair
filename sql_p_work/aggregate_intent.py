import re
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class AggregateIntent:
    """
    Natural-language aggregate requirements.

    This structure deliberately contains NL-level concepts rather
    than database-specific columns.

    Schema grounding remains the planner/schema-linker's job.
    """

    requested_functions: List[str] = field(
        default_factory=list
    )

    argument_phrase: Optional[str] = None

    count_entity_phrase: Optional[str] = None

    grouping_phrase: Optional[str] = None

    ranking_function: Optional[str] = None

    ranking_direction: Optional[str] = None

    aggregate_requested_as_output: bool = False

    has_aggregate_intent: bool = False


class AggregateIntentAnalyzer:
    """
    Deterministically detect high-confidence aggregate intent from
    the natural-language question.

    Goals:

      - preserve explicitly requested AVG / MIN / MAX / SUM / COUNT
      - distinguish requested aggregates from ranking helpers
      - detect "each/per/by" grouping language
      - remain schema-independent

    This module does NOT generate SQL and does NOT choose schema
    columns.
    """

    # ============================================================
    # Aggregate vocabulary
    # ============================================================

    FUNCTION_PATTERNS = {
        "AVG": (
            r"\baverage\b",
            r"\bavg\b",
            r"\bmean\b",
        ),

        "MIN": (
            r"\bminimum\b",
            r"\bmin\b",
        ),

        "MAX": (
            r"\bmaximum\b",
            r"\bmax\b",
        ),

        "SUM": (
            r"\bsum\b",
            r"\btotal\s+(?:amount|value|cost|price|weight|"
            r"capacity|revenue|salary|score)\b",
        ),
    }

    COUNT_PATTERNS = (
        r"\bhow many\b",
        r"\bnumber of\b",
        r"\bcount of\b",
        r"\bcount the\b",
    )

    RANKING_PATTERNS = (
        (
            "MAX",
            "DESC",
            (
                r"\bmost\b",
                r"\bhighest number of\b",
                r"\blargest number of\b",
            ),
        ),
        (
            "MIN",
            "ASC",
            (
                r"\bleast\b",
                r"\bfewest\b",
                r"\blowest number of\b",
                r"\bsmallest number of\b",
            ),
        ),
    )

    # ============================================================
    # Helpers
    # ============================================================

    @staticmethod
    def _clean_question(
        question: str,
    ) -> str:

        return (
            " ".join(
                question
                .strip()
                .split()
            )
        )

    @staticmethod
    def _deduplicate(
        values: List[str],
    ) -> List[str]:

        result = []

        for value in values:

            if value not in result:
                result.append(value)

        return result

    # ============================================================
    # Explicit aggregate functions
    # ============================================================

    def _requested_functions(
        self,
        question: str,
    ) -> List[str]:

        q = question.lower()

        matches = []

        # Preserve the order in which aggregate concepts appear
        # in the question.
        occurrences = []

        for (
            function_name,
            patterns,
        ) in self.FUNCTION_PATTERNS.items():

            for pattern in patterns:

                match = re.search(
                    pattern,
                    q,
                    flags=re.IGNORECASE,
                )

                if match:

                    occurrences.append(
                        (
                            match.start(),
                            function_name,
                        )
                    )

                    break

        # COUNT is handled separately because "how many" has
        # grouping semantics that AVG/MIN/MAX do not necessarily
        # have.
        for pattern in self.COUNT_PATTERNS:

            match = re.search(
                pattern,
                q,
                flags=re.IGNORECASE,
            )

            if match:

                occurrences.append(
                    (
                        match.start(),
                        "COUNT",
                    )
                )

                break

        occurrences.sort(
            key=lambda item: item[0]
        )

        for (
            _position,
            function_name,
        ) in occurrences:

            matches.append(
                function_name
            )

        return self._deduplicate(
            matches
        )

    # ============================================================
    # Aggregate argument phrase
    # ============================================================

    @staticmethod
    def _extract_argument_phrase(
        question: str,
        functions: List[str],
    ) -> Optional[str]:
        """
        Extract a lightweight noun phrase associated with
        AVG/MIN/MAX/SUM.

        Examples:

            "average, minimum, and maximum age"
                -> "age"

            "average and maximum capacities"
                -> "capacities"

            "maximum charge amount"
                -> "charge amount"

        This phrase is advisory only. The planner must still map it
        to an actual schema column.
        """

        if not functions:

            return None

        if functions == ["COUNT"]:
            return None

        q = (
            question
            .strip()
            .rstrip("?")
        )

        # --------------------------------------------------------
        # Multiple aggregate words followed by one shared noun.
        #
        # average, minimum, and maximum age
        # average and maximum capacities
        # --------------------------------------------------------

        aggregate_words = (
            r"(?:average|avg|mean|minimum|min|maximum|max|sum)"
        )

        multi_pattern = re.compile(
            rf"(?:{aggregate_words}"
            rf"(?:\s*,\s*|\s+and\s+|\s+))+"
            rf"{aggregate_words}"
            rf"\s+"
            rf"(?P<argument>"
            rf"[A-Za-z_][A-Za-z0-9_\s]*?"
            rf")"
            rf"(?:\s+of\b|\s+for\b|\s+from\b|\?|$)",
            flags=re.IGNORECASE,
        )

        match = multi_pattern.search(
            q
        )

        if match:

            argument = (
                match.group(
                    "argument"
                )
                .strip()
            )

            if argument:
                return argument

        # --------------------------------------------------------
        # Single aggregate.
        # --------------------------------------------------------

        single_pattern = re.compile(
            rf"\b"
            rf"(?:average|avg|mean|minimum|min|maximum|max|sum)"
            rf"\s+"
            rf"(?P<argument>"
            rf"[A-Za-z_][A-Za-z0-9_\s]*?"
            rf")"
            rf"(?:\s+of\b|\s+for\b|\s+from\b|\?|$)",
            flags=re.IGNORECASE,
        )

        match = single_pattern.search(
            q
        )

        if match:

            argument = (
                match.group(
                    "argument"
                )
                .strip()
            )

            if argument:
                return argument

        return None

    # ============================================================
    # COUNT entity phrase
    # ============================================================

    @staticmethod
    def _extract_count_entity(
        question: str,
    ) -> Optional[str]:

        q = (
            question
            .strip()
            .rstrip("?")
        )

        patterns = (
            # How many singers are ...
            r"\bhow many\s+"
            r"(?P<entity>[A-Za-z_][A-Za-z0-9_\s]*?)"
            r"\s+(?:are|is|were|was|have|has|do|does)\b",

            # number of singers
            r"\bnumber of\s+"
            r"(?P<entity>[A-Za-z_][A-Za-z0-9_\s]*?)"
            r"(?:\s+in\b|\s+from\b|\s+for\b|\?|$)",

            # count of singers
            r"\bcount of\s+"
            r"(?P<entity>[A-Za-z_][A-Za-z0-9_\s]*?)"
            r"(?:\s+in\b|\s+from\b|\s+for\b|\?|$)",
        )

        for pattern in patterns:

            match = re.search(
                pattern,
                q,
                flags=re.IGNORECASE,
            )

            if not match:
                continue

            entity = (
                match.group(
                    "entity"
                )
                .strip()
            )

            if entity:
                return entity

        return None

    # ============================================================
    # Grouping phrase
    # ============================================================

    @staticmethod
    def _extract_grouping_phrase(
        question: str,
    ) -> Optional[str]:
        """
        Detect high-confidence grouping language.

        Examples:

            "from each country"
                -> country

            "for every department"
                -> department

            "per category"
                -> category

        We deliberately avoid generic "by X" because phrases like
        "ordered by age" are not grouping.
        """

        q = (
            question
            .strip()
            .rstrip("?")
        )

        patterns = (
            r"\beach\s+"
            r"(?P<group>[A-Za-z_][A-Za-z0-9_]*)",

            r"\bevery\s+"
            r"(?P<group>[A-Za-z_][A-Za-z0-9_]*)",

            r"\bper\s+"
            r"(?P<group>[A-Za-z_][A-Za-z0-9_]*)",
        )

        for pattern in patterns:

            match = re.search(
                pattern,
                q,
                flags=re.IGNORECASE,
            )

            if match:

                return (
                    match.group(
                        "group"
                    )
                    .strip()
                )

        return None

    # ============================================================
    # Ranking aggregate
    # ============================================================

    def _ranking_intent(
        self,
        question: str,
    ):
        """
        Detect cases where an aggregate is probably a ranking helper
        rather than requested output.

        Example:

            "Which country has the most singers?"

        COUNT is implied for ranking, but COUNT is not necessarily
        requested in TARGET.
        """

        q = question.lower()

        for (
            function_name,
            direction,
            patterns,
        ) in self.RANKING_PATTERNS:

            for pattern in patterns:

                if re.search(
                    pattern,
                    q,
                    flags=re.IGNORECASE,
                ):

                    return (
                        function_name,
                        direction,
                    )

        return (
            None,
            None,
        )

    # ============================================================
    # False-output aggregate suppression
    # ============================================================

    def _suppress_false_output_aggregates(
        self,
        question: str,
        functions: List[str],
    ) -> List[str]:
        """
        Remove aggregate words that clearly describe a ranking/schema
        attribute rather than a requested aggregate output.

        Example:
            "name and capacity for the stadium with the highest average
            attendance"

        The word "average" describes the ranking attribute
        "average attendance". The requested outputs are name and
        capacity, so AVG must not be forced into TARGET.

        This method is intentionally conservative.
        """
        if not functions:
            return functions

        q = self._clean_question(question).lower()
        result = list(functions)

        ranking_average_pattern = re.search(
            r"\b(?:highest|lowest|largest|smallest|greatest|most|least)"
            r"\s+average\s+[A-Za-z_][A-Za-z0-9_\s]*",
            q,
            flags=re.IGNORECASE,
        )

        if ranking_average_pattern and "AVG" in result:
            result = [fn for fn in result if fn != "AVG"]

        return result

    # ============================================================
    # Public API
    # ============================================================

    def analyze(
        self,
        question: str,
    ) -> AggregateIntent:

        cleaned = (
            self._clean_question(
                question
            )
        )

        functions = (
            self._requested_functions(
                cleaned
            )
        )

        functions = (
            self._suppress_false_output_aggregates(
                cleaned,
                functions,
            )
        )

        argument_phrase = (
            self._extract_argument_phrase(
                cleaned,
                functions,
            )
        )

        count_entity = None

        if "COUNT" in functions:

            count_entity = (
                self._extract_count_entity(
                    cleaned
                )
            )

        grouping_phrase = (
            self._extract_grouping_phrase(
                cleaned
            )
        )

        (
            ranking_function,
            ranking_direction,
        ) = (
            self._ranking_intent(
                cleaned
            )
        )

        # Explicit aggregate words / "how many" / "number of"
        # indicate that the aggregate belongs in the requested
        # output.
        aggregate_requested_as_output = (
            len(functions) > 0
        )

        return AggregateIntent(
            requested_functions=functions,
            argument_phrase=argument_phrase,
            count_entity_phrase=count_entity,
            grouping_phrase=grouping_phrase,
            ranking_function=ranking_function,
            ranking_direction=ranking_direction,
            aggregate_requested_as_output=(
                aggregate_requested_as_output
            ),
            has_aggregate_intent=(
                bool(functions)
                or ranking_function is not None
            ),
        )

    # ============================================================
    # Planner context
    # ============================================================

    def planner_context(
        self,
        question: str,
    ) -> str:
        """
        Convert detected intent into constraints for the planner.

        These are NL-level constraints, not SQL.
        """

        intent = (
            self.analyze(
                question
            )
        )

        if not intent.has_aggregate_intent:

            return (
                "AGGREGATE INTENT\n"
                "NONE"
            )

        lines = [
            "AGGREGATE INTENT",
        ]

        if intent.requested_functions:

            lines.append(
                (
                    "EXPLICITLY_REQUESTED_FUNCTIONS: "
                    + ", ".join(
                        intent.requested_functions
                    )
                )
            )

        else:

            lines.append(
                "EXPLICITLY_REQUESTED_FUNCTIONS: NONE"
            )

        if intent.argument_phrase:

            lines.append(
                (
                    "AGGREGATE_ARGUMENT_PHRASE: "
                    + intent.argument_phrase
                )
            )

        else:

            lines.append(
                "AGGREGATE_ARGUMENT_PHRASE: NONE"
            )

        if intent.count_entity_phrase:

            lines.append(
                (
                    "COUNT_ENTITY_PHRASE: "
                    + intent.count_entity_phrase
                )
            )

        else:

            lines.append(
                "COUNT_ENTITY_PHRASE: NONE"
            )

        if intent.grouping_phrase:

            lines.append(
                (
                    "GROUPING_PHRASE: "
                    + intent.grouping_phrase
                )
            )

        else:

            lines.append(
                "GROUPING_PHRASE: NONE"
            )

        if intent.ranking_function:

            lines.append(
                (
                    "RANKING_AGGREGATE: "
                    + intent.ranking_function
                )
            )

            lines.append(
                (
                    "RANKING_DIRECTION: "
                    + str(
                        intent.ranking_direction
                    )
                )
            )

        else:

            lines.append(
                "RANKING_AGGREGATE: NONE"
            )

            lines.append(
                "RANKING_DIRECTION: NONE"
            )

        if (
            intent.aggregate_requested_as_output
        ):

            lines.append(
                (
                    "OUTPUT_REQUIREMENT: preserve every "
                    "explicitly requested aggregate in TARGET"
                )
            )

        return "\n".join(
            lines
        )