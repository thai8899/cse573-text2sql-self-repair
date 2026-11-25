#!/usr/bin/env python3
"""Consistency checks for the tracked result summaries in results/.

These checks do not rerun any experiment. They verify that the reported
summary counts are arithmetically consistent with each other:

  * execution_accuracy == 100 * matches / evaluated (rounded to 2 dp)
  * first_pass + repaired == matches  (unique successes)
  * deterministic + llm >= repaired   (the two repair categories may overlap)
  * deterministic, llm <= repaired
  * valid + invalid plans == evaluated (planner modes)
  * E_NO_PLAN chunks cover 0..1033 exactly once
  * when results/raw_logs/ is present: every CSV count equals the count
    printed in the raw log's summary block AND the count rebuilt from the
    log's per-question records (E_NO_PLAN: summed over the four chunks,
    including the interrupted first chunk, which has no summary block)

Usage:
    python scripts/verify_results.py
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"

failures = []


def check(condition, message):
    status = "ok  " if condition else "FAIL"
    print(f"[{status}] {message}")
    if not condition:
        failures.append(message)


def as_int(value):
    return int(value) if value not in ("", None) else None


def verify_rows(path, matches_key, first_key, repaired_key):
    with open(path, newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        mode = row["mode"]
        n = int(row["evaluated"])
        matches = int(row[matches_key])
        first = int(row[first_key])
        repaired = int(row[repaired_key])
        det = int(row["deterministic_repair_successes"])
        llm = int(row["llm_repair_successes"])
        acc = float(row["execution_accuracy"])

        check(round(100 * matches / n, 2) == acc,
              f"{path.name}:{mode} accuracy {acc} == 100*{matches}/{n}")
        check(first + repaired == matches,
              f"{path.name}:{mode} first_pass {first} + repaired {repaired} == {matches}")
        check(det <= repaired and llm <= repaired,
              f"{path.name}:{mode} each repair category <= unique repaired")
        check(det + llm >= repaired,
              f"{path.name}:{mode} det {det} + llm {llm} >= repaired {repaired} "
              f"(overlap = {det + llm - repaired})")

        valid = as_int(row.get("valid_final_plans"))
        invalid = as_int(row.get("invalid_final_plans"))
        if valid is not None and invalid is not None:
            check(valid + invalid == n,
                  f"{path.name}:{mode} valid {valid} + invalid {invalid} plans == {n}")
    return rows


RAW = RESULTS / "raw_logs"
LOG_FOR_100 = {m: f"final_100_{m}.log" for m in
               ("A", "B", "C", "C_JSON", "D", "E", "E_JSON", "E_NO_PLAN")}
CHUNKS = ["final_E_NO_PLAN_000_546.log", "final_E_NO_PLAN_547_746.log",
          "final_E_NO_PLAN_747_946.log", "final_E_NO_PLAN_947_1033.log"]

# CSV column -> analyze_log counter name
FIELD_MAP_100 = {
    "evaluated": "evaluated", "execution_matches": "matches",
    "first_pass_successes": "first_pass", "repaired_successes": "repaired",
    "deterministic_repair_successes": "deterministic_repair_successes",
    "llm_repair_successes": "llm_repair_successes",
    "runtime_failures": "runtime_failures",
    "column_width_mismatches": "width_mismatches",
    "valid_final_plans": "valid_final_plans",
    "queries_with_plan_repair": "queries_with_plan_repair",
    "invalid_final_plans": "invalid_final_plans",
}
FIELD_MAP_FULL = {
    "evaluated": "evaluated", "matches": "matches", "first_pass": "first_pass",
    "repaired": "repaired",
    "deterministic_repair_successes": "deterministic_repair_successes",
    "llm_repair_successes": "llm_repair_successes",
    "runtime_failures": "runtime_failures", "width_mismatches": "width_mismatches",
    "valid_final_plans": "valid_final_plans",
    "queries_with_plan_repair": "queries_with_plan_repair",
    "invalid_final_plans": "invalid_final_plans",
}
RECORD_KEYS = {"evaluated", "matches", "first_pass", "repaired",
               "deterministic_repair_successes", "llm_repair_successes",
               "runtime_failures", "width_mismatches"}


def load_analyzer():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "analyze_log", ROOT / "scripts" / "analyze_log.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def log_counts(analyzer, names):
    """Return (summed summary counts, summed record reconstruction)."""
    from collections import Counter
    summary_total, record_total = Counter(), Counter()
    for name in names:
        text = (RAW / name).read_text(errors="replace")
        summary_total.update(analyzer.parse_summary(text))
        records = []
        bodies = list(analyzer.RECORD_RE.finditer(text))
        for i, match in enumerate(bodies):
            end = bodies[i + 1].start() if i + 1 < len(bodies) else len(text)
            body = text[match.start():end]
            result = analyzer.RESULT_RE.search(body)
            if not result:
                continue  # interrupted final record
            path = analyzer.PATH_RE.search(body)
            records.append({
                "outcome": result.group(1),
                "reason": result.group(2) if result.group(1) == "FAILED" else None,
                "det": int(path.group(2)) if path else 0,
                "llm": int(path.group(3)) if path else 0,
                "width": analyzer.WIDTH_TAG in body,
                "unchanged": body.count("LLM repair returned unchanged SQL")
                             + body.count("LLM repair returned empty SQL"),
            })
        record_total.update(analyzer.reconstruct_from_records(records))
    return summary_total, record_total


def chunk_rows():
    with open(RESULTS / "e_no_plan_chunks.csv", newline="") as handle:
        return list(csv.DictReader(handle))


def verify_against_logs():
    if not RAW.is_dir():
        print("[info] results/raw_logs/ not present; skipping log cross-checks")
        return
    analyzer = load_analyzer()

    def compare(label, row, names, field_map, has_summary=True):
        summary, records = log_counts(analyzer, names)
        for column, key in field_map.items():
            value = row.get(column, "")
            if value == "":
                continue
            value = int(value)
            if has_summary and key in summary:
                check(summary[key] == value,
                      f"{label} {column}={value} == log summary {summary[key]}")
            if key in RECORD_KEYS:
                check(records[key] == value,
                      f"{label} {column}={value} == rebuilt from records {records[key]}")

    with open(RESULTS / "final_100_ablation.csv", newline="") as handle:
        for row in csv.DictReader(handle):
            compare(f"raw_logs/{LOG_FOR_100[row['mode']]}", row,
                    [LOG_FOR_100[row["mode"]]], FIELD_MAP_100)
    with open(RESULTS / "final_full_dev.csv", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["mode"] == "E_JSON":
                compare("raw_logs/final_1034_E_JSON.log", row,
                        ["final_1034_E_JSON.log"], FIELD_MAP_FULL)
            elif row["mode"] == "E_NO_PLAN":
                for chunk in chunk_rows():
                    compare(f"raw_logs/{chunk['log_file']}",
                            {**chunk, "evaluated": chunk["queries"]},
                            [chunk["log_file"]], FIELD_MAP_100,
                            has_summary=chunk["counts_source"] == "summary_block")
                # The first chunk has no summary block, so the summed summary
                # covers only 487 questions; compare against the records.
                compare("raw_logs/E_NO_PLAN 4 chunks", row, CHUNKS,
                        FIELD_MAP_FULL, has_summary=False)


def main():
    verify_rows(RESULTS / "final_100_ablation.csv",
                "execution_matches", "first_pass_successes", "repaired_successes")
    full = verify_rows(RESULTS / "final_full_dev.csv",
                       "matches", "first_pass", "repaired")

    by_mode = {row["mode"]: row for row in full}
    diff = int(by_mode["E_NO_PLAN"]["matches"]) - int(by_mode["E_JSON"]["matches"])
    check(diff == 42, f"E_NO_PLAN - E_JSON == 42 queries (got {diff}); "
                      f"{100 * diff / 1034:.2f} pp")
    hist = 640 - 613
    print(f"[info] E_NO_PLAN vs historical 613/1034 checkpoint: +{hist} queries, "
          f"{100 * hist / 1034:.2f} pp")

    with open(RESULTS / "e_no_plan_chunks.csv", newline="") as handle:
        chunks = list(csv.DictReader(handle))
    covered = []
    for chunk in chunks:
        start = int(chunk["start_index"])
        end = int(chunk["end_index_inclusive"])
        check(end - start + 1 == int(chunk["queries"]),
              f"chunk {chunk['chunk']} size {chunk['queries']} matches range {start}..{end}")
        covered.extend(range(start, end + 1))
    check(sorted(covered) == list(range(1034)) and len(covered) == len(set(covered)),
          "E_NO_PLAN chunks cover indices 0..1033 exactly once")
    chunk_to_full = {"queries": "evaluated", "execution_matches": "matches",
                     "first_pass_successes": "first_pass",
                     "repaired_successes": "repaired",
                     "deterministic_repair_successes": "deterministic_repair_successes",
                     "llm_repair_successes": "llm_repair_successes",
                     "runtime_failures": "runtime_failures",
                     "column_width_mismatches": "width_mismatches"}
    for column, full_column in chunk_to_full.items():
        total = sum(int(chunk[column]) for chunk in chunks)
        check(total == int(by_mode["E_NO_PLAN"][full_column]),
              f"sum of chunk {column} = {total} == full E_NO_PLAN {full_column}")

    verify_against_logs()

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        return 1
    print("All result-summary checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
