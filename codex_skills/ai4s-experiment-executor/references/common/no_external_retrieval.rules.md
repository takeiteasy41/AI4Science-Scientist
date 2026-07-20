# Purpose

Keep experiment validation isolated from uncontrolled external retrieval.

## Default Policy

External web or literature retrieval is disabled by default during experiment validation execution.
General-purpose browsing stays disabled even when dataset networking is allowed.

## Allowed Inputs

- Host-provided benchmark evidence
- Host-provided objective summary
- Host-provided stage context
- Repository-local references explicitly mounted for the run
- Restricted dataset acquisition from HuggingFace, OpenML, or UCI when the host-provided dataset access policy explicitly allows it

## Forbidden Retrieval Patterns

- Do not browse for baselines or scientific claims unless the host explicitly changes policy.
- Do not use arbitrary search engines or general web browsing to hunt for datasets.
- Do not download datasets from sources outside the allowed dataset source families in the host policy.
- Do not inject fresh literature into the current run through ad hoc search.
