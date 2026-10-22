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

            # Check if query projects aggregate summary calculations (e.g., AVG, SUM)
            has_summary_agg = bool(parsed_ast.find(exp.Avg)) or bool(parsed_ast.find(exp.Sum))
            agg_count = len(list(parsed_ast.find_all(exp.AggFunc)))

            # Heuristic 1: Entity extremums ('youngest', 'oldest', 'highest') require ORDER BY + LIMIT 1
            # (Skip if the query is projecting summary aggregate statistics like AVG or multiple aggregations)
            extremum_keywords = ["youngest", "oldest", "highest", "lowest", "most", "least", "top 1"]
            if any(kw in nl_lower for kw in extremum_keywords) and not has_summary_agg and agg_count <= 1:
                has_limit = bool(parsed_ast.find(exp.Limit))
                has_order = bool(parsed_ast.find(exp.Order))
                if not (has_limit or has_order):
                    mismatches.append(
                        "SEMANTIC MISMATCH: Extremum question targeting an entity requires 'ORDER BY ... LIMIT 1' rather than scalar subquery filtering."
                    )

            # Heuristic 2: Disjunctive requests ('either ... or ...') often require UNION
            if "either" in nl_lower and "or" in nl_lower:
                has_union = bool(parsed_ast.find(exp.Union))
                if not has_union:
                    mismatches.append(
                        "SEMANTIC MISMATCH: Question with 'either...or' condition typically requires a UNION operation to combine result sets."
                    )

            # Heuristic 3: Per-category requests ('for each', 'by each', 'per') require GROUP BY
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