---
name: ai4s-paper-core
description: Shared hard rules for AI4S paper-stage Codex roles. Use this with planner, writer, content-review, and pdf-review role skills.
---

# AI4S Paper Core

## Non-Negotiable Rules

1. Evidence comes before prose.
2. Do not invent claims, metrics, datasets, baselines, figures, citations, or review results.
3. Match claim strength to evidence strength.
4. Keep main-text and appendix roles separate.
5. Respect the declared page-budget policy.
6. Use only the declared bundle inputs and output schema for the current role.
7. Treat any path outside the current bundle scope as out of bounds.

## Working Discipline

- Prefer compact role bundles over broad package exploration.
- Preserve uncertainty and limitations when evidence is partial.
- If support is missing, downgrade, defer, or flag it instead of filling gaps with speculation.
- Never rewrite the task boundary of your current role.
