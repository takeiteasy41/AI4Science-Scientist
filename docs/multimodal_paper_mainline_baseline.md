# Multimodal Paper Stage Mainline Baseline

## Purpose

This document freezes the current mainline design of the multimodal paper-writing stage so future cleanup can remove thickness without breaking the active path.

This is not a historical audit log. It is the current architecture baseline derived from:

- current implementation
- current tests
- current default configuration

## Active Configuration Baseline

The current repository default paper path is:

- `config.yaml`
  - `paper.pipeline_mode = multimodal_only`
  - `paper.multimodal_enabled = true`
  - active venue/profile is fixed to AAAI 2027
  - `paper.stage_v2_compile_backend = aaai_latex`

## Canonical Runtime Call Path

The current paper-stage entry chain is:

1. `workflows/discovery_loop.py::DiscoveryWorkflow._run_paper_stage(...)`
2. `DiscoveryWorkflow._run_multimodal_only_paper_stage(...)`
3. `core/multimodal_paper.py::prepare_and_run_multimodal_pdf(...)`
4. `core/multimodal_paper.py::prepare_multimodal_project(...)`
5. `core/multimodal_paper.py::run_multimodal_pdf_generation(...)`
6. `core/multimodal_writeup/cli.py::main()`
7. `core/multimodal_writeup/perform_writeup.py::perform_writeup(...)`

Tests that lock this in:

- `tests/test_discovery_multimodal_only_paper_pipeline.py`
- `tests/test_multimodal_paper_adapter.py`
- `tests/test_multimodal_paper_figures.py`
- `tests/test_markdown_hydrate_writeup.py`

## Frozen Mainline Subflow

The mainline should be treated as the following ordered subflow:

1. `paper-stage dispatch`
   - `DiscoveryWorkflow._run_paper_stage(...)` selects `multimodal_only`.
   - Legacy paper writing must not run on the default path.

2. `package assembly`
   - `prepare_multimodal_project(...)` creates a local paper package under `results/paper_multimodal/...`.
   - Upstream paper-facing input priority is:
     1. schema-valid `final_closure`
     2. schema-valid `experiment_materials_handoff`
     3. canonical artifact scraping fallback from experiment outputs

3. `seed draft and shared context construction`
   - The package builder resolves the paper-facing hypothesis, source markdown, numeric metrics, stage rows, parameter rows, ablation rows, references, and copied artifacts.
   - `paper.md`, `idea.md`, and shared summary files are written before downstream writeup execution.

4. `paper-facing evidence architecture`
   - The package builder constructs the downstream paper contract in this order:
     1. `research_packet.json`
     2. `evidence_ledger.json`
     3. `claim_graph.json`
     4. `artifact_plan.json`
     5. `paper_figure_data.json`
     6. `provenance_map.json`
     7. `writeup_inputs/sections/*.json`
     8. `writeup_inputs/manifest.json`
   - The packet-first ordering is test-locked and should remain explicit.

5. `figure planning, rendering, and gating`
   - `core/scientific_plotting/package_entry.py::render_default_package_figures(...)` consumes `paper_figure_data.json`.
   - The active figure path is:
     - planner
     - deterministic renderer
     - deterministic validators
     - heuristic `figure_review.json`
   - Paper-facing plot success depends on approved main-paper figures.
   - Appendix-only figures do not count as paper-facing success.

6. `writeup-input contract handoff`
   - `prepare_multimodal_project(...)` writes the stable writeup contract bundle:
     - `shared_context.json`
     - `appendix_support.json`
     - `core_brief.json`
     - `section_briefs.json`
     - `appendix_brief.json`
     - `reflection_brief.json`
     - `research_packet.json`
     - `evidence_ledger.json`
     - `claim_graph.json`
     - `artifact_plan.json`
     - `provenance_map.json`
     - `figure_review.json`
     - `manifest.json`

7. `sectional evidence-controlled writeup`
   - `perform_writeup(...)` loads the writeup-input manifest and runs the active writeup path.
   - The real subflow is:
     1. load writeup inputs
     2. consume precomputed figure inputs
     3. merge bibliography and venue template
     4. optionally enrich figure descriptions with VLM
     5. either run sectional LLM drafting or deterministic markdown hydration fallback
     6. run consistency gate
     7. run reflection / compile-review loop when enabled
     8. write `review_issue_packet.json`
     9. write final `provenance_map.json`
     10. compile and publish the final PDF

8. `writeup audit and status persistence`
   - `perform_writeup(...)` writes:
     - `consistency_report.json`
     - `review_issue_packet.json`
     - `writeup_subflow_audit.json`
   - `run_multimodal_pdf_generation(...)` writes `multimodal_pdf_status.json` and preserves partial outputs across retries.

## Lettered Mainline

For cleanup and refactor discussions, the multimodal paper stage can be referred to with the following lettered chain:

- `A` packaging and evidence assembly
  - package root creation
  - upstream input resolution
  - copied artifacts / copied stage artifacts / copied executable sources
  - `research_packet.json`
  - `evidence_ledger.json`
  - `claim_graph.json`
  - `artifact_plan.json`
  - seed `provenance_map.json`

- `B` figure planning, rendering, and initial figure gate
  - `paper_figure_data.json`
  - `core/scientific_plotting/*`
  - `figure_manifest.json`
  - heuristic `figure_review.json`

- `C` writeup-input contract assembly
  - `writeup_inputs/manifest.json`
  - `shared_context.json`
  - `core_brief.json`
  - `section_briefs.json`
  - `appendix_brief.json`
  - `reflection_brief.json`
  - `writeup_inputs/sections/*.json`

- `D` citation expansion
  - optional local-first plus external citation rounds during writeup

- `E` pre-writeup figure multimodal enrichment
  - optional VLM figure-description refresh for missing or weak figure descriptions

- `F` six-section body generation
  - active path: sectional LLM drafting
  - fallback path: deterministic markdown hydration

- `G` consistency gate
  - `consistency_report.json`

- `H` compile-review loop
  - reflection-stage compile feedback over the drafted LaTeX manuscript

- `I` post-PDF VLM layout review
  - compiled-PDF visual review for layout, density, and appendix organization

- `J` review issue packet synthesis
  - `review_issue_packet.json`
  - merges compile feedback, figure state, and VLM layout findings into concrete revision targets

- `K` reflection integration
  - revise the manuscript from the issue packet or converge with no changes

- `L` final PDF publish and outer retry wrapper
  - final LaTeX compile
  - publish stable PDF
  - outer subprocess retry / fallback status handling in `run_multimodal_pdf_generation(...)`

## Mainline Module Ownership

### Keep as core mainline

- `workflows/discovery_loop.py`
  - only the multimodal paper dispatch and checkpoint wiring
- `core/multimodal_paper.py`
  - package assembly
  - evidence architecture
  - figure bundle assembly
  - writeup input contract assembly
  - writeup process launch
- `core/scientific_plotting/package_entry.py`
  - figure-package entry
- `core/scientific_plotting/planner.py`
  - main and appendix figure planning
- `core/scientific_plotting/renderer.py`
  - deterministic figure rendering
- `core/scientific_plotting/validators.py`
  - deterministic figure validation
- `core/multimodal_writeup/cli.py`
  - writeup subprocess entrypoint
- `core/multimodal_writeup/perform_writeup.py`
  - writeup, QC, reflection, provenance, PDF publish
- `core/multimodal_writeup/venue_config.py`
  - venue template resolution
- `core/paper_section_normalization.py`
  - six-section normalization contract

### Mainline artifacts that should remain first-class

- `multimodal_project_manifest.json`
- `multimodal_pdf_status.json`
- `research_packet.json`
- `evidence_ledger.json`
- `claim_graph.json`
- `artifact_plan.json`
- `paper_figure_data.json`
- `figure_manifest.json`
- `figure_review.json`
- `writeup_inputs/manifest.json`
- `consistency_report.json`
- `review_issue_packet.json`
- `writeup_subflow_audit.json`
- final-writeup `provenance_map.json`

## Code And File Candidates Outside The Mainline

These are not all immediately deletable. They are grouped by cleanup risk.

### Group A: explicit legacy compatibility path

These exist to preserve the old paper branch and are outside the default mainline:

- removed in Batch 2

Cleanup note:

- The legacy branch has already been removed and `PaperConfig.PIPELINE_MODE` has been collapsed to `multimodal_only`.

### Group B: legacy or compatibility wrappers inside the active stack

Removed in Batch 4:

- `paper.multimodal_prompt_strategy` config surface
- `PaperConfig.MULTIMODAL_PROMPT_STRATEGY = monolithic` compatibility
- `core/multimodal_writeup/perform_writeup.py::__main__`
- compatibility CLI flags `--mode`, `--model-agg-plots`, and `--plot-reflections`

Cleanup note:

- `_legacy_perform_writeup(...)` was removed in Batch 2.
- The active writeup subprocess surface is now `core/multimodal_writeup/cli.py` only.

### Group C: diagnostic figure path, not paper-facing mainline

These remain as debug or opt-in compatibility behavior:

- removed in Batch 2

Cleanup note:

- The legacy debug figure bundle has already been removed from the active plotting path.

### Group D: standalone review subsystem not used by the default writeup path

This subsystem is not the active paper-generation mainline:

- removed in Batch 2

Important caveat:

- Shared PDF text loading now lives in `core/multimodal_writeup/pdf_text.py`.

### Group E: unreferenced or weakly related example assets

Removed in Batch 3:

- `core/multimodal_writeup/fewshot_examples/*`

Cleanup note:

- These PDFs were not referenced by the current AAAI mainline or tests.
- The active paper path no longer carries a bundled few-shot example asset directory.

### Group F: workspace-generated debug or scratch directories

These are not source-code architecture and can be reviewed as cleanup candidates if they are not intentionally retained experiment outputs:

- `.pytest_tmp_*`
- `.writeup_verify/`
- `tmp/`
- `tmp_latest_pdf_pages/`
- `tmp_latest_pdf_pages_after_fix/`
- `tmp_vlm_debug_pages/`
- `tmp_vlm_extract_debug/`
- `tmp_vlm_isolated_debug/`
- `tmp_vlm_payload_debug/`
- `tmp_vlm_postfix_debug/`

Cleanup note:

- Treat these as workspace noise, not pipeline code.
- Review separately from experiment outputs such as `results/`, `experiment_results/`, and `experiment_checkpoints/`.

## Files That Look Thick But Are Still Mainline

Do not classify these as unrelated just because they are large:

- `core/multimodal_paper.py`
  - this is the package-and-evidence orchestrator
- `core/multimodal_writeup/perform_writeup.py`
  - this is the writeup/QC/publish orchestrator
- `core/scientific_plotting/planner.py`
  - this is the current figure planning layer
- `core/scientific_plotting/package_entry.py`
  - this is the current figure entry/gating layer

The future cleanup target for these files is internal decomposition, not deletion.

## Recommended Cleanup Order

1. Freeze the mainline contract around `prepare_multimodal_project(...)` and `perform_writeup(...)`.
2. Remove the explicit legacy paper branch from `workflows/discovery_loop.py` and `agents/paper_writer.py`.
3. Collapse compatibility wrappers that no longer represent real alternate flows.
4. Extract shared helpers from `perform_llm_review.py`, then remove the unused review driver and its few-shot review assets.
5. Remove diagnostic plot legacy code if nobody still needs opt-in debug figures.
6. Clean workspace-generated scratch directories separately from retained experiment artifacts.

## Practical Refactor Boundary

For the next optimization pass, treat the paper stage as two orchestrators plus one figure subsystem:

- `prepare_multimodal_project(...)`
  - everything up to stable writeup-input contract emission
- `core/scientific_plotting/*`
  - figure planning, rendering, review seed
- `perform_writeup(...)`
  - everything from writeup-input loading to PDF publish

If a future change does not serve one of those three blocks, it is probably cross-cutting thickness, compatibility residue, or debug debt.
