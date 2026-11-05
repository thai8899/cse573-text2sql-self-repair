import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple


class DeterministicSchemaRepair:
    """
    Deterministic schema repair layer.

    Responsibilities:

      1. Normalize identifiers:
            pet_id -> PetID
            stu_id -> StuID

      2. Conservative same-table semantic normalization:
            p.age -> p.pet_age
            p.type -> p.pet_type

      3. Repair missing tables using:
            - table-name similarity
            - question evidence
            - referenced-column compatibility

      4. Repair missing columns that actually belong to another table.

         Important V11 improvement:

         If a column has multiple possible owners, do NOT immediately
         give up.

         Instead:
             - find the FK path from the current table to each owner
             - choose the uniquely closest reachable owner
             - refuse to guess if two owners are equally close

         Example:

             cars_data.Id
                  |
                  v
             car_names.MakeId
                  |
                  v
             model_list

         Missing:
             c.Model

         Model exists in:
             car_names
             model_list

         But:
             cars_data -> car_names     distance 1
             cars_data -> model_list    distance 2

         Therefore:
             car_names.Model

         is the deterministic repair.

      5. Fall back to conservative inferred relationships only when
         no declared FK relationship can be used.
    """

    def __init__(
        self,
        schema_linker,
    ):
        self.schema_linker = schema_linker

    # ============================================================
    # Basic normalization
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
    def _simple_stem(
        value: str,
    ) -> str:

        if not value:
            return ""

        value = value.lower().strip()

        if (
            value.endswith("ies")
            and len(value) > 4
        ):
            return value[:-3] + "y"

        if (
            value.endswith("es")
            and len(value) > 4
        ):
            return value[:-2]

        if (
            value.endswith("s")
            and len(value) > 3
        ):
            return value[:-1]

        return value

    @staticmethod
    def _tokenize_question(
        question: str,
    ) -> List[str]:

        if not question:
            return []

        return re.findall(
            r"[A-Za-z0-9_]+",
            question.lower(),
        )

    # ============================================================
    # Schema helpers
    # ============================================================

    def _schema(
        self,
        db_path: str,
    ) -> Dict[str, Any]:

        return self.schema_linker.get_schema(
            db_path
        )

    def _find_table(
        self,
        schema: Dict[str, Any],
        table_name: str,
    ) -> Optional[str]:

        if not table_name:
            return None

        wanted = table_name.lower()

        for table in schema:

            if table.lower() == wanted:
                return table

        return None

    def _columns(
        self,
        schema: Dict[str, Any],
        table: str,
    ) -> List[str]:

        actual = self._find_table(
            schema,
            table,
        )

        if actual is None:
            return []

        return [
            column["name"]
            for column
            in schema[actual].get(
                "columns",
                [],
            )
        ]

    def _column_metadata(
        self,
        schema: Dict[str, Any],
        table: str,
    ) -> List[Dict[str, Any]]:

        actual = self._find_table(
            schema,
            table,
        )

        if actual is None:
            return []

        return list(
            schema[actual].get(
                "columns",
                [],
            )
        )

    # ============================================================
    # Column resolution
    # ============================================================

    def _exact_column(
        self,
        schema: Dict[str, Any],
        table: str,
        proposed: str,
    ) -> Optional[str]:

        columns = self._columns(
            schema,
            table,
        )

        # Exact case-insensitive match.
        for column in columns:

            if (
                column.lower()
                == proposed.lower()
            ):
                return column

        # Formatting-normalized match.
        #
        # pet_id -> PetID
        # stu_id -> StuID
        wanted = self._normalize_identifier(
            proposed
        )

        matches = [
            column
            for column
            in columns
            if (
                self._normalize_identifier(
                    column
                )
                == wanted
            )
        ]

        if len(matches) == 1:
            return matches[0]

        return None

    def _semantic_column_match(
        self,
        schema: Dict[str, Any],
        table: str,
        proposed: str,
    ) -> Optional[str]:

        columns = self._columns(
            schema,
            table,
        )

        proposed_norm = (
            self._normalize_identifier(
                proposed
            )
        )

        # --------------------------------------------------------
        # age -> *_age
        # --------------------------------------------------------

        if proposed_norm == "age":

            matches = [
                column
                for column
                in columns
                if (
                    self._normalize_identifier(
                        column
                    ).endswith(
                        "age"
                    )
                )
            ]

            if len(matches) == 1:
                return matches[0]

        # --------------------------------------------------------
        # type -> *_type
        # --------------------------------------------------------

        if proposed_norm == "type":

            matches = [
                column
                for column
                in columns
                if (
                    self._normalize_identifier(
                        column
                    ).endswith(
                        "type"
                    )
                )
            ]

            if len(matches) == 1:
                return matches[0]

        return None

    def _column_owners(
        self,
        schema: Dict[str, Any],
        proposed: str,
    ) -> List[
        Tuple[str, str]
    ]:

        return (
            self.schema_linker
            .find_column_owners(
                schema,
                proposed,
            )
        )

    # ============================================================
    # V11: choose closest column owner
    # ============================================================

    def _best_column_owner(
        self,
        schema: Dict[str, Any],
        source_table: str,
        proposed: str,
    ) -> Optional[
        Tuple[
            str,
            str,
            List[Dict[str, Any]],
        ]
    ]:
        """
        Find the safest owner of a missing column.

        Instead of requiring the missing column to exist in exactly
        one table in the whole database, rank owners by FK-graph
        distance from the current source table.

        Safety rule:

            The shortest reachable owner must be unique.

        Example:

            source:
                cars_data

            missing:
                Model

            owners:
                car_names.Model
                model_list.Model

            paths:
                cars_data -> car_names
                    length = 1

                cars_data -> car_names -> model_list
                    length = 2

            result:
                car_names.Model
        """

        owners = self._column_owners(
            schema,
            proposed,
        )

        owners = [
            owner
            for owner
            in owners
            if (
                owner[0].lower()
                != source_table.lower()
            )
        ]

        if not owners:
            return None

        reachable = []

        for (
            owner_table,
            owner_column,
        ) in owners:

            path = (
                self.schema_linker
                .find_join_path(
                    schema,
                    source_table,
                    owner_table,
                )
            )

            if not path:
                continue

            reachable.append(
                (
                    len(path),
                    owner_table,
                    owner_column,
                    path,
                )
            )

        if not reachable:
            return None

        reachable.sort(
            key=lambda item: item[0]
        )

        best_distance = (
            reachable[0][0]
        )

        best_candidates = [
            item
            for item
            in reachable
            if (
                item[0]
                == best_distance
            )
        ]

        # Two owners at the same graph distance:
        # refuse to guess.
        if len(best_candidates) != 1:
            return None

        (
            _,
            best_table,
            best_column,
            best_path,
        ) = best_candidates[0]

        return (
            best_table,
            best_column,
            best_path,
        )

    # ============================================================
    # Alias extraction
    # ============================================================

    def _extract_alias_map(
        self,
        sql: str,
        schema: Dict[str, Any],
    ) -> Dict[str, str]:

        result: Dict[
            str,
            str,
        ] = {}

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
            "cross",
            "full",
            "on",
            "group",
            "order",
            "having",
            "limit",
            "union",
            "intersect",
            "except",
        }

        for match in pattern.finditer(
            sql
        ):

            raw_table = (
                match.group(1)
            )

            alias = (
                match.group(2)
            )

            actual = self._find_table(
                schema,
                raw_table,
            )

            if actual is None:
                continue

            result[
                raw_table.lower()
            ] = actual

            result[
                actual.lower()
            ] = actual

            if (
                alias
                and alias.lower()
                not in reserved
            ):

                result[
                    alias.lower()
                ] = actual

        return result

    # ============================================================
    # Qualified column normalization
    # ============================================================

    def repair_qualified_columns(
        self,
        sql: str,
        db_path: str,
    ) -> str:

        if not sql:
            return sql

        schema = self._schema(
            db_path
        )

        aliases = self._extract_alias_map(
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

        def replace(
            match,
        ):

            qualifier = (
                match.group(1)
            )

            proposed = (
                match.group(2)
            )

            table = aliases.get(
                qualifier.lower()
            )

            if table is None:
                return match.group(0)

            exact = self._exact_column(
                schema,
                table,
                proposed,
            )

            if exact:

                return (
                    f"{qualifier}."
                    f"{exact}"
                )

            semantic = (
                self._semantic_column_match(
                    schema,
                    table,
                    proposed,
                )
            )

            if semantic:

                return (
                    f"{qualifier}."
                    f"{semantic}"
                )

            return match.group(0)

        return pattern.sub(
            replace,
            sql,
        )

    # ============================================================
    # Unqualified SELECT-column normalization
    # ============================================================

    def repair_unqualified_columns(
        self,
        sql: str,
        db_path: str,
    ) -> str:

        if not sql:
            return sql

        schema = self._schema(
            db_path
        )

        pattern = re.compile(
            r"SELECT\s+(.*?)\s+"
            r"FROM\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*))?",
            flags=(
                re.IGNORECASE
                | re.DOTALL
            ),
        )

        def repair_select(
            match,
        ):

            select_text = (
                match.group(1)
            )

            raw_table = (
                match.group(2)
            )

            alias = (
                match.group(3)
            )

            actual = self._find_table(
                schema,
                raw_table,
            )

            if actual is None:
                return match.group(0)

            columns = self._columns(
                schema,
                actual,
            )

            keywords = {
                "select",
                "distinct",
                "count",
                "avg",
                "min",
                "max",
                "sum",
                "case",
                "when",
                "then",
                "else",
                "end",
                "as",
                "null",
                "cast",
                "text",
                "integer",
                "real",
                "date",
                "datetime",
            }

            token_pattern = re.compile(
                r"(?<!\.)\b"
                r"([A-Za-z_][A-Za-z0-9_]*)"
                r"\b"
            )

            def replace_token(
                token_match,
            ):

                token = (
                    token_match.group(1)
                )

                if (
                    token.lower()
                    in keywords
                ):
                    return token

                for column in columns:

                    if (
                        column.lower()
                        == token.lower()
                    ):
                        return column

                exact = self._exact_column(
                    schema,
                    actual,
                    token,
                )

                if exact:
                    return exact

                semantic = (
                    self._semantic_column_match(
                        schema,
                        actual,
                        token,
                    )
                )

                if semantic:
                    return semantic

                return token

            repaired_select = (
                token_pattern.sub(
                    replace_token,
                    select_text,
                )
            )

            result = (
                f"SELECT "
                f"{repaired_select} "
                f"FROM "
                f"{raw_table}"
            )

            if alias:
                result += (
                    f" {alias}"
                )

            return result

        return pattern.sub(
            repair_select,
            sql,
        )

    # ============================================================
    # Missing-table candidate scoring
    # ============================================================

    def _score_table_candidate(
        self,
        bad_table: str,
        candidate_table: str,
        question: str,
        sql: str,
        schema: Dict[str, Any],
    ) -> float:

        bad_norm = (
            self._normalize_identifier(
                bad_table
            )
        )

        candidate_norm = (
            self._normalize_identifier(
                candidate_table
            )
        )

        name_score = (
            SequenceMatcher(
                None,
                bad_norm,
                candidate_norm,
            ).ratio()
        )

        question_score = 0.0

        candidate_stem = (
            self._simple_stem(
                candidate_table
            )
        )

        bad_stem = (
            self._simple_stem(
                bad_table
            )
        )

        for token in (
            self._tokenize_question(
                question
            )
        ):

            token_stem = (
                self._simple_stem(
                    token
                )
            )

            candidate_similarity = (
                SequenceMatcher(
                    None,
                    token_stem,
                    candidate_stem,
                ).ratio()
            )

            bad_similarity = (
                SequenceMatcher(
                    None,
                    token_stem,
                    bad_stem,
                ).ratio()
            )

            combined = (
                0.7
                * candidate_similarity
                +
                0.3
                * bad_similarity
            )

            question_score = max(
                question_score,
                combined,
            )

        compatibility = 0.0

        alias_match = re.search(
            rf"\b(?:FROM|JOIN)\s+"
            rf"{re.escape(bad_table)}"
            rf"(?:\s+(?:AS\s+)?"
            rf"([A-Za-z_][A-Za-z0-9_]*))?",
            sql,
            flags=re.IGNORECASE,
        )

        if alias_match:

            alias = (
                alias_match.group(1)
            )

            if alias:

                references = re.findall(
                    rf"\b"
                    rf"{re.escape(alias)}"
                    rf"\."
                    rf"([A-Za-z_][A-Za-z0-9_]*)",
                    sql,
                    flags=re.IGNORECASE,
                )

                if references:

                    candidate_columns = (
                        self._columns(
                            schema,
                            candidate_table,
                        )
                    )

                    matched = 0

                    for reference in references:

                        reference_norm = (
                            self._normalize_identifier(
                                reference
                            )
                        )

                        if any(
                            (
                                self._normalize_identifier(
                                    column
                                )
                                == reference_norm
                            )
                            for column
                            in candidate_columns
                        ):

                            matched += 1

                    compatibility = (
                        matched
                        / len(references)
                    )

        return (
            0.30 * name_score
            +
            0.25 * question_score
            +
            0.45 * compatibility
        )

    # ============================================================
    # Missing-table repair
    # ============================================================

    def repair_missing_table(
        self,
        sql: str,
        db_path: str,
        error_message: str,
        question: str = "",
    ) -> Tuple[
        str,
        bool,
    ]:

        match = re.search(
            r"no such table:\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)",
            error_message,
            flags=re.IGNORECASE,
        )

        if not match:

            return (
                sql,
                False,
            )

        bad_table = (
            match.group(1)
        )

        schema = self._schema(
            db_path
        )

        scored = []

        for candidate in schema:

            score = (
                self._score_table_candidate(
                    bad_table,
                    candidate,
                    question,
                    sql,
                    schema,
                )
            )

            scored.append(
                (
                    score,
                    candidate,
                )
            )

        scored.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        if not scored:

            return (
                sql,
                False,
            )

        (
            best_score,
            best_table,
        ) = scored[0]

        second_score = (
            scored[1][0]
            if len(scored) > 1
            else 0.0
        )

        # Conservative confidence threshold.
        if best_score < 0.62:

            return (
                sql,
                False,
            )

        # Require a unique winner.
        if (
            best_score
            - second_score
            < 0.08
        ):

            return (
                sql,
                False,
            )

        repaired = re.sub(
            rf"\b"
            rf"{re.escape(bad_table)}"
            rf"\b",
            best_table,
            sql,
            flags=re.IGNORECASE,
        )

        return (
            repaired,
            repaired != sql,
        )

    # ============================================================
    # FK edge normalization
    # ============================================================

    def _normalize_fk_edge(
        self,
        edge: Dict[str, Any],
        source_table: str,
        target_table: str,
    ) -> Optional[
        Tuple[
            str,
            str,
        ]
    ]:
        """
        Convert an FK edge into:

            source_column,
            target_column

        regardless of which direction SchemaLinker returned it.

        car_1 example:

            source:
                cars_data

            target:
                car_names

            edge:
                cars_data.Id
                    ->
                car_names.MakeId

            result:
                ("Id", "MakeId")
        """

        left_table = (
            edge.get(
                "left_table",
                ""
            )
        )

        right_table = (
            edge.get(
                "right_table",
                ""
            )
        )

        left_column = (
            edge.get(
                "left_column"
            )
        )

        right_column = (
            edge.get(
                "right_column"
            )
        )

        if (
            not left_column
            or not right_column
        ):

            return None

        if (
            left_table.lower()
            == source_table.lower()
            and right_table.lower()
            == target_table.lower()
        ):

            return (
                left_column,
                right_column,
            )

        if (
            right_table.lower()
            == source_table.lower()
            and left_table.lower()
            == target_table.lower()
        ):

            return (
                right_column,
                left_column,
            )

        return None

    # ============================================================
    # Conservative inferred relationship fallback
    # ============================================================

    def _infer_direct_relationship(
        self,
        schema: Dict[str, Any],
        source_table: str,
        target_table: str,
    ) -> Optional[
        Tuple[
            str,
            str,
        ]
    ]:

        source_meta = (
            self._column_metadata(
                schema,
                source_table,
            )
        )

        target_meta = (
            self._column_metadata(
                schema,
                target_table,
            )
        )

        candidates = []

        for source_column in source_meta:

            source_name = (
                source_column["name"]
            )

            source_norm = (
                self._normalize_identifier(
                    source_name
                )
            )

            for target_column in target_meta:

                target_name = (
                    target_column["name"]
                )

                target_norm = (
                    self._normalize_identifier(
                        target_name
                    )
                )

                score = 0.0

                # Same identifier.
                if (
                    source_norm
                    == target_norm
                ):

                    score += 0.75

                # PK evidence.
                if source_column.get(
                    "pk"
                ):

                    score += 0.15

                if target_column.get(
                    "pk"
                ):

                    score += 0.15

                # FooId <-> Id
                if (
                    source_norm.endswith(
                        "id"
                    )
                    and target_norm
                    == "id"
                ):

                    score += 0.35

                if (
                    target_norm.endswith(
                        "id"
                    )
                    and source_norm
                    == "id"
                ):

                    score += 0.35

                source_table_norm = (
                    self._normalize_identifier(
                        source_table
                    )
                )

                target_table_norm = (
                    self._normalize_identifier(
                        target_table
                    )
                )

                # TargetTableId-like names.
                if (
                    source_norm
                    in {
                        target_table_norm
                        + "id",
                        target_table_norm.rstrip(
                            "s"
                        )
                        + "id",
                    }
                ):

                    score += 0.30

                if (
                    target_norm
                    in {
                        source_table_norm
                        + "id",
                        source_table_norm.rstrip(
                            "s"
                        )
                        + "id",
                    }
                ):

                    score += 0.30

                if score >= 0.65:

                    candidates.append(
                        (
                            score,
                            source_name,
                            target_name,
                        )
                    )

        candidates.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        if not candidates:

            return None

        best = candidates[0]

        if (
            len(candidates) > 1
            and (
                best[0]
                - candidates[1][0]
                < 0.15
            )
        ):

            return None

        return (
            best[1],
            best[2],
        )

    # ============================================================
    # Cross-table missing-column repair
    # ============================================================

    def repair_cross_table_column(
        self,
        sql: str,
        db_path: str,
        error_message: str,
    ) -> Tuple[
        str,
        bool,
    ]:
        """
        Repair a qualified column that belongs to another table.

        Example:

            SELECT c.Model
            FROM cars_data c

        SQLite:
            no such column: c.Model

        Schema:
            Model owners:
                car_names
                model_list

            graph:
                cars_data -> car_names
                cars_data -> car_names -> model_list

        Therefore choose:
            car_names.Model

        and produce:

            SELECT cn.Model
            FROM cars_data c
            JOIN car_names cn
              ON c.Id = cn.MakeId
        """

        match = re.search(
            r"no such column:\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\."
            r"([A-Za-z_][A-Za-z0-9_]*)",
            error_message,
            flags=re.IGNORECASE,
        )

        if not match:

            return (
                sql,
                False,
            )

        qualifier = (
            match.group(1)
        )

        missing_column = (
            match.group(2)
        )

        schema = self._schema(
            db_path
        )

        aliases = (
            self._extract_alias_map(
                sql,
                schema,
            )
        )

        source_table = aliases.get(
            qualifier.lower()
        )

        if source_table is None:

            return (
                sql,
                False,
            )

        # --------------------------------------------------------
        # Same table may own a normalized spelling.
        # --------------------------------------------------------

        same_table = (
            self._exact_column(
                schema,
                source_table,
                missing_column,
            )
        )

        if same_table:

            return (
                sql,
                False,
            )

        # --------------------------------------------------------
        # V11:
        # choose uniquely closest reachable owner.
        # --------------------------------------------------------

        best_owner = (
            self._best_column_owner(
                schema,
                source_table,
                missing_column,
            )
        )

        if best_owner is None:

            return (
                sql,
                False,
            )

        (
            target_table,
            target_column,
            path,
        ) = best_owner

        # --------------------------------------------------------
        # For deterministic join insertion, require a direct path.
        #
        # Multi-hop ownership is useful for choosing the best owner,
        # but automatically inserting several joins is much riskier.
        # --------------------------------------------------------

        if len(path) != 1:

            return (
                sql,
                False,
            )

        source_join_column = None
        target_join_column = None

        normalized_edge = (
            self._normalize_fk_edge(
                path[0],
                source_table,
                target_table,
            )
        )

        if normalized_edge:

            (
                source_join_column,
                target_join_column,
            ) = normalized_edge

        # --------------------------------------------------------
        # Declared path unexpectedly unusable:
        # conservative fallback.
        # --------------------------------------------------------

        if (
            source_join_column is None
            or target_join_column is None
        ):

            inferred = (
                self._infer_direct_relationship(
                    schema,
                    source_table,
                    target_table,
                )
            )

            if inferred is None:

                return (
                    sql,
                    False,
                )

            (
                source_join_column,
                target_join_column,
            ) = inferred

        # --------------------------------------------------------
        # If target table is already present, reuse its alias.
        # --------------------------------------------------------

        target_alias = None

        for (
            existing_alias,
            existing_table,
        ) in aliases.items():

            if (
                existing_table.lower()
                == target_table.lower()
                and existing_alias.lower()
                != target_table.lower()
            ):

                target_alias = (
                    existing_alias
                )

                break

        target_already_joined = (
            target_alias is not None
        )

        # --------------------------------------------------------
        # Otherwise generate a stable alias.
        # --------------------------------------------------------

        if target_alias is None:

            existing_aliases = set(
                aliases.keys()
            )

            words = re.split(
                r"[_\s]+",
                target_table,
            )

            base_alias = "".join(
                word[0]
                for word
                in words
                if word
            ).lower()

            if not base_alias:

                base_alias = "t"

            target_alias = (
                base_alias
            )

            suffix = 2

            while (
                target_alias.lower()
                in existing_aliases
            ):

                target_alias = (
                    f"{base_alias}"
                    f"{suffix}"
                )

                suffix += 1

        # --------------------------------------------------------
        # Replace invalid reference.
        # --------------------------------------------------------

        bad_reference = re.compile(
            rf"\b"
            rf"{re.escape(qualifier)}"
            rf"\."
            rf"{re.escape(missing_column)}"
            rf"\b",
            flags=re.IGNORECASE,
        )

        repaired = (
            bad_reference.sub(
                (
                    f"{target_alias}."
                    f"{target_column}"
                ),
                sql,
            )
        )

        if repaired == sql:

            return (
                sql,
                False,
            )

        # --------------------------------------------------------
        # Existing target join means replacement alone is enough.
        # --------------------------------------------------------

        if target_already_joined:

            return (
                repaired,
                True,
            )

        # --------------------------------------------------------
        # Construct direct FK join.
        #
        # cars_data example:
        #
        # JOIN car_names cn
        #   ON c.Id = cn.MakeId
        # --------------------------------------------------------

        join_sql = (
            f" JOIN "
            f"{target_table} "
            f"{target_alias}"
            f" ON "
            f"{qualifier}."
            f"{source_join_column}"
            f" = "
            f"{target_alias}."
            f"{target_join_column}"
        )

        # --------------------------------------------------------
        # Insert directly after source FROM.
        # --------------------------------------------------------

        source_from_pattern = re.compile(
            rf"(\bFROM\s+"
            rf"{re.escape(source_table)}"
            rf"(?:\s+(?:AS\s+)?"
            rf"{re.escape(qualifier)})?)",
            flags=re.IGNORECASE,
        )

        if not source_from_pattern.search(
            repaired
        ):

            return (
                sql,
                False,
            )

        repaired = (
            source_from_pattern.sub(
                lambda found: (
                    found.group(1)
                    + join_sql
                ),
                repaired,
                count=1,
            )
        )

        return (
            repaired,
            True,
        )

    # ============================================================
    # Pre-verification normalization
    # ============================================================

    def normalize_before_verification(
        self,
        sql: str,
        db_path: str,
    ) -> str:

        if not sql:
            return sql

        repaired = (
            self.repair_qualified_columns(
                sql,
                db_path,
            )
        )

        repaired = (
            self.repair_unqualified_columns(
                repaired,
                db_path,
            )
        )

        return repaired

    # ============================================================
    # Main deterministic schema-error repair
    # ============================================================

    def repair_after_schema_error(
        self,
        sql: str,
        db_path: str,
        error_message: str,
        question: str = "",
    ) -> Tuple[
        str,
        bool,
    ]:
        """
        Repair order:

            1. missing table
            2. same-table identifier normalization
            3. cross-table column ownership

        LLM repair remains the fallback when these deterministic
        operations cannot prove a safe correction.
        """

        original = sql

        error_lower = (
            error_message.lower()
        )

        # --------------------------------------------------------
        # 1. Missing table
        # --------------------------------------------------------

        if (
            "no such table"
            in error_lower
        ):

            (
                repaired,
                changed,
            ) = (
                self.repair_missing_table(
                    sql=sql,
                    db_path=db_path,
                    error_message=(
                        error_message
                    ),
                    question=question,
                )
            )

            if changed:

                repaired = (
                    self.normalize_before_verification(
                        repaired,
                        db_path,
                    )
                )

                return (
                    repaired,
                    True,
                )

        # --------------------------------------------------------
        # 2. Same-table normalization
        # --------------------------------------------------------

        repaired = (
            self.normalize_before_verification(
                sql,
                db_path,
            )
        )

        if repaired != original:

            return (
                repaired,
                True,
            )

        # --------------------------------------------------------
        # 3. Cross-table ownership
        # --------------------------------------------------------

        (
            repaired,
            changed,
        ) = (
            self.repair_cross_table_column(
                sql,
                db_path,
                error_message,
            )
        )

        if changed:

            repaired = (
                self.normalize_before_verification(
                    repaired,
                    db_path,
                )
            )

            return (
                repaired,
                True,
            )

        return (
            sql,
            False,
        )