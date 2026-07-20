# Purpose

Keep validator-backed evidence ordered, fresh, and traceable.

## Write Order

1. Write generated scripts and helpers.
2. Write stage-local artifacts.
3. Mirror canonical-root artifacts.
4. Run the validator.
5. Persist the validation report.
6. If validator-facing artifacts change again, rerun the validator.

## Validator Execution Rule

- Treat validator output as downstream of final artifact writes.
- Do not infer validator success from intent, narrative text, or partial edits.

## Validation Capture Fields

- `validator_script`
- `validation_report_path`
- `validator_status`
- `validator_exit_code`

These must reflect a real validator run when the host expects validation capture.
