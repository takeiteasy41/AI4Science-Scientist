# Purpose

Keep host-persistent writes inside the allowed experiment-validation boundary.

## Allowed Host-Persistent Writes

- `results/<artifact_scope_id>/...`
- `experiment_results/codex_runs/<run_id>/...`
- `ai4s_datasets/...`

## Disallowed Writes

- Real repository implementation files under business source directories
- Host phase-truth files
- Checkpoint truth files
- Any other host-persistent path outside the three allowed roots

## Runtime Expectations

- Treat the workspace copy as disposable.
- Keep generated code under the active stage-owned generated directory.
- If a needed fix appears to require modifying repository source code, stop treating it as ordinary stage execution and surface it as a separate host decision.
