import base64
import hashlib
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path

from PIL import Image
import pytest

import core.paper_stage_v2.plotting as plotting_module
import core.scientific_plotting.renderer as renderer_module
from core.settings import ExperimentConfig
from core.scientific_plotting.planner import (
    _humanize_metric_label,
    build_default_figure_specs,
)
from core.scientific_plotting.package_entry import render_default_package_figures
from core.scientific_plotting.renderer import (
    _prepare_table_preview_context,
    _bar_group_step,
    _compact_axis_label,
    _format_signed_delta,
    _horizontal_delta_row_label,
    _table_preview_column_weights,
    _table_preview_row_line_counts,
    _table_preview_wrap_widths,
    _wrap_table_preview_text,
    render_figure,
)
from core.scientific_plotting.schema import FigureSpec
from core.scientific_plotting.validators import validate_figure_spec


def test_render_default_package_figures_writes_manifest_and_planned_pngs(tmp_path):
    project_dir = tmp_path / "plot_pkg"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Controlled Figure Bundle",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model metric comparison",
                "caption_stub": "Main comparison.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Summarize the main matched baseline comparison.",
            },
            {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "style": "bar_grouped_hatch",
                "role": "main",
                "section_key": "experiments",
                "title": "Controlled ablation effect summary",
                "caption_stub": "Main ablation.",
                "claim_ids": ["claim_support_1"],
                "source_evidence_ids": ["ablation_metric_1"],
                "caption_intent": "Summarize the main controlled ablation comparison.",
            },
        ],
        "appendix_figure_specs": [
            {
                "figure_id": "appendix_training_loss",
                "filename": "appendix_training_loss.png",
                "style": "line_loss_with_inset",
                "role": "appendix",
                "section_key": "appendix",
                "title": "Training-loss trend across exported checkpoints",
                "caption_stub": "Appendix training trend.",
                "claim_ids": ["claim_appendix_1"],
                "source_evidence_ids": ["stage_metric_1"],
                "caption_intent": "Provide appendix-only stage-loss context.",
            }
        ],
        "variant_metric_rows": [
            {
                "label": "rmsd mean",
                "metric_name": "rmsd_mean",
                "baseline_value": 0.81,
                "model_value": 0.63,
                "delta": -0.18,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
            },
            {
                "label": "tm score",
                "metric_name": "tm_score",
                "baseline_value": 0.52,
                "model_value": 0.61,
                "delta": 0.09,
                "unit": "score",
                "objective_direction": "higher_is_better",
            },
        ],
        "ablation_effect_rows": [
            {
                "label": "full model",
                "metric_name": "rmsd_mean",
                "value": 0.63,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
            },
            {
                "label": "no retrieval",
                "metric_name": "rmsd_mean",
                "value": 0.77,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
            },
        ],
        "training_curve_rows": [
            {
                "step": 0,
                "label": "stage1 basic validation",
                "stage_name": "stage1_basic_validation",
                "loss": 1.30,
                "metric_name": "train_loss",
                "unit": "loss",
            },
            {
                "step": 1,
                "label": "stage2 real dataset validation",
                "stage_name": "stage2_real_dataset_validation",
                "loss": 1.05,
                "metric_name": "train_loss",
                "unit": "loss",
            },
            {
                "step": 2,
                "label": "stage3 systematic tuning",
                "stage_name": "stage3_systematic_tuning",
                "loss": 0.88,
                "metric_name": "train_loss",
                "unit": "loss",
            },
            {
                "step": 3,
                "label": "final",
                "stage_name": "final",
                "loss": 0.79,
                "metric_name": "train_loss",
                "unit": "loss",
            },
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert manifest.main_figure_names == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
    ]
    assert manifest.appendix_figure_names == ["appendix_training_loss.png"]
    assert manifest_payload["main_figure_names"] == manifest.main_figure_names
    assert manifest_payload["appendix_figure_names"] == manifest.appendix_figure_names
    assert manifest_payload["blocked_figures"] == []
    assert figure_review["schema_version"] == "paper_figure_review_v1"
    assert [
        row["review_status"] for row in figure_review["figure_reviews"]
        if row["role"] == "main"
    ] == ["approved_main_heuristic", "approved_main_heuristic"]
    assert all(
        row["review_mode"] == "heuristic"
        for row in figure_review["figure_reviews"]
    )
    assert any(
        row["review_status"] == "approved_appendix_heuristic"
        for row in figure_review["figure_reviews"]
    )

    for filename in [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "appendix_training_loss.png",
    ]:
        assert (project_dir / "figures" / filename).exists()
        assert (project_dir / "figures" / filename).with_suffix(".pdf").exists()
    render_log_by_id = {
        row["figure_id"]: row
        for row in manifest_payload["render_log"]
        if row.get("mode") == "paper_figure_data"
    }
    for figure_id in (
        "main_tm_delta_comparison",
        "main_ablation_effects",
        "appendix_training_loss",
    ):
        row = render_log_by_id[figure_id]
        assert row["canonical_asset_path"].endswith(".pdf")
        assert row["preview_asset_path"].endswith(".png")
        assert row["asset_paths"]["pdf_path"].endswith(".pdf")
        assert row["asset_paths"]["png_path"].endswith(".png")
        assert row["asset_semantics"]["canonical_asset"] == "pdf_path"
        assert row["asset_semantics"]["preview_asset"] == "png_path"
    for filename in [
        "numeric_metric_overview.png",
        "baseline_focus_overview.png",
        "key_result_table.png",
        "artifact_runtime_summary.png",
    ]:
        assert not (project_dir / "figures" / filename).exists()


def test_render_default_package_figures_writes_table_sidecar_assets(tmp_path):
    project_dir = tmp_path / "plot_pkg_table_sidecars"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Table Sidecars",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "style": "table_text_card",
                "role": "main",
                "section_key": "experiments",
                "title": "Main result table",
                "caption_stub": "Main table.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Summarize the main cohorts in a compact table.",
                "render_contract": {
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ],
        "appendix_figure_specs": [],
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.4523",
                "model": "0.4511",
                "delta": "-0.0011",
            }
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    render_default_package_figures(project_dir)

    latex_path = project_dir / "figures" / "key_result_table.tex"
    csv_path = project_dir / "figures" / "key_result_table.csv"
    png_path = project_dir / "figures" / "key_result_table.png"
    assert latex_path.exists()
    assert csv_path.exists()
    assert png_path.exists()
    latex_text = latex_path.read_text(encoding="utf-8")
    assert r"\begin{tabularx}" in latex_text
    assert r"\toprule" in latex_text
    assert r"\midrule" in latex_text
    assert r"\bottomrule" in latex_text
    assert r"R{0.18\linewidth}" in latex_text
    assert r"R{0.14\linewidth}" not in latex_text
    assert "Main result table" not in latex_text
    csv_text = csv_path.read_text(encoding="utf-8")
    assert "Cohort,Baseline,Model,Delta" in csv_text
    assert "Low-homology holdout" in csv_text
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    render_log_by_id = {
        row["figure_id"]: row for row in manifest_payload["render_log"] if "figure_id" in row
    }
    assert render_log_by_id["main_result_table"]["asset_paths"] == {
        "png_path": "figures/key_result_table.png",
        "csv_path": "figures/key_result_table.csv",
        "latex_path": "figures/key_result_table.tex",
    }
    assert render_log_by_id["main_result_table"]["canonical_asset_path"] == (
        "figures/key_result_table.tex"
    )
    assert render_log_by_id["main_result_table"]["data_asset_path"] == (
        "figures/key_result_table.csv"
    )
    assert render_log_by_id["main_result_table"]["preview_asset_path"] == (
        "figures/key_result_table.png"
    )
    assert render_log_by_id["main_result_table"]["asset_semantics"] == {
        "canonical_asset": "latex_path",
        "data_asset": "csv_path",
        "preview_asset": "png_path",
        "editable_sidecar": "",
        "canonical_asset_format": "tex",
        "preview_asset_format": "png",
    }
    assert render_log_by_id["main_result_table"]["plot_kind"] == "table"


def test_artifact_visual_qa_preserves_card_asset_semantics():
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Visual QA Asset Semantics",
        "domain": "generic_ai4s",
        "main_figure_specs": [
            {
                "figure_id": "main_method_result",
                "filename": "main_method_result.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
            }
        ],
        "main_table_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "plot_kind": "table",
                "role": "main",
                "section_key": "experiments",
                "claim_ids": ["claim_table_1"],
                "source_evidence_ids": ["table_metric_1"],
            }
        ],
    }
    figure_review = {
        "figure_reviews": [
            {
                "figure_id": "main_method_result",
                "review_status": "approved_main_heuristic",
                "review_mode": "heuristic",
            },
            {
                "figure_id": "main_result_table",
                "review_status": "approved_main_heuristic",
                "review_mode": "heuristic",
            },
        ]
    }
    figure_cards_manifest = {
        "figure_cards": [
            {
                "figure_id": "main_method_result",
                "figure_path": "figures/main_method_result.png",
                "asset_paths": {
                    "png_path": "figures/main_method_result.png",
                    "pdf_path": "figures/main_method_result.pdf",
                    "csv_path": "figures/main_method_result.csv",
                    "svg_path": "figures/main_method_result.svg",
                },
                "canonical_asset_path": "figures/main_method_result.pdf",
                "data_asset_path": "figures/main_method_result.csv",
                "preview_asset_path": "figures/main_method_result.png",
                "editable_sidecar_path": "figures/main_method_result.svg",
                "asset_semantics": {
                    "canonical_asset": "pdf_path",
                    "data_asset": "csv_path",
                    "preview_asset": "png_path",
                    "editable_sidecar": "svg_path",
                    "canonical_asset_format": "pdf",
                    "preview_asset_format": "png",
                },
            },
            {
                "figure_id": "main_result_table",
                "figure_path": "figures/key_result_table.png",
                "asset_paths": {
                    "png_path": "figures/key_result_table.png",
                    "csv_path": "figures/key_result_table.csv",
                    "latex_path": "figures/key_result_table.tex",
                },
                "canonical_asset_path": "figures/key_result_table.tex",
                "data_asset_path": "figures/key_result_table.csv",
                "preview_asset_path": "figures/key_result_table.png",
                "asset_semantics": {
                    "canonical_asset": "latex_path",
                    "data_asset": "csv_path",
                    "preview_asset": "png_path",
                    "editable_sidecar": "",
                    "canonical_asset_format": "tex",
                    "preview_asset_format": "png",
                },
            },
        ]
    }

    payload = plotting_module._build_artifact_visual_qa_payload(
        paper_figure_data_payload=paper_figure_data,
        figure_review_payload=figure_review,
        figure_cards_manifest_payload=figure_cards_manifest,
    )
    rows = {row["artifact_id"]: row for row in payload["visual_artifacts"]}

    figure_row = rows["main_method_result"]
    assert figure_row["asset_paths"] == {
        "png_path": "figures/main_method_result.png",
        "pdf_path": "figures/main_method_result.pdf",
        "csv_path": "figures/main_method_result.csv",
        "svg_path": "figures/main_method_result.svg",
    }
    assert figure_row["canonical_asset_path"] == "figures/main_method_result.pdf"
    assert figure_row["data_asset_path"] == "figures/main_method_result.csv"
    assert figure_row["preview_asset_path"] == "figures/main_method_result.png"
    assert figure_row["editable_sidecar_path"] == "figures/main_method_result.svg"
    assert figure_row["asset_semantics"]["canonical_asset"] == "pdf_path"
    assert figure_row["asset_semantics"]["data_asset"] == "csv_path"
    assert figure_row["asset_semantics"]["preview_asset"] == "png_path"

    table_row = rows["main_result_table"]
    assert table_row["asset_paths"] == {
        "png_path": "figures/key_result_table.png",
        "csv_path": "figures/key_result_table.csv",
        "latex_path": "figures/key_result_table.tex",
    }
    assert table_row["canonical_asset_path"] == "figures/key_result_table.tex"
    assert table_row["data_asset_path"] == "figures/key_result_table.csv"
    assert table_row["preview_asset_path"] == "figures/key_result_table.png"
    assert table_row["editable_sidecar_path"] == ""
    assert table_row["asset_semantics"]["canonical_asset"] == "latex_path"
    assert table_row["asset_semantics"]["data_asset"] == "csv_path"
    assert table_row["asset_semantics"]["preview_asset"] == "png_path"


def test_figure_cards_and_visual_qa_include_prior_method_limitations(tmp_path):
    project_dir = tmp_path / "prior_limitations_cards"
    project_dir.mkdir()
    figures_dir = project_dir / "figures"
    figures_dir.mkdir()
    for figure_id in ("prior_method_limitations", "main_method_overview"):
        Image.new("RGB", (1000, 600), color=(240, 248, 255)).save(
            figures_dir / f"{figure_id}.png",
            format="PNG",
        )
        (figures_dir / f"{figure_id}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="600"></svg>',
            encoding="utf-8",
        )
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Managed Image Figures",
        "domain": "generic_ai4s",
        "codex_managed_image_figures": [
            {
                "figure_id": "prior_method_limitations",
                "filename_png": "prior_method_limitations.png",
                "filename_svg": "prior_method_limitations.svg",
                "role": "main",
                "section_key": "introduction",
                "allowed_locations": ["introduction"],
                "prompt_kind": "prior_method_limitations",
                "claim_ids": ["claim_intro_1"],
                "source_evidence_ids": ["evidence_intro_1"],
                "caption_intent": "Motivate limitations of prior methods.",
                "generation_status": "generated",
                "asset_paths": {
                    "png_path": "figures/prior_method_limitations.png",
                    "svg_path": "figures/prior_method_limitations.svg",
                },
            },
            {
                "figure_id": "main_method_overview",
                "filename_png": "main_method_overview.png",
                "filename_svg": "main_method_overview.svg",
                "role": "main",
                "section_key": "methodology",
                "allowed_locations": ["methodology"],
                "prompt_kind": "main_method_overview",
                "claim_ids": ["claim_method_1"],
                "source_evidence_ids": ["evidence_method_1"],
                "caption_intent": "Summarize the paper methodology.",
                "generation_status": "generated",
                "asset_paths": {
                    "png_path": "figures/main_method_overview.png",
                    "svg_path": "figures/main_method_overview.svg",
                },
            },
        ],
        "main_figure_specs": [],
        "appendix_figure_specs": [],
        "main_table_specs": [],
        "appendix_table_specs": [],
    }
    figure_manifest = {
        "render_log": [
            {
                "mode": "codex_managed",
                "figure_id": "prior_method_limitations",
                "asset_paths": {
                    "png_path": "figures/prior_method_limitations.png",
                    "svg_path": "figures/prior_method_limitations.svg",
                },
                "asset_generation_backend": "direct_image_generation",
            },
            {
                "mode": "codex_managed",
                "figure_id": "main_method_overview",
                "asset_paths": {
                    "png_path": "figures/main_method_overview.png",
                    "svg_path": "figures/main_method_overview.svg",
                },
                "asset_generation_backend": "direct_image_generation",
            },
        ]
    }
    figure_review = {
        "figure_reviews": [
            {
                "figure_id": "prior_method_limitations",
                "review_status": "approved_main_codex_asset",
                "review_mode": "codex_asset",
            },
            {
                "figure_id": "main_method_overview",
                "review_status": "approved_main_codex_asset",
                "review_mode": "codex_asset",
            },
        ]
    }

    cards = plotting_module._build_figure_cards_payload(
        project_dir=project_dir,
        paper_figure_data_payload=paper_figure_data,
        figure_manifest_payload=figure_manifest,
        figure_review_payload=figure_review,
    )
    visual_qa = plotting_module._build_artifact_visual_qa_payload(
        paper_figure_data_payload=paper_figure_data,
        figure_review_payload=figure_review,
        figure_cards_manifest_payload=cards,
    )

    cards_by_id = {row["figure_id"]: row for row in cards["figure_cards"]}
    assert cards["main_figure_card_ids"] == [
        "prior_method_limitations",
        "main_method_overview",
    ]
    assert cards_by_id["prior_method_limitations"]["allowed_locations"] == [
        "introduction"
    ]
    assert cards_by_id["prior_method_limitations"]["asset_paths"] == {
        "png_path": "figures/prior_method_limitations.png",
        "svg_path": "figures/prior_method_limitations.svg",
        "pdf_path": "figures/prior_method_limitations.pdf",
    }
    qa_by_id = {
        row["artifact_id"]: row for row in visual_qa["visual_artifacts"]
    }
    assert visual_qa["approved_main_figure_ids"] == [
        "prior_method_limitations",
        "main_method_overview",
    ]
    assert qa_by_id["prior_method_limitations"]["section_key"] == "introduction"
    assert qa_by_id["prior_method_limitations"]["claim_ids"] == ["claim_intro_1"]
    assert visual_qa["qa_gate_blocking_ids"] == []


def test_managed_image_prior_limitations_paths_are_isolated_from_main_method(tmp_path):
    project_dir = tmp_path / "managed_image_paths"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir
        / "inputs"
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": stage_dir
        / "render"
        / "codex_method_figure_output.json",
        "codex_method_figure_status_path": stage_dir
        / "render"
        / "codex_method_figure_status.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
    }

    prior_paths = plotting_module._codex_managed_image_figure_paths(
        paths,
        prior_spec,
    )
    main_paths = plotting_module._codex_managed_image_figure_paths(
        paths,
        {"figure_id": "main_method_overview"},
    )
    result = plotting_module._blocked_codex_managed_image_figure_result(
        paths=paths,
        spec=prior_spec,
        reason="codex_managed_image_figure_image_backend_missing:prior_method_limitations",
    )

    assert result["success"] is False
    assert result["local_fallback_allowed"] is False
    assert prior_paths["codex_method_figure_status_path"] != (
        main_paths["codex_method_figure_status_path"]
    )
    assert prior_paths["main_method_figure_png_path"].name == (
        "prior_method_limitations.png"
    )
    assert not Path(paths["codex_method_figure_status_path"]).exists()
    assert not Path(paths["main_method_figure_png_path"]).exists()
    assert prior_paths["codex_method_figure_status_path"].exists()


def test_prior_method_limitations_prompt_disallows_formal_title_but_allows_conclusion_callout():
    prompt = plotting_module._build_managed_image_figure_image_prompt(
        paper_figure_data_payload={"palette": ["#D6404E", "#66C2A5"]},
        spec={
            "figure_id": "prior_method_limitations",
            "filename_png": "prior_method_limitations.png",
            "filename_svg": "prior_method_limitations.svg",
            "prompt_kind": "prior_method_limitations",
            "title": "Limitations of Prior Methods",
            "caption_intent": "Motivate limitations of prior methods.",
            "motivation_figure_brief": {
                "paper_title": "Test paper",
                "domain": "protein_structure",
            },
        },
    )

    assert "Do not render a formal figure title" in prompt
    assert "one short task-grounded scientific conclusion callout" in prompt
    assert "must not be a substitute for the LaTeX caption" in prompt
    assert "non-rendered title metadata is intentionally omitted" in prompt
    assert "Do not write any formal figure title" in prompt
    assert "Limitations of Prior Methods" not in prompt
    assert "\nTitle: Limitations of Prior Methods\n" not in prompt


def test_prior_method_limitations_prompt_requests_square_aaai_schematic():
    prompt = plotting_module._build_managed_image_figure_image_prompt(
        paper_figure_data_payload={"palette": ["#D6404E", "#66C2A5"]},
        spec={
            "figure_id": "prior_method_limitations",
            "filename_png": "prior_method_limitations.png",
            "filename_svg": "prior_method_limitations.svg",
            "prompt_kind": "prior_method_limitations",
            "title": "Limitations of Prior Methods",
            "caption_intent": "Motivate limitations of prior methods.",
            "motivation_figure_brief": {
                "paper_title": "Predicting fatigue in heterogeneous alloys",
                "domain": "materials_science",
                "hypothesis_text": (
                    "Existing bulk descriptors miss grain-boundary topology; the proposed "
                    "method injects a local interface graph into the fatigue predictor."
                ),
                "primary_claims": [
                    {
                        "claim_id": "claim_materials_1",
                        "claim_text": "Local interface graphs restore missing microstructure context.",
                    }
                ],
                "codex_instruction": "Infer the visual argument from this task evidence.",
            },
        },
    )

    assert "1:1 square" in prompt
    assert "first-page right-column top" in prompt
    assert "semantic contract, not a prescribed node-and-arrow template" in prompt
    assert "task-specific scientific glyphs" in prompt
    assert "roughly three to seven concise technical labels" in prompt
    assert "small light-neutral grouping fills are allowed" in prompt
    assert "existing-method assumption, missing scientific context or relation" in prompt
    assert "Do not diagram the proposed method" in prompt
    assert "grain-boundary topology" in prompt
    assert "Local interface graphs restore missing microstructure context" in prompt
    assert '"domain": "materials_science"' in prompt
    assert "exactly three visible labels" not in prompt
    assert "exactly four solid directed connectors" not in prompt
    assert "Fragmented priors" not in prompt
    assert "Missing context" not in prompt
    assert "protein structure" not in prompt.lower()
    assert len(prompt) < 6500


def test_motivation_figure_brief_carries_real_cross_domain_claim_text():
    brief = plotting_module._motivation_figure_brief(
        paper_package_manifest={
            "goal": "Forecast battery degradation from sparse cycling histories",
            "domain": "electrochemistry",
            "reference_style_hints": {
                "reference_dir_present": True,
                "reference_files": ["reference-paper.pdf"],
                "reference_profile_mode": "style_only_local_references",
            },
        },
        registry={
            "paper_facing_hypothesis": {
                "text": "Prior aggregate curves hide local phase-transition context."
            },
            "evidence_items": [
                {
                    "evidence_type": "key_finding",
                    "value": "The transition-aware descriptor separates two aging regimes.",
                }
            ],
        },
        claim_graph={
            "claims": [
                {
                    "claim_id": "claim_electrochemistry_1",
                    "claim_text": (
                        "Cycle-level averages miss short-lived voltage signatures near "
                        "phase transitions.\n\n"
                        "Scientific Intuition: Local transitions precede aggregate drift.\n\n"
                        "**Novelty**\n"
                        "Prior curve-only models cannot represent phase-local context."
                    ),
                }
            ]
        },
        artifact_plan={"planning_units": []},
    )

    assert brief["domain"] == "electrochemistry"
    assert "local phase-transition context" in brief["hypothesis_text"]
    assert "short-lived voltage signatures" in brief["primary_claims"][0]["claim_text"]
    assert "Local transitions precede aggregate drift" in (
        brief["motivation_source_excerpts"]["scientific_intuition"]
    )
    assert "Prior curve-only models" in (
        brief["motivation_source_excerpts"]["prior_work_boundary"]
    )
    assert "Keep the proposed method out of this figure" in brief["codex_instruction"]
    assert "protein" not in json.dumps(brief, ensure_ascii=False).lower()


def test_prior_method_limitations_vlm_prompt_scores_grounded_cross_domain_design():
    prompt = plotting_module._build_method_figure_vlm_review_prompt(
        paper_figure_data_payload={},
        review_row={
            "figure_id": "prior_method_limitations",
            "review_status": "approved_main_deterministic",
            "review_basis": ["asset_presence"],
            "claim_ids": ["claim_1"],
        },
        attempt_index=1,
        asset_record={"png": {"width": 1024, "height": 1024}},
        spec={
            "figure_id": "prior_method_limitations",
            "prompt_kind": "prior_method_limitations",
            "title": "Limitations of Prior Methods",
            "caption_intent": "Motivate limitations of prior methods.",
            "motivation_figure_brief": {
                "paper_title": "Catalyst discovery with sparse spectroscopy",
                "domain": "catalysis",
                "hypothesis_text": (
                    "Prior scalar descriptors discard local coordination context; the "
                    "proposed model fuses spectra with a reaction-site graph."
                ),
                "primary_claims": [
                    {
                        "claim_id": "claim_catalysis_1",
                        "claim_text": "Reaction-site graphs recover local coordination context.",
                    }
                ],
            },
        },
    )

    assert "pure white outer canvas and margins" in prompt
    assert "allow restrained light-neutral fills" in prompt
    assert "Judge the semantic argument before local cosmetics" in prompt
    assert "generic circles" in prompt
    assert "Domain-specific motifs and technical labels are desirable" in prompt
    assert "Do not enforce a fixed number of nodes, labels, panels, or arrows" in prompt
    assert (
        "A concise in-figure scientific conclusion callout is not automatically a title, "
        "headline, or caption"
    ) in prompt
    assert (
        "Only set primary_content_readable false when an essential primary node label, "
        "relation, or route"
    ) in prompt
    assert "secondary_label_marginal" in prompt
    assert "placement_scale_readability_marginal" in prompt
    assert '"check_id": "old_method_limitation_grounding"' in prompt
    assert "rather than the proposed architecture" in prompt
    assert "Landscape layout has stable spacing" not in prompt
    assert '"scientific_grounding": 1-5' in prompt
    assert '"overall_score": integer 1-5' in prompt
    assert '"preserve_strengths"' in prompt
    assert "local coordination context" in prompt
    assert '"domain": "catalysis"' in prompt
    assert "exactly four solid directed connectors" not in prompt
    assert "protein structure" not in prompt.lower()
    assert '"must_show": []' in prompt
    assert "downstream model or analysis -> explicitly depicted predicted/estimated output" not in prompt


def test_visual_gate_prompt_requests_fixed_non_waivable_predicates():
    prompt = plotting_module._build_method_figure_vlm_review_prompt(
        paper_figure_data_payload={},
        review_row={
            "figure_id": "main_method_overview",
            "review_status": "approved_main_deterministic",
            "review_basis": ["asset_presence"],
        },
        attempt_index=1,
        asset_record={"png": {"width": 1536, "height": 1024}},
        spec={
            "figure_id": "main_method_overview",
            "prompt_kind": "main_method_overview",
            "method_figure_brief": {
                "domain": "materials_discovery",
                "hypothesis_text": "A retrieved candidate representation is injected before prediction.",
            },
        },
    )

    assert '"non_waivable_checks"' in prompt
    assert '"scientific_content_consistent": boolean' in prompt
    assert '"caption_claim_aligned": boolean' in prompt
    assert '"directed_flow_invariants_satisfied": boolean' in prompt
    assert '"primary_content_readable": boolean' in prompt
    assert '"main_visual_argument_complete": boolean' in prompt
    assert "Python policy owns the final gate decision" in prompt


def test_visual_gate_structured_review_blocks_failed_non_waivable_even_when_vlm_approves():
    normalized = plotting_module._normalize_method_figure_vlm_review_payload(
        {
            "approved": True,
            "issues": [
                {
                    "family": "minor_alignment_or_spacing",
                    "evidence": "One secondary annotation is slightly offset.",
                    "revision_action": "Align the annotation.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": False,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "quality_scores": {
                "scientific_grounding": 5,
                "visual_argument": 4,
                "information_density": 4,
                "visual_hierarchy": 4,
                "placement_readability": 4,
            },
            "overall_score": 4,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }
    )

    assert normalized["approved"] is False
    assert normalized["review_status"] == "blocked"
    assert normalized["decision"]["outcome"] == "blocked_non_waivable"
    assert normalized["decision"]["loop_action"] == "repair"
    assert normalized["decision"]["failed_non_waivable_checks"] == [
        "directed_flow_invariants_satisfied"
    ]


def test_visual_gate_structured_review_approves_advisory_even_when_vlm_blocks():
    normalized = plotting_module._normalize_method_figure_vlm_review_payload(
        {
            "approved": False,
            "issues": [
                {
                    "family": "minor_alignment_or_spacing",
                    "evidence": "A secondary label could be aligned more tightly.",
                    "revision_action": "Optionally align the secondary label.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": True,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "quality_scores": {
                "scientific_grounding": 5,
                "visual_argument": 4,
                "information_density": 4,
                "visual_hierarchy": 4,
                "placement_readability": 4,
            },
            "overall_score": 4,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }
    )

    assert normalized["approved"] is True
    assert normalized["review_status"] == "approved_main_vlm"
    assert normalized["decision"]["outcome"] == "approved_with_advisory"
    assert normalized["decision"]["loop_action"] == "approve"
    assert normalized["decision"]["issue_counts_by_severity"] == {
        "hard_block": 0,
        "repairable": 0,
        "advisory": 1,
    }


def test_visual_gate_structured_review_keeps_repairable_issue_blocked():
    normalized = plotting_module._normalize_method_figure_vlm_review_payload(
        {
            "approved": True,
            "issues": [
                {
                    "family": "primary_label_marginal",
                    "evidence": "The primary output label is marginal at placement scale.",
                    "revision_action": "Enlarge the primary output label.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": True,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }
    )

    assert normalized["approved"] is False
    assert normalized["review_status"] == "blocked"


def test_visual_gate_retry_exhaustion_approves_repairable_only_review(monkeypatch):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    review_row = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "review_mode": "vlm_codex_asset",
        "problems": ["One secondary label remains marginal."],
        "revision_actions": ["Optionally enlarge the secondary label."],
        "quality_scores": {
            "scientific_grounding": 4,
            "visual_argument": 4,
            "information_density": 4,
            "visual_hierarchy": 4,
            "placement_readability": 3,
        },
        "overall_score": 4,
        "vlm_review": {
            "approved": False,
            "review_status": "blocked",
            "caption_match": "aligned",
            "aaai_readability": "marginal",
            "decision": {
                "outcome": "repairable",
                "loop_action": "repair",
                "non_waivable_checks": {
                    key: True
                    for key in plotting_module.VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS
                },
                "failed_non_waivable_checks": [],
                "hard_blocker_families": [],
                "repairable_issue_families": ["primary_label_marginal"],
                "advisory_issue_families": [],
                "unknown_issue_families": [],
                "missing_or_invalid_non_waivable_checks": [],
            },
        },
    }

    resolved = plotting_module._resolve_visual_gate_retry_exhaustion(
        review_row,
        attempt_count=3,
        max_total_attempts=3,
    )

    assert resolved["review_status"] == "approved_main_vlm_after_exhaustion"
    assert resolved["vlm_review"]["approved"] is True
    assert resolved["vlm_review"]["decision"]["outcome"] == (
        "approved_after_exhaustion"
    )
    assert resolved["vlm_review"]["decision"]["exhaustion_resolution"][
        "waived_checks"
    ] == []


def test_visual_gate_retry_exhaustion_can_waive_marginal_readability_only(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    review_row = {
        "figure_id": "prior_method_limitations",
        "review_status": "blocked",
        "review_mode": "vlm_codex_asset",
        "quality_scores": {
            "scientific_grounding": 4,
            "visual_argument": 4,
            "information_density": 4,
            "visual_hierarchy": 3,
            "placement_readability": 2,
        },
        "overall_score": 3,
        "vlm_review": {
            "approved": False,
            "review_status": "blocked",
            "caption_match": "aligned",
            "aaai_readability": "marginal",
            "decision": {
                "outcome": "blocked_non_waivable",
                "loop_action": "repair",
                "non_waivable_checks": {
                    "scientific_content_consistent": True,
                    "caption_claim_aligned": True,
                    "directed_flow_invariants_satisfied": True,
                    "primary_content_readable": False,
                    "main_visual_argument_complete": True,
                },
                "failed_non_waivable_checks": ["primary_content_readable"],
                "hard_blocker_families": [
                    "primary_content_readable",
                    "primary_content_unreadable",
                ],
                "repairable_issue_families": [
                    "placement_scale_readability_marginal",
                    "major_layout_imbalance",
                ],
                "advisory_issue_families": [],
                "unknown_issue_families": [],
                "missing_or_invalid_non_waivable_checks": [],
            },
        },
    }

    resolved = plotting_module._resolve_visual_gate_retry_exhaustion(
        review_row,
        attempt_count=2,
        max_total_attempts=2,
    )

    assert resolved["review_status"] == "approved_main_vlm_after_exhaustion"
    resolution = resolved["vlm_review"]["decision"]["exhaustion_resolution"]
    assert resolution["waived_checks"] == ["primary_content_readable"]
    assert resolution["original_outcome"] == "blocked_non_waivable"


def test_visual_gate_loose_mode_approves_only_exhausted_transport_review(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    deferred_review = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "review_mode": "codex_asset_vlm_deferred",
        "supports_claim": False,
        "vlm_review_deferred": True,
        "vlm_review_deferred_reason": "transient_backend_retry_exhausted",
        "problems": [
            "method_figure_vlm_review_exception:ConnectTimeout: reviewer unavailable"
        ],
        "vlm_review": {
            "attempted": True,
            "approved": False,
            "review_status": "blocked_deferred_transient_backend_failure",
            "retryable": True,
            "deferred": True,
            "deferred_reason": "transient_backend_retry_exhausted",
            "vlm_retry_attempt_count": 3,
            "vlm_retry_max_attempts": 3,
            "vlm_retry_exhausted": True,
            "vlm_candidate_schedule_exhausted": True,
            "vlm_transient_candidate_exhausted": True,
            "terminal_failure_scope": "candidate_transient",
            "problems": [
                "method_figure_vlm_review_exception:ConnectTimeout: reviewer unavailable"
            ],
            "review_basis": ["vlm_method_figure_review"],
        },
    }

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "strict",
        raising=False,
    )
    monkeypatch.setattr(
        ExperimentConfig,
        "PAPER_GATE_MODE",
        "loose",
        raising=False,
    )
    strict = plotting_module._resolve_visual_gate_retry_exhaustion(
        deferred_review,
        attempt_count=1,
        max_total_attempts=3,
        asset_generation_backend="direct_image_generation",
        asset_record={"png": {"sha256": "a" * 64}},
    )

    assert strict["review_status"] == "blocked"
    assert "exhaustion_resolution" not in strict

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "loose",
        raising=False,
    )
    monkeypatch.setattr(
        ExperimentConfig,
        "PAPER_GATE_MODE",
        "strict",
        raising=False,
    )
    loose = plotting_module._resolve_visual_gate_retry_exhaustion(
        deferred_review,
        attempt_count=1,
        max_total_attempts=3,
        asset_generation_backend="direct_image_generation",
        asset_record={"png": {"sha256": "a" * 64}},
    )

    assert loose["review_status"] == (
        "approved_main_loose_after_review_exhaustion"
    )
    assert loose["supports_claim"] is False
    assert loose["vlm_review"]["approved"] is False
    assert loose["vlm_review"]["review_status"] == (
        "blocked_deferred_transient_backend_failure"
    )
    resolution = loose["exhaustion_resolution"]
    assert resolution["policy_mode"] == "loose"
    assert resolution["reason"] == "transient_review_unavailable"
    assert resolution["vlm_review_approved"] is False
    assert resolution["asset_sha256"] == "a" * 64

    not_exhausted_review = deepcopy(deferred_review)
    not_exhausted_review["vlm_review"]["vlm_retry_attempt_count"] = 2
    not_exhausted_review["vlm_review"]["vlm_retry_exhausted"] = False
    not_exhausted_review["vlm_review"]["deferred"] = False
    not_exhausted_review["vlm_review"]["deferred_reason"] = ""
    not_exhausted_review["vlm_review_deferred"] = False
    not_exhausted_review["vlm_review_deferred_reason"] = ""
    not_exhausted = plotting_module._resolve_visual_gate_retry_exhaustion(
        not_exhausted_review,
        attempt_count=1,
        max_total_attempts=3,
        asset_generation_backend="direct_image_generation",
        asset_record={"png": {"sha256": "a" * 64}},
    )

    assert not_exhausted["review_status"] == "blocked"
    assert "exhaustion_resolution" not in not_exhausted


def test_visual_gate_loose_mode_never_overrides_known_scientific_blocker_history(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "loose",
        raising=False,
    )
    hard_review = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "review_mode": "vlm_codex_asset",
        "vlm_review": {
            "attempted": True,
            "approved": False,
            "review_status": "blocked",
            "retryable": True,
            "decision": {
                "outcome": "blocked_non_waivable",
                "failed_non_waivable_checks": [
                    "scientific_content_consistent"
                ],
                "hard_blocker_families": ["scientific_content_conflict"],
                "unknown_issue_families": [],
                "missing_or_invalid_non_waivable_checks": [],
            },
        },
    }
    transport_review = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "review_mode": "codex_asset_vlm_deferred",
        "vlm_review_deferred": True,
        "vlm_review_deferred_reason": "transient_backend_retry_exhausted",
        "vlm_review": {
            "attempted": True,
            "approved": False,
            "review_status": "blocked_deferred_transient_backend_failure",
            "retryable": True,
            "deferred": True,
            "deferred_reason": "transient_backend_retry_exhausted",
            "vlm_retry_attempt_count": 3,
            "vlm_retry_max_attempts": 3,
            "vlm_retry_exhausted": True,
            "problems": [
                "method_figure_vlm_review_exception:ConnectTimeout: reviewer unavailable"
            ],
            "review_basis": ["vlm_method_figure_review"],
        },
    }
    codex_result = {
        "success": True,
        "asset_generation_backend": "direct_image_generation",
    }
    candidates = [
        {
            "attempt_index": 1,
            "snapshot": {"png": {"sha256": "1" * 64}},
            "codex_result": dict(codex_result),
            "review_row": hard_review,
            "vlm_review": hard_review["vlm_review"],
            "figure_review_payload": {"figure_reviews": [hard_review]},
        },
        {
            "attempt_index": 2,
            "snapshot": {"png": {"sha256": "2" * 64}},
            "codex_result": dict(codex_result),
            "review_row": transport_review,
            "vlm_review": transport_review["vlm_review"],
            "figure_review_payload": {"figure_reviews": [transport_review]},
        },
    ]

    selected = plotting_module._select_best_managed_image_candidate(
        candidates,
        figure_id="main_method_overview",
        attempt_count=2,
        max_total_attempts=3,
    )

    assert selected["review_row"]["review_status"] == "blocked"
    assert "exhaustion_resolution" not in selected["review_row"]

    persisted_history_selected = plotting_module._select_best_managed_image_candidate(
        [candidates[1]],
        figure_id="main_method_overview",
        attempt_count=1,
        max_total_attempts=3,
        known_non_waivable_blocker_history=True,
    )

    assert persisted_history_selected["review_row"]["review_status"] == "blocked"
    assert "exhaustion_resolution" not in persisted_history_selected[
        "review_row"
    ]

    legacy_blocked_review = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "review_mode": "vlm_codex_asset",
        "problems": [
            "The directed flow contradicts the method and caption."
        ],
        "vlm_review": {
            "attempted": True,
            "approved": False,
            "review_status": "blocked",
            "decision": {
                "outcome": "legacy_blocked",
                "loop_action": "repair",
                "legacy_payload": True,
            },
        },
    }
    legacy_history_candidates = [
        {
            "attempt_index": 1,
            "snapshot": {"png": {"sha256": "3" * 64}},
            "codex_result": dict(codex_result),
            "review_row": legacy_blocked_review,
            "vlm_review": legacy_blocked_review["vlm_review"],
            "figure_review_payload": {
                "figure_reviews": [legacy_blocked_review]
            },
        },
        candidates[1],
    ]

    legacy_history_selected = plotting_module._select_best_managed_image_candidate(
        legacy_history_candidates,
        figure_id="main_method_overview",
        attempt_count=2,
        max_total_attempts=3,
    )

    assert legacy_history_selected["review_row"]["review_status"] == "blocked"
    assert "exhaustion_resolution" not in legacy_history_selected["review_row"]


def test_candidate_selection_resolves_marginal_exhaustion_before_transport_rank(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    marginal_review_row = {
        "figure_id": "prior_method_limitations",
        "review_status": "blocked",
        "review_mode": "vlm_codex_asset",
        "problems": ["Primary labels are marginal at single-column scale."],
        "quality_scores": {
            "scientific_grounding": 5,
            "visual_argument": 5,
            "information_density": 4,
            "visual_hierarchy": 4,
            "placement_readability": 2,
        },
        "overall_score": 3,
        "vlm_review": {
            "attempted": True,
            "approved": False,
            "review_status": "blocked",
            "caption_match": "aligned",
            "aaai_readability": "marginal",
            "decision": {
                "outcome": "blocked_non_waivable",
                "loop_action": "repair",
                "non_waivable_checks": {
                    "scientific_content_consistent": True,
                    "caption_claim_aligned": True,
                    "directed_flow_invariants_satisfied": True,
                    "primary_content_readable": False,
                    "main_visual_argument_complete": True,
                },
                "failed_non_waivable_checks": ["primary_content_readable"],
                "hard_blocker_families": [
                    "primary_content_readable",
                    "primary_content_unreadable",
                ],
                "repairable_issue_families": [
                    "placement_scale_readability_marginal"
                ],
                "advisory_issue_families": [],
                "unknown_issue_families": [],
                "missing_or_invalid_non_waivable_checks": [],
            },
        },
    }
    transient_review = {
        "attempted": True,
        "approved": False,
        "review_status": "blocked",
        "retryable": True,
        "vlm_retry_exhausted": True,
        "problems": [
            "method_figure_vlm_review_exception:ConnectTimeout: reviewer unavailable"
        ],
        "review_basis": ["vlm_method_figure_review"],
    }
    transient_review_row = {
        "figure_id": "prior_method_limitations",
        "review_status": "blocked",
        "review_mode": "codex_asset_vlm_deferred",
        "problems": list(transient_review["problems"]),
        "quality_scores": {
            key: 1 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
        },
        "overall_score": 1,
        "vlm_review": transient_review,
    }
    codex_result = {
        "success": True,
        "asset_generation_backend": "direct_image_generation",
    }
    candidates = [
        {
            "attempt_index": 1,
            "codex_result": dict(codex_result),
            "review_row": marginal_review_row,
            "vlm_review": marginal_review_row["vlm_review"],
            "figure_review_payload": {
                "figure_reviews": [marginal_review_row]
            },
        },
        {
            "attempt_index": 2,
            "codex_result": dict(codex_result),
            "review_row": transient_review_row,
            "vlm_review": transient_review,
            "figure_review_payload": {
                "figure_reviews": [transient_review_row]
            },
        },
    ]
    for candidate in candidates:
        candidate["quality_rank"] = plotting_module._managed_image_candidate_quality_rank(
            review_row=candidate["review_row"],
            codex_result=candidate["codex_result"],
            attempt_index=candidate["attempt_index"],
        )

    assert candidates[1]["quality_rank"] > candidates[0]["quality_rank"]

    selected = plotting_module._select_best_managed_image_candidate(
        candidates,
        figure_id="prior_method_limitations",
        attempt_count=2,
        max_total_attempts=2,
    )

    assert selected["attempt_index"] == 1
    assert selected["review_row"]["review_status"] == (
        "approved_main_vlm_after_exhaustion"
    )
    resolution = selected["review_row"]["exhaustion_resolution"]
    assert resolution["reason"] == "marginal_readability_only"
    assert resolution["waived_checks"] == ["primary_content_readable"]
    assert selected["review_row"]["vlm_review"]["decision"][
        "hard_blocker_families"
    ] == []


def test_visual_gate_retry_exhaustion_requires_complete_boolean_checks(monkeypatch):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    review_row = {
        "figure_id": "prior_method_limitations",
        "review_status": "blocked",
        "overall_score": 4,
        "vlm_review": {
            "approved": False,
            "review_status": "blocked",
            "caption_match": "aligned",
            "aaai_readability": "clear",
            "decision": {
                "outcome": "repairable",
                "loop_action": "repair",
                "failed_non_waivable_checks": [],
                "hard_blocker_families": [],
                "unknown_issue_families": [],
                "missing_or_invalid_non_waivable_checks": [],
            },
        },
    }

    resolved = plotting_module._resolve_visual_gate_retry_exhaustion(
        review_row,
        attempt_count=2,
        max_total_attempts=2,
    )

    assert resolved["review_status"] == "blocked"
    assert resolved["vlm_review"]["approved"] is False
    assert "exhaustion_resolution" not in resolved


def test_visual_gate_retry_exhaustion_never_waives_scientific_flow_failure(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "strict",
        raising=False,
    )
    review_row = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "quality_scores": {
            "scientific_grounding": 2,
            "visual_argument": 2,
            "information_density": 4,
            "visual_hierarchy": 4,
            "placement_readability": 3,
        },
        "overall_score": 2,
        "vlm_review": {
            "approved": False,
            "review_status": "blocked",
            "caption_match": "mismatch",
            "aaai_readability": "clear",
            "decision": {
                "outcome": "blocked_non_waivable",
                "loop_action": "repair",
                "non_waivable_checks": {
                    "scientific_content_consistent": False,
                    "caption_claim_aligned": False,
                    "directed_flow_invariants_satisfied": False,
                    "primary_content_readable": True,
                    "main_visual_argument_complete": False,
                },
                "failed_non_waivable_checks": [
                    "scientific_content_consistent",
                    "caption_claim_aligned",
                    "directed_flow_invariants_satisfied",
                    "main_visual_argument_complete",
                ],
                "hard_blocker_families": ["directed_flow_contradiction"],
                "repairable_issue_families": [
                    "primary_flow_connector_missing"
                ],
                "advisory_issue_families": [],
                "unknown_issue_families": [],
                "missing_or_invalid_non_waivable_checks": [],
            },
        },
    }

    resolved = plotting_module._resolve_visual_gate_retry_exhaustion(
        review_row,
        attempt_count=3,
        max_total_attempts=3,
    )

    assert resolved["review_status"] == "blocked"
    assert resolved["vlm_review"]["approved"] is False
    assert "exhaustion_resolution" not in resolved["vlm_review"]["decision"]


def test_visual_gate_loose_mode_operationally_releases_exhausted_scientific_block(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "loose",
        raising=False,
    )
    original_decision = {
        "outcome": "blocked_non_waivable",
        "loop_action": "repair",
        "non_waivable_checks": {
            "scientific_content_consistent": True,
            "caption_claim_aligned": True,
            "directed_flow_invariants_satisfied": False,
            "primary_content_readable": True,
            "main_visual_argument_complete": False,
        },
        "failed_non_waivable_checks": [
            "directed_flow_invariants_satisfied",
            "main_visual_argument_complete",
        ],
        "hard_blocker_families": [
            "directed_flow_contradiction",
            "main_visual_argument_complete",
        ],
        "repairable_issue_families": [],
        "advisory_issue_families": [],
        "unknown_issue_families": [],
        "missing_or_invalid_non_waivable_checks": [],
    }
    review_row = {
        "figure_id": "main_method_overview",
        "review_status": "blocked",
        "review_mode": "vlm_codex_asset",
        "supports_claim": False,
        "problems": ["The displayed directed flow remains scientifically wrong."],
        "revision_actions": ["Correct the directed flow before scientific use."],
        "quality_scores": {
            "scientific_grounding": 3,
            "visual_argument": 2,
            "information_density": 4,
            "visual_hierarchy": 4,
            "placement_readability": 3,
        },
        "overall_score": 2,
        "vlm_review": {
            "attempted": True,
            "approved": False,
            "review_status": "blocked",
            "caption_match": "aligned",
            "aaai_readability": "marginal",
            "decision": deepcopy(original_decision),
        },
    }

    resolved = plotting_module._resolve_visual_gate_retry_exhaustion(
        review_row,
        attempt_count=3,
        max_total_attempts=3,
        asset_generation_backend="direct_image_generation",
        asset_record={"png": {"sha256": "a" * 64}},
        known_non_waivable_blocker_history=True,
    )

    assert resolved["review_status"] == (
        "approved_main_loose_after_review_exhaustion"
    )
    assert resolved["review_mode"] == "vlm_codex_asset_loose_exhaustion"
    assert resolved["supports_claim"] is False
    assert resolved["vlm_review"]["approved"] is False
    assert resolved["vlm_review"]["review_status"] == "blocked"
    assert resolved["vlm_review"]["decision"] == original_decision
    assert resolved["exhaustion_resolution"]["policy_mode"] == "loose"
    assert resolved["exhaustion_resolution"]["reason"] == (
        "bounded_review_exhausted_with_unresolved_findings"
    )
    assert resolved["exhaustion_resolution"]["vlm_review_approved"] is False
    assert resolved["exhaustion_resolution"]["original_failed_non_waivable_checks"] == [
        "directed_flow_invariants_satisfied",
        "main_visual_argument_complete",
    ]


def test_visual_gate_loose_mode_uses_remaining_budget_for_repeated_blocker(
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "strict",
        raising=False,
    )
    assert plotting_module._visual_gate_repeated_blocker_should_stop(
        attempt_index=2,
        max_total_attempts=3,
    ) is True

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "loose",
        raising=False,
    )
    assert plotting_module._visual_gate_repeated_blocker_should_stop(
        attempt_index=2,
        max_total_attempts=3,
    ) is False
    assert plotting_module._visual_gate_repeated_blocker_should_stop(
        attempt_index=3,
        max_total_attempts=3,
    ) is True


def test_visual_gate_structured_review_rejects_unknown_issue_family_without_redraw_authority():
    normalized = plotting_module._normalize_method_figure_vlm_review_payload(
        {
            "approved": True,
            "issues": [
                {
                    "family": "invented_future_issue_family",
                    "evidence": "Unknown structured evidence.",
                    "revision_action": "Unknown action.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": True,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }
    )

    assert normalized["approved"] is False
    assert normalized["review_status"] == "blocked"
    assert normalized["retryable"] is False
    assert normalized["decision"]["outcome"] == "blocked_review_contract_invalid"
    assert normalized["decision"]["loop_action"] == "stop"
    assert normalized["decision"]["unknown_issue_families"] == [
        "invented_future_issue_family"
    ]


def test_visual_gate_unknown_family_gets_one_same_image_schema_repair(tmp_path, monkeypatch):
    png_path = tmp_path / "main_method_overview.png"
    Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(png_path)
    responses = [
        {
            "approved": True,
            "issues": [
                {
                    "family": "invented_future_issue_family",
                    "evidence": "Unknown family.",
                    "revision_action": "Unknown action.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": True,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "caption_match": "aligned",
            "aaai_readability": "clear",
        },
        {
            "approved": False,
            "issues": [
                {
                    "family": "minor_alignment_or_spacing",
                    "evidence": "A secondary label is slightly offset.",
                    "revision_action": "Optionally align it.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": True,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "caption_match": "aligned",
            "aaai_readability": "clear",
        },
    ]
    calls: list[str] = []

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-vision-test",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), "gpt-vision-test-resolved"),
    )

    def _fake_vlm(prompt, image_path, *args, **kwargs):
        calls.append(str(prompt))
        assert Path(image_path) == png_path
        return json.dumps(responses.pop(0)), []

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)

    result = plotting_module._run_method_figure_vlm_review(
        paths={"main_method_figure_png_path": png_path},
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record={"png": {"sha256": plotting_module._file_sha256(png_path)}},
        spec={
            "figure_id": "main_method_overview",
            "prompt_kind": "main_method_overview",
            "method_figure_brief": {"domain": "climate_modeling"},
        },
    )

    assert result["approved"] is True
    assert result["review_status"] == "approved_main_vlm"
    assert result["schema_repair_attempted"] is True
    assert result["vlm_request_count"] == 2
    assert len(calls) == 2
    assert "Correct the JSON contract" in calls[1]

    invalid_payload = {
        "approved": True,
        "issues": [
            {
                "family": "invented_future_issue_family",
                "evidence": "Unknown family remains after repair.",
                "revision_action": "Return an allowed issue family.",
            }
        ],
        "non_waivable_checks": {
            "scientific_content_consistent": True,
            "caption_claim_aligned": True,
            "directed_flow_invariants_satisfied": True,
            "primary_content_readable": True,
            "main_visual_argument_complete": True,
        },
        "caption_match": "aligned",
        "aaai_readability": "clear",
    }
    responses.extend([invalid_payload, invalid_payload])

    blocked = plotting_module._run_method_figure_vlm_review(
        paths={"main_method_figure_png_path": png_path},
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=2,
        asset_record={"png": {"sha256": plotting_module._file_sha256(png_path)}},
        spec={
            "figure_id": "main_method_overview",
            "prompt_kind": "main_method_overview",
            "method_figure_brief": {"domain": "climate_modeling"},
        },
    )

    assert blocked["approved"] is False
    assert blocked["cacheable"] is False
    assert blocked["contract_diagnostics"]["outcome"] == (
        "blocked_review_contract_invalid"
    )
    assert blocked["contract_diagnostics"]["unknown_issue_families"] == [
        "invented_future_issue_family"
    ]


def test_visual_gate_exact_status_cache_skips_second_vlm_request(tmp_path, monkeypatch):
    png_path = tmp_path / "main_method_overview.png"
    status_path = tmp_path / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(png_path)
    vlm_calls = 0

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-vision-cache-test",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), "gpt-vision-cache-test-resolved"),
    )

    def _fake_vlm(*args, **kwargs):
        nonlocal vlm_calls
        vlm_calls += 1
        return (
            json.dumps(
                {
                    "approved": True,
                    "issues": [],
                    "non_waivable_checks": {
                        "scientific_content_consistent": True,
                        "caption_claim_aligned": True,
                        "directed_flow_invariants_satisfied": True,
                        "primary_content_readable": True,
                        "main_visual_argument_complete": True,
                    },
                    "caption_match": "aligned",
                    "aaai_readability": "clear",
                }
            ),
            [],
        )

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "caption_intent": "Explain the complete materials discovery workflow.",
        "claim_ids": ["claim_materials_1"],
        "source_evidence_ids": ["evidence_materials_1"],
        "method_figure_brief": {
            "domain": "materials_discovery",
            "hypothesis_text": "Retrieved evidence conditions a downstream predictor.",
        },
    }
    asset_record = {
        "png": {"sha256": plotting_module._file_sha256(png_path)}
    }

    first = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )
    status_path.write_text(
        json.dumps(
            {
                "success": False,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": first,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    second = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert vlm_calls == 1
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert second["vlm_request_count"] == 0
    assert second["review_cache"]["review_cache_key"] == first["review_cache"][
        "review_cache_key"
    ]

    invalid_contract_review = dict(first)
    invalid_contract_review.update(
        {
            "approved": False,
            "review_status": "blocked",
            "problems": [
                "method_figure_vlm_review_contract_invalid_after_schema_repair"
            ],
            "decision": {"outcome": "blocked_review_contract_invalid"},
        }
    )
    status_path.write_text(
        json.dumps(
            {
                "success": False,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": invalid_contract_review,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    retried = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert vlm_calls == 2
    assert retried["cache_hit"] is False
    assert retried["approved"] is True


def test_visual_gate_exact_review_row_cache_survives_generation_status_overwrite(
    tmp_path,
    monkeypatch,
):
    png_path = tmp_path / "prior_method_limitations.png"
    status_path = tmp_path / "codex_managed_image_prior_method_limitations_status.json"
    Image.new("RGB", (1024, 1024), color=(255, 255, 255)).save(png_path)
    vlm_calls = 0

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-vision-review-row-cache-test",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS",
        1,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), "gpt-vision-review-row-cache-test-resolved"),
    )

    def _fake_vlm(*args, **kwargs):
        nonlocal vlm_calls
        vlm_calls += 1
        return (
            json.dumps(
                {
                    "approved": False,
                    "issues": [
                        {
                            "family": "primary_content_unreadable",
                            "evidence": (
                                "Primary labels become marginal at single-column scale."
                            ),
                            "revision_action": "Increase the primary typography size.",
                        },
                        {
                            "family": "placement_scale_readability_marginal",
                            "evidence": "Secondary labels are dense but still recoverable.",
                            "revision_action": "Shorten secondary labels.",
                        },
                    ],
                    "non_waivable_checks": {
                        "scientific_content_consistent": True,
                        "caption_claim_aligned": True,
                        "directed_flow_invariants_satisfied": True,
                        "primary_content_readable": False,
                        "main_visual_argument_complete": True,
                    },
                    "quality_scores": {
                        "scientific_grounding": 5,
                        "visual_argument": 5,
                        "information_density": 4,
                        "visual_hierarchy": 4,
                        "placement_readability": 2,
                    },
                    "overall_score": 3,
                    "caption_match": "aligned",
                    "aaai_readability": "marginal",
                }
            ),
            [],
        )

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    spec = {
        "figure_id": "prior_method_limitations",
        "prompt_kind": "prior_method_limitations",
        "caption_intent": "Explain limitations of prior approaches.",
        "claim_ids": ["claim_prior_1"],
        "source_evidence_ids": ["evidence_prior_1"],
        "motivation_figure_brief": {"domain": "materials_discovery"},
    }
    asset_record = {
        "png": {"sha256": plotting_module._file_sha256(png_path)}
    }

    first = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )
    status_path.write_text(
        json.dumps(
            {
                "success": True,
                "reason": "managed_image_backend_failure_preserved_existing_api_candidate",
                "asset_generation_backend": "direct_image_generation",
                "preserved_existing_candidate_on_backend_failure": True,
            }
        ),
        encoding="utf-8",
    )

    second = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={
            "review_status": "blocked",
            "vlm_review": first,
        },
        attempt_index=2,
        asset_record=asset_record,
        spec=spec,
    )

    assert vlm_calls == 1
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert second["vlm_request_count"] == 0
    assert second["review_cache"]["review_cache_key"] == first["review_cache"][
        "review_cache_key"
    ]


def test_visual_gate_transient_review_cache_is_retried_with_figure_timeout(
    tmp_path, monkeypatch
):
    png_path = tmp_path / "main_method_overview.png"
    status_path = tmp_path / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(png_path)
    vlm_calls = 0
    observed_timeouts = []

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-vision-transient-cache-test",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_CONNECT_TIMEOUT_SECONDS",
        60,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_READ_TIMEOUT_SECONDS",
        180,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS",
        1,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MODEL_VLM_FALLBACKS",
        [],
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), "gpt-vision-transient-cache-test-resolved"),
    )

    def _fake_vlm(*args, **kwargs):
        nonlocal vlm_calls
        vlm_calls += 1
        observed_timeouts.append(kwargs.get("timeout"))
        if vlm_calls == 1:
            raise ConnectionError("transient reviewer timeout")
        return (
            json.dumps(
                {
                    "approved": True,
                    "issues": [],
                    "non_waivable_checks": {
                        "scientific_content_consistent": True,
                        "caption_claim_aligned": True,
                        "directed_flow_invariants_satisfied": True,
                        "primary_content_readable": True,
                        "main_visual_argument_complete": True,
                    },
                    "caption_match": "aligned",
                    "aaai_readability": "clear",
                }
            ),
            [],
    )

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "caption_intent": "Explain the complete domain workflow.",
        "claim_ids": ["claim_1"],
        "source_evidence_ids": ["evidence_1"],
        "method_figure_brief": {"domain": "materials_discovery"},
    }
    asset_record = {
        "png": {"sha256": plotting_module._file_sha256(png_path)}
    }

    first = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )
    status_path.write_text(
        json.dumps(
            {
                "success": True,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": first,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    second = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert first["review_status"] == "blocked"
    assert first["retryable"] is True
    assert second["approved"] is True
    assert second["cache_hit"] is False
    assert second["vlm_request_count"] == 1
    assert vlm_calls == 2
    assert observed_timeouts == [(60.0, 180.0), (60.0, 180.0)]


def test_method_figure_vlm_transport_retry_uses_configured_vision_fallback(
    tmp_path,
    monkeypatch,
):
    png_path = tmp_path / "main_method_overview.png"
    status_path = tmp_path / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 1024), color=(255, 255, 255)).save(png_path)
    request_models = []
    request_shas = []
    created_models = []
    fallback_response_payload = {
        "approved": True,
        "issues": [],
        "non_waivable_checks": {
            "scientific_content_consistent": True,
            "caption_claim_aligned": True,
            "directed_flow_invariants_satisfied": True,
            "primary_content_readable": True,
            "main_visual_argument_complete": True,
        },
        "caption_match": "aligned",
        "aaai_readability": "clear",
    }

    class Http524Error(Exception):
        status_code = 524

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-5.6-terra",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MODEL_VLM_FALLBACKS",
        ["glm-4.6v"],
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS",
        3,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_RETRY_BACKOFF_SECONDS",
        0,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module,
        "model_supports_images",
        lambda model: model in {"gpt-5.6-terra", "glm-4.6v"},
    )

    def _fake_create_vlm_client(model):
        created_models.append(model)
        return object(), model

    monkeypatch.setattr(plotting_module, "create_vlm_client", _fake_create_vlm_client)

    def _fake_vlm(prompt, image_path, client, model, system_message, **kwargs):
        del prompt, client, system_message, kwargs
        request_models.append(model)
        request_shas.append(plotting_module._file_sha256(Path(image_path)))
        if model == "gpt-5.6-terra":
            raise Http524Error("524 Server Error: origin timeout")
        return json.dumps(fallback_response_payload), []

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "caption_intent": "Explain the complete scientific workflow.",
        "claim_ids": ["claim_method_1"],
        "source_evidence_ids": ["evidence_method_1"],
        "method_figure_brief": {"domain": "materials_discovery"},
    }
    asset_record = {"png": {"sha256": plotting_module._file_sha256(png_path)}}

    review = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert review["approved"] is True
    assert review["review_status"] == "approved_main_vlm"
    assert request_models == [
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "glm-4.6v",
    ]
    assert created_models == request_models
    assert len(set(request_shas)) == 1
    assert review["vlm_request_count"] == 4
    assert review["vlm_retry_attempts"][-1]["client_model"] == "glm-4.6v"
    assert review["review_cache"]["client_model"] == "glm-4.6v"

    status_path.write_text(
        json.dumps(
            {
                "success": True,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": review,
            }
        ),
        encoding="utf-8",
    )
    second = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert request_models == [
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "glm-4.6v",
    ]
    assert second["cache_hit"] is True
    assert second["vlm_request_count"] == 0
    assert second["review_cache"]["client_model"] == "glm-4.6v"

    def _failing_create_vlm_client(model):
        raise RuntimeError(f"temporary client setup failure: {model}")

    monkeypatch.setattr(plotting_module, "create_vlm_client", _failing_create_vlm_client)
    setup_unavailable = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert request_models == [
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "glm-4.6v",
    ]
    assert setup_unavailable["cache_hit"] is True
    assert setup_unavailable["vlm_request_count"] == 0
    assert setup_unavailable["review_cache"]["client_model"] == "glm-4.6v"
    monkeypatch.setattr(plotting_module, "create_vlm_client", _fake_create_vlm_client)

    fallback_response_payload.clear()
    fallback_response_payload.update(
        {
            "approved": False,
            "issues": [
                {
                    "family": "directed_flow_contradiction",
                    "evidence": "The output arrow points back into the input stage.",
                    "revision_action": "Restore the evidence-grounded forward flow.",
                }
            ],
            "non_waivable_checks": {
                "scientific_content_consistent": True,
                "caption_claim_aligned": True,
                "directed_flow_invariants_satisfied": False,
                "primary_content_readable": True,
                "main_visual_argument_complete": True,
            },
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }
    )
    spec["caption_intent"] = "Changed context invalidates the exact review cache."
    blocked = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert request_models[-4:] == [
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "glm-4.6v",
    ]
    assert blocked["approved"] is False
    assert blocked["review_status"] == "blocked"
    assert "directed_flow_contradiction" in blocked["decision"][
        "hard_blocker_families"
    ]


def test_method_figure_vlm_no_assistant_text_is_transient_and_legacy_cache_is_retried(
    tmp_path,
    monkeypatch,
):
    png_path = tmp_path / "main_method_overview.png"
    status_path = tmp_path / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 1024), color=(255, 255, 255)).save(png_path)
    request_models = []
    request_shas = []
    response_mode = {"value": "unavailable"}

    class Http524Error(Exception):
        status_code = 524

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-5.6-terra",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MODEL_VLM_FALLBACKS",
        ["glm-4.6v"],
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS",
        3,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_RETRY_BACKOFF_SECONDS",
        0,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), model),
    )

    approved_payload = {
        "approved": True,
        "issues": [],
        "non_waivable_checks": {
            "scientific_content_consistent": True,
            "caption_claim_aligned": True,
            "directed_flow_invariants_satisfied": True,
            "primary_content_readable": True,
            "main_visual_argument_complete": True,
        },
        "caption_match": "aligned",
        "aaai_readability": "clear",
    }

    def _fake_vlm(prompt, image_path, client, model, system_message, **kwargs):
        del prompt, client, system_message, kwargs
        request_models.append(model)
        request_shas.append(plotting_module._file_sha256(Path(image_path)))
        if response_mode["value"] == "unavailable":
            if model == "gpt-5.6-terra":
                raise Http524Error("524 Server Error: origin timeout")
            raise ValueError(
                "VLM response contained no assistant text after normalization."
            )
        return json.dumps(approved_payload), []

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "caption_intent": "Explain the complete scientific workflow.",
        "claim_ids": ["claim_method_1"],
        "source_evidence_ids": ["evidence_method_1"],
        "method_figure_brief": {"domain": "materials_discovery"},
    }
    asset_record = {"png": {"sha256": plotting_module._file_sha256(png_path)}}

    unavailable = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert request_models == [
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "gpt-5.6-terra",
        "glm-4.6v",
    ]
    assert len(set(request_shas)) == 1
    assert unavailable["approved"] is False
    assert unavailable["review_status"] == "blocked"
    assert unavailable["retryable"] is True
    assert unavailable["vlm_retry_exhausted"] is True
    assert unavailable["vlm_retry_attempts"][-1]["retryable"] is True
    assert plotting_module._method_figure_vlm_review_is_transient_backend_failure(
        unavailable
    ) is True

    legacy_unavailable = deepcopy(unavailable)
    legacy_unavailable["retryable"] = False
    legacy_unavailable["vlm_retry_exhausted"] = False
    legacy_unavailable["vlm_retry_attempts"][-1]["retryable"] = False
    status_path.write_text(
        json.dumps(
            {
                "success": True,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": legacy_unavailable,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    assert plotting_module._method_figure_vlm_review_is_transient_backend_failure(
        legacy_unavailable
    ) is True

    response_mode["value"] = "approved"
    request_count_before_recovery = len(request_models)
    recovered = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert len(request_models) == request_count_before_recovery + 1
    assert recovered["approved"] is True
    assert recovered["review_status"] == "approved_main_vlm"
    assert recovered["cache_hit"] is False
    assert recovered["vlm_request_count"] == 1


def test_method_figure_vlm_schema_repair_no_assistant_text_is_transient(
    tmp_path,
    monkeypatch,
):
    png_path = tmp_path / "main_method_overview.png"
    status_path = tmp_path / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 1024), color=(255, 255, 255)).save(png_path)
    request_shas: list[str] = []
    response_mode = {"value": "schema_repair_unavailable"}

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-5.6-terra",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS",
        1,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_RETRY_BACKOFF_SECONDS",
        0,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), model),
    )

    approved_payload = {
        "approved": True,
        "issues": [],
        "non_waivable_checks": {
            key: True
            for key in plotting_module.VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS
        },
        "caption_match": "aligned",
        "aaai_readability": "clear",
    }

    def _fake_vlm(prompt, image_path, client, model, system_message, **kwargs):
        del client, model, system_message, kwargs
        request_shas.append(plotting_module._file_sha256(Path(image_path)))
        if response_mode["value"] == "schema_repair_unavailable":
            if "Correct the JSON contract" not in prompt:
                return "not-json", []
            raise ValueError(
                "VLM response contained no assistant text after normalization."
            )
        return json.dumps(approved_payload), []

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "caption_intent": "Explain a generic scientific workflow.",
        "method_figure_brief": {"domain": "generic_ai4s"},
    }
    asset_record = {"png": {"sha256": plotting_module._file_sha256(png_path)}}

    unavailable = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert len(request_shas) == 4
    assert len(set(request_shas)) == 1
    assert unavailable["approved"] is False
    assert unavailable["retryable"] is True
    assert unavailable["vlm_retry_exhausted"] is True
    assert unavailable["vlm_retry_attempts"][-1]["status"] == (
        "schema_repair_exception"
    )
    assert unavailable["vlm_retry_attempts"][-1]["retryable"] is True
    assert unavailable["review_cache"]["asset_sha256"] == request_shas[0]
    assert plotting_module._method_figure_vlm_review_is_transient_backend_failure(
        unavailable
    ) is True

    status_path.write_text(
        json.dumps(
            {
                "success": True,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": unavailable,
            }
        ),
        encoding="utf-8",
    )
    response_mode["value"] = "approved"
    request_count_before_recovery = len(request_shas)
    recovered = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=spec,
    )

    assert len(request_shas) == request_count_before_recovery + 1
    assert recovered["approved"] is True
    assert recovered["review_status"] == "approved_main_vlm"
    assert recovered["cache_hit"] is False
    assert recovered["vlm_request_count"] == 1


def test_transient_vlm_failure_is_not_loaded_as_image_repair_feedback(tmp_path):
    figure_review_path = tmp_path / "figure_review.json"
    problem = (
        "method_figure_vlm_review_exception:ConnectionError: "
        "connection aborted while uploading the review image"
    )
    figure_review_path.write_text(
        json.dumps(
            {
                "figure_reviews": [
                    {
                        "figure_id": "main_method_overview",
                        "review_status": "blocked",
                        "problems": [problem],
                        "revision_actions": [
                            "Retry the required vision review after the transient failure."
                        ],
                        "vlm_review": {
                            "attempted": True,
                            "review_status": "blocked",
                            "approved": False,
                            "retryable": True,
                            "problems": [problem],
                            "review_basis": ["vlm_method_figure_review", problem],
                            "vlm_retry_exhausted": True,
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    feedback = plotting_module._load_existing_method_figure_review_feedback(
        {"figure_review_path": figure_review_path}
    )

    assert feedback == {}


def test_transient_vlm_failure_reuses_only_prompt_compatible_asset_for_review_only_retry(
    tmp_path,
):
    project_dir = tmp_path / "review_only_retry"
    render_dir = project_dir / "paper_stage_v2" / "render"
    figures_dir = project_dir / "figures"
    inputs_dir = project_dir / "paper_stage_v2" / "inputs"
    render_dir.mkdir(parents=True)
    figures_dir.mkdir(parents=True)
    inputs_dir.mkdir(parents=True)
    png_path = figures_dir / "main_method_overview.png"
    output_path = render_dir / "codex_method_figure_output.json"
    status_path = render_dir / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(png_path)
    png_sha256 = plotting_module._file_sha256(png_path)
    problem = (
        "method_figure_vlm_review_exception:ConnectionError: "
        "connection aborted while uploading the review image"
    )
    output_path.write_text(json.dumps({"figure_id": "main_method_overview"}))
    status_path.write_text(
        json.dumps(
            {
                "success": True,
                "asset_generation_backend": "direct_image_generation",
                "candidate_selection": {
                    "selected_attempt_index": 1,
                    "snapshot": {"png": {"sha256": png_sha256}},
                },
                "vlm_review": {
                    "attempted": True,
                    "review_status": "blocked",
                    "approved": False,
                    "retryable": True,
                    "problems": [problem],
                    "review_basis": ["vlm_method_figure_review", problem],
                    "vlm_retry_exhausted": True,
                },
            }
        ),
        encoding="utf-8",
    )
    paths = {
        "project_dir": project_dir,
        "inputs_dir": inputs_dir,
        "render_dir": render_dir,
        "figures_dir": figures_dir,
        "codex_method_figure_prompt_path": inputs_dir
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": output_path,
        "codex_method_figure_status_path": status_path,
        "main_method_figure_png_path": png_path,
        "main_method_figure_svg_path": figures_dir / "main_method_overview.svg",
    }
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "filename_png": "main_method_overview.png",
        "filename_svg": "main_method_overview.svg",
    }
    compatible_cache = plotting_module._method_figure_review_cache_metadata(
        paper_figure_data_payload={"codex_managed_main_figure": spec},
        spec=spec,
        asset_record={"png": {"sha256": png_sha256}},
        configured_model=plotting_module._method_figure_vlm_model(),
        client_model="",
    )
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    status_payload["vlm_review"]["review_cache"] = compatible_cache
    status_path.write_text(json.dumps(status_payload), encoding="utf-8")

    reused = plotting_module._load_reusable_managed_image_candidate(
        paths=paths,
        paper_figure_data_payload={"codex_managed_main_figure": spec},
        spec=spec,
    )

    assert reused["success"] is True
    assert reused["reason"] == "managed_image_asset_reused_before_generation"
    assert reused["reused_asset_candidate"] is True
    assert reused["image_post_count"] == 0

    status_path.write_text(
        json.dumps(
            {
                "success": False,
                "asset_generation_backend": "direct_image_generation",
                "vlm_review": {
                    "attempted": True,
                    "review_status": "blocked",
                    "approved": False,
                    "retryable": True,
                    "problems": [problem],
                    "review_basis": ["vlm_method_figure_review", problem],
                    "vlm_retry_exhausted": True,
                    "review_cache": {"asset_sha256": png_sha256},
                },
            }
        ),
        encoding="utf-8",
    )

    legacy_reused = plotting_module._load_reusable_managed_image_candidate(
        paths=paths,
        paper_figure_data_payload={"codex_managed_main_figure": spec},
        spec=spec,
    )

    assert legacy_reused == {}


def test_image_edit_transport_failure_stops_field_candidate_amplification():
    assert plotting_module._method_figure_image_failure_should_stop_size_retry(
        {
            "execution_status": "failed",
            "validation_error": (
                "method_figure_image_edit_exception: "
                "Remote end closed connection without response"
            ),
        }
    ) is True
    assert plotting_module._method_figure_image_failure_should_stop_size_retry(
        {
            "execution_status": "http_error",
            "validation_error": "method_figure_image_edit_http_error:403",
        }
    ) is False


def test_image_backend_failure_classifies_read_operation_timed_out_as_transient():
    assert plotting_module._image_backend_failure_is_transient(
        {
            "execution_status": "failed",
            "validation_error": (
                "method_figure_image_edit_exception: "
                "The read operation timed out"
            ),
            "vip_failover_attempted": False,
        }
    ) is True


def test_method_figure_review_loop_retries_transient_image_edit_failure_within_budget(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS",
        2,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    project_dir = tmp_path / "method_figure_transient_edit_retry"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir / "inputs" / "method_prompt.txt",
        "codex_method_figure_output_path": stage_dir / "render" / "method_output.json",
        "codex_method_figure_status_path": stage_dir / "render" / "method_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "figure_manifest_path": project_dir / "figure_manifest.json",
        "figure_review_path": project_dir / "figure_review.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    paper_payload = {
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "filename_png": "main_method_overview.png",
            "filename_svg": "main_method_overview.svg",
            "asset_generation_backend": "direct_image_generation",
        }
    }
    paths["paper_figure_data_path"].write_text(
        json.dumps(paper_payload),
        encoding="utf-8",
    )
    paths["figure_manifest_path"].write_text(
        json.dumps({"render_log": [], "blocked_figures": []}),
        encoding="utf-8",
    )
    paths["figure_review_path"].write_text(
        json.dumps(
            {
                "figure_reviews": [
                    {
                        "figure_id": "main_method_overview",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "review_basis": ["asset_presence"],
                        "problems": [],
                        "revision_actions": [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    def _successful_candidate(*, backend, color):
        paths["codex_method_figure_prompt_path"].write_text(
            f"candidate {backend}",
            encoding="utf-8",
        )
        Image.new("RGB", (1200, 700), color=color).save(
            paths["main_method_figure_png_path"],
            format="PNG",
        )
        return {
            "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
            "figure_id": "main_method_overview",
            "success": True,
            "reason": (
                "method_figure_image_edit_generated"
                if backend == "direct_image_edit_retry"
                else "method_figure_image_generated"
            ),
            "asset_generation_backend": backend,
            "svg_path": "",
            "png_path": "figures/main_method_overview.png",
            "output_payload": {
                "figure_id": "main_method_overview",
                "title": "Method Overview",
                "alt_text": "Readable repaired method overview.",
                "visual_summary": "A repaired main method overview.",
            },
        }

    def _initial_generation(**kwargs):
        del kwargs
        return _successful_candidate(
            backend="direct_image_generation",
            color=(235, 240, 250),
        )

    edit_calls = {"count": 0}

    def _edit_retry(**kwargs):
        del kwargs
        edit_calls["count"] += 1
        paths["codex_method_figure_prompt_path"].write_text(
            f"edit {edit_calls['count']}",
            encoding="utf-8",
        )
        if edit_calls["count"] == 1:
            return {
                "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
                "figure_id": "main_method_overview",
                "success": False,
                "reason": (
                    "method_figure_image_edit_exception: "
                    "The read operation timed out"
                ),
                "asset_generation_backend": "direct_image_edit_retry",
                "svg_path": "",
                "png_path": "",
                "preserved_source_candidate_on_edit_failure": True,
                "runner_result": {
                    "schema_valid": False,
                    "execution_status": "failed",
                    "validation_error": (
                        "method_figure_image_edit_exception: "
                        "The read operation timed out"
                    ),
                    "vip_failover_attempted": False,
                },
            }
        return _successful_candidate(
            backend="direct_image_edit_retry",
            color=(220, 245, 235),
        )

    review_calls = {"count": 0}

    def _vlm_review(**kwargs):
        del kwargs
        review_calls["count"] += 1
        if review_calls["count"] == 1:
            return {
                "attempted": True,
                "figure_id": "main_method_overview",
                "review_status": "blocked",
                "approved": False,
                "retryable": True,
                "review_basis": ["vlm_method_figure_review"],
                "problems": ["Primary Stage 2 labels are unreadable."],
                "revision_actions": ["Enlarge and simplify the Stage 2 labels."],
                "quality_scores": {
                    key: 3 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
                },
                "overall_score": 3,
                "caption_match": "aligned",
                "aaai_readability": "marginal",
                "decision": {
                    "hard_blocker_families": ["primary_content_unreadable"],
                    "repairable_issue_families": [
                        "placement_scale_readability_marginal"
                    ],
                    "failed_non_waivable_checks": ["primary_content_readable"],
                    "issues": [
                        {
                            "family": "primary_content_unreadable",
                            "severity": "hard_block",
                            "evidence": "Primary Stage 2 labels are unreadable.",
                            "affected_region": "Stage 2",
                            "revision_action": "Enlarge and simplify the Stage 2 labels.",
                        }
                    ],
                },
            }
        return {
            "attempted": True,
            "figure_id": "main_method_overview",
            "review_status": "approved_main_vlm",
            "approved": True,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": [],
            "revision_actions": [],
            "quality_scores": {
                key: 5 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
            },
            "overall_score": 5,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }

    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_method_figure",
        _initial_generation,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_method_figure_image_edit_retry",
        _edit_retry,
    )
    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        _vlm_review,
    )
    monkeypatch.setattr(
        plotting_module,
        "render_default_package_figures",
        lambda project_dir: None,
    )

    _, codex_result, _, review_payload, attempts = (
        plotting_module._run_codex_method_figure_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
        )
    )

    assert edit_calls["count"] == 2
    assert review_calls["count"] == 2
    assert len(attempts) == 3
    assert attempts[1]["retry_reason"] == (
        "transient_image_edit_backend_failure_preserve_best_api_candidate"
    )
    assert attempts[2]["review_status"] == "approved_main_vlm"
    assert codex_result["selected_attempt_index"] == 3
    assert review_payload["figure_reviews"][0]["review_status"] == "approved_main_vlm"


def test_method_figure_review_loop_reuses_failed_status_api_raster_without_generation(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "method_review_failed_status_reuse"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir / "inputs" / "method_prompt.txt",
        "codex_method_figure_output_path": stage_dir / "render" / "method_output.json",
        "codex_method_figure_status_path": stage_dir / "render" / "method_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "figure_manifest_path": project_dir / "figure_manifest.json",
        "figure_review_path": project_dir / "figure_review.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    png_path = Path(paths["main_method_figure_png_path"])
    Image.new("RGB", (1536, 768), color=(250, 250, 250)).save(png_path, format="PNG")
    png_sha256 = plotting_module._file_sha256(png_path)
    Path(paths["codex_method_figure_prompt_path"]).write_text(
        "Generate the main method overview.", encoding="utf-8"
    )
    Path(paths["codex_method_figure_output_path"]).write_text(
        json.dumps({"figure_id": "main_method_overview"}), encoding="utf-8"
    )
    transient_problem = (
        "method_figure_vlm_review_exception:ConnectTimeout: review transport unavailable"
    )
    paper_payload = {
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "filename_png": "main_method_overview.png",
            "filename_svg": "main_method_overview.svg",
            "asset_generation_backend": "direct_image_generation",
        }
    }
    compatible_cache = plotting_module._method_figure_review_cache_metadata(
        paper_figure_data_payload=paper_payload,
        spec=paper_payload["codex_managed_main_figure"],
        asset_record={"png": {"sha256": png_sha256}},
        configured_model=plotting_module._method_figure_vlm_model(),
        client_model="",
    )
    Path(paths["codex_method_figure_status_path"]).write_text(
        json.dumps(
            {
                "success": False,
                "asset_generation_backend": "direct_image_generation",
                "png_path": "figures/main_method_overview.png",
                "vlm_review": {
                    "attempted": True,
                    "review_status": "blocked",
                    "approved": False,
                    "retryable": True,
                    "problems": [transient_problem],
                    "review_basis": ["vlm_method_figure_review", transient_problem],
                    "review_cache": compatible_cache,
                },
            }
        ),
        encoding="utf-8",
    )
    Path(paths["figure_manifest_path"]).write_text(
        json.dumps({"render_log": [], "blocked_figures": []}), encoding="utf-8"
    )
    Path(paths["figure_review_path"]).write_text(
        json.dumps(
            {
                "figure_reviews": [
                    {
                        "figure_id": "main_method_overview",
                        "review_status": "blocked",
                        "review_mode": "vlm_codex_asset",
                        "review_basis": ["vlm_method_figure_review", transient_problem],
                        "problems": [transient_problem],
                        "revision_actions": [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    generation_calls = {"count": 0}
    review_calls = {"count": 0}

    def _unexpected_generation(**kwargs):
        del kwargs
        generation_calls["count"] += 1
        raise AssertionError("failed-status API raster must be reused before generation")

    def _approved_review(**kwargs):
        del kwargs
        review_calls["count"] += 1
        return {
            "attempted": True,
            "figure_id": "main_method_overview",
            "review_status": "approved_main_vlm",
            "approved": True,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": [],
            "revision_actions": [],
            "quality_scores": {
                key: 5 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
            },
            "overall_score": 5,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        }

    monkeypatch.setattr(
        plotting_module, "_invoke_codex_method_figure", _unexpected_generation
    )
    monkeypatch.setattr(
        plotting_module, "_run_method_figure_vlm_review", _approved_review
    )
    monkeypatch.setattr(
        plotting_module, "render_default_package_figures", lambda project_dir: None
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        False,
        raising=False,
    )

    _, codex_result, _, _, attempts = (
        plotting_module._run_codex_method_figure_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
        )
    )

    assert generation_calls["count"] == 0
    assert review_calls["count"] == 1
    assert len(attempts) == 1
    assert attempts[0]["asset_reuse_count"] == 1
    assert attempts[0]["image_post_count"] == 0
    assert codex_result["reason"] == "managed_image_asset_reused_before_generation"
    assert plotting_module._file_sha256(png_path) == png_sha256


def test_method_figure_high_quality_topology_feedback_prefers_surgical_api_edit():
    feedback = {
        "hard_blocker_families": [
            "scientific_content_consistent",
            "caption_claim_aligned",
            "directed_flow_invariants_satisfied",
            "main_visual_argument_complete",
            "directed_flow_contradiction",
            "caption_or_claim_mismatch",
        ],
        "repairable_issue_families": [
            "primary_flow_connector_missing",
            "main_visual_argument_incomplete",
        ],
        "failed_non_waivable_checks": [
            "scientific_content_consistent",
            "caption_claim_aligned",
            "directed_flow_invariants_satisfied",
            "main_visual_argument_complete",
        ],
        "quality_scores": {
            "information_density": 4,
            "visual_hierarchy": 4,
            "placement_readability": 4,
        },
    }

    assert plotting_module._method_figure_feedback_prefers_surgical_image_edit(
        feedback
    ) is True
    assert plotting_module._method_figure_feedback_requires_fresh_api_generation(
        feedback
    ) is False
    assert plotting_module._method_figure_feedback_prefers_surgical_image_edit(
        {
            **feedback,
            "hard_blocker_families": ["scientific_content_conflict"],
        }
    ) is False
    assert plotting_module._method_figure_feedback_requires_fresh_api_generation(
        {
            "repairable_issue_families": ["placement_scale_readability_marginal"],
        }
    ) is False


def test_method_figure_structured_issue_scope_routes_distributed_to_fresh_and_localized_to_surgical():
    def _feedback_for(issues):
        problems = [item["evidence"] for item in issues]
        revision_actions = [item["revision_action"] for item in issues]
        return plotting_module._method_figure_review_feedback(
            {
                "review_status": "blocked",
                "problems": problems,
                "revision_actions": revision_actions,
                "quality_scores": {
                    "scientific_grounding": 3,
                    "visual_argument": 3,
                    "information_density": 4,
                    "visual_hierarchy": 4,
                    "placement_readability": 3,
                },
                "overall_score": 3,
                "vlm_review": {
                    "decision": {
                        "hard_blocker_families": [
                            "directed_flow_contradiction",
                            "caption_or_claim_mismatch",
                        ],
                        "repairable_issue_families": [
                            "primary_flow_connector_missing",
                            "main_visual_argument_incomplete",
                        ],
                        "failed_non_waivable_checks": [
                            "scientific_content_consistent",
                            "caption_claim_aligned",
                            "directed_flow_invariants_satisfied",
                            "main_visual_argument_complete",
                        ],
                        "issues": issues,
                    }
                },
            },
            attempt_index=1,
        )

    distributed_feedback = _feedback_for(
        [
            {
                "family": "primary_flow_connector_missing",
                "severity": "repairable",
                "evidence": "The online and offline inputs stop before the retrieval operation.",
                "affected_region": "input-to-retrieval route",
                "revision_action": "Terminate both inputs at the shared retrieval operation.",
            },
            {
                "family": "directed_flow_contradiction",
                "severity": "hard_block",
                "evidence": "The retrieved result bypasses the integration adapter.",
                "affected_region": "retrieval-result-to-adapter route",
                "revision_action": "Route the retrieved result through the integration adapter.",
            },
            {
                "family": "directed_flow_contradiction",
                "severity": "hard_block",
                "evidence": "The adapter output stops before the model input representation.",
                "affected_region": "adapter-to-model-input route",
                "revision_action": "Connect the adapter output to the model input representation.",
            },
            {
                "family": "directed_flow_contradiction",
                "severity": "hard_block",
                "evidence": "The downstream model does not terminate at the predicted output.",
                "affected_region": "model-to-predicted-output route",
                "revision_action": "Connect the downstream model to the predicted output.",
            },
            {
                "family": "main_visual_argument_incomplete",
                "severity": "repairable",
                "evidence": "The predicted output is disconnected from evaluation.",
                "affected_region": "predicted-output-to-evaluation route",
                "revision_action": "Connect the predicted output to evaluation.",
            },
            {
                "family": "caption_or_claim_mismatch",
                "severity": "hard_block",
                "evidence": "The distributed route defects contradict the captioned method chain.",
                "affected_region": "full primary method route",
                "revision_action": "Regenerate the composition with one continuous grounded route.",
            },
        ]
    )
    localized_feedback = _feedback_for(
        [
            {
                "family": "directed_flow_contradiction",
                "severity": "hard_block",
                "evidence": "One terminal arrow bypasses the predicted output.",
                "affected_region": "terminal model-to-output connector",
                "revision_action": "Reconnect only the terminal arrow through the predicted output.",
            }
        ]
    )

    assert plotting_module._method_figure_feedback_prefers_surgical_image_edit(
        distributed_feedback
    ) is False
    assert plotting_module._method_figure_feedback_requires_fresh_api_generation(
        distributed_feedback
    ) is True
    assert plotting_module._method_figure_feedback_prefers_surgical_image_edit(
        localized_feedback
    ) is True
    assert plotting_module._method_figure_feedback_requires_fresh_api_generation(
        localized_feedback
    ) is False


def test_image_edit_failure_preserves_source_api_raster_without_local_redraw_when_api_first(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "image_edit_failure_preserves_api_raster"
    render_dir = project_dir / "paper_stage_v2" / "render"
    inputs_dir = project_dir / "paper_stage_v2" / "inputs"
    figures_dir = project_dir / "figures"
    for directory in (render_dir, inputs_dir, figures_dir):
        directory.mkdir(parents=True)
    source_path = figures_dir / "source.png"
    Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(source_path)
    paths = {
        "project_dir": project_dir,
        "render_dir": render_dir,
        "figures_dir": figures_dir,
        "codex_method_figure_prompt_path": inputs_dir / "method_prompt.txt",
        "codex_method_figure_output_path": render_dir / "method_output.json",
        "codex_method_figure_status_path": render_dir / "method_status.json",
        "main_method_figure_png_path": figures_dir / "main_method_overview.png",
        "main_method_figure_svg_path": figures_dir / "main_method_overview.svg",
    }
    payload = {
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "prompt_kind": "main_method_overview",
            "review_feedback": {
                "problems": ["The primary query route is disconnected."],
                "revision_actions": ["Connect the query route to retrieval."],
            },
            "method_figure_brief": {"domain": "materials_discovery"},
        }
    }
    edit_failure = {
        "schema_version": "paper_stage_v2_method_figure_image_result_v1",
        "execution_backend": "direct_image_edit_retry",
        "schema_valid": False,
        "execution_status": "http_error",
        "validation_error": "method_figure_image_edit_http_error:403",
        "final_output_present": False,
        "attempts": [
            {
                "attempt_index": 1,
                "execution_status": "http_error",
                "validation_error": "method_figure_image_edit_http_error:403",
            }
        ],
    }
    local_calls = 0
    source_bytes = source_path.read_bytes()
    source_sha256 = plotting_module._file_sha256(source_path)

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        False,
        raising=False,
    )

    monkeypatch.setattr(
        plotting_module,
        "_invoke_method_figure_image_edit_with_field_candidates",
        lambda **_kwargs: edit_failure,
    )

    def _fake_local_redraw(**kwargs):
        nonlocal local_calls
        local_calls += 1
        assert kwargs["reason"] == "method_figure_image_edit_failure_fallback"
        return {
            "success": True,
            "reason": "local_method_figure_svg_generated",
            "asset_generation_backend": "local_structured_svg_fallback",
            "png_path": "figures/main_method_overview.png",
        }

    monkeypatch.setattr(
        plotting_module,
        "_invoke_local_method_figure_redraw",
        _fake_local_redraw,
    )

    result = plotting_module._invoke_method_figure_image_edit_retry(
        paths=paths,
        paper_figure_data_payload=payload,
        source_image_path=source_path,
        source_asset_record={"png": {"sha256": source_sha256}},
        reason="method_figure_vlm_review_blocked_image_edit_retry",
    )

    assert result["success"] is False
    assert result["asset_generation_backend"] == "direct_image_edit_retry"
    assert result["runner_result"] == edit_failure
    assert result["image_edit_source_asset_record"]["png"]["sha256"] == source_sha256
    assert result.get("image_edit_fallback_used", False) is False
    assert source_path.read_bytes() == source_bytes
    assert plotting_module._file_sha256(source_path) == source_sha256
    assert local_calls == 0


def test_visual_gate_changed_caption_reuses_asset_but_invalidates_review_cache(
    tmp_path,
    monkeypatch,
):
    png_path = tmp_path / "main_method_overview.png"
    status_path = tmp_path / "codex_method_figure_status.json"
    Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(png_path)
    vlm_calls = 0

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-vision-cache-test",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), "gpt-vision-cache-test-resolved"),
    )

    def _fake_vlm(*args, **kwargs):
        nonlocal vlm_calls
        vlm_calls += 1
        return (
            json.dumps(
                {
                    "approved": True,
                    "issues": [],
                    "non_waivable_checks": {
                        key: True
                        for key in plotting_module.VISUAL_GATE_NON_WAIVABLE_CHECK_KEYS
                    },
                    "caption_match": "aligned",
                    "aaai_readability": "clear",
                }
            ),
            [],
        )

    monkeypatch.setattr(plotting_module, "get_response_from_vlm_once", _fake_vlm)
    paths = {
        "main_method_figure_png_path": png_path,
        "codex_method_figure_status_path": status_path,
    }
    base_spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "caption_intent": "Original caption intent.",
        "method_figure_brief": {"domain": "climate_modeling"},
    }
    asset_record = {"png": {"sha256": plotting_module._file_sha256(png_path)}}
    first = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec=base_spec,
    )
    status_path.write_text(
        json.dumps({"success": True, "vlm_review": first}, indent=2),
        encoding="utf-8",
    )

    changed = plotting_module._run_method_figure_vlm_review(
        paths=paths,
        paper_figure_data_payload={},
        review_row={"review_status": "approved_main_deterministic"},
        attempt_index=1,
        asset_record=asset_record,
        spec={**base_spec, "caption_intent": "Changed caption intent."},
    )

    assert vlm_calls == 2
    assert changed["cache_hit"] is False
    assert changed["review_cache"]["asset_compatibility_sha256"] == first[
        "review_cache"
    ]["asset_compatibility_sha256"]
    assert changed["review_cache"]["review_cache_key"] != first["review_cache"][
        "review_cache_key"
    ]


def test_visual_gate_loads_existing_asset_before_generation_status_overwrite(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "paper_project"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": project_dir / "paper_stage_v2" / "inputs",
        "render_dir": project_dir / "paper_stage_v2" / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": project_dir / "paper_stage_v2" / "inputs" / "method_prompt.txt",
        "codex_method_figure_output_path": project_dir / "paper_stage_v2" / "render" / "method_output.json",
        "codex_method_figure_status_path": project_dir / "paper_stage_v2" / "render" / "method_status.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-cache-test",
        raising=False,
    )
    spec = {
        "figure_id": "prior_method_limitations",
        "prompt_kind": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "caption_intent": "Original caption.",
        "motivation_figure_brief": {"domain": "materials_discovery"},
    }
    spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
    png_path = Path(spec_paths["main_method_figure_png_path"])
    Image.new("RGB", (1024, 1024), color=(255, 255, 255)).save(png_path)
    asset_record = plotting_module._method_figure_asset_record(spec_paths)
    cache_metadata = plotting_module._method_figure_review_cache_metadata(
        paper_figure_data_payload={"codex_managed_image_figures": [spec]},
        spec=spec,
        asset_record=asset_record,
        configured_model="gpt-vision-cache-test",
        client_model="gpt-vision-cache-test-resolved",
    )
    Path(spec_paths["codex_method_figure_output_path"]).write_text(
        json.dumps({"title": "Prior limitations"}),
        encoding="utf-8",
    )
    Path(spec_paths["codex_method_figure_status_path"]).write_text(
        json.dumps(
            {
                "success": True,
                "reason": "codex_managed_image_figure_generated",
                "asset_generation_backend": "direct_image_generation",
                "png_path": "figures/prior_method_limitations.png",
                "vlm_review": {
                    "attempted": True,
                    "approved": True,
                    "review_status": "approved_main_vlm",
                    "review_cache": cache_metadata,
                },
            }
        ),
        encoding="utf-8",
    )

    reused = plotting_module._load_reusable_managed_image_candidate(
        paths=paths,
        paper_figure_data_payload={"codex_managed_image_figures": [spec]},
        spec={**spec, "caption_intent": "Changed caption is review-only."},
    )

    assert reused["success"] is True
    assert reused["reused_asset_candidate"] is True
    assert reused["image_post_count"] == 0
    assert reused["reason"] == "managed_image_asset_reused_before_generation"
    assert reused["png_path"] == "figures/prior_method_limitations.png"


def test_visual_gate_does_not_reuse_local_fallback_when_api_first_policy_enabled(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "paper_project"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": project_dir / "paper_stage_v2" / "inputs",
        "render_dir": project_dir / "paper_stage_v2" / "render",
        "figures_dir": project_dir / "figures",
    }
    for key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    spec = {
        "figure_id": "prior_method_limitations",
        "prompt_kind": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "caption_intent": "Prior-method limitations.",
    }
    spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
    png_path = Path(spec_paths["main_method_figure_png_path"])
    Image.new("RGB", (1024, 1024), color="white").save(png_path)
    asset_record = plotting_module._method_figure_asset_record(spec_paths)
    cache_metadata = plotting_module._method_figure_review_cache_metadata(
        paper_figure_data_payload={"codex_managed_image_figures": [spec]},
        spec=spec,
        asset_record=asset_record,
        configured_model="gpt-vision-cache-test",
        client_model="gpt-vision-cache-test-resolved",
    )
    plotting_module.atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        {
            "success": True,
            "asset_generation_backend": "local_prior_limitations_png_fallback",
            "png_path": "figures/prior_method_limitations.png",
            "vlm_review": {
                "attempted": True,
                "approved": False,
                "review_status": "blocked",
                "review_cache": cache_metadata,
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        False,
        raising=False,
    )

    reused = plotting_module._load_reusable_managed_image_candidate(
        paths=paths,
        paper_figure_data_payload={"codex_managed_image_figures": [spec]},
        spec=spec,
    )

    assert reused == {}


def test_visual_gate_does_not_reuse_method_local_svg_when_api_first_policy_enabled(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "main_method_local_reuse_rejected"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": project_dir / "paper_stage_v2" / "inputs",
        "render_dir": project_dir / "paper_stage_v2" / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": project_dir
        / "paper_stage_v2"
        / "inputs"
        / "method_prompt.txt",
        "codex_method_figure_output_path": project_dir
        / "paper_stage_v2"
        / "render"
        / "method_output.json",
        "codex_method_figure_status_path": project_dir
        / "paper_stage_v2"
        / "render"
        / "method_status.json",
        "main_method_figure_png_path": project_dir
        / "figures"
        / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir
        / "figures"
        / "main_method_overview.svg",
    }
    for key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    spec = {
        "figure_id": "main_method_overview",
        "prompt_kind": "main_method_overview",
        "filename_png": "main_method_overview.png",
        "filename_svg": "main_method_overview.svg",
        "caption_intent": "Show the complete AI4S method flow.",
    }
    png_path = Path(paths["main_method_figure_png_path"])
    svg_path = Path(paths["main_method_figure_svg_path"])
    Image.new("RGB", (1536, 768), color="white").save(png_path)
    svg_path.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    png_sha256 = plotting_module._file_sha256(png_path)
    plotting_module.atomic_write_json(
        paths["codex_method_figure_status_path"],
        {
            "success": True,
            "asset_generation_backend": "local_structured_svg_fallback",
            "png_path": "figures/main_method_overview.png",
            "svg_path": "figures/main_method_overview.svg",
            "candidate_selection": {
                "selected_attempt_index": 1,
                "snapshot": {"png": {"sha256": png_sha256}},
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        False,
        raising=False,
    )

    reused = plotting_module._load_reusable_managed_image_candidate(
        paths=paths,
        paper_figure_data_payload={"codex_managed_main_figure": spec},
        spec=spec,
    )

    assert reused == {}


def test_visual_gate_candidate_rank_prefers_no_hard_blocker_over_higher_score():
    hard_review = {
        "review_status": "blocked",
        "overall_score": 5,
        "quality_scores": {
            key: 5 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
        },
        "vlm_review": {
            "decision": {
                "outcome": "blocked_non_waivable",
                "hard_blocker_families": ["scientific_content_consistent"],
            }
        },
    }
    repairable_review = {
        "review_status": "blocked",
        "overall_score": 3,
        "quality_scores": {
            key: 3 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
        },
        "vlm_review": {
            "decision": {
                "outcome": "repairable",
                "hard_blocker_families": [],
            }
        },
    }

    hard_rank = plotting_module._managed_image_candidate_quality_rank(
        review_row=hard_review,
        codex_result={"asset_generation_backend": "direct_image_generation"},
        attempt_index=1,
    )
    repairable_rank = plotting_module._managed_image_candidate_quality_rank(
        review_row=repairable_review,
        codex_result={"asset_generation_backend": "direct_image_generation"},
        attempt_index=2,
    )

    assert repairable_rank > hard_rank


def test_visual_gate_candidate_rank_prefers_api_raster_over_local_fallback_when_quality_equal():
    review_row = {
        "review_status": "blocked",
        "overall_score": 4,
        "quality_scores": {
            key: 4 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
        },
        "caption_match": "aligned",
        "problems": ["One repairable spacing issue remains."],
        "vlm_review": {
            "aaai_readability": "clear",
            "decision": {
                "outcome": "repairable",
                "hard_blocker_families": [],
            },
        },
    }

    api_rank = plotting_module._managed_image_candidate_quality_rank(
        review_row=review_row,
        codex_result={"asset_generation_backend": "direct_image_generation"},
        attempt_index=1,
    )
    later_local_rank = plotting_module._managed_image_candidate_quality_rank(
        review_row=review_row,
        codex_result={"asset_generation_backend": "local_structured_svg_fallback"},
        attempt_index=2,
    )

    assert api_rank > later_local_rank


def test_visual_gate_production_repair_budgets_are_bounded():
    assert plotting_module.METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS_DEFAULT == 2
    assert plotting_module.MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS_DEFAULT == 1
    assert (
        plotting_module.PaperConfig.MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS
        == 2
    )
    assert (
        plotting_module.METHOD_FIGURE_IMAGE_ASYNC_POLL_REQUEST_ERROR_RETRY_ATTEMPTS
        == 6
    )
    assert (
        plotting_module.PaperConfig.MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK
        is False
    )


def test_visual_gate_telemetry_counts_real_relay_posts_not_logical_attempts():
    generation = plotting_module._managed_image_call_telemetry(
        codex_result={
            "asset_generation_backend": "direct_image_generation",
            "runner_result": {
                "attempts": [
                    {"elapsed_ms": 120.25, "service_task_id": "task-generation-1"},
                    {"elapsed_ms": 30.25, "service_task_id": "task-generation-1"},
                    {"elapsed_ms": 9.5},
                ]
            },
        },
        vlm_review={
            "approved": True,
            "vlm_retry_attempts": [
                {"elapsed_ms": 80.0},
                {"elapsed_ms": 20.0},
            ],
        },
        attempt_index=1,
    )
    edit = plotting_module._managed_image_call_telemetry(
        codex_result={
            "asset_generation_backend": "direct_image_edit_retry",
            "runner_result": {
                "attempts": [
                    {"elapsed_ms": 40.0, "service_task_id": "task-edit-1"},
                    {"elapsed_ms": 30.0, "service_task_id": "task-edit-2"},
                    {"elapsed_ms": 20.0},
                    {"elapsed_ms": 10.0},
                ]
            },
        },
        vlm_review={
            "approved": True,
            "vlm_request_count": 1,
            "vlm_retry_attempts": [{"elapsed_ms": 25.0}],
        },
        attempt_index=2,
    )
    reused = plotting_module._managed_image_call_telemetry(
        codex_result={
            "asset_generation_backend": "direct_image_generation",
            "reused_asset_candidate": True,
            "runner_result": {"attempts": []},
        },
        vlm_review={
            "cache_hit": True,
            "vlm_request_count": 0,
            "vlm_retry_attempts": [{"elapsed_ms": 39_501.049}],
        },
        attempt_index=1,
    )
    local_fallback = plotting_module._managed_image_call_telemetry(
        codex_result={
            "asset_generation_backend": "local_structured_svg_fallback",
            "runner_result": {"execution_backend": "local_structured_svg_fallback"},
            "image_runner_result": {
                "execution_backend": "direct_image_generation",
                "attempts": [
                    {
                        "elapsed_ms": 54_557.155,
                        "service_task_id": "task-local-origin-1",
                    }
                ],
            },
        },
        vlm_review={
            "approved": False,
            "vlm_request_count": 1,
            "vlm_retry_attempts": [{"elapsed_ms": 22_264.886}],
        },
        attempt_index=1,
    )

    assert generation == {
        "logical_candidate_count": 1,
        "image_post_count": 3,
        "edit_post_count": 0,
        "accepted_provider_task_count": 1,
        "accepted_provider_task_ids": ["task-generation-1"],
        "vlm_request_count": 2,
        "asset_reuse_count": 0,
        "review_cache_hit_count": 0,
        "local_fallback_count": 0,
        "first_pass_candidate_count": 1,
        "first_pass_approved_count": 1,
        "image_elapsed_ms": 160.0,
        "vlm_elapsed_ms": 100.0,
        "external_elapsed_ms": 260.0,
    }
    assert edit["logical_candidate_count"] == 1
    assert edit["image_post_count"] == 4
    assert edit["edit_post_count"] == 4
    assert edit["accepted_provider_task_count"] == 2
    assert edit["accepted_provider_task_ids"] == ["task-edit-1", "task-edit-2"]
    assert edit["vlm_request_count"] == 1
    assert edit["asset_reuse_count"] == 0
    assert edit["review_cache_hit_count"] == 0
    assert edit["first_pass_candidate_count"] == 0
    assert edit["first_pass_approved_count"] == 0
    assert edit["image_elapsed_ms"] == 100.0
    assert edit["vlm_elapsed_ms"] == 25.0
    assert edit["external_elapsed_ms"] == 125.0
    assert reused["logical_candidate_count"] == 0
    assert reused["image_post_count"] == 0
    assert reused["vlm_request_count"] == 0
    assert reused["accepted_provider_task_count"] == 0
    assert reused["accepted_provider_task_ids"] == []
    assert reused["asset_reuse_count"] == 1
    assert reused["review_cache_hit_count"] == 1
    assert reused["first_pass_candidate_count"] == 0
    assert reused["external_elapsed_ms"] == 0.0
    assert local_fallback["logical_candidate_count"] == 1
    assert local_fallback["image_post_count"] == 1
    assert local_fallback["accepted_provider_task_count"] == 1
    assert local_fallback["accepted_provider_task_ids"] == ["task-local-origin-1"]
    assert local_fallback["asset_reuse_count"] == 0
    assert local_fallback["review_cache_hit_count"] == 0
    assert local_fallback["local_fallback_count"] == 1
    assert local_fallback["image_elapsed_ms"] == 54_557.155
    assert local_fallback["vlm_elapsed_ms"] == 22_264.886
    assert local_fallback["external_elapsed_ms"] == 76_822.041
    assert (
        plotting_module.PaperConfig.MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS
        == 2
    )


def test_visual_gate_telemetry_aggregates_first_pass_rate_and_latency_by_figure():
    telemetry = plotting_module._aggregate_visual_gate_call_telemetry(
        [
            {
                "figure_id": "prior_method_limitations",
                "logical_candidate_count": 1,
                "image_post_count": 1,
                "edit_post_count": 0,
                "accepted_provider_task_count": 1,
                "vlm_request_count": 1,
                "asset_reuse_count": 0,
                "review_cache_hit_count": 0,
                "local_fallback_count": 0,
                "first_pass_candidate_count": 1,
                "first_pass_approved_count": 1,
                "image_elapsed_ms": 400.0,
                "vlm_elapsed_ms": 100.0,
                "external_elapsed_ms": 500.0,
            },
            {
                "figure_id": "main_method_overview",
                "logical_candidate_count": 1,
                "image_post_count": 1,
                "edit_post_count": 0,
                "accepted_provider_task_count": 1,
                "vlm_request_count": 1,
                "asset_reuse_count": 0,
                "review_cache_hit_count": 0,
                "local_fallback_count": 0,
                "first_pass_candidate_count": 1,
                "first_pass_approved_count": 0,
                "image_elapsed_ms": 600.0,
                "vlm_elapsed_ms": 200.0,
                "external_elapsed_ms": 800.0,
            },
            {
                "figure_id": "main_method_overview",
                "logical_candidate_count": 0,
                "image_post_count": 0,
                "edit_post_count": 0,
                "accepted_provider_task_count": 0,
                "vlm_request_count": 0,
                "asset_reuse_count": 1,
                "review_cache_hit_count": 1,
                "local_fallback_count": 0,
                "first_pass_candidate_count": 0,
                "first_pass_approved_count": 0,
                "image_elapsed_ms": 0.0,
                "vlm_elapsed_ms": 0.0,
                "external_elapsed_ms": 0.0,
            },
        ]
    )

    assert telemetry["totals"]["first_pass_candidate_count"] == 2
    assert telemetry["totals"]["first_pass_approved_count"] == 1
    assert telemetry["totals"]["first_pass_approval_rate"] == 0.5
    assert telemetry["totals"]["accepted_provider_task_count"] == 2
    assert telemetry["totals"]["asset_reuse_count"] == 1
    assert telemetry["totals"]["review_cache_hit_count"] == 1
    assert telemetry["totals"]["image_elapsed_ms"] == 1000.0
    assert telemetry["totals"]["vlm_elapsed_ms"] == 300.0
    assert telemetry["totals"]["external_elapsed_ms"] == 1300.0
    assert (
        telemetry["by_figure"]["prior_method_limitations"][
            "first_pass_approval_rate"
        ]
        == 1.0
    )
    assert (
        telemetry["by_figure"]["main_method_overview"][
            "first_pass_approval_rate"
        ]
        == 0.0
    )


def test_prior_method_limitations_accepts_square_png_validation(tmp_path):
    square_path = tmp_path / "prior_method_limitations.png"
    Image.new("RGB", (1024, 1024), color=(255, 255, 255)).save(
        square_path,
        format="PNG",
    )

    square_profile = plotting_module._managed_image_figure_layout_profile(
        {
            "figure_id": "prior_method_limitations",
            "prompt_kind": "prior_method_limitations",
        }
    )
    validation_error, metadata = plotting_module._validate_method_figure_png_asset(
        square_path,
        layout_profile=square_profile,
    )

    assert validation_error == ""
    assert metadata["layout_profile"] == "aaai_2027_single_column_square_motivation"
    assert metadata["aspect_ratio"] == 1.0
    assert metadata["background_check"] == "prior_limitations_outer_canvas_white"
    assert min(metadata["corner_patch_mean_rgb"]) >= 253.0
    assert min(metadata["outer_ring_mean_rgb"]) >= 253.0
    assert metadata["outer_ring_near_white_fraction"] >= 0.95

    default_error, default_metadata = plotting_module._validate_method_figure_png_asset(
        square_path
    )
    assert default_error == "method_figure_image_layout_aspect_ratio_invalid"
    assert default_metadata["layout_profile"] == "aaai_2027_landscape_architecture"


def test_prior_method_limitations_validation_rejects_gray_background(tmp_path):
    square_path = tmp_path / "prior_method_limitations_gray.png"
    Image.new("RGB", (1024, 1024), color=(247, 247, 247)).save(
        square_path,
        format="PNG",
    )
    square_profile = plotting_module._managed_image_figure_layout_profile(
        {
            "figure_id": "prior_method_limitations",
            "prompt_kind": "prior_method_limitations",
        }
    )

    validation_error, metadata = plotting_module._validate_method_figure_png_asset(
        square_path,
        layout_profile=square_profile,
    )

    assert validation_error == "prior_method_limitations_image_background_not_white"
    assert metadata["layout_profile"] == "aaai_2027_single_column_square_motivation"
    assert metadata["background_check"] == "prior_limitations_outer_canvas_white"
    assert min(metadata["outer_ring_mean_rgb"]) < 253.0

    default_error, default_metadata = plotting_module._validate_method_figure_png_asset(
        square_path
    )
    assert default_error == "method_figure_image_layout_aspect_ratio_invalid"
    assert default_metadata["layout_profile"] == "aaai_2027_landscape_architecture"


def test_prior_method_limitations_local_fallback_uses_white_canvas(tmp_path):
    output_path = tmp_path / "prior_method_limitations.png"
    render_error = plotting_module._render_local_prior_limitations_png_with_pil(
        spec={"figure_id": "prior_method_limitations"},
        output_path=output_path,
    )
    square_profile = plotting_module._managed_image_figure_layout_profile(
        {
            "figure_id": "prior_method_limitations",
            "prompt_kind": "prior_method_limitations",
        }
    )

    assert render_error == ""
    validation_error, metadata = plotting_module._validate_method_figure_png_asset(
        output_path,
        layout_profile=square_profile,
    )

    assert validation_error == ""
    assert metadata["background_check"] == "prior_limitations_outer_canvas_white"
    assert min(metadata["corner_patch_mean_rgb"]) >= 253.0
    assert min(metadata["outer_ring_mean_rgb"]) >= 253.0
    assert metadata["outer_ring_near_white_fraction"] >= 0.95
    with Image.open(output_path).convert("RGB") as image:
        top_header_pixels = sum(
            pixel != (255, 255, 255)
            for pixel in image.crop((0, 0, image.width, 112)).getdata()
        )
        detached_arc_pixels = sum(
            pixel != (255, 255, 255)
            for pixel in image.crop((620, 112, 960, 250)).getdata()
        )
        unlabeled_plot_pixels = sum(
            pixel != (255, 255, 255)
            for pixel in image.crop((64, 668, 380, 748)).getdata()
        )
        fragment_node_center = image.getpixel((108, 304))
        missing_relation_center = image.getpixel((512, 490))
        divergent_outcome_branch_center = image.getpixel((692, 480))
    assert top_header_pixels == 0
    assert detached_arc_pixels == 0
    assert unlabeled_plot_pixels == 0
    assert fragment_node_center == (255, 255, 255)
    assert missing_relation_center == (255, 255, 255)
    assert divergent_outcome_branch_center == (255, 255, 255)


def test_method_figure_prompts_encode_retrieval_directionality_contract():
    payload = {
        "codex_managed_main_figure": {
            "palette": ["#2F6FB7", "#2C9C7B"],
            "method_figure_brief": {
                "paper_title": "Generic AI4S retrieval study",
                "domain": "generic_ai4s",
                "hypothesis_text": (
                    "An online query embedding retrieves relevant local prototypes from "
                    "a frozen offline memory, then injects the retrieved signal into the "
                    "analysis model before evaluation."
                ),
                "primary_claims": [],
                "planning_units": [],
                "key_findings": [],
                "codex_instruction": "Draw the method flow.",
                "reference_style_hints": {},
            },
            "review_feedback": {
                "attempt_index": 1,
                "review_status": "blocked",
                "problems": ["The query arrow enters the frozen store."],
                "revision_actions": ["Route the query directly to retrieval."],
                "hard_blocker_families": ["directed_flow_contradiction"],
                "repairable_issue_families": ["primary_flow_connector_missing"],
                "failed_non_waivable_checks": [
                    "directed_flow_invariants_satisfied"
                ],
                "quality_scores": {
                    "information_density": 4,
                    "visual_hierarchy": 4,
                    "placement_readability": 4,
                },
            },
        }
    }

    generation_prompt = plotting_module._build_method_figure_image_prompt(
        paper_figure_data_payload=payload
    )
    edit_prompt = plotting_module._build_method_figure_image_edit_prompt(
        paper_figure_data_payload=payload,
        source_image_record={"png": {"width": 1536, "height": 1024}},
    )
    review_prompt = plotting_module._build_method_figure_vlm_review_prompt(
        paper_figure_data_payload=payload,
        review_row={
            "figure_id": "main_method_overview",
            "review_status": "approved_main_deterministic",
            "review_basis": ["asset_presence"],
        },
        attempt_index=1,
        asset_record={"png": {"width": 1536, "height": 1024}},
        spec={
            "figure_id": "main_method_overview",
            "prompt_kind": "main_method_overview",
            "method_figure_brief": payload["codex_managed_main_figure"][
                "method_figure_brief"
            ],
            "review_feedback": payload["codex_managed_main_figure"]["review_feedback"],
        },
    )

    for prompt in (generation_prompt, edit_prompt):
        assert "Directed-flow invariants" in prompt
        assert "online/query input -> a clearly labeled retrieval or matching operation node" in prompt
        assert "frozen/offline source -> that same clearly labeled operation node" in prompt
        assert "Do not draw an online/query input arrow into a frozen/offline store" in prompt
        assert "Do not terminate either retrieval input at an unlabeled grouping or panel boundary" in prompt
        assert "retrieved evidence/result -> integration or injection adapter -> explicitly labeled downstream model input or representation -> downstream model or analysis" in prompt
        assert "downstream model or analysis -> explicitly depicted predicted/estimated output -> comparison/evaluation operation <- independently sourced reference or ground-truth target" in prompt
        assert "exactly one primary predicted/estimated output node" in prompt
        assert "reference or ground-truth target has no incoming edge from the model or predicted output" in prompt
        assert "Do not draw an arrow from the comparison/evaluation operation to a reference or ground-truth target" in prompt
        assert "Do not draw a direct downstream-model/analysis-to-comparison arrow that bypasses the depicted output" in prompt
        assert "protein structure" not in prompt.lower()
    assert "Do not omit or bypass a required intermediate operation" in generation_prompt
    assert "Preserve or add one clearly labeled internal operation" in edit_prompt
    assert '"preserve_source_layout": true' in edit_prompt
    assert "Make a surgical flow correction" in edit_prompt
    assert '"directed_flow_invariants"' in review_prompt
    assert "online/query input -> a clearly labeled retrieval or matching operation node" in review_prompt
    assert "frozen/offline source -> that same clearly labeled operation node" in review_prompt
    assert "Do not draw an online/query input arrow into a frozen/offline store" in review_prompt
    assert "downstream model or analysis -> explicitly depicted predicted/estimated output -> comparison/evaluation operation <- independently sourced reference or ground-truth target" in review_prompt
    assert "Do not draw an arrow from the comparison/evaluation operation to a reference or ground-truth target" in review_prompt
    assert "Do not draw a direct downstream-model/analysis-to-comparison arrow that bypasses the depicted output" in review_prompt
    assert "protein structure" not in review_prompt.lower()
    assert "Where Review context supplies non-empty directed_flow_invariants" in review_prompt
    assert "An arrowhead touching the boundary of a clearly labeled process node counts as terminating at that operation" in review_prompt
    assert "Do not demand a redundant inner box or glyph" in review_prompt

    chinese_invariants = plotting_module._method_figure_directed_flow_invariants(
        brief={
            "hypothesis_text": "在线查询嵌入从冻结离线记忆中检索原型，再将检索结果注入分析模型并进行评估。",
            "primary_claims": [],
            "codex_instruction": "",
        },
        review_feedback={},
    )
    assert (
        "online/query input -> a clearly labeled retrieval or matching operation node; an arrowhead terminating on that labeled node boundary counts as reaching the operation."
        in chinese_invariants["must_show"]
    )
    assert (
        "frozen/offline source -> that same clearly labeled operation node; the query and frozen-source arrows must both terminate at that node."
        in chinese_invariants["must_show"]
    )
    assert (
        "retrieved evidence/result -> integration or injection adapter -> explicitly labeled downstream model input or representation -> downstream model or analysis; do not route the integration directly into an output graphic."
        in chinese_invariants["must_show"]
    )
    assert (
        "downstream model or analysis -> explicitly depicted predicted/estimated output -> comparison/evaluation operation <- independently sourced reference or ground-truth target; every consecutive arrow must be visible and terminate at the named receiving object."
        in chinese_invariants["must_show"]
    )
    assert (
        "Do not draw an arrow from the comparison/evaluation operation to a reference or ground-truth target; a target is an input to comparison, not its output."
        in chinese_invariants["must_not_show"]
    )
    assert (
        "Do not draw a direct downstream-model/analysis-to-comparison arrow that bypasses the depicted output, and do not draw a disconnected output icon that separately points to comparison."
        in chinese_invariants["must_not_show"]
    )


def test_method_figure_prompts_keep_figure_title_and_caption_external():
    payload = {
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "title": "Method Overview",
            "caption_intent": "Overview of the proposed method.",
            "palette": ["#2F6FB7", "#2C9C7B"],
            "method_figure_brief": {
                "paper_title": "A generic AI4S method",
                "domain": "generic_ai4s",
                "hypothesis_text": (
                    "An input is transformed by a grounded method and compared with "
                    "an independently sourced reference target."
                ),
                "primary_claims": [],
                "planning_units": [],
                "key_findings": [],
                "codex_instruction": "Draw a grounded method flow.",
                "reference_style_hints": {},
            },
            "review_feedback": {
                "attempt_index": 1,
                "review_status": "blocked",
                "problems": ["A caption paragraph is embedded below the diagram."],
                "revision_actions": ["Remove the embedded caption paragraph."],
                "quality_scores": {
                    "information_density": 4,
                    "visual_hierarchy": 4,
                    "placement_readability": 4,
                },
            },
        }
    }

    generation_prompt = plotting_module._build_method_figure_image_prompt(
        paper_figure_data_payload=payload
    )
    edit_prompt = plotting_module._build_method_figure_image_edit_prompt(
        paper_figure_data_payload=payload,
        source_image_record={"png": {"width": 1536, "height": 1024}},
    )
    managed_prompt = plotting_module._build_managed_image_figure_image_prompt(
        paper_figure_data_payload=payload,
        spec={
            "figure_id": "supporting_managed_image",
            "prompt_kind": "supporting_managed_image",
            "title": "External Supporting Figure Title",
            "caption_intent": "External supporting caption.",
            "method_figure_brief": payload["codex_managed_main_figure"][
                "method_figure_brief"
            ],
        },
    )
    review_prompt = plotting_module._build_method_figure_vlm_review_prompt(
        paper_figure_data_payload=payload,
        review_row={
            "figure_id": "main_method_overview",
            "review_status": "approved_main_deterministic",
            "review_basis": ["asset_presence"],
        },
        attempt_index=1,
        asset_record={"png": {"width": 1536, "height": 1024}},
        spec=payload["codex_managed_main_figure"],
    )
    local_svg = plotting_module._build_local_method_figure_svg(
        paper_figure_data_payload=payload
    )

    for prompt in (generation_prompt, edit_prompt, managed_prompt):
        assert "formal figure-level title" in prompt
        assert "caption paragraph" in prompt
        assert "bottom caption" in prompt
        assert "LaTeX" in prompt
        assert "stage and operation labels" in prompt
    assert "one short title" not in generation_prompt
    assert "one short label" in generation_prompt
    assert "Title: External Supporting Figure Title" not in managed_prompt
    assert "remove any existing formal figure-level title" in edit_prompt
    assert "formal figure-level title" in review_prompt
    assert "Figure/Fig." in review_prompt
    assert "stage or operation labels" in review_prompt
    assert "Method Overview" not in local_svg
    assert "Grounded architecture flow" not in local_svg
    assert (
        "Traceable inputs, method components, and validation evidence remain linked."
        not in local_svg
    )


def test_local_method_figure_branch_graph_fallback_encodes_shared_retrieval_and_comparison(
    tmp_path,
):
    svg = plotting_module._build_local_method_figure_svg(
        paper_figure_data_payload={
            "codex_managed_main_figure": {
                "palette": ["#2F6FB7", "#2C9C7B", "#D8843A", "#D6404E"],
                "method_figure_brief": {
                    "paper_title": "Catalyst stability prediction under synthesis shift",
                    "domain": "materials_science",
                    "hypothesis_text": (
                        "A synthesis-condition encoder and frozen evidence memory feed "
                        "one retrieval matching operation. Retrieved active-site prototypes "
                        "are integrated into a model representation, producing a stability "
                        "prediction that is evaluated against an independent reference target."
                    ),
                },
                "review_feedback": {
                    "attempt_index": 1,
                    "review_status": "blocked",
                    "problems": [
                        "The shared retrieval operation and comparison path are not explicit."
                    ],
                    "revision_actions": [
                        "Show query and frozen source entering the same retrieval/matching operation, then show model output and reference target entering comparison."
                    ],
                },
            }
        }
    )

    for node_id in (
        "query",
        "frozen_source",
        "matching",
        "residual_pair_bias",
        "pair_representation",
        "downstream_model",
        "predicted_output",
        "reference_target",
        "comparison",
    ):
        assert f'data-flow-node="{node_id}"' in svg
    for edge_id in (
        "query_to_matching",
        "frozen_source_to_matching",
        "matching_to_residual_pair_bias",
        "residual_pair_bias_to_pair_representation",
        "pair_representation_to_downstream_model",
        "downstream_model_to_predicted_output",
        "predicted_output_to_comparison",
        "reference_target_to_comparison",
    ):
        assert f'data-flow-edge="{edge_id}"' in svg
    assert "Reference target" in svg
    assert "Comparison" in svg
    assert 'data-flow-stage="predicted_output"' in svg
    assert "ESMFold" not in svg
    assert "CAMEO" not in svg

    cairosvg = pytest.importorskip("cairosvg")
    output_path = tmp_path / "branch_graph.png"
    cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(output_path))
    validation_error, metadata = plotting_module._validate_method_figure_png_asset(
        output_path
    )

    assert validation_error == ""
    assert metadata["width"] >= plotting_module.METHOD_FIGURE_IMAGE_MIN_WIDTH
    assert metadata["height"] >= plotting_module.METHOD_FIGURE_IMAGE_MIN_HEIGHT
    assert metadata["layout_profile"] == "aaai_2027_landscape_architecture"


def test_local_method_figure_branch_graph_strips_positional_model_prefix():
    labels = plotting_module._local_method_figure_branch_graph_labels(
        {
            "codex_managed_main_figure": {
                "method_figure_brief": {
                    "hypothesis_text": (
                        "A query and frozen source use shared retrieval matching. "
                        "Retrieved evidence is integrated before the structure module, "
                        "then a predicted output is compared with an independent reference."
                    ),
                },
                "review_feedback": {
                    "problems": [
                        "The shared retrieval and comparison path are not explicit."
                    ],
                    "revision_actions": [
                        "Show the predicted output and reference target entering comparison."
                    ],
                },
            }
        }
    )

    assert labels["downstream_model"]["title"] == "structure module"


def test_local_method_figure_branch_graph_separates_named_model_from_output():
    labels = plotting_module._local_method_figure_branch_graph_labels(
        {
            "codex_managed_main_figure": {
                "method_figure_brief": {
                    "hypothesis_text": (
                        "Retrieved evidence is injected before the ESMFold structure module, "
                        "then the predicted structure is compared with an independent reference."
                    ),
                },
            }
        }
    )

    assert labels["downstream_model"]["title"] == "ESMFold model"


def test_local_method_figure_label_feedback_preserves_required_branch_graph():
    payload = {
        "codex_managed_main_figure": {
            "method_figure_brief": {
                "hypothesis_text": (
                    "A scientific method produces an output for evaluation."
                ),
            },
            "review_feedback": {
                "problems": [
                    "The query, frozen memory, shared retrieval, and injection path are missing."
                ],
                "revision_actions": [
                    "Add shared retrieval, injection, predicted output, comparison, and a reference target."
                ],
            },
        }
    }

    assert plotting_module._local_method_figure_needs_branch_graph(payload) is True
    updated = plotting_module._apply_method_figure_review_feedback(
        payload,
        {
            "problems": ["A named model is mislabeled as an output."],
            "revision_actions": ["Rename the model node without changing the graph."],
        },
    )

    assert updated["codex_managed_main_figure"]["review_feedback"][
        "preserve_branch_graph"
    ] is True
    preserved_context = updated["codex_managed_main_figure"]["review_feedback"][
        "preserved_graph_context"
    ]
    assert "shared retrieval" in " ".join(
        [*preserved_context["problems"], *preserved_context["revision_actions"]]
    ).lower()
    assert plotting_module._local_method_figure_needs_branch_graph(updated) is True
    svg = plotting_module._build_local_method_figure_svg(
        paper_figure_data_payload=updated
    )
    assert 'data-flow-node="matching"' in svg
    assert 'data-flow-node="predicted_output"' in svg
    assert '<rect x="552" y="190" width="290" height="270"' not in svg


def test_method_figure_image_edit_skips_square_only_backend_for_landscape_layout(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE",
        "2048x2048",
    )

    source_image_path = tmp_path / "direct_method_figure.png"
    Image.new("RGB", (1536, 1024), color=(255, 255, 255)).save(
        source_image_path,
        format="PNG",
    )

    assert plotting_module._method_figure_image_edit_can_satisfy_method_layout() is False
    assert (
        plotting_module._method_figure_image_edit_retry_is_eligible(
            feedback={"review_status": "blocked"},
            source_image_path=source_image_path,
            asset_generation_backend="direct_image_generation",
        )
        is False
    )


def test_prior_method_limitations_image_relay_uses_square_layout_profile(
    tmp_path,
    monkeypatch,
):
    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self):
            return b'{"data":[{"b64_json":"masked"}]}'

    def _fake_extract_method_figure_image_response(*, response_json, output_path, timeout):
        Image.new("RGB", (1254, 1254), color=(255, 255, 255)).save(
            output_path,
            format="PNG",
        )
        return "", "b64_json"

    monkeypatch.setattr(plotting_module.PaperConfig, "MULTIMODAL_CODEX_DRY_RUN", False)
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
    )
    monkeypatch.setattr(plotting_module.PaperConfig, "MULTIMODAL_CODEX_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(
        plotting_module.Config,
        "resolve_model_config",
        lambda model: {
            "provider": "openai",
            "alias": model,
            "model": model,
            "api_key_env": "OPENAI_IMAGE_API_KEY",
            "api_key": "test-key",
            "base_url_env": "OPENAI_IMAGE_BASE_URL",
            "base_url": "https://example.test/v1/images/generations",
        },
    )
    monkeypatch.setattr(plotting_module.urllib.request, "urlopen", lambda *args, **kwargs: _FakeResponse())
    monkeypatch.setattr(
        plotting_module,
        "_extract_method_figure_image_response",
        _fake_extract_method_figure_image_response,
    )
    square_profile = plotting_module._managed_image_figure_layout_profile(
        {
            "figure_id": "prior_method_limitations",
            "prompt_kind": "prior_method_limitations",
        }
    )

    result = plotting_module._invoke_method_figure_image_relay(
        prompt_text="Draw a square prior limitations motivation diagram.",
        output_path=tmp_path / "prior_method_limitations.png",
        response_output_path=tmp_path / "response.json",
        image_size="1024x1024",
        layout_profile=square_profile,
    )

    assert result["schema_valid"] is True
    assert result["execution_status"] == "completed"
    assert result["image_metadata"]["aspect_ratio"] == 1.0
    assert result["image_metadata"]["layout_profile"] == (
        "aaai_2027_single_column_square_motivation"
    )
    assert result["image_metadata"]["background_check"] == (
        "prior_limitations_outer_canvas_white"
    )
    assert result["image_metadata"]["outer_ring_near_white_fraction"] >= 0.95


def test_prior_method_limitations_uses_square_size_candidates(monkeypatch):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES",
        ["auto", "16:9", "1536x1024", "2048x2048", "1:1", "square"],
    )

    prior_candidates = plotting_module._managed_image_figure_image_size_candidates(
        {
            "figure_id": "prior_method_limitations",
            "prompt_kind": "prior_method_limitations",
        }
    )
    method_candidates = plotting_module._managed_image_figure_image_size_candidates(
        {
            "figure_id": "main_method_overview",
            "prompt_kind": "main_method_overview",
        }
    )

    assert prior_candidates[0] == "1024x1024"
    assert "2048x2048" in prior_candidates
    assert "auto" not in prior_candidates
    assert "1:1" not in prior_candidates
    assert "square" not in prior_candidates
    assert "16:9" not in prior_candidates
    assert "1536x1024" not in prior_candidates
    for candidate in prior_candidates:
        width, height = candidate.split("x", 1)
        assert int(width) == int(height)
    assert method_candidates[:3] == ["auto", "16:9", "1536x1024"]


@pytest.mark.parametrize(
    ("error_slug", "error_message"),
    (
        ("excessive_system_load", "excessive system load"),
        ("generate_image_failed", "generate image failed"),
    ),
)
@pytest.mark.parametrize("allow_local_fallback", (False, True))
def test_prior_method_limitations_backend_load_respects_local_fallback_policy(
    tmp_path,
    monkeypatch,
    error_slug,
    error_message,
    allow_local_fallback,
):
    project_dir = tmp_path / "prior_backend_load_fallback"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir
        / "inputs"
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": stage_dir
        / "render"
        / "codex_method_figure_output.json",
        "codex_method_figure_status_path": stage_dir
        / "render"
        / "codex_method_figure_status.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "allowed_locations": ["introduction"],
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
        "claim_ids": ["claim_intro_1"],
        "visual_summary": "Square motivation schematic.",
    }
    prior_paths = plotting_module._codex_managed_image_figure_paths(
        paths,
        prior_spec,
    )

    def _fake_image_backend(**kwargs):
        response_output_path = Path(kwargs["response_output_path"])
        response_output_path.parent.mkdir(parents=True, exist_ok=True)
        response_output_path.write_text(
            json.dumps(
                {
                    "status": "failed",
                    "error": {"message": error_message},
                }
            ),
            encoding="utf-8",
        )
        return {
            "schema_version": "paper_stage_v2_method_figure_image_result_v1",
            "execution_backend": "direct_image_generation",
            "schema_valid": False,
            "execution_status": "schema_invalid",
            "validation_error": (
                "method_figure_image_async_task_failed:"
                f"failed:{error_slug}"
            ),
            "final_output_present": False,
            "response_output_path": str(response_output_path),
            "requested_size": "1024x1024",
        }

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        allow_local_fallback,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_method_figure_image_with_size_candidates",
        _fake_image_backend,
    )

    result = plotting_module._invoke_codex_managed_image_figure_once(
        paths=paths,
        paper_figure_data_payload={
            "palette": ["#2F6FB7", "#D8843A", "#2C9C7B"],
            "codex_managed_image_figures": [prior_spec],
        },
        spec=prior_spec,
    )

    assert result["success"] is allow_local_fallback
    if allow_local_fallback:
        assert result["reason"] == "local_prior_method_limitations_png_generated"
        assert result["asset_generation_backend"] == (
            "local_prior_limitations_png_fallback"
        )
        assert result["local_fallback_allowed"] is True
        assert result["local_fallback_reason"].endswith(error_slug)
        assert result["image_runner_result"]["validation_error"].endswith(error_slug)
        assert result["png_path"] == "figures/prior_method_limitations.png"
        assert Path(prior_paths["main_method_figure_png_path"]).exists()
        assert (project_dir / "figures" / "prior_method_limitations.pdf").exists()
    else:
        assert result["reason"].endswith(error_slug)
        assert result["asset_generation_backend"] == "direct_image_generation"
        assert result["local_fallback_allowed"] is False
        assert not Path(prior_paths["main_method_figure_png_path"]).exists()
        assert not (project_dir / "figures" / "prior_method_limitations.pdf").exists()
    assert not Path(paths["main_method_figure_png_path"]).exists()
    assert not Path(paths["codex_method_figure_status_path"]).exists()
    status_payload = json.loads(
        prior_paths["codex_method_figure_status_path"].read_text(encoding="utf-8")
    )
    output_payload = json.loads(
        prior_paths["codex_method_figure_output_path"].read_text(encoding="utf-8")
    )
    assert status_payload["runner_result"]["execution_backend"] == (
        "local_prior_limitations_png"
        if allow_local_fallback
        else "direct_image_generation"
    )
    assert output_payload["figure_id"] == "prior_method_limitations"
    if allow_local_fallback:
        assert output_payload["image_metadata"]["layout_profile"] == (
            "aaai_2027_single_column_square_motivation"
        )
    else:
        assert output_payload["image_metadata"] == {}


def test_prior_method_limitations_request_failure_preserves_existing_api_raster(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "prior_preserve_existing_api"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
        "claim_ids": ["claim_intro_1"],
    }
    spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
    existing_path = Path(spec_paths["main_method_figure_png_path"])
    Image.new("RGB", (1024, 1024), color="white").save(existing_path, format="PNG")
    existing_bytes = existing_path.read_bytes()
    existing_sha256 = hashlib.sha256(existing_bytes).hexdigest()
    paper_figure_data_payload = {"codex_managed_image_figures": [spec]}
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    compatible_review_cache = plotting_module._method_figure_review_cache_metadata(
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
        asset_record={"png": {"sha256": existing_sha256}},
        configured_model="",
        client_model="",
    )
    plotting_module.atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        {
            "success": True,
            "asset_generation_backend": "direct_image_generation",
            "png_path": "figures/prior_method_limitations.png",
            "vlm_review": {"review_cache": compatible_review_cache},
        },
        ensure_ascii=False,
        indent=2,
    )

    def _request_error(**kwargs):
        return {
            "schema_version": "paper_stage_v2_method_figure_image_result_v1",
            "execution_backend": "direct_image_generation",
            "schema_valid": False,
            "execution_status": "request_error",
            "validation_error": "method_figure_image_request_error: WinError 10060",
            "final_output_present": False,
            "response_output_path": str(kwargs["response_output_path"]),
            "attempts": [
                {
                    "attempt_index": 1,
                    "execution_status": "request_error",
                    "validation_error": (
                        "method_figure_image_request_error: WinError 10060"
                    ),
                    "elapsed_ms": 21000.0,
                }
            ],
        }

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        False,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_method_figure_image_with_size_candidates",
        _request_error,
    )

    result = plotting_module._invoke_codex_managed_image_figure_once(
        paths=paths,
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
    )

    assert result["success"] is True
    assert result["reason"] == (
        "managed_image_backend_failure_preserved_existing_api_candidate"
    )
    assert result["asset_generation_backend"] == "direct_image_generation"
    assert result["preserved_existing_candidate_on_backend_failure"] is True
    assert result["local_fallback_allowed"] is False
    assert result["image_runner_result"]["execution_status"] == "request_error"
    assert existing_path.read_bytes() == existing_bytes

    plotting_module.atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        {
            "success": True,
            "asset_generation_backend": "direct_image_generation",
            "png_path": "figures/prior_method_limitations.png",
            "vlm_review": {
                "review_cache": {"asset_sha256": existing_sha256}
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    incompatible_result = plotting_module._invoke_codex_managed_image_figure_once(
        paths=paths,
        paper_figure_data_payload=paper_figure_data_payload,
        spec=spec,
    )

    assert incompatible_result["success"] is False
    assert incompatible_result["asset_entry_state"][
        "generation_prompt_compatible"
    ] is False
    assert not incompatible_result.get(
        "preserved_existing_candidate_on_backend_failure", False
    )
    assert incompatible_result["local_fallback_allowed"] is False
    assert existing_path.read_bytes() == existing_bytes


def test_method_figure_image_request_error_retries_same_size_once(
    tmp_path,
    monkeypatch,
):
    calls: list[str] = []

    def _relay(**kwargs):
        image_size = str(kwargs["image_size"])
        calls.append(image_size)
        if image_size == "1024x1024":
            return {
                "schema_valid": False,
                "execution_status": "request_error",
                "validation_error": (
                    "method_figure_image_request_error: WinError 10060"
                ),
                "final_output_present": False,
                "response_output_path": str(kwargs["response_output_path"]),
                "local_trace": {"service_task_id": ""},
                "elapsed_ms": 21000.0,
            }
        output_path = Path(kwargs["output_path"])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1024, 1024), color="white").save(
            output_path,
            format="PNG",
        )
        return {
            "schema_valid": True,
            "execution_status": "completed",
            "validation_error": "",
            "final_output_present": True,
            "output_path": str(output_path),
            "response_output_path": str(kwargs["response_output_path"]),
            "image_metadata": {"format": "PNG", "width": 1024, "height": 1024},
            "elapsed_ms": 1000.0,
        }

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_RETRY_ATTEMPTS",
        1,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "_invoke_method_figure_image_relay", _relay)

    result = plotting_module._invoke_method_figure_image_with_size_candidates(
        prompt_text="Generate a square motivation figure.",
        output_path=tmp_path / "prior_method_limitations.png",
        response_output_path=tmp_path / "image_response.json",
        paths={},
        size_candidates=["1024x1024", "1536x1024"],
        layout_profile=plotting_module._prior_limitations_figure_layout_profile(),
    )

    assert result["schema_valid"] is False
    assert calls == ["1024x1024", "1024x1024"]
    assert len(result["attempts"]) == 2
    assert result["attempts"][0]["request_retry_index"] == 0
    assert result["attempts"][1]["request_retry_index"] == 1


def test_method_figure_excessive_system_load_switches_once_to_vip_model(
    tmp_path,
    monkeypatch,
):
    calls: list[tuple[str, str]] = []

    def _relay(**kwargs):
        model_name = str(
            kwargs.get("image_model_name")
            or plotting_module.PaperConfig.MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL
        )
        calls.append((model_name, str(kwargs["image_size"])))
        if len(calls) == 1:
            return {
                "schema_valid": False,
                "execution_status": "schema_invalid",
                "validation_error": (
                    "method_figure_image_async_task_failed:failed:"
                    "excessive_system_load"
                ),
                "final_output_present": False,
                "response_output_path": str(kwargs["response_output_path"]),
                "local_trace": {"service_task_id": "task_standard_overload"},
                "elapsed_ms": 1000.0,
            }
        output_path = Path(kwargs["output_path"])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1536, 768), color="white").save(
            output_path,
            format="PNG",
        )
        return {
            "schema_valid": True,
            "execution_status": "completed",
            "validation_error": "",
            "final_output_present": True,
            "output_path": str(output_path),
            "response_output_path": str(kwargs["response_output_path"]),
            "image_metadata": {"format": "PNG", "width": 1536, "height": 768},
            "elapsed_ms": 1000.0,
        }

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_RETRY_ATTEMPTS",
        0,
        raising=False,
    )
    monkeypatch.setitem(
        plotting_module.Config.MODEL_CONFIGS,
        "gpt-image-2-vip",
        {
            "provider": "openai",
            "api_key_env": "OPENAI_IMAGE_API_KEY",
            "base_url_env": "OPENAI_IMAGE_BASE_URL",
            "model": "gpt-image-2-vip",
        },
    )
    monkeypatch.setattr(plotting_module, "_invoke_method_figure_image_relay", _relay)

    result = plotting_module._invoke_method_figure_image_with_size_candidates(
        prompt_text="Generate the main method overview.",
        output_path=tmp_path / "main_method_overview.png",
        response_output_path=tmp_path / "image_response.json",
        paths={},
        size_candidates=["16:9"],
    )

    assert calls == [
        ("gpt-image-2", "16:9"),
        ("gpt-image-2-vip", "16:9"),
    ]
    assert result["schema_valid"] is True
    assert result["initial_model"] == "gpt-image-2"
    assert result["selected_model"] == "gpt-image-2-vip"
    assert result["vip_failover_attempted"] is True
    assert [attempt["requested_model"] for attempt in result["attempts"]] == [
        "gpt-image-2",
        "gpt-image-2-vip",
    ]
    assert result["attempts"][0]["model_failover_target"] == "gpt-image-2-vip"


def test_api_first_request_failure_does_not_leave_stale_local_fallback_asset(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "prior_discard_local_fallback"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": project_dir / "paper_stage_v2" / "inputs",
        "render_dir": project_dir / "paper_stage_v2" / "render",
        "figures_dir": project_dir / "figures",
    }
    for key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
    }
    spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
    png_path = Path(spec_paths["main_method_figure_png_path"])
    Image.new("RGB", (1024, 1024), color="white").save(png_path, format="PNG")
    local_sha256 = hashlib.sha256(png_path.read_bytes()).hexdigest()
    plotting_module.atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        {
            "success": True,
            "asset_generation_backend": "local_prior_limitations_png_fallback",
            "candidate_selection": {
                "snapshot": {"png": {"sha256": local_sha256}}
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK",
        False,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_method_figure_image_with_size_candidates",
        lambda **kwargs: {
            "execution_backend": "direct_image_generation",
            "schema_valid": False,
            "execution_status": "request_error",
            "validation_error": "method_figure_image_request_error: WinError 10060",
            "final_output_present": False,
            "response_output_path": str(kwargs["response_output_path"]),
        },
    )

    result = plotting_module._invoke_codex_managed_image_figure_once(
        paths=paths,
        paper_figure_data_payload={"codex_managed_image_figures": [spec]},
        spec=spec,
    )

    assert result["success"] is False
    assert result["local_fallback_allowed"] is False
    assert not png_path.exists()


def test_managed_image_prior_limitations_vlm_block_replaces_review_row(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "managed_image_vlm_block"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir
        / "inputs"
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": stage_dir
        / "render"
        / "codex_method_figure_output.json",
        "codex_method_figure_status_path": stage_dir
        / "render"
        / "codex_method_figure_status.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "allowed_locations": ["introduction"],
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
        "claim_ids": ["claim_intro_1"],
        "asset_generation_backend": "direct_image_generation",
        "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
    }
    prior_paths = plotting_module._codex_managed_image_figure_paths(
        paths,
        prior_spec,
    )
    Image.new("RGB", (1000, 600), color=(248, 242, 231)).save(
        prior_paths["main_method_figure_png_path"],
        format="PNG",
    )
    prior_paths["codex_method_figure_status_path"].write_text(
        json.dumps(
            {
                "figure_id": "prior_method_limitations",
                "success": True,
                "reason": "codex_managed_image_figure_generated",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "gpt-5.5",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        True,
        raising=False,
    )
    monkeypatch.setattr(plotting_module, "model_supports_images", lambda model: True)
    monkeypatch.setattr(
        plotting_module,
        "create_vlm_client",
        lambda model: (object(), model),
    )
    monkeypatch.setattr(
        plotting_module,
        "get_response_from_vlm_once",
        lambda *args, **kwargs: (
            json.dumps(
                {
                    "approved": False,
                    "review_status": "blocked",
                    "problems": ["The prior-method limitations concept is unreadable."],
                    "revision_actions": ["Redraw the limitations diagram with larger labels."],
                    "visual_summary": "A blurred prior-method motivation diagram.",
                    "caption_match": "partial",
                    "aaai_readability": "bad",
                }
            ),
            [],
        ),
    )

    review_payload, attempts = (
        plotting_module._apply_non_method_codex_managed_image_vlm_reviews(
            paths=paths,
            paper_figure_data_payload={
                "codex_managed_image_figures": [prior_spec],
            },
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[
                {
                    "figure_id": "prior_method_limitations",
                    "success": True,
                    "reason": "codex_managed_image_figure_generated",
                    "asset_generation_backend": "direct_image_generation",
                    "png_path": "figures/prior_method_limitations.png",
                }
            ],
        )
    )

    prior_review = review_payload["figure_reviews"][0]
    status_payload = json.loads(
        prior_paths["codex_method_figure_status_path"].read_text(encoding="utf-8")
    )
    assert prior_review["figure_id"] == "prior_method_limitations"
    assert prior_review["review_status"] == "blocked"
    assert prior_review["review_mode"] == "vlm_codex_asset"
    assert prior_review["vlm_review"]["figure_id"] == "prior_method_limitations"
    assert attempts[0]["review_status"] == "blocked"
    assert status_payload["review_blocked"] is True
    assert status_payload["vlm_review"]["review_status"] == "blocked"
    assert not Path(paths["codex_method_figure_status_path"]).exists()
    cards_payload = plotting_module._build_figure_cards_payload(
        project_dir=project_dir,
        paper_figure_data_payload={"codex_managed_image_figures": [prior_spec]},
        figure_manifest_payload={
            "render_log": [
                {
                    "mode": "codex_managed",
                    "figure_id": "prior_method_limitations",
                    "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
                    "asset_generation_backend": "direct_image_generation",
                }
            ]
        },
        figure_review_payload=review_payload,
    )
    qa_payload = plotting_module._build_artifact_visual_qa_payload(
        paper_figure_data_payload={"codex_managed_image_figures": [prior_spec]},
        figure_review_payload=review_payload,
        figure_cards_manifest_payload=cards_payload,
    )
    assert qa_payload["qa_gate_blocking_ids"] == ["prior_method_limitations"]
    assert "prior_method_limitations" not in qa_payload["approved_main_figure_ids"]


def test_method_figure_retry_consumes_third_review_feedback_on_fourth_candidate(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS",
        3,
        raising=False,
    )
    project_dir = tmp_path / "method_figure_fourth_candidate"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir / "inputs" / "method_prompt.txt",
        "codex_method_figure_output_path": stage_dir / "render" / "method_output.json",
        "codex_method_figure_status_path": stage_dir / "render" / "method_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "figure_manifest_path": project_dir / "figure_manifest.json",
        "figure_review_path": project_dir / "figure_review.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    paper_payload = {
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "asset_generation_backend": "direct_image_generation",
        }
    }
    paths["paper_figure_data_path"].write_text(
        json.dumps(paper_payload),
        encoding="utf-8",
    )
    paths["figure_manifest_path"].write_text(
        json.dumps({"render_log": [], "blocked_figures": []}),
        encoding="utf-8",
    )
    paths["figure_review_path"].write_text(
        json.dumps(
            {
                "figure_reviews": [
                    {
                        "figure_id": "main_method_overview",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "review_basis": ["asset_presence"],
                        "claim_ids": ["claim_method"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    generation_count = {"count": 0}
    review_feedback_seen: list[dict] = []

    def _successful_candidate(*, paper_figure_data_payload, backend):
        generation_count["count"] += 1
        review_feedback_seen.append(
            dict(
                paper_figure_data_payload.get("codex_managed_main_figure", {}).get(
                    "review_feedback",
                    {},
                )
            )
        )
        paths["codex_method_figure_prompt_path"].write_text(
            f"candidate {generation_count['count']}",
            encoding="utf-8",
        )
        Image.new(
            "RGB",
            (1200, 700),
            color=(230 - generation_count["count"], 240, 250),
        ).save(paths["main_method_figure_png_path"], format="PNG")
        result = {
            "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
            "figure_id": "main_method_overview",
            "success": True,
            "reason": "method_figure_image_generated",
            "asset_generation_backend": backend,
            "svg_path": "",
            "png_path": "figures/main_method_overview.png",
            "output_payload": {
                "figure_id": "main_method_overview",
                "title": "Method Overview",
                "alt_text": "Method overview candidate.",
                "visual_summary": "A progressively repaired method overview.",
            },
        }
        paths["codex_method_figure_status_path"].write_text(
            json.dumps(result),
            encoding="utf-8",
        )
        return result

    def _fake_invoke_codex_method_figure(*, paths, paper_figure_data_payload, **kwargs):
        del paths, kwargs
        return _successful_candidate(
            paper_figure_data_payload=paper_figure_data_payload,
            backend="direct_image_generation",
        )

    def _fake_image_edit_retry(*, paths, paper_figure_data_payload, **kwargs):
        del paths, kwargs
        return _successful_candidate(
            paper_figure_data_payload=paper_figure_data_payload,
            backend="direct_image_edit_retry",
        )

    review_responses = [
        ("First flow defect remains.", "Repair the first flow defect."),
        ("Second flow defect remains.", "Repair the second flow defect."),
        ("One dangling arrow remains.", "Remove the dangling arrow."),
    ]
    review_count = {"count": 0}

    def _fake_vlm_review(**kwargs):
        del kwargs
        index = review_count["count"]
        review_count["count"] += 1
        if index >= len(review_responses):
            return {
                "attempted": True,
                "figure_id": "main_method_overview",
                "review_status": "approved_main_vlm",
                "approved": True,
                "retryable": True,
                "review_basis": ["vlm_method_figure_review"],
                "problems": [],
                "revision_actions": [],
                "quality_scores": {
                    key: 5 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
                },
                "overall_score": 5,
                "caption_match": "aligned",
                "aaai_readability": "clear",
            }
        problem, action = review_responses[index]
        return {
            "attempted": True,
            "figure_id": "main_method_overview",
            "review_status": "blocked",
            "approved": False,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": [problem],
            "revision_actions": [action],
            "quality_scores": {
                key: min(4, index + 2)
                for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
            },
            "overall_score": min(4, index + 2),
            "caption_match": "aligned",
            "aaai_readability": "marginal",
        }

    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_method_figure",
        _fake_invoke_codex_method_figure,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_method_figure_image_edit_retry",
        _fake_image_edit_retry,
    )
    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        _fake_vlm_review,
    )
    monkeypatch.setattr(
        plotting_module,
        "render_default_package_figures",
        lambda project_dir: None,
    )

    _, codex_result, _, review_payload, attempts = (
        plotting_module._run_codex_method_figure_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
        )
    )

    assert len(attempts) == 4
    assert [attempt["review_status"] for attempt in attempts] == [
        "blocked",
        "blocked",
        "blocked",
        "approved_main_vlm",
    ]
    assert generation_count["count"] == 4
    assert review_count["count"] == 4
    assert review_feedback_seen[3]["problems"] == ["One dangling arrow remains."]
    assert review_feedback_seen[3]["revision_actions"] == ["Remove the dangling arrow."]
    assert codex_result["review_retry_initial_attempts"] == 1
    assert codex_result["review_retry_max_repair_attempts"] == 3
    assert codex_result["review_retry_max_total_attempts"] == 4
    assert review_payload["figure_reviews"][0]["review_status"] == "approved_main_vlm"


def test_method_figure_generation_terminal_failure_stops_outer_review_repair_loop(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS",
        2,
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
        raising=False,
    )
    project_dir = tmp_path / "method_figure_terminal_generation_failure"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir / "inputs" / "method_prompt.txt",
        "codex_method_figure_output_path": stage_dir / "render" / "method_output.json",
        "codex_method_figure_status_path": stage_dir / "render" / "method_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "figure_manifest_path": project_dir / "figure_manifest.json",
        "figure_review_path": project_dir / "figure_review.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    paper_payload = {
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "asset_generation_backend": "direct_image_generation",
        }
    }
    paths["paper_figure_data_path"].write_text(
        json.dumps(paper_payload),
        encoding="utf-8",
    )
    paths["figure_manifest_path"].write_text(
        json.dumps({"render_log": [], "blocked_figures": []}),
        encoding="utf-8",
    )
    paths["figure_review_path"].write_text(
        json.dumps(
            {
                "figure_reviews": [
                    {
                        "figure_id": "main_method_overview",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "review_basis": ["asset_presence"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    generation_count = {"count": 0}

    def _terminal_generation_failure(*, paths, **kwargs):
        del kwargs
        generation_count["count"] += 1
        Path(paths["codex_method_figure_prompt_path"]).write_text(
            "Generate the main method overview.",
            encoding="utf-8",
        )
        result = {
            "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
            "figure_id": "main_method_overview",
            "success": False,
            "reason": "method_figure_image_async_task_failed:failed:id_is_required",
            "asset_generation_backend": "direct_image_generation",
            "svg_path": "",
            "png_path": "",
            "runner_result": {
                "schema_version": "paper_stage_v2_method_figure_image_result_v1",
                "execution_backend": "direct_image_generation",
                "schema_valid": False,
                "execution_status": "schema_invalid",
                "validation_error": (
                    "method_figure_image_async_task_failed:failed:id_is_required"
                ),
                "final_output_present": False,
                "attempts": [
                    {
                        "attempt_index": 1,
                        "service_task_id": "task_terminal_failure",
                        "image_post_count": 2,
                        "accepted_provider_task_ids": ["task_terminal_failure"],
                    }
                ],
            },
        }
        Path(paths["codex_method_figure_status_path"]).write_text(
            json.dumps(result),
            encoding="utf-8",
        )
        return result

    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_method_figure",
        _terminal_generation_failure,
    )
    monkeypatch.setattr(
        plotting_module,
        "render_default_package_figures",
        lambda project_dir: None,
    )

    _, codex_result, _, _, attempts = (
        plotting_module._run_codex_method_figure_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
        )
    )

    assert generation_count["count"] == 1
    assert len(attempts) == 1
    assert attempts[0]["stop_reason"] == (
        "generation_transport_or_provider_failure_before_vlm"
    )
    assert attempts[0]["image_post_count"] == 2
    assert attempts[0]["accepted_provider_task_ids"] == ["task_terminal_failure"]
    assert codex_result["review_retry_attempt_count"] == 1
    assert not Path(paths["main_method_figure_png_path"]).exists()
    assert not Path(paths["main_method_figure_svg_path"]).exists()

    generation_count["count"] = 0

    def _transient_then_success(*, paths, **kwargs):
        del kwargs
        generation_count["count"] += 1
        Path(paths["codex_method_figure_prompt_path"]).write_text(
            "Generate the main method overview.",
            encoding="utf-8",
        )
        if generation_count["count"] == 1:
            result = {
                "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
                "figure_id": "main_method_overview",
                "success": False,
                "reason": (
                    "method_figure_image_async_task_failed:failed:"
                    "excessive_system_load"
                ),
                "asset_generation_backend": "direct_image_generation",
                "svg_path": "",
                "png_path": "",
                "runner_result": {
                    "schema_version": "paper_stage_v2_method_figure_image_result_v1",
                    "execution_backend": "direct_image_generation",
                    "schema_valid": False,
                    "execution_status": "schema_invalid",
                    "validation_error": (
                        "method_figure_image_async_task_failed:failed:"
                        "excessive_system_load"
                    ),
                    "final_output_present": False,
                    "attempts": [
                        {
                            "attempt_index": 1,
                            "service_task_id": "task_transient_failure",
                            "image_post_count": 1,
                            "accepted_provider_task_ids": ["task_transient_failure"],
                        }
                    ],
                },
            }
        else:
            Image.new("RGB", (1536, 768), color=(255, 255, 255)).save(
                paths["main_method_figure_png_path"]
            )
            result = {
                "schema_version": "paper_stage_v2_codex_method_figure_attempt_v1",
                "figure_id": "main_method_overview",
                "success": True,
                "reason": "codex_method_figure_generated",
                "asset_generation_backend": "direct_image_generation",
                "svg_path": "",
                "png_path": "figures/main_method_overview.png",
                "output_payload": {
                    "figure_id": "main_method_overview",
                    "title": "Method Overview",
                    "alt_text": "Method overview candidate.",
                    "visual_summary": "A recovered method overview.",
                },
            }
        Path(paths["codex_method_figure_status_path"]).write_text(
            json.dumps(result),
            encoding="utf-8",
        )
        return result

    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_method_figure",
        _transient_then_success,
    )
    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        lambda **kwargs: {
            "attempted": True,
            "figure_id": "main_method_overview",
            "review_status": "approved_main_vlm",
            "approved": True,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": [],
            "revision_actions": [],
            "quality_scores": {
                key: 5 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
            },
            "overall_score": 5,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        },
    )

    _, recovered_result, _, recovered_review, recovered_attempts = (
        plotting_module._run_codex_method_figure_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
        )
    )

    assert generation_count["count"] == 2
    assert len(recovered_attempts) == 2
    assert recovered_attempts[0]["retry_reason"] == (
        "transient_generation_backend_failure_before_vlm"
    )
    assert "stop_reason" not in recovered_attempts[0]
    assert recovered_result["success"] is True
    assert recovered_review["figure_reviews"][0]["review_status"] == (
        "approved_main_vlm"
    )


def test_non_method_generation_failure_records_ledger_and_retries_transient_provider(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "managed_image_initial_failure"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
    }
    for key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "claim_ids": ["claim_intro_1"],
    }
    spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
    Path(spec_paths["codex_method_figure_prompt_path"]).write_text(
        "Generate the Figure 1 motivation schematic.",
        encoding="utf-8",
    )
    plotting_module.atomic_write_json(
        spec_paths["codex_method_figure_output_path"],
        {"figure_id": "prior_method_limitations", "image_metadata": {}},
        ensure_ascii=False,
        indent=2,
    )
    failure_reason = "method_figure_image_request_error: WinError 10060"
    failed_result = {
        "figure_id": "prior_method_limitations",
        "success": False,
        "reason": failure_reason,
        "asset_generation_backend": "direct_image_generation",
        "prompt_path": str(spec_paths["codex_method_figure_prompt_path"]),
        "output_path": str(spec_paths["codex_method_figure_output_path"]),
        "local_fallback_allowed": False,
        "runner_result": {
            "execution_backend": "direct_image_generation",
            "execution_status": "request_error",
            "schema_valid": False,
            "validation_error": failure_reason,
            "final_output_present": False,
            "attempts": [
                {
                    "attempt_index": 1,
                    "execution_status": "request_error",
                    "validation_error": failure_reason,
                    "elapsed_ms": 21160.0,
                },
                {
                    "attempt_index": 2,
                    "execution_status": "request_error",
                    "validation_error": failure_reason,
                    "elapsed_ms": 21120.0,
                },
            ],
        },
    }
    plotting_module.atomic_write_json(
        spec_paths["codex_method_figure_status_path"],
        failed_result,
        ensure_ascii=False,
        indent=2,
    )
    paper_payload = {"codex_managed_image_figures": [spec]}
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS",
        0,
        raising=False,
    )

    _, review_payload, _, attempts = (
        plotting_module._run_non_method_codex_managed_image_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "blocked",
                        "review_mode": "codex_asset",
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[failed_result],
        )
    )

    assert len(attempts) == 1
    assert attempts[0]["attempt_index"] == 1
    assert attempts[0]["codex_success"] is False
    assert attempts[0]["codex_reason"] == failure_reason
    assert attempts[0]["image_post_count"] == 2
    assert attempts[0]["vlm_request_count"] == 0
    assert attempts[0]["snapshot"]["prompt"]["absolute_path"]
    assert review_payload["figure_reviews"][0]["review_status"] == "blocked"
    assert failure_reason in review_payload["figure_reviews"][0]["problems"]
    status_payload = json.loads(
        Path(spec_paths["codex_method_figure_status_path"]).read_text(encoding="utf-8")
    )
    assert status_payload["review_retry_attempt_count"] == 1
    assert status_payload["review_retry_attempts"][0]["image_post_count"] == 2
    assert status_payload["review_status"] == "blocked"

    transient_result = json.loads(json.dumps(failed_result))
    generation_calls = 0

    def _successful_generation_retry(*, paths, spec, **kwargs):
        nonlocal generation_calls
        del kwargs
        generation_calls += 1
        spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
        Image.new("RGB", (1024, 1024), color=(255, 255, 255)).save(
            spec_paths["main_method_figure_png_path"]
        )
        return {
            "figure_id": "prior_method_limitations",
            "success": True,
            "reason": "codex_managed_image_figure_generated",
            "asset_generation_backend": "direct_image_generation",
            "png_path": "figures/prior_method_limitations.png",
            "svg_path": "",
            "runner_result": {
                "execution_backend": "direct_image_generation",
                "schema_valid": True,
                "execution_status": "completed",
                "final_output_present": True,
                "image_metadata": {
                    "format": "PNG",
                    "width": 1024,
                    "height": 1024,
                    "bytes": Path(spec_paths["main_method_figure_png_path"]).stat().st_size,
                    "aspect_ratio": 1.0,
                },
            },
        }

    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_managed_image_figure_once",
        _successful_generation_retry,
    )
    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        lambda **kwargs: {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "approved_main_vlm",
            "approved": True,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": [],
            "revision_actions": [],
            "quality_scores": {
                key: 5 for key in plotting_module.METHOD_FIGURE_QUALITY_SCORE_KEYS
            },
            "overall_score": 5,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        },
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS",
        1,
        raising=False,
    )

    _, recovered_review_payload, _, recovered_attempts = (
        plotting_module._run_non_method_codex_managed_image_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "blocked",
                        "review_mode": "codex_asset",
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[transient_result],
        )
    )

    assert generation_calls == 1
    assert len(recovered_attempts) == 2
    assert recovered_attempts[0]["retry_reason"] == (
        "transient_generation_backend_failure_before_vlm"
    )
    assert recovered_attempts[1]["review_status"] == "approved_main_vlm"
    assert recovered_review_payload["figure_reviews"][0]["review_status"] == (
        "approved_main_vlm"
    )


def test_non_method_managed_image_retry_regenerates_after_vlm_block(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS",
        3,
        raising=False,
    )
    project_dir = tmp_path / "managed_image_retry"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir
        / "inputs"
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": stage_dir
        / "render"
        / "codex_method_figure_output.json",
        "codex_method_figure_status_path": stage_dir
        / "render"
        / "codex_method_figure_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "allowed_locations": ["introduction"],
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
        "claim_ids": ["claim_intro_1"],
        "asset_generation_backend": "direct_image_generation",
        "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
    }
    paper_payload = {"codex_managed_image_figures": [prior_spec]}
    prior_paths = plotting_module._codex_managed_image_figure_paths(paths, prior_spec)
    Image.new("RGB", (1000, 600), color=(248, 242, 231)).save(
        prior_paths["main_method_figure_png_path"],
        format="PNG",
    )
    review_responses = [
        {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "blocked",
            "approved": False,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": ["Visible title appears inside the image."],
            "revision_actions": ["Remove the title and redraw with larger labels."],
            "preserve_strengths": ["Keep the task-specific scientific objects."],
            "quality_scores": {
                "scientific_grounding": 3,
                "visual_argument": 2,
                "information_density": 2,
                "visual_hierarchy": 2,
                "placement_readability": 2,
            },
            "overall_score": 2,
            "caption_match": "partial",
            "aaai_readability": "marginal",
        },
        {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "blocked",
            "approved": False,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": ["The scientific flow is correct, but the lower labels remain too small."],
            "revision_actions": [
                "Shorten the lower labels and reserve more space for readable text."
            ],
            "preserve_strengths": ["Keep the corrected scientific flow."],
            "quality_scores": {
                "scientific_grounding": 4,
                "visual_argument": 4,
                "information_density": 4,
                "visual_hierarchy": 4,
                "placement_readability": 3,
            },
            "overall_score": 4,
            "caption_match": "aligned",
            "aaai_readability": "marginal",
        },
        {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "blocked",
            "approved": False,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": ["One final failure-mode label is still undersized."],
            "revision_actions": [
                "Increase the final failure-mode label without changing the composition."
            ],
            "preserve_strengths": ["Keep the scientifically grounded compact layout."],
            "quality_scores": {
                "scientific_grounding": 5,
                "visual_argument": 5,
                "information_density": 4,
                "visual_hierarchy": 5,
                "placement_readability": 4,
            },
            "overall_score": 4,
            "caption_match": "aligned",
            "aaai_readability": "marginal",
        },
        {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "approved_main_vlm",
            "approved": True,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": [],
            "revision_actions": [],
            "preserve_strengths": ["Clear scientific hierarchy."],
            "quality_scores": {
                "scientific_grounding": 5,
                "visual_argument": 5,
                "information_density": 4,
                "visual_hierarchy": 5,
                "placement_readability": 5,
            },
            "overall_score": 5,
            "caption_match": "aligned",
            "aaai_readability": "clear",
        },
    ]
    review_call_count = {"count": 0}

    def _fake_vlm_review(**kwargs):
        index = review_call_count["count"]
        review_call_count["count"] += 1
        return dict(review_responses[min(index, len(review_responses) - 1)])

    regenerate_prompts: list[str] = []

    def _fake_invoke_once(*, paths, paper_figure_data_payload, spec):
        spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
        prompt_text = plotting_module._build_managed_image_figure_image_prompt(
            paper_figure_data_payload=paper_figure_data_payload,
            spec=spec,
        )
        regenerate_prompts.append(prompt_text)
        spec_paths["codex_method_figure_prompt_path"].write_text(
            prompt_text,
            encoding="utf-8",
        )
        Image.new("RGB", (1000, 600), color=(240, 248, 255)).save(
            spec_paths["main_method_figure_png_path"],
            format="PNG",
        )
        result = {
            "schema_version": "paper_stage_v2_codex_managed_image_figure_attempt_v1",
            "figure_id": "prior_method_limitations",
            "success": True,
            "reason": "codex_managed_image_figure_generated",
            "asset_generation_backend": "direct_image_generation",
            "svg_path": "",
            "png_path": "figures/prior_method_limitations.png",
            "prompt_path": str(spec_paths["codex_method_figure_prompt_path"]),
            "output_path": str(spec_paths["codex_method_figure_output_path"]),
            "local_fallback_allowed": False,
            "output_payload": {
                "schema_version": "paper_stage_v2_method_figure_image_output_v1",
                "figure_id": "prior_method_limitations",
                "title": "Limitations of Prior Methods",
                "alt_text": "Prior limitations figure.",
                "visual_summary": "Retried prior limitations figure.",
            },
        }
        spec_paths["codex_method_figure_status_path"].write_text(
            json.dumps(result),
            encoding="utf-8",
        )
        return result

    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        _fake_vlm_review,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_managed_image_figure_once",
        _fake_invoke_once,
    )

    updated_payload, review_payload, results, attempts = (
        plotting_module._run_non_method_codex_managed_image_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[
                {
                    "figure_id": "prior_method_limitations",
                    "success": True,
                    "reason": "codex_managed_image_figure_generated",
                    "asset_generation_backend": "direct_image_generation",
                    "png_path": "figures/prior_method_limitations.png",
                }
            ],
        )
    )

    prior_review = review_payload["figure_reviews"][0]
    assert prior_review["review_status"] == "approved_main_vlm"
    assert len(attempts) == 4
    assert attempts[0]["review_status"] == "blocked"
    assert attempts[1]["review_status"] == "blocked"
    assert attempts[2]["review_status"] == "blocked"
    assert attempts[3]["review_status"] == "approved_main_vlm"
    assert [attempt["selected_for_output"] for attempt in attempts] == [
        False,
        False,
        False,
        True,
    ]
    assert all(
        Path(attempt["snapshot"]["png"]["absolute_path"]).exists()
        for attempt in attempts
    )
    assert len(results) == 1
    assert results[0]["selected_attempt_index"] == 4
    assert results[0]["candidate_selection_policy"] == (
        "best_reviewed_candidate_non_regression"
    )
    assert review_call_count["count"] == 4
    assert len(regenerate_prompts) == 3
    assert "Revision feedback from the previous VLM review" in regenerate_prompts[0]
    assert "Visible title appears inside the image." in regenerate_prompts[0]
    assert "One final failure-mode label is still undersized." in regenerate_prompts[2]
    updated_spec = updated_payload["codex_managed_image_figures"][0]
    assert updated_spec["generation_status"] == "generated"
    assert "review_feedback" not in updated_spec
    status_payload = json.loads(
        prior_paths["codex_method_figure_status_path"].read_text(encoding="utf-8")
    )
    assert status_payload["candidate_selection"]["selected_attempt_index"] == 4
    assert status_payload["review_retry_initial_attempts"] == 1
    assert status_payload["review_retry_max_repair_attempts"] == 3
    assert status_payload["review_retry_max_total_attempts"] == 4
    assert status_payload["review_retry_attempt_count"] == 4
    assert status_payload["review_retry_exhausted"] is False
    assert status_payload["quality_gate_passed"] is True


def test_non_method_managed_image_retry_restores_best_candidate_after_regression_and_failure(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS",
        3,
        raising=False,
    )
    project_dir = tmp_path / "managed_image_non_regression"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir / "inputs" / "method_prompt.txt",
        "codex_method_figure_output_path": stage_dir / "render" / "method_output.json",
        "codex_method_figure_status_path": stage_dir / "render" / "method_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "allowed_locations": ["introduction"],
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Show the limitations of existing approaches.",
        "claim_ids": ["claim_intro_1"],
        "asset_generation_backend": "direct_image_generation",
        "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
    }
    paper_payload = {"codex_managed_image_figures": [prior_spec]}
    prior_paths = plotting_module._codex_managed_image_figure_paths(paths, prior_spec)
    Image.new("RGB", (1000, 600), color=(210, 50, 50)).save(
        prior_paths["main_method_figure_png_path"],
        format="PNG",
    )

    review_responses = [
        {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "blocked",
            "approved": False,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": ["One label remains too small."],
            "revision_actions": ["Increase that label without changing the composition."],
            "preserve_strengths": ["Task-specific old-method limitation is clear."],
            "quality_scores": {
                "scientific_grounding": 5,
                "visual_argument": 4,
                "information_density": 4,
                "visual_hierarchy": 4,
                "placement_readability": 3,
            },
            "overall_score": 4,
            "caption_match": "aligned",
            "aaai_readability": "marginal",
        },
        {
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "review_status": "blocked",
            "approved": False,
            "retryable": True,
            "review_basis": ["vlm_method_figure_review"],
            "problems": ["The revision became generic and sparse."],
            "revision_actions": ["Restore the task-specific scientific objects."],
            "preserve_strengths": [],
            "quality_scores": {
                "scientific_grounding": 2,
                "visual_argument": 2,
                "information_density": 1,
                "visual_hierarchy": 2,
                "placement_readability": 3,
            },
            "overall_score": 2,
            "caption_match": "partial",
            "aaai_readability": "marginal",
        },
    ]
    review_call_count = {"count": 0}

    def _fake_vlm_review(**kwargs):
        index = review_call_count["count"]
        review_call_count["count"] += 1
        return dict(review_responses[index])

    invocation_flags = []
    invocation_count = {"count": 0}

    def _fake_invoke_once(*, paths, paper_figure_data_payload, spec):
        del paper_figure_data_payload
        invocation_count["count"] += 1
        invocation_flags.append(
            bool(spec.get("_preserve_existing_candidate_on_backend_failure", False))
        )
        spec_paths = plotting_module._codex_managed_image_figure_paths(paths, spec)
        if invocation_count["count"] == 1:
            Image.new("RGB", (1000, 600), color=(50, 80, 210)).save(
                spec_paths["main_method_figure_png_path"],
                format="PNG",
            )
            spec_paths["codex_method_figure_prompt_path"].write_text(
                "regressed retry prompt",
                encoding="utf-8",
            )
            result = {
                "schema_version": "paper_stage_v2_codex_managed_image_figure_attempt_v1",
                "figure_id": "prior_method_limitations",
                "success": True,
                "reason": "codex_managed_image_figure_generated",
                "asset_generation_backend": "direct_image_generation",
                "svg_path": "",
                "png_path": "figures/prior_method_limitations.png",
                "output_payload": {
                    "schema_version": "paper_stage_v2_method_figure_image_output_v1",
                    "figure_id": "prior_method_limitations",
                    "title": "Limitations of Prior Methods",
                    "alt_text": "Regressed candidate.",
                    "visual_summary": "A generic retry.",
                },
            }
        else:
            result = {
                "schema_version": "paper_stage_v2_codex_managed_image_figure_attempt_v1",
                "figure_id": "prior_method_limitations",
                "success": False,
                "reason": "method_figure_image_async_task_failed:generate_image_failed",
                "asset_generation_backend": "direct_image_generation",
                "svg_path": "",
                "png_path": "",
            }
        spec_paths["codex_method_figure_status_path"].write_text(
            json.dumps(result),
            encoding="utf-8",
        )
        return result

    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        _fake_vlm_review,
    )
    monkeypatch.setattr(
        plotting_module,
        "_invoke_codex_managed_image_figure_once",
        _fake_invoke_once,
    )

    updated_payload, review_payload, results, attempts = (
        plotting_module._run_non_method_codex_managed_image_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_payload,
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[
                {
                    "figure_id": "prior_method_limitations",
                    "success": True,
                    "reason": "codex_managed_image_figure_generated",
                    "asset_generation_backend": "direct_image_generation",
                    "png_path": "figures/prior_method_limitations.png",
                }
            ],
        )
    )

    assert review_call_count["count"] == 2
    assert invocation_flags == [True, True]
    assert len(attempts) == 3
    assert attempts[0]["selected_for_output"] is True
    assert attempts[1]["selected_for_output"] is False
    assert attempts[2]["selected_for_output"] is False
    assert attempts[2]["codex_success"] is False
    assert results[0]["selected_attempt_index"] == 1
    assert review_payload["figure_reviews"][0]["problems"] == [
        "One label remains too small."
    ]
    selected_spec = updated_payload["codex_managed_image_figures"][0]
    assert selected_spec["generation_status"] == "generated"
    assert selected_spec["review_feedback"]["attempt_index"] == 1
    with Image.open(prior_paths["main_method_figure_png_path"]) as restored:
        assert restored.convert("RGB").getpixel((10, 10)) == (210, 50, 50)
    status_payload = json.loads(
        prior_paths["codex_method_figure_status_path"].read_text(encoding="utf-8")
    )
    assert status_payload["candidate_selection"]["selected_attempt_index"] == 1
    assert status_payload["quality_gate_passed"] is False


def test_managed_image_prior_limitations_vlm_skipped_generated_asset_blocks_qa(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "managed_image_vlm_skipped"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir
        / "inputs"
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": stage_dir
        / "render"
        / "codex_method_figure_output.json",
        "codex_method_figure_status_path": stage_dir
        / "render"
        / "codex_method_figure_status.json",
        "main_method_figure_png_path": project_dir / "figures" / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir / "figures" / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "allowed_locations": ["introduction"],
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
        "claim_ids": ["claim_intro_1"],
        "asset_generation_backend": "direct_image_generation",
        "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
    }
    prior_paths = plotting_module._codex_managed_image_figure_paths(
        paths,
        prior_spec,
    )
    Image.new("RGB", (1000, 600), color=(248, 242, 231)).save(
        prior_paths["main_method_figure_png_path"],
        format="PNG",
    )
    prior_paths["codex_method_figure_status_path"].write_text(
        json.dumps(
            {
                "figure_id": "prior_method_limitations",
                "success": True,
                "reason": "codex_managed_image_figure_generated",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL",
        "",
        raising=False,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED",
        False,
        raising=False,
    )

    paper_figure_data_payload = {"codex_managed_image_figures": [prior_spec]}
    review_payload, attempts = (
        plotting_module._apply_non_method_codex_managed_image_vlm_reviews(
            paths=paths,
            paper_figure_data_payload=paper_figure_data_payload,
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[
                {
                    "figure_id": "prior_method_limitations",
                    "success": True,
                    "reason": "codex_managed_image_figure_generated",
                    "asset_generation_backend": "direct_image_generation",
                    "png_path": "figures/prior_method_limitations.png",
                }
            ],
        )
    )

    prior_review = review_payload["figure_reviews"][0]
    assert prior_review["review_status"] == "blocked"
    assert attempts[0]["vlm_review"]["review_status"] == "blocked"
    assert attempts[0]["vlm_review"]["skipped_vlm_review"]["review_status"] == (
        "skipped"
    )
    cards_payload = plotting_module._build_figure_cards_payload(
        project_dir=project_dir,
        paper_figure_data_payload=paper_figure_data_payload,
        figure_manifest_payload={
            "render_log": [
                {
                    "mode": "codex_managed",
                    "figure_id": "prior_method_limitations",
                    "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
                    "asset_generation_backend": "direct_image_generation",
                }
            ]
        },
        figure_review_payload=review_payload,
    )
    qa_payload = plotting_module._build_artifact_visual_qa_payload(
        paper_figure_data_payload=paper_figure_data_payload,
        figure_review_payload=review_payload,
        figure_cards_manifest_payload=cards_payload,
    )
    assert qa_payload["qa_gate_blocking_ids"] == ["prior_method_limitations"]


def test_managed_image_prior_limitations_transient_vlm_backend_remains_qa_blocking(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_VISUAL_GATE_MODE",
        "strict",
        raising=False,
    )
    project_dir = tmp_path / "managed_image_vlm_transient_deferred"
    stage_dir = project_dir / "paper_stage_v2"
    paths = {
        "project_dir": project_dir,
        "inputs_dir": stage_dir / "inputs",
        "render_dir": stage_dir / "render",
        "figures_dir": project_dir / "figures",
        "codex_method_figure_prompt_path": stage_dir
        / "inputs"
        / "codex_method_figure_prompt.txt",
        "codex_method_figure_output_path": stage_dir
        / "render"
        / "codex_method_figure_output.json",
        "codex_method_figure_status_path": stage_dir
        / "render"
        / "codex_method_figure_status.json",
        "paper_figure_data_path": project_dir / "paper_figure_data.json",
        "main_method_figure_png_path": project_dir
        / "figures"
        / "main_method_overview.png",
        "main_method_figure_svg_path": project_dir
        / "figures"
        / "main_method_overview.svg",
    }
    for directory_key in ("inputs_dir", "render_dir", "figures_dir"):
        Path(paths[directory_key]).mkdir(parents=True, exist_ok=True)
    prior_spec = {
        "figure_id": "prior_method_limitations",
        "filename_png": "prior_method_limitations.png",
        "filename_svg": "prior_method_limitations.svg",
        "role": "main",
        "section_key": "introduction",
        "allowed_locations": ["introduction"],
        "prompt_kind": "prior_method_limitations",
        "title": "Limitations of Prior Methods",
        "caption_intent": "Motivate limitations of prior methods.",
        "claim_ids": ["claim_intro_1"],
        "asset_generation_backend": "direct_image_generation",
        "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
    }
    paper_figure_data_payload = {"codex_managed_image_figures": [prior_spec]}
    prior_paths = plotting_module._codex_managed_image_figure_paths(
        paths,
        prior_spec,
    )
    Image.new("RGB", (1024, 1024), color=(255, 255, 255)).save(
        prior_paths["main_method_figure_png_path"],
        format="PNG",
    )
    prior_paths["codex_method_figure_status_path"].write_text(
        json.dumps(
            {
                "figure_id": "prior_method_limitations",
                "success": True,
                "reason": "codex_managed_image_figure_generated",
            }
        ),
        encoding="utf-8",
    )

    def _transient_backend_vlm_review(**kwargs):
        problem = (
            "method_figure_vlm_review_exception:HTTPError: "
            "502 Server Error: Bad Gateway for url: https://example.invalid/v1/chat/completions"
        )
        return {
            "schema_version": "paper_stage_v2_method_figure_vlm_review_v1",
            "attempted": True,
            "figure_id": "prior_method_limitations",
            "model": "gpt-5.5",
            "required": True,
            "retryable": True,
            "review_status": "blocked",
            "approved": False,
            "review_basis": ["vlm_method_figure_review", problem],
            "problems": [problem],
            "revision_actions": [
                "Retry the required vision review after the transient reviewer/backend failure."
            ],
            "vlm_retry_attempt_count": 3,
            "vlm_retry_max_attempts": 3,
            "vlm_retry_attempts": [
                {
                    "attempt_index": 1,
                    "status": "exception",
                    "retryable": True,
                    "problem": problem,
                },
                {
                    "attempt_index": 2,
                    "status": "exception",
                    "retryable": True,
                    "problem": problem,
                },
                {
                    "attempt_index": 3,
                    "status": "exception",
                    "retryable": True,
                    "problem": problem,
                },
            ],
            "vlm_retry_exhausted": True,
            "vlm_candidate_schedule_exhausted": True,
            "vlm_transient_candidate_exhausted": True,
            "terminal_failure_scope": "candidate_transient",
        }

    monkeypatch.setattr(
        plotting_module,
        "_run_method_figure_vlm_review",
        _transient_backend_vlm_review,
    )

    _, review_payload, results, attempts = (
        plotting_module._run_non_method_codex_managed_image_review_retry_loop(
            paths=paths,
            paper_figure_data_payload=paper_figure_data_payload,
            figure_review_payload={
                "figure_reviews": [
                    {
                        "figure_id": "prior_method_limitations",
                        "review_status": "approved_main_codex_asset",
                        "review_mode": "codex_asset",
                        "review_basis": ["codex_generation_attempt", "asset_presence"],
                        "claim_ids": ["claim_intro_1"],
                    }
                ]
            },
            managed_image_results=[
                {
                    "figure_id": "prior_method_limitations",
                    "success": True,
                    "reason": "codex_managed_image_figure_generated",
                    "asset_generation_backend": "direct_image_generation",
                    "png_path": "figures/prior_method_limitations.png",
                }
            ],
        )
    )

    prior_review = review_payload["figure_reviews"][0]
    status_payload = json.loads(
        prior_paths["codex_method_figure_status_path"].read_text(encoding="utf-8")
    )
    assert len(results) == 1
    assert len(attempts) == 1
    assert prior_review["review_status"] == "blocked"
    assert prior_review["review_mode"] == "codex_asset_vlm_deferred"
    assert prior_review["vlm_review_deferred"] is True
    assert prior_review["vlm_review"]["review_status"] == (
        "blocked_deferred_transient_backend_failure"
    )
    assert prior_review["supports_claim"] is False
    assert prior_review["problems"]
    assert "method_figure_vlm_review_exception:HTTPError: 502" in prior_review["problems"][0]
    assert status_payload["review_blocked"] is True
    assert status_payload["vlm_review"]["deferred"] is True

    cards_payload = plotting_module._build_figure_cards_payload(
        project_dir=project_dir,
        paper_figure_data_payload=paper_figure_data_payload,
        figure_manifest_payload={
            "render_log": [
                {
                    "mode": "codex_managed",
                    "figure_id": "prior_method_limitations",
                    "asset_paths": {"png_path": "figures/prior_method_limitations.png"},
                    "asset_generation_backend": "direct_image_generation",
                }
            ]
        },
        figure_review_payload=review_payload,
    )
    qa_payload = plotting_module._build_artifact_visual_qa_payload(
        paper_figure_data_payload=paper_figure_data_payload,
        figure_review_payload=review_payload,
        figure_cards_manifest_payload=cards_payload,
    )
    assert qa_payload["qa_gate_blocking_ids"] == ["prior_method_limitations"]
    assert "prior_method_limitations" not in qa_payload["approved_main_figure_ids"]


def test_render_default_package_figures_normalizes_dotted_table_columns(tmp_path):
    project_dir = tmp_path / "plot_pkg_dotted_table_columns"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Dotted Table Columns",
        "domain": "generic_ai4s",
        "main_figure_specs": [],
        "main_table_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "plot_kind": "table",
                "style": "table_text_card",
                "role": "main",
                "section_key": "experiments",
                "title": "Key result table",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["ablation_metric_1"],
                "caption_intent": "Summarize the main cohorts in a compact table.",
                "render_contract": {
                    "columns": ["payload.metric_name", "value", "limitations"],
                },
            }
        ],
        "appendix_table_specs": [
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "plot_kind": "table",
                "style": "table_text_card",
                "role": "appendix",
                "section_key": "appendix",
                "title": "Reproducibility snapshot",
                "claim_ids": [],
                "source_evidence_ids": ["stage_summary_1"],
                "caption_intent": "Summarize reproducibility metadata.",
                "render_contract": {
                    "columns": [
                        "payload.stage_name",
                        "payload.final_status",
                        "payload.artifact_paths.metrics_json",
                    ],
                },
            }
        ],
        "appendix_figure_specs": [],
        "result_table_rows": [
            {
                "cohort": "Primary evaluation panel",
                "baseline": "0.6632",
                "model": "0.6727",
                "delta": "+0.0095",
                "metric_name": "score_mean_delta",
                "evidence_id": "ablation_metric_1",
            }
        ],
        "appendix_repro_rows": [
            {
                "field": "stage evidence path",
                "value": "Stage 1 -> Stage 2 -> Stage 3",
                "evidence": "stage summaries",
            }
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)

    assert manifest.blocked_figures == []
    key_csv_text = (project_dir / "figures" / "key_result_table.csv").read_text(
        encoding="utf-8"
    )
    appendix_csv_text = (
        project_dir / "figures" / "appendix_repro_table.csv"
    ).read_text(encoding="utf-8")
    assert "Cohort,Baseline,Model,Delta" in key_csv_text
    assert "Primary evaluation panel,0.6632,0.6727,+0.0095" in key_csv_text
    assert "--,--,--" not in key_csv_text
    assert "Field,Value,Evidence" in appendix_csv_text
    assert "Stage evidence path,Stage 1 -> Stage 2 -> Stage 3,stage summaries" in appendix_csv_text
    assert "Payload.stage name" not in appendix_csv_text


def test_render_default_package_figures_accepts_plot_kind_without_style(tmp_path):
    project_dir = tmp_path / "plot_pkg_plot_kind_only"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Plot Kind Only",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "plot_kind": "table",
                "role": "main",
                "section_key": "experiments",
                "title": "Main result table",
                "caption_stub": "Main table.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Summarize the main cohorts in a compact table.",
                "render_contract": {
                    "plot_kind": "table",
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ],
        "appendix_figure_specs": [],
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.4523",
                "model": "0.4511",
                "delta": "-0.0011",
            }
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )

    assert manifest.main_figure_names == ["key_result_table.png"]
    assert (project_dir / "figures" / "key_result_table.png").exists()
    assert (project_dir / "figures" / "key_result_table.tex").exists()
    assert manifest_payload["render_log"][0]["plot_kind"] == "table"
    assert manifest_payload["render_log"][0]["style"] == "table_text_card"


def test_render_default_package_figures_applies_enhanced_table_schema_to_sidecars(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_enhanced_table_schema"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Enhanced Table Schema",
        "domain": "protein_structure",
        "main_figure_specs": [],
        "appendix_figure_specs": [
            {
                "figure_id": "appendix_repro_table",
                "filename": "appendix_repro_table.png",
                "plot_kind": "table",
                "role": "appendix",
                "section_key": "appendix",
                "title": "Reproducibility appendix table",
                "caption_stub": "Appendix table.",
                "claim_ids": ["claim_appendix_1"],
                "source_evidence_ids": ["appendix_metric_1"],
                "caption_intent": "Summarize appendix reproducibility rows.",
                "render_contract": {
                    "plot_kind": "table",
                    "columns": ["field", "value", "value_std", "delta", "evidence"],
                    "sort_by": [
                        {"column": "delta", "direction": "desc", "numeric": True}
                    ],
                    "best_value_policy": {"delta": "max"},
                    "footnotes": [
                        "Rows are sorted by descending delta.",
                        "Uncertainty values show one standard deviation.",
                    ],
                    "appendix_longtable": True,
                    "uncertainty_columns": {"value": "value_std"},
                },
            }
        ],
        "appendix_repro_rows": [
            {
                "field": "control_run",
                "value": "0.74",
                "value_std": "0.05",
                "delta": "+0.02",
                "evidence": "runtime_fingerprint_json + model_snapshot=75a3841ee059df2bf4d56688166c8fb459ddd97a",
            },
            {
                "field": "best_run",
                "value": "0.91",
                "value_std": "0.03",
                "delta": "+0.12",
                "evidence": "selected slice",
            },
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    render_default_package_figures(project_dir)

    latex_text = (project_dir / "figures" / "appendix_repro_table.tex").read_text(
        encoding="utf-8"
    )
    csv_text = (project_dir / "figures" / "appendix_repro_table.csv").read_text(
        encoding="utf-8"
    )

    assert r"\begin{longtable}" in latex_text
    assert latex_text.index("Best run") < latex_text.index("Control run")
    assert r"0.91 $\pm$ 0.03" in latex_text
    assert r"\textbf{+0.12}" in latex_text
    assert r"\path{runtime_fingerprint_json}" in latex_text
    assert r"\path{model_snapshot=75a3841ee059df2bf4d56688166c8fb459ddd97a}" in latex_text
    assert "Value std" not in latex_text
    assert r"\textit{Notes.}" in latex_text
    assert "Rows are sorted by descending delta." in latex_text
    assert "Field,Value,Value std,Delta,Evidence" in csv_text
    assert csv_text.splitlines()[1].startswith("Best run,0.91,0.03,+0.12,selected slice")


def test_prepare_table_preview_context_merges_uncertainty_and_marks_best_cells():
    payload = {
        "rows": [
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
        ],
        "sort_by": [{"column": "delta", "direction": "desc", "numeric": True}],
        "best_value_policy": {"delta": "max"},
        "uncertainty_columns": {"value": "value_std"},
        "footnotes": ["Sorted by descending delta."],
    }

    context = _prepare_table_preview_context(
        figure_name="appendix_repro_table.png",
        payload=payload,
        columns=["field", "value", "value_std", "delta", "evidence"],
    )

    assert context["display_columns"] == ["field", "value", "delta", "evidence"]
    assert context["preview_rows"][0] == [
        "Best run",
        "0.91 ± 0.03",
        "+0.12",
        "selected slice",
    ]
    assert context["best_mask"][0] == [False, False, True, False]
    assert context["uncertainty_mask"] == [False, True, False, False]
    assert context["footnotes"] == ["Sorted by descending delta."]


def test_render_default_package_figures_blocks_table_when_sidecars_are_missing(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "plot_pkg_missing_table_sidecars"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Missing Table Sidecars",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "style": "table_text_card",
                "role": "main",
                "section_key": "experiments",
                "title": "Main result table",
                "caption_stub": "Main table.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Summarize the main cohorts in a compact table.",
                "render_contract": {
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ],
        "appendix_figure_specs": [],
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.4523",
                "model": "0.4511",
                "delta": "-0.0011",
            }
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    def _skip_sidecar_write(*, output_path, rows, columns, **kwargs):
        del output_path
        del rows
        del columns
        del kwargs
        return None

    monkeypatch.setattr(renderer_module, "write_table_sidecar_assets", _skip_sidecar_write)

    manifest = render_default_package_figures(project_dir)

    assert manifest.main_figure_names == []
    assert any(
        blocked.figure_id == "main_result_table"
        and "rendered table sidecar is missing" in blocked.reason.lower()
        for blocked in manifest.blocked_figures
    )
    assert not (project_dir / "figures" / "key_result_table.tex").exists()
    assert not (project_dir / "figures" / "key_result_table.csv").exists()


def test_render_default_package_figures_keeps_training_curve_when_claim_evidence_ids_do_not_overlap(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_training_curve_fallback"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Training Curve Fallback",
        "domain": "protein_structure",
        "main_figure_specs": [],
        "appendix_figure_specs": [
            {
                "figure_id": "appendix_training_loss",
                "filename": "appendix_training_loss.png",
                "style": "line_loss_with_inset",
                "role": "appendix",
                "section_key": "appendix",
                "title": "Training-loss trend across exported checkpoints",
                "caption_stub": "Appendix training trend.",
                "claim_ids": ["claim_appendix_2"],
                "source_evidence_ids": ["paired_metric_1", "ablation_metric_1"],
                "caption_intent": "Provide appendix-only stage-loss context.",
            }
        ],
        "training_curve_rows": [
            {
                "step": 0,
                "label": "stage1 basic validation",
                "stage_name": "stage1_basic_validation",
                "loss": 1.30,
                "metric_name": "train_loss",
                "unit": "loss",
                "evidence_id": "stage_metric_1",
            },
            {
                "step": 1,
                "label": "stage2 real dataset validation",
                "stage_name": "stage2_real_dataset_validation",
                "loss": 1.05,
                "metric_name": "train_loss",
                "unit": "loss",
                "evidence_id": "stage_metric_2",
            },
            {
                "step": 2,
                "label": "final",
                "stage_name": "final",
                "loss": 0.79,
                "metric_name": "train_loss",
                "unit": "loss",
            },
        ],
    }

    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert manifest.appendix_figure_names == ["appendix_training_loss.png"]
    assert manifest.blocked_figures == []
    assert (project_dir / "figures" / "appendix_training_loss.png").exists()
    assert any(
        row["figure_id"] == "appendix_training_loss"
        and row["review_status"] == "approved_appendix_heuristic"
        for row in figure_review["figure_reviews"]
    )


def test_render_default_package_figures_accepts_paired_metric_filtered_main_bundle(tmp_path):
    project_dir = tmp_path / "plot_pkg_paired_metric_bundle"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Latest Package Bundle",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model TM-score comparison",
                "caption_stub": "Main comparison.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": [
                    "paired_metric_1",
                    "paired_metric_2",
                    "paired_metric_3",
                ],
                "caption_intent": "Summarize the main matched TM comparison.",
            },
            {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "style": "bar_grouped_hatch",
                "role": "main",
                "section_key": "experiments",
                "title": "Controlled ablation effect summary",
                "caption_stub": "Main ablation.",
                "claim_ids": ["claim_support_1"],
                "source_evidence_ids": ["ablation_metric_1", "ablation_metric_2"],
                "caption_intent": "Summarize the ablation comparison.",
                "render_contract": {
                    "required_components": [
                        "local_memory_pair_bias_branch",
                        "multiscale_window_bank",
                    ]
                },
            },
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "style": "table_text_card",
                "role": "main",
                "section_key": "experiments",
                "title": "Main result table",
                "caption_stub": "Main table.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": [
                    "paired_metric_1",
                    "paired_metric_2",
                    "paired_metric_3",
                ],
                "caption_intent": "Summarize the same TM cohorts in table form.",
                "render_contract": {
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            },
        ],
        "appendix_figure_specs": [],
        "variant_metric_rows": [
            {
                "label": "combined panel: local memory",
                "metric_name": "ca_rmsd_mean",
                "baseline_value": 5.5915,
                "model_value": 5.5945,
                "delta": 0.0030,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
                "evidence_id": "final_metric_1",
            },
            {
                "label": "casp14 panel: local memory",
                "metric_name": "tm_score_mean",
                "baseline_value": 0.4523,
                "model_value": 0.4511,
                "delta": -0.0011,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "paired_metric_1",
            },
            {
                "label": "combined panel: local memory",
                "metric_name": "tm_score_mean",
                "baseline_value": 0.5577,
                "model_value": 0.5619,
                "delta": 0.0042,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "paired_metric_2",
            },
            {
                "label": "primary panel: local memory",
                "metric_name": "tm_score_mean",
                "baseline_value": 0.6632,
                "model_value": 0.6727,
                "delta": 0.0095,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "paired_metric_3",
            },
        ],
        "ablation_effect_rows": [
            {
                "label": "local memory pair bias branch",
                "component": "local_memory_pair_bias_branch",
                "metric_name": "baseline_ca_rmsd_mean",
                "value": 4.4803,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
                "evidence_id": "ablation_metric_1",
            },
            {
                "label": "multiscale window bank",
                "component": "multiscale_window_bank",
                "metric_name": "baseline_ca_rmsd_mean",
                "value": 4.5135,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
                "evidence_id": "ablation_metric_2",
            },
        ],
        "result_table_rows": [
            {
                "cohort": "casp14 panel: local memory",
                "baseline": "0.4523",
                "model": "0.4511",
                "delta": "-0.0011",
                "metric_name": "tm_score_mean",
                "evidence_id": "paired_metric_1",
            },
            {
                "cohort": "combined panel: local memory",
                "baseline": "0.5577",
                "model": "0.5619",
                "delta": "+0.0042",
                "metric_name": "tm_score_mean",
                "evidence_id": "paired_metric_2",
            },
            {
                "cohort": "primary panel: local memory",
                "baseline": "0.6632",
                "model": "0.6727",
                "delta": "+0.0095",
                "metric_name": "tm_score_mean",
                "evidence_id": "paired_metric_3",
            },
        ],
        "training_curve_rows": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )

    assert manifest.main_figure_names == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert manifest_payload["blocked_figures"] == []
    for filename in manifest.main_figure_names:
        assert (project_dir / "figures" / filename).exists()


def test_render_default_package_figures_uses_horizontal_delta_for_long_ablation_labels(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "plot_pkg_horizontal_ablation"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Horizontal Ablation",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_ablation_effects",
                "filename": "main_ablation_effects.png",
                "plot_kind": "grouped_bar",
                "style": "bar_horizontal_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Controlled ablation delta summary",
                "caption_stub": "Main ablation.",
                "claim_ids": ["claim_support_1"],
                "source_evidence_ids": [
                    "ablation_local_memory_pair_bias_branch",
                    "ablation_multiscale_window_bank",
                ],
                "caption_intent": "Summarize signed controlled ablation effects.",
                "render_contract": {
                    "required_components": [
                        "local_memory_pair_bias_branch",
                        "multiscale_window_bank",
                    ]
                },
            }
        ],
        "appendix_figure_specs": [],
        "ablation_effect_rows": [
            {
                "label": "local memory pair bias branch (primary)",
                "component": "local_memory_pair_bias_branch",
                "cohort": "primary",
                "comparison": "esmfold_backbone_only vs single_scale_reference",
                "metric_name": "tm_score_mean_delta",
                "value": 0.00951933862516885,
                "delta": 0.00951933862516885,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "ablation_local_memory_pair_bias_branch",
            },
            {
                "label": "multiscale window bank (primary)",
                "component": "multiscale_window_bank",
                "cohort": "primary",
                "comparison": "single_scale_reference vs multiscale_exploration",
                "metric_name": "retrieval_tm_score_mean_delta",
                "value": -0.004119438555269417,
                "delta": -0.004119438555269417,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "ablation_multiscale_window_bank",
            },
            {
                "label": "local memory pair bias branch (CASP14)",
                "component": "local_memory_pair_bias_branch",
                "cohort": "CASP14",
                "comparison": "esmfold_backbone_only vs single_scale_reference",
                "metric_name": "tm_score_mean_delta",
                "value": -0.001138397165441507,
                "delta": -0.001138397165441507,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "ablation_local_memory_pair_bias_branch",
            },
            {
                "label": "multiscale window bank (CASP14)",
                "component": "multiscale_window_bank",
                "cohort": "CASP14",
                "comparison": "single_scale_reference vs multiscale_exploration",
                "metric_name": "retrieval_tm_score_mean_delta",
                "value": 0.0010257006420384962,
                "delta": 0.0010257006420384962,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "ablation_multiscale_window_bank",
            },
            {
                "label": "local memory pair bias branch (combined)",
                "component": "local_memory_pair_bias_branch",
                "cohort": "combined",
                "comparison": "esmfold_backbone_only vs single_scale_reference",
                "metric_name": "tm_score_mean_delta",
                "value": 0.004190470729863671,
                "delta": 0.004190470729863671,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "ablation_local_memory_pair_bias_branch",
            },
            {
                "label": "multiscale window bank (combined)",
                "component": "multiscale_window_bank",
                "cohort": "combined",
                "comparison": "single_scale_reference vs multiscale_exploration",
                "metric_name": "retrieval_tm_score_mean_delta",
                "value": -0.0015468689566154335,
                "delta": -0.0015468689566154335,
                "unit": "score",
                "objective_direction": "higher_is_better",
                "evidence_id": "ablation_multiscale_window_bank",
            },
        ],
        "variant_metric_rows": [],
        "training_curve_rows": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    monkeypatch.setattr(renderer_module, "_HAS_MATPLOTLIB", False)
    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert manifest.main_figure_names == ["main_ablation_effects.png"]
    assert manifest.blocked_figures == []
    render_log = manifest_payload["render_log"][0]
    assert render_log["figure_id"] == "main_ablation_effects"
    assert render_log["plot_kind"] == "grouped_bar"
    assert render_log["style"] == "bar_horizontal_delta"
    review_row = figure_review["figure_reviews"][0]
    assert review_row["review_status"] == "approved_main_heuristic"
    assert review_row["axis_readability"] == "clear"
    output_path = project_dir / "figures" / "main_ablation_effects.png"
    assert output_path.exists()
    assert output_path.stat().st_size > 0
    with Image.open(output_path) as image:
        width, height = image.size
        assert width > height
        assert image.size != (1280, 720)
        assert width / height < 1.45
        title_band = image.crop((0, 0, width, max(1, int(height * 0.06)))).convert("RGB")
        title_band_dark_pixels = sum(
            1
            for red, green, blue in title_band.getdata()
            if min(red, green, blue) < 245
        )
        assert title_band_dark_pixels / max(1, title_band.width * title_band.height) < 0.01
        plot_band = image.crop(
            (
                int(width * 0.30),
                int(height * 0.07),
                int(width * 0.95),
                int(height * 0.88),
            )
        ).convert("RGB")
        plot_band_dark_pixels = sum(
            1
            for red, green, blue in plot_band.getdata()
            if min(red, green, blue) < 245
        )
        assert plot_band_dark_pixels / max(1, plot_band.width * plot_band.height) > 0.03


def test_build_default_figure_specs_filters_mixed_units_to_consistent_group():
    bundle = {
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model metric comparison",
                "caption_stub": "Main comparison.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": [],
                "caption_intent": "Summarize the main matched baseline comparison.",
                "render_contract": {
                    "metric_semantics": {
                        "preferred_metric_tokens": ["tm"],
                    }
                },
            }
        ],
        "appendix_figure_specs": [],
        "variant_metric_rows": [
            {
                "label": "TM-score",
                "metric_name": "tm_score_delta_mean",
                "baseline_value": 0.52,
                "model_value": 0.61,
                "delta": 0.09,
                "unit": "score",
            },
            {
                "label": "RMSD",
                "metric_name": "rmsd_mean",
                "baseline_value": 0.81,
                "model_value": 0.63,
                "delta": -0.18,
                "unit": "angstrom",
            },
        ],
        "ablation_effect_rows": [],
        "training_curve_rows": [],
    }

    specs = build_default_figure_specs(bundle)
    assert len(specs) == 1
    spec = specs[0]
    assert spec.figure_id == "main_tm_delta_comparison"
    assert [row["metric_name"] for row in spec.payload["rows"]] == [
        "tm_score_delta_mean"
    ]


def test_build_default_figure_specs_does_not_prefer_tm_without_explicit_metric_semantics():
    bundle = {
        "main_figure_specs": [
            {
                "figure_id": "main_metric_delta_comparison",
                "filename": "main_metric_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model metric comparison",
                "caption_stub": "Main comparison.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": [],
                "caption_intent": "Summarize the main matched baseline comparison.",
            }
        ],
        "appendix_figure_specs": [],
        "variant_metric_rows": [
            {
                "label": "TM-score",
                "metric_name": "tm_score_delta_mean",
                "baseline_value": 0.52,
                "model_value": 0.61,
                "delta": 0.09,
                "unit": "score",
            },
            {
                "label": "Accuracy",
                "metric_name": "accuracy_mean",
                "baseline_value": 0.73,
                "model_value": 0.78,
                "delta": 0.05,
                "unit": "fraction",
            },
            {
                "label": "F1",
                "metric_name": "f1_mean",
                "baseline_value": 0.71,
                "model_value": 0.75,
                "delta": 0.04,
                "unit": "fraction",
            },
        ],
        "ablation_effect_rows": [],
        "training_curve_rows": [],
    }

    specs = build_default_figure_specs(bundle)

    assert len(specs) == 1
    assert specs[0].figure_id == "main_metric_delta_comparison"
    assert specs[0].filename == "main_metric_delta_comparison.png"
    assert "tm" not in specs[0].figure_id.lower()
    assert "tm" not in specs[0].filename.lower()
    selected_metrics = [row["metric_name"] for row in specs[0].payload["rows"]]
    assert selected_metrics == ["accuracy_mean", "f1_mean"]
    assert "tm_score_delta_mean" not in selected_metrics


def test_humanize_metric_label_does_not_default_to_protein_structure_terms():
    assert _humanize_metric_label("tm_score") == "Tm score"
    assert _humanize_metric_label("rmsd_mean") == "Rmsd mean"
    assert _humanize_metric_label("auc") == "AUC"

    assert _humanize_metric_label(
        "tm_score",
        {"tm_score": "TM-score"},
    ) == "TM-score"
    assert _humanize_metric_label(
        "rmsd_mean",
        {"rmsd_mean": "RMSD"},
    ) == "RMSD"


def test_render_default_package_figures_blocks_requested_figure_when_rows_missing(tmp_path):
    project_dir = tmp_path / "plot_pkg_blocked"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Controlled Figure Bundle",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model metric comparison",
                "caption_stub": "Main comparison.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Summarize the main matched baseline comparison.",
            }
        ],
        "appendix_figure_specs": [
            {
                "figure_id": "appendix_training_loss",
                "filename": "appendix_training_loss.png",
                "style": "line_loss_with_inset",
                "role": "appendix",
                "section_key": "appendix",
                "title": "Training-loss trend across exported checkpoints",
                "caption_stub": "Appendix training trend.",
                "claim_ids": ["claim_appendix_1"],
                "source_evidence_ids": ["stage_metric_1"],
                "caption_intent": "Provide appendix-only stage-loss context.",
            }
        ],
        "variant_metric_rows": [
            {
                "label": "rmsd mean",
                "metric_name": "rmsd_mean",
                "baseline_value": 0.81,
                "model_value": 0.63,
                "delta": -0.18,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
                "evidence_id": "paired_metric_1",
            }
        ],
        "ablation_effect_rows": [],
        "training_curve_rows": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert manifest.main_figure_names == ["main_tm_delta_comparison.png"]
    assert manifest.appendix_figure_names == []
    assert manifest_payload["blocked_figures"] == [
        {
            "figure_id": "appendix_training_loss",
            "reason": "Planner could not build this visual artifact from the current paper_figure_data.json rows.",
        }
    ]
    assert any(
        row["figure_id"] == "appendix_training_loss"
        and row["review_status"] == "blocked"
        for row in figure_review["figure_reviews"]
    )


def test_build_default_figure_specs_keeps_single_unit_group_when_tm_not_present():
    bundle = {
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model metric comparison",
                "caption_stub": "Main comparison.",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": [],
                "caption_intent": "Summarize the main matched baseline comparison.",
            }
        ],
        "appendix_figure_specs": [],
        "variant_metric_rows": [
            {
                "label": "RMSD",
                "metric_name": "rmsd_mean",
                "baseline_value": 0.81,
                "model_value": 0.63,
                "delta": -0.18,
                "unit": "angstrom",
            },
            {
                "label": "pLDDT",
                "metric_name": "plddt_mean",
                "baseline_value": 62.0,
                "model_value": 64.0,
                "delta": 2.0,
                "unit": "score",
            },
        ],
        "ablation_effect_rows": [],
        "training_curve_rows": [],
    }

    specs = build_default_figure_specs(bundle)
    assert len(specs) == 1
    spec = specs[0]
    assert spec.figure_id == "main_tm_delta_comparison"
    assert len(spec.payload["rows"]) == 1


def test_render_figure_supports_scatter_plot_kind_with_default_style(tmp_path):
    output_dir = tmp_path / "scatter"
    spec = FigureSpec(
        figure_id="scatter_demo",
        filename="scatter_demo.png",
        style="",
        role="appendix",
        section_key="appendix",
        title="Scatter preview",
        payload={
            "rows": [
                {"x": 0.52, "y": 0.61, "label": "panel_a"},
                {"x": 0.66, "y": 0.67, "label": "panel_b"},
            ],
            "x_label": "baseline",
            "y_label": "model",
        },
        plot_kind="scatter",
    )

    output_path = render_figure(spec, output_dir)

    assert output_path.exists()
    assert output_path.name == "scatter_demo.png"


def test_render_figure_supports_heatmap_plot_kind_with_default_style(tmp_path):
    output_dir = tmp_path / "heatmap"
    spec = FigureSpec(
        figure_id="heatmap_demo",
        filename="heatmap_demo.png",
        style="",
        role="appendix",
        section_key="appendix",
        title="Heatmap preview",
        payload={
            "rows": [
                {"x": "variant_a", "y": "cohort_1", "value": 0.61},
                {"x": "variant_b", "y": "cohort_1", "value": 0.55},
                {"x": "variant_a", "y": "cohort_2", "value": 0.68},
                {"x": "variant_b", "y": "cohort_2", "value": 0.59},
            ],
            "x_label": "variant",
            "y_label": "cohort",
        },
        plot_kind="heatmap",
    )

    output_path = render_figure(spec, output_dir)

    assert output_path.exists()
    assert output_path.name == "heatmap_demo.png"


def test_render_figure_supports_calibration_plot_kind_with_default_style(tmp_path):
    output_dir = tmp_path / "calibration"
    spec = FigureSpec(
        figure_id="calibration_demo",
        filename="calibration_demo.png",
        style="",
        role="appendix",
        section_key="appendix",
        title="Calibration preview",
        payload={
            "rows": [
                {"predicted_probability": 0.1, "observed_frequency": 0.08},
                {"predicted_probability": 0.4, "observed_frequency": 0.36},
                {"predicted_probability": 0.7, "observed_frequency": 0.74},
            ],
            "x_label": "predicted probability",
            "y_label": "observed frequency",
        },
        plot_kind="calibration",
    )

    output_path = render_figure(spec, output_dir)

    assert output_path.exists()
    assert output_path.name == "calibration_demo.png"


def test_compact_axis_label_wraps_long_labels():
    assert _compact_axis_label("retrieval pair bias signal") == "Retrieval pair-bias\nsignal"
    assert _compact_axis_label("low_homology_holdout") == "Low-homology\nholdout"


def test_bar_group_step_expands_for_dense_wrapped_labels():
    labels = [
        "Retrieval pair-bias\nsignal",
        "Identity-calibrated\ngate",
        "Broad\npost-cutoff\npanel",
        "Low-homology\nholdout",
    ]
    assert _bar_group_step(labels) > 1.0


def test_format_signed_delta_preserves_small_nonzero_values():
    assert _format_signed_delta(0.000042) == "+0.00004"
    assert _format_signed_delta(-0.000042) == "-0.00004"


def test_horizontal_delta_row_label_splits_cohort_and_component():
    label = _horizontal_delta_row_label(
        {
            "cohort": "protein structures time split primar",
            "component": "local_memory_pair_bias_branch",
        }
    )

    assert label == "Primary panel\nMemory vs backbone"
    assert " | " not in label


def test_table_preview_wrapping_uses_column_weights_and_dynamic_line_counts():
    columns = ["Cohort", "Baseline", "Model", "Delta"]
    weights = _table_preview_column_weights(columns)
    widths = _table_preview_wrap_widths(columns, weights)
    cohort_text = _wrap_table_preview_text(
        "protein structures time split primary panel",
        width=widths[0],
        max_lines=2,
    )
    numeric_text = _wrap_table_preview_text("0.6632", width=widths[1], max_lines=2)

    assert weights[0] > weights[1]
    assert "\n" in cohort_text
    assert numeric_text == "0.6632"
    assert _table_preview_row_line_counts([[cohort_text, numeric_text]]) == [2]


def test_prepare_table_preview_context_merges_uncertainty_and_marks_best_cells():
    payload = {
        "rows": [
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
        ],
        "sort_by": [{"column": "delta", "direction": "desc", "numeric": True}],
        "best_value_policy": {"delta": "max"},
        "uncertainty_columns": {"value": "value_std"},
        "footnotes": ["Sorted by descending delta."],
    }

    context = _prepare_table_preview_context(
        figure_name="appendix_repro_table.png",
        payload=payload,
        columns=["field", "value", "value_std", "delta", "evidence"],
    )

    assert context["display_columns"] == ["field", "value", "delta", "evidence"]
    assert context["preview_rows"][0] == [
        "Best run",
        "0.91 ± 0.03",
        "+0.12",
        "selected slice",
    ]
    assert context["best_mask"][0] == [False, False, True, False]
    assert context["uncertainty_mask"] == [False, True, False, False]
    assert context["footnotes"] == ["Sorted by descending delta."]


def test_plot_kind_style_conflict_blocks_instead_of_silent_fallback(tmp_path):
    project_dir = tmp_path / "plot_pkg_conflict"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Conflict Bundle",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "plot_kind": "table",
                "style": "bar_grouped_hatch",
                "role": "main",
                "section_key": "experiments",
                "title": "Main result table",
                "claim_ids": ["claim_core_1"],
                "caption_intent": "Summarize the main cohorts in a compact result table.",
                "render_contract": {
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ],
        "appendix_figure_specs": [],
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.4523",
                "model": "0.4511",
                "delta": "-0.0011",
            }
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    review = json.loads((project_dir / "figure_review.json").read_text(encoding="utf-8"))

    assert manifest.main_figure_names == []
    assert any(
        blocked.figure_id == "main_result_table"
        and "conflicting plot_kind/style" in blocked.reason.lower()
        for blocked in manifest.blocked_figures
    )
    blocked_review = next(
        row for row in review["figure_reviews"] if row["figure_id"] == "main_result_table"
    )
    assert blocked_review["plot_kind"] == ""
    assert blocked_review["style"] == ""
    assert blocked_review["review_status"] == "blocked"


def test_figure_review_payload_exposes_plot_kind_and_style(tmp_path):
    project_dir = tmp_path / "plot_pkg_review_types"
    project_dir.mkdir()

    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Review Types",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "plot_kind": "table",
                "role": "main",
                "section_key": "experiments",
                "title": "Main result table",
                "claim_ids": ["claim_core_1"],
                "caption_intent": "Summarize the main cohorts in a compact result table.",
                "render_contract": {
                    "plot_kind": "table",
                    "columns": ["cohort", "baseline", "model", "delta"],
                },
            }
        ],
        "appendix_figure_specs": [],
        "result_table_rows": [
            {
                "cohort": "Low-homology holdout",
                "baseline": "0.4523",
                "model": "0.4511",
                "delta": "-0.0011",
            }
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    render_default_package_figures(project_dir)
    review = json.loads((project_dir / "figure_review.json").read_text(encoding="utf-8"))
    manifest = json.loads((project_dir / "figure_manifest.json").read_text(encoding="utf-8"))

    review_row = next(
        row for row in review["figure_reviews"] if row["figure_id"] == "main_result_table"
    )
    render_row = next(
        row for row in manifest["render_log"] if row["figure_id"] == "main_result_table"
    )

    assert review_row["plot_kind"] == "table"
    assert review_row["style"] == "table_text_card"
    assert render_row["plot_kind"] == "table"
    assert render_row["style"] == "table_text_card"


def test_invalid_scatter_payload_is_blocked():
    spec = FigureSpec(
        figure_id="scatter_invalid",
        filename="scatter_invalid.png",
        style="",
        role="appendix",
        section_key="appendix",
        title="Scatter preview",
        payload={
            "rows": [{"x": "bad", "y": "data"}],
            "x_label": "baseline",
            "y_label": "model",
        },
        plot_kind="scatter",
    )

    issues = validate_figure_spec(spec)

    assert any("at least two numeric points" in issue.lower() for issue in issues)


def test_invalid_heatmap_payload_is_blocked():
    spec = FigureSpec(
        figure_id="heatmap_invalid",
        filename="heatmap_invalid.png",
        style="",
        role="appendix",
        section_key="appendix",
        title="Heatmap preview",
        payload={
            "rows": [{"x": "variant_a", "y": "cohort_1", "value": "nan_text"}],
            "x_label": "variant",
            "y_label": "cohort",
        },
        plot_kind="heatmap",
    )

    issues = validate_figure_spec(spec)

    assert any("non-empty labeled numeric matrix" in issue.lower() for issue in issues)


def test_invalid_calibration_payload_is_blocked():
    spec = FigureSpec(
        figure_id="calibration_invalid",
        filename="calibration_invalid.png",
        style="",
        role="appendix",
        section_key="appendix",
        title="Calibration preview",
        payload={
            "rows": [
                {"predicted_probability": -0.1, "observed_frequency": 0.2},
                {"predicted_probability": 1.2, "observed_frequency": 0.4},
            ],
            "x_label": "predicted probability",
            "y_label": "observed frequency",
        },
        plot_kind="calibration",
    )

    issues = validate_figure_spec(spec)

    assert any(
        "[0, 1]" in issue or "at least two numeric probability points" in issue.lower()
        for issue in issues
    )


def test_conflicting_scatter_style_still_reports_payload_shape_issue():
    spec = FigureSpec(
        figure_id="scatter_conflict_invalid",
        filename="scatter_conflict_invalid.png",
        style="bar_paired_delta",
        role="appendix",
        section_key="appendix",
        title="Scatter preview",
        payload={
            "rows": [{"x": "bad", "y": "data"}],
            "x_label": "baseline",
            "y_label": "model",
        },
        plot_kind="scatter",
    )

    issues = validate_figure_spec(spec)

    assert any("conflicting plot_kind/style" in issue.lower() for issue in issues)
    assert any("at least two numeric points" in issue.lower() for issue in issues)


def test_conflicting_heatmap_style_still_reports_payload_shape_issue():
    spec = FigureSpec(
        figure_id="heatmap_conflict_invalid",
        filename="heatmap_conflict_invalid.png",
        style="bar_grouped_hatch",
        role="appendix",
        section_key="appendix",
        title="Heatmap preview",
        payload={
            "rows": [{"x": "variant_a", "y": "cohort_1", "value": "nan_text"}],
            "x_label": "variant",
            "y_label": "cohort",
        },
        plot_kind="heatmap",
    )

    issues = validate_figure_spec(spec)

    assert any("conflicting plot_kind/style" in issue.lower() for issue in issues)
    assert any("non-empty labeled numeric matrix" in issue.lower() for issue in issues)


def test_conflicting_calibration_style_still_reports_payload_shape_issue():
    spec = FigureSpec(
        figure_id="calibration_conflict_invalid",
        filename="calibration_conflict_invalid.png",
        style="line_loss_with_inset",
        role="appendix",
        section_key="appendix",
        title="Calibration preview",
        payload={
            "rows": [
                {"predicted_probability": -0.1, "observed_frequency": 0.2},
                {"predicted_probability": 1.2, "observed_frequency": 0.4},
            ],
            "x_label": "predicted probability",
            "y_label": "observed frequency",
        },
        plot_kind="calibration",
    )

    issues = validate_figure_spec(spec)

    assert any("conflicting plot_kind/style" in issue.lower() for issue in issues)
    assert any("at least two numeric probability points" in issue.lower() for issue in issues)


def _valid_codex_method_svg() -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="520" '
        'viewBox="0 0 900 520">'
        '<rect width="900" height="520" fill="#ffffff"/>'
        '<text x="80" y="140">Inputs</text>'
        '<text x="360" y="260">Model</text>'
        '<text x="650" y="380">Outputs</text>'
        "</svg>"
    )


def _codex_method_payload(**overrides):
    payload = {
        "schema_version": plotting_module.CODEX_METHOD_FIGURE_OUTPUT_SCHEMA_VERSION,
        "figure_id": "main_method_overview",
        "title": "Method Overview",
        "alt_text": "Method overview diagram.",
        "visual_summary": "A left-to-right methodology overview diagram.",
        "svg_content": _valid_codex_method_svg(),
    }
    payload.update(overrides)
    return payload


class _FakeMethodFigureLLMProvider:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def _resolve_target(self, model_name):
        return {"provider": "fake", "alias": model_name, "model": model_name}

    def chat(self, *_args, **_kwargs):
        self.calls += 1
        return self.responses.pop(0) if self.responses else ""


def _install_fake_method_figure_llm(monkeypatch, responses):
    fake_provider = _FakeMethodFigureLLMProvider(responses)
    monkeypatch.setattr(plotting_module, "LLMProvider", lambda: fake_provider)
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_CODEX_MODEL",
        "fake-method-model",
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_CODEX_TIMEOUT_SECONDS",
        1,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_CODEX_DRY_RUN",
        False,
    )
    return fake_provider


def test_method_figure_llm_relay_does_not_repair_empty_response(tmp_path, monkeypatch):
    fake_provider = _install_fake_method_figure_llm(monkeypatch, [""])
    output_path = tmp_path / "method_figure.json"
    parsed_output_path = tmp_path / "parsed_method_figure.json"

    result = plotting_module._invoke_method_figure_llm_relay(
        prompt_text="Return the method figure.",
        output_path=output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["execution_status"] == "failed"
    assert result["validation_error"] == "codex_method_figure_llm_empty_response"
    assert fake_provider.calls == 1
    assert result["validation_attempts"][0]["raw_response_present"] is False
    assert not output_path.exists()
    assert not parsed_output_path.exists()


def test_method_figure_llm_relay_repairs_schema_valid_svg_invalid_response(
    tmp_path,
    monkeypatch,
):
    invalid_svg_payload = _codex_method_payload(
        svg_content=(
            '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="520">'
            '<text x="80" y="140">Only one label</text>'
            "</svg>"
        )
    )
    valid_payload = _codex_method_payload()
    fake_provider = _install_fake_method_figure_llm(
        monkeypatch,
        [
            json.dumps(invalid_svg_payload),
            json.dumps(valid_payload),
        ],
    )
    output_path = tmp_path / "method_figure.json"
    parsed_output_path = tmp_path / "parsed_method_figure.json"

    result = plotting_module._invoke_method_figure_llm_relay(
        prompt_text="Return the method figure.",
        output_path=output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["execution_status"] == "completed"
    assert fake_provider.calls == 2
    assert result["validation_attempts"][0]["validation_error"] == (
        "codex_method_figure_svg_text_missing"
    )
    assert result["validation_attempts"][1]["validation_error"] == ""
    assert json.loads(output_path.read_text(encoding="utf-8"))["figure_id"] == (
        "main_method_overview"
    )


def test_method_figure_llm_relay_rejects_wrong_figure_id_without_repair(
    tmp_path,
    monkeypatch,
):
    fake_provider = _install_fake_method_figure_llm(
        monkeypatch,
        [json.dumps(_codex_method_payload(figure_id="appendix_method_overview"))],
    )
    output_path = tmp_path / "method_figure.json"
    parsed_output_path = tmp_path / "parsed_method_figure.json"

    result = plotting_module._invoke_method_figure_llm_relay(
        prompt_text="Return the method figure.",
        output_path=output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["execution_status"] == "schema_invalid"
    assert result["validation_error"] == "codex_method_figure_id_mismatch"
    assert fake_provider.calls == 1
    assert not output_path.exists()


def test_method_figure_llm_relay_preserves_conflicting_schema_version(tmp_path, monkeypatch):
    fake_provider = _install_fake_method_figure_llm(
        monkeypatch,
        [json.dumps(_codex_method_payload(schema_version="paper_stage_v2_old_schema"))],
    )
    output_path = tmp_path / "method_figure.json"
    parsed_output_path = tmp_path / "parsed_method_figure.json"

    result = plotting_module._invoke_method_figure_llm_relay(
        prompt_text="Return the method figure.",
        output_path=output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["execution_status"] == "schema_invalid"
    assert "codex_method_figure_schema_invalid" in result["validation_error"]
    assert fake_provider.calls == 1
    assert result["validation_attempts"][0]["normalization"][
        "conflicting_schema_version"
    ] is True
    assert not output_path.exists()


def test_method_figure_llm_relay_records_missing_figure_id_normalization(
    tmp_path,
    monkeypatch,
):
    payload = _codex_method_payload()
    payload.pop("figure_id")
    _install_fake_method_figure_llm(monkeypatch, [json.dumps(payload)])
    output_path = tmp_path / "method_figure.json"
    parsed_output_path = tmp_path / "parsed_method_figure.json"

    result = plotting_module._invoke_method_figure_llm_relay(
        prompt_text="Return the method figure.",
        output_path=output_path,
        parsed_output_path=parsed_output_path,
    )

    written_payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert result["execution_status"] == "completed"
    assert written_payload["figure_id"] == "main_method_overview"
    assert result["validation_attempts"][0]["normalization"][
        "normalized_missing_figure_id"
    ] is True


def test_method_figure_image_generation_payload_does_not_add_right_codes_image_field():
    payload, payload_mode = plotting_module._method_figure_image_generation_payload(
        endpoint_url="https://api.right.codes/draw/v1/images/generations",
        resolved={"model": "gpt-image-2"},
        model_name="gpt-image-2",
        prompt_text="Render the method overview.",
        requested_size="16:9",
    )

    assert payload_mode == "right_codes_aspect_ratio_16_9"
    assert payload["async"] is True
    assert payload["aspect_ratio"] == "16:9"
    assert payload["ratio"] == "16:9"
    assert "image" not in payload


def test_method_figure_image_edit_primary_size_preserves_explicit_pixel_size(monkeypatch):
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE",
        "2048x2048",
    )

    assert plotting_module._method_figure_image_edit_primary_size() == "2048x2048"

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE",
        "16:9",
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES",
        ["auto", "16:9", "1536x1024"],
    )

    assert plotting_module._method_figure_image_edit_primary_size() == ""
    assert plotting_module._method_figure_image_edit_can_satisfy_method_layout() is False

    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE",
        "1536x1024",
    )

    assert plotting_module._method_figure_image_edit_primary_size() == "1536x1024"
    assert plotting_module._method_figure_image_edit_can_satisfy_method_layout() is True


def test_method_figure_image_response_extracts_nested_responses_result_base64(tmp_path):
    image_buffer = BytesIO()
    Image.new("RGB", (32, 32), color=(12, 34, 56)).save(image_buffer, format="PNG")
    image_b64 = base64.b64encode(image_buffer.getvalue()).decode("ascii")
    output_path = tmp_path / "method.png"

    extraction_error, source = plotting_module._extract_method_figure_image_response(
        response_json={
            "id": "resp_test",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": "not an image"},
                        {
                            "type": "image_generation_call",
                            "result": image_b64,
                        },
                    ],
                }
            ],
        },
        output_path=output_path,
        timeout=1,
    )

    assert extraction_error == ""
    assert source == "b64_json"
    with Image.open(output_path) as extracted:
        assert extracted.size == (32, 32)


def test_method_figure_image_response_skips_bad_base64_before_valid_candidate(tmp_path):
    image_buffer = BytesIO()
    Image.new("RGB", (40, 24), color=(45, 67, 89)).save(image_buffer, format="PNG")
    image_b64 = base64.b64encode(image_buffer.getvalue()).decode("ascii")
    output_path = tmp_path / "method.png"

    extraction_error, source = plotting_module._extract_method_figure_image_response(
        response_json={
            "output": [
                {"b64_json": "not-base64"},
                {"b64_json": image_b64},
            ],
        },
        output_path=output_path,
        timeout=1,
    )

    assert extraction_error == ""
    assert source == "b64_json"
    with Image.open(output_path) as extracted:
        assert extracted.size == (40, 24)


def test_method_figure_image_response_ignores_non_url_string_without_download(
    tmp_path,
    monkeypatch,
):
    def _fail_download(*_args, **_kwargs):
        raise AssertionError("download should not be called for non-URL output")

    monkeypatch.setattr(
        plotting_module,
        "_download_method_figure_image_url",
        _fail_download,
    )

    extraction_error, source = plotting_module._extract_method_figure_image_response(
        response_json={"output": ["not a url"]},
        output_path=tmp_path / "method.png",
        timeout=1,
    )

    assert extraction_error == "method_figure_image_response_missing_image"
    assert source == ""


class _FakeImageHTTPResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _traceback):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_method_figure_image_async_failure_writes_final_response(
    tmp_path,
    monkeypatch,
):
    response_output_path = tmp_path / "image_response.json"

    monkeypatch.setattr(
        plotting_module.Config,
        "resolve_model_config",
        staticmethod(
            lambda _model_name: {
                "provider": "fake",
                "alias": "fake-image",
                "model": "gpt-image-2",
                "api_key": "test-key",
                "api_key_env": "TEST_KEY",
                "base_url": "https://api.right.codes/draw/v1",
                "base_url_env": "TEST_BASE_URL",
            }
        ),
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL",
        "gpt-image-2",
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE",
        "16:9",
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_CODEX_TIMEOUT_SECONDS",
        1,
    )
    monkeypatch.setattr(
        plotting_module.PaperConfig,
        "MULTIMODAL_CODEX_DRY_RUN",
        False,
    )

    monkeypatch.setattr(
        plotting_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: _FakeImageHTTPResponse(
            {"status": "queued", "task_id": "task_1"}
        ),
    )

    final_payload = {
        "status": "failed",
        "task_id": "task_1",
        "error": {"message": "bad prompt"},
    }
    monkeypatch.setattr(
        plotting_module,
        "_poll_method_figure_image_async_task",
        lambda **_kwargs: (
            final_payload,
            {"completed": False, "final_status": "failed"},
            "method_figure_image_async_task_failed:failed:bad_prompt",
        ),
    )

    result = plotting_module._invoke_method_figure_image_relay(
        prompt_text="Render the method overview.",
        output_path=tmp_path / "method.png",
        response_output_path=response_output_path,
        image_size="16:9",
    )

    assert result["execution_status"] == "schema_invalid"
    assert result["validation_error"] == (
        "method_figure_image_async_task_failed:failed:bad_prompt"
    )
    assert json.loads(response_output_path.read_text(encoding="utf-8")) == final_payload


def test_render_default_package_figures_registers_codex_managed_main_method_figure(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_codex_main"
    project_dir.mkdir()
    figures_dir = project_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    (figures_dir / "main_method_overview.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="240"><rect width="400" height="240" fill="#F0F8FF"/></svg>',
        encoding="utf-8",
    )
    Image.new("RGB", (1000, 600), color=(240, 248, 255)).save(
        figures_dir / "main_method_overview.png",
        format="PNG",
    )
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Codex Main Figure",
        "domain": "protein_structure",
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "filename_png": "main_method_overview.png",
            "filename_svg": "main_method_overview.svg",
            "role": "main",
            "section_key": "methodology",
            "claim_ids": ["claim_method_1"],
            "source_evidence_ids": ["evidence_method_1"],
            "caption_intent": "Summarize the method pipeline.",
            "visual_summary": "Method overview figure.",
            "generation_status": "generated",
            "generation_reason": "codex_method_figure_generated",
            "asset_paths": {
                "png_path": "figures/main_method_overview.png",
                "svg_path": "figures/main_method_overview.svg",
            },
        },
        "main_figure_specs": [],
        "appendix_figure_specs": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert "main_method_overview.png" in manifest.main_figure_names
    codex_render_log = next(
        row for row in manifest_payload["render_log"] if row["mode"] == "codex_managed"
    )
    assert codex_render_log["figure_id"] == "main_method_overview"
    assert codex_render_log["asset_paths"] == {
        "png_path": "figures/main_method_overview.png",
        "svg_path": "figures/main_method_overview.svg",
    }
    codex_review_row = next(
        row
        for row in figure_review["figure_reviews"]
        if row["figure_id"] == "main_method_overview"
    )
    assert codex_review_row["review_mode"] == "codex_asset"
    assert codex_review_row["review_status"] == "approved_main_codex_asset"


def test_render_default_package_figures_registers_codex_managed_image_figures(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_codex_managed_images"
    project_dir.mkdir()
    figures_dir = project_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    for figure_id, color, size in (
        ("prior_method_limitations", (255, 255, 255), (1024, 1024)),
        ("main_method_overview", (240, 248, 255), (1000, 600)),
    ):
        (figures_dir / f"{figure_id}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="600"><rect width="1000" height="600" fill="#F0F8FF"/></svg>',
            encoding="utf-8",
        )
        Image.new("RGB", size, color=color).save(
            figures_dir / f"{figure_id}.png",
            format="PNG",
        )
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Codex Managed Image Figures",
        "domain": "protein_structure",
        "codex_managed_image_figures": [
            {
                "figure_id": "prior_method_limitations",
                "filename_png": "prior_method_limitations.png",
                "filename_svg": "prior_method_limitations.svg",
                "role": "main",
                "section_key": "introduction",
                "allowed_locations": ["introduction"],
                "prompt_kind": "prior_method_limitations",
                "claim_ids": ["claim_intro_1"],
                "source_evidence_ids": ["evidence_intro_1"],
                "caption_intent": "Motivate the limitations of prior methods.",
                "visual_summary": "Limitations and motivation figure.",
                "generation_status": "generated",
                "generation_reason": "codex_managed_image_generated",
                "asset_paths": {
                    "png_path": "figures/prior_method_limitations.png",
                    "svg_path": "figures/prior_method_limitations.svg",
                },
            },
            {
                "figure_id": "main_method_overview",
                "filename_png": "main_method_overview.png",
                "filename_svg": "main_method_overview.svg",
                "role": "main",
                "section_key": "methodology",
                "allowed_locations": ["methodology"],
                "prompt_kind": "main_method_overview",
                "claim_ids": ["claim_method_1"],
                "source_evidence_ids": ["evidence_method_1"],
                "caption_intent": "Summarize the method pipeline.",
                "visual_summary": "Method overview figure.",
                "generation_status": "generated",
                "generation_reason": "codex_managed_image_generated",
                "asset_paths": {
                    "png_path": "figures/main_method_overview.png",
                    "svg_path": "figures/main_method_overview.svg",
                },
            },
        ],
        "main_figure_specs": [],
        "appendix_figure_specs": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert manifest.main_figure_names == [
        "prior_method_limitations.png",
        "main_method_overview.png",
    ]
    render_log_by_id = {
        row["figure_id"]: row
        for row in manifest_payload["render_log"]
        if row.get("mode") == "codex_managed"
    }
    assert set(render_log_by_id) == {
        "prior_method_limitations",
        "main_method_overview",
    }
    assert render_log_by_id["prior_method_limitations"]["plot_kind"] == (
        "codex_managed_image_figure"
    )
    assert render_log_by_id["prior_method_limitations"]["prompt_kind"] == (
        "prior_method_limitations"
    )
    assert render_log_by_id["prior_method_limitations"]["section_key"] == (
        "introduction"
    )
    assert render_log_by_id["main_method_overview"]["allowed_locations"] == [
        "methodology"
    ]
    assert render_log_by_id["prior_method_limitations"]["asset_paths"] == {
        "png_path": "figures/prior_method_limitations.png",
        "svg_path": "figures/prior_method_limitations.svg",
    }
    assert render_log_by_id["prior_method_limitations"]["layout_validation"][
        "layout_profile"
    ] == "aaai_2027_single_column_square_motivation"
    assert render_log_by_id["prior_method_limitations"]["layout_validation"][
        "background_check"
    ] == "prior_limitations_outer_canvas_white"
    assert (
        render_log_by_id["prior_method_limitations"]["layout_validation"][
            "outer_ring_near_white_fraction"
        ]
        >= 0.95
    )
    assert render_log_by_id["main_method_overview"]["layout_validation"][
        "layout_profile"
    ] == "aaai_2027_landscape_architecture"
    review_by_id = {
        row["figure_id"]: row for row in figure_review["figure_reviews"]
    }
    assert review_by_id["prior_method_limitations"]["review_mode"] == "codex_asset"
    assert review_by_id["prior_method_limitations"]["review_status"] == (
        "approved_main_codex_asset"
    )
    assert review_by_id["main_method_overview"]["review_status"] == (
        "approved_main_codex_asset"
    )


def test_render_default_package_figures_blocks_missing_codex_managed_image_figures_independently(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_codex_managed_images_blocked"
    project_dir.mkdir()
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Codex Managed Image Figures Blocked",
        "domain": "protein_structure",
        "codex_managed_image_figures": [
            {
                "figure_id": "prior_method_limitations",
                "filename_png": "prior_method_limitations.png",
                "filename_svg": "prior_method_limitations.svg",
                "role": "main",
                "section_key": "introduction",
                "allowed_locations": ["introduction"],
                "prompt_kind": "prior_method_limitations",
                "caption_intent": "Motivate the limitations of prior methods.",
                "generation_status": "blocked",
                "generation_reason": "prior_method_limitations_generation_failed",
                "asset_paths": {
                    "png_path": "figures/prior_method_limitations.png",
                    "svg_path": "figures/prior_method_limitations.svg",
                },
            },
            {
                "figure_id": "main_method_overview",
                "filename_png": "main_method_overview.png",
                "filename_svg": "main_method_overview.svg",
                "role": "main",
                "section_key": "methodology",
                "allowed_locations": ["methodology"],
                "prompt_kind": "main_method_overview",
                "caption_intent": "Summarize the method pipeline.",
                "generation_status": "blocked",
                "generation_reason": "main_method_overview_generation_failed",
                "asset_paths": {
                    "png_path": "figures/main_method_overview.png",
                    "svg_path": "figures/main_method_overview.svg",
                },
            },
        ],
        "main_figure_specs": [],
        "appendix_figure_specs": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    manifest_payload = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    blocked_by_id = {blocked.figure_id: blocked.reason for blocked in manifest.blocked_figures}
    assert blocked_by_id["prior_method_limitations"] == (
        "prior_method_limitations_generation_failed"
    )
    assert blocked_by_id["main_method_overview"] == (
        "main_method_overview_generation_failed"
    )
    render_log_by_id = {
        row["figure_id"]: row
        for row in manifest_payload["render_log"]
        if row.get("mode") == "codex_managed"
    }
    assert render_log_by_id["prior_method_limitations"]["layout_validation"] == {
        "status": "blocked",
        "reason": "prior_method_limitations_generation_failed",
    }
    assert "asset_paths" not in render_log_by_id["prior_method_limitations"]
    review_by_id = {
        row["figure_id"]: row for row in figure_review["figure_reviews"]
    }
    assert review_by_id["prior_method_limitations"]["review_status"] == "blocked"
    assert review_by_id["main_method_overview"]["review_status"] == "blocked"


def test_codex_managed_image_figure_ids_do_not_duplicate_local_specs(tmp_path):
    project_dir = tmp_path / "plot_pkg_codex_managed_duplicate"
    project_dir.mkdir()
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Codex Managed Duplicate",
        "domain": "protein_structure",
        "codex_managed_image_figures": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename_png": "main_tm_delta_comparison.png",
                "role": "main",
                "section_key": "introduction",
                "allowed_locations": ["introduction"],
                "generation_status": "blocked",
            }
        ],
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Matched baseline versus model metric comparison",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Summarize the main matched baseline comparison.",
            }
        ],
        "appendix_figure_specs": [],
        "variant_metric_rows": [
            {
                "label": "rmsd mean",
                "metric_name": "rmsd_mean",
                "baseline_value": 0.81,
                "model_value": 0.63,
                "delta": -0.18,
                "unit": "angstrom",
                "objective_direction": "lower_is_better",
            },
            {
                "label": "tm score",
                "metric_name": "tm_score",
                "baseline_value": 0.52,
                "model_value": 0.61,
                "delta": 0.09,
                "unit": "score",
                "objective_direction": "higher_is_better",
            },
        ],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(
        RuntimeError,
        match="codex_managed_figure_duplicate_local_spec:main_tm_delta_comparison",
    ):
        render_default_package_figures(project_dir)


def test_render_default_package_figures_blocks_codex_managed_main_method_figure_when_assets_missing(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_codex_main_blocked"
    project_dir.mkdir()
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Codex Main Figure Blocked",
        "domain": "protein_structure",
        "codex_managed_main_figure": {
            "figure_id": "main_method_overview",
            "filename_png": "main_method_overview.png",
            "filename_svg": "main_method_overview.svg",
            "role": "main",
            "section_key": "methodology",
            "claim_ids": ["claim_method_1"],
            "source_evidence_ids": ["evidence_method_1"],
            "caption_intent": "Summarize the method pipeline.",
            "generation_status": "blocked",
            "generation_reason": "codex_method_figure_cli_failed",
            "asset_paths": {
                "png_path": "figures/main_method_overview.png",
                "svg_path": "figures/main_method_overview.svg",
            },
        },
        "main_figure_specs": [],
        "appendix_figure_specs": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    manifest = render_default_package_figures(project_dir)
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    assert any(
        blocked.figure_id == "main_method_overview" for blocked in manifest.blocked_figures
    )
    codex_review_row = next(
        row
        for row in figure_review["figure_reviews"]
        if row["figure_id"] == "main_method_overview"
    )
    assert codex_review_row["review_mode"] == "codex_asset"
    assert codex_review_row["review_status"] == "blocked"


def test_render_default_package_figures_does_not_advertise_missing_asset_paths_for_blocked_local_figure(
    tmp_path,
):
    project_dir = tmp_path / "plot_pkg_blocked_local_card"
    project_dir.mkdir()
    paper_figure_data = {
        "schema_version": "scientific_plotting_figure_bundle_v1",
        "paper_title": "Blocked Local Figure",
        "domain": "protein_structure",
        "main_figure_specs": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "style": "bar_paired_delta",
                "role": "main",
                "section_key": "experiments",
                "title": "Main comparison",
                "claim_ids": ["claim_core_1"],
                "source_evidence_ids": ["paired_metric_1"],
                "caption_intent": "Main comparison.",
            }
        ],
        "appendix_figure_specs": [],
        "variant_metric_rows": [],
        "ablation_effect_rows": [],
        "training_curve_rows": [],
    }
    (project_dir / "paper_figure_data.json").write_text(
        json.dumps(paper_figure_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    manifest = render_default_package_figures(project_dir)
    figure_review = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )

    blocked_reason = next(
        blocked.reason
        for blocked in manifest.blocked_figures
        if blocked.figure_id == "main_tm_delta_comparison"
    )
    assert "Planner could not build" in blocked_reason
    blocked_row = next(
        row
        for row in figure_review["figure_reviews"]
        if row["figure_id"] == "main_tm_delta_comparison"
    )
    assert blocked_row["review_status"] == "blocked"
