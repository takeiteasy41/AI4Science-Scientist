# Purpose

Keep validator execution, report freshness, and validation capture consistent.

## Validator Ordering

- Run validators only after final artifact writes for the current pass.
- If validator-facing artifacts change, rerun the validator.

## Validation Capture

- Persist the validator script path when required.
- Persist the validation report path when required.
- Persist validator status and exit code only from real validator output.

## Staleness Prevention

- Do not keep stale validation reports after artifact changes.
- Do not backfill a passing validator status from narrative intent.
