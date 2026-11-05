from typing import Any, Dict, List


class PlanSchemaBuilder:
    """
    Build a compact schema representation specifically for the
    logical planner.

    The planner should see exact schema identifiers rather than a
    large prose ontology.

    Example:

        TABLE singer
          singer.Singer_ID [PK]
          singer.Name
          singer.Country
          singer.Song_Name
          singer.Song_release_year
          singer.Age

        TABLE concert
          concert.concert_ID [PK]
          concert.concert_Name
          ...

        RELATIONSHIPS
          concert.Stadium_ID -> stadium.Stadium_ID

    This representation gives the planner a constrained vocabulary.
    """

    def __init__(
        self,
        schema_linker,
    ):
        self.schema_linker = schema_linker

    # ============================================================
    # Helpers
    # ============================================================

    @staticmethod
    def _column_line(
        table: str,
        column: Dict[str, Any],
    ) -> str:

        name = column["name"]

        annotations = []

        if column.get("pk"):
            annotations.append(
                "PK"
            )

        column_type = (
            column.get(
                "type"
            )
        )

        if column_type:
            annotations.append(
                column_type
            )

        suffix = ""

        if annotations:

            suffix = (
                " ["
                + ", ".join(
                    annotations
                )
                + "]"
            )

        return (
            f"  {table}.{name}"
            f"{suffix}"
        )

    # ============================================================
    # Build
    # ============================================================

    def build(
        self,
        db_path: str,
    ) -> str:

        schema = (
            self.schema_linker
            .get_schema(
                db_path
            )
        )

        lines: List[str] = []

        lines.append(
            "EXACT DATABASE SCHEMA"
        )

        lines.append(
            "====================="
        )

        lines.append("")

        # --------------------------------------------------------
        # Tables and columns
        # --------------------------------------------------------

        for table in schema:

            lines.append(
                f"TABLE {table}"
            )

            for column in (
                schema[table]
                .get(
                    "columns",
                    []
                )
            ):

                lines.append(
                    self._column_line(
                        table,
                        column,
                    )
                )

            lines.append("")

        # --------------------------------------------------------
        # Foreign keys
        # --------------------------------------------------------

        relationships = []

        for table in schema:

            for foreign_key in (
                schema[table]
                .get(
                    "foreign_keys",
                    []
                )
            ):

                from_column = (
                    foreign_key.get(
                        "from_column"
                    )
                )

                to_table = (
                    foreign_key.get(
                        "to_table"
                    )
                )

                to_column = (
                    foreign_key.get(
                        "to_column"
                    )
                )

                if (
                    from_column
                    and to_table
                    and to_column
                ):

                    relationships.append(
                        (
                            f"{table}."
                            f"{from_column}"
                            f" -> "
                            f"{to_table}."
                            f"{to_column}"
                        )
                    )

        lines.append(
            "RELATIONSHIPS"
        )

        lines.append(
            "============="
        )

        if relationships:

            for relationship in relationships:

                lines.append(
                    relationship
                )

        else:

            lines.append(
                "NONE"
            )

        return "\n".join(
            lines
        )