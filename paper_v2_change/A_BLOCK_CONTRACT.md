# A Block Short Contract

## Purpose

The redesigned A block packages real experiment results into a generic, traceable, and
paper-ready material bundle for downstream planning and writing.

It must provide enough grounded material for the paper stage to write from evidence, but
must avoid prematurely locking the paper into fixed, task-specific plots.

## External Subflows

The A block exposes three external business subflows:

```text
evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

The following are implementation details, not separate external business subflows:

```text
artifact planning
rendering
review
retry
hash refresh
freeze anchor construction
```

## Final Landing State

The A block is done only when the external business flow is:

```text
evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

The terminal A-block state is `A_BLOCK_DONE`. It is a stop condition, not a prompt to
invent further improvements.

When the `A_BLOCK_DONE` completion gate is satisfied, the current explicit next step is
`none`. Follow-up work is required only for a named failing gate, failed test,
compatibility-removal blocker, or explicit user request.

`A_BLOCK_DONE` requires:

- the external ledger exposes `evidence_packaging`, `artifact_preparation`, and
  `writeup_input_materialization` as the only A-block business subflows before
  `codex_planner`;
- internal planning, rendering, review, retry, hash refresh, and freeze construction are
  represented inside those three subflows rather than as extra external business
  subflows;
- `artifact_preparation_bundle.json` is the canonical artifact-preparation contract;
- writeup input materialization owns freeze metadata in `writeup_inputs_bundle.json`
  and/or `writeup_inputs_manifest.json`;
- deterministic QA, asset checks, hash/freeze checks, and fail-closed gates have passed;
- compatibility outputs are either absent or explicitly marked as temporary shims with
  canonical owners and removal conditions.

Allowed temporary residuals:

```text
paper_package_artifact_plan.json
paper_stage_v2/bundles/artifact_planning_bundle.json
paper_stage_v2/bundles/plot_bundle.json
paper_stage_v2/bundles/hash_refresh_bundle.json
run_route_plot_hash_refresh compatibility shim
```

These residuals are allowed only while downstream callers or compatibility tests still
read them. They must point back to `artifact_preparation` or
`writeup_input_materialization` as canonical owners.

Forbidden residuals:

```text
external artifact_planning business subflow
external artifact_plan_local_plotting business subflow
external route_plot_hash_refresh business subflow
LLM-authored experimental results
LLM-authored evidence_id values
LLM-authored deterministic QA pass
LLM-written canonical asset files
generic next-step optimization advice without a failing gate
generic future optimization advice after A_BLOCK_DONE
```

When `A_BLOCK_DONE` is satisfied, the correct response is to report completion, concrete
compatibility blockers if any remain, and verification evidence. Do not append open-ended
"future optimization directions" unless a named gate, test, compatibility blocker, or
user request requires it.

For status, handoff, and terminal reporting, record:

```text
Current Explicit Next Step: none
```

unless there is a concrete named blocker.

## Implementation Simplicity Rule

The redesign must keep the project and codebase simpler, not larger and more tangled.

Preferred implementation order:

1. Refactor existing code in place when the current module is still the right owner.
2. Create a new module only when it creates a clearer seam or replaces a shallow/tangled
   module.
3. When a new module replaces an old path, migrate callers and remove the obsolete code
   instead of keeping both implementations indefinitely.
4. Compatibility aliases and mirror outputs are allowed only as short transition aids.
   They must be documented with a removal target and should not become permanent middle
   states.

Do not leave parallel `artifact_planning` and `artifact_preparation` implementations that
both own the same decisions. Do not leave both `route_plot_hash_refresh` and embedded
writeup freeze logic as independent long-term paths.

## Subflow 1: evidence_packaging

### Responsibility

Fixed pipeline. Collect and normalize true experiment outputs into a package of claims,
evidence, artifacts, gaps, and source lineage.

### Inputs

- `stage_request.json`
- `input_snapshot.json`
- `input_summary.json`
- `final_closure.json` when available
- `experiment_materials_handoff.json` when available
- experiment `metrics_json`
- experiment `dataset_manifest_json`
- experiment `run_manifest_json`
- governance inputs and `governance_bundle.json`

### Canonical Outputs

```text
paper_package_manifest.json
paper_package_registry.json
paper_package_claim_graph.json
evidence_packaging_bundle.json
```

### Optional Embedded Fields

These should be fields inside the canonical outputs, not a new external subflow:

```text
task_summary
claim_candidates
metric_semantics
known_gaps
artifact_inventory
fallback_sources
```

### Non-Goals

- Do not choose final figure layouts.
- Do not generate final paper figures.
- Do not hard-code domain assumptions.
- Do not invent metrics, claims, citations, or experiment results.

## Subflow 2: artifact_preparation

### Responsibility

Mixed fixed pipeline and skill-assisted planning. Prepare the visual and tabular artifacts
that later planner/writer stages can use.

This subflow replaces the external responsibilities currently split across
`artifact_planning` and `artifact_plan_local_plotting`.

### Inputs

```text
paper_package_manifest.json
paper_package_registry.json
paper_package_claim_graph.json
evidence_packaging_bundle.json
governance_bundle.json
submission_readiness_contract.json
reference_exemplar_profile.json
paper_stage_policy.json
venue_profile.json
```

### Planning Interface

The task-adaptive artifact planner may be implemented through Codex/LLM/skills, but its
output must be machine-validated before rendering.

The planner decides:

- which artifacts should exist
- main-text vs appendix placement
- figure vs table vs text-only treatment
- figure type or table form
- table columns
- canonical asset format
- method overview prompt intent
- known layout risks and revision hints

The planner must not:

- invent source evidence
- invent metrics
- bypass evidence IDs
- mark review as passed
- bypass renderer or QA gates

### Canonical Outputs

```text
artifact_plan.json
paper_figure_data.json
figure_manifest.json
figure_review.json
artifact_visual_qa.json
figure_cards/manifest.json
artifact_preparation_bundle.json
```

### Asset Outputs

Table assets:

```text
tables/*.tex    canonical paper asset
tables/*.csv    data asset
previews/*.png  optional preview only
```

Figure assets:

```text
figures/*.pdf   canonical paper asset for data figures
figures/*.svg   optional editable/vector sidecar
previews/*.png  preview and visual QA asset
```

Method overview assets:

```text
figures/main_method_overview.pdf  preferred canonical asset when vector or high-quality conversion is available
figures/main_method_overview.svg  preferred editable/vector source when generated structurally
previews/main_method_overview.png review/preview asset
```

If an image API can only produce raster output, the raster image may be retained, but the
inventory must mark it as raster and not pretend that wrapping it in PDF makes it vector.

### Review Requirements

Before completion, artifacts must pass review and QA:

- source evidence IDs resolve
- asset files exist
- canonical assets are LaTeX-insertable
- tables have `.tex` and `.csv`
- table PNGs are not canonical assets
- data figures have `.pdf` unless a justified fallback is recorded
- PNGs are previews unless explicitly justified
- text overlap, excessive density, tiny labels, and unreadable axes are blocking issues
- method overview has review history and retry metadata

### Retry Rule

If review identifies a fixable issue, the subflow should update the artifact spec and
rerender within a bounded retry loop. It should not pass by only recording the problem.

## Subflow 3: writeup_input_materialization

### Responsibility

Fixed pipeline. Freeze reviewed artifact outputs and materialize compact planner/writer
inputs.

This subflow keeps the role of current `writeup_inputs_and_bundle_materialization` and
absorbs the current `route_plot_hash_refresh` freeze behavior.

### Inputs

```text
paper_package_manifest.json
paper_package_registry.json
paper_package_claim_graph.json
artifact_plan.json
paper_figure_data.json
figure_manifest.json
figure_review.json
artifact_visual_qa.json
figure_cards/manifest.json
artifact_preparation_bundle.json
governance_bundle.json
```

### Canonical Outputs

```text
paper_context_compact.json
claim_index.json
evidence_index.json
figure_inventory.json
table_inventory.json
reference_layout_profile.json
section_packets/*.json
planner_input_bundle.json
citation_planning_bundle.json
writeup_inputs_manifest.json
writeup_inputs_bundle.json
```

### Freeze Outputs

Freeze metadata should be embedded in `writeup_inputs_bundle.json` and/or
`writeup_inputs_manifest.json` rather than exposed as a separate business subflow.

Required freeze fields:

```text
frozen_source_canonical_paths
frozen_source_sha256
approved_artifact_count
approved_artifacts
asset_hashes
freeze_sha256
```

## Canonical Asset Rules

### Tables

```text
canonical_asset = .tex
data_asset = .csv
preview_asset = .png optional
```

Tables must not use PNG as the canonical paper asset.

### Data Figures

```text
canonical_asset = .pdf
editable_sidecar = .svg optional
preview_asset = .png
data_asset = .csv or .json when applicable
render_spec = .json when applicable
```

### Method Figures

Prefer structured SVG/PDF for method overview diagrams. Use raster output only when the
generation backend cannot produce a vector representation, and mark it explicitly.

## Fail-Closed Conditions

The A block must fail closed when:

- required evidence inputs are missing and no explicit fallback is recorded
- artifact plan references unknown evidence IDs
- canonical assets are missing
- table canonical `.tex` is missing
- figure canonical `.pdf` is missing without a recorded fallback
- visual QA reports blocking layout/readability issues
- method overview reviewer blocks and retry budget is exhausted
- freeze hashes do not match current source files
