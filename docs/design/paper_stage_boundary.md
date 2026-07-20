# Paper Stage Boundary

## Module Goal

This document records only the boundary between Agent Scientist's upstream
workflow and the paper-writing stage. It does not redesign, refactor, clean up,
or delete the multimodal paper generation implementation, especially paper
stage V2.

## Current Scope

In this cleanup pass:

- document how upstream workflow reaches the paper stage
- document what upstream data is passed into the paper stage
- document paper-gate ownership
- mark V2 as no-touch

Out of scope:

- editing `core/paper_stage_v2/`
- editing `core/multimodal_writeup/`
- editing `scripts/multimodal_codex_*`
- editing paper V2 prompts, resources, schemas, or governance docs
- deleting paper or multimodal docs
- refactoring the V2 route

## Entry And Call Chain

Primary call chain:

1. `DiscoveryWorkflow.run()` receives experiment-validation results.
2. The workflow builds:
   - discovery result view
   - final objective summary
   - publication view
   - follow-up experiment plan
3. Paper gate logic checks whether paper entry is allowed.
4. If paper entry is denied, the workflow writes `final_objective_summary.md`,
   updates checkpoint and memory, and returns.
5. If paper entry is allowed and config requests multimodal-only paper
   generation, `DiscoveryWorkflow._run_multimodal_only_paper_stage()` calls
   `prepare_and_run_paper_stage_v2()`.

Main code:

- `workflows/discovery_loop.py::_run_paper_stage()`
- `workflows/discovery_loop.py::_run_multimodal_only_paper_stage()`
- `core/paper_stage_v2/runner.py::prepare_and_run_paper_stage_v2()`

The final path is documented for boundary awareness only. V2 implementation is
not touched by this cleanup.

## Inputs

The paper boundary receives:

- original user goal
- translated or normalized goal
- final selected hypothesis
- domain key and domain metadata
- experiment ID
- experiment results
- final objective summary
- optional resume checkpoint payload
- publication view

`_run_multimodal_only_paper_stage()` normalizes these into
`multimodal_input_results` before calling V2.

## Outputs

Possible paper-stage outcomes include:

- paper package generated
- publish blocked
- upstream rework required
- scaffold-only or failed attempt with status files preserved

The workflow records paper-stage status in findings memory and checkpoint
payloads. It does not let paper-stage output rewrite experiment-validation
stage truth.

## Key Configuration

Relevant `config.yaml` fields:

- `paper.pipeline_mode: multimodal_only`
- `paper.stage_impl: multimodal_v2`
- `paper.stage_v2_enabled: true`
- `paper.stage_v2_output_root: results/paper_multimodal_v2`
- `paper.multimodal_enabled: true`
- `experiment.paper_entry_policy`
- `experiment.paper_gate_mode`

These are recorded here to explain routing. They are not cleanup targets in
this pass.

## Key Prompts And Resources

Paper-stage prompts, skills, route docs, and V2 resources are downstream of
this boundary. They remain no-touch.

Examples of no-touch resources:

- `docs/paper_stage_v2_governance_policy.md`
- `docs/paper_stage_v2_step14_compile_handoff.md`
- `docs/paper_stage_v2_step15_page_budget_handoff.md`
- `docs/paper_stage_vfinal_design.md`
- `docs/multimodal_paper_mainline_baseline.md`
- `resources/codex_skills_paper_route_*`
- `resources/multimodal_paper_*`
- `resources/paper_pipeline_multimodal_only_cutover_plan.md`
- `codex_skills/ai4s-paper-*`

## State And Artifacts

Upstream experiment validation may expose:

- publication view
- final objective summary
- final closure
- stage metrics summary
- artifact path index
- canonical experiment artifact keys

The paper stage may create paper package directories and status files under
configured paper output roots. Those paper artifacts are separate from
experiment-validation canonical artifact keys.

## Success Conditions

The boundary is healthy when:

- paper gate receives host-owned experiment-validation truth
- paper entry is allowed only according to the configured policy and host
  evidence
- V2 receives normalized input instead of scraping stale ad hoc fields first
- paper-stage failures preserve package and status files for inspection
- experiment-validation stage truth remains immutable from the paper side

## Failure Conditions

The boundary is blocked or degraded when:

- publication view denies paper entry
- final objective summary says upstream work needs more evidence
- V2 returns publish-blocked or upstream-rework-required status
- paper package scaffolding fails but status files remain

These failures do not automatically imply the experiment stage failed. They are
paper-entry or paper-packaging outcomes.

## Boundary With Other Modules

- Experiment validation owns scientific stage truth.
- Paper gate owns paper-entry policy.
- Paper V2 owns downstream paper packaging and review loops.
- Paper consumers must not mutate stage-owned canonical artifacts or host phase
  truth.

## Real Code Positions

- `workflows/discovery_loop.py::_run_paper_stage()`
- `workflows/discovery_loop.py::_run_multimodal_only_paper_stage()`
- `workflows/discovery_loop.py::_build_multimodal_paper_input_results()`
- `agents/experiment_coordinator.py::build_publication_view()`
- `core/paper_stage_v2/runner.py::prepare_and_run_paper_stage_v2()`

V2 code positions are listed only to define the boundary. Do not edit them for
this cleanup.

## Related Tests

- `tests/test_discovery_multimodal_only_paper_pipeline.py`
- `tests/test_discovery_paper_layout.py`
- `tests/test_discovery_objective_summary.py`
- `tests/test_paper_stage_v2_runner.py`
- `tests/test_paper_stage_v2_governance.py`
- `tests/test_paper_stage_v2_content_review.py`
- `tests/test_multimodal_codex_paper_route.py`
- `tests/test_multimodal_codex_content_reviewer.py`
- `tests/test_multimodal_paper_adapter.py`

## Known Limits And Next Optimization Points

- Multimodal paper generation V2 is still being brought through and is outside
  this cleanup.
- Existing paper and multimodal docs may include handoff/status language, but
  they are intentionally retained because the user explicitly excluded V2 from
  this cleanup.
- Future paper-stage cleanup should start from the V2 docs and tests, not from
  this boundary document.
