#!/usr/bin/env python3

"""
Interactive final demo for the failure-aware Text-to-SQL project.

Final architecture:
    Question
        ->
    Question-aware schema grounding
        ->
    SQLCoder-7B-2
        ->
    SQLite verification
        ->
    Deterministic repair
        ->
    Bounded LLM fallback

The final production/demo configuration intentionally does not use
the separate logical planner (E_NO_PLAN).
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from run_eval import EvaluationHFRunner
from sql_p_work.orchestrator import Text2SQLOrchestrator


# ================================================================
# Configuration
# ================================================================

SQL_MODEL = "defog/sqlcoder-7b-2"

SPIDER_DB_ROOT = Path(
    "spider/database"
)


# ================================================================
# Curated demonstrations
# ================================================================

DEMOS = {
    "1": {
        "title": (
            "First-pass success"
        ),
        "description": (
            "A straightforward aggregate query that should "
            "execute correctly without repair."
        ),
        "database": "concert_singer",
        "question": (
            "What is the average and maximum capacities "
            "for all stadiums?"
        ),
    },

    "2": {
        "title": (
            "Deterministic schema repair"
        ),
        "description": (
            "The model hallucinates a table named 'station'. "
            "SQLite rejects it, and the deterministic schema "
            "repair resolves the request to the real stadium table."
        ),
        "database": "concert_singer",
        "question": (
            "What are the locations and names of all stations "
            "with capacity between 5000 and 10000?"
        ),
    },

    "3": {
        "title": (
            "Deterministic semantic repair"
        ),
        "description": (
            "The question describes two different singer "
            "populations. The semantic repair recognizes that "
            "the requested countries must occur in both result "
            "sets and constructs an INTERSECT."
        ),
        "database": "concert_singer",
        "question": (
            "Show countries where a singer above age 40 "
            "and a singer below 30 are from."
        ),
    },

    "4": {
        "title": (
            "Bounded LLM fallback"
        ),
        "description": (
            "This case demonstrates the bounded LLM fallback "
            "path. The semantic verifier flags entity-level "
            "absence, deterministic repair does not resolve it, "
            "and SQLCoder receives up to three constrained repair "
            "attempts. In this example, the final SQL executes "
            "correctly, although the verifier does not formally "
            "accept it before exhausting the repair budget."
        ),
        "database": "concert_singer",
        "question": (
            "What are the names of the stadiums "
            "without any concerts?"
        ),
    },
}


# ================================================================
# Formatting helpers
# ================================================================

def divider(
    char: str = "=",
    width: int = 72,
) -> None:

    print(
        char * width
    )


def section(
    title: str,
) -> None:

    print()

    print(
        title
    )

    print(
        "-" * len(title)
    )


def format_repair_type(
    repair_type: str,
) -> str:

    labels = {
        "deterministic_schema": (
            "DETERMINISTIC SCHEMA REPAIR"
        ),
        "deterministic_semantic": (
            "DETERMINISTIC SEMANTIC REPAIR"
        ),
        "llm": (
            "BOUNDED LLM FALLBACK"
        ),
    }

    return labels.get(
        repair_type,
        repair_type.upper(),
    )


# ================================================================
# Database helpers
# ================================================================

def database_path(
    database: str,
) -> Path:

    return (
        SPIDER_DB_ROOT
        / database
        / f"{database}.sqlite"
    )


def execute_final_sql(
    db_path: Path,
    sql: str,
) -> tuple[
    Optional[List[Any]],
    Optional[str],
]:

    if not sql:

        return (
            None,
            "No SQL was returned.",
        )

    try:

        connection = sqlite3.connect(
            str(
                db_path
            )
        )

        cursor = (
            connection.cursor()
        )

        cursor.execute(
            sql
        )

        rows = (
            cursor.fetchall()
        )

        connection.close()

        return (
            rows,
            None,
        )

    except Exception as exc:

        return (
            None,
            str(
                exc
            ),
        )


# ================================================================
# Demo rendering
# ================================================================

def show_result(
    result: Dict[str, Any],
    db_path: Path,
) -> None:

    initial_sql = (
        result.get(
            "initial_sql"
        )
        or ""
    )

    final_sql = (
        result.get(
            "sql"
        )
        or ""
    )

    repair_trace = (
        result.get(
            "repair_trace"
        )
        or []
    )

    section(
        "INITIAL SQL"
    )

    print(
        initial_sql
        if initial_sql
        else "(none)"
    )

    section(
        "REPAIR TRACE"
    )

    if not repair_trace:

        print(
            "No repair was required."
        )

    else:

        for index, step in enumerate(
            repair_trace,
            start=1,
        ):

            repair_type = (
                step.get(
                    "type",
                    "unknown",
                )
            )

            reason = (
                step.get(
                    "reason",
                    ""
                )
            )

            repaired_sql = (
                step.get(
                    "sql",
                    ""
                )
            )

            print(
                (
                    f"[{index}] "
                    f"{format_repair_type(repair_type)}"
                )
            )

            if reason:

                print(
                    f"Reason: {reason}"
                )

            if repaired_sql:

                print(
                    "Candidate SQL:"
                )

                print(
                    repaired_sql
                )

            print()

    section(
        "FINAL SQL"
    )

    print(
        final_sql
        if final_sql
        else "(none)"
    )

    rows, error = (
        execute_final_sql(
            db_path,
            final_sql,
        )
    )

    section(
        "FINAL EXECUTION"
    )

    if error:

        print(
            "FAILED"
        )

        print(
            f"SQLite error: {error}"
        )

    else:

        print(
            "SUCCESS"
        )

        print(
            (
                f"Rows returned: "
                f"{len(rows)}"
            )
        )

        if rows:

            print()

            print(
                "Result preview:"
            )

            for row in rows[:10]:

                print(
                    f"  {row}"
                )

            if len(rows) > 10:

                print(
                    (
                        f"  ... "
                        f"{len(rows) - 10} "
                        f"more row(s)"
                    )
                )

    section(
        "PIPELINE SUMMARY"
    )

    print(
        (
            "Pipeline status: "
            f"{result.get('status')}"
        )
    )

    print(
        (
            "Final SQL executable: "
            f"{'YES' if error is None else 'NO'}"
        )
    )

    if (
        result.get("status") != "success"
        and error is None
    ):
        print(
            (
                "Note: SQL executes successfully, "
                "but the pipeline did not formally "
                "accept it before the repair budget "
                "was exhausted."
            )
        )

    print(
        "Architecture: E_NO_PLAN"
    )

    print(
        (
            "Schema repairs: "
            f"{result.get('schema_repairs', 0)}"
        )
    )

    print(
        (
            "Semantic repairs: "
            f"{result.get('semantic_repairs', 0)}"
        )
    )

    print(
        (
            "Deterministic repairs: "
            f"{result.get('deterministic_repairs', 0)}"
        )
    )

    print(
        (
            "LLM repair attempts: "
            f"{result.get('repairs', 0)}"
        )
    )


# ================================================================
# Pipeline
# ================================================================

def build_pipeline():

    divider()

    print(
        "FAILURE-AWARE TEXT-TO-SQL"
    )

    print(
        "Loading SQLCoder-7B-2..."
    )

    divider()

    runner = (
        EvaluationHFRunner(
            SQL_MODEL
        )
    )

    orchestrator = (
        Text2SQLOrchestrator(
            model_runner=runner,
            planner_runner=None,
            max_retries=3,
            experiment="E_NO_PLAN",
        )
    )

    return orchestrator


def run_question(
    orchestrator,
    database: str,
    question: str,
    title: Optional[str] = None,
    description: Optional[str] = None,
) -> None:

    db_path = (
        database_path(
            database
        )
    )

    divider()

    if title:

        print(
            title.upper()
        )

    else:

        print(
            "CUSTOM QUERY"
        )

    divider()

    if description:

        print()

        print(
            description
        )

    section(
        "DATABASE"
    )

    print(
        database
    )

    section(
        "QUESTION"
    )

    print(
        question
    )

    if not db_path.exists():

        section(
            "ERROR"
        )

        print(
            (
                "Database not found: "
                f"{db_path}"
            )
        )

        return

    section(
        "PIPELINE"
    )

    print(
        (
            "Schema grounding -> "
            "SQLCoder -> "
            "SQLite verification -> "
            "deterministic repair -> "
            "bounded LLM fallback"
        )
    )

    print()

    print(
        "Running..."
    )

    result = (
        orchestrator.process_query(
            question,
            str(
                db_path
            ),
        )
    )

    show_result(
        result,
        db_path,
    )

    print()

    divider()


# ================================================================
# Interactive menu
# ================================================================

def print_menu() -> None:

    print()

    divider()

    print(
        "FINAL PROJECT DEMO"
    )

    print(
        "Final architecture: E_NO_PLAN"
    )

    print(
        (
            "Full Spider dev execution accuracy: "
            "61.90% (640 / 1,034)"
        )
    )

    divider()

    print()

    for key, demo in DEMOS.items():

        print(
            (
                f"[{key}] "
                f"{demo['title']}"
            )
        )

    print(
        "[5] Custom question"
    )

    print(
        "[q] Quit"
    )

    print()


def run_custom(
    orchestrator,
) -> None:

    print()

    print(
        "Available Spider database name:"
    )

    print(
        (
            "Example: concert_singer, "
            "pets_1, car_1"
        )
    )

    database = (
        input(
            "Database: "
        )
        .strip()
    )

    if not database:

        print(
            "Database cannot be empty."
        )

        return

    question = (
        input(
            "Question: "
        )
        .strip()
    )

    if not question:

        print(
            "Question cannot be empty."
        )

        return

    run_question(
        orchestrator,
        database,
        question,
    )


def main() -> int:

    orchestrator = (
        build_pipeline()
    )

    while True:

        print_menu()

        choice = (
            input(
                "Selection: "
            )
            .strip()
            .lower()
        )

        if choice == "q":

            print(
                "Demo complete."
            )

            return 0

        if choice == "5":

            run_custom(
                orchestrator
            )

            continue

        demo = (
            DEMOS.get(
                choice
            )
        )

        if demo is None:

            print(
                "Invalid selection."
            )

            continue

        run_question(
            orchestrator=orchestrator,
            database=demo[
                "database"
            ],
            question=demo[
                "question"
            ],
            title=demo[
                "title"
            ],
            description=demo[
                "description"
            ],
        )


if __name__ == "__main__":

    try:
        sys.exit(
            main()
        )
    except KeyboardInterrupt:
        print(
            "\n\nDemo stopped by user."
        )
        sys.exit(0)
