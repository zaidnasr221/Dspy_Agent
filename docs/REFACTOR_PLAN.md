# Generic pipeline refactoring plan — v2 (deliverable-driven)

Supersedes the earlier planning draft (removed during cleanup) (2026-11-12). Implementation authorized by the attached task.
Execution resumed with the approved D5 contract update. See REFACTOR_LOG.md for measured results.
No paid API calls, no commits/pushes/merges, no deletion of historical outputs, never read `.env`.
All work stays inside the `refactor` worktree (`E:/projects_DomApp/details_ocr_graph/facade_dspy_refactor`).

**What changed from v1:** the deliverable contract (§1) is now the top-level acceptance criterion; every
task maps to a step of the classification process (§2); added tasks for the second pipeline
(`index_dspy_pilot`), cross-page dependencies and a gated real-API pilot; T3/T4 now run
before T2; corrected facts about the current code (§4).

---

## 1. The deliverable contract (non-negotiable acceptance target)

The service turns a supplier catalogue (PDF) into two JSON databases per run:

| File | Contents |
|---|---|
| `data/article_db.json` | ARTICLE DB — one record per article (`profile_id`) across the whole catalogue |
| `data/assembly_db.json` | ASSEMBLY DB — every verified relation between articles in a component assembly |
| `data/questions.json` | Open questions (unresolved, conflicts) |
| `data/review.json` | **Reviewer view**: one simple record per `profile_id` with its catalogue data and its relations, no boxes/evidence/internal IDs (§1.4). Built only from the two DB files. Everything else lives in `data/internal/` |

Schemas: `schemas/article_db.schema.json`, `schemas/assembly_db.schema.json` (generated from
`schema.ArticleDB` / `schema.AssemblyDB` by `contract_files.py`).

### 1.1 ARTICLE DB — required fields, in this order

| Field | Meaning | Rule |
|---|---|---|
| `profile_id` | Article number as printed | Key that links all information about the article. Unique in the DB. `null` only for a part shown without an ID (then it stays its own record) |
| `profile_role` | Class/role (mullion, transom, pressure_plate, cover_cap, gasket_internal, toggle, cleat, screw, …, `other` + `role_clarification`) | From printed name or drawing; vocabulary = `knowledge/system_profiles.json` families |
| `article_type` | FWR type: `bar` / `piece` / `parameter` | bar = linear profile cut to length (mullion, transom, pressure plate, cover); piece = item placed at intervals (clips, brackets, setting blocks, spacers, toggles, fasteners); parameter = quantified by length/perimeter (gaskets, sealants) |
| `depth` | Depth of the article itself | Printed value + unit + evidence |
| `edge_spacing` | End-to-centre distance from a rail end (x0 or x1) to the centre of the nearest article. If the catalogue measures the limit to a dimension line, add or subtract that line's offset | **Pieces only.** Keep `printed_value`, `edge_reference` (rail_end, measured_from, offset) and `offset_applied` |
| `spacing` | Centre-to-centre distance between neighbouring articles on the same rail | **Pieces only.** Keep bound (exact/min/max/interval) |
| `quantity` | Count and its basis (per joint / end / rail / panel / assembly) | Never inferred from holes |
| `material` | | Printed only |
| `finish` | | Printed only; drawing colours are not finish |
| `color` | | Printed only |
| `other` | ALL ELSE FOUND (weight, Ix/Iy, width, description, notes …) | Each entry with evidence |

Plus provenance per record: `occurrences` (page, detail), `sources`, `conflicts`, `evidence_status`,
`missing_information`. Disagreeing values are never averaged or silently chosen: first explicit value
kept, others listed in `conflicts` with their page.

### 1.2 ASSEMBLY DB — required fields

| Field | Meaning | Rule |
|---|---|---|
| `relation` | `clamped` / `bonded` / `fixed` / `supported` / `movement` / `insertion` / `other` | `other` requires `relation_clarification` |
| `fastener_assigned` | The fastener type assigned to the article in this component | **Only when `relation == "fixed"`**, otherwise `null`. Includes `type`, `article_id`, `passes_through`, `engages_in`, `insertion_direction` when shown |
| participants | Articles in the relation and their roles | Every participant must exist in ARTICLE DB |
| ALL ELSE FOUND | position, distances, orientation, sequence, conditions, cross-references, `system_part` (SG/CC in semi-SG details), evidence | Each with evidence |

### 1.3 Contract rules enforced in code (`schema.validate_deliverables`, `schema.validate_output`)

- No duplicate `profile_id`.
- `edge_spacing` / `spacing` present only when `article_type == "piece"` (values read for bars/parameters go to `other`).
- `fastener_assigned` only on `fixed`; `other` needs a clarification; `visual` evidence needs `inference_reason`.
- Every assembly participant resolves to an ARTICLE DB record.
- semi-SG details: every relation has `system_part`.

**Contract test (add in T0, must stay green through every task):** a test that fails if any field in
§1.1/§1.2/§1.4 is renamed, removed, reordered, or if `data/` contains anything other than the four files
(`article_db.json`, `assembly_db.json`, `questions.json`, `review.json`) and `internal/`.

### 1.4 Reviewer view — `data/review.json`

Purpose: the file the technical reviewer reads. It shows **only the data extracted from the PDF**, per
article, in plain values. It is a projection of `article_db.json` + `assembly_db.json`: it must never
add, infer, merge or drop information — if a value is not in the two DB files it is not in this file.

**Schema (exact field names and order):**

```text
{
  "catalogue": string,                       // ArticleDB.catalogue
  "articles": [                              // one entry per non-null profile_id, ArticleDB order
    {
      "profile_id":   string,                // as printed
      "profile_role": string,                // role; for "other" use role_clarification text
      "article_type": "bar"|"piece"|"parameter"|null,
      "depth":        string|null,           // plain value, see formatting rules
      "edge_spacing": string|null,           // pieces only (null for bar/parameter)
      "spacing":      string|null,           // pieces only
      "quantity":     string|null,
      "material":     string|null,
      "finish":       string|null,
      "color":        string|null,
      "other":        { "<name>": string },  // ALL ELSE FOUND, plain values; empty {} if none
      "pages":        [int],                 // pages where the article appears (sorted, unique)
      "relations": [                         // every ASSEMBLY DB relation this article takes part in
        {
          "relation": string,                // clamped|bonded|fixed|supported|movement|insertion
                                             // or "other: <relation_clarification>"
          "role":     string,                // this article's role in the relation
          "with":     [string],              // the other participants (profile_id, or label if no ID)
          "fastener": string,                // ONLY when relation == "fixed" and a fastener is assigned:
                                             // fastener article_id, else its type (e.g. "screw")
          "page":     int,
          "system":   "SG"|"CC"|"semi-SG"    // only when system_part is known
        }
      ],
      "conflicts":    [string]               // only when the article has conflicts
    }
  ]
}
```

**Formatting rules (deterministic):**
- A value object becomes one string: `value` + `" " + unit` if unit; `bound` maximum → prefix `"max "`,
  minimum → `"min "`; `condition` → suffix `" (<condition>)"`. Lists of numbers → joined with `"-"`
  (e.g. `"5-7"`). Floats printed without trailing zeros (`6.0` → `"6"`). Missing value → `null`.
- `edge_spacing` shows the corrected value (after the dimension-line offset), exactly as in ARTICLE DB.
- `other` excludes keys already shown as top-level fields (`material`, `finish`, `color`) and entries whose value is null.
- Keys `fastener`, `system`, `conflicts` are **omitted** (not null) when they do not apply.
- **Never included:** `bbox`, `evidence`, `sources`, `occurrence_id`, `detail_id`, `assembly_id`,
  `evidence_status`, `inference_reason`, internal hashes.
- Articles without a printed `profile_id` are not listed as entries; they appear only by label in
  other articles' `with`.

**Example (from a real ALUPCO run):**

```json
{
  "catalogue": "CURTAIN WALL 50 SG",
  "articles": [
    {
      "profile_id": "235545",
      "profile_role": "gasket_internal",
      "article_type": "parameter",
      "depth": null, "edge_spacing": null, "spacing": null, "quantity": null,
      "material": "EPDM", "finish": null, "color": null,
      "other": {"description": "Inner glazing gasket (6mm)", "nominal_gasket_size": "6 mm", "printed_range": "5-7"},
      "pages": [62],
      "relations": []
    },
    {
      "profile_id": "32374",
      "profile_role": "pressure_plate",
      "article_type": "bar",
      "depth": null, "edge_spacing": null, "spacing": null, "quantity": null,
      "material": null, "finish": null, "color": null,
      "other": {},
      "pages": [53],
      "relations": [
        {"relation": "fixed", "role": "fixed_part", "with": ["Transom"], "fastener": "screw", "page": 53, "system": "CC"},
        {"relation": "insertion", "role": "host", "with": ["32373"], "page": 53, "system": "CC"}
      ]
    }
  ]
}
```

**Tests:** (a) every `profile_id` in ARTICLE DB with a non-null ID appears exactly once; (b) every
ASSEMBLY DB relation appears under each participating article that has an ID; (c) no forbidden key
appears anywhere; (d) values equal the formatted DB values (no new information); (e) `fastener` only on
`fixed`; (f) file regenerates identically from the two DB files.

Implementation: one small function (e.g. `deliverables.review_view(article_db, assembly_db)`), called in
`exports.py` right after the two DB files are written, and in `dspy_steps.main` after rebuilding them.
A reference implementation of the projection already exists as a prototype (`review_view_prototype.py`,
attached with this plan) and produced the example above.

---

## 2. Classification process → code → task

| # | Process step | Current code | Task |
|---|---|---|---|
| 1 | Load catalogue; text layer + drawings | `source.acquire`, `source.index` | T0 (baseline) |
| 2 | Search for article tables | Stage 1 `tables`, `page_kind` | T3a |
| 3 | `profile_id` from table rows (table found) | `rules.article_column`, registry in `exports` | T3a |
| 4 | bbox around each component drawing and each part | `Detail.bbox`, `Node.bbox` | T0 |
| 5 | `profile_id` from callouts (no table) | `Node.article_id`, `callout` | T3a |
| 6 | Check geometry and route: 2D profile → Article DB only; 3D/orthogonal/section assembly → Assembly DB; fastener → type for `fixed` | `rules.view_feeds`, `knowledge.view_routing`, `dspy_steps.ClassifyDrawing` | T4 |
| 7 | Collect every mention of the article across the document | `articles.build_index`, `link`, `references.find`, `catalogue_support` | T3a, T3c |
| 8 | Filter by FWR type (bar / piece / parameter) | `rules.default_article_type`, `dspy_steps.ClassifyFWR` | T3b |
| 9 | Pieces only: `edge_spacing`, `spacing`, `depth` | `assembly._piece_only`, `dspy_steps.ExtractPieceSpacing` | T3b |
| — | Deliverables | `deliverables.build` | T6 |

---

## 3. Tasks (revised order)

For each task: record baseline behaviour, add a regression test for the concrete gap, make the smallest
change, run focused offline tests, update this document with commands, results and changed files.

| Task | Depends | Change targets | Acceptance criteria |
|---|---|---|---|
| **T0 Baseline + contract test** | Approval | tests only; new `tests/test_deliverable_contract.py` | Environment isolated in worktree; `facade_dspy.__file__` resolves to worktree; DSPy version recorded and `BestOfN`/`JSONAdapter` behaviour confirmed on it; full suite counts recorded; §1 contract test added and green; baseline commit confirmed to contain `data/internal/` layout and `storage.intermediate()` (if not, stop and report) |
| **T1 Shared system knowledge** | T0 | `rules.knowledge/_profiles/detail_system/system_issues/semi_axes`, `knowledge/system_profiles.json`, tests | CC / SG / semi-SG (split by axis) / ambiguous / unknown classified from retention evidence per detail; renaming manufacturer labels does not change classification; bare "gasket"/"silicone" never decides a system |
| **T3a Article identity and tables** (steps 2,3,5,7) | T1 | `articles.build_index/link`, `catalogue_databases`, `rules.article_column` | Table rows become articles keyed by `profile_id`; callout IDs link to table rows across pages; base ID ↔ variant (e.g. `235918` ↔ `235 918-14.5`) linked only when the size is printed, else `variant_unresolved` with candidates |
| **T3b FWR and piece spacing** (steps 8,9) | T3a | `rules.default_article_type`, `assembly._piece_only`, `catalogue_databases._edge_distance`, `schema.Measurement/Quantity` | FWR per §1.1; `edge_spacing`/`spacing` only on pieces; dimension-line offset applied with sign and recorded; values keep occurrence scope — a repeated/mirrored part does not inherit a value without evidence; unknown stays null |
| **T3c Cross-page dependencies** (step 7) | T3a | `references.py`, `catalogue_support` (support-page cap) | Measure how many needed support pages the current cap drops on a fixture; explicit references ("see next page", "refer page N") resolved or `unresolved`; table data on another page reaches the article record |
| **T4 Relationship semantics and routing** (step 6) | T3a | `program.candidate_relations/_relation_job`, `rules.view_feeds/assembly_issues`, `assembly._relation`, `exports.relationship_status` | `profile_2d`/`table` views produce no assemblies; relation vocabulary per §1.2; a supported fixing and its unresolved fastener path are reported independently; `fastener_assigned` only on `fixed`; supported/rejected/unresolved remain traceable |
| **T5 Isolate reviewed corrections** | T0, T3b, T4 | `exports.reviewed_mirror_article`, `apply_reviewed_dimensions` (+ `knowledge/reviewed_corrections.json` only if needed) | ALUPCO corrections reproduce baseline output on their fixture; applied only when the document hash matches (test with a mismatching hash); no manufacturer-specific logic left in generic inference |
| **T2 Typed DSPy decisions at production boundaries** | T3–T5 | `dspy_steps` (`BackendAdapter`, `OUTPUTS`, `run_step`, `complete`), `program._read_visual/_verify_relations/_review_visual`, `schema.VisualResult/RelationCheck` | Production path uses typed signatures through existing budget receipts; **rewards check evidence, not form**: every accepted value must appear in a quote located on the page (`rules.located_quote`) with a bbox inside the detail; fake backend shows bounded retry, rejected claims kept, zero network calls; **explicit checkpoint decision** in `checkpoint_compat.py` (re-read or keep old pages) documented; output of the pilot pages accepted by the technical reviewer (§5) |
| **T6 Exports and deliverables** | T2–T5 | `deliverables.build/_merge`, `assembly.detail_outputs`, `schema.validate_output/validate_deliverables`, `contract_files`, `schemas/` | ARTICLE DB / ASSEMBLY DB validate against §1; referential integrity; occurrence evidence survives merging; no orphan or silently dropped unresolved claim; old results load (via `storage.intermediate`); schema files equal the Pydantic models |
| **T6b Reviewer view `data/review.json`** | T6 | `deliverables.py` (new `review_view`), `exports.py`, `dspy_steps.py`, `contract_files.py` (+ `schemas/review.schema.json` from a Pydantic model `ReviewView`), tests | File matches §1.4 exactly (fields, order, formatting, omitted keys); tests (a)–(f) of §1.4 pass; produced by both pipelines (main and `index_dspy_pilot` after T8) |
| **T7 Checkpoints and end-to-end** | T1–T6 | `program._seed`, `queue`, `checkpoint_compat.py`, `publication.publish` | Changed evidence invalidates dependent work; unchanged work replays with zero calls; interrupted attempts keep accounting; **files with mixed line endings (seen in `schema.py`) still match their compat hashes** — add a test; coverage reported accurately |
| **T8 Align `index_dspy_pilot` output with our contract** (decided: read missing fields + align output) | T6 | `index_dspy_pilot.py` (output stage only), new converter in `deliverables.py` or `assembly.py`, tests | Keep its reading approach (whole-page typed DSPy reading, article/occurrence index, page dependencies, host/cleat checks). **Step 1 — read the missing fields (required, they are important deliverables):** extend its DSPy signatures/Pydantic output models and instructions so the model returns, only when printed or shown: `parts` → `profile_role`, `article_type` (FWR), `material`, `finish`, `color`; `measurements.field` → add `spacing`, `edge_spacing` (with rail end x0/x1, measured_from rail_end/dimension_line, printed offset and unit, bound), `quantity` (with basis per joint/end/rail/panel/assembly); `interfaces` → fastener on fixings (fastener part, type, passes_through, engages_in). Same accuracy rules as the main prompt: printed values only, never measured from the image, unknown = null with `missing_information`. Fake-backend tests for each new field. **Step 2 — align its output:** convert its `parts`/`interfaces`/`measurements`/`lookups` into `DetailOutput` per detail, then build `data/article_db.json` and `data/assembly_db.json` with `deliverables.build` and the same validation. Mapping: `parts` → articles with `profile_id`, `profile_role`, `article_type` (FWR), `depth`, material/finish/color, rest → `other`; measurements → `depth`, `edge_spacing`/`spacing` (pieces only, with dimension-line offset), `quantity`; `interfaces.relation` → §1.2 vocabulary (`fixing`→`fixed`, `bond`→`bonded`, `support`→`supported`, `clamping`→`clamped`, `insertion`→`insertion`; `contact` alone is **not** an assembly relation → `questions.json`); fastener on a fixing → `fastener_assigned`. Its old per-page files (`page-N/result.json`, `article_occurrence_index.json`) move to `data/internal/`. Acceptance: on a fake backend every §1 field (including spacing, edge_spacing, quantity, material, finish, color, fastener_assigned) can be produced end to end and reaches `article_db.json`/`assembly_db.json`; §1 contract test passes on its output; schema change triggers the re-read rule in §7.3 (cost estimate + user budget approval before any paid run); same `data/` layout (four deliverables + internal/); on the same pages both outputs are given side by side to the technical reviewer, who decides which reading is better per step |
| **T9 Real-API pilot (gated)** | T6, T7, user approval of budget | none (run only) | Two pages of `data/ALUPCO50SG CAT.(3rd ED 2011).pdf` (51 = conventional glazing section, 62 = its items table) with `--target-pages 51,62`; OCR extra installed; budget ≤ USD 3; deliverables validate; page-62 table data reaches page-51 articles; report cost, unresolved items and any invented value |

Order: T0 → T1 → T3a → T3b → T3c → T4 → T5 → T2 → T6 → T6b → T7 → T8 → T9 .
Rationale: deterministic fixes (T3/T4) first; T2 changes prompts and invalidates checkpoints, so it goes
after the deterministic layer is stable.

---

## 3b. Known defects from the real ALUPCO run (fix inside the listed task, not at the end)

Observed in `test_results/alupco_full_api_classification` (interim output of a full API run on
`ALUPCO50SG CAT.(3rd ED 2011).pdf`). For each: first add a **regression test that reproduces it on a
fake backend**, then fix it in the listed task. A task is not done while its defect test fails.

| # | Defect | Evidence | Likely cause to check | Task | Regression test |
|---|---|---|---|---|---|
| D1 | Relations of pressure plate `32374` (and its cover cap/gaskets) marked `system_part: "SG"` | page 53, `assembly_db.json` | System decided for the whole detail/page instead of per relation/axis; pressure plate (CC signature) not overriding a detail-level SG reading; semi-SG axis assignment | T1, T4 | A detail with both SG and CC parts: every relation that contains a pressure plate / cover cap / external gasket gets `CC`; structural silicone / toggle relations get `SG`; a relation with no system-only part stays unresolved instead of inheriting the detail value |
| D2 | `32374` not linked to its row in the items table on page 62 (`other` empty, `pages: [53]`) while other articles from the same table were linked | `article_db.json` | Article key normalisation between callout and table cell; table not in the run scope / support-page cap; table row parsed without the article column | T3a, T3c | Callout `32374` on a detail page + the same ID in a table row on another page → one ARTICLE DB record with both pages and the table description in `other` |
| D3 | Core fields almost all `null` (depth, spacing, edge_spacing, quantity, material, finish, color) even where the catalogue prints them | `article_db.json` (35 articles) | Fields never requested by the reader (`index_dspy_pilot` schema), measurements not attached to the article node, profile-sheet/table values not merged | T3b, T8 step 1, T2 | Fake backend returning printed depth/material/spacing for a piece and depth/material for a bar → values reach ARTICLE DB (spacing only on the piece) |
| D4 | `other` keys copy raw table headers (`shape:_printed_size_or_range`, `non_thermal_break_—_mullion_acces.`) and duplicate values (`printed_range` = `shape:_printed_size_or_range`) | `article_db.json` | Header normalisation; same value stored under two keys | T6 | Keys are clean snake_case; the same printed value is not stored twice under different keys |

| D5 | Fixed v2 four-file contract conflicts with a passing legacy three-file assertion | tests/test_relationship_pipeline.py::test_output_folder_has_only_the_needed_files | Existing test explicitly rejects review.json; user prohibits changing existing tests and requires restoring worsening tasks | T0 | test_v2_end_to_end_deliverable_layout fails; legacy test passes |
| D6 | Equal numbers with different bounds/conditions merged silently; equal facts lost later evidence | merge fixture | Compare full fact semantics and merge evidence | T6 | test_same_number_different_bound_is_a_conflict_and_equal_facts_keep_sources |
| D7 | Supplementary DSPy rewards accepted unlocated quotes and completion lost evidence boxes | fake decisions | Locate quotes inside detail, preserve locators and canonical IDs | T2 | tests/test_typed_boundaries.py |
| D8 | Mixed LF/CRLF bytes not recognized as equivalent; typed adapter absent from checkpoint inputs | synthetic checkpoints | Explicit input migration, actual-byte hash equivalence | T7 | tests/test_refactor_checkpoints.py |
| D9 | Whole-page dependency rejected numeric-equivalent 60 versus 60.0 | support-page fixture | Compare numeric representations without changing engineering value | T8 | test_dependency_integer_fact_matches_typed_float_without_inventing_data |
| D10 | Whole-page cached results reused without checking source/schema/index changes | fake whole-page run | Fingerprinted reading contract, refuse stale runs without calls; preserve published DBs | T8 | test_whole_page_changed_evidence_and_legacy_contract_refuse_calls; test_failed_resume_preserves_published_databases |
| D11 | New whole-page converter initially accepted a mismatching unit/sign and indexed rejected observations | T8 red regressions | Printed-value/unit/sign checks; index validated facts only | T8 | test_unprinted_values_do_not_enter_database_or_dependency_index; test_unsigned_quote_does_not_support_negative_quantity |
| D12 | Reviewer float formatter rounded values to six significant digits | independent final review | Lossless float formatting | T6b/final review | test_review_does_not_round_db_values |
| D13 | Reviewer removed counterpart occurrences with the same profile_id | independent final review | Exclude current participant only | T6b/final review | test_review_keeps_same_profile_counterpart_occurrences |
| D14 | Dependency index dropped bounds/conditions and could transfer qualified/conflicting dimensions as exact | independent final review | Preserve qualifiers; reject unsafe portability and mismatched resolution semantics | T8/final review | test_qualified_dimensions_preserve_index_semantics_and_are_not_global_facts; test_dependency_bound_cannot_turn_into_exact_value |
| D15 | Successful subset resume replaced full databases with only requested pages | independent final review | Merge all compatible completed page checkpoints, no new calls | T8/final review | test_subset_resume_keeps_all_completed_pages |
| D16 | Supplementary spacing reward accepted unprinted units/bounds and negative distances | final self-audit | Validate unit, bound and sign in located evidence | T2/final review | test_spacing_reward_rejects_unprinted_units_and_bounds |



Rule for Codex: any further defect found by the technical reviewer during the refactor is added to this
table with the same columns before it is fixed.

## 4. Corrections to v1 facts

- `run_step` uses `dspy.BestOfN` (N=2, threshold 1.0), not `dspy.Refine`.
- Offline tests so far ran on DSPy 3.4.1; `pyproject.toml` pins 3.5.0 — confirm in T0.
- `--target-pages` requires the optional OCR extra (`pip install -e ".[ocr]"`); add it to the dependency inventory.
- `evaluation/mock_alupco_pipeline.py` still defaults to the old `50SG ALUPCO PDF COMBINED.pdf`. Make
  `--pdf` and `--pages` (or the env vars) required, cut pages fresh from the given PDF, and refuse a
  saved subset whose source hash differs — prevents testing an old page by mistake.
- Output layout: `data/` holds only `article_db.json`, `assembly_db.json`, `questions.json` (+ `review.json` after T6b);
  intermediate datasets are in `data/internal/`; tools read both layouts via `storage.intermediate()`.

---

## 5. Validation plan (after approval)

1. Record Python/dependency versions; confirm imports resolve to the worktree; collect tests.
2. §1 contract test + focused suites: `test_rules_relations`, `test_current_engineering_contract`,
   `test_dspy_steps`, `test_relationship_pipeline`, `test_relationship_evidence`, `test_dimension_geometry`,
   `test_engineering_relationship_output`, `test_catalogue_databases`, `test_output_contract`,
   `test_publication`, `test_replay_migration`, `test_openai_retry_guard`.
3. Full suite with a worktree-local `--basetemp`; record passed/failed/skipped and reasons.
4. Synthetic MOCK with FakeBackend: supported, unresolved, missing fastener, conflicting dimension,
   bar-with-spacing, profile_2d-with-relations, semi-SG by axis, interrupted call.
5. Replay/publication: zero model calls; source hashes, receipts and export semantics preserved.
6. Generated schemas compared with committed ones (never overwritten silently).
7. MOCK on a real PDF only with an approved `FACADE_MOCK_PDF`; otherwise BLOCKED.
8. **Technical review:** the deliverables of each real run (T9 and after) are reviewed by the project's technical reviewer, using `data/review.json` (§1.4). Their corrections and comments are the accuracy judgement; no automatic accuracy claim is made from synthetic tests.
9. T9 real pilot only after explicit budget approval.
10. Confirm only intended files changed, protected branch tips unchanged, no paid calls outside T9.

---

## 6. Status table (final offline outcome)

| Check | Result |
|---|---|
| Isolated worktree / protected branches | PASS — refactor only; New_relationships and main tips unchanged; no P3 ref existed |
| T0 baseline and fixed contract | PASS — D5 closed by approved contract change; every other legacy assertion unchanged |
| T1, T3a, T3b, T3c, T4, T5 | PASS offline — domain knowledge, identities/tables, FWR, explicit support, relationship semantics, hash-scoped corrections |
| T2 typed DSPy / evidence rewards | PASS offline — typed budget transport and located quote/unit/bound checks; real technical acceptance pending T9 |
| T6 / T6b deliverables and reviewer view | PASS — both DBs and reviewer schema validated; exact public layout |
| T7 checkpoints / MOCK / replay | PASS — mixed endings, legacy inputs, interruption, no-call resume and replay |
| T8 whole-page alignment | PASS offline — required fields, common exports, safe dependencies and full-catalogue resume |
| T9 real API / re-read | READY — preparation only; execution awaits PDF and explicit budget approval |
| D1–D16 | Regression fixes validated offline; see FINAL_REPORT.md for exact tests; no real-catalogue accuracy claim |
| Baseline suite | 254 passed, 4 optional-fixture skips; DSPy 3.5.0 |
| Final suite | 299 passed, 4 optional-fixture skips, 0 failed, 423.68s; refactor_reports/final_release.log |
| Synthetic MOCK | 5/5 pages; 0 network calls; 8 commits preserved on interruption; resume/replay passed |
| Real ALUPCO MOCK / technical review | BLOCKED — approved original PDF absent from worktree; optional reviewed-label fixture absent |
| Paid extraction usage | 0 calls / $0; no .env read |
| Integration | No commit, push or merge performed; all changes remain local for review |

Full task results: REFACTOR_LOG.md. Samples and remaining gates: REFACTOR_FINAL_REPORT.md.

---

## 7. Decisions (user, 2026-11-12) and remaining question

1. **Additional deliverable fields:** none for now. Future fields will be added later; until then any
   extra information goes to `other` (ALL ELSE FOUND). Keep `other` open so adding a field later is a
   schema addition, not a breaking change.
2. **`index_dspy_pilot`:** keep its reading logic; **align its output** to the §1 deliverables (T8).
3. **After T2 prompt changes:** **re-read the affected pages** so every record has the new fields.
   This costs API money, so before any re-read: (a) mark old checkpoints stale in `checkpoint_compat.py`
   only for the jobs whose prompt/schema changed; (b) produce a cost estimate (pages × calls × current
   price from `cost_ledger.json` history); (c) wait for the user's explicit budget approval; (d) run on the
   T9 pilot pages first, then the rest. No automatic paid re-run.
4. Open: how does `refactor` return to `New_relationships` (PR + Codex review + user approval)?


Cleanup note: historical temporary-artifact paths above are execution history, not retained files. The reference documents now live together in docs/. Temporary artifacts are being removed under the approved cleanup request.
