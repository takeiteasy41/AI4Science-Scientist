# Stage Goal

Produce the smallest credible runnable validation slice for the current hypothesis.

## When This Stage Is Active

- The host asks for `stage1_basic_validation`.
- The run still needs a minimal executable signal on a small real-data slice before broader expansion.

## Allowed Execution Pattern

- Build the lightest runnable path that still uses real, traceable data.
- Treat the host-provided Stage 1 dataset slice plan as binding when it specifies an exact file list or exact sample slice.
- Prefer the minimum code and artifact surface needed to demonstrate a real executable path.
- Keep Stage 1 to at most one runnable script and one lightweight comparison path.

## Required Evidence

- A runnable entrypoint under the stage-owned generated directory
- Canonical artifacts for the stage
- Honest real-data provenance
- Enough machine-readable evidence to show what was executed

## Forbidden Shortcuts

- Do not treat artifact-only output as a runnable validation path.
- Do not use proxy-only or synthetic evidence as Stage 1 completion support.
- Do not silently present synthetic results as real-data validation.
- Do not turn Stage 1 into an open-ended dataset discovery exercise when the host already provided a small real-data slice plan.
- Do not widen the host-provided Stage 1 exact file list or sample slice.
- Do not use cross-validation, broad sweeps, or more than two model variants in Stage 1.
- Do not let Stage 1 become a long training job when a minimal runnable slice is sufficient.

## Repair Priorities

1. Restore a real runnable path.
2. Repair manifest and provenance fields.
3. Repair validator capture and root mirroring.

## Host-Owned Boundaries

- The host decides whether Stage 1 is sufficient.
- The host decides when to transition into Stage 2.

## Read Together

- `references/common/artifact_layout.rules.md`
- `references/common/validator_capture.rules.md`
- `references/common/dataset_policy.rules.md`
