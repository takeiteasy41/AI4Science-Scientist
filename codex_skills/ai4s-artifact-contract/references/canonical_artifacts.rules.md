# Purpose

Define the canonical artifact keys and how they map to validator-facing outputs.

## Canonical Keys

- `metrics_json`
- `dataset_manifest_json`
- `run_manifest_json`
- `report_md`

## Key-to-Path Semantics

- Treat canonical keys as validator-facing identities.
- Keep stage-local files and canonical-root mirrors distinct.
- Do not replace canonical semantics with ad hoc filenames in logic.

## Mirror Rules

- Mirror only after stage-local writes are complete.
- Keep mirrored files aligned to the active stage contract.
