# Multimodal Paper Figure Refactor Handoff

## Status

- Last updated: 2026-05-03
- Scope: multimodal paper package figure generation and PDF figure insertion
- Current phase: Batch 4 completed; refactor closed out
- Verified code state:
  - `core/scientific_plotting/` now exists with repository-local skeleton modules: `__init__.py`, `schema.py`, `style_registry.py`, `planner.py`, `renderer.py`, `validators.py`, and `package_entry.py`
  - `core/multimodal_paper.py::_auto_plot_script_text()` now generates a thin `auto_plot_aggregator.py` launcher that calls `core.scientific_plotting.package_entry.render_default_package_figures(...)`
  - `_run_local_plot_aggregator(...)` now exports `PYTHONPATH` with `REPO_ROOT` so package-local launchers can import repository code when the package output directory is outside the repo root
  - `prepare_multimodal_project()` now writes both `plot_source_metrics.json` and `paper_figure_data.json`
  - `core/scientific_plotting/package_entry.py` now renders planned paper figures, preserves legacy debug-plot rendering, and writes `figure_manifest.json`
  - `figure_manifest.json` now separates `main_figure_names` and `appendix_figure_names`
  - `prepare_multimodal_project()` now prefers manifest-derived validated figure names over raw `figures/*.png` glob output for paper-facing figure truth
  - when `figure_manifest.json` exists but contains no validated paper-facing figures, `prepare_multimodal_project()` now keeps paper-facing `figure_names` empty and marks plot generation unsuccessful instead of silently promoting legacy debug figures
  - `section_inputs/sections/experiments.json` now forwards only validated `main_figure_names` into `figure_refs`
  - ablation/baseline `plot_analyses` payloads no longer hardcode `baseline_focus_overview.png`; they now point at the new main paper figures via `figure_id` plus the new filename
  - the current local Python environment does not provide `matplotlib`; the repository renderer now falls back to Pillow-based local PNG rendering so Batch 2 tests can execute in the real repo environment
  - the intended project environment is `pytorch_py3.11.9`; in this sandbox `conda run` is unstable, so Batch 3 and Batch 4 validation used `E:\miniconda3\envs\pytorch_py3.11.9\python.exe` directly
  - `prepare_multimodal_project()` no longer uses `_write_placeholder_figures(...)` as a main-paper success path when local plotting fails
  - `core/multimodal_writeup/perform_writeup.py` now inserts experiments figures from section-level `figure_refs` with a generic helper instead of special-casing only `numeric_metric_overview.png`
  - the normal LLM writeup path now passes real `section_inputs` through to deterministic LaTeX hydration, so validated experiments figure refs are respected outside `no_writing=True`
  - `figure_id` is currently retained as payload metadata alongside filenames; the active downstream consumer path still uses manifest-derived filenames and section-level `figure_refs`
  - `tests/test_scientific_plotting.py` now exists
  - `tests/test_multimodal_paper_figures.py` now exists
  - `tests/test_markdown_hydrate_writeup.py` now verifies section-driven experiments figure insertion

This document is the source-of-truth handoff for the figure refactor. Future Codex runs should update this file in place instead of writing parallel handoff notes.

## Completed So Far

### Batch 1

- Status: completed
- Completed work:
  - added the initial `core/scientific_plotting/` package skeleton
  - moved the legacy local plotting behavior out of the generated script and into repository-owned plotting code
  - replaced the generated `auto_plot_aggregator.py` body with a thin launcher
  - kept the current `plot_source_metrics.json -> figures/*.png` behavior intact so existing package tests still pass during the refactor transition
  - preserved placeholder fallback behavior for now; placeholder retirement has not started
- Verification:
  - `python -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp/figure_refactor_batch1`
    - result: blocked by existing workspace permission issue before tests executed
    - detail: `PermissionError: [WinError 5] 拒绝访问。: 'E:\\01_project\\ai4s_scientist\\Agent_Scientist - 副本\\.pytest_tmp\\figure_refactor_batch1'`
  - `python -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/figure_refactor_batch1`
    - result: passed
    - detail: `14 passed in 8.45s`
- Current next step:
  - start Batch 2 by introducing `paper_figure_data.json`, planner-driven figure specs, and `figure_manifest.json`
  - add or update the concrete Batch 2 tests in the current repo before relying on the handoff's originally suggested test filenames

### Batch 2

- Status: completed
- Completed work:
  - added `paper_figure_data.json` export in `prepare_multimodal_project()`
  - added minimal repository-owned paper figure builders for `variant_metric_rows`, `ablation_effect_rows`, and `training_curve_rows`
  - implemented planner-driven figure specs for:
    - `main_tm_delta_comparison.png`
    - `main_ablation_effects.png`
    - `appendix_training_loss.png`
  - implemented `figure_manifest.json` writing with separate `main_figure_names`, `appendix_figure_names`, `blocked_figures`, and `render_log`
  - preserved legacy `plot_source_metrics.json` debug-figure rendering so existing multimodal package tests continue to pass during the transition
  - added a repository-local fallback renderer path for environments without `matplotlib`, using Pillow to keep deterministic PNG generation available in the current repo environment
  - added concrete Batch 2 tests:
    - `tests/test_scientific_plotting.py`
    - `tests/test_multimodal_paper_figures.py`
- Verification:
  - `python -m pytest tests/test_scientific_plotting.py --basetemp .pytest_tmp_codex/figure_refactor_batch2`
    - result: passed
    - detail: `1 passed in 0.32s`
  - `python -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp_codex/figure_refactor_batch2_pkg`
    - result: passed
    - detail: `1 passed in 1.71s`
  - `python -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/figure_refactor_batch2_adapter`
    - result: passed
    - detail: `14 passed in 9.88s`
- Current next step:
  - start Batch 3 by reading `figure_manifest.json` back into the package assembly flow
  - forward only validated `main_figure_names` into section-level `figure_refs`
  - replace hardcoded `baseline_focus_overview.png` analysis references with new figure ids or validated main-paper filenames

### Batch 3

- Status: completed
- Completed work:
  - changed package wiring so manifest-derived validated figure names are the paper-facing source of truth when available, instead of relying only on `figures/*.png` globbing
  - changed `experiments` section input generation to forward only validated `main_figure_names` into `figure_refs`
  - prevented appendix-only and legacy debug figures from entering `experiments.figure_refs`
  - replaced hardcoded `baseline_focus_overview.png` ablation/baseline analysis references with:
    - `figure_id: main_ablation_effects` / `figure: main_ablation_effects.png`
    - `figure_id: main_tm_delta_comparison` / `figure: main_tm_delta_comparison.png`
  - added Batch 3 test coverage to verify:
    - manifest-derived main figures are the only paper-facing experiment figure refs
    - legacy `baseline_focus_overview.png` no longer appears in ablation payloads
- Verification:
  - `conda run -n pytorch_py3.11.9 ...`
    - result: blocked by conda runtime instability in the current sandbox
    - detail: `conda run` hit conda-side encoding/temp-file failures before repository tests could be trusted
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_figures.py -k "figure_refs or manifest" --basetemp .pytest_tmp_codex/figure_refactor_batch3`
    - result: passed
    - detail: `2 passed in 5.34s`
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/figure_refactor_batch3_adapter`
    - result: passed
    - detail: `14 passed in 20.89s`
- Current next step:
  - start Batch 4 by replacing the hardcoded `numeric_metric_overview.png` writeup insertion path in `perform_writeup.py`
  - retire `_write_placeholder_figures(...)` as a main-paper success path
  - make final LaTeX figure insertion fully section-driven from validated `figure_refs`

### Batch 4

- Status: completed
- Completed work:
  - replaced the experiments-section hardcoded `numeric_metric_overview.png` LaTeX insertion path with a generic `_render_experiments_figures_latex(...)` helper in `perform_writeup.py`
  - made deterministic markdown-to-LaTeX hydration use section-level `figure_refs` first, with a small generic fallback for direct legacy calls
  - limited experiments figure insertion to up to 2 non-appendix figures and kept appendix-only figures out of main-paper experiments insertion
  - removed `_write_placeholder_figures(...)` as a main-paper success path in `prepare_multimodal_project()`
  - added Batch 4 coverage to verify:
    - section-driven experiments figure insertion uses validated main-paper filenames
    - plotting failure no longer silently succeeds by generating placeholder main-paper figures
- Verification:
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp_codex/figure_refactor_batch4`
    - result: passed
    - detail: `11 passed in 11.71s`
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py -k "placeholder or exports_local_package" --basetemp .pytest_tmp_codex/figure_refactor_batch4_pkg`
    - result: passed
    - detail: `2 passed, 13 deselected in 2.24s`
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp_codex/figure_refactor_batch4_figures`
    - result: passed
    - detail: `2 passed in 4.99s`
  - `E:\miniconda3\envs\pytorch_py3.11.9\python.exe -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp_codex/figure_refactor_batch4_adapter`
    - result: passed
    - detail: `15 passed in 20.94s`
- Current next step:
  - closed out: the multimodal paper figure refactor now satisfies the stated done definition in this handoff

## Goal

Upgrade the current multimodal paper figure path from a debug-oriented local plot script into a small, repository-owned scientific plotting subsystem that:

1. uses structured paper-facing figure data
2. renders publication-style figures with deterministic templates
3. blocks placeholder and internal-debug figures from the main paper
4. inserts only validated main-paper figures into the LaTeX writeup

## Non-Goals

- Do not redesign the entire paper pipeline.
- Do not introduce a new external runtime dependency on Codex skills.
- Do not replace `plot_source_metrics.json`; keep it as a debug/context export.
- Do not add a large framework or manager layer when a few focused helpers inside current modules are enough.

## Refactor Constraints

The implementation should stay close to the current code:

- Prefer modifying existing functions over inventing a new top-level pipeline.
- Keep `prepare_multimodal_project()` as the package assembly entrypoint.
- Keep `_run_local_plot_aggregator()` as the execution boundary for local figure generation.
- Keep the generated `results/.../auto_plot_aggregator.py` file as a thin package-local launcher only.
- Keep `core/multimodal_writeup/perform_writeup.py` as the LaTeX hydration and PDF compilation entrypoint.

The intended shape is:

1. `core/multimodal_paper.py` exports both debug plot context and paper figure data
2. a new `core/scientific_plotting/` package plans, validates, and renders figures
3. the generated `auto_plot_aggregator.py` only calls into that package
4. `perform_writeup.py` inserts figure LaTeX from section-level `figure_refs`, not from a hardcoded legacy filename

## Historical Baseline

### Historical plotting chain

Current main path inside `core/multimodal_paper.py`:

1. `_build_plot_source_payload(...)`
2. write `plot_source_metrics.json`
3. generate `auto_plot_aggregator.py` from `_auto_plot_script_text()`
4. run `_run_local_plot_aggregator(project_dir)`
5. glob `figures/*.png`
6. if empty, call `_write_placeholder_figures(...)`
7. pass all `figure_names` into section input generation

### Historical problems addressed by the refactor

Observed code and artifact problems:

- `numeric_metric_overview.png` mixes incompatible metric scales on one axis
- `baseline_focus_overview.png` can degrade into a placeholder figure
- `key_result_table.png` is a visualized artifact dump, not a scientific figure
- `artifact_runtime_summary.png` leaks internal status and local paths and should never appear in the main paper
- `perform_writeup.py` inserts `numeric_metric_overview.png` by filename instead of using section-driven figure references
- several `plot_analyses` payloads in `core/multimodal_paper.py` hardcode `baseline_focus_overview.png`

### Relevant existing functions

`core/multimodal_paper.py`

- `_build_plot_source_payload(...)`
- `_auto_plot_script_text()`
- `_run_local_plot_aggregator(...)`
- `_write_placeholder_figures(...)`
- `_build_section_input_payloads(...)`
- `prepare_multimodal_project(...)`

`core/multimodal_writeup/perform_writeup.py`

- `hydrate_neurips_template_from_markdown(...)`
- `_collect_plot_descriptions_for_section(...)`
- `perform_writeup(...)`

## Target Minimal Design

Add a small plotting subsystem:

- `core/scientific_plotting/schema.py`
- `core/scientific_plotting/style_registry.py`
- `core/scientific_plotting/planner.py`
- `core/scientific_plotting/renderer.py`
- `core/scientific_plotting/validators.py`
- `core/scientific_plotting/package_entry.py`

Responsibilities:

- `core/multimodal_paper.py`:
  - prepares `paper_figure_data.json`
  - generates a thin `auto_plot_aggregator.py`
  - loads `figure_manifest.json`
  - forwards only validated main-paper figure names to section refs
- `core/scientific_plotting/*`:
  - plans figure specs from package-local structured data
  - renders figure PNGs with repository-owned matplotlib templates
  - blocks invalid figures
  - writes `figure_manifest.json`
- `perform_writeup.py`:
  - inserts figures from `figure_refs` or figure manifest, not from a legacy filename special case

## Template Source

The visual styles should be copied into repo code, not invoked dynamically from a skill.

Recommended styles to internalize from the local `plot-from-data` skill:

- `bar_grouped_hatch`
- `bar_paired_delta`
- `line_loss_with_inset`

The style source is a design reference only. Runtime code should live entirely in this repository.

## New Structured Figure Data

Add a new package artifact:

- `paper_figure_data.json`

Keep `plot_source_metrics.json` for debug and context, but do not use it as the primary plotting contract anymore.

Suggested top-level keys:

- `schema_version`
- `paper_title`
- `domain`
- `main_figure_specs`
- `appendix_figure_specs`
- `variant_metric_rows`
- `ablation_effect_rows`
- `training_curve_rows`

## File-Level Patch Plan

### 1. Modify `core/multimodal_paper.py`

#### Replace `_auto_plot_script_text()`

Current state:

- embeds all plotting logic as a long Python string

Target state:

- generate a thin launcher only

Target content:

```python
def _auto_plot_script_text() -> str:
    return """from pathlib import Path

from core.scientific_plotting.package_entry import render_default_package_figures


if __name__ == "__main__":
    render_default_package_figures(Path(__file__).resolve().parent)
"""
```

#### Add new figure-data builders

New helper functions to add near the existing plot payload helpers:

```python
def _build_variant_metric_rows(
    *,
    final_result_summary: dict[str, Any],
    stage4_exploration_summary: dict[str, Any],
    ablation_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    ...


def _build_ablation_effect_rows(
    *,
    ablation_rows: list[dict[str, Any]],
    ablation_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    ...


def _build_training_curve_rows(
    *,
    stage_metrics_summary: dict[str, Any],
    final_result_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    ...


def _build_paper_figure_data_payload(
    *,
    shared_context: dict[str, Any],
    closure_context: dict[str, Any],
    materials_context: dict[str, Any],
    artifact_paths: dict[str, str],
) -> dict[str, Any]:
    ...


def _load_figure_manifest(project_dir: Path) -> dict[str, Any]:
    ...
```

#### Change package assembly flow inside `prepare_multimodal_project()`

Required changes:

1. keep writing `plot_source_metrics.json`
2. additionally write `paper_figure_data.json`
3. generate thin `auto_plot_aggregator.py`
4. call `_run_local_plot_aggregator(project_dir)`
5. read `figure_manifest.json`
6. derive:
   - `main_figure_names`
   - `appendix_figure_names`
   - `figure_names = main + appendix`
7. stop using placeholder fallback as a success path

Preferred behavior:

- if plotting fails, persist status and manifest if available
- do not silently create placeholder paper figures for main-text use

#### Remove main-paper dependence on placeholder figures

Current helper to phase out:

- `_write_placeholder_figures(...)`

Preferred end state:

- no placeholder figure should be referenced by `figure_refs`
- if data are insufficient for a planned figure, it should be blocked and recorded in `figure_manifest.json`

#### Restrict `figure_refs`

Current behavior in `_build_section_input_payloads(...)`:

- `experiments` gets `figure_refs = list(figure_names)`

Target behavior:

- `experiments` gets only `main_figure_names`

#### Remove hardcoded legacy figure names in plot analyses

Current hardcoded references that must be updated:

- `baseline_focus_overview.png` in ablation/baseline comparison payloads

Preferred change:

- use new figure filenames or, better, switch to a `figure_id` field

Example:

```python
"plot_analyses": [
    {
        "figure_id": "main_ablation_effects",
        "purpose": "Controlled component-effect comparison."
    }
]
```

### 2. Modify generated `results/.../auto_plot_aggregator.py`

Important:

- this file is an artifact snapshot, not a maintained source file
- the real source of truth is `core/multimodal_paper.py::_auto_plot_script_text()`

Expected generated content:

```python
from pathlib import Path

from core.scientific_plotting.package_entry import render_default_package_figures


if __name__ == "__main__":
    render_default_package_figures(Path(__file__).resolve().parent)
```

### 3. Add `core/scientific_plotting/__init__.py`

Expected exports:

```python
from core.scientific_plotting.package_entry import render_default_package_figures
```

### 4. Add `core/scientific_plotting/schema.py`

Add minimal dataclasses:

```python
from dataclasses import dataclass, field
from typing import Any


@dataclass
class FigureSpec:
    figure_id: str
    filename: str
    style: str
    role: str
    section_key: str
    title: str
    payload: dict[str, Any]
    caption_stub: str = ""


@dataclass
class BlockedFigure:
    figure_id: str
    reason: str


@dataclass
class FigureManifest:
    schema_version: str
    main_figure_names: list[str] = field(default_factory=list)
    appendix_figure_names: list[str] = field(default_factory=list)
    blocked_figures: list[BlockedFigure] = field(default_factory=list)
    render_log: list[dict[str, Any]] = field(default_factory=list)
```

### 5. Add `core/scientific_plotting/style_registry.py`

Internalize only a few stable templates.

Function signatures:

```python
def get_style_config(style_name: str) -> dict[str, Any]:
    ...


def list_supported_styles() -> list[str]:
    ...
```

Must support:

- `bar_grouped_hatch`
- `bar_paired_delta`
- `line_loss_with_inset`

### 6. Add `core/scientific_plotting/planner.py`

Function signatures:

```python
def build_default_figure_specs(bundle: dict[str, Any]) -> list[FigureSpec]:
    ...


def _plan_main_tm_delta_comparison(bundle: dict[str, Any]) -> FigureSpec | None:
    ...


def _plan_main_ablation_effects(bundle: dict[str, Any]) -> FigureSpec | None:
    ...


def _plan_appendix_training_loss(bundle: dict[str, Any]) -> FigureSpec | None:
    ...
```

Preferred initial filenames:

- `main_tm_delta_comparison.png`
- `main_ablation_effects.png`
- `appendix_training_loss.png`

No placeholder behavior:

- return `None` when the required data contract is missing

### 7. Add `core/scientific_plotting/validators.py`

Function signatures:

```python
def validate_figure_spec(spec: FigureSpec) -> list[str]:
    ...


def validate_rendered_figure(path: Path, spec: FigureSpec) -> list[str]:
    ...


def _contains_internal_debug_text(value: str) -> bool:
    ...


def _validate_axis_unit_consistency(spec: FigureSpec) -> list[str]:
    ...
```

Validator should block:

- placeholder-style specs
- internal debug text
- path leakage
- mixed-axis scientific nonsense
- too-little data for a meaningful figure

Strings that should be treated as red flags:

- `artifact_root`
- `recommended_next_action`
- `/workspace/project`
- `proceed_to_paper_generation`
- `No baseline/model metric pairs were detected`
- `No numeric metrics were exported`

### 8. Add `core/scientific_plotting/renderer.py`

Function signatures:

```python
def render_figure(spec: FigureSpec, output_dir: Path) -> Path:
    ...


def _render_bar_grouped_hatch(spec: FigureSpec, output_path: Path) -> None:
    ...


def _render_bar_paired_delta(spec: FigureSpec, output_path: Path) -> None:
    ...


def _render_line_loss_with_inset(spec: FigureSpec, output_path: Path) -> None:
    ...
```

Notes:

- implement repository-owned matplotlib code
- borrow style ideas from the skill templates, but rewrite inputs to consume `FigureSpec.payload`

### 9. Add `core/scientific_plotting/package_entry.py`

Function signatures:

```python
def render_default_package_figures(project_dir: Path) -> FigureManifest:
    ...


def _load_figure_bundle(project_dir: Path) -> dict[str, Any]:
    ...


def _write_manifest(project_dir: Path, manifest: FigureManifest) -> Path:
    ...
```

Expected outputs:

- `figures/*.png`
- `figure_manifest.json`

### 10. Modify `core/multimodal_writeup/perform_writeup.py`

Required because the current figure insertion is hardcoded.

Current behavior:

- `hydrate_neurips_template_from_markdown(...)` injects only `numeric_metric_overview.png` when present

Target behavior:

- inject figure LaTeX using section-level `figure_refs`
- use only validated main-paper figure names

New helper to add:

```python
def _render_experiments_figures_latex(
    figure_refs: list[str],
    plot_names: list[str],
) -> str:
    ...
```

Preferred first-step behavior:

- insert up to 2 main figures for Experiments
- skip appendix-only figures here

## Implementation Batches

### Batch 1: plotting subsystem skeleton and thin launcher

Status: completed

Scope:

- add `core/scientific_plotting/` files
- replace `_auto_plot_script_text()` with a thin launcher
- no placeholder removal yet

Must verify:

- imports resolve
- generated `auto_plot_aggregator.py` runs without syntax errors

Suggested verification:

```powershell
python -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp/figure_refactor_batch1
```

Completion rule:

- only mark completed after tests run and pass

### Batch 2: figure data contract and renderer

Status: completed

Scope:

- add `paper_figure_data.json`
- implement planner and renderer
- write `figure_manifest.json`

Must verify:

- package build writes both `plot_source_metrics.json` and `paper_figure_data.json`
- renderer outputs the planned PNG files
- manifest separates main vs appendix figure names

Suggested verification:

```powershell
python -m pytest tests/test_scientific_plotting.py --basetemp .pytest_tmp/figure_refactor_batch2
python -m pytest tests/test_multimodal_paper_figures.py --basetemp .pytest_tmp/figure_refactor_batch2_pkg
```

### Batch 3: wire figure manifest into package and section refs

Status: completed

Scope:

- stop glob-only figure selection as the main truth
- forward only `main_figure_names` into `figure_refs`
- replace hardcoded `baseline_focus_overview.png` references

Must verify:

- `section_inputs/sections/experiments.json` only references validated main-paper figure names
- no placeholder/runtime figure enters `figure_refs`

Suggested verification:

```powershell
python -m pytest tests/test_multimodal_paper_figures.py -k "figure_refs or manifest" --basetemp .pytest_tmp/figure_refactor_batch3
```

### Batch 4: writeup insertion and placeholder retirement

Status: completed

Scope:

- replace hardcoded `numeric_metric_overview.png` insertion in `perform_writeup.py`
- remove `_write_placeholder_figures(...)` as a main-paper success path
- ensure main-paper figure insertion is section-driven

Must verify:

- final LaTeX contains new main figure filenames when present
- no placeholder main-paper figure survives

Suggested verification:

```powershell
python -m pytest tests/test_markdown_hydrate_writeup.py --basetemp .pytest_tmp/figure_refactor_batch4
python -m pytest tests/test_multimodal_paper_adapter.py --basetemp .pytest_tmp/figure_refactor_batch4_pkg
```

## Done Definition

The figure refactor is done only when all of the following are true:

- `core/scientific_plotting/` is the single plotting source of truth
- generated `auto_plot_aggregator.py` is only a thin launcher
- `paper_figure_data.json` exists and drives planning
- `figure_manifest.json` exists and distinguishes main vs appendix figures
- placeholder and runtime-debug figures are not referenced by main-paper `figure_refs`
- `perform_writeup.py` no longer special-cases only `numeric_metric_overview.png`
- tests for planner, renderer, package wiring, and writeup insertion pass

## Update Rules For Future Codex Runs

When updating this document:

1. do not mark a batch `completed` unless code exists and verification was actually run
2. if a batch started but verification failed, mark it `blocked`, not `completed`
3. if the current batch is still `planned` or `blocked`, do not invent downstream implementation progress
4. only write `Next step` items that are directly implied by the current real repository state
5. if the refactor is complete, replace future-looking tasks with a closed-out summary instead of hallucinating further work

Allowed status values:

- `planned`
- `in_progress`
- `completed`
- `blocked`
- `abandoned`

## Current Next Step

Closed out:

- the multimodal paper figure refactor is complete against the scope and done definition in this handoff
- future follow-up should be treated as ordinary maintenance or quality improvements, not as unfinished work from this refactor batch plan
