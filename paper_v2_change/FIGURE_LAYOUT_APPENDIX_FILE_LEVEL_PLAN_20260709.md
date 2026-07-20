# Figure Layout and Appendix File-Level Plan

Date: 2026-07-09

Scope: `paper_stage_v2` Figure 1 background, Figure 2 LaTeX placement semantics, and Appendix prose/layout optimization.

Status: proposed plan only. This document records the revised file-level modification plan for later review and implementation. It does not record any code changes.

## Read-First Evidence Used

Primary handoff and plan files:

- `E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\NEXT_HANDOFF_FIGURE_LAYOUT_APPENDIX_20260709.md`
- `E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\prior_limitations_figure1_change_plan.md`

Preserved run:

- `E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337`

Important preserved artifacts inspected:

- `paper.pdf`
- `paper.tex`
- `paper.md`
- `paper_figure_data.json`
- `figure_review.json`
- `artifact_visual_qa.json`
- `figure_cards\manifest.json`
- `figures\prior_method_limitations.png`
- `figures\_paper_stage_v2_crops\prior_method_limitations_c1553ab892bf_3_79_1254_1114.png`
- `figures\main_method_overview.png`
- `paper_stage_v2\inputs\codex_managed_image_prior_method_limitations_prompt.txt`
- `paper_stage_v2\render\codex_managed_image_prior_method_limitations_status.json`

Relevant code inspected:

- `core\paper_stage_v2\plotting.py`
- `core\paper_stage_v2\compile.py`
- `core\paper_stage_v2\codex_draft.py`
- `core\paper_stage_v2\content_review.py`
- `core\paper_stage_v2\light_content_review.py`
- `core\paper_stage_v2\page_budget.py`
- `tests\test_scientific_plotting.py`
- `tests\test_paper_stage_v2_runner.py`

AAAI2026 examples sampled read-only:

- `references\AAAI2026\2410.13106v4.pdf`
- `references\AAAI2026\2505.12511v1.pdf`
- `references\AAAI2026\2511.14559v1.pdf`
- `references\AAAI2026\2601.10157v1.pdf`
- `references\AAAI2026\2601.11012v1.pdf`

## Current Real Artifact Observations

1. `paper.pdf` has 10 pages. Rendered page inspection showed:
   - Figure 1 is on page 1, right column top.
   - Figure 2 is on page 4 top.
   - Methodology text starts on page 3 before Figure 2 appears.
   - Appendix starts on page 8 right column, page 9 has only a short continuation with large whitespace, and Table 2 floats to page 10.

2. Figure 1 in `paper.tex` includes a cropped PNG:
   - `figures/_paper_stage_v2_crops/prior_method_limitations_c1553ab892bf_3_79_1254_1114.png`
   - The original PNG and cropped PNG both contain the same off-white/light-gray background.

3. Pixel inspection supports that Figure 1 background is image-owned:
   - `prior_method_limitations.png` corners are around `[246-248, 246-248, 246-248]`.
   - `prior_method_limitations.png` border mean is around 247.
   - The PDF page background renders as pure white around `[255, 255, 255]`.
   - `main_method_overview.png` corners are around 254-255.

4. `paper_figure_data.json` shows:
   - `prior_method_limitations` is `direct_image_generation`, `section_key == introduction`, `allowed_locations == ["introduction"]`.
   - `main_method_overview` is `direct_image_generation`, `section_key == methodology`, `allowed_locations == ["methodology"]`.

5. `artifact_visual_qa.json` and `figure_review.json` approve both `prior_method_limitations` and `main_method_overview`.

6. `paper.tex` source order shows:
   - Figure 2 block is already before `\section{Methodology}`.
   - The compile placement map currently routes `main_method_overview` to `related_work append`.

7. Appendix in `paper.md` and `paper.tex` currently includes:
   - Raw Markdown text `\input{figures/supplementary table.tex}` in `paper.md`.
   - Visible escaped text from that raw directive in the PDF/TeX body.
   - The actual approved appendix table still appears later as a real compile-generated table block.
   - Repeated meta-prose such as "The appendix reports..." and "The appendix visual material covers...".

8. AAAI2026 sample conventions:
   - Appendix material is compact and evidence-oriented.
   - Common structures include `Appendix` followed by lettered sections such as `A Dataset Construction`, `A.1 ...`, or direct lettered appendix sections such as `C Extra Experiments`.
   - Tables and figures are introduced by ordinary explanatory prose, not by scaffold/meta language.
   - These samples are style references only; references and bibliography metadata must not be modified.

## Review Resolution

The external code-review verdict was "approve with changes". This revised plan incorporates the findings by narrowing the implementation:

- Figure 2 `before_section` is no longer treated as a page-3-top fix. It is a compile-map/source-order semantic cleanup and best-effort layout improvement only.
- Appendix raw `\input` leakage is treated as an upstream writer/canonicalization problem, not as something to globally rewrite in Markdown-to-LaTeX conversion.
- Figure 1 background validation is prior-only and border/corner based, not a full-image average check and not a general method-figure rule.
- Tests are marked as existing updates vs new tests so implementation does not accidentally create a broad parallel test layer.

## Root-Cause Judgment

### Figure 1 Background

First-principles source candidates are: raster image pixels, crop/include bounds, LaTeX/PDF page background, local fallback drawing, or downstream rendering. The preserved evidence isolates the defect to raster image pixels.

Root cause:

- The preserved Figure 1 came from direct image generation and already contains an off-white/light-gray panel/background.
- The crop preserves that same background.
- The PDF page background around the figure is pure white.
- Current prompt wording allows "white or very light background", which admits gray panels.
- Current PNG validation checks format, size, and aspect ratio, but not whether the outer canvas is actually white.

Secondary risk:

- The local fallback did not produce this preserved run, but it also draws a large `#FAFBFC` panel. If fallback is used later, it can recreate the same visual mismatch.

### Figure 2 Page Placement

First-principles source candidates are: scientific ownership, source order, LaTeX `figure*` float timing, page-budget compression, or template insertion path. The preserved evidence points to LaTeX double-column float timing as the visible page-placement cause.

Root cause:

- `paper.tex` already places the `main_method_overview` `figure*` block before `\section{Methodology}`.
- Methodology text still starts on page 3 and the wide float appears at page 4 top. This is consistent with LaTeX two-column `figure*` float scheduling.
- Therefore, implementing `before_section` cannot be promised to move Figure 2 to page 3 top.

Still worth considering:

- The compile placement map currently expresses `main_method_overview` as `related_work append`, while the scientific owner remains Methodology. A real `before_section` insertion can make the compile map honest and testable.
- If implemented, acceptance must be source-order/semantic correctness only: `target_section == methodology`, `insertion == before_section`, block emitted before the actual `\section{Methodology}` marker, and `allowed_locations == ["methodology"]` unchanged.

### Appendix Style and Rendering

First-principles source candidates are: writer prompt, canonicalization/fallback, Markdown-to-LaTeX conversion, or legal compile-generated appendix asset insertion. The preserved evidence points to writer/canonicalization leakage.

Root cause:

- The raw `\input{figures/supplementary table.tex}` already exists in `paper.md`, before LaTeX hydration.
- `compile.py` escapes normal Markdown text, which is the right default for arbitrary prose. It should not globally interpret or rewrite raw `\input` in Markdown.
- The legal appendix table path is compile-owned asset insertion, not writer prose. It is generated separately as a table block.
- Appendix meta-prose is produced by prompt/fallback/stub assembly text and deterministic repair patch text, not by the final PDF renderer.
- `content_review.py::_default_appendix_patch_text()` is a deterministic missing-Appendix patch generator, so it belongs to the Appendix public-prose cleanup surface even though reader-facing alias inference in content review should remain untouched.

Minimal fix direction:

- Add a narrow prompt constraint so the writer does not emit raw LaTeX directives or internal scaffold terms.
- Filter raw TeX-like directive blocks in the Appendix canonicalization path before they enter final Markdown.
- Replace the two repeated Appendix scaffold summary sentences with paper-facing evidence prose.
- Synchronize deterministic Appendix patch prose in `content_review.py` so it cannot reintroduce scaffold text or writer-prose `Table 2`.
- Optionally add a compile preflight that fails closed if raw include/input directives still appear in `paper_markdown`; do not convert them into legal LaTeX.

## File-Level Modification Plan

### 1. `core\paper_stage_v2\plotting.py`

Purpose: fix Figure 1 white-background behavior without weakening VLM review or artifact QA.

Minimal changes:

- In the prior-limitations branch of `_build_managed_image_figure_image_prompt`:
  - Replace "white or very light background" with "pure white paper canvas" or equivalent strict wording.
  - Explicitly forbid tinted panels, gray wash, vignette, drop shadow, backdrop rectangle, and non-white outer margins.
  - Preserve AI4S-generic behavior. The prompt may use run-provided domain/title/brief cues, but must not hard-code proteins, molecules, cells, laboratory equipment, or any other domain object.

- In `_render_local_prior_limitations_png_with_pil`:
  - Remove the large `#FAFBFC` rounded panel or make the full outer canvas pure white.
  - Preserve the existing compact square schematic intent, three readable labels, and no-title/no-legend behavior.
  - Keep the fallback domain-generic.

- In the prior-only validation path around `PRIOR_LIMITATIONS_IMAGE_LAYOUT_PROFILE` and `_validate_method_figure_png_asset`:
  - Add a deterministic background check only when the layout profile is `PRIOR_LIMITATIONS_IMAGE_LAYOUT_PROFILE`.
  - Sample only outer-ring and corner patches, not the full image.
  - Record threshold metadata in the validation output, for example:
    - `corner_patch_mean_rgb`
    - `outer_ring_mean_rgb`
    - `outer_ring_near_white_fraction`
    - `near_white_min_channel_threshold`
    - `corner_mean_min_threshold`
    - `outer_ring_near_white_fraction_threshold`
  - Recommended threshold behavior: pure white `[255, 255, 255]` passes; uniform gray around `[247, 247, 247]` fails. A concrete implementation can use a near-white channel threshold around `252`, corner mean threshold around `253`, and a high outer-ring near-white fraction such as `0.95-0.98`, but the final constants should be named and test-covered.
  - Suggested error code: `prior_method_limitations_image_background_not_white`.
  - Do not apply this to `main_method_overview` or general method figures.
  - Do not bypass or relax VLM review, `artifact_visual_qa`, or existing PNG geometry validation.

Why:

- The preserved run shows a direct-generated gray raster background that all current downstream checks accepted.
- Prompt tightening alone is not fail-closed.
- Fallback should not reintroduce the same gray panel through a different backend.

Tests:

- Existing update: `tests\test_scientific_plotting.py::test_prior_method_limitations_accepts_square_png_validation`
  - Replace the current beige/off-white accepted sample with a pure white accepted sample, or split the test into geometry-only and prior-background validation cases.

- Existing update: `tests\test_scientific_plotting.py::test_render_default_package_figures_registers_codex_managed_image_figures`
  - Replace the `prior_method_limitations.png` fixture that currently uses an off-white/beige fill such as `(248, 242, 231)` with a pure-white valid prior image, or split the fixture so geometry-only checks do not bypass the prior-background validator.
  - If the render path is expected to exercise validation metadata, assert the new prior-only background metadata is recorded on the valid white prior image.
  - This test must be included because the new prior-only fail-closed validator should reject beige/off-white prior images that previously passed the render log/review path.

- Existing update: `tests\test_scientific_plotting.py::test_prior_method_limitations_image_relay_uses_square_layout_profile`
  - The fake `_extract_method_figure_image_response()` currently writes a prior PNG filled with `(248, 242, 231)`.
  - Replace that fake relay output with a pure-white valid prior square image once the prior-only white-background validator is added.
  - Preserve the test's original intent: it should still verify the square layout profile, completed relay status, and layout metadata.
  - If the implementation records prior-only background metadata in `image_metadata`, assert that metadata is present here too.

- Existing update: prior-limitations prompt tests in `tests\test_scientific_plotting.py`
  - Assert the prompt requires a white canvas and forbids tinted/gray panel language.

- New: `test_prior_method_limitations_validation_rejects_gray_background`
  - A square PNG with gray border/corners around `[247, 247, 247]` fails only under the prior-limitations profile.

- New: `test_prior_method_limitations_local_fallback_uses_white_canvas`
  - Local fallback output has white corners/borders and still satisfies square layout validation.

### 2. `core\paper_stage_v2\compile.py`

Purpose: optionally implement honest `before_section` placement semantics for Figure 2 without claiming a guaranteed page-3-top fix.

Decision boundary:

- If the implementation goal is only "make Figure 2 appear on page 3 top", this change is not sufficient and should not be presented as a fix.
- If the implementation goal is "remove the semantic mismatch where a Methodology-owned figure is compiled as `related_work append`", implement this narrow `before_section` cleanup.
- This plan recommends implementing it as a small semantic cleanup, with tests and wording that keep the page target best-effort.

Minimal changes if implemented:

- Change `COMPILE_FIGURE_LATEX_PLACEMENT_BY_ID` for `main_method_overview` to:

```python
COMPILE_MAIN_METHOD_FIGURE_ID: {
    "target_section": "methodology",
    "insertion": "before_section",
}
```

- Extend `_figure_asset_latex_placement` so `before_section` is a valid insertion value.
- Extend `_placed_figure_asset_latex` grouped blocks to carry `before_section` separately from `prepend`, `after_first_paragraph`, and `append`.
- In `_build_basic_article_tex_source`, emit `before_section` blocks immediately before the target section heading line.
- In `_build_template_tex_source`, insert `before_section` blocks before the rendered actual `\section{Methodology}` marker. Do not merely prepend them to the `METHODOLOGY HERE` replacement content, because that would place the figure after the Methodology heading in the AAAI template path.
- Preserve existing `prepend`, `after_first_paragraph`, and `append` behavior.
- Do not change `main_method_overview.allowed_locations`.
- Do not add page-budget logic for this.

Why:

- Current source order happens to be before Methodology because `related_work append` precedes the Methodology section, but the compile map is semantically indirect.
- A real `before_section` anchor makes the intended source-order relation explicit and testable.
- LaTeX may still float the wide figure to page 4; that residual is acceptable under this narrow change.

Tests:

- Existing update: `tests\test_paper_stage_v2_runner.py::test_compile_places_prior_limitations_before_main_method_and_keeps_labels`
  - Figure 1 label remains before Figure 2 label.
  - Figure 2 label appears before `\section{Methodology}`.
  - `main_method_overview` still has `allowed_locations == ["methodology"]`.
  - The test should not require Figure 2 to be owned by Related Work.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_paper_stage_v2_latex_hydration_places_main_visuals_in_main_sections`
  - Accept `main_method_overview` immediately before the Methodology heading only when the compile placement map explicitly says `insertion == "before_section"`.
  - Keep existing expectations for other main visuals and appendix visuals.

- New, required if `before_section` is implemented: `test_compile_main_method_before_section_anchor`
  - Cover both `_build_basic_article_tex_source()` and `_build_aaai_tex_source()` / template hydration.
  - Assert the block is inserted before the actual `\section{Methodology}` marker in both paths.
  - This is required because the basic article and AAAI template assembly paths are independent; an AAAI-only test does not prove the basic path.

### 3. `core\paper_stage_v2\light_content_review.py`

Purpose: synchronize light content review only if `compile.py` implements `before_section`.

Minimal changes:

- Read the compile placement entry for the visual being checked.
- Only when `placement["insertion"] == "before_section"`:
  - Treat the visual as scientifically anchored to `placement["target_section"]`.
  - Allow the block to appear immediately before that target section heading.
  - Require `block_end <= target_section_heading_start`.
  - Require the text between `block_end` and the target section heading to be whitespace/comment-only, so the block is actually adjacent to the target section boundary.
  - Require `block_start` to be inside the immediately preceding main section span, not arbitrarily early in Introduction or Related Work.
- For all other insertion modes, keep the current section-span placement checks.
- Preserve current checks for:
  - missing visual blocks
  - main visual drifting after `\appendix`
  - appendix visual drifting before appendix
  - caption over-compression
  - appendix drift and missing block diagnostics

Why:

- Current `_offset_in_section` style logic expects a visual block start to be inside the anchor section span.
- A deliberate `before_section` block would otherwise be falsely reported as drift.
- A broad "before Methodology is allowed" rule would hide real placement bugs, so the allowance must be tied to the compile map and adjacency to the target heading.

Tests:

- New: `test_light_content_review_accepts_before_section_main_method_anchor`
  - A `main_method_overview` block immediately before `\section{Methodology}` passes when compile placement has `insertion == "before_section"`.
  - The same block before Introduction, too early inside Related Work, or after Appendix still fails.

### 4. `core\paper_stage_v2\codex_draft.py`

Purpose: make Appendix prose paper-facing and remove raw `\input` leakage at the upstream canonicalization point.

Minimal changes:

- In writer prompt construction around the Appendix instructions:
  - Add one or two narrow constraints:
    - Do not write raw LaTeX directives such as `\input{...}`, `\include{...}`, or `\includegraphics{...}` in Markdown prose.
    - Do not expose internal terms such as `appendix_stub_plan`, `appendix packet`, or scaffold phrases like "the appendix visual material covers".
  - Do not rewrite the whole writer prompt or introduce a new Appendix framework.

- In `_appendix_publication_fallback_paragraph`:
  - Remove the hard-coded `Table 2`.
  - Prefer neutral prose such as "the appendix reproducibility table".
  - Do not introduce raw `Table~\ref{...}` unless an existing safe path already preserves such references in writer Markdown. The minimal path should avoid new reference-preservation machinery.

- In `_appendix_publication_block_has_required_context`:
  - Remove `"table 2"` as a required context token.
  - Replace it with neutral role/context tokens such as `appendix reproducibility table`, `reproducibility table`, `artifact provenance`, and `reproducibility`.
  - Keep the predicate's purpose: Appendix fallback should still require reproducibility/provenance/table-role context before it is considered publication-ready.

- In `_PUBLICATION_PROSE_CANONICAL_REPLACEMENTS`:
  - Stop canonicalizing `Appendix Table A1` to `Appendix Table 2` and `Table A1` to `Table 2`.
  - Prefer either deleting those two replacements or mapping them to neutral prose such as `the appendix reproducibility table`.
  - Do not add a new reader-facing table-numbering framework. Final reader-facing aliases such as `Table 2` are still inferred downstream from final LaTeX/PDF order where appropriate.

- In `_build_appendix_stub_text`:
  - Before passing Appendix section blocks into `_host_writer_publication_sentence`, filter out raw TeX-like directive blocks.
  - Keep the filter narrow. It should catch directive-like lines such as `\input{...}`, `\include{...}`, and `\includegraphics{...}`; it should not strip ordinary prose that merely mentions input data.
  - Replace the two fixed scaffold summary sentences:
    - `"The appendix reports reproducibility and provenance evidence for ..."`
    - `"The appendix visual material covers ..."`
  - Use direct paper-facing evidence prose instead, or omit these summaries when they would only restate labels.

- In `_build_host_fallback_writer_output`:
  - Treat fallback writer output as the same Appendix public-prose hygiene boundary, not an optional side path.
  - Reuse the same neutral Appendix prose helper if the implementation introduces a tiny local helper, or locally replace/omit the two scaffold sentences in the existing fallback assembly.
  - Fallback Markdown must not output `The appendix reports...` filler or `The appendix visual material covers...`.

- Keep existing grounding and fail-close behavior:
  - Required appendix claim/evidence/figure ids remain enforced.
  - Citation grounding remains enforced.
  - Publication prose hygiene remains enforced.
  - Legal appendix table insertion remains compile-owned, not writer-owned.

Why:

- The literal `\input{figures/supplementary table.tex}` appears in `paper.md`, so the minimal repair point is before compile hydration.
- Compile's normal Markdown escaping is not the bug; it correctly treats arbitrary Markdown as text.
- AAAI samples support compact evidence-oriented Appendix prose, not scaffold/meta summaries.
- The hard-coded `Table 2` convention is currently present in more than one writer/canonicalization path, so removing it only from `_appendix_publication_fallback_paragraph` would let the old wording re-enter through required-context checks, canonical replacements, or tests.

Tests:

- Existing contract guard: `tests\test_paper_stage_v2_runner.py::test_writer_output_schema_requires_nested_appendix_stub_contract`
  - Keep this as a schema/contract guard only. It should not be treated as the primary raw directive coverage because it does not exercise `_build_appendix_stub_text` or `_canonicalize_writer_markdown`.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_appendix_stub_text_filters_control_metadata_from_public_prose`
  - Add raw TeX-like directive content such as `\input{figures/supplementary table.tex}` to the Appendix section-block fixture and assert `_build_appendix_stub_text` does not emit it.
  - Remove direct expectations such as `"Table 2 summarizes..."`; require neutral reproducibility/provenance/table-role prose instead.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_canonicalize_writer_markdown_filters_appended_appendix_metadata`
  - Extend the canonicalization fixture so appended Appendix metadata/directive prose cannot survive into canonical Markdown.
  - Assert canonical Markdown does not reintroduce hard-coded `Table 2` via canonical replacements.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_canonicalize_writer_markdown_replaces_weak_appendix_stub_prose`
  - Assert weak scaffold prose is replaced or omitted without losing required Appendix evidence context or reintroducing `Table 2`.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_host_timeout_fallback_writer_filters_appendix_control_prose_from_raw_appendix`
  - Treat fallback as an explicit Appendix prose-hygiene exit.
  - Update the fixture so `appendix_assignments` includes at least one non-empty `evidence_payloads` row and one appendix table `table_payloads` row. The current empty-list fixture does not execute the scaffold branches at `_build_host_fallback_writer_output`.
  - Assert fallback Markdown does not contain `appendix visual material covers`, repeated `The appendix reports` filler, raw TeX-like directives, or hard-coded `Table 2` prose.

- Existing update: `tests\test_paper_stage_v2_runner.py::_assert_appendix_prose_matches_repro_table_context`
  - Replace the `"table 2"` required token with neutral reproducibility/provenance/table-role tokens.
  - Do not change content-review tests that infer final reader-facing aliases from final LaTeX order; those belong to the rendered alias layer, not writer Markdown prose.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_sanitize_publication_control_phrases_rewrites_real_writer_package_terms`
  - Update expectations so `Appendix Table A1` / `Table A1` no longer canonicalize to `Appendix Table 2` / `Table 2`.
  - Replace current assertions such as `"Appendix Table 2"` and `"Table 2 consolidates"` with neutral prose expectations such as `appendix reproducibility table`, `reproducibility table`, or provenance/table-role terms.

- Existing guard: `tests\test_paper_stage_v2_runner.py::test_sanitize_publication_control_phrases_covers_writer_hygiene_gate_terms`
  - Keep this as broad hygiene-term coverage; update only if the replacement text changes the expected sanitized wording.

- Existing update or explicit non-main-coverage note: `tests\test_paper_stage_v2_runner.py::test_canonicalize_writer_markdown_rewrites_abstract_old_paper_framing`
  - This fixture embeds the old Appendix fallback paragraph. Either update that embedded Appendix text to neutral reproducibility/provenance/table-role prose, or explicitly keep the test scoped to abstract framing and avoid treating it as Appendix raw-directive coverage.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_paper_stage_v2_appendix_repro_rows_use_registry_evidence_not_package_goal`
  - Preserve appendix table grounding and evidence provenance.

- Existing update: `tests\test_paper_stage_v2_runner.py::test_hydrate_template_from_markdown_canonicalizes_aaai_abstract_hygiene`
  - Treat this as secondary broad hygiene coverage only if the implementation already passes through this fixture; do not make it the primary Appendix raw-directive test.

- New: `test_aaai_appendix_prose_avoids_stub_meta_and_literal_input`
  - Raw `\input{figures/supplementary table.tex}` does not enter canonical `paper.md`.
  - Output does not include visible `\textbackslash{}input`, `appendix visual material covers`, or repeated "The appendix reports" filler.
  - Appendix still includes necessary reproducibility/provenance boundary language where evidence is missing.
  - Appendix table id remains grounded in `section_grounding.appendix_stub.used_figure_ids`.

### 5. `core\paper_stage_v2\content_review.py`

Purpose: close the deterministic Appendix repair prose exit without changing reader-facing alias inference.

Minimal changes:

- In `_default_appendix_patch_text`:
  - Replace the default fallback paragraph that starts with `"The appendix reports..."` and hard-codes `Table 2`.
  - Use neutral Appendix reproducibility/provenance/table-role prose, matching the `codex_draft.py` Appendix wording direction.
  - Keep the existing behavior that can return already-clean packet/stub text when available, but do not treat scaffold-style `Appendix reports...` / `the appendix reports...` handoff metadata as public-clean for this repair path.
  - Before returning candidate text built from `appendix_packet.section_source_summary`, `appendix_stub_plan.handoff_notes`, or `draft_grounding.appendix_stub.handoff_notes`, either sanitize/canonicalize those parts to neutral Appendix prose or reject them and fall back to the neutral deterministic patch text.
  - Do not touch final reader-facing alias inference or tests that derive `Table 2` from final LaTeX/PDF order.
  - Do not redesign `codex_draft.py` metadata schemas only to solve this; guarding the deterministic repair return path is the smaller fix.

Why:

- `_default_appendix_patch_text()` is not a reader-facing alias helper. It is a deterministic missing-Appendix patch text generator and can reintroduce the same scaffold prose and hard-coded `Table 2` even if `codex_draft.py` is cleaned.
- `_publication_prose_hygiene_hits()` does not currently treat `appendix reports` as a control phrase, so a handoff note such as `Appendix reports reproducibility...` can look clean and be returned directly unless this repair path adds an explicit guard or canonicalization step.

Tests:

- Existing update: `tests\test_paper_stage_v2_runner.py::test_default_appendix_patch_text_uses_publication_repro_context`
  - Expect neutral reproducibility/provenance/table-role prose.
  - Assert no `The appendix reports...` filler and no writer-prose hard-coded `Table 2`.
  - Add a case where `draft_grounding.appendix_stub.handoff_notes` is the only non-empty candidate and equals the current default-style `Appendix reports reproducibility, provenance...` metadata; assert the function returns neutral repair prose rather than that handoff text verbatim.
  - Reuse the updated `_assert_appendix_prose_matches_repro_table_context()` helper after it no longer requires `"table 2"`.

### 6. `core\paper_stage_v2\compile.py` Optional Preflight

Purpose: fail closed if raw include/input directives still reach compile input, without changing Markdown conversion semantics.

Minimal optional change:

- Add a narrow single-point `paper_markdown` preflight helper, for example `_validate_no_raw_tex_input_directives_in_markdown(paper_markdown)`:
  - Main gate: call it once in `run_writeup_compile()` after `_load_inputs()` returns and before any TeX/PDF backend branch executes.
  - This placement is required because `_build_tex_source()` only covers TeX-required paths, while the native deterministic PDF path can call `_write_pdf(loaded["paper_markdown"], ...)` without going through `_build_tex_source()`.
  - `_build_tex_source()` may still be used as a unit-test helper boundary if useful, but it must not be the only production gate.
  - Do not put the check inside `_markdown_body_to_latex`, because that would make the guard a scattered per-section conversion detail instead of a compile-input fail-closed boundary.
  - If `paper_markdown` contains raw TeX include-like directives such as `\input{`, `\include{`, or `\includegraphics{`, raise a deterministic compile error.
  - Do not globally transform those directives into legal LaTeX.
  - Do not affect compile-generated table blocks such as the appendix reproducibility table from `_table_asset_latex_block`.

Why:

- The primary fix belongs in `codex_draft.py`, but a compile preflight can prevent future visible `\textbackslash{}input` leakage if an upstream path regresses.
- This remains fail-closed and does not relax review gates.

Tests if implemented:

- New: `test_compile_rejects_raw_tex_input_directive_in_markdown`
  - Raw Markdown containing `\input{...}` fails before becoming visible escaped text.
  - A legal compile-generated appendix table block remains present in the normal appendix asset path.

## Minimal Test Commands

Figure 1 focused tests:

```powershell
$env:PYTHONPATH='.'
pytest tests/test_scientific_plotting.py -k "prior_method_limitations_accepts_square_png_validation or prior_method_limitations_image_relay_uses_square_layout_profile or render_default_package_figures_registers_codex_managed_image_figures or prior_method_limitations_prompt or prior_method_limitations_validation_rejects_gray_background or prior_method_limitations_local_fallback_uses_white_canvas or prior_method_limitations_backend_load_uses_local_fallback" -q
```

Figure 2 compile/light-review focused tests, only if `before_section` is implemented:

```powershell
$env:PYTHONPATH='.'
pytest tests/test_paper_stage_v2_runner.py -k "compile_places_prior_limitations_before_main_method_and_keeps_labels or compile_main_method_before_section_anchor or paper_stage_v2_latex_hydration_places_main_visuals_in_main_sections or light_content_review_accepts_before_section_main_method_anchor" -q
```

Appendix focused tests:

```powershell
$env:PYTHONPATH='.'
pytest tests/test_paper_stage_v2_runner.py -k "writer_output_schema_requires_nested_appendix_stub_contract or appendix_stub_text_filters_control_metadata_from_public_prose or canonicalize_writer_markdown_filters_appended_appendix_metadata or canonicalize_writer_markdown_replaces_weak_appendix_stub_prose or canonicalize_writer_markdown_rewrites_abstract_old_paper_framing or host_timeout_fallback_writer_filters_appendix_control_prose_from_raw_appendix or sanitize_publication_control_phrases_rewrites_real_writer_package_terms or sanitize_publication_control_phrases_covers_writer_hygiene_gate_terms or default_appendix_patch_text_uses_publication_repro_context or paper_stage_v2_appendix_repro_rows_use_registry_evidence_not_package_goal or aaai_appendix_prose_avoids_stub_meta_and_literal_input or compile_rejects_raw_tex_input_directive_in_markdown" -q
```

Post-implementation artifact replay/render verification:

```powershell
$env:PYTHONPATH='.'
# Rebuild or replay the preserved paper stage through the existing project entrypoint.
# Then inspect paper.md, paper.tex, paper.pdf, paper_figure_data.json, figure_review.json,
# artifact_visual_qa.json, and relevant rendered pages.
```

Manual acceptance checks after implementation:

- Figure 1 raster corners/borders are visually white against the PDF page.
- Figure 1 validation metadata records the prior-only background check and thresholds.
- Figure 2 `allowed_locations` remains `["methodology"]`.
- If `before_section` is implemented, Figure 2 source appears before the actual `\section{Methodology}` marker in both basic and template paths.
- Figure 2 page-3-top is reported only as a best-effort layout target, not a hard gate.
- Appendix canonical Markdown no longer contains raw `\input{...}` or scaffold/meta prose.
- The legal appendix reproducibility table remains present and grounded.
- `artifact_visual_qa`, VLM review, compile record, citation checks, light review, and PDF review remain active.

## Files and Logic Not To Touch

- Do not change `main_method_overview.allowed_locations`; it remains `["methodology"]`.
- Do not use `page_budget.py` solely to move Figure 2.
- Do not add a page-budget hard gate for Figure 2 page-3-top placement.
- Do not relax `artifact_visual_qa`, VLM review, compile, citation, light content review, or PDF review gates.
- Do not modify `references\AAAI2026` or references/bibliography metadata.
- Do not create a new appendix framework, new manager layer, new schema, new artifact contract, or broad new subflow.
- Do not hard-code protein, molecule, cell, lab-equipment, or other domain objects into generic Figure 1 prompt/fallback code.
- Do not rewrite Markdown-to-LaTeX conversion to interpret writer-provided raw LaTeX directives.
- Do not change content-review reader-facing alias tests that derive `Table 2` from final LaTeX/PDF order; the `Table 2` removal target is writer/canonicalized Markdown prose, not final rendered alias inference.
- Do not rewrite unrelated paper-stage code, schemas, prompts, or generated artifacts.

## Code Review Prompt

Copy the prompt below to a code-review model.

```text
你是 code review 大模型。请对下面这份 paper_stage_v2 文件级改造单做对抗式审查。不要改代码，不要直接实施。你的任务是基于真实仓库代码、真实测试、真实 preserved run 产物，判断这份改造单是否合理，是否有遗漏或错误，是否有扩大修改范围或堆补丁的嫌疑，并给出更小、更直接、更符合现有架构的替代建议。

仓库：
E:\01_project\ai4s_scientist\Agent_Scientist

请先读以下文件，不要只按改造单推断：

1. 改造单：
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\FIGURE_LAYOUT_APPENDIX_FILE_LEVEL_PLAN_20260709.md

2. 上游交接与既有计划：
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\NEXT_HANDOFF_FIGURE_LAYOUT_APPENDIX_20260709.md
E:\01_project\ai4s_scientist\Agent_Scientist\paper_v2_change\prior_limitations_figure1_change_plan.md

3. preserved run 真实产物：
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\paper.pdf
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\paper.tex
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\paper.md
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\paper_figure_data.json
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\figure_review.json
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\artifact_visual_qa.json
E:\01_project\ai4s_scientist\Agent_Scientist\results\paper_multimodal_v2\protein_structure_20260508_015337\figure_cards\manifest.json

4. 相关代码与测试：
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\plotting.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\compile.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\codex_draft.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\content_review.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\light_content_review.py
E:\01_project\ai4s_scientist\Agent_Scientist\core\paper_stage_v2\page_budget.py
E:\01_project\ai4s_scientist\Agent_Scientist\tests\test_scientific_plotting.py
E:\01_project\ai4s_scientist\Agent_Scientist\tests\test_paper_stage_v2_runner.py

5. Appendix 风格参考，只读抽样即可，不要建议改 references：
E:\01_project\ai4s_scientist\Agent_Scientist\references\AAAI2026

审查重点：

1. Figure 1 背景判断是否正确：
   - 是否真是 direct generated image 自带灰底，而不是 crop/include/LaTeX/fallback？
   - prior-only 外圈/角落白底 fail-closed 检查是否足够窄？
   - 阈值是否能让灰 247 fail、白 255 pass，同时避免误伤正常内部彩色元素？
   - fallback 去掉灰色 panel 是否会影响可读性？
   - `test_render_default_package_figures_registers_codex_managed_image_figures` 中已有的 off-white/beige prior fixture 是否同步改成纯白或拆分 geometry-only 覆盖？
   - `test_prior_method_limitations_image_relay_uses_square_layout_profile` 中 fake relay 写出的 `(248, 242, 231)` prior PNG 是否同步改成纯白有效方图，并保留 square layout profile、completed status、layout metadata 断言？

2. Figure 2 `before_section` 计划是否被正确降级为语义清理：
   - 当前 `paper.tex` 是否已经把 Figure 2 block 放在 Methodology section 前？
   - 如果已经在 Methodology 前，`before_section` 是否只应作为 compile map/source-order semantic cleanup，而不是 page-3-top 修复？
   - template 路径是否必须插到实际 `\section{Methodology}` marker 前，而不是 `METHODOLOGY HERE` 占位内容里？
   - light_content_review 是否只在 compile map 明确 `insertion == "before_section"` 时放行，并且仍要求 block 紧邻目标 section heading？
   - 是否存在不该改的 `page_budget.py` 或 `allowed_locations`？

3. Appendix 改造是否最小：
   - literal `\input` 的最小修复点是否在 `codex_draft.py` canonicalization，而不是 compile Markdown 转换？
   - raw TeX-like directive filter 是否足够窄，是否会误删普通 prose？
   - prompt/fallback/meta 句改动是否只动现有出口，而不是新增 Appendix framework/schema/manager/subflow？
   - `Table 2` 硬编码是否在真实 writer/canonicalization 全链路中都被处理：`_appendix_publication_fallback_paragraph()`、`_appendix_publication_block_has_required_context()`、`_PUBLICATION_PROSE_CANONICAL_REPLACEMENTS`、Appendix prose helper/tests？
   - `content_review.py::_default_appendix_patch_text()` 是否作为 deterministic repair prose 出口被同步处理，而不是误归类为 reader-facing alias？
   - `_default_appendix_patch_text()` 是否防止 `appendix_packet` / `appendix_stub_plan` / `draft_grounding.appendix_stub.handoff_notes` 里的 `Appendix reports...` metadata 被当作 clean public prose 直接返回？
   - 是否避免修改 content-review 中基于最终 LaTeX 顺序推导 `Table 2` reader-facing alias 的测试？
   - fallback writer 是否被明确同步，而不是只写成 optional side path？
   - fallback writer 测试 fixture 是否加入非空 `evidence_payloads` 和 appendix table `table_payloads`，确保触发旧 scaffold 分支？
   - Appendix 测试挂点是否落在真实泄漏链路：`_build_appendix_stub_text()` / `_canonicalize_writer_markdown()`，而不是只落在 writer output schema contract？
   - 测试名是否真实存在，尤其是 `test_sanitize_publication_control_phrases_rewrites_real_writer_package_terms` 而不是不存在的 `...canonicalizes_packet_language`？
   - 可选 compile preflight 是否作为 `paper_markdown` 级单点 helper 放在 `run_writeup_compile()` 的 `_load_inputs()` 后、任何 TeX/PDF backend 分支前，而不是只放进 `_build_tex_source()` 或塞进 `_markdown_body_to_latex()` 逐段转换里？
   - 可选 compile preflight 是否 fail-closed，且不影响 `_table_asset_latex_block()` 生成的合法 compile-generated table block？

4. 测试计划是否合理：
   - 哪些测试是 existing update，哪些是 new？
   - 是否遗漏了会被白底检查或 `before_section` 直接打破的现有测试？
   - 是否应复用现有测试而不是新增大量测试？
   - 是否需要 replay/render 验证真实 `paper.md` -> `paper.tex` -> `paper.pdf` 产物链？

5. 范围控制：
   - 找出任何看起来像新增管理层、新 subflow、新 schema、大重构、全局重写或堆补丁的建议。
   - 给出更小的替代方案。
   - 明确哪些文件/逻辑不应修改。

边界条件：

- 不要改 `main_method_overview.allowed_locations`，它仍科学归属于 Methodology。
- Figure 2 第 3 页顶部只是 layout target / best effort，不要变成 page_budget hard gate。
- 不要通过 `page_budget.py` 仅为了移动 Figure 2 而压缩正文。
- 不要放松 artifact_visual_qa、VLM gate、compile、citation、light review 或 PDF review。
- Figure 1 prompt/fallback 必须保持 AI4S-generic，不要硬编码蛋白、分子、细胞、实验室器材等领域对象。
- 不要改 references。
- 目标是实现小功能和小修复，尽量在已有函数和测试上做局部修改，避免新增很多代码与文件。

请按 code review 格式输出：

1. Findings
   - 按严重程度排序。
   - 每条包含文件/函数/行号或代码位置。
   - 说明为什么这是 bug、遗漏、过度设计或范围风险。
   - 给出最小替代建议。
2. Open Questions
   - 只列真正阻塞或会改变实现范围的问题。
3. Verdict
   - 选择：approve plan / approve with changes / reject and simplify。
   - 用 3-6 条说明理由。
4. Minimal Revised Plan
   - 如果你认为原计划仍过大，请给出一版更小的文件级改造单。
   - 明确每个文件只改什么、为什么、对应测试。
```
