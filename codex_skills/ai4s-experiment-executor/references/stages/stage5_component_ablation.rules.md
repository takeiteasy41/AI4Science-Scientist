# Stage Goal

Quantify component contributions under controlled conditions.

## When This Stage Is Active

- The host asks for `stage5_component_ablation`.
- The run already has an established dataset and evaluation basis.

## Allowed Execution Pattern

- Remove, freeze, swap, or isolate one component at a time under controlled conditions.
- Keep the compared conditions explicit and reproducible.
- Record ablation tables, component comparisons, and controlled fairness checks when required.

## Required Evidence

- Shared dataset and metric basis across compared conditions
- Structured component comparison evidence
- Validator-backed final capture when required

## Forbidden Shortcuts

- Do not switch datasets silently.
- Do not compare multiple uncontrolled changes in one claim.
- Do not claim contribution or fairness without a controlled comparison.

## Repair Priorities

1. Restore controlled comparison structure.
2. Repair ablation-table and fairness evidence fields.
3. Repair validator capture and canonical mirroring.

## Host-Owned Boundaries

- The host decides whether the comparison is controlled enough to count as ablation.
- The host decides when Stage 5 can exit or become paper-entry eligible.

## Read Together

- `references/common/dataset_policy.rules.md`
- `references/common/validator_capture.rules.md`
- `references/common/phase_truth_boundary.rules.md`
