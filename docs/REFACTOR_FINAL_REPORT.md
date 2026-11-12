# Generic extraction pipeline — implementation reference

The implementation remains uncommitted in the isolated refactor worktree. No paid extraction API calls, commit, push or merge were performed. Protected branches were preserved.

The implementation added evidence-based system classification, catalogue-wide table/callout linking, piece-only spacing, explicit support-page retention, independent fixing/path uncertainty, document-hash-scoped reviewed corrections, typed DSPy transport, evidence rewards, common database exports, a reviewer schema, and resumable whole-page extraction.

The public data directory contains exactly article_db.json, assembly_db.json, questions.json, review.json and internal/. Internal data retains detailed outputs, article and assembly records, the article index and detail files. Reviewer output is derived only from the two databases.

The completed implementation validation recorded **299 passed, 4 skipped, 0 failed**. The four skips require the absent optional reviewed catalogue labels. The cleanup baseline subsequently recorded **298 passed, 4 skipped, 1 CLI subprocess timeout** before any source changes. Cleanup validation and final status are recorded in [the execution log](REFACTOR_LOG.md).

Independent review findings were fixed with regressions covering lossless numeric formatting, counterpart occurrences with the same article number, qualified dependency facts, subset resume preservation, and exact evidence units/bounds. No tests were weakened or skipped to fix these findings.

A synthetic five-page simulation passed interruption/resume, offline replay and archive validation: zero network calls and eight committed steps preserved through an intentional interruption. A saved-run resume made zero new model calls; replay did not construct a model backend. Temporary logs, synthetic PDFs and sample output folders are not retained as project files.

Both pipelines' synthetic output samples passed JSON Schema and Pydantic validation and deterministic reviewer regeneration. The main example contained eight article records and three relationships; the whole-page example contained three article records and one relationship. These were software demonstrations, not ALUPCO accuracy evidence.

Real-catalogue validation remains pending: supply an approved original PDF and explicit API budget before executing the [pilot preparation](API_PILOT_PREPARATION.md). No accuracy percentage is claimed. Exact adaptive call counts and input costs require the source scope and authorized usage history; the pilot document gives labelled scenarios rather than an invented measured estimate.

Conditional or conflicting dimensions are conservatively excluded from generic dependency transfer. Equivalent property aliases collapse, while distinct properties with equal values remain separate. Quantity basis remains in Article DB quantity.per; the fixed reviewer formatting does not introduce an extra field for it. Located model evidence and valid schemas are not human engineering approval.

The [plan](REFACTOR_PLAN.md) and [execution log](REFACTOR_LOG.md) retain the implementation history, decisions and detailed validation results. Future structure and naming follow functionality rather than implementation milestones.
