import sqlglot
from sqlglot import exp
from typing import List

class ASTVerifier:
    def __init__(self, dialect: str = "sqlite"):
        self.dialect = dialect

    def normalize_ast(self, sql_str: str) -> str:
        """
        Parses and standardizes SQL query syntax into canonical AST representation.
        """
        try:
            parsed = sqlglot.parse_one(sql_str, read=self.dialect)
            return parsed.sql(dialect=self.dialect, normalize=True, identify=False)
        except Exception:
            return sql_str.strip().rstrip(";")

    def compute_exact_match(self, pred_sql: str, gold_sql: str) -> bool:
        """
        Calculates Exact Match (EM) metric by comparing AST structure equivalence.
        """
        try:
            norm_pred = self.normalize_ast(pred_sql)
            norm_gold = self.normalize_ast(gold_sql)
            return norm_pred.lower() == norm_gold.lower()
        except Exception:
            return False

    def detect_nl_ast_mismatch(self, pred_sql: str, nl_query: str) -> List[str]:
        """
        Standalone heuristic check during inference matching NL intent against SQL AST structure.
        """
        mismatches = []
        nl_lower = nl_query.lower()

        try:
            parsed_ast = sqlglot.parse_one(pred_sql, read=self.dialect)
            if not parsed_ast:
                return ["AST_PARSE_FAILURE: Could not parse SQL structure."]

            # Check 1: Missing INTERSECT / Impossible AND conditions
            intersect_keywords = ["shared by", "both", "in common", "common to", "belonging to both"]
            has_intersect = bool(parsed_ast.find(exp.Intersect))

            # Inspect WHERE clause for duplicate column binary operations under an AND expression
            where_clause = parsed_ast.find(exp.Where)
            has_impossible_and = False
            if where_clause:
                for and_expr in where_clause.find_all(exp.And):
                    cols = [c.sql().lower() for c in and_expr.find_all(exp.Column)]
                    # Duplicate columns in a single AND clause signal impossible single-row constraints
                    if len(cols) > 1 and len(cols) != len(set(cols)):
                        has_impossible_and = True
                        break

            if (any(kw in nl_lower for kw in intersect_keywords) or has_impossible_and) and not has_intersect:
                mismatches.append(
                    "SEMANTIC MISMATCH: Question requires set INTERSECT. A single row cannot satisfy mutually exclusive 'AND' conditions on the same column (e.g. birth_year < 1945 AND birth_year > 1955). Split into two subqueries using INTERSECT."
                )

            # Check 2: Extremums ('youngest', 'oldest', 'highest') require ORDER BY + LIMIT 1
            has_summary_agg = bool(parsed_ast.find(exp.Avg)) or bool(parsed_ast.find(exp.Sum))
            agg_count = len(list(parsed_ast.find_all(exp.AggFunc)))

            extremum_keywords = ["youngest", "oldest", "highest", "lowest", "most", "least", "top 1"]
            if any(kw in nl_lower for kw in extremum_keywords) and not has_summary_agg and agg_count <= 1:
                has_limit = bool(parsed_ast.find(exp.Limit))
                has_order = bool(parsed_ast.find(exp.Order))
                if not (has_limit or has_order):
                    mismatches.append(
                        "SEMANTIC MISMATCH: Extremum question targeting an entity requires 'ORDER BY ... LIMIT 1' rather than scalar subquery filtering."
                    )

            # Check 3: Disjunctive requests ('either ... or ...') require UNION
            if "either" in nl_lower and "or" in nl_lower:
                has_union = bool(parsed_ast.find(exp.Union))
                if not has_union:
                    mismatches.append(
                        "SEMANTIC MISMATCH: Question with 'either...or' condition requires a UNION operation (e.g. SELECT ... WHERE cond1 UNION SELECT ... WHERE cond2)."
                    )

            # Check 4: Per-category requests ('for each', 'by each', 'per') require GROUP BY
            group_keywords = ["for each", "in each", "by each", "per "]
            if any(kw in nl_lower for kw in group_keywords):
                has_group = bool(parsed_ast.find(exp.Group))
                if not has_group:
                    mismatches.append(
                        "SEMANTIC MISMATCH: Aggregation question specifying 'for each' or 'by each' requires a GROUP BY clause."
                    )

        except Exception as e:
            mismatches.append(f"AST_PARSING_ERROR: {str(e)}")

        return mismatches