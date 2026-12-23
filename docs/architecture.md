# Architecture

## Data flow

```mermaid
flowchart LR
    PDF[Catalogue PDF] --> SRC[document/source<br/>render, native text, OCR index]
    SRC --> PIPE[extraction/agent<br/>identity, regions, pilot]
    PIPE -->|prompt + images| BE[backends<br/>OpenAI / Anthropic]
    BE -->|JSON reading| CON[contracts<br/>schema, normalize, validate]
    CON --> PIPE
    PIPE --> CHK[extraction/checks<br/>source review, relation check]
    PIPE --> OUT[output/export]
    OUT --> CAT[postprocess<br/>databases, assembly, deliverables]
    CAT --> PUB[output/published<br/>deliverable format, answers]
    PUB --> FILES[(data/<br/>article_db, relation_db,<br/>questions, references)]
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
| `extraction/` | The model reading. `agent.py` runs one PDF: identity, region plan, pilot, parallel reading, relation checks, publishing. `checks.py` holds the source review and relation verification. `importer.py` imports saved readings for `--reuse` / `--replay`. |
| `backends/` | One class per provider (`openai_api.py`, `anthropic_api.py`) on a shared `http.py`. `budget.py` reserves the exact maximum cost of a call before it is sent and settles it from the reply. `model.py` picks the backend and model. `typed_reply.py`: one model call of the pipeline, its reply checked against the stage's Pydantic model. |
| `contracts/` | What the model is asked and must answer: `prompt_texts/*.md` (the prompts), `prompts.py` (assembles them), `schema.py` (the reading schema and internal records), `normalize.py`, `published_schema.py` (the deliverables), `contract_files.py` (writes `schemas/*.json`). |
| `core/` | Storage, file locking, the job queue (`work/jobs.json`), reading contracts and stage versions (what a checkpoint depends on), page numbers. |
| `document/` | `source.py`: download, render, native text, OCR search index. `references.py`: "see page 12" links. `tables.py`: the ruled tables of a page, read from the PDF's own lines and words and given to the reader beside the image. `views.py`: a view the reader took for 3D, checked against the PDF's lines. |
| `postprocess/` | The plain-Python work after reading (no model). `catalogue_databases.py` turns readings into per-article facts. `articles.py` indexes and links IDs (variants, same ID on several pages). `assembly.py` builds one output per detail (articles and relations, source order inside a detail). `deliverables.py` builds the catalogue's two databases in order, from `merge.py` (one record per article: source order, conflicts, printed role), `sizes.py` (constraint, constraint_angle, depth), `counts.py` (counts, count and length rules), `composites.py` (composite articles, infills used with) and `names.py` (printed names, size and infill names). `source_order.py` is rule 2.1, the one source order (table, profile sheet, drawing) for a fact, a detail output and a page. `edge_spacing.py` is the one E/C calculation. `angles.py` reads printed angles. `conflicts.py` makes and merges conflicts (field, values, pages). `scope.py`, `lengths.py`: printed wording helpers. |
| `output/` | `readings.py` projects the saved readings (with their review and relation checks) into facts. `export.py` builds the deliverables from them and writes the files. `ocr_check.py` compares the article numbers of scanned pages with local OCR, for questions only. `units.py` owns the catalogue's unit: read from its first pages, given to lengths printed without one, and every published length in mm. `questions.py` makes the reviewer's questions, lists them once and closes those an answer fills (by profile_id and field, not by their wording). `article_table.py` gives every placement row (per rail, plus a row for each value printed with no rail), and `placement_values.py` turns a row into its published values. `published.py` projects the internal records to the published format and applies `answers.json`. `publication.py` makes a snapshot and points `publication.json` at it. `relationship_status.py` grades relation claims. |
| `knowledge/` | `fields.py`: the article's fields (placement fields, measured fields, finish fields), the one list every module takes them from. Printed wording as data: units (`catalogue_unit.json`, `spacing_notation.json`), every name and word a field is read by, field by field (`field_names.json`), catalogue conventions (profile-sheet headings), system parts (`system_profiles.json`), scope wording (`scope_rules.json`), model prices. `rules.py` and `numbers.py` read them. |
| `tools/` | `field_map.py`: side tool beside the pipeline that proposes a field for each name left in `other`, for review (it changes no output). |
| `evaluation/` | Accuracy tools: `sheet_score.py` scores a run against an engineer's sheet (#185), `mlflow_log.py` logs finished runs (counts, cost, score, deliverables) to MLflow to compare them. |

## Where a rule lives

| Rule | Code |
|---|---|
| What the model reads and how | `contracts/prompt_texts/reading.md`, `contracts/schema.py` |
| Catalogue base unit, mm conversion | `output/units.py` (`output/placement_values.py:_value` for the placement values) |
| E/C (edge spacing) | `postprocess/edge_spacing.py:edge_to_centre`, `as_printed` |
| Source order (rule 2.1) | `postprocess/source_order.py`, applied by `postprocess/assembly.py:_pick` (inside a detail), `postprocess/merge.py:_merge` and `postprocess/sizes.py:_printed_constraint` (across the catalogue) |
| Conflicts | `postprocess/conflicts.py` |
| The article's fields | `knowledge/fields.py` |
| Questions and answers | `output/questions.py` (made, listed once, closed); `output/published.py:apply_answers` fills the answered fields |
| Depth and constraint | `postprocess/sizes.py:_offset_depth`, `_printed_constraint` |
| What is printed like an article number and is none | `knowledge/rules.py:literal_article`, `table_articles`; `postprocess/articles.py:article_column`; `output/readings.py:system_names`; words in `knowledge/field_names.json` (`profile_id`) |
| Infill of a drawing looked up in the tables | `postprocess/composites.py:_confirm_infills` |
| Variant linking | `postprocess/articles.py:link`, `linked_id` |
| printed_role | `postprocess/merge.py:_printed_role`; a column's name for its articles: `part_columns` of a table (the reader), `postprocess/articles.py:part_column` |
| System type | `knowledge/system_profiles.json` (the model), `postprocess/assembly.py:detail_outputs` (SG default) |
| Published format, zero questions | `output/published.py` |

## Tests

`tests/` runs offline (synthetic PDFs, a fake backend, no API calls). Two guards matter when changing code:

- **Golden master** (`tests/test_golden_master.py`): replays three saved runs (two real catalogues, a mock) and
  compares the published files byte for byte. A change meant to alter the output refreshes them with
  `CWC_GOLDEN_UPDATE=1`, and the diff of `tests/golden/*/expected` is reviewed in the same commit.
- **Checkpoint compatibility** (`tests/test_checkpoint_compatibility.py`): each saved golden run is taken up
  with `--reuse` and resumed in the same folder without a model call, and gives the same published files.
  A change to what a stage stores bumps its `STAGE_VERSIONS` entry by hand (reading_contract.py).
- The two catalogue PDFs are not in the repository: their golden tests are skipped without them, and
  fail with `CWC_REQUIRE_GOLDEN=1` (set it where the PDFs are).
- Layout: after `ruff format`, run `python tests/helpers/blank_lines.py` (one blank line between top-level
  definitions); no test checks it.
