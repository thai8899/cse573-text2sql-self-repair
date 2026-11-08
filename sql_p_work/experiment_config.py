from dataclasses import dataclass


@dataclass(frozen=True)
class ExperimentConfig:
    name: str

    use_schema_grounding: bool = True
    use_plan: bool = True
    use_plan_validation: bool = True

    use_projection_enforcement: bool = True

    use_deterministic_schema_repair: bool = True
    use_deterministic_semantic_repair: bool = True

    use_llm_repair: bool = True


EXPERIMENTS = {
    "A": ExperimentConfig(
        name="A_single_shot",
        use_schema_grounding=False,
        use_plan=False,
        use_plan_validation=False,
        use_projection_enforcement=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
    ),

    "B": ExperimentConfig(
        name="B_schema",
        use_schema_grounding=True,
        use_plan=False,
        use_plan_validation=False,
        use_projection_enforcement=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
    ),

    "C": ExperimentConfig(
        name="C_plan",
        use_schema_grounding=True,
        use_plan=True,
        use_plan_validation=True,
        use_projection_enforcement=False,
        use_deterministic_schema_repair=False,
        use_deterministic_semantic_repair=False,
        use_llm_repair=False,
    ),

    "D": ExperimentConfig(
        name="D_deterministic",
        use_schema_grounding=True,
        use_plan=True,
        use_plan_validation=True,
        use_projection_enforcement=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=False,
    ),

    "E": ExperimentConfig(
        name="E_full",
        use_schema_grounding=True,
        use_plan=True,
        use_plan_validation=True,
        use_projection_enforcement=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=True,
    ),

    "E_NO_PLAN": ExperimentConfig(
        name="E_no_plan",
        use_schema_grounding=True,
        use_plan=False,
        use_plan_validation=False,
        use_projection_enforcement=True,
        use_deterministic_schema_repair=True,
        use_deterministic_semantic_repair=True,
        use_llm_repair=True,
    ),
}