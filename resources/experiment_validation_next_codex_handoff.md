# Experiment Validation Handoff Compatibility Note

## Status

This file is retained as a frozen compatibility note because
`resources/paper_pipeline_multimodal_only_cutover_plan.md` lists it in
"Files To Read First".

Do not treat this file as the current experiment-validation design source.
Use these current documents instead:

- `docs/agent_scientist_overview.md`
- `docs/design/experiment_validation.md`
- `docs/design/paper_stage_boundary.md`
- `docs/docs_resources_inventory.md`

## Stable Boundary For Paper Consumers

Experiment validation remains host-controlled:

- the executor writes runnable code and stage-owned artifacts
- the host owns `implementation_review`
- the host owns deterministic artifact-validation truth
- the host owns `stage_transition`
- the host owns stage exit and paper-entry approval

The hard phase order remains:

1. `implementation_review`
2. `stage_transition`

`artifact_validation` is a host-owned transition-gate component, not a separate
hard phase.

## Paper Consumption Rule

Downstream paper packaging should consume experiment-validation output in this
order:

1. in-memory `experiment_results` or persisted `run_summary.json`
2. host-built final closure when schema-valid
3. canonical stage artifacts as fallback

Only a schema-valid paper-facing closure should be treated as closure truth.
If closure schema is missing or stale, paper code should fall back to canonical
artifact scraping without mutating host-owned stage truth.

Canonical experiment artifact keys remain:

- `metrics_json`
- `dataset_manifest_json`
- `run_manifest_json`
- `report_md`

These keys are distinct from filesystem names such as `metrics.json` and
`report.md`.

## Current Code Sources

- `agents/experiment_coordinator.py`
- `agents/codex_experiment_agent.py`
- `core/experiment_artifact_contracts.py`
- `core/experiment_writer_contracts.py`
- `core/experiment_state_machine.py`
- `core/experiment_state_summary.py`
- `core/stage_runtime_config.py`
- `workflows/discovery_loop.py`

## Current Test Sources

- `tests/test_codex_experiment_agent.py`
- `tests/test_experiment_stage_exit_gates.py`
- `tests/test_supervision_phase_sequence.py`
- `tests/test_artifact_validation_contract_sync.py`
- `tests/test_discovery_multimodal_only_paper_pipeline.py`
- `tests/test_multimodal_paper_adapter.py`

## Maintenance Rule

This file should stay small. Do not add run IDs, dated progress logs, one-off
debug notes, or active task lists here. Current design belongs in `docs/`, and
paper V2 implementation details belong in the existing paper-stage documents.
