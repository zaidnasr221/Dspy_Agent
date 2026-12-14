# Facade catalogue extraction with DSPy

Reads curtain-wall catalogue PDFs (drawings, tables and callouts) and produces two
deliverables per catalogue:

- **ARTICLE DB** (`article_db.json`): one record per `profile_id` with its `printed_role`,
  `depth`, `constraint`, `constraint_angle` (in degrees), `material`, `finish`, `color`,
  `placements` (per detail, rail and condition: `edge_spacing` per end, `spacing`, `quantity`)
  and everything else printed (`other`, with what a count is per as `quantity_basis`). Values are numbers in mm or `[min, max]`,
  e.g. `{"x0": [100, 150], "x1": [100, 150]}`; a printed rule such as `"d"` stays text.
- **RELATION DB** (`relation_db.json`): one record per detail (page, title, view, position, `system`) with its
  relations and its printed angles (`assembly_constraint_angle`, each between two parts or for the whole
  detail). A part without a printed `profile_id` has no article record; it appears only inside a relation (beside
  a numbered part, or beside another part named in print) or an angle.
  `relation` is one of `clamped`, `bonded`, `fixed`, `supported`, `movement`, `insertion` or
  `other: <clarification>`. `fastener` is given only when `relation = fixed`.

Conflicts, missing fields and the evidence of each value are not in the deliverables: they are in
`data/questions.json` for the reviewer. `data/references.json` lists every place each `profile_id` was read.

How it works and why: [docs/](docs/README.md) (architecture, pipeline, output format, and the decision
record [docs/adr/0001-classification-data-rules.md](docs/adr/0001-classification-data-rules.md)).

Both are **proposals for a technical reviewer**. The reviewer checks the deliverables against the PDF, answers
`data/questions.json` in `answers.json` (in the results folder; the next run or replay applies it), and only
then are the values accepted. The accepted `article_db.json` and
`relation_db.json` are meant to be loaded into a central database that is still being built;
until it exists, the reviewed files themselves are the deliverable.

The code is manufacturer-independent: printed wording (markers, units, routing) lives in
`facade_dspy/knowledge/*.json`, not in Python. Parts are never classified from their names.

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
- The default backend (`openai`) needs only the API key; see *Backends*.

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
    --budget-usd 20 --workers 8 --out runs/<name>
```

The input can be a local path, a `file://` URL or an HTTP(S) URL. Results go to
`<out>/<run-id>/`, where `<run-id>` is the first 20 hex characters of the PDF's SHA-256, so
the same PDF always lands in the same folder.

| Flag | What it does |
|---|---|
| `--target-pages 10-19,51` | Read only these pages (plus the pages they depend on, found by OCR search). |
| `--pilot-pages 3,4` | Pages read first and source-checked before the rest; a failed pilot stops the run (with `--target-pages` too). |
| `--workers N` | Read N regions at once after the pilot (1-8, default 8). |
| `--retry-failed` / `--retry-pages 51,62` | Read again the failed jobs (all, or of these pages) in the same `--out`. A saved reply is replayed for free; add `--fresh-read` to pay for a new read instead. |
| `--relation-feedback` | Recheck uncertain or unanswered relations with one more model call. |
| `--index-only` | Download, render and index locally, with no model calls. |
| `--replay --reuse <results>` | Rebuild the outputs from saved results, with no model calls. |
| `--export-zip <path>` | Also write a data-only ZIP of the results. |
| `--backend`, `--model` | See *Backends*. |

`python -m facade_dspy --help` lists every flag.

**Resuming.** Running the same command on the same `--out` resumes: completed work is reused
from its checkpoints and saved replies and is not paid again. This holds for the main pipeline
and for `dspy_steps`. A run folder is bound to one
backend and model.

**Cost.** With the default `gpt-6.1-sol` (reasoning `low`), a full 110-page catalogue cost
**11.83 USD in 172 calls, about 0.11 USD per page** (the full ALUPCO catalogue, run
`test_results/alupco_full_api_classification`, from its `cost_summary.json`); a few selected
pages cost well under 1 USD. The default is now `gpt-6.2-astra` (reasoning `medium`): its token prices are 4x those of
`gpt-6.1-sol` and medium reasoning writes more tokens, so expect roughly 4-6x that cost; `--model gpt-6.1-sol`
still works. Set `--budget-usd` to about `0.15 × pages` (sol) or `0.8 × pages` (astra) for a first run. The run stops cleanly
(`budget_stopped`) when the next call would not fit, and a rerun with a higher budget
continues. `cost_summary.json` shows what was spent.

**Propose fields for the names left in other (after a main run, for review only)**

```powershell
.\.venv\Scripts\python.exe -m facade_dspy.extraction.field_map runs/<name>/<run-id> --budget-usd 1
```

Sends the names left in `other` that no field takes to the model (text only, one call per 150 names) and writes
`field_mapping/field_map_proposals.json` and `field_mapping/field_map_review.csv` (proposed field, reason,
values, an empty `approved` column) in the results folder. It changes no output; a rerun asks only new names.

**Fill missing fields with DSPy (after a main run)**

```powershell
.\.venv\Scripts\python.exe -m facade_dspy.extraction.dspy_steps runs/<name>/<run-id> `
    --out runs/<name>_dspy --budget-usd 1 --max-calls 50
```

A rerun on the same `--out` reuses accepted steps (only while the prompt, schema, backend and model are
unchanged) and tries rejected or failed steps again. `--max-calls` counts paid calls only, so with more
gaps than `--max-calls` each rerun moves on to the next ones.

Completes missing drawing classification, spacing (on pages that print spacing words) and relation type. A value
is accepted only when the number is printed in a quote located on the page. Each finished step
is saved as it completes; rerunning with the same `--out` only runs the rest.

The saved run is replayed (no reading call) and the steps fill its details before the deliverables are built,
so `--out/data` is published by the main export: placements, catalogue unit, `answers.json`, questions and
references are the same as in the main run. The replayed run is kept in `--out/run`.

## Backends

| `--backend` | Default model | Key | Extra requirement |
|---|---|---|---|
| `openai` (default) | `gpt-6.2-astra` (reasoning medium) | `OPENAI_API_KEY` | none |
| `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` | none |

`openai` and `anthropic` call the provider's API directly (OpenAI Responses, Anthropic
Messages): one call per read with the images, the input tokens are counted first, the exact
cost is reserved and the output is capped (`max_output_tokens` / `max_tokens`), so
`--budget-usd` is a real cap; the cost is settled from the reply's usage. An error status from the
provider releases the reservation. A request that was sent but got no reply (a timeout) keeps its
reservation until the end of the run, then it is released and listed in `cost_summary.json` as
`unverified_calls` / `unverified_reserved_usd`: its real cost is unknown, so check it on the provider's
usage page. The side tool `dspy_steps` does the same at the end of its run, even one
that stops on an error; a `dspy_steps` rerun in the same `--out` also releases what a killed run left held.

Each call reserves its exact maximum cost (counted input plus the output cap at the table price).

Direct-API prices (input, cached input, cache write, output per million tokens, the input limit
and any long-prompt tier) are in `facade_dspy/knowledge/model_prices.json`, one entry per model
with its provider. Any vision model listed there can be used with `--model` on its own backend;
an unlisted model is refused, so the budget is never computed with wrong prices.

The side tool `extraction.dspy_steps` uses the backend and
model of the run they read (its `model_selection.json`), or the defaults when they read a PDF
directly. Override with `--backend` / `--model`.

Environment variables (in `.env` or the shell):

| Variable | Use |
|---|---|
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | API keys. |
| `FACADE_BACKEND`, `FACADE_MODEL` | Default backend and model instead of `openai` / `gpt-6.2-astra`. |
| `FACADE_OCR_CACHE` | Folder for the OCR search cache (default `.cache/search_ocr`). |
| `FACADE_OCR_WORKERS` | OCR processes for the dependency search (default: CPU count − 1, at most 4). |

## Output

```
<out>/pipeline.log            everything the run printed
<out>/<run-id>/
  data/
    article_db.json           ARTICLE DB
    relation_db.json          RELATION DB
    questions.json            for the reviewer: conflicts, missing fields, zero values and open questions
    references.json           every place each profile_id was read
    internal/                 intermediate files: the full records the deliverables are projected from
                              (catalogue_articles.json, catalogue_assemblies.json, article_table.json),
                              detail outputs, article index, per-detail JSON
  coverage.json               status of the run, which pages are complete / remaining, and why each
                              missing region is missing (missing_regions: job status, error type/message)
  cost_summary.json           budget, spent and reserved amounts
  cost_ledger.json            one row per paid call
  publication.json            which snapshot is the current published result
  answers.json                written by the reviewer: answers applied by the next run (docs/output-format.md)
  snapshots/                  the current published result and the one before it, kept unchanged
                              (older ones are deleted after each successful publish)
  model_selection.json        backend and model the folder is bound to
  contracts/                  reading contract of each stage (what its checkpoints depend on)
  source.pdf, images/, proposals/, reviews/, raw_responses/ ...   inputs, readings and receipts
```

The JSON Schemas of the published files are in `schemas/`:

| Schema | File |
|---|---|
| `article_db.schema.json` | `data/article_db.json` |
| `relation_db.schema.json` | `data/relation_db.json` |

`python -m facade_dspy.contracts.contract_files` regenerates them from the Pydantic models in
`facade_dspy/contracts/published_schema.py`; a test
fails if they drift.

## Rules worth knowing

- Every value is evidence-based: printed on the page or explicitly derived. Unknowns stay
  empty and become questions; nothing is guessed.
- There is no article type (bar / piece / parameter): it was removed (engineering decision).
- `depth`: a depth printed as a depth ("Depth 50 mm"), else 2 x |edge offset| in mm, else null. Any other
  size printed for an article is its `constraint` (gasket "5 mm", "6-7 mm" as [min, max], "Ø8" as 8).
  `knowledge/printed_size.json` lists the size properties and the depth words. An angle (the number with the
  degree sign) is never a size: an article's is its `constraint_angle`, a drawing's is the detail's
  (`knowledge/printed_angle.json`).
- Values are chosen in source order: article table, single-component (profile) page, the detail, the rest. A
  conflict (two values on two pages) keeps the higher source's value with a question; two values from the
  same level give null with a question. Values differing on one page are all kept (`a | b`).
  See [docs/adr/0001-classification-data-rules.md](docs/adr/0001-classification-data-rules.md).
- A minimum and a maximum printed for the same place (rail, rail end, condition) are one interval.
- An article's own fields (material, finish, color) come from its article table first,
  then from printed text in the drawing. `printed_role` comes only from a table or a single-component page.
  Nothing is taken from the drawn shape alone.
  Installation fields (edge_spacing, spacing, quantity) follow the same source order at each rail and condition
  (the article table's placements too); relationships come from the drawing.
- `spacing` and `edge_spacing` are kept for any article they are printed for.
- `edge_spacing` is end-to-centre (E/C) in mm, computed in one place
  (`catalogue/edge_spacing.py:edge_to_centre`) for `article_db.json`, the
  assembly view and `dspy_steps`. Measured to a dimension line, the printed offset is added with its
  sign (positive inward); value and offset are each converted to mm. With no offset printed on that side,
  the printed value is the E/C. No rail end shown, or one end printed alone: the value applies to both x0 and x1. Inputs keep their signs; a negative result is illogical, so it is published as
  its absolute value with no mark (an interval's limits too, re-ordered lowest first).
  An offset printed on its own ("toggle offset 30") is linked to the edge value of the same article, page
  and rail once, before both outputs are built; an edge value for all rails gets each rail's offset in
  the article table and stays unresolved in `article_db.json`.
- A length printed without a unit (or an offset printed on its own) takes the catalogue's base unit from a note on its first pages
  ("all dimensions in mm", native or search-OCR text, `knowledge/catalogue_unit.json`), else mm; recorded in
  `data/internal/catalogue_unit.json`, and the measurement is marked `unit_source: catalogue`. This is applied when the outputs are built, so it never changes a
  reading contract.
- System type (CC / SG) is set per detail: a pressure plate or a cover cap (read by the model) = CC, any other
  assembly detail = SG; null for views that are not an assembly. It is never computed from part names.
- A fastener's type is as the reader read it; a part is a fastener when the reader drew it as one.
- Nothing is measured from the drawing's lines: every value is printed.
- Catalogues are read in English. A stray non-English printed word does not reject a page, but
  controlled values (roles, relation types, page kinds) and units are always the English vocabulary.
- Checkpoints depend on each stage's **reading contract** (`<run-id>/contracts/<stage>.json`): the
  prompt text and JSON schema sent to the model, the backend and model in use, the knowledge files
  and a stage version. Editing code (comments, refactors, an unused backend) never blocks a resume.
  A changed prompt, schema, model or knowledge file refuses the resume and names what changed; use
  a new `--out` to read again. When code changes **what a stage produces** without changing its
  prompt or schema (parsing, pruning, validation, normalisation, verdict rules), bump that stage in
  `STAGE_VERSIONS`, or a backend's request in `BACKEND_REQUEST_VERSIONS`, in
  `facade_dspy/core/reading_contract.py`; nothing checks this for you, so say in the commit why a
  stage version was or was not bumped. `tests/test_checkpoint_compatibility.py` checks that the saved golden
  runs still load and resume without a model call and give the same published files.
- Every resume checks all four stage contracts (identity, extraction, review, relation check), even
  for a stage that never ran in that run: editing `REVIEW_RULES`, for example, refuses the whole run.
- A run written before reading contracts cannot be verified and is refused before any model call;
  use a new `--out`.
- What is done is kept in one file, `<run-id>/work/jobs.json` (with `queue.json` and `attempts.json` as
  readable views). A run written by the earlier SQLite queue (`work/queue.sqlite`) is not resumed: replay
  its saved readings with `--replay --reuse <run folder>`, or use a new `--out` to read again.

## Tests

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Offline only: synthetic PDFs and a fake backend, no API calls; tests must never read the
repository `.env`. Passing tests prove the software contract, not extraction accuracy on a real
catalogue.
