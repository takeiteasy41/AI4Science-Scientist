# Paper Stage V2 Figure Layout and Appendix Handoff

Date: 2026-07-09

## Purpose

This handoff preserves the current state of the `paper_stage_v2` Figure 1 / Figure 2 / appendix work so a fresh Codex session can continue from real code and real generated artifacts instead of reconstructing the full conversation.

The next session must not start coding immediately. It should first read this document, inspect the referenced code and preserved run outputs, then return a file-level modification plan.

## Current User-Facing State

The pipeline can now generate a paper PDF, but three user-facing issues remain:

1. Figure 1 background is not white enough and looks visually abrupt in the paper.
2. Figure 2 (`main_method_overview`) still appears at the top of page 4, not page 3. The user wants to test whether placing the Figure 2 LaTeX block before Methodology improves this.
3. Appendix writing/style needs another pass, using examples under `E:\01_project\ai4s_scientist\Agent_Scientist\references\AAAI2026` as read-only references.

Do not treat these as generic refactor requests. The goal is narrow, evidence-backed paper layout and writing improvement.

## Key Preserved Run

Primary run directory:

`E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337`

Important files:

- `paper.pdf`
- `paper.tex`
- `paper.md`
- `paper_figure_data.json`
- `figure_manifest.json`
- `figure_review.json`
- `artifact_visual_qa.json`
- `figure_cards\manifest.json`
- `paper_stage_v2\render\codex_managed_image_prior_method_limitations_status.json`
- `paper_stage_v2\inputs\codex_managed_image_prior_method_limitations_prompt.txt`
- `figures\prior_method_limitations.png`
- `figures\prior_method_limitations.pdf`
- `figures\main_method_overview.png`
- `figures\main_method_overview.pdf`

The latest inspected `paper.pdf` existed at this path and had a timestamp around `2026-07-09 16:08`.

## Already Landed: Figure 1 / Managed Image Chain

The broad implementation plan is in:

`E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\prior_limitations_figure1_change_plan.md`

Current important landed behavior:

- `prior_method_limitations` is a Codex-managed image figure and is intended to become Figure 1.
- `main_method_overview` remains the method overview artifact and should become Figure 2 by LaTeX ordering.
- Artifact identity, scientific section, LaTeX placement anchor, reader-facing number, and asset lifecycle are separated.
- `prior_method_limitations` is scientifically tied to Introduction.
- `main_method_overview.allowed_locations` remains Methodology; do not move its scientific ownership just to chase float placement.
- The managed image lifecycle now covers prompt/status/output paths, image generation, VLM review, retry, figure cards, artifact visual QA, package registration, writeup freeze, and compile.
- Stable references such as `Figure~\ref{fig:...}` are preserved during Markdown-to-LaTeX conversion.
- Deterministic writer/canonicalizer hard-coded `Figure 1` / `Table 1` sources were cleaned up in the earlier work.
- Host fallback planner assigns main visuals by `allowed_locations` / `section_key`, so `prior_method_limitations` goes to Introduction and `main_method_overview` to Methodology.

## Recent Fixes Before This Handoff

### 1. Figure 1 Prompt and VLM Rules

File:

`E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\plotting.py`

Current Figure 1 prompt direction:

- 1:1 square schematic.
- First-page right-column top placement target.
- No visible title/headline/caption/Figure label/legend.
- At most three visible labels.
- One integrated composition rather than separate boxed panels or a workflow.
- AI4S-generic pipeline behavior: the prompt must not hard-code protein, molecules, cells, lab equipment, or any domain object as required content.
- Domain visual cues are allowed only when inferred from the current run's `paper_title`, `domain`, `caption_intent`, or brief.

This distinction matters: the current task is protein-structure-related, so a generated Figure 1 may reasonably contain protein-structure visual cues if inferred from the run brief. What is not acceptable is hard-coding protein-related content into a generic co-scientist prompt.

### 2. Prior Figure Image Size Candidates

`prior_method_limitations` image generation now uses explicit square pixel candidates only. Symbolic `1:1` and `auto` were removed for this figure because provider attempts using `auto` had failed and overwritten useful diagnostics.

### 3. API Load Fallback

A later run failed because the image API backend reported:

`method_figure_image_async_task_failed:failed:excessive_system_load`

The run had no `prior_method_limitations` PNG, so `artifact_visual_qa` correctly blocked `prior_method_limitations`.

Fix landed in:

`E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\plotting.py`

Relevant new behavior:

- API remains the primary path.
- If `prior_method_limitations` fails from transient backend load or availability issues, a local deterministic fallback is generated.
- The fallback is a 1024x1024 square PNG with no title and no legend.
- It uses only three labels: `Evidence`, `Uncertainty`, `Context`.
- It is AI4S-generic and does not hard-code protein or any other domain.
- It writes `figures\prior_method_limitations.png` and a PDF sidecar.
- It does not reuse `main_method_overview` method-specific fallback.
- It still goes through VLM review and deterministic QA. The fallback is not an automatic approval path.

Relevant functions:

- `_render_local_prior_limitations_png_with_pil`
- `_managed_image_backend_failure_allows_local_fallback`
- `_finalize_local_prior_limitations_image_attempt`
- `_invoke_codex_managed_image_figure_once`

## Current Compile Placement State

File:

`E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\compile.py`

Current placement map at the time of this handoff:

```python
COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID = {
    "prior_method_limitations": {
        "target_section": "introduction",
        "insertion": "after_first_paragraph",
    },
    COMPILE_MAIN_METHOD_FIGURE_ID: {
        "target_section": "related_work",
        "insertion": "append",
    },
}
```

This means Figure 2 is currently queued after Related Work, not immediately before Methodology. The user reports Figure 2 still lands on page 4. The next session should inspect `paper.tex` and consider whether a `before_section` insertion before the `\section{Methodology}` source is needed. Do not assume changing `target_section` alone is enough.

Relevant compile functions:

- `_figure_asset_latex_placement`
- `_placed_figure_asset_latex`
- `_section_latex_with_visuals`
- `_build_template_tex_source`
- `_build_basic_article_tex_source`

Important constraint:

- Do not change `main_method_overview.allowed_locations` away from Methodology.
- If adding true `before_section`, update both template assembly paths and tests. Do not add a placement enum that is ignored by one assembly path.

## Light Review and Page Budget Context

`light_content_review.py` was adjusted earlier so visual placement drift checks can use the compile-only LaTeX anchor while scientific section ownership remains separate.

Relevant function:

- `_visual_latex_anchor_section`

`page_budget.py` has logic around limitations boundary and page compression. It should not be used solely to move Figure 2. Only touch it if real page-count or limitations-boundary evidence shows a page-budget bug.

## Appendix Context

The user now wants Appendix writing adjusted by looking at AAAI example papers:

`E:\01_project\ai4s_scientist\Agent_Scientist\references\AAAI2026`

Treat this directory as read-only reference material. Do not blindly copy text. Sample a few PDFs or sources to infer appendix conventions such as:

- whether the appendix is titled `Appendix`, `Supplementary Material`, or lettered sections;
- how appendix tables/figures are introduced;
- how much prose is used before appendix artifacts;
- how references and appendix ordering are handled;
- whether appendix content is compact, evidence-oriented, or narrative.

Likely code areas:

- `core\paper_stage_v2\codex_draft.py`
  - appendix planner/writer fallback text
  - appendix packet handling
  - deterministic appendix canonicalization helpers
- `core\paper_stage_v2\compile.py`
  - appendix section rendering and LaTeX output
- tests in `tests\test_paper_stage_v2_runner.py`

Do not expand into a new appendix framework unless the real code requires it. Prefer modifying existing prompts/helpers and tests.

## Tests Recently Run

Recent focused tests that passed:

```powershell
$env:PYTHONPATH='.'
pytest tests/test_scientific_plotting.py -k "prior_method_limitations_backend_load_uses_local_fallback or prior_method_limitations_prompt_disallows_visible_title or prior_method_limitations_prompt_requests_square_aaai_schematic or prior_method_limitations_vlm_prompt_allows_grounded_domain_cues_only or prior_method_limitations_uses_square_size_candidates" -q
```

Result: `5 passed`

```powershell
$env:PYTHONPATH='.'
pytest tests/test_scientific_plotting.py -k "managed_image_prior_limitations_vlm_skipped_generated_asset_blocks_qa or managed_image_prior_limitations_transient_vlm_backend_deferred_not_qa_blocking or figure_cards_and_visual_qa_include_prior_method_limitations or managed_image_prior_limitations_vlm_block_replaces_review_row" -q
```

Result: `4 passed`

```powershell
$env:PYTHONPATH='.'
pytest tests/test_scientific_plotting.py -k "codex_managed_image_figures or render_default_package_figures_registers_codex_managed or codex_managed_image_figure_ids_do_not_duplicate_local_specs or managed_image_prior_limitations_paths_are_isolated_from_main_method" -q
```

Result: `5 passed`

```powershell
$env:PYTHONPATH='.'
pytest tests/test_paper_stage_v2_runner.py -k "writeup_input_freeze_includes_two_codex_managed_image_figures" -q
```

Result: `1 passed`

## Suggested Skills

- `diagnose`: use for the Figure 1 background, Figure 2 placement, and Appendix issues because each should be grounded in real artifacts and narrow repros.
- `pdf:pdf`: use if rendering or inspecting PDF pages and figure placement.
- `ml-paper-writing`: use only for paper/appendix convention reasoning after inspecting the local AAAI examples.

## Next Session Rules

The next session should:

1. Read this document first.
2. Inspect the current `paper.pdf`, `paper.tex`, `paper.md`, and relevant JSON artifacts from the preserved run.
3. Sample the AAAI2026 references read-only before changing Appendix logic.
4. Produce a file-level modification plan first.
5. Do not start editing until the plan is accepted by the current task instruction.

Keep the change narrow. Do not introduce a new figure manager, appendix framework, page-budget gate, or global rewrite.
