# Experiment Validation Design

## Module Goal

Experiment validation tests a selected hypothesis through staged, host-governed
scientific execution. The executor performs planning, coding, dependency work,
execution, debugging, and artifact writing, but the host owns implementation
review, deterministic artifact validation, phase sequence truth, stage exit,
stage transition, and paper entry.

## Entry And Call Chain

Primary call chain:

1. `DiscoveryWorkflow.run()` selects a final hypothesis and calls
   `ExperimentCoordinator.run_discovery_experiment()`.
2. `ExperimentCoordinator` resolves the active backend through
   `ExperimentBackendFactory`.
3. The active path uses `CodexExperimentAgent`.
4. `ExperimentCoordinator.run_full_pipeline()` prefers backend
   `run_stage_loop()` when available.
5. `CodexExperimentAgent.run_stage_loop()` manages host-auto-transition,
   same-stage repair, terminal completed packaging, and persisted host truth.
6. `CodexExperimentAgent.run_full_pipeline()` builds the objective, execution
   package, stage runtime config, writer contract, reviewer package, prompts,
   run layout, artifact validation, implementation review, supervision state,
   phase sequence summary, stage snapshot, host transition gate, and run
   summary.

Main code:

- `agents/experiment_coordinator.py`
- `agents/experiment_backend_factory.py`
- `agents/codex_experiment_agent.py`
- `agents/supervision_engine.py`
- `core/experiment_state_machine.py`
- `core/experiment_state_summary.py`
- `core/stage_runtime_config.py`
- `core/experiment_stage_contracts.py`
- `core/experiment_artifact_contracts.py`
- `core/experiment_writer_contracts.py`
- `core/artifact_validator.py`
- `core/stage_progression_policy.py`

## Inputs

Experiment validation consumes:

- selected plain-text hypothesis
- translated or normalized goal
- original user goal
- `domain_key`
- checkpoint or resume context
- benchmark evidence bundle
- follow-up context from prior host decisions
- configured start stage
- stage policy
- experiment backend config

## Outputs

Top-level outputs include:

- experiment result payload
- stage loop summary
- stage snapshot
- host status
- host transition gate
- publication view
- final objective summary
- follow-up experiment plan
- checkpoint payloads
- optional paper-facing final closure after terminal completed packaging

Executor-authored canonical artifacts are validated by key:

- `metrics_json`
- `dataset_manifest_json`
- `run_manifest_json`
- `report_md`

Optional artifacts include:

- `structured_metrics_json`
- `figure_png`

The keys are stable contract names. Filenames such as `metrics.json` are only
filesystem mappings.

## Stage Contracts

`core/experiment_stage_contracts.py` defines:

- Stage 1: minimal credible runnable validation on a real, traceable, small
  dataset; synthetic or proxy-only completion is not acceptable for stage exit.
- Stage 2: real, traceable, domain-relevant data with a hypothesis-faithful
  method path.
- Stage 3: systematic non-architectural tuning on the established real-data
  path.
- Stage 4: research exploration beyond pure tuning.
- Stage 5: controlled component ablation on established datasets and
  evaluation conditions.
- `completed`: host-side packaging of final structured experiment evidence.

## Phase And Ownership Model

`core/stage_runtime_config.py` defines the hard phase sequence:

1. `implementation_review`
2. `stage_transition`

Aliases:

- `artifact_validation` normalizes to `stage_transition`
- `transition_approval` normalizes to `stage_transition`

This means deterministic artifact validation is part of the host transition
gate. It is not a separate hard phase and it does not grant stage exit by
itself.

`agents/supervision_engine.py::transition_phase()` records phase progression
through the host-owned phase FSM. Invalid transitions are blocked instead of
silently advancing the stage.

`core/experiment_state_summary.py::extract_stage_phase_sequence_summary()`
reports required, recorded, missing, and invalid phase records for host gating.

## Artifact Contract

`core/experiment_artifact_contracts.py` defines:

- results roots
- stage-local directory names
- canonical artifact filename map
- required and optional keys
- candidate path maps
- validator script path
- validator report path
- evidence rows path

Required keys:

- `metrics_json` maps to `metrics.json`
- `dataset_manifest_json` maps to `dataset_manifest.json`
- `run_manifest_json` maps to `run_manifest.json`
- `report_md` maps to `report.md`

Stage-local directories:

- `stage1_basic_validation` maps to `stage1`
- `stage2_real_dataset_validation` maps to `stage2`
- `stage3_systematic_tuning` maps to `stage3`
- `stage4_research_exploration` maps to `stage4`
- `stage5_component_ablation` maps to `stage5`
- `completed` maps to `final`

## Writer And Reviewer Contracts

`core/experiment_writer_contracts.py::build_stage_writer_contract()` injects
the stage-specific artifact schema, canonical paths, dataset manifest contract,
run manifest contract, validation capture, and evidence rows contract into the
executor-facing prompt.

`core/stage_runtime_config.py` builds stage runtime requirements and reviewer
requirements. The reviewer checks method faithfulness, hypothesis faithfulness,
and stage-fit implementation quality. It is not a paper-quality reviewer.

Codex skills under `codex_skills/` provide executor, reviewer, and artifact
contract instructions:

- `codex_skills/ai4s-experiment-executor/`
- `codex_skills/ai4s-implementation-reviewer/`
- `codex_skills/ai4s-artifact-contract/`

## Key Configuration

Important `config.yaml` fields:

- `experiment.experiment_backend`
- `experiment.codex_backend_enabled`
- `experiment.legacy_backend_enabled`
- `experiment.codex_execution_mode`
- `experiment.codex_cli_binary`
- `experiment.codex_docker_binary`
- `experiment.codex_docker_image`
- `experiment.codex_sandbox`
- `experiment.codex_ask_for_approval`
- `experiment.use_llm_state_controller`
- `experiment.use_llm_implementation_reviewer`
- `experiment.implementation_review_max_rounds`
- `experiment.dataset_policy`
- `experiment.start_stage`
- `experiment.gpu_mode`
- `experiment.paper_entry_policy`
- `experiment.paper_gate_mode`

## State And Artifacts

Persistent state:

- `experiment_results/codex_runs/<run_id>/`
- stage executor and reviewer attempt directories
- shared host state such as active host run, materials ledger, final closure,
  and run summary
- stage context, handoff, record, and transition gate snapshots
- experiment checkpoints

Host-derived state includes:

- implementation review status
- artifact validation probe
- supervision state
- phase FSM
- stage snapshot
- host transition gate
- final objective summary

Executor-authored artifacts are evidence inputs. They are not stage truth until
the host validates them and records the appropriate phase and transition gate
state.

## Success Conditions

A scientific stage can exit only when the host has enough evidence to authorize
it. At minimum:

- implementation review is passed or exhausted according to the stage budget
- deterministic artifact validation satisfies the transition gate
- required hard phase sequence is complete in order
- stage snapshot and host transition gate agree on the transition route
- next stage is allowed by the progression policy

The executor cannot satisfy these conditions by writing text that says the
stage is complete.

## Failure Conditions

Common blocking conditions:

- required artifact key missing
- required artifact present but invalid or unparsable
- dataset manifest lacks real-data provenance where required
- run manifest lacks stage evidence fields
- implementation review blocks method or hypothesis faithfulness
- phase FSM is missing `implementation_review` or `stage_transition`
- host transition gate is blocked
- execution failed without a reviewable artifact set
- terminal packaging cannot trust persisted host truth

## Boundaries With Other Modules

- Hypothesis generation supplies a selected hypothesis; experiment validation
  tests it but does not rewrite the upstream research goal.
- Experiment validation may produce a publication view and final closure, but
  paper writing consumes those downstream and must not mutate host-owned stage
  truth.
- The paper gate can deny paper entry even when experiment validation returns
  structured results.
- Multimodal paper stage V2 is downstream and is not part of this cleanup or
  refactor pass.

## Real Code Positions

- `agents/experiment_coordinator.py::ExperimentCoordinator`
- `agents/experiment_coordinator.py::run_discovery_experiment()`
- `agents/codex_experiment_agent.py::CodexExperimentAgent.run_stage_loop()`
- `agents/codex_experiment_agent.py::CodexExperimentAgent.run_full_pipeline()`
- `agents/supervision_engine.py::SupervisionEngine.transition_phase()`
- `core/experiment_state_machine.py::ExperimentStateMachine.assess_stage_state()`
- `core/experiment_state_summary.py::extract_stage_phase_sequence_summary()`
- `core/stage_runtime_config.py::STAGE_EXIT_PHASE_SEQUENCE`
- `core/experiment_stage_contracts.py`
- `core/experiment_artifact_contracts.py`
- `core/experiment_writer_contracts.py`
- `core/artifact_validator.py`
- `core/stage_progression_policy.py`

## Related Tests

- `tests/test_experiment_coordinator_backend_passthrough.py`
- `tests/test_experiment_backend_selection.py`
- `tests/test_experiment_backend_policy.py`
- `tests/test_experiment_resume_policy.py`
- `tests/test_experiment_execution_input_builder.py`
- `tests/test_codex_experiment_agent.py`
- `tests/test_codex_run_layout.py`
- `tests/test_codex_role_layout.py`
- `tests/test_codex_skill_pack_builder.py`
- `tests/test_codex_workspace_policy.py`
- `tests/test_codex_write_boundary.py`
- `tests/test_artifact_validation_contract_sync.py`
- `tests/test_artifact_validator_atomicity.py`
- `tests/test_experiment_writer_contracts.py`
- `tests/test_experiment_stage_exit_gates.py`
- `tests/test_supervision_phase_sequence.py`
- `tests/test_implementation_review_round_limit.py`
- `tests/test_state_controller_compaction.py`
- `tests/test_supervision_instruction_compaction.py`
- `tests/test_supervision_state_compaction.py`

## Known Limits And Next Optimization Points

- The active experiment-validation path is powerful but spans many modules.
  This doc should be treated as the stable map before any code refactor.
- `CodexExperimentAgent` still owns a large amount of run-loop, layout,
  prompt, validation, review, and transition orchestration.
- Historical `resources/experiment_validation_*.md` files mixed stable design,
  implementation plan, progress log, and handoff notes. Stable content has
  been consolidated here; stale process notes should not remain as truth
  sources.
- The live startup runbook remains useful, but it should describe current build
  and smoke commands without stale "no build script exists" findings.
