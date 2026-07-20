# Purpose

Keep reviewer outputs aligned with host-owned gate semantics.

## Reviewer Output

- `verdict` must be `pass` or `revise`.
- Report `blocking_issues`, `required_changes`, and `evidence_paths`.

## Host Interpretation

- The host converts reviewer output into gate status.
- The reviewer does not decide `passed`, `blocked`, or `exhausted` as final project truth.

## Round-Limit Semantics

- When the host budget is exhausted, reviewer findings may remain real even though the workflow proceeds.
- Do not reinterpret exhausted review budget as scientific success.
