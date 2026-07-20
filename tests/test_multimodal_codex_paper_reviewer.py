from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import scripts.multimodal_codex_paper_reviewer as pdf_reviewer_module
import scripts.multimodal_codex_paper_route as writer_route_module


def _make_workspace_tmp_dir() -> Path:
    root = Path.cwd() / ".pytest_tmp_multimodal_codex_paper_reviewer"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=str(root)))


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _normalize_path(value: str) -> str:
    return str(value).replace("\\", "/")


def _build_minimal_project(project_dir: Path) -> None:
    writeup_inputs_dir = project_dir / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    figure_cards_dir = project_dir / "figure_cards"
    sections_dir.mkdir(parents=True, exist_ok=True)
    figure_cards_dir.mkdir(parents=True, exist_ok=True)

    (project_dir / "paper.md").write_text("# Paper\n", encoding="utf-8")
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-reviewer",
            "rendered_main_figure_names": ["main_tm_delta_comparison.png"],
            "rendered_appendix_figure_names": ["appendix_training_loss.png"],
        },
    )
    _write_json(
        project_dir / "research_packet.json",
        {
            "paper_title": "Reviewer Route Test",
            "research_question": "Does retrieval help?",
            "hypothesis": "Retrieval improves the controlled baseline.",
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
                }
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
                }
            ],
        },
    )
    _write_json(project_dir / "artifact_plan.json", {"artifacts": []})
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
            "main_figure_names": ["main_tm_delta_comparison.png"],
            "appendix_figure_names": ["appendix_training_loss.png"],
            "blocked_figures": [],
            "render_log": [],
        },
    )
    _write_json(
        project_dir / "figure_review.json",
        {"summary": {"approved_main_figure_count": 1}, "figure_reviews": []},
    )
    _write_json(
        project_dir / "citation_candidates.json",
        {
            "candidates": [
                {
                    "citation_id": "Example2024Retrieval",
                    "title": "Retrieval for Protein Structure",
                }
            ]
        },
    )
    _write_json(
        project_dir / "evidence_priority_seed.json",
        {
            "must_use_by_default": [
                {
                    "evidence_id": "final_metric_1",
                    "claim_ids": ["claim_core_1"],
                    "recommended_usage": "main",
                    "source_section": "experiments",
                    "reason": "Main evidence.",
                }
            ],
            "must_consider": [],
            "appendix_only": [],
            "do_not_use_as_support": [],
        },
    )
    _write_json(
        project_dir / "citation_intent_seed.json",
        {
            "intents": [
                {
                    "intent_id": "citation_intent_introduction_1",
                    "section": "introduction",
                    "purpose": "Use broad problem-setting citations.",
                    "strength": "required",
                    "candidate_citation_ids": ["Example2024Retrieval"],
                    "related_claim_ids": ["claim_core_1"],
                }
            ]
        },
    )
    _write_json(
        figure_cards_dir / "manifest.json",
        {
            "figure_cards": [
                {
                    "figure_id": "main_tm_delta_comparison",
                    "figure_path": str(project_dir / "figures" / "main_tm_delta_comparison.png"),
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
            "six_section_order": list(writer_route_module.SIX_SECTION_ORDER),
            "section_inputs": {
                section_id: f"sections/{section_id}.json"
                for section_id in writer_route_module.SIX_SECTION_ORDER
            },
            "approved_main_figures": ["main_tm_delta_comparison.png"],
            "approved_appendix_figures": ["appendix_training_loss.png"],
            "main_text_page_target": 8,
            "main_text_page_policy": "exact",
            "max_main_figures": 3,
            "max_appendix_figures": 4,
        },
    )
    _write_json(
        writeup_inputs_dir / "core_brief.json",
        {
            "paper_title": "Reviewer Route Test",
            "goal": "goal",
            "domain": "protein_structure",
            "paper_facing_hypothesis": "Retrieval improves the baseline.",
            "key_findings": ["Main benchmark improves."],
        },
    )
    _write_json(writeup_inputs_dir / "shared_context.json", {"paper_title": "Reviewer Route Test"})
    _write_json(writeup_inputs_dir / "section_briefs.json", {"sections": {}})
    _write_json(writeup_inputs_dir / "appendix_brief.json", {"appendix": []})
    _write_json(writeup_inputs_dir / "appendix_support.json", {"appendix_repro_summary": []})
    _write_json(writeup_inputs_dir / "reflection_brief.json", {"paper_title": "Reviewer Route Test"})
    for section_id in writer_route_module.SIX_SECTION_ORDER:
        _write_json(sections_dir / f"{section_id}.json", {"section_id": section_id, "notes": []})
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-reviewer",
            "rendered_main_figure_names": ["main_tm_delta_comparison.png"],
            "rendered_appendix_figure_names": ["appendix_training_loss.png"],
            "package_build": {
                "core_artifacts": {
                    "writeup_inputs_manifest_json": writer_route_module._path_hash_entry(
                        writeup_inputs_dir / "manifest.json",
                        relative_to=project_dir,
                    ),
                    "research_packet_json": writer_route_module._path_hash_entry(
                        project_dir / "research_packet.json",
                        relative_to=project_dir,
                    ),
                    "evidence_ledger_json": writer_route_module._path_hash_entry(
                        project_dir / "evidence_ledger.json",
                        relative_to=project_dir,
                    ),
                    "claim_graph_json": writer_route_module._path_hash_entry(
                        project_dir / "claim_graph.json",
                        relative_to=project_dir,
                    ),
                    "artifact_plan_json": writer_route_module._path_hash_entry(
                        project_dir / "artifact_plan.json",
                        relative_to=project_dir,
                    ),
                    "paper_figure_data_json": writer_route_module._path_hash_entry(
                        project_dir / "paper_figure_data.json",
                        relative_to=project_dir,
                    ),
                    "figure_manifest_json": writer_route_module._path_hash_entry(
                        project_dir / "figure_manifest.json",
                        relative_to=project_dir,
                    ),
                    "figure_review_json": writer_route_module._path_hash_entry(
                        project_dir / "figure_review.json",
                        relative_to=project_dir,
                    ),
                }
            },
        },
    )


def _materialize_writer_sidecars(project_dir: Path) -> None:
    projection = writer_route_module._materialize_projection_artifacts(project_dir)
    writer_route_module._write_fallback_paper_plan(project_dir=project_dir, projection=projection)
    (project_dir / "paper_codex.md").write_text(
        "# Reviewer Route Test\n\n"
        "## Abstract\nThe benchmark improves from 1.20 to 1.10.\n\n"
        "## Introduction\nContext for the controlled comparison.\n\n"
        "## Related Work\nPrior retrieval-aware baselines motivate the setup.\n\n"
        "## Methodology\nWe add retrieval conditioning to a fixed baseline.\n\n"
        "## Experiments\nRMSD improves on the main benchmark.\n\n"
        "## Conclusion\nThe gain is modest and should be interpreted conservatively.\n",
        encoding="utf-8",
    )


def _write_render_artifacts(project_dir: Path) -> None:
    paths = pdf_reviewer_module._route_paths(project_dir)
    render_source_markdown_path = project_dir / "paper.md"
    paths["render_dir"].mkdir(parents=True, exist_ok=True)
    paths["render_latex_dir"].mkdir(parents=True, exist_ok=True)
    paths["render_page_images_dir"].mkdir(parents=True, exist_ok=True)
    paths["render_pdf_path"].write_bytes(b"%PDF-1.4 reviewer-test\n")
    (paths["render_latex_dir"] / "template.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nReviewer route.\n\\end{document}\n",
        encoding="utf-8",
    )
    (paths["render_page_images_dir"] / "page_001.png").write_bytes(b"png")
    (paths["render_page_images_dir"] / "page_002.png").write_bytes(b"png")
    _write_json(
        paths["render_page_summaries_path"],
        {
            "schema_version": "paper_codex_route_page_summaries_v1",
            "pdf_path": str(paths["render_pdf_path"]),
            "page_count": 2,
            "page_image_count": 2,
            "page_summary_count": 2,
            "image_generation_errors": [],
            "pages": [
                {"page_number": 1, "summary_line": "Page one summary.", "text_excerpt": "Page one excerpt."},
                {"page_number": 2, "summary_line": "Page two summary.", "text_excerpt": "Page two excerpt."},
            ],
        },
    )
    _write_json(
        paths["render_manifest_path"],
        {
            "schema_version": "paper_codex_route_render_manifest_v1",
            "compile_success": True,
            "compile_fallback_to_native": False,
            "source_pdf_path": str(paths["render_pdf_path"]),
            "render_pdf_path": str(paths["render_pdf_path"]),
            "latex_source_dir": str(paths["render_latex_dir"]),
            "render_latex_dir": str(paths["render_latex_dir"]),
            "latex_template_path": str(paths["render_latex_dir"] / "template.tex"),
            "render_source_markdown_path": str(render_source_markdown_path),
            "render_source_markdown_sha256": pdf_reviewer_module._sha256_file(
                render_source_markdown_path
            ),
            "page_images_dir": str(paths["render_page_images_dir"]),
            "page_summaries_path": str(paths["render_page_summaries_path"]),
            "page_count": 2,
            "page_image_count": 2,
            "page_summary_count": 2,
            "success": True,
        },
    )


def _setup_project_with_render(project_dir: Path) -> None:
    _build_minimal_project(project_dir)
    _materialize_writer_sidecars(project_dir)
    _write_render_artifacts(project_dir)


def test_pdf_review_bundle_contains_render_assets_and_context_only():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)

    reviewer_inputs = pdf_reviewer_module._build_reviewer_inputs(project_dir)

    assert reviewer_inputs["schema_version"] == "paper_stage_pdf_review_bundle_v1"
    assert reviewer_inputs["review_mode"] == "read_only"
    assert reviewer_inputs["render_page_count"] == 2
    assert reviewer_inputs["expected_main_page_count"] == 8
    assert reviewer_inputs["references_start_is_page_top"] == 0
    assert reviewer_inputs["render_manifest_sha256"]
    assert reviewer_inputs["render_pdf_sha256"]
    assert reviewer_inputs["render_page_summaries_sha256"]
    assert reviewer_inputs["render_source_markdown_sha256"]
    assert any(_normalize_path(path).endswith("pdf_review_context.json") for path in reviewer_inputs["visible_input_paths"])
    assert any(_normalize_path(path).endswith("paper_codex_route.pdf") for path in reviewer_inputs["visible_input_paths"])
    assert all(
        "claim_policy.json" not in _normalize_path(path)
        and "sentence_manifest.json" not in _normalize_path(path)
        and "paper_stage/core/claim_index.json" not in _normalize_path(path)
        and "paper_codex.md" not in _normalize_path(path)
        for path in reviewer_inputs["visible_input_paths"]
    )


def test_pdf_review_prompt_uses_core_and_pdf_review_skills():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)

    reviewer_workspace = pdf_reviewer_module._build_reviewer_workspace_copy(project_dir)
    reviewer_inputs = pdf_reviewer_module._build_reviewer_inputs(project_dir)
    prompt = pdf_reviewer_module._build_prompt(
        reviewer_inputs_path=Path(reviewer_workspace["workspace_pdf_review_bundle_path"]).resolve(),
        output_schema_path=Path(reviewer_workspace["workspace_output_schema_path"]).resolve(),
        core_skill_path=Path(reviewer_workspace["workspace_core_skill_path"]).resolve(),
        pdf_review_skill_path=Path(reviewer_workspace["workspace_pdf_review_skill_path"]).resolve(),
        reviewer_inputs=reviewer_inputs,
    )

    assert "independent PDF reviewer" in prompt
    assert "ai4s-paper-core" in prompt
    assert "ai4s-paper-pdf-review" in prompt
    assert "exactly 8 page(s)" in prompt
    assert "References appears at the top of page 8" in prompt
    assert "Do not modify any files." in prompt


def test_materialize_pdf_review_outputs_injects_main_page_budget_issue():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)

    reviewer_inputs = pdf_reviewer_module._build_reviewer_inputs(project_dir)
    parsed_output = {
        "schema_version": "paper_codex_reviewer_output_v1",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "The rendered draft looks coherent on a first pass.",
        "review_verdict": "pass",
        "review_verdict_output_path": reviewer_inputs["review_verdict_output_path"],
        "review_issue_packet_output_path": reviewer_inputs["review_issue_packet_output_path"],
        "issues": [],
        "blocking_issue_ids": [],
        "inspected_artifacts": [
            reviewer_inputs["render_manifest_path"],
            reviewer_inputs["render_page_summaries_path"],
        ],
        "remaining_risks": [],
    }

    result = pdf_reviewer_module._materialize_reviewer_outputs(
        project_dir=project_dir,
        reviewer_inputs=reviewer_inputs,
        parsed_output=parsed_output,
    )
    issue_packet = json.loads(Path(result["review_issue_packet_path"]).read_text(encoding="utf-8"))

    assert result["success"] is True
    assert result["review_verdict"] == "revise"
    assert result["blocking_issue_count"] == 1
    assert issue_packet["blocking_issue_ids"] == ["issue_main_page_budget"]
    assert issue_packet["page_budget"]["expected_main_page_count"] == 8
    assert issue_packet["page_budget"]["actual_main_page_count"] == 2
    injected_issue = next(
        issue for issue in issue_packet["issues"] if issue["issue_id"] == "issue_main_page_budget"
    )
    assert injected_issue["required_action"] == "layout_patch"


def test_materialize_pdf_review_outputs_injects_references_window_violation():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)

    reviewer_inputs = pdf_reviewer_module._build_reviewer_inputs(project_dir)
    reviewer_inputs["main_text_page_count_estimate"] = 8
    reviewer_inputs["main_page_count_estimate"] = 8
    reviewer_inputs["references_start_page_estimate"] = 9
    reviewer_inputs["references_start_is_page_top"] = 0
    parsed_output = {
        "schema_version": "paper_codex_reviewer_output_v1",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "The rendered draft appears to satisfy the main page target.",
        "review_verdict": "pass",
        "review_verdict_output_path": reviewer_inputs["review_verdict_output_path"],
        "review_issue_packet_output_path": reviewer_inputs["review_issue_packet_output_path"],
        "issues": [],
        "blocking_issue_ids": [],
        "inspected_artifacts": [
            reviewer_inputs["render_manifest_path"],
            reviewer_inputs["render_page_summaries_path"],
        ],
        "remaining_risks": [],
    }

    result = pdf_reviewer_module._materialize_reviewer_outputs(
        project_dir=project_dir,
        reviewer_inputs=reviewer_inputs,
        parsed_output=parsed_output,
    )
    issue_packet = json.loads(Path(result["review_issue_packet_path"]).read_text(encoding="utf-8"))
    injected_issue = next(
        issue for issue in issue_packet["issues"] if issue["issue_id"] == "issue_main_page_budget"
    )

    assert result["success"] is True
    assert result["review_verdict"] == "revise"
    assert issue_packet["blocking_issue_ids"] == ["issue_main_page_budget"]
    assert issue_packet["page_budget"]["expected_main_page_count"] == 8
    assert issue_packet["page_budget"]["actual_main_page_count"] == 8
    assert issue_packet["page_budget"]["references_start_page_estimate"] == 9
    assert issue_packet["page_budget"]["references_start_is_page_top"] == 0
    assert issue_packet["page_budget"]["page_budget_mismatch"] is True
    assert "References should begin after body text on page 8 or at the top of page 9." in injected_issue["detail"]
    assert injected_issue["page_numbers"] == [9]


def test_materialize_pdf_review_outputs_does_not_duplicate_existing_page_budget_issue():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)

    reviewer_inputs = pdf_reviewer_module._build_reviewer_inputs(project_dir)
    parsed_output = {
        "schema_version": "paper_codex_reviewer_output_v1",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "The rendered draft misses the exact page budget.",
        "review_verdict": "revise",
        "review_verdict_output_path": reviewer_inputs["review_verdict_output_path"],
        "review_issue_packet_output_path": reviewer_inputs["review_issue_packet_output_path"],
        "issues": [
            {
                "issue_id": "pdf-page-budget-main-underflow",
                "status": "open",
                "severity": "blocking",
                "category": "layout",
                "title": "Main text ends after 2 pages instead of the required exact 8",
                "detail": "The rendered artifact misses the hard main-page budget by 6 pages.",
                "required_action": "add_support",
                "section_id": "main_text",
                "sentence_ids": [],
                "page_numbers": [2, 3],
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": [],
                "citation_ids": [],
                "verification_result": "pending",
            }
        ],
        "blocking_issue_ids": ["pdf-page-budget-main-underflow"],
        "inspected_artifacts": [
            reviewer_inputs["render_manifest_path"],
            reviewer_inputs["render_page_summaries_path"],
        ],
        "remaining_risks": [],
    }

    result = pdf_reviewer_module._materialize_reviewer_outputs(
        project_dir=project_dir,
        reviewer_inputs=reviewer_inputs,
        parsed_output=parsed_output,
    )
    issue_packet = json.loads(Path(result["review_issue_packet_path"]).read_text(encoding="utf-8"))

    assert result["success"] is True
    assert issue_packet["blocking_issue_ids"] == ["pdf-page-budget-main-underflow"]
    assert len(issue_packet["issues"]) == 1
    assert issue_packet["issues"][0]["required_action"] == "layout_patch"


def test_materialize_pdf_review_outputs_rejects_stale_render_inputs():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)

    reviewer_inputs = pdf_reviewer_module._build_reviewer_inputs(project_dir)
    Path(reviewer_inputs["render_pdf_path"]).write_bytes(b"%PDF-1.4 reviewer-test-updated\n")
    parsed_output = {
        "schema_version": "paper_codex_reviewer_output_v1",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "The rendered draft looks coherent on a first pass.",
        "review_verdict": "pass",
        "review_verdict_output_path": reviewer_inputs["review_verdict_output_path"],
        "review_issue_packet_output_path": reviewer_inputs["review_issue_packet_output_path"],
        "issues": [],
        "blocking_issue_ids": [],
        "inspected_artifacts": [
            reviewer_inputs["render_manifest_path"],
            reviewer_inputs["render_pdf_path"],
            reviewer_inputs["render_page_summaries_path"],
        ],
        "remaining_risks": [],
    }

    result = pdf_reviewer_module._materialize_reviewer_outputs(
        project_dir=project_dir,
        reviewer_inputs=reviewer_inputs,
        parsed_output=parsed_output,
    )

    assert result["success"] is False
    assert result["review_input_hashes_match"] is False
    assert (
        result["expected_review_input_hashes"]["render_pdf_sha256"]
        != result["current_review_input_hashes"]["render_pdf_sha256"]
    )


def test_pdf_reviewer_main_dry_run_writes_bundle_and_prompt():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)
    status_path = project_dir / "codex_route" / "reports" / "paper_codex_reviewer_status.json"

    completed = subprocess.run(
        [
            sys.executable,
            str(Path(pdf_reviewer_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
            "--dry-run",
        ],
        cwd=str(Path.cwd()),
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    reviewer_inputs_text = Path(status_payload["reviewer_inputs_path"]).read_text(encoding="utf-8")
    prompt_text = Path(status_payload["reviewer_prompt_path"]).read_text(encoding="utf-8")

    assert status_payload["execution_backend"] == "docker"
    assert status_payload["reason"] == "codex_reviewer_dry_run"
    assert status_payload["cli_validation"]["execution_status"] == "dry_run"
    assert "/workspace/project/" not in (
        project_dir / "paper_stage" / "bundles" / "pdf_review_bundle.json"
    ).read_text(encoding="utf-8")
    assert "/workspace/project/" in reviewer_inputs_text
    assert "/workspace/project/" in prompt_text
    assert "pdf_review_context.json" in reviewer_inputs_text
    assert "ai4s-paper-pdf-review" in prompt_text


def test_pdf_reviewer_main_dry_run_preserves_existing_review_artifacts():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)
    status_path = project_dir / "codex_route" / "reports" / "paper_codex_reviewer_status.json"
    paths = pdf_reviewer_module._route_paths(project_dir)

    _write_json(
        paths["review_verdict_path"],
        {
            "schema_version": "paper_codex_review_verdict_v1",
            "route_name": "codex_skills",
            "review_verdict": "pass",
            "summary": "Preserve me.",
            "issue_count": 0,
            "blocking_issue_count": 0,
            "blocking_issue_ids": [],
        },
    )
    _write_json(
        paths["review_issue_packet_path"],
        {
            "schema_version": "paper_codex_review_issue_packet_v1",
            "route_name": "codex_skills",
            "review_verdict": "pass",
            "summary": "Preserve me.",
            "issue_count": 0,
            "blocking_issue_count": 0,
            "blocking_issue_ids": [],
            "inspected_artifacts": [],
            "remaining_risks": [],
            "issues": [],
        },
    )
    verdict_before = paths["review_verdict_path"].read_text(encoding="utf-8")
    issue_packet_before = paths["review_issue_packet_path"].read_text(
        encoding="utf-8"
    )

    completed = subprocess.run(
        [
            sys.executable,
            str(Path(pdf_reviewer_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
            "--dry-run",
        ],
        cwd=str(Path.cwd()),
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert paths["review_verdict_path"].read_text(encoding="utf-8") == verdict_before
    assert (
        paths["review_issue_packet_path"].read_text(encoding="utf-8")
        == issue_packet_before
    )


def test_pdf_reviewer_main_failed_run_preserves_existing_review_artifacts(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _setup_project_with_render(project_dir)
    status_path = project_dir / "codex_route" / "reports" / "paper_codex_reviewer_status.json"
    paths = pdf_reviewer_module._route_paths(project_dir)

    _write_json(
        paths["review_verdict_path"],
        {
            "schema_version": "paper_codex_review_verdict_v1",
            "route_name": "codex_skills",
            "review_verdict": "pass",
            "summary": "Keep me on failure.",
            "issue_count": 0,
            "blocking_issue_count": 0,
            "blocking_issue_ids": [],
        },
    )
    _write_json(
        paths["review_issue_packet_path"],
        {
            "schema_version": "paper_codex_review_issue_packet_v1",
            "route_name": "codex_skills",
            "review_verdict": "pass",
            "summary": "Keep me on failure.",
            "issue_count": 0,
            "blocking_issue_count": 0,
            "blocking_issue_ids": [],
            "inspected_artifacts": [],
            "remaining_risks": [],
            "issues": [],
        },
    )
    verdict_before = paths["review_verdict_path"].read_text(encoding="utf-8")
    issue_packet_before = paths["review_issue_packet_path"].read_text(
        encoding="utf-8"
    )

    monkeypatch.setattr(
        pdf_reviewer_module,
        "run_codex_exec_via_docker",
        lambda **kwargs: {
            "docker_result": {
                "execution_status": "failed",
                "exit_code": 1,
                "timed_out": False,
            }
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(Path(pdf_reviewer_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
        ],
    )

    exit_code = pdf_reviewer_module.main()

    assert exit_code == 0
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["success"] is False
    assert paths["review_verdict_path"].read_text(encoding="utf-8") == verdict_before
    assert (
        paths["review_issue_packet_path"].read_text(encoding="utf-8")
        == issue_packet_before
    )
