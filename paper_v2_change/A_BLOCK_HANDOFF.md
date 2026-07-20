# A Block Redesign Handoff

## Current State

The A block redesign has landed in the runtime boundary. This document records the
current shared understanding so a fresh Codex session does not restart the migration or
invent open-ended follow-up work after the completion gate is satisfied.

## User Intent

The user wants the `paper_stage_v2` A block to remain AI4S-generic. It should support
different AI4S tasks, not only the current protein-structure validation task.

The A block should package experiment results into reliable paper-writing material. It
should not prematurely freeze fixed, task-specific PNG charts as final paper assets.

The user prefers:

- Chinese communication.
- Real-code-first analysis.
- A compact file-level modification plan before code edits.
- Narrow, targeted verification instead of broad timeout-prone test runs.
- Keeping the A block simple, with few external subflows and no unnecessary file explosion.
- Keeping the codebase simple: prefer in-place refactors; when creating replacement files,
  migrate callers and remove obsolete code instead of leaving parallel old/new paths.

## Confirmed Current Code Facts

Current pre-planner external business order in `core/paper_stage_v2/runner.py`:

```text
governance_freeze_input_contract_bootstrap
-> evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

`artifact_planning`, `artifact_plan_local_plotting`, `route_plot_hash_refresh`, and
`writeup_inputs_and_bundle_materialization` are compatibility mirror or helper names, not
canonical external A-block business subflows.

The important current modules are:

```text
core/paper_stage_v2/runner.py
core/paper_stage_v2/evidence_packaging.py
core/paper_stage_v2/artifact_planning.py
core/paper_stage_v2/plotting.py
core/paper_stage_v2/hash_refresh.py
core/paper_stage_v2/writeup_inputs.py
core/scientific_plotting/planner.py
core/scientific_plotting/renderer.py
core/scientific_plotting/package_entry.py
core/scientific_plotting/table_sidecars.py
```

`artifact_preparation` internally generates or validates:

```text
artifact_plan.json
paper_figure_data.json
figure_manifest.json
figure_review.json
artifact_visual_qa.json
figure_cards/manifest.json
artifact_preparation_bundle.json
codex_method_figure_status.json
figures/main_method_overview.png
optional figures/main_method_overview.svg
```

`writeup_input_materialization` generates:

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
freeze metadata embedded in writeup_inputs_manifest.json and writeup_inputs_bundle.json
```

## Compatibility Residuals

The following files/helpers remain only as temporary compatibility outputs or shims:

```text
paper_package_artifact_plan.json
paper_stage_v2/bundles/artifact_planning_bundle.json
paper_stage_v2/bundles/plot_bundle.json
paper_stage_v2/bundles/hash_refresh_bundle.json
run_artifact_plan_local_plotting
run_route_plot_hash_refresh
```

These residuals are not A-block completion blockers by themselves. They become removal
work only when a concrete downstream consumer audit proves that no caller still needs the
compatibility path.

The old `artifact_planning_bundle.json` and `plot_bundle.json` content validators have
been removed from the canonical path. `artifact_preparation_bundle.json` is the canonical
contract and records those legacy files only as compatibility audit sources with path,
status, and sha metadata.

## Agreed Redesign

Expose only three external A block subflows:

```text
evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

Do not expose the following as independent business subflows:

```text
artifact planning
rendering
review
retry
hash refresh
freeze anchor construction
```

These can remain internal steps.

## New Subflow Responsibilities

### evidence_packaging

Fixed pipeline. Collect real experiment outputs and produce traceable evidence material.

Keep canonical outputs:

```text
paper_package_manifest.json
paper_package_registry.json
paper_package_claim_graph.json
evidence_packaging_bundle.json
```

Add only lightweight embedded interpretation fields if needed:

```text
task_summary
claim_candidates
metric_semantics
known_gaps
artifact_inventory
fallback_sources
```

Do not create a separate `evidence_interpretation_packaging` subflow.

### artifact_preparation

New central subflow. Merge the external roles of current `artifact_planning` and
`artifact_plan_local_plotting`.

It should include:

```text
skill/LLM task-adaptive artifact planning
validated artifact_plan.json
renderer execution
LaTeX table and CSV sidecar output
PDF/SVG figure output
PNG preview output
artifact review
bounded retry/rerender loop
manifest/card/QA materialization
```

Skill/LLM should decide:

```text
which artifacts to generate
main vs appendix placement
figure vs table vs text-only
figure type
table columns
label compression
method overview prompt intent
revision actions after review
```

Fixed code must still own:

```text
schema validation
evidence_id validation
file writing
renderer execution
hashing
asset existence checks
fail-closed gates
```

### writeup_input_materialization

Rename and narrow current `writeup_inputs_and_bundle_materialization`.

It should absorb current `route_plot_hash_refresh` behavior. Freeze is not a separate
business subflow; it is the protective action before planner/writer inputs are built.

This subflow should:

```text
validate reviewed artifact_preparation outputs
compute freeze hashes and freeze anchor
materialize paper_context_compact, inventories, section packets, planner bundle, citation bundle
```

## Canonical Asset Rules

Tables:

```text
canonical_asset = .tex
data_asset = .csv
preview_asset = .png optional
```

Data figures:

```text
canonical_asset = .pdf
editable_sidecar = .svg optional
preview_asset = .png
data_asset = .csv or .json when applicable
render_spec = .json when applicable
```

Method overview:

```text
prefer structured SVG/PDF
use raster image only when generation backend cannot produce vector output
if raster is wrapped in PDF, mark it as raster-backed rather than true vector
```

## Existing Design Documents

Read these first:

```text
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\README.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\A_BLOCK_CONTRACT.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\A_BLOCK_MIGRATION_PLAN.md
```

This handoff supplements those files; it does not replace them.

## Conditional Continuation Rule

If the A-block completion gate is already satisfied, the correct current explicit next
step is:

```text
Current Explicit Next Step: none
```

Do not invent a generic follow-up optimization direction after `A_BLOCK_DONE`.
Continue only when there is a named failing gate, failed test, compatibility-removal
blocker, or explicit user request.

## Suggested Next Step When A_BLOCK_DONE Is Not Satisfied

Before editing code, produce a concise file-level modification plan. It should list:

```text
file path
planned change
reason
expected test/verification
compatibility risk
```

Then address only the named failing gate or compatibility-removal blocker. Do not remove
compatibility files such as `paper_package_artifact_plan.json` or
`hash_refresh_bundle.json` until downstream dependencies are checked.

## Suggested Verification

Use focused tests first. Broad `tests/test_paper_stage_v2_runner.py` runs may be slow or
timeout-prone in this repo.

Recommended focused checks:

```text
$env:PYTHONPATH='.'; pytest -q tests/test_paper_stage_v2_runner.py -k "artifact_preparation and bundle"
$env:PYTHONPATH='.'; pytest -q tests/test_paper_stage_v2_runner.py -k "artifact_preparation or writeup_input_materialization"
$env:PYTHONPATH='.'; pytest -q tests/test_paper_stage_v2_runner.py -k "a_block_done or terminal_report"
```

Adjust based on actual test names after inspecting the test suite.
