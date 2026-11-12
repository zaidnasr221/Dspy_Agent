# Refactor execution log

Current final outcome: T0, T1, T3a, T3b, T3c, T4, T5, T2, T6, T6b, T7 and T8 PASS offline. T9 READY (prepare only). Final suite: 299 passed, 4 optional-fixture skips, 0 failed in 423.68s. Paid extraction API calls: 0. No commit/push/merge. See REFACTOR_FINAL_REPORT.md. Historical blocked entries below are superseded.

All work is inside the refactor worktree. No credentials were read and no paid model calls were made.

The first blocks below preserve the earlier blocked attempt as history. The Approved continuation and subsequent task results supersede them; they are not the current status.

### T0 — NEEDS DECISION
- Created isolated .venv with DSPy 3.5.0, OCR, test and observability dependencies. UV cache and temporary files are local.
- Copied the supplied v2 plan and prototype reference into this worktree.
- Backed up candidate production files under refactor_backups/T0/facade_dspy before any possible edit.
- Confirmed storage.intermediate and data/internal already exist. No layout migration is needed.
- Added tests/test_deliverable_contract.py. No existing test was changed.
- Environment proof is refactor_reports/environment.log. BestOfN and JSONAdapter resolve on DSPy 3.5.0; functional acceptance remains subject to the existing DSPy tests.
- First full baseline hit MemoryError after 15 passed and 2 failed; this incomplete attempt is preserved in baseline.log.
- Repeated baseline with PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, dotenv disabled and worktree-local temporary files. Result 254 passed, 4 skipped in 318.13 seconds.
- Final full suite with the three new contract tests: 255 passed, 2 failed, 4 skipped in 266.66 seconds. All four skips are absent optional ALUPCO reviewed labels. No original test regressed.
- Full commands: python -m pytest -q --tb=short --basetemp=refactor_tmp/baseline_retry; python -m pytest -q -ra --tb=short --basetemp=refactor_tmp/final. Logs are baseline_retry.log and final.log in refactor_reports.
- Existing replay, schema/export and fake-backend tests pass as part of both full runs. The real-PDF MOCK script remains blocked by its missing PDF.
- Sample baseline files are in refactor_reports/sample_baseline/data. They contain article_db.json, assembly_db.json, questions.json and internal/. review.json is absent, so this sample fails the v2 layout requirement.
- Red command: python -m pytest -q tests/test_deliverable_contract.py tests/test_relationship_pipeline.py::test_output_folder_has_only_the_needed_files --tb=short --basetemp=refactor_tmp/T0_red
- Result: 2 failed, 2 passed. Missing review_view and review.json cause the v2 failures. The existing exact-three-files test passes.
- D5 found: legacy layout test contradicts the fixed four-file v2 contract. Test disputed: test_output_folder_has_only_the_needed_files, which explicitly rejects review.json.
- No production implementation attempted because any successful four-file implementation necessarily breaks that passing legacy test. The instruction to retain existing tests and restore worsening tasks prevents closing T0 as written.
- Decision required: authorize changing only the legacy expected file set to include review.json, retaining its other checks. This updates an obsolete contract expectation rather than hiding a regression.
- New contract tests are retained red as requested. They have not been weakened or skipped.

### T1 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T3a — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T3b — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T3c — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T4 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T5 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T2 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T6 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T6b — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T7 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T8 — BLOCKED
- No production files changed.
- Depends directly or transitively on T0, whose required green contract gate is blocked by D5.
- No new task tests or implementation commands run.
- D1–D4 remain open; no engineering correctness claim is made.
- Next step: resolve D5, complete T0, then execute this task in the supplied order.

### T9 — READY
- Command preparation only in API_PILOT_PREPARATION.md.
- Execution awaits budget approval, available PDF and successful prerequisite implementation.
- No API commands executed. Exact call count and historical cost estimate remain blocked by missing local source/ledger and unfinished T2/T8.
- Pages proposed by the plan are physical pages 51 and 62. Their content has not been visually checked in this worktree.


## Approved continuation

D5 — closed by an approved contract change: §1 and §1.4. The user authorized adding review.json to the exact allowed set in test_output_folder_has_only_the_needed_files. Every other assertion in that test is unchanged. The earlier BLOCKED entries describe the prior attempt and are superseded as tasks complete below.

### T0 — validation in progress
- Backups: refactor_backups/T0/facade_dspy and refactor_backups/T0/tests.
- Added deliverables.review_view and deterministic value formatting, integrated review.json into exports and DSPy completion. DSPy completion also publishes questions.json.
- Existing red evidence: T0_red.log, 2 failed and 2 passed.
- Focused green command uses tests/test_deliverable_contract.py and the approved existing layout test with --basetemp=refactor_tmp/T0_green. Result 4 passed in 11.32 seconds.
- Full suite running with --basetemp=refactor_tmp/T0_full; result pending.
- No prompts, schemas, normalization or knowledge changed in T0.

T0 full suite PASS — 257 passed, 4 skipped in 251.69s. All skips are absent optional reviewed labels. T0 complete.
### T1 — PASS
- assembly._relation uses retention/participant knowledge for every system, removing inheritance of the whole-detail system.
- D1 fake-backend regression failed first (SG instead of CC), then passed.
- Focused 40 passed. Full suite 258 passed, 4 optional-label skips in 252.72s. Logs T1_red/green/full.log.
- Existing SG/CC, semi-axis and manufacturer invariance tests pass. No rules, knowledge or prompt changes.
- D1 relation-level defect fixed; T4 will validate unresolved-path behavior.
### T3a — PASS
- Added assembly._table_outputs, reusing _article and _article_fields, to publish explicit article-table rows and their source pages, including table-only articles.
- D2 fake-backend regression failed on missing table page, then passed. New test literal was corrected to match the printed spaced ID, as required by section 1.1.
- Focused initial 38 passed/1 failed on that literal, corrected focused 5 passed. Full 259 passed, 4 skips in 255.75s. Logs T3a_red/green/green2/full.log.
- Existing base/variant linking and unresolved-size tests pass. No prompts/rules/schema changes.
### T3b — PASS
- assembly._piece_only now retains spacing for unknown FWR in other, pending classification. Red regression failed then passed.
- Fake backend confirms printed depth, material, finish, color, quantity, spacing and signed edge offset reach Article DB; bar spacing stays in other. This characterizes the working main reader for D3; T8 schema gap remains open.
- Focused 12 passed. Full 261 passed, 4 skips in 261.70s. Logs T3b_red/green/full.log.
- No prompts/schema/rules changed. Strict validation of externally supplied non-piece spacing remains in T6.
### T3c — PASS
- source.catalogue_support retains all explicit references while support_pages keeps its existing ranked-search limit.
- Fixture baseline dropped 1 of 3 explicit references; red test reproduced it, green retains all three.
- Focused 14 passed. Full 262 passed, 4 skips in 271.42s. Logs T3c_red/green/full.log.
- Existing relative/printed/unresolved reference and cross-page table tests pass. No model prompt/rules/schema changes.
### T4 — PASS
- exports.relationship_status accepts independently supported engagement with an unknown final host, while alignment/fixing-location evidence remains unresolved.
- Assembly missing_information is projected to questions.json with assembly ID and source page.
- Red fake-backend test had no fixed relation; green retains the fixing, null engagement and question.
- Focused 16 passed; full 263 passed, 4 skips in 281.34s. Logs T4_red/green/full.log. Routing and fastener restrictions remain green.

### T5 — PASS
- Reviewed corrections moved to document-hash-scoped knowledge data; generic export code contains no manufacturer IDs.
- Red 1 failed/1 passed; focused 21 passed; full 266 passed, 4 optional-label skips in 273.71s.
- Explicit export-only compatibility decision recorded; unchanged fake run resumes with zero extra calls.

### T2 — in progress
- Existing budget receipts and queue retries retained; typed DSPy production boundaries and located-evidence rewards added next.

- approved contract change: T2 evidence rewards. Existing DSPy test fixtures supply located transcription; positive reward assertion supplies its locator. All rejection/behavior assertions retained.
- Checkpoint decision: preserve committed extraction (prompts and extraction models unchanged); supplementary rewards are stricter for future completions. T9 requires a separately approved fresh run for technical acceptance.

### T2 — PASS (offline; real technical review pending T9)
- program.py routes extraction/review/relation_check through typed DSPy ProductionAdapter, preserving task, prompt, schema, heartbeat and complete receipts. Queue retains bounded retry ownership.
- dspy_steps.py rewards require a transcribed quote located inside the detail; locators survive completion and canonical detail IDs match exports. rules.located_quote rejects absent/outside boxes.
- tests/test_typed_boundaries.py: initial 3 red, second 2 red; final focused 10 passed. Full 271 passed, 4 optional-label skips in 279.02s (T2_final.log).
- Existing bounded-retry/rejected-claim/resume suites pass. Compatibility decision preserves old reads; future supplementary completion requires located evidence.
- No production extraction schema/prompt changes; T9 fresh pilot remains required for engineering acceptance.

### T6 — in progress

### T6 — PASS
- articles.py/knowledge/field_aliases.json normalize table headers and equivalent range labels; assembly.py uses the same names.
- deliverables.py compares complete fact semantics, preserves equal-fact evidence and row conflicts; schema.py rejects core spacing unless FWR is piece.
- D4 closed by test_d4_headers_clean_and_aliases_collapse_without_losing_distinct_dimensions. Ruling: equal width and height remain separate facts; only equivalent property names collapse, preventing loss of engineering data.
- Red 3 failed; focused first 50 passed/1 failed then 3 passed after repeated-underscore fix. Full 274 passed, 4 optional-label skips in 391.20s.
- Generated schemas unchanged; output-only compatibility entry and no-new-call resume test pass.

### T6b — in progress

- approved contract change: §1.4 / T6b. Added review to test_only_the_public_contracts expected schema set; all other assertions retained.

### T6b — PASS
- schema.py defines ReviewView/ReviewArticle/ReviewRelation; contract_files.py emits schemas/review.schema.json. deliverables.review_view validates the projection and omits unavailable fastener.
- tests/test_review_view.py covers schema, participant symmetry, null-ID labels, optional/forbidden keys, formatting and deterministic regeneration.
- Red 2 failed/1 passed; focused 14 passed; full 277 passed, 4 optional-label skips in 393.21s.
- Output-only compatibility entry preserves extraction; no-new-call resume passes. T8 will use this same projector.

### T7 — in progress

### T7 — PASS
- checkpoint_compat.py includes actual mixed-ending bytes alongside LF/CRLF; program.py tracks dspy_steps.py; queue.py permits the explicit legacy-input upgrade.
- evaluation/mock_alupco_pipeline.py requires --pdf and five --pages, cuts a fresh subset and records its source hash; no historical subset fallback.
- Red 2 checkpoint failures and 1 MOCK CLI failure; focused 28 passed plus legacy resume 1 passed; full 281 passed, 4 optional-label skips in 309.91s.
- Independent synthetic five-page MOCK passed: 0 network calls, 8 commits preserved through interruption, 18 committed attempts, 1 simulated failed attempt; unchanged resume and offline replay identical. Source review is synthetic, not engineering approval.
- Actual-PDF MOCK remains BLOCKED by missing approved PDF.

### T8 — in progress

### Final review — corrective pass in progress
- Independent review found four Important issues, no Critical. Report: refactor_reports/CODE_REVIEW.md.
- New regressions failed first: precision loss, same-ID counterpart loss, stripped dependency qualifiers, subset-resume data loss. T8 first full suite was 290 passed/4 optional skips; these edge cases were not covered by it.
- Fixes preserve float precision and participant identity, keep index qualifiers and refuse conditional/conflicting portability, require matching dependency semantics, and include compatible cached pages in resumed exports.
- Ruling: quantity basis remains in Article DB quantity.per; reviewer formatting remains the fixed §1.4 contract. Showing basis in review strings needs a future explicit format change, not a hidden field change.

- Additional T2 evidence-gate regression: matching number with unsupported unit/bound or negative spacing now rejects. approved contract change: T2 located-evidence rewards; positive DSPy fixture quotes now explicitly include mm. Other assertions preserved. Compatibility preserves unchanged production reads.
- The final-review pre-append backup of test_typed_boundaries.py was reconstructed from the appended-test boundary; all previous tests were preserved.

- Complete-unit regression reproduced m being accepted from mm in both paths (2 failed, 1 passed). Shared rules.printed_unit now enforces symbol boundaries. The owned final_complete pytest launcher/child were stopped to avoid testing the superseded revision; its partial log is retained and is not a passing result. No extraction process was stopped.

### T8 — PASS (offline; real technical review pending)
- index_dspy_pilot.py extends typed whole-page fields and prompts for FWR, printed material/finish/color, dimensions, spacing/edge offsets, quantity basis and fastener paths. It keeps whole-page reading and indexed dependency resolution.
- whole_page_output.py converts occurrences into validated DetailOutput, reuses deliverables.build/review_view, retains unresolved claims/questions, and publishes exactly four public JSONs plus internal/. index_host_check.py reads the new internal pilot path with legacy fallback.
- Versioned signature/schema/image/index fingerprints refuse stale/legacy whole-page reads without API calls. Unchanged runs resume with zero calls. Failed resumes keep published DBs; subset resumes include every compatible completed page.
- D3 closed in fake end-to-end output; D9–D11, D14 and D15 covered by tests/test_whole_page_contract.py. Qualified/conflicting dimensions are not propagated as unconditional facts.
- Red: first 3 failed; boundary probes 2 failed; numeric representation and signed-quantity regressions failed before fixes. Focused main T8 pass: 19 passed. Initial full: 290 passed/4 skipped. Final combined suite: 299 passed/4 skipped in 423.68s.
- Commands: python -m pytest tests/test_whole_page_contract.py tests/test_index_host_check.py tests/test_deliverable_contract.py tests/test_review_view.py tests/test_reviewed_corrections.py -q --tb=short; python -m pytest -q -ra --tb=short --basetemp=refactor_tmp/T8_full; final command below.
- Real PDF review remains blocked by the absent approved source; no accuracy percentage claimed.

### Final review — PASS after corrective regressions
- Independent review: refactor_reports/CODE_REVIEW.md, four Important findings, no Critical. All four corrected in one ongoing fix pass: lossless review floats (D12), same-ID counterpart occurrences (D13), safe dependency qualifiers (D14), full-catalogue subset resume (D15).
- Additional self-audit closed unprinted unit/bound/sign acceptance and m/mm substring matching (D16). Complete unit matching is shared in rules.py; compatibility entries preserve unchanged main extraction receipts.
- Red logs: review_red.log, review_same_id_red.log, review_range_red.log, reward_units_red.log, unit_boundary_red.log. Green logs: review_final_focused.log (23 passed), unit_boundary_green.log (38 passed).
- Final full command: .venv/Scripts/python.exe -m pytest -q -ra --tb=short --basetemp=refactor_tmp/final_release. Result: 299 passed, 4 skipped, 0 failed in 423.68s. All skips are missing optional evaluation/alupco_50sg_ground_truth.json labels.
- Final synthetic five-page MOCK passed interruption/resume, offline replay, coverage and archive hash checks: final_mock/mock_summary.json. 8 prior commits preserved, 18 completed attempts, 1 intentional failure, 0 network calls. No real engineering approval implied.
- final_resume_replay.json verifies the saved five-page run against the latest code: 0 new model calls, replay backend never constructed, Article DB unchanged.
- Actual Draft 2020-12 JSON Schema validation, Pydantic validation, reviewer regeneration and exact directory layout passed for both sample datasets (sample_validation.json).
- Original bytes of six unchanged schema files restored after confirming generated content equality. review.schema.json is the only new public schema.
- git diff --check passed; protected branch tips unchanged. No deferred minor review findings. No approval is requested for already-authorized offline work.

### T9 — READY (prepare only)
- API_PILOT_PREPARATION.md contains commands for physical pages 51 and 62, fresh outputs, nominal generation/counting request scenarios, code-rate output-token caps and the re-read decision.
- No API calls were made. Extraction API spend for this work: $0.
- Execution BLOCKED on an approved local PDF and explicit budget approval; measured cost estimate also needs authorized real cost history. Exact adaptive call count cannot be determined from an absent PDF; no invented count is reported.
- Main scenario N=2/R=2/P=2: 7 generations plus 7 counting requests, $0.595 capped output component plus inputs, before retries. Whole-page without an index: 2 modules (normally 2 generation/count requests; 4 generations with both truncation fallbacks), $0.10 nominal output cap/$0.42 including both fallbacks, plus inputs. These are code-rate scenarios, not current provider quotes or an actual ALUPCO run.
- The two example $3 command ceilings are separate; they do not authorize $6 or share a $3 budget. Any combined comparison requires a separately agreed allocation. Wider catalogue re-read is not scheduled.


Cleanup note: historical temporary-artifact paths above are execution history, not retained files. The reference documents now live together in docs/. Temporary artifacts are being removed under the approved cleanup request.

## Worktree cleanup

- Initial full suite before any cleanup: 298 passed, 4 skipped, 1 failed in 1398.81s. Failure: test_cli_url_index_only_never_requires_a_model exceeded its unchanged 45-second subprocess timeout.
- Four reference documents moved into docs/ using plain moves (all four were untracked). Temporary-artifact links removed; plan/log/pilot cross-links updated.
- Gold-set evaluator and optional tests retained for future reviewed data.
