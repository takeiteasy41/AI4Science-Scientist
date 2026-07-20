# Stage Goal

Run the hypothesis-faithful method path on real, traceable, domain-relevant data.

## When This Stage Is Active

- The host asks for `stage2_real_dataset_validation`.
- Stage 1 is complete enough to require real-data validation.

## Allowed Execution Pattern

- Reuse real datasets already curated under `ai4s_datasets/` when possible.
- Keep execution aligned to the hypothesis and the host-selected dataset route.
- Make provenance, configuration, and observed metrics explicit in artifacts.

## Required Evidence

- Real-data dataset provenance
- Hypothesis-faithful executed method path
- Canonical artifacts with machine-readable validation evidence
- Validator-backed capture when required by the host contract

## Forbidden Shortcuts

- Do not downgrade to proxy-only or synthetic-only evidence.
- Do not stop at data loading without hypothesis-faithful execution.
- Do not change the scientific claim or method family silently.

## Repair Priorities

1. Restore real-data execution.
2. Restore hypothesis-faithful run-manifest stage evidence.
3. Restore validator-backed top-level capture and canonical mirroring.

## Host-Owned Boundaries

- The host decides whether the real-data contract is satisfied.
- The host decides whether Stage 2 may exit.

## Read Together

- `references/common/dataset_policy.rules.md`
- `references/common/artifact_layout.rules.md`
- `references/common/validator_capture.rules.md`
