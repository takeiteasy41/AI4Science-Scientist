# `codex_skills` Paper Route Final Design v1.3

## 1. Background and Goal

This project is an AI4S co-scientist system. The current scope is **not** to change experiment validation. The scope is to add a new paper-generation route named `codex_skills` **after** experiment validation has finished and after the shared paper package has already been assembled.

The existing `native` multimodal paper route must remain intact.

The target state is a dual-route paper stage:

- `native`
- `codex_skills`

`codex_skills` is a route-local paper production system with three layers of control:

- writer Codex
- reviewer Codex
- supervisor hard gates

The design goal is higher evidence utilization and higher final PDF quality while preserving traceability and publish-path safety.

Document status note:

- this is the frozen v1.3 design target
- the repository-baseline inventory in this document reflects the design-freeze inspection that produced this spec
- it is **not** the live source of truth for current implementation status
- use `resources/codex_skills_paper_route_dev_handoff.md` and `resources/codex_skills_paper_route_status.md` for current-state implementation audit

## 2. Non-goals

The following are explicitly out of scope for v1.3:

- Do not change experiment validation stage logic.
- Do not refactor or rewrite the current `native` paper route.
- Do not add online `shadow_compare`.
- Do not allow Codex to freely read raw experiment logs as primary truth.
- Do not use `codex_owns_most` self-write/self-review/self-release behavior.
- Do not add a third online paper route.

## 3. Repository Baseline At Design Freeze

### 3.1 Confirmed existing paper-stage entrypoints

The current paper stage is entered through:

- `workflows/discovery_loop.py`
- `_run_paper_stage(...)`
- `_run_multimodal_only_paper_stage(...)`

The current paper-stage dispatcher already switches between:

- `prepare_and_run_multimodal_pdf(...)`
- `prepare_and_run_multimodal_pdf_via_codex_route(...)`

based on `PaperConfig.MULTIMODAL_ROUTE_MODE`.

### 3.2 Confirmed existing `paper` config surface

The current repository already has a `paper:` section in `config.yaml` and a parsed `PaperConfig` in `core/settings.py`.

Confirmed existing keys include:

- `paper.pipeline_mode`
- `paper.multimodal_enabled`
- `paper.multimodal_route_mode`
- `paper.multimodal_output_root`
- `paper.multimodal_writeup_type`
- `paper.multimodal_model_writeup`
- `paper.multimodal_model_writeup_small`
- `paper.multimodal_model_vlm`
- `paper.multimodal_num_cite_rounds`
- `paper.multimodal_writeup_reflections`
- `paper.multimodal_page_limit`
- `paper.multimodal_timeout_seconds`
- `paper.multimodal_retry_attempts`
- `paper.multimodal_retry_backoff_seconds`
- `paper.multimodal_citation_local_first`
- `paper.multimodal_citation_external_policy`
- `paper.multimodal_citation_local_skip_min_candidates`
- `paper.multimodal_figure_description_mode`
- `paper.multimodal_precomputed_figure_allow_appendix_gaps`
- `paper.multimodal_codex_route_script`
- `paper.multimodal_codex_model`
- `paper.multimodal_codex_timeout_seconds`
- `paper.multimodal_codex_dry_run`
- `paper.multimodal_codex_sandbox`
- `paper.multimodal_codex_skip_git_repo_check`

### 3.3 Confirmed existing shared paper package outputs

`core/multimodal_paper.py` currently writes the following package artifacts:

- `research_packet.json`
- `evidence_ledger.json`
- `claim_graph.json`
- `artifact_plan.json`
- `provenance_map.json`
- `paper_figure_data.json`
- `figure_manifest.json`
- `figure_review.json`
- `multimodal_project_manifest.json`
- `writeup_inputs/manifest.json`
- `writeup_inputs/shared_context.json`
- `writeup_inputs/core_brief.json`
- `writeup_inputs/section_briefs.json`
- `writeup_inputs/appendix_brief.json`
- `writeup_inputs/reflection_brief.json`
- `writeup_inputs/appendix_support.json`
- `writeup_inputs/sections/*.json`

### 3.4 Confirmed existing PDF / LaTeX / markdown route

Confirmed existing render path:

- `core/multimodal_paper.py::run_multimodal_pdf_generation(...)`
- `core/multimodal_writeup/cli.py`
- `core/multimodal_writeup/perform_writeup.py`
- template root: `core/multimodal_writeup/templates/emnlp_2026/`

### 3.5 Confirmed existing consistency / review / reflection / publish outputs

`core/multimodal_writeup/perform_writeup.py` currently writes or updates:

- `consistency_report.json`
- `review_issue_packet.json`
- `writeup_subflow_audit.json`

The current `writeup_subflow_audit` path already tracks native-paper subflows such as:

- citation expansion
- figure description VLM
- sectional drafting / deterministic markdown hydration
- consistency gate
- compile review loop
- VLM layout review
- review issue packet
- reflection integration
- final PDF publish

### 3.6 Confirmed existing early `codex_skills` scaffold

The repository already contains an early codex paper-route scaffold:

- `core/multimodal_codex_route.py`
- `scripts/multimodal_codex_paper_route.py`
- `resources/codex_schemas/paper_codex_writer_output_schema.json`
- `codex_skills/ai4s-paper-codex-writer/`
- `codex_skills/ai4s-paper-evidence-gate/`
- `tests/test_multimodal_codex_route.py`

This is confirmed to be an early prewrite-enhancement plus native-compile-fallback scaffold. It is **not** the final v1.3 dual-Codex route design.

## 4. Dual Route Model

The online paper stage should expose exactly two routes:

- `native`
  - Keep current behavior.
- `codex_skills`
  - New route-local paper generation path.

No online `shadow_compare` is part of v1.3.

## 5. `codex_skills` Three-layer Control

### 5.1 writer Codex

Responsibilities:

- evidence ingestion
- claim calibration
- section planning
- markdown draft generation
- support mapping
- figure/citation integration
- targeted patching
- limited LaTeX layout patching

Restrictions:

- must not invent new experiments
- must not invent new datasets
- must not invent new figures
- must not invent new claims beyond allowed policy
- must not freely browse raw experiment logs

### 5.2 reviewer Codex

Responsibilities:

- independent read-only review
- identify blocking / major / minor issues
- issue verification after patch rounds

Restrictions:

- must not modify draft files
- must not modify support maps
- must not modify route status or route audit
- must not read writer private scratch or self-justification

The reviewer has **blocking power**, but not release power.

### 5.3 supervisor hard gates

Responsibilities:

- structural validation
- render validation
- publish validation
- final route status attribution
- release / fail / fallback decision

The supervisor has final release authority.

## 6. Canonical Control Plane to Preserve

The following canonical paper-facing objects should continue to be generated by the shared package layer and should remain the control plane for both routes:

- `research_packet`
- `evidence_ledger`
- `claim_graph`
- `artifact_plan`
- `figure_review`
- `shared_context`
- `core_brief`
- `section_briefs`
- `appendix_brief`
- `reflection_brief`
- `writeup_inputs/manifest`

These are confirmed existing outputs in the repository today.

## 7. New Shared Derived Objects Required by v1.3

The following five shared derived objects are part of the v1.3 design target. They were **not** confirmed existing in the design-freeze inspection that produced this document unless explicitly stated below.

### 7.1 `figure_cards/*.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection as a shared derived object`

Purpose:

- bind figure usage policy to rendered figure artifacts

Minimum schema requirements:

- `figure_id`
- `figure_path`
- `figure_type = main | appendix`
- `allowed_locations`
- `forbidden_locations`
- `allowed_claim_ids`
- `forbidden_claim_ids`
- `allowed_takeaways`
- `forbidden_takeaways`
- `panel_structure`
- `data_source_ids`

### 7.2 `evidence_priority_seed.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection as a standalone shared derived object`

Purpose:

- expose non-Codex seed priorities for paper-facing evidence coverage

Required levels:

- `must_consider`
- `must_use_by_default`
- `appendix_only`
- `do_not_use_as_support`

### 7.3 `citation_candidates.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection as a standalone shared derived object`
- the current package does contain reference candidate logic, but not yet this standardized exported object

### 7.4 `citation_intent_seed.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection as a standalone shared derived object`

Required fields include:

- `intent_id`
- `section`
- `purpose`
- `strength = required | optional | gap_allowed`
- `candidate_citation_ids`
- `related_claim_ids`

### 7.5 `review_memory.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection as a standardized shared derived object`

Purpose:

- preserve known review and layout issue patterns for future Codex runs

## 8. `codex_skills` Fixed Flow

The v1.3 fixed flow is:

1. route workspace init
2. `route_input_snapshot` freeze
3. writer evidence ingestion
4. writer claim calibration
5. writer section planning
6. writer draft generation
7. `sentence_manifest` generation
8. writer support mapping
9. writer figure/citation integration
10. route-local render
11. reviewer independent review
12. writer targeted patch
13. rerender + rereview
14. publish / fail / fallback

### 8.1 Route workspace

Required route-local directories:

- `codex_route/inputs`
- `codex_route/draft`
- `codex_route/reviewer`
- `codex_route/render`
- `codex_route/reports`

Status:

- `codex_route/` exists only indirectly in the current early scaffold logic
- the final v1.3 directory contract is `required by v1.3`

### 8.2 `route_input_snapshot`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection`

Required fields:

- `route_mode`
- `run_id`
- `source_package_id`
- `source_hashes`
- `template_constraints`
- `route_budget`
- `permissions`
- `driver_version`
- `schema_hashes`
- `skill_hashes`
- `writer_prompt_hash`
- `reviewer_prompt_hash`
- `model_config`

### 8.3 `sentence_manifest`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection`

Purpose:

- deterministic sentence-level indexing between markdown and support sidecars

### 8.4 `section_support_maps`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection as a codex route object`

Minimum fields:

- `section_id`
- `markdown_source_hash`
- `sentence_manifest_hash`
- `claims_used`
- `empirical_sentences`
- `figure_references`
- `citation_references`
- `open_issues`

### 8.5 `citation_intent_map`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection`

It must be a fulfillment record, not only a list of intents.

### 8.6 `patch_manifests/*`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection`

Patch manifests must be append-only per iteration.

### 8.7 `paper_route_status.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection`

### 8.8 `route_audit.json`

Status:

- `required by v1.3`
- `not found in the design-freeze inspection`

## 9. Reviewer Issue Contract

The reviewer issue packet contract for v1.3 is:

### 9.1 `status` enum

- `open`
- `fixed`
- `partially_fixed`
- `stale`

### 9.2 `severity` enum

- `blocking`
- `major`
- `minor`

### 9.3 `category` enum

- `unsupported_claim`
- `overstrong_claim`
- `evidence_underuse`
- `figure_text_mismatch`
- `citation_gap`
- `citation_misfit`
- `layout`
- `appendix_organization`
- `schema_sync`

### 9.4 `required_action` enum

- `downgrade_claim`
- `add_support`
- `remove_sentence`
- `fix_figure_reference`
- `mark_citation_gap`
- `layout_patch`

### 9.5 State transition rules

- `open -> fixed | partially_fixed | stale`
- `partially_fixed -> fixed | open | stale`
- `stale -> fixed | open`

Additional rule:

- `stale` only means the old location no longer exists; it does not mean the issue is automatically resolved.

## 10. Three-layer Hard Gates

### 10.1 Draft structural gates

Required checks:

- required inputs exist
- required writer outputs exist
- schema valid
- `route_input_snapshot` hash valid
- `section_support_map` synchronized with current markdown hash
- `sentence_manifest` synchronized with current markdown
- no unknown `claim/evidence/figure/citation` IDs
- all empirical claim sentences have support
- figure references satisfy figure usage policy
- citations come from `citation_candidates`

### 10.2 Render gates

Required checks:

- route-local LaTeX exists
- route-local PDF compile succeeds
- figure files exist and are renderable
- compile log has no blocking error
- page images and page summaries were generated

### 10.3 Publish gates

Required checks:

- reviewer has no unresolved `blocking` issue
- all `fixed` issues have `verification_result=pass`
- no unresolved `blocking stale`
- `must_use_by_default` evidence fully covered
- `must_consider` evidence not silently omitted
- `do_not_use_as_support` evidence not used as positive support
- `required` citation intents satisfied
- page and template constraints satisfied
- final PDF exists
- final artifact origin matches actual publish path
- `paper_route_status.json` valid
- `route_audit.json` valid

## 11. Fallback and State Attribution

v1.3 supports:

- `fail_closed`
- `fallback_to_native_with_codex_artifacts_retained`

### 11.1 `paper_route_status.json`

Required fields:

- `selected_route`
- `selected_route_result`
- `fallback_route`
- `fallback_result`
- `final_artifact_origin = codex_skills | native_after_codex_failure`
- `published`

### 11.2 `route_audit.json`

Must record:

- stage-level route states
- per-iteration compile/review/patch results
- gate-level results
- final supervisor decision

## 12. Config Surface for v1.3

### 12.1 Confirmed existing today

Confirmed existing in the design-freeze inspection:

- `paper.multimodal_route_mode`
- `paper.multimodal_codex_route_script`
- `paper.multimodal_codex_model`
- `paper.multimodal_codex_timeout_seconds`
- `paper.multimodal_codex_dry_run`
- `paper.multimodal_codex_sandbox`
- `paper.multimodal_codex_skip_git_repo_check`

### 12.2 Required additions for v1.3

Required by design, but not found in the design-freeze inspection:

- `paper.multimodal_codex_writer_model`
- `paper.multimodal_codex_reviewer_model`
- `paper.multimodal_codex_reviewer_enabled`
- `paper.multimodal_codex_failure_policy`
- `paper.multimodal_codex_max_iterations`
- `paper.multimodal_codex_max_compile_attempts_per_iteration`
- `paper.multimodal_codex_max_latex_layout_patches_per_iteration`
- `paper.multimodal_codex_allow_new_claims`
- `paper.multimodal_codex_allow_new_figures`
- `paper.multimodal_codex_allow_external_citation_expansion`
- `paper.multimodal_codex_write_standard_pdf_only_on_success`

## 13. v1.3 Implementation Guards

The following guards are part of the final design and must be enforced during implementation:

1. `evidence_priority_map` must record seed trace, `coverage_status`, and `covered_by_sentence_ids`.
2. Figure gates must validate more than `figure_id` existence. They must validate:
   - `allowed_locations`
   - `allowed_claim_ids`
   - `forbidden_claim_ids`
   - takeaway boundary
3. `citation_intent_map` must be a fulfillment record.
4. Patch manifests must be append-only and record:
   - before/after hashes
   - `trigger_issue_ids`
   - whether support maps were regenerated
5. LaTeX layout patching may only change layout and may not change:
   - body text
   - caption semantics
   - claim meaning
   - numbers
   - citations
6. `review_memory_next.json` must be emitted after a route run.
7. `appendix_patch_entries` need a minimum schema and must not add core claims or promote appendix-only evidence.

## 14. Items Not Found At Design-Freeze Time And Requiring Later Confirmation

The following items were not found as existing implementation objects in the design-freeze inspection and must be treated as future work until implemented unless later status documents confirm they have landed:

- `route_input_snapshot.json`
- `evidence_priority_seed.json`
- `evidence_priority_map.json`
- `figure_cards/*.json`
- `citation_candidates.json` as a standardized exported object
- `citation_intent_seed.json`
- `citation_intent_map.json`
- `review_memory.json`
- `review_memory_next.json`
- `sentence_manifest/*.json`
- `section_support_maps/*.json`
- `patch_manifests/*`
- `paper_route_status.json`
- `route_audit.json`
- dual-Codex reviewer/writer model split config
- supervisor hard-gate runner dedicated to `codex_skills`

## 15. Existing Internal References Worth Re-reading During Implementation

The repository already contains related internal docs that may help implementation, but they are not the source of truth for v1.3:

- `resources/multimodal_paper_evidence_architecture_handoff.md`
- `resources/multimodal_paper_figure_refactor_handoff.md`
- `resources/paper_pipeline_multimodal_only_cutover_plan.md`

Implementation must prefer current code and tests over older docs if they disagree.
