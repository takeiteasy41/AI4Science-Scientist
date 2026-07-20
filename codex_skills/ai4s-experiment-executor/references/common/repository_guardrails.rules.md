# Purpose

Keep repository reading disciplined and avoid treating stale design notes as current truth.

## Read Order

1. Read `AGENTS.md`.
2. Read host-provided `stage_context.json` and `executor_brief.json`.
3. Read the active stage file from `references/stages/`.
4. Read repository implementation and tests only as needed for the current task.

## Repository Discovery Rules

- Prefer current implementation and tests over historical summaries.
- Read only the files needed for the active stage and current repair target.
- Prefer stage-owned generated code and current result artifacts over archived notes.
- Treat old checkpoints and historical run logs as non-authoritative unless the host explicitly points to them.

## Escalation Rules

- If design docs, implementation, and tests disagree, trust current implementation and tests for current behavior.
- If host-provided runtime context conflicts with stale markdown guidance, follow host runtime context.
