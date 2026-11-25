from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class ExperimentConfig:
    """
    Controlled component configuration for final Spider ablations.

    IMPORTANT:
    All modes use:
      - the same SQLCoder model
      - the same Spider examples
      - greedy decoding
      - the same evaluator

    Only architectural components are switched on/off.
    """

    key: str
    name: str

    # Question-aware schema extraction/linking.
    use_schema_grounding: bool

    # Qwen E-TRC logical planner.
    use_plan: bool

    # Projection/schema normalization after SQL generation.
    use_projection_control: bool

    # Deterministic schema repair after SQLite schema errors.
    use_deterministic_schema_repair: bool

    # Deterministic semantic repair.
    use_deterministic_semantic_repair: bool

    # SQLCoder repair fallback.
    use_llm_repair: bool

    # Logical-plan representation: "text" or "json".
    plan_format: str = "text"


EXPERIMENTS: Dict[str, ExperimentConfig] = {

    # ------------------------------------------------------------
    # A — single-shot SQLCoder baseline
    #
    # SQLCoder still receives the database schema.
    # What is disabled is our question-aware grounding enhancement.
    # ------------------------------------------------------------

    "A": ExperimentConfig(
        key="A",
        name="Single-shot SQLCoder",
        use_schema_grounding=False,
        use_plan=False,
        use_projection_control=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
    ),

    # ------------------------------------------------------------
    # B — question-aware schema grounding
    # ------------------------------------------------------------

    "B": ExperimentConfig(
        key="B",
        name="+ Schema grounding",
        use_schema_grounding=True,
        use_plan=False,
        use_projection_control=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
    ),

    # ------------------------------------------------------------
    # C — schema + logical planning, no SQL repair
    # ------------------------------------------------------------

    "C": ExperimentConfig(
        key="C",
        name="+ E-TRC planning",
        use_schema_grounding=True,
        use_plan=True,
        use_projection_control=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
    ),

    # ------------------------------------------------------------
    # D — deterministic failure-aware pipeline
    # ------------------------------------------------------------

    "D": ExperimentConfig(
        key="D",
        name="+ Deterministic repair",
        use_schema_grounding=True,
        use_plan=True,
        use_projection_control=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=False,
    ),

    # ------------------------------------------------------------
    # E — full proposed pipeline
    # ------------------------------------------------------------

    "E": ExperimentConfig(
        key="E",
        name="Full pipeline",
        use_schema_grounding=True,
        use_plan=True,
        use_projection_control=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=True,
    ),

    # ------------------------------------------------------------
    # E - plan
    #
    # Full repair architecture without Qwen logical planning.
    # ------------------------------------------------------------

    "E_NO_PLAN": ExperimentConfig(
        key="E_NO_PLAN",
        name="Full pipeline - plan",
        use_schema_grounding=True,
        use_plan=False,
        use_projection_control=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=True,
    ),

    # ------------------------------------------------------------
    # C_JSON — JSON representation, no repair ablation
    # ------------------------------------------------------------
    "C_JSON": ExperimentConfig(
        key="C_JSON",
        name="+ JSON planning",
        use_schema_grounding=True,
        use_plan=True,
        use_projection_control=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
        plan_format="json",
    ),

    # ------------------------------------------------------------
    # E_JSON — full repair pipeline with JSON planning
    # ------------------------------------------------------------
    "E_JSON": ExperimentConfig(
        key="E_JSON",
        name="Full pipeline - JSON plan",
        use_schema_grounding=True,
        use_plan=True,
        use_projection_control=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=True,
        plan_format="json",
    ),
}


def get_experiment(
    key: str,
) -> ExperimentConfig:

    normalized = (
        str(key)
        .strip()
        .upper()
        .replace("-", "_")
    )

    aliases = {
        "E_NOPLAN": "E_NO_PLAN",
        "E_NO_PLAN": "E_NO_PLAN",
        "NO_PLAN": "E_NO_PLAN",
        "CJSON": "C_JSON",
        "C_JSON": "C_JSON",
        "EJSON": "E_JSON",
        "E_JSON": "E_JSON",
    }

    normalized = aliases.get(
        normalized,
        normalized,
    )

    if normalized not in EXPERIMENTS:

        valid = ", ".join(
            EXPERIMENTS.keys()
        )

        raise ValueError(
            (
                f"Unknown experiment '{key}'. "
                f"Valid experiments: {valid}"
            )
        )

    return EXPERIMENTS[
        normalized
    ]