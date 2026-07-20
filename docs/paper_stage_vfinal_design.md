# Paper Stage vFinal Design

## Purpose

This document freezes the current shared understanding of the final-design target for the multimodal paper generation stage.

The primary goal of the stage is not "to generate intermediate paper artifacts". The primary goal is:

- produce a multimodal paper package and final PDF that is close to an AAAI submission candidate
- keep the paper evidence-faithful, layout-faithful, and lineage-auditable
- make every important freeze point, gate, rollback, and repair loop explicit

Current implementation remains `multimodal_v2`, but this document defines the target design that subsequent refactors should converge to.

## Success Definition

The stage is considered successful only when it can stably produce:

- a canonical active `paper.md`
- a canonical active `paper.pdf`
- a final decision trace showing why the current active version is publishable or blocked

Intermediate artifacts such as `paper_package_*`, `writeup_inputs/*`, `status/audit`, and bundle files remain required, but only as internal control-plane contracts.

## Priority Order

The optimization priority order is:

1. AAAI submission-candidate compliance
2. evidence and narrative correctness
3. multimodal artifact quality and page-layout quality
4. automation depth and rollback efficiency

## Key Design Principles

- `submission_readiness_contract` is the single source of truth for publish readiness rules.
- `reference_exemplar_profile` and `citation_candidate_set` are strictly separated.
- `paper_stage_policy` or `host_judgment` is a standalone governance input, not mixed into `final_closure`.
- figure and table artifacts are frozen before writeup input materialization.
- `paper_plan` is the highest writing-stage contract after planner completion.
- all post-promote repair loops must write explicit lineage records.
- `publish_gate` is a pure decision step.
- `route audit` is an explicit subflow placed before `publish_gate`.
- all automatic loops are bounded by explicit round budgets.
- rollback must be explicit and minimal by default.

## Governance Inputs

Before business subflows begin, the stage must freeze the following governance inputs under `paper_stage_v2/inputs/`:

- `submission_readiness_contract.json`
- `reference_exemplar_profile.json`
- `paper_stage_policy.json` or `host_judgment.json`
- `venue_profile.json` or equivalent embedded venue-profile payload

Rules:

- core governance fields are fail-closed
- non-core defaults may be filled by code
- later subflows may read these files but must not mutate them

## vFinal Subflow Order

### 0. Governance Freeze / Input Contract Bootstrap

Freeze venue-profile, host-governance inputs, exemplar-profile inputs, and the single source of readiness rules.

### 1. Packaging / Structured Evidence Preparation

Read `stage_request`, `final_closure`, and `experiment_materials_handoff`, then materialize:

- `paper_package_manifest.json`
- `paper_package_registry.json`
- `paper_package_claim_graph.json`
- mirror `claim_graph.json`

### 2. Artifact Planning

Split scientific-content planning from evidence packaging. This step owns:

- `paper_package_artifact_plan.json`
- mirror `artifact_plan.json`
- core-label application from host judgment
- `must_keep_main_text`
- `appendix_allowed`
- `drop_allowed`
- explicit figure/table/text artifact planning

### 3. Local Multimodal Artifact Generation + Visual QA

Generate and visually QA:

- main methodology figure
- main result figures
- appendix figures
- main tables
- appendix tables

Allowed adaptations are presentation-only:

- wrapping
- resizing
- relayout
- rotation
- abbreviation
- main-text and appendix display variants

Not allowed:

- changing evidence meaning
- changing statistics
- changing table or figure semantic payload

### 4. Route Plot / Hash Refresh

Explicit freeze point after visual QA and before writeup-input materialization. This step owns:

- artifact-set freeze
- manifest refresh
- hash refresh
- drift-prevention anchor generation

### 5. Writeup Inputs and Bundle Materialization

Pure deterministic materialization from frozen evidence plus frozen figure/table artifacts. This layer must produce:

- `writeup_inputs/manifest.json`
- `paper_context_compact.json`
- `claim_index.json`
- `evidence_index.json`
- `figure_inventory.json`
- `table_inventory.json`
- `reference_layout_profile.json`
- section packets
- planner and writer input bundles

This layer must not embed planner-side or writer-side free judgment.
It should consume only frozen governance inputs, frozen package/evidence artifacts, and
the frozen approved artifact set. Auxiliary plotting-review logs such as
`figure_review.json` or plotting render manifests are not source-of-truth inputs here once
`artifact_visual_qa` and the approved artifact-set freeze have been materialized.

### 6. Codex Planner

Produce a real `paper_plan` / section-execution plan with:

- section budget guidance
- required claim/evidence/figure/table payloads per section
- appendix assignments
- trimming order under page pressure
- explicit `plan_blocked` reasons

### 7. Citation Planning + Candidate Grounding

Generate a frozen `citation_candidate_set` after planner, not before planner.

Rules:

- `references/` exemplar papers are style references only
- exemplar citations are not automatically eligible domain citations
- real citation candidates must map to real papers with resolvable metadata

### 8. Codex Writer Draft

Aim to write near-final-quality prose in one pass, but remain strictly bounded by:

- frozen figure and table artifacts
- frozen citation set
- frozen section execution plan

### 9. Writer Normalization / Hydration

Canonicalize writer output for:

- six-section order
- heading structure
- `Limitations` placement
- citation-call formatting
- compile safety
- LaTeX safety

### 10. Citation Verification / Rebalance

Check:

- body-text distinct citations >= 15 by default
- section-level citation coverage
- real metadata resolvability
- no placeholder citations
- no collapse into only one section

This subflow may only:

- add
- swap
- reorder

citations inside the frozen candidate set.

When the frozen candidate set is sufficient, this subflow may rewrite only the canonical
review-draft citation surfaces:

- `paper_codex_v2.md`
- `paper_codex_v2_grounding.json`
- `writer_normalization_record.json`

Blocking Step 10 citation failures must halt downstream content review and publication
rather than being treated as advisory-only sidecars.

### 11. Content Review (Full)

Perform a full review over:

- claim-evidence alignment
- figure-text alignment
- table-text alignment
- main-text and appendix boundary
- limitations integrity
- evidence-faithful narrative control

### 12. Content Review Patch Loop (Full)

A real bounded auto-repair loop for text artifacts only.

Allowed modifications:

- body text
- figure captions
- table captions
- section grounding
- citation use and placement

Not allowed:

- changing figure or table data semantics
- changing claim meaning
- changing metric meaning

If this loop mutates any canonical review-draft surface and still reaches a terminal
`pass`, the system must refresh downstream citation-verification lineage before
promotion. The refreshed lineage must cover the current:

- `paper_codex_v2.md`
- `paper_codex_v2_grounding.json`
- `writer_normalization_record.json`

If the post-Step-12 citation refresh fails, the workflow must stop before promote,
but it must not retroactively mark a completed Step 12 patch loop as failed.

### 13. Promote

Promote only when:

- full content review passes
- reviewed draft hash still matches
- reviewed grounding hash still matches
- the current draft / grounding still match the latest valid citation-verification lineage

Promotion creates canonical `paper.md` plus `promote_record.json`.

### 14. Writeup / Compile

Canonical compile step. Final publishable output must be produced by the formal venue-profile compile path, currently AAAI LaTeX.

Deterministic PDF generation may exist for diagnostics but cannot satisfy final publish readiness on its own.

### 15. Page-Budget Adjustment Loop

Post-compile, pre-render loop for making the six-section main body land at the
configured exact page target (seven pages in the current AAAI profile).

Rules:

- page counting applies only to the six main sections
- `Limitations`, `References`, and `Appendix` do not count
- no semantic changes allowed

### 16. Content Review (Light)

Run a light review after page-budget edits.

Focus:

- grounding drift
- figure/table placement drift
- boundary drift
- `Limitations` misuse
- caption over-compression

### 17. Render Capture

Extract page images, page text, and boundary hints from canonical `paper.pdf`.

### 18. PDF Review

Render-native review only. Focus:

- layout failures
- overlap
- visual overflow
- caption density
- page-image availability
- main-text / appendix boundary quality

### 19. Review-Blocked Patch Loop

A real bounded post-PDF repair loop over:

- text artifacts
- figure/table presentation metadata

This loop may trigger:

- recompile
- page-budget adjustment
- light content review
- rerender
- PDF rereview

### 20. Route Audit

Explicit audit subflow before `publish_gate`.

Outputs:

- submission readiness matrix
- repair recommendation
- active-version lineage summary
- rollback history
- budget-consumption summary

### 21. Publish Gate

Pure decision step. It must not modify content, rerun compile, or repair artifacts.

Possible outcomes:

- `published`
- `publish_blocked`
- `upstream_rework_required`

### 22. Publish Status / Final Closure

Independent terminal reporting subflow that only records:

- final decision
- decision reason
- active canonical version
- final body citation count
- final page-budget result
- final artifact-coverage summary
- unresolved issues

## AAAI-Profile Rule Summary

### Non-waivable Hard Gates

- six main-text sections must land at the configured exact page target (seven
  pages in the current AAAI profile)
- `Limitations` must exist in the PDF
- `Limitations` must be after `Conclusion` and before `References`
- `Limitations` must not be used as overflow body text
- no placeholder citations
- all citations used in body text must resolve to real-paper metadata
- final published PDF must come from formal venue-profile compilation
- at least one main-text core result figure or table must exist

### Waivable Hard Gates

- at least one main-text methodology figure
- at least one appendix figure or table
- at least 15 distinct real papers cited in the six-section body text

### Soft Targets

- prefer at least one main-text core result figure when visualization adds information
- section-density patterns should resemble AAAI exemplars
- figure/table visual language should consistently use the official palette

## Official Palette

The global official palette is:

```text
#D6404E
#8DA0CB
#FC8D62
#66C2A5
#FF9F89
#8FD9C6
#E6550D
#2CA25F
#FFB7B2
#B5EAD7
#E2F0CB
#FFDAC1
#C7CEEA
#E0E0E0
#F0F8FF
#333333
#d9d9d9
#cccccc
#555555
```

Default rule: use only this palette unless readability or separability forces a narrow, explicit exception.

## Round-Budget Policy

All automatic loops must be explicitly budgeted.

Host may override defaults, but code should provide conservative defaults.

Target loop families:

- full content-review patch loop
- page-budget adjustment loop
- light content review after page-budget repair
- post-PDF review repair loop

## Rollback Policy

Rollback must be explicit and minimal by default:

1. repair inside current loop if possible
2. fall back to planner/writer layer
3. fall back to route plot/hash refresh
4. fall back to artifact generation
5. only the content-and-evidence judgment layer may escalate to `upstream_rework_required`

## Current Implementation Snapshot

The current `paper_stage_v2` implementation is no longer only a pre-writer baseline.

Subflows 0-5 remain the stable upstream foundation, but the current implemented path now reaches through:

- Step 6 `codex_planner`
- Step 7 `citation_planning`
- Step 8 `codex_writer_draft`
- Step 9 `writer_normalization_hydration`
- Step 10 `citation_verification_rebalance`
- Step 11 `content_review_full`
- Step 12 `content_review_patch_loop`
- Step 13 `promote`
- Step 14 `writeup_compile`
- Step 15 `page_budget_adjustment_loop`
- Step 17 `render_capture`
- Step 18 `pdf_review`
- Step 19 `review_blocked_patch_loop`
- Step 20 `route_audit`
- Step 21 / 22 terminal gate path through `gate_results_publish_status`

Implemented business subflows:

- `governance_freeze_input_contract_bootstrap`
- `evidence_packaging`
- `artifact_planning`
- `artifact_plan_local_plotting`
- `route_plot_hash_refresh`
- `writeup_inputs_and_bundle_materialization`
- `codex_planner`
- `citation_planning`
- `codex_writer_draft`
- `writer_normalization_hydration`
- `citation_verification_rebalance`
- `content_review_full`
- `content_review_patch_loop`
- `promote`
- `writeup_compile`
- `page_budget_adjustment_loop`
- `render_capture`
- `pdf_review`
- `review_blocked_patch_loop`
- `route_audit`
- `gate_results_publish_status`

### Stable Pre-Writer Semantics

#### Subflow 0: governance freeze

- Governance freeze is now a real business subflow rather than bootstrap scaffolding only.
- Canonical governance payloads are frozen under `paper_stage_v2/inputs/`.
- `paper_stage_v2/bundles/governance_bundle.json` records the frozen governance output hashes.
- Downstream subflows that consume governance are expected to validate both:
  - the canonical governance JSON payloads
  - the governance bundle lineage contract

#### Subflow 1: evidence packaging

- `evidence_packaging` is lineage-bound to the current governance freeze.
- `paper_package_manifest.json`, `paper_package_registry.json`, `paper_package_claim_graph.json`, and the `claim_graph.json` mirror are frozen as first-class evidence-package outputs.
- `paper_stage_v2/bundles/evidence_packaging_bundle.json` records:
  - evidence-package output hashes
  - governance bundle lineage
  - copy-contract status
- A failed evidence copy contract is a fail-closed condition, including standalone Step 5 materialization.

#### Subflow 2: artifact planning

- `artifact_planning` is lineage-bound to both:
  - the current governance freeze
  - the current evidence package
- `paper_package_artifact_plan.json` carries `source_package_sha256` for its package inputs.
- `paper_stage_v2/bundles/artifact_planning_bundle.json` records:
  - governance bundle lineage
  - evidence-package lineage
  - source package hashes
  - artifact-plan output hashes

#### Subflow 4: route plot / hash refresh

- `route_plot_hash_refresh` is the explicit freeze point between visual QA and writeup-input materialization.
- The frozen artifact-set anchor is derived from:
  - `paper_package_artifact_plan.json`
  - `paper_figure_data.json`
  - `artifact_visual_qa.json`
  - `figure_cards/manifest.json`
- `artifact_visual_qa` remains the source of truth for the approved figure/table artifact set.

#### Step 5: writeup inputs and bundle materialization

- Step 5 is now a pure deterministic materialization layer over validated frozen inputs.
- The stable Step 5 input boundary is:
  - `governance_bundle.json`
  - `evidence_packaging_bundle.json`
  - `artifact_planning_bundle.json`
  - `hash_refresh_bundle.json`
  - the canonical governance/package/artifact JSON payloads referenced by those bundles
- `writeup_inputs/manifest.json` and `writeup_inputs_bundle.json` persist direct source paths and source hashes for this boundary.
- `reference_layout_profile.json` is metadata-only from the frozen exemplar profile; it should not depend on local PDF text extraction during Step 5.
- The writer draft bundle must not expose placeholder `paper.md` or plotting review logs as active Step 5 source-of-truth inputs.

#### Step 6: Codex planner

- Step 6 is now a distinct implemented business subflow boundary (`codex_planner`) rather than a planner/writer placeholder seam.
- `paper_stage_v2_planner_output_schema.json` is the raw Codex planner decision schema rather than the final materialized paper-plan contract.
- `paper_plan.json` is validator-backed and records:
  - section budget guidance
  - section execution payloads
  - appendix assignments
  - trimming order
  - explicit `plan_blocked` reasons
- `paper_stage_v2_paper_plan_schema.json` plus the Python paper-plan validator define the final materialized planner contract that downstream subflows consume.
- Planner raw output and normalized planner output are both persisted for auditability; host-side normalization no longer overwrites the raw planner artifact.
- Non-empty `plan_blocked` is now a real gate that prevents Step 8 writer draft generation.

#### Step 7: Citation planning / candidate grounding

- Step 7 is now an explicit implemented business subflow boundary (`citation_planning`) between planner completion and writer draft generation.
- `citation_candidate_set.json` is frozen after planner completion, not before planner.
- `reference_exemplar_profile` and `reference_layout_profile` remain style-only; exemplar references are not promoted into real citation candidates.
- The frozen candidate set is fail-closed on included candidates without resolvable metadata.
- The final `writer_draft_bundle.json` is now materialized from the frozen citation candidate set rather than directly from Step 5 alone.
- `citation_candidate_set.paper_plan_sha256` is now part of the downstream writer fail-closed lineage rather than audit-only metadata.
- Candidate `eligible_section_ids` may now explicitly include `appendix` without being silently remapped to a main-text section.

#### Step 8: Codex writer draft

- Step 8 is now a distinct implemented business subflow boundary (`codex_writer_draft`) downstream of planner completion.
- Writer validation is now anchored to the enriched `paper_plan` contract, especially:
  - `section_execution_plan`
  - `appendix_assignments`
  - main-text summary allowances defined by the plan contract
- Writer grounding now carries section-level `used_citation_ids`, and body-text citations are machine-checked against the frozen candidate set using canonical `[@candidate_id]` markers.
- Non-canonical citation-like prose such as narrative or bracketed author-year references is now fail-closed during Step 8 validation.

#### Step 10: Citation verification / rebalance

- Step 10 is now an explicit implemented business subflow boundary (`citation_verification_rebalance`) between writer normalization and full content review.
- The subflow consumes only the frozen canonical review draft, compact grounding, normalization record, paper plan, and frozen citation candidate set lineage.
- Citation rebalance is now bounded to `add` / `swap` / `reorder` operations inside the frozen candidate set rather than reopening planner or writer source-of-truth seams.
- When bounded rebalance succeeds, the canonical review draft artifacts are rewritten in place and the subflow re-verifies the post-rebalance state before allowing downstream work to continue.
- Blocking Step 10 citation issues now halt downstream content review / promote / publish rather than surviving as advisory-only findings.
- If a later safe content-review repair mutates those same review-draft surfaces and the
  repaired draft passes Step 12, Step 10 lineage must be refreshed against the new
  draft / grounding / normalization-record state before promote can open.

#### Step 12: Content review patch loop

- Step 12 is now a real bounded auto-repair executor over a safe subset of review issues
  rather than a patch-contract-only packaging seam.
- Supported automatic repairs are limited to text-adjacent grounding and citation-owned
  surfaces; unsupported cross-section moves or unsafe semantic edits remain `blocked`
  and materialize a residual patch contract.
- A Step 12 mutation that reaches terminal `pass` now triggers a post-Step-12 citation
  lineage refresh before downstream promote.

#### Step 14: Writeup / compile

- Step 14 is now a real compile boundary over canonical `paper.md`, `promote_record.json`, frozen governance inputs, and the frozen compile bundle.
- The active happy-path backend is the AAAI LaTeX path rather than the diagnostic deterministic backend.
- Compile record lineage is explicit and fail-closed on promote target drift, governance drift, and compile-decision drift.

#### Step 15: Page-budget adjustment loop

- Step 15 is now a real post-compile, pre-render loop rather than a placeholder.
- The loop mutates only `paper.tex` / `paper.pdf` layout-adjacent surfaces and does not reopen `paper.md`.
- Counted main pages now start from the first `Abstract` page and stop before `Limitations`, `References`, or `Appendix`.
- Blank filler pages and title-only / pre-abstract frontmatter pages do not satisfy the main-text page budget.
- `page_budget_record.json` is now the active downstream PDF authority for render/review/publish adjacency rather than a hidden sidecar.

### Current Open Boundary

- The next major open boundary is no longer Step 15 itself; it is the downstream light-review and richer post-PDF repair territory, especially Step 16 and broader long-document pressure coverage.
- Future work should treat Subflows 0-15 as stable contract-bearing seams unless a real bug is found.
- New downstream work should extend from the current active canonical chain:
  `paper.md` -> `compile_record.json` -> `page_budget_record.json` -> render/review/publish seams,
  rather than reopening earlier writer or packaging source-of-truth boundaries.
