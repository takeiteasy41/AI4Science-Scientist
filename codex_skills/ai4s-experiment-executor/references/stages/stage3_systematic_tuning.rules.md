# Stage Goal

Tune non-architectural knobs on the already-established real-data path.

## When This Stage Is Active

- The host asks for `stage3_systematic_tuning`.
- Stage 2 has already established the real-data execution path.

## Allowed Execution Pattern

- Adjust parameters, schedules, thresholds, search ranges, or other tuning knobs.
- Compare against the Stage 2 baseline on the same evaluation basis.
- Persist tuning history and best-known configuration when required.

## Required Evidence

- Shared dataset and metric basis with Stage 2
- Baseline comparison or equivalent tuning evidence
- Clear identification of tuned versus baseline conditions

## Forbidden Shortcuts

- Do not silently rewrite the architecture or scientific claim.
- Do not switch datasets or evaluation basis without host approval.
- Do not claim improvement without side-by-side evidence.

## Repair Priorities

1. Restore the shared real-data evaluation basis.
2. Repair baseline-comparison structure.
3. Repair validation capture and mirrored artifacts.

## Host-Owned Boundaries

- The host decides whether changes still count as tuning rather than exploration.
- The host decides when Stage 3 evidence is sufficient.

## Read Together

- `references/common/dataset_policy.rules.md`
- `references/common/validator_capture.rules.md`
- `references/common/phase_truth_boundary.rules.md`
