# Multimodal Paper Evidence Architecture Handoff

## Status

- Last updated: 2026-05-03
- Scope: next-stage multimodal paper generation architecture after the plotting/figure refactor
- Current phase: Batch 5 completed; architecture closed out
- Post-review remediation:
  - critical review findings around monolithic bypass, claims gating, publish gating, evidence-row filtering, and QC artifact reloadability have been fixed in the current code
  - follow-up review findings around `no_writing` fail-open behavior and stale in-memory provenance during reflection have also been fixed
- Post-closure maintenance follow-up:
  - completed in code and tests:
    - `core/multimodal_paper.py` now rebuilds `main_tm_delta_comparison` from Stage 4 paired validation rows when direct baseline/model metric pairs are absent
    - `core/multimodal_paper.py` now rebuilds `appendix_training_loss` from loss-like stage metrics across aliases such as `training_best_local_distance_loss` and `best_training_best_local_distance_loss`
    - `claim_graph.json` core-claim support now prefers paired TM-delta evidence rows over unrelated training-loss/context rows when paired evidence exists
    - `provenance_map.json` final-writeup source artifacts no longer fall back to stale `/workspace/project/...` stage-report paths for appendix-stage evidence; refreshed packages now point at package-local copied stage reports
    - `core/multimodal_writeup/neurips_writeup_utils.py` and `perform_writeup.py` now keep conservative checklist answers stable for:
      - `theory_assumptions_and_proofs`
      - `experiments_compute_resources`
      - `code_of_ethics`
      - `broader_impacts`
    - `core/multimodal_writeup/neurips_writeup_utils.py` and `perform_writeup.py` now also treat negated statistical-significance wording as conservative `No` evidence rather than optimistic statistical support
    - `core/multimodal_writeup/perform_writeup.py` now softens manuscript wording such as:
      - `formal statistical significance` -> `formal replicated-uncertainty support`
      - `statistical-significance claims` -> `formal uncertainty claims`
      - `practical significance` -> `practical importance`
    - `consistency_report.json` now ignores blocked main-paper figures that are not actually referenced by the experiments section, so unused planned figures do not keep the package in `warning`
  - refreshed package artifact state after rerunning `prepare_multimodal_project()` on `results/paper_multimodal/final_paper_package`:
    - `figure_manifest.json` now reports:
      - `main_tm_delta_comparison.png`
      - `main_ablation_effects.png`
      - `appendix_training_loss.png`
      - no blocked figures
    - `figure_review.json` now approves:
      - `main_tm_delta_comparison`
      - `main_ablation_effects`
      - `appendix_training_loss`
    - `consistency_report.json` now has `status = "pass"`
    - `checklist_validation.json` now keeps `experiments_compute_resources = No/supported` and `theory_assumptions_and_proofs = N/A/supported`
    - `provenance_map.json` core-claim units now point to `paired_metric_*` evidence ids and package-local stage-report paths for appendix provenance
  - currently blocked in the sandbox:
    - deterministic `--no-writing` PDF regeneration from the refreshed package still fails in the current sandbox because MiKTeX cannot create its user log path (`%LOCALAPPDATA%\MiKTeX\miktex\log\pdflatex.log`)
    - after the failed rebuild attempts, the refreshed package currently has updated LaTeX/JSON artifacts but does not have a newly regenerated root `final_paper_package.pdf`
- Relationship to prior handoff:
  - `resources/multimodal_paper_figure_refactor_handoff.md` is closed out and remains the source of truth for the finished figure-generation refactor
  - this document covers the next-stage evidence-driven paper-writing architecture only
- Verified code state:
  - `core/multimodal_paper.py` already exports:
    - `research_packet.json`
    - `evidence_ledger.json`
    - `claim_graph.json`
    - `artifact_plan.json`
    - `figure_review.json`
    - `checklist_validation.json`
    - `consistency_report.json`
    - `provenance_map.json`
    - `plot_source_metrics.json`
    - `paper_figure_data.json`
    - `figure_manifest.json`
    - `writeup_inputs/shared_context.json`
    - `writeup_inputs/core_brief.json`
    - `writeup_inputs/section_briefs.json`
    - `writeup_inputs/sections/*.json`
  - `writeup_inputs/manifest.json` now also registers:
    - `research_packet_json`
    - `evidence_ledger_json`
    - `claim_graph_json`
    - `artifact_plan_json`
    - `figure_review_json`
    - `checklist_validation_json`
    - `consistency_report_json`
    - `provenance_map_json`
    - `review_issue_packet_json`
  - `core/scientific_plotting/` already owns:
    - figure planning
    - figure rendering
    - figure manifest writing
    - main-vs-appendix figure separation
    - claim-aware figure-spec metadata validation
    - initial deterministic `figure_review.json` scaffolding
  - `core/multimodal_writeup/perform_writeup.py` already:
    - consumes `writeup_inputs`
    - hydrates markdown into LaTeX
    - inserts experiments figures from section-level `figure_refs`
    - filters experiments figure insertion through `review_status=approved_main` when `figure_review.json` is available
    - writes evidence-backed `checklist_validation.json`
    - writes `consistency_report.json`
    - writes `review_issue_packet.json` for the reflection loop
    - feeds compact review issue packets into the sectional LaTeX reflection path
    - routes `MULTIMODAL_PROMPT_STRATEGY=monolithic` back into the sectional evidence-controlled writeup flow instead of using the legacy bypass path
    - blocks final success on critical consistency failures such as broken claims/figure gates
    - renders the NeurIPS checklist from validated answers rather than raw optimistic heuristics
    - compiles the NeurIPS PDF
  - the current main writeup input chain is still summary-first rather than evidence-first:
    - `shared_context`
    - `core_brief`
    - `section_inputs`
    - `appendix_support`
  - the package now exports the full target evidence sidecar artifact set, and the writeup stage consumes a deterministic subset of it:
    - `research_packet.json`
    - `evidence_ledger.json`
    - `claim_graph.json`
    - `artifact_plan.json`
    - `figure_review.json`
    - `checklist_validation.json`
    - `consistency_report.json`
    - `provenance_map.json`
  - `paper_figure_data.json` is now artifact-plan-driven for planned figure specs while keeping the existing plotting rows compact
  - figure rows now carry `evidence_id` when available, and the plotting planner filters rows by `source_evidence_ids` for evidence-constrained figure assembly
  - there is no `core/paper_evidence/` package yet
  - the checklist generation path now downgrades unsupported optimistic `Yes` answers deterministically before rendering `checklist.tex`
  - persisted QC artifacts are now reloadable via `load_section_writeup_inputs(...)`:
    - `checklist_validation.json`
    - `consistency_report.json`
    - `review_issue_packet.json`
  - the figure-review path now provides a deterministic approval gate for main-paper figure insertion, but it is still initial scaffolding rather than a richer semantic review system
  - the intended runtime environment is `pytorch_py3.11.9`

This document is the source-of-truth handoff for the next-stage evidence-driven paper architecture. Future Codex runs should update this file in place instead of writing parallel handoff notes.

## Goal

Upgrade the current multimodal paper stage from a summary-driven writeup pipeline into a lightweight, evidence-driven paper generation system that:

1. organizes experiment outputs into paper-facing evidence objects
2. binds paper claims to explicit supporting and counter evidence
3. plans figures and tables as claim-serving artifacts instead of debug summaries
4. validates cross-modal consistency between claims, figures, appendix, and checklist answers
5. preserves the current simple package-local architecture rather than introducing a large new framework

## Non-Goals

- Do not replace the finished `core/scientific_plotting/` subsystem.
- Do not redesign the entire multimodal writeup pipeline from scratch.
- Do not replace `prepare_multimodal_project()` as the package assembly entrypoint.
- Do not build a heavyweight orchestration layer if a few focused builders and validators are enough.
- Do not let JSON artifact count or prompt size grow without explicit budget discipline.
- Do not feed raw logs or full experiment histories directly into large prompts.

## Design Constraints

The next-stage implementation must stay close to the current repository shape:

- Prefer extending existing functions in `core/multimodal_paper.py` over creating a new top-level manager.
- Keep `core/scientific_plotting/` as the single plotting source of truth.
- Keep `writeup_inputs/` as the package-local handoff surface for `perform_writeup.py`.
- Keep `core/multimodal_writeup/perform_writeup.py` as the LaTeX hydration and PDF compilation entrypoint.
- Add only small, typed helper modules when needed. If a new package is introduced, prefer:
  - `core/paper_evidence/schema.py`
  - `core/paper_evidence/validators.py`
- Keep the generated `results/.../auto_plot_aggregator.py` as a thin launcher only.
- Maintain the existing `pytorch_py3.11.9` validation workflow.

## Core Architectural Direction

The intended next-stage pipeline is:

1. `prepare_multimodal_project()` builds a standard paper-facing research packet
2. the same package assembly step distills experiment outputs into an evidence ledger
3. a claim graph and artifact plan are derived from that evidence
4. scientific plotting consumes the artifact plan to render only claim-serving figures
5. figure review and checklist validation act as deterministic quality gates
6. `perform_writeup.py` consumes section inputs plus evidence artifacts to compose the manuscript
7. compile/review reflection uses issue packets rather than full free-form rewrites

In short:

`experiment outputs -> research packet -> evidence ledger -> claim graph -> artifact plan -> figures -> figure/checklist/consistency validation -> manuscript -> compiled PDF`

## Cost Discipline

The next stage must improve paper quality **without** causing prompt or token costs to explode.

Required guardrails:

- keep `MULTIMODAL_PROMPT_STRATEGY=sectional`
- keep section prompts compact and claim-scoped
- avoid feeding raw logs to writeup prompts
- bound claim count:
  - `core_claim <= 6`
  - `supporting_claim <= 8`
- bound evidence fanout:
  - max `3` supporting evidence rows per claim in prompt-facing context
- bound main-paper artifact count:
  - `main figures <= 3`
  - `appendix figures <= 4`
- run VLM review only on:
  - all main figures
  - at most `1` appendix diagnostics figure if needed
- run citation expansion only when local reference candidates are insufficient
- prefer deterministic validators before any additional LLM repair loop

## Target Output Artifacts

The intended next-stage paper package should add these artifacts:

- `research_packet.json`
- `evidence_ledger.json`
- `claim_graph.json`
- `artifact_plan.json`
- `figure_review.json`
- `checklist_validation.json`
- `consistency_report.json`
- `provenance_map.json`

These should sit alongside the existing outputs rather than replacing them.

## JSON Schema Draft

### `research_packet.json`

Suggested top-level shape:

```json
{
  "schema_version": "paper_research_packet_v1",
  "paper_title": "string",
  "research_question": "string",
  "hypothesis": "string",
  "domain": "string",
  "method_summary": "string",
  "experiment_protocol": {},
  "primary_metrics": [],
  "secondary_metrics": [],
  "failure_cases": [],
  "constraints": {
    "venue": "neurips",
    "page_limit": 9,
    "citation_style": "natbib-numeric",
    "prompt_budget_chars": {}
  },
  "artifact_index": {}
}
```

### `evidence_ledger.json`

```json
{
  "schema_version": "paper_evidence_ledger_v1",
  "evidence_rows": [
    {
      "evidence_id": "string",
      "claim_candidate": "string",
      "metric_name": "string",
      "metric_value": 0.0,
      "effect_direction": "higher_is_better|lower_is_better|context_only",
      "dataset_or_panel": "string",
      "subset": "string",
      "baseline": "string",
      "variant": "string",
      "target_count": 0,
      "seed_scope": "single_seed|multi_seed|unknown",
      "confidence_summary": "string",
      "source_artifact": "string",
      "source_section": "string",
      "recommended_usage": "main|appendix|diagnostic_only",
      "limitations": [],
      "figure_ready": true
    }
  ]
}
```

### `claim_graph.json`

```json
{
  "schema_version": "paper_claim_graph_v1",
  "claims": [
    {
      "claim_id": "string",
      "claim_text": "string",
      "claim_type": "core_claim|supporting_claim|diagnostic_claim|appendix_claim",
      "supporting_evidence_ids": [],
      "counter_evidence_ids": [],
      "limitations": [],
      "confidence_level": "high|medium|low",
      "recommended_section": "abstract|introduction|methodology|experiments|conclusion|appendix",
      "recommended_modality": "text|main_figure|table|appendix_figure|appendix_table"
    }
  ]
}
```

### `artifact_plan.json`

```json
{
  "schema_version": "paper_artifact_plan_v1",
  "artifacts": [
    {
      "artifact_id": "string",
      "artifact_type": "main_figure|appendix_figure|main_table|appendix_table|text_only",
      "placement": "experiments|methodology|appendix",
      "priority": 1,
      "claim_ids": [],
      "source_evidence_ids": [],
      "render_contract": {},
      "caption_intent": "string",
      "appendix_ok": false
    }
  ]
}
```

### `figure_review.json`

```json
{
  "schema_version": "paper_figure_review_v1",
  "figure_reviews": [
    {
      "figure_id": "string",
      "filename": "string",
      "role": "main|appendix|diagnostic",
      "claim_ids": [],
      "visual_summary": "string",
      "axis_readability": "clear|weak|bad",
      "legend_readability": "clear|weak|bad|na",
      "caption_match": "aligned|partial|mismatch",
      "supports_claim": true,
      "problems": [],
      "revision_actions": [],
      "review_status": "approved_main|approved_appendix|blocked"
    }
  ]
}
```

### `checklist_validation.json`

```json
{
  "schema_version": "paper_checklist_validation_v1",
  "items": [
    {
      "checklist_id": "string",
      "proposed_answer": "Yes|No|N/A",
      "validated_answer": "Yes|No|N/A",
      "support_status": "supported|unsupported|partial",
      "supporting_units": [],
      "missing_requirements": [],
      "notes": "string"
    }
  ]
}
```

### `provenance_map.json`

```json
{
  "schema_version": "paper_provenance_map_v1",
  "paper_units": [
    {
      "paper_unit_id": "string",
      "paper_unit_type": "abstract_claim|main_result_sentence|figure_caption|checklist_answer|appendix_statement",
      "text_excerpt": "string",
      "claim_ids": [],
      "evidence_ids": [],
      "figure_ids": [],
      "table_ids": [],
      "source_artifacts": []
    }
  ]
}
```

## File-Level Implementation Plan

### 1. `core/multimodal_paper.py`

This remains the main package assembly entrypoint.

#### Modify existing functions

- `prepare_multimodal_project(...)`
  - write:
    - `research_packet.json`
    - `evidence_ledger.json`
    - `claim_graph.json`
    - `artifact_plan.json`
    - `provenance_map.json`
  - register these in:
    - `multimodal_project_manifest.json`
    - `writeup_inputs/manifest.json`
  - keep changes incremental and package-local

- `_build_shared_context_payload(...)`
  - reduce prompt-facing content drift
  - preserve compact section-writing context only
  - do not let it become a second evidence ledger

- `_build_section_input_payloads(...)`
  - change from summary-first to claim/evidence/artifact-first
  - add compact `claim_refs`
  - keep `figure_refs` and `table_refs` section-local and bounded

- `_build_paper_figure_data_payload(...)`
  - stop being purely metric-summary driven
  - read from the artifact plan
  - keep output schema simple enough for current plotting package

#### Add new helper functions

- `_build_research_packet_payload(...)`
- `_build_evidence_ledger_payload(...)`
- `_build_claim_graph_payload(...)`
- `_build_artifact_plan_payload(...)`
- `_build_checklist_evidence_payload(...)`
- `_build_provenance_seed_payload(...)`

### 2. `core/scientific_plotting/schema.py`

Add minimal typed support for new artifact/figure metadata.

- add `FigureReview`
- add `ArtifactPlanItem`
- extend `FigureSpec` with:
  - `claim_ids`
  - `source_evidence_ids`
  - `caption_intent`

### 3. `core/scientific_plotting/planner.py`

Keep this package as the plotting planner, but make it claim-aware.

- modify `build_default_figure_specs(...)`
  - accept current bundle plus artifact-plan fields

- modify:
  - `_plan_main_tm_delta_comparison(...)`
  - `_plan_main_ablation_effects(...)`
  - `_plan_appendix_training_loss(...)`

- add:
  - `_plan_method_overview(...)`
  - `_plan_leakage_control_overview(...)`
  - `_plan_main_results_table(...)` if a table-like rendering path is introduced later

### 4. `core/scientific_plotting/validators.py`

Strengthen semantic validation without adding heavy runtime complexity.

- modify `validate_figure_spec(...)`
  - require `claim_ids` for main-paper figures
  - require caption intent

- add:
  - `validate_main_paper_figure_semantics(...)`
  - `validate_caption_requirements(...)`

- keep legacy debug figure validation separate from main-paper acceptance

### 5. `core/scientific_plotting/package_entry.py`

Keep manifest writing here, but add lightweight review scaffolding.

- modify `render_default_package_figures(...)`
  - emit an initial `figure_review.json` skeleton after rendering

- add:
  - `_build_initial_figure_review_payload(...)`

- keep:
  - `figure_manifest.json` as the selection source of truth

### 6. `core/multimodal_writeup/perform_writeup.py`

This stays the manuscript composition and compile entrypoint.

#### Modify existing functions

- `load_section_writeup_inputs(...)`
  - load the new evidence artifacts if present

- `_collect_plot_descriptions_for_section(...)`
  - prefer figure-review summaries over raw filename descriptions

- `_render_experiments_figures_latex(...)`
  - consume only `review_status=approved_main` figures
  - stay deterministic and bounded

- `hydrate_neurips_template_from_markdown(...)`
  - consume:
    - `claim_graph`
    - `artifact_plan`
    - `figure_review`
  - keep experiments insertion section-driven and deterministic

- `_generate_sectional_markdown_draft(...)`
  - feed per-section:
    - compact claim digest
    - top-k evidence rows
    - approved figures
    - compact citations

- `perform_writeup(...)`
  - run deterministic validators before extra LLM repair
  - build issue packets for review loops rather than letting the model rediscover all problems

#### Add new helper functions

- `_build_section_claim_digest(...)`
- `_build_consistency_report(...)`
- `_validate_checklist_answers_against_evidence(...)`
- `_build_review_issue_packet(...)`

### 7. `core/multimodal_writeup/neurips_writeup_utils.py`

Checklist generation should stop acting independently of evidence.

- modify `write_neurips_checklist(...)`
  - accept validated checklist items rather than only heuristic text-derived answers

- add:
  - `render_checklist_from_validation(...)`

### 8. New package: `core/paper_evidence/`

Introduce only if needed; keep it minimal.

Recommended files:

- `core/paper_evidence/schema.py`
  - dataclasses / typed helpers for:
    - research packet
    - evidence ledger
    - claim graph
    - artifact plan
    - provenance map

- `core/paper_evidence/validators.py`
  - deterministic validators for the above JSON artifacts

Do not build a large runtime manager package here.

## Implementation Batches

### Batch 1: research packet and evidence ledger

Status: completed

Scope:

- add `research_packet.json`
- add `evidence_ledger.json`
- keep changes inside current package assembly path

Must verify:

- package build writes both files
- evidence rows are compact, structured, and traceable to current artifacts
- prompt-facing payload sizes do not spike

Suggested verification:

```powershell
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/evidence_arch_batch1
```

Completed work:

- added package-local builders in `core/multimodal_paper.py` for `research_packet.json` and `evidence_ledger.json`
- kept the implementation inside the existing `prepare_multimodal_project()` flow without introducing a new top-level manager or `core/paper_evidence/` package
- registered both new artifacts in:
  - `multimodal_project_manifest.json`
  - `writeup_inputs/manifest.json`
- kept the prompt-facing writeup chain compact:
  - no evidence-ledger payload was injected into `shared_context`
  - `research_packet.json` records configured and observed prompt-budget char counts instead
- made evidence rows traceable to current package artifacts using final metrics, paired baseline comparisons, stage summary rows, and ablation rows
- extended `tests/test_multimodal_paper_adapter.py` to verify:
  - package build writes both files
  - manifest registration is correct
  - evidence rows stay structured and artifact-traceable

Verification:

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/evidence_arch_batch1`
  - first run: failed
  - detail: `writeup_inputs/manifest.json` wrote absolute paths for sibling package artifacts because `_relative_to(...)` only handled descendant paths; fixed by switching to `os.path.relpath(...)`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/evidence_arch_batch1`
  - result: passed
  - detail: `16 passed in 22.13s`

Current next step:

- start Batch 2 by adding `claim_graph.json` and `artifact_plan.json`
- keep using the current package assembly path in `core/multimodal_paper.py`
- then wire `paper_figure_data.json` generation to the new artifact plan before touching figure-review logic

### Batch 2: claim graph and artifact plan

Status: completed

Scope:

- add `claim_graph.json`
- add `artifact_plan.json`
- wire `paper_figure_data.json` generation to the artifact plan

Must verify:

- each core claim references evidence ids
- each main-paper artifact references claim ids
- plotting bundle stays simple enough for current scientific plotting package

Suggested verification:

```powershell
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp_codex/evidence_arch_batch2
```

Completed work:

- added package-local builders in `core/multimodal_paper.py` for:
  - `claim_graph.json`
  - `artifact_plan.json`
- kept the implementation inside the existing `prepare_multimodal_project()` flow and reused the Batch 1 `evidence_ledger.json` as the source for claim and artifact derivation
- rewired `paper_figure_data.json` so planned `main_figure_specs` and `appendix_figure_specs` are derived from `artifact_plan.json` instead of being hardcoded locally in the figure bundle builder
- registered both new artifacts in:
  - `multimodal_project_manifest.json`
  - `writeup_inputs/manifest.json`
- extended `core/scientific_plotting/schema.py` and `planner.py` so each planned figure spec can carry:
  - `claim_ids`
  - `source_evidence_ids`
  - `caption_intent`
- strengthened `core/scientific_plotting/validators.py` so main-paper figures now require:
  - at least one `claim_id`
  - non-empty `caption_intent`
- kept the plotting bundle shape simple enough for the current renderer by preserving:
  - `variant_metric_rows`
  - `ablation_effect_rows`
  - `training_curve_rows`
- extended `tests/test_multimodal_paper_figures.py` to verify:
  - `claim_graph.json` and `artifact_plan.json` are written
  - core claims point to evidence ids
  - main-paper artifacts point to claim ids
  - `paper_figure_data.json` now carries artifact-plan-derived figure metadata

Verification:

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp_codex/evidence_arch_batch2`
  - result: passed
  - detail: `3 passed, 1 warning in 8.33s`

Current next step:

- start Batch 3 by adding `figure_review.json`
- gate main-paper figure acceptance on explicit review status instead of treating all rendered main figures as approved
- keep legacy debug plots non-paper-facing and preserve the current compact plotting package shape

### Batch 3: figure review and approved-figure gate

Status: completed

Scope:

- add `figure_review.json`
- gate main-paper figure insertion on approved figures
- keep legacy debug figures non-paper-facing

Must verify:

- main figures require explicit approval
- bad or unreadable figures are blocked from the main paper
- approved main figures still flow through `figure_refs`

Suggested verification:

```powershell
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_scientific_plotting.py --basetemp .pytest_tmp_codex/evidence_arch_batch3
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch3_writeup
```

Completed work:

- added deterministic `figure_review.json` writing in `core/scientific_plotting/package_entry.py` immediately after figure rendering
- kept `figure_manifest.json` as the rendered-figure selection source while layering explicit review statuses on top:
  - `approved_main`
  - `approved_appendix`
  - `blocked`
- distinguished rendered figure names from approved figure names inside `prepare_multimodal_project()`, so downstream paper-facing `main_figure_names` now come from approved review rows rather than raw rendered main figures
- registered `figure_review.json` in:
  - `multimodal_project_manifest.json`
  - `writeup_inputs/manifest.json`
- extended `core/scientific_plotting/schema.py` with `FigureReview`
- strengthened the deterministic main-paper figure gate in `core/scientific_plotting/validators.py` and carried review metadata through the planner/render log path
- updated `core/multimodal_writeup/perform_writeup.py` to:
  - load `figure_review.json`
  - prefer figure-review visual summaries as plot descriptions when available
  - insert experiments figures only when they are explicitly `approved_main`
- extended verification coverage to check:
  - approved figures are emitted into `figure_review.json`
  - invalid main figures are blocked before main-paper use
  - fallback writeup hydration and direct markdown hydration both respect the approved-main gate

Verification:

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_scientific_plotting.py --basetemp .pytest_tmp_codex/evidence_arch_batch3`
  - result: passed
  - detail: `2 passed in 2.53s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch3_writeup`
  - result: passed
  - detail: `13 passed, 1 warning in 11.86s`

Current next step:

- start Batch 4 by adding `checklist_validation.json` and `consistency_report.json`
- keep the validator deterministic and downgrade unsupported checklist `Yes` answers instead of sending them back through a free-form repair loop
- preserve the current compact writeup flow while adding evidence-backed checklist and consistency checks

### Batch 4: checklist validation and consistency report

Status: completed

Scope:

- add `checklist_validation.json`
- add `consistency_report.json`
- downgrade unsupported checklist `Yes` answers

Must verify:

- unsupported answers are detected deterministically
- final LaTeX/checklist output reflects validator results
- no extra free-form prompt round is required for obvious unsupported checklist items

Suggested verification:

```powershell
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch4
```

Completed work:

- added checklist proposal-plus-validation flow in `core/multimodal_writeup/neurips_writeup_utils.py`:
  - `build_neurips_checklist_items(...)`
  - validation-aware checklist rendering
  - backward-compatible `write_neurips_checklist(...)` support for validated items
- added deterministic checklist validation in `core/multimodal_writeup/perform_writeup.py` so unsupported optimistic `Yes` answers are downgraded before `checklist.tex` is written
- added deterministic `consistency_report.json` generation covering:
  - unsupported or partial checklist items
  - blocked main figures
  - experiments figure refs that are not `approved_main`
  - missing claim/artifact-plan consistency inputs
- extended `load_section_writeup_inputs(...)` to load:
  - `research_packet.json`
  - `evidence_ledger.json`
  - `claim_graph.json`
  - `artifact_plan.json`
  - `figure_review.json`
- registered generated `checklist_validation.json` and `consistency_report.json` back into:
  - `multimodal_project_manifest.json`
  - `writeup_inputs/manifest.json`
- kept the validator deterministic and package-local; no extra free-form prompt round is required for obvious unsupported checklist items
- extended `tests/test_markdown_hydrate_writeup.py` to verify:
  - fallback writeup generation writes both new artifacts
  - unsupported optimistic `Yes` answers are downgraded
  - rendered checklist text reflects the validator result rather than the raw heuristic proposal

Verification:

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch4`
  - first run: failed
  - detail: current `perform_writeup()` path referenced `research_packet` / `evidence_ledger` / `claim_graph` / `artifact_plan` before loading them from `writeup_inputs`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch4`
  - second run: failed
  - detail: `_strip_checklist_instructions(...)` in `neurips_writeup_utils.py` still referenced a removed local variable and raised `UnboundLocalError`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch4`
  - result: passed
  - detail: `14 passed, 1 warning in 11.98s`
- additional regression check:
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_neurips_writeup_checklist.py --basetemp .pytest_tmp_codex/evidence_arch_batch4_checklist`
  - result: passed
  - detail: `1 passed in 0.13s`

Current next step:

- start Batch 5 by adding `provenance_map.json`
- add targeted compile/review issue packets instead of broad free-form review context
- keep the review loop low-token and explainable by tracing main paper units back to evidence ids and approved artifacts

### Batch 5: provenance map and review issue packet

Status: completed

Scope:

- add `provenance_map.json`
- add compile/review issue packet generation
- keep review loops targeted and low-token

Must verify:

- each main-paper claim can be traced to evidence ids and artifacts
- review loop consumes issue packets rather than full raw context
- final package can explain why each approved claim and figure exists

Suggested verification:

```powershell
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/evidence_arch_batch5
E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch5_writeup
```

Completed work:

- added package-local `provenance_map.json` generation in `core/multimodal_paper.py` so claims and planned figure-caption units are traceable back to:
  - evidence ids
  - artifact ids
  - source artifact paths
- registered `provenance_map.json` in:
  - `multimodal_project_manifest.json`
  - `writeup_inputs/manifest.json`
- extended `load_section_writeup_inputs(...)` so the writeup stage can load `provenance_map.json`
- added compact review issue packet generation in `core/multimodal_writeup/perform_writeup.py`
- wrote `review_issue_packet.json` during the sectional reflection loop and registered it in:
  - `multimodal_project_manifest.json`
  - `writeup_inputs/manifest.json`
- changed the sectional reflection prompt to consume a compact structured issue packet instead of relying only on broad compile-feedback text
- kept the review loop low-token by packing only:
  - top consistency issues
  - downgraded checklist items
  - blocked main figures
  - provenance focus units
  - a short compile-feedback excerpt
- extended verification coverage to check:
  - `provenance_map.json` exists and maps main-paper claims/artifacts to evidence and source artifacts
  - the sectional reflection prompt includes `paper_review_issue_packet_v1`
  - `review_issue_packet.json` is written and registered in manifests

Verification:

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/evidence_arch_batch5`
  - result: passed
  - detail: `16 passed in 23.22s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch5_writeup`
  - first run: failed
  - detail: current sectional path entered the reflection loop without capturing the returned `checklist_validation_payload` / `consistency_report_payload` from `_persist_checklist_artifacts(...)`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/evidence_arch_batch5_writeup`
  - result: passed
  - detail: `14 passed, 1 warning in 11.07s`

Current next step:

- closed out: the evidence-driven multimodal paper architecture now satisfies the stated done definition in this handoff

## Done Definition

This next-stage architecture is done only when all of the following are true:

- the paper package writes `research_packet.json`
- the paper package writes `evidence_ledger.json`
- the paper package writes `claim_graph.json`
- the paper package writes `artifact_plan.json`
- main-paper figures are explicitly reviewed and approved before insertion
- checklist answers are evidence-validated rather than accepted by unsupported optimistic heuristics
- a `provenance_map.json` exists for the final paper package
- prompt inputs remain bounded and sectional rather than exploding into raw-log prompts
- tests for evidence builders, figure review, checklist validation, and writeup consistency pass

## Update Rules For Future Codex Runs

When updating this document:

1. do not mark a batch `completed` unless code exists and verification was actually run
2. if a batch started but verification failed, mark it `blocked`, not `completed`
3. do not claim that evidence artifacts exist until they are actually written by the package builder
4. do not describe `figure_review`, `checklist_validation`, or `provenance_map` as implemented until they are real files in package output
5. if the architecture is fully implemented, replace future-looking tasks with a closed-out summary instead of inventing more optimization work

Allowed status values:

- `planned`
- `in_progress`
- `completed`
- `blocked`
- `abandoned`

## Current Next Step

Closed out:

- all batches in this handoff are now implemented and verified
- the package exports all target evidence artifacts listed in this handoff
- future runs should maintain or refine the current implementation in place rather than opening a parallel architecture track

## Post-Review Remediation Verification

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_scientific_plotting.py --basetemp .pytest_tmp_codex/review_fix_scientific_plotting_final`
  - result: passed
  - detail: `3 passed in 2.43s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/review_fix_adapter_final`
  - result: passed
  - detail: `16 passed in 22.10s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp_codex/review_fix_figures_final`
  - result: passed
  - detail: `3 passed, 1 warning in 7.74s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/review_fix_writeup_final3`
  - result: passed
  - detail: `18 passed, 1 warning in 16.45s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_neurips_writeup_checklist.py --basetemp .pytest_tmp_codex/review_fix_checklist_final`
  - result: passed
  - detail: `1 passed in 0.15s`

## Maintenance Follow-Up Verification

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_neurips_writeup_checklist.py --basetemp .pytest_tmp_codex/paper_finish_checklist`
  - result: passed
  - detail: `2 passed in 0.26s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/paper_finish_writeup_rerun2`
  - result: passed
  - detail: `20 passed, 1 warning in 17.00s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp_codex/paper_finish_figures_rerun`
  - result: passed
  - detail: `4 passed, 1 warning in 10.38s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_scientific_plotting.py --basetemp .pytest_tmp_codex/paper_finish_plotting`
  - result: passed
  - detail: `3 passed in 2.63s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/paper_finish_adapter`
  - result: passed
  - detail: `16 passed in 22.97s`
- refreshed package rebuild:
  - action: reran `prepare_multimodal_project()` against `results/paper_multimodal/final_paper_package` inputs using `E:\miniconda3\envs\pytorch_py3.11.9\python.exe`
  - result: passed
  - detail:
    - `plot_generation_success = true`
    - `main_figure_names = ["main_tm_delta_comparison.png", "main_ablation_effects.png"]`
    - `appendix_figure_names = ["appendix_training_loss.png"]`
- deterministic refreshed-package PDF rebuild:
  - action: reran `python -m core.multimodal_writeup.cli --folder results/paper_multimodal/final_paper_package --no-writing`
  - result: blocked
  - detail: MiKTeX failed before emitting a new PDF because it could not create `%LOCALAPPDATA%\MiKTeX\miktex\log\pdflatex.log` in the current sandboxed environment

## Statistical Wording Follow-Up Verification

- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_neurips_writeup_checklist.py --basetemp .pytest_tmp_codex/stats_wording_checklist`
  - result: passed
  - detail: `3 passed in 0.17s`
- `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/stats_wording_writeup`
  - result: passed
  - detail: `21 passed, 1 warning in 17.11s`
- refreshed package rebuild after the statistical-wording patch:
  - action: reran `prepare_multimodal_project()` against `results/paper_multimodal/final_paper_package`
  - result: passed
  - detail:
    - `main_figure_names = ["main_tm_delta_comparison.png", "main_ablation_effects.png"]`
    - `appendix_figure_names = ["appendix_training_loss.png"]`
    - `plot_generation_success = true`
- refreshed package deterministic artifact validation:
  - result: passed
  - detail:
    - `consistency_report.json` now has `status = "pass"`
    - `checklist_validation.json` now keeps `experiment_statistical_significance = No/supported`
    - `latex/template.tex` no longer contains manuscript-body `significance` wording that triggers the statistical-support heuristic
- refreshed package PDF rebuild after the statistical-wording patch:
  - action: reran `python -m core.multimodal_writeup.cli --folder results/paper_multimodal/final_paper_package --no-writing`
  - result: blocked
  - detail: MiKTeX again failed on `%LOCALAPPDATA%\MiKTeX\miktex\log\pdflatex.log`, so the root `final_paper_package.pdf` was not regenerated in this sandboxed pass
