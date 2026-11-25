import logging
from typing import Dict, Any, List, Optional

from .experiment_config import (
    ExperimentConfig,
    get_experiment,
)
from .schema_linker import SchemaLinker
from .schema_repair import DeterministicSchemaRepair
from .projection_enforcer import ProjectionEnforcer
from .semantic_repair import DeterministicSemanticRepair
from .trc_generator import TRCGenerator
from .trc_validator import TRCValidator
from .sql_synthesizer import SQLSynthesizer
from .verifier import SQLVerifier
from .plan_schema import PlanSchemaBuilder
from .aggregate_intent import AggregateIntentAnalyzer
from .plan_normalizer import PlanNormalizer
from .plan_enforcer import PlanEnforcer
from .semantic_plan_validator import SemanticPlanValidator

from ast_verifier import ASTVerifier


logger = logging.getLogger(
    __name__
)


class Text2SQLOrchestrator:
    """
    V9 Text-to-SQL pipeline.

    Architecture:

        NL question
            ↓
        schema grounding
            ↓
        logical plan
            ↓
        SQL generation
            ↓
        deterministic schema normalization
            ↓
        deterministic projection enforcement
            ↓
        deterministic semantic repair
            ↓
        SQLite verification
            ↓
        semantic verification
            ↓
        deterministic schema/semantic repair
            ↓
        LLM repair only when deterministic repair cannot safely solve
        the problem

    V9 adds deterministic-repair protection:
        a verified deterministic semantic rewrite cannot be silently
        replaced by a later LLM candidate that reintroduces the same
        semantic violation.
    """

    def __init__(
        self,
        model_runner,
        planner_runner=None,
        max_retries: int = 3,
        enable_semantic_verifier: bool = True,
        experiment="E",
    ):

        if isinstance(
            experiment,
            ExperimentConfig,
        ):
            self.experiment = experiment
        else:
            self.experiment = (
                get_experiment(
                    experiment
                )
            )

        self.schema_linker = (
            SchemaLinker()
        )

        self.plan_schema_builder = (
            PlanSchemaBuilder(
                self.schema_linker
            )
        )

        self.schema_repair = (
            DeterministicSchemaRepair(
                self.schema_linker
            )
        )

        self.projection_enforcer = (
            ProjectionEnforcer()
        )

        self.semantic_repair = (
            DeterministicSemanticRepair()
        )

        self.aggregate_intent = (
            AggregateIntentAnalyzer()
        )

        self.semantic_plan_validator = (
            SemanticPlanValidator(
                self.aggregate_intent
            )
        )

        self.plan_normalizer = (
            PlanNormalizer()
        )

        self.plan_enforcer = (
            PlanEnforcer(
                self.aggregate_intent
            )
        )

        # --------------------------------------------------------
        # V13.3:
        # Separate logical planning from SQL generation.
        # planner_runner:
        #     instruction-following planner
        # model_runner:
        #     SQLCoder SQL specialist
        # For backward compatibility, if no separate planner is
        # supplied, fall back to model_runner.
        # --------------------------------------------------------
        effective_planner_runner = (
            planner_runner
            if planner_runner is not None
            else model_runner
        )

        self.trc_generator = (
            TRCGenerator(
                effective_planner_runner,
                plan_format=self.experiment.plan_format,
            )
        )

        self.trc_validator = (
            TRCValidator(
                self.schema_linker
            )
        )

        self.sql_synthesizer = (
            SQLSynthesizer(
                model_runner
            )
        )

        self.verifier = (
            SQLVerifier(
                flag_empty_results=False
            )
        )

        self.ast_verifier = (
            ASTVerifier()
        )

        self.max_retries = (
            max_retries
        )

        self.enable_semantic_verifier = (
            enable_semantic_verifier
        )

    # ============================================================
    # Candidate normalization
    # ============================================================

    def _normalize_candidate(
        self,
        sql: str,
        db_path: str,
        plan: str,
        question: str,
    ) -> str:

        if not sql:
            return sql

        # --------------------------------------------------------
        # Schema normalization
        # --------------------------------------------------------

        sql = (
            self.schema_repair
            .normalize_before_verification(
                sql,
                db_path,
            )
        )

        # --------------------------------------------------------
        # Projection / DISTINCT normalization
        # --------------------------------------------------------

        sql = (
            self.projection_enforcer
            .enforce(
                sql=sql,
                plan=plan,
                question=question,
            )
        )

        return sql

    # ============================================================
    # Deterministic semantic repair
    # ============================================================

    def _apply_semantic_repair(
        self,
        sql: str,
        question: str,
        db_path: str,
        plan: str,
    ):
        """
        Apply exactly one deterministic semantic rewrite.

        Returns:
            repaired_sql,
            changed,
            reason
        """

        (
            repaired,
            changed,
            reason,
        ) = (
            self.semantic_repair
            .repair(
                question=question,
                sql=sql,
                db_path=db_path,
            )
        )

        if not changed:

            return (
                sql,
                False,
                None,
            )

        repaired = (
            self._normalize_candidate(
                repaired,
                db_path,
                plan,
                question,
            )
        )

        return (
            repaired,
            (
                repaired
                != sql
            ),
            reason,
        )

    # ============================================================
    # Deterministic semantic detector only
    # ============================================================

    def _deterministic_semantic_errors(
        self,
        sql: str,
        question: str,
        db_path: str,
    ) -> List[str]:
        """
        Run deterministic semantic checks.

        db_path is kept in this wrapper's interface because other
        semantic operations may need database context.

        The current semantic_repair.detect() interface only requires
        question and sql, so do NOT pass db_path into detect().
        """

        try:

            return (
                self.semantic_repair
                .detect(
                    question=question,
                    sql=sql,
                )
            )

        except Exception as exc:

            logger.warning(
                "Deterministic semantic detector error: %s",
                exc,
            )

            return []

    # ============================================================
    # Full semantic checking
    # ============================================================

    def _semantic_check(
        self,
        sql: str,
        question: str,
        db_path: str,
    ) -> List[str]:
        """
        Run deterministic semantic checks plus the AST verifier.
        IMPORTANT:
        db_path must be explicitly supplied by process_query().
        """

        errors = []

        # --------------------------------------------------------
        # Deterministic semantic checks
        # --------------------------------------------------------

        deterministic_errors = (
            self._deterministic_semantic_errors(
                sql,
                question,
                db_path,
            )
        )
        for error in deterministic_errors:
            if error not in errors:
                errors.append(
                    error
                )

        # --------------------------------------------------------
        # Existing AST verifier
        # --------------------------------------------------------

        if self.enable_semantic_verifier:
            try:
                ast_errors = (
                    self.ast_verifier
                    .detect_nl_ast_mismatch(
                        sql,
                        question,
                    )
                )
                for error in ast_errors:
                    if error not in errors:
                        errors.append(
                            error
                        )
            except Exception as exc:
                logger.warning(
                    "AST verifier internal error: %s",
                    exc,
                )

        return errors

    # ============================================================
    # Candidate verification helper
    # ============================================================

    def _runtime_verify(
        self,
        sql: str,
        db_path: str,
    ) -> Dict[str, Any]:

        if not sql:

            return {
                "is_valid": False,
                "error_type": "syntax",
                "error": "Empty SQL query.",
                "results": None,
            }

        return (
            self.verifier
            .verify(
                sql,
                db_path,
            )
        )

    # ============================================================
    # Protected deterministic candidate
    # ============================================================

    def _candidate_is_protectable(
        self,
        sql: str,
        question: str,
        db_path: str,
    ) -> bool:
        """
        A deterministic semantic rewrite is protectable when:

          1. it executes successfully, AND
          2. it no longer triggers the deterministic semantic
             detector.

        We intentionally do NOT require the broader AST verifier to
        be completely silent here, because v8 showed that a useful
        deterministic INTERSECT rewrite could be followed by an
        unrelated heuristic warning that caused the LLM to revert it.

        The candidate still goes through normal evaluation later.
        """

        verification = (
            self._runtime_verify(
                sql,
                db_path,
            )
        )

        if not verification[
            "is_valid"
        ]:

            return False

        deterministic_errors = (
            self._deterministic_semantic_errors(
                sql,
                question,
                db_path
            )
        )

        return (
            len(
                deterministic_errors
            )
            == 0
        )

    # ============================================================
    # LLM repair prompt
    # ============================================================

    def _build_repair_prompt(
        self,
        question: str,
        schema: str,
        plan: str,
        failed_sql: str,
        error_type: str,
        error_message: str,
        db_path: str,
    ) -> str:

        schema_analysis = ""

        if error_type == "schema":

            schema_analysis = (
                self.schema_linker
                .build_schema_error_context(
                    db_path=db_path,
                    sql=failed_sql,
                    error_message=(
                        error_message
                    ),
                )
            )

        return f"""### Task
Repair the failed SQLite query.

Make the smallest correction necessary.

### Question
{question}

### Logical Plan
{plan}

### Database Schema
{schema}

### Failed SQL
{failed_sql}

### Error Type
{error_type}

### Error / Semantic Feedback
{error_message}

### Schema Analysis
{schema_analysis or "None"}

### Rules
- TARGET is the exact final SELECT list when concrete.
- Do not add helper ranking aggregates to SELECT unless requested.
- Preserve requested projection order.
- Use only exact schema identifiers.
- "both A and B" means the same requested entity satisfies BOTH.
- Do not implement "both" using IN(A,B).
- Separate populations may require INTERSECT.
- Entity-level "does not have X" requires NOT EXISTS, NOT IN,
  EXCEPT, or an anti-join over entity IDs.
- Do not implement entity-level absence as related_value != X.
- Aggregate ranking over entities requires GROUP BY before
  ORDER BY COUNT/AVG/MAX/MIN/SUM.
- Remove unnecessary one-to-many joins.
- Do not undo an already-correct INTERSECT or anti-membership
  construction.
- Use SQLite syntax.
- Return SQL only.

### Corrected SQL
```sql
"""

    def _enforce_plan(
        self,
        plan: str,
        question: str,
    ):
        fields = (
            self.trc_validator
            .parse_plan(
                plan
            )
        )

        if not fields:
            return (
                plan,
                False,
                [],
            )

        (
            enforced_fields,
            changed,
            reasons,
        ) = (
            self.plan_enforcer
            .enforce(
                question=question,
                fields=fields,
            )
        )

        if not changed:
            return (
                plan,
                False,
                [],
            )

        enforced_plan = (
            self.plan_normalizer
            .format_plan(
                enforced_fields
            )
        )

        return (
            enforced_plan,
            True,
            reasons,
        )

    # ============================================================
    # Logical plan validation
    # ============================================================

    def _generate_validated_plan(
        self,
        nl_query: str,
        db_path: str,
        schema_ontology: Any,
        aggregate_context: str = "",
        max_plan_repairs: int = 2,
    ):
        """
        Generate a logical plan through:
            planner
              ↓
            deterministic normalization
              ↓
            deterministic plan enforcement
              ↓
            structural/schema validation
              ↓
            semantic coverage validation
              ↓
            planner repair only for unresolved failures

        Deterministic enforcement is applied both:
          1. after initial generation
          2. after every planner repair

        This prevents the planner from repeatedly dropping requirements
        that deterministic NL analysis already proved.
        """
        plan = (
            self.trc_generator
            .generate(
                nl_query,
                schema_ontology,
                aggregate_context=(
                    aggregate_context
                ),
            )
        )

        # ------------------------------------------------------------
        # Deterministic enforcement BEFORE validation.
        # ------------------------------------------------------------
        (
            plan,
            plan_enforced,
            enforcement_reasons,
        ) = (
            self._enforce_plan(
                plan=plan,
                question=nl_query,
            )
        )

        if plan_enforced:
            logger.warning(
                "Applied deterministic plan enforcement: %s",
                " | ".join(
                    enforcement_reasons
                ),
            )

        validation = (
            self.trc_validator
            .validate(
                plan,
                db_path,
                question=nl_query,
            )
        )

        fields = (
            self.trc_validator
            .parse_plan(
                plan
            )
        )

        semantic_validation = (
            self.semantic_plan_validator
            .validate(
                nl_query,
                fields,
            )
        )

        combined_errors = list(
            validation.errors
        )
        for error in semantic_validation.errors:
            if error not in combined_errors:
                combined_errors.append(
                    error
                )

        validation.errors = combined_errors
        validation.is_valid = (
            len(combined_errors) == 0
        )

        plan_repairs = 0

        if validation.is_valid:
            return (
                plan,
                validation,
                plan_repairs,
            )

        while (
            not validation.is_valid
            and plan_repairs < max_plan_repairs
        ):
            feedback = (
                self.trc_validator
                .feedback_text(
                    validation
                )
            )

            logger.warning(
                "Invalid logical plan. Repairing plan: %s",
                feedback.replace(
                    "\n",
                    " | ",
                ),
            )

            repaired_plan = (
                self.trc_generator
                .repair(
                    nl_query=nl_query,
                    schema_ontology=(
                        schema_ontology
                    ),
                    bad_plan=plan,
                    validation_feedback=(
                        feedback
                    ),
                    aggregate_context=(
                        aggregate_context
                    ),
                )
            )

            plan_repairs += 1

            if not repaired_plan:
                validation.errors = combined_errors
                validation.is_valid = False
                return (
                    plan,
                    validation,
                    plan_repairs,
                )

            if repaired_plan == plan:
                logger.warning(
                    "Logical-plan repair returned unchanged normalized plan."
                )
                validation.errors = combined_errors
                validation.is_valid = False
                return (
                    plan,
                    validation,
                    plan_repairs,
                )

            plan = repaired_plan

            (
                plan,
                plan_enforced,
                enforcement_reasons,
            ) = (
                self._enforce_plan(
                    plan=plan,
                    question=nl_query,
                )
            )

            if plan_enforced:
                logger.warning(
                    "Applied deterministic plan enforcement: %s",
                    " | ".join(
                        enforcement_reasons
                    ),
                )

            validation = (
                self.trc_validator
                .validate(
                    plan,
                    db_path,
                    question=nl_query,
                )
            )

            fields = (
                self.trc_validator
                .parse_plan(
                    plan
                )
            )

            semantic_validation = (
                self.semantic_plan_validator
                .validate(
                    nl_query,
                    fields,
                )
            )

            combined_errors = list(
                validation.errors
            )
            for error in semantic_validation.errors:
                if error not in combined_errors:
                    combined_errors.append(
                        error
                    )

            validation.errors = combined_errors
            validation.is_valid = (
                len(combined_errors) == 0
            )

        return (
            plan,
            validation,
            plan_repairs,
        )

    def _empty_plan_state(
        self,
    ):
        """
        Return a neutral plan state for configurations where the
        E-TRC planner is disabled.
        """

        class EmptyPlanValidation:
            is_valid = None
            errors = []

        return (
            "",
            EmptyPlanValidation(),
            0,
        )

    def _schema_for_experiment(
        self,
        nl_query: str,
        db_path: str,
    ) -> str:
        """
        Produce schema context according to the experiment.

        B-E use the project's question-aware schema extraction.
        A still receives schema information because SQLCoder requires
        a database schema, but the question-aware value/linking signal
        is removed by passing an empty question to the same extractor.
        This keeps serialization infrastructure constant while
        removing question-conditioned grounding.
        """

        if self.experiment.use_schema_grounding:
            return self.schema_linker.extract_schema(
                db_path,
                nl_query,
            )

        return self.schema_linker.extract_schema(
            db_path,
            "",
        )

    def _maybe_normalize_candidate(
        self,
        sql: str,
        db_path: str,
        trc_expression: str,
        nl_query: str,
    ) -> str:
        if not (
            self.experiment.use_projection_control
        ):
            return sql

        return self._normalize_candidate(
            sql,
            db_path,
            trc_expression,
            nl_query,
        )

    # ============================================================
    # Main processing
    # ============================================================

    def process_query(
        self,
        nl_query: str,
        db_path: str,
    ) -> Dict[str, Any]:

        # --------------------------------------------------------
        # 1. Schema grounding
        # --------------------------------------------------------

        schema_ontology = (
            self._schema_for_experiment(
                nl_query,
                db_path,
            )
        )

        # --------------------------------------------------------
        # 2. Generate + validate logical plan
        # --------------------------------------------------------

        if self.experiment.use_plan:
            # ----------------------------------------------------
            # Planner-specific schema.
            #
            # SQLCoder continues receiving schema_ontology.
            # The planner receives a compact exact schema catalog.
            # ----------------------------------------------------
            planner_schema = (
                self.plan_schema_builder
                .build(
                    db_path
                )
            )

            aggregate_context = (
                self.aggregate_intent
                .planner_context(
                    nl_query
                )
            )

            (
                trc_expression,
                trc_validation,
                plan_repairs,
            ) = (
                self._generate_validated_plan(
                    nl_query=nl_query,
                    db_path=db_path,
                    schema_ontology=planner_schema,
                    aggregate_context=aggregate_context,
                    max_plan_repairs=2,
                )
            )

            if trc_validation.is_valid:
                logger.info(
                    "Logical plan validated successfully."
                )
            else:
                logger.warning(
                    "Logical plan remains invalid after %d repair(s): %s",
                    plan_repairs,
                    self.trc_validator
                    .feedback_text(
                        trc_validation
                    )
                    .replace(
                        "\n",
                        " | ",
                    ),
                )
        else:
            (
                trc_expression,
                trc_validation,
                plan_repairs,
            ) = self._empty_plan_state()

        # --------------------------------------------------------
        # 3. Initial SQL generation
        # --------------------------------------------------------

        sql_candidate = (
            self.sql_synthesizer
            .synthesize(
                nl_query=nl_query,
                trc_expression=(
                    trc_expression
                ),
                schema_ontology=(
                    schema_ontology
                ),
                do_sample=False,
            )
        )

        # --------------------------------------------------------
        # 4. Normalize schema + projection
        # --------------------------------------------------------

        sql_candidate = (
            self._maybe_normalize_candidate(
                sql_candidate,
                db_path,
                trc_expression,
                nl_query,
            )
        )

        initial_sql = (
            sql_candidate
        )

        # --------------------------------------------------------
        # Metrics
        # --------------------------------------------------------

        schema_repairs = 0
        semantic_repairs = 0
        llm_repairs = 0
        repair_trace: List[Dict[str, Any]] = []

        last_error = None

        # --------------------------------------------------------
        # Protected deterministic candidate.
        #
        # If set, we do not allow an LLM repair to replace it with
        # a candidate that reintroduces its deterministic violation.
        # --------------------------------------------------------

        protected_sql: Optional[str] = None
        protected_reason: Optional[str] = None

        seen_sql = set()

        # --------------------------------------------------------
        # 5. Initial deterministic semantic repair
        # --------------------------------------------------------

        if (
            self.experiment
            .use_deterministic_semantic_repair
        ):
            (
                repaired_semantic_sql,
                semantic_changed,
                semantic_reason,
            ) = (
                self._apply_semantic_repair(
                    sql_candidate,
                    nl_query,
                    db_path,
                    trc_expression,
                )
            )

            if semantic_changed:

                logger.warning(
                    "Applied deterministic semantic repair: %s",
                    semantic_reason,
                )

                sql_candidate = (
                    repaired_semantic_sql
                )

                semantic_repairs += 1
                repair_trace.append(
                    {
                        "type": "deterministic_semantic",
                        "reason": semantic_reason,
                        "sql": sql_candidate,
                    }
                )

                # Protect immediately if it executes and the targeted
                # deterministic violation is gone.
                if self._candidate_is_protectable(
                    sql_candidate,
                    nl_query,
                    db_path,
                ):

                    protected_sql = (
                        sql_candidate
                    )

                    protected_reason = (
                        semantic_reason
                    )

                    logger.warning(
                        "Protected deterministic semantic repair: %s",
                        semantic_reason,
                    )

        # ========================================================
        # Verification / repair loop
        # ========================================================

        while True:

            if sql_candidate:

                seen_sql.add(
                    sql_candidate
                )

            # ====================================================
            # Runtime verification
            # ====================================================

            verification = (
                self._runtime_verify(
                    sql_candidate,
                    db_path,
                )
            )

            # ====================================================
            # Executable candidate
            # ====================================================

            if verification[
                "is_valid"
            ]:

                # ------------------------------------------------
                # Try one additional deterministic semantic repair
                # only when this experiment enables SQL-level
                # deterministic semantic repair.
                # ------------------------------------------------

                if (
                    self.experiment
                    .use_deterministic_semantic_repair
                ):
                    (
                        next_semantic_sql,
                        next_semantic_changed,
                        next_semantic_reason,
                    ) = (
                        self._apply_semantic_repair(
                            sql_candidate,
                            nl_query,
                            db_path,
                            trc_expression,
                        )
                    )

                    if (
                        next_semantic_changed
                        and next_semantic_sql
                        and next_semantic_sql
                        not in seen_sql
                    ):

                        logger.warning(
                            "Applied deterministic semantic repair: %s",
                            next_semantic_reason,
                        )

                        sql_candidate = (
                            next_semantic_sql
                        )

                        semantic_repairs += 1
                        repair_trace.append(
                            {
                                "type": "deterministic_semantic",
                                "reason": next_semantic_reason,
                                "sql": sql_candidate,
                            }
                        )

                        if self._candidate_is_protectable(
                            sql_candidate,
                            nl_query,
                            db_path,
                        ):

                            protected_sql = (
                                sql_candidate
                            )

                            protected_reason = (
                                next_semantic_reason
                            )

                            logger.warning(
                                "Protected deterministic semantic repair: %s",
                                next_semantic_reason,
                            )

                        continue

                # ------------------------------------------------
                # If this is a protected deterministic candidate,
                # and its deterministic violation is gone, do not
                # let unrelated heuristic feedback force it back
                # into the original bad form.
                # ------------------------------------------------

                if (
                    protected_sql
                    and sql_candidate
                    == protected_sql
                    and self._candidate_is_protectable(
                        sql_candidate,
                        nl_query,
                        db_path,
                    )
                ):

                    rows = (
                        verification.get(
                            "results",
                            [],
                        )
                    )

                    return {
                        "status": "success",
                        "sql": sql_candidate,
                        "initial_sql": initial_sql,
                        "repair_trace": repair_trace,
                        "trc": trc_expression,
                        "trc_valid": (
                            trc_validation.is_valid
                        ),
                        "trc_errors": (
                            trc_validation.errors
                        ),
                        "plan_repairs": (
                            plan_repairs
                        ),
                        "attempts": (
                            1
                            + schema_repairs
                            + semantic_repairs
                            + llm_repairs
                        ),
                        "repairs": (
                            llm_repairs
                        ),
                        "deterministic_repairs": (
                            schema_repairs
                            + semantic_repairs
                        ),
                        "schema_repairs": (
                            schema_repairs
                        ),
                        "semantic_repairs": (
                            semantic_repairs
                        ),
                        "protected_repair": (
                            protected_reason
                        ),
                        "experiment": (
                            self.experiment.key
                        ),
                        "experiment_name": (
                            self.experiment.name
                        ),
                        "error": None,
                        "row_count": (
                            len(rows)
                            if isinstance(
                                rows,
                                list,
                            )
                            else None
                        ),
                    }

                # ------------------------------------------------
                # Normal semantic verification
                # ------------------------------------------------

                semantic_errors = (
                    self._semantic_check(
                        sql_candidate,
                        nl_query,
                        db_path,
                    )
                )

                if not semantic_errors:

                    rows = (
                        verification.get(
                            "results",
                            [],
                        )
                    )

                    return {
                        "status": "success",
                        "sql": sql_candidate,
                        "initial_sql": initial_sql,
                        "repair_trace": repair_trace,
                        "trc": trc_expression,
                        "trc_valid": (
                            trc_validation.is_valid
                        ),
                        "trc_errors": (
                            trc_validation.errors
                        ),
                        "plan_repairs": (
                            plan_repairs
                        ),
                        "attempts": (
                            1
                            + schema_repairs
                            + semantic_repairs
                            + llm_repairs
                        ),
                        "repairs": (
                            llm_repairs
                        ),
                        "deterministic_repairs": (
                            schema_repairs
                            + semantic_repairs
                        ),
                        "schema_repairs": (
                            schema_repairs
                        ),
                        "semantic_repairs": (
                            semantic_repairs
                        ),
                        "protected_repair": (
                            protected_reason
                        ),
                        "experiment": (
                            self.experiment.key
                        ),
                        "experiment_name": (
                            self.experiment.name
                        ),
                        "error": None,
                        "row_count": (
                            len(rows)
                            if isinstance(
                                rows,
                                list,
                            )
                            else None
                        ),
                    }

                error_type = (
                    "semantic"
                )

                error_message = (
                    semantic_errors[0]
                )

                last_error = (
                    error_message
                )

                logger.warning(
                    "semantic mismatch: %s",
                    error_message,
                )

            # ====================================================
            # Runtime-invalid candidate
            # ====================================================

            else:

                error_type = (
                    verification.get(
                        "error_type",
                        "execution",
                    )
                )

                error_message = (
                    verification.get(
                        "error",
                        "Unknown SQLite error.",
                    )
                )

                last_error = (
                    error_message
                )

                logger.warning(
                    "%s error: %s",
                    error_type,
                    error_message,
                )

                # ------------------------------------------------
                # A. Deterministic schema repair
                # ------------------------------------------------

                if (
                    error_type == "schema"
                    and self.experiment
                    .use_deterministic_schema_repair
                ):

                    (
                        repaired_sql,
                        changed,
                    ) = (
                        self.schema_repair
                        .repair_after_schema_error(
                            sql=sql_candidate,
                            db_path=db_path,
                            error_message=(
                                error_message
                            ),
                            question=nl_query,
                        )
                    )

                    if changed:

                        repaired_sql = (
                            self._maybe_normalize_candidate(
                                repaired_sql,
                                db_path,
                                trc_expression,
                                nl_query,
                            )
                        )

                        if (
                            repaired_sql
                            and repaired_sql
                            not in seen_sql
                        ):

                            logger.warning(
                                "Applied deterministic schema repair."
                            )

                            sql_candidate = (
                                repaired_sql
                            )

                            schema_repairs += 1
                            repair_trace.append(
                                {
                                    "type": "deterministic_schema",
                                    "reason": (
                                        "SQLite schema error resolved "
                                        "using database schema evidence"
                                    ),
                                    "sql": sql_candidate,
                                }
                            )

                            continue

                # ------------------------------------------------
                # B. Deterministic semantic/runtime repair
                # ------------------------------------------------

                if (
                    self.experiment
                    .use_deterministic_semantic_repair
                ):
                    (
                        repaired_semantic_sql,
                        semantic_changed,
                        semantic_reason,
                    ) = (
                        self._apply_semantic_repair(
                            sql_candidate,
                            nl_query,
                            db_path,
                            trc_expression,
                        )
                    )

                    if (
                        semantic_changed
                        and repaired_semantic_sql
                        and repaired_semantic_sql
                        not in seen_sql
                    ):

                        logger.warning(
                            "Applied deterministic semantic repair: %s",
                            semantic_reason,
                        )

                        sql_candidate = (
                            repaired_semantic_sql
                        )

                        semantic_repairs += 1
                        repair_trace.append(
                            {
                                "type": "deterministic_semantic",
                                "reason": semantic_reason,
                                "sql": sql_candidate,
                            }
                        )

                        if self._candidate_is_protectable(
                            sql_candidate,
                            nl_query,
                            db_path,
                        ):

                            protected_sql = (
                                sql_candidate
                            )

                            protected_reason = (
                                semantic_reason
                            )

                            logger.warning(
                                "Protected deterministic semantic repair: %s",
                                semantic_reason,
                            )

                        continue

            # ====================================================
            # LLM repair budget
            # ====================================================

            if not (
                self.experiment
                .use_llm_repair
            ):
                break

            if (
                llm_repairs
                >= self.max_retries
            ):

                break

            # ====================================================
            # LLM repair fallback
            # ====================================================

            repair_prompt = (
                self._build_repair_prompt(
                    question=nl_query,
                    schema=schema_ontology,
                    plan=trc_expression,
                    failed_sql=sql_candidate,
                    error_type=error_type,
                    error_message=(
                        error_message
                    ),
                    db_path=db_path,
                )
            )

            llm_candidate = (
                self.sql_synthesizer
                .repair(
                    bad_sql=sql_candidate,
                    error_feedback=(
                        error_message
                    ),
                    schema_ontology=(
                        schema_ontology
                    ),
                    repair_prompt=(
                        repair_prompt
                    ),
                    trc_expression=(
                        trc_expression
                    ),
                    do_sample=False,
                )
            )

            llm_candidate = (
                self._maybe_normalize_candidate(
                    llm_candidate,
                    db_path,
                    trc_expression,
                    nl_query,
                )
            )

            llm_repairs += 1

            if not llm_candidate:

                logger.warning(
                    "LLM repair returned empty SQL."
                )

                # Keep protected deterministic SQL if available.
                if protected_sql:

                    sql_candidate = (
                        protected_sql
                    )

                continue

            # ----------------------------------------------------
            # V9 protection:
            #
            # If we have a valid deterministic candidate and the
            # LLM candidate reintroduces a deterministic semantic
            # violation, reject the LLM candidate.
            # ----------------------------------------------------

            if protected_sql:

                protected_errors = (
                    self._deterministic_semantic_errors(
                        protected_sql,
                        nl_query,
                        db_path,
                    )
                )

                llm_errors = (
                    self._deterministic_semantic_errors(
                        llm_candidate,
                        nl_query,
                        db_path,
                    )
                )

                if (
                    not protected_errors
                    and llm_errors
                ):

                    logger.warning(
                        "Rejected LLM repair because it "
                        "reintroduced a deterministic semantic violation."
                    )

                    sql_candidate = (
                        protected_sql
                    )

                    continue

            if (
                llm_candidate
                == sql_candidate
            ):

                logger.warning(
                    "LLM repair returned unchanged SQL."
                )

            llm_changed = (
                llm_candidate
                != sql_candidate
            )

            if llm_changed:
                repair_trace.append(
                    {
                        "type": "llm",
                        "reason": (
                            "Bounded LLM fallback "
                            "generated a new SQL candidate"
                        ),
                        "sql": llm_candidate,
                    }
                )

            sql_candidate = (
                llm_candidate
            )

        # ========================================================
        # Final fallback
        # ========================================================

        # If repair budget was exhausted but a protected
        # deterministic candidate exists and still executes, prefer
        # it over a later degraded LLM candidate.
        if protected_sql:

            protected_verification = (
                self._runtime_verify(
                    protected_sql,
                    db_path,
                )
            )

            if (
                protected_verification[
                    "is_valid"
                ]
                and not self._deterministic_semantic_errors(
                    protected_sql,
                    nl_query,
                    db_path,
                )
            ):

                rows = (
                    protected_verification.get(
                        "results",
                        [],
                    )
                )

                return {
                    "status": "success",
                    "sql": protected_sql,
                    "initial_sql": initial_sql,
                    "repair_trace": repair_trace,
                    "trc": trc_expression,
                    "trc_valid": (
                        trc_validation.is_valid
                    ),
                    "trc_errors": (
                        trc_validation.errors
                    ),
                    "plan_repairs": (
                        plan_repairs
                    ),
                    "attempts": (
                        1
                        + schema_repairs
                        + semantic_repairs
                        + llm_repairs
                    ),
                    "repairs": (
                        llm_repairs
                    ),
                    "deterministic_repairs": (
                        schema_repairs
                        + semantic_repairs
                    ),
                    "schema_repairs": (
                        schema_repairs
                    ),
                    "semantic_repairs": (
                        semantic_repairs
                    ),
                    "protected_repair": (
                        protected_reason
                    ),
                    "experiment": (
                        self.experiment.key
                    ),
                    "experiment_name": (
                        self.experiment.name
                    ),
                    "error": None,
                    "row_count": (
                        len(rows)
                        if isinstance(
                            rows,
                            list,
                        )
                        else None
                    ),
                }

        return {
            "status": "failed",
            "sql": sql_candidate,
            "initial_sql": initial_sql,
            "repair_trace": repair_trace,
            "trc": trc_expression,
            "trc_valid": (
                trc_validation.is_valid
            ),
            "trc_errors": (
                trc_validation.errors
            ),
            "plan_repairs": (
                plan_repairs
            ),
            "attempts": (
                1
                + schema_repairs
                + semantic_repairs
                + llm_repairs
            ),
            "repairs": (
                llm_repairs
            ),
            "deterministic_repairs": (
                schema_repairs
                + semantic_repairs
            ),
            "schema_repairs": (
                schema_repairs
            ),
            "semantic_repairs": (
                semantic_repairs
            ),
            "protected_repair": (
                protected_reason
            ),
            "experiment": (
                self.experiment.key
            ),
            "experiment_name": (
                self.experiment.name
            ),
            "error": (
                last_error
                or "Repair budget exhausted."
            ),
        }