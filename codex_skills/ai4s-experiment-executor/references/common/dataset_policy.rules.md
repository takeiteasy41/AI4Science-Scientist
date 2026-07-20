# Purpose

Keep dataset selection traceable and stage-faithful across AI4S domains.

## Selection Order

1. Reuse `ai4s_datasets/` entries already marked usable.
2. Reuse host-curated local data before remote fallback.
3. If local data is insufficient, use only restricted dataset networking from HuggingFace, OpenML, or UCI under the host-provided size and slice limits.
4. Respect the current stage's real-data requirement and keep Stage 1 slices intentionally small.

## Real-Data Escalation

- Stage 1 completion must use a real, traceable dataset slice and must not fall back to proxy-only or synthetic evidence.
- Stage 2 to Stage 5 must not silently fall back to proxy-only evidence.
- When real-data execution is required, dataset provenance must be explicit in the structured artifacts.

## Registry Maintenance

- Keep dataset downloads under `ai4s_datasets/`.
- Keep catalog-facing paths relative to `ai4s_datasets/`.
- Treat broken or incomplete downloads as unusable until the registry says otherwise.
- After any new restricted-network dataset download, update `dataset_catalog.json` and refresh `ai4s_datasets/README.md`.

## Forbidden Dataset Shortcuts

- Do not invent dataset provenance.
- Do not relabel placeholder files as usable datasets.
- Do not switch datasets silently between comparable stages.
- Do not use arbitrary web pages, personal drives, or unbounded crawls as dataset sources.
