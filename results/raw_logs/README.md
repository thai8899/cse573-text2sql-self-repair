# Raw evaluation logs (evidence)

These are the unmodified console logs (stdout and stderr) of the final
`run_eval.py` runs on ASU Sol. They are the primary evidence for every number in
`results/*.csv`, the report and `CLAIMS_AUDIT.md`.

**These files are evidence only. Nothing here is needed to install or run the
system.** They contain no Spider data files, no SQLite databases, no model
weights and no access tokens. They do contain the Spider dev questions, the
predicted SQL and the gold SQL as printed per question. `HF_TOKEN` appears only
inside the Hugging Face library's "no token set" warning.

## Files

| File | Experiment | Questions (dev indices) | Final summary block |
|---|---|---|---|
| `final_100_A.log` | A | first 100 (0–99) | yes |
| `final_100_B.log` | B | first 100 (0–99) | yes |
| `final_100_C.log` | C | first 100 (0–99) | yes |
| `final_100_C_JSON.log` | C_JSON | first 100 (0–99) | yes |
| `final_100_D.log` | D | first 100 (0–99) | yes |
| `final_100_E.log` | E | first 100 (0–99) | yes |
| `final_100_E_JSON.log` | E_JSON | first 100 (0–99) | yes |
| `final_100_E_NO_PLAN.log` | E_NO_PLAN | first 100 (0–99) | yes |
| `final_1034_E_JSON.log` | E_JSON | full dev (0–1033) | yes |
| `final_E_NO_PLAN_000_546.log` | E_NO_PLAN, chunk 1 | 0–546 (547 records) | **no** (interrupted) |
| `final_E_NO_PLAN_547_746.log` | E_NO_PLAN, chunk 2 | 547–746 | yes |
| `final_E_NO_PLAN_747_946.log` | E_NO_PLAN, chunk 3 | 747–946 | yes |
| `final_E_NO_PLAN_947_1033.log` | E_NO_PLAN, chunk 4 | 947–1033 | yes |

The first 100 dev questions come from three databases: concert_singer (45),
pets_1 (42) and car_1 (13).

## Why E_NO_PLAN has four chunks

Sol allocation time limits did not allow a single 1,034-question E_NO_PLAN run.
The first job was started over the full dev set and was **interrupted after 547
complete records** (indices 0–546), before it printed a final summary block. The
remaining questions were run as three ranged jobs (`--start-index`), each of
which finished and printed its summary.

## How the full-dev E_NO_PLAN metrics were obtained

Because chunk 1 has no summary, its counters were **rebuilt from its
per-question records** with `scripts/analyze_log.py`, which mirrors the counter
logic in `run_eval.evaluate_spider()`. The same reconstruction applied to every
file that does have a summary block reproduces that block exactly, which
validates it.

| Chunk | Evaluated | Matches | First-pass | Repaired | Det. | LLM | Runtime | Width |
|---|---|---|---|---|---|---|---|---|
| 0–546 (rebuilt) | 547 | 354 | 326 | 28 | 20 | 10 | 24 | 46 |
| 547–746 (summary) | 200 | 130 | 118 | 12 | 8 | 4 | 13 | 20 |
| 747–946 (summary) | 200 | 99 | 92 | 7 | 4 | 4 | 10 | 25 |
| 947–1033 (summary) | 87 | 57 | 47 | 10 | 6 | 4 | 7 | 6 |
| **Total (raw counts)** | **1034** | **640** | **583** | **57** | **38** | **22** | **54** | **97** |

The same counts are in `results/e_no_plan_chunks.csv`. Det. and LLM overlap (a query can involve both), so they are not added. The full-dev
figure is computed by **summing raw counts** (640/1034 = 61.90%), never by
averaging chunk percentages. The four ranges cover dev indices 0–1033 exactly
once, and every record's (database, question) pair matches the full E_JSON log
at the same index (1034/1034).

## Reproducing the checks

```bash
# every CSV count == log summary block == count rebuilt from records
python scripts/verify_results.py

# E_NO_PLAN: combined reconstruction, coverage and question alignment
python scripts/analyze_log.py results/raw_logs/final_E_NO_PLAN_*.log \
    --reference results/raw_logs/final_1034_E_JSON.log

# integrity of the files
cd results/raw_logs && sha256sum -c SHA256SUMS
```
