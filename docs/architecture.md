# Architecture

## Data flow

```mermaid
flowchart LR
    PDF[Catalogue PDF] --> SRC[document/source<br/>render, native text, OCR index]
    SRC --> PIPE[pipeline/agent<br/>identity, regions, pilot]
    PIPE -->|prompt + images| BE[backends<br/>OpenAI / Anthropic]
    BE -->|JSON reading| CON[contracts<br/>schema, normalize, validate]
    CON --> PIPE
    PIPE --> CHK[pipeline/checks<br/>source review, relation check]
    PIPE --> OUT[output/export]
    OUT --> CAT[catalogue<br/>databases, assembly, deliverables]
    CAT --> PUB[output/published<br/>deliverable format, answers]
    PUB --> FILES[(data/<br/>article_db, assembly_db,<br/>questions, references)]
    KN[knowledge/*.json<br/>printed wording, units, rules] -.-> CON
    KN -.-> CAT
```

The model only **reads** a page region and returns JSON in a fixed schema. Everything after that is plain
Python: merging readings across pages, linking IDs, computing E/C and depth, applying the source order and
writing the deliverables. So the same saved readings always give the same output (`--replay`).

## Packages

| Package | Owns |
|---|---|
| `cli.py`, `__main__.py` | Command line: flags, output folder, ZIP export. |
| `pipeline/` | `agent.py` runs one PDF: identity, region plan, pilot, parallel reading, relation checks, publishing. `checks.py` holds the source review and relation verification. `importer.py` imports saved readings for `--reuse` / `--replay`. |
| `backends/` | One class per provider (`openai_api.py`, `anthropic_api.py`) on a shared `http.py`. `budget.py` reserves the exact maximum cost of a call before it is sent and settles it from the reply. `model.py` picks the backend and model. |
| `contracts/` | What the model is asked and must answer: `prompt_texts/*.md` (the prompts), `prompts.py` (assembles them), `schema.py` (the reading schema and internal records), `normalize.py`, `published_schema.py` (the deliverables), `contract_files.py` (writes `schemas/*.json`). |
| `core/` | Storage, file locking, the job queue (`work/jobs.json`), reading contracts and stage versions (what a checkpoint depends on), page numbers. |
| `document/` | `source.py`: download, render, native text, OCR search index. `references.py`: "see page 12" links. |
| `catalogue/` | The catalogue logic. `catalogue_databases.py` turns readings into per-article facts. `articles.py` indexes and links IDs (variants, same ID on several pages). `assembly.py` builds one output per detail (articles and relations, source order inside a detail). `deliverables.py` merges an article across the whole catalogue (source order, conflicts, depth, constraint, printed role). `edge_spacing.py` is the one E/C calculation. `conflicts.py` writes and merges conflict lines. `scope.py`, `lengths.py`: printed wording helpers. |
| `output/` | `export.py` runs the output steps and writes the files. `article_table.py` gives every placement row (per rail, plus a row for each value printed with no rail), and `placement_values.py` turns a row into its published values. `published.py` projects the internal records to the published format and applies `answers.json`. `publication.py` makes a snapshot and points `publication.json` at it. `relationship_status.py` grades relation claims. |
| `knowledge/` | Printed wording as data: units (`catalogue_unit.json`, `spacing_notation.json`), size properties and depth words (`printed_size.json`), field aliases, catalogue conventions (profile-sheet headings), system parts (`system_profiles.json`), scope and material wording (`scope_rules.json`), model prices. `rules.py` and `numbers.py` read them. |
| `extraction/` | `typed_reply.py`: one model call of the pipeline, the reply checked against the stage's Pydantic model. `dspy_steps.py`: optional side tool (DSPy `BestOfN`) that fills missing fields with extra model calls. |
| `evaluation/` | Accuracy tools: `sheet_score.py` scores a run against an engineer's sheet (#185), `mlflow_log.py` logs finished runs (counts, cost, score, deliverables) to MLflow to compare them, `benchmark.py`, `metric.py`, `compare_batch.py`. |

## Where a rule lives

| Rule | Code |
|---|---|
| What the model reads and how | `contracts/prompt_texts/reading.md`, `contracts/schema.py` |
| Catalogue base unit, mm conversion | `output/export.py:_apply_catalogue_unit`, `output/placement_values.py:_value` |
| E/C (edge spacing) | `catalogue/edge_spacing.py:edge_to_centre`, `as_printed` |
| Source order and conflicts | `catalogue/assembly.py:_pick` (inside a detail), `catalogue/deliverables.py:_merge` (across the catalogue) |
| Depth and constraint | `catalogue/deliverables.py:_offset_depth`, `_printed_constraint` |
| Variant linking | `catalogue/articles.py:link`, `linked_id` |
| printed_role | `catalogue/deliverables.py:_printed_role` |
| System type | `knowledge/system_profiles.json` (the model), `catalogue/assembly.py:detail_outputs` (SG default) |
| Published format, zero questions, answers | `output/published.py` |

## Tests

`tests/` runs offline (synthetic PDFs, a fake backend, no API calls). Two guards matter when changing code:

- **Golden master** (`tests/test_golden_master.py`): replays three saved runs (ALUPCO, MX Toggle, a mock) and
  compares the published files byte for byte. A change meant to alter the output refreshes them with
  `FACADE_GOLDEN_UPDATE=1`, and the diff of `tests/golden/*/expected` is reviewed in the same commit.
- **Checkpoint compatibility** (`tests/test_checkpoint_compatibility.py`): each saved golden run is taken up
  with `--reuse` and resumed in the same folder without a model call, and gives the same published files.
  A change to what a stage stores bumps its `STAGE_VERSIONS` entry by hand (reading_contract.py).
- The MX Toggle and ALUPCO PDFs are not in the repository: their golden tests are skipped without them, and
  fail with `FACADE_REQUIRE_GOLDEN=1` (set it where the PDFs are).
- Layout: after `ruff format`, run `python tests/helpers/blank_lines.py` (one blank line between top-level
  definitions); no test checks it.
