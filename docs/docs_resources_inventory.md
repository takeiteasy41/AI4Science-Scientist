# Docs And Resources Inventory

Reviewed on 2026-05-30 against the current code in this workspace.

This inventory covers Markdown files under `docs/` and `resources/`. It does
not cover generated root files such as `final_objective_summary.md` or
`latest_debate_log.md`.

Status values:

- `keep`: valid current design, spec, or user/runbook documentation.
- `update`: valid document that needed current-code correction.
- `delete-candidate`: historical plan, handoff, progress log, review brief, or
  checklist now superseded by current code, tests, and the new design docs.
- `removed`: file has been deleted from the current workspace after replacement.
- `do-not-touch`: paper, multimodal, or paper-stage V2 material excluded from
  this cleanup.

## New Stable Docs

| Path | Purpose | Status | Evidence | Action |
| --- | --- | --- | --- | --- |
| `docs/agent_scientist_overview.md` | Current overview for Agent Scientist workflow, stages, state, artifacts, ownership, and entrypoints. | keep | Derived from `main.py`, `workflows/discovery_loop.py`, `core/stage_registry.py`, `core/stage_progression_policy.py`, and experiment artifact/phase contracts. | Keep as the landing architecture map. |
| `docs/design/literature_retrieval.md` | Stable design for domain adaptation, literature retrieval, and benchmark context. | keep | Derived from `agents/domain_adapter.py`, `agents/librarian.py`, `agents/literature_connectors.py`, and `agents/benchmark_context_builder.py`. | Keep. |
| `docs/design/hypothesis_generation.md` | Stable design for structured ideation, quality validation, debate inputs, and hypothesis artifacts. | keep | Derived from `workflows/discovery_loop.py`, `agents/generator.py`, `agents/hypothesis_validator.py`, and related hypothesis tests. | Keep. |
| `docs/design/experiment_validation.md` | Stable design for host-controlled experiment validation. | keep | Derived from `agents/experiment_coordinator.py`, `agents/codex_experiment_agent.py`, `core/stage_runtime_config.py`, `core/experiment_artifact_contracts.py`, `core/experiment_stage_contracts.py`, and supervision tests. | Keep. |
| `docs/design/paper_stage_boundary.md` | Boundary-only paper-stage document. | keep | Derived from `workflows/discovery_loop.py::_run_multimodal_only_paper_stage()` and config. V2 internals intentionally not rewritten. | Keep as boundary. |
| `docs/docs_resources_inventory.md` | Inventory and cleanup decision record. | keep | Required by this cleanup so deletions are evidence-backed. | Keep. |
| `docs/implementation_gap_register.md` | Register for overpromised or incomplete implementation claims found during cleanup. | keep | First entry records partial domain keyword-filter coverage against `agents/domain_adapter.py` and `agents/domain_keywords.py`. | Keep and update only with evidence-backed gaps. |

## Existing Docs Directory

| Path | Purpose | Status | Evidence | Action |
| --- | --- | --- | --- | --- |
| `docs/multimodal_paper_cleanup_inventory.md` | Multimodal paper cleanup inventory. | do-not-touch | Multimodal paper generation is excluded by user request. | Keep unchanged. |
| `docs/multimodal_paper_mainline_baseline.md` | Current multimodal paper baseline. | do-not-touch | Paper-stage cleanup/refactor is explicitly out of scope. | Keep unchanged. |
| `docs/multimodal_paper_refactor_audit.md` | Multimodal paper refactor audit. | do-not-touch | Multimodal paper docs are excluded, even if audit-like. | Keep unchanged. |
| `docs/paper_stage_v2_governance_policy.md` | Paper stage V2 governance policy. | do-not-touch | V2 governance is excluded. | Keep unchanged. |
| `docs/paper_stage_v2_step14_compile_handoff.md` | Paper stage V2 compile handoff. | do-not-touch | V2 handoff material is excluded. | Keep unchanged. |
| `docs/paper_stage_v2_step15_page_budget_handoff.md` | Paper stage V2 page-budget handoff. | do-not-touch | V2 handoff material is excluded. | Keep unchanged. |
| `docs/paper_stage_vfinal_design.md` | Multimodal paper final design target. | do-not-touch | Paper generation stage is excluded. | Keep unchanged. |
| `docs/team_brief_ai4s_multimodal_paper_stage_cn.md` | Team-facing multimodal paper stage brief. | do-not-touch | Multimodal paper stage is excluded. | Keep unchanged. |

## Resources Directory

| Path | Purpose | Status | Evidence | Action |
| --- | --- | --- | --- | --- |
| `resources/codex_skills_paper_route_dev_handoff.md` | Paper route development handoff. | do-not-touch | Paper-route and multimodal-paper resources are excluded. | Keep unchanged. |
| `resources/codex_skills_paper_route_final_design.md` | Paper route final design. | do-not-touch | Paper-route resources are excluded. | Keep unchanged. |
| `resources/codex_skills_paper_route_phase_plan.md` | Paper route phase plan. | do-not-touch | Paper-route resources are excluded. | Keep unchanged. |
| `resources/codex_skills_paper_route_status.md` | Paper route status. | do-not-touch | Paper-route resources are excluded. | Keep unchanged. |
| `resources/multimodal_paper_evidence_architecture_handoff.md` | Multimodal paper evidence architecture handoff. | do-not-touch | Multimodal paper resources are excluded. | Keep unchanged. |
| `resources/multimodal_paper_figure_refactor_handoff.md` | Multimodal paper figure refactor handoff. | do-not-touch | Multimodal paper resources are excluded. | Keep unchanged. |
| `resources/paper_pipeline_multimodal_only_cutover_plan.md` | Paper multimodal-only cutover plan. | do-not-touch | Paper pipeline resources are excluded. | Keep unchanged. |
| `resources/experiment_validation_live_startup_path.md` | Live experiment-validation build and smoke-test runbook. | keep | It is a current user/runbook doc. During this cleanup its stale "no build script exists" finding was corrected against `tools/build_ai4s_codex_executor_image.ps1`. | Updated in place and kept. |
| `resources/experiment_validation_acceptance_criteria.md` | Acceptance criteria for already-landed experiment-validation optimization. | removed | Stable criteria are now captured in `docs/design/experiment_validation.md`; current source of truth is code/tests such as `core/experiment_state_machine.py`, `core/experiment_writer_contracts.py`, `tests/test_experiment_stage_exit_gates.py`, and `tests/test_experiment_writer_contracts.py`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/experiment_validation_codex_cli_migration_blueprint.md` | Codex experiment-validation blueprint. | removed | It mixed current design with long current-status/change-history bullets. Stable design is now in `docs/design/experiment_validation.md`; active code is `ExperimentCoordinator` plus `CodexExperimentAgent`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/experiment_validation_codex_preimplementation_checklist.md` | Codex experiment-validation checklist. | removed | It was a broad implementation checklist. Its stable requirements are now represented by code, `codex_skills/`, and `docs/design/experiment_validation.md`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/experiment_validation_codex_skill_file_checklist.md` | Drafting checklist for experiment executor/reviewer/artifact skills. | removed | The listed skill directories now exist under `codex_skills/ai4s-experiment-executor`, `codex_skills/ai4s-implementation-reviewer`, and `codex_skills/ai4s-artifact-contract`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/experiment_validation_design_v4.md` | Historical experiment-validation design v4. | removed | Stable design points are consolidated into `docs/design/experiment_validation.md`; the old file included landed-status sections and deferred batch framing. | Removed from current workspace; path absence verified after cleanup. |
| `resources/experiment_validation_implementation_plan.md` | Historical implementation plan. | removed | It explicitly said phases were already complete or historical. Current module behavior is documented in `docs/design/experiment_validation.md`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/experiment_validation_next_codex_handoff.md` | Compatibility note for paper cutover read chains. | keep | The stale process handoff was removed, but this path is retained as a small frozen compatibility note because `resources/paper_pipeline_multimodal_only_cutover_plan.md` reads it first. Current design source remains `docs/design/experiment_validation.md` and `docs/design/paper_stage_boundary.md`. | Restored as compatibility index; no run IDs or progress log retained. |
| `resources/experiment_validation_progress.md` | Experiment-validation progress log. | removed | It was explicitly a progress document with completed session tasks and changed files. `AGENTS.md` forbids run logs/progress diaries as durable docs. | Removed from current workspace; path absence verified after cleanup. |
| `resources/resource_aware_preflight_patch.md` | Patch-lane design/status note. | removed | Stable resource-degradation semantics are covered by current code/tests and summarized in `docs/design/experiment_validation.md`; the file was a completed patch note. | Removed from current workspace; path absence verified after cleanup. |
| `resources/hypothesis_generation_code_review_brief.md` | Review brief for hypothesis-generation claims. | removed | Review-specific instruction document, superseded by current code/tests and `docs/design/hypothesis_generation.md`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/hypothesis_generation_development_handoff.md` | Hypothesis generation development handoff. | removed | Handoff/process document with mojibake in this workspace and historical batch status. Stable design is now in `docs/design/hypothesis_generation.md`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/hypothesis_generation_implementation_mapping.md` | Historical mapping of hypothesis functions to old line numbers. | removed | Contained stale absolute path and line references, for example old `workflows/discovery_loop.py` line references that no longer match current CodeGraph locations. | Removed from current workspace; path absence verified after cleanup. |
| `resources/hypothesis_generation_initial_blueprint.md` | Draft blueprint for initial hypothesis generation. | removed | It explicitly said it was a draft and not necessarily implemented. Current implementation is documented in `docs/design/hypothesis_generation.md`. | Removed from current workspace; path absence verified after cleanup. |
| `resources/hypothesis_generation_runtime_behavior_handoff.md` | Runtime behavior handoff tied to a 2026-04-21 full run. | removed | Run-specific handoff with absolute date and observed run behavior. Stable current behavior is documented in `docs/design/hypothesis_generation.md`. | Removed from current workspace; path absence verified after cleanup. |

## Deletion Guardrails

Before deleting any file, the cleanup must satisfy all of these:

- The file is not paper, multimodal, or paper-stage V2 related.
- Stable design content has a replacement in `docs/agent_scientist_overview.md`
  or `docs/design/*.md`.
- Code/test sources are listed as evidence above.
- Deletion does not touch `core/paper_stage_v2/`, `core/multimodal_writeup/`,
  `scripts/multimodal_codex_*`, paper skills, paper schemas, or paper docs.

## Remaining Reference Check

After deletion, `resources/paper_pipeline_multimodal_only_cutover_plan.md`
still referenced `resources/experiment_validation_next_codex_handoff.md`.
Because that file is part of the paper/multimodal no-touch read chain, the path
was restored as a small frozen compatibility note instead of editing the paper
resource. The restored file redirects readers to the current design docs and
does not reintroduce run IDs, dated progress logs, or active task lists.

## Git Availability Note

`git status --short` run from `E:\01_project\ai4s_scientist\Agent_Scientist`
returned `fatal: not a git repository (or any of the parent directories): .git`.
This workspace appears to be a source copy without visible git metadata.
Cleanup verification therefore uses file inventory and path checks rather than
git diff.
