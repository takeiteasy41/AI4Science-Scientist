---
name: ai4s-artifact-contract
description: Reference canonical artifact keys, stage evidence fields, validator capture rules, and mirror-layout boundaries for experiment-validation outputs. Use when Codex needs artifact-contract guidance while executing or reviewing Stage 1 to Stage 5 work without replacing host-owned validator or phase truth.
---

# AI4S Artifact Contract

Use this skill when the question is about what artifacts must exist, where they must live, and how validator-backed evidence should be captured.

This skill is reference-oriented. It does not grant authority to treat artifacts as validated or stage-complete.

## Workflow

1. Read `references/canonical_artifacts.rules.md`.
2. Read `references/stage_evidence.rules.md`.
3. Read `references/validator_contract.rules.md`.
4. Cross-check host runtime config and checked-in validators before making artifact claims.

## Required Behavior

- Use canonical artifact keys exactly.
- Keep stage-local and canonical-root paths distinct.
- Treat validator reports as downstream of final artifact writes.
- Keep artifact semantics aligned to the active stage.

## Prohibited Behavior

- Do not invent new artifact keys.
- Do not treat raw filenames as substitutes for canonical keys in validator-facing logic.
- Do not mark artifacts as validated from intention or partial writes.
- Do not use this skill to override host validator or phase truth.

## References

- Canonical artifact rules live under `references/`.
- Prefer checked-in runtime config and validators when repository behavior differs from summaries.

## When Rules Disagree

- Prefer repository implementation and tests over this file.
- Prefer host validator output over artifact narrative text.
