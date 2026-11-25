#!/usr/bin/env python3
"""Summarize one or more run_eval.py logs.

Two jobs:

1. Aggregate the final summary blocks of several chunk logs by summing raw
   counts (never by averaging percentages), and check that the chunk ranges
   do not overlap.
2. Count per-question outcomes and failure categories from the per-question
   records, and (when the log also captured stderr warnings) the deterministic
   repair reasons and LLM-repair events.

Usage:
    python scripts/analyze_log.py logs/E_NO_PLAN_*.log
    python scripts/analyze_log.py --csv out.csv logs/E_JSON_full.log

Capture stderr when running evaluations (``2>&1 | tee ...``) so that repair
warnings such as "Applied deterministic semantic repair: <reason>" are kept.
"""

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

SUMMARY_FIELDS = {
    "Evaluated Queries": "evaluated",
    "Execution Matches": "matches",
    "First-Pass Successes": "first_pass",
    "Repaired Successes": "repaired",
    "Deterministic Repair Successes": "deterministic_repair_successes",
    "LLM Repair Successes": "llm_repair_successes",
    "Empty Predictions": "empty_predictions",
    "Runtime Failures": "runtime_failures",
    "Column Width Mismatches": "width_mismatches",
    "Missing DBs Skipped": "missing_dbs",
    "Valid Final Plans": "valid_final_plans",
    "Queries with Plan Repair": "queries_with_plan_repair",
    "Invalid Final Plans": "invalid_final_plans",
}

RANGE_RE = re.compile(r"Sample Range:\s*(\d+)\.\.(\d+)")
RECORD_RE = re.compile(r"^\[(\d+)/(\d+)\] Database: (\S+)", re.M)
RESULT_RE = re.compile(r"--> Result: (SUCCESS|FAILED)(?: \((.*)\))?")
PATH_RE = re.compile(r"Repair path: plan=(\d+), deterministic=(\d+), llm=(\d+)")
WIDTH_TAG = "DEBUG COLUMN WIDTH MISMATCH"
QUESTION_RE = re.compile(r"^Question: (.*)$", re.M)
SEM_RE = re.compile(r"Applied deterministic semantic repair: (\w+)")


def parse_summary(text):
    values = {}
    block = text[text.rfind("Evaluation Benchmark Complete"):]
    for label, key in SUMMARY_FIELDS.items():
        match = re.search(rf"{re.escape(label)}:\s*([0-9]+|N/A)", block)
        if match and match.group(1) != "N/A":
            values[key] = int(match.group(1))
    return values


def reconstruct_from_records(records):
    """Recompute summary counters from per-question records.

    Mirrors the counter logic in run_eval.evaluate_spider():
      * first-pass: SUCCESS with deterministic == 0 and llm == 0
        (a "Repair path" line is printed only when a counter is non-zero;
        plan repairs alone do not make a success "repaired")
      * repaired: SUCCESS with deterministic > 0 or llm > 0
      * runtime failure: pipeline exception or prediction execution error
      * width mismatch: a "DEBUG COLUMN WIDTH MISMATCH" line
    Plan validity is not printed per question and cannot be reconstructed.
    """
    c = Counter()
    for rec in records:
        c["evaluated"] += 1
        det, llm = rec["det"], rec["llm"]
        if rec["outcome"] == "SUCCESS":
            c["matches"] += 1
            if det == 0 and llm == 0:
                c["first_pass"] += 1
            else:
                c["repaired"] += 1
                if det > 0:
                    c["deterministic_repair_successes"] += 1
                if llm > 0:
                    c["llm_repair_successes"] += 1
                # LLM-only "repair" in which every call returned the same
                # (or empty) SQL: the final SQL is the first-pass SQL.
                if det == 0 and llm > 0 and rec["unchanged"] >= llm:
                    c["repaired_without_sql_change"] += 1
        else:
            reason = rec["reason"] or ""
            if reason.startswith("Prediction execution error") or reason.startswith("Pipeline exception"):
                c["runtime_failures"] += 1
            if reason.startswith("Empty SQL"):
                c["empty_predictions"] += 1
        if rec["width"]:
            c["width_mismatches"] += 1
    return c


def failure_category(reason):
    if reason is None:
        return "match"
    if reason.startswith("Prediction execution error:"):
        detail = reason.split(":", 1)[1].strip().lower()
        if "no such table" in detail:
            return "runtime: no such table"
        if "no such column" in detail:
            return "runtime: no such column"
        if "ambiguous column" in detail:
            return "runtime: ambiguous column"
        if "syntax error" in detail or "incomplete input" in detail:
            return "runtime: syntax"
        if "misuse of aggregate" in detail:
            return "runtime: aggregate misuse"
        return "runtime: other"
    if reason.startswith("Output column count mismatch"):
        return "wrong number of output columns"
    if reason.startswith("Mismatch in query result set"):
        return "executes, wrong result"
    if reason.startswith("Empty SQL"):
        return "empty prediction"
    if reason.startswith("Pipeline exception"):
        return "pipeline exception"
    if reason.startswith("Gold query execution error"):
        return "gold query error"
    return "other: " + reason[:40]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--csv", type=Path, help="write per-question records")
    parser.add_argument("--reference", type=Path,
                        help="a complete 1,034-question log; checks that every record's "
                             "(db_id, question) matches the reference at the same dev index")
    args = parser.parse_args()

    totals = Counter()
    ranges = []
    categories = Counter()
    repair_reasons = Counter()
    llm_unchanged = 0
    rows = []
    per_file = []
    indexed_questions = []

    for path in args.logs:
        text = path.read_text(errors="replace")
        summary = parse_summary(text)
        totals.update(summary)
        rng = RANGE_RE.search(text)
        range_start = int(rng.group(1)) if rng else 0
        file_records = []
        starts = [m.start() for m in RECORD_RE.finditer(text)] + [len(text)]
        for i, match in enumerate(RECORD_RE.finditer(text)):
            body = text[match.start():starts[i + 1]]
            result = RESULT_RE.search(body)
            if not result:
                continue
            reason = result.group(2) if result.group(1) == "FAILED" else None
            category = failure_category(reason)
            categories[category] += 1
            reasons = SEM_RE.findall(body)
            repair_reasons.update(reasons)
            llm_unchanged += body.count("LLM repair returned unchanged SQL")
            path_match = PATH_RE.search(body)
            file_records.append({
                "outcome": result.group(1),
                "reason": reason,
                "det": int(path_match.group(2)) if path_match else 0,
                "llm": int(path_match.group(3)) if path_match else 0,
                "width": WIDTH_TAG in body,
                "unchanged": body.count("LLM repair returned unchanged SQL")
                             + body.count("LLM repair returned empty SQL"),
                "position": int(match.group(1)),
                "db_id": match.group(3),
                "question": QUESTION_RE.search(body).group(1).strip()
                            if QUESTION_RE.search(body) else "",
            })
            rows.append({
                "log": path.name,
                "position": match.group(1),
                "db_id": match.group(3),
                "outcome": result.group(1),
                "category": category,
                "plan_repairs": path_match.group(1) if path_match else "",
                "deterministic_repairs": path_match.group(2) if path_match else "",
                "llm_repairs": path_match.group(3) if path_match else "",
                "semantic_repair_reasons": ";".join(reasons),
            })

        if file_records:
            first = range_start + file_records[0]["position"] - 1
            last = range_start + file_records[-1]["position"] - 1
            note = "" if rng else " (no Sample Range line; inferred from record numbers, start 0)"
            ranges.append((first, last, path.name + note))
            for rec in file_records:
                indexed_questions.append((range_start + rec["position"] - 1,
                                          rec["db_id"], rec["question"], path.name))
        rebuilt = reconstruct_from_records(file_records)
        per_file.append((path.name, summary, rebuilt))

    print("== Per-file: printed summary vs. reconstruction from per-question records ==")
    keys = ["evaluated", "matches", "first_pass", "repaired",
            "deterministic_repair_successes", "llm_repair_successes",
            "runtime_failures", "width_mismatches"]
    extra_keys = ["repaired_without_sql_change"]
    for name, summary, rebuilt in per_file:
        print(f"  {name}")
        for key in keys:
            printed = summary.get(key, "-")
            flag = "" if printed == "-" or printed == rebuilt.get(key, 0) else "   <-- DIFFERS"
            print(f"    {key:32s} summary={printed!s:>6}  records={rebuilt.get(key, 0):>6}{flag}")
        for key in ("valid_final_plans", "queries_with_plan_repair", "invalid_final_plans"):
            if key in summary:
                print(f"    {key:32s} summary={summary[key]:>6}  records=   n/a")
        if not summary:
            print("    (no final summary block: interrupted run; use the record counts)")
    combined = Counter()
    for _, summary, rebuilt in per_file:
        combined.update(rebuilt)
    print("\n== Combined reconstruction from per-question records (all files) ==")
    for key in keys + extra_keys:
        print(f"  {key:32s} {combined.get(key, 0)}")
    if combined.get("evaluated"):
        print(f"  execution_accuracy               {100 * combined['matches'] / combined['evaluated']:.2f}%")
        print(f"  det + llm - repaired (overlap)   "
              f"{combined['deterministic_repair_successes'] + combined['llm_repair_successes'] - combined['repaired']}")
    print()
    print("== Summary blocks (summed raw counts; files without a summary contribute nothing) ==")
    for key in SUMMARY_FIELDS.values():
        if key in totals:
            print(f"  {key:32s} {totals[key]}")
    if totals.get("evaluated"):
        n = totals["evaluated"]
        print(f"  execution_accuracy               {100 * totals['matches'] / n:.2f}%  "
              f"({totals['matches']}/{n})")
        if "first_pass" in totals and "repaired" in totals:
            ok = totals["first_pass"] + totals["repaired"] == totals["matches"]
            print(f"  first_pass + repaired == matches: {ok}")

    if ranges:
        print("\n== Sample ranges ==")
        covered = []
        for start, end, name in sorted(ranges):
            print(f"  {start:5d}..{end:<5d} {name}")
            covered.extend(range(start, end + 1))
        dup = len(covered) - len(set(covered))
        print(f"  covered={len(set(covered))} duplicates={dup}")

    if args.reference:
        ref_text = args.reference.read_text(errors="replace")
        ref = {}
        for m in RECORD_RE.finditer(ref_text):
            q = QUESTION_RE.search(ref_text, m.end())
            ref[int(m.group(1)) - 1] = (m.group(3), q.group(1).strip() if q else "")
        bad = [(i, f) for i, db, q, f in indexed_questions if ref.get(i) != (db, q)]
        print(f"\n== Question alignment vs {args.reference.name}: "
              f"{len(indexed_questions) - len(bad)} match, {len(bad)} differ ==")
        for i, f in bad[:10]:
            print(f"  index {i} in {f}")

    print("\n== Per-question outcome categories ==")
    for category, count in categories.most_common():
        print(f"  {count:5d}  {category}")
    if repair_reasons:
        print("\n== Deterministic semantic repair reasons (from captured warnings) ==")
        for reason, count in repair_reasons.most_common():
            print(f"  {count:5d}  {reason}")
    print(f"\nLLM repair calls that returned unchanged SQL (captured warnings): {llm_unchanged}")

    if args.csv:
        with open(args.csv, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()) if rows else ["log"])
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
