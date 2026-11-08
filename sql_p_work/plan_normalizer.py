import re
from typing import Dict, Iterable, Optional


class PlanNormalizer:
    """
    Deterministically normalize the planner's ten-field logical plan.

    IMPORTANT:
    This class repairs FORMAT, not missing semantics.

    Safe examples:

        GROUP: GROUP BY singer.Country
            ->
        GROUP: singer.Country

        ORDER: ORDER BY singer.Age DESC
            ->
        ORDER: singer.Age DESC

        HAVING: TRUE
            ->
        HAVING: NONE

        LIMIT: ALL
            ->
        LIMIT: NONE

        TABLES: TABLE(singer)
            ->
        TABLES: singer

    Unsafe example:

        TARGET: TABLES:

    We do NOT guess the intended target. It becomes TARGET: NONE,
    allowing TRCValidator to reject the plan and trigger planner repair.
    """

    FIELD_NAMES = (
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
        "null",
        "n/a",
        "na",
        "-",
        "all",
    }

    # ============================================================
    # Public API
    # ============================================================

    def normalize(
        self,
        fields: Dict[str, str],
        question: str = "",
    ) -> Dict[str, str]:

        normalized = {
            field: "NONE"
            for field in self.FIELD_NAMES
        }

        for field in self.FIELD_NAMES:

            value = fields.get(
                field,
                "NONE",
            )

            normalized[field] = (
                self._normalize_field(
                    field=field,
                    value=value,
                    question=question,
                )
            )

        # --------------------------------------------------------
        # Cross-field cleanup.
        # --------------------------------------------------------

        normalized = (
            self._repair_embedded_labels(
                normalized
            )
        )

        normalized = (
            self._normalize_cross_field_semantics(
                normalized,
                question,
            )
        )

        return normalized

    # ============================================================
    # Generic helpers
    # ============================================================

    @staticmethod
    def _clean_space(
        value: str,
    ) -> str:

        if value is None:
            return ""

        value = str(value)

        value = value.replace(
            "\r",
            " ",
        )

        value = value.replace(
            "\n",
            " ",
        )

        value = re.sub(
            r"\s+",
            " ",
            value,
        )

        return value.strip()

    @classmethod
    def _is_none(
        cls,
        value: str,
    ) -> bool:

        if value is None:
            return True

        cleaned = (
            cls._clean_space(
                value
            )
            .strip()
            .rstrip(".")
            .strip()
            .lower()
        )

        return (
            cleaned
            in cls.NULL_VALUES
        )

    @classmethod
    def _canonical_none(
        cls,
        value: str,
    ) -> str:

        if cls._is_none(
            value
        ):
            return "NONE"

        return cls._clean_space(
            value
        )

    @classmethod
    def _field_label_pattern(
        cls,
    ) -> re.Pattern:

        names = "|".join(
            re.escape(field)
            for field
            in cls.FIELD_NAMES
        )

        return re.compile(
            rf"\b({names})\s*:",
            flags=re.IGNORECASE,
        )

    @classmethod
    def _looks_like_field_label(
        cls,
        value: str,
    ) -> bool:

        cleaned = (
            cls._clean_space(
                value
            )
            .strip()
        )

        if not cleaned:
            return False

        labels = {
            field.lower()
            for field
            in cls.FIELD_NAMES
        }

        lowered = (
            cleaned
            .rstrip(":")
            .strip()
            .lower()
        )

        return (
            lowered
            in labels
        )

    # ============================================================
    # Per-field normalization
    # ============================================================

    def _normalize_field(
        self,
        field: str,
        value: str,
        question: str,
    ) -> str:

        value = (
            self._canonical_none(
                value
            )
        )

        if value == "NONE":
            return "NONE"

        if field == "TARGET":
            return self._normalize_target(
                value
            )

        if field == "TABLES":
            return self._normalize_tables(
                value
            )

        if field == "JOINS":
            return self._normalize_joins(
                value
            )

        if field == "FILTERS":
            return self._normalize_filters(
                value
            )

        if field == "GROUP":
            return self._normalize_group(
                value
            )

        if field == "HAVING":
            return self._normalize_having(
                value
            )

        if field == "ORDER":
            return self._normalize_order(
                value
            )

        if field == "LIMIT":
            return self._normalize_limit(
                value
            )

        if field == "SET_OPERATION":
            return self._normalize_set_operation(
                value
            )

        if field == "NOTES":
            return self._normalize_notes(
                value
            )

        return value

    # ============================================================
    # TARGET
    # ============================================================

    def _normalize_target(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*TARGET\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if not value:
            return "NONE"

        # --------------------------------------------------------
        # Never invent a target when another field label leaked
        # into TARGET.
        #
        # TARGET: TABLES:
        # TARGET: FILTERS:
        # etc.
        # --------------------------------------------------------

        if self._looks_like_field_label(
            value
        ):
            return "NONE"

        embedded = (
            self._field_label_pattern()
            .search(
                value
            )
        )

        if embedded:

            prefix = (
                value[
                    :embedded.start()
                ]
                .strip(" ,;")
                .strip()
            )

            # Keep only a real expression that occurred before
            # the accidental next field label.
            if prefix:
                value = prefix
            else:
                return "NONE"

        value = re.sub(
            r"^\s*(?:SELECT|RETURN)\s+",
            "",
            value,
            flags=re.IGNORECASE,
        )

        return (
            value.strip()
            or "NONE"
        )

    # ============================================================
    # TABLES
    # ============================================================

    def _normalize_tables(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*TABLES?\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if not value:
            return "NONE"

        # TABLE(singer)
        value = re.sub(
            r"\bTABLE\s*\(\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)"
            r"\s*\)",
            r"\1",
            value,
            flags=re.IGNORECASE,
        )

        # TABLE singer
        value = re.sub(
            r"\bTABLE\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)",
            r"\1",
            value,
            flags=re.IGNORECASE,
        )

        # TABLE1: singer
        value = re.sub(
            r"\bTABLE\d+\s*:\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)",
            r"\1",
            value,
            flags=re.IGNORECASE,
        )

        # Remove accidental wrapper punctuation.
        value = (
            value
            .strip()
            .strip("[]")
            .strip()
        )

        # --------------------------------------------------------
        # Do NOT attempt to parse a SQL JOIN expression into TABLES.
        # That is semantic restructuring, not formatting.
        # --------------------------------------------------------

        if re.search(
            r"\b"
            r"(JOIN|WHERE|GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT)"
            r"\b",
            value,
            flags=re.IGNORECASE,
        ):
            return value

        pieces = []

        for piece in re.split(
            r"\s*,\s*",
            value,
        ):

            piece = piece.strip()

            if not piece:
                continue

            if piece not in pieces:
                pieces.append(
                    piece
                )

        if not pieces:
            return "NONE"

        return ", ".join(
            pieces
        )

    # ============================================================
    # JOINS
    # ============================================================

    def _normalize_joins(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*JOINS?\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if self._is_none(
            value
        ):
            return "NONE"

        # JOIN(ON:a.x = b.x)
        value = re.sub(
            r"^\s*JOIN\s*\(\s*ON\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"\)\s*$",
            "",
            value,
        )

        # JOIN ON a.x = b.x
        value = re.sub(
            r"^\s*JOIN\s+ON\s+",
            "",
            value,
            flags=re.IGNORECASE,
        )

        # JOIN a ON a.x = b.x
        #
        # We intentionally do not guess whether the table name is
        # semantically required. Validator can reject remaining
        # SQL-like syntax if necessary.
        value = re.sub(
            r"^\s*ON\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        return (
            value.strip()
            or "NONE"
        )

    # ============================================================
    # FILTERS
    # ============================================================

    def _normalize_filters(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*FILTERS?\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"^\s*FILTER\s*\(\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if value.endswith(")"):
            # Only remove one wrapper ')' for FILTER(...)
            # when FILTER( was present originally.
            pass

        value = re.sub(
            r"^\s*WHERE\s+",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if self._is_none(
            value
        ):
            return "NONE"

        return (
            value.strip()
            or "NONE"
        )

    # ============================================================
    # GROUP
    # ============================================================

    def _normalize_group(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*GROUP\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if self._is_none(
            value
        ):
            return "NONE"

        # GROUP BY x
        # BY x
        # GROUP BY: x
        # BY: x
        value = re.sub(
            r"^\s*(?:GROUP\s+)?BY\s*:?\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        # GROUP(...)
        wrapper = re.fullmatch(
            r"GROUP\s*\(\s*(.*?)\s*\)",
            value,
            flags=re.IGNORECASE,
        )

        if wrapper:
            value = wrapper.group(1)

        if self._is_none(
            value
        ):
            return "NONE"

        return (
            value.strip()
            or "NONE"
        )

    # ============================================================
    # HAVING
    # ============================================================

    def _normalize_having(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*HAVING\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"^\s*HAVING\s+",
            "",
            value,
            flags=re.IGNORECASE,
        )

        lowered = (
            value
            .strip()
            .rstrip(".")
            .lower()
        )

        # Models frequently use TRUE as a filler.
        if lowered in {
            "",
            "none",
            "null",
            "true",
            "always true",
            "n/a",
            "na",
            "-",
        }:
            return "NONE"

        return value.strip()

    # ============================================================
    # ORDER
    # ============================================================

    def _normalize_order(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*ORDER\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if self._is_none(
            value
        ):
            return "NONE"

        lowered = (
            value
            .strip()
            .rstrip(".")
            .lower()
        )

        if lowered in {
            "null",
            "none",
            "unordered",
            "no order",
        }:
            return "NONE"

        # ORDER BY x
        # BY x
        # ORDER BY: x
        # BY: x
        value = re.sub(
            r"^\s*(?:ORDER\s+)?BY\s*:?\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        # ASC or DESC alone has no grounded expression.
        if value.upper() in {
            "ASC",
            "DESC",
        }:
            return "NONE"

        return (
            value.strip()
            or "NONE"
        )

    # ============================================================
    # LIMIT
    # ============================================================

    def _normalize_limit(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*LIMIT\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        value = re.sub(
            r"^\s*LIMIT\s+",
            "",
            value,
            flags=re.IGNORECASE,
        )

        lowered = (
            value
            .strip()
            .rstrip(".")
            .lower()
        )

        if lowered in {
            "",
            "none",
            "null",
            "all",
            "no limit",
            "unlimited",
            "n/a",
            "na",
            "-",
        }:
            return "NONE"

        match = re.fullmatch(
            r"(\d+)",
            value.strip(),
        )

        if match:
            return match.group(1)

        # Leave malformed semantic values visible so validator
        # can reject them.
        return value.strip()

    # ============================================================
    # SET OPERATION
    # ============================================================

    def _normalize_set_operation(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*SET_OPERATION\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        upper = (
            value
            .strip()
            .upper()
        )

        if upper in {
            "",
            "NONE",
            "NULL",
            "N/A",
            "NA",
            "-",
        }:
            return "NONE"

        if upper in {
            "INTERSECT",
            "UNION",
            "EXCEPT",
        }:
            return upper

        return value.strip()

    # ============================================================
    # NOTES
    # ============================================================

    def _normalize_notes(
        self,
        value: str,
    ) -> str:

        value = self._clean_space(
            value
        )

        value = re.sub(
            r"^\s*NOTES?\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )

        if self._is_none(
            value
        ):
            return "NONE"

        return value.strip()

    # ============================================================
    # Embedded field labels
    # ============================================================

    def _repair_embedded_labels(
        self,
        fields: Dict[str, str],
    ) -> Dict[str, str]:

        result = dict(
            fields
        )

        pattern = (
            self._field_label_pattern()
        )

        for field in self.FIELD_NAMES:

            value = (
                result.get(
                    field,
                    "NONE",
                )
            )

            if self._is_none(
                value
            ):
                result[field] = "NONE"
                continue

            match = pattern.search(
                value
            )

            if not match:
                continue

            leaked_field = (
                match.group(1)
                .upper()
            )

            prefix = (
                value[
                    :match.start()
                ]
                .strip(" ,;")
                .strip()
            )

            suffix = (
                value[
                    match.end():
                ]
                .strip()
            )

            # ----------------------------------------------------
            # Keep valid content before the accidental label.
            # ----------------------------------------------------

            if prefix:
                result[field] = prefix
            else:
                result[field] = "NONE"

            # ----------------------------------------------------
            # Recover the leaked field only if:
            #
            # 1. that destination field is currently NONE, and
            # 2. suffix contains actual content.
            #
            # Example:
            #
            # JOINS: FILTERS: singer.Age > 20
            #
            # becomes:
            #
            # JOINS: NONE
            # FILTERS: singer.Age > 20
            #
            # This is formatting recovery, not semantic guessing.
            # ----------------------------------------------------

            if (
                leaked_field
                in self.FIELD_NAMES
                and suffix
                and self._is_none(
                    result.get(
                        leaked_field,
                        "NONE",
                    )
                )
            ):

                result[
                    leaked_field
                ] = (
                    self._normalize_field(
                        field=leaked_field,
                        value=suffix,
                        question="",
                    )
                )

        return result

    # ============================================================
    # Cross-field conservative cleanup
    # ============================================================

    def _normalize_cross_field_semantics(
        self,
        fields: Dict[str, str],
        question: str,
    ) -> Dict[str, str]:

        result = dict(
            fields
        )

        q = (
            question
            .lower()
            .strip()
        )

        # --------------------------------------------------------
        # GROUP/HAVING filler cleanup.
        #
        # This does NOT infer a missing group.
        # It only removes obvious filler.
        # --------------------------------------------------------

        if (
            result.get(
                "HAVING",
                "NONE",
            )
            .strip()
            .lower()
            in {
                "true",
                "always true",
            }
        ):
            result[
                "HAVING"
            ] = "NONE"

        # --------------------------------------------------------
        # ORDER/LIMIT fillers.
        # --------------------------------------------------------

        if (
            result.get(
                "ORDER",
                "NONE",
            )
            .strip()
            .lower()
            in {
                "null",
                "none",
            }
        ):
            result[
                "ORDER"
            ] = "NONE"

        if (
            result.get(
                "LIMIT",
                "NONE",
            )
            .strip()
            .lower()
            in {
                "all",
                "none",
                "null",
            }
        ):
            result[
                "LIMIT"
            ] = "NONE"

        return result

    # ============================================================
    # Serialization
    # ============================================================

    def format_plan(
        self,
        fields: Dict[str, str],
    ) -> str:

        lines = []

        for field in self.FIELD_NAMES:

            value = (
                fields.get(
                    field,
                    "NONE",
                )
            )

            value = (
                self._canonical_none(
                    value
                )
            )

            lines.append(
                f"{field}: {value}"
            )

        return "\n".join(
            lines
        )