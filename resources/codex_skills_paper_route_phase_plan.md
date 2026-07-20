# `codex_skills` Paper Route Phase Plan

## P0

- `phase id`: `P0`
- `phase name`: `Documentation Landing and Handoff Preparation`
- `goal`: Land the final design, dev handoff, phase plan, and live status documents without starting `codex_skills` feature development.
- `allowed scope`:
  - inspect current repository state
  - create or update the four `resources/codex_skills_paper_route_*.md` documents
  - rerun already confirmed paper-route regression tests for documentation evidence
- `forbidden scope`:
  - do not implement `codex_skills` runtime logic
  - do not modify `native` paper behavior
  - do not modify experiment validation logic
- `expected code/doc changes`:
  - create `resources/codex_skills_paper_route_final_design.md`
  - create `resources/codex_skills_paper_route_dev_handoff.md`
  - create `resources/codex_skills_paper_route_phase_plan.md`
  - create `resources/codex_skills_paper_route_status.md`
- `expected outputs`:
  - four landed markdown files
- `tests to run`:
  - `$env:PYTHONPATH='.'; python -m pytest tests\test_discovery_multimodal_only_paper_pipeline.py -q --basetemp=.pytest_tmp_p0_paper_pipeline`
  - `$env:PYTHONPATH='.'; python -m pytest tests\test_multimodal_paper_adapter.py tests\test_multimodal_paper_figures.py tests\test_multimodal_codex_route.py -q --basetemp=.pytest_tmp_p0_paper_route`
- `exit criteria`:
  - all four markdown files exist
  - repository facts in the docs are backed by real code inspection
  - no functional code was changed
  - test commands and results are recorded
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - file paths of the four resources docs
  - exact test commands
  - exact pass/fail results

## P1

- `phase id`: `P1`
- `phase name`: `Route Selection and Route-local Infrastructure`
- `goal`: Implement `paper.multimodal_route_mode = native | codex_skills` cleanly, keep `native` behavior unchanged, and establish isolated route-local workspace and route status scaffolding.
- `allowed scope`:
  - route selection hardening
  - route-local workspace layout
  - route-local status skeleton
  - route dispatch regression tests
- `forbidden scope`:
  - do not implement writer markdown generation
  - do not implement reviewer Codex review loop
  - do not implement final publish gates
- `expected code/doc changes`:
  - update paper route config parsing if needed
  - extend route dispatch and route-local directory setup
  - add or extend route status scaffolding
  - update tests for route selection and isolation
- `expected outputs`:
  - stable `native` / `codex_skills` selection
  - route-local workspace skeleton
  - initial route status artifact contract
- `tests to run`:
  - existing:
    - `tests\test_discovery_multimodal_only_paper_pipeline.py`
    - `tests\test_multimodal_codex_route.py`
  - plus any new phase-specific tests added under `tests\` (`TBD after code changes`)
- `exit criteria`:
  - `native` behavior remains unchanged
  - `codex_skills` route does not accidentally invoke `native` runtime path
  - route-local workspace and status skeleton are created deterministically
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - modified file paths
  - route selection test commands
  - route-local output paths created by tests

## P2

- `phase id`: `P2`
- `phase name`: `Shared Derived Objects and Route Input Snapshot`
- `goal`: Generate or wire the shared derived objects and freeze `route_input_snapshot`.
- `allowed scope`:
  - `figure_cards`
  - `evidence_priority_seed`
  - `citation_candidates`
  - `citation_intent_seed`
  - `review_memory`
  - `route_input_snapshot`
- `forbidden scope`:
  - do not start full markdown draft generation
  - do not start reviewer loop
- `expected code/doc changes`:
  - add schemas and generation logic for shared derived objects
  - add snapshot hash and version recording logic
  - extend tests around package augmentation
- `expected outputs`:
  - shared derived objects
  - route input snapshot with stable hashes
- `tests to run`:
  - existing:
    - `tests\test_multimodal_paper_adapter.py`
    - `tests\test_multimodal_paper_figures.py`
  - plus new phase-specific tests in `tests\` (`TBD after code changes`)
- `exit criteria`:
  - derived objects exist where expected
  - snapshot hash validation passes
  - no existing `native` package tests regress
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - created object paths
  - snapshot example path
  - schema validation or test evidence

## P3

- `phase id`: `P3`
- `phase name`: `Writer Draft Contract`
- `goal`: Implement the writer-side structured contract: `evidence_priority_map`, `claim_policy`, `section_tasks`, `paper_codex.md`, `sentence_manifest`, `section_support_maps`.
- `allowed scope`:
  - writer-only route logic
  - sentence manifest generation
  - support map generation
- `forbidden scope`:
  - do not publish final PDF
  - do not let reviewer modify draft
- `expected code/doc changes`:
  - writer route driver logic
  - markdown and sidecar schemas
  - tests for sentence/support synchronization
- `expected outputs`:
  - six-section markdown draft
  - sentence manifest
  - section support maps
- `tests to run`:
  - existing:
    - `tests\test_multimodal_codex_route.py`
  - plus new phase-specific tests in `tests\` (`TBD after code changes`)
- `exit criteria`:
  - six sections present in correct order
  - sentence manifest synchronized with markdown
  - support maps synchronized with markdown
  - unknown ID count is zero
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - output file paths
  - tests showing no unknown IDs
  - tests showing support-map synchronization

## P4

- `phase id`: `P4`
- `phase name`: `Render and Reviewer`
- `goal`: Render route-local markdown to LaTeX/PDF, generate page images/summaries, and produce reviewer verdict plus structured issue packet.
- `allowed scope`:
  - route-local render path
  - page image/page summary generation
  - reviewer read-only route
  - reviewer issue packet schema
- `forbidden scope`:
  - reviewer must not modify draft
  - do not publish final route PDF yet
- `expected code/doc changes`:
  - render driver
  - reviewer prompt/skill/schema support
  - tests for render gates and reviewer read-only behavior
- `expected outputs`:
  - route-local LaTeX
  - route-local PDF
  - page images
  - page summaries
  - `review_verdict`
  - `review_issue_packet`
- `tests to run`:
  - existing paper-route tests
  - plus new render/reviewer tests in `tests\` (`TBD after code changes`)
- `exit criteria`:
  - render gates pass
  - reviewer outputs structured issue packet
  - reviewer remains read-only
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - render output paths
  - review output paths
  - tests proving reviewer does not modify draft

## P5

- `phase id`: `P5`
- `phase name`: `Patch Loop, Publish Gates, and Fallback`
- `goal`: Implement targeted patch loop, numbered patch-round manifest files with monotonic round allocation and in-place finalization, supervisor publish gates, final route status, route audit, and fallback policy.
- `allowed scope`:
  - writer targeted patching
  - numbered patch-round manifest files with monotonic round allocation and in-place finalization
  - draft/render/publish gates
  - final route status
  - route audit
  - fallback policy
- `forbidden scope`:
  - do not publish `codex_skills` output when blocking issues remain
  - do not let native fallback appear as `codex_skills` success
- `expected code/doc changes`:
  - patch loop implementation
  - numbered patch-round manifest handling
  - supervisor gate runner
  - route status and route audit outputs
  - fallback logic
- `expected outputs`:
  - numbered patch-round manifest files
  - `paper_route_status.json`
  - `route_audit.json`
  - working `fail_closed` and fallback behaviors
- `tests to run`:
  - existing:
    - `tests\test_multimodal_codex_route.py`
  - plus new gate/fallback tests in `tests\` (`TBD after code changes`)
- `exit criteria`:
  - both failure policies are test-covered
  - route audit records gate-level outcomes
  - fallback cannot be mislabeled as `codex_skills` success
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - patch manifest paths
  - route status example
  - route audit example
  - passing failure-policy tests

## P6

- `phase id`: `P6`
- `phase name`: `Offline Comparison and Regression`
- `goal`: Add or reserve an offline comparison tool for `native` vs `codex_skills` without integrating it into online runtime.
- `allowed scope`:
  - offline comparison script or scaffold
  - regression coverage improvements
- `forbidden scope`:
  - do not add online `shadow_compare`
  - do not wire comparison into normal paper-stage runtime
- `expected code/doc changes`:
  - offline evaluation helper or scaffold
  - regression tests/documentation updates if needed
- `expected outputs`:
  - `eval_compare_paper_routes.py` or documented placeholder with explicit `TBD after implementation`
- `tests to run`:
  - route regression suite
  - any offline-tool smoke test if implemented
- `exit criteria`:
  - offline comparison path does not affect normal paper execution
  - regression suite remains green
- `terminal state`: `DONE`
- `evidence required before marking done`:
  - offline tool path or explicit placeholder
  - regression test results

## Status Rule Reminder

Phase status is tracked only in:

- `resources/codex_skills_paper_route_status.md`

The phase plan defines scope and acceptance criteria. It does not itself declare a phase completed.
