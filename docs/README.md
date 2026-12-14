# cwc_catalogue documentation

What the code does and why, for anyone reading or changing it.

| Document | What it covers |
|---|---|
| [architecture.md](architecture.md) | The packages, what each one owns, and how data moves between them. |
| [pipeline.md](pipeline.md) | One run from the PDF to the published files: stages, checkpoints, budget, replay. |
| [output-format.md](output-format.md) | The published files (`article_db`, `relation_db`, `questions`, `references`) and `answers.json`. |
| [adr/0001-classification-data-rules.md](adr/0001-classification-data-rules.md) | Decision record: the rules for the Classification-data service (cls-data, 11.25.26). |

Setup, commands and flags are in the repository [README](../README.md).

## Principles

- **Extraction, not classification.** Every value is printed in the catalogue or computed from printed values
  (E/C, depth, unit conversion). Nothing is guessed; what is not printed is `null` and may become a question.
- **Generic.** No code is written for one catalogue. Printed wording (markers, units, size names, routing) lives
  in `cwc_catalogue/knowledge/*.json`.
- **Proposals for a reviewer.** The published files are checked by a technical reviewer, who answers
  `questions.json` in `answers.json`; the next run applies the answers.
