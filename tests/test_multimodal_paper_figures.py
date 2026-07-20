import json
import pytest
import sys
from pathlib import Path

import core.multimodal_paper as multimodal_paper_module
from core.multimodal_paper import prepare_multimodal_project
from core.multimodal_writeup.perform_writeup import perform_writeup
from core.settings import Config, PaperConfig


@pytest.fixture(autouse=True)
def _force_aaai_writeup_defaults(monkeypatch):
    monkeypatch.setattr(PaperConfig, "MULTIMODAL_PAGE_LIMIT", 7)


def test_build_variant_metric_rows_recovers_current_final_metric_shape():
    rows = multimodal_paper_module._build_variant_metric_rows(
        final_result_summary={
            "metrics": {
                "local_memory_branch_combined_ca_rmsd_delta_vs_backbone": 0.00297,
                "multiscale_combined_ca_rmsd_delta_vs_single_scale": 0.00066,
                "local_memory_branch_primary_tm_gain_vs_backbone": 0.00952,
                "local_memory_branch_combined_tm_gain_vs_backbone": 0.00419,
                "multiscale_combined_tm_gain_vs_single_scale": -0.00155,
            }
        },
        stage4_exploration_summary={},
        ablation_summary={
            "ablation_table": [
                {
                    "component": "local_memory_pair_bias_branch",
                    "dataset_name": "combined_primary_and_casp14_panels",
                    "baseline_variant": "esmfold_backbone_only",
                    "variant": "single_scale_reference",
                    "metric_name": "tm_score_mean",
                    "baseline_metric_value": 0.55775,
                    "variant_metric_value": 0.56194,
                    "baseline_ca_rmsd_mean": 5.59154,
                    "variant_ca_rmsd_mean": 5.59451,
                    "target_count": 8,
                },
                {
                    "component": "multiscale_window_bank",
                    "dataset_name": "combined_primary_and_casp14_panels",
                    "baseline_variant": "single_scale_reference",
                    "variant": "multiscale_exploration",
                    "metric_name": "retrieval_tm_score_mean",
                    "baseline_metric_value": 0.56194,
                    "variant_metric_value": 0.56039,
                    "baseline_ca_rmsd_mean": 5.59451,
                    "variant_ca_rmsd_mean": 5.59518,
                    "target_count": 8,
                },
                {
                    "component": "local_memory_pair_bias_branch",
                    "dataset_name": "protein_structures_time_split_primary_panel",
                    "baseline_variant": "esmfold_backbone_only",
                    "variant": "single_scale_reference",
                    "metric_name": "tm_score_mean",
                    "baseline_metric_value": 0.66322,
                    "variant_metric_value": 0.67274,
                    "baseline_ca_rmsd_mean": 4.48028,
                    "variant_ca_rmsd_mean": 4.51352,
                    "target_count": 4,
                },
            ]
        },
    )

    assert rows
    combined_ca_row = next(
        row
        for row in rows
        if row.get("source_metric_name")
        == "local_memory_branch_combined_ca_rmsd_delta_vs_backbone"
    )
    assert combined_ca_row["metric_name"] == "ca_rmsd_mean"
    assert combined_ca_row["baseline_value"] == pytest.approx(5.59154)
    assert combined_ca_row["model_value"] == pytest.approx(5.59451)
    assert combined_ca_row["delta"] == pytest.approx(0.00297)
    combined_tm_row = next(
        row
        for row in rows
        if row.get("source_metric_name")
        == "multiscale_combined_tm_gain_vs_single_scale"
    )
    assert combined_tm_row["metric_name"] == "retrieval_tm_score_mean"
    assert combined_tm_row["baseline_value"] == pytest.approx(0.56194)
    assert combined_tm_row["model_value"] == pytest.approx(0.56039)


def test_build_training_curve_rows_accepts_current_geometry_loss_aliases():
    rows = multimodal_paper_module._build_training_curve_rows(
        stage_metrics_summary={
            "stage1_basic_validation": {
                "key_metrics": {"memory_coverage_mean": 0.08}
            },
            "stage2_real_dataset_validation": {
                "key_metrics": {"training_best_local_geometry_loss": 0.9604}
            },
            "stage3_systematic_tuning": {
                "key_metrics": {"best_training_best_local_distance_loss": 0.9654}
            },
            "stage4_research_exploration": {
                "key_metrics": {"baseline_tm_score_mean": 0.55}
            },
        },
        final_result_summary={"metrics": {}},
    )

    assert [row["stage_name"] for row in rows] == [
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
    ]
    assert [row["loss"] for row in rows] == pytest.approx([0.9604, 0.9654])
    assert all(row["metric_name"] == "training_best_local_distance_loss" for row in rows)


def test_prepare_multimodal_project_writes_paper_figure_data_and_manifest(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "draft.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nLocal paper draft.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps(
            {
                "rmsd_mean": 0.63,
                "baseline_rmsd_mean": 0.81,
                "tm_score": 0.61,
                "baseline_tm_score": 0.52,
            }
        ),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "real_dataset_slice", "target_count": 9}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "train.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nStructured report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Retrieval-conditioned bias improves the controlled baseline.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.63,
                    "baseline_rmsd_mean": 0.81,
                    "tm_score": 0.61,
                    "baseline_tm_score": 0.52,
                    "train_loss": 0.79,
                }
            },
            "stage_metrics_summary": {
                "stage1_basic_validation": {
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.30},
                },
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.05},
                },
                "stage3_systematic_tuning": {
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 0.88},
                },
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "full_model",
                        "rmsd_mean": 0.63,
                        "notes": "best controlled variant",
                    },
                    {
                        "component": "no_retrieval",
                        "rmsd_mean": 0.77,
                        "notes": "retrieval removal hurts RMSD",
                    },
                ]
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage1_basic_validation",
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.30},
                    "artifact_paths": {},
                },
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.05},
                    "artifact_paths": {},
                },
                {
                    "stage_name": "stage3_systematic_tuning",
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 0.88},
                    "artifact_paths": {},
                },
            ],
            "ablation_rows": [
                {
                    "ablation_name": "full_model",
                    "component": "full_model",
                    "rmsd_mean": 0.63,
                    "notes": "best controlled variant",
                },
                {
                    "ablation_name": "no_retrieval",
                    "component": "no_retrieval",
                    "rmsd_mean": 0.77,
                    "notes": "retrieval removal hurts RMSD",
                },
            ],
        },
        "stages": {
            "literature": {
                "extraction_db": {
                    "detailed_extractions": [
                        {
                            "title": "Retrieval-Augmented Protein Structure Refinement",
                            "authors": ["Alice Example", "Bob Example"],
                            "year": 2024,
                            "venue": "NeurIPS",
                            "doi": "10.1000/retrieval-protein",
                            "url": "https://doi.org/10.1000/retrieval-protein",
                            "relevance_score": 9.2,
                            "domain_keyword_score": 7.5,
                            "citation_count": 18,
                            "relevance_reason": "Directly motivates retrieval-conditioned structure refinement.",
                        },
                        {
                            "title": "Controlled Baselines for Protein Structure Prediction",
                            "authors": ["Carol Example"],
                            "year": 2022,
                            "venue": "ICML",
                            "doi": "10.1000/controlled-baselines",
                            "url": "https://doi.org/10.1000/controlled-baselines",
                            "relevance_score": 8.4,
                            "domain_keyword_score": 6.9,
                            "citation_count": 11,
                            "relevance_reason": "Provides a baseline framing for controlled comparisons.",
                        },
                    ]
                }
            },
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "rmsd_mean": 0.63,
                        "baseline_rmsd_mean": 0.81,
                    },
                }
            }
        },
        "key_findings": [
            "Retrieval-conditioned bias improves RMSD and TM score on the exported run."
        ],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_plot_batch2",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    claim_graph = json.loads(
        (project_dir / "claim_graph.json").read_text(encoding="utf-8")
    )
    artifact_plan = json.loads(
        (project_dir / "artifact_plan.json").read_text(encoding="utf-8")
    )
    citation_candidates = json.loads(
        (project_dir / "citation_candidates.json").read_text(encoding="utf-8")
    )
    evidence_priority_seed = json.loads(
        (project_dir / "evidence_priority_seed.json").read_text(encoding="utf-8")
    )
    citation_intent_seed = json.loads(
        (project_dir / "citation_intent_seed.json").read_text(encoding="utf-8")
    )
    review_memory = json.loads(
        (project_dir / "review_memory.json").read_text(encoding="utf-8")
    )
    figure_cards_manifest = json.loads(
        (project_dir / "figure_cards" / "manifest.json").read_text(encoding="utf-8")
    )
    main_figure_card = json.loads(
        (project_dir / "figure_cards" / "main_tm_delta_comparison.json").read_text(
            encoding="utf-8"
        )
    )
    paper_figure_data = json.loads(
        (project_dir / "paper_figure_data.json").read_text(encoding="utf-8")
    )
    figure_review_payload = json.loads(
        (project_dir / "figure_review.json").read_text(encoding="utf-8")
    )
    figure_manifest = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    project_manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(encoding="utf-8")
    )
    writeup_manifest = json.loads(
        (project_dir / "writeup_inputs" / "manifest.json").read_text(encoding="utf-8")
    )
    experiments_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )
    conclusion_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "conclusion.json").read_text(
            encoding="utf-8"
        )
    )

    assert paper_figure_data["schema_version"] == "scientific_plotting_figure_bundle_v1"
    assert paper_figure_data["artifact_plan_schema_version"] == "paper_artifact_plan_v1"
    assert paper_figure_data["artifact_plan_sha256"]
    assert paper_figure_data["source_manifest_sha256"]
    assert paper_figure_data["variant_metric_rows"]
    assert paper_figure_data["ablation_effect_rows"]
    assert paper_figure_data["training_curve_rows"]
    assert claim_graph["schema_version"] == "paper_claim_graph_v1"
    assert artifact_plan["schema_version"] == "paper_artifact_plan_v1"
    assert claim_graph["claims"]
    assert any(
        claim["claim_type"] == "core_claim" and claim["supporting_evidence_ids"]
        for claim in claim_graph["claims"]
    )
    assert any(
        artifact["artifact_type"] == "main_figure" and artifact["claim_ids"]
        for artifact in artifact_plan["artifacts"]
    )
    assert all("narrative_role" in artifact for artifact in artifact_plan["artifacts"])
    assert all(
        "main_text_priority" in artifact for artifact in artifact_plan["artifacts"]
    )

    main_specs = paper_figure_data["main_figure_specs"]
    appendix_specs = paper_figure_data["appendix_figure_specs"]
    assert main_specs[0]["claim_ids"]
    assert main_specs[0]["source_evidence_ids"]
    assert main_specs[0]["caption_intent"]
    assert appendix_specs[0]["claim_ids"]
    assert appendix_specs[0]["caption_intent"]
    assert any(spec["figure_id"] == "main_result_table" for spec in main_specs)
    assert any(spec["figure_id"] == "appendix_repro_table" for spec in appendix_specs)
    main_result_spec = next(
        spec for spec in main_specs if spec["figure_id"] == "main_result_table"
    )
    appendix_repro_spec = next(
        spec for spec in appendix_specs if spec["figure_id"] == "appendix_repro_table"
    )
    assert main_result_spec["plot_kind"] == "table"
    assert appendix_repro_spec["plot_kind"] == "table"
    assert main_result_spec["render_contract"]["plot_kind"] == "table"
    assert main_result_spec["render_contract"]["latex_path"] == "figures/key_result_table.tex"
    assert main_result_spec["render_contract"]["csv_path"] == "figures/key_result_table.csv"
    assert appendix_repro_spec["render_contract"]["plot_kind"] == "table"
    assert (
        appendix_repro_spec["render_contract"]["latex_path"]
        == "figures/appendix_repro_table.tex"
    )
    assert (
        appendix_repro_spec["render_contract"]["csv_path"]
        == "figures/appendix_repro_table.csv"
    )
    assert any(
        artifact["artifact_type"] == "main_result_table"
        for artifact in artifact_plan["artifacts"]
    )
    assert any(
        artifact["artifact_type"] == "appendix_repro_table"
        for artifact in artifact_plan["artifacts"]
    )
    assert all(
        "compatibility_aliases" not in artifact
        for artifact in artifact_plan["artifacts"]
    )

    assert figure_manifest["main_figure_names"] == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert figure_manifest["appendix_figure_names"] == [
        "appendix_training_loss.png",
        "appendix_method_pipeline.png",
        "appendix_leakage_control.png",
        "appendix_repro_table.png",
    ]
    assert (
        figure_manifest["artifact_plan_sha256"]
        == paper_figure_data["artifact_plan_sha256"]
    )
    assert figure_manifest["paper_figure_data_sha256"]
    assert (
        figure_manifest["source_manifest_sha256"]
        == paper_figure_data["source_manifest_sha256"]
    )
    assert (
        figure_review_payload["artifact_plan_sha256"]
        == paper_figure_data["artifact_plan_sha256"]
    )
    assert (
        figure_review_payload["paper_figure_data_sha256"]
        == figure_manifest["paper_figure_data_sha256"]
    )
    assert figure_manifest["blocked_figures"] == []
    render_log_by_id = {
        row["figure_id"]: row for row in figure_manifest["render_log"] if "figure_id" in row
    }
    assert render_log_by_id["main_result_table"]["plot_kind"] == "table"
    assert render_log_by_id["main_result_table"]["asset_paths"] == {
        "png_path": "figures/key_result_table.png",
        "csv_path": "figures/key_result_table.csv",
        "latex_path": "figures/key_result_table.tex",
    }
    assert render_log_by_id["appendix_repro_table"]["plot_kind"] == "table"
    assert render_log_by_id["appendix_repro_table"]["asset_paths"] == {
        "png_path": "figures/appendix_repro_table.png",
        "csv_path": "figures/appendix_repro_table.csv",
        "latex_path": "figures/appendix_repro_table.tex",
    }

    for filename in [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
        "key_result_table.tex",
        "key_result_table.csv",
        "appendix_method_pipeline.png",
        "appendix_leakage_control.png",
        "appendix_repro_table.png",
        "appendix_repro_table.tex",
        "appendix_repro_table.csv",
        "appendix_training_loss.png",
    ]:
        assert (project_dir / "figures" / filename).exists()

    assert result["paper_figure_data_json"] == str(project_dir / "paper_figure_data.json")
    assert result["figure_manifest_json"] == str(project_dir / "figure_manifest.json")
    assert result["claim_graph_json"] == str(project_dir / "claim_graph.json")
    assert result["artifact_plan_json"] == str(project_dir / "artifact_plan.json")
    assert result["citation_candidates_json"] == str(
        project_dir / "citation_candidates.json"
    )
    assert result["evidence_priority_seed_json"] == str(
        project_dir / "evidence_priority_seed.json"
    )
    assert result["citation_intent_seed_json"] == str(
        project_dir / "citation_intent_seed.json"
    )
    assert result["review_memory_json"] == str(project_dir / "review_memory.json")
    assert result["figure_cards_manifest_json"] == str(
        project_dir / "figure_cards" / "manifest.json"
    )
    assert result["main_figure_names"] == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert result["appendix_figure_names"] == [
        "appendix_training_loss.png",
        "appendix_method_pipeline.png",
        "appendix_leakage_control.png",
        "appendix_repro_table.png",
    ]

    assert project_manifest["paper_figure_data_json"] == str(
        project_dir / "paper_figure_data.json"
    )
    assert project_manifest["claim_graph_json"] == str(project_dir / "claim_graph.json")
    assert project_manifest["artifact_plan_json"] == str(project_dir / "artifact_plan.json")
    assert project_manifest["citation_candidates_json"] == str(
        project_dir / "citation_candidates.json"
    )
    assert project_manifest["evidence_priority_seed_json"] == str(
        project_dir / "evidence_priority_seed.json"
    )
    assert project_manifest["citation_intent_seed_json"] == str(
        project_dir / "citation_intent_seed.json"
    )
    assert project_manifest["review_memory_json"] == str(
        project_dir / "review_memory.json"
    )
    assert project_manifest["figure_cards_manifest_json"] == str(
        project_dir / "figure_cards" / "manifest.json"
    )
    assert project_manifest["figure_manifest_json"] == str(
        project_dir / "figure_manifest.json"
    )
    assert writeup_manifest["claim_graph_json"] == "../claim_graph.json"
    assert writeup_manifest["artifact_plan_json"] == "../artifact_plan.json"
    assert writeup_manifest["citation_candidates_json"] == "../citation_candidates.json"
    assert (
        writeup_manifest["evidence_priority_seed_json"]
        == "../evidence_priority_seed.json"
    )
    assert (
        writeup_manifest["citation_intent_seed_json"]
        == "../citation_intent_seed.json"
    )
    assert writeup_manifest["review_memory_json"] == "../review_memory.json"
    assert (
        writeup_manifest["figure_cards_manifest_json"]
        == "../figure_cards/manifest.json"
    )
    assert writeup_manifest["paper_figure_data_json"] == "../paper_figure_data.json"
    assert writeup_manifest["approved_main_figures"] == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert writeup_manifest["approved_appendix_figures"] == [
        "appendix_training_loss.png",
        "appendix_method_pipeline.png",
        "appendix_leakage_control.png",
        "appendix_repro_table.png",
    ]
    assert writeup_manifest["main_text_page_target"] == 7
    assert writeup_manifest["main_text_page_policy"] == "exact"
    assert writeup_manifest["section_input_entries"]["experiments"]["exists"] is True
    assert writeup_manifest["artifact_entries"]["artifact_plan_json"]["exists"] is True
    assert citation_candidates["schema_version"] == "paper_citation_candidates_v1"
    assert citation_candidates["primary_citation_ids"]
    assert citation_candidates["candidate_count"] == len(
        citation_candidates["candidates"]
    )
    assert citation_candidates["candidates"][0]["tier"] == "primary"
    assert (
        evidence_priority_seed["schema_version"]
        == "paper_evidence_priority_seed_v1"
    )
    assert evidence_priority_seed["must_consider"]
    assert "must_use_by_default" in evidence_priority_seed
    assert "appendix_only" in evidence_priority_seed
    assert "do_not_use_as_support" in evidence_priority_seed
    assert (
        citation_intent_seed["schema_version"]
        == "paper_citation_intent_seed_v1"
    )
    assert citation_intent_seed["intent_count"] >= 1
    assert any(
        intent["section"] == "introduction"
        for intent in citation_intent_seed["intents"]
    )
    assert any(
        intent["strength"] in {"required", "gap_allowed"}
        for intent in citation_intent_seed["intents"]
    )
    assert review_memory["schema_version"] == "paper_review_memory_v1"
    assert review_memory["pattern_count"] >= 1
    assert "claim_limitations" in review_memory["category_counts"]
    assert (
        figure_cards_manifest["schema_version"]
        == "paper_figure_cards_manifest_v1"
    )
    assert figure_cards_manifest["figure_card_count"] >= 1
    assert "main_tm_delta_comparison" in figure_cards_manifest["main_figure_card_ids"]
    assert main_figure_card["schema_version"] == "paper_figure_card_v1"
    assert main_figure_card["figure_type"] == "main"
    assert "experiments" in main_figure_card["allowed_locations"]
    assert main_figure_card["allowed_claim_ids"]
    assert main_figure_card["data_source_ids"]
    assert experiments_section["table_refs"] == [
        "stage_summary_rows",
        "ablation_rows",
        "main_result_table",
    ]
    assert experiments_section["appendix_refs"] == [
        "parameter_rows",
        "stage_hypothesis_evolution",
        "appendix_training_loss.png",
        "appendix_method_pipeline.png",
        "appendix_leakage_control.png",
        "appendix_repro_table.png",
    ]
    assert conclusion_section["allowed_artifact_refs"] == [
        "appendix_training_loss",
        "appendix_method_pipeline",
        "appendix_leakage_control",
        "appendix_repro_table",
    ]
    assert conclusion_section["appendix_refs"][:4] == [
        "appendix_training_loss",
        "appendix_method_pipeline",
        "appendix_leakage_control",
        "appendix_repro_table",
    ]
    assert any(
        "human-readable appendix references" in line.lower()
        for line in conclusion_section["must_cover"]
    )
    assert project_manifest["plot_generation"]["main_figure_names"] == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert project_manifest["plot_generation"]["appendix_figure_names"] == [
        "appendix_training_loss.png",
        "appendix_method_pipeline.png",
        "appendix_leakage_control.png",
        "appendix_repro_table.png",
    ]
    assert project_manifest["package_build"]["venue"] == "aaai"
    assert project_manifest["package_build"]["main_text_page_target"] == 7
    assert project_manifest["package_build"]["main_text_page_policy"] == "exact"
    assert (
        project_manifest["package_build"]["core_artifacts"]["artifact_plan_json"][
            "exists"
        ]
        is True
    )
    assert (
        project_manifest["package_build"]["plot_artifact_hashes"][
            "source_manifest_sha256"
        ]
        == paper_figure_data["source_manifest_sha256"]
    )


def test_prepare_multimodal_project_uses_manifest_main_figures_for_experiments_figure_refs(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "draft.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nLocal paper draft.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps(
            {
                "rmsd_mean": 0.63,
                "baseline_rmsd_mean": 0.81,
                "tm_score": 0.61,
                "baseline_tm_score": 0.52,
            }
        ),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "real_dataset_slice"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "train.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nStructured report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Retrieval-conditioned bias improves the controlled baseline.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.63,
                    "baseline_rmsd_mean": 0.81,
                    "tm_score": 0.61,
                    "baseline_tm_score": 0.52,
                    "train_loss": 0.79,
                }
            },
            "stage_metrics_summary": {
                "stage1_basic_validation": {
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.30},
                },
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.05},
                },
                "stage3_systematic_tuning": {
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 0.88},
                },
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "full_model",
                        "rmsd_mean": 0.63,
                        "notes": "best controlled variant",
                    },
                    {
                        "component": "no_retrieval",
                        "rmsd_mean": 0.77,
                        "notes": "retrieval removal hurts RMSD",
                    },
                ]
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage1_basic_validation",
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.30},
                    "artifact_paths": {},
                },
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 1.05},
                    "artifact_paths": {},
                },
                {
                    "stage_name": "stage3_systematic_tuning",
                    "final_status": "completed",
                    "key_metrics": {"train_loss": 0.88},
                    "artifact_paths": {},
                },
            ],
            "ablation_rows": [
                {
                    "ablation_name": "full_model",
                    "component": "full_model",
                    "rmsd_mean": 0.63,
                    "notes": "best controlled variant",
                },
                {
                    "ablation_name": "no_retrieval",
                    "component": "no_retrieval",
                    "rmsd_mean": 0.77,
                    "notes": "retrieval removal hurts RMSD",
                },
            ],
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "rmsd_mean": 0.63,
                        "baseline_rmsd_mean": 0.81,
                    },
                }
            }
        },
        "key_findings": [
            "Retrieval-conditioned bias improves RMSD and TM score on the exported run."
        ],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_plot_batch3",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    experiments_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )
    ablation_summary = json.loads(
        (project_dir / "logs" / "0-run" / "ablation_summary.json").read_text(
            encoding="utf-8"
        )
    )

    assert experiments_section["figure_refs"] == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert "appendix_training_loss.png" not in experiments_section["figure_refs"]
    assert "baseline_focus_overview.png" not in experiments_section["figure_refs"]
    assert "numeric_metric_overview.png" not in experiments_section["figure_refs"]

    serialized_ablation = json.dumps(ablation_summary, ensure_ascii=False)
    assert "baseline_focus_overview.png" not in serialized_ablation
    assert "main_ablation_effects" in serialized_ablation


def test_blocked_planned_figures_do_not_fall_back_to_legacy_main_paper_insertion(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "draft.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nLocal paper draft.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.63}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "real_dataset_slice"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "train.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nStructured report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Single-metric export is insufficient for planned main-paper figures.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.63,
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [],
            "ablation_rows": [],
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "rmsd_mean": 0.63,
                    },
                }
            }
        },
        "key_findings": ["Only a single metric was exported."],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_plot_blocked",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    figure_manifest = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    section_briefs = json.loads(
        (project_dir / "writeup_inputs" / "section_briefs.json").read_text(
            encoding="utf-8"
        )
    )

    assert figure_manifest["main_figure_names"] == []
    assert figure_manifest["blocked_figures"]
    assert result["figure_names"] == []
    assert result["plot_generation_success"] is False


def test_prepare_multimodal_project_uses_stage4_pairs_for_tm_delta_figure(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "draft.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nLocal paper draft.\n",
        encoding="utf-8",
    )

    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "real_dataset_slice"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "train.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nStructured report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Identity calibration preserves the low-homology signal.",
            },
            "final_result_summary": {
                "metrics": {
                    "adaptive_low_homology_tm_score_delta_mean": 0.0064,
                    "adaptive_broad_tm_score_delta_mean": 0.0047,
                    "training_best_local_distance_loss": 5.69,
                }
            },
            "stage4_exploration_summary": {
                "multi_dataset_validation": [
                    {
                        "cohort": "low_homology_holdout",
                        "label": "Low-homology holdout",
                        "target_count": 4,
                        "tm_score_delta_mean": 0.00639,
                        "variant": "stage3_fixed_gate",
                    },
                    {
                        "cohort": "low_homology_holdout",
                        "label": "Low-homology holdout",
                        "target_count": 4,
                        "tm_score_delta_mean": 0.00645,
                        "variant": "identity_calibrated_gate",
                    },
                    {
                        "cohort": "broad_post_cutoff_panel",
                        "label": "Broad post-cutoff panel",
                        "target_count": 9,
                        "tm_score_delta_mean": 0.00468,
                        "variant": "stage3_fixed_gate",
                    },
                    {
                        "cohort": "broad_post_cutoff_panel",
                        "label": "Broad post-cutoff panel",
                        "target_count": 9,
                        "tm_score_delta_mean": 0.00471,
                        "variant": "identity_calibrated_gate",
                    },
                ]
            },
            "stage_metrics_summary": {
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"training_best_local_distance_loss": 5.91},
                },
                "stage3_systematic_tuning": {
                    "final_status": "completed",
                    "key_metrics": {"best_training_best_local_distance_loss": 5.80},
                },
                "stage4_research_exploration": {
                    "final_status": "completed",
                    "key_metrics": {"training_best_local_distance_loss": 5.72},
                },
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "retrieval_pair_bias_signal",
                        "target_count": 4,
                        "tm_score_effect": 0.0064,
                        "notes": "retrieval signal dominates the lift",
                    },
                    {
                        "component": "retrieval_pair_bias_signal",
                        "cohort": "broad_post_cutoff_panel",
                        "target_count": 9,
                        "tm_score_effect": 0.0047,
                        "notes": "retrieval signal remains visible on the broad panel",
                    },
                    {
                        "component": "pair_gate_mlp",
                        "target_count": 4,
                        "tm_score_effect": 0.0001,
                        "notes": "gate effect is smaller",
                    },
                    {
                        "component": "pair_gate_mlp",
                        "cohort": "broad_post_cutoff_panel",
                        "target_count": 9,
                        "tm_score_effect": 0.00001,
                        "notes": "gate effect stays small on the broad panel",
                    },
                    {
                        "component": "identity_calibration",
                        "target_count": 4,
                        "tm_score_effect": 0.00006,
                        "notes": "identity calibration preserves the low-homology lift",
                    },
                    {
                        "component": "identity_calibration",
                        "cohort": "broad_post_cutoff_panel",
                        "target_count": 9,
                        "tm_score_effect": 0.00002,
                        "notes": "identity calibration keeps the broad panel stable",
                    },
                ]
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "parameter_rows": [
                {"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}
            ],
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"training_best_local_distance_loss": 5.91},
                    "artifact_paths": {},
                },
                {
                    "stage_name": "stage3_systematic_tuning",
                    "final_status": "completed",
                    "key_metrics": {"best_training_best_local_distance_loss": 5.80},
                    "artifact_paths": {},
                },
                {
                    "stage_name": "stage4_research_exploration",
                    "final_status": "completed",
                    "key_metrics": {"training_best_local_distance_loss": 5.72},
                    "artifact_paths": {},
                },
            ],
            "ablation_rows": [
                {
                    "ablation_name": "retrieval_pair_bias_signal",
                    "component": "retrieval_pair_bias_signal",
                    "cohort": "low_homology_holdout",
                    "target_count": 4,
                    "tm_score_effect": 0.0064,
                    "notes": "retrieval signal dominates the lift",
                },
                {
                    "ablation_name": "retrieval_pair_bias_signal",
                    "component": "retrieval_pair_bias_signal",
                    "cohort": "broad_post_cutoff_panel",
                    "target_count": 9,
                    "tm_score_effect": 0.0047,
                    "notes": "retrieval signal remains visible on the broad panel",
                },
                {
                    "ablation_name": "pair_gate_mlp",
                    "component": "pair_gate_mlp",
                    "cohort": "low_homology_holdout",
                    "target_count": 4,
                    "tm_score_effect": 0.0001,
                    "notes": "gate effect is smaller",
                },
                {
                    "ablation_name": "pair_gate_mlp",
                    "component": "pair_gate_mlp",
                    "cohort": "broad_post_cutoff_panel",
                    "target_count": 9,
                    "tm_score_effect": 0.00001,
                    "notes": "gate effect stays small on the broad panel",
                },
                {
                    "ablation_name": "identity_calibration",
                    "component": "identity_calibration",
                    "cohort": "low_homology_holdout",
                    "target_count": 4,
                    "tm_score_effect": 0.00006,
                    "notes": "identity calibration preserves the low-homology lift",
                },
                {
                    "ablation_name": "identity_calibration",
                    "component": "identity_calibration",
                    "cohort": "broad_post_cutoff_panel",
                    "target_count": 9,
                    "tm_score_effect": 0.00002,
                    "notes": "identity calibration keeps the broad panel stable",
                },
            ],
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "adaptive_low_homology_tm_score_delta_mean": 0.0064,
                    },
                }
            }
        },
        "key_findings": [
            "The identity-calibrated gate preserved the low-homology signal while holding or improving the broader post-cutoff average."
        ],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_plot_stage4_pairs",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    paper_figure_data = json.loads(
        (project_dir / "paper_figure_data.json").read_text(encoding="utf-8")
    )
    claim_graph = json.loads(
        (project_dir / "claim_graph.json").read_text(encoding="utf-8")
    )
    figure_manifest = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )
    experiments_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )

    assert paper_figure_data["variant_metric_rows"]
    assert any(
        row["metric_name"] == "tm_score_delta_mean"
        for row in paper_figure_data["variant_metric_rows"]
    )
    assert [
        row["label"] for row in paper_figure_data["ablation_effect_rows"]
    ] == [
        "retrieval pair bias signal",
        "pair gate mlp",
        "identity calibration",
    ]
    assert len(paper_figure_data["ablation_effect_rows"]) == len(
        {row["label"] for row in paper_figure_data["ablation_effect_rows"]}
    )
    assert figure_manifest["main_figure_names"][0] == "main_tm_delta_comparison.png"
    assert any(
        evidence_id.startswith("paired_metric_")
        for evidence_id in claim_graph["claims"][0]["supporting_evidence_ids"]
    )
    assert experiments_section["figure_refs"][0] == "main_tm_delta_comparison.png"
    assert not (project_dir / "figures" / "numeric_metric_overview.png").exists()

    def _fake_compile_latex(cwd, pdf_file, timeout=300):
        Path(pdf_file).write_bytes(b"%PDF-test")
        return True

    monkeypatch.setattr(
        "core.multimodal_writeup.perform_writeup.compile_latex",
        _fake_compile_latex,
    )

    assert perform_writeup(str(project_dir), no_writing=True) is True
    rendered = (project_dir / "latex" / "template.tex").read_text(encoding="utf-8")
    assert "numeric_metric_overview.png" not in rendered
    assert "artifact_runtime_summary.png" not in rendered


def test_seed_scope_and_target_count_can_be_inferred_from_stage_artifacts(tmp_path):
    dataset_manifest_path = tmp_path / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"evaluation_files": ["a.pdb", "b.pdb", "c.pdb"]}),
        encoding="utf-8",
    )

    package_root = tmp_path / "package_root"
    stage_dir = package_root / "artifacts" / "stages" / "stage2_real_dataset_validation"
    stage_dir.mkdir(parents=True)
    (stage_dir / "run_manifest.json").write_text(
        json.dumps({"execution": {"seed": 7}}, indent=2),
        encoding="utf-8",
    )

    target_count = multimodal_paper_module._extract_target_count(
        artifact_paths={"dataset_manifest_json": str(dataset_manifest_path)},
        copied_artifacts={},
        final_result_summary={},
    )
    seed_scope = multimodal_paper_module._infer_seed_scope_from_artifacts(
        artifact_paths={},
        copied_artifacts={},
        fallback_paths={"package_root": str(package_root)},
        stage_summary_rows=[],
        final_result_summary={},
    )

    assert target_count == 3
    assert seed_scope == "single_seed"


def test_seed_scope_can_be_inferred_from_generated_executable_sources(tmp_path):
    package_root = tmp_path / "package_root"
    generated_dir = package_root / "artifacts" / "generated"
    generated_dir.mkdir(parents=True)
    (generated_dir / "run_stage2_real_dataset_validation.py").write_text(
        "\n".join(
            [
                "SEED = 7",
                "def _set_seeds(seed: int) -> None:",
                "    random.seed(seed)",
                "    np.random.seed(seed)",
                "    torch.manual_seed(seed)",
                "    torch.cuda.manual_seed_all(seed)",
                "_set_seeds(SEED)",
            ]
        ),
        encoding="utf-8",
    )

    seed_scope = multimodal_paper_module._infer_seed_scope_from_artifacts(
        artifact_paths={},
        copied_artifacts={},
        fallback_paths={"package_root": str(package_root)},
        stage_summary_rows=[],
        final_result_summary={},
    )

    assert seed_scope == "single_seed"


def test_section_inputs_filter_experiments_figures_through_allowed_artifact_refs():
    normalized_markdown = {
        "sections": {
            "abstract": "Short abstract.",
            "introduction": "Short introduction.",
            "related_work": "Short related work.",
            "methodology": "Short methodology.",
            "experiments": "Short experiments.",
            "conclusion": "Short conclusion.",
        },
        "appendix_sections": [],
        "references_text": "",
        "review_report": "",
        "merged_sources": {},
    }
    shared_context = {
        "goal": "Summarize the exported experiment evidence.",
        "hypothesis": "Controlled retrieval improves the exported metric.",
        "domain": "materials_science",
        "paper_title": "Structured Figure Gating Test",
        "key_findings": [
            "Main results should stay aligned with artifact-level section gating."
        ],
        "final_result_summary": {},
        "stage_summary_rows": [],
        "parameter_rows": [],
        "ablation_rows": [],
        "evidence_stance": "mixed",
        "domain_key": "materials_science",
        "domain_context": {},
        "domain_keywords": ["materials", "simulation"],
        "search_keywords": ["materials simulation"],
        "detected_language": "English",
        "reference_candidates": [],
        "secondary_reference_candidates": [],
    }
    claim_graph = {
        "schema_version": "paper_claim_graph_v1",
        "claims": [
            {
                "claim_id": "claim_core_1",
                "claim_type": "core_claim",
                "claim_strength": "moderate",
                "writeup_disposition": "main_text",
                "main_text_eligible": True,
                "supporting_evidence_ids": ["paired_metric_1"],
                "counter_evidence_ids": [],
                "missing_evidence": [],
            }
        ],
    }
    artifact_plan = {
        "schema_version": "paper_artifact_plan_v1",
        "artifacts": [
            {
                "artifact_id": "main_tm_delta_comparison",
                "artifact_type": "main_figure",
                "placement": "experiments",
                "required_for_sections": ["experiments"],
                "allowed_review_statuses": [
                    "approved_main",
                    "approved_main_heuristic",
                ],
                "appendix_ok": False,
                "claim_ids": ["claim_core_1"],
                "render_contract": {
                    "filename": "main_tm_delta_comparison.png",
                },
            },
            {
                "artifact_id": "main_method_overview",
                "artifact_type": "main_figure",
                "placement": "methodology",
                "required_for_sections": ["methodology"],
                "allowed_review_statuses": [
                    "approved_main",
                    "approved_main_heuristic",
                ],
                "appendix_ok": False,
                "claim_ids": ["claim_core_1"],
                "render_contract": {
                    "filename": "main_method_overview.png",
                },
            },
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_result_table",
                "placement": "experiments",
                "required_for_sections": ["experiments"],
                "allowed_review_statuses": [
                    "approved_main",
                    "approved_main_heuristic",
                ],
                "appendix_ok": False,
                "claim_ids": ["claim_core_1"],
                "render_contract": {
                    "filename": "key_result_table.png",
                    "style": "table_text_card",
                },
            },
        ],
    }
    figure_review = {
        "schema_version": "paper_figure_review_v1",
        "figure_reviews": [
            {
                "figure_id": "main_tm_delta_comparison",
                "filename": "main_tm_delta_comparison.png",
                "role": "main",
                "review_status": "approved_main_heuristic",
            },
            {
                "figure_id": "main_method_overview",
                "filename": "main_method_overview.png",
                "role": "main",
                "review_status": "approved_main_heuristic",
            },
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "role": "main",
                "review_status": "approved_main_heuristic",
            },
        ],
    }

    section_inputs = multimodal_paper_module._build_section_input_payloads(
        normalized_markdown=normalized_markdown,
        research_packet={},
        shared_context=shared_context,
        appendix_support={"appendix_figure_refs": []},
        claim_graph=claim_graph,
        artifact_plan=artifact_plan,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [],
        },
        figure_review=figure_review,
        figure_names=[
            "main_tm_delta_comparison.png",
            "main_method_overview.png",
            "key_result_table.png",
        ],
        main_figure_names=[
            "main_tm_delta_comparison.png",
            "main_method_overview.png",
            "key_result_table.png",
        ],
    )

    experiments_section = section_inputs["experiments"]
    assert experiments_section["allowed_artifact_refs"] == [
        "main_tm_delta_comparison",
        "main_result_table",
    ]
    assert experiments_section["figure_refs"] == [
        "main_tm_delta_comparison.png",
        "key_result_table.png",
    ]
    assert experiments_section["table_refs"] == ["main_result_table"]
    assert any(
        "planned result tables" in line.lower() for line in experiments_section["must_cover"]
    )


def test_section_inputs_treat_plot_kind_table_as_table_like_without_style():
    normalized_markdown = {
        "sections": {
            "abstract": "Short abstract.",
            "introduction": "Short introduction.",
            "related_work": "Short related work.",
            "methodology": "Short methodology.",
            "experiments": "Short experiments.",
            "conclusion": "Short conclusion.",
        },
        "appendix_sections": [],
        "references_text": "",
        "review_report": "",
        "merged_sources": {},
    }
    shared_context = {
        "goal": "Summarize the exported experiment evidence.",
        "hypothesis": "Controlled retrieval improves the exported metric.",
        "domain": "materials_science",
        "paper_title": "Plot Kind Table Gating Test",
        "key_findings": ["Table-only plot kind should still flow through section gating."],
        "final_result_summary": {},
        "stage_summary_rows": [],
        "parameter_rows": [],
        "ablation_rows": [],
        "evidence_stance": "mixed",
        "domain_key": "materials_science",
        "domain_context": {},
        "domain_keywords": ["materials", "simulation"],
        "search_keywords": ["materials simulation"],
        "detected_language": "English",
        "reference_candidates": [],
        "secondary_reference_candidates": [],
    }
    claim_graph = {
        "schema_version": "paper_claim_graph_v1",
        "claims": [
            {
                "claim_id": "claim_core_1",
                "claim_type": "core_claim",
                "claim_strength": "moderate",
                "writeup_disposition": "main_text",
                "main_text_eligible": True,
                "supporting_evidence_ids": ["paired_metric_1"],
                "counter_evidence_ids": [],
                "missing_evidence": [],
            }
        ],
    }
    artifact_plan = {
        "schema_version": "paper_artifact_plan_v1",
        "artifacts": [
            {
                "artifact_id": "main_result_table",
                "artifact_type": "main_figure",
                "placement": "experiments",
                "required_for_sections": ["experiments"],
                "allowed_review_statuses": [
                    "approved_main",
                    "approved_main_heuristic",
                ],
                "appendix_ok": False,
                "claim_ids": ["claim_core_1"],
                "render_contract": {
                    "filename": "key_result_table.png",
                    "plot_kind": "table",
                },
            },
        ],
    }
    figure_review = {
        "schema_version": "paper_figure_review_v1",
        "figure_reviews": [
            {
                "figure_id": "main_result_table",
                "filename": "key_result_table.png",
                "role": "main",
                "plot_kind": "table",
                "style": "table_text_card",
                "review_status": "approved_main_heuristic",
            },
        ],
    }

    section_inputs = multimodal_paper_module._build_section_input_payloads(
        normalized_markdown=normalized_markdown,
        research_packet={},
        shared_context=shared_context,
        appendix_support={"appendix_figure_refs": []},
        claim_graph=claim_graph,
        artifact_plan=artifact_plan,
        evidence_ledger={
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [],
        },
        figure_review=figure_review,
        figure_names=["key_result_table.png"],
        main_figure_names=["key_result_table.png"],
    )

    experiments_section = section_inputs["experiments"]
    assert experiments_section["allowed_artifact_refs"] == ["main_result_table"]
    assert experiments_section["figure_refs"] == ["key_result_table.png"]
    assert experiments_section["table_refs"] == ["main_result_table"]
    assert any(
        "planned result tables" in line.lower()
        for line in experiments_section["must_cover"]
    )


def test_prepare_multimodal_project_rebuilds_latest_package_with_paired_metric_main_figures(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    repo_root = Path(__file__).resolve().parents[1]
    latest_package_dir = (
        repo_root / "results" / "paper_multimodal" / "final_paper_package"
    )
    final_closure_path = latest_package_dir / "final_closure.json"
    if not final_closure_path.exists():
        pytest.skip(
            "latest multimodal package fixture is not present in this checkout"
        )
    final_closure = json.loads(
        final_closure_path.read_text(encoding="utf-8")
    )
    materials_handoff = json.loads(
        (latest_package_dir / "experiment_materials_handoff.json").read_text(
            encoding="utf-8"
        )
    )
    shared_context = json.loads(
        (
            latest_package_dir
            / "writeup_inputs"
            / "shared_context.json"
        ).read_text(encoding="utf-8")
    )

    result = prepare_multimodal_project(
        goal="Rebuild the latest multimodal paper package.",
        hypothesis="Placeholder hypothesis for latest package rebuild.",
        domain=str(shared_context.get("domain", "") or "protein_structure"),
        experiment_id="latest_package_rebuild",
        experiment_results={
            "final_closure": final_closure,
            "experiment_materials_handoff": materials_handoff,
            "key_findings": shared_context.get("key_findings", []),
        },
        final_objective_summary={"final_objective_status": "satisfied"},
        output_root=tmp_path / "rebuilt_latest_package",
    )

    project_dir = Path(result["project_dir"])
    artifact_plan = json.loads(
        (project_dir / "artifact_plan.json").read_text(encoding="utf-8")
    )
    claim_graph = json.loads(
        (project_dir / "claim_graph.json").read_text(encoding="utf-8")
    )
    paper_figure_data = json.loads(
        (project_dir / "paper_figure_data.json").read_text(encoding="utf-8")
    )
    figure_manifest = json.loads(
        (project_dir / "figure_manifest.json").read_text(encoding="utf-8")
    )

    artifact_by_id = {
        artifact["artifact_id"]: artifact
        for artifact in artifact_plan["artifacts"]
        if isinstance(artifact, dict)
    }
    core_claim = next(
        claim
        for claim in claim_graph["claims"]
        if claim.get("claim_id") == "claim_core_1"
    )

    assert core_claim["supporting_evidence_ids"]
    assert core_claim["main_text_eligible"] is True
    assert all(
        evidence_id.startswith("paired_metric_")
        for evidence_id in core_claim["supporting_evidence_ids"]
    )
    assert all(
        evidence_id.startswith("paired_metric_")
        for evidence_id in artifact_by_id["main_tm_delta_comparison"][
            "source_evidence_ids"
        ]
    )
    assert all(
        evidence_id.startswith("paired_metric_")
        for evidence_id in artifact_by_id["main_result_table"][
            "source_evidence_ids"
        ]
    )
    selected_variant_rows = [
        row
        for row in paper_figure_data["variant_metric_rows"]
        if str(row.get("evidence_id", "") or "").startswith("paired_metric_")
    ]
    assert selected_variant_rows
    assert all(
        str(row.get("baseline_metric_name", "") or "").strip()
        for row in selected_variant_rows
    )
    assert len(paper_figure_data["result_table_rows"]) == 3
    assert all(
        "tm" in str(row.get("metric_name", "") or "").lower()
        for row in paper_figure_data["result_table_rows"]
    )
    assert all(
        str(row.get("evidence_id", "") or "").strip() != "paired_metric_4"
        for row in paper_figure_data["result_table_rows"]
    )
    assert figure_manifest["main_figure_names"] == [
        "main_tm_delta_comparison.png",
        "main_ablation_effects.png",
        "key_result_table.png",
    ]
    assert figure_manifest["blocked_figures"] == []
