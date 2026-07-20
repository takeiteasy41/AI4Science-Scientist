from __future__ import annotations

import json
import tempfile
from pathlib import Path

import core.multimodal_codex_route as codex_route_module


def _make_workspace_tmp_dir() -> Path:
    root = Path.cwd() / ".pytest_tmp_multimodal_content_review_loop"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=str(root)))


def _build_project_info(project_dir: Path) -> dict:
    return {
        "project_dir": str(project_dir),
        "paper_path": str(project_dir / "paper.md"),
        "manifest_path": str(project_dir / "multimodal_project_manifest.json"),
        "paper_source_mode": "seed_from_context",
        "final_closure_json": str(project_dir / "final_closure.json"),
        "experiment_materials_handoff_json": str(project_dir / "experiment_materials_handoff.json"),
        "writeup_inputs_manifest_json": str(project_dir / "writeup_inputs" / "manifest.json"),
    }


def _write_reviewer_artifacts(paths: dict[str, Path], *, verdict: str, blocking_issue_ids: list[str]) -> None:
    paper_sha = codex_route_module._sha256_file(
        paths["content_review_verdict_path"].parents[2] / "paper_codex.md"
    )
    paths["content_review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["content_review_issue_packet_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["content_review_verdict_path"].write_text(
        json.dumps(
            {
                "review_verdict": verdict,
                "blocking_issue_count": len(blocking_issue_ids),
                "blocking_issue_ids": blocking_issue_ids,
                "paper_draft_sha256": paper_sha,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["content_review_issue_packet_path"].write_text(
        json.dumps(
            {
                "issue_count": len(blocking_issue_ids),
                "blocking_issue_count": len(blocking_issue_ids),
                "blocking_issue_ids": blocking_issue_ids,
                "paper_draft_sha256": paper_sha,
                "issues": [
                    {
                        "issue_id": issue_id,
                        "status": "open",
                        "severity": "blocking",
                        "category": "unsupported_claim",
                        "title": "Content review issue",
                        "detail": "Needs a conservative patch.",
                        "required_action": "downgrade_claim",
                    }
                    for issue_id in blocking_issue_ids
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_appendix_issue_artifacts(paths: dict[str, Path]) -> None:
    paper_sha = codex_route_module._sha256_file(
        paths["content_review_verdict_path"].parents[2] / "paper_codex.md"
    )
    paths["content_review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["content_review_issue_packet_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["content_review_verdict_path"].write_text(
        json.dumps(
            {
                "review_verdict": "revise",
                "blocking_issue_count": 1,
                "blocking_issue_ids": ["issue_appendix_1"],
                "paper_draft_sha256": paper_sha,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["content_review_issue_packet_path"].write_text(
        json.dumps(
            {
                "issue_count": 1,
                "blocking_issue_count": 1,
                "blocking_issue_ids": ["issue_appendix_1"],
                "paper_draft_sha256": paper_sha,
                "issues": [
                    {
                        "issue_id": "issue_appendix_1",
                        "status": "open",
                        "severity": "blocking",
                        "category": "figure_text_mismatch",
                        "title": "Appendix support missing",
                        "detail": "The appendix support trail is missing for appendix figures.",
                        "required_action": "add_support",
                        "section_id": "appendix",
                        "figure_ids": [
                            "appendix_leakage_control",
                            "appendix_repro_table",
                        ],
                        "verification_result": "fail",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_pdf_review_artifacts(
    paths: dict[str, Path],
    *,
    verdict: str,
    blocking_issue_ids: list[str],
) -> None:
    paths["review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["review_issue_packet_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["review_verdict_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_verdict_v1",
                "review_verdict": verdict,
                "blocking_issue_count": len(blocking_issue_ids),
                "blocking_issue_ids": blocking_issue_ids,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["review_issue_packet_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "review_verdict": verdict,
                "issue_count": len(blocking_issue_ids),
                "blocking_issue_count": len(blocking_issue_ids),
                "blocking_issue_ids": blocking_issue_ids,
                "issues": [
                    {
                        "issue_id": issue_id,
                        "status": "open",
                        "severity": "blocking",
                        "category": "layout",
                        "title": "Main paper must be exactly 8 pages",
                        "detail": "The rendered main paper is estimated at 6 page(s) before appendix material, but the package requires exactly 8.",
                        "required_action": "add_support",
                    }
                    for issue_id in blocking_issue_ids
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["reviewer_status_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["reviewer_status_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_reviewer_status_v1",
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict": verdict,
                "blocking_issue_count": len(blocking_issue_ids),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_minimal_content_review_inputs(project_dir: Path) -> None:
    draft_dir = project_dir / "codex_route" / "draft"
    support_dir = draft_dir / "section_support_maps"
    support_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "paper_codex.md").write_text("# Codex Draft\n", encoding="utf-8")
    (draft_dir / "claim_policy.json").write_text("{}", encoding="utf-8")
    (draft_dir / "sentence_manifest.json").write_text("{}", encoding="utf-8")
    (support_dir / "manifest.json").write_text(
        json.dumps({"sections": []}, ensure_ascii=False),
        encoding="utf-8",
    )
    writeup_inputs_dir = project_dir / "writeup_inputs"
    writeup_inputs_dir.mkdir(parents=True, exist_ok=True)
    (writeup_inputs_dir / "appendix_support.json").write_text(
        json.dumps(
            {
                "appendix_repro_summary": [],
                "figure_ids": [
                    "appendix_leakage_control",
                    "appendix_repro_table",
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (writeup_inputs_dir / "appendix_brief.json").write_text(
        json.dumps(
            {
                "appendix": [],
                "figure_ids": [
                    "appendix_leakage_control",
                    "appendix_repro_table",
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (writeup_inputs_dir / "shared_context.json").write_text(
        json.dumps({"paper_title": "Test Paper"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (project_dir / "research_packet.json").write_text(
        json.dumps({"appendix_repro_summary": {}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def test_content_review_patch_loop_patches_until_pass_then_compiles(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")
    content_bundle_path = project_dir / "paper_stage" / "bundles" / "content_review_bundle.json"
    content_bundle_path.parent.mkdir(parents=True, exist_ok=True)
    content_bundle_path.write_text("{}", encoding="utf-8")
    _write_minimal_content_review_inputs(project_dir)

    compile_inputs: list[str] = []
    content_review_calls = {"count": 0}
    patch_calls = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: (
            _write_minimal_content_review_inputs(project_dir),
            {
                "route_mode": "codex_skills",
                "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
                "script_status_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"),
                "route_script_path": str(tmp_path / "scripts" / "multimodal_codex_paper_route.py"),
                "paper_output_path": str(enhanced_paper_path),
                "success": True,
                "reason": "codex_route_completed",
            },
        )[1],
    )

    def _fake_content_reviewer(_project_dir, *, paths):
        content_review_calls["count"] += 1
        if content_review_calls["count"] == 1:
            _write_reviewer_artifacts(paths, verdict="revise", blocking_issue_ids=["issue_content_1"])
            return {
                "success": True,
                "reason": "content_review_completed",
                "review_verdict_path": str(paths["content_review_verdict_path"]),
                "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
            }
        _write_reviewer_artifacts(paths, verdict="pass", blocking_issue_ids=[])
        return {
            "success": True,
            "reason": "content_review_completed",
            "review_verdict_path": str(paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        }

    def _fake_patch_round(_project_dir, *, paths, patch_manifest_path, review_issue_packet_path=None):
        patch_calls["count"] += 1
        enhanced_paper_path.write_text("# Patched Codex Draft\n", encoding="utf-8")
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"),
            "paper_output_path": str(enhanced_paper_path),
        }

    monkeypatch.setattr(codex_route_module, "_invoke_codex_content_reviewer_script", _fake_content_reviewer)
    monkeypatch.setattr(codex_route_module, "_invoke_codex_patch_round", _fake_patch_round)
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (
            compile_inputs.append(Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")),
            {
                "enabled": True,
                "success": True,
                "pdf_path": str(Path(project_dir) / "final.pdf"),
                "final_pdf_path": str(Path(project_dir) / "final.pdf"),
                "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
            },
        )[1],
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: {
            "success": True,
            "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
            "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
            "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
            "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: {
            "success": False,
            "reason": "review_skipped_for_test",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        },
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-content-review-loop",
        experiment_results={},
        final_objective_summary={},
    )

    assert content_review_calls["count"] == 2
    assert patch_calls["count"] == 1
    assert compile_inputs == ["# Patched Codex Draft\n"]
    assert result["multimodal_route_content_review_success"] is True
    assert result["multimodal_route_content_review_blocked"] is False
    assert result["multimodal_route_content_review_verdict"] == "pass"
    assert result["multimodal_route_content_review_patch_round_count"] == 1
    assert result["multimodal_route_selected_paper_output_path"].endswith("paper_codex.md")
    assert result["multimodal_route_render_source_markdown_path"].endswith("paper.md")
    assert (
        result["multimodal_route_render_source_markdown_origin"]
        == "selected_route_output_promoted_to_active_markdown"
    )
    content_bundle = json.loads(content_bundle_path.read_text(encoding="utf-8"))
    assert content_bundle["schema_version"] == "paper_stage_content_review_bundle_v1"
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["content_review_state"] == "succeeded"
    assert route_status["execution"]["content_review_patch_round_count"] == 1
    assert route_status["artifacts"]["selected_paper_output_path"].endswith("paper_codex.md")
    assert route_status["artifacts"]["render_source_markdown_path"].endswith("paper.md")
    assert (
        route_status["artifacts"]["render_source_markdown_origin"]
        == "selected_route_output_promoted_to_active_markdown"
    )


def test_content_review_patch_loop_allows_compile_after_exhausting_budget(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")
    content_bundle_path = project_dir / "paper_stage" / "bundles" / "content_review_bundle.json"
    content_bundle_path.parent.mkdir(parents=True, exist_ok=True)
    content_bundle_path.write_text("{}", encoding="utf-8")
    _write_minimal_content_review_inputs(project_dir)

    compile_called = {"value": False}
    content_review_calls = {"count": 0}
    patch_calls = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: (
            _write_minimal_content_review_inputs(project_dir),
            {
                "route_mode": "codex_skills",
                "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
                "script_status_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"),
                "route_script_path": str(tmp_path / "scripts" / "multimodal_codex_paper_route.py"),
                "paper_output_path": str(enhanced_paper_path),
                "success": True,
                "reason": "codex_route_completed",
            },
        )[1],
    )

    def _always_blocked_content_reviewer(_project_dir, *, paths):
        content_review_calls["count"] += 1
        _write_reviewer_artifacts(paths, verdict="revise", blocking_issue_ids=[f"issue_content_{content_review_calls['count']}"])
        return {
            "success": True,
            "reason": "content_review_completed",
            "review_verdict_path": str(paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        }

    def _fake_patch_round(_project_dir, *, paths, patch_manifest_path, review_issue_packet_path=None):
        patch_calls["count"] += 1
        enhanced_paper_path.write_text(f"# Patched Codex Draft {patch_calls['count']}\n", encoding="utf-8")
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(project_dir / "codex_route" / "reports" / f"paper_codex_patch_round_{patch_calls['count']:03d}_status.json"),
            "paper_output_path": str(enhanced_paper_path),
        }

    monkeypatch.setattr(codex_route_module, "_invoke_codex_content_reviewer_script", _always_blocked_content_reviewer)
    monkeypatch.setattr(codex_route_module, "_invoke_codex_patch_round", _fake_patch_round)
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (
            compile_called.__setitem__("value", True),
            {
                "enabled": True,
                "success": True,
                "pdf_path": str(Path(project_dir) / "final.pdf"),
                "final_pdf_path": str(Path(project_dir) / "final.pdf"),
                "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
            },
        )[1],
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: {
            "success": True,
            "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
            "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
            "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
            "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
        },
    )
    def _fake_pdf_reviewer(_project_dir, *, paths):
        paths["review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
        paths["review_issue_packet_path"].parent.mkdir(parents=True, exist_ok=True)
        paths["review_verdict_path"].write_text(
            json.dumps(
                {
                    "schema_version": "paper_codex_review_verdict_v1",
                    "review_verdict": "pass",
                    "blocking_issue_count": 0,
                    "blocking_issue_ids": [],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        paths["review_issue_packet_path"].write_text(
            json.dumps(
                {
                    "schema_version": "paper_codex_review_issue_packet_v1",
                    "issue_count": 0,
                    "blocking_issue_count": 0,
                    "blocking_issue_ids": [],
                    "issues": [],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        paths["reviewer_status_path"].parent.mkdir(parents=True, exist_ok=True)
        paths["reviewer_status_path"].write_text(
            json.dumps(
                {
                    "schema_version": "paper_codex_reviewer_status_v1",
                    "success": True,
                    "reason": "codex_reviewer_completed",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return {
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_pdf_reviewer,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-content-review-budget",
        experiment_results={},
        final_objective_summary={},
    )

    assert patch_calls["count"] == codex_route_module.MAX_PATCH_ROUNDS
    assert content_review_calls["count"] == codex_route_module.MAX_PATCH_ROUNDS + 1
    assert compile_called["value"] is True
    assert result["success"] is True
    assert result["multimodal_route_content_review_success"] is True
    assert result["multimodal_route_content_review_blocked"] is True
    assert result["multimodal_route_content_review_exhausted"] is True
    assert result["multimodal_route_content_review_verdict"] == "revise"
    assert result["multimodal_route_content_review_patch_round_count"] == codex_route_module.MAX_PATCH_ROUNDS
    assert result["multimodal_route_pdf_review_success"] is True
    assert result["multimodal_route_published"] is True
    assert result["multimodal_route_published_with_content_review_exhausted"] is True
    assert result["multimodal_route_selected_route_result"] == "succeeded"
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["content_review_state"] == "exhausted"
    assert route_status["execution"]["content_review_reason"] == "content_review_exhausted"
    assert route_status["content_review_blocked"] is True
    assert route_status["content_review_exhausted"] is True
    assert route_status["published_with_content_review_exhausted"] is True
    assert route_status["execution"]["pdf_review_state"] == "succeeded"
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["content_review"]["blocked"] is True
    assert route_audit["content_review"]["exhausted"] is True
    assert route_audit["timeline"][1]["status"] == "exhausted"


def test_content_review_patch_loop_applies_appendix_support_before_rereview(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")
    _write_minimal_content_review_inputs(project_dir)

    compile_inputs: list[str] = []
    content_review_calls = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: (
            _write_minimal_content_review_inputs(project_dir),
            {
                "route_mode": "codex_skills",
                "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
                "script_status_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"),
                "route_script_path": str(tmp_path / "scripts" / "multimodal_codex_paper_route.py"),
                "paper_output_path": str(enhanced_paper_path),
                "success": True,
                "reason": "codex_route_completed",
            },
        )[1],
    )

    def _fake_content_reviewer(_project_dir, *, paths):
        content_review_calls["count"] += 1
        if content_review_calls["count"] == 1:
            _write_appendix_issue_artifacts(paths)
            return {
                "success": True,
                "reason": "content_review_completed",
                "review_verdict_path": str(paths["content_review_verdict_path"]),
                "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
            }
        appendix_support = json.loads(
            (project_dir / "writeup_inputs" / "appendix_support.json").read_text(
                encoding="utf-8"
            )
        )
        assert "review_report" in appendix_support
        _write_reviewer_artifacts(paths, verdict="pass", blocking_issue_ids=[])
        return {
            "success": True,
            "reason": "content_review_completed",
            "review_verdict_path": str(paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_content_reviewer_script",
        _fake_content_reviewer,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        lambda _project_dir, *, paths, patch_manifest_path, review_issue_packet_path=None: {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (
            compile_inputs.append(Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")),
            {
                "enabled": True,
                "success": True,
                "pdf_path": str(Path(project_dir) / "final.pdf"),
                "final_pdf_path": str(Path(project_dir) / "final.pdf"),
                "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
            },
        )[1],
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: {
            "success": True,
            "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
            "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
            "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
            "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: {
            "success": False,
            "reason": "review_skipped_for_test",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        },
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-content-review-appendix-patch",
        experiment_results={},
        final_objective_summary={},
    )

    patch_manifest = json.loads(
        (
            project_dir
            / "codex_route"
            / "patch_manifests"
            / "patch_round_001.json"
        ).read_text(encoding="utf-8")
    )
    assert content_review_calls["count"] == 2
    assert compile_inputs == ["# Codex Draft\n"]
    assert patch_manifest["appendix_patch_applied"] is True
    assert patch_manifest["appendix_patch_entries"]
    assert result["multimodal_route_content_review_blocked"] is False


def test_pdf_review_patch_round_refreshes_stale_content_review_snapshot(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")
    _write_minimal_content_review_inputs(project_dir)

    content_review_calls = {"count": 0}
    pdf_review_calls = {"count": 0}
    patch_calls = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: (
            _write_minimal_content_review_inputs(project_dir),
            {
                "route_mode": "codex_skills",
                "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
                "script_status_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"),
                "route_script_path": str(tmp_path / "scripts" / "multimodal_codex_paper_route.py"),
                "paper_output_path": str(enhanced_paper_path),
                "success": True,
                "reason": "codex_route_completed",
            },
        )[1],
    )

    def _content_reviewer_with_refresh(_project_dir, *, paths):
        content_review_calls["count"] += 1
        if content_review_calls["count"] <= codex_route_module.MAX_PATCH_ROUNDS + 1:
            _write_reviewer_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=[f"issue_content_{content_review_calls['count']}"],
            )
            return {
                "success": True,
                "reason": "content_review_completed",
                "review_verdict_path": str(paths["content_review_verdict_path"]),
                "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
            }
        _write_reviewer_artifacts(paths, verdict="pass", blocking_issue_ids=[])
        return {
            "success": True,
            "reason": "content_review_completed",
            "review_verdict_path": str(paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        }

    def _fake_patch_round(_project_dir, *, paths, patch_manifest_path, review_issue_packet_path=None):
        del paths, review_issue_packet_path
        patch_calls["count"] += 1
        enhanced_paper_path.write_text(
            f"# Patched Codex Draft {patch_calls['count']}\n",
            encoding="utf-8",
        )
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir
                / "codex_route"
                / "reports"
                / f"paper_codex_patch_round_{patch_calls['count']:03d}_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_content_reviewer_script",
        _content_reviewer_with_refresh,
    )
    monkeypatch.setattr(codex_route_module, "_invoke_codex_patch_round", _fake_patch_round)
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: {
            "enabled": True,
            "success": True,
            "pdf_path": str(Path(project_dir) / "final.pdf"),
            "final_pdf_path": str(Path(project_dir) / "final.pdf"),
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: {
            "success": True,
            "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
            "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
            "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
            "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
        },
    )

    def _fake_pdf_reviewer(_project_dir, *, paths):
        pdf_review_calls["count"] += 1
        if pdf_review_calls["count"] == 1:
            _write_pdf_review_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=["issue_main_page_budget"],
            )
        else:
            _write_pdf_review_artifacts(
                paths,
                verdict="pass",
                blocking_issue_ids=[],
            )
        return {
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_pdf_reviewer,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-content-review-refresh-after-pdf-patch",
        experiment_results={},
        final_objective_summary={},
    )

    assert patch_calls["count"] == codex_route_module.MAX_PATCH_ROUNDS + 1
    assert content_review_calls["count"] == codex_route_module.MAX_PATCH_ROUNDS + 2
    assert pdf_review_calls["count"] == 2
    assert result["success"] is True
    assert result["multimodal_route_content_review_blocked"] is False
    assert result["multimodal_route_content_review_exhausted"] is False
    assert result["multimodal_route_content_review_verdict"] == "pass"
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["content_review_state"] == "succeeded"
    assert route_status["execution"]["content_review_reason"] == "content_review_completed"
    assert route_status["content_review_blocked"] is False
    assert route_status["content_review_exhausted"] is False
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["content_review"]["blocked"] is False
    assert route_audit["content_review"]["exhausted"] is False
    assert route_audit["content_review"]["review_verdict"] == "pass"
    assert len(route_audit["patch_rounds"]) == codex_route_module.MAX_PATCH_ROUNDS + 1
    assert route_audit["patch_rounds"][-1]["deterministic_layout_only"] is False
