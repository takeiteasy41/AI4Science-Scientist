# Multimodal Paper Refactor Audit

## Audit Basis

- Audit date: 2026-05-04
- Source of truth order used for this audit:
  - current implementation
  - current tests
  - repository handoff/design docs
- Scope:
  - multimodal-only paper stage
  - package assembly, figure planning/rendering/review, writeup, checklist, consistency, provenance

## Current Real Entry And Call Path

The current default paper-stage dispatch is:

1. `workflows/discovery_loop.py::DiscoveryWorkflow._run_paper_stage(...)`
2. `DiscoveryWorkflow._run_multimodal_only_paper_stage(...)`
3. `core/multimodal_paper.py::prepare_and_run_multimodal_pdf(...)`
4. `prepare_multimodal_project(...)`
5. `run_multimodal_pdf_generation(...)`
6. `core/multimodal_writeup/perform_writeup.py::perform_writeup(...)`

The repository default config is:

- `config.yaml`
  - `paper.pipeline_mode = multimodal_only`

## Core Modules Actually Used By The Main Chain

### Active package assembly / paper-facing evidence path

- `core/multimodal_paper.py`
  - upstream paper-facing input resolution
  - seed markdown generation
  - `research_packet.json`
  - `evidence_ledger.json`
  - `claim_graph.json`
  - `artifact_plan.json`
  - `provenance_map.json` (seed stage)
  - `writeup_inputs/`

### Active figure path

- `core/scientific_plotting/package_entry.py`
- `core/scientific_plotting/planner.py`
- `core/scientific_plotting/renderer.py`
- `core/scientific_plotting/validators.py`

These currently own:

- figure spec planning
- figure rendering
- `figure_manifest.json`
- initial deterministic `figure_review.json`

### Active writeup / QC / PDF path

- `core/multimodal_writeup/perform_writeup.py`

This currently owns:

- `writeup_inputs` loading
- sectional writeup path
- deterministic markdown hydration fallback
- `checklist_validation.json`
- `consistency_report.json`
- final-writeup `provenance_map.json`
- `review_issue_packet.json`
- LaTeX compilation

### Active upstream structured inputs

- `core/experiment_final_closure.py`
  - `paper_ready_final_closure_v1`
- `core/experiment_materials.py`
  - `experiment_materials_handoff_v1`

## Main-Chain Upstream Priority Confirmed In Code

The current paper-facing upstream priority implemented in `core/multimodal_paper.py` is:

1. schema-valid `final_closure`
2. schema-valid `experiment_materials_handoff`
3. canonical artifact scraping fallback

This priority is already present in the main package entry, but it is not yet applied uniformly enough across all downstream builders.

## Compatibility / Legacy / Diagnostic Paths Still Present

These are present in the repo but are not the default paper-stage main chain:

- `workflows/discovery_loop.py::DiscoveryWorkflow._run_legacy_paper_stage(...)`
- `agents/paper_writer.py::PaperWriterAgent`
- `core/multimodal_writeup/perform_writeup.py::_legacy_perform_writeup(...)`
- `core/scientific_plotting/renderer.py::render_legacy_plot_source_bundle(...)`

Current role of these paths:

- explicit `paper.pipeline_mode=legacy` compatibility
- diagnostic / fallback plotting outputs
- historical direct markdown paper-writing path

They should remain isolated from the `multimodal_only` main chain.

## Domain-Specific Hard Coding Observed

### In generic paper package / claim / figure code

- `core/multimodal_paper.py`
  - protein-specific literature ranking aliases:
    - `AlphaFold`
    - `RoseTTAFold`
    - `PSIPRED`
    - `Phyre`
    - `EquiFold`
  - protein-specific cohort / metric preferences:
    - `low_homology_holdout`
    - `broad_post_cutoff_panel`
    - `moderate_homology_expansion`
    - `adaptive_low_homology_tm_score_delta_mean`
    - `adaptive_broad_tm_score_delta_mean`
  - protein-specific methodology / experiment must-cover language:
    - local geometric memory
    - retrieval-conditioned pair-bias
    - `retrieval_pair_bias_signal`
    - `pair_gate_mlp`
    - `identity_calibration`

- `core/scientific_plotting/planner.py`
  - protein-leaning default metric labels:
    - TM-score delta / effect labels
  - protein-leaning default cohort order

### Expected direction

- generic pipeline logic should be metric-agnostic and domain-agnostic by default
- domain-specific figure ordering, labels, comparison vocabulary, and must-cover text should come from `domain_metadata.paper_adapter`
- temporary protein-domain compatibility fallback may remain, but it must be clearly isolated

## Current Main-Chain Gaps

### 1. Paper-facing figure success truth is too loose

Current issue:

- appendix-only approved figures can still make `plot_generation.success = true`
- appendix-only figure names can still populate `result["figure_names"]`

Expected:

- paper-facing success should be based on approved main-paper figures only
- appendix figures can remain exported, but they should not count as main-paper success

### 2. Evidence artifacts exist, but centrality is incomplete

Current issue:

- `research_packet.json`, `evidence_ledger.json`, `claim_graph.json`, `artifact_plan.json`, `figure_review.json`, `checklist_validation.json`, `consistency_report.json`, and `provenance_map.json` are all real files
- however, several downstream checks still reason primarily from summary-shaped context instead of claim/artifact/evidence bindings

Expected:

- claim / artifact / provenance structures should drive section inputs, checklist validation, consistency checks, and final writeup gating

### 3. Evidence provenance is too thin in some rows

Current issue:

- some evidence rows still miss robust:
  - `target_count`
  - `target_count_source`
  - `seed_scope_source`
  - `source_stage`
  - `source_artifact_key`
  - domain metadata

Expected:

- every evidence row should be a real paper-facing evidence object with stable provenance

### 4. Claim calibration is too weak

Current issue:

- claim graph currently has support links, limitations, confidence, and section suggestions
- it does not yet carry explicit claim strength and writeup disposition strong enough to gate abstract/conclusion wording

Expected:

- claims need explicit calibration such as:
  - `strong`
  - `moderate`
  - `weak`
  - `unsupported`
- unsupported or weak claims must not enter strong conclusion language

### 5. Checklist and consistency backlinks are not explicit enough

Current issue:

- current QC artifacts identify problems, but do not consistently emit structured backlinks to:
  - sections
  - claims
  - artifacts
  - evidence rows

Expected:

- `checklist_validation.json` and `consistency_report.json` should be able to point back into the claim-evidence-artifact graph directly

## Module Decisions

### Keep as mainline

- `core/multimodal_paper.py::prepare_multimodal_project(...)`
- `core/multimodal_paper.py::prepare_and_run_multimodal_pdf(...)`
- `core/multimodal_paper.py::run_multimodal_pdf_generation(...)`
- `core/scientific_plotting/*`
- `core/multimodal_writeup/perform_writeup.py`
- `writeup_inputs/`

### Refactor in place

- evidence row builders in `core/multimodal_paper.py`
- claim graph builder in `core/multimodal_paper.py`
- artifact plan builder in `core/multimodal_paper.py`
- section input / section brief shaping in `core/multimodal_paper.py`
- figure success truth in `prepare_multimodal_project(...)`
- checklist / consistency / provenance / review issue packet shaping in `perform_writeup.py`
- generic defaults in `core/scientific_plotting/planner.py`

### Keep but isolate as compatibility / diagnostic

- `DiscoveryWorkflow._run_legacy_paper_stage(...)`
- `PaperWriterAgent`
- `_legacy_perform_writeup(...)`
- legacy plot-source rendering bundle

### Mark as deprecated by behavior, not by deletion in this patch

- monolithic prompt mode behavior as a real alternate main chain
- any implicit “logs -> paper directly” interpretation
- any paper-facing success rule that treats appendix-only figure output as sufficient

## Refactor Goal For This Patch

This patch should not create a parallel paper manager.

It should instead tighten the existing real main chain into:

`experiment outputs`
-> `final_closure / experiment_materials_handoff`
-> `research_packet`
-> `evidence_ledger`
-> `claim_graph`
-> `artifact_plan`
-> `scientific_plotting / figure_review`
-> `checklist_validation / consistency_report / provenance_map`
-> `writeup_inputs`
-> `sectional evidence-controlled writeup`
-> `LaTeX / PDF`
