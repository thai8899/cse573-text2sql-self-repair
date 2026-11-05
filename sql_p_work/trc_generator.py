import re
from typing import Dict, Optional


class TRCGenerator:
    """
    Schema-grounded logical-plan generator.

    V13.2 goals:

      1. Never return an empty plan.

      2. Keep the plan format deterministic.

      3. Ask the model for logical content, but normalize its output
         into the required ten-field contract.

      4. If the model fails to follow the format, return a safe
         structured fallback rather than empty text.

      5. Support validator-driven plan repair.

    This is intentionally conservative. A fallback plan may contain
    TARGET: NONE, which the validator will reject, but it will never
    silently masquerade as a valid plan.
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

    def __init__(
        self,
        model_runner,
    ):
        self.model_runner = model_runner

    # ============================================================
    # Prompt
    # ============================================================

    def _build_prompt(
        self,
        nl_query: str,
        schema_ontology: str,
        aggregate_context: str = "",
    ) -> str:
        """
        Keep this prompt relatively short.

        SQLCoder is specialized for SQL generation. Very long
        meta-instruction prompts can cause it to return empty or
        irrelevant completions.
        """

        return f"""### Database Schema

{schema_ontology}

### Question

{nl_query}

DETERMINISTIC AGGREGATE ANALYSIS
--------------------------------
{aggregate_context or "NONE"}

The aggregate analysis above is a constraint produced by deterministic
natural-language analysis.

If EXPLICITLY_REQUESTED_FUNCTIONS contains multiple functions, TARGET
must preserve ALL of them in the same order.

For example, if it says:

EXPLICITLY_REQUESTED_FUNCTIONS: AVG, MIN, MAX

then do not reduce the request to AVG only.

Ground the argument phrase to an existing schema column.

If COUNT is explicitly requested and GROUPING_PHRASE is present,
TARGET should normally contain both:

1. the grounded grouping column
2. the requested COUNT expression

and GROUP should contain the grounded grouping column.

Do not turn an explicitly requested COUNT into ORDER BY COUNT unless
the question actually asks for a most/least/top/fewest group.

IMPORTANT SCHEMA VOCABULARY RULE
--------------------------------

The schema above is a CLOSED vocabulary.

Every table and column identifier you output must be copied directly
from the schema above.

Do not pluralize table names.

Do not singularize table names.

Do not invent aliases in the logical plan.

Use full table.column references in TARGET, FILTERS, GROUP, HAVING,
and ORDER.

For example, if the schema contains:

    singer.Country

you may write:

    singer.Country

You may NOT write:

    singers.Country
    s.Country
    singer.Citizenship

unless those exact identifiers exist in the schema.

### Task

Create a logical plan for the question.

Do not write SQL.

Use only table and column names that exist in the database schema.

Return exactly these ten lines:

TARGET:
TABLES:
JOINS:
FILTERS:
GROUP:
HAVING:
ORDER:
LIMIT:
SET_OPERATION:
NOTES:

Fill in a value after every colon.

Use NONE when a field is not needed.

MINIMAL PLAN RULE
-----------------

Use the smallest logical plan that completely answers the question.

Do NOT add operations merely because they are possible.

If GROUP is not required, write:
GROUP: NONE

If HAVING is not required, write:
HAVING: NONE

If ORDER is not required, write:
ORDER: NONE

If LIMIT is not required, write:
LIMIT: NONE

If JOINS are not required, write:
JOINS: NONE

Do not add sorting unless the question requests ordering or requires
ranking to identify an extreme result.

Do not add GROUP or HAVING merely because the query contains an
aggregate inside a scalar comparison.

For example, comparing a row value against the overall average does
NOT require grouping the outer query.

Do not add unrelated tables.

Start with only the table that owns TARGET.

Add another table only when a requested output or required condition
cannot be expressed without it.

Prefer NONE over an unsupported operation.

TABLE FORMAT
------------

TABLES contains exact table names only.

Correct:
TABLES: singer

Correct:
TABLES: singer, concert

Wrong:
TABLES: TABLE1: singer

Wrong:
TABLES: TABLE(singer)

Wrong:
TABLES: singer JOIN concert

Do not create aliases such as TABLE1, T1, s, or c in the logical
plan.

FIELD FORMAT
------------

Do not repeat field labels inside another field.

Wrong:
JOINS: FILTERS: singer.Age > 20

Correct:
JOINS: NONE
FILTERS: singer.Age > 20

Wrong:
GROUP: HAVING:

Correct:
GROUP: NONE
HAVING: NONE

Wrong:
ORDER: LIMIT:

Rules:

TARGET contains only values requested in the final answer.

Do not put filtering, ordering, grouping, ranking, or join-helper
columns in TARGET unless the question explicitly asks to return them.

TABLES contains only table declarations.

JOINS contains only table relationships.

FILTERS contains only filtering conditions.

GROUP contains only grouping expressions.

HAVING contains only aggregate filters.

ORDER contains only ordering expressions.

LIMIT is an integer or NONE.

SET_OPERATION is one of:
NONE
INTERSECT
UNION
EXCEPT

If the question asks for distinct or unique results, record that in
NOTES.

Every table and column must exist in the database schema.

### Logical Plan
"""

    # ============================================================
    # Repair prompt
    # ============================================================

    def _build_repair_prompt(
        self,
        nl_query: str,
        schema_ontology: str,
        bad_plan: str,
        validation_feedback: str,
        aggregate_context: str = "",
    ) -> str:

        return f"""### Database Schema

{schema_ontology}

### Question

{nl_query}

DETERMINISTIC AGGREGATE ANALYSIS
--------------------------------
{aggregate_context or "NONE"}

The corrected plan must preserve every explicitly requested aggregate
listed above.

Do not discard requested MIN, MAX, AVG, SUM, or COUNT outputs.

### Invalid Logical Plan

{bad_plan or "EMPTY"}

### Validation Errors

{validation_feedback}

### Task

Repair the logical plan.

Do not write SQL.

Use only tables and columns from the database schema.

Return exactly these ten lines:

TARGET:
TABLES:
JOINS:
FILTERS:
GROUP:
HAVING:
ORDER:
LIMIT:
SET_OPERATION:
NOTES:

Fill in every field.

Use NONE when unused.

TARGET must contain only the final requested outputs.

TABLES must contain only table declarations.

SET_OPERATION must be one of:
NONE
INTERSECT
UNION
EXCEPT

### Corrected Logical Plan
"""

    # ============================================================
    # Raw model call
    # ============================================================

    def _call_model(
        self,
        prompt: str,
    ) -> str:
        """
        Make planning generation resilient.

        First try the normal deterministic generation call.

        If the model returns nothing, retry once with a slightly
        larger generation budget.

        We do NOT sample because evaluation should remain
        reproducible.
        """

        try:

            output = self.model_runner(
                prompt,
                max_new_tokens=300,
                do_sample=False,
            )

        except Exception:

            output = ""

        if output and output.strip():
            return output

        # --------------------------------------------------------
        # Empty-generation fallback.
        # --------------------------------------------------------

        try:

            output = self.model_runner(
                prompt + "\nTARGET:",
                max_new_tokens=400,
                do_sample=False,
            )

        except Exception:

            output = ""

        return output or ""

    # ============================================================
    # Cleaning
    # ============================================================

    @staticmethod
    def _clean_output(
        text: str,
    ) -> str:

        if not text:
            return ""

        text = text.strip()

        text = re.sub(
            r"^```(?:text|sql)?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )

        text = re.sub(
            r"\s*```$",
            "",
            text,
        )

        text = re.sub(
            r"^\s*###\s*"
            r"(?:Logical Plan|Corrected Logical Plan)"
            r"\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )

        return text.strip()

    # ============================================================
    # Parse whatever the model produced
    # ============================================================

    def _extract_fields(
        self,
        text: str,
    ) -> Dict[str, str]:

        fields: Dict[str, str] = {}

        if not text:
            return fields

        names = "|".join(
            re.escape(field)
            for field
            in self.FIELD_NAMES
        )

        pattern = re.compile(
            rf"(?im)^\s*"
            rf"({names})"
            rf"\s*:\s*(.*?)\s*$"
        )

        for match in pattern.finditer(
            text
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

                fields[field] = (
                    value
                    if value
                    else "NONE"
                )

        return fields

    # ============================================================
    # Deterministic formatting
    # ============================================================

    def _format_fields(
        self,
        fields: Dict[str, str],
    ) -> str:
        """
        We—not the LLM—control the final plan formatting.
        """

        lines = []

        for field in self.FIELD_NAMES:

            value = (
                fields.get(
                    field,
                    "NONE",
                )
            )

            if not value:
                value = "NONE"

            lines.append(
                f"{field}: {value}"
            )

        return "\n".join(
            lines
        )

    # ============================================================
    # Minimal fallback
    # ============================================================

    def _fallback_plan(
        self,
        nl_query: str,
    ) -> str:
        """
        Never return an empty plan.

        TARGET intentionally remains NONE because inventing a target
        without schema-grounded evidence would be worse than marking
        the plan invalid.

        The validator can then reject this plan and trigger repair.
        """

        fields = {
            "TARGET": "NONE",
            "TABLES": "NONE",
            "JOINS": "NONE",
            "FILTERS": "NONE",
            "GROUP": "NONE",
            "HAVING": "NONE",
            "ORDER": "NONE",
            "LIMIT": "NONE",
            "SET_OPERATION": "NONE",
            "NOTES": (
                "Planner generation failed; "
                "requires schema-grounded repair"
            ),
        }

        return self._format_fields(
            fields
        )

    # ============================================================
    # Normalize model output
    # ============================================================

    def _normalize_plan(
        self,
        raw_output: str,
        nl_query: str,
    ) -> str:

        cleaned = (
            self._clean_output(
                raw_output
            )
        )

        if not cleaned:

            return self._fallback_plan(
                nl_query
            )

        fields = (
            self._extract_fields(
                cleaned
            )
        )

        if not fields:

            return self._fallback_plan(
                nl_query
            )

        # --------------------------------------------------------
        # IMPORTANT:
        #
        # Do not automatically fill a missing TARGET with some
        # guessed column.
        #
        # Missing fields become NONE so the validator can decide
        # whether the plan is acceptable.
        # --------------------------------------------------------

        return self._format_fields(
            fields
        )

    # ============================================================
    # Public generation
    # ============================================================

    def generate(
        self,
        nl_query: str,
        schema_ontology: str,
        aggregate_context: str = "",
    ) -> str:

        prompt = (
            self._build_prompt(
                nl_query,
                schema_ontology,
                aggregate_context=(
                    aggregate_context
                ),
            )
        )

        raw_output = (
            self._call_model(
                prompt
            )
        )

        return (
            self._normalize_plan(
                raw_output,
                nl_query,
            )
        )

    # ============================================================
    # Public repair
    # ============================================================

    def repair(
        self,
        nl_query: str,
        schema_ontology: str,
        bad_plan: str,
        validation_feedback: str,
        aggregate_context: str = "",
    ) -> str:

        prompt = (
            self._build_repair_prompt(
                nl_query=nl_query,
                schema_ontology=(
                    schema_ontology
                ),
                bad_plan=bad_plan,
                validation_feedback=(
                    validation_feedback
                ),
                aggregate_context=(
                    aggregate_context
                ),
            )
        )

        raw_output = (
            self._call_model(
                prompt
            )
        )

        return (
            self._normalize_plan(
                raw_output,
                nl_query,
            )
        )