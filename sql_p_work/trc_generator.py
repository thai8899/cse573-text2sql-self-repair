import json
import re
from typing import Dict

from .plan_normalizer import PlanNormalizer


class TRCGenerator:
    """
    Schema-grounded logical-plan generator.

    V14 goals:

      1. Never return an empty plan.

      2. Keep the plan format deterministic.

      3. Ask the planner for logical content.

      4. Parse whatever structured content the planner produced.

      5. Run deterministic format normalization.

      6. Serialize the final ten-field contract in Python.

      7. Never invent missing TARGET semantics.

      8. Support validator-driven planner repair.

    The planner is responsible for semantics.

    PlanNormalizer is responsible for representation cleanup.

    TRCValidator is responsible for deciding whether the resulting
    logical plan is actually acceptable.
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
        plan_format: str = "text",
    ):

        self.model_runner = (
            model_runner
        )

        self.normalizer = (
            PlanNormalizer()
        )
        self.plan_format = (
            "json"
            if str(plan_format).strip().lower() == "json"
            else "text"
        )

    # ============================================================
    # Prompt
    # ============================================================

    def _build_prompt(
        self,
        nl_query: str,
        schema_ontology: str,
        aggregate_context: str = "",
    ) -> str:

        return f"""### Database Schema

{schema_ontology}

### Question

{nl_query}

### Deterministic Aggregate Analysis

{aggregate_context or "NONE"}

The aggregate analysis above is produced by deterministic
natural-language analysis.

If EXPLICITLY_REQUESTED_FUNCTIONS contains multiple functions,
TARGET must preserve ALL of them in the same order.

Example:

EXPLICITLY_REQUESTED_FUNCTIONS: AVG, MIN, MAX

Then TARGET must contain all three requested aggregate outputs.

If COUNT is explicitly requested together with a grouping phrase,
TARGET normally contains:

1. the requested grouping value
2. the requested COUNT expression

and GROUP contains the grouping value.

Do not turn an explicitly requested COUNT into ranking unless the
question actually asks for a highest, lowest, most, least, top, or
fewest group.

### Closed Schema Vocabulary

The schema above is a CLOSED vocabulary.

Every table and column identifier must come from that schema.

Do not:
- pluralize table names
- singularize table names
- invent columns
- invent aliases

Use exact table.column references in:

TARGET
FILTERS
GROUP
HAVING
ORDER

Example:

Correct:
    singer.Country

Wrong:
    singers.Country
    s.Country
    singer.Citizenship

unless those identifiers literally exist in the schema.

### Task

Create a compact logical plan for the question.

Do NOT write SQL.

Return exactly these ten fields:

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

Use NONE when a field is not required.

### TARGET

TARGET contains ONLY values requested in the final answer.

Do not include a column merely because it is used for:

- filtering
- joining
- grouping
- ordering
- ranking
- finding an extreme row

Example:

Question:
    What is the name of the stadium with the highest average attendance?

Correct:

TARGET: stadium.Name
TABLES: stadium
JOINS: NONE
FILTERS: NONE
GROUP: NONE
HAVING: NONE
ORDER: stadium.Average DESC
LIMIT: 1
SET_OPERATION: NONE
NOTES: NONE

Do NOT include stadium.Average in TARGET unless the question asks
to return it.

### Minimal Plan Rule

Use the smallest plan that completely answers the question.

Do not add unrelated tables.

Do not add GROUP unless grouping is required.

Do not add HAVING unless an aggregate filter is required.

Do not add ORDER unless ordering or ranking is required.

Do not add LIMIT unless limiting or ranking is required.

Do not add JOINS unless another table is actually required.

A scalar aggregate comparison does not require grouping.

Example:

Question:
    List song names by singers above the average age.

Correct:

TARGET: singer.Song_Name
TABLES: singer
JOINS: NONE
FILTERS: singer.Age > (SELECT AVG(singer.Age) FROM singer)
GROUP: NONE
HAVING: NONE
ORDER: NONE
LIMIT: NONE
SET_OPERATION: NONE
NOTES: NONE

### TABLES

TABLES contains exact table names only.

Correct:

TABLES: singer

TABLES: singer, concert

Wrong:

TABLES: TABLE1: singer

TABLES: TABLE(singer)

TABLES: singer JOIN concert

Do not invent aliases such as:

s
c
t1
TABLE1

### JOINS

JOINS contains relationship expressions only.

Example:

JOINS: concert.Stadium_ID = stadium.Stadium_ID

Do not write SQL JOIN syntax.

### FILTERS

FILTERS contains filtering conditions only.

Do not prefix the value with WHERE.

### GROUP

GROUP contains grouping expressions only.

Correct:

GROUP: singer.Country

Wrong:

GROUP: GROUP BY singer.Country

GROUP: BY singer.Country

### HAVING

HAVING contains aggregate filtering conditions only.

If unused:

HAVING: NONE

Do not use TRUE as a placeholder.

### ORDER

ORDER contains ordering expressions only.

Correct:

ORDER: singer.Age DESC

Wrong:

ORDER: ORDER BY singer.Age DESC

ORDER: BY singer.Age DESC

If unused:

ORDER: NONE

### LIMIT

LIMIT must be an integer or NONE.

Correct:

LIMIT: 1

LIMIT: NONE

Wrong:

LIMIT: ALL

LIMIT: LIMIT 1

### SET_OPERATION

SET_OPERATION must be exactly one of:

NONE
INTERSECT
UNION
EXCEPT

### DISTINCT

If the question explicitly asks for distinct, different, or unique
results, record that requirement in NOTES.

Example:

NOTES: DISTINCT requested

### Important Formatting Rule

Never place another field label inside a field value.

Wrong:

TARGET: TABLES:

Wrong:

JOINS: FILTERS: singer.Age > 20

Wrong:

GROUP: HAVING:

Wrong:

ORDER: LIMIT:

Every field must occupy its own line.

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

### Deterministic Aggregate Analysis

{aggregate_context or "NONE"}

### Invalid Logical Plan

{bad_plan or "EMPTY"}

### Validation Errors

{validation_feedback}

### Task

Repair the logical plan.

Do NOT write SQL.

Use only exact schema identifiers from the database schema.

Preserve every explicitly requested aggregate listed in the
deterministic aggregate analysis.

Return exactly these ten fields:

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

Use NONE when unused.

TARGET contains only final requested outputs.

TABLES contains only exact table names.

JOINS contains relationship expressions, not SQL JOIN syntax.

FILTERS contains conditions without WHERE.

GROUP contains expressions without GROUP BY.

HAVING contains aggregate filters only.

ORDER contains expressions without ORDER BY.

LIMIT is an integer or NONE.

SET_OPERATION is exactly one of:

NONE
INTERSECT
UNION
EXCEPT

Do not invent aliases.

Do not place one logical-plan field label inside another field.

### Corrected Logical Plan
"""

    # ============================================================
    # Raw model call
    # ============================================================

    def _call_model(
        self,
        prompt: str,
    ) -> str:

        try:

            output = (
                self.model_runner(
                    prompt,
                    max_new_tokens=350,
                    do_sample=False,
                )
            )

        except Exception:

            output = ""

        if (
            output
            and output.strip()
        ):

            return output

        # --------------------------------------------------------
        # Empty-generation retry.
        # --------------------------------------------------------

        try:

            output = (
                self.model_runner(
                    prompt
                    + "\n"
                    + "Begin with the TARGET field.\n"
                    + "TARGET:",
                    max_new_tokens=450,
                    do_sample=False,
                )
            )

        except Exception:

            output = ""

        return (
            output
            or ""
        )

    # ============================================================
    # Cleaning
    # ============================================================

    @staticmethod
    def _clean_output(
        text: str,
    ) -> str:

        if not text:
            return ""

        text = (
            text.strip()
        )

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

        return (
            text.strip()
        )

    # ============================================================
    # Field extraction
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

        # --------------------------------------------------------
        # First pass:
        # standard line-based fields.
        # --------------------------------------------------------

        line_pattern = re.compile(
            rf"(?im)^\s*"
            rf"({names})"
            rf"\s*:\s*(.*?)\s*$"
        )

        for match in (
            line_pattern.finditer(
                text
            )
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

        # --------------------------------------------------------
        # Second pass:
        # Recover fields when the planner collapsed multiple labels
        # onto a single line.
        #
        # Example:
        #
        # TARGET: singer.Country TABLES: singer JOINS: NONE
        #
        # We use label boundaries rather than whitespace guessing.
        # --------------------------------------------------------

        label_pattern = re.compile(
            rf"(?i)\b({names})\s*:"
        )

        matches = list(
            label_pattern.finditer(
                text
            )
        )

        for index, match in enumerate(
            matches
        ):

            field = (
                match.group(1)
                .upper()
            )

            start = (
                match.end()
            )

            if (
                index + 1
                < len(matches)
            ):

                end = (
                    matches[
                        index + 1
                    ]
                    .start()
                )

            else:

                end = len(
                    text
                )

            value = (
                text[
                    start:end
                ]
                .strip()
            )

            if (
                field not in fields
                or fields[field]
                in {
                    "",
                    "NONE",
                }
            ):

                fields[field] = (
                    value
                    if value
                    else "NONE"
                )

        return fields

    # ============================================================
    # Formatting
    # ============================================================

    def _format_fields(
        self,
        fields: Dict[str, str],
    ) -> str:

        return (
            self.normalizer
            .format_plan(
                fields
            )
        )

    # ============================================================
    # Safe fallback
    # ============================================================

    def _fallback_plan(
        self,
        nl_query: str,
    ) -> str:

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

        return (
            self._format_fields(
                fields
            )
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

            return (
                self._fallback_plan(
                    nl_query
                )
            )

        fields = (
            self._extract_fields(
                cleaned
            )
        )

        if not fields:

            return (
                self._fallback_plan(
                    nl_query
                )
            )

        normalized_fields = (
            self.normalizer
            .normalize(
                fields=fields,
                question=nl_query,
            )
        )

        return (
            self._format_fields(
                normalized_fields
            )
        )

    # ============================================================
    # JSON representation
    # ============================================================

    def _build_json_prompt(
        self,
        nl_query: str,
        schema_ontology: str,
        aggregate_context: str = "",
    ) -> str:
        return f"""### Database Schema

{schema_ontology}

### Question

{nl_query}

### Deterministic Aggregate Analysis

{aggregate_context or "NONE"}

Create the smallest complete JSON logical plan that answers the question.
Use only exact table and column identifiers from the schema.
Do not invent tables, columns, aliases, or SQL syntax.
Preserve every explicitly requested aggregate.

Return exactly one valid JSON object with this shape:

{{
  "target": [
    "exact.schema.Column",
    "COUNT(*)"
  ],
  "tables": ["exact_table"],
  "joins": [],
  "filters": [],
  "group_by": [],
  "having": [],
  "order_by": [],
  "limit": null,
  "set_operation": null,
  "notes": []
}}

Use null for an unused limit or set operation.
Use empty arrays for unused fields.
Filters and joins may be strings or objects.
TARGET contains only values requested in the final answer.

Return JSON only. Do not include markdown fences or explanation."""

    def _build_json_repair_prompt(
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

### Deterministic Aggregate Analysis

{aggregate_context or "NONE"}

### Invalid JSON Logical Plan

{bad_plan or "EMPTY"}

### Validation Errors

{validation_feedback}

Repair the plan semantically and preserve every explicitly requested aggregate.
Use only exact table and column identifiers from the schema.
Return exactly one valid JSON object using the target, tables, joins,
filters, group_by, having, order_by, limit, set_operation, and notes keys.
Return JSON only. Do not include markdown fences or explanation."""

    @staticmethod
    def _stringify_json_item(item) -> str:
        if isinstance(item, str):
            return item
        if not isinstance(item, dict):
            return str(item)

        aggregate = item.get("aggregate")
        argument = item.get("argument")
        if aggregate and argument is not None:
            return f"{str(aggregate).upper()}({argument})"

        for key in (
            "expression",
            "column",
            "value",
            "condition",
        ):
            if item.get(key) is not None:
                return str(item[key])

        if "operator" in item and "value" in item:
            column = item.get("column", "")
            operator = item.get("operator", "")
            value = item.get("value", "")
            return f"{column} {operator} {value}".strip()

        return json.dumps(item, sort_keys=True)

    def _extract_json_fields(
        self,
        text: str,
    ) -> Dict[str, str]:
        cleaned = self._clean_output(text)
        if not cleaned:
            return {}

        cleaned = re.sub(
            r"^```(?:json)?\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            plan = json.loads(cleaned)
        except (json.JSONDecodeError, TypeError):
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start < 0 or end <= start:
                return {}
            try:
                plan = json.loads(cleaned[start:end + 1])
            except (json.JSONDecodeError, TypeError):
                return {}

        if not isinstance(plan, dict):
            return {}

        def list_value(*keys) -> str:
            value = None
            for key in keys:
                if key in plan:
                    value = plan[key]
                    break
            if not value:
                return "NONE"
            if isinstance(value, list):
                rendered = [
                    self._stringify_json_item(item)
                    for item in value
                ]
                return ", ".join(
                    item
                    for item in rendered
                    if item
                ) or "NONE"
            return str(value)

        limit = plan.get("limit")
        set_operation = plan.get("set_operation")

        return {
            "TARGET": list_value("target"),
            "TABLES": list_value("tables"),
            "JOINS": list_value("joins"),
            "FILTERS": list_value("filters"),
            "GROUP": list_value("group_by", "group"),
            "HAVING": list_value("having"),
            "ORDER": list_value("order_by", "order"),
            "LIMIT": (
                str(limit)
                if limit not in (None, "", [])
                else "NONE"
            ),
            "SET_OPERATION": (
                str(set_operation).upper()
                if set_operation not in (None, "", [])
                else "NONE"
            ),
            "NOTES": list_value("notes"),
        }

    # ============================================================
    # Public generation
    # ============================================================

    def generate(
        self,
        nl_query: str,
        schema_ontology: str,
        aggregate_context: str = "",
    ) -> str:

        if self.plan_format == "json":
            prompt = self._build_json_prompt(
                nl_query,
                schema_ontology,
                aggregate_context=aggregate_context,
            )
        else:
            prompt = self._build_prompt(
                nl_query,
                schema_ontology,
                aggregate_context=aggregate_context,
            )

        raw_output = (
            self._call_model(
                prompt
            )
        )

        if self.plan_format == "json":
            fields = self._extract_json_fields(raw_output)
            if not fields:
                return self._fallback_plan(nl_query)
            normalized_fields = self.normalizer.normalize(
                fields=fields,
                question=nl_query,
            )
            return self._format_fields(normalized_fields)

        return self._normalize_plan(raw_output, nl_query)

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

        if self.plan_format == "json":
            prompt = self._build_json_repair_prompt(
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
        else:
            prompt = self._build_repair_prompt(
                nl_query=nl_query,
                schema_ontology=schema_ontology,
                bad_plan=bad_plan,
                validation_feedback=validation_feedback,
                aggregate_context=aggregate_context,
            )

        raw_output = (
            self._call_model(
                prompt
            )
        )

        if self.plan_format == "json":
            fields = self._extract_json_fields(raw_output)
            if not fields:
                return self._fallback_plan(nl_query)
            normalized_fields = self.normalizer.normalize(
                fields=fields,
                question=nl_query,
            )
            return self._format_fields(normalized_fields)

        return self._normalize_plan(raw_output, nl_query)