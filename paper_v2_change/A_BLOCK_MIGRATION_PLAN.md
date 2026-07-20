# A Block Migration Plan

## Current External Flow

Current external business order before `codex_planner`:

```text
governance_freeze_input_contract_bootstrap
-> evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

Governance bootstrap remains outside the A block discussion. The A block after governance
is:

```text
evidence_packaging
-> artifact_preparation
-> writeup_input_materialization
-> codex_planner
```

## Old-to-New Subflow Mapping

| Current subflow | New location | Decision |
| --- | --- | --- |
| `evidence_packaging` | `evidence_packaging` | Keep. Add lightweight interpretation fields inside existing outputs. |
| `artifact_planning` | `artifact_preparation` | Merge. It becomes the validated artifact-planning step inside the new subflow. |
| `artifact_plan_local_plotting` | `artifact_preparation` | Rename and expand. It becomes planning + rendering + review + retry. |
| `route_plot_hash_refresh` | `writeup_input_materialization` | Merge. Freeze is a protection action before writer/planner inputs, not a separate business subflow. |
| `writeup_inputs_and_bundle_materialization` | `writeup_input_materialization` | Rename and keep. It consumes only reviewed/frozen canonical assets. |

The legacy names above may still appear as compatibility mirror rows, compatibility
bundle filenames, or helper entrypoints. They are not canonical external A-block business
subflows.

## Old-to-New Output Mapping

### evidence_packaging

| Current output | New output | Decision |
| --- | --- | --- |
| `paper_package_manifest.json` | `paper_package_manifest.json` | Keep. |
| `paper_package_registry.json` | `paper_package_registry.json` | Keep. Add metric/task interpretation fields only if schema supports it. |
| `paper_package_claim_graph.json` | `paper_package_claim_graph.json` | Keep. |
| `claim_graph.json` mirror | To decide | Prefer avoiding duplicate mirrors unless downstream still requires them. |
| `evidence_packaging_bundle.json` | `evidence_packaging_bundle.json` | Keep. |

### artifact_planning

| Current output | New output | Decision |
| --- | --- | --- |
| `paper_package_artifact_plan.json` | `artifact_plan.json` | Prefer one canonical artifact plan. Keep compatibility mirror only during transition. |
| `artifact_plan.json` | `artifact_plan.json` | Keep as canonical. |
| `artifact_planning_bundle.json` | `artifact_preparation_bundle.json` | Merge into new bundle. |

### artifact_plan_local_plotting

| Current output | New output | Decision |
| --- | --- | --- |
| `paper_figure_data.json` | `paper_figure_data.json` | Keep. Its content should come from task-adaptive `artifact_plan.json`. |
| `figure_manifest.json` | `figure_manifest.json` | Keep. Must record canonical, preview, and sidecar assets separately. |
| `figure_review.json` | `figure_review.json` | Keep. Strengthen review semantics for layout/readability. |
| `artifact_visual_qa.json` | `artifact_visual_qa.json` | Keep. Add canonical asset checks and layout/readability blocking checks. |
| `figure_cards/manifest.json` | `figure_cards/manifest.json` | Keep if downstream planner/writer uses it. |
| `codex_method_figure_status.json` | `codex_method_figure_status.json` or bundle field | Keep for traceability; can remain a separate status file if already consumed. |
| `figures/*.png` | `previews/*.png` | Reclassify most PNGs as previews. |
| table `.csv` sidecars | `tables/*.csv` | Keep as data assets. |
| table `.tex` sidecars | `tables/*.tex` | Promote as table canonical assets. |
| data figure PNG only | `figures/*.pdf` + `previews/*.png` | Add PDF canonical output. |
| SVG method figure | `figures/*.svg` + `figures/*.pdf` | Prefer vector source and PDF insertion format. |

### route_plot_hash_refresh

| Current output | New output | Decision |
| --- | --- | --- |
| `paper_stage_v2/bundles/hash_refresh_bundle.json` | embedded freeze metadata or compatibility bundle | Merge into `writeup_input_materialization`; keep compatibility file only during transition. |
| `paper_stage_v2_manifest.json` hash refresh fields | `writeup_inputs_manifest.json` and/or stage manifest fields | Keep freeze anchor, but not as a separate business subflow. |

### writeup_inputs_and_bundle_materialization

| Current output | New output | Decision |
| --- | --- | --- |
| `paper_context_compact.json` | `paper_context_compact.json` | Keep. |
| `claim_index.json` | `claim_index.json` | Keep. |
| `evidence_index.json` | `evidence_index.json` | Keep. |
| `figure_inventory.json` | `figure_inventory.json` | Keep. Must prefer canonical PDF/SVG assets over PNG previews. |
| `table_inventory.json` | `table_inventory.json` | Keep. Must prefer `.tex` tables and include `.csv` data assets. |
| `reference_layout_profile.json` | `reference_layout_profile.json` | Keep. |
| section packets | section packets | Keep for now. Do not optimize until planner/writer seams are reviewed. |
| `planner_input_bundle.json` | `planner_input_bundle.json` | Keep. |
| `citation_planning_bundle.json` | `citation_planning_bundle.json` | Keep. |
| `writeup_inputs_manifest.json` | `writeup_inputs_manifest.json` | Keep. Add freeze summary. |
| `writeup_inputs_bundle.json` | `writeup_inputs_bundle.json` | Keep. Add freeze metadata. |

## File-Level Implementation Plan

## Code Simplicity Constraint

This migration should reduce complexity rather than add a parallel framework.

Rules:

- Prefer modifying existing files in place when ownership stays the same.
- Create a new file only if it becomes the new clear owner of a responsibility.
- If a new file replaces old logic, migrate callers and delete or shrink the old code in
  the same implementation phase where practical.
- Temporary compatibility aliases and mirror files are allowed, but each must have a clear
  removal condition.
- Avoid long-lived "middle state" code where old and new paths both generate artifacts,
  both validate contracts, or both decide visual planning.

When proposing a file-level modification plan, include whether each touched file is:

```text
modify in place
new replacement file
temporary compatibility shim
delete after migration
```

### Phase 1: Contract and Compatibility First

Goal: introduce new names and canonical asset semantics without breaking downstream code.

Likely files:

```text
core/paper_stage_v2/contracts.py
core/paper_stage_v2/status.py
core/paper_stage_v2/runner.py
core/paper_stage_v2/artifact_planning.py
core/paper_stage_v2/plotting.py
core/paper_stage_v2/hash_refresh.py
core/paper_stage_v2/writeup_inputs.py
tests/test_paper_stage_v2_runner.py or focused adjacent tests
```

Work:

- Add new subflow names behind compatibility aliases if needed.
- Keep old output paths where downstream code still expects them.
- Record compatibility aliases as temporary, with the intended removal condition.
- Add contract fields for canonical vs preview assets.
- Add tests that the A block exposes three main business subflows in the intended order.

### Phase 2: Artifact Preparation Refactor

Goal: merge current `artifact_planning` and `artifact_plan_local_plotting` responsibilities
into a deeper `artifact_preparation` module seam.

Likely files:

```text
core/paper_stage_v2/artifact_planning.py
core/paper_stage_v2/plotting.py
core/scientific_plotting/planner.py
core/scientific_plotting/renderer.py
core/scientific_plotting/package_entry.py
core/scientific_plotting/table_sidecars.py
```

Work:

- Make `artifact_plan.json` the canonical plan.
- Move task-specific decisions out of fixed Python defaults and into a skill/LLM planning adapter.
- Keep deterministic fallback planning only as a guarded compatibility path.
- Do not keep an old deterministic planner and a new skill planner as equal long-term
  owners. One path must be canonical.
- Generate table `.tex` and `.csv` as canonical/data assets.
- Generate data figure `.pdf` as canonical asset and PNG as preview.
- Update manifest/review/card payloads to distinguish canonical, sidecar, and preview assets.

### Phase 3: Review and Retry Hardening

Goal: prevent bad assets such as overlapping table PNG previews or dense labels from being
accepted as paper-ready.

Likely files:

```text
core/paper_stage_v2/plotting.py
core/scientific_plotting/package_entry.py
core/scientific_plotting/renderer.py
core/scientific_plotting/table_sidecars.py
```

Work:

- Add blocking QA checks for table density, missing `.tex`, missing `.csv`, missing figure `.pdf`, and preview-only PNGs.
- For fixable layout issues, update the artifact spec and rerender within a bounded retry loop.
- Keep method overview VLM review and retry history.
- Consider VLM review only for high-impact assets; do not require VLM for every artifact if it slows the pipeline.

### Phase 4: Freeze and Writeup Input Merge

Goal: absorb `route_plot_hash_refresh` into `writeup_input_materialization`.

Likely files:

```text
core/paper_stage_v2/hash_refresh.py
core/paper_stage_v2/writeup_inputs.py
core/paper_stage_v2/runner.py
```

Work:

- Validate `artifact_preparation` outputs before writeup input materialization.
- Build freeze hashes and freeze anchor inside writeup input materialization.
- Embed freeze metadata in `writeup_inputs_bundle.json` and/or `writeup_inputs_manifest.json`.
- Keep `hash_refresh_bundle.json` temporarily only if downstream tests or tooling still require it.
- Once downstream dependencies are migrated, remove the independent `route_plot_hash_refresh`
  execution path instead of leaving a duplicate freeze path.

## Testing Strategy

Use focused tests first.

Recommended coverage:

- A block subflow order and compatibility aliases.
- `artifact_plan.json` schema and evidence ID validation.
- table canonical asset selection: `.tex` required, `.csv` required, PNG preview not canonical.
- figure canonical asset selection: `.pdf` preferred, PNG preview not canonical.
- writeup inventories prefer canonical assets.
- freeze metadata detects source drift.
- protein-specific terms do not appear unless present in task evidence.

Avoid broad full-file test runs as first proof if they are timeout-prone.

## Resolved Compatibility Residuals

These items are no longer open design questions:

- `paper_package_artifact_plan.json` remains a temporary compatibility mirror until
  downstream callers consume `artifact_plan.json` and `artifact_preparation_bundle.json`
  directly.
- `paper_stage_v2/bundles/hash_refresh_bundle.json` remains a temporary compatibility
  output until downstream callers consume writeup input materialization freeze metadata
  directly.
- `paper_stage_v2/bundles/artifact_planning_bundle.json` and
  `paper_stage_v2/bundles/plot_bundle.json` remain temporary compatibility outputs. Their
  old content validators have been removed from the canonical path; the canonical
  `artifact_preparation_bundle.json` records them only as compatibility audit sources with
  path, status, and sha metadata.

When the A-block completion gate is satisfied, these residual files are compatibility
blockers only if a concrete downstream consumer still requires them. They are not a
reason to invent generic future optimization work.

## A_BLOCK_DONE Stop Rule

When `A_BLOCK_DONE` is satisfied:

```text
Current Explicit Next Step: none
```

Do not list open-ended optimization directions. Further work requires a named failing
gate, failed test, compatibility-removal blocker, or explicit user request.

## Remaining Named Compatibility Removal Conditions

- Remove `paper_package_artifact_plan.json` only after no downstream caller reads it
  instead of `artifact_plan.json` / `artifact_preparation_bundle.json`.
- Remove `artifact_planning_bundle.json` only after no downstream caller reads it instead
  of `artifact_preparation_bundle.json`.
- Remove `plot_bundle.json` only after no downstream caller reads it instead of
  `artifact_preparation_bundle.json` and canonical visual artifacts.
- Remove `hash_refresh_bundle.json` and `run_route_plot_hash_refresh` only after no
  downstream caller reads them instead of `writeup_input_materialization` freeze metadata.
