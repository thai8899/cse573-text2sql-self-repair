# Claims audit

Every important claim in `README.md` and `report/`, with its evidence and
confidence. Audit date: 2026-11-25, repository commit `e0f4747` plus the
documentation changes on branch `docs/final-report-readme`. Revised the same day
after reconciliation against the 13 raw Sol logs now in `results/raw_logs/`.

Evidence keys:

* **SRC**: verified by reading the source code at the cited path.
* **RUN**: verified by executing repository code in this audit (CPU only,
  no models; reconstructed `concert_singer` database).
* **TEAM**: stated by the team, with no log or code in the repository that
  establishes it.
* **REPO-LOG**: a log file tracked in the repository. For the final runs these
  are `results/raw_logs/*.log` (SHA-256 in `results/raw_logs/SHA256SUMS`).
  `scripts/verify_results.py` checks every CSV count against both the log's
  printed summary block and a recount from its per-question records
  (286 checks, all passing).
* **EXT**: checked against the publisher / arXiv / model-card page.

## Headline numbers

| Claim | Evidence | Report location | Confidence / qualification |
|---|---|---|---|
| E_NO_PLAN: 640/1,034 = 61.90% EX | REPO-LOG `final_E_NO_PLAN_*.log` (4 chunks); 640/1034 = 61.896% | Abstract, §8.1, Tab. 3, Fig. 3, Conclusion | High. Chunks 2–4 from their summary blocks (130, 99, 57); chunk 1 (547 records, no summary) rebuilt from records (354). Sum of raw counts. |
| E_JSON: 598/1,034 = 57.83% EX | REPO-LOG `final_1034_E_JSON.log`; summary block = record recount | Abstract, §8.1, Tab. 3, Fig. 3 | High. |
| E_NO_PLAN 583 first-pass (56.38%) | REPO-LOG; 583+57 = 640 | Abstract, §8.1, Fig. 4 | High (arithmetic). "First pass" includes pre-verification normalization (SRC: `orchestrator.py` `_maybe_normalize_candidate` before repair counters). |
| 57 unique successes after repair (5.51%) | REPO-LOG | Abstract, §8.1, §11 RQ3 | Qualified. Counts successes with ≥1 counted deterministic change **or ≥1 LLM repair call**; LLM counter increments even when the SQL is unchanged (SRC: `orchestrator.py`). **New from logs:** in 11 of the 57, no deterministic repair applied and every LLM call returned unchanged SQL; at most 46 returned different SQL (some cosmetically). Stated in §8.1, §11, §12, README. |
| 38 deterministic-involved, 22 LLM-involved; overlap 3 | REPO-LOG; 38+22-57 = 3 | §8.1, Tab. 3 | High. Never added in the text. |
| E_JSON 511 first-pass, 87 repaired, 29 det., 62 LLM (overlap 4); 7 of 87 unchanged-only | REPO-LOG | Tab. 3, §8.1 | High. |
| Runtime failures 137 (E_JSON) vs 54 (E_NO_PLAN) | REPO-LOG | Tab. 3, Fig. 3b, §10 | High. Definition: SQLite error on final SQL or pipeline exception (SRC: `run_eval.py`). |
| **New:** 78 of E_JSON's 137 runtime failures are `no such table: exact_schema.*` / `exact.*`; plan validator flagged an `exact_schema`/`exact` table or alias in 245 of 1,034 E_JSON questions; 0 in E_NO_PLAN, C, D, E | REPO-LOG (grep of final result lines and validator warnings); SRC `trc_generator.py` JSON prompt example uses `"exact.schema.Column"` and `"exact_table"` | §8.1, §9, §10, §11 | High for the counts and the prompt text. That the prefix is copied from the example is the evident cause but is an inference. No claim about accuracy with a fixed prompt (not rerun). |
| Width mismatches 80 vs 97 | REPO-LOG | Tab. 3 | High. |
| E_JSON valid plans 595 (57.54%), plan repair 503, invalid 439 | REPO-LOG (summary block; plan validity is not printed per question, so not recounted); 595+439 = 1034 | §8.1, §12 | High. |
| **New:** full-dev outcome frequencies (E_NO_PLAN: 243 wrong result, 97 wrong column count, 33 no such column, 12 syntax, 2 no such table, 1 aggregate misuse, 6 other; E_JSON: 219, 80, 34, 11, 80, 5, 7) | REPO-LOG via `analyze_log.py`; each column sums to 1,034 and runtime rows sum to 54 / 137 | Tab. `failfreq`, §9 | High. Categories are string matches on the final result line. |
| **New:** semantic repair rules applied (E_NO_PLAN both 14, population 4, entity_negation 3, correlated_alias 2; E_JSON both 16, entity_negation 5, population 2, ranking 1) | REPO-LOG (captured warnings, all questions) | §9 | High. |
| +42 queries, +4.06 pp | 42/1034 = 4.062% | §8.1, README | High. No significance test, stated. |
| Historical checkpoint 613/1,034 = 59.28%; final is +27, **+2.61 pp** | TEAM | §8.1, README | Corrected: the spec said +2.62 pp (difference of the rounded percentages); the exact value is 27/1034 = 2.611 pp. Its log is not in the repository (not among the 13 uploaded). |
| Earlier version 560/1,034 = 54.16% | REPO-LOG `results/archive/eval_spider_1034_v3.log` | §8.1, §9 | High. |
| 350 of 474 failures in the v3 log were wrong-result | REPO-LOG (grep counts) | §9 | High; older pipeline version, stated. |
| E_NO_PLAN chunks 0–546, 547–746, 747–946, 947–1033; no overlap, nothing missing | REPO-LOG; `analyze_log.py` (covered=1034, duplicates=0); every record's (db_id, question) equals `final_1034_E_JSON.log` at the same index (1034/1034) | §7.2, README | High. Chunks 2–4 print `Sample Range`; chunk 1 has none and its range is inferred from record numbers starting at 0 (the run header says 1034 samples). |
| Chunk 1 was interrupted after 547 records with no summary | REPO-LOG `final_E_NO_PLAN_000_546.log` (547 complete records, no summary block) | §7.2, README, raw_logs README | High. Corrects the earlier README wording that implied a planned 0–546 chunk. |
| Chunk 1 counts 547 / 354 / 326 / 28 / 20 / 10 / 24 / 46 (evaluated, matches, first-pass, repaired, det, LLM, runtime, width) | REPO-LOG, rebuilt by `analyze_log.reconstruct_from_records`, which mirrors `run_eval.evaluate_spider` counters and reproduces all 12 printed summaries exactly | `results/e_no_plan_chunks.csv` | High. |
| Aggregated from raw counts, not averaged percentages | REPO-LOG + `verify_results.py` (chunk sums = full-dev row) | §7.2 | High. |

## Controlled first-100 ablation

| Claim | Evidence | Report location | Confidence / qualification |
|---|---|---|---|
| EX: A 41, B 47, C 39, C_JSON 46, D 60, E 62, E_JSON 71, E_NO_PLAN 72 | REPO-LOG `final_100_*.log`; summary = record recount for every mode | Tab. 4, Fig. 5–6, §8.2, §11 | High. |
| Plan validity C/D/E 45%, C_JSON/E_JSON 59% | REPO-LOG (summary blocks); valid + invalid = 100 | Tab. 4, §8.2 | High. |
| First 100 = concert_singer 45, pets_1 42, car_1 13 | REPO-LOG: all eight `final_100_*.log` | §3, §8.2, §12, README | High. |
| C→D +21 = +13 first-pass + 8 repaired | REPO-LOG counts + SRC (projection control is not counted as repair) | §8.2 | High. |
| D→E first-pass fell 52→46 | REPO-LOG, per-question comparison of `final_100_D.log` and `final_100_E.log` | §8.2 | **Upgraded from hypothesis.** 6 D first-pass successes became LLM-only "repaired" in E: 2 with identical final SQL, 2 differing only by a dropped `AS`, 2 with an unnecessary join removed from an already-correct query. E fixed 2 questions D failed and lost none. |
| Ablation isolation fix; A/B/C/C_JSON had 0 repaired/det/LLM on a 20-question check | TEAM; SRC shows every semantic-repair call gated on `use_deterministic_semantic_repair`; REPO-LOG: the final first-100 logs of A, B, C, C_JSON show 0 repaired, 0 det., 0 LLM | §7.2 | High that the final runs were isolated. The 20-question check itself has no log in the repository. |
| 20-question plan study: 0%/65%, 90%/50%, 50%/50%, 65%/55% | TEAM; REPO-LOG `results/archive/checkpoint_results.txt` (13/20 = 65%) and `results/archive/normalizer_results.txt` (10/20 = 50%) | Tab. 1, §5.2 | EX values 65% and 50% confirmed by repo files; validity figures and the 55% stage are TEAM only. |

## Implementation claims

| Claim | Evidence | Report location | Confidence |
|---|---|---|---|
| SQL model `defog/sqlcoder-7b-2`, fp16, greedy, num_beams=1, max_new_tokens=250 | SRC `run_eval.py` | §4.2 | High |
| Planner `Qwen/Qwen2.5-1.5B-Instruct`, chat template, greedy, 300 tokens | SRC `planner_runner.py`, `run_eval.py` | §5.1 | High |
| E_NO_PLAN does not load or use the planner | SRC `experiment_config.py` (`use_plan=False`), `run_eval.py`, `demo.py` (`planner_runner=None`) | §4, README | High |
| Schema grounding = full schema (tables, types, PK, NOT NULL, FKs) + question-matched values; **no table pruning** | SRC `schema_linker.extract_schema`, RUN | §4.1, README | High (differs from spec wording "relevance selection", flagged) |
| Mode A = same serializer with empty question (no values) | SRC `orchestrator._schema_for_experiment`; RUN (no RELEVANT block) | §4.1, Tab. 2 | High |
| Value matching: exact LIKE (≤5), fuzzy ratio ≥0.72 on ≤80 distinct values (≤3) | SRC `schema_linker.py` | §4.1 | High |
| Error classes schema/syntax/aggregate/execution; read-only execution | SRC `verifier.py` | §4.4 | High |
| Schema repair: missing table → identifier normalization → cross-table owner by FK distance | SRC `schema_repair.repair_after_schema_error` | §6.1 | High |
| station→stadium repair | RUN (reconstructed DB) | §6.1, Tab. 5, App. B | High for rule behavior; demo initial SQL is as reported by the team (TEAM) |
| Semantic repair classes: correlated_aggregate_alias, both_to_intersect, population_bounds_to_intersect, entity_negation, aggregate_ranking_group_by | SRC `semantic_repair.repair` | §6.2 | High |
| population bounds → INTERSECT returns France | RUN | Tab. 5, App. B | High (reconstructed data) |
| both-years IN → INTERSECT | RUN | Tab. 5 | High |
| Entity-negation rewrite only for entity–relationship–item joins; `PetType` fallback | SRC `_repair_entity_absence_from_relationship` | §6.2 | High |
| LEFT JOIN … IS NULL anti-join flagged by deterministic detector (status failed despite correct rows) | RUN; SRC `_detect_entity_negation` | §9, §12, README demo note | High |
| Dev-specific lexical triggers (singer, singer_in_concert, petid/itemid, PetType) | SRC `semantic_repair.py` | §6.2, §12 | High |
| Protected deterministic candidates; LLM candidate rejected if it reintroduces violation | SRC `orchestrator.py` | §6.2, Fig. 2 | High |
| LLM repair ≤3 calls (`max_retries=3`), prompt contents | SRC `run_eval.py`, `orchestrator._build_repair_prompt` | §6.4, App. C | High |
| JSON plan parsed into the same ten fields and rendered as text for SQLCoder | SRC `trc_generator._extract_json_fields`, `_format_fields` | §5.3, README | High (nuance not in spec) |
| PlanNormalizer, PlanEnforcer, TRCValidator, SemanticPlanValidator behavior; ≤2 plan repairs; invalid plans still passed to SQLCoder | SRC | §5.2 | High |
| SFT and DPO not implemented | SRC (no training code in repo) | §5.3, §13, README | High |
| E-TRC is TRC-inspired, not formal TRC | SRC (ten labelled fields) | §5.1 | High |
| `python run_eval.py` runs mode E | SRC `run_eval.py` `__main__` | README | High |
| Runs used one A100 on Sol | SRC `legacy/submit_full_eval.sh` (`--gres=gpu:a100:1`) + TEAM | §7.2 | Medium-high |
| Tested versions: Python 3.10.21, torch 2.13.0, transformers 5.17.0, accelerate 1.15.0, sentencepiece 0.2.2, sqlglot 30.20.0 | `environment.yml`, `requirements-freeze-sol.txt` | §7.2, README | High |

## External claims

| Claim | Evidence | Report location | Confidence |
|---|---|---|---|
| Spider: 10,181 questions, 5,693 SQL, 200 DBs, 138 domains; EMNLP 2018 pp. 3911–3921 | EXT aclanthology.org/D18-1425 | §2, §3 | High |
| Spider dev: 1,034 questions, 20 databases | REPO-LOG v3 (1,034 records, 20 distinct db_ids) | §3 | High |
| SQLCoder-7B-2 fine-tuned from CodeLlama-7B; CC BY-SA 4.0; card recommends num_beams=4 | EXT huggingface.co/defog/sqlcoder-7b-2 README | §2, §4.2, README | High |
| MAC-SQL: COLING 2025, pp. 540–557 | EXT aclanthology.org/2025.coling-main.36 | bib | High |
| DIN-SQL NeurIPS 2023; DAIL-SQL PVLDB 17(5) 1132–1145; test-suite EMNLP 2020; Spider 2.0 ICLR 2025; Self-Debug ICLR 2024; Qwen2.5 arXiv:2412.15115 | EXT (search results: neurips.cc, vldb.org, aclanthology, iclr.cc, arXiv) | bib | High |
| Seq2SQL, SQLNet, IRNet, RAT-SQL, LGESQL, PICARD, BIRD, Code Llama, DPO, LLM-Modulo, Codd 1972 | Bibliographic knowledge; titles/venues are standard | bib | Medium-high (not individually re-fetched) |
| External SOTA / leaderboard numbers | none used | none | Deliberately omitted |

## Notes on the proposal's references

The proposal (`docs/`) lists DAIL-SQL as "Gao, T. … Decomposed Attention-Based
In-Context Learning" with arXiv:2308.15363. That arXiv ID is the DAIL-SQL paper
by Gao, D. et al., *Text-to-SQL Empowered by Large Language Models: A Benchmark
Evaluation*, which the proposal also cites as reference [3]. The report cites the
correct entry once.

## Open items (need the team)

1. Resolved: the 13 final-run logs are in `results/raw_logs/` and every number
   was reconciled against them. Still without a log: the 613/1,034 checkpoint,
   the 20-question plan study validity figures, and the 20-question isolation
   check (all remain TEAM).
2. Each team member's actual contributions (`report/sections/14_contributions.tex`).
3. The exact research-question wording from the presentation, if it differs.
4. The instructor's report template or page limit, if any.
