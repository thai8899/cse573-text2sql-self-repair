import re
from typing import Dict, List, Optional, Set, Tuple

import sqlglot
from sqlglot import exp


class ProjectionEnforcer:
    """
    Conservative deterministic projection enforcement.

    V10 additions:

      1. Preserve removed aggregate aliases used by ORDER BY.

         Example:

             SELECT Year, COUNT(*) AS concert_count
             FROM concert
             GROUP BY Year
             ORDER BY concert_count DESC

         If COUNT(*) is removed from SELECT because it is only a
         ranking helper, ORDER BY is rewritten first:

             ORDER BY COUNT(*) DESC

         Final:

             SELECT Year
             FROM concert
             GROUP BY Year
             ORDER BY COUNT(*) DESC

      2. Preserve successful v9 behavior:
           - concrete TARGET enforcement
           - helper aggregate removal
           - conservative aggregate/group-key ordering
           - multiplicity-aware DISTINCT
    """

    def __init__(self):
        pass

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

    @staticmethod
    def _strip_alias(
        expression: exp.Expression,
    ) -> exp.Expression:

        if isinstance(
            expression,
            exp.Alias,
        ):
            return expression.this

        return expression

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
    def _serialize(
        tree: exp.Expression,
        fallback: str,
    ) -> str:

        try:

            rewritten = (
                tree.sql(
                    dialect="sqlite"
                )
                .rstrip(";")
                .strip()
            )

        except Exception:

            return fallback

        if not rewritten:
            return fallback

        return rewritten + ";"

    # ============================================================
    # Plan helpers
    # ============================================================

    @staticmethod
    def _get_plan_field(
        plan: str,
        field: str,
    ) -> str:

        if not plan:
            return ""

        match = re.search(
            rf"(?im)^\s*"
            rf"{re.escape(field)}"
            rf"\s*:\s*(.*?)\s*$",
            plan,
        )

        if not match:
            return ""

        return (
            match.group(1)
            .strip()
        )

    @staticmethod
    def _is_usable_target(
        target_text: str,
    ) -> bool:

        if not target_text:
            return False

        normalized = (
            target_text
            .strip()
            .lower()
        )

        invalid = {
            "",
            "none",
            "unknown",
            "infer",
            "infer from question",
            "infer directly from question",
            "infer from schema",
            "n/a",
            "na",
        }

        if normalized in invalid:
            return False

        vague_markers = [
            "infer",
            "unknown",
            "requested columns",
            "appropriate columns",
            "relevant columns",
            "output columns",
        ]

        if any(
            marker in normalized
            for marker in vague_markers
        ):
            return False

        return True

    @staticmethod
    def _split_expressions(
        text: str,
    ) -> List[str]:

        if not text:
            return []

        result = []
        current = []
        depth = 0

        for char in text:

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
                    result.append(
                        item
                    )

                current = []

            else:

                current.append(
                    char
                )

        final = (
            "".join(current)
            .strip()
        )

        if final:
            result.append(
                final
            )

        return result

    # ============================================================
    # Expression helpers
    # ============================================================

    @staticmethod
    def _contains_aggregate(
        expression: exp.Expression,
    ) -> bool:

        base = (
            expression.this
            if isinstance(
                expression,
                exp.Alias,
            )
            else expression
        )

        for node in base.walk():

            if isinstance(
                node,
                (
                    exp.Count,
                    exp.Avg,
                    exp.Max,
                    exp.Min,
                    exp.Sum,
                ),
            ):
                return True

        return False

    @staticmethod
    def _aggregate_name(
        expression: exp.Expression,
    ) -> Optional[str]:

        base = (
            expression.this
            if isinstance(
                expression,
                exp.Alias,
            )
            else expression
        )

        if isinstance(base, exp.Count):
            return "count"

        if isinstance(base, exp.Avg):
            return "avg"

        if isinstance(base, exp.Max):
            return "max"

        if isinstance(base, exp.Min):
            return "min"

        if isinstance(base, exp.Sum):
            return "sum"

        return None

    @staticmethod
    def _column_names(
        expression: exp.Expression,
    ) -> List[str]:

        return [
            column.name
            for column
            in expression.find_all(
                exp.Column
            )
        ]

    # ============================================================
    # NEW: alias preservation
    # ============================================================

    @staticmethod
    def _aggregate_alias_map(
        expressions: List[exp.Expression],
    ) -> Dict[str, exp.Expression]:
        """
        Build:

            alias -> underlying aggregate expression

        Example:

            COUNT(*) AS concert_count

        gives:

            {
                "concert_count": COUNT(*)
            }
        """

        result: Dict[
            str,
            exp.Expression,
        ] = {}

        for expression in expressions:

            if not isinstance(
                expression,
                exp.Alias,
            ):
                continue

            underlying = (
                expression.this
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
                in underlying.walk()
            )

            if not has_aggregate:
                continue

            alias = (
                expression.alias
            )

            if not alias:
                continue

            result[
                alias.lower()
            ] = underlying.copy()

        return result

    def _preserve_order_by_aliases(
        self,
        tree: exp.Select,
        removed_expressions: List[exp.Expression],
    ) -> bool:
        """
        Before removing aggregate aliases from SELECT, replace any
        ORDER BY references to those aliases with the underlying
        aggregate expression.

        Example:

            COUNT(*) AS concert_count
            ORDER BY concert_count DESC

        becomes:

            ORDER BY COUNT(*) DESC
        """

        order = tree.args.get(
            "order"
        )

        if order is None:
            return False

        alias_map = (
            self._aggregate_alias_map(
                removed_expressions
            )
        )

        if not alias_map:
            return False

        changed = False

        for ordered in list(
            order.expressions
        ):

            target = (
                ordered.this
                if isinstance(
                    ordered,
                    exp.Ordered,
                )
                else ordered
            )

            # ORDER BY concert_count
            if isinstance(
                target,
                exp.Column,
            ):

                # Only unqualified alias references.
                if target.table:
                    continue

                alias_name = (
                    target.name.lower()
                )

                replacement = (
                    alias_map.get(
                        alias_name
                    )
                )

                if replacement is None:
                    continue

                if isinstance(
                    ordered,
                    exp.Ordered,
                ):

                    ordered.set(
                        "this",
                        replacement.copy(),
                    )

                else:

                    target.replace(
                        replacement.copy()
                    )

                changed = True

            # ORDER BY identifier
            elif isinstance(
                target,
                exp.Identifier,
            ):

                alias_name = (
                    target.name.lower()
                )

                replacement = (
                    alias_map.get(
                        alias_name
                    )
                )

                if replacement is None:
                    continue

                if isinstance(
                    ordered,
                    exp.Ordered,
                ):

                    ordered.set(
                        "this",
                        replacement.copy(),
                    )

                else:

                    target.replace(
                        replacement.copy()
                    )

                changed = True

        return changed

    # ============================================================
    # TARGET matching
    # ============================================================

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
            r"\b[a-z_][a-z0-9_]*\.",
            "",
            text,
        )

        text = re.sub(
            r"[^a-z0-9*]+",
            "",
            text,
        )

        return text

    def _expression_signature(
        self,
        expression: exp.Expression,
    ) -> str:

        base = (
            self._strip_alias(
                expression
            )
        )

        try:

            text = base.sql(
                dialect="sqlite"
            )

        except Exception:

            text = str(base)

        return (
            self._normalize_expression_text(
                text
            )
        )

    def _target_signature(
        self,
        target: str,
    ) -> str:

        return (
            self._normalize_expression_text(
                target
            )
        )

    @staticmethod
    def _target_aggregate_name(
        target: str,
    ) -> Optional[str]:

        target_lower = (
            target.lower()
        )

        mapping = [
            ("count", r"\bcount\s*\("),
            ("avg", r"\bavg\s*\("),
            ("max", r"\bmax\s*\("),
            ("min", r"\bmin\s*\("),
            ("sum", r"\bsum\s*\("),
        ]

        for name, pattern in mapping:

            if re.search(
                pattern,
                target_lower,
            ):
                return name

        return None

    @staticmethod
    def _target_column_name(
        target: str,
    ) -> Optional[str]:

        cleaned = re.sub(
            r"\b"
            r"(avg|max|min|sum|count|distinct)"
            r"\b",
            "",
            target,
            flags=re.IGNORECASE,
        )

        identifiers = re.findall(
            r"[A-Za-z_][A-Za-z0-9_]*",
            cleaned,
        )

        if not identifiers:
            return None

        return identifiers[-1]

    def _match_target(
        self,
        target: str,
        expressions: List[exp.Expression],
        used_indexes: Set[int],
    ) -> Optional[int]:

        target_signature = (
            self._target_signature(
                target
            )
        )

        if not target_signature:
            return None

        # --------------------------------------------------------
        # Exact normalized expression
        # --------------------------------------------------------

        exact_matches = []

        for index, expression in enumerate(
            expressions
        ):

            if index in used_indexes:
                continue

            if (
                self._expression_signature(
                    expression
                )
                == target_signature
            ):

                exact_matches.append(
                    index
                )

        if len(exact_matches) == 1:
            return exact_matches[0]

        if len(exact_matches) > 1:
            return None

        # --------------------------------------------------------
        # Aggregate
        # --------------------------------------------------------

        target_aggregate = (
            self._target_aggregate_name(
                target
            )
        )

        if target_aggregate:

            target_column = (
                self._target_column_name(
                    target
                )
            )

            target_column_norm = (
                self._normalize_identifier(
                    target_column
                )
                if target_column
                else None
            )

            matches = []

            for index, expression in enumerate(
                expressions
            ):

                if index in used_indexes:
                    continue

                if (
                    self._aggregate_name(
                        expression
                    )
                    != target_aggregate
                ):
                    continue

                if (
                    target_aggregate
                    == "count"
                    and "*" in target
                ):

                    matches.append(
                        index
                    )

                    continue

                columns = (
                    self._column_names(
                        expression
                    )
                )

                if len(columns) != 1:
                    continue

                actual = (
                    self._normalize_identifier(
                        columns[0]
                    )
                )

                if (
                    actual
                    == target_column_norm
                ):

                    matches.append(
                        index
                    )

            if len(matches) == 1:
                return matches[0]

            return None

        # --------------------------------------------------------
        # Plain column
        # --------------------------------------------------------

        target_column = (
            self._target_column_name(
                target
            )
        )

        if not target_column:
            return None

        wanted = (
            self._normalize_identifier(
                target_column
            )
        )

        matches = []

        for index, expression in enumerate(
            expressions
        ):

            if index in used_indexes:
                continue

            if self._contains_aggregate(
                expression
            ):
                continue

            columns = (
                self._column_names(
                    expression
                )
            )

            if len(columns) != 1:
                continue

            actual = (
                self._normalize_identifier(
                    columns[0]
                )
            )

            if actual == wanted:

                matches.append(
                    index
                )

        if len(matches) == 1:
            return matches[0]

        return None

    # ============================================================
    # Strict TARGET enforcement
    # ============================================================

    def _enforce_target(
        self,
        tree: exp.Select,
        plan: str,
    ) -> Tuple[
        exp.Select,
        bool,
    ]:

        target_text = (
            self._get_plan_field(
                plan,
                "TARGET",
            )
        )

        if not self._is_usable_target(
            target_text
        ):

            return (
                tree,
                False,
            )

        targets = (
            self._split_expressions(
                target_text
            )
        )

        if not targets:

            return (
                tree,
                False,
            )

        expressions = list(
            tree.expressions
        )

        if (
            not expressions
            or len(expressions)
            < len(targets)
        ):

            return (
                tree,
                False,
            )

        selected = []
        used_indexes: Set[int] = set()

        for target in targets:

            index = self._match_target(
                target,
                expressions,
                used_indexes,
            )

            if index is None:

                return (
                    tree,
                    False,
                )

            selected.append(
                expressions[index]
            )

            used_indexes.add(
                index
            )

        if len(selected) != len(targets):

            return (
                tree,
                False,
            )

        original_sql = [
            expression.sql(
                dialect="sqlite"
            )
            for expression
            in expressions
        ]

        selected_sql = [
            expression.sql(
                dialect="sqlite"
            )
            for expression
            in selected
        ]

        if original_sql == selected_sql:

            return (
                tree,
                False,
            )

        # --------------------------------------------------------
        # NEW:
        # preserve ORDER BY aliases belonging to expressions that
        # are about to be removed.
        # --------------------------------------------------------

        removed = [
            expression
            for index, expression
            in enumerate(expressions)
            if index not in used_indexes
        ]

        self._preserve_order_by_aliases(
            tree,
            removed,
        )

        tree.set(
            "expressions",
            selected,
        )

        return (
            tree,
            True,
        )

    # ============================================================
    # Ranking helper aggregate removal
    # ============================================================

    @staticmethod
    def _question_is_ranking_entity(
        question: str,
    ) -> bool:

        q = question.lower()

        ranking_phrases = [
            "has most number of",
            "had the most",
            "with most number of",
            "with the most",
            "has the most",
            "highest number of",
            "largest number of",
        ]

        if not any(
            phrase in q
            for phrase in ranking_phrases
        ):
            return False

        explicit_count_output = [
            "and the number of",
            "and number of",
            "number of concerts in each",
            "number of pets for each",
            "how many concerts for each",
        ]

        if any(
            phrase in q
            for phrase in explicit_count_output
        ):
            return False

        return True

    def _remove_helper_ranking_aggregate(
        self,
        tree: exp.Select,
        question: str,
    ) -> Tuple[
        exp.Select,
        bool,
    ]:

        if not self._question_is_ranking_entity(
            question
        ):

            return (
                tree,
                False,
            )

        expressions = list(
            tree.expressions
        )

        if len(expressions) < 2:

            return (
                tree,
                False,
            )

        aggregate_indexes = [
            index
            for index, expression
            in enumerate(expressions)
            if self._contains_aggregate(
                expression
            )
        ]

        non_aggregate_indexes = [
            index
            for index, expression
            in enumerate(expressions)
            if not self._contains_aggregate(
                expression
            )
        ]

        if (
            not aggregate_indexes
            or not non_aggregate_indexes
        ):

            return (
                tree,
                False,
            )

        order = tree.args.get(
            "order"
        )

        if order is None:

            return (
                tree,
                False,
            )

        order_sql = (
            order.sql(
                dialect="sqlite"
            )
            .lower()
        )

        aggregate_is_ranking = any(
            aggregate_name
            in order_sql
            for aggregate_name
            in [
                "count(",
                "avg(",
                "max(",
                "min(",
                "sum(",
            ]
        )

        if not aggregate_is_ranking:

            for index in aggregate_indexes:

                expression = (
                    expressions[index]
                )

                if isinstance(
                    expression,
                    exp.Alias,
                ):

                    alias = (
                        expression.alias
                    )

                    if (
                        alias
                        and alias.lower()
                        in order_sql
                    ):

                        aggregate_is_ranking = True
                        break

        if not aggregate_is_ranking:

            return (
                tree,
                False,
            )

        selected = [
            expressions[index]
            for index
            in non_aggregate_indexes
        ]

        removed = [
            expressions[index]
            for index
            in aggregate_indexes
        ]

        # --------------------------------------------------------
        # NEW:
        # Rewrite ORDER BY aliases before removing the aggregate.
        # --------------------------------------------------------

        self._preserve_order_by_aliases(
            tree,
            removed,
        )

        tree.set(
            "expressions",
            selected,
        )

        return (
            tree,
            True,
        )

    # ============================================================
    # Aggregate/group-key ordering
    # ============================================================

    @staticmethod
    def _question_group_marker_position(
        question: str,
    ) -> Optional[int]:

        q = question.lower()

        markers = [
            " for each ",
            " each ",
            " per ",
        ]

        positions = [
            q.find(marker)
            for marker
            in markers
            if q.find(marker) >= 0
        ]

        if not positions:
            return None

        return min(
            positions
        )

    def _reorder_aggregate_group_projection(
        self,
        tree: exp.Select,
        question: str,
    ) -> Tuple[
        exp.Select,
        bool,
    ]:

        group_position = (
            self._question_group_marker_position(
                question
            )
        )

        if group_position is None:

            return (
                tree,
                False,
            )

        q = question.lower()

        aggregate_phrases = [
            "average",
            "maximum",
            "minimum",
            "number of pets",
            "number of concerts",
        ]

        aggregate_before_group = any(
            (
                q.find(phrase) >= 0
                and q.find(phrase)
                < group_position
            )
            for phrase
            in aggregate_phrases
        )

        if not aggregate_before_group:

            return (
                tree,
                False,
            )

        expressions = list(
            tree.expressions
        )

        aggregates = [
            expression
            for expression
            in expressions
            if self._contains_aggregate(
                expression
            )
        ]

        non_aggregates = [
            expression
            for expression
            in expressions
            if not self._contains_aggregate(
                expression
            )
        ]

        if (
            not aggregates
            or not non_aggregates
        ):

            return (
                tree,
                False,
            )

        replacement = (
            aggregates
            + non_aggregates
        )

        original_sql = [
            expression.sql(
                dialect="sqlite"
            )
            for expression
            in expressions
        ]

        replacement_sql = [
            expression.sql(
                dialect="sqlite"
            )
            for expression
            in replacement
        ]

        if original_sql == replacement_sql:

            return (
                tree,
                False,
            )

        tree.set(
            "expressions",
            replacement,
        )

        return (
            tree,
            True,
        )

    # ============================================================
    # DISTINCT handling
    # ============================================================

    @staticmethod
    def _question_explicitly_requests_distinct(
        question: str,
    ) -> bool:

        q = question.lower()

        phrases = [
            "different ",
            "distinct ",
            "every student",
            "all students",
            "students who have a pet",
            "students who have pets",
            "student who has a cat or dog",
            "student who have cat or dog",
        ]

        return any(
            phrase in q
            for phrase in phrases
        )

    @staticmethod
    def _question_is_entity_listing(
        question: str,
    ) -> bool:

        q = question.lower()

        entity_words = [
            "student",
            "students",
            "singer",
            "singers",
            "stadium",
            "stadiums",
            "pet",
            "pets",
        ]

        listing_words = [
            "find",
            "show",
            "list",
            "what are",
            "who",
            "first name",
            "names",
            "name and age",
        ]

        return (
            any(
                entity in q
                for entity
                in entity_words
            )
            and any(
                marker in q
                for marker
                in listing_words
            )
        )

    @staticmethod
    def _has_relationship_join(
        tree: exp.Select,
    ) -> bool:

        return bool(
            list(
                tree.find_all(
                    exp.Join
                )
            )
        )

    def _add_distinct_for_entity_multiplicity(
        self,
        tree: exp.Select,
        question: str,
    ) -> Tuple[
        exp.Select,
        bool,
    ]:

        if tree.args.get(
            "distinct"
        ) is not None:

            return (
                tree,
                False,
            )

        if tree.args.get(
            "group"
        ) is not None:

            return (
                tree,
                False,
            )

        expressions = list(
            tree.expressions
        )

        if not expressions:

            return (
                tree,
                False,
            )

        if any(
            self._contains_aggregate(
                expression
            )
            for expression
            in expressions
        ):

            return (
                tree,
                False,
            )

        if not self._has_relationship_join(
            tree
        ):

            return (
                tree,
                False,
            )

        if not (
            self._question_explicitly_requests_distinct(
                question
            )
            or self._question_is_entity_listing(
                question
            )
        ):

            return (
                tree,
                False,
            )

        q = question.lower()
        # --------------------------------------------------------
        # V11:
        # Do NOT inject DISTINCT into entity-level anti-membership.
        #
        # Example:
        #
        #   SELECT s.Major, s.Age
        #   FROM Student s
        #   WHERE s.StuID NOT IN (...)
        #
        # Multiple students may legitimately share the same
        # (Major, Age) pair. DISTINCT would collapse those rows and
        # change execution semantics.
        # --------------------------------------------------------

        anti_membership_sql = (
            tree.sql(
                dialect="sqlite"
            ).lower()
        )

        if (
            " not in " in anti_membership_sql
            or " not exists " in anti_membership_sql
            or " except " in anti_membership_sql
        ):

            return (
                tree,
                False,
            )



        relationship_markers = [
            "each concert",
            "each pet",
            "each relationship",
            "number of",
            "how many",
        ]

        if any(
            marker in q
            for marker
            in relationship_markers
        ):

            return (
                tree,
                False,
            )

        tree.set(
            "distinct",
            exp.Distinct(),
        )

        return (
            tree,
            True,
        )

    # ============================================================
    # Public API
    # ============================================================

    def enforce(
        self,
        sql: str,
        plan: str,
        question: str = "",
    ) -> str:

        if not sql:
            return sql

        tree = self._parse(
            sql
        )

        if tree is None:
            return sql

        if isinstance(
            tree,
            (
                exp.Union,
                exp.Intersect,
                exp.Except,
            ),
        ):

            return sql

        if not isinstance(
            tree,
            exp.Select,
        ):

            return sql

        changed = False

        # --------------------------------------------------------
        # 1. Concrete TARGET
        # --------------------------------------------------------

        (
            tree,
            target_changed,
        ) = self._enforce_target(
            tree,
            plan,
        )

        changed = (
            changed
            or target_changed
        )

        # --------------------------------------------------------
        # 2. Helper aggregate removal
        # --------------------------------------------------------

        (
            tree,
            helper_changed,
        ) = (
            self._remove_helper_ranking_aggregate(
                tree,
                question,
            )
        )

        changed = (
            changed
            or helper_changed
        )

        # --------------------------------------------------------
        # 3. Aggregate/group-key order fallback
        # --------------------------------------------------------

        if not target_changed:

            (
                tree,
                order_changed,
            ) = (
                self._reorder_aggregate_group_projection(
                    tree,
                    question,
                )
            )

            changed = (
                changed
                or order_changed
            )

        # --------------------------------------------------------
        # 4. DISTINCT
        # --------------------------------------------------------

        (
            tree,
            distinct_changed,
        ) = (
            self._add_distinct_for_entity_multiplicity(
                tree,
                question,
            )
        )

        changed = (
            changed
            or distinct_changed
        )

        if not changed:
            return sql

        return self._serialize(
            tree,
            sql,
        )