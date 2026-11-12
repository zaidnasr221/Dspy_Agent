# paid pilot and re-read preparation

READY — awaiting budget approval. No paid API calls have been made. Execution is also blocked by the absent approved PDF and historical cost ledger in this isolated worktree. Final offline validation is recorded separately in [REFACTOR_LOG.md](REFACTOR_LOG.md).

## Main pilot: physical pages 51 and 62

From E:/projects_DomApp/details_ocr_graph/facade_dspy_refactor, after providing the approved PDF and an explicitly authorized API key in the environment:

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
.\.venv\Scripts\python.exe -m facade_dspy.cli "data/ALUPCO50SG CAT.(3rd ED 2011).pdf" --backend openai --model gpt-6.1-sol --target-pages 51,62 --budget-usd 3 --out test_results/refactor_pilot_51_62
```

Use a fresh output directory. Do not overwrite historical runs. The target page numbers are physical PDF pages, not printed catalogue numbering. Explicit support references are retained; the source PDF is needed to determine their actual pages and unit count.

## Whole-page comparison pilot

A separately approved alternative command, also using a fresh directory:

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
.\.venv\Scripts\python.exe -m facade_dspy.index_dspy_pilot "data/ALUPCO50SG CAT.(3rd ED 2011).pdf" --pages 51 62 --out test_results/refactor_whole_page_51_62 --budget-usd 3 --reasoning-effort low
```

As written, this command has no pre-existing article index: it schedules exactly two page-reader modules. Missing lookups remain questions. For a comparison with indexed support resolution, supply --index with the newly approved same-catalogue article_index.json; its actual path and source facts must be checked after the main pilot. That adds zero to two dependency-resolution modules for these two pages. Host checks remain a separate existing command and are not included in this estimate.

The two $3 flags are separate run ceilings, NOT a shared $3 allowance. Do not run both under one $3 approval; agree a combined allocation first. Neither command has been executed here.

## Calls and cost: explicit assumptions, not a fabricated exact quote

Main pipeline nominal generations = 1 identity + N extraction + R relationship checks + P source reviews. N includes actual leaf/support units. Each uncached generation also makes an input-token counting request. Truncation/recovery may add attempts. With no source PDF or cost_ledger.json history, the exact N/R/P and measured cost cannot be determined offline.

Using the rates embedded in the current code only (not independently verified current provider prices): uncached input $2/M, cached input $0.10/M, output $10/M. Main caps are identity 1,500, extraction 16,000, relation check 8,000, low-effort review 5,000 output tokens. A nominal N=2,R=2,P=2 gives 7 generation + 7 counting requests and at most $0.595 output-token cost, plus inputs. N=4,R=4,P=2 gives 11 + 11 requests and $1.075 output-token cost, plus inputs. These are scenarios, not the actual ALUPCO call plan.

Whole-page command as written: 2 modules, normally 2 generations + 2 counting requests; at most 4 generations if both responses require the existing truncation fallback. Nominal capped output component $0.10; both fallbacks included $0.42, plus inputs. With two support-resolution modules: nominal 4 generations + 4 counting requests, output component $0.20; all four fallbacks included 8 generations and $0.84, plus inputs. Billing/transport retries are additional and constrained by the scheduling budget.

Before approving a paid execution: provide the PDF and authorized cost history, inspect target/support scope locally, replace these scenarios with the measured token/history estimate, and verify current provider rates. Unknown call counts and input costs are intentionally not represented as exact values.

## Re-read decision

- Main production extraction models/prompts did not change; typed transport and export changes preserve completed checkpoints. Existing evidence can be re-exported/replayed without new model calls when its recorded inputs remain compatible. A changed support-page set is changed evidence and must not be silently treated as unchanged. supplementary completion supplementary completion now rejects unlocated or unprinted values/units/bounds.
- Whole-page ReadDrawing/ResolveDrawingDependencies now request fabrication, printed properties, piece spacing/quantity and fixing paths. Reading version 2 plus schema/signature/image/index fingerprints rejects legacy/stale checkpoints BEFORE a paid call. Old output directories are not migrated or automatically re-read.
- First approved fresh re-read scope is pages 51 and 62. The remainder of the catalogue is not scheduled. A wider page list, dependency count, usage estimate and separate budget approval are required before widening it.
- After each paid pilot, validate the four public JSONs and have the technical reviewer inspect review.json against the PDF. Synthetic tests do not establish extraction accuracy.
