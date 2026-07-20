# Paper Stage V2 Governance Policy

This document defines the current config surface for `paper.stage_v2_governance_policy`.

It is intentionally narrow. The goal is to stabilize the Subflow 0 governance input surface before broader paper-stage semantics are refactored.

## Current Freeze-Lineage Contract

The config surface in this document is not the downstream runtime interface by itself.

At runtime, the paper stage freezes governance into:

- `paper_stage_v2/inputs/submission_readiness_contract.json`
- `paper_stage_v2/inputs/reference_exemplar_profile.json`
- `paper_stage_v2/inputs/paper_stage_policy.json`
- `paper_stage_v2/inputs/venue_profile.json`

The runtime also materializes `paper_stage_v2/bundles/governance_bundle.json`, which records
the frozen governance output hashes for those four canonical payloads.

Downstream subflows should treat the stable governance contract as:

- the canonical frozen governance JSON payloads for semantic content
- the governance bundle for lineage validation

They should not introduce alternate mutable governance source surfaces after the freeze step.

## Current Required Config Fields

The current required config surface is:

- `round_budgets`
- `waive_policy.allowed_rule_ids`
- `core_artifact_labels`

These fields are required because Subflow 0 now fail-closes when the governance freeze step cannot resolve them from an explicit source.

## Current Runtime-Owned Fields

These governance-adjacent fields are still runtime-owned and should not be configured here:

- `final_objective_status`
- `recommended_next_action`

They come from the active paper-stage request and final-objective summary at runtime.

## Minimal Example

```yaml
paper:
  stage_v2_governance_policy:
    round_budgets:
      content_review_patch_loop_max_rounds: 2
      page_budget_adjustment_loop_max_rounds: 2
      light_content_review_after_page_budget_max_rounds: 1
      review_blocked_patch_loop_max_rounds: 2
    waive_policy:
      allowed_rule_ids:
        - methodology_figure_required
        - appendix_artifact_required
        - body_distinct_citation_count_minimum
    core_artifact_labels:
      required_main_text_artifact_classes:
        - core_result_figure_or_table
      preferred_main_text_artifact_classes:
        - methodology_figure
      preferred_appendix_artifact_classes:
        - appendix_figure_or_table
```

## Field Notes

### `round_budgets`

All values must be integers greater than or equal to zero.

Current required keys:

- `content_review_patch_loop_max_rounds`
- `page_budget_adjustment_loop_max_rounds`
- `light_content_review_after_page_budget_max_rounds`
- `review_blocked_patch_loop_max_rounds`

### `waive_policy.allowed_rule_ids`

This is the explicit allow-list for currently waivable readiness rules.

It must be a non-empty list of strings.

### `core_artifact_labels`

This declares the current host-side artifact class expectations.

Current required keys:

- `required_main_text_artifact_classes`
- `preferred_main_text_artifact_classes`
- `preferred_appendix_artifact_classes`

Each value must be a non-empty list of strings.

## Scope Boundary

This config does not yet define the full paper-stage governance model.

In particular, it does not yet replace:

- venue selection
- submission readiness contract structure
- reference exemplar freeze payloads
- later-stage planner, writer, compile, or publish semantics

Those are still materialized by the paper-stage runtime and frozen into canonical stage inputs during execution.

In particular, `reference_exemplar_profile.selected_exemplars` is a frozen style-exemplar
metadata list. Downstream writeup-input materialization should treat it as metadata-only
rather than as a trigger for local PDF-content extraction or mutable filesystem-dependent
layout inference.
