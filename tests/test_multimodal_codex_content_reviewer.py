from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import scripts.multimodal_codex_content_reviewer as content_reviewer_module
import scripts.multimodal_codex_paper_route as route_module
from core.atomic_persistence import atomic_write_json


def _make_workspace_tmp_dir() -> Path:
    root = Path.cwd() / ".pytest_tmp_multimodal_codex_content_reviewer"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=str(root)))


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _normalize_path(value: str | Path) -> str:
    return str(value).replace("\\", "/")


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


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
            "experiment_id": "exp-content-review-test",
            "rendered_main_figure_names": ["main_fig_1.png"],
            "rendered_appendix_figure_names": ["appendix_fig_1.png"],
        },
    )
    _write_json(
        project_dir / "research_packet.json",
        {
            "paper_title": "Content Review Test Paper",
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
            "paper_title": "Content Review Test Paper",
            "goal": "Content review goal",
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
    _write_json(writeup_inputs_dir / "shared_context.json", {"paper_title": "Content Review Test Paper"})
    _write_json(writeup_inputs_dir / "section_briefs.json", {"sections": {}})
    _write_json(writeup_inputs_dir / "appendix_support.json", {"appendix_repro_summary": []})
    _write_json(writeup_inputs_dir / "appendix_brief.json", {"appendix": []})
    _write_json(writeup_inputs_dir / "reflection_brief.json", {"paper_title": "Content Review Test Paper"})
    for section_id in route_module.SIX_SECTION_ORDER:
        _write_json(sections_dir / f"{section_id}.json", {"section_id": section_id, "notes": [f"{section_id} notes"]})
    _write_json(
        project_dir / "multimodal_project_manifest.json",
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-content-review-test",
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
                    "paper_figure_data_json": route_module._path_hash_entry(
                        project_dir / "paper_figure_data.json",
                        relative_to=project_dir,
                    ),
                    "figure_manifest_json": route_module._path_hash_entry(
                        project_dir / "figure_manifest.json",
                        relative_to=project_dir,
                    ),
                    "figure_review_json": route_module._path_hash_entry(
                        project_dir / "figure_review.json",
                        relative_to=project_dir,
                    ),
                }
            },
        },
    )


def _materialize_draft_sidecars(project_dir: Path) -> None:
    projection = route_module._materialize_projection_artifacts(project_dir)
    route_module._write_fallback_paper_plan(project_dir=project_dir, projection=projection)
    (project_dir / "paper_codex.md").write_text(
        "# Content Review Test Paper\n\n"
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


def _materialize_grounded_draft_sidecars(project_dir: Path) -> None:
    _materialize_draft_sidecars(project_dir)
    draft_dir = project_dir / "codex_route" / "draft"
    support_dir = draft_dir / route_module.SECTION_SUPPORT_MAPS_DIRNAME
    _write_json(
        draft_dir / "sentence_manifest.json",
        {
            "sections": [
                {
                    "section_id": "methodology",
                    "sentence_ids": ["methodology_sentence_1"],
                },
                {
                    "section_id": "experiments",
                    "sentence_ids": [
                        "experiments_sentence_1",
                        "experiments_sentence_2",
                    ],
                },
            ],
            "sentences": [
                {
                    "sentence_id": "methodology_sentence_1",
                    "section_id": "methodology",
                    "text": "Method detail sentence.",
                },
                {
                    "sentence_id": "experiments_sentence_1",
                    "section_id": "experiments",
                    "text": "Main benchmark evidence sentence.",
                },
                {
                    "sentence_id": "experiments_sentence_2",
                    "section_id": "experiments",
                    "text": "Secondary benchmark evidence sentence.",
                },
            ],
        },
    )
    _write_json(
        support_dir / "manifest.json",
        {
            "sections": [
                {
                    "section_id": "methodology",
                    "path": str((support_dir / "methodology.json").resolve()),
                },
                {
                    "section_id": "experiments",
                    "path": str((support_dir / "experiments.json").resolve()),
                },
            ]
        },
    )
    _write_json(
        support_dir / "methodology.json",
        {
            "section_id": "methodology",
            "sentence_ids": ["methodology_sentence_1"],
            "claims_used": [],
            "evidence_used": [],
        },
    )
    _write_json(
        support_dir / "experiments.json",
        {
            "section_id": "experiments",
            "sentence_ids": ["experiments_sentence_1", "experiments_sentence_2"],
            "claims_used": ["claim_core_1"],
            "evidence_used": ["final_metric_1"],
        },
    )


def test_content_review_workspace_bundle_rewrites_support_map_paths():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_draft_sidecars(project_dir)

    workspace = content_reviewer_module._build_workspace_copy(project_dir)
    workspace_package_dir = Path(workspace["workspace_package_dir"]).resolve()
    workspace_bundle = content_reviewer_module._build_content_review_bundle(
        workspace_package_dir
    )
    workspace_support_manifest = json.loads(
        (
            workspace_package_dir
            / "codex_route"
            / "draft"
            / route_module.SECTION_SUPPORT_MAPS_DIRNAME
            / "manifest.json"
        ).read_text(encoding="utf-8")
    )

    assert all(
        _is_within(Path(path), workspace_package_dir)
        for path in workspace_bundle["section_support_map_paths"]
    )
    assert all(
        _is_within(Path(section["path"]), workspace_package_dir)
        for section in workspace_support_manifest["sections"]
    )
    assert _is_within(
        Path(workspace_bundle["appendix_support_path"]),
        workspace_package_dir,
    )
    assert _is_within(
        Path(workspace_bundle["appendix_brief_path"]),
        workspace_package_dir,
    )
    assert any(
        _normalize_path(path).endswith("writeup_inputs/appendix_support.json")
        for path in workspace_bundle["visible_input_paths"]
    )
    assert any(
        _normalize_path(path).endswith("writeup_inputs/appendix_brief.json")
        for path in workspace_bundle["visible_input_paths"]
    )


def test_content_reviewer_main_dry_run_keeps_host_stable_bundle_paths():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_draft_sidecars(project_dir)
    status_path = project_dir / "paper_stage" / "reviews" / "paper_codex_content_review_status.json"

    completed = subprocess.run(
        [
            sys.executable,
            str(Path(content_reviewer_module.__file__).resolve()),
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
    stable_bundle_text = Path(status_payload["bundle_path"]).read_text(encoding="utf-8")
    stable_bundle = json.loads(stable_bundle_text)
    prompt_text = Path(status_payload["prompt_path"]).read_text(encoding="utf-8")

    assert status_payload["execution_backend"] == "docker"
    assert status_payload["reason"] == "content_review_dry_run"
    assert status_payload["dry_run"] is True
    assert status_payload["workspace_copy"]["role"] == "content_reviewer"
    assert status_payload["parsed_output_status"] == ""
    assert "/workspace/project/" not in stable_bundle_text
    assert "/workspace/project/" in prompt_text
    assert Path(stable_bundle["paper_draft_path"]).resolve() == (
        project_dir / "paper_codex.md"
    ).resolve()
    assert all(
        _is_within(Path(path), project_dir)
        for path in stable_bundle["section_support_map_paths"]
    )
    assert Path(stable_bundle["appendix_support_path"]).resolve() == (
        project_dir / "writeup_inputs" / "appendix_support.json"
    ).resolve()
    assert Path(stable_bundle["appendix_brief_path"]).resolve() == (
        project_dir / "writeup_inputs" / "appendix_brief.json"
    ).resolve()
    assert any(
        _normalize_path(path).endswith("section_support_maps/manifest.json")
        for path in stable_bundle["visible_input_paths"]
    )
    assert any(
        _normalize_path(path).endswith("writeup_inputs/appendix_support.json")
        for path in stable_bundle["visible_input_paths"]
    )
    assert any(
        _normalize_path(path).endswith("writeup_inputs/appendix_brief.json")
        for path in stable_bundle["visible_input_paths"]
    )


def test_content_reviewer_recovers_output_from_docker_streams(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_draft_sidecars(project_dir)
    status_path = (
        project_dir
        / "paper_stage"
        / "reviews"
        / "paper_codex_content_review_status.json"
    )

    monkeypatch.setattr(
        content_reviewer_module,
        "run_codex_exec_via_docker",
        lambda **kwargs: {
            "docker_result": {
                "execution_status": "failed",
            }
        },
    )
    monkeypatch.setattr(
        content_reviewer_module.CodexCliRunner,
        "validate_existing_output",
        lambda self, **kwargs: {
            "schema_valid": False,
            "validation_error": "",
            "final_output_present": False,
            "execution_status": "failed",
        },
    )

    def _fake_recover_output_from_streams(
        self,
        *,
        output_schema_path,
        final_output_path,
        parsed_output_path,
        events_output_path,
        stdout_path,
    ):
        parsed_output = {
            "schema_version": "paper_codex_content_reviewer_output_v1",
            "route_name": "codex_skills",
            "status": "completed",
            "summary": "Recovered content review output.",
            "review_verdict": "pass",
            "review_verdict_output_path": str(
                project_dir
                / "paper_stage"
                / "reviews"
                / "content_review_verdict.json"
            ),
            "review_issue_packet_output_path": str(
                project_dir
                / "paper_stage"
                / "reviews"
                / "content_review_issue_packet.json"
            ),
            "issues": [],
            "blocking_issue_ids": [],
            "inspected_artifacts": [
                str(project_dir / "paper_codex.md"),
            ],
            "remaining_risks": [],
        }
        atomic_write_json(
            Path(parsed_output_path),
            parsed_output,
            ensure_ascii=False,
            indent=2,
        )
        return {
            "recovered": True,
            "schema_valid": True,
            "validation_error": "",
            "final_output_present": True,
            "execution_status": "recovered_from_streams",
        }

    monkeypatch.setattr(
        content_reviewer_module.CodexCliRunner,
        "recover_output_from_streams",
        _fake_recover_output_from_streams,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(Path(content_reviewer_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
        ],
    )

    exit_code = content_reviewer_module.main()

    assert exit_code == 0
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["success"] is True
    assert status_payload["reason"] == "content_review_completed"
    assert status_payload["parsed_output_status"] == "completed"
    assert status_payload["cli_validation"]["execution_status"] == "recovered_from_streams"
    assert status_payload["cli_validation"]["schema_valid"] is True
    verdict_path = project_dir / "paper_stage" / "reviews" / "content_review_verdict.json"
    issue_packet_path = project_dir / "paper_stage" / "reviews" / "content_review_issue_packet.json"
    assert verdict_path.exists()
    assert issue_packet_path.exists()


def test_content_reviewer_docker_execution_uses_workspace_write_sandbox(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_draft_sidecars(project_dir)
    status_path = (
        project_dir
        / "paper_stage"
        / "reviews"
        / "paper_codex_content_review_status.json"
    )
    captured: dict[str, object] = {}

    def _fake_run_codex_exec_via_docker(**kwargs):
        captured.update(kwargs)
        return {
            "docker_result": {
                "execution_status": "dry_run",
            }
        }

    monkeypatch.setattr(
        content_reviewer_module,
        "run_codex_exec_via_docker",
        _fake_run_codex_exec_via_docker,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(Path(content_reviewer_module.__file__).resolve()),
            "--project-dir",
            str(project_dir),
            "--status-path",
            str(status_path),
            "--execution-backend",
            "docker",
            "--dry-run",
        ],
    )

    exit_code = content_reviewer_module.main()

    assert exit_code == 0
    assert (
        captured["sandbox"]
        == content_reviewer_module.DOCKER_CONTENT_REVIEW_EXECUTION_SANDBOX
    )
    status_payload = json.loads(status_path.read_text(encoding="utf-8"))
    assert status_payload["execution_backend"] == "docker"
    assert status_payload["reason"] == "content_review_dry_run"


def test_materialize_outputs_downgrades_missing_sentence_grounding_to_stale():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_grounded_draft_sidecars(project_dir)

    bundle = content_reviewer_module._build_content_review_bundle(project_dir)
    result = content_reviewer_module._materialize_outputs(
        project_dir=project_dir,
        bundle=bundle,
        parsed_output={
            "route_name": "content_review",
            "review_verdict": "revise",
            "summary": "Revise. Grounding test.",
            "issues": [
                {
                    "issue_id": "issue_grounded",
                    "status": "open",
                    "severity": "blocking",
                    "category": "unsupported_claim",
                    "title": "Grounded issue",
                    "detail": "Still anchored to the current experiments sentence.",
                    "required_action": "downgrade_claim",
                    "section_id": "experiments",
                    "sentence_ids": ["experiments_sentence_1"],
                    "evidence_ids": ["final_metric_1"],
                    "verification_result": "fail",
                },
                {
                    "issue_id": "issue_stale_missing_sentence",
                    "status": "open",
                    "severity": "blocking",
                    "category": "figure_text_mismatch",
                    "title": "Stale issue",
                    "detail": "This issue still mentions an older experiments sentence.",
                    "required_action": "fix_figure_reference",
                    "section_id": "experiments",
                    "sentence_ids": [
                        "experiments_sentence_2",
                        "experiments_sentence_99",
                    ],
                    "verification_result": "fail",
                },
            ],
        },
    )

    issue_packet = json.loads(
        Path(result["review_issue_packet_path"]).read_text(encoding="utf-8")
    )
    verdict = json.loads(
        Path(result["review_verdict_path"]).read_text(encoding="utf-8")
    )
    issues_by_id = {issue["issue_id"]: issue for issue in issue_packet["issues"]}

    assert result["review_verdict"] == "revise"
    assert result["blocking_issue_ids"] == ["issue_grounded"]
    assert issue_packet["blocking_issue_ids"] == ["issue_grounded"]
    assert verdict["blocking_issue_ids"] == ["issue_grounded"]
    assert issues_by_id["issue_grounded"]["status"] == "open"
    assert issues_by_id["issue_stale_missing_sentence"]["status"] == "stale"
    assert issues_by_id["issue_stale_missing_sentence"]["sentence_ids"] == [
        "experiments_sentence_2"
    ]
    assert "experiments_sentence_99" not in issues_by_id["issue_stale_missing_sentence"][
        "detail"
    ]


def test_materialize_outputs_drops_section_mismatched_issue_from_current_support_map():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_grounded_draft_sidecars(project_dir)

    bundle = content_reviewer_module._build_content_review_bundle(project_dir)
    result = content_reviewer_module._materialize_outputs(
        project_dir=project_dir,
        bundle=bundle,
        parsed_output={
            "route_name": "content_review",
            "review_verdict": "revise",
            "summary": "Revise. Grounding test.",
            "issues": [
                {
                    "issue_id": "issue_wrong_section",
                    "status": "open",
                    "severity": "blocking",
                    "category": "schema_sync",
                    "title": "Wrong section issue",
                    "detail": "This issue points at a methodology sentence from experiments.",
                    "required_action": "remove_sentence",
                    "section_id": "experiments",
                    "sentence_ids": ["methodology_sentence_1"],
                    "verification_result": "fail",
                }
            ],
        },
    )

    issue_packet = json.loads(
        Path(result["review_issue_packet_path"]).read_text(encoding="utf-8")
    )
    verdict = json.loads(
        Path(result["review_verdict_path"]).read_text(encoding="utf-8")
    )

    assert result["review_verdict"] == "pass"
    assert result["blocking_issue_ids"] == []
    assert issue_packet["issues"] == []
    assert issue_packet["issue_count"] == 0
    assert verdict["blocking_issue_count"] == 0


def test_materialize_outputs_downgrades_issue_when_detail_no_longer_matches_grounded_text():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    _build_minimal_project(project_dir)
    _materialize_grounded_draft_sidecars(project_dir)

    bundle = content_reviewer_module._build_content_review_bundle(project_dir)
    result = content_reviewer_module._materialize_outputs(
        project_dir=project_dir,
        bundle=bundle,
        parsed_output={
            "route_name": "content_review",
            "review_verdict": "revise",
            "summary": "Revise. Grounding test.",
            "issues": [
                {
                    "issue_id": "issue_semantically_stale",
                    "status": "open",
                    "severity": "blocking",
                    "category": "schema_sync",
                    "title": "No longer matches current text",
                    "detail": "[experiments_sentence_1] still uses 'frozen plan' and 'visible bundle' language.",
                    "required_action": "remove_sentence",
                    "section_id": "experiments",
                    "sentence_ids": ["experiments_sentence_1"],
                    "verification_result": "fail",
                }
            ],
        },
    )

    issue_packet = json.loads(
        Path(result["review_issue_packet_path"]).read_text(encoding="utf-8")
    )
    verdict = json.loads(
        Path(result["review_verdict_path"]).read_text(encoding="utf-8")
    )

    assert result["review_verdict"] == "pass"
    assert result["blocking_issue_ids"] == []
    assert issue_packet["issues"][0]["status"] == "stale"
    assert issue_packet["blocking_issue_count"] == 0
    assert verdict["review_verdict"] == "pass"
    assert issue_packet["summary"].startswith("Pass.")
