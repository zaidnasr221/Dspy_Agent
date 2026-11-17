# Facade catalogue extraction with DSPy

Reads curtain-wall catalogue PDFs (drawings, tables and callouts) and produces two
deliverables per catalogue:

- **ARTICLE DB**: one record per `profile_id` with `profile_role`, `article_type`
  (bar / piece / parameter), `depth`, `edge_spacing`, `spacing`, `quantity`, `material`,
  `finish`, `color` and everything else found (`other`).
- **ASSEMBLY DB**: one record per relationship between articles. `relation` is one of
  `clamped`, `bonded`, `fixed`, `supported`, `movement`, `insertion` or `other` (with a
  clarification). `fastener_assigned` is present only when `relation = fixed`.

The code is manufacturer-independent: system knowledge (CC / SG / semi-SG families,
synonyms, fastener families, axes) lives in `facade_dspy/knowledge/*.json`, not in Python.

## Setup

Python 3.11 or later, from the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test,ocr]"
Copy-Item .env.example .env   # then set OPENAI_API_KEY (or ANTHROPIC_API_KEY)
```

`ocr` is required for `--target-pages` (catalogue dependency search).

## Run

Every command that can call a model needs an explicit `--budget-usd`. Use a new
`--out` folder for each run; re-running the same command and folder resumes from the
saved checkpoints without paying again for completed work.

**Main pipeline: selected pages of a local PDF**

```powershell
.\.venv\Scripts\python.exe -m facade_dspy "data/<catalogue>.pdf" `
    --target-pages 51,62 --budget-usd 3 --out runs/<name>
```

- `--target-pages` takes physical PDF page numbers or ranges (`10-19,51`), not printed page numbers.
- `--index-only` builds the index locally with no model calls.
- `--replay --reuse <results>` rebuilds the outputs from saved results with no model calls.

**Fill missing fields with DSPy (after a main run)**

```powershell
.\.venv\Scripts\python.exe -m facade_dspy.extraction.dspy_steps runs/<name>/<run-id> `
    --out runs/<name>_dspy --budget-usd 1 --max-calls 50
```

Completes missing classification, FWR type, piece spacing and relation type. A value is
accepted only when the number is printed in a quote located on the page.

**Whole-page reader (alternative entry point)**

```powershell
.\.venv\Scripts\python.exe -m facade_dspy.whole_page.reader "data/<catalogue>.pdf" `
    --pages 51 62 --out runs/<name>_page --budget-usd 3 --reasoning-effort low
```

Add `--index <run>/data/internal/article_index.json` from the same catalogue to resolve
dimensions printed on support pages. `index_host_check` re-checks ambiguous cleat hosts
from the same run folder.

## Backends

| `--backend` | Default model | Key |
|---|---|---|
| `openai` (default) | `gpt-6.1-sol` | `OPENAI_API_KEY` |
| `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `claude-code` (experimental) | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `opencode` (experimental) | `openai/gpt-6.1-sol` | `OPENAI_API_KEY` |

`openai` and `anthropic` call the provider's API directly (OpenAI Responses, Anthropic
Messages): one call per read with the images, the input tokens are counted first, the exact
cost is reserved and the output is capped (`max_output_tokens` / `max_tokens`), so
`--budget-usd` is a real cap; the cost is settled from the reply's usage. `claude-code` runs the
`claude` CLI as a subprocess and is kept only as an experiment (estimated costs,
`--accept-cli-cost-estimates`). `opencode` is kept only as an experiment: it can take up to 6 steps per read,
reserves a flat estimate (needs `--accept-cli-cost-estimates`) and needs Node and the
`opencode-ai` package. Use it only when you choose it explicitly.

Direct-API prices (input, cached input, cache write, output per million tokens, the input limit
and any long-prompt tier) are in `facade_dspy/knowledge/model_prices.json`, one entry per model
with its provider. Any vision model listed there can be used with `--model` on its own backend;
an unlisted model is refused, so the budget is never computed with wrong prices.

Side tools (`extraction.dspy_steps`, `extraction.fixing_trace`, `whole_page.reader`,
`whole_page.host_check`, `refinement.*`) use the backend and model of the run they read
(its `model_selection.json`), or the defaults when they read a PDF directly. Override with
`--backend` / `--model` (CLI backends also need `--accept-cli-cost-estimates`).

`--model` overrides the default. `FACADE_BACKEND` / `FACADE_MODEL` can be set in `.env`.
A run folder is bound to one backend/model; switching needs a new folder.

## Output

```
<out>/<run-id>/data/
  article_db.json      ARTICLE DB
  article_table.json   article values grouped by profile_id, rail, and condition
  assembly_db.json     ASSEMBLY DB
  questions.json       values the source does not settle, for a reviewer
  review.json          reviewer view: one entry per profile_id with its values and relations
  internal/            intermediate files (detail outputs, article index, per-detail JSON)
```

The run root also contains `article_table_summary.md` with the article table grouped by page.

`review.json` is a pure projection of the two DB files: plain string values
(e.g. `"6 mm"`, `"max 300 mm"`), no boxes and no internal IDs. Its schema and the others
are in `schemas/`:

| Schema | File |
|---|---|
| `page_result.schema.json` | model reading of one page region |
| `article_record.schema.json`, `assembly_record.schema.json` | per-detail records |
| `detail_output.schema.json` | one detail (articles + assemblies) |
| `article_db.schema.json`, `assembly_db.schema.json` | article and assembly databases |
| `article_table.schema.json` | article values by rail and condition |
| `review.schema.json` | reviewer view |

`python -m facade_dspy.contracts.contract_files` regenerates them from the Pydantic models in
`facade_dspy/schema.py`; a test fails if they drift.

## Rules worth knowing

- Every value is evidence-based: printed on the page or explicitly derived. Unknowns stay
  empty and become questions; nothing is guessed.
- `spacing` and `edge_spacing` exist only for pieces. For bars and parameters (gaskets),
  any printed spacing is kept in `other`.
- System (CC / SG / semi-SG) is decided per detail from the parts present; semi-SG is
  split by axis (mullion vertical, transom horizontal).
- Extracted data is a proposal. A technical reviewer checks `review.json` against the PDF.
- Reviewed corrections live in `facade_dspy/knowledge/reviewed_corrections.json` and apply
  only to the document with the matching hash.
- Changing prompts, `rules.py`, `schema.py`, `normalize.py`, `queue.py` or the knowledge
  files changes checkpoint hashes. Add the compatibility entry in
  `facade_dspy/checkpoint_compat.py`, or old runs will refuse to resume without re-reading.

## Tests

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Offline only: synthetic PDFs and a fake backend, no API calls. Passing tests prove the
software contract, not extraction accuracy on a real catalogue.
`evaluation/mock_alupco_pipeline.py` runs the whole pipeline on a synthetic 5-page PDF
with zero network calls.
