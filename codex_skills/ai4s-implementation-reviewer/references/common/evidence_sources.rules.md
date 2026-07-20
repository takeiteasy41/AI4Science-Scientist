# Purpose

Restrict review to explicit, auditable evidence.

## Allowed Evidence Sources

- Reviewer input package
- Host-provided code entrypoints
- Canonical artifacts
- Artifact-validation summary
- Selected log excerpts
- Host-provided command summary

## Disallowed Evidence Sources

- Executor hidden conversation state
- Guessed intent not grounded in files
- Historical notes that contradict current artifacts

## How To Cite Evidence

- Prefer concrete file paths and explicit artifact names.
- Prefer observed behavior over narrative claims.
- Say when evidence is insufficient instead of filling gaps by speculation.
