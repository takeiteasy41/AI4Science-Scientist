import inspect
import json
import pytest
import re
import requests
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from core.multimodal_paper import (
    _build_appendix_repro_rows,
    _normalize_primary_variant_metric_row_labels,
    prepare_multimodal_project,
)
from core.settings import Config, PaperConfig
import core.multimodal_writeup.llm as llm_module
from core.multimodal_writeup.perform_writeup import (
    _appendix_cohort_target_markdown,
    _apply_review_issue_packet_layout_actions,
    _emphasize_main_results_visuals_for_layout,
    _apply_venue_template_hygiene,
    _archive_existing_pdf_outputs,
    _figure_caption_from_context,
    _build_review_issue_packet,
    _extract_reference_candidates,
    _main_experiment_evidence_rows,
    _normalize_primary_result_raw_float_blocks,
    _rebalance_reference_style_core_sections,
    _review_issue_packet_main_text_page_shortfall,
    _build_section_prompt_text,
    _merge_reference_bibliography_addition,
    _merge_reference_bibliography,
    _markdown_body_to_latex,
    _merge_layout_patch_state_page_budget,
    _normalize_inline_references_backmatter_layout,
    _render_appendix_figures_latex,
    _render_experiments_figures_latex,
    _sanitize_bibtex_entry,
    _sanitize_generated_latex,
    _should_skip_external_citation_rounds,
    _soften_primary_result_preclearpage,
    _soften_secondary_result_preclearpage,
    _summarize_vlm_selection_feedback,
    compile_latex,
    hydrate_template_from_markdown,
    load_section_writeup_inputs,
    perform_writeup,
)
import core.multimodal_writeup.perform_vlm_review as perform_vlm_review_module
import core.multimodal_writeup.vlm as vlm_module
from core.multimodal_writeup.vlm import create_client as create_vlm_client
from core.multimodal_writeup.vlm import model_supports_images


@pytest.fixture(autouse=True)
def _force_aaai_writeup_defaults(monkeypatch):
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_PAGE_LIMIT", 7)


def test_hydrate_aaai_template_from_markdown_renders_standalone_limitations():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# AAAI Paper

## Abstract
This abstract summarizes the fixed AAAI submission path.

## Introduction
The introduction explains the task and motivation.

## Related Work
We compare against prior multimodal report-generation systems.

## Methodology
We describe the evidence-controlled writeup pipeline.

## Experiments
We evaluate the AAAI template path on repository-local assets.

## Conclusion
The migration succeeds and produces an AAAI review draft.

### Limitations and Future Work
The current evaluation only covers repository-local draft generation and still needs broader task-level validation.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Idea",
        summaries={},
        plot_names=[],
    )

    assert r"\usepackage[submission]{aaai2027}" in rendered
    assert r"\usepackage[review]{acl}" not in rendered
    assert r"\usepackage{longtable}" in rendered
    assert r"\bibliographystyle{acl_natbib}" not in rendered
    assert r"\onecolumn" not in rendered
    assert r"\bibliography{references}" in rendered
    assert r"\section{Appendix}" in rendered
    assert "Additional Experimental Details" not in rendered
    assert r"\section{Limitations}" in rendered
    assert "The current evaluation only covers repository-local draft generation" in rendered
    assert r"\input{checklist.tex}" not in rendered
    assert r"\clearpage" not in rendered


def test_markdown_body_to_latex_preserves_inline_math_and_basic_markdown_markup():
    body = (
        r"**ESMFold** uses `main_result_table` and inline math \(x=(a_1,\dots,a_L)\)."
        "\n\n"
        r"Display math stays intact: \[ \alpha_{w,m}=\frac{\exp(s)}{\sum_j \exp(s_j)} \]"
    )

    rendered = _markdown_body_to_latex(body)

    assert r"\textbf{ESMFold}" in rendered
    assert r"\texttt{main\_result\_table}" in rendered
    assert r"\(x=(a_1,\dots,a_L)\)" in rendered
    assert r"\[ \alpha_{w,m}=\frac{\exp(s)}{\sum_j \exp(s_j)} \]" in rendered
    assert r"\textbackslash" not in rendered


def test_markdown_body_to_latex_preserves_refs_labels_and_inline_dollar_math():
    body = (
        r"See Table~\ref{tab:main-results} and Figure~\ref{fig:tm-delta}. "
        r"We summarize the gain as $+0.00645$ and keep \label{sent:main-result}."
    )

    rendered = _markdown_body_to_latex(body)

    assert r"Table~\ref{tab:main-results}" in rendered
    assert r"Figure~\ref{fig:tm-delta}" in rendered
    assert r"\ref{tab:main-results}" in rendered
    assert r"\ref{fig:tm-delta}" in rendered
    assert r"\label{sent:main-result}" in rendered
    assert r"$+0.00645$" in rendered
    assert r"\textasciitilde{}\ref" not in rendered
    assert r"\ref\{" not in rendered
    assert r"\$+0.00645\$" not in rendered


def test_markdown_body_to_latex_preserves_raw_float_environments():
    body = r"""Figure~\ref{fig:tm-delta} and Table~\ref{tab:main-results} summarize the headline result.

\begin{figure}[!htbp]
\centering
\includegraphics[width=0.98\linewidth]{main_tm_delta_comparison.png}
\caption{Paired TM-score comparisons used for the headline result.}
\label{fig:tm-delta}
\end{figure}

\begin{table}[!htbp]
\centering
\includegraphics[width=0.98\linewidth]{key_result_table.png}
\caption{Primary result table used for the headline claim.}
\label{tab:main-results}
\end{table}
"""

    rendered = _markdown_body_to_latex(body)

    assert r"Figure~\ref{fig:tm-delta}" in rendered
    assert r"\begin{figure}[!htbp]" in rendered
    assert r"\includegraphics[width=0.98\linewidth]{main_tm_delta_comparison.png}" in rendered
    assert r"\label{fig:tm-delta}" in rendered
    assert r"\begin{table}[!htbp]" in rendered
    assert r"\includegraphics[width=0.98\linewidth]{key_result_table.png}" in rendered
    assert r"\label{tab:main-results}" in rendered
    assert r"\begin\{figure\}" not in rendered
    assert r"\begin\{table\}" not in rendered
    assert "main\\_tm\\_delta\\_comparison" not in rendered


def test_normalize_primary_result_raw_float_blocks_uses_two_column_top_matter():
    rendered = _normalize_primary_result_raw_float_blocks(
        r"""
\begin{figure}[!htbp]
\centering
\includegraphics[width=0.98\linewidth]{main_tm_delta_comparison.png}
\caption{Paired TM-score comparisons used for the headline result.}
\label{fig:tm-delta}
\end{figure}

\begin{table}[!htbp]
\centering
\includegraphics[width=0.98\linewidth]{key_result_table.png}
\caption{Primary result table used for the headline claim.}
\label{tab:main-results}
\end{table}
"""
    )
    rendered_twice = _normalize_primary_result_raw_float_blocks(rendered)

    assert rendered == rendered_twice
    assert "deterministic primary-result two-column top matter" in rendered
    assert "deterministic pre-primary-result page fill" in rendered
    assert r"\twocolumn[{" in rendered
    assert r"\begin{@twocolumnfalse}" in rendered
    assert r"\begin{minipage}[t]{\columnwidth}" in rendered
    assert r"\captionof{figure}{Paired TM-score comparisons used for the headline result.}" in rendered
    assert r"\captionof{table}{Primary result table used for the headline claim.}" in rendered
    assert r"\includegraphics[width=0.98\linewidth]{main_tm_delta_comparison.png}" in rendered
    assert r"\includegraphics[width=0.98\linewidth]{key_result_table.png}" in rendered
    assert r"\begin{figure}[!htbp]" not in rendered
    assert r"\begin{table}[!htbp]" not in rendered


def test_markdown_body_to_latex_humanizes_reader_facing_artifact_tokens():
    body = (
        "The frozen plan flags `claim_support_1` and `claim_support_2` as blocked "
        "because `ablation_metric_*` rows are incomplete, so `main_ablation_effects` "
        "is omitted from the main narrative."
    )

    rendered = _markdown_body_to_latex(body)

    assert "the first support claim" in rendered
    assert "the second support claim" in rendered
    assert "the ablation metric rows" in rendered
    assert "the ablation evidence is treated as secondary rather than as the headline result" in rendered
    assert "claim\\_support" not in rendered
    assert "ablation\\_metric" not in rendered
    assert "main\\_ablation\\_effects" not in rendered
    assert "omitted from the main narrative" not in rendered


def test_markdown_body_to_latex_rounds_reader_facing_machine_precision_metrics():
    body = (
        "The reported TM-score gain is 0.00951933862516885 on the primary panel, "
        "0.004190470729863706 on the combined panel, and -0.0011383971654414377 "
        "on the stress slice."
    )

    rendered = _markdown_body_to_latex(body)

    assert "0.0095" in rendered
    assert "0.0042" in rendered
    assert "-0.0011" in rendered
    assert "0.00951933862516885" not in rendered
    assert "-0.0011383971654414377" not in rendered


def test_render_experiments_figures_latex_adds_stable_alias_labels():
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "main_tm_delta_comparison",
                "artifact_type": "main_figure",
                "render_contract": {
                    "filename": "main_tm_delta_comparison.png",
                    "figure_id": "main_tm_delta_comparison",
                },
            },
            {
                "artifact_id": "main_ablation_effects",
                "artifact_type": "main_figure",
                "render_contract": {
                    "filename": "main_ablation_effects.png",
                    "figure_id": "main_ablation_effects",
                },
            },
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_result_table",
                "render_contract": {
                    "filename": "key_result_table.png",
                    "figure_id": "main_result_table",
                },
            },
        ]
    }
    paper_figure_data = {
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.0064",
                "model": "0.0065",
                "delta": "+0.0001",
            }
        ]
    }

    rendered = _render_experiments_figures_latex(
        [
            "main_tm_delta_comparison.png",
            "main_ablation_effects.png",
            "key_result_table.png",
        ],
        [
            "main_tm_delta_comparison.png",
            "main_ablation_effects.png",
            "key_result_table.png",
        ],
        [
            "main_tm_delta_comparison.png",
            "main_ablation_effects.png",
            "key_result_table.png",
        ],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
    )

    assert r"\label{fig:main_tm_delta_comparison}" in rendered
    assert r"\label{fig:tm-delta}" in rendered
    assert r"\label{fig:ablation}" in rendered
    assert r"\label{tab:main-results}" in rendered
    assert r"\begin{figure*}[t]" not in rendered
    assert rendered.count(r"\begin{figure}[t]") == 2
    assert r"\begin{subfigure}[t]{0.485\textwidth}" not in rendered
    assert r"\begin{table}[t]" in rendered
    assert r"R{0.16\textwidth}" in rendered or r"R{0.16\linewidth}" in rendered


def test_render_experiments_figures_latex_prefers_declared_table_tex_sidecar(tmp_path):
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_result_table",
                "render_contract": {
                    "filename": "key_result_table.png",
                    "figure_id": "main_result_table",
                    "latex_path": "figures/key_result_table.tex",
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ]
    }
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    (figures_dir / "key_result_table.tex").write_text(
        r"\begin{tabularx}{\linewidth}{@{}Y Y Y@{}}\toprule Cohort & Baseline & Model \\ \bottomrule\end{tabularx}",
        encoding="utf-8",
    )
    (figures_dir / "key_result_table.csv").write_text(
        "Cohort,Baseline,Model,Delta\nLow-homology holdout,0.0064,0.0065,+0.0001\n",
        encoding="utf-8",
    )
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "asset_paths": {
                    "png_path": "figures/key_result_table.png",
                    "csv_path": "figures/key_result_table.csv",
                    "latex_path": "figures/key_result_table.tex",
                },
            }
        ]
    }
    paper_figure_data = {
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.0064",
                "model": "0.0065",
                "delta": "+0.0001",
            }
        ]
    }

    rendered = _render_experiments_figures_latex(
        ["key_result_table.png"],
        ["key_result_table.png"],
        ["key_result_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\begin{table}[t]" in rendered
    assert r"\input{../figures/key_result_table.tex}" in rendered
    assert r"\begin{tabularx}" not in rendered
    assert r"\label{tab:main-results}" in rendered


def test_render_experiments_figures_latex_falls_back_to_native_table_when_sidecar_is_missing(
    tmp_path,
):
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_result_table",
                "render_contract": {
                    "filename": "key_result_table.png",
                    "figure_id": "main_result_table",
                    "latex_path": "figures/key_result_table.tex",
                    "csv_path": "figures/key_result_table.csv",
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ]
    }
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "asset_paths": {
                    "png_path": "figures/key_result_table.png",
                },
            }
        ]
    }
    paper_figure_data = {
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.0064",
                "model": "0.0065",
                "delta": "+0.0001",
            }
        ]
    }

    rendered = _render_experiments_figures_latex(
        ["key_result_table.png"],
        ["key_result_table.png"],
        ["key_result_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\begin{table}[t]" in rendered
    assert r"\input{../figures/key_result_table.tex}" not in rendered
    assert r"\begin{tabularx}" in rendered
    assert r"\label{tab:main-results}" in rendered


def test_render_experiments_figures_latex_native_fallback_preserves_enhanced_table_schema(
    tmp_path,
):
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_result_table",
                "render_contract": {
                    "filename": "key_result_table.png",
                    "figure_id": "main_result_table",
                    "latex_path": "figures/key_result_table.tex",
                    "csv_path": "figures/key_result_table.csv",
                    "plot_kind": "table",
                    "columns": ["cohort", "baseline", "baseline_std", "model", "delta"],
                    "sort_by": [{"column": "delta", "direction": "desc", "numeric": True}],
                    "best_value_policy": {"delta": "max"},
                    "footnotes": ["Rows are sorted by descending delta."],
                    "uncertainty_columns": {"baseline": "baseline_std"},
                },
            }
        ]
    }
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "plot_kind": "table",
                "style": "table_text_card",
                "asset_paths": {
                    "png_path": "figures/key_result_table.png",
                },
            }
        ]
    }
    paper_figure_data = {
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.0064",
                "baseline_std": "0.0002",
                "model": "0.0065",
                "delta": "+0.0001",
            },
            {
                "cohort": "Broad post-cutoff panel",
                "baseline": "0.0051",
                "baseline_std": "0.0003",
                "model": "0.0061",
                "delta": "+0.0010",
            },
        ]
    }

    rendered = _render_experiments_figures_latex(
        ["key_result_table.png"],
        ["key_result_table.png"],
        ["key_result_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\input{../figures/key_result_table.tex}" not in rendered
    assert r"\begin{tabularx}" in rendered
    assert rendered.index("Broad post-cutoff panel") < rendered.index("Low-homology holdout")
    assert r"\textbf{+0.001}" in rendered
    assert r"0.0051 $\pm$ 0.0003" in rendered
    assert "baseline_std" not in rendered
    assert r"\textit{Notes.} Rows are sorted by descending delta." in rendered


def test_render_appendix_figures_latex_native_fallback_uses_two_column_width(
    tmp_path,
):
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "appendix_repro_table",
                "artifact_type": "appendix_repro_table",
                "render_contract": {
                    "filename": "appendix_repro_table.png",
                    "figure_id": "appendix_repro_table",
                    "plot_kind": "table",
                    "columns": ["field", "value", "value_std", "delta", "evidence"],
                    "sort_by": [{"column": "delta", "direction": "desc", "numeric": True}],
                    "best_value_policy": {"delta": "max"},
                    "footnotes": ["Rows are sorted by descending delta."],
                    "appendix_longtable": True,
                    "uncertainty_columns": {"value": "value_std"},
                },
            }
        ]
    }
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "plot_kind": "table",
                "style": "table_text_card",
                "asset_paths": {
                    "png_path": "figures/appendix_repro_table.png",
                },
            }
        ]
    }
    paper_figure_data = {
        "appendix_repro_rows": [
            {
                "field": "control_run",
                "value": "0.74",
                "value_std": "0.05",
                "delta": "+0.02",
                "evidence": "control slice",
            },
            {
                "field": "best_run",
                "value": "0.91",
                "value_std": "0.03",
                "delta": "+0.12",
                "evidence": "selected slice",
            },
        ]
    }

    rendered = _render_appendix_figures_latex(
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\input{../figures/appendix_repro_table.tex}" not in rendered
    assert r"\begin{table*}[t]" in rendered
    assert r"\begin{tabularx}{\textwidth}" in rendered
    assert r"\begin{longtable}" not in rendered
    assert r"\caption{" in rendered
    assert rendered.index("Best run") < rendered.index("Control run")
    assert r"0.91 $\pm$ 0.03" in rendered
    assert r"\textbf{+0.12}" in rendered
    assert "Value std" not in rendered
    assert r"\textit{Notes.} Rows are sorted by descending delta." in rendered


def test_render_appendix_figures_latex_prefers_native_appendix_table_when_rows_exist(
    tmp_path,
):
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "appendix_repro_table",
                "artifact_type": "appendix_repro_table",
                "render_contract": {
                    "filename": "appendix_repro_table.png",
                    "figure_id": "appendix_repro_table",
                    "latex_path": "figures/appendix_repro_table.tex",
                    "columns": ["field", "value", "evidence"],
                },
            }
        ]
    }
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    (figures_dir / "appendix_repro_table.tex").write_text(
        r"\begin{tabularx}{\linewidth}{@{}Y Y Y@{}}\toprule Field & Value & Evidence \\ \bottomrule\end{tabularx}",
        encoding="utf-8",
    )
    (figures_dir / "appendix_repro_table.csv").write_text(
        "Field,Value,Evidence\ndataset_split,\"memory=4; evaluation=9; selected=13\",dataset manifest\n",
        encoding="utf-8",
    )
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "asset_paths": {
                    "png_path": "figures/appendix_repro_table.png",
                    "csv_path": "figures/appendix_repro_table.csv",
                    "latex_path": "figures/appendix_repro_table.tex",
                },
            }
        ]
    }
    paper_figure_data = {
        "appendix_repro_rows": [
            {
                "field": "dataset_split",
                "value": "memory=4; evaluation=9; selected=13",
                "evidence": "dataset manifest",
            }
        ]
    }

    rendered = _render_appendix_figures_latex(
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\begin{table*}[t]" in rendered
    assert r"\caption{" in rendered
    assert r"\input{../figures/appendix_repro_table.tex}" not in rendered
    assert r"\begin{tabularx}{\textwidth}" in rendered
    assert r"\label{tab:appendix_repro_table}" in rendered


def test_appendix_machine_tokens_are_breakable_in_two_column_latex(tmp_path):
    long_runtime = (
        "Verified runtime fingerprint: "
        "entrypoint=stage5/generated/run_stage5_component_ablation.py; "
        "command_line=python stage5/generated/run_stage5_component_ablation.py; "
        "model_snapshot=75a3841ee059df2bf4d56688166c8fb459ddd97a"
    )
    body_latex = _markdown_body_to_latex(long_runtime)

    assert r"\path{entrypoint=stage5/generated/run_stage5_component_ablation.py}" in body_latex
    assert r"\path{model_snapshot=75a3841ee059df2bf4d56688166c8fb459ddd97a}" in body_latex

    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "appendix_repro_table",
                "artifact_type": "appendix_repro_table",
                "render_contract": {
                    "filename": "appendix_repro_table.png",
                    "figure_id": "appendix_repro_table",
                    "latex_path": "figures/appendix_repro_table.tex",
                    "columns": ["field", "value", "evidence"],
                },
            }
        ]
    }
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    (figures_dir / "appendix_repro_table.tex").write_text(
        r"\begin{tabularx}{\textwidth}{@{}Y Y Y@{}}Field & Value & Evidence \\ \end{tabularx}",
        encoding="utf-8",
    )
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "asset_paths": {"latex_path": "figures/appendix_repro_table.tex"},
            }
        ]
    }
    rendered = _render_appendix_figures_latex(
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data={
            "appendix_repro_rows": [
                {
                    "field": "compute",
                    "value": long_runtime,
                    "evidence": "runtime_fingerprint_json + host_run_status_json",
                }
            ]
        },
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\input{../figures/appendix_repro_table.tex}" not in rendered
    assert r"\begin{table*}[t]" in rendered
    assert r"\begin{tabularx}{\textwidth}" in rendered
    assert r"\path{entrypoint=stage5/generated/run_stage5_component_ablation.py}" in rendered
    assert r"\path{runtime_fingerprint_json}" in rendered


def test_appendix_cohort_target_markdown_backfills_empty_cohorts_from_protocol_rows():
    rendered = _appendix_cohort_target_markdown(
        [
            {"cohort": "", "target_count": 4, "variant": "single_scale_reference"},
            {"cohort": "", "target_count": 4, "variant": "single_scale_reference"},
            {"cohort": "", "target_count": 8, "variant": "single_scale_reference"},
            {"cohort": "", "target_count": 4, "variant": "multiscale_exploration"},
            {"cohort": "", "target_count": 4, "variant": "multiscale_exploration"},
            {"cohort": "", "target_count": 8, "variant": "multiscale_exploration"},
        ],
        protocol_rows=[
            {
                "field": "cohort_target_count",
                "value": (
                    "protein_structures_time_split_primary_panel n=4; "
                    "casp14_public_targets_mini_panel n=4; "
                    "combined_primary_and_casp14_panels n=8"
                ),
            }
        ],
    )

    assert (
        "- Cohort: protein structures time split primary panel; "
        "Target count: 4; Variant: single scale reference"
    ) in rendered
    assert (
        "- Cohort: CASP14 public targets mini panel; "
        "Target count: 4; Variant: single scale reference"
    ) in rendered
    assert (
        "- Cohort: combined primary and CASP14 panels; "
        "Target count: 8; Variant: multiscale exploration"
    ) in rendered


def test_appendix_repro_rows_deduplicate_cohort_target_count_summary():
    rows = _build_appendix_repro_rows(
        shared_context={},
        artifact_paths={},
        parameter_rows=[],
        variant_metric_rows=[
            {
                "subset": "protein_structures_time_split_primary_panel",
                "component": "local_memory_pair_bias_branch",
                "target_count": 4,
            },
            {
                "subset": "casp14_public_targets_mini_panel",
                "component": "local_memory_pair_bias_branch",
                "target_count": 4,
            },
            {
                "subset": "combined_primary_and_casp14_panels",
                "component": "local_memory_pair_bias_branch",
                "target_count": 8,
            },
            {
                "subset": "combined_primary_and_casp14_panels",
                "component": "local_memory_pair_bias_branch",
                "metric_name": "ca_rmsd_mean",
                "target_count": 8,
            },
            {
                "subset": "combined_primary_and_casp14_panels",
                "component": "multiscale_window_bank",
                "target_count": 8,
            },
        ],
        ablation_effect_rows=[],
    )

    cohort_row = next(row for row in rows if row["field"] == "cohort_target_count")
    value = cohort_row["value"]
    assert value.startswith("Appendix A.2 gives variant-specific bullets")
    assert "protein structures time split primary panel n=4" in value
    assert "CASP14 public targets mini panel n=4" in value
    assert value.count("combined primary and CASP14 panels n=8") == 1
    assert "local memory pair bias branch" not in value.lower()
    assert "multiscale window bank" not in value.lower()


def test_render_appendix_figures_latex_avoids_table_wrapper_for_appendix_rows(
    tmp_path,
):
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "appendix_repro_table",
                "artifact_type": "appendix_repro_table",
                "render_contract": {
                    "filename": "appendix_repro_table.png",
                    "figure_id": "appendix_repro_table",
                    "latex_path": "figures/appendix_repro_table.tex",
                    "columns": ["field", "value", "evidence"],
                    "appendix_longtable": True,
                },
            }
        ]
    }
    figures_dir = tmp_path / "figures"
    figures_dir.mkdir()
    (figures_dir / "appendix_repro_table.tex").write_text(
        r"\begin{longtable}{lll}Field & Value & Evidence \\ \end{longtable}",
        encoding="utf-8",
    )
    figure_manifest = {
        "render_log": [
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "asset_paths": {
                    "png_path": "figures/appendix_repro_table.png",
                    "latex_path": "figures/appendix_repro_table.tex",
                },
            }
        ]
    }
    paper_figure_data = {
        "appendix_repro_rows": [
            {
                "field": "dataset_split",
                "value": "memory=4; evaluation=9; selected=13",
                "evidence": "dataset manifest",
            }
        ]
    }

    rendered = _render_appendix_figures_latex(
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        ["appendix_repro_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
        figure_manifest=figure_manifest,
        project_dir=str(tmp_path),
    )

    assert r"\begin{table*}[t]" in rendered
    assert r"\caption{" in rendered
    assert r"\input{../figures/appendix_repro_table.tex}" not in rendered
    assert r"\begin{tabularx}{\textwidth}" in rendered
    assert r"\begin{longtable}" not in rendered
    assert r"\begin{table}" not in rendered


def test_figure_caption_from_context_ignores_placeholder_review_prompts():
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "main_tm_delta_comparison",
                "artifact_type": "main_figure",
                "caption_intent": "Visualize the matched baseline-versus-model TM-score mean comparisons that support the main experiments claim on protein structure.",
                "render_contract": {
                    "filename": "main_tm_delta_comparison.png",
                    "figure_id": "main_tm_delta_comparison",
                    "caption_stub": "Matched baseline and model TM-score mean summary rows.",
                    "title": "Matched baseline versus model TM-score mean comparison",
                },
            }
        ]
    }
    figure_review = {
        "figure_reviews": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "visual_summary": "Please provide the paper, abstract, or the specific claims/results you want reviewed.",
            }
        ]
    }

    caption = _figure_caption_from_context(
        "main_tm_delta_comparison.png",
        artifact_plan=artifact_plan,
        figure_review=figure_review,
    )

    assert "Please provide" not in caption
    assert caption == "Matched baseline versus model TM-score mean comparison."


def test_render_appendix_figures_latex_selects_table_width_by_content_density():
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "appendix_method_pipeline",
                "artifact_type": "method_pipeline_figure",
                "render_contract": {
                    "filename": "appendix_method_pipeline.png",
                    "figure_id": "appendix_method_pipeline",
                    "row_source": "method_pipeline_rows",
                },
            },
            {
                "artifact_id": "appendix_repro_table",
                "artifact_type": "appendix_repro_table",
                "render_contract": {
                    "filename": "appendix_repro_table.png",
                    "figure_id": "appendix_repro_table",
                    "row_source": "appendix_repro_rows",
                    "columns": ["field", "value", "evidence"],
                },
            },
        ]
    }
    paper_figure_data = {
        "method_pipeline_rows": [
            {
                "step": "1. Dataset partition",
                "description": "Build the evaluation split.",
                "evidence": "dataset_manifest_json",
            }
        ],
        "appendix_repro_rows": [
            {
                "field": "dataset_split",
                "value": "memory=4; evaluation=9; selected=13",
                "evidence": "dataset_manifest_json",
            }
        ],
    }

    rendered = _render_appendix_figures_latex(
        ["appendix_method_pipeline.png", "appendix_repro_table.png"],
        ["appendix_method_pipeline.png", "appendix_repro_table.png"],
        ["appendix_method_pipeline.png", "appendix_repro_table.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
    )

    assert r"\caption{Appendix reproducibility summary covering dataset partitions, cohort sizes, control settings, and disclosure status.}" in rendered
    assert rendered.index("appendix_repro_table") < rendered.index("appendix_method_pipeline")
    assert r"\label{fig:appendix_method_pipeline}" in rendered
    assert r"\label{tab:appendix_repro_table}" in rendered


def test_render_appendix_figures_latex_combines_overview_pair_into_single_table_block():
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "appendix_method_pipeline",
                "artifact_type": "method_pipeline_figure",
                "render_contract": {
                    "filename": "appendix_method_pipeline.png",
                    "figure_id": "appendix_method_pipeline",
                    "row_source": "method_pipeline_rows",
                },
            },
            {
                "artifact_id": "appendix_leakage_control",
                "artifact_type": "leakage_control_figure",
                "render_contract": {
                    "filename": "appendix_leakage_control.png",
                    "figure_id": "appendix_leakage_control",
                    "row_source": "leakage_control_rows",
                },
            },
        ]
    }
    paper_figure_data = {
        "method_pipeline_rows": [
            {
                "step": "1. Dataset partition",
                "description": "Build the evaluation split.",
                "evidence": "dataset_manifest_json",
            }
        ],
        "leakage_control_rows": [
            {
                "step": "Partition control",
                "description": "Keep reference/context sources separate from evaluation partitions.",
                "evidence": "controlled_fairness_check",
            }
        ],
    }

    rendered = _render_appendix_figures_latex(
        ["appendix_method_pipeline.png", "appendix_leakage_control.png"],
        ["appendix_method_pipeline.png", "appendix_leakage_control.png"],
        ["appendix_method_pipeline.png", "appendix_leakage_control.png"],
        artifact_plan=artifact_plan,
        paper_figure_data=paper_figure_data,
    )

    assert rendered.count(r"\captionof{table}") == 1
    assert "Method Pipeline Overview" in rendered
    assert "Leakage-Control and Cohort-Selection Overview" in rendered
    assert r"\label{fig:appendix_method_pipeline}" in rendered
    assert r"\label{fig:appendix_leakage_control}" in rendered
    assert r"\includegraphics" not in rendered


def test_sanitize_generated_latex_restores_refs_and_dedupes_bibliography():
    latex_text = r"""
\section{Experiments}
Table\textasciitilde{}\ref\{tab:main-results\} reports the outcome and the gain is \$+0.00645\$.
\bibliographystyle{plainnat}
\bibliographystyle{acl_natbib}
\bibliography{references}
\bibliography{references}
"""

    rendered = _sanitize_generated_latex(latex_text)

    assert r"\ref{tab:main-results}" in rendered
    assert r"$+0.00645$" in rendered
    assert rendered.count(r"\bibliographystyle{") == 1
    assert rendered.count(r"\bibliography{references}") == 1
    assert r"\ref\{" not in rendered


def test_sanitize_generated_latex_escapes_unicode_greek_letters():
    markdown_rendered = _markdown_body_to_latex(
        "The local prototype uses C\u03b2-C\u03b2 distance buckets and \u0394G controls."
    )
    sanitized_rendered = _sanitize_generated_latex(
        "\\section{Methodology}\nC\u03b2-C\u03b2 and \u03bc-scale context."
    )

    assert "\u03b2" not in markdown_rendered
    assert "\u0394" not in markdown_rendered
    assert "\u03bc" not in sanitized_rendered
    assert r"C\ensuremath{\beta}-C\ensuremath{\beta}" in markdown_rendered
    assert r"\ensuremath{\Delta}G" in markdown_rendered
    assert r"C\ensuremath{\beta}-C\ensuremath{\beta}" in sanitized_rendered
    assert r"\ensuremath{\mu}-scale" in sanitized_rendered


def test_sanitize_generated_latex_preserves_starred_latex_environments():
    latex_text = (
        r"\begin{table*} X \end{table*} "
        r"\section*{Limitations} This is *important*."
    )

    rendered = _sanitize_generated_latex(latex_text)

    assert r"\begin{table*} X \end{table*}" in rendered
    assert r"\section*{Limitations}" in rendered
    assert r"\emph{important}" in rendered
    assert r"\begin{table\emph" not in rendered
    assert r"\section\emph" not in rendered


def test_sanitize_generated_latex_repairs_structural_escapes_refs_and_weak_captions():
    latex_text = r"""
\section{Experiments}
\paragraph\{ Experimental Setup. \}
The cohort summary is in \ref{tab:main-results} and the ablation panel is in \ref{fig:ablation}.
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_ablation_effects.png}
\caption{The image shows a bar chart with multiple colored bars and labels.}
\label{fig:ablation}
\end{figure}
"""

    rendered = _sanitize_generated_latex(latex_text)

    assert r"\paragraph{Experimental Setup.}" in rendered
    assert r"in Table~\ref{tab:main-results}" in rendered
    assert r"in Figure~\ref{fig:ablation}" in rendered
    assert "The image shows" not in rendered
    assert "Controlled ablation summary" in rendered


def test_sanitize_generated_latex_does_not_double_prefix_existing_refs():
    latex_text = r"""
\section{Experiments}
Fig.~\ref{fig:tm-delta} is primary. Appendix Fig.~\ref{fig:appendix_training_loss} is diagnostic.
Eq.~\ref{fig:ablation} is a malformed but already-prefixed reference. The table is \ref{tab:main-results}.
"""

    rendered = _sanitize_generated_latex(latex_text)

    assert r"Fig.~\ref{fig:tm-delta}" in rendered
    assert r"Appendix Fig.~\ref{fig:appendix_training_loss}" in rendered
    assert r"Eq.~\ref{fig:ablation}" in rendered
    assert r"Fig.~Figure~\ref" not in rendered
    assert r"Eq.~Figure~\ref" not in rendered
    assert r"The table is Table~\ref{tab:main-results}" in rendered


def test_sanitize_generated_latex_degrades_missing_appendix_artifact_refs_to_text():
    without_label = _sanitize_generated_latex(
        r"\section{Conclusion}" "\n" r"See appendix_training_loss.png for the diagnostic trend."
    )
    with_label = _sanitize_generated_latex(
        r"\section{Conclusion}" "\n"
        r"See appendix_training_loss.png for the diagnostic trend."
        "\n"
        r"\appendix" "\n"
        r"\begin{figure}[t]\label{fig:appendix_training_loss}\end{figure}"
    )

    assert r"\ref{fig:appendix_training_loss}" not in without_label
    assert "the appendix training-loss figure" in without_label
    assert r"Figure~\ref{fig:appendix_training_loss}" in with_label


def test_sanitize_generated_latex_replaces_nested_placeholder_caption():
    latex_text = r"""
\section{Experiments}
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_ablation_effects.png}
\caption{The image shows \textbf{a grouped bar chart} with several labels.}
\label{fig:ablation}
\end{figure}
"""

    rendered = _sanitize_generated_latex(latex_text)

    assert "The image shows" not in rendered
    assert r"\textbf{a grouped bar chart}" not in rendered
    assert "Controlled ablation summary" in rendered


def test_sync_references_bib_sidecar_overwrites_stale_filecontents_export(tmp_path):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_folder = tmp_path / "latex"
    latex_folder.mkdir()
    (latex_folder / "references.bib").write_text(
        "@article{stale,\n  title={Old entry}\n}\n",
        encoding="utf-8",
    )
    latex_text = (
        "\\begin{filecontents}{references.bib}\n"
        "@article{fresh,\n"
        "  title={Fresh entry}\n"
        "}\n"
        "\\end{filecontents}\n"
    )

    perform_writeup_module._sync_references_bib_sidecar(str(latex_folder), latex_text)

    rendered = (latex_folder / "references.bib").read_text(encoding="utf-8")
    assert "fresh" in rendered
    assert "stale" not in rendered


def test_sync_references_bib_sidecar_writes_candidate_bibtex_without_filecontents(tmp_path):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_folder = tmp_path / "latex"
    latex_folder.mkdir()
    latex_text = "\\documentclass{article}\n\\begin{document}\n\\bibliography{references}\n\\end{document}\n"
    reference_candidates = [
        {
            "bibtex": (
                "@article{candidate2026,\n"
                "  title = {Candidate reference},\n"
                "  author = {A. Author},\n"
                "  year = {2026},\n"
                "  journal = {Example Journal}\n"
                "}"
            )
        }
    ]

    perform_writeup_module._sync_references_bib_sidecar(
        str(latex_folder),
        latex_text,
        reference_candidates,
    )

    rendered = (latex_folder / "references.bib").read_text(encoding="utf-8")
    assert "@article{candidate2026," in rendered
    assert "Candidate reference" in rendered


def test_sanitize_bibtex_entry_replaces_known_stale_citation_metadata():
    stale = (
        "@misc{rosignoli2024anf04c12,\n"
        "  title = {An outlook on structural biology after AlphaFold: tools, limits and perspectives},\n"
        "  author = {Serena Rosignoli and Maddalena Pacelli and Francesca Manganiello and Alessandro Paiardini},\n"
        "  year = {2024},\n"
        "  howpublished = {FEBS Open Bio},\n"
        "  doi = {10.1002/2211-5463.13902},\n"
        "  archivePrefix = {arXiv},\n"
        "  eprint = {5463.13902},\n"
        "  url = {https://doi.org/10.1002/2211-5463.13902}\n"
        "}"
    )

    rendered = _sanitize_bibtex_entry(stale)

    assert rendered.startswith("@article{rosignoli2024anf04c12,")
    assert "journal = {FEBS Open Bio}" in rendered
    assert "archivePrefix" not in rendered
    assert "eprint" not in rendered


def test_bibtex_sanitizer_removes_html_mojibake_and_dedupes_doi():
    dirty_entry = """@article{dirty,
  title = {A <i>de novo</i> design study},
  author = {A. Author},
  journal = {Example & Journal},
  pages = {10â€“20},
  month = July,
  doi = {10.1000/example},
  doi = {https://doi.org/10.1000/example}
}"""
    duplicate_entry = """@article{duplicate,
  title = {Different local title},
  author = {B. Author},
  doi = {https://doi.org/10.1000/example}
}"""
    latex_text = (
        "\\begin{filecontents}{references.bib}\n"
        f"{dirty_entry}\n\n{duplicate_entry}\n"
        "\\end{filecontents}\n"
    )

    sanitized = _sanitize_bibtex_entry(dirty_entry)
    merged = _merge_reference_bibliography(latex_text, [])

    assert "<i>" not in sanitized
    assert "de novo" in sanitized
    assert "10--20" in sanitized
    assert "month = {July}," in sanitized
    assert r"Example \& Journal" in sanitized
    assert sanitized.count("doi =") == 1
    assert merged.count("@article{") == 1


def test_bibtex_sanitizer_preserves_existing_escaped_ampersands():
    entry = r"""@article{escaped,
  title = {A \& B method},
  journal = {Already \& Escaped},
  doi = {10.1000/escaped}
}"""

    sanitized = _sanitize_bibtex_entry(entry)

    assert r"A \& B method" in sanitized
    assert r"Already \& Escaped" in sanitized
    assert r"\\&" not in sanitized


def test_merge_reference_bibliography_addition_ignores_non_entry_text_with_title_field():
    latex_text = (
        "\\begin{filecontents}{references.bib}\n"
        "@article{valid,\n"
        "  title = {Valid entry}\n"
        "}\n"
        "\\end{filecontents}\n"
    )

    rendered = _merge_reference_bibliography_addition(
        latex_text,
        "title = {Malformed citation block}\nauthor = {Bad Output}",
    )

    assert rendered == latex_text


def test_merge_reference_bibliography_addition_sanitizes_external_round_entry():
    latex_text = (
        "\\begin{filecontents}{references.bib}\n"
        "@article{existing,\n"
        "  title = {Existing entry},\n"
        "  doi = {10.1000/existing}\n"
        "}\n"
        "\\end{filecontents}\n"
    )
    addition = """@article{dirty,
  title = {A <i>de novo</i> design study},
  author = {A. Author},
  journal = {Example & Journal},
  month = July,
  doi = {10.1000/example},
  doi = {https://doi.org/10.1000/example}
}"""

    rendered = _merge_reference_bibliography_addition(latex_text, addition)

    assert "@article{dirty," in rendered
    assert "<i>" not in rendered
    assert "de novo" in rendered
    assert r"Example \& Journal" in rendered
    assert rendered.count("doi = {10.1000/example}") == 1


def test_merge_reference_bibliography_drops_uncited_placeholder_entries_and_strips_cited_notes():
    latex_text = (
        "The main text cites only the curated entry \\citep{kept}.\n"
        "\\begin{filecontents}{references.bib}\n"
        "@article{dropme,\n"
        "  title = {Drop me}\n"
        "  author = {Example, A.}\n"
        "  year = {2024}\n"
        "  note = {Used here only as a placeholder?}\n"
        "}\n\n"
        "@article{kept,\n"
        "  title = {Keep me}\n"
        "  author = {Example, B.}\n"
        "  year = {2024}\n"
        "  note = {Used here only as a placeholder?}\n"
        "}\n\n"
        "@article{valid,\n"
        "  title = {Valid entry}\n"
        "  author = {Example, C.}\n"
        "  year = {2024}\n"
        "}\n"
        "\\end{filecontents}\n"
    )

    rendered = _merge_reference_bibliography(latex_text, [])

    assert "Used here only as a placeholder?" not in rendered
    assert "@article{dropme," not in rendered
    assert "@article{kept," in rendered
    assert re.search(r"@article\{kept,.*?note\s*=", rendered, re.DOTALL) is None
    assert "@article{valid," in rendered


def test_apply_venue_template_hygiene_normalizes_aaai_appendix_layout():
    venue_config = {"slug": "aaai"}
    latex_text = (
        "\\usepackage{tabularx}\n"
        "\\usepackage{siunitx}\n"
        "\\bibliography{references}\n"
        "\\clearpage\n"
        "\\appendix\n"
    )

    rendered = _apply_venue_template_hygiene(latex_text, venue_config)

    assert r"\onecolumn" not in rendered
    assert "Additional Experimental Details" not in rendered
    assert r"\bibliography{references}" in rendered
    assert r"\clearpage" not in rendered.split(r"\appendix", 1)[0]


def test_apply_venue_template_hygiene_normalizes_after_appendix_single_column_commands():
    venue_config = {"slug": "aaai"}
    latex_text = (
        "\\bibliography{references}\n"
        "\\appendix\n"
        "\\onecolumn\n"
        "\\clearpage\n"
        "\\section{Additional Experimental Details}\n"
        "Appendix body.\n"
    )

    rendered = _apply_venue_template_hygiene(
        _sanitize_generated_latex(latex_text),
        venue_config,
    )

    assert r"\appendix" in rendered
    assert r"\section{Appendix}" in rendered
    assert r"\onecolumn" not in rendered
    assert "Additional Experimental Details" not in rendered


def test_summarize_vlm_selection_feedback_keeps_layout_recommendations():
    payload = {
        "Figure 1": {
            "Overall_comments": "This figure is useful but somewhat sparse for a full main-text slot.",
            "Containing_sub_figures": "Consider combining it with a related comparison as a two-panel figure.",
            "Informative_review": "The bars are close in height; the caption should carry the takeaway.",
            "Caption_review": "Caption is directionally correct.",
        }
    }

    rendered = _summarize_vlm_selection_feedback(payload)

    assert "Figure 1:" in rendered
    assert "combining it with a related comparison" in rendered
    assert "caption should carry the takeaway" in rendered


def test_build_review_issue_packet_keeps_vlm_layout_feedback_separate():
    packet = _build_review_issue_packet(
        compile_feedback="A" * 2000,
        vlm_layout_feedback="Combine sparse appendix tables or move them off singleton pages.",
        consistency_report={},
        figure_review={},
        provenance_map={},
    )

    assert "compile_feedback_excerpt" in packet
    assert "vlm_layout_feedback_excerpt" in packet
    assert "Combine sparse appendix tables" in packet["vlm_layout_feedback_excerpt"]


def test_build_review_issue_packet_promotes_nonempty_vlm_feedback_to_top_issues():
    packet = _build_review_issue_packet(
        compile_feedback="compile note",
        vlm_layout_feedback="Table 4 is stranded on a singleton page with excessive whitespace.",
        consistency_report={},
        figure_review={},
        provenance_map={},
    )

    assert packet["top_issues"]
    assert packet["top_issues"][0]["issue_id"] == "vlm_layout_feedback"
    assert "Table 4 is stranded" in packet["top_issues"][0]["message"]


def test_build_review_issue_packet_extracts_structured_artifact_actions_from_vlm_feedback():
    packet = _build_review_issue_packet(
        compile_feedback="compile note",
        vlm_layout_feedback=(
            "page_layout_7: Figure 1(a) and Table 1 are more redundant than necessary; "
            "the table overlaps strongly with the left panel, so consider moving either Table 1 or Figure 1(a) to the appendix. "
            "page_layout_8: The appendix contains two separate visual regions that are strong candidates to be combined into a single compact table."
        ),
        consistency_report={},
        figure_review={},
        provenance_map={},
    )

    action_ids = [action["action_id"] for action in packet["artifact_actions"]]
    assert "move_main_result_table_to_appendix" in action_ids
    assert "combine_appendix_overview_tables" in action_ids


def test_review_issue_packet_layout_actions_force_appendix_blocks_inline():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_text = (
        "\\section{Experiments}\nBody.\n"
        "\\appendix\n"
        "\\section{Additional Experimental Details}\n"
        "\\begin{table}[t]\n"
        "\\centering\n"
        "\\small\n"
        "\\begin{tabular}{ll}\n"
        "A & B \\\\\n"
        "\\end{tabular}\n"
        "\\caption{Appendix table.}\n"
        "\\label{tab:appendix-helper}\n"
        "\\end{table}\n\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\linewidth]{appendix_plot.png}\n"
        "\\caption{Appendix plot.}\n"
        "\\label{fig:appendix-plot}\n"
        "\\end{figure}\n"
    )
    packet = {
        "vlm_layout_feedback_excerpt": (
            "The appendix has a singleton page problem. Table 4 is stranded on its own page with excessive whitespace; "
            "move it off that singleton page."
        )
    }

    rewritten = perform_writeup_module._apply_review_issue_packet_layout_actions(
        latex_text,
        packet,
    )
    appendix = rewritten.split(r"\appendix", 1)[1]

    assert r"\begin{table}" not in appendix
    assert r"\begin{figure}" not in appendix
    assert appendix.count(r"\captionof{table}") == 1
    assert appendix.count(r"\captionof{figure}") == 1


def test_review_issue_packet_layout_actions_defer_main_results_table_to_appendix():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_text = (
        "\\section{Experiments}\n"
        "See Table\\textasciitilde{}\\ref{tab:main-results} and \\ref{tab:main-results} for the exact cohort values.\n"
        "\\begin{table*}[t]\n"
        "\\centering\n"
        "\\small\n"
        "\\begin{tabularx}{\\textwidth}{@{}lrrr@{}}\n"
        "A & 1 & 2 & 3 \\\\\n"
        "\\end{tabularx}\n"
        "\\caption{Compact table for the main cohorts.}\n"
        "\\label{tab:main-results}\n"
        "\\end{table*}\n"
        "\\onecolumn\n"
        "\\appendix\n"
        "\\section{Additional Experimental Details}\n"
        "\\label{sec:appendix}\n"
        "\\begin{center}\n"
        "\\small\n"
        "placeholder\n"
        "\\captionof{table}{Reproducibility appendix table.}\n"
        "\\label{tab:appendix_repro_table}\n"
        "\\end{center}\n"
        "\\end{document}\n"
    )
    packet = {
        "vlm_layout_feedback_excerpt": (
            "page_layout_7: Figure 1a and Table 1 are partially redundant. "
            "The combined presentation is not especially efficient, so move either the panel or the table out of the main text."
        )
    }

    rewritten = perform_writeup_module._apply_review_issue_packet_layout_actions(
        latex_text,
        packet,
    )
    main_text, appendix = rewritten.split(r"\appendix", 1)

    assert r"\label{tab:main-results}" not in main_text
    assert "Deferred from the main text" in appendix
    assert r"\label{tab:main-results}" in appendix
    assert (
        r"Appendix Table\textasciitilde{}\ref{tab:main-results}" in rewritten
    )
    assert r"Appendix Table~\ref{tab:main-results}" in rewritten


def test_review_issue_packet_layout_actions_spread_main_artifacts_for_page_budget_shortfall():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_text = (
        "\\section{Experiments}\n"
        "Body.\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\linewidth]{main_tm_delta_comparison.png}\n"
        "\\caption{Matched baseline versus model TM-score mean comparison.}\n"
        "\\label{fig:tm-delta}\n"
        "\\end{figure}\n\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\linewidth]{main_ablation_effects.png}\n"
        "\\caption{Controlled ablation variant ca rmsd mean summary.}\n"
        "\\label{fig:ablation}\n"
        "\\end{figure}\n\n"
        "\\begin{table*}[t]\n"
        "\\centering\n"
        "\\small\n"
        "\\begin{tabularx}{\\textwidth}{@{}lrrr@{}}\n"
        "A & 1 & 2 & 3 \\\\\n"
        "\\end{tabularx}\n"
        "\\caption{Compact table for the main cohorts.}\n"
        "\\label{tab:main-results}\n"
        "\\end{table*}\n"
        "\\section{Conclusion}\n"
        "Done.\n"
    )
    packet = {
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 6,
        },
        "issues": [
            {
                "issue_id": "issue_main_page_budget",
                "category": "layout",
                "detail": "The rendered main paper is estimated at 6 page(s) before appendix material, but the package requires exactly 8.",
            }
        ],
    }

    rewritten = perform_writeup_module._apply_review_issue_packet_layout_actions(
        latex_text,
        packet,
    )

    assert "deterministic core-section balance: methodology" in rewritten
    assert "deterministic core-section balance: conclusion" not in rewritten
    assert rewritten.count("Added for exact main-text page budget anchor") == 0
    assert "% Added for deterministic primary-result proximity." in rewritten
    assert "% Added for deterministic secondary-result proximity." in rewritten
    assert (
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\linewidth]{main_ablation_effects.png}\n"
    ) in rewritten
    assert (
        "\\begin{table*}[t]\n"
        "\\centering\n"
        "\\small\n"
    ) in rewritten
    assert (
        "% Added for deterministic primary-result proximity.\n\\begin{figure}[t]\n"
        in rewritten
    )
    assert (
        "% Added for deterministic secondary-result proximity.\n\\begin{figure}[t]\n"
        in rewritten
    )


def test_review_issue_packet_layout_actions_do_not_split_latex_commands_for_page_budget():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )
    latex_text = (
        "\\section{Experiments}\n"
        "The current answer is no. The main result section should leave the reader "
        "with that exact shape of evidence before the discussion turns to downstream "
        "supplementary handling.\n\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\linewidth]{main_tm_delta_comparison.png}\n"
        "\\caption{Matched baseline versus model TM-score mean comparison.}\n"
        "\\label{fig:tm-delta}\n"
        "\\end{figure}\n\n"
        "\\begin{center}\n"
        "\\small\n"
        "\\input{../figures/key_result_table.tex}\n"
        "\\captionof{table}{Main table.}\n"
        "\\label{tab:main-results}\n"
        "\\end{center}\n\n"
        "% Added for deterministic main-result float reflow.\n"
        "\\setle\n"
        "% Added for exact main-text page budget anchor 2.\n"
        "\\clearpage\n"
        "ngth{\\textfloatsep}{10pt}\n"
        "\\setlength{\\dbltextfloatsep}{10pt}\n\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\linewidth]{main_ablation_effects.png}\n"
        "\\caption{Controlled ablation variant ca rmsd mean summary.}\n"
        "\\l\n"
        "% Added for exact main-text page budget anchor 2.\n"
        "\\clearpage\n"
        "abel{fig:ablation}\n"
        "\\end{figure}\n\n"
        "\\section{Conclusion}\n"
        "Done.\n"
        "% Ad\n"
        "% Added for exact main-text page budget anchor 4.\n"
        "\\clearpage\n"
        "ded for deterministic inline references after limitations.\n"
        "\\nolinenumbers\n"
        "\\nocite{*}\n"
        "\\bibliography{references}\n"
        "\\appendix\n"
        "\\section{Appendix}\n"
    )
    packet = {
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 3,
            "page_budget_mismatch": True,
        },
        "issues": [
            {
                "issue_id": "issue_main_page_budget",
                "category": "layout",
                "detail": "The rendered main paper is estimated at 3 page(s) before References/backmatter, but the package allows exactly 8.",
            }
        ],
    }

    rewritten = perform_writeup_module._apply_review_issue_packet_layout_actions(
        latex_text,
        packet,
    )

    assert "\\setle\n" not in rewritten
    assert "\nngth{\\textfloatsep}" not in rewritten
    assert "\\l\n" not in rewritten
    assert "\nabel{fig:ablation}" not in rewritten
    assert "\\label{fig:ablation}" in rewritten
    assert "% Ad\n" not in rewritten
    assert "% Added for deterministic inline references after limitations." in rewritten
    assert "downs\n% Added for exact main-text page budget anchor" not in rewritten
    for match in re.finditer(r"% Added for exact main-text page budget anchor", rewritten):
        assert match.start() == 0 or rewritten[match.start() - 1] == "\n"
    rewritten_twice = perform_writeup_module._apply_review_issue_packet_layout_actions(
        rewritten,
        packet,
    )
    assert rewritten == rewritten_twice


def test_review_issue_packet_layout_actions_cleans_real_split_anchor_artifacts():
    latex_text = (
        "\\section{Experiments}\n"
        "Ablation material remains informative while downstream detail is deferred to downs\n"
        "% Added for exact main-text page budget anchor 1.\n"
        "\\clearpage\n"
        "tream supporting material.\n\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\columnwidth]{main_tm_delta_comparison.png}\n"
        "\\caption{TM-score means.}\n"
        "\\label{fig:tm-delta}\n"
        "\\end{figure}\n\n"
        "\\begin{center}\n"
        "\\centering\n"
        "\\input{../figures/key_result_table.tex}\n"
        "\\captionof{table}{Main table.}\n"
        "\\label{tab:main-results}\n"
        "\\end{center}\n\n"
        "% Added for deterministic main-result interpretation.\n"
        "\\noindent\\textbf{Reading Figure~\\ref{fig:tm-delta}.}\n"
        "The current artifact should not overstate the result.\n\n"
        "% Added for deterministic main-result float reflow.\n"
        "\\setle\n"
        "% Added for exact main-text page budget anchor 2.\n"
        "\\clearpage\n"
        "ngth{\\textfloatsep}{10pt}\n"
        "\\setlength{\\dbltextfloatsep}{10pt}\n\n"
        "\\begin{figure}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=\\columnwidth]{main_ablation_effects.png}\n"
        "\\caption{Ablation summary.}\n"
        "\\l\n"
        "abel{fig:ablation}\n"
        "\\end{figure}\n\n"
        "\\section{Conclusion}\n"
        "Conclusion text.\n"
        "\\section{Limitations}\n"
        "Limitations text.\n"
        "% Ad\n"
        "% Added for exact main-text page budget anchor 4.\n"
        "\\clearpage\n"
        "ded for deterministic inline references after limitations.\n"
        "\\nolinenumbers\n"
        "\\nocite{*}\n"
        "\\bibliography{references}\n"
        "\\appendix\n"
        "\\section{Appendix}\n"
    )
    packet = {
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 3,
            "page_budget_mismatch": True,
        },
        "issues": [
            {
                "issue_id": "pdfr-001",
                "category": "layout",
                "title": "Main text is five pages short of the required 8-page budget",
                "detail": "The rendered artifact starts the References section on page 3 instead of exactly 8.",
            }
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(latex_text, packet)

    assert "\\setle\n" not in rendered_once
    assert "\nngth{\\textfloatsep}" not in rendered_once
    assert "\\l\n" not in rendered_once
    assert "\nabel{fig:ablation}" not in rendered_once
    assert "% Ad\n" not in rendered_once
    assert "downs\n% Added for exact main-text page budget anchor" not in rendered_once
    assert rendered_once.index(r"\label{fig:tm-delta}") < rendered_once.index(
        r"\label{tab:main-results}"
    )
    assert rendered_once.index(r"\label{tab:main-results}") < rendered_once.index(
        r"\label{fig:ablation}"
    )


def test_review_issue_packet_layout_actions_is_idempotent_on_current_split_anchor_artifact():
    package_dir = Path("results") / "paper_multimodal" / "final_paper_package"
    template_path = package_dir / "latex" / "template.tex"
    packet_path = package_dir / "codex_route" / "reviewer" / "review_issue_packet.json"
    if not template_path.exists() or not packet_path.exists():
        pytest.skip("current multimodal final package artifact is not present")

    latex_text = template_path.read_text(encoding="utf-8", errors="replace")
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    rendered_once = _apply_review_issue_packet_layout_actions(latex_text, packet)
    rendered_twice = _apply_review_issue_packet_layout_actions(rendered_once, packet)

    assert rendered_once == rendered_twice
    assert "\\setle\n" not in rendered_once
    assert "\nngth{\\textfloatsep}" not in rendered_once
    assert "\\l\n" not in rendered_once
    assert "\nabel{fig:ablation}" not in rendered_once
    assert "% Ad\n" not in rendered_once
    assert "Additional Experimental Details" not in rendered_once
    assert r"\onecolumn" not in rendered_once


def test_review_issue_packet_layout_actions_force_appendix_overview_page_break():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_text = (
        "\\appendix\n"
        "\\section{Additional Experimental Details}\n"
        "\\begin{center}\n"
        "\\small\n"
        "\\textbf{Method Pipeline Overview}\\par\n"
        "\\begin{tabularx}{\\textwidth}{@{}lll@{}}\n"
        "A & B & C \\\\\n"
        "\\end{tabularx}\n"
        "\\captionof{table}{Appendix overview.}\n"
        "\\end{center}\n"
    )
    packet = {
        "issues": [
            {
                "issue_id": "appendix_1",
                "category": "appendix_organization",
                "section_id": "appendix_a",
                "detail": "The next appendix section heading is stranded at the bottom of page 8 before its content resumes on page 9.",
            }
        ]
    }

    rewritten = perform_writeup_module._apply_review_issue_packet_layout_actions(
        latex_text,
        packet,
    )

    assert (
        "% Added to keep appendix overview headings with their content.\n"
        "\\clearpage\n"
        "\\begin{center}\n"
        "\\small\n"
        "\\textbf{Method Pipeline Overview}\\par\n"
    ) in rewritten


def test_review_issue_packet_layout_actions_compacts_appendix_figure3_caption_split():
    latex_text = (
        "\\appendix\n"
        "\\section{Additional Experimental Details}\n"
        "\\begin{center}\n"
        "\\small\n"
        "\\input{../figures/appendix_repro_table.tex}\n"
        "\\captionof{table}{Reproducibility appendix table.}\n"
        "\\label{tab:appendix_repro_table}\n"
        "\\end{center}\n\n"
        "\\begin{center}\n"
        "\\includegraphics[width=0.92\\linewidth]{appendix_training_loss.png}\n"
        "\\captionof{figure}{Appendix trend for exported loss-like checkpoints.}\n"
        "\\label{fig:appendix_training_loss}\n"
        "\\label{fig:appendix-training-loss}\n"
        "\\end{center}\n\n"
        "% Added to keep appendix overview headings with their content.\n"
        "\\clearpage\n"
        "\\begin{center}\n"
        "\\small\n"
        "\\textbf{Method Pipeline Overview}\\par\n"
    )
    packet = {
        "issues": [
            {
                "issue_id": "pdf_appendix_figure3_split",
                "category": "appendix_organization",
                "severity": "major",
                "title": "Appendix Figure 3 is split from its caption across pages",
                "detail": "The Figure 3 plot appears at the bottom of page 10, but its caption is pushed onto page 11, leaving page 11 nearly blank.",
                "required_action": "layout_patch",
            }
        ]
    }

    rendered_once = _apply_review_issue_packet_layout_actions(latex_text, packet)
    rendered_twice = _apply_review_issue_packet_layout_actions(rendered_once, packet)

    assert rendered_once.count("Compacted to keep Appendix Figure 3 with its caption") == 1
    assert r"\begin{minipage}{0.96\linewidth}" in rendered_once
    assert (
        r"\includegraphics[width=0.92\linewidth,height=0.18\textheight,keepaspectratio]{appendix_training_loss.png}"
        in rendered_once
    )
    assert rendered_once.index("appendix_training_loss.png") < rendered_once.index(
        r"\captionof{figure}{Appendix trend for exported loss-like checkpoints.}"
    )
    assert rendered_once.index(r"\captionof{figure}") < rendered_once.index(
        r"\label{fig:appendix_training_loss}"
    )
    assert rendered_once == rendered_twice


def test_review_issue_packet_appendix_compaction_preserves_repro_table_star_float():
    latex_text = (
        "\\section{Conclusion}\nMain text.\n"
        "\\appendix\n"
        "\\section{Additional Experimental Details}\n"
        "\\begin{table*}[t]\n"
        "\\centering\n"
        "\\begin{tabularx}{\\textwidth}{@{}Y Y Y@{}}Field & Value & Evidence \\\\ \\end{tabularx}\n"
        "\\caption{Appendix reproducibility summary covering dataset partitions.}\n"
        "\\label{tab:appendix_repro_table}\n"
        "\\end{table*}\n\n"
        "\\begin{figure*}[t]\n"
        "\\centering\n"
        "\\includegraphics[width=0.82\\textwidth]{appendix_training_loss.png}\n"
        "\\caption{Appendix trend for exported loss-like checkpoints.}\n"
        "\\label{fig:appendix_training_loss}\n"
        "\\end{figure*}\n"
    )
    packet = {
        "artifact_actions": [
            {"action_id": "compact_appendix_backmatter_layout"}
        ]
    }

    rendered = _apply_review_issue_packet_layout_actions(latex_text, packet)

    assert r"\begin{table*}[t]" in rendered
    assert r"\begin{tabularx}{\textwidth}" in rendered
    assert r"\label{tab:appendix_repro_table}" in rendered
    assert r"\captionof{table}{Appendix reproducibility summary" not in rendered
    assert r"\captionof{figure}{Appendix trend for exported loss-like checkpoints.}" in rendered


def test_vlm_openai_gpt_5_4_is_treated_as_vision_capable():
    assert model_supports_images("gpt-5.4") is True
    client, client_model = create_vlm_client("gpt-5.4")
    assert client_model == "gpt-5.4"
    assert hasattr(client, "chat")


def test_openai_response_wrapper_accepts_responses_style_output_blocks():
    wrapped = llm_module._wrap_openai_response(
        "gpt-5.4",
        {
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "Table 4 is stranded on a mostly empty page.",
                        }
                    ],
                }
            ],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
            },
        },
    )

    assert wrapped.choices
    assert wrapped.choices[0].message.content == "Table 4 is stranded on a mostly empty page."


def test_openai_compat_retries_with_string_image_url_on_invalid_format(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error",
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        image_item = json["messages"][0]["content"][1]
        if isinstance(image_item.get("image_url"), dict):
            return _FakeResponse(
                status_code=400,
                payload={
                    "error": {
                        "message": (
                            "Invalid 'input[1].content[1].image_url'. "
                            "Expected a valid URL, but got a value with an invalid format."
                        )
                    }
                },
            )
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [
                    {
                        "message": {
                            "content": "retry succeeded",
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                },
            },
        )

    monkeypatch.setattr(llm_module.requests, "post", _fake_post)

    response = llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.4",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this table"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,AAAA",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
    )

    assert response.choices[0].message.content == "retry succeeded"
    assert len(calls) == 2
    assert isinstance(calls[0]["messages"][0]["content"][1]["image_url"], dict)
    assert calls[1]["messages"][0]["content"][1]["image_url"] == "data:image/jpeg;base64,AAAA"


def test_openai_compat_retries_with_string_image_url_on_generic_bad_request(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error",
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        image_item = json["messages"][0]["content"][1]
        if isinstance(image_item.get("image_url"), dict):
            return _FakeResponse(
                status_code=400,
                payload={
                    "error": {
                        "message": "Bad request: messages content image_url is not accepted in this shape."
                    }
                },
            )
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [{"message": {"content": "retry succeeded"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(llm_module.requests, "post", _fake_post)

    response = llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.5",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this figure"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,AAAA",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
    )

    assert response.choices[0].message.content == "retry succeeded"
    assert len(calls) == 2
    assert isinstance(calls[0]["messages"][0]["content"][1]["image_url"], dict)
    assert calls[1]["messages"][0]["content"][1]["image_url"] == "data:image/jpeg;base64,AAAA"


def test_openai_compat_retries_when_error_payload_is_returned_with_http_200(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error",
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        image_item = json["messages"][0]["content"][1]
        if isinstance(image_item.get("image_url"), dict):
            return _FakeResponse(
                status_code=200,
                payload={
                    "error": {
                        "message": (
                            "Invalid 'input[1].content[1].image_url'. "
                            "Expected a valid URL, but got a value with an invalid format."
                        )
                    }
                },
            )
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [
                    {
                        "message": {
                            "content": "retry succeeded",
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                },
            },
        )

    monkeypatch.setattr(llm_module.requests, "post", _fake_post)

    response = llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.4",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this table"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,AAAA",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
    )

    assert response.choices[0].message.content == "retry succeeded"
    assert len(calls) == 2
    assert isinstance(calls[0]["messages"][0]["content"][1]["image_url"], dict)
    assert calls[1]["messages"][0]["content"][1]["image_url"] == "data:image/jpeg;base64,AAAA"


def test_openai_compat_retries_with_responses_style_input_image_after_string_retry(
    monkeypatch,
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error",
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        image_item = json["messages"][0]["content"][1]
        if isinstance(image_item.get("image_url"), dict):
            return _FakeResponse(
                status_code=200,
                payload={
                    "error": {
                        "message": (
                            "Invalid 'input[1].content[1].image_url'. "
                            "Expected a valid URL, but got a value with an invalid format."
                        )
                    }
                },
            )
        if image_item.get("type") == "image_url":
            return _FakeResponse(
                status_code=200,
                payload={
                    "error": {
                        "message": (
                            "Missing mutually exclusive parameters: 'input[1].content[1]'. "
                            "Ensure you are providing exactly one of: 'file_id' or 'image_url'."
                        )
                    }
                },
            )
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [
                    {
                        "message": {
                            "content": "responses-style retry succeeded",
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                },
            },
        )

    monkeypatch.setattr(llm_module.requests, "post", _fake_post)

    response = llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.4",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this figure"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,AAAA",
                            "detail": "low",
                        },
                    },
                ],
            }
        ],
    )

    assert response.choices[0].message.content == "responses-style retry succeeded"
    assert len(calls) == 3
    assert isinstance(calls[0]["messages"][0]["content"][1]["image_url"], dict)
    assert calls[1]["messages"][0]["content"][1]["image_url"] == "data:image/jpeg;base64,AAAA"
    assert calls[2]["messages"][0]["content"][0]["type"] == "input_text"
    assert calls[2]["messages"][0]["content"][1]["type"] == "input_image"
    assert calls[2]["messages"][0]["content"][1]["image_url"] == "data:image/jpeg;base64,AAAA"


def test_openai_compat_retries_after_dropping_rejected_seed_parameter(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class _FakeResponse:
        def __init__(self, *, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error",
                    response=self,
                )

    calls = []

    def _fake_post(_url, headers=None, json=None, timeout=None):
        del headers, timeout
        calls.append(json)
        if "seed" in json:
            return _FakeResponse(
                status_code=400,
                payload={
                    "error": {
                        "message": "Bad request: unsupported parameter 'seed'."
                    }
                },
            )
        return _FakeResponse(
            status_code=200,
            payload={
                "choices": [{"message": {"content": "seedless retry succeeded"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(llm_module.requests, "post", _fake_post)

    response = llm_module._OpenAICompatChatCompletions().create(
        model="gpt-5.5",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "review this figure"},
                ],
            }
        ],
        temperature=0.0,
        max_tokens=900,
        seed=0,
    )

    assert response.choices[0].message.content == "seedless retry succeeded"
    assert len(calls) == 2
    assert calls[0]["seed"] == 0
    assert "seed" not in calls[1]
    assert calls[1]["temperature"] == 0.0
    assert calls[1]["max_completion_tokens"] == 900


def test_get_response_from_vlm_handles_normalized_openai_output_without_choices(
    monkeypatch,
):
    monkeypatch.setattr(
        vlm_module,
        "model_supports_images",
        lambda _model: True,
    )
    monkeypatch.setattr(
        vlm_module,
        "make_vlm_call",
        lambda *args, **kwargs: llm_module._wrap_openai_response(
            "gpt-5.4",
            {
                "output_text": "Layout looks sparse; merge this singleton appendix table.",
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                },
            },
        ),
    )

    content, history = vlm_module.get_response_from_vlm(
        "prompt",
        [],
        object(),
        "gpt-5.4",
        "system",
    )

    assert "singleton appendix table" in content
    assert history[-1]["role"] == "assistant"
    assert "singleton appendix table" in history[-1]["content"]


def test_generate_vlm_img_selection_review_falls_back_when_json_parse_fails(monkeypatch):
    monkeypatch.setattr(perform_vlm_review_module, "model_supports_images", lambda _model: True)
    monkeypatch.setattr(
        perform_vlm_review_module,
        "get_response_from_vlm",
        lambda *args, **kwargs: ("Layout looks sparse. Table 4 appears stranded on its own page.", []),
    )
    monkeypatch.setattr(
        perform_vlm_review_module,
        "extract_json_between_markers",
        lambda _content: None,
    )

    review = perform_vlm_review_module.generate_vlm_img_selection_review(
        {"images": ["fake.png"], "caption": "Table 4.", "main_text_figrefs": []},
        "abstract",
        "gpt-5.4",
        object(),
        "references begin on page 8",
    )

    assert isinstance(review, dict)
    assert "Overall_comments" in review
    assert "Table 4 appears stranded" in review["Overall_comments"]


def test_selection_review_targets_prioritizes_sparse_pages_and_tables():
    targets = perform_vlm_review_module._selection_review_targets(
        [
            {"img_name": "figure_1", "visual_type": "figure", "page_number": 7, "caption": "Figure 1"},
            {"img_name": "table_1", "visual_type": "table", "page_number": 7, "caption": "Table 1"},
            {"img_name": "page_layout_7", "visual_type": "page_layout", "page_number": 7, "caption": "Page 7"},
            {"img_name": "table_4", "visual_type": "table", "page_number": 10, "caption": "Table 4"},
            {"img_name": "page_layout_10", "visual_type": "page_layout", "page_number": 10, "caption": "Page 10"},
            {"img_name": "figure_2", "visual_type": "figure", "page_number": 9, "caption": "Figure 2"},
        ],
        max_items=4,
    )

    assert [item["img_name"] for item in targets] == [
        "page_layout_10",
        "page_layout_7",
        "table_4",
        "table_1",
    ]


def test_selection_review_targets_can_prefer_page_layout_items():
    targets = perform_vlm_review_module._selection_review_targets(
        [
            {"img_name": "table_4", "visual_type": "table", "page_number": 10, "caption": "Table 4"},
            {"img_name": "page_layout_10", "visual_type": "page_layout", "page_number": 10, "caption": "Page 10"},
            {"img_name": "page_layout_8", "visual_type": "page_layout", "page_number": 8, "caption": "Page 8"},
        ],
        max_items=3,
        preferred_visual_types=("page_layout",),
    )

    assert [item["img_name"] for item in targets] == [
        "page_layout_10",
        "page_layout_8",
    ]


def test_expand_selection_targets_with_page_companions_adds_same_page_table_and_figure():
    primary = [
        {
            "img_name": "page_layout_7",
            "visual_type": "page_layout",
            "page_number": 7,
            "caption": "Page 7",
        }
    ]
    all_items = [
        *primary,
        {
            "img_name": "table_1",
            "visual_type": "table",
            "page_number": 7,
            "caption": "Table 1",
        },
        {
            "img_name": "figure_1",
            "visual_type": "figure",
            "page_number": 7,
            "caption": "Figure 1",
        },
        {
            "img_name": "page_layout_8",
            "visual_type": "page_layout",
            "page_number": 8,
            "caption": "Page 8",
        },
    ]

    expanded = perform_vlm_review_module._expand_selection_targets_with_page_companions(
        primary,
        all_items,
        max_total_items=3,
        companions_per_page=2,
    )

    assert [item["img_name"] for item in expanded] == [
        "page_layout_7",
        "table_1",
        "figure_1",
    ]


def test_selection_review_targets_prioritizes_main_text_pages_before_appendix_when_references_known():
    targets = perform_vlm_review_module._selection_review_targets(
        [
            {"img_name": "page_layout_8", "visual_type": "page_layout", "page_number": 8, "caption": "Page 8"},
            {"img_name": "page_layout_7", "visual_type": "page_layout", "page_number": 7, "caption": "Page 7"},
            {"img_name": "page_layout_5", "visual_type": "page_layout", "page_number": 5, "caption": "Page 5"},
        ],
        max_items=3,
        preferred_visual_types=("page_layout",),
        references_start_page=6,
    )

    assert [item["img_name"] for item in targets] == [
        "page_layout_5",
        "page_layout_8",
        "page_layout_7",
    ]


def test_perform_imgs_cap_ref_review_selection_keeps_partial_results_when_one_item_fails(
    monkeypatch, tmp_path
):
    pdf_path = tmp_path / "draft.pdf"
    pdf_path.write_text("placeholder", encoding="utf-8")

    monkeypatch.setattr(
        perform_vlm_review_module,
        "load_paper",
        lambda _pdf_path: "# Abstract\n\nAbstract body.",
    )
    monkeypatch.setattr(
        perform_vlm_review_module,
        "extract_figure_screenshots",
        lambda *_args, **_kwargs: [
            {
                "img_name": "page_layout_10",
                "visual_type": "page_layout",
                "page_number": 10,
                "caption": "Page 10",
                "images": ["page10.png"],
                "main_text_figrefs": [],
            },
            {
                "img_name": "table_4",
                "visual_type": "table",
                "page_number": 10,
                "caption": "Table 4",
                "images": ["table4.png"],
                "main_text_figrefs": [],
            },
            {
                "img_name": "figure_1",
                "visual_type": "figure",
                "page_number": 7,
                "caption": "Figure 1",
                "images": ["figure1.png"],
                "main_text_figrefs": [],
            },
        ],
    )

    def _fake_generate(img, *_args, **_kwargs):
        if img["img_name"] == "table_4":
            raise RuntimeError("transient VLM failure")
        return {"Overall_comments": f"review for {img['img_name']}"}

    monkeypatch.setattr(
        perform_vlm_review_module,
        "generate_vlm_img_selection_review",
        _fake_generate,
    )

    reviews = perform_vlm_review_module.perform_imgs_cap_ref_review_selection(
        object(),
        "gpt-5.4",
        str(pdf_path),
        "References begin on page 8.",
        max_items=3,
    )

    assert set(reviews) == {"page_layout_10"}
    assert reviews["page_layout_10"]["Overall_comments"] == "review for page_layout_10"


def test_extract_figure_screenshots_uses_table_body_width_instead_of_caption_width(
    tmp_path,
):
    pdf_path = tmp_path / "table_crop_probe.pdf"
    img_dir = tmp_path / "imgs"

    doc = perform_vlm_review_module.pymupdf.open()
    page = doc.new_page(width=600, height=800)
    page.insert_textbox(
        perform_vlm_review_module.pymupdf.Rect(70, 220, 170, 270),
        "Field\nDataset split",
        fontsize=12,
    )
    page.insert_textbox(
        perform_vlm_review_module.pymupdf.Rect(190, 220, 380, 290),
        "Value\nmemory partition: 4; evaluation partition: 9",
        fontsize=12,
    )
    page.insert_textbox(
        perform_vlm_review_module.pymupdf.Rect(400, 220, 530, 280),
        "Evidence\ndataset manifest",
        fontsize=12,
    )
    page.insert_text(
        (180, 340),
        "Table 4: Reproducibility appendix table.",
        fontsize=12,
    )
    doc.save(str(pdf_path))
    doc.close()

    extracted = perform_vlm_review_module.extract_figure_screenshots(
        str(pdf_path),
        str(img_dir),
    )
    table_item = next(item for item in extracted if item["img_name"] == "table_4")

    with Image.open(table_item["images"][0]) as img:
        width, height = img.size

    assert width > 400
    assert height > 100


def test_build_section_prompt_text_allows_literal_latex_examples_in_prompt():
    venue_config = {
        "display_name": "AAAI 2027",
        "limitations_drafting_guidance": "Keep limitations technically honest.",
    }

    rendered = _build_section_prompt_text(
        section_title="Experiments",
        venue_config=venue_config,
        core_brief_json="{}",
        research_packet_json="{}",
        section_brief_json="{}",
        section_draft_excerpt="Draft text.",
        plot_descriptions="No plots.",
    )

    assert r"\citep{...}" in rendered
    assert r"\ref{fig:tm-delta}" in rendered
    assert "Experiments" in rendered


def test_extract_reference_candidates_merges_multiple_sources_without_duplicates():
    research_packet = {
        "reference_candidates": [
            {
                "title": "Title Packet",
                "bibtex": "@article{p1,\n title = {Title Packet}\n}",
            },
            {
                "title": "Placeholder Packet",
                "bibtex": (
                    "@article{skipme,\n"
                    " title = {Placeholder Packet}\n"
                    " note = {Used here only as a placeholder?}\n"
                    "}"
                ),
            }
        ],
        "secondary_reference_candidates": [
            {
                "title": "Title Packet Secondary",
                "bibtex": "@article{ps1,\n title = {Title Packet Secondary}\n}",
            }
        ],
    }
    shared_context = {
        "reference_candidates": [
            {
                "title": "Title A",
                "bibtex": "@article{a1,\n title = {Title A}\n}",
            }
        ],
        "secondary_reference_candidates": [
            {
                "title": "Title B",
                "bibtex": "@article{b1,\n title = {Title B}\n}",
            }
        ],
    }
    appendix_support = {
        "reference_candidates": [
            {
                "title": "Title A duplicate",
                "bibtex": "@article{a1,\n title = {Title A}\n}",
            }
        ],
        "secondary_reference_candidates": [
            {
                "title": "Title C",
                "bibtex": "@article{c1,\n title = {Title C}\n}",
            }
        ],
    }
    section_inputs = {
        "related_work": {
            "reference_candidates": [
                {
                    "title": "Title D",
                    "bibtex": "@article{d1,\n title = {Title D}\n}",
                }
            ],
            "secondary_reference_candidates": [
                {
                    "title": "Title B duplicate",
                    "bibtex": "@article{b1,\n title = {Title B}\n}",
                }
            ],
        }
    }

    merged = _extract_reference_candidates(
        research_packet,
        shared_context,
        appendix_support,
        section_inputs,
    )

    assert [
        item["bibtex"].split("{", 1)[1].split(",", 1)[0]
        for item in merged
    ] == ["p1", "ps1", "d1", "b1", "a1", "c1"]


def test_sanitize_generated_latex_cleans_bad_escapes_and_main_text_artifact_ids():
    raw = (
        r"\section{Introduction}" "\n"
        r"We test \textbackslash\{\}emph\{local\_geometric\_memory\} and "
        r"\textbackslash\{\}emph\{pair-bias\}. "
        r"The effect was +2.42\textbackslash\{\}times 10\textasciicircum{}\{-5\}. "
        r"See `appendix_training_loss.png` and parameter_rows."
        "\n"
        r"\appendix" "\n"
        r"parameter_rows should stay literal here."
    )

    cleaned = _sanitize_generated_latex(raw)

    assert r"\emph{local\_geometric\_memory}" in cleaned
    assert r"\emph{pair-bias}" in cleaned
    assert r"\times 10^{-5}" in cleaned
    assert "the appendix training-loss figure" in cleaned
    assert "the appendix parameter table" in cleaned.split(r"\appendix", 1)[0]
    assert "parameter_rows should stay literal here." in cleaned.split(r"\appendix", 1)[1]


def test_should_skip_external_citation_rounds_requires_broader_local_pool(monkeypatch):
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_CITATION_EXTERNAL_POLICY", "auto")
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_CITATION_LOCAL_FIRST", True)
    monkeypatch.setattr(
        PaperConfig,
        "MULTIMODAL_CITATION_LOCAL_SKIP_MIN_CANDIDATES",
        10,
    )
    few_candidates = [{"cite_key": f"k{i}"} for i in range(8)]
    many_candidates = [{"cite_key": f"k{i}"} for i in range(10)]

    assert _should_skip_external_citation_rounds(few_candidates) is False
    assert _should_skip_external_citation_rounds(many_candidates) is True
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_CITATION_EXTERNAL_POLICY", "always")
    assert _should_skip_external_citation_rounds(many_candidates) is False


def test_build_vlm_plot_description_plan_can_refresh_heuristic_descriptions():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    figure_review = {
        "schema_version": "paper_figure_review_v1",
        "figure_reviews": [
            {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "visual_summary": "Heuristic summary.",
                "review_mode": "heuristic",
                "review_basis": ["no_vlm_review_available"],
            },
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "visual_summary": "Stable appendix summary.",
                "review_mode": "vlm",
                "review_basis": ["vlm_review_available"],
            },
        ],
    }
    existing_descriptions = perform_writeup_module._plot_descriptions_from_figure_review(
        figure_review
    )

    missing_only_plan = perform_writeup_module._build_vlm_plot_description_plan(
        plot_names=["main_ablation_effects.png", "appendix_repro_table.png"],
        figure_review=figure_review,
        existing_descriptions=existing_descriptions,
        mode="missing_only",
    )
    refresh_plan = perform_writeup_module._build_vlm_plot_description_plan(
        plot_names=["main_ablation_effects.png", "appendix_repro_table.png"],
        figure_review=figure_review,
        existing_descriptions=existing_descriptions,
        mode="missing_or_heuristic",
    )

    assert missing_only_plan["candidate_count"] == 0
    assert refresh_plan["candidates"] == ["main_ablation_effects.png"]
    assert refresh_plan["heuristic_candidate_count"] == 1


def test_writeup_visible_plot_names_prefers_main_text_figure_refs():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    plot_names = [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "appendix_repro_table.png",
    ]
    section_inputs = {
        "experiments": {
            "figure_refs": [
                "main_tm_delta_comparison.png",
                "main_ablation_effects.png",
            ]
        },
        "conclusion": {"figure_refs": []},
    }

    selected = perform_writeup_module._writeup_visible_plot_names(
        plot_names,
        section_inputs,
        figure_review={},
    )

    assert selected == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
    ]


def test_merge_vlm_plot_descriptions_into_figure_review_marks_rows_as_refreshed():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    figure_review = {
        "schema_version": "paper_figure_review_v1",
        "figure_reviews": [
            {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "visual_summary": "Heuristic summary.",
                "review_mode": "heuristic",
                "review_basis": ["deterministic_spec_validation", "no_vlm_review_available"],
            }
        ],
    }

    merged = perform_writeup_module._merge_vlm_plot_descriptions_into_figure_review(
        figure_review,
        {"main_ablation_effects.png": "VLM summary of the visible grouped ablation bars."},
    )

    row = merged["figure_reviews"][0]
    assert row["visual_summary"] == "VLM summary of the visible grouped ablation bars."
    assert row["visual_summary_source"] == "vlm_generated"
    assert "no_vlm_review_available" not in row["review_basis"]
    assert "vlm_plot_description_generated" in row["review_basis"]
    assert (
        perform_writeup_module._row_has_only_heuristic_figure_description(row)
        is False
    )

    existing_descriptions = perform_writeup_module._plot_descriptions_from_figure_review(
        merged
    )
    refresh_plan = perform_writeup_module._build_vlm_plot_description_plan(
        plot_names=["main_ablation_effects.png"],
        figure_review=merged,
        existing_descriptions=existing_descriptions,
        mode="missing_or_heuristic",
    )
    assert refresh_plan["candidate_count"] == 0


def test_generate_vlm_img_review_uses_raw_fallback_when_json_missing(monkeypatch):
    image_path = Path("dummy_vlm_plot.png")
    Image.new("RGB", (8, 8), color="white").save(image_path)
    monkeypatch.setattr(
        perform_vlm_review_module,
        "model_supports_images",
        lambda _model: True,
    )
    monkeypatch.setattr(
        perform_vlm_review_module,
        "get_response_from_vlm_once",
        lambda *args, **kwargs: ("The figure is a grouped bar chart comparing two variants.", []),
    )

    try:
        review = perform_vlm_review_module.generate_vlm_img_review(
            {"images": [str(image_path)], "caption": "A grouped bar chart."},
            "gpt-5.4",
            object(),
        )
    finally:
        image_path.unlink(missing_ok=True)

    assert review["Img_description"].startswith("The figure is a grouped bar chart")
    assert "Raw fallback used" in review["Img_review"]


def test_hydrate_template_from_markdown_uses_section_figure_refs_for_experiments():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Short experiments.

## Conclusion
Short conclusion.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=[
            "main_tm_delta_comparison.png",
            "main_ablation_effects.png",
            "appendix_training_loss.png",
            "artifact_runtime_summary.png",
        ],
        section_inputs={
            "experiments": {
                "draft_markdown": "Section-driven experiments text.",
                "figure_refs": [
                    "main_tm_delta_comparison.png",
                    "main_ablation_effects.png",
                ],
            }
        },
    )

    assert "Section-driven experiments text." in rendered
    assert "main_tm_delta_comparison.png" in rendered
    assert "main_ablation_effects.png" in rendered
    assert "appendix_training_loss.png" not in rendered
    assert "artifact_runtime_summary.png" not in rendered
    assert r"\label{fig:main_tm_delta_comparison}" in rendered
    assert r"\label{fig:main_ablation_effects}" in rendered


def test_hydrate_template_from_markdown_does_not_duplicate_raw_float_labels():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")
    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Short experiments.

## Conclusion
Short conclusion.
"""
    experiments_draft = r"""Figure~\ref{fig:tm-delta} and Table~\ref{tab:main-results} summarize the headline result.

\begin{figure}[!htbp]
\centering
\includegraphics[width=0.98\linewidth]{main_tm_delta_comparison.png}
\caption{Paired TM-score comparisons used for the headline result.}
\label{fig:tm-delta}
\end{figure}

\begin{table}[!htbp]
\centering
\includegraphics[width=0.98\linewidth]{key_result_table.png}
\caption{Primary result table used for the headline claim.}
\label{tab:main-results}
\end{table}
"""
    artifact_plan = {
        "artifacts": [
            {
                "artifact_id": "main_tm_delta_comparison",
                "artifact_type": "main_figure",
                "render_contract": {
                    "filename": "main_tm_delta_comparison.png",
                    "figure_id": "main_tm_delta_comparison",
                },
            },
            {
                "artifact_id": "main_ablation_effects",
                "artifact_type": "main_figure",
                "render_contract": {
                    "filename": "main_ablation_effects.png",
                    "figure_id": "main_ablation_effects",
                },
            },
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_result_table",
                "render_contract": {
                    "filename": "key_result_table.png",
                    "figure_id": "main_result_table",
                },
            },
        ]
    }

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=[
            "main_tm_delta_comparison.png",
            "main_ablation_effects.png",
            "key_result_table.png",
        ],
        section_inputs={
            "experiments": {
                "draft_markdown": experiments_draft,
                "figure_refs": [
                    "main_tm_delta_comparison.png",
                    "main_ablation_effects.png",
                    "key_result_table.png",
                ],
            }
        },
        artifact_plan=artifact_plan,
    )

    assert rendered.count(r"\label{fig:tm-delta}") == 1
    assert rendered.count(r"\label{tab:main-results}") == 1
    assert r"\label{fig:main_ablation_effects}" in rendered
    assert "% Added for deterministic secondary-result page separation." in rendered
    assert r"\includegraphics[width=0.98\linewidth]{main_tm_delta_comparison.png}" in rendered


def test_hydrate_template_from_markdown_removes_main_artifact_placeholders():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")
    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Figure~\\ref{fig:tm-delta} and Table~\\ref{tab:main-results} summarize the result.

[Figure: main_tm_delta_comparison]

[Figure: main_result_table]

The paragraph after the placeholders should remain.

## Conclusion
Short conclusion.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=["main_tm_delta_comparison.png", "key_result_table.png"],
        section_inputs={
            "experiments": {
                "figure_refs": [
                    "main_tm_delta_comparison.png",
                    "key_result_table.png",
                ],
            }
        },
    )

    assert "[Figure:" not in rendered
    assert "main\\_tm\\_delta\\_comparison" not in rendered
    assert "The paragraph after the placeholders should remain." in rendered
    assert r"\includegraphics[width=\linewidth]{main_tm_delta_comparison.png}" in rendered


def test_hydrate_template_from_markdown_only_inserts_approved_main_figures():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Short experiments.

## Conclusion
Short conclusion.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=[
            "main_tm_delta_comparison.png",
            "main_ablation_effects.png",
        ],
        section_inputs={
            "experiments": {
                "draft_markdown": "Section-driven experiments text.",
                "figure_refs": [
                    "main_tm_delta_comparison.png",
                    "main_ablation_effects.png",
                ],
            }
        },
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "filename": "main_tm_delta_comparison.png",
                    "role": "main",
                    "review_mode": "heuristic",
                    "claim_ids": ["claim_core_1"],
                    "visual_summary": "Approved main comparison.",
                    "axis_readability": "clear",
                    "legend_readability": "clear",
                    "caption_match": "aligned",
                    "supports_claim": True,
                    "problems": [],
                    "revision_actions": [],
                    "review_status": "approved_main_heuristic",
                },
                {
                    "figure_id": "main_ablation_effects",
                    "filename": "main_ablation_effects.png",
                    "role": "main",
                    "review_mode": "heuristic",
                    "claim_ids": ["claim_support_1"],
                    "visual_summary": "Blocked ablation figure.",
                    "axis_readability": "bad",
                    "legend_readability": "bad",
                    "caption_match": "mismatch",
                    "supports_claim": False,
                    "problems": ["Legend unreadable."],
                    "revision_actions": ["Fix the legend and rerender."],
                    "review_status": "blocked",
                },
            ],
        },
    )

    assert "main_tm_delta_comparison.png" in rendered
    assert "main_ablation_effects.png" not in rendered
    assert r"\label{fig:main_tm_delta_comparison}" in rendered
    assert r"\label{fig:main_ablation_effects}" not in rendered


def test_hydrate_template_from_markdown_can_preserve_existing_section_text():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# Simulated AI4S Paper

## Abstract
Canonical abstract text.

## Introduction
Canonical introduction text.

## Related Work
Canonical related work text.

## Methodology
Canonical methodology text.

## Experiments
Canonical experiments text.

## Conclusion
Canonical conclusion text.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=[],
        section_inputs={
            "experiments": {
                "draft_markdown": "Section-driven experiments text.",
                "figure_refs": [],
            }
        },
        prefer_section_input_drafts=False,
    )

    assert "Canonical experiments text." in rendered
    assert "Section-driven experiments text." not in rendered


def test_hydrate_template_from_markdown_prefers_artifact_plan_caption_semantics():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Short experiments.

## Conclusion
Short conclusion.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=["main_tm_delta_comparison.png"],
        section_inputs={
            "experiments": {
                "draft_markdown": "Section-driven experiments text.",
                "figure_refs": ["main_tm_delta_comparison.png"],
            }
        },
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "filename": "main_tm_delta_comparison.png",
                    "role": "main",
                    "review_status": "approved_main_heuristic",
                    "visual_summary": "Generic approved figure summary.",
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "caption_intent": "Generic main-result comparison for the exported target metric.",
                    "render_contract": {
                        "filename": "main_tm_delta_comparison.png",
                        "caption_stub": "Fallback generic comparison caption.",
                    },
                    "compatibility_aliases": ["main_tm_delta_comparison.png"],
                }
            ],
        },
    )

    assert "Generic main-result comparison for the exported target metric." in rendered
    assert "TM-score delta" not in rendered


def test_figure_caption_context_ignores_compatibility_aliases_for_main_hydration():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    caption = perform_writeup_module._figure_caption_from_context(
        "legacy_alias.png",
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "caption_intent": "Primary caption intent should only bind to the primary filename.",
                    "compatibility_aliases": ["legacy_alias.png"],
                    "render_contract": {
                        "filename": "main_tm_delta_comparison.png",
                        "caption_stub": "Primary filename fallback.",
                    },
                }
            ],
        },
        figure_review={},
    )

    assert "Primary caption intent should only bind" not in caption
    assert "Legacy alias" in caption or "legacy alias" in caption.lower()


def test_figure_caption_filename_fallbacks_stay_domain_generic():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    captions = {
        name: perform_writeup_module._figure_caption_from_filename(name)
        for name in (
            "main_tm_delta_comparison.png",
            "appendix_method_pipeline.png",
            "appendix_leakage_control.png",
            "appendix_repro_table.png",
        )
    }

    serialized = " ".join(captions.values()).lower()
    assert "tm-score" not in serialized
    assert "memory bank" not in serialized
    assert "pair-bias" not in serialized
    assert "homology" not in serialized
    assert "matched baseline-versus-model comparison" in captions[
        "main_tm_delta_comparison.png"
    ].lower()


def test_perform_writeup_fallback_consumes_section_inputs(monkeypatch, tmp_path):
    template_dir = Path("core/multimodal_writeup/templates/aaai_2027")
    base_folder = tmp_path / "paper_pkg"
    base_folder.mkdir()
    (base_folder / "figures").mkdir()
    (base_folder / "paper.md").write_text(
        "# Draft\n\n## Introduction\nOriginal introduction.\n",
        encoding="utf-8",
    )
    writeup_inputs_dir = base_folder / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    sections_dir.mkdir(parents=True)

    shared_context_path = writeup_inputs_dir / "shared_context.json"
    shared_context_path.write_text(json.dumps({}), encoding="utf-8")
    appendix_support_path = writeup_inputs_dir / "appendix_support.json"
    appendix_support_path.write_text(json.dumps({}), encoding="utf-8")
    introduction_path = sections_dir / "introduction.json"
    introduction_path.write_text(
        json.dumps(
            {
                "section_key": "introduction",
                "section_title": "Introduction",
                "must_cover": ["Use the section input introduction text."],
                "evidence_refs": [],
                "table_refs": [],
                "figure_refs": [],
                "appendix_refs": [],
                "draft_markdown": "Section-input introduction text.",
            }
        ),
        encoding="utf-8",
    )
    manifest_path = writeup_inputs_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "shared_context_json": str(shared_context_path),
                "appendix_support_json": str(appendix_support_path),
                "section_inputs": {
                    "introduction": str(introduction_path),
                },
            }
        ),
        encoding="utf-8",
    )

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.compile_latex",
        _fake_compile_latex,
    )

    assert perform_writeup(str(base_folder), no_writing=True) is True
    rendered = (base_folder / "latex" / "template.tex").read_text(encoding="utf-8")
    assert "Section-input introduction text." in rendered


def test_perform_writeup_fallback_only_inserts_approved_main_figures(
    monkeypatch, tmp_path
):
    base_folder = tmp_path / "paper_pkg"
    base_folder.mkdir()
    figures_dir = base_folder / "figures"
    figures_dir.mkdir()
    (figures_dir / "main_tm_delta_comparison.png").write_bytes(b"png")
    (figures_dir / "main_ablation_effects.png").write_bytes(b"png")
    (base_folder / "paper.md").write_text(
        "# Draft\n\n## Experiments\nOriginal experiments.\n",
        encoding="utf-8",
    )
    writeup_inputs_dir = base_folder / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    sections_dir.mkdir(parents=True)

    shared_context_path = writeup_inputs_dir / "shared_context.json"
    shared_context_path.write_text(json.dumps({}), encoding="utf-8")
    appendix_support_path = writeup_inputs_dir / "appendix_support.json"
    appendix_support_path.write_text(json.dumps({}), encoding="utf-8")
    experiments_path = sections_dir / "experiments.json"
    experiments_path.write_text(
        json.dumps(
            {
                "section_key": "experiments",
                "section_title": "Experiments",
                "must_cover": ["Use the approved experiments figure only."],
                "evidence_refs": [],
                "table_refs": [],
                "figure_refs": [
                    "main_tm_delta_comparison.png",
                    "main_ablation_effects.png",
                ],
                "appendix_refs": [],
                "draft_markdown": "Section-input experiments text.",
            }
        ),
        encoding="utf-8",
    )
    figure_review_path = base_folder / "figure_review.json"
    figure_review_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_figure_review_v1",
                "figure_reviews": [
                    {
                        "figure_id": "main_tm_delta_comparison",
                        "filename": "main_tm_delta_comparison.png",
                        "role": "main",
                        "claim_ids": ["claim_core_1"],
                        "visual_summary": "Approved main comparison.",
                        "axis_readability": "clear",
                        "legend_readability": "clear",
                        "caption_match": "aligned",
                        "supports_claim": True,
                        "problems": [],
                        "revision_actions": [],
                        "review_status": "approved_main",
                    },
                    {
                        "figure_id": "main_ablation_effects",
                        "filename": "main_ablation_effects.png",
                        "role": "main",
                        "claim_ids": ["claim_support_1"],
                        "visual_summary": "Blocked ablation comparison.",
                        "axis_readability": "bad",
                        "legend_readability": "bad",
                        "caption_match": "mismatch",
                        "supports_claim": False,
                        "problems": ["Legend unreadable."],
                        "revision_actions": ["Fix the legend and rerender."],
                        "review_status": "blocked",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    manifest_path = writeup_inputs_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "shared_context_json": str(shared_context_path),
                "appendix_support_json": str(appendix_support_path),
                "figure_review_json": "../figure_review.json",
                "section_inputs": {
                    "experiments": str(experiments_path),
                },
            }
        ),
        encoding="utf-8",
    )

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.compile_latex",
        _fake_compile_latex,
    )

    assert perform_writeup(str(base_folder), no_writing=True) is True
    rendered = (base_folder / "latex" / "template.tex").read_text(encoding="utf-8")
    assert "main_tm_delta_comparison.png" in rendered
    assert "main_ablation_effects.png" not in rendered


def test_perform_writeup_no_writing_fails_closed_on_consistency_fail(
    monkeypatch, tmp_path
):
    base_folder = tmp_path / "paper_pkg"
    base_folder.mkdir()
    figures_dir = base_folder / "figures"
    figures_dir.mkdir()
    (figures_dir / "main_tm_delta_comparison.png").write_bytes(b"png")
    (base_folder / "paper.md").write_text(
        "# Draft\n\n## Experiments\nOriginal experiments.\n",
        encoding="utf-8",
    )
    writeup_inputs_dir = base_folder / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    sections_dir.mkdir(parents=True)

    shared_context_path = writeup_inputs_dir / "shared_context.json"
    shared_context_path.write_text(json.dumps({}), encoding="utf-8")
    appendix_support_path = writeup_inputs_dir / "appendix_support.json"
    appendix_support_path.write_text(json.dumps({}), encoding="utf-8")
    experiments_path = sections_dir / "experiments.json"
    experiments_path.write_text(
        json.dumps(
            {
                "section_key": "experiments",
                "section_title": "Experiments",
                "must_cover": ["Use the deterministic experiments text."],
                "evidence_refs": [],
                "table_refs": [],
                "figure_refs": ["main_tm_delta_comparison.png"],
                "appendix_refs": [],
                "draft_markdown": "Section-input experiments text.",
            }
        ),
        encoding="utf-8",
    )
    research_packet_path = base_folder / "research_packet.json"
    research_packet_path.write_text(
        json.dumps({"schema_version": "paper_research_packet_v1"}),
        encoding="utf-8",
    )
    evidence_ledger_path = base_folder / "evidence_ledger.json"
    evidence_ledger_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_evidence_ledger_v1",
                "evidence_rows": [
                    {
                        "evidence_id": "final_metric_1",
                        "source_artifact": "report.md",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    claim_graph_path = base_folder / "claim_graph.json"
    claim_graph_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_claim_graph_v1",
                "claims": [
                    {
                        "claim_id": "claim_core_1",
                        "supporting_evidence_ids": ["final_metric_1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    artifact_plan_path = base_folder / "artifact_plan.json"
    artifact_plan_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_artifact_plan_v1",
                "artifacts": [
                    {
                        "artifact_id": "main_tm_delta_comparison",
                        "artifact_type": "main_figure",
                        "claim_ids": ["claim_core_1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    figure_review_path = base_folder / "figure_review.json"
    figure_review_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_figure_review_v1",
                "figure_reviews": [
                    {
                        "figure_id": "main_tm_delta_comparison",
                        "filename": "main_tm_delta_comparison.png",
                        "role": "main",
                        "review_status": "blocked",
                        "problems": ["Legend unreadable."],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    manifest_path = writeup_inputs_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "shared_context_json": str(shared_context_path),
                "appendix_support_json": str(appendix_support_path),
                "research_packet_json": "../research_packet.json",
                "evidence_ledger_json": "../evidence_ledger.json",
                "claim_graph_json": "../claim_graph.json",
                "artifact_plan_json": "../artifact_plan.json",
                "figure_review_json": "../figure_review.json",
                "section_inputs": {
                    "experiments": str(experiments_path),
                },
            }
        ),
        encoding="utf-8",
    )

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.compile_latex",
        _fake_compile_latex,
    )

    assert perform_writeup(str(base_folder), no_writing=True) is False
    consistency_report = json.loads(
        (base_folder / "consistency_report.json").read_text(encoding="utf-8")
    )
    assert consistency_report["status"] == "fail"


def test_build_consistency_report_ignores_unreferenced_blocked_main_figures():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text="\\section{Experiments} No referenced blocked figures appear in the final manuscript.",
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "filename": "main_tm_delta_comparison.png",
                    "role": "main",
                    "review_status": "blocked",
                    "problems": ["Planner could not build this figure from the current rows."],
                }
            ],
        },
        section_inputs={
            "experiments": {
                "figure_refs": [],
            }
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [{"claim_id": "claim_core_1"}],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "render_contract": {"filename": "main_tm_delta_comparison.png"},
                },
                {
                    "artifact_id": "main_ablation_effects",
                    "artifact_type": "main_figure",
                    "render_contract": {"filename": "main_ablation_effects.png"},
                },
            ],
        },
        evidence_architecture_active=True,
    )

    assert consistency_report["status"] == "pass"
    assert consistency_report["issues"] == []


def test_build_consistency_report_flags_abstract_numbers_without_evidence_backlinks():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text="\\begin{abstract}The model reaches 0.99 RMSD in the abstract claim.\\end{abstract}\\section{Experiments} Supporting experiment text.",
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "filename": "main_tm_delta_comparison.png",
                    "role": "main",
                    "review_status": "approved_main",
                }
            ],
        },
        section_inputs={
            "abstract": {
                "draft_markdown": "The model reaches 0.99 RMSD in the abstract claim.",
                "claim_refs": ["claim_core_1"],
                "allowed_artifact_refs": ["main_tm_delta_comparison"],
                "evidence_ids": ["paired_metric_1"],
            },
            "experiments": {
                "figure_refs": ["main_tm_delta_comparison.png"],
            },
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "supporting_evidence_ids": ["paired_metric_1"],
                    "claim_strength": "moderate",
                    "main_text_eligible": True,
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "artifact_purpose": "main_result",
                    "placement": "experiments",
                    "claim_ids": ["claim_core_1"],
                    "source_evidence_ids": ["paired_metric_1"],
                    "render_contract": {"filename": "main_tm_delta_comparison.png"},
                }
            ],
        },
        evidence_architecture_active=True,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "paired_metric_1",
                    "metric_name": "rmsd_mean",
                    "metric_value": 0.42,
                    "target_count": 9,
                    "seed_scope": "single_seed",
                }
            ],
        },
    )

    issue = next(
        item
        for item in consistency_report["issues"]
        if item["issue_id"] == "abstract::unsupported_numeric_values"
    )

    assert consistency_report["status"] == "fail"
    assert issue["section_refs"] == ["abstract"]
    assert issue["claim_refs"] == ["claim_core_1"]
    assert issue["artifact_refs"] == ["main_tm_delta_comparison"]
    assert issue["evidence_refs"] == ["paired_metric_1"]
    assert "0.99" in issue["related_units"]


def test_build_consistency_report_accepts_signed_abstract_numbers_when_evidence_matches():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text=(
            "\\begin{abstract}"
            "The controlled comparison shows small gains (+0.0095 and +0.0042) "
            "but reverses sign on the mini panel (-0.0011)."
            "\\end{abstract}"
            "\\section{Experiments} Supporting experiment text."
        ),
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [],
        },
        section_inputs={
            "abstract": {
                "draft_markdown": (
                    "The controlled comparison shows small gains (+0.0095 and +0.0042) "
                    "but reverses sign on the mini panel (-0.0011)."
                ),
                "claim_refs": ["claim_core_1"],
                "allowed_artifact_refs": [],
                "evidence_ids": [
                    "final_metric_3",
                    "final_metric_4",
                    "final_metric_5",
                ],
            },
            "experiments": {
                "figure_refs": [],
            },
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "supporting_evidence_ids": ["paired_metric_1"],
                    "claim_strength": "moderate",
                    "main_text_eligible": True,
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_result_table",
                    "artifact_type": "main_figure",
                    "artifact_purpose": "main_result",
                    "placement": "experiments",
                    "claim_ids": ["claim_core_1"],
                    "source_evidence_ids": [
                        "final_metric_3",
                        "final_metric_4",
                        "final_metric_5",
                    ],
                    "render_contract": {"filename": "main_result_table.png"},
                }
            ],
        },
        evidence_architecture_active=True,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "final_metric_3",
                    "metric_name": "local_memory_branch_primary_tm_gain_vs_backbone",
                    "metric_value": 0.00951933862516885,
                    "target_count": 4,
                    "seed_scope": "single_seed",
                },
                {
                    "evidence_id": "final_metric_4",
                    "metric_name": "local_memory_branch_combined_tm_gain_vs_backbone",
                    "metric_value": 0.004190470729863706,
                    "target_count": 4,
                    "seed_scope": "single_seed",
                },
                {
                    "evidence_id": "final_metric_5",
                    "metric_name": "local_memory_branch_casp14_tm_gain_vs_backbone",
                    "metric_value": -0.0011383971654414377,
                    "target_count": 4,
                    "seed_scope": "single_seed",
                }
            ],
        },
    )

    issue_ids = {issue["issue_id"] for issue in consistency_report["issues"]}
    assert consistency_report["status"] == "pass"
    assert "abstract::unsupported_numeric_values" not in issue_ids


def test_build_consistency_report_accepts_paired_baseline_and_model_numbers():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text=(
            "\\begin{abstract}"
            "The paired table reports a 0.5577 baseline, 0.5619 model score, "
            "and +0.0042 delta."
            "\\end{abstract}"
            "\\section{Experiments} Supporting experiment text."
        ),
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [],
        },
        section_inputs={
            "abstract": {
                "draft_markdown": (
                    "The paired table reports a 0.5577 baseline, 0.5619 model score, "
                    "and +0.0042 delta."
                ),
                "claim_refs": ["claim_core_1"],
                "allowed_artifact_refs": [],
                "evidence_ids": ["paired_metric_2"],
            },
            "experiments": {
                "figure_refs": [],
            },
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "supporting_evidence_ids": ["paired_metric_2"],
                    "claim_strength": "moderate",
                    "main_text_eligible": True,
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_result_table",
                    "artifact_type": "main_result_table",
                    "artifact_purpose": "main_result",
                    "placement": "experiments",
                    "claim_ids": ["claim_core_1"],
                    "source_evidence_ids": ["paired_metric_2"],
                    "render_contract": {"filename": "main_result_table.png"},
                }
            ],
        },
        evidence_architecture_active=True,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "paired_metric_2",
                    "metric_name": "tm_score_mean",
                    "baseline_value": 0.5577495527975124,
                    "model_value": 0.561940023527376,
                    "delta": 0.004190470729863706,
                    "target_count": 8,
                    "seed_scope": "single_seed",
                }
            ],
        },
    )

    issue_ids = {issue["issue_id"] for issue in consistency_report["issues"]}
    assert consistency_report["status"] == "pass"
    assert "abstract::unsupported_numeric_values" not in issue_ids


def test_main_experiment_evidence_rows_ignore_diagnostic_or_rejected_main_source_ids():
    selected_rows = _main_experiment_evidence_rows(
        [
            {
                "evidence_id": "paired_metric_1",
                "recommended_usage": "diagnostic_only",
                "promotion_status": "validated_diagnostic",
            },
            {
                "evidence_id": "paired_metric_2",
                "recommended_usage": "main",
                "promotion_status": "rejected_for_claim",
            },
            {
                "evidence_id": "paired_metric_3",
                "recommended_usage": "main",
                "promotion_status": "validated_main_candidate",
            },
        ],
        {
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "main_text_eligible": True,
                    "source_evidence_ids": [
                        "paired_metric_1",
                        "paired_metric_2",
                        "paired_metric_3",
                    ],
                }
            ],
        },
    )

    assert [row["evidence_id"] for row in selected_rows] == ["paired_metric_3"]


def test_build_consistency_report_accepts_main_baseline_artifact_with_paired_evidence():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text=(
            r"\section{Experiments}\n"
            r"\begin{figure}\includegraphics{figures/main_tm_delta_comparison.png}\end{figure}\n"
            r"Compared with the backbone baseline, the model improves TM-score.\n"
        ),
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "filename": "main_tm_delta_comparison.png",
                    "role": "main",
                    "review_status": "approved_main_heuristic",
                }
            ],
        },
        section_inputs={
            "experiments": {
                "figure_refs": ["main_tm_delta_comparison.png"],
                "claim_refs": ["claim_core_1"],
                "allowed_artifact_refs": ["main_tm_delta_comparison"],
                "evidence_ids": ["paired_metric_1"],
            },
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "supporting_evidence_ids": ["paired_metric_1"],
                    "claim_strength": "moderate",
                    "main_text_eligible": True,
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "artifact_purpose": "main_result",
                    "placement": "experiments",
                    "claim_ids": ["claim_core_1"],
                    "source_evidence_ids": ["paired_metric_1"],
                    "render_contract": {
                        "filename": "main_tm_delta_comparison.png",
                        "title": "Matched baseline versus model TM-score comparison",
                        "caption_stub": "Baseline versus model TM-score rows.",
                    },
                    "caption_intent": "Compare the baseline and model TM-score rows.",
                }
            ],
        },
        evidence_architecture_active=True,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "paired_metric_1",
                    "metric_name": "tm_score_mean",
                    "source_metric_name": "local_memory_branch_primary_tm_gain_vs_backbone",
                    "metric_value": 0.6727,
                    "baseline": "esmfold_backbone_only",
                    "baseline_value": 0.6632,
                    "model_value": 0.6727,
                    "delta": 0.0095,
                    "target_count": 4,
                    "seed_scope": "single_seed",
                    "source_artifact": "final_closure.json",
                }
            ],
        },
    )

    issue_ids = {issue["issue_id"] for issue in consistency_report["issues"]}
    assert "artifact::main_tm_delta_comparison::baseline_alignment" not in issue_ids


def test_build_consistency_report_uses_final_latex_not_stale_section_inputs():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text=(
            "\\begin{abstract}A compact abstract with no risky numbers.\\end{abstract}"
            "\\section{Experiments} "
            "The exported package contains compact quantitative evidence for the current experiment outcome."
        ),
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [],
        },
        section_inputs={
            "abstract": {
                "draft_markdown": "Stale abstract text claims 0.99 performance.",
                "claim_refs": [],
                "allowed_artifact_refs": [],
                "evidence_ids": [],
            },
            "experiments": {
                "claim_refs": [],
                "figure_refs": [],
            },
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "claim_text": "The exported package contains compact quantitative evidence for the current experiment outcome.",
                    "claim_strength": "weak",
                    "writeup_disposition": "limitations",
                    "main_text_eligible": False,
                    "supporting_evidence_ids": ["final_metric_1"],
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [],
        },
        evidence_architecture_active=True,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "final_metric_1",
                    "metric_name": "rmsd_mean",
                    "metric_value": 0.42,
                    "target_count": 9,
                    "seed_scope": "single_seed",
                }
            ],
        },
    )

    issue_ids = {issue["issue_id"] for issue in consistency_report["issues"]}
    assert "abstract::unsupported_numeric_values" not in issue_ids
    assert "claim::claim_core_1::main_text_ineligible" in issue_ids


def test_build_consistency_report_surfaces_counter_evidence_with_backlinks():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    consistency_report = perform_writeup_module._build_consistency_report(
        latex_text="\\section{Experiments} Controlled comparison text.",
        figure_review={
            "schema_version": "paper_figure_review_v1",
            "figure_reviews": [],
        },
        section_inputs={
            "experiments": {
                "claim_refs": ["claim_core_1"],
                "figure_refs": [],
            }
        },
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "claim_text": "Controlled comparison text.",
                    "claim_strength": "moderate",
                    "writeup_disposition": "main_text",
                    "main_text_eligible": True,
                    "supporting_evidence_ids": ["paired_metric_1"],
                    "counter_evidence_ids": ["counter_metric_1"],
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [],
        },
        evidence_architecture_active=True,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {"evidence_id": "paired_metric_1", "metric_value": 0.42, "target_count": 9, "seed_scope": "single_seed"},
                {"evidence_id": "counter_metric_1", "metric_value": 0.39, "target_count": 9, "seed_scope": "single_seed"},
            ],
        },
    )

    issue = next(
        item
        for item in consistency_report["issues"]
        if item["issue_id"] == "claim::claim_core_1::counter_evidence"
    )
    assert issue["severity"] == "warning"
    assert issue["claim_refs"] == ["claim_core_1"]
    assert issue["evidence_refs"] == ["counter_metric_1"]


def test_build_final_provenance_map_resolves_compatibility_aliases():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    provenance_map = perform_writeup_module._build_final_provenance_map(
        latex_text=(
            "\\section{Experiments}"
            "\\begin{figure}\\includegraphics{legacy_alias.png}\\caption{Alias figure.}\\end{figure}"
        ),
        claim_graph={
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_type": "core_claim",
                    "claim_text": "Main claim.",
                    "supporting_evidence_ids": ["paired_metric_1"],
                }
            ],
        },
        artifact_plan={
            "schema_version": "paper_artifact_plan_v1",
            "artifacts": [
                {
                    "artifact_id": "main_tm_delta_comparison",
                    "artifact_type": "main_figure",
                    "claim_ids": ["claim_core_1"],
                    "source_evidence_ids": ["paired_metric_1"],
                    "compatibility_aliases": ["legacy_alias.png"],
                    "render_contract": {"filename": "main_tm_delta_comparison.png"},
                }
            ],
        },
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {"evidence_id": "paired_metric_1", "source_artifact": "report.md"}
            ],
        },
    )

    claim_unit = next(
        unit for unit in provenance_map["paper_units"] if unit["paper_unit_id"] == "claim::claim_core_1"
    )
    artifact_unit = next(
        unit
        for unit in provenance_map["paper_units"]
        if unit["paper_unit_id"] == "artifact::main_tm_delta_comparison"
    )
    assert claim_unit["figure_ids"] == ["main_tm_delta_comparison"]
    assert artifact_unit["figure_ids"] == ["main_tm_delta_comparison"]


def test_hydrate_template_from_markdown_consumes_appendix_brief():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Short experiments.

## Conclusion
Short conclusion.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=[],
        appendix_support={},
        appendix_brief={
            "stage_hypothesis_evolution": [
                {
                    "stage_name": "stage5_component_ablation",
                    "summary": "Hypothesis tightened to the paper-facing closure form.",
                }
            ],
            "parameter_rows": [
                {
                    "name": "seed",
                    "value": "7",
                    "evidence": "torch.manual_seed(7)",
                }
            ],
            "review_report": "Internal appendix review summary.",
        },
    )

    assert "Hypothesis Evolution Summary" not in rendered
    assert "Validation Stage Summary" not in rendered
    assert "Execution Settings" not in rendered
    assert "torch.manual" not in rendered
    assert "Internal appendix review summary." not in rendered
    assert "stage5_component_ablation" not in rendered


def test_hydrate_template_from_markdown_uses_reviewer_facing_disclosure_labels():
    template_text = Path(
        "core/multimodal_writeup/templates/aaai_2027/template.tex"
    ).read_text(encoding="utf-8")

    markdown_text = """# Simulated AI4S Paper

## Abstract
Short abstract.

## Introduction
Short intro.

## Related Work
Short related work.

## Methodology
Short methods.

## Experiments
Short experiments.

## Conclusion
Short conclusion.
"""

    rendered = hydrate_template_from_markdown(
        template_text=template_text,
        markdown_text=markdown_text,
        idea_text="# Research Idea\n\nTest idea.",
        summaries={},
        plot_names=[],
        appendix_support={
            "compute_disclosure_rows": [
                {
                    "field": "compute",
                    "value": (
                        "Reviewer-facing compute disclosure is not yet complete; "
                        "explicit runtime, device, and memory accounting should be "
                        "added before camera-ready reproduction."
                    ),
                    "evidence": "appendix disclosure status",
                }
            ],
            "license_disclosure_rows": [
                {
                    "field": "licenses",
                    "value": (
                        "Reviewer-facing licensing disclosure is not yet complete; "
                        "dataset, model, and software licenses should be "
                        "enumerated before final submission."
                    ),
                    "evidence": "appendix disclosure status",
                }
            ],
            "artifact_index_rows": [
                {
                    "artifact_key": "dataset_manifest_json",
                    "path": "artifacts/dataset_manifest.json",
                    "evidence": "package artifact copy",
                }
            ],
        },
        appendix_brief={},
    )

    assert "Artifact Index" not in rendered
    assert "Artifact Plan" not in rendered
    assert "Compute and Resource Disclosure" in rendered
    assert "Licensing Disclosure" in rendered
    assert "Reviewer-facing compute disclosure is not yet complete" in rendered
    assert "Reviewer-facing licensing disclosure is not yet complete" in rendered
    assert "Compute Placeholder" not in rendered
    assert "License Placeholder" not in rendered
    assert "Placeholder:" not in rendered
    assert "/workspace/project" not in rendered


def test_appendix_support_rows_prefer_new_disclosure_keys_and_keep_legacy_fallback():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    new_rows = [{"field": "compute", "value": "new disclosure", "evidence": "new"}]
    legacy_rows = [{"field": "compute", "value": "legacy disclosure", "evidence": "old"}]
    new_license_rows = [
        {"field": "licenses", "value": "new license disclosure", "evidence": "new"}
    ]
    legacy_license_rows = [
        {"field": "licenses", "value": "legacy license disclosure", "evidence": "old"}
    ]

    appendix_support = {
        "compute_disclosure_rows": new_rows,
        "compute_placeholder_rows": legacy_rows,
        "license_disclosure_rows": new_license_rows,
        "license_placeholder_rows": legacy_license_rows,
    }
    legacy_only_support = {
        "compute_placeholder_rows": legacy_rows,
        "license_placeholder_rows": legacy_license_rows,
    }

    assert (
        perform_writeup_module._appendix_support_rows(
            appendix_support, "compute_disclosure_rows"
        )
        == new_rows
    )
    assert (
        perform_writeup_module._appendix_support_rows(
            appendix_support, "compute_placeholder_rows"
        )
        == new_rows
    )
    assert (
        perform_writeup_module._appendix_support_rows(
            appendix_support, "license_disclosure_rows"
        )
        == new_license_rows
    )
    assert (
        perform_writeup_module._appendix_support_rows(
            appendix_support, "license_placeholder_rows"
        )
        == new_license_rows
    )
    assert (
        perform_writeup_module._appendix_support_rows(
            legacy_only_support, "compute_disclosure_rows"
        )
        == legacy_rows
    )
    assert (
        perform_writeup_module._appendix_support_rows(
            legacy_only_support, "license_disclosure_rows"
        )
        == legacy_license_rows
    )


def test_prepare_section_prompt_components_compacts_experiments_rows():
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    system_message = perform_writeup_module._build_writeup_system_message(
        page_limit=9,
        venue_config=perform_writeup_module._writeup_venue_config(),
    )
    core_brief = {
        "paper_title": "Test Paper",
        "goal": "Test the sectional prompt compaction.",
        "paper_facing_hypothesis": "A retained hypothesis sentence that must remain intact.",
        "domain": "protein_structure",
        "evidence_stance": "positive",
        "key_findings": ["Finding A", "Finding B"],
        "ranked_numeric_metrics": [{"name": "rmsd_mean", "value": 0.42}],
        "paired_metric_comparisons": [],
        "top_ablation_takeaway": "Ablation takeaway.",
        "reference_candidates": [],
        "secondary_reference_candidates": [],
    }
    section_brief = {
        "section_key": "experiments",
        "section_title": "Experiments",
        "writing_goal": "Write the experiments section.",
        "story_beats": ["Beat 1", "Beat 2"],
        "evidence_digest": ["Digest 1", "Digest 2"],
        "must_cover": ["Cover 1", "Cover 2"],
        "figure_refs": [
            "artifact_runtime_summary.png",
            "baseline_focus_overview.png",
            "key_result_table.png",
            "numeric_metric_overview.png",
        ],
        "source_draft_section": "A compact source draft section.",
        "stage_summary_rows": [
            {
                "stage_name": "stage5_component_ablation",
                "faithfulness_status": "degraded",
                "final_status": "executed_component_ablation",
                "entry_hypothesis": "X" * 20000,
                "artifact_paths": {"report_md": "/tmp/report.md"},
                "key_metrics": {
                    "mae_improvement": 0.047,
                    "aligned_ca_tm_score_improvement": 0.0001,
                },
                "report_excerpt": "Y" * 1200,
            }
        ],
        "ablation_rows": [
            {
                "ablation_name": "retrieval_branch",
                "component": "retrieval_branch",
                "dataset": "main_holdout_panel",
                "notes": "Z" * 800,
                "mae_improvement": 0.047,
            }
        ],
    }

    components = perform_writeup_module._prepare_section_prompt_components(
        system_message=system_message,
        budget_chars=30000,
        venue_config=perform_writeup_module._writeup_venue_config(),
        core_brief=core_brief,
        research_packet={
            "paper_title": "Test Paper",
            "research_question": "Test the sectional prompt compaction.",
            "hypothesis": "A retained hypothesis sentence that must remain intact.",
            "method_summary": "A compact method summary.",
            "experiment_protocol": {
                "stage_path": section_brief["stage_summary_rows"],
                "parameter_rows": [],
                "ablation_components": ["retrieval_branch"],
            },
            "primary_metrics": [{"name": "rmsd_mean", "value": 0.42}],
            "secondary_metrics": [],
            "failure_cases": [],
            "constraints": {"prompt_budget_chars": {"strategy": "sectional"}},
            "final_result_summary": {"metrics": {"rmsd_mean": 0.42}},
            "reference_candidates": [],
            "secondary_reference_candidates": [],
        },
        section_brief=section_brief,
        plot_descriptions="No plot descriptions available.",
        section_title="Experiments",
    )
    payload = json.loads(components["section_brief_json"])

    assert len(components["prompt_text"]) + len(system_message) <= 30000
    assert "\"research_question\": \"Test the sectional prompt compaction.\"" in components["research_packet_json"]
    assert "entry_hypothesis" not in components["section_brief_json"]
    assert "artifact_paths" not in components["section_brief_json"]
    assert payload["stage_summary_rows"][0]["stage_name"] == "stage5_component_ablation"
    assert "key_metrics" in payload["stage_summary_rows"][0]
    assert len(payload["ablation_rows"][0]["notes"]) < 300


def test_perform_writeup_prefers_current_package_section_inputs_after_copy(
    monkeypatch,
    tmp_path,
):
    base_folder = tmp_path / "paper_pkg"
    base_folder.mkdir()
    (base_folder / "figures").mkdir()
    (base_folder / "paper.md").write_text(
        "# Draft\n\n## Introduction\nOriginal introduction.\n",
        encoding="utf-8",
    )
    writeup_inputs_dir = base_folder / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    sections_dir.mkdir(parents=True)

    shared_context_path = writeup_inputs_dir / "shared_context.json"
    shared_context_path.write_text(json.dumps({}), encoding="utf-8")
    appendix_support_path = writeup_inputs_dir / "appendix_support.json"
    appendix_support_path.write_text(json.dumps({}), encoding="utf-8")
    introduction_path = sections_dir / "introduction.json"
    introduction_path.write_text(
        json.dumps(
            {
                "section_key": "introduction",
                "section_title": "Introduction",
                "must_cover": ["Use the local copied package introduction."],
                "evidence_refs": [],
                "table_refs": [],
                "figure_refs": [],
                "appendix_refs": [],
                "draft_markdown": "Original section intro.",
            }
        ),
        encoding="utf-8",
    )
    manifest_path = writeup_inputs_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "shared_context_json": str(shared_context_path),
                "appendix_support_json": str(appendix_support_path),
                "section_inputs": {
                    "introduction": str(introduction_path),
                },
            }
        ),
        encoding="utf-8",
    )

    copied_folder = tmp_path / "paper_pkg_copy"
    shutil.copytree(base_folder, copied_folder)
    copied_intro_path = copied_folder / "writeup_inputs" / "sections" / "introduction.json"
    copied_intro_path.write_text(
        json.dumps(
            {
                "section_key": "introduction",
                "section_title": "Introduction",
                "must_cover": ["Use the copied package introduction."],
                "evidence_refs": [],
                "table_refs": [],
                "figure_refs": [],
                "appendix_refs": [],
                "draft_markdown": "Copied section intro.",
            }
        ),
        encoding="utf-8",
    )

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.compile_latex",
        _fake_compile_latex,
    )

    assert perform_writeup(str(copied_folder), no_writing=True) is True
    rendered = (copied_folder / "latex" / "template.tex").read_text(encoding="utf-8")
    assert "Copied section intro." in rendered
    assert "Original section intro." not in rendered


def test_perform_writeup_fallback_supports_seed_generated_markdown(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "seed_dataset_slice", "target_count": 12}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "train.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nSeed path report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Seed hypothesis for deterministic markdown hydration.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.31,
                    "baseline_single_rmsd_mean": 0.44,
                },
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.31},
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage5_component_ablation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.31},
                    "artifact_paths": {},
                }
            ],
            "parameter_rows": [
                {"name": "seed", "value": "11", "evidence": "torch.manual_seed(11)"}
            ],
            "ablation_rows": [],
        },
        "key_findings": [
            "Seed-generated markdown should remain compatible with deterministic hydration."
        ],
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "rmsd_mean": 0.31,
                        "baseline_single_rmsd_mean": 0.44,
                    },
                }
            },
            "literature": {
                "review": "Local literature review available.",
                "extraction_db": {
                    "detailed_extractions": [
                        {
                            "title": "Highly accurate protein structure prediction with AlphaFold",
                            "authors": ["John Jumper", "Richard Evans"],
                            "year": 2021,
                            "venue": "Nature",
                            "doi": "10.1038/s41586-021-03819-2",
                            "url": "https://doi.org/10.1038/s41586-021-03819-2",
                            "citation_count": 10000,
                            "relevance_score": 9.8,
                            "domain_keyword_score": 9.5,
                            "relevance_reason": "Canonical modern baseline for protein structure prediction.",
                        },
                        {
                            "title": "Accurate prediction of protein structures and interactions using a three-track neural network",
                            "authors": ["Minkyung Baek", "David Baker"],
                            "year": 2021,
                            "venue": "Science",
                            "doi": "10.1126/science.abj8754",
                            "url": "https://doi.org/10.1126/science.abj8754",
                            "citation_count": 5000,
                            "relevance_score": 9.4,
                            "domain_keyword_score": 9.0,
                            "relevance_reason": "RoseTTAFold is a strong modern backbone comparison for protein structure prediction.",
                        }
                    ]
                },
                "domain": "protein_structure",
            }
        },
    }

    package_result = prepare_multimodal_project(
        goal="Generate a deterministic writeup from structured outputs only.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_seed_writeup",
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.compile_latex",
        _fake_compile_latex,
    )

    project_dir = Path(package_result["project_dir"])
    assert package_result["paper_source_mode"] == "seed_from_context"
    assert perform_writeup(str(project_dir), no_writing=True) is True
    rendered = (project_dir / "latex" / "template.tex").read_text(encoding="utf-8")
    assert "Seed hypothesis for deterministic markdown hydration." in rendered
    assert "0.31" in rendered
    assert "multimodal paper pipeline" not in rendered.lower()
    assert "AlphaFold" in rendered
    assert "RoseTTAFold" in rendered
    assert r"\nocite{*}" in rendered or r"\citep{" in rendered
    references_bib = (project_dir / "latex" / "references.bib").read_text(
        encoding="utf-8"
    )
    assert "@article{" in references_bib
    assert "Highly accurate protein structure prediction with AlphaFold" in references_bib
    assert (
        "Accurate prediction of protein structures and interactions using a three-track neural network"
        in references_bib
    )
    citation_candidates = json.loads(
        (project_dir / "citation_candidates.json").read_text(encoding="utf-8")
    )
    candidate_titles = {
        str(candidate.get("title", "") or "")
        for candidate in citation_candidates.get("candidates", [])
        if isinstance(candidate, dict)
    }
    assert "Highly accurate protein structure prediction with AlphaFold" in candidate_titles
    assert (
        "Accurate prediction of protein structures and interactions using a three-track neural network"
        in candidate_titles
    )


def test_prepare_multimodal_project_avoids_cjk_seed_markdown_when_hypothesis_is_mixed_language(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": (
                    "**Core Innovation**\n\n"
                    "在 **ESMFold** 中加入冻结 **local_geometric_memory** 检索分支，"
                    "并将检索结果以 **pair-bias** 形式注入结构模块。"
                ),
            },
            "final_result_summary": {
                "metrics": {"retrieval_aligned_ca_tm_score": 0.31},
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"retrieval_aligned_ca_tm_score": 0.31},
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage5_component_ablation",
                    "final_status": "completed",
                    "key_metrics": {"retrieval_aligned_ca_tm_score": 0.31},
                    "artifact_paths": {},
                }
            ],
            "parameter_rows": [],
            "ablation_rows": [],
        },
        "key_findings": [
            "Consensus-weighted retrieval changes the local geometric memory branch in a measurable way."
        ],
    }

    package_result = prepare_multimodal_project(
        goal="Evaluate a controlled ESMFold adaptation.",
        hypothesis="placeholder hypothesis",
        domain="protein_structure",
        experiment_id="exp_cjk_safe_seed",
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    paper_text = Path(package_result["paper_path"]).read_text(encoding="utf-8")
    assert "ESMFold" in paper_text
    assert "local-geometric-memory retrieval branch" in paper_text
    assert not any("\u4e00" <= ch <= "\u9fff" for ch in paper_text)


def test_perform_writeup_falls_back_to_deterministic_markdown_when_text_models_unreachable(
    monkeypatch,
    tmp_path,
):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    repo_root = Path(__file__).resolve().parents[1]
    latest_package_dir = (
        repo_root / "results" / "paper_multimodal" / "final_paper_package"
    )
    final_closure = json.loads(
        (latest_package_dir / "final_closure.json").read_text(encoding="utf-8")
    )
    materials_handoff = json.loads(
        (latest_package_dir / "experiment_materials_handoff.json").read_text(
            encoding="utf-8"
        )
    )
    shared_context = json.loads(
        (
            latest_package_dir / "writeup_inputs" / "shared_context.json"
        ).read_text(encoding="utf-8")
    )

    package_result = prepare_multimodal_project(
        goal="Rebuild the latest multimodal paper package.",
        hypothesis="Placeholder hypothesis for latest package rebuild.",
        domain=str(shared_context.get("domain", "") or "protein_structure"),
        experiment_id="latest_package_runtime_fallback",
        experiment_results={
            "final_closure": final_closure,
            "experiment_materials_handoff": materials_handoff,
            "key_findings": shared_context.get("key_findings", []),
        },
        final_objective_summary={"final_objective_status": "satisfied"},
        output_root=tmp_path / "rebuilt_latest_package",
    )

    def _fake_create_client(model):
        return SimpleNamespace(), model

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    def _always_fail_llm(*args, **kwargs):
        raise requests.exceptions.ConnectionError("runtime network blocked")

    monkeypatch.setattr(perform_writeup_module, "create_client", _fake_create_client)
    monkeypatch.setattr(perform_writeup_module, "compile_latex", _fake_compile_latex)
    monkeypatch.setattr(
        perform_writeup_module,
        "get_response_from_llm",
        _always_fail_llm,
    )

    project_dir = Path(package_result["project_dir"])
    assert perform_writeup(
        str(project_dir),
        no_writing=False,
        num_cite_rounds=0,
        n_writeup_reflections=0,
    ) is True

    audit = json.loads(
        (project_dir / "writeup_subflow_audit.json").read_text(encoding="utf-8")
    )
    rows = {
        row["subflow_id"]: row
        for row in audit["subflows"]
        if isinstance(row, dict) and row.get("subflow_id")
    }
    rendered = (project_dir / "latex" / "template.tex").read_text(encoding="utf-8")

    assert audit["run_summary"]["final_pdf_published"] is True
    assert audit["run_summary"]["failure_reason"] == ""
    assert rows["deterministic_markdown_hydration"]["status"] == "effective"
    assert rows["consistency_gate"]["status"] == "effective"
    assert "main_tm_delta_comparison.png" in rendered


def test_prepare_multimodal_project_uses_hypothesis_seed_adapter_for_mixed_language_non_protein_domain(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": (
                    "**Core Innovation**\n\n"
                    "在 **CrystalFormer** 中加入冻结 **motif_memory** 检索分支，"
                    "并将检索结果以 **bond-bias** 形式注入材料图模块。"
                ),
            },
            "final_result_summary": {
                "metrics": {"bandgap_delta_mean": 0.31},
            },
            "stage_metrics_summary": {
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"bandgap_delta_mean": 0.31},
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"bandgap_delta_mean": 0.31},
                    "artifact_paths": {},
                }
            ],
            "parameter_rows": [],
            "ablation_rows": [],
        },
        "key_findings": [
            "Motif-aware retrieval changes the materials-property signal in a measurable way."
        ],
    }

    package_result = prepare_multimodal_project(
        goal="Evaluate a controlled CrystalFormer adaptation.",
        hypothesis="placeholder hypothesis",
        domain="materials_design",
        domain_metadata={
            "domain_key": "materials_design",
            "domain_context": {
                "name": "Materials Design",
                "paper_adapter": {
                    "hypothesis_seed": {
                        "model_tokens": ["crystalformer"],
                        "memory_tokens": ["motif_memory"],
                        "conditioning_tokens": ["bond-bias"],
                        "claim_sentence_template": "We adapt {model_name} with a motif-memory retrieval branch and inject the retrieved context through a bond-bias path.",
                        "method_sentence_template": "The method extends {model_name} with motif-memory retrieval that conditions the materials graph through bond-bias features.",
                        "intuition_sentence_template": "The motivating intuition is that motif-grounded structural context can sharpen materials-property prediction without replacing the backbone.",
                    }
                },
            },
        },
        experiment_id="exp_cjk_materials_seed",
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    paper_text = Path(package_result["paper_path"]).read_text(encoding="utf-8")
    assert "CrystalFormer" in paper_text
    assert "motif-memory retrieval branch" in paper_text
    assert "bond-bias path" in paper_text
    assert not any("\u4e00" <= ch <= "\u9fff" for ch in paper_text)


def test_perform_writeup_sectional_prompt_budget_and_stateless_reflection(
    monkeypatch,
    tmp_path,
):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)
    monkeypatch.setattr(
        perform_writeup_module.PaperConfig,
        "MULTIMODAL_REFLECTION_STATELESS",
        True,
    )
    monkeypatch.setattr(
        perform_writeup_module,
        "_has_llm_credentials_for_model",
        lambda _model: True,
    )

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "sectional_eval", "target_count": 9}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"execution": {"seed": 7}}, indent=2),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nSectional prompt-flow report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "A frozen retrieval branch injects pair-bias signals that improve controlled protein structure prediction.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.42,
                    "baseline_single_rmsd_mean": 0.58,
                },
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.42},
                }
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "retrieval_branch",
                        "target_count": 9,
                        "rmsd_mean": 0.42,
                        "notes": "best controlled variant",
                    }
                ]
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage5_component_ablation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.42},
                    "artifact_paths": {},
                }
            ],
            "parameter_rows": [
                {
                    "name": "seed",
                    "value": "7",
                    "evidence": "torch.manual_seed(7)",
                }
            ],
            "ablation_rows": [
                {
                    "ablation_name": "retrieval_branch",
                    "component": "retrieval_branch",
                    "target_count": 9,
                    "rmsd_mean": 0.42,
                    "notes": "best controlled variant",
                }
            ],
        },
        "key_findings": [
            "The retrieval branch improves controlled RMSD relative to the baseline.",
            "The ablation indicates the gain is attributable to the injected pair-bias signal.",
        ],
            "stages": {
                "execution": {
                    "artifacts": {
                        "artifact_root": str(artifact_root),
                        "dataset_manifest_json": str(dataset_manifest_path),
                        "run_manifest_json": str(run_manifest_path),
                        "report_md": str(report_path),
                        "metrics": {
                            "rmsd_mean": 0.42,
                            "baseline_single_rmsd_mean": 0.58,
                        },
                    }
                },
                "literature": {
                    "review": "Local literature review available.",
                    "extraction_db": {
                    "detailed_extractions": [
                        {
                            "title": "Highly accurate protein structure prediction with AlphaFold",
                            "authors": ["John Jumper", "Richard Evans"],
                            "year": 2021,
                            "venue": "Nature",
                            "doi": "10.1038/s41586-021-03819-2",
                            "url": "https://doi.org/10.1038/s41586-021-03819-2",
                            "citation_count": 10000,
                            "relevance_score": 9.8,
                            "domain_keyword_score": 9.5,
                            "relevance_reason": "Canonical baseline.",
                        },
                        {
                            "title": "Accurate prediction of protein structures and interactions using a three-track neural network",
                            "authors": ["Minkyung Baek", "David Baker"],
                            "year": 2021,
                            "venue": "Science",
                            "doi": "10.1126/science.abj8754",
                            "url": "https://doi.org/10.1126/science.abj8754",
                            "citation_count": 5000,
                            "relevance_score": 9.4,
                            "domain_keyword_score": 9.0,
                            "relevance_reason": "Backbone comparison.",
                        },
                        {
                            "title": "The PSIPRED protein structure prediction server",
                            "authors": ["Liam J. McGuffin", "David T. Jones"],
                            "year": 2000,
                            "venue": "Bioinformatics",
                            "doi": "10.1093/bioinformatics/16.4.404",
                            "url": "https://doi.org/10.1093/bioinformatics/16.4.404",
                            "citation_count": 2500,
                            "relevance_score": 8.7,
                            "domain_keyword_score": 8.2,
                            "relevance_reason": "Historical server baseline.",
                        },
                        {
                            "title": "Protein structure prediction on the Web: a case study using the Phyre server",
                            "authors": ["Lawrence A. Kelley", "Michael J.E. Sternberg"],
                            "year": 2009,
                            "venue": "Nature Protocols",
                            "doi": "10.1038/nprot.2009.2",
                            "url": "https://doi.org/10.1038/nprot.2009.2",
                            "citation_count": 4100,
                            "relevance_score": 8.4,
                            "domain_keyword_score": 7.9,
                            "relevance_reason": "Useful comparison anchor.",
                        },
                    ]
                },
                "domain": "protein_structure",
            }
        },
    }

    package_result = prepare_multimodal_project(
        goal="Prepare a paper package directly from structured experiment outputs.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_sectional_writeup",
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    llm_calls = []

    def _fake_create_client(model):
        return SimpleNamespace(), model

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    def _fake_get_response_from_llm(
        prompt,
        client,
        model,
        system_message,
        print_debug=False,
        msg_history=None,
        temperature=0.7,
    ):
        del client, model, system_message, print_debug, temperature
        llm_calls.append({"prompt": prompt, "msg_history": msg_history})
        if "You are drafting only the `" in prompt:
            section_match = re.search(
                r"You are drafting only the `([^`]+)` section",
                prompt,
            )
            section_title = section_match.group(1) if section_match else "Section"
            return f"{section_title} body grounded in the retained hypothesis.", []
        if "Revise the full LaTeX manuscript" in prompt:
            latex_match = re.search(
                r"Current LaTeX manuscript:\n```latex\n(.*?)```",
                prompt,
                re.DOTALL,
            )
            current_latex = latex_match.group(1).strip() if latex_match else ""
            return f"```latex\n{current_latex}\n```", []
        raise AssertionError("Unexpected prompt shape in sectional writeup test.")

    monkeypatch.setattr(perform_writeup_module, "create_client", _fake_create_client)
    monkeypatch.setattr(perform_writeup_module, "compile_latex", _fake_compile_latex)
    monkeypatch.setattr(
        perform_writeup_module,
        "get_response_from_llm",
        _fake_get_response_from_llm,
    )

    project_dir = Path(package_result["project_dir"])
    assert perform_writeup(
        str(project_dir),
        no_writing=False,
        num_cite_rounds=2,
        n_writeup_reflections=1,
    ) is True

    budget_log_path = project_dir / "logs" / "0-run" / "prompt_budget_log.jsonl"
    budget_entries = [
        json.loads(line)
        for line in budget_log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    labels = [entry["label"] for entry in budget_entries]

    assert "sectional_main_total" in labels
    assert "reflection:integration" in labels
    assert all(not label.startswith("main:monolithic") for label in labels)
    assert any(label.startswith("citation:round_") for label in labels)
    assert next(
        entry for entry in budget_entries if entry["label"] == "sectional_main_total"
    )["total_chars"] < 180000
    assert next(
        entry for entry in budget_entries if entry["label"] == "reflection:integration"
    )["total_chars"] < 40000
    assert all(
        call["msg_history"] is None
        for call in llm_calls
        if (
            "You are drafting only the `" in call["prompt"]
            or "Revise the full LaTeX manuscript" in call["prompt"]
        )
    )
    assert any(
        "A frozen retrieval branch injects pair-bias signals that improve controlled protein structure prediction."
        in call["prompt"]
        for call in llm_calls
    )
    assert any(
        "paper_review_issue_packet_v1" in call["prompt"]
        for call in llm_calls
    )
    assert any(
        "\"research_question\"" in call["prompt"]
        for call in llm_calls
    )
    assert all("WRITEUP_SECTION_INPUTS" not in call["prompt"] for call in llm_calls)
    assert all("artifact_path_index" not in call["prompt"] for call in llm_calls)
    rendered = (project_dir / "latex" / "template.tex").read_text(encoding="utf-8")
    assert "Abstract body grounded in the retained hypothesis." in rendered
    assert "Experiments body grounded in the retained hypothesis." in rendered
    assert "main_tm_delta_comparison.png" in rendered
    assert "main_ablation_effects.png" in rendered
    assert "numeric_metric_overview.png" not in rendered
    review_issue_packet = json.loads(
        (project_dir / "review_issue_packet.json").read_text(encoding="utf-8")
    )
    writeup_subflow_audit = json.loads(
        (project_dir / "writeup_subflow_audit.json").read_text(encoding="utf-8")
    )
    provenance_map = json.loads(
        (project_dir / "provenance_map.json").read_text(encoding="utf-8")
    )
    writeup_manifest = json.loads(
        (project_dir / "writeup_inputs" / "manifest.json").read_text(encoding="utf-8")
    )
    project_manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(encoding="utf-8")
    )
    assert review_issue_packet["schema_version"] == "paper_review_issue_packet_v1"
    assert writeup_subflow_audit["schema_version"] == "writeup_subflow_audit_v1"
    assert review_issue_packet["provenance_focus_units"]
    audit_rows = {
        row["subflow_id"]: row
        for row in writeup_subflow_audit["subflows"]
    }
    assert audit_rows["load_writeup_inputs"]["status"] == "effective"
    assert audit_rows["sectional_llm_drafting"]["status"] == "effective"
    assert audit_rows["review_issue_packet"]["status"] == "effective"
    assert audit_rows["final_pdf_publish"]["status"] == "effective"
    assert audit_rows["deterministic_markdown_hydration"]["status"] == "skipped"
    assert audit_rows["figure_description_vlm"]["status"] == "skipped"
    assert provenance_map["provenance_stage"] == "final_writeup"
    assert all(
        unit["paper_unit_id"] != "artifact::appendix_training_loss"
        for unit in review_issue_packet["provenance_focus_units"]
    )
    final_provenance_units = {
        unit["paper_unit_id"] for unit in provenance_map["paper_units"]
    }
    assert all(
        unit["paper_unit_id"] in final_provenance_units
        for unit in review_issue_packet["provenance_focus_units"]
    )
    assert writeup_manifest["review_issue_packet_json"] == "../review_issue_packet.json"
    assert writeup_manifest["writeup_subflow_audit_json"] == "../writeup_subflow_audit.json"
    assert project_manifest["review_issue_packet_json"] == str(
        project_dir / "review_issue_packet.json"
    )
    assert project_manifest["writeup_subflow_audit_json"] == str(
        project_dir / "writeup_subflow_audit.json"
    )


def test_load_section_writeup_inputs_reads_persisted_qc_artifacts(tmp_path):
    from core.multimodal_writeup.perform_writeup import load_section_writeup_inputs

    base_folder = tmp_path / "paper_pkg"
    base_folder.mkdir()
    writeup_inputs_dir = base_folder / "writeup_inputs"
    writeup_inputs_dir.mkdir()

    manifest_path = writeup_inputs_dir / "manifest.json"
    consistency_report_path = base_folder / "consistency_report.json"
    review_issue_packet_path = base_folder / "review_issue_packet.json"
    writeup_subflow_audit_path = base_folder / "writeup_subflow_audit.json"

    consistency_report_path.write_text(
        json.dumps({"schema_version": "paper_consistency_report_v1", "issues": []}),
        encoding="utf-8",
    )
    review_issue_packet_path.write_text(
        json.dumps({"schema_version": "paper_review_issue_packet_v1", "top_issues": []}),
        encoding="utf-8",
    )
    writeup_subflow_audit_path.write_text(
        json.dumps({"schema_version": "writeup_subflow_audit_v1", "subflows": []}),
        encoding="utf-8",
    )
    manifest_path.write_text(
        json.dumps(
            {
                "consistency_report_json": "../consistency_report.json",
                "review_issue_packet_json": "../review_issue_packet.json",
                "writeup_subflow_audit_json": "../writeup_subflow_audit.json",
            }
        ),
        encoding="utf-8",
    )

    loaded = load_section_writeup_inputs(str(base_folder))

    assert loaded["consistency_report"]["schema_version"] == "paper_consistency_report_v1"
    assert loaded["review_issue_packet"]["schema_version"] == "paper_review_issue_packet_v1"
    assert loaded["writeup_subflow_audit"]["schema_version"] == "writeup_subflow_audit_v1"


def test_load_section_writeup_inputs_falls_back_to_codex_route_review_packet(tmp_path):
    base_folder = tmp_path / "paper_pkg"
    writeup_inputs_dir = base_folder / "writeup_inputs"
    reviewer_dir = base_folder / "codex_route" / "reviewer"
    writeup_inputs_dir.mkdir(parents=True)
    reviewer_dir.mkdir(parents=True)
    (writeup_inputs_dir / "manifest.json").write_text(
        json.dumps({"review_issue_packet_json": "../review_issue_packet.json"}),
        encoding="utf-8",
    )
    (reviewer_dir / "review_issue_packet.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_review_issue_packet_v1",
                "top_issues": [{"issue_id": "layout_appendix"}],
            }
        ),
        encoding="utf-8",
    )

    loaded = load_section_writeup_inputs(str(base_folder))

    assert loaded["review_issue_packet"]["top_issues"][0]["issue_id"] == "layout_appendix"


def test_build_writeup_subflow_audit_classifies_skipped_partial_and_effective_subflows(
    tmp_path,
):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    base_folder = tmp_path / "paper_pkg"
    (base_folder / "logs" / "0-run").mkdir(parents=True)

    prompt_entries = [
        {"label": "section:abstract"},
        {"label": "section:introduction"},
        {"label": "section:related_work"},
        {"label": "section:methodology"},
        {"label": "section:experiments"},
        {"label": "section:conclusion"},
        {"label": "reflection:integration"},
    ]
    (base_folder / "logs" / "0-run" / "prompt_budget_log.jsonl").write_text(
        "\n".join(json.dumps(entry) for entry in prompt_entries),
        encoding="utf-8",
    )
    (base_folder / "figure_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "scientific_plotting_manifest_v1",
                "main_figure_names": ["main_ablation_effects.png"],
                "appendix_figure_names": ["appendix_repro_table.png"],
                "blocked_figures": [
                    {
                        "figure_id": "main_tm_delta_comparison",
                        "reason": "Planner could not build this figure from the current paper_figure_data.json rows.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (base_folder / "figure_review.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_figure_review_v1",
                "figure_reviews": [
                    {
                        "figure_id": "main_ablation_effects",
                        "filename": "main_ablation_effects.png",
                        "role": "main",
                        "review_status": "approved_main_heuristic",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (base_folder / "consistency_report.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_consistency_report_v1",
                "status": "pass",
                "issues": [],
            }
        ),
        encoding="utf-8",
    )
    (base_folder / "review_issue_packet.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_review_issue_packet_v1",
                "top_issues": [{"issue_id": "vlm_layout_feedback"}],
                "artifact_actions": [],
                "blocked_main_figures": [{"figure_id": "main_tm_delta_comparison"}],
                "provenance_focus_units": [{"paper_unit_id": "claim::claim_core_1"}],
            }
        ),
        encoding="utf-8",
    )

    signals = perform_writeup_module._default_writeup_subflow_signals()
    signals.update(
        {
            "writeup_manifest_loaded": True,
            "section_input_count": 6,
            "skip_external_citations": True,
            "citation_skip_reason": "auto_skipped_local_candidates_sufficient",
            "citation_rounds_requested": 8,
            "citation_external_policy": "auto",
            "citation_local_first_enabled": True,
            "citation_local_candidate_count": 12,
            "citation_local_skip_min_candidates": 10,
            "vlm_model_requested": True,
            "figure_description_mode": "missing_only",
            "vlm_plot_description_candidate_count": 0,
            "vlm_plot_description_existing_count": 2,
            "vlm_plot_description_skip_reason": "auto_skipped_precomputed_descriptions_sufficient",
            "fallback_markdown_only": False,
            "sectional_markdown_generated": True,
            "hydration_mode": "sectional_llm",
            "hydrated_latex_changed": True,
            "reflection_requested": 1,
            "reflection_iterations_attempted": 1,
            "reflection_changes_applied": 1,
            "vlm_layout_review_attempted": True,
            "vlm_layout_feedback_present": True,
            "review_issue_packet_written": True,
            "final_pdf_published": True,
            "compile_steps": [
                {"stage": "reflection_1_pre", "success": True},
                {"stage": "reflection_1_post", "success": True},
            ],
        }
    )

    audit = perform_writeup_module._build_writeup_subflow_audit(
        base_folder=str(base_folder),
        runtime_signals=signals,
    )

    rows = {row["subflow_id"]: row for row in audit["subflows"]}
    assert audit["schema_version"] == "writeup_subflow_audit_v1"
    assert "decision" in audit["detail_fields"]
    assert rows["load_writeup_inputs"]["status"] == "effective"
    assert rows["precomputed_figure_inputs"]["status"] == "partial"
    assert rows["consistency_gate"]["status"] == "effective"
    assert rows["citation_expansion"]["status"] == "skipped"
    assert rows["sectional_llm_drafting"]["status"] == "effective"
    assert rows["compile_review_loop"]["status"] == "effective"
    assert rows["vlm_layout_review"]["status"] == "effective"
    assert rows["review_issue_packet"]["status"] == "effective"
    assert rows["reflection_integration"]["status"] == "effective"
    assert rows["final_pdf_publish"]["status"] == "effective"
    assert (
        rows["precomputed_figure_inputs"]["details"]["decision"]
        == "blocked_main_figures_present"
    )
    assert rows["precomputed_figure_inputs"]["details"]["blocked_main_figures"] == 1
    assert rows["citation_expansion"]["details"]["decision"] == (
        "auto_skipped_local_candidates_sufficient"
    )
    assert rows["citation_expansion"]["details"]["local_candidate_count"] == 12
    assert rows["figure_description_vlm"]["details"]["decision"] == (
        "auto_skipped_precomputed_descriptions_sufficient"
    )
    assert rows["figure_description_vlm"]["details"]["existing_descriptions"] == 2


def test_build_writeup_subflow_audit_can_tolerate_appendix_only_figure_gaps(
    monkeypatch,
    tmp_path,
):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    monkeypatch.setattr(
        perform_writeup_module.PaperConfig,
        "MULTIMODAL_PRECOMPUTED_FIGURE_ALLOW_APPENDIX_GAPS",
        True,
    )

    base_folder = tmp_path / "paper_pkg"
    base_folder.mkdir()
    (base_folder / "figure_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "scientific_plotting_manifest_v1",
                "main_figure_names": ["main_ablation_effects.png"],
                "appendix_figure_names": [],
                "blocked_figures": [
                    {
                        "figure_id": "appendix_training_loss",
                        "reason": "Planner could not build this figure from the current paper_figure_data.json rows.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (base_folder / "figure_review.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_figure_review_v1",
                "figure_reviews": [
                    {
                        "figure_id": "main_ablation_effects",
                        "filename": "main_ablation_effects.png",
                        "role": "main",
                        "review_status": "approved_main_heuristic",
                    },
                    {
                        "figure_id": "appendix_training_loss",
                        "filename": "",
                        "role": "appendix",
                        "review_status": "blocked",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (base_folder / "consistency_report.json").write_text(
        json.dumps({"schema_version": "paper_consistency_report_v1", "status": "pass"}),
        encoding="utf-8",
    )

    audit = perform_writeup_module._build_writeup_subflow_audit(
        base_folder=str(base_folder),
        runtime_signals=perform_writeup_module._default_writeup_subflow_signals(),
    )

    rows = {row["subflow_id"]: row for row in audit["subflows"]}
    assert rows["precomputed_figure_inputs"]["status"] == "effective"
    assert rows["precomputed_figure_inputs"]["details"]["decision"] == (
        "blocked_appendix_figures_tolerated"
    )
    assert rows["precomputed_figure_inputs"]["details"]["blocked_main_figures"] == 0
    assert rows["precomputed_figure_inputs"]["details"]["blocked_appendix_figures"] == 1


def test_perform_writeup_sectional_enforces_aggregate_main_budget(
    monkeypatch,
    tmp_path,
):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)
    monkeypatch.setattr(
        perform_writeup_module.PaperConfig,
        "MULTIMODAL_REFLECTION_STATELESS",
        True,
    )
    monkeypatch.setattr(
        perform_writeup_module.PaperConfig,
        "MULTIMODAL_PROMPT_BUDGET_SECTION",
        30000,
    )
    monkeypatch.setattr(
        perform_writeup_module.PaperConfig,
        "MULTIMODAL_PROMPT_BUDGET_MAIN",
        20000,
    )
    monkeypatch.setattr(
        perform_writeup_module,
        "_has_llm_credentials_for_model",
        lambda _model: True,
    )

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "budget_eval", "target_count": 9}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"execution": {"seed": 7}}, indent=2),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nBudget enforcement report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "A frozen retrieval branch injects pair-bias signals that improve controlled protein structure prediction.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.42,
                    "baseline_single_rmsd_mean": 0.58,
                }
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.42},
                }
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "retrieval_branch",
                        "target_count": 9,
                        "rmsd_mean": 0.42,
                        "notes": "best controlled variant",
                    }
                ]
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage5_component_ablation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.42},
                    "artifact_paths": {},
                }
            ],
            "parameter_rows": [
                {
                    "name": "seed",
                    "value": "7",
                    "evidence": "torch.manual_seed(7)",
                }
            ],
            "ablation_rows": [
                {
                    "ablation_name": "retrieval_branch",
                    "component": "retrieval_branch",
                    "target_count": 9,
                    "rmsd_mean": 0.42,
                    "notes": "best controlled variant",
                }
            ],
        },
        "key_findings": [
            "The retrieval branch improves controlled RMSD relative to the baseline.",
            "The ablation indicates the gain is attributable to the injected pair-bias signal.",
        ],
            "stages": {
                "execution": {
                    "artifacts": {
                        "artifact_root": str(artifact_root),
                        "dataset_manifest_json": str(dataset_manifest_path),
                        "run_manifest_json": str(run_manifest_path),
                        "report_md": str(report_path),
                        "metrics": {
                            "rmsd_mean": 0.42,
                            "baseline_single_rmsd_mean": 0.58,
                        },
                    }
                },
                "literature": {
                    "review": "Local literature review available.",
                    "extraction_db": {
                    "detailed_extractions": [
                        {
                            "title": "Highly accurate protein structure prediction with AlphaFold",
                            "authors": ["John Jumper", "Richard Evans"],
                            "year": 2021,
                            "venue": "Nature",
                            "doi": "10.1038/s41586-021-03819-2",
                            "url": "https://doi.org/10.1038/s41586-021-03819-2",
                            "citation_count": 10000,
                            "relevance_score": 9.8,
                            "domain_keyword_score": 9.5,
                            "relevance_reason": "Canonical baseline.",
                        },
                        {
                            "title": "Accurate prediction of protein structures and interactions using a three-track neural network",
                            "authors": ["Minkyung Baek", "David Baker"],
                            "year": 2021,
                            "venue": "Science",
                            "doi": "10.1126/science.abj8754",
                            "url": "https://doi.org/10.1126/science.abj8754",
                            "citation_count": 5000,
                            "relevance_score": 9.4,
                            "domain_keyword_score": 9.0,
                            "relevance_reason": "Backbone comparison.",
                        },
                        {
                            "title": "The PSIPRED protein structure prediction server",
                            "authors": ["Liam J. McGuffin", "David T. Jones"],
                            "year": 2000,
                            "venue": "Bioinformatics",
                            "doi": "10.1093/bioinformatics/16.4.404",
                            "url": "https://doi.org/10.1093/bioinformatics/16.4.404",
                            "citation_count": 2500,
                            "relevance_score": 8.7,
                            "domain_keyword_score": 8.2,
                            "relevance_reason": "Historical server baseline.",
                        },
                        {
                            "title": "Protein structure prediction on the Web: a case study using the Phyre server",
                            "authors": ["Lawrence A. Kelley", "Michael J.E. Sternberg"],
                            "year": 2009,
                            "venue": "Nature Protocols",
                            "doi": "10.1038/nprot.2009.2",
                            "url": "https://doi.org/10.1038/nprot.2009.2",
                            "citation_count": 4100,
                            "relevance_score": 8.4,
                            "domain_keyword_score": 7.9,
                            "relevance_reason": "Useful comparison anchor.",
                        },
                    ]
                },
                "domain": "protein_structure",
            }
        },
    }

    package_result = prepare_multimodal_project(
        goal="Prepare a paper package directly from structured experiment outputs.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_sectional_budget_fail",
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    def _fake_create_client(model):
        return SimpleNamespace(), model

    def _fake_get_response_from_llm(
        prompt,
        client,
        model,
        system_message,
        print_debug=False,
        msg_history=None,
        temperature=0.7,
    ):
        del client, model, system_message, print_debug, msg_history, temperature
        section_match = re.search(
            r"You are drafting only the `([^`]+)` section",
            prompt,
        )
        section_title = section_match.group(1) if section_match else "Section"
        return f"{section_title} body grounded in the retained hypothesis.", []

    monkeypatch.setattr(perform_writeup_module, "create_client", _fake_create_client)
    monkeypatch.setattr(
        perform_writeup_module,
        "get_response_from_llm",
        _fake_get_response_from_llm,
    )

    project_dir = Path(package_result["project_dir"])
    assert perform_writeup(
        str(project_dir),
        no_writing=False,
        num_cite_rounds=2,
        n_writeup_reflections=0,
    ) is False

    budget_entries = [
        json.loads(line)
        for line in (project_dir / "logs" / "0-run" / "prompt_budget_log.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    aggregate_entry = next(
        entry for entry in budget_entries if entry["label"] == "sectional_main_total"
    )
    assert aggregate_entry["over_budget"] is True
    assert aggregate_entry["total_chars"] > aggregate_entry["budget_chars"]


def test_archive_existing_pdf_outputs_preserves_root_pdf(tmp_path):
    base_folder = tmp_path / "final_paper_package"
    base_folder.mkdir()
    root_pdf = base_folder / "final_paper_package.pdf"
    root_pdf.write_bytes(b"%PDF-root")
    attempts_dir = base_folder / "pdf_attempts"
    attempts_dir.mkdir()
    attempt_pdf = attempts_dir / "final_paper_package.attempt_00.pdf"
    attempt_pdf.write_bytes(b"%PDF-attempt")

    archived_paths = _archive_existing_pdf_outputs(str(base_folder))

    assert root_pdf.exists()
    assert root_pdf.read_bytes() == b"%PDF-root"
    assert not attempts_dir.exists()
    archived_names = {Path(path).name for path in archived_paths}
    assert "final_paper_package.pdf" in archived_names
    assert "final_paper_package.attempt_00.pdf" in archived_names
    archived_root_pdf = [
        Path(path)
        for path in archived_paths
        if Path(path).name == "final_paper_package.pdf"
    ][0]
    assert archived_root_pdf.read_bytes() == b"%PDF-root"


def test_compile_latex_stops_after_first_failed_command(monkeypatch, tmp_path):
    calls = []

    def _fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(
            returncode=1,
            stdout='path="C:\\\\Users\\\\testuser\\\\AppData\\\\Roaming\\\\MiKTeX"\nCreateDirectoryW\n',
            stderr="It seems that this is a fresh TeX installation.\nPlease finish the setup before proceeding.\n",
        )

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.subprocess.run",
        _fake_run,
    )

    assert compile_latex(str(tmp_path), str(tmp_path / "out.pdf"), timeout=5) is False
    assert len(calls) == 1


def test_compile_latex_suppresses_transient_natbib_and_nonfatal_miktex_warnings(
    monkeypatch,
    tmp_path,
    capsys,
):
    calls = {"count": 0}

    def _fake_run(command, **kwargs):
        del kwargs
        calls["count"] += 1
        if calls["count"] == 4:
            (tmp_path / "template.log").write_text(
                "Final clean log with resolved bibliography.\n",
                encoding="utf-8",
            )
            (tmp_path / "template.pdf").write_bytes(b"%PDF-clean")
        return SimpleNamespace(
            returncode=0,
            stdout=(
                "Package natbib Warning: Citation `demo2025` on page 1 undefined on\n"
                " input line 10.\n"
                "Output written on template.pdf (1 page).\n"
            ),
            stderr="pdflatex: major issue: User/administrator updates are out-of-sync.\n",
        )

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.subprocess.run",
        _fake_run,
    )

    assert compile_latex(str(tmp_path), str(tmp_path / "out.pdf"), timeout=5) is True

    captured = capsys.readouterr().out
    assert "Package natbib Warning" not in captured
    assert "out-of-sync" not in captured
    assert "Suppressed transient first-pass natbib warnings" in captured
    assert "Suppressed non-fatal MiKTeX shared-installation update-state warnings" in captured
    assert (tmp_path / "out.pdf").exists()


def test_compile_latex_keeps_natbib_warning_when_final_log_still_reports_unresolved_citations(
    monkeypatch,
    tmp_path,
    capsys,
):
    calls = {"count": 0}

    def _fake_run(command, **kwargs):
        del command, kwargs
        calls["count"] += 1
        if calls["count"] == 4:
            (tmp_path / "template.log").write_text(
                "Package natbib Warning: There were undefined citations.\n",
                encoding="utf-8",
            )
            (tmp_path / "template.pdf").write_bytes(b"%PDF-clean")
        return SimpleNamespace(
            returncode=0,
            stdout=(
                "Package natbib Warning: Citation `demo2025` on page 1 undefined on\n"
                " input line 10.\n"
            ),
            stderr="",
        )

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.subprocess.run",
        _fake_run,
    )

    assert compile_latex(str(tmp_path), str(tmp_path / "out.pdf"), timeout=5) is True

    captured = capsys.readouterr().out
    assert "Package natbib Warning" in captured
    assert "Suppressed transient first-pass natbib warnings" not in captured
    assert (tmp_path / "out.pdf").exists()


def test_run_chktex_caps_auxiliary_timeout(monkeypatch, tmp_path):
    import importlib
    import subprocess

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    observed = {}

    def _fake_run(command, **kwargs):
        observed["command"] = command
        observed["timeout"] = kwargs.get("timeout")
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    monkeypatch.setattr(perform_writeup_module.subprocess, "run", _fake_run)

    result = perform_writeup_module.run_chktex(
        str(tmp_path),
        timeout=999,
    )

    assert observed["timeout"] == perform_writeup_module.LATEX_AUXILIARY_COMMAND_TIMEOUT_SECONDS
    assert (
        result
        == f"chktex timed out after {perform_writeup_module.LATEX_AUXILIARY_COMMAND_TIMEOUT_SECONDS} seconds."
    )


def test_detect_pages_before_references_returns_none_when_pdftotext_times_out(
    monkeypatch,
    tmp_path,
):
    import importlib
    import subprocess

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    latex_folder = tmp_path / "latex"
    latex_folder.mkdir()
    (latex_folder / "template.tex").write_text("\\documentclass{article}\n", encoding="utf-8")

    observed_timeouts = []

    def _fake_run(command, **kwargs):
        timeout = kwargs.get("timeout")
        observed_timeouts.append(timeout)
        executable = Path(str(command[0])).name.lower()
        if executable == "pdftotext":
            raise subprocess.TimeoutExpired(command, timeout)
        pdf_path = Path(kwargs["cwd"]) / "template.pdf"
        pdf_path.write_bytes(b"%PDF-test")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(perform_writeup_module.subprocess, "run", _fake_run)

    result = perform_writeup_module.detect_pages_before_references(
        str(latex_folder),
        timeout=999,
    )

    assert result is None
    assert observed_timeouts
    assert all(
        timeout == perform_writeup_module.LATEX_AUXILIARY_COMMAND_TIMEOUT_SECONDS
        for timeout in observed_timeouts
    )


def test_detect_pages_before_references_uses_sibling_temp_compile_dir_for_table_sidecars(
    monkeypatch,
    tmp_path,
):
    import importlib

    perform_writeup_module = importlib.import_module(
        "core.multimodal_writeup.perform_writeup"
    )

    project_dir = tmp_path / "paper_pkg"
    latex_folder = project_dir / "latex"
    figures_dir = project_dir / "figures"
    latex_folder.mkdir(parents=True)
    figures_dir.mkdir()
    (latex_folder / "template.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\input{../figures/key_result_table.tex}\nReferences\n\\end{document}\n",
        encoding="utf-8",
    )
    (figures_dir / "key_result_table.tex").write_text(
        "\\begin{tabular}{ll}A&B\\\\\\end{tabular}\n",
        encoding="utf-8",
    )

    observed_compile_cwds = []

    def _fake_run(command, **kwargs):
        executable = Path(str(command[0])).name.lower()
        cwd = Path(kwargs.get("cwd", project_dir))
        if executable == "pdftotext":
            Path(str(command[-1])).write_text("References\n", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if executable in {"pdflatex.exe", "pdflatex", "bibtex.exe", "bibtex"}:
            observed_compile_cwds.append(cwd)
            assert cwd.parent == project_dir
            assert (cwd / ".." / "figures" / "key_result_table.tex").resolve().exists()
            (cwd / "template.pdf").write_bytes(b"%PDF-test")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(perform_writeup_module.subprocess, "run", _fake_run)

    result = perform_writeup_module.detect_pages_before_references(str(latex_folder))

    assert result == (1, 1)
    assert observed_compile_cwds
    assert all(cwd.parent == project_dir for cwd in observed_compile_cwds)


def test_apply_review_issue_packet_layout_actions_uses_deterministic_page_budget_anchors():
    latex_text = r"""
\section{Experiments}
Experiments text.
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_ablation_effects.png}
\caption{Ablation figure.}
\label{fig:ablation}
\end{figure}
\begin{table*}[t]
\centering
\small
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table*}
\section{Conclusion}
Conclusion text.
\nolinenumbers
\nocite{*}
\bibliography{references}
\appendix
\begin{center}
\small
\textbf{Method Pipeline Overview}\par
\begin{tabularx}{\textwidth}{@{}L{0.17\textwidth}YL{0.19\textwidth}@{}}
\toprule
Step & Description & Evidence \\
\bottomrule
\end{tabularx}
\end{center}
"""

    review_issue_packet = {
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 4,
            "page_budget_mismatch": True,
        },
        "issues": [
            {
                "issue_id": "appendix-heading-orphaned-final-page",
                "category": "appendix_organization",
                "section_id": "appendix",
                "title": "Appendix subsection heading is stranded across pages 6-7",
                "detail": "Page 6 ends with the centered subsection heading separated from its content. The associated table begins on page 7.",
            }
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        review_issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        review_issue_packet,
    )

    assert rendered_once == rendered_twice
    assert "Added for exact main-text page budget anchor 4" not in rendered_once
    assert "% Added for deterministic inline references after limitations." in rendered_once
    assert rendered_once.index("deterministic core-section balance") < rendered_once.index(
        r"\begin{figure}[t]"
    )
    assert rendered_once.index(r"\label{fig:ablation}") < rendered_once.index(
        r"\begin{table*}[t]"
    )
    assert (
        "% Added to keep appendix overview headings with their content.\n\\clearpage\n\\begin{center}\n\\small\n\\textbf{Method Pipeline Overview}\\par"
        in rendered_once
    )


def test_rebalance_reference_style_core_sections_keeps_limitations_contiguous():
    latex_text = r"""
\section{Introduction}
Intro text.
\section{Related Work}
Related text.
\section{Methodology}
Method text.
\section{Experiments}
Experiment text.
\section{Conclusion}
Conclusion text.
\section{Limitations}
Limitations text.
\nolinenumbers
\nocite{*}
\bibliography{references}
"""

    rendered_once = _rebalance_reference_style_core_sections(latex_text)
    rendered_twice = _rebalance_reference_style_core_sections(rendered_once)

    assert rendered_once == rendered_twice
    conclusion_index = rendered_once.index(r"\section{Conclusion}")
    limitations_index = rendered_once.index(r"\section{Limitations}")
    between_sections = rendered_once[conclusion_index:limitations_index]
    assert "% Added for deterministic core-section balance: conclusion." in between_sections
    assert "deterministic exact main-text limitations page allocation" not in rendered_once
    assert "reproducible execution must be separated" not in between_sections
    assert (
        "The key limitation is scale"
        in rendered_once[limitations_index:]
    )
    assert "reviewer packets" not in rendered_once[limitations_index:]
    assert "page budget" not in rendered_once[limitations_index:]
    assert "The appendix carries the procedural and reproducibility detail" in rendered_once[limitations_index:]
    assert r"\clearpage" not in between_sections
    assert r"\newpage" not in between_sections


def test_normalize_inline_references_deduplicates_legacy_prefix_commands():
    latex_text = r"""
\section{Limitations}
Limitations text.

\nolinenumbers
\nocite{*}
\setlength{\bibsep}{0pt}
\onecolumn
% Added for deterministic inline references after limitations.
\clearpage
\nolinenumbers
\nocite{*}
\setlength{\bibsep}{0pt}
\onecolumn
\bibliography{references}

\onecolumn
\appendix
"""

    rendered_once = _normalize_inline_references_backmatter_layout(latex_text)
    rendered_twice = _normalize_inline_references_backmatter_layout(rendered_once)

    assert rendered_once == rendered_twice
    assert rendered_once.count(r"\nocite{*}") == 1
    assert rendered_once.count(r"\setlength{\bibsep}{0pt}") == 1
    assert rendered_once.count(r"\bibliography{references}") == 1
    assert r"\clearpage" not in rendered_once
    assert rendered_once.index(r"\footnotesize") < rendered_once.index(
        r"\bibliography{references}"
    )
    assert rendered_once.index(r"\bibliography{references}") < rendered_once.index(
        r"\appendix"
    )
    assert r"\onecolumn" not in rendered_once
    assert r"\balance" not in rendered_once


def test_emphasize_main_results_visuals_for_layout_handles_real_layout_reviewer_packet():
    latex_text = r"""
\section{Experiments}
Intro text.
\begin{figure}[t]
\centering
\includegraphics[width=0.6\linewidth]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}
\begin{figure}[t]
\centering
\includegraphics[width=0.55\linewidth]{main_ablation_effects.png}
\caption{Ablation summary.}
\label{fig:ablation}
\end{figure}
\begin{table*}[t]
\centering
\small
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table*}
"""

    issue_packet = {
        "issues": [
            {
                "issue_id": "layout_main_evidence_readability",
                "category": "layout",
                "severity": "blocking",
                "title": "Main result figures and table are undersized and hard to read",
                "detail": "Figures 1 and 2 and Table 1 remain undersized on sparsely used pages.",
                "required_action": "layout_patch",
            }
        ]
    }

    emphasized = _emphasize_main_results_visuals_for_layout(latex_text)
    rendered = _apply_review_issue_packet_layout_actions(latex_text, issue_packet)

    assert r"\begin{figure}[t]" in emphasized
    assert (
        r"\includegraphics[width=\columnwidth,height=0.22\textheight,keepaspectratio]{main_tm_delta_comparison.png}"
        in emphasized
    )
    assert (
        r"\includegraphics[width=\columnwidth,height=0.18\textheight,keepaspectratio]{main_ablation_effects.png}"
        in emphasized
    )
    assert r"\begin{table}[t]" in emphasized
    assert "% Compacted for reference-style main-result layout." in emphasized
    assert r"\renewcommand{\arraystretch}{1.06}" in emphasized
    assert r"\setlength{\tabcolsep}{3pt}" in emphasized
    assert rendered == emphasized


def test_apply_review_issue_packet_layout_actions_relaxes_page_budget_anchors_for_underfill():
    latex_text = r"""
\section{Experiments}
Experiments text.

% Added for exact main-text page budget anchor 1.
\clearpage
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}

% Added for exact main-text page budget anchor 2.
\clearpage
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_ablation_effects.png}
\caption{Ablation summary.}
\label{fig:ablation}
\end{figure}

% Added for exact main-text page budget anchor 3.
\clearpage
\begin{table*}[t]
\centering
\small
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table*}
\section{Conclusion}
Conclusion text.

% Added for exact main-text page budget anchor 4.
\clearpage
\nolinenumbers
\nocite{*}
\bibliography{references}
\onecolumn
\appendix
"""

    issue_packet = {
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [
            {
                "issue_id": "layout_main_text_underfill",
                "category": "layout",
                "severity": "major",
                "title": "Main-text pagination is underfilled and poorly balanced",
                "detail": "Page 3 ends early and the references render in a single narrow left column with the right half of the page empty.",
                "required_action": "layout_patch",
            }
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        issue_packet,
    )

    assert "Added for exact main-text page budget anchor 4" not in rendered_once
    assert rendered_once.count("Added for main-text layout rebalance.") == 1
    assert rendered_once.index(r"\section{Conclusion}") < rendered_once.index(
        r"\begin{figure}[t]"
    )
    assert rendered_once.index(r"\begin{table*}[t]") < rendered_once.index(
        r"\bibliography{references}"
    )
    assert r"\setlength{\bibsep}{0pt}" in rendered_once
    assert r"\onecolumn" not in rendered_once
    assert "% Added for deterministic inline references after limitations." in rendered_once
    assert rendered_once == rendered_twice


def test_apply_review_issue_packet_layout_actions_repairs_main_float_pagination_and_captions():
    latex_text = r"""
\documentclass[11pt]{article}
\usepackage{xspace}
\begin{document}
\section{Experiments}
Experiments text with Figure~\ref{fig:tm-delta}, Table~\ref{tab:main-results}, and Figure~\ref{fig:ablation}.

\section{Conclusion}
Conclusion text.

\section{Limitations}
Limitations text.

\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{This is a grouped bar chart comparing two conditions, with gray bars labeled "baseline" and green bars labeled "exported model."}
\label{fig:tm-delta}
\end{figure*}

\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{The image is a two-bar vertical bar chart with the y-axis labeled "Baseline ca RMSD mean."}
\label{fig:ablation}
\end{figure*}

\begin{table*}[t]
\centering
\normalsize
\renewcommand{\arraystretch}{1.15}
\setlength{\tabcolsep}{6pt}
\input{../figures/key_result_table.tex}
\caption{Compact table for the main cohorts, baseline values, model values, and signed deltas.}
\label{tab:main-results}
\end{table*}

% Added for exact main-text page budget anchor 4.
\clearpage
\nolinenumbers
\nocite{*}
\bibliography{references}
\onecolumn
\appendix
\end{document}
"""

    issue_packet = {
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [
            {
                "issue_id": "layout_main_float_pagination",
                "category": "layout",
                "severity": "major",
                "title": "Main-text pages are severely underfilled because figures and table are pushed onto standalone float pages",
                "detail": "Pages 3-7 are underfilled and the main figures are detached onto separate pages after the conclusion.",
                "required_action": "layout_patch",
            },
            {
                "issue_id": "layout_alt_text_captions_main_figures",
                "category": "layout",
                "severity": "major",
                "title": "Figures 1-2 use alt-text-style captions instead of paper captions",
                "detail": "The captions are literal image descriptions and consume excessive space.",
                "required_action": "layout_patch",
            },
            {
                "issue_id": "figure_text_mismatch_figure1_cohort_labels",
                "category": "figure_text_mismatch",
                "severity": "major",
                "title": "Figure 1 cohort labels are ambiguous and out of sync with the table naming",
                "detail": "The variant identity is dropped in the figure labels.",
                "required_action": "fix_figure_reference",
                "section_id": "experiments",
                "claim_ids": [],
                "sentence_ids": [],
                "citation_ids": [],
                "figure_ids": ["Figure 1", "Table 1"],
            },
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        issue_packet,
    )

    assert rendered_once.count("Added for deterministic main-result float reflow.") == 1
    assert rendered_once.count(r"\begin{figure*}[p]") == 2
    assert r"\begin{table*}[t]" in rendered_once
    assert "This is a grouped bar chart comparing two conditions" not in rendered_once
    assert "The image is a two-bar vertical bar chart" not in rendered_once
    assert "ordered left to right as the local-memory CASP14 mini panel" in rendered_once
    assert r"\setlength{\bibsep}{0pt}" in rendered_once
    assert rendered_once.index(r"\label{fig:tm-delta}") > rendered_once.index(
        r"\section{Conclusion}"
    )
    assert rendered_once.index(r"\label{fig:ablation}") < rendered_once.index(
        r"\label{tab:main-results}"
    )
    assert rendered_once.index(r"\label{tab:main-results}") < rendered_once.index(
        r"\bibliography{references}"
    )
    assert r"\begin{table*}[t]" in rendered_once
    assert r"\end{table*}" in rendered_once
    assert rendered_once == rendered_twice


def test_apply_review_issue_packet_layout_actions_merges_primary_main_result_into_rebalance_page_for_real_underfill_packet():
    latex_text = r"""
\documentclass[11pt]{article}
\usepackage{xspace}
\begin{document}
\section{Experiments}
Experiments text with Figure~\ref{fig:tm-delta}, Table~\ref{tab:main-results}, and Figure~\ref{fig:ablation}.

% Added for main-text layout rebalance.
\clearpage
\section{Conclusion}
Conclusion text.

\section{Limitations}
Limitations text.

\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{Long caption that previously forced a standalone result page.}
\label{fig:tm-delta}
\end{figure*}

\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{Another long caption that previously forced a standalone float page.}
\label{fig:ablation}
\end{figure*}

\begin{table*}[t]
\centering
\normalsize
\renewcommand{\arraystretch}{1.15}
\setlength{\tabcolsep}{6pt}
\input{../figures/key_result_table.tex}
\caption{Compact table for the main cohorts, baseline values, model values, and signed deltas.}
\label{tab:main-results}
\end{table*}

% Added for exact main-text page budget anchor 4.
\clearpage
\nolinenumbers
\nocite{*}
\bibliography{references}
\onecolumn
\appendix
\end{document}
"""

    issue_packet = {
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [
            {
                "issue_id": "layout_main_budget_underfill",
                "category": "layout",
                "severity": "blocking",
                "title": "Main-budget pages are visibly underfilled",
                "detail": "Pages 5-7 each isolate a single undersized main-result float with very large blank margins, occupying isolated full pages.",
                "required_action": "layout_patch",
            },
            {
                "issue_id": "layout_main_result_float_scaling",
                "category": "layout",
                "severity": "major",
                "title": "Main result figures and table do not use the available page area effectively",
                "detail": "The result pages look padded rather than publication-ready and are not scaled or placed effectively.",
                "required_action": "layout_patch",
            },
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        issue_packet,
    )

    reflow_marker = "% Added for deterministic main-result float reflow."
    assert rendered_once.count(reflow_marker) == 1
    assert rendered_once.index(reflow_marker) < rendered_once.index(
        r"\section{Conclusion}"
    )
    assert r"\begin{figure}[t]" in rendered_once
    assert (
        r"\includegraphics[width=\columnwidth,height=0.22\textheight,keepaspectratio]{main_tm_delta_comparison.png}"
        in rendered_once
    )
    assert "green bars the exported model" in rendered_once
    assert r"\captionof{table}{Main-cohort baseline means" in rendered_once
    assert "Main-result calibration." in rendered_once
    assert rendered_once.index(r"\label{fig:tm-delta}") < rendered_once.index(
        r"\section{Conclusion}"
    )
    assert rendered_once.index(r"\label{fig:ablation}") < rendered_once.index(
        r"\bibliography{references}"
    )
    assert rendered_once.index(r"\label{tab:main-results}") < rendered_once.index(
        r"\bibliography{references}"
    )
    assert rendered_once == rendered_twice


def test_apply_review_issue_packet_layout_actions_preserves_exact_budget_architecture_on_pass_packet():
    latex_text = r"""
\section{Experiments}
Evidence text.
\section{Limitations}
Limitations text.
\nolinenumbers
\nocite{*}
\bibliography{references}
\appendix
\section{Additional Experimental Details}
\begin{center}
\input{../figures/appendix_repro_table.tex}
\captionof{table}{Reproducibility appendix table.}
\label{tab:appendix_repro_table}
\end{center}
"""
    pass_packet = {
        "review_verdict": "pass",
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [
            {
                "issue_id": "pdfrev_appendix_organization_001",
                "category": "appendix_organization",
                "severity": "minor",
            }
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(latex_text, pass_packet)
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        pass_packet,
    )

    assert rendered_once.count("Discussion and Evidence Boundary") == 1
    assert rendered_once.count("reference-style main-paper architecture") == 1
    assert "exact main-text page budget anchor 4" not in rendered_once
    assert "% Added for deterministic inline references after limitations." in rendered_once
    assert rendered_once.index("Discussion and Evidence Boundary") < rendered_once.index(
        r"\section{Limitations}"
    )
    assert rendered_once.index(r"\section{Limitations}") < rendered_once.index(r"\bibliography{references}")
    assert rendered_once == rendered_twice


def test_reference_style_architecture_rebalances_core_sections_without_long_discussion():
    latex_text = r"""
\section{Introduction}
Intro text.
\section{Related Work}
Related text.
\section{Methodology}
Method text.
\section{Experiments}
Evidence text.

% Added for deterministic main-result float reflow.
\begin{figure}[t]
\centering
\includegraphics[width=\columnwidth,height=0.22\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}
\section{Conclusion}
Conclusion text.
\section{Limitations}
Limitations text.
\nolinenumbers
\nocite{*}
\bibliography{references}
\appendix
\section{Additional Experimental Details}
\begin{center}
\input{../figures/appendix_repro_table.tex}
\captionof{table}{Reproducibility appendix table.}
\label{tab:appendix_repro_table}
\end{center}
"""
    pass_packet = {
        "review_verdict": "pass",
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(latex_text, pass_packet)
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        pass_packet,
    )

    assert "deterministic core-section balance: introduction" in rendered_once
    assert "deterministic core-section balance: related work" in rendered_once
    assert "deterministic core-section balance: methodology" in rendered_once
    assert "deterministic core-section balance: experiments" in rendered_once
    assert "deterministic core-section balance: conclusion" in rendered_once
    assert rendered_once.index("deterministic core-section balance: introduction") < rendered_once.index(
        r"\section{Related Work}"
    )
    assert rendered_once.index("deterministic core-section balance: related work") < rendered_once.index(
        r"\section{Methodology}"
    )
    assert rendered_once.index("deterministic core-section balance: methodology") < rendered_once.index(
        r"\section{Experiments}"
    )
    assert rendered_once.index("deterministic core-section balance: experiments") < rendered_once.index(
        "deterministic main-result float reflow"
    )
    discussion = rendered_once[
        rendered_once.index(r"\section{Discussion and Evidence Boundary}") : rendered_once.index(
            r"\section{Conclusion}"
        )
    ]
    assert "A stronger follow-up would need to make retrieval quality measurable" not in discussion
    assert len(discussion) < 5000
    assert rendered_once == rendered_twice


def test_soften_primary_result_preclearpage_keeps_primary_float_near_text():
    latex_text = r"""
\section{Experiments}
Evidence text.

% Added for exact main-text page budget anchor 1.
\clearpage
\begin{figure}[t]
\centering
\includegraphics[width=\columnwidth,height=0.22\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}

\section{Discussion and Evidence Boundary}
Discussion text.

% Added for exact main-text page budget anchor 4.
\onecolumn
\begin{multicols}{2}
\nolinenumbers
\nocite{*}
\bibliography{references}
\end{multicols}
\clearpage
\appendix
"""
    rendered_once = _soften_primary_result_preclearpage(latex_text)
    rendered_twice = _soften_primary_result_preclearpage(rendered_once)

    assert "% Added for deterministic primary-result proximity." in rendered_once
    assert "% Added for deterministic primary-result page fill." in rendered_once
    assert "% Added for deterministic post-primary-result page anchor." in rendered_once
    assert "% Added for exact main-text page budget anchor 1.\n\\clearpage\n\\begin{figure}[t]" not in rendered_once
    assert rendered_once.index(r"\section{Experiments}") < rendered_once.index(
        r"\begin{figure}[t]"
    )
    assert rendered_once.index(r"\end{figure}") < rendered_once.index(
        "% Added for deterministic post-primary-result page anchor."
    )
    assert rendered_once == rendered_twice
    crlf_rendered = _soften_primary_result_preclearpage(
        latex_text.replace(r"\begin{figure}[t]", r"\begin{figure}[!htbp]").replace(
            "\n", "\r\n"
        )
    )
    assert "% Added for deterministic primary-result proximity." in crlf_rendered
    assert "\\clearpage\r\n\\begin{figure}[!htbp]" not in crlf_rendered
    top_matter_rendered = _soften_primary_result_preclearpage(
        latex_text.replace(
            r"\begin{figure}[t]",
            "% Added for deterministic primary-result two-column top matter.\n\\twocolumn[\n\\label{fig:tm-delta}\n]",
        )
    )
    assert "% Added for deterministic primary-result proximity." in top_matter_rendered
    assert "\\clearpage\n% Added for deterministic primary-result two-column top matter." not in top_matter_rendered


def test_soften_secondary_result_preclearpage_keeps_ablation_table_near_text():
    latex_text = r"""
\section{Limitations}
Limitations text.

% Added for exact main-text page budget anchor 2.
\clearpage
\begin{figure}[t]
\centering
\includegraphics[width=\columnwidth,height=0.18\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{Ablation summary.}
\label{fig:ablation}
\end{figure}

\begin{center}
\input{../figures/key_result_table.tex}
\label{tab:main-results}
\end{center}

% Added for exact main-text page budget anchor 4.
\onecolumn
\begin{multicols}{2}
\nolinenumbers
\nocite{*}
\bibliography{references}
\end{multicols}
"""

    rendered_once = _soften_secondary_result_preclearpage(latex_text)
    rendered_twice = _soften_secondary_result_preclearpage(rendered_once)

    assert "% Added for deterministic secondary-result proximity." in rendered_once
    assert "% Added for deterministic secondary-result interpretation." not in rendered_once
    assert "% Added for deterministic secondary-result final-page fill." not in rendered_once
    assert "% Added for deterministic post-secondary-result page anchor." in rendered_once
    assert "% Added for exact main-text page budget anchor 2.\n\\clearpage\n\\begin{figure}[t]" not in rendered_once
    assert rendered_once.index(r"\section{Limitations}") < rendered_once.index(
        r"\begin{figure}[t]"
    )
    assert rendered_once.index(r"\end{center}") < rendered_once.index(
        "% Added for deterministic post-secondary-result page anchor."
    )
    assert rendered_once == rendered_twice


def test_exact_main_budget_packet_keeps_evidence_floats_near_text():
    latex_text = r"""
\section{Experiments}
Experiments text with Figure~\ref{fig:tm-delta} and Table~\ref{tab:main-results}.

% Added for exact main-text page budget anchor 1.
\clearpage
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}

% Added for exact main-text page budget anchor 2.
\clearpage
\begin{figure}[t]
\centering
\includegraphics[width=\linewidth]{main_ablation_effects.png}
\caption{Ablation figure.}
\label{fig:ablation}
\end{figure}

\begin{table}[t]
\centering
\small
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table}
\section{Discussion and Evidence Boundary}
Discussion text.
\section{Conclusion}
Conclusion text.
\nolinenumbers
\nocite{*}
\bibliography{references}
\appendix
Appendix text.
"""
    review_issue_packet = {
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        review_issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        review_issue_packet,
    )

    assert rendered_once == rendered_twice
    assert "% Added for deterministic primary-result proximity." in rendered_once
    assert "% Added for deterministic primary-result page fill." in rendered_once
    assert "% Added for deterministic secondary-result proximity." in rendered_once
    assert "% Added for deterministic secondary-result final-page fill." not in rendered_once
    assert (
        "% Added for exact main-text page budget anchor 1.\n\\clearpage\n\\begin{figure}[t]"
        not in rendered_once
    )
    assert (
        "% Added for exact main-text page budget anchor 2.\n\\clearpage\n\\begin{figure}[t]"
        not in rendered_once
    )


def test_apply_review_issue_packet_layout_actions_guards_page_four_orphan_fragment():
    latex_text = r"""
\section{Experiments}
Experiments text with Figure~\ref{fig:tm-delta}, Table~\ref{tab:main-results}, and Figure~\ref{fig:ablation}.

\begin{figure}[t]
\centering
\includegraphics[width=\columnwidth,height=0.22\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{Main delta comparison.}
\label{fig:tm-delta}
\end{figure}

\begin{figure}[t]
\centering
\includegraphics[width=\columnwidth,height=0.18\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{Ablation figure.}
\label{fig:ablation}
\end{figure}

\begin{table}[t]
\centering
\small
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table}

\section{Discussion and Evidence Boundary}
The central result is a controlled mixed outcome rather than a method win. Figure~\ref{fig:tm-delta} shows a small favorable movement on the primary and combined panels, but the CASP14 mini-panel reverses sign. Table~\ref{tab:main-results} keeps the exact values visible so that this sign pattern is not hidden behind a single aggregate. The most faithful interpretation is therefore that residual local retrieval can perturb predictions under the exported protocol, but the evidence is not stable enough to support a broad improvement claim.

This boundary follows from the intervention design. The added branch supplies local geometric prototypes as a residual pair-bias signal; it does not perform global template assembly, replace the folding stack, or add deep evolutionary evidence. The tracked local-memory and multiscale variants also do not separate enough to explain a reliable gain, so the correct next step is a larger controlled validation run with resolved retrieval-quality and runtime provenance rather than a stronger claim in this paper.

\section{Conclusion}
Conclusion text.
\nolinenumbers
\nocite{*}
\bibliography{references}
\appendix
Appendix text.
"""
    issue_packet = {
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [
            {
                "issue_id": "pdf_layout_p4_orphaned_fragment",
                "category": "layout",
                "severity": "major",
                "title": "Page 4 contains an orphaned sentence fragment caused by float placement",
                "detail": 'The sentence ending "this paper." is stranded by itself beneath Table 1.',
                "required_action": "layout_patch",
                "page_numbers": [4],
            }
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        issue_packet,
    )

    marker = "% Added for deterministic orphan-fragment guard."
    assert rendered_once == rendered_twice
    assert rendered_once.count(marker) == 1
    assert rendered_once.index(marker) < rendered_once.index(
        "This boundary follows from the intervention design."
    )
    assert rendered_once.index(r"\begin{samepage}") < rendered_once.index(
        "This boundary follows from the intervention design."
    )
    assert rendered_once.index("claim in this paper.") < rendered_once.index(
        r"\end{samepage}"
    )
    assert rendered_once.index(r"\end{samepage}") < rendered_once.index(
        r"\section{Conclusion}"
    )


def test_apply_review_issue_packet_layout_actions_removes_stale_main_float_reflow():
    latex_text = r"""
\section{Experiments}
Experiment prose.

% Added for deterministic main-result float reflow.
\setlength{\textfloatsep}{10pt}
\setlength{\dbltextfloatsep}{10pt}

\begin{figure}[t]
\centering
\includegraphics[width=\columnwidth]{main_tm_delta_comparison.png}
\caption{Main comparison.}
\label{fig:tm-delta}
\end{figure}

% Added for deterministic main-result interpretation.
\noindent\textbf{Reading Figure~\ref{fig:tm-delta}.}
The visual comparison is intentionally modest. The primary and combined panels move in the favorable direction, but the CASP14 mini-panel reverses sign, so the figure is best read as evidence that the retrieval branch can perturb predictions rather than as evidence of a stable gain. This interpretation is consistent with the paper's negative-result framing: the mechanism is plausible and controlled, but the exported evaluation does not justify a stronger benefit claim.

The figure also anchors why the surrounding text avoids a state-of-the-art narrative. A larger benchmark, resolved runtime manifest, and clearer seed controls would be needed before a small positive mean delta could be promoted from descriptive evidence to a robust method claim. In the current artifact, the correct role of the figure is to keep the mixed outcome visible and auditable without treating any single positive slice as decisive.

\section{Conclusion}
Conclusion prose.
"""

    rendered = _apply_review_issue_packet_layout_actions(latex_text, {"issues": []})

    assert "% Added for deterministic main-result float reflow." not in rendered
    assert "% Added for deterministic main-result interpretation." not in rendered
    assert r"\label{fig:tm-delta}" in rendered


def test_apply_review_issue_packet_layout_actions_fills_real_pdf_main_float_pages():
    latex_text = r"""
\documentclass[11pt]{article}
\usepackage{xspace}
\begin{document}
\section{Experiments}
Experiments text with Figure~\ref{fig:tm-delta}, Table~\ref{tab:main-results}, and Figure~\ref{fig:ablation}.

% Added for main-text layout rebalance.
\clearpage
\section{Conclusion}
Conclusion text.

\section{Limitations}
Limitations text.

\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.82\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{TM-score means for four cohorts.}
\label{fig:tm-delta}
\end{figure*}

\begin{figure*}[p]
\centering
\includegraphics[width=0.95\textwidth,height=0.68\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{Baseline CA RMSD for two variants.}
\label{fig:ablation}
\end{figure*}

\begin{table*}[t]
\centering
\normalsize
\renewcommand{\arraystretch}{1.18}
\setlength{\tabcolsep}{6pt}
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table*}

% Added for exact main-text page budget anchor 4.
\clearpage
\nolinenumbers
\nocite{*}
\bibliography{references}
\onecolumn
\appendix
\end{document}
"""

    issue_packet = {
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
        "issues": [
            {
                "issue_id": "PDFR-001",
                "category": "layout",
                "severity": "major",
                "title": "Main-text pagination is visibly underfilled and split across isolated float pages",
                "detail": "The main-paper layout is visibly broken: page 3 ends after a short carry-over paragraph, page 5 uses only the upper portion for Conclusion and Limitations, and pages 4, 6, and 7 are standalone figure/table pages with large unused whitespace. This float drift separates core evidence from nearby discussion.",
                "required_action": "layout_patch",
            }
        ],
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        issue_packet,
    )

    assert rendered_once.count("Added for deterministic main-result float reflow.") == 1
    assert (
        r"\includegraphics[width=\columnwidth,height=0.22\textheight,keepaspectratio]{main_tm_delta_comparison.png}"
        in rendered_once
    )
    assert (
        r"\includegraphics[width=\columnwidth,height=0.18\textheight,keepaspectratio]{main_ablation_effects.png}"
        in rendered_once
    )
    assert r"\footnotesize" in rendered_once
    assert r"\renewcommand{\arraystretch}{1.06}" in rendered_once
    assert r"\setlength{\tabcolsep}{3pt}" in rendered_once
    assert r"\captionof{table}{Main-cohort baseline means" in rendered_once
    assert rendered_once.index(r"\label{fig:tm-delta}") < rendered_once.index(
        r"\section{Conclusion}"
    )
    assert "Main-result calibration." in rendered_once
    assert "green bars the exported model" in rendered_once
    assert rendered_once.index(r"\label{tab:main-results}") < rendered_once.index(
        r"\bibliography{references}"
    )
    assert rendered_once == rendered_twice


def test_normalize_primary_variant_metric_row_labels_aligns_figure_and_table_variant_names():
    rows = [
        {
            "label": "casp14 public targets mini panel: Local memory pair bias branch",
            "subset": "casp14_public_targets_mini_panel",
            "component": "local_memory_pair_bias_branch",
            "model_variant": "single_scale_reference",
        },
        {
            "label": "combined primary and casp14 panels: Local memory pair bias branch",
            "subset": "combined_primary_and_casp14_panels",
            "component": "local_memory_pair_bias_branch",
            "model_variant": "single_scale_reference",
        },
        {
            "label": "protein structures time split primary panel: Local memory pair bias branch",
            "subset": "protein_structures_time_split_primary_panel",
            "component": "local_memory_pair_bias_branch",
            "model_variant": "single_scale_reference",
        },
        {
            "label": "casp14 public targets mini panel: Multiscale window bank",
            "subset": "casp14_public_targets_mini_panel",
            "component": "multiscale_window_bank",
            "model_variant": "multiscale_exploration",
        },
    ]

    normalized = _normalize_primary_variant_metric_row_labels(rows)

    assert [row["label"] for row in normalized] == [
        "CASP14 mini\nPair-bias",
        "Combined\nPair-bias",
        "Primary\nPair-bias",
        "CASP14 mini\nMulti",
    ]
    assert [row["table_label"] for row in normalized] == [
        "CASP14 mini (pair-bias)",
        "Combined (pair-bias)",
        "Primary (pair-bias)",
        "CASP14 mini (multi)",
    ]
    assert normalized[0]["full_label"] == rows[0]["label"]


def test_review_issue_packet_main_text_page_shortfall_preserves_anchor_budget_for_two_column_repair():
    issue_packet = {
        "issues": [
            {
                "issue_id": "pdf-main-layout-collapse",
                "category": "layout",
                "severity": "blocking",
                "title": "Main paper drops out of two-column format after page 2",
                "detail": "Pages 3-8 abandon the right column entirely.",
                "required_action": "layout_patch",
            }
        ],
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
            "page_budget_anchor_count": 4,
        },
    }

    assert _review_issue_packet_main_text_page_shortfall(issue_packet) == 5


def test_load_section_writeup_inputs_merges_layout_patch_state_page_budget(tmp_path):
    base_folder = tmp_path / "paper_pkg"
    inputs_dir = base_folder / "writeup_inputs"
    route_dir = base_folder / "codex_route"
    inputs_dir.mkdir(parents=True)
    route_dir.mkdir()
    (inputs_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (route_dir / "layout_patch_state.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_layout_patch_state_v1",
                "page_budget_anchor_active": True,
                "page_budget_anchor_count": 1,
                "page_budget": {
                    "constraint": "hard",
                    "policy": "exact",
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 7,
                    "page_budget_mismatch": True,
                },
                "page_budget_source_issue_ids": ["issue_main_page_budget"],
            }
        ),
        encoding="utf-8",
    )

    loaded = load_section_writeup_inputs(str(base_folder))
    issue_packet = loaded["review_issue_packet"]

    assert issue_packet["page_budget"]["expected_main_page_count"] == 8
    assert issue_packet["page_budget"]["actual_main_page_count"] == 7
    assert issue_packet["page_budget"]["page_budget_anchor_count"] == 1
    assert _review_issue_packet_main_text_page_shortfall(issue_packet) == 1


def test_merge_layout_patch_state_page_budget_keeps_packet_without_active_budget():
    issue_packet = {"issues": []}
    merged = _merge_layout_patch_state_page_budget(
        issue_packet,
        {
            "page_budget_anchor_active": False,
            "page_budget": {
                "expected_main_page_count": 8,
                "actual_main_page_count": 8,
                "page_budget_mismatch": False,
            },
        },
    )

    assert merged == issue_packet


def test_review_issue_packet_main_text_page_shortfall_preserves_exact_anchor_intent():
    issue_packet = {
        "issues": [
            {
                "issue_id": "issue_main_layout_blank_page_4",
                "category": "layout",
                "severity": "blocking",
                "title": "Main text contains an almost empty body page",
            }
        ],
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
            "page_budget_anchor_count": 2,
        },
    }

    assert _review_issue_packet_main_text_page_shortfall(issue_packet) == 2


def test_apply_review_issue_packet_layout_actions_restores_two_column_main_layout_for_collapse_issue():
    latex_text = r"""
\documentclass[11pt]{article}
\usepackage{xspace}
\begin{document}
\section{Experiments}
Experiments text.

\section{Conclusion}
Conclusion text.

\section{Limitations}
Limitations text.

\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{Long caption that previously forced a standalone result page.}
\label{fig:tm-delta}
\end{figure*}

\begin{figure*}[p]
\centering
\includegraphics[width=0.95\textwidth,height=0.68\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{Another long caption that previously forced a standalone float page.}
\label{fig:ablation}
\end{figure*}

\begin{table*}[t]
\centering
\normalsize
\renewcommand{\arraystretch}{1.18}
\setlength{\tabcolsep}{6pt}
\input{../figures/key_result_table.tex}
\caption{Main table.}
\label{tab:main-results}
\end{table*}

\clearpage
\nolinenumbers
\nocite{*}
\bibliography{references}
\onecolumn
\appendix
\end{document}
"""

    issue_packet = {
        "issues": [
            {
                "issue_id": "pdf-main-layout-collapse",
                "category": "layout",
                "severity": "blocking",
                "title": "Main paper drops out of two-column format after page 2",
                "detail": "Pages 3-8 abandon the right column entirely and confine figures and table to a reduced-width display region.",
                "required_action": "layout_patch",
            }
        ],
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
    }

    rendered_once = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )
    rendered_twice = _apply_review_issue_packet_layout_actions(
        rendered_once,
        issue_packet,
    )

    assert rendered_once.count("Added for deterministic two-column layout repair") == 1
    assert rendered_once.count(r"\begin{figure}[!t]") == 2
    assert rendered_once.count(r"\begin{table}[!t]") == 1
    assert r"\begin{figure*}[p]" not in rendered_once
    assert r"\begin{table*}[t]" not in rendered_once
    assert (
        r"\includegraphics[width=0.98\linewidth,height=0.34\textheight,keepaspectratio]{main_tm_delta_comparison.png}"
        in rendered_once
    )
    assert "Pair-bias denotes the local-memory pair-bias branch" in rendered_once
    assert rendered_once == rendered_twice


def test_apply_review_issue_packet_layout_actions_repairs_real_pdf_layout_002_caption_wording():
    latex_text = r"""
\section{Experiments}
Text.
\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_tm_delta_comparison.png}
\caption{This is a grouped bar chart comparing two conditions, with gray bars labeled "baseline" and green bars labeled "exported model."}
\label{fig:tm-delta}
\end{figure*}
\begin{figure*}[p]
\centering
\includegraphics[width=0.98\textwidth,height=0.78\textheight,keepaspectratio]{main_ablation_effects.png}
\caption{The image is a two-bar vertical bar chart with the y-axis labeled "Baseline ca RMSD mean."}
\label{fig:ablation}
\end{figure*}
\begin{table*}[t]
\centering
\input{../figures/key_result_table.tex}
\caption{Compact table for the main cohorts, baseline values, model values, and signed deltas.}
\label{tab:main-results}
\end{table*}
\clearpage
\nolinenumbers
\nocite{*}
\bibliography{references}
\appendix
"""

    issue_packet = {
        "issues": [
            {
                "issue_id": "pdf-layout-002",
                "category": "layout",
                "severity": "major",
                "title": "Figures 1-2 have obvious caption and readability problems",
                "detail": "The figure captions read like verbose accessibility descriptions instead of final paper copy.",
                "required_action": "layout_patch",
            }
        ],
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
    }

    rendered = _apply_review_issue_packet_layout_actions(
        latex_text,
        issue_packet,
    )

    assert "This is a grouped bar chart comparing two conditions" not in rendered
    assert "The image is a two-bar vertical bar chart" not in rendered
    assert "TM-score means for four cohorts" in rendered
    assert "Baseline CA RMSD for the local-memory pair-bias branch" in rendered
