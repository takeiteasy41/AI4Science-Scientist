import hashlib
import json
import subprocess
import sys
import importlib
from pathlib import Path

import core.multimodal_paper as multimodal_paper_module
from core.multimodal_paper import (
    _merge_preferred_mappings,
    _collect_pdf_output_summary,
    _find_generated_pdf,
    prepare_multimodal_project,
    run_multimodal_pdf_generation,
)
from core.settings import Config


def test_prepare_multimodal_project_exports_local_package(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nA local markdown draft.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps(
            {
                "rmsd_mean": 1.25,
                "baseline_single_rmsd_mean": 1.75,
                "improvement_over_baseline_rmsd_mean": 0.5,
            }
        ),
        encoding="utf-8",
    )

    structured_metrics_path = artifact_root / "structured_metrics.json"
    structured_metrics_path.write_text(
        json.dumps(
            {
                "metrics": {
                    "oracle_two_head_rmsd_mean": 1.10,
                    "peak_cuda_memory_allocated_mb": 42.0,
                }
            }
        ),
        encoding="utf-8",
    )

    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "local_proxy"}),
        encoding="utf-8",
    )

    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "demo.py"}),
        encoding="utf-8",
    )

    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nA canonical report.\n", encoding="utf-8")

    experiment_results = {
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "structured_metrics_json": str(structured_metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "rmsd_mean": 1.25,
                        "baseline_single_rmsd_mean": 1.75,
                    },
                },
                "runtime_seconds": 12.5,
                "peak_cuda_memory_allocated_mb": 42.0,
            }
        },
        "key_findings": [
            "The exported model improves RMSD relative to baseline.",
            "Artifacts were mirrored into a local multimodal paper package.",
        ],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Conditioned structure generation reduces RMSD.",
        domain="protein_structure",
        domain_metadata={
            "domain_key": "materials_design",
            "domain_context": {
                "name": "Materials Design",
                "focus": "Property prediction and inverse design",
                "key_gaps": ["multi-objective optimization"],
            },
            "domain_keywords": "materials, bandgap, stability",
            "search_keywords": "materials design, bandgap prediction, inverse design",
            "detected_language": "English",
        },
        experiment_id="exp_local_001",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    assert project_dir.exists()
    normalized_paper = (project_dir / "paper.md").read_text(encoding="utf-8")
    assert normalized_paper.startswith("# Test Paper")
    assert "## Methodology" in normalized_paper
    assert "## Experiments" in normalized_paper
    assert "## Conclusion" in normalized_paper
    assert not (project_dir / "final_generated_paper.md").exists()
    assert (project_dir / "research_idea.md").exists()
    assert (project_dir / "experiment_materials_handoff.json").exists()
    assert (project_dir / "research_packet.json").exists()
    assert (project_dir / "evidence_ledger.json").exists()
    assert (project_dir / "writeup_inputs" / "manifest.json").exists()
    assert (project_dir / "writeup_inputs" / "shared_context.json").exists()
    assert (project_dir / "writeup_inputs" / "appendix_support.json").exists()
    assert (project_dir / "writeup_inputs" / "core_brief.json").exists()
    assert (project_dir / "writeup_inputs" / "section_briefs.json").exists()
    assert (project_dir / "writeup_inputs" / "appendix_brief.json").exists()
    assert (project_dir / "writeup_inputs" / "reflection_brief.json").exists()
    assert (
        project_dir / "writeup_inputs" / "sections" / "methodology.json"
    ).exists()
    assert (project_dir / "auto_plot_aggregator.py").exists()
    assert not (project_dir / "figures" / "numeric_metric_overview.png").exists()
    assert (project_dir / "figures" / "appendix_repro_table.png").exists()

    shared_context = json.loads(
        (project_dir / "writeup_inputs" / "shared_context.json").read_text(
            encoding="utf-8"
        )
    )
    core_brief = json.loads(
        (project_dir / "writeup_inputs" / "core_brief.json").read_text(
            encoding="utf-8"
        )
    )
    idea_markdown = (project_dir / "research_idea.md").read_text(encoding="utf-8")

    assert shared_context["domain_key"] == "materials_design"
    assert shared_context["domain_context"]["name"] == "Materials Design"
    assert shared_context["domain_keywords"] == ["materials", "bandgap", "stability"]
    assert shared_context["search_keywords"] == [
        "materials design",
        "bandgap prediction",
        "inverse design",
    ]
    assert core_brief["domain_key"] == "materials_design"
    assert core_brief["domain_context"]["focus"] == "Property prediction and inverse design"
    assert shared_context["paper_title"] == "Structured Evaluation of an AI4S Hypothesis for Materials Design"
    assert "domain_key: materials_design" in idea_markdown

    research_summary = json.loads(
        (project_dir / "logs" / "0-run" / "research_summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert "best node" in research_summary
    assert research_summary["best node"]["metric"]["rmsd_mean"] == 1.25

    ablation_summary = json.loads(
        (project_dir / "logs" / "0-run" / "ablation_summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert isinstance(ablation_summary, list)
    assert ablation_summary
    assert "ablation_name" in ablation_summary[0]

    manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["experiment_id"] == "exp_local_001"
    assert manifest["paper_path"] == str(project_dir / "paper.md")
    assert manifest["source_paper_path"] == str(paper_path.resolve())
    assert manifest["paper_source_mode"] == "existing_markdown"
    assert manifest["experiment_materials_handoff_json"] == str(
        project_dir / "experiment_materials_handoff.json"
    )
    assert manifest["research_packet_json"] == str(project_dir / "research_packet.json")
    assert manifest["evidence_ledger_json"] == str(project_dir / "evidence_ledger.json")
    assert manifest["writeup_inputs_manifest_json"] == str(
        project_dir / "writeup_inputs" / "manifest.json"
    )
    assert manifest["plot_generation"]["success"] is False
    assert manifest["plot_generation"]["main_figure_names"] == []
    assert (project_dir / "artifacts" / "metrics.json").exists()
    writeup_manifest = json.loads(
        (project_dir / "writeup_inputs" / "manifest.json").read_text(encoding="utf-8")
    )
    assert writeup_manifest["shared_context_json"] == "shared_context.json"
    assert writeup_manifest["appendix_support_json"] == "appendix_support.json"
    assert writeup_manifest["research_packet_json"] == "../research_packet.json"
    assert writeup_manifest["evidence_ledger_json"] == "../evidence_ledger.json"
    assert writeup_manifest["section_inputs"]["abstract"] == "sections/abstract.json"
    assert result["paper_path"] == str(project_dir / "paper.md")
    assert result["paper_source_mode"] == "existing_markdown"
    assert result["final_closure_json"] == str(project_dir / "final_closure.json")
    assert result["experiment_materials_handoff_json"] == str(
        project_dir / "experiment_materials_handoff.json"
    )
    assert result["research_packet_json"] == str(project_dir / "research_packet.json")
    assert result["evidence_ledger_json"] == str(project_dir / "evidence_ledger.json")
    assert result["writeup_inputs_manifest_json"] == str(
        project_dir / "writeup_inputs" / "manifest.json"
    )
    assert result["figure_names"] == []


def test_prepare_multimodal_project_uses_generic_appendix_copy_for_non_protein_domain(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nA local markdown draft.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps(
            {
                "bandgap_mean": 1.25,
                "baseline_bandgap_mean": 1.75,
                "bandgap_delta_mean": 0.5,
            }
        ),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "materials_slice"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "demo.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nA canonical report.\n", encoding="utf-8")

    experiment_results = {
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "bandgap_mean": 1.25,
                        "baseline_bandgap_mean": 1.75,
                    },
                }
            }
        },
        "key_findings": [
            "The exported model improves the bandgap target relative to baseline."
        ],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Conditioned property prediction improves bandgap control.",
        domain="materials_design",
        domain_metadata={
            "domain_key": "materials_design",
            "domain_context": {
                "name": "Materials Design",
                "focus": "Property prediction and inverse design",
                "key_gaps": ["multi-objective optimization"],
                "paper_adapter": {
                    "plotting": {
                        "metric_semantics": {
                            "preferred_metric_tokens": ["bandgap"],
                            "metric_label_map": {
                                "bandgap_delta_mean": "Bandgap delta mean"
                            },
                        }
                    }
                },
            },
            "domain_keywords": "materials, bandgap, stability",
            "search_keywords": "materials design, bandgap prediction, inverse design",
            "detected_language": "English",
        },
        experiment_id="exp_materials_generic_copy",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    artifact_plan = json.loads(
        (project_dir / "artifact_plan.json").read_text(encoding="utf-8")
    )
    appendix_support = json.loads(
        (project_dir / "writeup_inputs" / "appendix_support.json").read_text(
            encoding="utf-8"
        )
    )

    serialized_artifact_plan = json.dumps(artifact_plan, ensure_ascii=False).lower()
    serialized_appendix = json.dumps(appendix_support, ensure_ascii=False).lower()
    protocol_fields = {
        str(row.get("field", "") or "").strip()
        for row in appendix_support.get("protocol_rows", [])
        if isinstance(row, dict)
    }

    assert "tm-score" not in serialized_artifact_plan
    assert "homology" not in serialized_artifact_plan
    assert "memory bank" not in serialized_appendix
    assert "pair-bias" not in serialized_appendix
    assert "control_rule" in protocol_fields
    assert "reference_pool" in protocol_fields


def test_prepare_multimodal_project_does_not_use_placeholder_figures_as_success_path(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)
    monkeypatch.setattr(
        "core.multimodal_paper._run_local_plot_aggregator",
        lambda project_dir: (False, "simulated plot failure"),
    )

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text(
        "# Test Paper\n\n## Abstract\nA local markdown draft.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 1.25, "baseline_single_rmsd_mean": 1.75}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "local_proxy"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "demo.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nA canonical report.\n", encoding="utf-8")

    experiment_results = {
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "rmsd_mean": 1.25,
                        "baseline_single_rmsd_mean": 1.75,
                    },
                },
            }
        },
        "key_findings": ["Plotting failed, but the package should stay honest."],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Conditioned structure generation reduces RMSD.",
        domain="protein_structure",
        experiment_id="exp_local_plot_fail",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    section_briefs = json.loads(
        (project_dir / "writeup_inputs" / "section_briefs.json").read_text(
            encoding="utf-8"
        )
    )
    figures_dir = project_dir / "figures"

    assert result["plot_generation_success"] is False
    assert result["figure_names"] == []
    assert manifest["plot_generation"]["success"] is False
    assert (
        "no placeholder main-paper figures were generated"
        in manifest["plot_generation"]["output"]
    )
    assert section_briefs["sections"]["experiments"]["figure_refs"] == []
    assert not figures_dir.exists() or not list(figures_dir.glob("*.png"))


def test_prepare_multimodal_project_builds_seed_markdown_without_upstream_draft(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Seeded multimodal packaging can proceed without a legacy markdown draft.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.42,
                    "baseline_single_rmsd_mean": 0.58,
                },
                "observed_device": "cuda:0",
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.42},
                }
            },
            "stage4_exploration_summary": {
                "novelty_note": {
                    "summary": "Structured novelty evidence was exported for the seed draft.",
                }
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "full_model",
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
                    "ablation_name": "full_model",
                    "component": "full_model",
                    "rmsd_mean": 0.42,
                    "notes": "best controlled variant",
                }
            ],
        },
        "key_findings": [
            "The structured seed draft should be sufficient for multimodal hydration."
        ],
        "stages": {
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
                            "relevance_reason": "Representative earlier protein-structure prediction reference.",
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
                            "relevance_reason": "Phyre is a useful server-style baseline and historical reference point.",
                        },
                        {
                            "title": "Protein complex prediction with AlphaFold-Multimer",
                            "authors": ["Richard Evans", "John Jumper"],
                            "year": 2021,
                            "venue": "bioRxiv",
                            "doi": "10.1101/2021.10.04.463034",
                            "url": "https://doi.org/10.1101/2021.10.04.463034",
                            "citation_count": 3900,
                            "relevance_score": 8.6,
                            "domain_keyword_score": 8.5,
                            "publication_types": ["preprint"],
                            "relevance_reason": "Useful but secondary protein-complex extension relative to the main structure-prediction story.",
                        },
                        {
                            "title": "Protein Structure Prediction Methods.",
                            "authors": ["Review Author"],
                            "year": 2026,
                            "venue": "Advances in experimental medicine and biology",
                            "doi": "10.1007/978-3-032-07511-6_1",
                            "url": "https://doi.org/10.1007/978-3-032-07511-6_1",
                            "citation_count": 5,
                            "relevance_score": 10.0,
                            "domain_keyword_score": 5.3,
                            "publication_types": ["book-chapter"],
                            "relevance_reason": "Generic review article that should not outrank flagship papers.",
                        },
                    ]
                },
                "domain": "protein_structure",
            }
        },
    }

    result = prepare_multimodal_project(
        goal="Prepare a paper package directly from structured experiment outputs.",
        hypothesis="Original hypothesis should be overridden by the paper-facing closure hypothesis.",
        domain="protein_structure",
        experiment_id="exp_seed_only",
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "recommended_next_action": "proceed_to_paper_generation",
        },
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    paper_text = (project_dir / "paper.md").read_text(encoding="utf-8")
    manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(
            encoding="utf-8"
        )
    )

    assert result["paper_source_mode"] == "seed_from_context"
    assert manifest["paper_source_mode"] == "seed_from_context"
    assert manifest["source_paper_path"] == ""
    assert manifest["paper_path"] == str(project_dir / "paper.md")
    assert "## Abstract" in paper_text
    assert "## Introduction" in paper_text
    assert "## Related Work" in paper_text
    assert "## Methodology" in paper_text
    assert "## Experiments" in paper_text
    assert "## Conclusion" in paper_text
    assert "Seeded multimodal packaging can proceed without a legacy markdown draft." in paper_text
    assert "This package summarizes" not in paper_text
    assert "multimodal paper pipeline" not in paper_text
    assert "proceed_to_paper_generation" not in paper_text
    assert "host recommendation" not in paper_text
    assert r"\citep{" in paper_text

    introduction_input = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "introduction.json").read_text(
            encoding="utf-8"
        )
    )
    experiments_input = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )
    assert introduction_input["writing_goal"]
    assert introduction_input["story_beats"]
    assert "this package" in [item.lower() for item in introduction_input["avoid_phrases"]]
    assert experiments_input["evidence_digest"]
    assert "raw metric dumps" not in experiments_input["draft_markdown"].lower()
    related_work_input = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "related_work.json").read_text(
            encoding="utf-8"
        )
    )
    assert related_work_input["reference_candidates"]
    assert r"\citep{" in related_work_input["draft_markdown"]
    reference_titles = [item["title"] for item in related_work_input["reference_candidates"]]
    assert reference_titles[:4] == [
        "Highly accurate protein structure prediction with AlphaFold",
        "Accurate prediction of protein structures and interactions using a three-track neural network",
        "The PSIPRED protein structure prediction server",
        "Protein structure prediction on the Web: a case study using the Phyre server",
    ]
    assert related_work_input["draft_markdown"].count(
        "Recent end-to-end structure prediction advances are exemplified by"
    ) == 1
    assert "Protein complex prediction with AlphaFold-Multimer" not in related_work_input["draft_markdown"]
    assert related_work_input["secondary_reference_candidates"]
    assert (
        related_work_input["secondary_reference_candidates"][0]["title"]
        == "Protein complex prediction with AlphaFold-Multimer"
    )

    shared_context = json.loads(
        (project_dir / "writeup_inputs" / "shared_context.json").read_text(
            encoding="utf-8"
        )
    )
    core_brief = json.loads(
        (project_dir / "writeup_inputs" / "core_brief.json").read_text(
            encoding="utf-8"
        )
    )
    section_briefs = json.loads(
        (project_dir / "writeup_inputs" / "section_briefs.json").read_text(
            encoding="utf-8"
        )
    )
    reflection_brief = json.loads(
        (project_dir / "writeup_inputs" / "reflection_brief.json").read_text(
            encoding="utf-8"
        )
    )
    appendix_support = json.loads(
        (project_dir / "writeup_inputs" / "appendix_support.json").read_text(
            encoding="utf-8"
        )
    )
    assert core_brief["paper_facing_hypothesis"] == (
        "Seeded multimodal packaging can proceed without a legacy markdown draft."
    )
    assert "artifact_path_index" not in shared_context
    assert "copied_stage_artifacts" not in shared_context
    assert "copied_executable_sources" not in shared_context
    assert "all_numeric_metrics" not in shared_context
    assert section_briefs["sections"]["experiments"]["figure_refs"]
    assert "draft_markdown" not in section_briefs["sections"]["introduction"]
    assert reflection_brief["paper_facing_hypothesis"] == core_brief["paper_facing_hypothesis"]
    assert shared_context["reference_candidates"]
    assert shared_context["secondary_reference_candidates"]
    assert appendix_support["reference_candidates"]
    assert appendix_support["secondary_reference_candidates"]
    assert appendix_support["reference_notes_markdown"]
    assert appendix_support["secondary_reference_notes_markdown"]


def test_prepare_multimodal_project_uses_reference_story_adapter_for_non_protein_domains(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"bandgap_mean": 1.25, "baseline_bandgap_mean": 1.75}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "materials_slice"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"entrypoint": "train.py"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nMaterials-domain report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Graph-based inductive bias improves materials-property prediction under a controlled benchmark.",
            },
            "final_result_summary": {
                "metrics": {
                    "bandgap_mean": 1.25,
                    "baseline_bandgap_mean": 1.75,
                }
            },
            "stage_metrics_summary": {
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"bandgap_mean": 1.25},
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"bandgap_mean": 1.25},
                    "artifact_paths": {},
                }
            ],
            "ablation_rows": [],
        },
        "key_findings": [
            "Graph-aware structure improves the exported materials benchmark."
        ],
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {
                        "bandgap_mean": 1.25,
                        "baseline_bandgap_mean": 1.75,
                    },
                }
            },
            "literature": {
                "review": "Local materials literature review available.",
                "extraction_db": {
                    "detailed_extractions": [
                        {
                            "title": "M3GNet: A universal interatomic potential for materials",
                            "authors": ["Chen", "Ong"],
                            "year": 2022,
                            "venue": "Nature Computational Science",
                            "doi": "10.1038/s43588-022-00349-3",
                            "url": "https://doi.org/10.1038/s43588-022-00349-3",
                            "citation_count": 2500,
                            "relevance_score": 9.6,
                            "domain_keyword_score": 9.8,
                            "relevance_reason": "Strong universal materials baseline.",
                        },
                        {
                            "title": "Crystal Graph Convolutional Neural Networks for an Accurate and Interpretable Prediction of Material Properties",
                            "authors": ["Xie", "Grossman"],
                            "year": 2018,
                            "venue": "Physical Review Letters",
                            "doi": "10.1103/PhysRevLett.120.145301",
                            "url": "https://doi.org/10.1103/PhysRevLett.120.145301",
                            "citation_count": 4200,
                            "relevance_score": 9.2,
                            "domain_keyword_score": 9.4,
                            "relevance_reason": "Canonical CGCNN baseline.",
                        },
                        {
                            "title": "Graph Networks as a Universal Machine Learning Framework for Molecules and Crystals",
                            "authors": ["Chen", "Ye"],
                            "year": 2019,
                            "venue": "Chemistry of Materials",
                            "doi": "10.1021/acs.chemmater.9b01294",
                            "url": "https://doi.org/10.1021/acs.chemmater.9b01294",
                            "citation_count": 3200,
                            "relevance_score": 8.9,
                            "domain_keyword_score": 9.0,
                            "relevance_reason": "MEGNet-style graph baseline.",
                        },
                        {
                            "title": "Materials Design Methods.",
                            "authors": ["Review Author"],
                            "year": 2025,
                            "venue": "SpringerReference",
                            "doi": "10.1000/materials-review",
                            "url": "https://doi.org/10.1000/materials-review",
                            "citation_count": 10,
                            "relevance_score": 10.0,
                            "domain_keyword_score": 5.0,
                            "publication_types": ["book-chapter"],
                            "relevance_reason": "Generic review article that should be filtered.",
                        },
                    ]
                },
                "domain": "materials_design",
            },
        },
    }

    result = prepare_multimodal_project(
        goal="Prepare a materials-domain paper package from structured experiment outputs.",
        hypothesis="Fallback hypothesis.",
        domain="materials_design",
        domain_metadata={
            "domain_key": "materials_design",
            "domain_context": {
                "name": "Materials Design",
                "focus": "Property prediction and inverse design",
                "key_gaps": ["formation-energy ranking"],
                "paper_adapter": {
                    "references": {
                        "use_default_story_priority": False,
                        "story_priority": [
                            {
                                "tag": "m3gnet",
                                "patterns": ["m3gnet"],
                                "bonus": 42,
                                "label": "M3GNet",
                            },
                            {
                                "tag": "cgcnn",
                                "patterns": [
                                    "crystal graph convolutional neural networks",
                                    "cgcnn",
                                ],
                                "bonus": 38,
                                "label": "CGCNN",
                            },
                            {
                                "tag": "megnet",
                                "patterns": [
                                    "graph networks as a universal machine learning framework",
                                    "megnet",
                                ],
                                "bonus": 34,
                                "label": "MEGNet",
                            },
                        ],
                        "story_order": ["m3gnet", "cgcnn", "megnet"],
                        "story_labels": {"megnet": "MEGNet"},
                        "keyword_bonus_patterns": ["m3gnet", "cgcnn", "megnet"],
                        "keyword_bonus_value": 5,
                        "generic_title_filters": ["materials design methods."],
                        "lead_sentence_template": "Representative materials-property predictors include {cited_refs}.",
                        "support_sentence_template": "Additional graph-based baselines include {cited_refs}.",
                    }
                },
            },
            "domain_keywords": "materials, bandgap, stability",
            "search_keywords": "materials design, bandgap prediction, graph neural network",
            "detected_language": "English",
        },
        experiment_id="exp_materials_reference_adapter",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path="",
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    related_work_input = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "related_work.json").read_text(
            encoding="utf-8"
        )
    )

    reference_titles = [
        item["title"] for item in related_work_input["reference_candidates"]
    ]
    assert reference_titles[:3] == [
        "M3GNet: A universal interatomic potential for materials",
        "Crystal Graph Convolutional Neural Networks for an Accurate and Interpretable Prediction of Material Properties",
        "Graph Networks as a Universal Machine Learning Framework for Molecules and Crystals",
    ]
    assert "Materials Design Methods." not in reference_titles
    assert (
        "Representative materials-property predictors include"
        in related_work_input["draft_markdown"]
    )
    assert (
        "Recent end-to-end structure prediction advances are exemplified by"
        not in related_work_input["draft_markdown"]
    )


def test_pdf_output_summary_prefers_stable_final_pdf(tmp_path):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()

    final_pdf = project_dir / f"{project_dir.name}.pdf"
    final_pdf.write_bytes(b"%PDF-final")

    attempt_dir = project_dir / "pdf_attempts"
    attempt_dir.mkdir()
    (attempt_dir / f"{project_dir.name}.attempt_00.pdf").write_bytes(b"%PDF-attempt")

    archive_dir = project_dir / "pdf_archive" / "20260414_190000"
    archive_dir.mkdir(parents=True)
    (archive_dir / "legacy_copy.pdf").write_bytes(b"%PDF-legacy")

    summary = _collect_pdf_output_summary(project_dir)

    assert summary["final_pdf_path"] == str(final_pdf)
    assert summary["attempt_pdf_count"] == 1
    assert summary["attempt_pdf_paths"] == [
        str(attempt_dir / f"{project_dir.name}.attempt_00.pdf")
    ]
    assert summary["latest_archive_dir"] == str(archive_dir)
    assert summary["latest_archived_pdf_paths"] == [str(archive_dir / "legacy_copy.pdf")]
    assert _find_generated_pdf(project_dir) == str(final_pdf)


def test_run_multimodal_pdf_generation_missing_entrypoint_still_returns_status_path(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    missing_entrypoint = tmp_path / "missing_cli.py"

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        missing_entrypoint,
    )

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    expected_status_path = project_dir / "multimodal_pdf_status.json"
    assert result["success"] is False
    assert result["pipeline_completed_successfully"] is False
    assert result["pdf_artifact_available"] is False
    assert result["status_path"] == str(expected_status_path)
    assert expected_status_path.exists()


def test_run_multimodal_pdf_generation_timeout_keeps_partial_output(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )

    def _fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=["python", "cli.py"],
            timeout=7,
            output="partial stdout from timeout",
            stderr="partial stderr from timeout",
        )

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["success"] is False
    assert result["pipeline_completed_successfully"] is False
    assert result["pdf_artifact_available"] is False
    assert result["timed_out"] is True
    assert result["timeout_seconds"] > 0
    assert "partial stdout from timeout" in result["stdout_tail"]
    assert "partial stderr from timeout" in result["stderr_tail"]


def test_run_multimodal_pdf_generation_timeout_keeps_current_attempt_pdf_without_republishing(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    attempt_dir = project_dir / "pdf_attempts"
    attempt_dir.mkdir(parents=True)
    paper_md = project_dir / "paper.md"
    paper_md.write_text("# Attempt Source\n", encoding="utf-8")
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")
    attempt_pdf = attempt_dir / f"{project_dir.name}.attempt_00.pdf"
    expected_hash = hashlib.sha256("# Attempt Source\n".encode("utf-8")).hexdigest()

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )

    def _fake_run(*args, **kwargs):
        del args, kwargs
        attempt_pdf.write_bytes(b"%PDF-partial")
        raise subprocess.TimeoutExpired(
            cmd=["python", "cli.py"],
            timeout=7,
            output="partial stdout from timeout",
            stderr="partial stderr from timeout",
        )

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["timed_out"] is True
    assert result["success"] is False
    assert result["pipeline_completed_successfully"] is False
    assert result["pdf_artifact_available"] is True
    assert result.get("fallback_used", False) is False
    assert result.get("fallback_mode", "") == ""
    assert result["recovered_pdf_without_pipeline_success"] is True
    assert result["attempts"][0]["pipeline_completed_successfully"] is False
    assert result["attempts"][0]["pdf_artifact_available"] is True
    assert result["source_markdown_path"] == str(paper_md)
    assert result["source_markdown_sha256"] == expected_hash
    assert result["attempts"][0]["source_markdown_path"] == str(paper_md)
    assert result["attempts"][0]["source_markdown_sha256"] == expected_hash
    assert result["pdf_artifact_origin"] == "attempt_pdf"
    attempt_pdf_records = result["attempts"][0]["pdf_output_source_hashes"]
    assert any(
        record["pdf_path"] == str(attempt_pdf)
        and record["pdf_kind"] == "attempt_pdf"
        and record["source_markdown_sha256"] == expected_hash
        for record in attempt_pdf_records
    )
    assert result["final_pdf_path"] == ""
    assert Path(result["pdf_path"]).resolve() == attempt_pdf.resolve()


def test_run_multimodal_pdf_generation_returncode_one_recovers_pdf_without_marking_pipeline_success(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")
    attempt_dir = project_dir / "pdf_attempts"
    attempt_dir.mkdir(parents=True)
    attempt_pdf = attempt_dir / f"{project_dir.name}.attempt_00.pdf"

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )

    def _fake_run(*args, **kwargs):
        del args, kwargs
        attempt_pdf.write_bytes(b"%PDF-partial")

        class _Result:
            returncode = 1
            stdout = "process returned non-zero"
            stderr = "but emitted a recoverable PDF"

        return _Result()

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["success"] is False
    assert result["pipeline_completed_successfully"] is False
    assert result["pdf_artifact_available"] is True
    assert result.get("fallback_used", False) is False
    assert result.get("fallback_mode", "") == ""
    assert result["recovered_pdf_without_pipeline_success"] is True
    assert result["pdf_artifact_origin"] == "attempt_pdf"
    assert result["attempts"][0]["pipeline_completed_successfully"] is False
    assert result["attempts"][0]["pdf_artifact_available"] is True
    assert result["final_pdf_path"] == ""
    assert Path(result["pdf_path"]).resolve() == attempt_pdf.resolve()


def test_run_multimodal_pdf_generation_does_not_republish_stale_archive_or_root_pdf(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    paper_md = project_dir / "paper.md"
    paper_md.write_text("# Current Draft\n", encoding="utf-8")
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")

    stale_root_pdf = project_dir / f"{project_dir.name}.pdf"
    stale_root_pdf.write_bytes(b"%PDF-stale-root")
    archive_dir = project_dir / "pdf_archive" / "20260512_000000"
    archive_dir.mkdir(parents=True)
    stale_archive_pdf = archive_dir / "legacy_copy.pdf"
    stale_archive_pdf.write_bytes(b"%PDF-stale-archive")

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )

    def _fake_run(*args, **kwargs):
        del args, kwargs
        raise subprocess.TimeoutExpired(
            cmd=["python", "cli.py"],
            timeout=7,
            output="partial stdout from timeout",
            stderr="partial stderr from timeout",
        )

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["success"] is False
    assert result["pipeline_completed_successfully"] is False
    assert result["pdf_artifact_available"] is False
    assert result["pdf_path"] == ""
    assert result["final_pdf_path"] == ""
    assert result.get("fallback_used", False) is False
    assert result["pdf_output_source_hashes"] == []
    assert stale_root_pdf.read_bytes() == b"%PDF-stale-root"
    assert stale_archive_pdf.read_bytes() == b"%PDF-stale-archive"


def test_run_multimodal_pdf_generation_respects_force_no_writing_flag(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")
    final_pdf = project_dir / f"{project_dir.name}.pdf"
    final_pdf.write_bytes(b"%PDF-final")

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )
    monkeypatch.setattr(
        "core.multimodal_paper.PaperConfig.MULTIMODAL_FORCE_NO_WRITING",
        True,
    )

    recorded = {}

    def _fake_run(command, **kwargs):
        recorded["command"] = command
        final_pdf.write_bytes(b"%PDF-final-refreshed")

        class _Result:
            returncode = 0
            stdout = "deterministic fallback"
            stderr = ""

        return _Result()

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["success"] is True
    assert result["no_writing"] is True
    assert "--mode" not in recorded["command"]
    assert "--model-agg-plots" not in recorded["command"]
    assert "--plot-reflections" not in recorded["command"]
    assert "--no-writing" in recorded["command"]


def test_run_multimodal_pdf_generation_passes_preserve_existing_markdown_flag(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    paper_md = project_dir / "paper.md"
    paper_md.write_text("# Preserved Draft\n", encoding="utf-8")
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")
    final_pdf = project_dir / f"{project_dir.name}.pdf"
    final_pdf.write_bytes(b"%PDF-final")
    expected_hash = hashlib.sha256("# Preserved Draft\n".encode("utf-8")).hexdigest()

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )
    monkeypatch.setattr(
        "core.multimodal_paper.PaperConfig.MULTIMODAL_FORCE_NO_WRITING",
        False,
    )
    monkeypatch.setattr(
        "core.multimodal_paper.PaperConfig.MULTIMODAL_PRESERVE_EXISTING_MARKDOWN",
        True,
    )

    recorded = {}

    def _fake_run(command, **kwargs):
        recorded["command"] = command
        final_pdf.write_bytes(b"%PDF-final-refreshed")

        class _Result:
            returncode = 0
            stdout = "deterministic fallback"
            stderr = ""

        return _Result()

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["success"] is True
    assert result["no_writing"] is True
    assert result["preserve_existing_markdown"] is True
    assert result["source_markdown_path"] == str(paper_md)
    assert result["source_markdown_sha256"] == expected_hash
    assert result["attempts"][0]["source_markdown_path"] == str(paper_md)
    assert result["attempts"][0]["source_markdown_sha256"] == expected_hash
    assert result["pdf_output_source_hashes"] == [
        {
            "pdf_path": str(final_pdf),
            "pdf_kind": "final_pdf",
            "source_markdown_path": str(paper_md),
            "source_markdown_sha256": expected_hash,
        }
    ]
    assert "--no-writing" in recorded["command"]
    assert "--preserve-existing-markdown" in recorded["command"]


def test_run_multimodal_pdf_generation_uses_final_generated_paper_when_paper_md_missing(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    final_generated_paper = project_dir / "final_generated_paper.md"
    final_generated_paper.write_text("# Generated Draft\n", encoding="utf-8")
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")
    final_pdf = project_dir / f"{project_dir.name}.pdf"
    final_pdf.write_bytes(b"%PDF-final")
    expected_hash = hashlib.sha256("# Generated Draft\n".encode("utf-8")).hexdigest()

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )

    def _fake_run(command, **kwargs):
        del command, kwargs
        final_pdf.write_bytes(b"%PDF-final-refreshed")

        class _Result:
            returncode = 0
            stdout = "compiled from final_generated_paper"
            stderr = ""

        return _Result()

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert result["success"] is True
    assert result["source_markdown_path"] == str(final_generated_paper)
    assert result["source_markdown_sha256"] == expected_hash
    assert result["attempts"][0]["source_markdown_path"] == str(final_generated_paper)
    assert result["attempts"][0]["source_markdown_sha256"] == expected_hash


def test_run_multimodal_pdf_generation_retries_until_success(
    tmp_path,
    monkeypatch,
):
    project_dir = tmp_path / "final_paper_package"
    project_dir.mkdir()
    entrypoint = tmp_path / "cli.py"
    entrypoint.write_text("print('stub')\n", encoding="utf-8")
    final_pdf = project_dir / f"{project_dir.name}.pdf"
    attempt_dir = project_dir / "pdf_attempts"
    attempt_dir.mkdir()

    monkeypatch.setattr(
        "core.multimodal_paper.MULTIMODAL_WRITEUP_ENTRYPOINT",
        entrypoint,
    )
    monkeypatch.setattr(
        "core.multimodal_paper.PaperConfig.MULTIMODAL_RETRY_ATTEMPTS",
        2,
    )
    monkeypatch.setattr(
        "core.multimodal_paper.PaperConfig.MULTIMODAL_RETRY_BACKOFF_SECONDS",
        0,
    )

    calls = {"count": 0}

    def _fake_run(command, **kwargs):
        del command, kwargs
        calls["count"] += 1
        if calls["count"] == 1:
            class _FailedResult:
                returncode = 1
                stdout = "first attempt failed"
                stderr = "temporary failure"

            return _FailedResult()

        final_pdf.write_bytes(b"%PDF-final")

        class _SucceededResult:
            returncode = 0
            stdout = "second attempt succeeded"
            stderr = ""

        return _SucceededResult()

    monkeypatch.setattr("core.multimodal_paper.subprocess.run", _fake_run)

    result = run_multimodal_pdf_generation(project_dir=project_dir)

    assert calls["count"] == 2
    assert result["success"] is True
    assert result["attempt_count"] == 2
    assert result["retry_attempts_configured"] == 2
    assert len(result["attempts"]) == 2
    assert result["attempts"][0]["success"] is False
    assert result["attempts"][1]["success"] is True


def test_prepare_multimodal_project_prefers_final_closure_payload_and_exports_sources(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.42}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "apo_holo_paired_set"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n", encoding="utf-8")

    copied_entrypoint = tmp_path / "final_bundle" / "generated" / "stage5_component_ablation.py"
    copied_entrypoint.parent.mkdir(parents=True, exist_ok=True)
    copied_entrypoint.write_text(
        "torch.manual_seed(7)\nDEVICE = 'cuda'\n",
        encoding="utf-8",
    )

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "A paper-facing reconciled hypothesis that matches the executed ablation path.",
                "source": "terminal_closure_reconciliation",
            },
            "executed_parameter_summary": {
                "extraction_method": "project_llm_extraction",
                "entrypoints": [str(copied_entrypoint)],
                "parameters": [
                    {"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"},
                    {"name": "device", "value": "cuda", "evidence": "DEVICE = 'cuda'"},
                ],
                "notes": [],
            },
            "executable_sources": {
                "bundle_dir": str(copied_entrypoint.parent),
                "entries": [
                    {
                        "original_path": "/workspace/project/results/scope/stage5/generated/stage5_component_ablation.py",
                        "copied_path": str(copied_entrypoint),
                        "relative_path": "generated/stage5_component_ablation.py",
                    }
                ],
            },
            "final_result_summary": {
                "metrics": {"rmsd_mean": 0.42},
                "observed_device": "cuda:0",
            },
            "stage_metrics_summary": {
                "stage4_research_exploration": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.45},
                    "report_excerpt": "Stage 4 summary excerpt.",
                    "artifact_paths": {"report_md": "/workspace/project/results/demo/stage4/report.md"},
                },
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.42},
                    "report_excerpt": "Stage 5 summary excerpt.",
                    "artifact_paths": {"report_md": "/workspace/project/results/demo/stage5/report.md"},
                },
            },
            "stage4_exploration_summary": {
                "exploration_manifest": {"summary": "Stage 4 exploration closure payload."},
                "novelty_note": {
                    "summary": "Stage 4 novelty closure summary.",
                    "interpretation": "the added branch helps on coherent template families.",
                },
                "multi_dataset_validation": [{"dataset_id": "demo::nmr"}],
                "report_insight": "Stage 4 report insight from the closure bundle.",
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "conditional_latent_ensemble",
                        "rmsd_mean": 0.42,
                        "delta_vs_full": 0.0,
                        "notes": "best held-out result",
                    },
                    {
                        "component": "state_conditioning_removed",
                        "rmsd_mean": 0.51,
                        "delta_vs_full": 0.09,
                        "notes": "degrades under controlled removal",
                    },
                ],
                "component_comparison": {
                    "state_conditioning_removed": {
                        "signal": 0.09,
                        "interpretation": "worse than full model",
                    }
                },
                "controlled_fairness_check": {
                    "same_dataset": True,
                    "same_budget": True,
                    "summary": "Matched dataset and budget.",
                },
            },
            "artifact_path_index": {
                "canonical_artifacts": {
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                },
                "host_run": {
                    "run_summary_json": str(tmp_path / "run_summary.json"),
                    "host_status_json": str(tmp_path / "host_run_status.json"),
                    "final_closure_json": str(tmp_path / "shared" / "final_closure.json"),
                },
            },
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {"rmsd_mean": 0.42},
                }
            }
        },
        "key_findings": ["State conditioning removal degrades RMSD."],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_local_002",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    assert "reconciled hypothesis" in (project_dir / "research_idea.md").read_text(
        encoding="utf-8"
    )
    assert (project_dir / "final_closure.json").exists()
    assert (
        project_dir / "artifacts" / "generated" / "stage5_component_ablation.py"
    ).exists()

    ablation_summary = json.loads(
        (project_dir / "logs" / "0-run" / "ablation_summary.json").read_text(
            encoding="utf-8"
        )
    )
    research_summary = json.loads(
        (project_dir / "logs" / "0-run" / "research_summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert ablation_summary[0]["ablation_name"] == "conditional_latent_ensemble"
    assert (
        research_summary["best node"]["analysis"]["stage_metrics_summary"][
            "stage5_component_ablation"
        ]["key_metrics"]["rmsd_mean"]
        == 0.42
    )
    assert (
        research_summary["best node"]["analysis"]["stage4_exploration_summary"][
            "novelty_note"
        ]["summary"]
        == "Stage 4 novelty closure summary."
    )
    manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["hypothesis"].startswith("A paper-facing reconciled hypothesis")
    assert manifest["copied_executable_sources"][0]["relative_path"].replace("\\", "/") == (
        "generated/stage5_component_ablation.py"
    )
    assert manifest["final_closure_consumed"] is True
    assert manifest["closure_artifact_path_index"]["host_run"]["run_summary_json"] == str(
        tmp_path / "run_summary.json"
    )
    assert manifest["closure_artifact_path_index"]["host_run"]["host_status_json"] == str(
        tmp_path / "host_run_status.json"
    )


def test_prepare_multimodal_project_consumes_materials_handoff_and_writes_writeup_inputs(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "draft.md"
    paper_path.write_text(
        "# Six Section Draft\n\n"
        "## Background\nFoundational context.\n\n"
        "## Methodology\nCore method.\n\n"
        "## Experimental Setup\nDataset and baselines.\n\n"
        "## Experiments\nReported metrics.\n\n"
        "## Limitations\nThis is still an early package.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(json.dumps({"rmsd_mean": 0.27}), encoding="utf-8")
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "materials_dataset"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n", encoding="utf-8")

    stage4_report = tmp_path / "stage4_report.md"
    stage4_report.write_text("# Stage 4 Report\n", encoding="utf-8")
    stage5_report = tmp_path / "stage5_report.md"
    stage5_report.write_text("# Stage 5 Report\n", encoding="utf-8")
    stage4_record = tmp_path / "stage4_record.json"
    stage4_record.write_text(json.dumps({"stage_name": "stage4_research_exploration"}), encoding="utf-8")
    stage5_record = tmp_path / "stage5_record.json"
    stage5_record.write_text(json.dumps({"stage_name": "stage5_component_ablation"}), encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Closure-first hypothesis.",
                "source": "host_terminal_packaging",
            },
            "executed_parameter_summary": {
                "parameters": [{"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}]
            },
            "final_result_summary": {
                "metrics": {"rmsd_mean": 0.27},
                "observed_device": "cuda:0",
            },
            "stage_metrics_summary": {
                "stage4_research_exploration": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.31},
                    "artifact_paths": {"report_md": str(stage4_report)},
                },
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.27},
                    "artifact_paths": {"report_md": str(stage5_report)},
                },
            },
            "ablation_summary": {
                "ablation_table": [{"component": "full_model", "rmsd_mean": 0.27, "notes": "best"}],
                "component_comparison": {},
                "controlled_fairness_check": {"summary": "Matched dataset and budget."},
            },
            "artifact_path_index": {
                "canonical_artifacts": {
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                },
                "host_run": {
                    "run_summary_json": str(tmp_path / "run_summary.json"),
                    "host_status_json": str(tmp_path / "host_status.json"),
                    "final_closure_json": str(tmp_path / "shared" / "final_closure.json"),
                },
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_records": [
                {"stage_name": "stage4_research_exploration", "entry_hypothesis": "h3", "exit_hypothesis": "h4"},
                {"stage_name": "stage5_component_ablation", "entry_hypothesis": "h4", "exit_hypothesis": "h5"},
            ],
            "appendix_hypothesis_diff_summary": [
                {"stage_name": "stage4_research_exploration", "summary": "Refined for broader evidence."}
            ],
            "executed_parameter_summary": {
                "parameters": [{"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}]
            },
            "stage_summary_rows": [
                {
                    "stage_name": "stage4_research_exploration",
                    "entry_hypothesis": "h3",
                    "exit_hypothesis": "h4",
                    "faithfulness_status": "passed",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.31},
                    "artifact_paths": {"report_md": str(stage4_report)},
                },
                {
                    "stage_name": "stage5_component_ablation",
                    "entry_hypothesis": "h4",
                    "exit_hypothesis": "h5",
                    "faithfulness_status": "passed",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.27},
                    "artifact_paths": {"report_md": str(stage5_report)},
                },
            ],
            "parameter_rows": [
                {"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}
            ],
            "ablation_rows": [
                {"ablation_name": "full_model", "component": "full_model", "notes": "best"}
            ],
            "artifact_path_index": {
                "host_run": {
                    "experiment_materials_handoff_json": str(tmp_path / "shared" / "experiment_materials_handoff.json")
                },
                "stages": {
                    "stage4_research_exploration": {"stage_record_json": str(stage4_record)},
                    "stage5_component_ablation": {"stage_record_json": str(stage5_record)},
                },
            },
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                }
            }
        },
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_local_materials",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    manifest = json.loads((project_dir / "multimodal_project_manifest.json").read_text(encoding="utf-8"))
    shared_context = json.loads((project_dir / "writeup_inputs" / "shared_context.json").read_text(encoding="utf-8"))
    appendix_support = json.loads((project_dir / "writeup_inputs" / "appendix_support.json").read_text(encoding="utf-8"))
    experiments_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )
    normalized_paper = (project_dir / "paper.md").read_text(encoding="utf-8")

    assert manifest["final_closure_consumed"] is True
    assert manifest["materials_handoff_consumed"] is True
    assert manifest["materials_handoff_schema_version"] == "experiment_materials_handoff_v1"
    assert manifest["copied_stage_artifacts"]
    assert shared_context["stage_summary_rows"][0]["stage_name"] == "stage4_research_exploration"
    assert shared_context["parameter_rows"][0]["name"] == "seed"
    assert appendix_support["stage_hypothesis_evolution"][0]["stage_name"] == "stage4_research_exploration"
    assert appendix_support["compute_disclosure_rows"]
    assert appendix_support["license_disclosure_rows"]
    assert "compute_placeholder_rows" not in appendix_support
    assert "license_placeholder_rows" not in appendix_support
    assert appendix_support["artifact_index_rows"]
    assert all(
        str(row["path"]).startswith("artifacts/") for row in appendix_support["artifact_index_rows"]
    )
    assert all(
        "/workspace/project" not in str(row["path"])
        and ":\\" not in str(row["path"])
        for row in appendix_support["artifact_index_rows"]
    )
    assert "stage_summary_rows" in experiments_section["table_refs"]
    assert "## Methodology" in normalized_paper
    assert "### Problem Setting and Preliminaries" in normalized_paper
    assert "## Experiments" in normalized_paper
    assert "### Experimental Setup" in normalized_paper
    assert "## Conclusion" in normalized_paper
    assert "### Limitations and Future Work" in normalized_paper


def test_prepare_multimodal_project_writes_research_packet_and_evidence_ledger(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "draft.md"
    paper_path.write_text(
        "# Six Section Draft\n\n"
        "## Methodology\nA compact method section.\n\n"
        "## Experiments\nA compact experiments section.\n",
        encoding="utf-8",
    )

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps(
            {
                "rmsd_mean": 0.52,
                "baseline_single_rmsd_mean": 0.69,
                "tm_score": 0.64,
                "baseline_tm_score": 0.58,
            }
        ),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "paired_eval_set", "target_count": 128}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n\nStructured report.\n", encoding="utf-8")

    stage2_report = tmp_path / "stage2_report.md"
    stage2_report.write_text("# Stage 2 Report\n", encoding="utf-8")
    stage5_report = tmp_path / "stage5_report.md"
    stage5_report.write_text("# Stage 5 Report\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Evidence-first packaging keeps the paper grounded in the exported experiment artifacts.",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.52,
                    "baseline_single_rmsd_mean": 0.69,
                    "tm_score": 0.64,
                    "baseline_tm_score": 0.58,
                },
                "observed_device": "cuda:0",
            },
            "stage_metrics_summary": {
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.61},
                    "artifact_paths": {"report_md": str(stage2_report)},
                },
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.52},
                    "artifact_paths": {"report_md": str(stage5_report)},
                },
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "full_model",
                        "rmsd_mean": 0.52,
                        "notes": "best controlled variant",
                    },
                    {
                        "component": "no_retrieval",
                        "rmsd_mean": 0.63,
                        "notes": "retrieval removal degrades RMSD",
                    },
                ]
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.61},
                    "artifact_paths": {"report_md": str(stage2_report)},
                },
                {
                    "stage_name": "stage5_component_ablation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.52},
                    "artifact_paths": {"report_md": str(stage5_report)},
                },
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
                    "ablation_name": "full_model",
                    "component": "full_model",
                    "rmsd_mean": 0.52,
                    "notes": "best controlled variant",
                },
                {
                    "ablation_name": "no_retrieval",
                    "component": "no_retrieval",
                    "rmsd_mean": 0.63,
                    "notes": "retrieval removal degrades RMSD",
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
                        "rmsd_mean": 0.52,
                        "baseline_single_rmsd_mean": 0.69,
                        "tm_score": 0.64,
                        "baseline_tm_score": 0.58,
                    },
                }
            }
        },
        "key_findings": [
            "The exported model improves RMSD and TM score over the paired baseline.",
            "Retrieval removal degrades RMSD under the controlled ablation.",
        ],
    }

    result = prepare_multimodal_project(
        goal="Upgrade the local paper package into an evidence-driven writeup input bundle.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_evidence_batch1",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    research_packet = json.loads(
        (project_dir / "research_packet.json").read_text(encoding="utf-8")
    )
    evidence_ledger = json.loads(
        (project_dir / "evidence_ledger.json").read_text(encoding="utf-8")
    )
    provenance_map = json.loads(
        (project_dir / "provenance_map.json").read_text(encoding="utf-8")
    )
    project_manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(encoding="utf-8")
    )
    writeup_manifest = json.loads(
        (project_dir / "writeup_inputs" / "manifest.json").read_text(encoding="utf-8")
    )

    assert research_packet["schema_version"] == "paper_research_packet_v1"
    assert research_packet["hypothesis"].startswith("Evidence-first packaging")
    assert research_packet["primary_metrics"]
    assert research_packet["experiment_protocol"]["stage_path"][0]["stage_name"] == (
        "stage2_real_dataset_validation"
    )
    assert research_packet["artifact_index"]["canonical_artifacts"][
        "dataset_manifest_json"
    ] == str(project_dir / "artifacts" / "dataset_manifest.json")
    assert research_packet["constraints"]["prompt_budget_chars"]["strategy"] == (
        "sectional"
    )
    assert research_packet["constraints"]["prompt_budget_chars"]["observed"][
        "shared_context"
    ] > 0

    assert evidence_ledger["schema_version"] == "paper_evidence_ledger_v1"
    assert evidence_ledger["evidence_rows"]
    assert any(row["baseline"] for row in evidence_ledger["evidence_rows"])
    assert any(
        row["variant"] == "stage5_component_ablation"
        for row in evidence_ledger["evidence_rows"]
    )
    assert any(
        row["variant"] == "no_retrieval"
        for row in evidence_ledger["evidence_rows"]
    )
    assert all(row["source_artifact"] for row in evidence_ledger["evidence_rows"])
    assert all(
        row["seed_scope"] == "single_seed"
        for row in evidence_ledger["evidence_rows"]
    )
    assert any(
        "Single-seed evidence only." in row["limitations"]
        for row in evidence_ledger["evidence_rows"]
    )
    assert provenance_map["schema_version"] == "paper_provenance_map_v1"
    assert provenance_map["provenance_stage"] == "seed_package_assembly"
    assert provenance_map["paper_units"]
    assert any(
        unit["paper_unit_id"] == "claim::claim_core_1"
        and unit["evidence_ids"]
        and unit["source_artifacts"]
        for unit in provenance_map["paper_units"]
    )
    assert any(
        unit["paper_unit_id"] == "artifact::main_tm_delta_comparison"
        and unit["figure_ids"] == ["main_tm_delta_comparison"]
        and unit["claim_ids"]
        for unit in provenance_map["paper_units"]
    )

    assert project_manifest["research_packet_json"] == str(
        project_dir / "research_packet.json"
    )
    assert project_manifest["evidence_ledger_json"] == str(
        project_dir / "evidence_ledger.json"
    )
    assert project_manifest["provenance_map_json"] == str(
        project_dir / "provenance_map.json"
    )
    assert writeup_manifest["research_packet_json"] == "../research_packet.json"
    assert writeup_manifest["evidence_ledger_json"] == "../evidence_ledger.json"
    assert writeup_manifest["provenance_map_json"] == "../provenance_map.json"
    assert result["research_packet_json"] == str(project_dir / "research_packet.json")
    assert result["evidence_ledger_json"] == str(project_dir / "evidence_ledger.json")
    assert result["provenance_map_json"] == str(project_dir / "provenance_map.json")


def test_prepare_multimodal_project_calibrates_weak_claims_and_preserves_structured_provenance(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    paper_path = tmp_path / "draft.md"
    paper_path.write_text("# Draft\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "A lightweight intervention might help, but the current package is still incomplete.",
            },
            "final_result_summary": {
                "metrics": {"rmsd_mean": 0.52},
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [],
            "parameter_rows": [],
            "ablation_rows": [],
        },
        "key_findings": [
            "The current export only contains a single uncontrolled metric and should remain a weak claim."
        ],
    }

    result = prepare_multimodal_project(
        goal="Package a weak-evidence multimodal paper input bundle.",
        hypothesis="Original hypothesis text.",
        domain="materials_design",
        domain_metadata={
            "domain_key": "materials_design",
            "domain_context": {
                "name": "Materials Design",
                "focus": "Property prediction",
            },
            "domain_keywords": "materials, bandgap",
            "search_keywords": "materials design, bandgap prediction",
            "detected_language": "English",
        },
        experiment_id="exp_weak_claims",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "mixed"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    evidence_ledger = json.loads(
        (project_dir / "evidence_ledger.json").read_text(encoding="utf-8")
    )
    claim_graph = json.loads(
        (project_dir / "claim_graph.json").read_text(encoding="utf-8")
    )
    abstract_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "abstract.json").read_text(
            encoding="utf-8"
        )
    )
    experiments_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )
    writeup_manifest = json.loads(
        (project_dir / "writeup_inputs" / "manifest.json").read_text(encoding="utf-8")
    )

    assert evidence_ledger["evidence_rows"]
    first_row = evidence_ledger["evidence_rows"][0]
    assert first_row["evidence_type"] == "final_metric"
    assert first_row["run_id"] == "exp_weak_claims"
    assert first_row["source_stage"] == ""
    assert first_row["source_artifact_key"] == "final_closure_json"
    assert first_row["domain_metadata"]["domain_key"] == "materials_design"
    assert first_row["target_count_source"] == ""
    assert first_row["seed_scope_source"] == ""

    core_claim = next(
        claim for claim in claim_graph["claims"] if claim["claim_id"] == "claim_core_1"
    )
    assert core_claim["claim_strength"] == "weak"
    assert core_claim["writeup_disposition"] == "limitations"
    assert core_claim["main_text_eligible"] is False
    assert core_claim["missing_evidence"]

    assert abstract_section["claim_refs"] == []
    assert experiments_section["claim_refs"] == []
    assert "claim_core_1" in experiments_section["limitations_refs"]
    assert experiments_section["missing_evidence_refs"]
    assert writeup_manifest["consistency_report_json"] == "../consistency_report.json"
    assert writeup_manifest["review_issue_packet_json"] == "../review_issue_packet.json"


def test_prepare_multimodal_project_exports_curated_research_packet_metrics_into_evidence_ledger(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "draft.md"
    paper_path.write_text("# Draft\n", encoding="utf-8")
    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(json.dumps({"rmsd_mean": 0.41}), encoding="utf-8")
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "coverage_dataset"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Coverage and target-count metrics should remain traceable in the exported evidence ledger.",
            },
            "final_result_summary": {
                "metrics": {
                    "combined_target_count": 8,
                    "multiscale_combined_retrieval_coverage_mean": 1.0,
                    "single_scale_combined_retrieval_coverage_mean": 1.0,
                    "single_scale_primary_retrieval_tm_score_mean": 0.6727,
                    "local_memory_branch_combined_ca_rmsd_delta_vs_backbone": 0.0030,
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [],
            "parameter_rows": [
                {"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}
            ],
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
                }
            }
        },
        "key_findings": [
            "Representative coverage and target-count values should stay traceable downstream."
        ],
    }

    result = prepare_multimodal_project(
        goal="Export all paper-facing representative metrics into the evidence ledger.",
        hypothesis="Original hypothesis.",
        domain="protein_structure",
        experiment_id="exp_metric_traceability",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    evidence_ledger = json.loads(
        (project_dir / "evidence_ledger.json").read_text(encoding="utf-8")
    )
    metric_names = {
        str(row.get("metric_name", "") or "").strip()
        for row in evidence_ledger.get("evidence_rows", [])
        if isinstance(row, dict)
    }

    assert "combined_target_count" in metric_names
    assert "multiscale_combined_retrieval_coverage_mean" in metric_names
    assert "single_scale_combined_retrieval_coverage_mean" in metric_names
    assert "single_scale_primary_retrieval_tm_score_mean" in metric_names


def test_prepare_multimodal_project_builds_research_packet_before_downstream_claim_figure_writeup_layers(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)
    multimodal_paper_module = importlib.import_module("core.multimodal_paper")

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "draft.md"
    paper_path.write_text("# Draft\n", encoding="utf-8")
    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(json.dumps({"rmsd_mean": 0.41}), encoding="utf-8")
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(json.dumps({"dataset_name": "order_dataset"}), encoding="utf-8")
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(json.dumps({"stage_name": "stage2_real_dataset_validation"}), encoding="utf-8")
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {"text": "Packet seed should lead the downstream paper path."},
            "final_result_summary": {"metrics": {"rmsd_mean": 0.41}},
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.41},
                    "artifact_paths": {},
                }
            ],
            "parameter_rows": [{"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}],
            "ablation_rows": [{"ablation_name": "full_model", "component": "full_model"}],
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {"rmsd_mean": 0.41},
                }
            }
        },
        "key_findings": ["Packet-first ordering should remain explicit in the build chain."],
    }

    call_order = []

    def wrap(name):
        original = getattr(multimodal_paper_module, name)

        def _wrapped(*args, **kwargs):
            call_order.append(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(multimodal_paper_module, name, _wrapped)

    for function_name in (
        "_build_research_packet_seed_payload",
        "_build_evidence_ledger_payload",
        "_build_claim_graph_payload",
        "_build_artifact_plan_payload",
        "_build_section_input_payloads",
        "_build_core_brief_payload",
        "_build_section_briefs_payload",
        "_enrich_research_packet_payload",
    ):
        wrap(function_name)

    monkeypatch.setattr(
        multimodal_paper_module,
        "_run_local_plot_aggregator",
        lambda project_dir: (False, "skip plotting in call-order test"),
    )

    prepare_multimodal_project(
        goal="Validate packet-first call ordering.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_packet_order",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    assert call_order.index("_build_research_packet_seed_payload") < call_order.index(
        "_build_evidence_ledger_payload"
    )
    assert call_order.index("_build_research_packet_seed_payload") < call_order.index(
        "_build_claim_graph_payload"
    )
    assert call_order.index("_build_research_packet_seed_payload") < call_order.index(
        "_build_artifact_plan_payload"
    )
    assert call_order.index("_build_research_packet_seed_payload") < call_order.index(
        "_build_section_input_payloads"
    )
    assert call_order.index("_build_section_input_payloads") < call_order.index(
        "_enrich_research_packet_payload"
    )


def test_packet_first_section_and_brief_builders_can_run_without_shared_context_rows():
    multimodal_paper_module = importlib.import_module("core.multimodal_paper")

    research_packet = {
        "paper_title": "Packet First Paper",
        "research_question": "Can packet-first builders recover section contracts without shared summary rows?",
        "hypothesis": "A packet-first contract should preserve section planning even when shared summaries are sparse.",
        "domain": "materials_design",
        "final_result_summary": {"metrics": {"bandgap_delta_mean": 0.31}},
        "reference_candidates": [
            {"cite_key": "p1", "title": "Packet Ref", "authors": ["A"], "venue": "X", "year": 2024}
        ],
        "secondary_reference_candidates": [
            {"cite_key": "p2", "title": "Packet Ref 2", "authors": ["B"], "venue": "Y", "year": 2025}
        ],
        "experiment_protocol": {
            "stage_path": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "faithfulness_status": "passed",
                }
            ],
            "parameter_rows": [
                {"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}
            ],
            "ablation_components": ["retrieval_branch"],
        },
        "primary_metrics": [{"name": "bandgap_delta_mean", "value": 0.31}],
        "secondary_metrics": [],
        "failure_cases": [],
        "constraints": {"prompt_budget_chars": {"strategy": "sectional"}},
    }
    shared_context = {
        "goal": "",
        "hypothesis": "",
        "domain": "materials_design",
        "paper_title": "",
        "key_findings": ["Packet-first builder should not require shared rows."],
        "final_result_summary": {},
        "stage_summary_rows": [],
        "parameter_rows": [],
        "ablation_rows": [],
        "evidence_stance": "mixed",
        "domain_key": "materials_design",
        "domain_context": {"name": "Materials Design"},
        "domain_keywords": ["materials"],
        "search_keywords": ["materials design"],
        "detected_language": "English",
        "reference_candidates": [],
        "secondary_reference_candidates": [],
    }
    normalized_markdown = {
        "sections": {
            "abstract": "Abstract body.",
            "introduction": "Introduction body.",
            "related_work": "Related work body.",
            "methodology": "Methodology body.",
            "experiments": "Experiments body.",
            "conclusion": "Conclusion body.",
        }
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
                "allowed_review_statuses": ["approved_main", "approved_main_heuristic"],
                "appendix_ok": False,
                "claim_ids": ["claim_core_1"],
                "render_contract": {"filename": "main_tm_delta_comparison.png"},
            }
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
            }
        ],
    }

    section_inputs = multimodal_paper_module._build_section_input_payloads(
        normalized_markdown=normalized_markdown,
        research_packet=research_packet,
        shared_context=shared_context,
        appendix_support={"appendix_figure_refs": []},
        claim_graph=claim_graph,
        artifact_plan=artifact_plan,
        evidence_ledger={"schema_version": "paper_evidence_ledger_v1", "evidence_rows": []},
        figure_review=figure_review,
        figure_names=["main_tm_delta_comparison.png"],
        main_figure_names=["main_tm_delta_comparison.png"],
    )
    core_brief = multimodal_paper_module._build_core_brief_payload(
        research_packet=research_packet,
        shared_context=shared_context,
        claim_graph=claim_graph,
        artifact_plan=artifact_plan,
    )
    section_briefs = multimodal_paper_module._build_section_briefs_payload(
        research_packet=research_packet,
        section_inputs=section_inputs,
        source_sections=normalized_markdown["sections"],
        shared_context=shared_context,
    )

    assert section_inputs["introduction"]["reference_candidates"][0]["title"] == "Packet Ref"
    assert section_inputs["experiments"]["story_beats"]
    assert section_inputs["experiments"]["figure_refs"] == ["main_tm_delta_comparison.png"]
    assert core_brief["goal"] == research_packet["research_question"]
    assert core_brief["paper_facing_hypothesis"] == research_packet["hypothesis"]
    assert section_briefs["sections"]["experiments"]["stage_summary_rows"][0]["stage_name"] == (
        "stage2_real_dataset_validation"
    )
    assert section_briefs["sections"]["methodology"]["parameter_rows"][0]["name"] == "seed"


def test_prepare_multimodal_project_can_use_final_closure_result_summary_without_execution_metric_files(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")
    closure_artifact_root = tmp_path / "closure_artifacts"
    closure_artifact_root.mkdir()
    closure_metrics_path = closure_artifact_root / "metrics.json"
    closure_metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.33, "baseline_single_rmsd_mean": 0.51}),
        encoding="utf-8",
    )
    closure_dataset_manifest_path = closure_artifact_root / "dataset_manifest.json"
    closure_dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "closure_only_dataset"}),
        encoding="utf-8",
    )
    closure_run_manifest_path = closure_artifact_root / "run_manifest.json"
    closure_run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    closure_report_path = closure_artifact_root / "report.md"
    closure_report_path.write_text("# Closure Report\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Closure-first hypothesis.",
                "source": "terminal_closure_reconciliation",
            },
            "final_result_summary": {
                "metrics": {
                    "rmsd_mean": 0.33,
                    "baseline_single_rmsd_mean": 0.51,
                },
                "observed_device": "cuda:0",
            },
            "ablation_summary": {
                "ablation_table": [
                    {
                        "component": "full_model",
                        "rmsd_mean": 0.33,
                        "delta_vs_full": 0.0,
                    }
                ],
                "component_comparison": {},
                "controlled_fairness_check": {
                    "same_dataset": True,
                    "same_budget": True,
                    "summary": "Matched dataset and budget.",
                },
            },
            "artifact_path_index": {
                "canonical_artifacts": {
                    "metrics_json": str(closure_metrics_path),
                    "dataset_manifest_json": str(closure_dataset_manifest_path),
                    "run_manifest_json": str(closure_run_manifest_path),
                    "report_md": str(closure_report_path),
                }
            },
        },
        "stages": {
            "execution": {
                "artifacts": {},
            }
        },
        "key_findings": ["Closure supplied the only numeric metrics."],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis text.",
        domain="protein_structure",
        experiment_id="exp_local_003",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    research_summary = json.loads(
        (project_dir / "logs" / "0-run" / "research_summary.json").read_text(
            encoding="utf-8"
        )
    )

    assert research_summary["best node"]["metric"]["rmsd_mean"] == 0.33
    assert research_summary["best node"]["metric"]["baseline_single_rmsd_mean"] == 0.51
    assert (project_dir / "artifacts" / "metrics.json").exists()
    assert (project_dir / "artifacts" / "dataset_manifest.json").exists()


def test_merge_preferred_mappings_keeps_final_closure_values_on_conflict():
    merged = _merge_preferred_mappings(
        {
            "observed_device": "cuda:0",
            "metrics": {"rmsd_mean": 0.42, "baseline_single_rmsd_mean": 0.58},
            "nested": {"a": 1},
        },
        {
            "observed_device": "cpu",
            "metrics": {"rmsd_mean": 9.99, "extra_metric": 1.23},
            "nested": {"a": 2, "b": 3},
        },
    )

    assert merged["observed_device"] == "cuda:0"
    assert merged["metrics"]["rmsd_mean"] == 0.42
    assert merged["metrics"]["baseline_single_rmsd_mean"] == 0.58
    assert merged["metrics"]["extra_metric"] == 1.23
    assert merged["nested"]["a"] == 1
    assert merged["nested"]["b"] == 3


def test_prepare_multimodal_project_ignores_unsupported_final_closure_schema_and_falls_back(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.61, "baseline_single_rmsd_mean": 0.79}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "fallback_dataset"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\nFallback report.\n", encoding="utf-8")

    invalid_generated = tmp_path / "invalid_closure" / "generated" / "stage5.py"
    invalid_generated.parent.mkdir(parents=True, exist_ok=True)
    invalid_generated.write_text("print('should not be copied')\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v0",
            "paper_facing_final_hypothesis": {
                "text": "This closure should not override the input hypothesis.",
            },
            "final_result_summary": {
                "metrics": {"rmsd_mean": 9.99},
                "observed_device": "invalid-device",
            },
            "executable_sources": {
                "entries": [
                    {
                        "copied_path": str(invalid_generated),
                        "relative_path": "generated/stage5.py",
                    }
                ]
            },
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                }
            }
        },
        "key_findings": ["Fallback artifacts should be used instead of the invalid closure."],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis survives invalid closure schema.",
        domain="protein_structure",
        experiment_id="exp_local_004",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    research_summary = json.loads(
        (project_dir / "logs" / "0-run" / "research_summary.json").read_text(
            encoding="utf-8"
        )
    )
    manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(
            encoding="utf-8"
        )
    )

    assert "Original hypothesis survives invalid closure schema." in (
        project_dir / "research_idea.md"
    ).read_text(encoding="utf-8")
    assert research_summary["best node"]["metric"]["rmsd_mean"] == 0.61
    assert manifest["final_closure_consumed"] is False
    assert manifest["materials_handoff_consumed"] is False
    assert manifest["copied_executable_sources"] == []
    assert not (project_dir / "artifacts" / "generated" / "stage5.py").exists()


def test_prepare_multimodal_project_merges_partial_closure_with_richer_materials_context(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.41, "baseline_single_rmsd_mean": 0.57}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "merged_dataset", "target_count": 9}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"execution": {"seed": 7}}, indent=2),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\nMerged report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {"text": "Closure hypothesis wins on conflicts."},
            "final_result_summary": {
                "metrics": {"rmsd_mean": 0.41},
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.41},
                }
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "final_result_summary": {
                "metrics": {"baseline_single_rmsd_mean": 0.57},
                "observed_device": "cuda:0",
                "stage_name": "stage5_component_ablation",
            },
            "stage_metrics_summary": {
                "stage5_component_ablation": {
                    "final_status": "completed",
                    "key_metrics": {"baseline_single_rmsd_mean": 0.57},
                    "report_excerpt": "richer stage summary",
                }
            },
            "stage4_exploration_summary": {
                "report_insight": "materials-only insight",
            },
            "ablation_summary": {
                "controlled_fairness_check": {"same_seed": True},
            },
            "stage_summary_rows": [],
            "parameter_rows": [{"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}],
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
                    "metrics": {"rmsd_mean": 0.41, "baseline_single_rmsd_mean": 0.57},
                }
            }
        },
        "key_findings": ["Merged summaries should preserve closure priority and materials enrichment."],
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_merge_partial_contexts",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    shared_context = json.loads(
        (project_dir / "writeup_inputs" / "shared_context.json").read_text(encoding="utf-8")
    )
    research_packet = json.loads(
        (project_dir / "research_packet.json").read_text(encoding="utf-8")
    )

    assert shared_context["final_result_summary"]["metrics"]["rmsd_mean"] == 0.41
    assert shared_context["final_result_summary"]["metrics"]["baseline_single_rmsd_mean"] == 0.57
    assert shared_context["final_result_summary"]["observed_device"] == "cuda:0"
    assert shared_context["final_result_summary"]["stage_name"] == "stage5_component_ablation"
    assert (
        shared_context["stage_metrics_summary"]["stage5_component_ablation"]["key_metrics"]["rmsd_mean"]
        == 0.41
    )
    assert (
        shared_context["stage_metrics_summary"]["stage5_component_ablation"]["key_metrics"]["baseline_single_rmsd_mean"]
        == 0.57
    )
    assert shared_context["stage4_exploration_summary"]["report_insight"] == "materials-only insight"
    assert shared_context["ablation_summary"]["controlled_fairness_check"]["same_seed"] is True
    assert research_packet["final_result_summary"]["observed_device"] == "cuda:0"


def test_prepare_multimodal_project_surfaces_host_final_evidence_summaries_in_shared_context(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(json.dumps({"rmsd_mean": 0.41}), encoding="utf-8")
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "evidence_dataset"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage2_real_dataset_validation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\nEvidence summary report.\n", encoding="utf-8")

    host_final_evidence_rows_summary = {
        "schema_version": "host_final_evidence_rows_summary_v1",
        "source": "host_terminal_completed_packaging",
        "stages_with_rows": [
            "stage2_real_dataset_validation",
            "stage5_component_ablation",
        ],
        "stage_summaries": [],
        "row_count": 2,
        "promoted_row_count": 2,
        "rejected_row_count": 0,
        "promoted_row_ids": [
            "stage2_real_dataset_validation:stage2_paired_1",
            "stage5_component_ablation:stage5_ablation_1",
        ],
        "rejected_row_ids": [],
        "host_claimability_tier_counts": {
            "main_text_candidate": 1,
            "appendix_only": 1,
        },
        "recommended_usage_counts": {
            "main": 1,
            "appendix": 1,
            "diagnostic_only": 0,
        },
        "promotion_status_counts": {
            "validated_main_candidate": 1,
            "validated_appendix": 1,
        },
        "rows": [
            {
                "row_locator": "stage2_real_dataset_validation:stage2_paired_1",
                "row_id": "stage2_paired_1",
                "row_type": "paired_row",
                "source_stage": "stage2_real_dataset_validation",
                "source_artifact": str(metrics_path),
                "dataset_id": "evidence_dataset",
                "metric_name": "rmsd_mean",
                "metric_value": 0.41,
                "target_count": 24,
                "seed_scope": "single_seed",
                "comparison_group_id": "main_eval",
                "baseline_id": "baseline_a",
                "variant_id": "variant_a",
                "recommended_usage": "main",
                "promotion_status": "validated_main_candidate",
            },
            {
                "row_locator": "stage5_component_ablation:stage5_ablation_1",
                "row_id": "stage5_ablation_1",
                "row_type": "paired_row",
                "source_stage": "stage5_component_ablation",
                "source_artifact": str(report_path),
                "dataset_id": "evidence_dataset",
                "metric_name": "component_delta",
                "metric_value": 0.08,
                "target_count": 24,
                "seed_scope": "single_seed",
                "comparison_group_id": "ablation_eval",
                "baseline_id": "baseline_a",
                "variant_id": "retrieval_off",
                "recommended_usage": "appendix",
                "promotion_status": "validated_appendix",
            },
        ],
    }
    paper_facing_evidence_overview = {
        "schema_version": "paper_facing_evidence_overview_v1",
        "source": "host_terminal_completed_packaging",
        "main_row_ids": ["stage2_real_dataset_validation:stage2_paired_1"],
        "appendix_row_ids": ["stage5_component_ablation:stage5_ablation_1"],
        "diagnostic_row_ids": [],
        "rejected_row_ids": [],
        "usage_hints": [
            {
                "recommended_usage": "main",
                "row_ids": ["stage2_real_dataset_validation:stage2_paired_1"],
                "note": "Use as main-text evidence.",
            }
        ],
    }

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Closure summary should expose host-final evidence rows downstream.",
            },
            "final_result_summary": {
                "metrics": {"rmsd_mean": 0.41},
            },
            "stage_metrics_summary": {
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.41},
                }
            },
            "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
            "paper_facing_evidence_overview": paper_facing_evidence_overview,
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.41},
                    "artifact_paths": {"report_md": str(report_path)},
                }
            ],
            "parameter_rows": [],
            "ablation_rows": [],
            "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {"rmsd_mean": 0.41},
                }
            }
        },
        "key_findings": [
            "Host-final evidence summaries should remain visible to downstream packaging."
        ],
    }

    result = prepare_multimodal_project(
        goal="Expose host-final evidence summaries to the multimodal package.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_host_final_evidence_summary",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    shared_context = json.loads(
        (project_dir / "writeup_inputs" / "shared_context.json").read_text(
            encoding="utf-8"
        )
    )
    exported_closure = json.loads(
        (project_dir / "final_closure.json").read_text(encoding="utf-8")
    )
    exported_handoff = json.loads(
        (project_dir / "experiment_materials_handoff.json").read_text(
            encoding="utf-8"
        )
    )

    assert shared_context["host_final_evidence_rows_summary"]["row_count"] == 2
    assert shared_context["host_final_evidence_rows_summary"]["promoted_row_count"] == 2
    assert shared_context["paper_facing_evidence_overview"]["main_row_ids"] == [
        "stage2_real_dataset_validation:stage2_paired_1"
    ]
    assert shared_context["paper_facing_evidence_overview"]["appendix_row_ids"] == [
        "stage5_component_ablation:stage5_ablation_1"
    ]
    assert (
        exported_closure["host_final_evidence_rows_summary"]["promoted_row_ids"][0]
        == "stage2_real_dataset_validation:stage2_paired_1"
    )
    assert exported_closure["paper_facing_evidence_overview"]["main_row_ids"] == [
        "stage2_real_dataset_validation:stage2_paired_1"
    ]
    assert exported_handoff["host_final_evidence_rows_summary"]["row_count"] == 2

    evidence_ledger = json.loads(
        (project_dir / "evidence_ledger.json").read_text(encoding="utf-8")
    )
    assert [row["evidence_id"] for row in evidence_ledger["evidence_rows"]] == [
        "paired_metric_1",
        "ablation_metric_1",
    ]
    assert [row["recommended_usage"] for row in evidence_ledger["evidence_rows"]] == [
        "main",
        "appendix",
    ]
    assert evidence_ledger["evidence_rows"][0]["host_row_locator"] == (
        "stage2_real_dataset_validation:stage2_paired_1"
    )


def test_prepare_multimodal_project_does_not_repromote_diagnostic_host_final_evidence(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)
    paper_path = tmp_path / "paper.md"
    paper_path.write_text(
        "# Diagnostic Evidence Paper\n\n## Abstract\n\nAbstract body.\n",
        encoding="utf-8",
    )

    artifact_root = tmp_path / "artifact_root"
    artifact_root.mkdir(parents=True, exist_ok=True)
    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.41}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "diagnostic_dataset"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage2_real_dataset_validation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\nDiagnostic-only evidence.\n", encoding="utf-8")

    host_final_evidence_rows_summary = {
        "schema_version": "host_final_evidence_rows_summary_v1",
        "source": "host_terminal_completed_packaging",
        "stages_with_rows": ["stage2_real_dataset_validation"],
        "stage_summaries": [],
        "row_count": 2,
        "promoted_row_count": 1,
        "rejected_row_count": 1,
        "promoted_row_ids": ["stage2_real_dataset_validation:stage2_trial_1"],
        "rejected_row_ids": ["stage2_real_dataset_validation:stage2_limitation_1"],
        "host_claimability_tier_counts": {
            "diagnostic_only": 1,
            "none": 1,
        },
        "recommended_usage_counts": {
            "main": 0,
            "appendix": 0,
            "diagnostic_only": 2,
        },
        "promotion_status_counts": {
            "validated_diagnostic": 1,
            "rejected_for_claim": 1,
        },
        "rows": [
            {
                "row_locator": "stage2_real_dataset_validation:stage2_trial_1",
                "row_id": "stage2_trial_1",
                "row_type": "trial_row",
                "source_stage": "stage2_real_dataset_validation",
                "source_artifact": str(metrics_path),
                "dataset_id": "diagnostic_dataset",
                "metric_name": "rmsd_mean",
                "metric_value": 0.41,
                "target_count": 24,
                "seed_scope": "single_seed",
                "recommended_usage": "diagnostic_only",
                "promotion_status": "validated_diagnostic",
                "retain_for_diagnostics": True,
            },
            {
                "row_locator": "stage2_real_dataset_validation:stage2_limitation_1",
                "row_id": "stage2_limitation_1",
                "row_type": "limitation_row",
                "source_stage": "stage2_real_dataset_validation",
                "source_artifact": str(report_path),
                "dataset_id": "diagnostic_dataset",
                "limitation": "Host validation rejected claim promotion for this run.",
                "recommended_usage": "diagnostic_only",
                "promotion_status": "rejected_for_claim",
                "retain_for_diagnostics": True,
            },
        ],
    }

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Diagnostic host-final evidence must stay diagnostic downstream.",
            },
            "final_result_summary": {
                "metrics": {"rmsd_mean": 0.41},
            },
            "stage_metrics_summary": {
                "stage2_real_dataset_validation": {
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.41},
                }
            },
            "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
            "paper_facing_evidence_overview": {
                "schema_version": "paper_facing_evidence_overview_v1",
                "source": "host_terminal_completed_packaging",
                "main_row_ids": [],
                "appendix_row_ids": [],
                "diagnostic_row_ids": [
                    "stage2_real_dataset_validation:stage2_trial_1"
                ],
                "rejected_row_ids": [
                    "stage2_real_dataset_validation:stage2_limitation_1"
                ],
                "usage_hints": [],
            },
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "stage_summary_rows": [
                {
                    "stage_name": "stage2_real_dataset_validation",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.41},
                    "artifact_paths": {"report_md": str(report_path)},
                }
            ],
            "parameter_rows": [],
            "ablation_rows": [],
            "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                    "metrics": {"rmsd_mean": 0.41},
                }
            }
        },
        "key_findings": [
            "Diagnostic-only host-final evidence should not be repromoted as main-text support."
        ],
    }

    result = prepare_multimodal_project(
        goal="Keep diagnostic host-final evidence diagnostic downstream.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_diagnostic_host_final",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    evidence_ledger = json.loads(
        (project_dir / "evidence_ledger.json").read_text(encoding="utf-8")
    )
    experiments_section = json.loads(
        (project_dir / "writeup_inputs" / "sections" / "experiments.json").read_text(
            encoding="utf-8"
        )
    )

    assert all(
        row["recommended_usage"] == "diagnostic_only"
        for row in evidence_ledger["evidence_rows"]
    )
    assert not [
        row
        for row in evidence_ledger["evidence_rows"]
        if row["recommended_usage"] == "main"
    ]
    assert experiments_section["claim_refs"] == []
    assert experiments_section["limitations_refs"] == []


def test_claim_graph_and_artifact_plan_do_not_repromote_diagnostic_or_rejected_paired_rows():
    multimodal_paper_module = importlib.import_module("core.multimodal_paper")

    evidence_ledger = {
        "schema_version": "paper_evidence_ledger_v1",
        "evidence_rows": [
            {
                "evidence_id": "paired_metric_1",
                "evidence_type": "paired_metric",
                "metric_name": "tm_score_delta_mean",
                "metric_value": 0.42,
                "target_count": 24,
                "seed_scope": "single_seed",
                "baseline": "baseline_a",
                "source_artifact": "report.md",
                "recommended_usage": "diagnostic_only",
                "promotion_status": "validated_diagnostic",
            },
            {
                "evidence_id": "paired_metric_2",
                "evidence_type": "paired_metric",
                "metric_name": "tm_score_delta_mean",
                "metric_value": 0.35,
                "target_count": 24,
                "seed_scope": "single_seed",
                "baseline": "baseline_a",
                "source_artifact": "report.md",
                "recommended_usage": "main",
                "promotion_status": "rejected_for_claim",
            },
        ],
    }
    shared_context = {
        "key_findings": [
            "Host-final diagnostic and rejected rows must not be promoted into paper-facing claims."
        ],
        "evidence_stance": "mixed",
    }

    claim_graph = multimodal_paper_module._build_claim_graph_payload(
        research_packet=None,
        shared_context=shared_context,
        evidence_ledger=evidence_ledger,
    )
    artifact_plan = multimodal_paper_module._build_artifact_plan_payload(
        research_packet=None,
        claim_graph=claim_graph,
        evidence_ledger=evidence_ledger,
        shared_context=shared_context,
    )

    assert not [
        claim
        for claim in claim_graph["claims"]
        if claim.get("main_text_eligible", False)
    ]
    assert all(
        "paired_metric_1" not in claim.get("supporting_evidence_ids", [])
        and "paired_metric_2" not in claim.get("supporting_evidence_ids", [])
        for claim in claim_graph["claims"]
        if isinstance(claim, dict)
    )
    main_artifacts = [
        artifact
        for artifact in artifact_plan["artifacts"]
        if artifact.get("artifact_type") == "main_figure"
    ]
    assert all(not artifact.get("source_evidence_ids", []) for artifact in main_artifacts)
    assert all(artifact.get("main_text_eligible") is False for artifact in main_artifacts)


def test_prepare_multimodal_project_uses_valid_materials_handoff_when_final_closure_is_invalid(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(
        json.dumps({"rmsd_mean": 0.61, "baseline_single_rmsd_mean": 0.79}),
        encoding="utf-8",
    )
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(
        json.dumps({"dataset_name": "fallback_dataset"}),
        encoding="utf-8",
    )
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(
        json.dumps({"stage_name": "stage5_component_ablation"}),
        encoding="utf-8",
    )
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\nFallback report.\n", encoding="utf-8")

    stage5_record = tmp_path / "stage5_record.json"
    stage5_record.write_text(json.dumps({"stage_name": "stage5_component_ablation"}), encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v0",
            "paper_facing_final_hypothesis": {"text": "invalid closure hypothesis"},
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "final_hypothesis": {
                "text": "Materials handoff final hypothesis should become the paper-facing fallback.",
            },
            "stage_records": [{"stage_name": "stage5_component_ablation"}],
            "stage_summary_rows": [
                {
                    "stage_name": "stage5_component_ablation",
                    "entry_hypothesis": "h4",
                    "exit_hypothesis": "h5",
                    "faithfulness_status": "passed",
                    "final_status": "completed",
                    "key_metrics": {"rmsd_mean": 0.61},
                    "artifact_paths": {"report_md": str(report_path)},
                }
            ],
            "parameter_rows": [{"name": "seed", "value": "7", "evidence": "torch.manual_seed(7)"}],
            "ablation_rows": [{"ablation_name": "full_model", "component": "full_model"}],
            "appendix_hypothesis_diff_summary": [{"stage_name": "stage5_component_ablation", "summary": "Stable carry-over."}],
            "artifact_path_index": {
                "host_run": {
                    "experiment_materials_handoff_json": str(tmp_path / "shared" / "experiment_materials_handoff.json")
                },
                "stages": {
                    "stage5_component_ablation": {"stage_record_json": str(stage5_record)}
                },
            },
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                }
            }
        },
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis survives invalid closure schema.",
        domain="protein_structure",
        experiment_id="exp_local_materials_fallback",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    manifest = json.loads(
        (project_dir / "multimodal_project_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    shared_context = json.loads(
        (project_dir / "writeup_inputs" / "shared_context.json").read_text(
            encoding="utf-8"
        )
    )

    assert manifest["final_closure_consumed"] is False
    assert manifest["materials_handoff_consumed"] is True
    assert manifest["copied_stage_artifacts"]
    assert shared_context["stage_summary_rows"][0]["stage_name"] == "stage5_component_ablation"
    assert shared_context["ablation_rows"][0]["ablation_name"] == "full_model"
    assert (
        manifest["hypothesis"]
        == "Materials handoff final hypothesis should become the paper-facing fallback."
    )


def test_prepare_multimodal_project_exports_validated_nested_payloads_not_stale_root_payloads(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(json.dumps({"rmsd_mean": 0.41}), encoding="utf-8")
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(json.dumps({"dataset_name": "nested_dataset"}), encoding="utf-8")
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(json.dumps({"stage_name": "stage5_component_ablation"}), encoding="utf-8")
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v0",
            "paper_facing_final_hypothesis": {"text": "stale root closure"},
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v0",
        },
        "stages": {
            "execution": {
                "final_closure": {
                    "schema_version": "paper_ready_final_closure_v1",
                    "paper_facing_final_hypothesis": {
                        "text": "nested valid closure",
                        "source": "nested",
                    },
                    "final_result_summary": {"metrics": {"rmsd_mean": 0.41}},
                    "artifact_path_index": {
                        "canonical_artifacts": {
                            "metrics_json": str(metrics_path),
                            "dataset_manifest_json": str(dataset_manifest_path),
                            "run_manifest_json": str(run_manifest_path),
                            "report_md": str(report_path),
                        }
                    },
                },
                "experiment_materials_handoff": {
                    "schema_version": "experiment_materials_handoff_v1",
                    "stage_summary_rows": [],
                    "parameter_rows": [],
                    "ablation_rows": [],
                },
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                },
            }
        },
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Original hypothesis.",
        domain="protein_structure",
        experiment_id="exp_nested_truth",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    exported_closure = json.loads((project_dir / "final_closure.json").read_text(encoding="utf-8"))
    exported_handoff = json.loads((project_dir / "experiment_materials_handoff.json").read_text(encoding="utf-8"))
    manifest = json.loads((project_dir / "multimodal_project_manifest.json").read_text(encoding="utf-8"))

    assert manifest["final_closure_consumed"] is True
    assert manifest["materials_handoff_consumed"] is True
    assert manifest["hypothesis"] == "nested valid closure"
    assert exported_closure["schema_version"] == "paper_ready_final_closure_v1"
    assert exported_closure["paper_facing_final_hypothesis"]["text"] == "nested valid closure"
    assert exported_handoff["schema_version"] == "experiment_materials_handoff_v1"


def test_prepare_multimodal_project_ablation_summary_uses_shared_context_rows_when_closure_invalid(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Config, "USER_PYTHON_PATH", sys.executable)

    artifact_root = tmp_path / "artifacts_source"
    artifact_root.mkdir()
    paper_path = tmp_path / "final_generated_paper.md"
    paper_path.write_text("# Test Paper\n", encoding="utf-8")

    metrics_path = artifact_root / "metrics.json"
    metrics_path.write_text(json.dumps({"rmsd_mean": 0.61}), encoding="utf-8")
    dataset_manifest_path = artifact_root / "dataset_manifest.json"
    dataset_manifest_path.write_text(json.dumps({"dataset_name": "fallback_dataset"}), encoding="utf-8")
    run_manifest_path = artifact_root / "run_manifest.json"
    run_manifest_path.write_text(json.dumps({"stage_name": "stage5_component_ablation"}), encoding="utf-8")
    report_path = artifact_root / "report.md"
    report_path.write_text("# Report\nFallback report.\n", encoding="utf-8")

    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v0",
        },
        "experiment_materials_handoff": {
            "schema_version": "experiment_materials_handoff_v1",
            "ablation_rows": [
                {"ablation_name": "full_model", "component": "full_model", "notes": "best"}
            ],
            "ablation_summary": {
                "component_comparison": {},
                "controlled_fairness_check": {"summary": "Matched dataset and budget."},
            },
            "stage_summary_rows": [],
            "parameter_rows": [],
        },
        "stages": {
            "execution": {
                "artifacts": {
                    "artifact_root": str(artifact_root),
                    "metrics_json": str(metrics_path),
                    "dataset_manifest_json": str(dataset_manifest_path),
                    "run_manifest_json": str(run_manifest_path),
                    "report_md": str(report_path),
                }
            }
        },
    }

    result = prepare_multimodal_project(
        goal="Generate a paper-ready summary of the experiment.",
        hypothesis="Fallback hypothesis.",
        domain="protein_structure",
        experiment_id="exp_ablation_shared_context",
        experiment_results=experiment_results,
        final_objective_summary={"final_objective_status": "satisfied"},
        paper_markdown_path=str(paper_path),
        output_root=tmp_path / "package_output",
    )

    project_dir = Path(result["project_dir"])
    shared_context = json.loads((project_dir / "writeup_inputs" / "shared_context.json").read_text(encoding="utf-8"))
    ablation_summary = json.loads(
        (project_dir / "logs" / "0-run" / "ablation_summary.json").read_text(
            encoding="utf-8"
        )
    )

    assert shared_context["ablation_rows"][0]["ablation_name"] == "full_model"
    assert ablation_summary[0]["ablation_name"] == "full_model"


def test_build_evidence_priority_seed_payload_separates_main_appendix_and_blocked_rows():
    claim_graph = {
        "schema_version": "paper_claim_graph_v1",
        "claims": [
            {
                "claim_id": "claim_core_1",
                "claim_type": "core_claim",
                "main_text_eligible": True,
                "supporting_evidence_ids": ["final_metric_1"],
                "counter_evidence_ids": [],
            },
            {
                "claim_id": "claim_appendix_1",
                "claim_type": "appendix_claim",
                "main_text_eligible": False,
                "supporting_evidence_ids": ["stage_metric_1"],
                "counter_evidence_ids": ["final_metric_2"],
            },
        ],
    }
    evidence_ledger = {
        "schema_version": "paper_evidence_ledger_v1",
        "evidence_rows": [
            {
                "evidence_id": "final_metric_1",
                "recommended_usage": "main",
                "promotion_status": "paper_facing",
                "source_section": "experiments",
            },
            {
                "evidence_id": "stage_metric_1",
                "recommended_usage": "appendix",
                "promotion_status": "paper_facing",
                "source_section": "appendix",
            },
            {
                "evidence_id": "final_metric_2",
                "recommended_usage": "main",
                "promotion_status": "paper_facing",
                "source_section": "experiments",
            },
            {
                "evidence_id": "diagnostic_1",
                "recommended_usage": "appendix",
                "promotion_status": "rejected_for_claim",
                "retain_for_diagnostics": True,
                "source_section": "experiments",
            },
        ],
    }

    payload = multimodal_paper_module._build_evidence_priority_seed_payload(
        claim_graph=claim_graph,
        evidence_ledger=evidence_ledger,
    )

    must_use_ids = {
        row["evidence_id"] for row in payload["must_use_by_default"]
    }
    must_consider_ids = {
        row["evidence_id"] for row in payload["must_consider"]
    }
    appendix_only_ids = {
        row["evidence_id"] for row in payload["appendix_only"]
    }
    blocked_ids = {
        row["evidence_id"] for row in payload["do_not_use_as_support"]
    }

    assert payload["schema_version"] == "paper_evidence_priority_seed_v1"
    assert must_use_ids == {"final_metric_1"}
    assert must_consider_ids == {"final_metric_1", "stage_metric_1"}
    assert "stage_metric_1" in appendix_only_ids
    assert blocked_ids == {"final_metric_2", "diagnostic_1"}


def test_build_citation_intent_seed_payload_uses_section_requirements_and_candidates():
    section_inputs = {
        "introduction": {
            "citation_requirements": [
                "Use broad problem-setting or perspective citations that justify why the task matters."
            ],
            "reference_candidates": [
                {"cite_key": "Example2024Retrieval", "title": "Example paper"}
            ],
            "secondary_reference_candidates": [
                {"cite_key": "Example2022Baseline", "title": "Baseline paper"}
            ],
            "claim_refs": ["claim_core_1"],
        },
        "related_work": {
            "citation_requirements": [
                "Cite representative prior methods and organize them by comparison family."
            ],
            "reference_candidates": [],
            "secondary_reference_candidates": [],
            "claim_refs": [],
        },
    }

    payload = multimodal_paper_module._build_citation_intent_seed_payload(
        section_inputs=section_inputs,
    )

    assert payload["schema_version"] == "paper_citation_intent_seed_v1"
    assert payload["intent_count"] == 2
    intro_intent = next(
        intent
        for intent in payload["intents"]
        if intent["section"] == "introduction"
    )
    related_work_intent = next(
        intent
        for intent in payload["intents"]
        if intent["section"] == "related_work"
    )
    assert intro_intent["strength"] == "required"
    assert intro_intent["candidate_citation_ids"] == [
        "Example2024Retrieval",
        "Example2022Baseline",
    ]
    assert intro_intent["related_claim_ids"] == ["claim_core_1"]
    assert related_work_intent["strength"] == "gap_allowed"
    assert related_work_intent["candidate_citation_ids"] == []


def test_build_review_memory_payload_collects_section_citation_and_appendix_patterns():
    section_inputs = {
        "experiments": {
            "evidence_ids": ["paired_metric_1"],
            "limitations_refs": ["claim_core_1"],
            "missing_evidence_refs": [
                {
                    "claim_id": "claim_core_1",
                    "missing_evidence": ["Need multi-seed support."],
                }
            ],
            "counter_evidence_refs": [
                {
                    "claim_id": "claim_core_1",
                    "counter_evidence_ids": ["counter_metric_1"],
                }
            ],
        }
    }
    figure_cards_manifest = {
        "figure_cards": [
            {
                "figure_id": "appendix_training_loss",
                "figure_type": "appendix",
                "allowed_locations": ["appendix"],
                "allowed_claim_ids": ["claim_appendix_1"],
                "data_source_ids": ["stage_metric_1"],
            }
        ]
    }
    citation_intent_seed = {
        "intents": [
            {
                "intent_id": "citation_intent_related_work_1",
                "section": "related_work",
                "strength": "gap_allowed",
                "candidate_citation_ids": [],
                "related_claim_ids": [],
            },
            {
                "intent_id": "citation_intent_introduction_1",
                "section": "introduction",
                "strength": "required",
                "candidate_citation_ids": ["Example2024Retrieval"],
                "related_claim_ids": ["claim_core_1"],
            },
        ]
    }
    reflection_brief = {
        "paper_title": "Structured Review Memory Test",
        "evidence_stance": "mixed",
        "sections": {"experiments": {}, "related_work": {}},
    }

    payload = multimodal_paper_module._build_review_memory_payload(
        section_inputs=section_inputs,
        figure_cards_manifest=figure_cards_manifest,
        citation_intent_seed=citation_intent_seed,
        reflection_brief=reflection_brief,
    )

    categories = {
        pattern["category"] for pattern in payload["patterns"]
    }
    assert payload["schema_version"] == "paper_review_memory_v1"
    assert payload["paper_title"] == "Structured Review Memory Test"
    assert payload["pattern_count"] == len(payload["patterns"])
    assert payload["tracked_sections"] == ["experiments", "related_work"]
    assert "claim_limitations" in categories
    assert "missing_evidence" in categories
    assert "counter_evidence" in categories
    assert "citation_gap" in categories
    assert "citation_anchor" in categories
    assert "figure_boundary" in categories
