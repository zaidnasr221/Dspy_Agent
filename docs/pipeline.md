# Pipeline

One command reads one PDF into one results folder, `<out>/<run-id>/`, where `<run-id>` comes from the PDF's
SHA-256. Running the same command again resumes: finished work is reused and not paid again.

## Stages

| # | Stage | What happens | Model call |
|---|---|---|---|
| 1 | Source | Download or copy the PDF, render pages, keep native text. | no |
| 2 | Local index | Page index, printed page numbers, OCR search text (for `--target-pages`). | no |
| 3 | Identity | Manufacturer, system and document name from the first five pages and the last. A failed identity does not stop the run: the regions are read without it, and the next run reads it again. | yes |
| 4 | Region plan | Split pages into regions (`units.json`). With `--target-pages`, add the pages they depend on ("see page 12", tables the drawing refers to). | no |
| 5 | Pilot | Two pages are read first, the richest table page and the richest drawing page (two of one kind when the catalogue has only one), and checked by a second call (source review) before the rest. A failed pilot stops the run. | yes |
| 6 | Reading | Each region is read once: page kind, details, parts, IDs, measurements, tables, relations, notes. Up to `--workers` regions at once. | yes |
| 7 | Relation check | Relations with at least one part that has a printed ID are verified by a second call. An answer that breaks the schema is asked for once more, as for a region and the source review. | yes |
| 8 | Scan check | The article numbers of scanned pages are compared with local OCR (needs the `ocr` extra); what the two do not agree on is a question. | no |
| 9 | Export | Plain Python: build the deliverables from the readings (below). | no |
| 10 | Publish | Write a snapshot under `snapshots/`, point `publication.json` at it, keep the previous one. | no |

## Export steps (stage 9)

1. **Collect** the readings of all regions (`proposals/`) with their review verdicts.
2. **Catalogue unit**: read the first pages' text (native, or the reader's transcription) for a unit note ("all dimensions in mm"), else mm. A length
   printed without a unit takes it.
3. **Edge offsets**: an offset printed on its own is linked to the edge value of the same article, page and
   rail.
4. **Article facts** (`catalogue_databases.build_databases`): one record per printed part with its facts;
   E/C is computed here (`edge_spacing.edge_to_centre`).
5. **Article index** (`articles.build_index`, `link`): the same ID on several pages is one article; a base ID
   drawn with one matching size is linked to its variant.
6. **Detail outputs** (`assembly.detail_outputs`): per detail, its articles (values picked in source order:
   table, profile sheet, the detail itself, the rest) and its verified relations, with the detail's system
   type.
7. **Catalogue merge** (`deliverables.build`): one record per article across the catalogue: source order,
   conflicts, `printed_role`, `constraint`, `depth`. If it cannot be built, the readings are kept, the two databases
   are empty and the run's status in `coverage.json` is `deliverables_failed`, with the reason.
8. **Placements** (`article_table`): per rail, end and condition: edge spacing, spacing, quantity.
9. **Publish format** (`published.publish`): numbers in mm or `[min, max]`, text where the value is a rule,
   approximate or conditional; zero questions; `references.json`.
10. **Answers**: `answers.json` from the results folder fills answered fields and closes their questions.
11. **Write** `data/article_db.json`, `relation_db.json`, `questions.json`, `references.json`, and the
    intermediate files under `data/internal/` (the full records only with `CWC_INTERMEDIATE_FILES=1`).

## Checkpoints and reading contracts

Each reading stage has a contract (`contracts/<stage>.json`): the prompt, the schema, the backend and model,
the knowledge files it reads and a stage version. A resume is refused when any of these changed, and names
what changed; read again in a new `--out`. Code that changes **what a stage stores** without changing its
prompt or schema bumps the stage version (`core/reading_contract.py`).

Export (stage 9) is not part of any contract: changing the export logic never forces a re-read. That is why
most rules are applied there.

## Budget

`--budget-usd` is a cumulative cap for the results folder. Before a call, its exact maximum cost (counted
input plus the output cap) is reserved; after the reply, it is settled from the reported usage. A call that
does not fit stops the run cleanly (`budget_stopped`); a rerun with a higher cap continues. With several
workers, a call waits for calls in flight to settle before giving up.

## Replay

`--replay --reuse <results folder>` rebuilds every output from saved readings with no model call. It is how
the golden master runs, how a change to the export logic is checked on real data, and how `answers.json` is
applied without paying again. The page index and images are taken from the saved results when they were made from the
same PDF by the same index version; only the other pages are indexed again.
