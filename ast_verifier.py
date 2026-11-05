import re
from typing import List, Optional, Tuple

import sqlglot
from sqlglot import exp


class ASTVerifier:
    """Conservative NL-vs-SQL semantic verifier.

    Only flags high-confidence contradictions. It deliberately avoids requiring
    one particular SQL formulation when multiple equivalent forms are valid.
    """

    def __init__(self, dialect: str = "sqlite"):
        self.dialect = dialect

    def _parse(self, sql_str: str) -> Optional[exp.Expression]:
        try:
            return sqlglot.parse_one(sql_str, read=self.dialect)
        except Exception:
            return None

    def normalize_ast(self, sql_str: str) -> str:
        parsed = self._parse(sql_str)
        if parsed is None:
            return sql_str.strip().rstrip(";")
        return parsed.sql(dialect=self.dialect, normalize=True, identify=False)

    def compute_exact_match(self, pred_sql: str, gold_sql: str) -> bool:
        """Lightweight normalized-AST equality, not Spider official EM."""
        try:
            return self.normalize_ast(pred_sql).lower() == self.normalize_ast(gold_sql).lower()
        except Exception:
            return False

    @staticmethod
    def _column_key(column: exp.Column) -> str:
        return (column.name or column.sql()).lower()

    @staticmethod
    def _literal_value(node: exp.Expression) -> Optional[str]:
        if isinstance(node, exp.Literal):
            return str(node.this)
        return None

    def _extract_comparison(self, node: exp.Expression) -> Optional[Tuple[str, str, str]]:
        operators = {
            exp.LT: "<", exp.LTE: "<=", exp.GT: ">", exp.GTE: ">=",
            exp.EQ: "=", exp.NEQ: "!=",
        }
        reverse = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "=": "=", "!=": "!="}

        for klass, symbol in operators.items():
            if not isinstance(node, klass):
                continue
            left, right = node.this, node.expression
            if isinstance(left, exp.Column):
                value = self._literal_value(right)
                if value is not None:
                    return self._column_key(left), symbol, value
            if isinstance(right, exp.Column):
                value = self._literal_value(left)
                if value is not None:
                    return self._column_key(right), reverse[symbol], value
        return None

    @staticmethod
    def _number(value: str) -> Optional[float]:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _has_contradictory_and(self, parsed: exp.Expression) -> bool:
        where = parsed.find(exp.Where)
        if where is None:
            return False

        for and_expr in where.find_all(exp.And):
            comparisons = []
            for node in and_expr.walk():
                item = self._extract_comparison(node)
                if item:
                    comparisons.append(item)

            by_column = {}
            for column, operator, value in comparisons:
                by_column.setdefault(column, []).append((operator, value))

            for constraints in by_column.values():
                lowers, uppers, equals = [], [], []
                for operator, value in constraints:
                    num = self._number(value)
                    if operator == "=":
                        equals.append(num if num is not None else value.lower())
                    if num is None:
                        continue
                    if operator in (">", ">="):
                        lowers.append((num, operator))
                    elif operator in ("<", "<="):
                        uppers.append((num, operator))

                if len(set(equals)) > 1:
                    return True

                if lowers and uppers:
                    lo = max(v for v, _ in lowers)
                    hi = min(v for v, _ in uppers)
                    if lo > hi:
                        return True
                    if lo == hi:
                        strict_lo = any(v == lo and op == ">" for v, op in lowers)
                        strict_hi = any(v == hi and op == "<" for v, op in uppers)
                        if strict_lo or strict_hi:
                            return True
        return False

    @staticmethod
    def _shared_population_question(nl: str) -> bool:
        patterns = [
            r"\bshared by\b", r"\bin common\b", r"\bcommon to\b",
            r"\bshared .* before .* and .* after\b",
            r"\bshared .* after .* and .* before\b",
        ]
        return any(re.search(pattern, nl) for pattern in patterns)

    @staticmethod
    def _per_group_aggregation_question(nl: str) -> bool:
        aggregates = ("how many", "number of", "count", "average", "avg", "maximum", "minimum", "sum", "total")
        groups = (r"\bfor each\b", r"\bin each\b", r"\bfor every\b", r"\bgrouped by\b")
        return any(a in nl for a in aggregates) and any(re.search(g, nl) for g in groups)

    def detect_nl_ast_mismatch(self, pred_sql: str, nl_query: str) -> List[str]:
        mismatches: List[str] = []
        nl = " ".join(nl_query.lower().split())
        parsed = self._parse(pred_sql)

        # Parsing errors belong to SQLite/runtime verification, not semantic repair.
        if parsed is None:
            return []

        # High-confidence set/population contradiction.
        if self._shared_population_question(nl) and self._has_contradictory_and(parsed):
            if parsed.find(exp.Intersect) is None:
                mismatches.append(
                    "SEMANTIC MISMATCH: The SQL applies mutually exclusive conditions to one row, "
                    "but the question asks for values shared by two different populations. Build the "
                    "populations separately and compute their common values (for example with INTERSECT "
                    "or an equivalent grouped/subquery formulation)."
                )

        # Per-group aggregate: only flag when SQL aggregates but has no grouping.
        if self._per_group_aggregation_question(nl):
            has_aggregate = any(True for _ in parsed.find_all(exp.AggFunc))
            has_group = parsed.find(exp.Group) is not None
            if has_aggregate and not has_group:
                mismatches.append(
                    "SEMANTIC MISMATCH: The question requests a separate aggregate for each category/entity, "
                    "but the SQL aggregates all rows together. Add the appropriate grouping key."
                )

        # Alternatives can be OR, IN, or UNION. Do not force UNION specifically.
        if "either" in nl and " or " in nl:
            if not (parsed.find(exp.Or) or parsed.find(exp.In) or parsed.find(exp.Union)):
                mismatches.append(
                    "SEMANTIC MISMATCH: The question specifies alternatives ('either ... or ...'), but the SQL "
                    "does not contain an OR, IN, UNION, or equivalent alternative-condition structure."
                )

        # Absence/negation should have an anti-query structure.
        negative_phrases = (
            "does not have", "do not have", "without any", "without a",
            "not have any", "did not have", "never had",
        )
        if any(p in nl for p in negative_phrases):
            sql_lower = pred_sql.lower()
            has_negative = any((
                parsed.find(exp.Not) is not None,
                parsed.find(exp.Except) is not None,
                "not exists" in sql_lower,
                " not in " in sql_lower,
                "left join" in sql_lower and " is null" in sql_lower,
            ))
            if not has_negative:
                mismatches.append(
                    "SEMANTIC MISMATCH: The question asks for absence/negation, but the SQL does not appear "
                    "to use an anti-join, NOT EXISTS, NOT IN, EXCEPT, or equivalent negative condition."
                )

        return mismatches
