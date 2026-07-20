# Paper Pipeline Multimodal-Only Cutover Plan

## Status

This document captures the implementation-ready patch plan for cutting the paper stage over from the legacy `PaperWriterAgent` path to the new multimodal package + writeup pipeline.

This is a **design and handoff document**, not a record of completed implementation.

## Preconditions Confirmed

The cutover is now appropriate because these conditions are already true in the current codebase:

1. Host completed-packaging is thick enough.
   - `shared/final_closure.json`
   - `shared/experiment_materials_handoff.json`
   - normalized `stage_summary_rows`
   - normalized `parameter_rows`
   - normalized `ablation_rows`
2. The six-section writeup path is already wired into the multimodal pipeline.
   - normalized `paper.md`
   - `writeup_inputs/shared_context.json`
   - `writeup_inputs/appendix_support.json`
   - `writeup_inputs/sections/*.json`
   - `perform_writeup()` consumes the new section inputs
3. The new multimodal paper path already prefers structured experiment outputs over ad hoc scraping when valid.

What is **not** yet true is that the default `DiscoveryWorkflow` paper-stage entrypoint has stopped using the legacy writer. That is the point of this cutover.

## Goal

Make the paper stage default to a **multimodal-only** path:

1. do not call the legacy `PaperWriterAgent` chain
2. do not generate the root-level legacy markdown as the main product
3. directly build a multimodal paper package from `experiment_results` and `final_objective_summary`
4. let the package drive writeup and PDF generation

## Non-Goals

- Do not remove legacy code physically in the same patch.
- Do not break the existing `legacy` paper pipeline when explicitly selected.
- Do not reintroduce any path where the paper stage silently falls back to legacy writing when multimodal-only mode fails.

## Files To Read First

- `AGENTS.md`
- `resources/experiment_validation_next_codex_handoff.md`
- `workflows/discovery_loop.py`
- `core/multimodal_paper.py`
- `core/multimodal_writeup/perform_writeup.py`
- `core/settings.py`
- `config.yaml`
- `tests/test_multimodal_paper_adapter.py`
- `tests/test_markdown_hydrate_writeup.py`
- `tests/test_discovery_objective_summary.py`

## Patch Package A: Config And Mode Selection

### Files

- `config.yaml`
- `core/settings.py`

### Changes

Add a paper pipeline mode:

- `paper.pipeline_mode: multimodal_only`

Allowed values:

- `multimodal_only`
- `legacy`

Default:

- `multimodal_only`

### `core/settings.py`

Add:

```python
class PaperConfig:
    ...
    PIPELINE_MODE = _clean_str(_get("paper.pipeline_mode", "multimodal_only")).lower() or "multimodal_only"
    if PIPELINE_MODE not in {"multimodal_only", "legacy"}:
        PIPELINE_MODE = "multimodal_only"
```

### Acceptance

- All call sites can branch on `PaperConfig.PIPELINE_MODE`.
- No implicit fallback from `multimodal_only` to `legacy`.

## Patch Package B: Multimodal Seed Draft Independence

### Files

- `core/multimodal_paper.py`

### Goal

Allow the multimodal path to run without a legacy upstream markdown draft.

### New Functions

Add:

```python
def _build_seed_paper_markdown_from_context(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    final_objective_summary: dict[str, Any],
    key_findings: list[str],
    final_result_summary: dict[str, Any],
    stage_metrics_summary: dict[str, Any],
    stage4_exploration_summary: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
) -> str:
    ...
```

```python
def _resolve_source_markdown_text(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    final_objective_summary: dict[str, Any],
    key_findings: list[str],
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
    stage_summary_rows: list[dict[str, Any]],
    parameter_rows: list[dict[str, Any]],
    ablation_rows: list[dict[str, Any]],
    paper_markdown_path: str | None,
) -> tuple[str, str]:
    ...
```

Return:

- `paper_text`
- `paper_source_mode`

Allowed `paper_source_mode` values:

- `existing_markdown`
- `seed_from_context`

### Signature Changes

Change:

```python
def prepare_multimodal_project(
    *,
    ...
    paper_markdown_path: str | None = None,
    ...
) -> dict[str, Any]:
```

Change:

```python
def prepare_and_run_multimodal_pdf(
    *,
    ...
    paper_markdown_path: str | None = None,
    ...
) -> dict[str, Any]:
```

### Internal Control-Flow Replacement

Current behavior:

1. resolve `paper_path`
2. `paper_text = _read_text(paper_path)`
3. normalize whatever was loaded

Replace with:

1. resolve `final_closure`, `materials_handoff`, `rows`, `key_findings`
2. call `_resolve_source_markdown_text(...)`
3. get `(paper_text, paper_source_mode)`
4. normalize `paper_text`
5. propagate `paper_source_mode` to package outputs and return payload

### Return Payload Changes

Ensure `prepare_multimodal_project()` returns:

- `project_dir`
- `manifest_path`
- `paper_path`
- `figure_names`
- `plot_generation_success`
- `plot_generation_output`
- `paper_source_mode`
- `final_closure_json`
- `experiment_materials_handoff_json`
- `writeup_inputs_manifest_json`

`prepare_and_run_multimodal_pdf()` should merge these fields into its final result.

### Acceptance

- Passing `paper_markdown_path=""` still produces a non-empty six-section `paper.md`.
- The new package is self-contained and does not require the legacy writer to run first.

## Patch Package C: DiscoveryWorkflow Cutover

### Files

- `workflows/discovery_loop.py`

### Goal

Turn paper-stage dispatch into an explicit mode switch:

- `legacy`
- `multimodal_only`

### New Functions

Add:

```python
def _ensure_legacy_paper_components(self) -> None:
    ...
```

```python
def _run_legacy_paper_stage(
    self,
    *,
    checkpoint,
    original_goal: str,
    goal: str,
    final_hypothesis: str,
    resume_exp_id: str,
    final_objective_summary: dict,
    experiment_results: dict,
    debates_context: str,
    math_verification_report: str,
    experiment_validation_context: str,
) -> None:
    ...
```

```python
def _run_multimodal_only_paper_stage(
    self,
    *,
    checkpoint,
    original_goal: str,
    goal: str,
    final_hypothesis: str,
    resume_exp_id: str,
    final_objective_summary: dict,
    experiment_results: dict,
) -> None:
    ...
```

```python
def _run_paper_stage(
    self,
    *,
    checkpoint,
    original_goal: str,
    goal: str,
    final_hypothesis: str,
    resume_exp_id: str,
    final_objective_summary: dict,
    experiment_results: dict,
    debates_context: str,
    math_verification_report: str,
    experiment_validation_context: str,
) -> None:
    ...
```

### Initialization Change

In `DiscoveryWorkflow.__init__`:

Current default behavior instantiates legacy paper components eagerly.

Replace with lazy defaults:

```python
self.writer = None
self.paper_quality_guard = None
```

Then in `_ensure_legacy_paper_components()`:

```python
if self.writer is None:
    self.writer = PaperWriterAgent()
if self.paper_quality_guard is None:
    self.paper_quality_guard = PaperQualityGuard()
```

### Control-Flow Replacement

Current paper-stage branch in `run()` contains a large inline block that:

1. infers hypothesis type
2. writes title
3. writes abstract
4. writes outline
5. writes sections
6. polishes
7. reviews
8. revises
9. formats final markdown
10. saves `final_generated_paper.md`
11. runs multimodal PDF

Replace that entire inline paper-stage block with:

```python
self._run_paper_stage(
    checkpoint=checkpoint,
    original_goal=original_goal,
    goal=goal,
    final_hypothesis=final_hypothesis,
    resume_exp_id=resume_exp_id,
    final_objective_summary=final_objective_summary,
    experiment_results=experiment_results,
    debates_context=debates_context,
    math_verification_report=math_verification_report,
    experiment_validation_context=experiment_validation_context,
)
return
```

Inside `_run_paper_stage(...)`:

```python
if PaperConfig.PIPELINE_MODE == "legacy":
    return self._run_legacy_paper_stage(...)
return self._run_multimodal_only_paper_stage(...)
```

### Multimodal-Only Stage Body

In `_run_multimodal_only_paper_stage(...)`:

1. print a pipeline-mode banner
2. call:

```python
multimodal_result = prepare_and_run_multimodal_pdf(
    goal=goal,
    hypothesis=final_hypothesis,
    domain=self.current_domain,
    experiment_id=resume_exp_id,
    experiment_results=experiment_results if isinstance(experiment_results, dict) else {},
    final_objective_summary=final_objective_summary if isinstance(final_objective_summary, dict) else {},
    paper_markdown_path="",
)
```

3. do not create root-level `final_generated_paper.md`
4. update memory with package-oriented wording
5. write paper checkpoint from multimodal result fields

### Legacy Extraction

Move the current inline legacy block mostly unchanged into `_run_legacy_paper_stage(...)`.

### Acceptance

- In `multimodal_only` mode, terminal logs should not show legacy `✍️ 正在撰写 ...` section-generation lines.
- In `legacy` mode, the old behavior should still be reachable explicitly.

## Patch Package D: Paper Checkpoint And Output Contract

### Files

- `workflows/discovery_loop.py`

### Goal

Make the paper-stage checkpoint point at the package, not the root-level legacy markdown file.

### New Checkpoint Fields

In `multimodal_only` mode, update paper checkpoint payload with:

- `paper_pipeline_mode`
- `paper_path`
- `multimodal_project_dir`
- `multimodal_pdf_path`
- `multimodal_status_path`
- `multimodal_manifest_path`
- `multimodal_final_closure_json`
- `multimodal_experiment_materials_handoff_json`
- `multimodal_writeup_inputs_manifest_json`
- `paper_source_mode`

### Data Source

These values must be taken directly from `multimodal_result`, not re-derived heuristically.

### Memory Message Change

Replace legacy memory wording:

- `Paper stored in final_generated_paper.md`

With package-oriented wording:

- `Paper package stored in <project_dir>; primary markdown at <paper_path>`

### Failure Behavior

In `multimodal_only` mode:

- if package creation succeeds but PDF fails, still write checkpoint
- if multimodal is disabled, fail fast
- do not call legacy writer as a fallback

Recommended explicit failure reason:

- `paper.multimodal_enabled is false while paper.pipeline_mode=multimodal_only`

## Minimal Compatibility Fallback Rules

Only allow fallback **inside** the multimodal pipeline:

1. closure fallback
   - `final_closure(valid)` -> `experiment_materials_handoff(valid)` -> artifact scraping
2. writeup fallback
   - LLM writeup -> deterministic hydration
3. pdf fallback
   - pdf failure keeps package and status files

Do **not** allow:

- `multimodal_only` failure -> implicit legacy paper writer fallback

Legacy remains available only when `paper.pipeline_mode=legacy`.

## Tests To Add Or Update

### New Tests

- `tests/test_discovery_multimodal_only_paper_pipeline.py`
  - `multimodal_only` mode bypasses legacy writer calls
  - checkpoint points to package markdown
  - checkpoint stores package paths
  - `paper_markdown_path=""` path still yields usable package
  - `multimodal_enabled=false` in `multimodal_only` mode fails fast

### Existing Suites To Extend

- `tests/test_multimodal_paper_adapter.py`
  - package can be built with no upstream markdown file
  - `paper_source_mode == "seed_from_context"` when no markdown seed exists

- `tests/test_markdown_hydrate_writeup.py`
  - deterministic path still works for seed-generated markdown

- `tests/test_discovery_objective_summary.py`
  - paper checkpoint propagation remains correct after cutover

## Validation Commands

Use workspace-local basetemp paths:

```powershell
python -m pytest tests\test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex_check\paper_cutover_multimodal
python -m pytest tests\test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex_check\paper_cutover_writeup
python -m pytest tests\test_discovery_multimodal_only_paper_pipeline.py --basetemp .pytest_tmp_codex_check\paper_cutover_workflow
python -m pytest tests\test_discovery_objective_summary.py --basetemp .pytest_tmp_codex_check\paper_cutover_checkpoint
```

## Definition Of Done

The cutover is complete when all of the following are true:

1. `paper.pipeline_mode=multimodal_only` is the default.
2. Paper-stage execution in `DiscoveryWorkflow` does not invoke `PaperWriterAgent`.
3. Paper-stage execution directly produces a multimodal package and attempts PDF generation.
4. Paper checkpoint points to the package markdown, not the repo-root legacy markdown file.
5. No implicit fallback to legacy writing occurs in `multimodal_only` mode.
6. Legacy pipeline remains callable only when explicitly configured.
