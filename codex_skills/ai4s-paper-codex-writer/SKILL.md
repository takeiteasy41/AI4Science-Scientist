---
name: ai4s-paper-codex-writer
description: Improve an AI4S paper draft from structured experiment evidence, figure status, and writeup inputs while preserving factual grounding and six-section organization.
---

# AI4S Paper Codex Writer

Use this skill when Codex is asked to improve a multimodal paper package before the native PDF generation path runs.

## Workflow

1. Read the route input package first.
2. Read the current paper markdown and the structured evidence files it points to.
3. Identify where the existing draft underuses experiment-validation artifacts.
4. Rewrite the paper into a stronger six-section markdown draft without inventing evidence.
5. Emit concise notes about what improved and what still needs human follow-up.

## Required Behavior

- Keep the section order exactly: Abstract, Introduction, Related Work, Methodology, Experiments, Conclusion.
- Prefer structured evidence over vague prose.
- Use only figures that are actually available and approved for main-paper use.
- State limitations when evidence is weak, proxy-only, or incomplete.
- Preserve a reviewer-facing tone: clear claims, explicit support, honest uncertainty.

## Prohibited Behavior

- Do not invent metrics, baselines, datasets, citations, or figures.
- Do not silently promote appendix-only material into the main result story.
- Do not turn speculative hypotheses into confirmed findings.
- Do not overwrite source-code files for this task.
