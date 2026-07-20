# Agent Scientist Overview

## Purpose

Agent Scientist is an AI4S-generic co-scientist workflow. Given a scientific
research goal, it identifies the likely AI4S domain, retrieves and summarizes
literature, generates and selects testable hypotheses, validates the selected
hypothesis through staged experiments, and then hands eligible evidence to the
paper-writing stage.

The project is not domain-locked. Protein-structure examples exist in configs,
tests, and older runs, but the workflow is designed to route goals across
multiple AI4S domains through domain identification, domain keywords, stage
contracts, and domain-aware prompts.

## Entrypoints

- `main.py` provides the interactive run menu:
  - `full`
  - `literature_search`
  - `hypothesis_gen`
  - `experiment`
  - `paper`
- `main.py::run_new_experiment()` starts a fresh full workflow and calls
  `DiscoveryWorkflow.run(goal, start_stage="full")`.
- `workflows/discovery_loop.py::DiscoveryWorkflow.run()` is the primary
  orchestrator. It resolves checkpoints, identifies the domain, runs literature
  retrieval, generates hypotheses, calls experiment validation, evaluates paper
  eligibility, and optionally enters the paper-stage boundary.
- `agents/experiment_coordinator.py::ExperimentCoordinator.run_full_pipeline()`
  is the experiment-validation host adapter used by `DiscoveryWorkflow`.

## Stage Model

Main stages are defined in `core/stage_registry.py`:

1. `literature_search`
2. `hypothesis_gen`
3. `experiment`
4. `paper`

Experiment validation has its own scientific substages:

1. `stage1_basic_validation`
2. `stage2_real_dataset_validation`
3. `stage3_systematic_tuning`
4. `stage4_research_exploration`
5. `stage5_component_ablation`
6. `completed`

`completed` is host-side packaging, not a new scientific experiment stage.
`core/stage_progression_policy.py` defines the default transition map from
Stage 1 through Stage 5 and then into completed packaging.

## Workflow Data Flow

The normal full flow is:

1. User supplies a scientific goal.
2. `DomainAdapter.identify_and_translate()` returns:
   - original user goal
   - normalized goal
   - `domain_key`
   - domain context
   - domain keywords
   - search keywords
   - detected language
   The primary model path requires a professional English normalized goal and
   typed routing fields. If that response is unavailable, invalid, or
   semantically malformed, the deterministic safety path preserves the original
   text as the normalized goal, reports language as `Unknown`, and returns a
   catalog domain only for unambiguous keyword evidence; otherwise it returns
   `unknown`. The safety path is not equivalent to translation or reliable
   language detection.
3. `LibrarianAgent.search_and_verify_extended()` retrieves, filters, extracts,
   deduplicates, reranks, and summarizes papers.
4. `DiscoveryWorkflow._build_literature_stage_payload()` persists literature
   stage data:
   - `review`
   - `extraction_db`
   - `domain`
   - `benchmark_protocol`
   - `benchmark_evidence_bundle`
5. The hypothesis stage builds upstream context from the goal, domain,
   literature review, benchmark evidence, and findings memory.
6. `DiscoveryWorkflow._generate_initial_hypotheses()` uses the structured
   ideation loop when enabled and falls back to the legacy generator path only
   when needed.
7. Hypothesis candidates are validated, debated, optionally cross-debated or
   grafted, and judged.
8. Experiment validation receives the selected hypothesis plus domain,
   user-goal, checkpoint, follow-up, and benchmark context.
9. Experiment validation returns host-owned stage state, artifacts, summaries,
   and paper-facing publication views.
10. Paper gate logic decides whether the workflow should stop with a final
    objective summary or enter the paper-stage boundary.
11. Paper stage currently routes to multimodal paper stage V2 when configured.
    V2 is intentionally outside the current cleanup and refactor scope.

## State Flow

Persistent state is spread across:

- `experiment_checkpoints/` through `core/checkpoint.py`.
- `findings_memory.json` through `core/memory.py`.
- `literature_history.jsonl` through the literature history path.
- `experiment_results/codex_runs/` for Codex experiment-validation run trees.
- `results/` and stage-scoped artifact directories for executor artifacts.

Checkpoints preserve stage payloads and allow later stages to resume from
literature, hypothesis, experiment, or paper context. The menu in `main.py`
filters usable checkpoints by stage prerequisites and can start a fresh
experiment run from a prior literature/hypothesis checkpoint without reusing the
old experiment ID.

## Stable Artifact Contract

Experiment validation uses canonical artifact keys, not only filenames.
The stable required keys are defined in `core/experiment_artifact_contracts.py`:

- `metrics_json` maps to `metrics.json`
- `dataset_manifest_json` maps to `dataset_manifest.json`
- `run_manifest_json` maps to `run_manifest.json`
- `report_md` maps to `report.md`

Optional keys include:

- `structured_metrics_json`
- `figure_png`

Stage-local artifact directories are also contract-driven. Stage names map to
short directory names such as `stage1`, `stage2`, `stage3`, `stage4`, `stage5`,
and `final`. Documentation and validators should refer to canonical artifact
keys when describing contracts, and only refer to filenames when describing
filesystem layout.

## Host And Executor Ownership

Experiment validation is host-controlled.

The executor may:

- plan the current execution unit
- inspect the repository
- write code and structured artifacts
- install dependencies
- run commands
- debug failures
- report evidence and blockers

The executor must not:

- declare a scientific stage passed
- declare stage completion
- approve stage transition
- decide artifact-validation truth
- decide paper entry

The hard exit phase sequence for each scientific experiment stage is defined in
`core/stage_runtime_config.py`:

1. `implementation_review`
2. `stage_transition`

`artifact_validation` and `transition_approval` are legacy aliases normalized
to `stage_transition`; deterministic artifact validation is a host-owned
component of the transition gate, not a separate hard phase.

## Major Modules

| Module | Responsibility | Main code |
| --- | --- | --- |
| Run menu and checkpoint selection | Interactive entry and resume selection | `main.py`, `core/checkpoint.py`, `core/stage_registry.py` |
| Workflow orchestrator | End-to-end stage routing and checkpoint writes | `workflows/discovery_loop.py` |
| Domain adaptation | Domain detection, translation, search keyword generation | `agents/domain_adapter.py` |
| Literature retrieval | Multi-source retrieval, extraction, reranking, summary | `agents/librarian.py`, `agents/literature_connectors.py` |
| Benchmark context | Benchmark protocol and evidence bundle from literature | `agents/benchmark_context_builder.py`, `core/benchmark_protocol.py` |
| Hypothesis generation | Structured ideation, grounding, quality gating, debate inputs | `workflows/discovery_loop.py`, `agents/generator.py`, `agents/hypothesis_validator.py` |
| Hypothesis selection | Debate, cross-debate, grafting, judge, verification | `agents/critic.py`, `agents/cross_debate.py`, `agents/hypothesis_grafting.py`, `agents/judge.py` |
| Experiment validation | Host adapter, Codex backend, stage loop, reviewer, validators | `agents/experiment_coordinator.py`, `agents/codex_experiment_agent.py` |
| Experiment contracts | Stage contracts, artifact contracts, writer contracts, phase FSM | `core/experiment_stage_contracts.py`, `core/experiment_artifact_contracts.py`, `core/experiment_writer_contracts.py`, `core/stage_runtime_config.py` |
| Paper boundary | Paper gate and V2 handoff | `workflows/discovery_loop.py`, `core/paper_stage_v2/` |

## Key Configuration

The active runtime configuration is in `config.yaml`.

Important current defaults:

- `experiment.experiment_backend: codex`
- `experiment.codex_execution_mode: live`
- `experiment.use_llm_state_controller: true`
- `experiment.use_llm_implementation_reviewer: true`
- `experiment.implementation_review_max_rounds: 2`
- `experiment.paper_entry_policy: stage5_only`
- `literature_search.min_papers: 50`
- `literature_search.max_papers: 100`
- `hypothesis.ideation_loop_enabled: true`
- `hypothesis.candidate_count: 3`
- `hypothesis.ideation_use_benchmark_contract: true`
- `paper.pipeline_mode: multimodal_only`
- `paper.stage_impl: multimodal_v2`

The paper V2 configuration is recorded for boundary awareness only in this
cleanup pass.

## Tests To Start From

Broad test anchors:

- `tests/test_main_checkpoint_listing.py`
- `tests/test_main_experiment_stage_entry.py`
- `tests/test_literature_source_policy.py`
- `tests/test_librarian_end_to_end_smoke.py`
- `tests/test_hypothesis_generation_scaffold.py`
- `tests/test_hypothesis_stage_brief.py`
- `tests/test_hypothesis_stage_metrics.py`
- `tests/test_experiment_coordinator_backend_passthrough.py`
- `tests/test_codex_experiment_agent.py`
- `tests/test_experiment_stage_exit_gates.py`
- `tests/test_supervision_phase_sequence.py`
- `tests/test_artifact_validation_contract_sync.py`
- `tests/test_discovery_multimodal_only_paper_pipeline.py`

## Current Cleanup Scope

This documentation refresh covers literature retrieval, hypothesis generation,
and experiment validation. It documents the paper-stage entry boundary but does
not restructure, delete, or rewrite multimodal paper generation, especially
paper stage V2.

Do not modify or delete:

- `core/paper_stage_v2/`
- `core/multimodal_writeup/`
- `scripts/multimodal_codex_*`
- paper V2 docs
- multimodal paper docs
- paper-route schemas or skill resources

## Known Limitations And Next Optimization Points

- `workflows/discovery_loop.py` is still the largest orchestration surface. The
  design docs should make its stage responsibilities navigable before any code
  refactor is attempted.
- Hypothesis generation still concentrates much of the structured ideation
  control flow in `DiscoveryWorkflow._generate_initial_hypotheses_with_ideation_loop()`.
- Experiment validation has strong host/executor contracts, but many docs in
  `resources/` were historical plans or handoffs and should be replaced by
  stable design docs.
