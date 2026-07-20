from __future__ import annotations

import json
import tempfile
from pathlib import Path

import scripts.multimodal_codex_content_reviewer as content_reviewer_module
import scripts.multimodal_codex_paper_reviewer as pdf_reviewer_module
import scripts.multimodal_codex_paper_route as route_module


def _make_workspace_tmp_dir() -> Path:
    root = Path.cwd() / ".pytest_tmp_paper_stage_codex_bundles"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=str(root)))


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _build_minimal_project(project_dir: Path) -> None:
    writeup_inputs_dir = project_dir / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    figure_cards_dir = project_dir / "figure_cards"
    sections_dir.mkdir(parents=True, exist_ok=True)
    figure_cards_dir.mkdir(parents=True, exist_ok=True)

    (project_dir / "paper.md").write_text("# Seed Draft\n", encoding="utf-8")
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-bundle-test",
            "rendered_main_figure_names": ["main_fig_1.png"],
            "rendered_appendix_figure_names": ["appendix_fig_1.png"],
        },
    )
    _write_json(
        project_dir / "research_packet.json",
        {
            "paper_title": "Bundle Test Paper",
            "research_question": "Does retrieval help?",
            "hypothesis": "Retrieval improves the baseline.",
            "method_summary": "A compact method summary.",
            "constraints": {
                "venue": "emnlp",
                "page_limit": 8,
                "main_text_page_target": 8,
                "main_text_page_policy": "exact",
                "main_text_page_constraint": "hard",
            },
        },
    )
    _write_json(
        project_dir / "evidence_ledger.json",
        {
            "schema_version": "paper_evidence_ledger_v1",
            "evidence_rows": [
                {
                    "evidence_id": "final_metric_1",
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "metric_name": "rmsd",
                    "metric_value": 1.1,
                    "source_artifact_key": "metrics_json",
                },
                {
                    "evidence_id": "stage_metric_1",
                    "recommended_usage": "appendix",
                    "source_section": "appendix",
                    "summary": "Appendix-only stage evidence.",
                    "source_stage": "stage4",
                },
            ],
        },
    )
    _write_json(
        project_dir / "claim_graph.json",
        {
            "schema_version": "paper_claim_graph_v1",
            "claims": [
                {
                    "claim_id": "claim_core_1",
                    "claim_text": "The model improves the main benchmark.",
                    "main_text_eligible": True,
                    "recommended_section": "experiments",
                    "supporting_evidence_ids": ["final_metric_1"],
                    "counter_evidence_ids": [],
                },
                {
                    "claim_id": "claim_appendix_1",
                    "claim_text": "Stage summaries add appendix context.",
                    "main_text_eligible": False,
                    "recommended_section": "conclusion",
                    "supporting_evidence_ids": ["stage_metric_1"],
                    "counter_evidence_ids": [],
                },
            ],
        },
    )
    _write_json(project_dir / "artifact_plan.json", {"artifacts": []})
    _write_json(
        project_dir / "evidence_priority_seed.json",
        {
            "must_use_by_default": [
                {
                    "evidence_id": "final_metric_1",
                    "claim_ids": ["claim_core_1"],
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "reason": "Primary benchmark evidence.",
                }
            ],
            "must_consider": [],
            "appendix_only": [
                {
                    "evidence_id": "stage_metric_1",
                    "claim_ids": ["claim_appendix_1"],
                    "recommended_usage": "appendix",
                    "source_section": "appendix",
                    "reason": "Appendix-only context.",
                }
            ],
            "do_not_use_as_support": [],
        },
    )
    _write_json(
        project_dir / "citation_intent_seed.json",
        {
            "intents": [
                {
                    "intent_id": "citation_intent_intro_1",
                    "section": "introduction",
                    "purpose": "Set up the problem.",
                    "strength": "required",
                    "candidate_citation_ids": ["cite_1"],
                    "related_claim_ids": ["claim_core_1"],
                }
            ]
        },
    )
    _write_json(
        project_dir / "citation_candidates.json",
        {
            "candidates": [
                {
                    "citation_id": "cite_1",
                    "cite_key": "Example2024",
                    "title": "Example Retrieval Paper",
                }
            ]
        },
    )
    _write_json(
        project_dir / "paper_figure_data.json",
        {
            "schema_version": "scientific_plotting_figure_bundle_v1",
            "main_figure_specs": [],
            "appendix_figure_specs": [],
        },
    )
    _write_json(
        project_dir / "figure_manifest.json",
        {
            "schema_version": "scientific_plotting_manifest_v1",
            "main_figure_names": ["main_fig_1.png"],
            "appendix_figure_names": ["appendix_fig_1.png"],
            "blocked_figures": [],
            "render_log": [],
        },
    )
    _write_json(
        project_dir / "figure_review.json",
        {"summary": {"approved_main_figure_count": 1}, "figure_reviews": []},
    )
    _write_json(
        figure_cards_dir / "manifest.json",
        {
            "figure_cards": [
                {
                    "figure_id": "main_fig_1",
                    "figure_path": str(project_dir / "figures" / "main_fig_1.png"),
                    "figure_type": "main",
                    "allowed_locations": ["experiments"],
                    "allowed_claim_ids": ["claim_core_1"],
                    "data_source_ids": ["final_metric_1"],
                    "review_status": "approved_main",
                }
            ]
        },
    )
    _write_json(
        writeup_inputs_dir / "manifest.json",
        {
            "schema_version": "multimodal_writeup_inputs_manifest_v1",
            "six_section_order": list(route_module.SIX_SECTION_ORDER),
            "section_inputs": {
                section_id: f"sections/{section_id}.json"
                for section_id in route_module.SIX_SECTION_ORDER
            },
            "approved_main_figures": ["main_fig_1.png"],
            "approved_appendix_figures": ["appendix_fig_1.png"],
            "main_text_page_target": 8,
            "main_text_page_policy": "exact",
            "max_main_figures": 3,
            "max_appendix_figures": 4,
        },
    )
    _write_json(
        writeup_inputs_dir / "core_brief.json",
        {
            "paper_title": "Bundle Test Paper",
            "goal": "Bundle goal",
            "domain": "protein_structure",
            "paper_facing_hypothesis": "Retrieval improves the baseline.",
            "key_findings": ["RMSD improves on the benchmark."],
            "ranked_numeric_metrics": [
                {"metric_name": "rmsd", "metric_value": 1.1, "effect_direction": "down"}
            ],
            "main_claim_summaries": [
                {"claim_id": "claim_core_1", "section": "experiments", "summary": "Main claim."}
            ],
            "main_artifact_summaries": [
                {"artifact_id": "main_fig_1", "placement": "experiments", "summary": "Main figure."}
            ],
        },
    )
    _write_json(writeup_inputs_dir / "shared_context.json", {"paper_title": "Bundle Test Paper"})
    _write_json(writeup_inputs_dir / "section_briefs.json", {"sections": {}})
    _write_json(writeup_inputs_dir / "appendix_support.json", {"appendix_repro_summary": []})
    _write_json(writeup_inputs_dir / "appendix_brief.json", {"appendix": []})
    _write_json(writeup_inputs_dir / "reflection_brief.json", {"paper_title": "Bundle Test Paper"})
    for section_id in route_module.SIX_SECTION_ORDER:
        _write_json(sections_dir / f"{section_id}.json", {"section_id": section_id, "notes": [f"{section_id} notes"]})
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-bundle-test",
            "rendered_main_figure_names": ["main_fig_1.png"],
            "rendered_appendix_figure_names": ["appendix_fig_1.png"],
            "package_build": {
                "core_artifacts": {
                    "writeup_inputs_manifest_json": route_module._path_hash_entry(
                        writeup_inputs_dir / "manifest.json",
                        relative_to=project_dir,
                    ),
                    "research_packet_json": route_module._path_hash_entry(
                        project_dir / "research_packet.json",
                        relative_to=project_dir,
                    ),
                    "evidence_ledger_json": route_module._path_hash_entry(
                        project_dir / "evidence_ledger.json",
                        relative_to=project_dir,
                    ),
                    "claim_graph_json": route_module._path_hash_entry(
                        project_dir / "claim_graph.json",
                        relative_to=project_dir,
                    ),
                    "artifact_plan_json": route_module._path_hash_entry(
                        project_dir / "artifact_plan.json",
                        relative_to=project_dir,
                    ),
                    "figure_review_json": route_module._path_hash_entry(
                        project_dir / "figure_review.json",
                        relative_to=project_dir,
                    ),
                    "paper_figure_data_json": route_module._path_hash_entry(
                        project_dir / "paper_figure_data.json",
                        relative_to=project_dir,
                    ),
                    "figure_manifest_json": route_module._path_hash_entry(
                        project_dir / "figure_manifest.json",
                        relative_to=project_dir,
                    ),
                    "citation_candidates_json": route_module._path_hash_entry(
                        project_dir / "citation_candidates.json",
                        relative_to=project_dir,
                    ),
                }
            },
        },
    )


def _materialize_draft_sidecars(project_dir: Path) -> dict:
    projection = route_module._materialize_projection_artifacts(project_dir)
    route_module._write_fallback_paper_plan(project_dir=project_dir, projection=projection)
    paper_codex = project_dir / "paper_codex.md"
    paper_codex.write_text(
        "# Bundle Test Paper\n\n"
        "## Abstract\nMain result summary.\n\n"
        "## Introduction\nProblem context.\n\n"
        "## Related Work\nPrior work.\n\n"
        "## Methodology\nMethod details.\n\n"
        "## Experiments\nMain benchmark evidence.\n\n"
        "## Conclusion\nConservative takeaway.\n",
        encoding="utf-8",
    )
    draft_dir = project_dir / "codex_route" / "draft"
    support_dir = draft_dir / route_module.SECTION_SUPPORT_MAPS_DIRNAME
    support_dir.mkdir(parents=True, exist_ok=True)
    _write_json(draft_dir / "claim_policy.json", {"claims": []})
    _write_json(draft_dir / "section_tasks.json", {"sections": []})
    _write_json(draft_dir / "sentence_manifest.json", {"sentences": []})
    _write_json(
        support_dir / "manifest.json",
        {
            "sections": [
                {
                    "section_id": "experiments",
                    "path": str((support_dir / "experiments.json").resolve()),
                },
                {
                    "section_id": "conclusion",
                    "path": str((support_dir / "conclusion.json").resolve()),
                },
            ]
        },
    )
    _write_json(support_dir / "experiments.json", {"section_id": "experiments"})
    _write_json(support_dir / "conclusion.json", {"section_id": "conclusion"})
    return projection


def _write_render_artifacts(project_dir: Path) -> None:
    render_dir = project_dir / "codex_route" / "render"
    page_images_dir = render_dir / "page_images"
    latex_dir = render_dir / "latex"
    render_dir.mkdir(parents=True, exist_ok=True)
    page_images_dir.mkdir(parents=True, exist_ok=True)
    latex_dir.mkdir(parents=True, exist_ok=True)
    (render_dir / "paper_codex_route.pdf").write_bytes(b"%PDF-1.4 bundle-test\n")
    (page_images_dir / "page_001.png").write_bytes(b"png")
    _write_json(
        render_dir / "page_summaries.json",
        {
            "schema_version": "paper_codex_route_page_summaries_v1",
            "page_count": 1,
            "pages": [{"page_number": 1, "summary_line": "Main page", "text_excerpt": "Bundle review page."}],
        },
    )
    _write_json(
        render_dir / "render_manifest.json",
        {
            "schema_version": "paper_codex_route_render_manifest_v1",
            "success": True,
            "render_pdf_path": str((render_dir / "paper_codex_route.pdf").resolve()),
            "render_latex_dir": str(latex_dir.resolve()),
            "page_summaries_path": str((render_dir / "page_summaries.json").resolve()),
            "page_count": 1,
        },
    )


def _normalize_path(value: str) -> str:
    return str(value).replace("\\", "/")


def test_role_scoped_bundles_expose_only_required_inputs():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)

    projection = route_module._materialize_projection_artifacts(project_dir)
    route_module._write_fallback_paper_plan(project_dir=project_dir, projection=projection)

    planner_bundle = route_module._planner_input_bundle_payload(
        project_dir=project_dir,
        projection=projection,
    )
    writer_bundle = route_module._writer_draft_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )

    assert planner_bundle["schema_version"] == "paper_stage_planner_input_bundle_v1"
    assert all("render_manifest.json" not in path and "page_images" not in path for path in planner_bundle["visible_input_paths"])
    assert any(path.endswith("paper_context_compact.json") for path in planner_bundle["visible_input_paths"])
    assert any(path.endswith("paper_plan.json") for path in planner_bundle["visible_output_paths"])

    assert writer_bundle["schema_version"] == "paper_stage_writer_draft_bundle_v1"
    assert writer_bundle["mode"] == "draft"
    assert "figure_inventory_path" not in writer_bundle
    assert "citation_index_path" not in writer_bundle
    assert any(path.endswith("paper_plan.json") for path in writer_bundle["visible_input_paths"])
    assert any(path.endswith("paper.md") for path in writer_bundle["visible_input_paths"])
    assert all(
        "figure_inventory.json" not in path
        and "citation_index.json" not in path
        and "claim_graph.json" not in path
        for path in writer_bundle["visible_input_paths"]
    )
    assert all(
        "reference_layout_profile.json" not in path
        for path in writer_bundle["visible_input_paths"]
    )
    assert all("render_manifest.json" not in path and "page_images" not in path for path in writer_bundle["visible_input_paths"])
    introduction_packet = json.loads(
        Path(writer_bundle["section_source_packet_paths"]["introduction"]).read_text(
            encoding="utf-8"
        )
    )
    experiments_packet = json.loads(
        Path(writer_bundle["section_source_packet_paths"]["experiments"]).read_text(
            encoding="utf-8"
        )
    )
    assert introduction_packet["citation_rows"][0]["intent_id"] == "citation_intent_intro_1"
    assert experiments_packet["figure_rows"][0]["figure_id"] == "main_fig_1"


def test_writer_revision_bundle_targets_only_issue_referenced_sections():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    projection = _materialize_draft_sidecars(project_dir)

    issue_packet_path = project_dir / "paper_stage" / "reviews" / "content_review_issue_packet.json"
    _write_json(
        issue_packet_path,
        {
            "issues": [
                {
                    "issue_id": "issue_experiments_support",
                    "section_id": "experiments",
                }
            ]
        },
    )

    revision_bundle = route_module._writer_revision_bundle_payload(
        project_dir=project_dir,
        projection=projection,
        review_issue_packet_path=issue_packet_path,
        output_schema_path=route_module.DEFAULT_SCHEMA_PATH.resolve(),
    )

    assert revision_bundle["schema_version"] == "paper_stage_writer_revision_bundle_v1"
    assert revision_bundle["mode"] == "revision"
    assert list(revision_bundle["target_section_packet_paths"].keys()) == ["experiments"]
    assert all("conclusion.json" not in path for path in revision_bundle["visible_input_paths"])


def test_content_and_pdf_review_bundles_are_role_scoped():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_draft_sidecars(project_dir)
    _write_render_artifacts(project_dir)

    content_bundle = content_reviewer_module._build_content_review_bundle(project_dir)
    pdf_bundle = pdf_reviewer_module._build_reviewer_inputs(project_dir)

    assert content_bundle["schema_version"] == "paper_stage_content_review_bundle_v1"
    assert any(path.endswith("paper_plan.json") for path in content_bundle["visible_input_paths"])
    assert any(
        _normalize_path(path).endswith("section_support_maps/manifest.json")
        for path in content_bundle["visible_input_paths"]
    )
    assert all(
        "render_manifest.json" not in _normalize_path(path)
        and "page_images" not in _normalize_path(path)
        for path in content_bundle["visible_input_paths"]
    )

    assert pdf_bundle["schema_version"] == "paper_stage_pdf_review_bundle_v1"
    assert any(
        _normalize_path(path).endswith("pdf_review_context.json")
        for path in pdf_bundle["visible_input_paths"]
    )
    assert any(
        _normalize_path(path).endswith("paper_codex_route.pdf")
        for path in pdf_bundle["visible_input_paths"]
    )
    assert all(
        "page_images" not in _normalize_path(path)
        for path in pdf_bundle["visible_input_paths"]
    )
    assert all(
        "claim_policy.json" not in _normalize_path(path)
        and "sentence_manifest.json" not in _normalize_path(path)
        for path in pdf_bundle["visible_input_paths"]
    )
