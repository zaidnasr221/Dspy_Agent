# Facade catalogue extraction with DSPy

Reads curtain-wall catalogue PDFs (drawings, tables and callouts) and produces two
deliverables per catalogue:

- **ARTICLE DB** (`article_db.json`): one record per `profile_id` with `profile_role`,
  `article_type` (bar / piece / parameter), `depth`, `edge_spacing`, `spacing`, `quantity`,
  `material`, `finish`, `color` and everything else found (`other`).
- **ASSEMBLY DB** (`assembly_db.json`): one record per relationship between articles.
  `relation` is one of `clamped`, `bonded`, `fixed`, `supported`, `movement`, `insertion` or
  `other` (with a clarification). `fastener_assigned` is present only when `relation = fixed`.

Both are **proposals for a technical reviewer**. The reviewer checks `data/review.json`
(the same content as plain strings) or `review.html` against the PDF, answers
`data/questions.json`, and only then are the values accepted. The accepted `article_db.json` and
`assembly_db.json` are meant to be loaded into a central database that is still being built;
until it exists, the reviewed files themselves are the deliverable.

The code is manufacturer-independent: system knowledge (CC / SG / semi-SG families,
synonyms, fastener families, axes) lives in `facade_dspy/knowledge/*.json`, not in Python.

## Setup

Python 3.14 or later (as the rest of CWC), from the repository root:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test,ocr]"
Copy-Item .env.example .env   # then set OPENAI_API_KEY (or ANTHROPIC_API_KEY)
```

- `ocr` is required for `--target-pages` (catalogue dependency search).
- The install adds a `facade-extract` command (same as `python -m facade_dspy`), and
  `.\run.ps1 <args>` runs the main pipeline with the local `.venv`.
- The default backend (`openai`) needs only the API key. The experimental CLI backends need
  extra tools; see *Backends*.

## Run

Every command that can call a model needs an explicit `--budget-usd`: the **cumulative** cap
for that output folder (all reruns of it together, read from its `cost_ledger.json`).

**Main pipeline**

```powershell
# selected pages (physical PDF page numbers or ranges, not printed page numbers)
.\.venv\Scripts\python.exe -m facade_dspy "data/<catalogue>.pdf" `
    --target-pages 51,62 --budget-usd 3 --out runs/<name>

# a whole catalogue: leave out --target-pages; --workers reads regions in parallel after the pilot
.\.venv\Scripts\python.exe -m facade_dspy "data/<catalogue>.pdf" `
    --budget-usd 20 --workers 4 --out runs/<name>
```

The input can be a local path, a `file://` URL or an HTTP(S) URL. Results go to
`<out>/<run-id>/`, where `<run-id>` is the first 20 hex characters of the PDF's SHA-256, so
the same PDF always lands in the same folder.

| Flag | What it does |
|---|---|
| `--target-pages 10-19,51` | Read only these pages (plus the pages they depend on, found by OCR search). |
| `--pilot-pages 3,4` | Pages read first and source-checked before the rest; a failed pilot stops the run (with `--target-pages` too). |
| `--workers N` | Read N regions at once after the pilot. |
| `--retry-failed` / `--retry-pages 51,62` | Read again the failed jobs (all, or of these pages) in the same `--out`. A saved reply is replayed for free; add `--fresh-read` to pay for a new read instead. |
| `--relation-feedback` | Recheck uncertain or unanswered relations with one more model call. |
| `--trace-fixing-paths` | Trace empty fixing paths in tight details. |
| `--index-only` | Download, render and index locally, with no model calls. |
| `--replay --reuse <results>` | Rebuild the outputs from saved results, with no model calls. |
| `--compare <results>` | Compare with another document's results. |
| `--export-zip <path>` | Also write a data-only ZIP of the results. |
| `--profile` | Save stage timings and a Pyinstrument HTML report. |
| `--mlflow-db <file>` | Log DSPy and pipeline traces to a local MLflow SQLite database. |
| `--backend`, `--model`, `--reserve-usd`, `--cli-budget-usd`, `--accept-cli-cost-estimates` | See *Backends*. |

`python -m facade_dspy --help` lists every flag.

**Resuming.** Running the same command on the same `--out` resumes: completed work is reused
from its checkpoints and saved replies and is not paid again. This holds for the main pipeline
and for `dspy_steps`. A run folder is bound to one
backend and model.

**Cost.** With the default `gpt-6.1-sol` (reasoning `low`), a full 110-page catalogue cost
**11.83 USD in 172 calls, about 0.11 USD per page** (the full ALUPCO catalogue, run
`test_results/alupco_full_api_classification`, from its `cost_summary.json`); a few selected
pages cost well under 1 USD. Set `--budget-usd` to about `0.15 × pages` for a first run. The run stops cleanly
(`budget_stopped`) when the next call would not fit, and a rerun with a higher budget
continues. `cost_summary.json` shows what was spent.

**Fill missing fields with DSPy (after a main run)**

```powershell
.\.venv\Scripts\python.exe -m facade_dspy.extraction.dspy_steps runs/<name>/<run-id> `
    --out runs/<name>_dspy --budget-usd 1 --max-calls 50
```

A rerun on the same `--out` reuses accepted steps (only while the prompt, schema, backend and model are
unchanged) and tries rejected or failed steps again. `--max-calls` counts paid calls only, so with more
gaps than `--max-calls` each rerun moves on to the next ones.

Completes missing drawing classification, FWR type, piece spacing and relation type. A value
is accepted only when the number is printed in a quote located on the page. Each finished step
is saved as it completes; rerunning with the same `--out` only runs the rest.

## Backends

| `--backend` | Default model | Key | Extra requirement |
|---|---|---|---|
| `openai` (default) | `gpt-6.1-sol` | `OPENAI_API_KEY` | none |
| `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` | none |
| `claude-code` (experimental) | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` | `claude` CLI, `--accept-cli-cost-estimates` |
| `opencode` (experimental) | `openai/gpt-6.1-sol` | `OPENAI_API_KEY` | `opencode` binary, `--accept-cli-cost-estimates` |

`openai` and `anthropic` call the provider's API directly (OpenAI Responses, Anthropic
Messages): one call per read with the images, the input tokens are counted first, the exact
cost is reserved and the output is capped (`max_output_tokens` / `max_tokens`), so
`--budget-usd` is a real cap; the cost is settled from the reply's usage. An error status from the
provider releases the reservation. A request that was sent but got no reply (a timeout) keeps its
reservation until the end of the run, then it is released and listed in `cost_summary.json` as
`unverified_calls` / `unverified_reserved_usd`: its real cost is unknown, so check it on the provider's
usage page.

The CLI backends are experiments with estimated costs:

- `claude-code` runs the `claude` CLI as a subprocess. Install it with
  `npm install -g @anthropic-ai/claude-code` (or locally under
  `.local_setup/claude/`); it uses `ANTHROPIC_API_KEY`, not a subscription login.
- `opencode` needs Node and the `opencode` binary from the npm package `opencode-ai`, version
  `>=1.19,<2` (`npm install -g opencode-ai@1`, or locally under `.local_setup/opencode/`). It
  can take up to 6 steps per read and reserves a flat estimate.

Both CLI backends reserve `--reserve-usd` (default 0.5 USD) from the budget before each call,
because their cost is only known afterwards; `--cli-budget-usd` (default 0.15 USD, below
`--reserve-usd`) is the stop threshold passed to Claude Code. The direct-API backends ignore
`--reserve-usd`: they reserve the exact maximum cost of each call (counted input plus the output
cap at the table price).

Direct-API prices (input, cached input, cache write, output per million tokens, the input limit
and any long-prompt tier) are in `facade_dspy/knowledge/model_prices.json`, one entry per model
with its provider. Any vision model listed there can be used with `--model` on its own backend;
an unlisted model is refused, so the budget is never computed with wrong prices.

Side tools (`extraction.dspy_steps`, `extraction.fixing_trace`, `refinement.*`) use the backend and
model of the run they read (its `model_selection.json`), or the defaults when they read a PDF
directly. Override with `--backend` / `--model` (CLI backends also need `--accept-cli-cost-estimates`).

Environment variables (in `.env` or the shell):

| Variable | Use |
|---|---|
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | API keys. |
| `FACADE_BACKEND`, `FACADE_MODEL` | Default backend and model instead of `openai` / `gpt-6.1-sol`. |
| `FACADE_OCR_CACHE` | Folder for the OCR search cache (default `.cache/search_ocr`). |
| `FACADE_OCR_WORKERS` | OCR processes for the dependency search (default: CPU count − 1, at most 4). |

## Output

```
<out>/pipeline.log            everything the run printed
<out>/<run-id>/
  data/
    article_db.json           ARTICLE DB
    assembly_db.json          ASSEMBLY DB
    article_table.json        article values grouped by profile_id, rail and condition
    review.json               reviewer view: one entry per profile_id with its values and relations
    questions.json            values the source does not settle, for the reviewer
    internal/                 intermediate files (detail outputs, article index, per-detail JSON)
  review.html                 report for the reviewer (open this first)
  article_table_summary.md    the article table grouped by page
  coverage.json               status of the run, which pages are complete / remaining, and why each
                              missing region is missing (missing_regions: job status, error type/message)
  cost_summary.json           budget, spent and reserved amounts
  cost_ledger.json            one row per paid call
  publication.json            which snapshot is the current published result
  snapshots/                  the current published result and the one before it, kept unchanged
                              (older ones are deleted after each successful publish)
  model_selection.json        backend and model the folder is bound to
  contracts/                  reading contract of each stage (what its checkpoints depend on)
  source.pdf, images/, proposals/, reviews/, raw_responses/ ...   inputs, readings and receipts
```

`review.json` is a pure projection of the two DB files: plain string values
(e.g. `"6 mm"`, `"max 300 mm"`), no boxes and no internal IDs. The JSON Schemas of the
published files are in `schemas/`; each field of `review.schema.json` has a description:

| Schema | File |
|---|---|
| `article_db.schema.json` | `data/article_db.json` |
| `assembly_db.schema.json` | `data/assembly_db.json` |
| `article_table.schema.json` | `data/article_table.json` |
| `review.schema.json` | `data/review.json` |

`python -m facade_dspy.contracts.contract_files` regenerates them from the Pydantic models in
`facade_dspy/contracts/schema.py` and `facade_dspy/contracts/article_table_schema.py`; a test
fails if they drift.

## Rules worth knowing

- Every value is evidence-based: printed on the page or explicitly derived. Unknowns stay
  empty and become questions; nothing is guessed.
- `depth` is the bar's or piece's own depth. A size printed beside an article that is not its depth is its
  `constraint`: a parameter's size (gasket "5 mm") or a printed range of any article ("6-7 mm" as
  [min, max]). `knowledge/printed_size.json` lists the size properties; different printed sizes are a
  conflict. `constraint` is in `article_db.json` and `article_table.json`, next to `depth`.
- A minimum and a maximum printed for the same place (rail, rail end, condition) are one interval.
- An article's own fields (role, type, depth, material, finish, color) come from its article table first,
  then from printed text in the drawing; a drawing that prints another value is a conflict. The role
  printed in a table's Description-like column (`knowledge/table_roles.json`) decides over the drawing.
  Nothing is taken from the drawn shape alone: a part with no printed ID or table row keeps role `other`
  ("role not printed") and no type. A part with a printed edge distance or spacing along a rail is a piece.
  Installation fields (edge_spacing, spacing, quantity) and relationships come from the drawing.
- The reader and the reviewer see every class of `knowledge/classes.json` with its description; a gasket
  whose side is not shown is `gasket`.
- `article_type` follows the printed description over how often a layout draws the part: continuous,
  integrated into a sealant or joint, or per length means bar (parameter for gaskets, sealants, tapes);
  clipped or fixed at points means piece. Same rule in the reading prompt and in dspy_steps' ClassifyFWR.
- `spacing` and `edge_spacing` exist only for pieces. For bars and parameters (gaskets),
  any printed spacing is kept in `other`.
- `edge_spacing` is end-to-centre (E/C) in mm, computed in one place
  (`catalogue/edge_spacing.py:edge_to_centre`) for `article_db.json`, `article_table.json`, the
  assembly view and `dspy_steps`. Measured to a dimension line, the printed offset is added with its
  sign (positive inward); value and offset are each converted to mm. No rail end shown: the value applies
  to both x0 and x1. Inputs keep their signs; a negative result is illogical, so it
  takes its absolute value and is raised as `edge_spacing_abs_corrected` for review of the reading.
  An interval with a negative limit is not made positive (that would collapse the range): it stays a
  question.
  An offset printed on its own ("toggle offset 30") is linked to the edge value of the same article, page
  and rail once, before both outputs are built; an edge value for all rails gets each rail's offset in
  the article table and stays unresolved in `article_db.json`.
- A length printed without a unit (or an offset printed on its own) takes the catalogue's base unit from a note on its first pages
  ("all dimensions in mm", native or search-OCR text, `knowledge/catalogue_unit.json`), else mm; recorded in
  `data/internal/catalogue_unit.json`, and the measurement is marked `unit_source: catalogue`. This is applied when the outputs are built, so it never changes a
  reading contract.
- System (CC / SG / semi-SG) is decided per detail from the parts present; semi-SG is
  split by axis (mullion vertical, transom horizontal).
- Catalogues are read in English. A stray non-English printed word does not reject a page, but
  controlled values (roles, relation types, page kinds) and units are always the English vocabulary.
- Reviewed corrections live in `facade_dspy/knowledge/reviewed_corrections.json` and apply
  only to the document with the matching hash.
- Checkpoints depend on each stage's **reading contract** (`<run-id>/contracts/<stage>.json`): the
  prompt text and JSON schema sent to the model, the backend and model in use, the knowledge files
  and a stage version. Editing code (comments, refactors, an unused backend) never blocks a resume.
  A changed prompt, schema, model or knowledge file refuses the resume and names what changed; use
  a new `--out` to read again. When code changes **what a stage produces** without changing its
  prompt or schema (parsing, pruning, validation, normalisation, verdict rules), bump that stage in
  `STAGE_VERSIONS`, or a backend's request in `BACKEND_REQUEST_VERSIONS`, in
  `facade_dspy/core/reading_contract.py`. `tests/test_stage_versions.py` pins the code of each stage
  (comments and docstrings excluded) and fails when it changes while the version does not; then bump
  the version and run `python tests/helpers/stage_pins.py`, or, for a change that cannot alter the
  output, `python tests/helpers/stage_pins.py --output-unchanged <stage>` and say why in the commit.
- Every resume checks all four stage contracts (identity, extraction, review, relation check), even
  for a stage that never ran in that run: editing `REVIEW_RULES`, for example, refuses the whole run.
- With `--trace-fixing-paths`, the extraction contract also holds the fixing-trace prompt and schema.
- Runs written before reading contracts migrate once on their first resume, only when every source
  file they recorded is the last version before contracts (`facade_dspy/core/legacy_checkpoints.py`,
  frozen) and their stage contract has not changed since contracts were introduced. Otherwise the
  run is refused with the reason, before any model call; use a new `--out`.

## Tests

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Offline only: synthetic PDFs and a fake backend, no API calls; tests must never read the
repository `.env`. Passing tests prove the software contract, not extraction accuracy on a real
catalogue.

`evaluation/mock_alupco_pipeline.py` runs the whole pipeline with a fake model and zero network
calls on five pages of the real ALUPCO catalogue (`--pages` takes exactly five). Run it from the
repository root:

```powershell
.\.venv\Scripts\python.exe evaluation/mock_alupco_pipeline.py --pdf "data/<alupco>.pdf" `
    --pages 1 12 13 14 15 --out runs/mock
```
