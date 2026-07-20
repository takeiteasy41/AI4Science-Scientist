# Paper Stage V2 Step 15 Page-Budget Handoff

Updated: 2026-05-25

## Purpose

This document is the current handoff note for Step 15 `page-budget adjustment loop` in the `paper_stage_v2` path.

It is not a replacement for the stable design docs. Its job is to record what is already true in code and tests, what the real Step 15 contract boundary is, and what still remains non-blocking follow-up.

## Scope And Truth Sources

Scope of this handoff:

- Step 15 `page-budget adjustment loop`
- the Step 14 `writeup/compile` to Step 15 boundary
- the Step 15 to `render_capture` boundary
- immediate downstream adjacency affected by Step 15 active PDF lineage:
  - `render_capture`
  - `pdf_review`
  - `review_blocked_patch_loop`
  - `publish_gate`

Source-of-truth order used for this handoff:

1. current implementation in:
   - `core/paper_stage_v2/page_budget.py`
   - `core/paper_stage_v2/runner.py`
   - `core/paper_stage_v2/render_capture.py`
   - `core/paper_stage_v2/review_blocked_patch.py`
   - `core/paper_stage_v2/publish_gate.py`
   - `core/multimodal_page_structure.py`
2. current tests in:
   - `tests/test_paper_stage_v2_runner.py`
3. design reference:
   - `docs/paper_stage_vfinal_design.md`
4. upstream compile handoff:
   - `docs/paper_stage_v2_step14_compile_handoff.md`

If this document and code/tests disagree, treat code/tests as current behavior.

## Current Status

Step 15 `page-budget adjustment loop` is currently considered real and closed in the implemented path.

Current expected path:

- Step 13 `promote` materializes canonical `paper.md`.
- Step 14 `writeup/compile` materializes canonical `paper.pdf`, `compile_record.json`, and optional `paper.tex`.
- Step 15 runs post-compile and pre-render.
- `render_capture` opens only after Step 15 reaches `completed`.

Current frozen happy-path backend remains:

- `compile_backend = emnlp_acl_latex`
- `compile_engine = v2_emnlp_acl_latex_v1`

## Real Step 15 Boundary

### Inputs actually consumed

`page-budget adjustment loop` consumes:

- frozen Step 14 compile bundle at `paper_stage_v2/bundles/compile_bundle.json`
- `paper_stage_v2/compile_record.json`
- canonical `paper.pdf`
- canonical `paper.tex` when `paper_tex_required = true`
- frozen round-budget policy through `paper_stage_policy.json`

The runtime intentionally does not reopen:

- `paper.md`
- writer draft artifacts
- content-review draft artifacts
- citation planning surfaces

### What Step 15 is allowed to change

Step 15 may change only layout-adjacent compile surfaces:

- `paper.tex`
- `paper.pdf`

It does not rewrite:

- `paper.md`
- claim text
- evidence text
- citation semantics
- promote lineage

### Current page-budget semantics that are real

The implemented count is now:

- anchored from the first page that contains `Abstract`
- stopped before the first page that contains `Limitations`, `References`, or `Appendix`
- filtered to non-blank counted pages only

Current real exclusions:

- title-only / frontmatter-only pages before `Abstract`
- `Limitations`
- `References`
- `Appendix`
- blank filler pages

Current shortfall behavior:

- does not insert blank filler pages before backmatter
- does not insert breaks before `\begin{abstract}`
- uses main-text break markers only inside the counted main-text region

Current over-budget behavior:

- applies layout tightening on `paper.tex`
- if the exact target still cannot be reached within budget, the subflow blocks rather than overclaiming success

## Active Authority And Lineage

### Authority split after Step 15

Current downstream authority is intentionally split:

- `compile_record.json` remains the historical Step 14 compile lineage record
- `page_budget_record.json` becomes the active PDF authority for downstream post-Step-15 consumers

This means downstream stages no longer assume that the Step 14 PDF sha is the final active PDF sha after layout adjustment.

### Canonical lineage checks that are now real

Step 15 now fail-closes on:

- compile bundle path drift
- compile bundle sha drift
- compile record path drift
- compile record sha drift
- compile-record-declared PDF path drift
- compile-record-declared PDF sha drift
- page-budget bundle path drift
- page-budget bundle record-output-path drift
- page-budget bundle PDF path / sha drift
- optional `paper.tex` path / sha drift when required
- invalid or missing round-budget policy

### Current downstream explicit dependencies

Current explicit Step 15 dependencies are now present in:

- `render_capture` bundle:
  - `page_budget_bundle.json`
  - `paper_stage_v2/page_budget_record.json`
- `review_blocked_patch_loop` bundle / record / contract:
  - `page_budget_record_path`
  - `page_budget_record_sha256`
- `publish_gate` bundle:
  - `paper_stage_v2/page_budget_record.json`
- `publish_gate` active contract validation:
  - `page_budget_record_path`
  - `page_budget_record_sha256`
  - `page_budget_record -> compile_record` path/sha binding

No current hidden Step 15 authority dependency remains in the implemented path.

## Outputs Considered Canonical

Successful Step 15 materializes:

- `paper_stage_v2/page_budget_record.json`
- canonical post-Step-15 `paper.pdf`
- canonical post-Step-15 `paper.tex` when required

Step 15 completion is only treated as real when:

- `page_budget_adjustment_loop` subflow is `completed`
- `page_budget_record.json` exists
- `page_budget_status = completed`
- exact main-text target is satisfied according to the implemented counted-page contract

## Failure And Blocked Semantics

### `completed`

- exact main-text page target satisfied
- downstream render path may open

### `blocked`

- Step 15 record persists
- active canonical PDF may still exist
- `render_capture` does not run
- runner returns non-success with `reason = page_budget_target_not_reached`

### `failed`

- bundle / schema / lineage / policy boundary broke
- Step 15 record is cleaned
- downstream render path does not open

## Downstream Adjacency Confirmed

Current downstream path after Step 15 is:

1. `render_capture`
   - consumes only `page_budget_bundle.json`, `page_budget_record.json`, and canonical `paper.pdf`
2. `pdf_review`
   - consumes render-native outputs from the Step-15-owned active PDF
3. `review_blocked_patch_loop`
   - validates the active reviewed PDF against both compile lineage and frozen Step 15 lineage
4. `publish_gate`
   - validates review-blocked record and active patch contract against frozen Step 15 lineage

## Targeted Test Surface

The following targeted coverage was used to verify Step 15 and its direct seams.

### Step 15 core contract and page-count tests

- `test_page_budget_estimator_excludes_limitations_references_and_appendix`
- `test_page_budget_assessment_excludes_title_only_frontmatter_page`
- `test_prepare_and_run_paper_stage_v2_materializes_page_budget_record_before_render_capture`
- `test_prepare_and_run_paper_stage_v2_blocks_before_render_when_page_budget_blocks`
- `test_run_page_budget_adjustment_loop_blocks_after_over_budget_tightening_stress`

### Step 15 to render seam tests

- `test_run_render_capture_fail_closes_on_tampered_bundle_output_paths`
- `test_run_render_capture_fail_closes_on_page_budget_record_pdf_path_mismatch`

### Step 15 to review / publish lineage tests

- `test_run_review_blocked_patch_loop_fail_closes_on_compile_record_pdf_sha_mismatch`
- `test_run_review_blocked_patch_loop_fail_closes_on_missing_page_budget_record`
- `test_run_publish_gate_fail_closes_on_compile_record_lineage_drift`
- `test_run_publish_gate_fail_closes_on_page_budget_record_compile_lineage_drift`
- `test_run_publish_gate_fail_closes_on_contract_page_budget_record_lineage_drift`
- `test_run_publish_gate_fail_closes_on_contract_page_budget_record_path_drift`

### End-to-end state / manifest confirmation

- happy-path assertions inside `test_prepare_and_run_paper_stage_v2_materializes_paper_package_contract`

## Test Execution Notes

Verified targeted passing batches include:

- `12 passed, 261 deselected` for the main Step 15 targeted review bundle
- `29 passed, 246 deselected` for the wider `page_budget or render_capture or review_blocked_patch or publish_gate` batch

This handoff does not claim that the entire repository test suite was run.

## Non-Blocking Residual Gaps

1. Over-budget pressure coverage is still narrower than shortfall / lineage / fail-closed coverage.
2. Full-file or full-repository pytest has not been completed in one batch.
3. Step 16 `light content review` is still intentionally out of scope for this handoff.

## Recommended Next Work

If continuing the same branch, the next sensible focus is no longer Step 15 closure itself.

Preferred next targets:

1. Step 16 light content review after page-budget edits
2. richer over-budget / long-document layout stress beyond current targeted loop tests
3. broader repo-wide regression runs after downstream publication-stage work changes

## Suggested Skills

- `handoff`
  - for refreshing this document after Step 16 or later downstream work
- `neat-freak`
  - for keeping docs aligned when the next downstream phase lands
- `diagnose`
  - if a future page-budget / render / review regression appears

## File Pointers

- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\page_budget.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\multimodal_page_structure.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\runner.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\render_capture.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\review_blocked_patch.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\publish_gate.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\tests\test_paper_stage_v2_runner.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\docs\paper_stage_v2_step14_compile_handoff.md`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\docs\paper_stage_vfinal_design.md`
