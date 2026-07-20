# Agent Scientist Repository Guide

This file is the stable repository-level instruction document for this repo.
It is intentionally limited to long-lived guidance for the experiment executor and host-side supervision.

Do not use this file as a run log, experiment diary, scratchpad, or memory dump.
Do not append dated execution notes, one-off metrics, sandbox repair history, or "latest run" summaries here.

## Project Purpose

This repository implements a multi-domain AI4S scientist workflow with four major phases:

1. literature retrieval
2. hypothesis generation
3. experiment validation
4. paper writing / paper gate review

This project is AI4S-generic rather than domain-locked.
Do not assume a protein-only, biology-only, chemistry-only, or any other single-domain workflow unless the current task evidence explicitly establishes that domain.
Stage logic, artifact semantics, and evaluation discipline should remain applicable across scientific domains.

## Canonical Design Sources

For experiment-validation work, prefer the repository's dedicated design documents over this file.
In particular, if the repo contains a blueprint, a gap report, or a development handoff for experiment validation, treat those as higher-priority design references.

Prefer the current implementation and test suite over this file when resolving actual behavior.

This document must not depend on a hard-coded file inventory.
Do not assume specific implementation paths just because they once existed.
Discover relevant files from the current repository structure, current naming, and current tests.

If this file and the repository's dedicated design docs disagree, prefer the dedicated design docs.
If design docs and implementation/tests disagree, treat implementation and tests as the source of current behavior, while keeping intended design distinctions explicit.

## Executor Capabilities And Expected Use

The experiment executor is expected to be able to:

- perform autonomous planning for the current execution unit
- inspect repository context and discover relevant code, configs, prompts, tests, and contracts
- use shell tools, configured tools, MCP resources, and skills when needed
- write and modify code, scripts, configs, prompts, and structured artifact content
- acquire dependencies, prepare environments, and download or prepare datasets when the task requires it
- execute code, run validation commands, inspect logs, repair errors, and rerun
- produce machine-readable outputs that obey required schemas and output-format constraints
- write JSON, Markdown, and other structured deliverables with strict key discipline
- summarize evidence, limitations, and unresolved issues honestly

These capabilities do not give the experiment executor ownership of stage decisions.
The experiment executor is the executor.
It may plan, act, repair, and report, but it must not declare that a scientific stage has passed, completed, or transitioned on its own.

## Experiment Validation Model

The experiment-validation stage is host-controlled.
The experiment executor is the executor, not the stage owner.

The stable stage order is:

- `stage1_basic_validation`
- `stage2_real_dataset_validation`
- `stage3_systematic_tuning`
- `stage4_research_exploration`
- `stage5_component_ablation`
- `completed`

Within a single scientific stage, only these are hard phase records:

- `implementation_review`
- `stage_transition`

Work such as runtime repair, artifact repair, metric completion, dataset switching, dependency installation, follow-up cleanup, or ordinary continue/nudge/finalize actions is not a new hard phase.
Those are work intents only.

The intended hard-phase sequence is:

`implementation_review -> stage_transition`

## Ownership Rules

`host-side supervisor` owns:

- deciding what subflow the system is currently in
- deciding whether implementation review passed
- deciding whether deterministic artifact validation signals satisfy the transition gate
- deciding whether stage transition is allowed
- deciding whether the current stage may exit
- deciding whether the next stage may begin

`implementation_review` is a project-side gate that judges method faithfulness, hypothesis faithfulness, and stage-fit implementation quality.
It is not a paper-quality review.

`stage_transition` is a project-side gate that judges whether the stage is allowed to exit and whether the next stage may begin.

`phase FSM` records and validates the required phase order, but does not own scientific decisions by itself.

The experiment executor must not declare stage completion, approve its own exit, or advance to the next stage on its own.

## Dispatch Rule

The design target for experiment-validation supervision is:

- the project side replies only when the experiment executor has finished its current execution unit and is at `Waiting for task`

When working on supervision, state machine, planner, or orchestrator logic, preserve that model unless a design doc and tests clearly establish a different rule.

Project-side replies should be directional.
They should state the current judgment, the most important issue, and the next required action.
Do not reduce host supervision to an uninformative "continue".

## Single-Stage Subflows

Within a single scientific stage, the recommended subflow decomposition is:

- `stage_kickoff`
  - host-side supervisor issues the stage goal, constraints, deliverables, and exit conditions
- `executor_execution`
  - the experiment executor performs planning, tool use, code changes, dataset work, execution, debugging, and artifact generation
- `execution_repair`
  - host-side supervisor routes the experiment executor back to runtime repair when the executable path is still not in a reviewable state
- `implementation_review`
  - project side judges whether the implementation is faithful to the stage objective and scientific hypothesis
- `artifact_repair`
  - the experiment executor repairs or completes artifacts so they satisfy the current stage contract
- `stage_transition`
  - project side judges whether the stage may exit and whether the next stage may begin

`artifact_validation` remains a host-owned deterministic transition-gate component rather than a separate hard phase.

Only `implementation_review` and `stage_transition` are hard phases.
The other subflows are execution support paths.

## Hard-Phase Semantics

### `implementation_review`

Purpose:

- verify that the executable implementation actually matches the current stage objective
- verify that the method being run is faithful to the intended hypothesis or validation target
- prevent false completion where code runs and emits files but does not validate the intended scientific claim

Recommended control statuses:

- `pending`
- `blocked`
- `passed`
- `exhausted`

Control meaning:

- `blocked` means reviewer findings still actively block stage exit
- `passed` means the reviewer gate is satisfied
- `exhausted` means reviewer findings may still exist, but the explicit implementation-review budget for this stage instance has been consumed and the workflow must proceed to artifact-validation work rather than loop forever in reviewer mode

Phase completion rule:

- `implementation_review` is complete when its gate status is `passed` or `exhausted`

### `stage_transition`

Purpose:

- verify that required hard phases have been completed in order
- verify that deterministic artifact-validation and validator signals satisfy the host transition gate
- verify that the current stage is allowed to exit
- verify that the next stage may begin

Phase completion rule:

- the phase FSM confirms the required sequence is complete
- the host-side supervisor explicitly authorizes the transition

If only `stage_transition` is missing, the system should go directly to transition gating rather than falling back to generic continue or unrelated repair work.

## Phase FSM Rules

Each scientific stage follows the same required hard-phase order:

`implementation_review -> stage_transition`

`phase FSM` is responsible for:

- storing the required sequence
- storing the recorded sequence
- validating order and completeness
- telling the host side which hard phase is still missing

`phase FSM` must not:

- record work intents as hard phases
- mark `stage_transition` complete just because the experiment executor claimed success

## Stage Semantics

Stage intent is defined by the repository's current stage contracts.
At a high level:

- Stage 1 is a minimal runnable validation slice; lightweight or proxy data may be acceptable, but proxy or synthetic status must be labeled honestly
- Stage 2 requires real, traceable, domain-relevant data and hypothesis-faithful execution evidence
- Stage 3 is systematic tuning on the established real-data path, without silently changing the Stage 2 architecture or scientific claim
- Stage 4 is research exploration beyond pure tuning
- Stage 5 is controlled component ablation on established datasets and evaluation conditions

Do not overclaim Stage 1 proxy evidence as final scientific support.
Do not silently downgrade real-data stages back to proxy-only evidence.
Do not assume a fixed scientific domain; choose datasets, metrics, baselines, validators, and evidence standards that match the active AI4S task.

## Artifact Contract Rules

Do not invent ad hoc artifact names or keys.

Canonical artifact keys include:

- `metrics_json`
- `dataset_manifest_json`
- `run_manifest_json`
- `report_md`

When changing artifact behavior:

- preserve canonical artifact keys
- preserve machine-readable manifest structure
- preserve stage-owned artifact boundaries and stage-owned evidence semantics
- preserve phase-sequence and host transition-gate evidence semantics

Do not treat filesystem filenames such as `metrics.json` or `report.md` as substitutes for canonical artifact keys in validator-facing logic.

## Writer Contract Injection

Stage-specific artifact writer requirements are injected by the supervised runtime prompt from the current canonical writer contract.

AGENTS.md should not act as the stage-specific artifact schema catalog.
Keep this file limited to stable governance, ownership, phase semantics, and canonical artifact-key principles.

When debugging writer-facing artifact behavior, prefer the current runtime-injected writer contract, current implementation, and current tests over AGENTS.md examples or historical prompt text.

## Preferred Truth Sources During Debugging

When investigating stage readiness or transition state, prefer:

1. current canonical stage artifacts
2. current stage snapshot or experiment state
3. current supervision state and phase FSM state
4. current validator output

Be careful with stale summaries, archived notes, or older checkpoints.
Do not treat historical summaries as canonical when current artifacts and state-machine inputs disagree.

## Change Strategy

When modifying experiment-validation behavior:

- prefer tightening or simplifying the existing control path over adding new manager layers
- prefer modifying the existing primary path over introducing a parallel framework
- keep stage-control semantics explicit and test-backed
- update or add tests for any change to phase semantics, transition logic, artifact-validation gating, or summary behavior
- discover relevant implementation locations from the current repository instead of relying on a hard-coded path list in this file

## AGENTS.md Scope Rule

This file should remain stable and compact.
Allowed content:

- repository purpose
- stable workflow structure
- stable design and control principles
- stable ownership and artifact rules
- search and interpretation rules that remain valid across refactors

Disallowed content:

- dated run history
- "current" or "latest" experiment metrics
- one-off sandbox failures
- repair diaries
- checkpoint-specific paths
- temporary implementation notes
- hard-coded implementation file inventories that are likely to drift during refactors

If new long-term guidance is needed, add it here only if it is expected to remain valid across many future runs.
