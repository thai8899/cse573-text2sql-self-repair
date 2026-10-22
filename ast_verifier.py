import sqlglot
from sqlglot import exp
from typing import Tuple, Dict, Any, List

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

    def detect_silent_semantic_mismatch(self, pred_sql: str, gold_sql: str, nl_query: str) -> List[str]:
        """
        Detects structural mismatches when queries execute with 200 OK but produce incorrect logic.
        """
        warnings = []
        try:
            pred_ast = sqlglot.parse_one(pred_sql, read=self.dialect)
            gold_ast = sqlglot.parse_one(gold_sql, read=self.dialect)

            # Check 1: Missing UNION Clause (Disjunctive queries)
            has_union_gold = bool(gold_ast.find(exp.Union))
            has_union_pred = bool(pred_ast.find(exp.Union))
            if has_union_gold and not has_union_pred:
                warnings.append("MISSING_UNION: Question requires disjunctive set operation (UNION).")

            # Check 2: Missing LIMIT / ORDER BY (Extremum queries)
            has_limit_gold = bool(gold_ast.find(exp.Limit))
            has_limit_pred = bool(pred_ast.find(exp.Limit))
            if has_limit_gold and not has_limit_pred:
                warnings.append("MISSING_LIMIT: Question requires top-N ordering (ORDER BY ... LIMIT).")

            # Check 3: Missing GROUP BY with Aggregates
            has_group_gold = bool(gold_ast.find(exp.Group))
            has_group_pred = bool(pred_ast.find(exp.Group))
            if has_group_gold and not has_group_pred:
                warnings.append("MISSING_GROUP_BY: Question requires grouping over aggregate categories.")

        except Exception as e:
            warnings.append(f"AST_PARSING_ERROR: {str(e)}")

        return warnings


if __name__ == "__main__":
    # Test AST Verifier on Query 1034 Failure Sample
    verifier = ASTVerifier()
    
    pred_1034 = "SELECT p.property_name FROM Properties p JOIN Ref_Feature_Types r ON p.feature_id = r.feature_type_code WHERE r.feature_type_name IN ('House', 'Apartment') AND p.room_count > 1;"
    gold_1034 = "SELECT property_name FROM Properties WHERE property_type_code = 'House' UNION SELECT property_name FROM Properties WHERE property_type_code = 'Apartment' AND room_count > 1;"
    nl_q = "What are the names of properties that are either houses or apartments with more than 1 room?"

    em_status = verifier.compute_exact_match(pred_1034, gold_1034)
    mismatches = verifier.detect_silent_semantic_mismatch(pred_1034, gold_1034, nl_q)

    print(f"Exact Match (EM): {em_status}")
    print(f"Detected Mismatches: {mismatches}")