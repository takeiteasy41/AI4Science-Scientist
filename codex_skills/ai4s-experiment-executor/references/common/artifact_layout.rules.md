# Purpose

Keep stage-local outputs and canonical-root artifacts aligned to the host contract.

## Canonical Artifact Keys

- `metrics_json`
- `dataset_manifest_json`
- `run_manifest_json`
- `report_md`

## Stage-Local Layout

- Keep generated scripts under the active stage's `generated/` directory.
- Write stage-local `metrics.json`, `dataset_manifest.json`, `run_manifest.json`, and `report.md` inside the active stage artifact directory first.

## Canonical Root Mirror

- Mirror the active stage artifacts to the experiment-scoped canonical root only after the stage-local files are fully written.
- Keep canonical root paths aligned to host-provided runtime config.
- Do not let executor-reported convenience paths replace host-owned canonical paths.

## Validator Neighbors

- Keep the validator script and validation report beside the active stage artifacts exactly where the host runtime config expects them.
