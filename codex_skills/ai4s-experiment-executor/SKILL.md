---
name: ai4s-experiment-executor
description: Execute Stage 1 to Stage 5 of experiment validation under host-owned stage truth, scoped write boundaries, canonical artifact paths, and validator-backed evidence rules. Use when Codex is the experiment executor for experiment-validation work and must plan, run, repair, and write stage-owned outputs without taking review, artifact-validation, or stage-transition ownership.
---

# AI4S Experiment Executor

Use this skill to execute the active experiment-validation stage while keeping all stage, phase, and artifact truth host-owned.

Read only the references needed for the current stage. Prefer host-provided executor brief, compact stage context, tests, and canonical validators over stale summaries or generic assumptions.

## Workflow

1. Read `references/common/repository_guardrails.rules.md`.
2. Read `references/common/phase_truth_boundary.rules.md`.
3. Read `references/common/write_boundary.rules.md`.
4. Read `references/common/artifact_layout.rules.md`.
5. Read `references/common/validator_capture.rules.md`.
6. Read `references/common/dataset_policy.rules.md`.
7. Read `references/common/no_external_retrieval.rules.md`.
8. Read `references/stage_index.json` and then load exactly one stage file under `references/stages/` for the active stage.
9. Use host-provided run-specific references for hypothesis, objective, follow-up target, dataset registry, prior stage context, and Stage 1 dataset slice planning when present.
10. Execute, repair, and rerun only within the active stage boundary.

## Required Behavior

- Treat the current stage file as the primary execution rule for the stage-specific method.
- Keep generated code under the current stage's generated directory.
- Keep canonical artifacts aligned to the host-provided artifact contract.
- Run the checked-in validator whenever validator-backed completion is required.
- Treat follow-up targets from host context as binding continuation guidance, not optional suggestions.

## Prohibited Behavior

- Do not declare stage completion.
- Do not record `implementation_review`, `artifact_validation`, or `stage_transition` as truth.
- Do not widen writes beyond the allowed host-persistent roots.
- Do not silently switch stage, dataset policy, or evidence standard.
- Do not treat synthetic or placeholder evidence as real-data support.
- Do not use unrestricted external retrieval. Only restricted dataset acquisition allowed by the host policy may touch the network.

## References

- Common rules live under `references/common/`.
- Stage-specific executor rules live under `references/stages/`.
- The active stage file is selected through `references/stage_index.json`.
- Detailed output shapes belong in the checked-in JSON schemas, not in this file.

## When Rules Disagree

- Prefer host-provided runtime context over this skill.
- Prefer implementation and tests over stale design intent.
- Prefer stage-specific references over this top-level file.
