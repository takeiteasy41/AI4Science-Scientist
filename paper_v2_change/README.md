# paper_stage_v2 A Block Redesign Notes

This folder stores the working design notes for the `paper_stage_v2` A block redesign.
It is intentionally separate from runtime code so the redesign can be reviewed and updated
before implementation.

## Scope

The A block is the pre-planner material preparation stage. Its job is to turn completed
experiment-validation results into a reliable writeup material package for later
`codex_planner`, writer, LaTeX hydration, and PDF compilation steps.

The A block should not decide the whole paper story too early, and it should not freeze
task-specific, low-quality PNG previews as final paper assets.

## Current Design Direction

Use three external subflows only:

1. `evidence_packaging`
2. `artifact_preparation`
3. `writeup_input_materialization`

Internal work such as artifact planning, rendering, review, retry, and hash freezing may
remain inside these subflows, but should not all become separate business subflows.

## Key Documents

- [A_BLOCK_CONTRACT.md](A_BLOCK_CONTRACT.md): short contract for the redesigned A block.
- [A_BLOCK_MIGRATION_PLAN.md](A_BLOCK_MIGRATION_PLAN.md): old-to-new mapping and file-level implementation plan.
- [A_BLOCK_HANDOFF.md](A_BLOCK_HANDOFF.md): compact current-state handoff for a fresh session.
- [NEXT_CODEX_PROMPT.md](NEXT_CODEX_PROMPT.md): paste-ready prompt for the next Codex session.
- [PAPER_STAGE_V2_RECOVERY_RESUME_FILE_LEVEL_PLAN_20260718.md](PAPER_STAGE_V2_RECOVERY_RESUME_FILE_LEVEL_PLAN_20260718.md): eighth-review-resolved, implementation-ready P0/P1 plan with state-aware candidate/started/failed/completed preflight, zero-action terminal checkpoint convergence, explicit fresh-checkpoint exception propagation, closed failure/trust/material contracts, one shared failed-attempt/started-restore protocol, full-fresh output preservation, immutable backups, rollback-safe publication, and checkpoint-first single finalization; implementation has not started.
- [PAPER_STAGE_V2_RECOVERY_RESUME_CODE_REVIEW_PROMPT_20260718.md](PAPER_STAGE_V2_RECOVERY_RESUME_CODE_REVIEW_PROMPT_20260718.md): paste-ready final implementation-readiness adversarial review prompt covering all eight review rounds and A-AW counterexamples; it explicitly attacks completed-target reachability, second-call mirror convergence, fresh checkpoint failures, strict failure/trust/material closure, cleanup ownership, rollback, nested summaries, and the difference between plan approval and feature landing.

## Design Rules

- Keep the A block AI4S-generic. Do not hard-code protein-structure assumptions such as
  CASP14, ESMFold, RMSD, TM-score, or Angstrom unless the current task evidence explicitly
  contains those concepts.
- Keep fixed code responsible for schema, file IO, hashes, evidence lineage, validation,
  renderer execution, and fail-closed gates.
- Let Codex/LLM/skills handle task-adaptive decisions: which results matter, which
  artifacts to generate, main-vs-appendix placement, table columns, figure type, method
  overview prompt, label compression, and revision suggestions.
- Tables use LaTeX as the canonical paper asset and CSV as the data asset. PNG tables are
  previews only.
- Data figures use PDF as the canonical paper asset. SVG may be an editable/vector sidecar.
  PNG is a preview asset unless no better final format is possible.
- Freeze happens only after review and retry have passed.
- Keep implementation simple. Prefer refactoring existing code in place. If a new file
  replaces an old module, migrate callers and remove the obsolete code rather than leaving
  parallel old/new paths or long-lived intermediate states.
