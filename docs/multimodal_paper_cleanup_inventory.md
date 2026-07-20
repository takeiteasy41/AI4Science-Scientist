# Multimodal Paper Cleanup Inventory

## Scope

This inventory is derived by reverse-mapping from the frozen multimodal paper mainline:

`A -> B -> C -> D -> E -> F -> G -> H -> I -> J -> K -> L -> M`

Reference baseline:

- [multimodal_paper_mainline_baseline.md](./multimodal_paper_mainline_baseline.md)

## Assumptions

This inventory uses the following cleanup assumption set:

- the active paper path remains `paper.pipeline_mode = multimodal_only`
- the active venue is fixed to `AAAI`
- NeurIPS checklist support is no longer required
- EMNLP template support is no longer active
- we are identifying cleanup candidates, not deleting them in this document

Under those assumptions, the former checklist-validation node becomes removable rather than core mainline.

## Batch 1 Applied

The first safe subtraction batch has already removed the primary NeurIPS checklist cluster from the active codepath.
Historical note: at the time of Batch 1, the active venue default moved from NeurIPS to EMNLP. The current active venue is now fixed to AAAI, so the EMNLP wording below is historical rather than the current contract.

- deleted `core/multimodal_writeup/templates/neurips_2026/*`
- deleted `core/multimodal_writeup/neurips_writeup_utils.py`
- deleted `tests/test_neurips_writeup_checklist.py`
- historically switched venue defaults from `neurips` to `emnlp`
- removed `checklist_validation_json` from the multimodal package/writeup manifest wiring
- removed checklist-generation and checklist-audit logic from the then-active EMNLP writeup path

The remaining checklist-related code noted below should now be treated as follow-up cleanup rather than active runtime dependencies.

## Batch 2 Applied

The second cleanup batch has already removed the legacy paper branch and the diagnostic legacy plot/review bundle from the active codepath:

- deleted `agents/paper_writer.py`
- deleted `agents/paper_quality_guard.py`
- removed legacy paper-stage dispatch and legacy paper-generation methods from `workflows/discovery_loop.py`
- removed `legacy` acceptance from `PaperConfig.PIPELINE_MODE`
- removed `_legacy_perform_writeup(...)`
- removed `legacy_debug_figures_enabled` and the legacy debug-plot render bundle from `core/scientific_plotting/*`
- extracted shared PDF text loading to `core/multimodal_writeup/pdf_text.py`
- deleted `core/multimodal_writeup/perform_llm_review.py`
- deleted `core/multimodal_writeup/review_fewshot_examples/*`

## Batch 3 Applied

The third cleanup batch removed non-mainline example and plot-source export residue from the active codepath:

- deleted `core/multimodal_writeup/fewshot_examples/*`
- removed `plot_source_metrics.json` export from `core/multimodal_paper.py`
- removed `plot_source_metrics_json` from `multimodal_project_manifest.json`
- deleted unused placeholder figure helper code that only served the old plot-source export
- trimmed tests that wrote or asserted `plot_source_metrics.json`

## Batch 4 Applied

The fourth cleanup batch collapsed the remaining writeup compatibility surface around the historical EMNLP venue mainline. The current mainline is AAAI-only; this batch is kept here as historical cleanup context.

- deleted `core/multimodal_writeup/perform_writeup.py::__main__`
- removed the dead config key `paper.multimodal_prompt_strategy`
- removed `PaperConfig.MULTIMODAL_PROMPT_STRATEGY = monolithic` compatibility handling
- removed compatibility CLI flags `--mode`, `--model-agg-plots`, and `--plot-reflections`
- removed the dead config key `paper.multimodal_model_agg_plots`
- trimmed the monolithic-compatibility test coverage to the active sectional path

## Category Definitions

- `主链必需`
  - directly serves the active AAAI A-M chain
- `兼容层`
  - not on the default path, but retained for backward compatibility or alternate configs
- `诊断层`
  - debug, review, fallback, or optional inspection logic outside the core publish path
- `运行噪音`
  - generated scratch, temporary, or local debug material
- `可删候选`
  - strong deletion candidate under the AAAI-only assumptions above

## A-M Reverse Mapping

### `A-C` packaging, figures, and writeup-input contract

| Path / Cluster | A-M relation | Classification | Note |
|---|---|---|---|
| `workflows/discovery_loop.py` | A | `主链必需` | Keep the multimodal-only paper dispatch and checkpoint wiring. Legacy paper branch inside this file is not mainline. |
| `core/multimodal_paper.py` | A B C | `主链必需` | Current package-and-evidence orchestrator. Keep, then decompose internally later. |
| `core/paper_section_normalization.py` | A C F | `主链必需` | Six-section normalization contract. |
| `core/scientific_plotting/package_entry.py` | B | `主链必需` | Figure entry, manifest, heuristic review seed. |
| `core/scientific_plotting/planner.py` | B | `主链必需` | Planned main/appendix figures for the paper path. |
| `core/scientific_plotting/renderer.py` | B | `主链必需` | Deterministic figure rendering. Contains legacy debug subpath that is not core. |
| `core/scientific_plotting/validators.py` | B | `主链必需` | Deterministic figure validation. |
| `core/scientific_plotting/schema.py` | B | `主链必需` | Figure manifest / review data model. |
| `core/scientific_plotting/style_registry.py` | B | `主链必需` | Renderer style config. |
| `core/multimodal_writeup/templates/aaai_2027/*` | C F M | `主链必需` | Active venue template assets. |

### `D-M` writeup, review, and publish path

| Path / Cluster | A-M relation | Classification | Note |
|---|---|---|---|
| `core/multimodal_writeup/cli.py` | M | `主链必需` | Active subprocess entrypoint called by `run_multimodal_pdf_generation(...)`. |
| `core/multimodal_writeup/perform_writeup.py` | D E F G H I J K L M | `主链必需` | Current writeup/QC/publish orchestrator for the AAAI path. |
| `core/multimodal_writeup/venue_config.py` | F M | `主链必需` | Venue profile config is fixed to AAAI; template selection is no longer active. |
| `core/multimodal_writeup/llm.py` | D F K | `主链必需` | Text-model access for citation, drafting, reflection. |
| `core/multimodal_writeup/vlm.py` | E J | `主链必需` | Vision-model access for figure enrichment and post-PDF review. |
| `core/multimodal_writeup/perform_vlm_review.py` | E J | `主链必需` | Active VLM review helper used by `perform_writeup.py`. |
| `core/multimodal_writeup/tools/literature_search.py` | D | `主链必需` | Citation expansion helper. |
| `core/multimodal_writeup/utils/token_tracker.py` | D E F J K | `主链必需` | Prompt/token tracking support for live writeup path. |
| `core/multimodal_writeup/anthropic_compat.py` | D E F J K | `主链必需` | Runtime backend adapter. Keep if Anthropic-compatible models remain supported. |
| `core/multimodal_writeup/zhipu.py` | D E F J K | `主链必需` | Runtime backend adapter. Keep if GLM/Zhipu models remain supported. |

## Non-Mainline Inventory

### 1. AAAI-only strong delete candidates

These are the clearest deletion candidates if the project is now permanently AAAI-only.

| Path / Cluster | Classification | Why it is outside the future AAAI-only chain |
|---|---|---|
| `core/multimodal_writeup/templates/neurips_2026/*` | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/neurips_writeup_utils.py` | `可删候选` | Removed in Batch 1. |
| `tests/test_neurips_writeup_checklist.py` | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/perform_writeup.py::hydrate_neurips_template_from_markdown(...)` | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/perform_writeup.py::_ensure_neurips_numeric_citation_style(...)` | `可删候选` | NeurIPS natbib numeric injection. |
| `core/multimodal_writeup/perform_writeup.py::_validate_checklist_answers_against_evidence(...)` | `可删候选` | Checklist logic is only needed if a checklist-bearing venue remains supported. |
| `core/multimodal_writeup/perform_writeup.py::_persist_checklist_artifacts(...)` checklist-writing branch | `可删候选` | Can be simplified to consistency-only artifact persistence for AAAI. |
| `core/multimodal_writeup/perform_writeup.py` checklist audit branch | `可删候选` | `subflow_id="checklist_validation"` can be removed if the venue set is fixed to AAAI. |
| `core/multimodal_paper.py` manifest field `checklist_validation_json` | `可删候选` | Removed in Batch 1. |
| `results/.../checklist_validation.json` artifact contract | `可删候选` | Runtime artifact becomes unnecessary in AAAI-only mode. |

### 2. AAAI-only configuration cleanup candidates

These are not standalone dead files, but they should be cleaned once NeurIPS and EMNLP template support is removed from the active AAAI path.

| Path / Cluster | Classification | Cleanup direction |
|---|---|---|
| `core/settings.py` defaults using `"neurips"` | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/cli.py` default `--writeup-type neurips` and `normal` alias help | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/venue_config.py` NeurIPS config entry | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/perform_writeup.py` checklist-related manifest loading and persistence | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/perform_writeup.py` consistency summary fields `unsupported_checklist_items` and `partial_checklist_items` | `可删候选` | Removed in Batch 1. |
| `core/multimodal_writeup/perform_writeup.py` `review_issue_packet` field `checklist_downgrades` | `可删候选` | Removed in Batch 1. |

### 3. NeurIPS/checklist-related test trimming inside still-needed test files

These files remain useful overall, but they contain deletable NeurIPS-specific cases.

| Path / Cluster | Classification | Note |
|---|---|---|
| `tests/test_markdown_hydrate_writeup.py` | `主链必需` | Keep the file, but remove NeurIPS-only hydration and checklist cases after AAAI-only cleanup. |
| `tests/test_multimodal_paper_figures.py` | `主链必需` | Keep the file, but remove helpers that force old venue config values once AAAI-only defaults are fixed. |
| `tests/test_multimodal_paper_adapter.py` | `主链必需` | Keep the file, but update package-manifest expectations if `checklist_validation_json` is removed. |

Recommended deletable test clusters inside `tests/test_markdown_hydrate_writeup.py`:

- `hydrate_neurips_template_from_markdown*`
- `perform_writeup_writes_checklist_validation_and_downgrades_unsupported_yes`
- `_validate_checklist_answers_against_evidence*`
- any expectation that `checklist_validation.json` is present in the package manifest

### 4. Legacy compatibility layers

These are outside the default paper mainline, but they are not purely noise.

| Path / Cluster | Classification | Note |
|---|---|---|
| `agents/paper_writer.py` | `兼容层` | Removed in Batch 2. |
| `workflows/discovery_loop.py::DiscoveryWorkflow._ensure_legacy_paper_components(...)` | `兼容层` | Removed in Batch 2. |
| `workflows/discovery_loop.py::DiscoveryWorkflow._build_legacy_paper_supporting_context(...)` | `兼容层` | Removed in Batch 2. |
| `workflows/discovery_loop.py::DiscoveryWorkflow._run_legacy_multimodal_sidecar(...)` | `兼容层` | Removed in Batch 2. |
| `workflows/discovery_loop.py::DiscoveryWorkflow._build_legacy_paper_checkpoint_payload(...)` | `兼容层` | Removed in Batch 2. |
| `workflows/discovery_loop.py::DiscoveryWorkflow._run_legacy_paper_stage(...)` | `兼容层` | Removed in Batch 2. |
| `PaperConfig.PIPELINE_MODE = legacy` support | `兼容层` | Removed in Batch 2. |
| `core/multimodal_writeup/perform_writeup.py::_legacy_perform_writeup(...)` | `兼容层` | Removed in Batch 2. |
| `PaperConfig.MULTIMODAL_PROMPT_STRATEGY = monolithic` compatibility | `兼容层` | Removed in Batch 4. |
| `core/multimodal_writeup/perform_writeup.py::__main__` | `兼容层` | Removed in Batch 4. |

### 5. Diagnostic and optional review layers

These are not required for the core A-M publish path, even if they may still be useful during debugging.

| Path / Cluster | Classification | Note |
|---|---|---|
| `core/scientific_plotting/renderer.py::render_legacy_plot_source_bundle(...)` | `诊断层` | Removed in Batch 2. |
| `core/scientific_plotting/package_entry.py::_legacy_debug_figures_enabled(...)` | `诊断层` | Removed in Batch 2. |
| `paper_figure_data["legacy_debug_figures_enabled"]` | `诊断层` | Removed in Batch 2. |
| `core/multimodal_writeup/perform_llm_review.py::perform_review(...)` | `诊断层` | Removed in Batch 2 after extracting `pdf_text.load_paper(...)`. |
| `core/multimodal_writeup/review_fewshot_examples/*` | `诊断层` | Removed in Batch 2. |

### 6. Weakly related example assets

Current status:

- removed in Batch 3 after confirming the historical EMNLP venue path and tests did not reference these bundled PDFs

| Path / Cluster | Classification | Note |
|---|---|---|
| `core/multimodal_writeup/fewshot_examples/*` | `诊断层` | Removed in Batch 3 after confirming the historical EMNLP venue path and tests did not reference these bundled PDFs. |

### 7. Runtime noise

| Path / Cluster | Classification | Note |
|---|---|---|
| `.pytest_tmp_*` | `运行噪音` | Test scratch directories. |
| `.writeup_verify/` | `运行噪音` | Local verification scratch. |
| `tmp/` | `运行噪音` | Generic scratch. |
| `tmp_latest_pdf_pages/` | `运行噪音` | PDF debug output. |
| `tmp_latest_pdf_pages_after_fix/` | `运行噪音` | PDF debug output. |
| `tmp_vlm_debug_pages/` | `运行噪音` | VLM debug output. |
| `tmp_vlm_extract_debug/` | `运行噪音` | VLM debug output. |
| `tmp_vlm_isolated_debug/` | `运行噪音` | VLM debug output. |
| `tmp_vlm_payload_debug/` | `运行噪音` | VLM debug output. |
| `tmp_vlm_postfix_debug/` | `运行噪音` | VLM debug output. |

## Recommended Removal Order

1. Keep NeurIPS and EMNLP template support out of the active AAAI path.
2. Simplify `perform_writeup.py` by deleting checklist-specific branches, then remove the checklist artifact from manifests and tests.
3. Keep venue configuration and CLI behavior fixed to AAAI.
4. Retire the legacy paper branch and `PaperWriterAgent`.
5. Retire diagnostic legacy plot rendering if nobody still uses it.
6. Extract `load_paper(...)`, then remove the standalone review driver and its review few-shot assets.
7. Clean runtime noise directories separately from source cleanup.

## One-line Rule

If a file or code path does not clearly serve one of:

- `A-C` package/evidence/input contract
- `D-M` writeup/review/publish
- active AAAI template support

then it should default to one of:

- `兼容层`
- `诊断层`
- `运行噪音`
- `可删候选`
