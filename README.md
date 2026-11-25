# Failure-Aware Text-to-SQL with Schema Grounding, Execution Verification, and Bounded Repair

CSE 573 (Semantic Web Mining) group project, Arizona State University, Fall 2026.

This repository contains a modular Text-to-SQL pipeline built around
[`defog/sqlcoder-7b-2`](https://huggingface.co/defog/sqlcoder-7b-2) and evaluated
on the [Spider 1.0](https://yale-lily.github.io/spider) development set. Instead of
trusting one generated query, the system grounds the prompt in the real SQLite
database, executes every candidate, repairs failures with deterministic rules when
the database or the question proves the correction, and only then falls back to a
small, bounded number of LLM repair attempts.

The project also includes an experimental **intermediate logical planner**
(`Qwen/Qwen2.5-1.5B-Instruct`) that produces a TRC-inspired ten-field plan, in
either a textual ("E-TRC") or structured JSON format. Controlled ablations
showed that the planner is sensitive to its representation, and on the full
development set the simpler pipeline **without** a planner performed best. That
configuration, `E_NO_PLAN`, is the final architecture and the one used by the demo.

---

## Contents

1. [Key results](#key-results)
2. [Architecture](#architecture)
3. [Repository structure](#repository-structure)
4. [Requirements](#requirements)
5. [Installation (general GPU workstation)](#installation-general-gpu-workstation)
6. [ASU Sol / HPC setup](#asu-sol--hpc-setup)
7. [Spider setup](#spider-setup)
8. [Hugging Face models](#hugging-face-models)
9. [Verify the environment](#verify-the-environment)
10. [Run the demo](#run-the-demo)
11. [Run a small evaluation](#run-a-small-evaluation)
12. [Experiment modes](#experiment-modes)
13. [Full and resumable evaluation](#full-and-resumable-evaluation)
14. [Metrics](#metrics)
15. [Reproducing the reported results](#reproducing-the-reported-results)
16. [Known limitations](#known-limitations)
17. [Future work](#future-work)
18. [Report](#report)
19. [References](#references)
20. [Team](#team)

---

## Key results

All numbers are execution accuracy (EX) computed by `run_eval.py` (see
[Metrics](#metrics)). Summary data live in [`results/`](results/). The raw
Sol evaluation logs behind every number are in
[`results/raw_logs/`](results/raw_logs/) (with SHA-256 checksums).
`python scripts/verify_results.py` checks that each CSV count is arithmetically
consistent and equals both the log's printed summary and a recount from the
log's per-question records.

### Full Spider development set (1,034 questions): the headline result

| Mode | Planner | Matches | EX | First-pass | Successes after repair | Runtime failures |
|---|---|---:|---:|---:|---:|---:|
| **E_NO_PLAN (final)** | none | **640 / 1,034** | **61.90%** | 583 | 57 | 54 |
| E_JSON | JSON (Qwen2.5-1.5B) | 598 / 1,034 | 57.83% | 511 | 87 | 137 |

`E_NO_PLAN` answers 42 more questions correctly than `E_JSON` (+4.06 percentage
points) and has 83 fewer runtime failures. 78 of E_JSON's runtime failures come
from a placeholder table prefix copied from the JSON planner prompt (see
[Known limitations](#known-limitations)), so part of the gap is an implementation artifact. No statistical significance test was
run, so treat the difference as an observed difference on one benchmark split.

Accounting for the final system: 583 first-pass successes + 57 successes after
repair = 640 matches. The 57 queries are *unique*. Of them, 38 involved a
deterministic repair and 22 involved an LLM repair attempt. These two categories
overlap (3 queries involved both), so they must not be added together. The LLM
counter counts repair *calls*, including calls that returned the same SQL: the
raw logs show that in 11 of the 57 queries every LLM call returned unchanged SQL
and no deterministic repair was applied, so the final SQL was the first-pass SQL.
At most 46 of the 57 therefore had a repair step that returned different SQL
(some of those differences are cosmetic).

### Controlled ablation on the first 100 development questions

These runs isolate components under one frozen framework. They use only the
first 100 dev questions, which come from just three of the 20 dev databases
(`concert_singer` 45, `pets_1` 42, `car_1` 13), so they are a *diagnostic*
study and **not** an estimate of full-dev accuracy.

| Mode | What it adds | EX | First-pass | After repair | Runtime failures | Valid final plans |
|---|---|---:|---:|---:|---:|---:|
| A | single-shot SQLCoder, full schema | 41% | 41 | 0 | 29 | n/a |
| B | + question-aware value grounding | 47% | 47 | 0 | 26 | n/a |
| C | + textual E-TRC planner | 39% | 39 | 0 | 34 | 45/100 |
| C_JSON | + JSON planner instead | 46% | 46 | 0 | 30 | 59/100 |
| D | C + projection control + deterministic repair | 60% | 52 | 8 | 9 | 45/100 |
| E | D + bounded LLM repair | 62% | 46 | 16 | 9 | 45/100 |
| E_JSON | full pipeline, JSON planner | 71% | 51 | 20 | 6 | 59/100 |
| E_NO_PLAN | full pipeline, no planner | 72% | 54 | 18 | 3 | n/a |

What the ablation shows:

* **Grounding helps** (A to B: +6 points).
* **The textual planner hurt** (B to C: -8 points). **JSON recovered most of
  that loss** (C to C_JSON: +7 points; plan validity rose from 45% to 59%).
* **Deterministic processing is the largest single step** (C to D: +21 points).
  Part of that gain appears as *first-pass* successes, because D also turns on
  pre-verification identifier normalization and projection control, which are
  not counted as repairs (39 to 52 first-pass). The other 8 successes come from
  counted deterministic repairs.
* **Bounded LLM repair adds a smaller increment** (D to E: +2 points).
* **E_JSON and E_NO_PLAN were tied on this sample** (71% and 72%), which is why
  both were run on the full development set.

A historical full-dev development checkpoint reached 613/1,034 (59.28%). It was
not part of the controlled comparison and is mentioned only for context. The
final E_NO_PLAN result is 27 queries (+2.61 points) higher.

---

## Architecture

### Final system (`E_NO_PLAN`)

```
 Natural-language question + SQLite database
                 │
                 ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ 1. Schema grounding (sql_p_work/schema_linker.py)             │
 │    full schema via SQLite introspection: tables, column types, │
 │    PRIMARY KEY / NOT NULL, declared foreign keys,              │
 │    + "RELEVANT DATABASE VALUES" matched to question terms      │
 └──────────────────────────────────────────────────────────────┘
                 │
                 ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ 2. SQL generation: defog/sqlcoder-7b-2, greedy decoding        │
 │    + output cleaning / SQLite dialect sanitizing               │
 └──────────────────────────────────────────────────────────────┘
                 │
                 ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ 3. Pre-verification normalization (counted as first pass)      │
 │    identifier normalization (pet_id → PetID),                  │
 │    projection control (helper-aggregate removal, DISTINCT)     │
 └──────────────────────────────────────────────────────────────┘
                 │
                 ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ 4. Verification loop                                           │
 │    a. execute read-only on SQLite                              │
 │    b. if executable: deterministic semantic checks + sqlglot   │
 │       AST verifier → accept, or report semantic feedback       │
 │    c. deterministic repair when evidence proves a fix          │
 │       - schema: missing table, identifier variants,            │
 │         cross-table column ownership via FK paths              │
 │       - semantic: BOTH → INTERSECT, population bounds →        │
 │         INTERSECT, entity negation, correlated-aggregate       │
 │         alias, ranking without GROUP BY                        │
 │    d. otherwise bounded SQLCoder repair (max 3 attempts)       │
 │       with question, schema, failed SQL, error/feedback        │
 └──────────────────────────────────────────────────────────────┘
                 │
                 ▼
            Final SQL + status
```

### Experimental planner (modes C, C_JSON, D, E, E_JSON)

Between grounding and SQL generation, `Qwen/Qwen2.5-1.5B-Instruct` produces a
ten-field TRC-inspired logical plan (`TARGET, TABLES, JOINS, FILTERS, GROUP,
HAVING, ORDER, LIMIT, SET_OPERATION, NOTES`), either as labelled text lines or as a
JSON object. The plan then passes through `PlanNormalizer` (format clean-up),
`PlanEnforcer` (restores aggregates the question explicitly requests),
`TRCValidator` (structure and schema identifiers) and `SemanticPlanValidator`
(aggregate, grouped-count, DISTINCT and numeric-filter coverage), with up to two
planner repair rounds. JSON plans are parsed into the same ten fields and
rendered in the same canonical text form before SQLCoder sees them, so the two
formats differ in what the planner must produce, not in what SQLCoder receives.
The representation is *inspired by* tuple relational calculus. It is not formal
textbook TRC.

---

## Repository structure

| Path | Purpose |
|---|---|
| `demo.py` | Interactive demo of the final `E_NO_PLAN` pipeline |
| `run_eval.py` | **Evaluator** used for all reported results: SQLCoder runner, read-only SQLite execution, EX comparison, counters, `start_index` / `max_samples` ranges |
| `scripts/run_experiment.py` | Command-line wrapper for `evaluate_spider()` (no behavior change) |
| `scripts/check_setup.py` | Checks Python packages, CUDA and the Spider layout without loading a model |
| `scripts/verify_results.py` | Consistency checks on `results/*.csv`, and cross-checks against `results/raw_logs/` |
| `scripts/analyze_log.py` | Sums chunk summary blocks, checks ranges, and counts per-question failure categories and repair reasons in `run_eval.py` logs |
| `scripts/make_figures.py` | Builds report figures and LaTeX tables from `results/*.csv` |
| `scripts/sol_eval_chunk.sbatch` | Slurm template for one resumable evaluation chunk on ASU Sol |
| `sql_p_work/experiment_config.py` | **Source of truth** for experiment modes A to E_NO_PLAN |
| `sql_p_work/orchestrator.py` | Pipeline controller: grounding, planning, generation, verification, repair loop |
| `sql_p_work/schema_linker.py` | SQLite introspection, schema serialization, question-term value grounding, FK graph |
| `sql_p_work/sql_synthesizer.py` | SQLCoder prompts, output cleaning, SQLite sanitizing |
| `sql_p_work/verifier.py` | Read-only execution and error classification (schema / syntax / aggregate / execution) |
| `ast_verifier.py` | sqlglot-based NL-vs-SQL contradiction checks (semantic feedback) |
| `sql_p_work/schema_repair.py` | Deterministic schema repair |
| `sql_p_work/semantic_repair.py` | Deterministic semantic repair and detection |
| `sql_p_work/projection_enforcer.py` | Projection control (plan TARGET, helper aggregates, column order, DISTINCT) |
| `sql_p_work/aggregate_intent.py` | Deterministic aggregate-intent analysis of the question |
| `sql_p_work/planner_runner.py` | Qwen2.5-1.5B-Instruct planner runner (chat template, greedy) |
| `sql_p_work/trc_generator.py` | Planner prompts (text and JSON), parsing, plan repair |
| `sql_p_work/plan_schema.py` | Compact schema catalog for the planner |
| `sql_p_work/plan_normalizer.py`, `plan_enforcer.py`, `trc_validator.py`, `semantic_plan_validator.py` | Plan normalization, enforcement and validation |
| `sql_p_work/prompts/` | Early prompt templates (legacy) |
| `results/` | Verified result summaries (CSV) and generated figures |
| `results/raw_logs/` | Raw Sol logs of the final runs (evidence only; not needed to run the system) |
| `report/` | LaTeX source of the final report (Overleaf-ready) |
| `docs/` | Project proposal |
| `environment.yml` | Minimal conda environment (tested versions) |
| `requirements.txt` | Minimal pip requirements (install PyTorch first) |
| `requirements-freeze-sol.txt` | Full package freeze from the Sol dev environment, for reference only |
| `eval_spider.py`, `parse_log.py`, `submit_full_eval.sh`, `test_*.py`, `baseline_classical.py` | Earlier-stage scripts kept for history; not used for the final results |
| `eval_spider_1034_v3.log`, `checkpoint_results.txt`, `normalizer_results.txt` | Historical logs (v3 run at 54.16%, 20-question plan study) |

---

## Requirements

* **Python** 3.10 (tested with 3.10.21).
* **GPU:** an NVIDIA GPU with roughly 16 GB or more of memory for SQLCoder-7B-2 in
  float16 (development and evaluation used an A100). Planner modes also load
  Qwen2.5-1.5B (about 3 GB more in fp16). CPU-only inference is not practical.
* **CUDA:** a driver compatible with the PyTorch wheel you install. The tested
  environment used `torch 2.13.0`.
* **Disk:** roughly 14 GB for the SQLCoder-7B fp16 weights, roughly 3 GB for Qwen2.5-1.5B, and
  about 1 to 1.5 GB for the extracted Spider data.
* **Network:** first run downloads the models from Hugging Face.

Tested package versions (from `environment.yml`): torch 2.13.0, transformers
5.17.0, accelerate 1.15.0, sentencepiece 0.2.2, sqlglot 30.20.0. The code also
imports only the Python standard library.

---

## Installation (general GPU workstation)

```bash
git clone https://github.com/thai8899/cse573-text2sql-self-repair.git
cd cse573-text2sql-self-repair
```

**Option A: conda (matches the tested environment)**

```bash
conda env create -f environment.yml     # creates env "text2sql", Python 3.10.21
conda activate text2sql
```

`environment.yml` installs `torch==2.13.0` from PyPI. If that wheel does not
match your CUDA driver, install the matching build from
<https://pytorch.org/get-started/locally/> afterwards.

**Option B: venv + pip**

```bash
python3.10 -m venv .venv
source .venv/bin/activate
# 1. Install PyTorch for YOUR CUDA version (pick the command from pytorch.org).
pip install torch
# 2. Install the remaining pinned dependencies.
pip install -r requirements.txt
```

Do not install `requirements-freeze-sol.txt`; it is a full snapshot of the
development environment, including unrelated packages and a local conda path.

On a shared machine, install into your own environment. Never `pip install`
into a system or module-provided Python, which could overwrite a shared PyTorch.

---

## ASU Sol / HPC setup

These steps are specific to ASU's Sol cluster. Run them inside a GPU allocation
(for example an interactive session or `sbatch`).

```bash
module load mamba cuda-12.1.1-gcc-12.1.0
source activate text2sql                    # first time: conda env create -f environment.yml
export LD_LIBRARY_PATH=$CONDA_PREFIX/lib:$LD_LIBRARY_PATH

# Make sure "python" is the environment's interpreter
export PATH="$CONDA_PREFIX/bin:$PATH"
hash -r
which python        # should be .../envs/text2sql/bin/python
nvidia-smi          # should list the allocated GPU
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

**Troubleshooting: wrong Python after activation.** On Sol we saw `CONDA_PREFIX`
point to the `text2sql` environment while `which python` still returned the
module's interpreter (`/packages/apps/mamba/<version>/bin/python`). The
`export PATH="$CONDA_PREFIX/bin:$PATH"` and `hash -r` lines above fix this.
Always check `which python` before a long run.

For batch runs, see `scripts/sol_eval_chunk.sbatch` (set your own class account
in the `#SBATCH -A` line).

---

## Spider setup

Spider is **not** included in this repository (size and licensing). `.gitignore`
excludes `spider/`, `*.sqlite` and `*.json`.

1. Download Spider 1.0 from the official page: <https://yale-lily.github.io/spider>.
2. Extract it anywhere, inside or outside the repository.
3. Make it available as `./spider` in the repository root, either by moving it
   there or with a symlink:

   ```bash
   ln -s /path/to/extracted/spider spider
   ```

4. Check the layout:

   ```
   spider/
   ├── dev.json                      # 1,034 dev questions
   ├── tables.json
   └── database/
       ├── concert_singer/concert_singer.sqlite
       ├── car_1/car_1.sqlite
       └── ...
   ```

   ```bash
   ls spider/dev.json spider/tables.json spider/database/concert_singer/concert_singer.sqlite
   ```

Paths can also be passed explicitly with `--dev-json` and `--db-dir`.

---

## Hugging Face models

The first run downloads:

* `defog/sqlcoder-7b-2`: SQL generation and repair (all modes). It is fine-tuned
  from CodeLlama-7B and released under CC BY-SA 4.0 (see the model card).
* `Qwen/Qwen2.5-1.5B-Instruct`: the logical planner (only modes C, C_JSON, D, E,
  E_JSON).

Both are public. Setting a token is optional but avoids anonymous rate limits:

```bash
export HF_TOKEN=<your token>         # never commit tokens
# optional: choose where weights are cached
export HF_HOME=/path/with/space/.cache/huggingface
```

---

## Verify the environment

```bash
python --version
python -c "import torch, transformers, accelerate, sqlglot; print(torch.__version__, transformers.__version__, accelerate.__version__, sqlglot.__version__)"
python -c "import torch; print('CUDA:', torch.cuda.is_available())"
python scripts/check_setup.py        # packages, CUDA, and Spider layout (no model loaded)
python scripts/verify_results.py     # consistency of the tracked result summaries
```

---

## Run the demo

```bash
python3 demo.py
```

The demo loads SQLCoder-7B-2 once and runs the final `E_NO_PLAN` pipeline. Menu:

1. **First-pass success**: an aggregate question answered without repair.
2. **Deterministic schema repair**: the model refers to a non-existent `station`
   table and schema repair maps it to `stadium`.
3. **Deterministic semantic repair**: two different singer populations (age > 40
   and age < 30) are combined with `INTERSECT`.
4. **Bounded LLM fallback**: "stadiums without any concerts"; see the note below.
5. **Custom question**: any Spider database id plus your own question.

For each question it shows the database, question, pipeline, initial SQL, repair
trace, final SQL, execution result with a preview, pipeline status and repair
counters. The demo questions are chosen in advance, but **all SQL is generated
live by the pipeline**; nothing is hard-coded. Because demo SQL is generated
live, the exact initial SQL can vary with library versions.

*Pipeline status versus executable SQL.* In demo 4 the final SQL executes and
returns four stadiums, but the pipeline status can still be `failed`. The
deterministic entity-negation detector does not recognize every valid
anti-join formulation (for example `LEFT JOIN ... WHERE ... IS NULL`), so the
loop keeps asking for repairs until the budget is exhausted. The demo therefore
prints both "Pipeline status" and "Final SQL executable".

---

## Run a small evaluation

```bash
# 20 questions with the final architecture (needs a GPU; a few minutes)
python scripts/run_experiment.py --experiment E_NO_PLAN --max-samples 20
```

Add `2>&1 | tee logs/<name>.log` to keep a log. The `2>&1` matters: repair
warnings (for example `Applied deterministic semantic repair: both_to_intersect`)
are written to stderr.

Equivalent Python call:

```python
from run_eval import evaluate_spider
evaluate_spider(max_samples=20, experiment="E_NO_PLAN")
```

Note that running `python run_eval.py` directly evaluates mode `E` (textual
planner) on all 1,034 questions. Use the wrapper or the Python call instead.

---

## Experiment modes

Defined in `sql_p_work/experiment_config.py`. All modes use the same SQLCoder
model, the same examples, greedy decoding, and the same evaluator.

| Mode | Value grounding | Planner | Projection control | Det. schema repair | Det. semantic repair | LLM repair |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| A | – | – | – | – | – | – |
| B | ✓ | – | – | – | – | – |
| C | ✓ | text | – | – | – | – |
| C_JSON | ✓ | JSON | – | – | – | – |
| D | ✓ | text | ✓ | ✓ | ✓ | – |
| E | ✓ | text | ✓ | ✓ | ✓ | ✓ (≤3) |
| E_JSON | ✓ | JSON | ✓ | ✓ | ✓ | ✓ (≤3) |
| **E_NO_PLAN** | ✓ | – | ✓ | ✓ | ✓ | ✓ (≤3) |

Notes taken from the source:

* **Mode A still sees the schema.** It gets the same full serialized schema
  (tables, types, keys, foreign keys) but no question-matched database values.
  Schema grounding in this project means adding those values; it does not prune
  tables.
* **The planner always validates and repairs its own plan** (up to 2 planner
  repairs) when enabled. This is plan-level enforcement and is separate from SQL
  repair. In planner modes SQLCoder's output is also aligned to the plan's
  `TARGET` list.
* **LLM repair budget:** `max_retries=3` SQLCoder repair calls per question.

---

## Full and resumable evaluation

A full run covers 1,034 questions and takes many GPU-hours. On Sol, a single
allocation was not always long enough. `evaluate_spider()` therefore accepts
`start_index` and `max_samples` and prints the exact sample range, so a run can
be split into non-overlapping chunks:

```bash
mkdir -p logs
python scripts/run_experiment.py --experiment E_NO_PLAN --start-index 0   --max-samples 547 2>&1 | tee logs/E_NO_PLAN_0_546.log
python scripts/run_experiment.py --experiment E_NO_PLAN --start-index 547 --max-samples 200 2>&1 | tee logs/E_NO_PLAN_547_746.log
python scripts/run_experiment.py --experiment E_NO_PLAN --start-index 747 --max-samples 200 2>&1 | tee logs/E_NO_PLAN_747_946.log
python scripts/run_experiment.py --experiment E_NO_PLAN --start-index 947 --max-samples 87  2>&1 | tee logs/E_NO_PLAN_947_1033.log
```

On Sol, submit each chunk as a job:

```bash
sbatch --export=ALL,EXPERIMENT=E_NO_PLAN,START=547,COUNT=200 scripts/sol_eval_chunk.sbatch
```

**Combine chunks from raw counts, never by averaging percentages.**
`scripts/analyze_log.py` does this and checks that the ranges do not overlap:

```bash
python scripts/analyze_log.py logs/E_NO_PLAN_*.log
```

Add the `Execution Matches`, `First-Pass Successes`, `Repaired Successes`, and
failure counts of every chunk, then divide by the total number of evaluated
questions. Chunking changes only scheduling: each question is processed
independently with greedy decoding, so a chunked run evaluates the same pipeline
as a single run.

If a job is interrupted before it prints its summary block, `analyze_log.py`
rebuilds the counters from the per-question records it did print (the same
logic as `run_eval.py`). This is what happened in the final E_NO_PLAN run: the
first job was started over the whole dev set and stopped after 547 complete
records (indices 0–546), and indices 547–1033 were run as three ranged jobs. The
four ranges (547 + 200 + 200 + 87 = 1,034) have no overlap and nothing missing.
The logs and the per-chunk counts are in
[`results/raw_logs/`](results/raw_logs/README.md) and
`results/e_no_plan_chunks.csv`.

---

## Metrics

All metrics are computed per question by `run_eval.py`:

* **Execution accuracy (EX):** the predicted and gold SQL both execute and their
  results match. Results are compared as ordered lists when the gold SQL contains
  `ORDER BY`, and as multisets (order-insensitive, duplicates preserved) otherwise.
  The number of output columns must agree. Empty or failing predictions never
  match. This is a local implementation, not Spider's official evaluation script
  or the test-suite evaluation of Zhong et al. (2020).
* **First-pass success:** a match where no deterministic repair and no LLM repair
  call was made. In modes with projection control, first-pass SQL has already
  gone through pre-verification normalization (identifier normalization and
  projection control).
* **Repaired success (success after repair):** a match where at least one
  deterministic repair changed the SQL, or at least one LLM repair call was
  made. The LLM counter records calls, including calls that returned the same
  SQL. First-pass + repaired = matches.
* **Deterministic / LLM repair successes:** matches that involved each kind of
  repair. These overlap and must not be added.
* **Runtime failure:** the predicted SQL raised an SQLite error, or the
  pipeline raised an exception.
* **Column-width mismatch:** both queries returned rows, but with different
  numbers of columns. Counted on all non-empty predictions, so it is a failure
  diagnostic.
* **Plan validity:** the share of questions whose final plan passed both
  structural/schema validation and semantic coverage validation (planner modes
  only). Queries with plan repair counts plans that needed at least one planner
  repair round.

---

## Reproducing the reported results

Expensive. Each full mode is 1,034 questions on one A100, and the planner modes
also run Qwen and up to two plan repairs per question.

```bash
# Controlled first-100 ablation (one run per mode)
for MODE in A B C C_JSON D E E_JSON E_NO_PLAN; do
  python scripts/run_experiment.py --experiment $MODE --max-samples 100 2>&1 | tee logs/${MODE}_first100.log
done

# Full development set
python scripts/run_experiment.py --experiment E_JSON --max-samples 1034 2>&1 | tee logs/E_JSON_full.log
# E_NO_PLAN in chunks: see "Full and resumable evaluation"
```

Each run ends with a summary block (Evaluated Queries, Execution Matches,
Execution Accuracy, First-Pass Successes, Repaired Successes, ...). Copy the raw
counts into `results/*.csv`, then:

```bash
python scripts/verify_results.py
pip install matplotlib
python scripts/make_figures.py        # regenerates results/figures and report figures/tables
```

Decoding is greedy (`do_sample=False`, `num_beams=1`) for both models, so runs
should be close to deterministic. Small differences can still come from GPU
kernels, library versions, and model revisions on the Hugging Face Hub.

---

## Known limitations

* Evaluated on **Spider 1.0 dev** only (not the hidden test set, BIRD or Spider 2.0).
* **Execution match is not semantic equivalence.** A query that takes `MIN(weight)`
  can match the gold answer for "the weight of the youngest dog" on a database
  where the youngest dog happens to be the lightest.
* The **first-100 ablation** covers only three dev databases. Its
  accuracies (up to 72%) are much higher than full-dev accuracy (61.90%).
* The **semantic verifier** is heuristic. It can reject correct SQL (see demo 4)
  and accept wrong SQL.
* **Deterministic rules have limited coverage.** Some triggers are lexical and
  were written while studying Spider dev failures (for example rules that mention
  `singer`, `singer_in_concert` or `petid`), so dev results may be optimistic for
  these rules.
* The **planner** (E_JSON) reached only 57.54% valid final plans on full dev, and
  a structurally valid plan can still omit part of the question.
* The **JSON planner prompt** shows an example with placeholder identifiers
  (`"exact.schema.Column"`, `"exact_table"` in `trc_generator.py`). The planner
  sometimes copied them, and 78 of E_JSON's 137 full-dev runtime failures are
  `no such table: exact_schema.*` / `exact.*`. The E_JSON result describes the
  prompt as run; it was not rerun with a corrected prompt.
* **LLM repair** can return unchanged or worse SQL. It is bounded to 3 calls.
* SQLCoder and Qwen are used **as released**; no fine-tuning was done.
* Full evaluation needs many GPU-hours, model downloads, and chunking on
  time-limited allocations.

## Future work

* Supervised fine-tuning (SFT) of the JSON planner on Spider **train** only,
  then DPO with chosen/rejected plans (hard negatives from failed training plans),
  evaluated on untouched Spider dev. *Not implemented.*
* Confidence-aware planner bypass and a learned router between deterministic and
  LLM repair.
* Broader semantic verification, test-suite evaluation, and formal equivalence
  checking.
* Evaluation on BIRD and Spider 2.0; richer schema and value linking (including
  schema pruning for large databases); latency and cost analysis.

---

## Report

The final report is in [`report/`](report/) (LaTeX, Overleaf-ready). See
[`report/README.md`](report/README.md) for compilation and upload instructions.

## References

* T. Yu et al. *Spider: A Large-Scale Human-Labeled Dataset for Complex and
  Cross-Domain Semantic Parsing and Text-to-SQL Task.* EMNLP 2018.
* Defog. *SQLCoder-7B-2* model card. <https://huggingface.co/defog/sqlcoder-7b-2>
* Qwen Team. *Qwen2.5 Technical Report.* arXiv:2412.15115, 2024.
* R. Zhong, T. Yu, D. Klein. *Semantic Evaluation for Text-to-SQL with Distilled
  Test Suites.* EMNLP 2020.
* Full bibliography: [`report/references.bib`](report/references.bib).

## Team

Team members (from the project proposal in `docs/`):

* Punarva Bettadamane Channabasappa
* Advait Kankati
* Venkatesh Medasani
* Harshinee Nadiminty
* Oluwafemi Omotowa

<!-- TODO(team): add each member's actual contributions. The proposal lists
planned responsibilities only. -->
