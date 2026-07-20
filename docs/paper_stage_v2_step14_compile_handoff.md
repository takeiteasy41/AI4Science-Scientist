# Paper Stage V2 Step 14 Compile Handoff

Updated: 2026-05-25

## Purpose

This document is the current handoff note for Step 14 `writeup/compile` in the `paper_stage_v2` path.

It is not a replacement for the stable design docs. Its job is to tell the next agent or reviewer what is already true in code and tests, what the real contract boundary is, and what still needs caution.

Historical note:

- Step 15 has since landed on this branch.
- This document remains compile-focused.
- For the active post-compile PDF authority and current downstream lineage after layout adjustment, see `docs/paper_stage_v2_step15_page_budget_handoff.md`.

## Scope And Truth Sources

Scope of this handoff:

- Step 14 `writeup/compile`
- the Step 13 `promote` to Step 14 `compile` boundary
- immediate downstream adjacency that depends on compile artifacts:
  - `render_capture`
  - `pdf_review`
  - `review_blocked_patch_loop`
  - `publish_gate`

Source-of-truth order used for this handoff:

1. current implementation in:
   - `core/paper_stage_v2/compile.py`
   - `core/paper_stage_v2/runner.py`
   - `core/paper_stage_v2/status.py`
   - `core/paper_stage_v2/render_capture.py`
   - `core/paper_stage_v2/pdf_review.py`
2. current tests in:
   - `tests/test_paper_stage_v2_runner.py`
3. design reference:
   - `docs/paper_stage_vfinal_design.md`

If this document and code/tests disagree, treat code/tests as current behavior.

## Current Status

Step 14 `writeup/compile` is currently considered real and closed in the implemented path.

Current expected path:

- Step 12 `content_review_patch_loop` is real and must not be reopened casually.
- Step 13 `promote` is real and must stay on the current canonical path.
- Step 14 `writeup/compile` now consumes only canonical Step 13 outputs and frozen governance inputs.

Current frozen happy-path backend:

- `compile_backend = emnlp_acl_latex`
- `compile_engine = v2_emnlp_acl_latex_v1`

The deterministic backend still exists in code as a diagnostic/configurable surface, but it is not the happy-path contract used by the current tests or current publish path.

## Real Step 14 Boundary

### Inputs actually consumed

`writeup/compile` consumes:

- `paper.md`
- `paper_stage_v2/promote_record.json`
- `submission_readiness_contract.json`
- `reference_exemplar_profile.json`
- `paper_stage_policy.json`
- `venue_profile.json`
- `writeup_inputs/manifest.json`
- `writeup_inputs/reference_layout_profile.json`
- `figure_cards/manifest.json`
- frozen compile bundle at `paper_stage_v2/bundles/compile_bundle.json`

### Canonical lineage checks that are now real

Before or during compile, the implementation now fail-closes on:

- `paper.md` missing or stale relative to the bundle
- `promote_record.json` missing or stale relative to the bundle
- `promote_record.target_paper_path` not matching canonical `paper.md`
- `promote_record.post_promote_target_sha256` missing
- `promote_record.post_promote_target_sha256` not matching current `paper.md`
- compile bundle path drift
- compile bundle output-path drift
- governance input path drift
- governance summary drift
- compile decision drift:
  - backend
  - engine
  - `paper_tex_required`
  - `template_name`
  - `template_source_dir`
  - `latex_engine`

### Step 13 lineage fields now enforced by Step 14

Compile now requires promote record lineage to be present and non-empty for:

- `source_draft_sha256`
- `source_grounding_sha256`
- `source_normalization_record_path`
- `source_normalization_record_payload_sha256`

Compile bundle and compile record now explicitly carry:

- `promoted_source_draft_sha256`
- `promoted_source_grounding_sha256`
- `promoted_source_normalization_record_path`
- `promoted_source_normalization_record_payload_sha256`

Bundle execution also rejects drift between bundle lineage and promote record lineage for those fields.

### Outputs considered canonical

Successful Step 14 materializes:

- `paper.pdf`
- `paper_stage_v2/compile_record.json`
- `paper.tex` when `paper_tex_required = true`

Compile completion is only treated as real when:

- `writeup_compile` subflow is `completed`
- `paper.md` exists
- `promote_record.json` exists
- `compile_record.json` exists
- `paper.pdf` exists

## Failure Semantics That Are Now Real

### Compile failure cleanup

If compile fails after writing partial artifacts, the runtime now attempts terminal cleanup of:

- `paper.pdf`
- `paper.tex`
- `paper_stage_v2/compile_record.json`
- LaTeX side artifacts such as `.aux`, `.bbl`, `.blg`, `.log`, `.out`, `.toc`
- copied template support files such as `acl.sty`, `acl_natbib.bst`, `references.bib`

If that cleanup itself fails, the error is extended with terminal cleanup context and the stage still fail-closes.

### Control-plane consistency after compile failure

On compile failure:

- subflow state marks `writeup_compile` as:
  - `status = failed`
  - `implemented = true`
  - `outputs_present = false`
- `stage_io_contract.json` is rewritten so `writeup_compile` remains implemented but has no output files
- `status` and final `result payload` no longer expose `pdf_path` merely because a stray `paper.pdf` file exists
- fail-closed manifest also hides `pdf_path` and omits `compile_outputs` unless compile is genuinely completed

### Inputs-ready classification

The compile failure classifier now treats the following as input-boundary failures rather than generic runtime failures:

- missing promote target sha
- promote target path drift
- promote target sha drift
- missing promote source draft sha
- missing promote source grounding sha
- missing promote normalization record path
- missing promote normalization record payload sha
- bundle vs promote lineage drift

## Downstream Adjacency Confirmed

Step 14 still feeds the current downstream path:

- `render_capture` validates compile bundle path/sha, compile record path/sha, and PDF path/sha
- `pdf_review` consumes render outputs based on compile-produced PDF lineage
- `review_blocked_patch_loop` validates compile-record PDF lineage
- `publish_gate` validates compile-record lineage before final gate decisions

Current compile record already exposes the lineage fields needed for these downstream checks:

- source paper path/sha
- promote record path/sha
- promoted target sha
- promoted source draft sha
- promoted source grounding sha
- promoted source normalization record path
- promoted source normalization record payload sha

No current missing-field gap was found that blocks downstream lineage validation.

## Targeted Test Surface

The following targeted coverage was used to verify Step 14 and its adjacent seams.

### Compile-only lineage and contract tests

- `test_run_writeup_compile_detects_promote_record_target_sha_drift`
- `test_materialize_compile_bundle_fails_closed_on_promote_record_target_sha_drift`
- `test_materialize_compile_bundle_fails_closed_on_missing_promote_lineage_fields`
- `test_run_writeup_compile_reuses_frozen_bundle_without_writeup_input_reloads`
- `test_run_writeup_compile_fails_closed_on_governance_decision_drift_in_bundle`
- `test_run_writeup_compile_fails_closed_on_individual_governance_decision_field_drift`
- `test_run_writeup_compile_fails_closed_on_promoted_lineage_drift_in_bundle`
- `test_run_writeup_compile_fail_closes_on_tampered_bundle_output_paths`
- `test_run_writeup_compile_fails_closed_on_invalid_compile_bundle_schema`
- `test_run_writeup_compile_materializes_optional_paper_tex_when_required`
- `test_run_writeup_compile_fail_closes_when_stale_optional_tex_survives_cleanup`
- `test_run_writeup_compile_cleans_partial_outputs_on_failure`
- `test_build_compile_bundle_uses_frozen_governance_backend`

### Runner-state and failure-propagation tests

- `test_prepare_and_run_paper_stage_v2_compile_failure_does_not_downgrade_completed_promote`
- `test_prepare_and_run_paper_stage_v2_compile_failure_persists_failed_io_contract_and_hides_partial_pdf`
- `test_prepare_and_run_paper_stage_v2_marks_compile_governance_drift_as_not_ready`
- `test_prepare_and_run_paper_stage_v2_render_failure_does_not_downgrade_completed_compile`

### Step 13 to Step 14 boundary confirmation

- `test_run_promote_record_closes_content_review_and_citation_lineage_on_completion`
- happy-path end-to-end assertions inside `test_prepare_and_run_paper_stage_v2_materializes_paper_package_contract`

### Downstream adjacency checks

- `test_run_review_blocked_patch_loop_fail_closes_on_compile_record_pdf_sha_mismatch`
- `test_run_publish_gate_fail_closes_on_compile_record_lineage_drift`

## Test Execution Notes

Targeted pytest coverage was run in split batches because a larger combined run exceeded the local timeout budget.

Verified passing batches total:

- `25 passed`

This handoff does not claim that the entire `tests/test_paper_stage_v2_runner.py` file was run in one shot.

## Out Of Scope For This Step

These are intentionally not part of Step 14 closure:

- reopening Step 13 `promote` for non-compile-adjacent reasons
- documenting Step 15 internals in this compile-focused handoff
- implementing Step 16 light content review
- removing the diagnostic deterministic backend entirely
- changing final publish-readiness policy away from the current EMNLP LaTeX path

## Residual Risks

### Non-blocking

1. Full-file pytest was not completed as one single invocation because the larger grouped run exceeded local timeout.
2. `deterministic_markdown_pdf` remains in code as a diagnostic/configurable backend.

### What to watch if work resumes here

1. If frozen governance is changed to use the deterministic backend for real publish readiness, re-check that this does not silently weaken the final-ready contract.
2. Step 15 has landed after this handoff was first written; if Step 16 or later stages mutate canonical paper outputs after Step 15, refresh both this handoff and the dedicated Step 15 handoff.
3. If additional compile-side provenance fields are introduced in promote or citation verification, keep compile bundle and compile record explicit rather than relying on implicit promote-record passthrough.

## Recommended Next Work

If continuing the same branch, the next sensible focus is not more Step 14 polishing.

Preferred next targets:

1. Step 16 light content review after page-budget edits
2. broader downstream publication-stage regression after Step 15 active-PDF lineage changes
3. only after those, re-check whether compile-to-render and review/publish lineage still remain closed

## Suggested Skills

- `handoff`
  - for refreshing this document after Step 15 or Step 16 changes
- `neat-freak`
  - for keeping docs aligned with code when the next phase lands
- `diagnose`
  - if a future compile/render/review regression appears

## File Pointers

- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\compile.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\runner.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\status.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\render_capture.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\core\paper_stage_v2\pdf_review.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\tests\test_paper_stage_v2_runner.py`
- `E:\01_project\ai4s_scientist\Agent_Scientist - 副本\docs\paper_stage_vfinal_design.md`
