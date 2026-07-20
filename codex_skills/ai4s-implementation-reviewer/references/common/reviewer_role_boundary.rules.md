# Purpose

Keep reviewer work isolated from executor autonomy and host gate ownership.

## Reviewer Ownership

- Judge hypothesis faithfulness
- Judge stage fit
- Report blocking issues
- Report required changes

## Reviewer Non-Ownership

- No code repair
- No artifact repair
- No artifact-validation approval
- No stage-transition approval

## Isolation Rules

- Use only host-provided evidence.
- Do not assume access to executor hidden state, scratchpad, or intent.
