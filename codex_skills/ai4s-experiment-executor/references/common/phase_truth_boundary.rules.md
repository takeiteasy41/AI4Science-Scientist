# Purpose

Preserve host ownership of phase truth, artifact-validation truth, and stage-transition truth.

## Host-Owned Truth

- `implementation_review`
- `artifact_validation`
- `stage_transition`
- phase FSM sequence
- stage exit approval
- next-stage approval

## Executor Must Not Do

- Do not record hard-phase completion.
- Do not approve stage exit.
- Do not advance to the next stage on your own.
- Do not rewrite host phase-truth files to force progress.

## Allowed Executor Outputs

- Runnable code and repair code under the allowed write boundary
- Canonical artifacts for the current stage
- Structured execution summary
- Honest limitations and repair needs
