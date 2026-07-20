from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import core.multimodal_codex_route as codex_route_module
import core.multimodal_paper as multimodal_paper_module
import scripts.multimodal_codex_paper_route as paper_route_module


def _build_project_info(project_dir: Path) -> dict:
    return {
        "project_dir": str(project_dir),
        "paper_path": str(project_dir / "paper.md"),
        "manifest_path": str(project_dir / "multimodal_project_manifest.json"),
        "paper_source_mode": "seed_from_context",
        "final_closure_json": str(project_dir / "final_closure.json"),
        "experiment_materials_handoff_json": str(
            project_dir / "experiment_materials_handoff.json"
        ),
        "writeup_inputs_manifest_json": str(
            project_dir / "writeup_inputs" / "manifest.json"
        ),
    }


def _make_workspace_tmp_dir() -> Path:
    root = Path.cwd() / ".pytest_tmp_multimodal_codex_route"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=str(root)))


def _normalize_path_string(value: str) -> str:
    return str(value).replace("\\", "/")


def _create_test_pdf(pdf_path: Path) -> None:
    pdf_path.write_bytes(b"%PDF-1.4\n%route-render-test\n")


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def test_appendix_disclosure_resolves_container_runtime_fingerprint_path():
    root = _make_workspace_tmp_dir()
    project_dir = root / "results" / "paper_multimodal" / "final_paper_package"
    project_dir.mkdir(parents=True, exist_ok=True)
    runtime_path = (
        root
        / "results"
        / "protein_structure_test"
        / "stage5"
        / "runtime_fingerprint.json"
    )
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    runtime_path.write_text(
        json.dumps(
            {
                "executor_reported": {
                    "checkpoint_id": "facebook/esmfold_v1",
                    "entrypoint": "/workspace/project/results/protein_structure_test/stage5/generated/run_stage5.py",
                    "command_line": "/workspace/project/results/protein_structure_test/stage5/generated/run_stage5.py",
                    "runtime_config": {
                        "reference_variant": {
                            "device": "cuda",
                            "model_id": "facebook/esmfold_v1",
                            "model_dtype": "bfloat16",
                            "train_epochs_run": 2,
                            "top_k": 2,
                            "window_sizes": [12],
                            "model_snapshot": "/workspace/project/models/esmfold/snapshots/testhash",
                        }
                    },
                },
                "host_observed": {
                    "entrypoint": "/workspace/project/results/protein_structure_test/stage5/generated/run_stage5.py",
                    "command_line": "python /workspace/project/results/protein_structure_test/stage5/generated/run_stage5.py",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (project_dir / "final_closure.json").write_text(
        json.dumps(
            {
                "artifact_path_index": {
                    "host_run": {
                        "runtime_fingerprint_json": "/workspace/project/results/protein_structure_test/stage5/runtime_fingerprint.json"
                    }
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (project_dir / "experiment_materials_handoff.json").write_text(
        json.dumps(
            {"dataset_summary": {"source": "local ai4s_datasets sources"}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    disclosure = codex_route_module._build_appendix_disclosure_texts(project_dir)

    assert "device=cuda" in disclosure["compute_text"]
    assert "model_dtype=bfloat16" in disclosure["compute_text"]
    assert "train_epochs_run=2" in disclosure["compute_text"]
    assert "top_k=2" in disclosure["compute_text"]
    assert "window_sizes=[12]" in disclosure["compute_text"]
    assert "model_snapshot=testhash" in disclosure["license_text"]


def test_appendix_disclosure_uses_host_status_runtime_fingerprint_fallback():
    root = _make_workspace_tmp_dir()
    project_dir = root / "results" / "paper_multimodal" / "final_paper_package"
    project_dir.mkdir(parents=True, exist_ok=True)
    runtime_path = (
        root
        / "results"
        / "protein_structure_test"
        / "stage5"
        / "runtime_fingerprint.json"
    )
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    runtime_path.write_text(
        json.dumps(
            {
                "executor_reported": {
                    "checkpoint_id": "facebook/esmfold_v1",
                    "entrypoint": "/workspace/project/results/protein_structure_test/stage5/generated/run_stage5.py",
                    "runtime_config": {
                        "reference_variant": {
                            "device": "cuda",
                            "model_id": "facebook/esmfold_v1",
                            "model_dtype": "bfloat16",
                            "train_epochs_run": 2,
                            "top_k": 2,
                            "window_sizes": [12],
                        }
                    },
                },
                "host_observed": {
                    "command_line": "python /workspace/project/results/protein_structure_test/stage5/generated/run_stage5.py",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    host_status_path = root / "host_run_status.json"
    host_status_path.write_text(
        json.dumps(
            {
                "gpu_mode": "prefer",
                "runtime_fingerprint_json": "/workspace/project/results/protein_structure_test/stage5/runtime_fingerprint.json",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (project_dir / "final_closure.json").write_text(
        json.dumps(
            {"artifact_path_index": {"host_run": {"host_status_json": str(host_status_path)}}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (project_dir / "experiment_materials_handoff.json").write_text(
        json.dumps(
            {"dataset_summary": {"source": "local ai4s_datasets sources"}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    disclosure = codex_route_module._build_appendix_disclosure_texts(project_dir)

    assert "entrypoint=stage5/generated/run_stage5.py" in disclosure["compute_text"]
    assert "command_line=python stage5/generated/run_stage5.py" in disclosure["compute_text"]
    assert "device=cuda" in disclosure["compute_text"]
    assert "model_dtype=bfloat16" in disclosure["compute_text"]
    assert "top_k=2" in disclosure["compute_text"]
    assert "window_sizes=[12]" in disclosure["compute_text"]


def _write_reviewer_success_artifacts(paths: dict[str, Path], *, verdict: str = "pass", blocking_issue_ids: list[str] | None = None) -> None:
    issue_ids = list(blocking_issue_ids or [])
    paths["review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["reviewer_status_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["review_verdict_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_verdict_v1",
                "route_name": "codex_skills",
                "review_verdict": verdict,
                "summary": "Reviewer test output.",
                "issue_count": len(issue_ids),
                "blocking_issue_count": len(issue_ids),
                "blocking_issue_ids": issue_ids,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    issues = [
        {
            "issue_id": issue_id,
            "status": "open",
            "severity": "blocking",
            "category": "unsupported_claim",
            "title": "Blocking review issue",
            "detail": "This issue blocks publication in the test fixture.",
            "required_action": "add_support",
            "section_id": "experiments",
            "sentence_ids": ["experiments_sentence_1"],
            "page_numbers": [1],
            "claim_ids": ["claim_core_1"],
            "evidence_ids": ["final_metric_1"],
            "figure_ids": [],
            "citation_ids": [],
            "verification_result": "pending",
        }
        for issue_id in issue_ids
    ]
    paths["review_issue_packet_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "route_name": "codex_skills",
                "review_verdict": verdict,
                "summary": "Reviewer issue packet.",
                "issue_count": len(issues),
                "blocking_issue_count": len(issue_ids),
                "blocking_issue_ids": issue_ids,
                "inspected_artifacts": [],
                "remaining_risks": [],
                "issues": issues,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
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


def _write_layout_review_artifacts(
    paths: dict[str, Path],
    *,
    issues: list[dict],
    verdict: str = "revise",
    blocking_issue_ids: list[str] | None = None,
    page_budget: dict | None = None,
) -> None:
    issue_ids = list(
        blocking_issue_ids
        if blocking_issue_ids is not None
        else [
            str(issue.get("issue_id", "") or "").strip()
            for issue in issues
            if str(issue.get("severity", "") or "").strip().lower() == "blocking"
        ]
    )
    paths["review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["reviewer_status_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["review_verdict_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_verdict_v1",
                "route_name": "codex_skills",
                "review_verdict": verdict,
                "summary": "Layout review output.",
                "issue_count": len(issues),
                "blocking_issue_count": len(issue_ids),
                "blocking_issue_ids": issue_ids,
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
                "route_name": "codex_skills",
                "review_verdict": verdict,
                "summary": "Layout review issue packet.",
                "issue_count": len(issues),
                "blocking_issue_count": len(issue_ids),
                "blocking_issue_ids": issue_ids,
                "inspected_artifacts": [],
                "remaining_risks": [],
                "issues": issues,
                "page_budget": page_budget or {},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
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


def _write_content_review_success_artifacts(
    paths: dict[str, Path],
    *,
    verdict: str = "pass",
    blocking_issue_ids: list[str] | None = None,
) -> None:
    issue_ids = list(blocking_issue_ids or [])
    paper_sha = codex_route_module._sha256_file(
        paths["content_review_verdict_path"].parents[2] / "paper_codex.md"
    )
    paths["content_review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["content_review_verdict_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_content_review_verdict_v1",
                "route_name": "codex_skills",
                "review_verdict": verdict,
                "summary": "Content review test output.",
                "issue_count": len(issue_ids),
                "blocking_issue_count": len(issue_ids),
                "blocking_issue_ids": issue_ids,
                "paper_draft_sha256": paper_sha,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    issues = [
        {
            "issue_id": issue_id,
            "status": "open",
            "severity": "blocking",
            "category": "unsupported_claim",
            "title": "Blocking content review issue",
            "detail": "This issue blocks publication in the test fixture.",
            "required_action": "add_support",
            "section_id": "experiments",
            "sentence_ids": ["experiments_sentence_1"],
            "page_numbers": [],
            "claim_ids": ["claim_core_1"],
            "evidence_ids": ["final_metric_1"],
            "figure_ids": [],
            "citation_ids": [],
            "verification_result": "pending",
        }
        for issue_id in issue_ids
    ]
    paths["content_review_issue_packet_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_content_review_issue_packet_v1",
                "route_name": "codex_skills",
                "review_verdict": verdict,
                "summary": "Content review issue packet.",
                "issue_count": len(issues),
                "blocking_issue_count": len(issue_ids),
                "blocking_issue_ids": issue_ids,
                "paper_draft_sha256": paper_sha,
                "inspected_artifacts": [],
                "remaining_risks": [],
                "issues": issues,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _install_content_reviewer_stub(
    monkeypatch,
    *,
    verdict: str = "pass",
    blocking_issue_ids: list[str] | None = None,
) -> None:
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_content_reviewer_script",
        lambda _project_dir, *, paths: (
            _write_content_review_success_artifacts(
                paths,
                verdict=verdict,
                blocking_issue_ids=blocking_issue_ids,
            ),
            {
                "success": True,
                "reason": "content_review_completed",
                "review_verdict_path": str(paths["content_review_verdict_path"]),
                "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
            },
        )[1],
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


def test_append_content_review_patch_manifest_excludes_stale_trigger_issues():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "paper.md").write_text("# Seed Draft\n", encoding="utf-8")
    _write_json(project_dir / "research_packet.json", {"paper_title": "Route Test"})
    _write_json(project_dir / "writeup_inputs" / "appendix_support.json", {"appendix": []})
    _write_json(project_dir / "writeup_inputs" / "appendix_brief.json", {"appendix": []})
    _write_minimal_content_review_inputs(project_dir)
    paths = codex_route_module._initialize_route_workspace(project_dir)

    issue_packet_payload = {
        "schema_version": "paper_codex_content_review_issue_packet_v1",
        "route_name": "codex_skills",
        "review_verdict": "revise",
        "summary": "One actionable issue and one stale issue.",
        "issue_count": 2,
        "blocking_issue_count": 0,
        "blocking_issue_ids": [],
        "inspected_artifacts": [],
        "remaining_risks": [],
        "issues": [
            {
                "issue_id": "content_issue_open_major",
                "status": "open",
                "severity": "major",
                "category": "schema_sync",
                "title": "Open major issue",
                "detail": "Still actionable.",
                "required_action": "remove_sentence",
                "section_id": "experiments",
                "sentence_ids": ["experiments_sentence_1"],
                "page_numbers": [],
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": [],
                "citation_ids": [],
                "verification_result": "fail",
            },
            {
                "issue_id": "content_issue_stale",
                "status": "stale",
                "severity": "major",
                "category": "figure_text_mismatch",
                "title": "Stale issue",
                "detail": "Grounding already downgraded this.",
                "required_action": "fix_figure_reference",
                "section_id": "conclusion",
                "sentence_ids": ["conclusion_sentence_1"],
                "page_numbers": [],
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": [],
                "citation_ids": [],
                "verification_result": "pending",
            },
        ],
    }
    _write_json(paths["content_review_issue_packet_path"], issue_packet_payload)

    patch_manifest = codex_route_module._append_content_review_patch_manifest(
        project_dir=project_dir,
        route_paths=paths,
        reviewer_result={
            "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
            "review_verdict_path": str(paths["content_review_verdict_path"]),
        },
        review_summary={
            "review_verdict": "revise",
            "blocking_issue_ids": [],
            "blocking_issue_count": 0,
        },
    )

    saved_manifest = json.loads(
        Path(patch_manifest["patch_manifest_path"]).read_text(encoding="utf-8")
    )
    assert patch_manifest["trigger_issue_ids"] == ["content_issue_open_major"]
    assert saved_manifest["trigger_issue_ids"] == ["content_issue_open_major"]
    assert "content_issue_stale" not in saved_manifest["trigger_issue_ids"]


def test_invoke_codex_reviewer_with_retry_retries_retryable_failure(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paths = codex_route_module._initialize_route_workspace(project_dir)

    call_count = {"value": 0}
    sleep_calls: list[int] = []

    def _fake_invoke(_project_dir, *, paths):
        del _project_dir, paths
        call_count["value"] += 1
        if call_count["value"] == 1:
            return {
                "success": False,
                "reason": "docker_exec_failed",
                "review_verdict_path": "",
                "review_issue_packet_path": "",
                "reviewer_status_path": str(
                    project_dir / "codex_route" / "reports" / "paper_codex_reviewer_status.json"
                ),
            }
        return {
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(
                project_dir / "codex_route" / "reviewer" / "review_verdict.json"
            ),
            "review_issue_packet_path": str(
                project_dir / "codex_route" / "reviewer" / "review_issue_packet.json"
            ),
            "reviewer_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_reviewer_status.json"
            ),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_invoke,
    )
    monkeypatch.setattr(
        codex_route_module.time,
        "sleep",
        lambda seconds: sleep_calls.append(seconds),
    )

    result = codex_route_module._invoke_codex_reviewer_with_retry(
        project_dir,
        paths=paths,
    )

    assert call_count["value"] == 2
    assert sleep_calls == [codex_route_module.PDF_REVIEW_RETRY_BACKOFF_SECONDS]
    assert result["success"] is True
    assert len(result["attempt_results"]) == 2
    assert result["attempt_results"][0]["reason"] == "docker_exec_failed"
    assert result["attempt_results"][1]["reason"] == "codex_reviewer_completed"


def test_refresh_route_owned_plot_artifacts_normalizes_labels_and_disclosures(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paper_figure_data_path = project_dir / "paper_figure_data.json"
    paper_figure_data_path.write_text(
        json.dumps(
            {
                "schema_version": "scientific_plotting_figure_bundle_v1",
                "variant_metric_rows": [
                    {
                        "label": "casp14 public targets mini panel: Local memory pair bias branch",
                        "subset": "casp14_public_targets_mini_panel",
                        "component": "local_memory_pair_bias_branch",
                        "model_variant": "single_scale_reference",
                        "baseline_value": 0.45,
                        "model_value": 0.46,
                        "delta": 0.01,
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_1",
                    }
                ],
                "result_table_rows": [
                    {
                        "cohort": "casp14 public targets mini panel: Local memory pair bias branch",
                        "baseline": "0.4500",
                        "model": "0.4600",
                        "delta": "+0.0100",
                    }
                ],
                "appendix_repro_rows": [
                    {
                        "field": "compute",
                        "value": "placeholder compute",
                        "evidence": "placeholder",
                    },
                    {
                        "field": "licenses",
                        "value": "placeholder licenses",
                        "evidence": "placeholder",
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (project_dir / "auto_plot_aggregator.py").write_text(
        "print('ok')\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        codex_route_module,
        "_run_local_plot_aggregator",
        lambda _project_dir: (True, "ok"),
    )

    result = codex_route_module._refresh_route_owned_plot_artifacts(
        project_dir=project_dir,
        disclosure_texts={
            "compute_text": "Verified runtime fingerprint for the packaged run.",
            "compute_evidence": "runtime_fingerprint_json",
            "license_text": "Asset inventory and provenance summary for the packaged run.",
            "license_evidence": "final_closure.json",
        },
    )

    refreshed = json.loads(paper_figure_data_path.read_text(encoding="utf-8"))

    assert result["updated"] is True
    assert result["aggregator_ran"] is True
    assert result["aggregator_success"] is True
    assert refreshed["variant_metric_rows"][0]["label"] == "CASP14 mini\nPair-bias"
    assert refreshed["result_table_rows"][0]["cohort"] == "CASP14 mini (pair-bias)"
    assert refreshed["appendix_repro_rows"][0]["value"] == "Verified runtime fingerprint for the packaged run."
    assert refreshed["appendix_repro_rows"][1]["value"] == "Asset inventory and provenance summary for the packaged run."


def test_refresh_route_owned_plot_artifacts_rebuilds_main_result_table_scope_even_when_labels_are_current(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paper_figure_data_path = project_dir / "paper_figure_data.json"
    paper_figure_data_path.write_text(
        json.dumps(
            {
                "schema_version": "scientific_plotting_figure_bundle_v1",
                "variant_metric_rows": [
                    {
                        "label": "CASP14 mini\nPair-bias",
                        "table_label": "CASP14 mini (pair-bias)",
                        "subset": "casp14_public_targets_mini_panel",
                        "component": "local_memory_pair_bias_branch",
                        "model_variant": "single_scale_reference",
                        "baseline_variant": "esmfold_backbone_only",
                        "baseline_value": 0.4523,
                        "model_value": 0.4511,
                        "delta": -0.0011,
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_1",
                    },
                    {
                        "label": "Combined\nPair-bias",
                        "table_label": "Combined (pair-bias)",
                        "subset": "combined_primary_and_casp14_panels",
                        "component": "local_memory_pair_bias_branch",
                        "model_variant": "single_scale_reference",
                        "baseline_variant": "esmfold_backbone_only",
                        "baseline_value": 0.5577,
                        "model_value": 0.5619,
                        "delta": 0.0042,
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_2",
                    },
                    {
                        "label": "Primary\nPair-bias",
                        "table_label": "Primary (pair-bias)",
                        "subset": "protein_structures_time_split_primary_panel",
                        "component": "local_memory_pair_bias_branch",
                        "model_variant": "single_scale_reference",
                        "baseline_variant": "esmfold_backbone_only",
                        "baseline_value": 0.6632,
                        "model_value": 0.6727,
                        "delta": 0.0095,
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_3",
                    },
                    {
                        "label": "CASP14 mini\nMulti",
                        "table_label": "CASP14 mini (multi)",
                        "subset": "casp14_public_targets_mini_panel",
                        "component": "multiscale_window_bank",
                        "model_variant": "multiscale_exploration",
                        "baseline_variant": "single_scale_reference",
                        "baseline_value": 0.4511,
                        "model_value": 0.4522,
                        "delta": 0.0010,
                        "metric_name": "retrieval_tm_score_mean",
                        "evidence_id": "paired_metric_4",
                    },
                ],
                "result_table_rows": [
                    {
                        "cohort": "CASP14 mini (pair-bias)",
                        "baseline": "0.4523",
                        "model": "0.4511",
                        "delta": "-0.0011",
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_1",
                    },
                    {
                        "cohort": "Combined (pair-bias)",
                        "baseline": "0.5577",
                        "model": "0.5619",
                        "delta": "+0.0042",
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_2",
                    },
                    {
                        "cohort": "Primary (pair-bias)",
                        "baseline": "0.6632",
                        "model": "0.6727",
                        "delta": "+0.0095",
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_3",
                    },
                    {
                        "cohort": "CASP14 mini (multi)",
                        "baseline": "0.4511",
                        "model": "0.4522",
                        "delta": "+0.0010",
                        "metric_name": "retrieval_tm_score_mean",
                        "evidence_id": "paired_metric_4",
                    },
                ],
                "appendix_repro_rows": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        codex_route_module,
        "_run_local_plot_aggregator",
        lambda _project_dir: (True, "ok"),
    )

    result = codex_route_module._refresh_route_owned_plot_artifacts(
        project_dir=project_dir,
        disclosure_texts={},
    )

    refreshed = json.loads(paper_figure_data_path.read_text(encoding="utf-8"))
    assert result["updated"] is True
    assert len(refreshed["result_table_rows"]) == 3
    assert all(
        str(row.get("evidence_id", "") or "").strip() != "paired_metric_4"
        for row in refreshed["result_table_rows"]
    )


def test_refresh_route_owned_plot_artifacts_keeps_package_build_hashes_current(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    writeup_inputs_dir = project_dir / "writeup_inputs"
    writeup_inputs_dir.mkdir(parents=True, exist_ok=True)

    artifact_plan_path = project_dir / "artifact_plan.json"
    artifact_plan_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_artifact_plan_v1",
                "artifacts": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    paper_figure_data_path = project_dir / "paper_figure_data.json"
    paper_figure_data_path.write_text(
        json.dumps(
            {
                "schema_version": "scientific_plotting_figure_bundle_v1",
                "variant_metric_rows": [
                    {
                        "label": "casp14 public targets mini panel: Local memory pair bias branch",
                        "subset": "casp14_public_targets_mini_panel",
                        "component": "local_memory_pair_bias_branch",
                        "model_variant": "single_scale_reference",
                        "baseline_value": 0.45,
                        "model_value": 0.46,
                        "delta": 0.01,
                        "metric_name": "tm_score_mean",
                        "evidence_id": "paired_metric_1",
                    }
                ],
                "result_table_rows": [
                    {
                        "cohort": "casp14 public targets mini panel: Local memory pair bias branch",
                        "baseline": "0.4500",
                        "model": "0.4600",
                        "delta": "+0.0100",
                    }
                ],
                "appendix_repro_rows": [
                    {
                        "field": "compute",
                        "value": "placeholder compute",
                        "evidence": "placeholder",
                    },
                    {
                        "field": "licenses",
                        "value": "placeholder licenses",
                        "evidence": "placeholder",
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    figure_manifest_path = project_dir / "figure_manifest.json"
    figure_manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "scientific_plotting_manifest_v1",
                "main_figure_names": ["main_tm_delta_comparison.png"],
                "appendix_figure_names": ["appendix_training_loss.png"],
                "blocked_figures": [],
                "render_log": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    figure_review_path = project_dir / "figure_review.json"
    figure_review_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_figure_review_v1",
                "summary": {"approved_main_figure_count": 1},
                "figure_reviews": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    writeup_manifest_path = writeup_inputs_dir / "manifest.json"
    sections_dir = writeup_inputs_dir / "sections"
    sections_dir.mkdir(parents=True, exist_ok=True)
    section_inputs: dict[str, str] = {}
    section_input_entries: dict[str, dict] = {}
    for section_id in paper_route_module.SIX_SECTION_ORDER:
        section_path = sections_dir / f"{section_id}.json"
        section_path.write_text(
            json.dumps(
                {
                    "section_id": section_id,
                    "claim_refs": [],
                    "evidence_refs": [],
                    "figure_refs": [],
                    "citation_requirements": [],
                    "limitations_refs": [],
                    "appendix_refs": [],
                    "budget_hint": "Keep this section concise.",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        section_inputs[section_id] = f"sections/{section_id}.json"
        section_input_entries[section_id] = multimodal_paper_module._path_hash_entry(
            section_path,
            relative_to=writeup_inputs_dir,
        )
    writeup_manifest_payload = {
        "schema_version": "multimodal_writeup_inputs_manifest_v1",
        "section_inputs": section_inputs,
        "section_input_entries": section_input_entries,
        "artifact_entries": {
            "paper_figure_data_json": multimodal_paper_module._path_hash_entry(
                paper_figure_data_path,
                relative_to=writeup_inputs_dir,
            ),
            "figure_review_json": multimodal_paper_module._path_hash_entry(
                figure_review_path,
                relative_to=writeup_inputs_dir,
            ),
            "figure_manifest_json": multimodal_paper_module._path_hash_entry(
                figure_manifest_path,
                relative_to=writeup_inputs_dir,
            ),
        },
        "approved_main_figures": ["main_tm_delta_comparison.png"],
        "approved_appendix_figures": ["appendix_training_loss.png"],
        "main_text_page_target": 8,
        "main_text_page_policy": "exact",
        "max_main_figures": 3,
        "max_appendix_figures": 4,
        "six_section_order": list(paper_route_module.SIX_SECTION_ORDER),
        "source_manifest_sha256": "",
    }
    writeup_manifest_payload["source_manifest_sha256"] = (
        multimodal_paper_module._writeup_manifest_source_sha(
            writeup_manifest_payload
        )
    )
    writeup_manifest_path.write_text(
        json.dumps(writeup_manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    initial_plot_hashes = multimodal_paper_module._sync_plot_artifact_hash_metadata(
        paper_figure_data_path=paper_figure_data_path,
        artifact_plan_path=artifact_plan_path,
        figure_manifest_path=figure_manifest_path,
        figure_review_path=figure_review_path,
        source_manifest_sha256=str(
            writeup_manifest_payload.get("source_manifest_sha256", "") or ""
        ).strip(),
    )
    writeup_manifest_payload["artifact_entries"] = {
        "paper_figure_data_json": multimodal_paper_module._path_hash_entry(
            paper_figure_data_path,
            relative_to=writeup_inputs_dir,
        ),
        "figure_review_json": multimodal_paper_module._path_hash_entry(
            figure_review_path,
            relative_to=writeup_inputs_dir,
        ),
        "figure_manifest_json": multimodal_paper_module._path_hash_entry(
            figure_manifest_path,
            relative_to=writeup_inputs_dir,
        ),
    }
    writeup_manifest_path.write_text(
        json.dumps(writeup_manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    manifest_path = project_dir / "multimodal_project_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "format": "local_multimodal_paper_project.v1",
                "package_build": {
                    "core_artifacts": {
                        "research_packet_json": {
                            "path": "research_packet.json",
                            "exists": False,
                            "sha256": "",
                        },
                        "evidence_ledger_json": {
                            "path": "evidence_ledger.json",
                            "exists": False,
                            "sha256": "",
                        },
                        "claim_graph_json": {
                            "path": "claim_graph.json",
                            "exists": False,
                            "sha256": "",
                        },
                        "artifact_plan_json": multimodal_paper_module._path_hash_entry(
                            artifact_plan_path,
                            relative_to=project_dir,
                        ),
                        "figure_review_json": multimodal_paper_module._path_hash_entry(
                            figure_review_path,
                            relative_to=project_dir,
                        ),
                        "paper_figure_data_json": multimodal_paper_module._path_hash_entry(
                            paper_figure_data_path,
                            relative_to=project_dir,
                        ),
                        "figure_manifest_json": multimodal_paper_module._path_hash_entry(
                            figure_manifest_path,
                            relative_to=project_dir,
                        ),
                        "writeup_inputs_manifest_json": multimodal_paper_module._path_hash_entry(
                            writeup_manifest_path,
                            relative_to=project_dir,
                        ),
                    },
                    "plot_artifact_hashes": initial_plot_hashes,
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (project_dir / "research_packet.json").write_text("{}", encoding="utf-8")
    (project_dir / "evidence_ledger.json").write_text("{}", encoding="utf-8")
    (project_dir / "claim_graph.json").write_text("{}", encoding="utf-8")
    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_payload["package_build"]["core_artifacts"]["research_packet_json"] = (
        multimodal_paper_module._path_hash_entry(
            project_dir / "research_packet.json",
            relative_to=project_dir,
        )
    )
    manifest_payload["package_build"]["core_artifacts"]["evidence_ledger_json"] = (
        multimodal_paper_module._path_hash_entry(
            project_dir / "evidence_ledger.json",
            relative_to=project_dir,
        )
    )
    manifest_payload["package_build"]["core_artifacts"]["claim_graph_json"] = (
        multimodal_paper_module._path_hash_entry(
            project_dir / "claim_graph.json",
            relative_to=project_dir,
        )
    )
    manifest_path.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    initial_validation = paper_route_module._validate_package_build_core_artifacts(
        project_dir
    )
    initial_writeup_validation = paper_route_module._validate_writeup_inputs_manifest(
        project_dir
    )
    initial_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    initial_core_artifacts = dict(
        initial_manifest["package_build"]["core_artifacts"]
    )
    assert initial_validation["valid"] is True
    assert initial_writeup_validation["valid"] is True

    (project_dir / "auto_plot_aggregator.py").write_text(
        "print('ok')\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        codex_route_module,
        "_run_local_plot_aggregator",
        lambda _project_dir: (True, "ok"),
    )

    result = codex_route_module._refresh_route_owned_plot_artifacts(
        project_dir=project_dir,
        disclosure_texts={
            "compute_text": "Verified runtime fingerprint for the packaged run.",
            "compute_evidence": "runtime_fingerprint_json",
            "license_text": "Asset inventory and provenance summary for the packaged run.",
            "license_evidence": "final_closure.json",
        },
    )

    refreshed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    refreshed_core_artifacts = refreshed_manifest["package_build"]["core_artifacts"]
    refreshed_validation = paper_route_module._validate_package_build_core_artifacts(
        project_dir
    )
    refreshed_writeup_manifest = json.loads(
        writeup_manifest_path.read_text(encoding="utf-8")
    )
    refreshed_writeup_validation = paper_route_module._validate_writeup_inputs_manifest(
        project_dir
    )
    refreshed_artifact_entries = refreshed_writeup_manifest["artifact_entries"]

    assert result["updated"] is True
    assert result["package_build_sync"]["updated"] is True
    assert result["writeup_inputs_manifest_sync"]["updated"] is True
    assert refreshed_validation["valid"] is True
    assert refreshed_writeup_validation["valid"] is True
    for artifact_key in (
        "figure_review_json",
        "paper_figure_data_json",
        "figure_manifest_json",
    ):
        assert (
            refreshed_core_artifacts[artifact_key]["sha256"]
            != initial_core_artifacts[artifact_key]["sha256"]
        )
        assert (
            refreshed_artifact_entries[artifact_key]["sha256"]
            == refreshed_core_artifacts[artifact_key]["sha256"]
        )


def test_apply_appendix_patch_entries_v2_resyncs_route_owned_manifest_hashes(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    writeup_inputs_dir = project_dir / "writeup_inputs"
    sections_dir = writeup_inputs_dir / "sections"
    reviewer_dir = project_dir / "codex_route" / "reviewer"
    sections_dir.mkdir(parents=True, exist_ok=True)
    reviewer_dir.mkdir(parents=True, exist_ok=True)

    shared_context_path = writeup_inputs_dir / "shared_context.json"
    appendix_support_path = writeup_inputs_dir / "appendix_support.json"
    core_brief_path = writeup_inputs_dir / "core_brief.json"
    section_briefs_path = writeup_inputs_dir / "section_briefs.json"
    appendix_brief_path = writeup_inputs_dir / "appendix_brief.json"
    reflection_brief_path = writeup_inputs_dir / "reflection_brief.json"
    research_packet_path = project_dir / "research_packet.json"
    provenance_map_path = project_dir / "provenance_map.json"
    evidence_ledger_path = project_dir / "evidence_ledger.json"
    claim_graph_path = project_dir / "claim_graph.json"
    artifact_plan_path = project_dir / "artifact_plan.json"
    paper_figure_data_path = project_dir / "paper_figure_data.json"
    figure_manifest_path = project_dir / "figure_manifest.json"
    figure_review_path = project_dir / "figure_review.json"
    writeup_manifest_path = writeup_inputs_dir / "manifest.json"
    project_manifest_path = project_dir / "multimodal_project_manifest.json"

    _write_json(shared_context_path, {"paper_title": "Route-owned hash sync"})
    _write_json(appendix_support_path, {"protocol_rows": [], "appendix_repro_summary": []})
    _write_json(core_brief_path, {"paper_title": "Route-owned hash sync"})
    _write_json(section_briefs_path, {"sections": {}})
    _write_json(appendix_brief_path, {"appendix": []})
    _write_json(reflection_brief_path, {"paper_title": "Route-owned hash sync"})
    _write_json(
        research_packet_path,
        {
            "schema_version": "paper_research_packet_v1",
            "constraints": {
                "venue": "emnlp",
                "page_limit": 8,
                "main_text_page_target": 8,
                "main_text_page_policy": "exact",
                "main_text_page_constraint": "hard",
            },
            "appendix_repro_summary": {"protocol_rows": []},
        },
    )
    _write_json(
        provenance_map_path,
        {"schema_version": "paper_provenance_map_v1", "claims": [], "artifacts": []},
    )
    _write_json(evidence_ledger_path, {"schema_version": "paper_evidence_ledger_v1", "evidence_rows": []})
    _write_json(claim_graph_path, {"schema_version": "paper_claim_graph_v1", "claims": []})
    _write_json(artifact_plan_path, {"schema_version": "paper_artifact_plan_v1", "artifacts": []})
    _write_json(
        paper_figure_data_path,
        {"schema_version": "scientific_plotting_figure_bundle_v1", "main_figure_specs": [], "appendix_figure_specs": []},
    )
    _write_json(
        figure_manifest_path,
        {
            "schema_version": "scientific_plotting_manifest_v1",
            "main_figure_names": [],
            "appendix_figure_names": [],
            "blocked_figures": [],
            "render_log": [],
        },
    )
    _write_json(
        figure_review_path,
        {"schema_version": "paper_figure_review_v1", "summary": {}, "figure_reviews": []},
    )

    section_inputs: dict[str, str] = {}
    section_input_entries: dict[str, dict] = {}
    for section_id in paper_route_module.SIX_SECTION_ORDER:
        section_path = sections_dir / f"{section_id}.json"
        _write_json(
            section_path,
            {
                "section_id": section_id,
                "claim_refs": [],
                "evidence_refs": [],
                "figure_refs": [],
                "citation_requirements": [],
                "limitations_refs": [],
                "appendix_refs": [],
                "budget_hint": "Keep concise.",
            },
        )
        section_inputs[section_id] = f"sections/{section_id}.json"
        section_input_entries[section_id] = multimodal_paper_module._path_hash_entry(
            section_path,
            relative_to=writeup_inputs_dir,
        )

    writeup_manifest_payload = {
        "schema_version": "multimodal_writeup_inputs_manifest_v1",
        "six_section_order": list(paper_route_module.SIX_SECTION_ORDER),
        "section_inputs": section_inputs,
        "section_input_entries": section_input_entries,
        "artifact_entries": {
            "shared_context_json": multimodal_paper_module._path_hash_entry(
                shared_context_path,
                relative_to=writeup_inputs_dir,
            ),
            "appendix_support_json": multimodal_paper_module._path_hash_entry(
                appendix_support_path,
                relative_to=writeup_inputs_dir,
            ),
            "core_brief_json": multimodal_paper_module._path_hash_entry(
                core_brief_path,
                relative_to=writeup_inputs_dir,
            ),
            "section_briefs_json": multimodal_paper_module._path_hash_entry(
                section_briefs_path,
                relative_to=writeup_inputs_dir,
            ),
            "appendix_brief_json": multimodal_paper_module._path_hash_entry(
                appendix_brief_path,
                relative_to=writeup_inputs_dir,
            ),
            "reflection_brief_json": multimodal_paper_module._path_hash_entry(
                reflection_brief_path,
                relative_to=writeup_inputs_dir,
            ),
            "research_packet_json": multimodal_paper_module._path_hash_entry(
                research_packet_path,
                relative_to=writeup_inputs_dir,
            ),
            "provenance_map_json": multimodal_paper_module._path_hash_entry(
                provenance_map_path,
                relative_to=writeup_inputs_dir,
            ),
        },
        "approved_main_figures": [],
        "approved_appendix_figures": [],
        "main_text_page_target": 8,
        "main_text_page_policy": "exact",
        "max_main_figures": 3,
        "max_appendix_figures": 4,
    }
    writeup_manifest_payload["source_manifest_sha256"] = (
        multimodal_paper_module._writeup_manifest_source_sha(writeup_manifest_payload)
    )
    _write_json(writeup_manifest_path, writeup_manifest_payload)

    _write_json(
        project_manifest_path,
        {
            "format": "local_multimodal_paper_project.v1",
            "experiment_id": "exp-route-owned-hash-sync",
            "package_build": {
                "core_artifacts": {
                    "research_packet_json": multimodal_paper_module._path_hash_entry(
                        research_packet_path,
                        relative_to=project_dir,
                    ),
                    "evidence_ledger_json": multimodal_paper_module._path_hash_entry(
                        evidence_ledger_path,
                        relative_to=project_dir,
                    ),
                    "claim_graph_json": multimodal_paper_module._path_hash_entry(
                        claim_graph_path,
                        relative_to=project_dir,
                    ),
                    "artifact_plan_json": multimodal_paper_module._path_hash_entry(
                        artifact_plan_path,
                        relative_to=project_dir,
                    ),
                    "figure_review_json": multimodal_paper_module._path_hash_entry(
                        figure_review_path,
                        relative_to=project_dir,
                    ),
                    "paper_figure_data_json": multimodal_paper_module._path_hash_entry(
                        paper_figure_data_path,
                        relative_to=project_dir,
                    ),
                    "figure_manifest_json": multimodal_paper_module._path_hash_entry(
                        figure_manifest_path,
                        relative_to=project_dir,
                    ),
                    "writeup_inputs_manifest_json": multimodal_paper_module._path_hash_entry(
                        writeup_manifest_path,
                        relative_to=project_dir,
                    ),
                }
            },
        },
    )

    initial_package_validation = paper_route_module._validate_package_build_core_artifacts(
        project_dir
    )
    initial_writeup_validation = paper_route_module._validate_writeup_inputs_manifest(
        project_dir
    )
    initial_project_manifest = json.loads(
        project_manifest_path.read_text(encoding="utf-8")
    )
    initial_research_packet_sha = initial_project_manifest["package_build"][
        "core_artifacts"
    ]["research_packet_json"]["sha256"]
    initial_writeup_manifest_sha = initial_project_manifest["package_build"][
        "core_artifacts"
    ]["writeup_inputs_manifest_json"]["sha256"]
    initial_source_manifest_sha = str(
        writeup_manifest_payload.get("source_manifest_sha256", "") or ""
    ).strip()

    assert initial_package_validation["valid"] is True
    assert initial_writeup_validation["valid"] is True

    _write_json(
        provenance_map_path,
        {
            "schema_version": "paper_provenance_map_v1",
            "claims": [{"claim_id": "changed_claim"}],
            "artifacts": [],
        },
    )
    stale_writeup_validation = paper_route_module._validate_writeup_inputs_manifest(
        project_dir
    )
    assert stale_writeup_validation["valid"] is False

    issue_packet_path = reviewer_dir / "review_issue_packet.json"
    _write_json(
        issue_packet_path,
        {
            "blocking_issue_ids": ["appendix_issue_1"],
            "issues": [
                {
                    "issue_id": "appendix_issue_1",
                    "category": "appendix_organization",
                    "section_id": "appendix",
                    "title": "Appendix disclosures need refresh",
                    "detail": "Refresh appendix-facing disclosure support.",
                }
            ],
        },
    )

    monkeypatch.setattr(
        codex_route_module,
        "_build_appendix_disclosure_texts",
        lambda _project_dir: {
            "compute_text": "Verified runtime fingerprint for the patched route.",
            "compute_evidence": "runtime_fingerprint_json",
            "license_text": "Asset inventory refreshed from reviewer feedback.",
            "license_evidence": "review_issue_packet.json",
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_refresh_route_owned_plot_artifacts",
        lambda **kwargs: {
            "sync_valid": True,
            "content_updated": False,
            "aggregator_success": True,
            "reason": "noop",
            "aggregator_output": "",
        },
    )

    entries = codex_route_module._apply_appendix_patch_entries_v2(
        project_dir=project_dir,
        reviewer_result={"review_issue_packet_path": str(issue_packet_path)},
    )

    refreshed_project_manifest = json.loads(
        project_manifest_path.read_text(encoding="utf-8")
    )
    refreshed_writeup_manifest = json.loads(
        writeup_manifest_path.read_text(encoding="utf-8")
    )
    refreshed_package_validation = paper_route_module._validate_package_build_core_artifacts(
        project_dir
    )
    refreshed_writeup_validation = paper_route_module._validate_writeup_inputs_manifest(
        project_dir
    )
    projection_inputs = paper_route_module._load_projection_inputs(project_dir)

    assert entries
    assert refreshed_package_validation["valid"] is True
    assert refreshed_writeup_validation["valid"] is True
    assert projection_inputs["research_packet"]["appendix_repro_summary"]["protocol_rows"]
    assert (
        refreshed_project_manifest["package_build"]["core_artifacts"][
            "research_packet_json"
        ]["sha256"]
        != initial_research_packet_sha
    )
    assert (
        refreshed_project_manifest["package_build"]["core_artifacts"][
            "writeup_inputs_manifest_json"
        ]["sha256"]
        != initial_writeup_manifest_sha
    )
    assert (
        str(refreshed_writeup_manifest.get("source_manifest_sha256", "") or "").strip()
        != initial_source_manifest_sha
    )
    assert (
        refreshed_writeup_manifest["source_manifest_sha256"]
        == multimodal_paper_module._writeup_manifest_source_sha(
            refreshed_writeup_manifest
        )
    )
    for artifact_key, artifact_path in (
        ("appendix_support_json", appendix_support_path),
        ("appendix_brief_json", appendix_brief_path),
        ("research_packet_json", research_packet_path),
        ("provenance_map_json", provenance_map_path),
    ):
        assert refreshed_writeup_manifest["artifact_entries"][artifact_key] == (
            multimodal_paper_module._path_hash_entry(
                artifact_path,
                relative_to=writeup_inputs_dir,
            )
        )


def test_invoke_codex_reviewer_with_retry_stops_on_nonretryable_failure(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paths = codex_route_module._initialize_route_workspace(project_dir)

    call_count = {"value": 0}
    sleep_calls: list[int] = []

    def _fake_invoke(_project_dir, *, paths):
        del _project_dir, paths
        call_count["value"] += 1
        return {
            "success": False,
            "reason": "codex_reviewer_script_timeout",
            "review_verdict_path": "",
            "review_issue_packet_path": "",
            "reviewer_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_reviewer_status.json"
            ),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_invoke,
    )
    monkeypatch.setattr(
        codex_route_module.time,
        "sleep",
        lambda seconds: sleep_calls.append(seconds),
    )

    result = codex_route_module._invoke_codex_reviewer_with_retry(
        project_dir,
        paths=paths,
    )

    assert call_count["value"] == 1
    assert sleep_calls == []
    assert result["success"] is False
    assert result["reason"] == "codex_reviewer_script_timeout"
    assert len(result["attempt_results"]) == 1


def test_is_layout_only_patch_round_accepts_real_layout_reviewer_sections():
    patch_manifest = {
        "trigger_issue_ids": [
            "layout_main_evidence_readability",
            "layout_main_text_underfill",
        ]
    }
    issue_packet = {
        "issues": [
            {
                "issue_id": "layout_main_evidence_readability",
                "category": "layout",
                "required_action": "layout_patch",
                "section_id": "experiments",
            },
            {
                "issue_id": "layout_main_text_underfill",
                "category": "layout",
                "required_action": "layout_patch",
                "section_id": "main_text_pagination",
            },
        ],
        "blocking_issue_ids": ["layout_main_evidence_readability"],
        "page_budget": {
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
    }

    assert codex_route_module._is_layout_only_patch_round(
        patch_manifest=patch_manifest,
        issue_packet=issue_packet,
    )


def test_page_budget_underflow_patch_round_requires_writer_revision():
    patch_manifest = {"trigger_issue_ids": ["issue_main_page_budget"]}
    issue_packet = {
        "issues": [
            {
                "issue_id": "issue_main_page_budget",
                "category": "layout",
                "required_action": "layout_patch",
                "section_id": "main_text",
                "title": "Main paper must be exactly 8 pages before References/backmatter",
            }
        ],
        "blocking_issue_ids": ["issue_main_page_budget"],
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 5,
            "page_budget_mismatch": True,
        },
    }

    assert (
        codex_route_module._is_layout_only_patch_round(
            patch_manifest=patch_manifest,
            issue_packet=issue_packet,
        )
        is False
    )


def test_references_start_window_issue_requires_writer_revision():
    patch_manifest = {"trigger_issue_ids": ["layout_references_start_window"]}
    issue_packet = {
        "issues": [
            {
                "issue_id": "layout_references_start_window",
                "category": "layout",
                "required_action": "layout_patch",
                "section_id": "main_text",
                "title": "References starts outside the exact 8-page main-text window",
                "detail": (
                    "References appears at the top of page 8. References should begin after body "
                    "text on page 8 or at the top of page 9."
                ),
            }
        ],
        "blocking_issue_ids": ["layout_references_start_window"],
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "references_start_page_estimate": 8,
            "references_start_is_page_top": 1,
            "page_budget_mismatch": False,
        },
    }

    assert codex_route_module._route_issue_is_page_budget(issue_packet["issues"][0]) is True
    assert (
        codex_route_module._is_layout_only_patch_round(
            patch_manifest=patch_manifest,
            issue_packet=issue_packet,
        )
        is False
    )


def test_run_route_compile_with_review_issue_packet_overrides_manifest_temporarily(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    writeup_inputs_dir = project_dir / "writeup_inputs"
    writeup_inputs_dir.mkdir(parents=True)

    manifest_path = writeup_inputs_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "multimodal_writeup_inputs_manifest_v1",
                "review_issue_packet_json": "../review_issue_packet.json",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    review_issue_packet_path = project_dir / "codex_route" / "reviewer" / "review_issue_packet.json"
    review_issue_packet_path.parent.mkdir(parents=True, exist_ok=True)
    review_issue_packet_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "blocking_issue_ids": ["issue_main_page_budget"],
                "issues": [
                    {
                        "issue_id": "issue_main_page_budget",
                        "detail": "The rendered main paper is estimated at 6 page(s) before appendix material, but the package requires exactly 8.",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    observed: dict[str, object] = {}

    def _fake_compile(*, project_dir):
        manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        staged_packet_path = project_dir / "review_issue_packet.json"
        observed["manifest_review_issue_packet_json"] = manifest_payload.get(
            "review_issue_packet_json", ""
        )
        observed["staged_packet_exists"] = staged_packet_path.exists()
        observed["staged_packet_payload"] = json.loads(
            staged_packet_path.read_text(encoding="utf-8")
        )
        return {"success": True}

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_compile,
    )

    result = codex_route_module._run_route_compile_with_review_issue_packet(
        project_dir=project_dir,
        review_issue_packet_path=review_issue_packet_path,
    )

    assert result["success"] is True
    assert observed["manifest_review_issue_packet_json"] == "../review_issue_packet.json"
    assert observed["staged_packet_exists"] is True
    assert observed["staged_packet_payload"]["blocking_issue_ids"] == [
        "issue_main_page_budget"
    ]
    assert observed["staged_packet_payload"]["issues"][0]["required_action"] == "layout_patch"
    assert observed["staged_packet_payload"]["page_budget"]["expected_main_page_count"] == 8
    assert (project_dir / "codex_route" / "layout_patch_state.json").exists()
    restored_manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert restored_manifest_payload["review_issue_packet_json"] == "../review_issue_packet.json"
    assert not (project_dir / "review_issue_packet.json").exists()


def test_run_route_compile_with_review_issue_packet_persists_page_budget_layout_state_across_rounds(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    writeup_inputs_dir = project_dir / "writeup_inputs"
    writeup_inputs_dir.mkdir(parents=True)
    (project_dir / "codex_route" / "reviewer").mkdir(parents=True, exist_ok=True)

    manifest_path = writeup_inputs_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "multimodal_writeup_inputs_manifest_v1",
                "review_issue_packet_json": "../review_issue_packet.json",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    first_issue_packet_path = project_dir / "codex_route" / "reviewer" / "review_issue_packet_round1.json"
    first_issue_packet_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "blocking_issue_ids": ["pdf-page-budget-main-underflow", "issue_main_page_budget"],
                "issues": [
                    {
                        "issue_id": "pdf-page-budget-main-underflow",
                        "status": "open",
                        "severity": "blocking",
                        "category": "layout",
                        "title": "Main text ends after 4 pages instead of the required exact 8",
                        "detail": "The rendered PDF is 7 pages total and misses the hard main-page budget by 4 pages.",
                        "required_action": "layout_patch",
                        "section_id": "main_text",
                    },
                    {
                        "issue_id": "issue_main_page_budget",
                        "status": "open",
                        "severity": "blocking",
                        "category": "layout",
                        "title": "Main paper must be exactly 8 pages",
                        "detail": "The rendered main paper is estimated at 4 page(s) before appendix material, but the package requires exactly 8.",
                        "required_action": "add_support",
                        "section_id": "Main Paper",
                    },
                ],
                "page_budget": {
                    "constraint": "hard",
                    "policy": "exact",
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 4,
                    "page_budget_mismatch": True,
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    second_issue_packet_path = project_dir / "codex_route" / "reviewer" / "review_issue_packet_round2.json"
    second_issue_packet_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "blocking_issue_ids": [],
                "issues": [
                    {
                        "issue_id": "appendix-heading-orphaned-final-page",
                        "status": "open",
                        "severity": "major",
                        "category": "appendix_organization",
                        "title": "Appendix subsection heading is stranded across pages 10-11",
                        "detail": "Page 10 ends with the centered subsection heading separated from its content. The associated table begins on page 11.",
                        "required_action": "layout_patch",
                        "section_id": "appendix",
                    }
                ],
                "page_budget": {
                    "constraint": "hard",
                    "policy": "exact",
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 8,
                    "page_budget_mismatch": False,
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    observed_packets: list[dict] = []

    def _fake_compile(*, project_dir):
        staged_packet_path = Path(project_dir) / "review_issue_packet.json"
        observed_packets.append(
            json.loads(staged_packet_path.read_text(encoding="utf-8"))
        )
        return {"success": True}

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_compile,
    )

    first_result = codex_route_module._run_route_compile_with_review_issue_packet(
        project_dir=project_dir,
        review_issue_packet_path=first_issue_packet_path,
    )
    second_result = codex_route_module._run_route_compile_with_review_issue_packet(
        project_dir=project_dir,
        review_issue_packet_path=second_issue_packet_path,
    )

    assert first_result["success"] is True
    assert second_result["success"] is True
    assert len(observed_packets) == 2
    assert observed_packets[0]["page_budget"]["actual_main_page_count"] == 4
    assert observed_packets[0]["issue_count"] == 1
    assert observed_packets[0]["issues"][0]["required_action"] == "layout_patch"
    assert observed_packets[1]["page_budget"]["expected_main_page_count"] == 8
    assert observed_packets[1]["page_budget"]["actual_main_page_count"] == 8
    assert not any(
        issue["issue_id"] == "issue_main_page_budget"
        for issue in observed_packets[1]["issues"]
    )
    layout_state = json.loads(
        (project_dir / "codex_route" / "layout_patch_state.json").read_text(
            encoding="utf-8"
        )
    )
    assert layout_state["page_budget_anchor_active"] is True
    assert layout_state["page_budget"]["actual_main_page_count"] == 4
    assert layout_state["page_budget_last_observed"]["actual_main_page_count"] == 8


def test_initialize_route_workspace_creates_scaffold_status_and_directories():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()

    paths = codex_route_module._initialize_route_workspace(project_dir)

    for key in (
        "route_dir",
        "inputs_dir",
        "draft_dir",
        "reviewer_dir",
        "render_dir",
        "reports_dir",
        "patch_manifests_dir",
    ):
        assert paths[key].is_dir()

    status_payload = json.loads(
        paths["route_status_path"].read_text(encoding="utf-8")
    )
    assert status_payload["schema_version"] == "paper_route_status_v2"
    assert status_payload["status_scope"] == "route_lifecycle"
    assert status_payload["selected_route"] == "codex_skills"
    assert status_payload["selected_route_result"] == "pending"
    assert status_payload["fallback_result"] == "not_attempted"
    assert status_payload["published"] is False
    assert status_payload["published_with_content_review_exhausted"] is False
    assert _normalize_path_string(status_payload["workspace"]["inputs_dir"]).endswith(
        "codex_route/inputs"
    )
    assert _normalize_path_string(
        status_payload["workspace"]["patch_manifests_dir"]
    ).endswith("codex_route/patch_manifests")
    assert _normalize_path_string(
        status_payload["artifacts"]["script_status_path"]
    ).endswith(
        "codex_route/reports/paper_codex_route_status.json"
    )
    assert _normalize_path_string(
        status_payload["artifacts"]["route_inputs_path"]
    ).endswith("codex_route/inputs/paper_codex_route_inputs.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["route_input_snapshot_path"]
    ).endswith("codex_route/inputs/route_input_snapshot.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["content_review_bundle_path"]
    ).endswith("paper_stage/bundles/content_review_bundle.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["content_review_verdict_path"]
    ).endswith("paper_stage/reviews/content_review_verdict.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["content_review_issue_packet_path"]
    ).endswith("paper_stage/reviews/content_review_issue_packet.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["pdf_review_bundle_path"]
    ).endswith("paper_stage/bundles/pdf_review_bundle.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["pdf_review_status_path"]
    ).endswith("codex_route/reports/paper_codex_reviewer_status.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["pdf_review_verdict_path"]
    ).endswith("codex_route/reviewer/review_verdict.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["pdf_review_issue_packet_path"]
    ).endswith("codex_route/reviewer/review_issue_packet.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["render_manifest_path"]
    ).endswith("codex_route/render/render_manifest.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["render_page_summaries_path"]
    ).endswith("codex_route/render/page_summaries.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["reviewer_status_path"]
    ).endswith("codex_route/reports/paper_codex_reviewer_status.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["review_verdict_path"]
    ).endswith("codex_route/reviewer/review_verdict.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["route_audit_path"]
    ).endswith("codex_route/route_audit.json")
    assert _normalize_path_string(
        status_payload["artifacts"]["patch_manifests_dir"]
    ).endswith("codex_route/patch_manifests")
    assert status_payload["execution"]["script_state"] == "pending"
    assert status_payload["execution"]["compile_state"] == "not_started"
    assert status_payload["execution"]["content_review_state"] == "not_started"
    assert status_payload["execution"]["render_state"] == "not_started"
    assert status_payload["execution"]["pdf_review_state"] == "not_started"
    assert status_payload["execution"]["review_state"] == "not_started"


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_fast_on_plot_hash_drift(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: {
            "project_dir": str(project_dir),
            "manifest_path": str(project_dir / "multimodal_project_manifest.json"),
            "paper_path": str(project_dir / "paper.md"),
            "paper_source_mode": "seed_from_context",
            "final_closure_json": str(project_dir / "final_closure.json"),
            "experiment_materials_handoff_json": str(
                project_dir / "experiment_materials_handoff.json"
            ),
            "writeup_inputs_manifest_json": str(
                project_dir / "writeup_inputs" / "manifest.json"
            ),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_refresh_route_owned_plot_artifacts",
        lambda **kwargs: {
            "updated": True,
            "reason": "updated",
            "aggregator_ran": True,
            "aggregator_success": True,
            "aggregator_output": "ok",
            "sync_valid": False,
        },
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-plot-hash-drift",
        experiment_results={},
        final_objective_summary={},
    )

    assert result["success"] is False
    assert result["reason"] == "plot_artifact_hash_sync_failed"
    assert result["multimodal_route_selected_route_result"] == "failed"
    assert _normalize_path_string(result["multimodal_route_status_path"]).endswith(
        "codex_route/paper_route_status.json"
    )


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_fast_on_plot_refresh_aggregator_failure(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: {
            "project_dir": str(project_dir),
            "manifest_path": str(project_dir / "multimodal_project_manifest.json"),
            "paper_path": str(project_dir / "paper.md"),
            "paper_source_mode": "seed_from_context",
            "final_closure_json": str(project_dir / "final_closure.json"),
            "experiment_materials_handoff_json": str(
                project_dir / "experiment_materials_handoff.json"
            ),
            "writeup_inputs_manifest_json": str(
                project_dir / "writeup_inputs" / "manifest.json"
            ),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_refresh_route_owned_plot_artifacts",
        lambda **kwargs: {
            "updated": True,
            "content_updated": True,
            "reason": "updated",
            "aggregator_ran": True,
            "aggregator_success": False,
            "aggregator_output": "plot failed",
            "sync_valid": True,
        },
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-plot-refresh-aggregator-failure",
        experiment_results={},
        final_objective_summary={},
    )

    assert result["success"] is False
    assert result["reason"] == "plot_artifact_hash_sync_failed"
    route_status = json.loads(
        Path(result["multimodal_route_status_path"]).read_text(encoding="utf-8")
    )
    assert route_status["selected_route_result"] == "failed"


def test_append_pending_patch_manifest_is_append_only_for_review_blocked_runs():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()

    paths = codex_route_module._initialize_route_workspace(project_dir)
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    (project_dir / "paper_codex.md").write_text("# Codex Draft\n", encoding="utf-8")
    (paths["draft_dir"] / "claim_policy.json").write_text("{}", encoding="utf-8")
    (paths["draft_dir"] / "section_tasks.json").write_text("{}", encoding="utf-8")
    (paths["draft_dir"] / "evidence_priority_map.json").write_text(
        "{}",
        encoding="utf-8",
    )
    (paths["draft_dir"] / "sentence_manifest.json").write_text(
        "{}",
        encoding="utf-8",
    )
    section_support_maps_dir = paths["draft_dir"] / "section_support_maps"
    section_support_maps_dir.mkdir(parents=True, exist_ok=True)
    (section_support_maps_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (section_support_maps_dir / "experiments.json").write_text(
        "{}",
        encoding="utf-8",
    )
    _write_reviewer_success_artifacts(
        paths,
        verdict="revise",
        blocking_issue_ids=["issue_blocking_1"],
    )

    route_status_summary = {
        "selected_route_result": "review_blocked",
        "review_verdict": "revise",
        "review_summary": {
            "blocking_issue_ids": ["issue_blocking_1"],
            "blocking_issue_count": 1,
        },
    }
    reviewer_result = {
        "review_verdict_path": str(paths["review_verdict_path"]),
        "review_issue_packet_path": str(paths["review_issue_packet_path"]),
    }

    first_manifest = codex_route_module._append_pending_patch_manifest(
        project_dir=project_dir,
        route_paths=paths,
        route_status_summary=route_status_summary,
        reviewer_result=reviewer_result,
    )
    first_manifest_path = (
        paths["patch_manifests_dir"] / "patch_round_001.json"
    )
    first_manifest_payload = json.loads(
        first_manifest_path.read_text(encoding="utf-8")
    )

    second_manifest = codex_route_module._append_pending_patch_manifest(
        project_dir=project_dir,
        route_paths=paths,
        route_status_summary=route_status_summary,
        reviewer_result=reviewer_result,
    )
    second_manifest_path = (
        paths["patch_manifests_dir"] / "patch_round_002.json"
    )

    assert first_manifest["patch_round_index"] == 1
    assert second_manifest["patch_round_index"] == 2
    assert first_manifest_path.exists()
    assert second_manifest_path.exists()
    assert first_manifest_payload["schema_version"] == "paper_codex_patch_manifest_v1"
    assert first_manifest_payload["execution_state"] == "pending"
    assert first_manifest_payload["trigger_issue_ids"] == ["issue_blocking_1"]
    assert first_manifest_payload["after_hashes"] == {}
    assert first_manifest_payload["support_maps_regenerated"] is False
    assert first_manifest_payload["before_hashes"]["paper_codex_md"]["exists"] is True
    assert first_manifest_payload["before_hashes"]["section_support_map::experiments"][
        "exists"
    ] is True

    patch_rounds = codex_route_module._patch_round_entries(paths)
    assert [entry["patch_round_index"] for entry in patch_rounds] == [1, 2]
    assert all(entry["execution_state"] == "pending" for entry in patch_rounds)
    assert all(
        entry["trigger_issue_ids"] == ["issue_blocking_1"] for entry in patch_rounds
    )


def test_finalize_patch_manifest_writes_immutable_render_and_reviewer_snapshots():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paths = codex_route_module._initialize_route_workspace(project_dir)

    patch_manifest_path = paths["patch_manifests_dir"] / "patch_round_001.json"
    patch_manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_patch_manifest_v1",
                "patch_round_index": 1,
                "before_hashes": {},
                "after_hashes": {},
                "trigger_issue_ids": ["pdf-page-budget-main-underflow"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    render_manifest_payload = {
        "success": True,
        "page_count": 11,
        "main_page_count_estimate": 8,
        "appendix_start_page_estimate": 9,
        "expected_main_page_count": 8,
        "page_target_mismatch": False,
    }
    page_summaries_payload = {
        "page_count": 11,
        "main_page_count_estimate": 8,
    }
    paths["render_manifest_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["render_manifest_path"].write_text(
        json.dumps(render_manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    paths["render_page_summaries_path"].write_text(
        json.dumps(page_summaries_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    patch_snapshot_dir = patch_manifest_path.parent / patch_manifest_path.stem
    patch_snapshot_dir.mkdir(parents=True, exist_ok=True)
    effective_packet_snapshot_path = patch_snapshot_dir / "effective_review_issue_packet.json"
    effective_packet_snapshot_path.write_text(
        json.dumps(
            {
                "issue_count": 1,
                "blocking_issue_count": 0,
                "blocking_issue_ids": [],
                "issues": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    layout_state_snapshot_path = patch_snapshot_dir / "layout_patch_state.json"
    layout_state_snapshot_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_layout_patch_state_v1",
                "page_budget_anchor_active": True,
                "page_budget_anchor_count": 4,
                "page_budget": {
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 4,
                    "page_budget_mismatch": True,
                },
                "page_budget_last_observed": {
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 8,
                    "page_budget_mismatch": False,
                },
                "page_budget_source_issue_ids": ["pdf-page-budget-main-underflow"],
                "main_results_visual_emphasis_requested": False,
                "appendix_overview_page_break_requested": False,
                "source_issue_ids": ["pdf-page-budget-main-underflow"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    _write_layout_review_artifacts(
        paths,
        issues=[
            {
                "issue_id": "appendix-heading-orphaned-final-page",
                "status": "open",
                "severity": "major",
                "category": "appendix_organization",
                "title": "Appendix subsection heading is stranded across pages 10-11",
                "detail": "Page 10 ends with the centered subsection heading separated from its content. The associated table begins on page 11.",
                "required_action": "layout_patch",
                "section_id": "appendix",
                "sentence_ids": [],
                "page_numbers": [10, 11],
                "claim_ids": [],
                "evidence_ids": [],
                "figure_ids": [],
                "citation_ids": [],
                "verification_result": "pending",
            }
        ],
        blocking_issue_ids=[],
        page_budget={
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
    )

    payload = codex_route_module._finalize_patch_manifest(
        project_dir=project_dir,
        route_paths=paths,
        patch_manifest_path=patch_manifest_path,
        patch_result={
            "success": True,
            "reason": "deterministic_layout_patch_round",
            "deterministic_layout_only": True,
            "patch_status_path": "",
            "paper_output_path": str(paths["enhanced_paper_path"]),
            "appendix_patch_entries": [],
        },
        writeup_status={
            "success": True,
            "pdf_artifact_available": True,
            "pdf_path": str(project_dir / "final.pdf"),
            "final_pdf_path": str(project_dir / "final.pdf"),
            "effective_review_issue_packet_path": str(effective_packet_snapshot_path),
            "layout_patch_state_snapshot_path": str(layout_state_snapshot_path),
        },
        render_manifest={**render_manifest_payload},
        reviewer_result={
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        },
    )

    snapshot_artifacts = payload["snapshot_artifacts"]
    assert payload["deterministic_layout_only"] is True
    assert Path(snapshot_artifacts["snapshot_dir"]).exists()
    for key in (
        "render_manifest_json",
        "page_summaries_json",
        "review_verdict_json",
        "review_issue_packet_json",
        "reviewer_status_json",
        "effective_review_issue_packet_json",
        "layout_patch_state_json",
    ):
        assert snapshot_artifacts[key]["exists"] is True
        assert Path(snapshot_artifacts[key]["snapshot_path"]).exists()


def test_capture_route_render_artifacts_copies_pdf_latex_and_page_assets(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    latex_dir = project_dir / "latex"
    latex_dir.mkdir()
    (latex_dir / "template.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nHello route.\n\\end{document}\n",
        encoding="utf-8",
    )
    (latex_dir / "template.log").write_text("compile log", encoding="utf-8")
    pdf_path = project_dir / f"{project_dir.name}.pdf"
    _create_test_pdf(pdf_path)

    class _FakePixmap:
        def save(self, path):
            Path(path).write_bytes(b"png")

    class _FakePage:
        def __init__(self, text: str):
            self._text = text

        def get_text(self, mode):
            del mode
            return self._text

        def get_pixmap(self, *args, **kwargs):
            del args, kwargs
            return _FakePixmap()

    class _FakeDocument:
        def __init__(self, texts: list[str]):
            self._pages = [_FakePage(text) for text in texts]

        def __iter__(self):
            return iter(self._pages)

        def close(self):
            return None

    class _FakePyMuPDF:
        class Matrix:
            def __init__(self, *args):
                del args

        @staticmethod
        def open(path):
            del path
            return _FakeDocument(
                [
                    "Route render test page one.",
                    "Route render test page two.",
                ]
            )

    monkeypatch.setattr(codex_route_module, "pymupdf", _FakePyMuPDF())

    paths = codex_route_module._initialize_route_workspace(project_dir)
    paths["render_page_images_dir"].mkdir(parents=True, exist_ok=True)
    (paths["render_page_images_dir"] / "page_003.png").write_bytes(b"stale")
    writeup_status = {
        "enabled": True,
        "success": True,
        "pdf_path": str(pdf_path),
        "final_pdf_path": str(pdf_path),
        "status_path": str(project_dir / "multimodal_pdf_status.json"),
        "pdf_outputs": {
            "final_pdf_path": str(pdf_path),
            "attempt_pdf_paths": [str(pdf_path)],
        },
    }

    manifest = codex_route_module._capture_route_render_artifacts(
        project_dir=project_dir,
        paths=paths,
        writeup_status=writeup_status,
        compile_fallback_to_native=False,
    )

    assert manifest["success"] is True
    assert Path(paths["render_manifest_path"]).exists()
    assert Path(paths["render_pdf_path"]).exists()
    assert (paths["render_latex_dir"] / "template.tex").exists()
    assert (paths["render_latex_dir"] / "template.log").exists()
    assert (paths["render_page_images_dir"] / "page_001.png").exists()
    assert (paths["render_page_images_dir"] / "page_002.png").exists()
    assert not (paths["render_page_images_dir"] / "page_003.png").exists()

    page_summaries = json.loads(
        paths["render_page_summaries_path"].read_text(encoding="utf-8")
    )
    assert page_summaries["schema_version"] == "paper_codex_route_page_summaries_v1"
    assert page_summaries["page_count"] == 2
    assert page_summaries["page_image_count"] == 2
    assert "Route render test page one." in page_summaries["pages"][0]["summary_line"]


def test_route_status_and_gates_fail_when_main_text_page_count_misses_exact_target():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paths = codex_route_module._initialize_route_workspace(project_dir)
    paths["render_pdf_path"].write_bytes(b"%PDF-1.4\n")
    paths["render_latex_dir"].mkdir(parents=True, exist_ok=True)
    paths["reviewer_status_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["reviewer_status_path"].write_text("{}", encoding="utf-8")
    paths["render_page_summaries_path"].write_text(
        json.dumps(
            {
                "schema_version": codex_route_module.PAGE_SUMMARIES_SCHEMA_VERSION,
                "page_image_count": 8,
                "page_summary_count": 8,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["review_verdict_path"].parent.mkdir(parents=True, exist_ok=True)
    paths["review_verdict_path"].write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_verdict_v1",
                "review_verdict": "pass",
                "issue_count": 0,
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

    reviewer_result = {
        "success": True,
        "parsed_output": {"status": "completed"},
        "review_verdict_path": str(paths["review_verdict_path"]),
        "review_issue_packet_path": str(paths["review_issue_packet_path"]),
        "reviewer_status_path": str(paths["reviewer_status_path"]),
    }
    render_manifest = {
        "success": True,
        "expected_main_page_count": 8,
        "main_page_policy": "exact",
        "main_page_count_estimate": 7,
    }
    route_status_summary = codex_route_module._route_status_summary(
        route_result={"success": True},
        compile_success=True,
        compile_fallback_to_native=False,
        render_manifest=render_manifest,
        reviewer_result=reviewer_result,
    )
    gate_results = codex_route_module._build_gate_results(
        route_paths=paths,
        compile_success=True,
        render_manifest=render_manifest,
        reviewer_result=reviewer_result,
        route_status_summary=route_status_summary,
    )

    assert route_status_summary["selected_route_result"] == "review_blocked"
    assert route_status_summary["published"] is False
    assert route_status_summary["page_target_mismatch"] is True
    assert route_status_summary["publish_blocked_by_review"] is False
    assert route_status_summary["publish_blocked_by_page_budget"] is True
    assert gate_results["render_gate"]["status"] == "fail"
    assert gate_results["render_gate"]["checks"]["main_page_count_matches_target"] is False
    assert gate_results["review_gate"]["status"] == "fail"
    assert gate_results["review_gate"]["checks"]["main_page_count_matches_target"] is False


def test_failed_patch_render_manifest_preserves_page_budget_blocker():
    previous_manifest = {
        "success": True,
        "expected_main_page_count": 8,
        "main_page_policy": "exact",
        "main_page_count_estimate": 3,
        "main_text_page_count_estimate": 3,
        "references_start_page_estimate": 3,
        "backmatter_start_page_estimate": 3,
        "main_page_count_matches_target": False,
        "page_target_mismatch": True,
    }
    failed_patch_manifest = {
        "success": False,
        "render_pdf_path": "",
        "render_latex_dir": "",
        "page_images_dir": "",
        "page_summaries_path": "",
    }

    merged = codex_route_module._preserve_render_page_budget_observation(
        previous_manifest,
        failed_patch_manifest,
    )
    route_status_summary = codex_route_module._route_status_summary(
        route_result={"success": True},
        compile_success=False,
        compile_fallback_to_native=False,
        render_manifest=merged,
        reviewer_result={"success": False},
    )

    assert merged["success"] is False
    assert merged["expected_main_page_count"] == 8
    assert merged["main_text_page_count_estimate"] == 3
    assert merged["page_target_mismatch"] is True
    assert route_status_summary["page_target_mismatch"] is True
    assert route_status_summary["publish_blocked_by_page_budget"] is True


def test_cleanup_writer_session_for_route_attempts_cleanup_without_session_status_file(
    monkeypatch,
    tmp_path,
):
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    cleanup_calls: list[dict[str, str]] = []
    running_state = {"value": True}

    monkeypatch.setattr(
        codex_route_module,
        "cleanup_paper_codex_session_container",
        lambda **kwargs: (
            cleanup_calls.append(dict(kwargs)),
            running_state.__setitem__("value", False),
        )[-1],
    )
    monkeypatch.setattr(
        codex_route_module.CodexDockerRunner,
        "is_container_running",
        lambda self, *, container_name: running_state["value"],
    )

    payload = codex_route_module._cleanup_writer_session_for_route(
        project_dir,
        writer_failure_detected=True,
        writer_failure_reason="docker_exec_timeout",
        debug_mode_enabled=False,
    )
    session_status_path = Path(payload["session_status_path"])
    session_status = json.loads(session_status_path.read_text(encoding="utf-8"))

    assert payload["cleanup_requested"] is True
    assert payload["cleanup_attempted"] is True
    assert payload["cleanup_completed"] is True
    assert payload["cleanup_skipped_due_to_debug"] is False
    assert payload["cleanup_decision"] == "performed"
    assert payload["debug_mode_enabled"] is False
    assert cleanup_calls
    assert session_status["cleanup_completed"] is True
    assert session_status["cleanup_skipped_due_to_debug"] is False
    assert session_status["cleanup_decision"] == "performed"
    assert session_status["writer_failure_detected"] is True
    assert session_status["writer_failure_reason"] == "docker_exec_timeout"
    assert session_status["session_status_source_exists"] is False


def test_route_page_structure_does_not_treat_inline_appendix_reference_as_boundary():
    page_structure = codex_route_module._estimate_page_structure_from_summaries(
        [
            {
                "page_number": 1,
                "summary_line": "Title",
                "text_excerpt": "Page one.",
            },
            {
                "page_number": 2,
                "summary_line": "Experiments",
                "text_excerpt": "We summarize the main result here. See Appendix A for full hyperparameters.",
            },
            {
                "page_number": 3,
                "summary_line": "Conclusion",
                "text_excerpt": "Main-paper conclusion.",
            },
        ],
        page_count=3,
    )

    assert page_structure["main_page_count_estimate"] == 3
    assert page_structure["appendix_page_count_estimate"] == 0
    assert page_structure["appendix_start_page_estimate"] == 0


def test_route_page_structure_detects_appendix_start_from_appendix_label_and_heading():
    page_structure = codex_route_module._estimate_page_structure_from_summaries(
        [
            {
                "page_number": 1,
                "summary_line": "Title",
                "text_excerpt": "Page one.",
            },
            {
                "page_number": 2,
                "summary_line": "Experiments",
                "text_excerpt": "Main results remain on the main paper pages.",
            },
            {
                "page_number": 3,
                "summary_line": "Conclusion",
                "text_excerpt": "Main-paper conclusion.",
            },
            {
                "page_number": 4,
                "summary_line": "A",
                "text_excerpt": "A Additional Experimental Details\nFurther appendix details.",
            },
        ],
        page_count=4,
    )

    assert page_structure["main_page_count_estimate"] == 3
    assert page_structure["appendix_page_count_estimate"] == 1
    assert page_structure["appendix_start_page_estimate"] == 4


def test_route_subprocess_invocations_force_docker_backend_for_codex_scripts(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paths = codex_route_module._initialize_route_workspace(project_dir)
    script_path = tmp_path / "multimodal_codex_paper_route.py"
    script_path.write_text("# test script placeholder\n", encoding="utf-8")
    captured_commands: list[list[str]] = []

    class _Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(command, **kwargs):
        captured_commands.append(list(command))
        command_list = list(command)
        status_index = command_list.index("--status-path") + 1
        Path(command_list[status_index]).write_text(
            json.dumps(
                {
                    "success": False,
                    "reason": "stubbed_for_command_capture",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return _Completed()

    monkeypatch.setattr(
        codex_route_module,
        "_resolve_codex_route_script_path",
        lambda: script_path,
    )
    monkeypatch.setattr(codex_route_module.subprocess, "run", _fake_run)

    codex_route_module._invoke_codex_route_script(project_dir)
    codex_route_module._invoke_codex_reviewer_script(project_dir, paths=paths)
    patch_manifest_path = paths["patch_manifests_dir"] / "patch_round_001.json"
    patch_manifest_path.write_text("{}", encoding="utf-8")
    codex_route_module._invoke_codex_patch_round(
        project_dir,
        paths=paths,
        patch_manifest_path=patch_manifest_path,
    )

    assert len(captured_commands) == 3
    assert captured_commands[0][captured_commands[0].index("--execution-backend") + 1] == "docker"
    assert captured_commands[1][captured_commands[1].index("--execution-backend") + 1] == "docker"
    assert captured_commands[2][captured_commands[2].index("--execution-backend") + 1] == "docker"


def test_invoke_codex_route_script_timeout_recovers_report_diagnostics(monkeypatch):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    script_path = tmp_path / "multimodal_codex_paper_route.py"
    script_path.write_text("# test script placeholder\n", encoding="utf-8")

    def _fake_run(command, **kwargs):
        del kwargs
        top_level_reports_dir = project_dir / "codex_route" / "reports"
        workspace_reports_dir = (
            project_dir
            / "codex_route"
            / "writer_workspace"
            / "package"
            / "codex_route"
            / "reports"
        )
        top_level_reports_dir.mkdir(parents=True, exist_ok=True)
        workspace_reports_dir.mkdir(parents=True, exist_ok=True)
        (workspace_reports_dir / "paper_codex_route_stdout.txt").write_text(
            "writer stdout artifact\n",
            encoding="utf-8",
        )
        (workspace_reports_dir / "paper_codex_route_stderr.txt").write_text(
            "writer stderr artifact\n",
            encoding="utf-8",
        )
        (workspace_reports_dir / "paper_codex_route_final.json").write_text(
            json.dumps(
                {
                    "status": "completed",
                    "summary": "writer final artifact",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        (workspace_reports_dir / "paper_codex_route_parsed.json").write_text(
            json.dumps(
                {
                    "status": "partial",
                    "summary": "writer parsed artifact",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        (workspace_reports_dir / "paper_codex_route_status.json").write_text(
            json.dumps(
                {
                    "success": False,
                    "reason": "writer_exec_timeout",
                    "driver_phase": "before_writer_exec",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        (top_level_reports_dir / "paper_codex_planner_stdout.txt").write_text(
            "planner stdout artifact\n",
            encoding="utf-8",
        )
        (top_level_reports_dir / "paper_codex_planner_stderr.txt").write_text(
            "planner stderr artifact\n",
            encoding="utf-8",
        )
        (top_level_reports_dir / "paper_codex_planner_final.json").write_text(
            json.dumps(
                {
                    "status": "completed",
                    "summary": "planner final artifact",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        writer_session_status_path = codex_route_module.build_paper_codex_session_status_path(
            project_root=project_dir,
            role="writer",
        )
        writer_session_status_path.parent.mkdir(parents=True, exist_ok=True)
        writer_session_status_path.write_text(
            json.dumps(
                {
                    "schema_version": "paper_codex_writer_session_v1",
                    "role": "writer",
                    "project_root": str(project_dir),
                    "container_name": "paper-codex-writer-test",
                    "session_status_path": str(writer_session_status_path),
                    "execution_mode": "initial_draft",
                    "execution_status": "pending",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        raise subprocess.TimeoutExpired(
            cmd=list(command),
            timeout=123,
            output="subprocess stdout tail\n",
            stderr="subprocess stderr tail\n",
        )

    monkeypatch.setattr(
        codex_route_module,
        "_resolve_codex_route_script_path",
        lambda: script_path,
    )
    monkeypatch.setattr(codex_route_module.subprocess, "run", _fake_run)

    result = codex_route_module._invoke_codex_route_script(project_dir)

    assert result["success"] is False
    assert result["reason"] == "codex_route_script_timeout"
    assert result["stdout_tail"].endswith("subprocess stdout tail\n")
    assert result["stderr_tail"].endswith("subprocess stderr tail\n")
    assert result["execution_diagnostics"]["timed_out"] is True
    assert result["timeout_diagnostics"]["timeout_classification"] == (
        "route_script_subprocess_timeout"
    )
    recovered_reports = result["timeout_diagnostics"]["recovered_reports"]
    assert recovered_reports["writer_stdout"]["tail"] == "writer stdout artifact\n"
    assert recovered_reports["writer_stderr"]["tail"] == "writer stderr artifact\n"
    assert recovered_reports["writer_final"]["payload"]["summary"] == (
        "writer final artifact"
    )
    assert recovered_reports["writer_parsed"]["payload"]["status"] == "partial"
    assert recovered_reports["writer_status"]["payload"]["driver_phase"] == (
        "before_writer_exec"
    )
    assert recovered_reports["planner_stdout"]["tail"] == "planner stdout artifact\n"
    assert recovered_reports["planner_stderr"]["tail"] == "planner stderr artifact\n"
    assert recovered_reports["planner_final"]["payload"]["summary"] == (
        "planner final artifact"
    )
    assert recovered_reports["writer_session"]["payload"]["execution_status"] == "pending"
    synthesized_status = json.loads(
        Path(result["script_status_path"]).read_text(encoding="utf-8")
    )
    assert synthesized_status["reason"] == "codex_route_script_timeout"
    assert synthesized_status["execution_diagnostics"]["timed_out"] is True
    assert synthesized_status["timeout_diagnostics"]["recovered_reports"]["writer_status"][
        "payload"
    ]["driver_phase"] == "before_writer_exec"


def test_invoke_codex_route_script_timeout_recovers_writer_output_from_rollout(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    script_path = tmp_path / "multimodal_codex_paper_route.py"
    script_path.write_text("# test script placeholder\n", encoding="utf-8")

    paper_stage_bundles_dir = project_dir / "paper_stage" / "bundles"
    paper_stage_reviews_dir = project_dir / "paper_stage" / "reviews"
    draft_dir = project_dir / "codex_route" / "draft"
    section_support_maps_dir = draft_dir / "section_support_maps"
    paper_stage_bundles_dir.mkdir(parents=True, exist_ok=True)
    paper_stage_reviews_dir.mkdir(parents=True, exist_ok=True)
    section_support_maps_dir.mkdir(parents=True, exist_ok=True)
    writer_bundle_path = paper_stage_bundles_dir / "writer_draft_bundle.json"
    writer_bundle_path.write_text(
        json.dumps(
            {
                "paper_output_path": str(project_dir / "paper_codex.md"),
                "writer_notes_output_path": str(
                    draft_dir / "paper_improvement_notes.md"
                ),
                "claim_policy_output_path": str(draft_dir / "claim_policy.json"),
                "section_tasks_output_path": str(draft_dir / "section_tasks.json"),
                "evidence_priority_map_output_path": str(
                    draft_dir / "evidence_priority_map.json"
                ),
                "sentence_manifest_output_path": str(
                    draft_dir / "sentence_manifest.json"
                ),
                "section_support_manifest_output_path": str(
                    section_support_maps_dir / "manifest.json"
                ),
                "section_support_maps_dir": str(section_support_maps_dir),
                "revision_response_output_path": str(
                    paper_stage_reviews_dir / "writer_revision_response.json"
                ),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    recovered_payload = {
        "schema_version": "paper_codex_writer_output_v2",
        "route_name": "codex_skills",
        "status": "completed",
        "summary": "Recovered from rollout.",
        "paper_output_path": "/workspace/project/package/paper_codex.md",
        "notes_output_path": "/workspace/project/package/codex_route/draft/paper_improvement_notes.md",
        "paper_markdown": (
            "# Title\n\n"
            "## Abstract\nA.\n\n"
            "## Introduction\nB.\n\n"
            "## Related Work\nC.\n\n"
            "## Methodology\nD.\n\n"
            "## Experiments\nE.\n\n"
            "## Conclusion\nF.\n"
        ),
        "improvement_notes_markdown": "- recovered\n",
        "claim_policy": [
            {
                "claim_id": "claim_core_1",
                "section_id": "experiments",
                "policy": "use",
                "rationale": "Recovered route output.",
                "supporting_evidence_ids": ["paired_metric_1"],
                "counter_evidence_ids": [],
            }
        ],
        "section_tasks": [
            {
                "section_id": section_id,
                "goal": f"Write {section_id}",
                "claim_ids": ["claim_core_1"] if section_id == "experiments" else [],
                "evidence_ids": ["paired_metric_1"] if section_id == "experiments" else [],
                "citation_intent_ids": [],
                "figure_ids": [],
                "notes": "",
            }
            for section_id in paper_route_module.SIX_SECTION_ORDER
        ],
        "updated_files": ["/workspace/project/package/paper_codex.md"],
        "evidence_sources_used": ["/workspace/project/package/paper_stage/planner/paper_plan.json"],
        "remaining_risks": [],
        "paper_ready": True,
        "revision_response": {
            "resolved_issue_ids": [],
            "remaining_issue_ids": [],
        },
    }

    def _fake_run(command, **kwargs):
        del kwargs
        workspace_reports_dir = (
            project_dir
            / "codex_route"
            / "writer_workspace"
            / "package"
            / "codex_route"
            / "reports"
        )
        session_dir = (
            workspace_reports_dir
            / "docker_codex_home"
            / "sessions"
            / "2026"
            / "05"
            / "18"
        )
        workspace_reports_dir.mkdir(parents=True, exist_ok=True)
        session_dir.mkdir(parents=True, exist_ok=True)
        status_payload = {
            "schema_version": "paper_codex_route_status_v1",
            "execution_mode": "initial_draft",
            "project_dir": str(project_dir),
            "route_inputs_path": str(project_dir / "codex_route" / "inputs" / "paper_codex_route_inputs.json"),
            "route_input_snapshot_path": str(project_dir / "codex_route" / "inputs" / "route_input_snapshot.json"),
            "output_schema_path": str(
                Path("resources/codex_schemas/paper_codex_writer_output_schema.json").resolve()
            ),
            "final_output_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_final.json"),
            "parsed_output_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_parsed.json"),
            "stdout_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_stdout.txt"),
            "events_output_path": str(project_dir / "codex_route" / "reports" / "paper_codex_route_events.jsonl"),
            "paper_output_path": str(project_dir / "paper_codex.md"),
            "driver_phase": "before_writer_exec",
            "success": False,
            "reason": "",
            "parsed_output": {},
            "cli_validation": {},
            "writer_contract": {},
        }
        (project_dir / "codex_route" / "reports").mkdir(parents=True, exist_ok=True)
        (project_dir / "codex_route" / "reports" / "paper_codex_route_status.json").write_text(
            json.dumps(status_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        rollout_path = session_dir / "rollout-test.jsonl"
        rollout_path.write_text(
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_1",
                        "type": "assistant_message",
                        "aggregated_output": json.dumps(
                            recovered_payload,
                            ensure_ascii=False,
                        ),
                    },
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        raise subprocess.TimeoutExpired(
            cmd=list(command),
            timeout=123,
            output="",
            stderr="",
        )

    monkeypatch.setattr(
        paper_route_module,
        "_materialize_writer_outputs",
        lambda **kwargs: {
            "success": True,
            "paper_output_path": str(project_dir / "paper_codex.md"),
        },
    )
    monkeypatch.setattr(
        paper_route_module,
        "_writer_output_ready_for_downstream_review",
        lambda **kwargs: True,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_resolve_codex_route_script_path",
        lambda: script_path,
    )
    monkeypatch.setattr(codex_route_module.subprocess, "run", _fake_run)

    result = codex_route_module._invoke_codex_route_script(project_dir)

    assert result["success"] is True
    assert result["reason"] == "codex_route_completed"
    assert result["parsed_output"]["summary"] == "Recovered from rollout."
    assert result["execution_diagnostics"]["recovered_after_timeout"] is True
    assert result["timeout_diagnostics"]["recovery_source_path"].endswith(
        "rollout-test.jsonl"
    )
    recovered_final = json.loads(
        (
            project_dir
            / "codex_route"
            / "reports"
            / "paper_codex_route_final.json"
        ).read_text(encoding="utf-8")
    )
    assert recovered_final["summary"] == "Recovered from rollout."
    synthesized_status = json.loads(
        (
            project_dir
            / "codex_route"
            / "reports"
            / "paper_codex_route_status.json"
        ).read_text(encoding="utf-8")
    )
    assert synthesized_status["success"] is True
    assert synthesized_status["reason"] == "codex_route_completed"
    route_status = json.loads(
        (
            project_dir / "codex_route" / "paper_route_status.json"
        ).read_text(encoding="utf-8")
    )
    assert route_status["execution"]["script_state"] == "succeeded"


def _has_repo_skip_flag(command: list[str]) -> bool:
    return any(str(item).startswith("--skip-git") for item in command)


def test_route_reviewer_subprocess_invocations_do_not_pass_repo_skip_flag(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    paths = codex_route_module._initialize_route_workspace(project_dir)
    content_script_path = tmp_path / "multimodal_codex_content_reviewer.py"
    reviewer_script_path = tmp_path / "multimodal_codex_paper_reviewer.py"
    content_script_path.write_text("# content reviewer placeholder\n", encoding="utf-8")
    reviewer_script_path.write_text("# pdf reviewer placeholder\n", encoding="utf-8")
    captured_commands: list[list[str]] = []

    class _Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(command, **kwargs):
        del kwargs
        command_list = list(command)
        captured_commands.append(command_list)
        status_path = Path(command_list[command_list.index("--status-path") + 1])
        if Path(command_list[1]).name == content_script_path.name:
            payload = {
                "success": True,
                "reason": "content_review_completed",
                "parsed_output": {"status": "completed", "review_verdict": "pass"},
                "review_contract": {
                    "success": True,
                    "review_verdict_path": str(paths["content_review_verdict_path"]),
                    "review_issue_packet_path": str(
                        paths["content_review_issue_packet_path"]
                    ),
                },
            }
        else:
            payload = {
                "success": True,
                "reason": "codex_reviewer_completed",
                "parsed_output": {"status": "completed", "review_verdict": "pass"},
                "reviewer_contract": {
                    "success": True,
                    "review_verdict_path": str(paths["review_verdict_path"]),
                    "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                },
            }
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return _Completed()

    monkeypatch.setattr(
        codex_route_module,
        "_resolve_codex_content_reviewer_script_path",
        lambda: content_script_path,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_resolve_codex_reviewer_script_path",
        lambda: reviewer_script_path,
    )
    monkeypatch.setattr(codex_route_module.subprocess, "run", _fake_run)

    content_result = codex_route_module._invoke_codex_content_reviewer_script(
        project_dir,
        paths=paths,
    )
    reviewer_result = codex_route_module._invoke_codex_reviewer_script(
        project_dir,
        paths=paths,
    )

    assert content_result["success"] is True
    assert reviewer_result["success"] is True
    assert len(captured_commands) == 2
    assert all(not _has_repo_skip_flag(command) for command in captured_commands)
    assert (
        captured_commands[0][captured_commands[0].index("--execution-backend") + 1]
        == "docker"
    )
    assert (
        captured_commands[1][captured_commands[1].index("--execution-backend") + 1]
        == "docker"
    )


def test_prepare_and_run_multimodal_pdf_via_codex_route_advances_past_trusted_dir_checks(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    _write_minimal_content_review_inputs(project_dir)
    enhanced_paper_path = project_dir / "paper_codex.md"
    content_script_path = tmp_path / "multimodal_codex_content_reviewer.py"
    reviewer_script_path = tmp_path / "multimodal_codex_paper_reviewer.py"
    content_script_path.write_text("# content reviewer placeholder\n", encoding="utf-8")
    reviewer_script_path.write_text("# pdf reviewer placeholder\n", encoding="utf-8")
    compile_inputs: list[str] = []
    captured_commands: list[list[str]] = []

    class _Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(command, **kwargs):
        del kwargs
        command_list = list(command)
        captured_commands.append(command_list)
        status_path = Path(command_list[command_list.index("--status-path") + 1])
        route_paths = codex_route_module._build_route_artifact_paths(project_dir)
        script_name = Path(command_list[1]).name

        if script_name == content_script_path.name:
            _write_content_review_success_artifacts(route_paths)
            payload = {
                "success": True,
                "reason": "content_review_completed",
                "parsed_output": {
                    "status": "completed",
                    "review_verdict": "pass",
                },
                "review_contract": {
                    "success": True,
                    "review_verdict_path": str(
                        route_paths["content_review_verdict_path"]
                    ),
                    "review_issue_packet_path": str(
                        route_paths["content_review_issue_packet_path"]
                    ),
                },
            }
        elif script_name == reviewer_script_path.name:
            _write_reviewer_success_artifacts(route_paths)
            payload = {
                "success": True,
                "reason": "codex_reviewer_completed",
                "parsed_output": {
                    "status": "completed",
                    "review_verdict": "pass",
                },
                "reviewer_contract": {
                    "success": True,
                    "review_verdict_path": str(route_paths["review_verdict_path"]),
                    "review_issue_packet_path": str(
                        route_paths["review_issue_packet_path"]
                    ),
                },
            }
        else:
            raise AssertionError(f"unexpected subprocess script: {command_list[1]}")

        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return _Completed()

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
                "script_status_path": str(
                    project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
                ),
                "route_script_path": str(
                    tmp_path / "scripts" / "multimodal_codex_paper_route.py"
                ),
                "paper_output_path": str(enhanced_paper_path),
                "success": True,
                "reason": "codex_route_completed",
            },
        )[1],
    )
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (
            compile_inputs.append(
                Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
            ),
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
        "_resolve_codex_content_reviewer_script_path",
        lambda: content_script_path,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_resolve_codex_reviewer_script_path",
        lambda: reviewer_script_path,
    )
    monkeypatch.setattr(codex_route_module.subprocess, "run", _fake_run)

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-reviewers-skip-git-check",
        experiment_results={},
        final_objective_summary={},
    )

    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    reviewer_commands = [
        command
        for command in captured_commands
        if len(command) > 1
        and Path(command[1]).name
        in {content_script_path.name, reviewer_script_path.name}
    ]

    assert result["success"] is True
    assert compile_inputs == ["# Codex Draft\n"]
    assert len(reviewer_commands) == 2
    assert all(not _has_repo_skip_flag(command) for command in reviewer_commands)
    assert result["multimodal_route_content_review_success"] is True
    assert result["multimodal_route_content_review_blocked"] is False
    assert result["multimodal_route_pdf_review_success"] is True
    assert route_status["execution"]["script_state"] == "succeeded"
    assert route_status["execution"]["content_review_state"] == "succeeded"
    assert route_status["execution"]["pdf_review_state"] == "succeeded"
    assert route_status["execution"]["content_review_reason"] == "content_review_completed"
    assert route_status["execution"]["pdf_review_reason"] == "codex_reviewer_completed"


def test_prepare_and_run_multimodal_pdf_via_codex_route_promotes_enhanced_paper(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    compile_inputs = []
    compile_preserve_flags = []

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
    _install_content_reviewer_stub(monkeypatch)

    def _fake_run_multimodal_pdf_generation(*, project_dir):
        compile_preserve_flags.append(
            bool(
                getattr(
                    codex_route_module.PaperConfig,
                    "MULTIMODAL_PRESERVE_EXISTING_MARKDOWN",
                    False,
                )
            )
        )
        compile_inputs.append(
            Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
        )
        return {
            "enabled": True,
            "success": True,
            "pdf_path": str(Path(project_dir) / "final.pdf"),
            "final_pdf_path": str(Path(project_dir) / "final.pdf"),
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
        }

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_run_multimodal_pdf_generation,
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
        lambda _project_dir, *, paths: (
            _write_reviewer_success_artifacts(paths),
            {
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "reviewer_status_path": str(paths["reviewer_status_path"]),
            },
        )[1],
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route",
        experiment_results={},
        final_objective_summary={},
    )

    assert compile_inputs == ["# Codex Draft\n"]
    assert compile_preserve_flags == [True]
    assert result["success"] is True
    assert result["paper_route_mode"] == "codex_skills"
    assert result["multimodal_route_success"] is True
    assert result["multimodal_route_compile_pipeline_success"] is True
    assert result["multimodal_route_compile_pdf_artifact_available"] is True
    assert _normalize_path_string(result["multimodal_route_status_path"]).endswith(
        "codex_route/paper_route_status.json"
    )
    assert _normalize_path_string(result["multimodal_route_script_status_path"]).endswith(
        "codex_route/reports/paper_codex_route_status.json"
    )
    assert _normalize_path_string(result["multimodal_route_workspace_dir"]).endswith(
        "codex_route"
    )
    assert _normalize_path_string(result["multimodal_route_inputs_path"]).endswith(
        "codex_route/inputs/paper_codex_route_inputs.json"
    )
    assert _normalize_path_string(
        result["multimodal_route_input_snapshot_path"]
    ).endswith("codex_route/inputs/route_input_snapshot.json")
    assert result["multimodal_enhanced_paper_path"].endswith("paper_codex.md")
    assert result["multimodal_route_compile_fallback_to_native"] is False
    assert result["multimodal_route_render_success"] is True
    assert result["multimodal_route_render_artifact_exists"] is True
    assert result["multimodal_route_content_review_success"] is True
    assert result["multimodal_route_content_review_blocked"] is False
    assert result["multimodal_route_content_review_verdict"] == "pass"
    assert result["multimodal_route_content_review_issue_count"] == 0
    assert result["multimodal_route_content_review_patch_round_count"] == 0
    assert result["multimodal_route_pdf_review_success"] is True
    assert result["multimodal_route_pdf_review_verdict"] == "pass"
    assert result["multimodal_route_pdf_review_issue_count"] == 0
    assert result["multimodal_route_review_success"] is True
    assert result["multimodal_route_published"] is True
    assert result["multimodal_route_published_with_content_review_exhausted"] is False
    assert result["multimodal_route_selected_route_result"] == "succeeded"
    assert result["multimodal_route_final_artifact_origin"] == "codex_skills"
    assert result["multimodal_route_publish_blocked_by_review"] is False
    assert result["multimodal_route_publish_blocked_by_page_budget"] is False
    assert _normalize_path_string(
        result["multimodal_route_render_manifest_path"]
    ).endswith("codex_route/render/render_manifest.json")
    assert _normalize_path_string(
        result["multimodal_route_content_review_verdict_path"]
    ).endswith("paper_stage/reviews/content_review_verdict.json")
    assert _normalize_path_string(
        result["multimodal_route_pdf_review_bundle_path"]
    ).endswith("paper_stage/bundles/pdf_review_bundle.json")
    assert _normalize_path_string(
        result["multimodal_route_pdf_review_verdict_path"]
    ).endswith("codex_route/reviewer/review_verdict.json")
    assert _normalize_path_string(
        result["multimodal_route_pdf_review_status_path"]
    ).endswith("codex_route/reports/paper_codex_reviewer_status.json")
    assert _normalize_path_string(
        result["multimodal_route_review_verdict_path"]
    ).endswith("codex_route/reviewer/review_verdict.json")
    assert _normalize_path_string(
        result["multimodal_route_audit_path"]
    ).endswith("codex_route/route_audit.json")
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["script_success"] is True
    assert route_status["execution"]["compile_state"] == "succeeded"
    assert route_status["execution"]["compile_pipeline_success"] is True
    assert route_status["execution"]["compile_pdf_artifact_available"] is True
    assert route_status["execution"]["content_review_state"] == "skipped"
    assert route_status["execution"]["content_review_success"] is True
    assert route_status["execution"]["content_review_patch_round_count"] == 0
    assert route_status["execution"]["render_state"] == "succeeded"
    assert route_status["execution"]["render_artifact_exists"] is True
    assert route_status["execution"]["pdf_review_state"] == "succeeded"
    assert route_status["execution"]["pdf_review_success"] is True
    assert route_status["execution"]["review_state"] == "succeeded"
    assert route_status["selected_route_result"] == "succeeded"
    assert route_status["fallback_route"] == ""
    assert route_status["fallback_result"] == "not_attempted"
    assert route_status["final_artifact_origin"] == "codex_skills"
    assert route_status["published"] is True
    assert route_status["published_with_content_review_exhausted"] is False
    assert route_status["content_review_verdict"] == "pass"
    assert route_status["content_review_blocked"] is False
    assert route_status["pdf_review_verdict"] == "pass"
    assert route_status["publish_blocked_by_review"] is False
    assert route_status["publish_blocked_by_page_budget"] is False
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["schema_version"] == "paper_route_audit_v1"
    assert route_audit["content_review"]["success"] is True
    assert route_audit["content_review"]["blocked"] is False
    assert route_audit["content_review"]["review_verdict"] == "pass"
    assert route_audit["content_review"]["reason"] == "content_review_skipped_unavailable_inputs"
    assert route_audit["pdf_review"]["success"] is True
    assert route_audit["pdf_review"]["review_verdict"] == "pass"
    assert route_audit["timeline"][3]["step"] == "pdf_review"
    assert route_audit["iterations"][0]["pdf_review"]["review_verdict"] == "pass"
    assert route_audit["final_supervisor_decision"]["decision"] == "publish_selected_route"
    assert (
        route_audit["final_supervisor_decision"][
            "published_with_content_review_exhausted"
        ]
        is False
    )
    assert route_audit["final_supervisor_decision"]["final_artifact_origin"] == "codex_skills"
    assert route_audit["iterations"][0]["render"]["compile_pipeline_success"] is True
    assert route_audit["iterations"][0]["render"]["compile_pdf_artifact_available"] is True
    assert route_audit["iterations"][0]["render"]["render_artifact_exists"] is True


def test_prepare_and_run_multimodal_pdf_via_codex_route_continues_after_current_attempt_pdf_without_pipeline_success(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: {
            "enabled": True,
            "success": False,
            "pipeline_completed_successfully": False,
            "pdf_artifact_available": True,
            "pdf_artifact_generated_in_current_run": True,
            "pdf_artifact_origin": "attempt_pdf",
            "recovered_pdf_without_pipeline_success": True,
            "pdf_path": str(Path(project_dir) / "pdf_attempts" / "paper_project.attempt_00.pdf"),
            "final_pdf_path": "",
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
            "reason": "writeup_process_nonzero_returncode",
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: {
            "success": True,
            "compile_success": False,
            "compile_pipeline_success": False,
            "compile_pdf_artifact_available": True,
            "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
            "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
            "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
            "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: (
            _write_reviewer_success_artifacts(paths),
            {
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "reviewer_status_path": str(paths["reviewer_status_path"]),
            },
        )[1],
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-recovered-pdf",
        experiment_results={},
        final_objective_summary={},
    )

    assert result["success"] is True
    assert result["reason"] == "codex_route_completed"
    assert result["multimodal_route_compile_pipeline_success"] is False
    assert result["multimodal_route_compile_pdf_artifact_available"] is True
    assert result["multimodal_route_render_success"] is True
    assert result["multimodal_route_render_artifact_exists"] is True
    assert result["multimodal_route_published"] is True
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["compile_state"] == "recovered_pdf_available"
    assert route_status["execution"]["compile_pipeline_success"] is False
    assert route_status["execution"]["compile_pdf_artifact_available"] is True
    assert route_status["execution"]["render_state"] == "succeeded"
    assert route_status["execution"]["render_artifact_exists"] is True
    assert route_status["published"] is True
    assert route_status["published_with_content_review_exhausted"] is False
    assert route_status["publish_blocked_by_review"] is False
    assert route_status["publish_blocked_by_page_budget"] is False
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "publish_selected_route"
    assert route_audit["iterations"][0]["render"]["compile_pipeline_success"] is False
    assert route_audit["iterations"][0]["render"]["compile_pdf_artifact_available"] is True


def test_prepare_and_run_multimodal_pdf_via_codex_route_cleans_up_writer_session(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")
    session_container_name = codex_route_module.build_paper_codex_session_container_name(
        project_root=project_dir,
        role="writer",
    )
    session_status_path = codex_route_module.build_paper_codex_session_status_path(
        project_root=project_dir,
        role="writer",
    )
    cleanup_calls: list[dict[str, str]] = []

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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

    def _fake_capture_route_render_artifacts(
        *,
        project_dir,
        paths,
        writeup_status,
        compile_fallback_to_native,
        selected_paper_output_path="",
        render_source_markdown_path="",
        render_source_markdown_origin="",
        compile_fallback=None,
    ):
        del render_source_markdown_origin
        render_pdf = paths["render_pdf_path"]
        render_pdf.parent.mkdir(parents=True, exist_ok=True)
        render_pdf.write_bytes(b"%PDF-1.4\n")
        paths["render_latex_dir"].mkdir(parents=True, exist_ok=True)
        (paths["render_latex_dir"] / "template.tex").write_text(
            "\\documentclass{article}\\begin{document}ok\\end{document}\n",
            encoding="utf-8",
        )
        paths["render_page_images_dir"].mkdir(parents=True, exist_ok=True)
        (paths["render_page_images_dir"] / "page_001.png").write_bytes(b"png")
        codex_route_module._write_json(
            paths["render_page_summaries_path"],
            {
                "schema_version": codex_route_module.PAGE_SUMMARIES_SCHEMA_VERSION,
                "pdf_path": str(render_pdf),
                "page_count": 1,
                "page_image_count": 1,
                "page_summary_count": 1,
            },
        )
        manifest = {
            "schema_version": codex_route_module.RENDER_MANIFEST_SCHEMA_VERSION,
            "success": True,
            "compile_success": True,
            "compile_fallback_to_native": False,
            "render_pdf_path": str(render_pdf),
            "render_latex_dir": str(paths["render_latex_dir"]),
            "page_summaries_path": str(paths["render_page_summaries_path"]),
            "page_count": 1,
            "page_image_count": 1,
            "page_summary_count": 1,
        }
        codex_route_module._write_json(paths["render_manifest_path"], manifest)
        return manifest

    def _fake_invoke_codex_reviewer_script(_project_dir, *, paths):
        codex_route_module._write_json(
            paths["review_verdict_path"],
            {
                "schema_version": "paper_codex_review_verdict_v1",
                "review_verdict": "pass",
            },
        )
        codex_route_module._write_json(
            paths["review_issue_packet_path"],
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "issue_count": 0,
                "blocking_issue_count": 0,
                "blocking_issue_ids": [],
                "issues": [],
            },
        )
        codex_route_module._write_json(
            session_status_path,
            {
                "schema_version": "paper_codex_writer_session_v1",
                "role": "writer",
                "project_root": str(project_dir),
                "container_name": session_container_name,
                "session_status_path": str(session_status_path),
                "session_reused": True,
                "session_started": True,
                "container_running": True,
                "execution_status": "completed",
            },
        )
        return {
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
            "parsed_output": {"status": "completed", "review_verdict": "pass"},
        }

    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        _fake_capture_route_render_artifacts,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_invoke_codex_reviewer_script,
    )
    monkeypatch.setattr(
        codex_route_module,
        "cleanup_paper_codex_session_container",
        lambda **kwargs: cleanup_calls.append(dict(kwargs)),
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-cleanup",
        experiment_results={},
        final_objective_summary={},
    )

    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    session_payload = json.loads(session_status_path.read_text(encoding="utf-8"))

    assert result["success"] is True
    assert cleanup_calls[0]["container_name"] == session_container_name
    assert session_payload["cleanup_completed"] is True
    assert session_payload["container_running"] is False
    assert route_audit["writer_session_cleanup"]["cleanup_completed"] is True
    assert route_status["writer_session_cleanup"]["cleanup_completed"] is True
    assert result["multimodal_route_writer_session_cleanup"]["cleanup_completed"] is True


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_after_failed_codex_compile(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    native_text = "# Native Draft\n"
    enhanced_text = "# Codex Draft\n"
    (project_dir / "paper.md").write_text(native_text, encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text(enhanced_text, encoding="utf-8")

    compile_inputs = []
    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )

    def _fake_run_multimodal_pdf_generation(*, project_dir):
        current_text = Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
        compile_inputs.append(current_text)
        return {
            "enabled": True,
            "success": False,
            "pipeline_completed_successfully": False,
            "pdf_artifact_available": False,
            "pdf_path": "",
            "final_pdf_path": "",
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
            "reason": "compile_failed_for_enhanced_draft",
        }

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_run_multimodal_pdf_generation,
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
        lambda _project_dir, *, paths: (
            _write_reviewer_success_artifacts(paths),
            {
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "reviewer_status_path": str(paths["reviewer_status_path"]),
            },
        )[1],
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route",
        experiment_results={},
        final_objective_summary={},
    )

    assert compile_inputs == [enhanced_text]
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_compile_fallback_to_native"] is False
    assert result["multimodal_route_compile_pipeline_success"] is False
    assert result["multimodal_route_compile_pdf_artifact_available"] is False
    assert result["multimodal_route_render_success"] is False
    assert result["multimodal_route_render_artifact_exists"] is False
    assert result["multimodal_route_review_success"] is False
    assert result["multimodal_route_published"] is False
    assert result["multimodal_route_selected_route_result"] == "failed"
    assert result["multimodal_route_final_artifact_origin"] == ""
    assert result["multimodal_route_selected_paper_output_path"].endswith("paper_codex.md")
    assert result["multimodal_route_render_source_markdown_path"].endswith("paper.md")
    assert (
        result["multimodal_route_render_source_markdown_origin"]
        == "selected_route_output_promoted_to_active_markdown"
    )
    assert result["multimodal_route_compile_fallback"] == {}
    assert _normalize_path_string(
        result["multimodal_route_audit_path"]
    ).endswith("codex_route/route_audit.json")
    assert Path(project_dir / "paper.md").read_text(encoding="utf-8") == enhanced_text
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["compile_state"] == "failed"
    assert route_status["execution"]["compile_fallback_to_native"] is False
    assert route_status["execution"]["compile_pipeline_success"] is False
    assert route_status["execution"]["compile_pdf_artifact_available"] is False
    assert route_status["execution"]["compile_fallback"] == {}
    assert route_status["execution"]["render_state"] == "not_started"
    assert route_status["execution"]["render_artifact_exists"] is False
    assert route_status["execution"]["review_state"] == "not_started"
    assert route_status["selected_route_result"] == "failed"
    assert route_status["fallback_route"] == ""
    assert route_status["fallback_result"] == "not_attempted"
    assert route_status["final_artifact_origin"] == ""
    assert route_status["published"] is False
    assert route_status["artifacts"]["selected_paper_output_path"].endswith("paper_codex.md")
    assert route_status["artifacts"]["render_source_markdown_path"].endswith("paper.md")
    assert (
        route_status["artifacts"]["render_source_markdown_origin"]
        == "selected_route_output_promoted_to_active_markdown"
    )
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert route_audit["final_supervisor_decision"]["selected_route_result"] == "failed"
    assert route_audit["final_supervisor_decision"]["final_artifact_origin"] == ""
    assert route_audit["iterations"][0]["render"]["selected_paper_output_path"].endswith("paper_codex.md")
    assert route_audit["iterations"][0]["render"]["render_source_markdown_path"].endswith("paper.md")
    assert (
        route_audit["iterations"][0]["render"]["render_source_markdown_origin"]
        == "selected_route_output_promoted_to_active_markdown"
    )


def test_route_status_summary_keeps_failed_compile_review_blocked_and_withholds_publish():
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()

    paths = codex_route_module._initialize_route_workspace(project_dir)
    _write_content_review_success_artifacts(paths)
    _write_reviewer_success_artifacts(
        paths,
        verdict="revise",
        blocking_issue_ids=["issue_blocking_1"],
    )

    route_status_summary = codex_route_module._route_status_summary(
        route_result={
            "success": True,
            "reason": "codex_route_completed",
            "paper_output_path": str(project_dir / "paper_codex.md"),
        },
        compile_success=True,
        compile_pipeline_success=False,
        compile_pdf_artifact_available=True,
        compile_fallback_to_native=False,
        render_manifest={"success": True},
        reviewer_result={
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        },
        selected_paper_output_path=str(project_dir / "paper_codex.md"),
        render_source_markdown_path=str(project_dir / "paper.md"),
        render_source_markdown_origin="selected_route_output_promoted_to_active_markdown",
        compile_fallback={},
    )

    gate_results = codex_route_module._build_gate_results(
        route_paths=paths,
        compile_success=True,
        render_manifest={"success": True},
        reviewer_result={
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        },
        route_status_summary=route_status_summary,
    )
    route_audit = codex_route_module._build_route_audit(
        route_paths=paths,
        route_result={
            "success": True,
            "reason": "codex_route_completed",
            "paper_output_path": str(project_dir / "paper_codex.md"),
        },
        content_reviewer_result={
            "success": True,
            "reason": "content_review_completed",
            "review_verdict_path": str(paths["content_review_verdict_path"]),
            "review_issue_packet_path": str(paths["content_review_issue_packet_path"]),
        },
        content_review_summary={
            "review_verdict": "pass",
            "blocking_issue_ids": [],
            "blocking_issue_count": 0,
            "issue_count": 0,
        },
        content_review_blocked=False,
        content_review_exhausted=False,
        content_review_reason="content_review_completed",
        content_review_patch_round_count=0,
        compile_success=True,
        compile_fallback_to_native=False,
        render_manifest={"success": True},
        reviewer_result={
            "success": True,
            "reason": "codex_reviewer_completed",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        },
        route_status_summary=route_status_summary,
        gate_results=gate_results,
    )

    assert route_status_summary["selected_route_result"] == "review_blocked"
    assert route_status_summary["fallback_result"] == "not_attempted"
    assert route_status_summary["final_artifact_origin"] == ""
    assert route_status_summary["published"] is False
    assert route_audit["content_review"]["review_verdict"] == "pass"
    assert route_audit["content_review"]["blocked"] is False
    assert route_status_summary["compile_pipeline_success"] is False
    assert route_status_summary["compile_pdf_artifact_available"] is True
    assert route_status_summary["publish_blocked_by_review"] is True
    assert route_status_summary["publish_blocked_by_page_budget"] is False
    assert (
        route_status_summary["render_source_markdown_origin"]
        == "selected_route_output_promoted_to_active_markdown"
    )
    assert (
        route_audit["final_supervisor_decision"]["decision"]
        == "withhold_publish_review_blocked"
    )


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_initial_writer_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    native_text = "# Native Draft\n"
    (project_dir / "paper.md").write_text(native_text, encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": False,
            "reason": "codex_route_script_timeout",
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (_ for _ in ()).throw(
            AssertionError("compile should not run after initial writer failure")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("render capture should not run after initial writer failure")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: (_ for _ in ()).throw(
            AssertionError("reviewer should not run after initial writer failure")
        ),
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-writer-failure-native-fallback",
        experiment_results={},
        final_objective_summary={},
    )

    assert Path(project_dir / "paper.md").read_text(encoding="utf-8") == native_text
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["multimodal_route_success"] is False
    assert result["multimodal_route_compile_fallback_to_native"] is False
    assert result["multimodal_route_render_success"] is False
    assert result["multimodal_route_review_success"] is False
    assert result["multimodal_route_published"] is False
    assert result["multimodal_route_selected_route_result"] == "failed"
    assert result["multimodal_route_fallback_route"] == ""
    assert result["multimodal_route_fallback_result"] == "not_attempted"
    assert result["multimodal_route_final_artifact_origin"] == ""
    assert result["reason"] == "publish_gate_failed"
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["script_state"] == "timeout"
    assert route_status["execution"]["compile_state"] == "not_started"
    assert route_status["execution"]["render_state"] == "not_started"
    assert route_status["execution"]["review_state"] == "not_started"
    assert route_status["selected_route_result"] == "failed"
    assert route_status["fallback_route"] == ""
    assert route_status["fallback_result"] == "not_attempted"
    assert route_status["final_artifact_origin"] == ""
    assert route_status["published"] is False
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["timeline"][1]["status"] == "not_started"
    assert route_audit["timeline"][2]["status"] == "not_started"
    assert route_audit["gate_results"]["render_gate"]["status"] == "fail"
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert route_audit["final_supervisor_decision"]["selected_route_result"] == "failed"
    assert route_audit["final_supervisor_decision"]["final_artifact_origin"] == ""


def test_prepare_and_run_multimodal_pdf_via_codex_route_skips_cleanup_for_writer_timeout_in_debug_mode(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    session_container_name = codex_route_module.build_paper_codex_session_container_name(
        project_root=project_dir,
        role="writer",
    )
    session_status_path = codex_route_module.build_paper_codex_session_status_path(
        project_root=project_dir,
        role="writer",
    )
    session_status_path.parent.mkdir(parents=True, exist_ok=True)
    session_status_path.write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_writer_session_v1",
                "role": "writer",
                "project_root": str(project_dir),
                "container_name": session_container_name,
                "session_status_path": str(session_status_path),
                "execution_mode": "initial_draft",
                "debug_mode_enabled": True,
                "session_reused": False,
                "session_started": True,
                "container_running": True,
                "execution_status": "timeout",
                "session_container_preserved_on_timeout": True,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    cleanup_calls: list[dict[str, str]] = []

    monkeypatch.setattr(
        codex_route_module.PaperConfig,
        "MULTIMODAL_CODEX_DEBUG_MODE",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(project_dir / "paper_codex.md"),
            "success": False,
            "reason": "docker_exec_timeout",
            "status_payload": {
                "reason": "docker_exec_timeout",
                "execution_diagnostics": {
                    "timed_out": True,
                    "timeout_classification": "stream_disconnected_before_completion",
                    "last_item_id": "item_msg_1",
                    "last_item_type": "assistant_message",
                    "last_command_execution_command": "jq '.claims | length' claim_graph.json",
                },
                "timeout_diagnostics": {
                    "timed_out": True,
                    "timeout_classification": "stream_disconnected_before_completion",
                    "last_item_id": "item_msg_1",
                    "last_item_type": "assistant_message",
                    "last_command_execution_command": "jq '.claims | length' claim_graph.json",
                },
            },
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (_ for _ in ()).throw(
            AssertionError("compile should not run after writer timeout")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("render should not run after writer timeout")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: (_ for _ in ()).throw(
            AssertionError("reviewer should not run after writer timeout")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "cleanup_paper_codex_session_container",
        lambda **kwargs: cleanup_calls.append(dict(kwargs)),
    )
    monkeypatch.setattr(
        codex_route_module.CodexDockerRunner,
        "is_container_running",
        lambda self, *, container_name: True,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-debug-timeout",
        experiment_results={},
        final_objective_summary={},
    )

    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    session_payload = json.loads(session_status_path.read_text(encoding="utf-8"))

    assert result["success"] is False
    assert cleanup_calls == []
    assert result["multimodal_route_debug_mode"] is True
    assert route_status["debug_mode_enabled"] is True
    assert route_status["writer_session"]["container_name"] == session_container_name
    assert route_status["writer_session"]["container_running"] is True
    assert route_status["writer_session"]["cleanup_skipped_due_to_debug"] is True
    assert route_status["writer_session_cleanup"]["cleanup_decision"] == "skipped_debug_preserve"
    assert route_status["writer_timeout_diagnostics"]["timeout_classification"] == (
        "stream_disconnected_before_completion"
    )
    assert route_audit["debug_mode_enabled"] is True
    assert route_audit["writer_session"]["container_name"] == session_container_name
    assert route_audit["writer_session"]["container_running"] is True
    assert route_audit["writer_session_cleanup"]["cleanup_skipped_due_to_debug"] is True
    assert route_audit["writer_timeout_diagnostics"]["last_command_execution_command"] == (
        "jq '.claims | length' claim_graph.json"
    )
    assert session_payload["debug_mode_enabled"] is True
    assert session_payload["container_running"] is True
    assert session_payload["cleanup_skipped_due_to_debug"] is True
    assert session_payload["cleanup_decision"] == "skipped_debug_preserve"
    assert (
        result["multimodal_route_writer_session_cleanup"]["cleanup_skipped_due_to_debug"]
        is True
    )


def test_prepare_and_run_multimodal_pdf_via_codex_route_surfaces_recovered_timeout_diagnostics(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    recovered_timeout_diagnostics = {
        "timed_out": True,
        "timeout_classification": "route_script_subprocess_timeout",
        "subprocess_stdout_tail": "subprocess stdout tail\n",
        "subprocess_stderr_tail": "subprocess stderr tail\n",
        "recovered_reports": {
            "writer_stdout": {
                "path": str(
                    project_dir
                    / "codex_route"
                    / "writer_workspace"
                    / "package"
                    / "codex_route"
                    / "reports"
                    / "paper_codex_route_stdout.txt"
                ),
                "exists": True,
                "size_bytes": 23,
                "tail": "writer stdout artifact\n",
            },
            "writer_status": {
                "path": str(
                    project_dir
                    / "codex_route"
                    / "writer_workspace"
                    / "package"
                    / "codex_route"
                    / "reports"
                    / "paper_codex_route_status.json"
                ),
                "exists": True,
                "size_bytes": 88,
                "payload": {
                    "reason": "writer_exec_timeout",
                    "driver_phase": "before_writer_exec",
                },
                "raw_tail": "",
            },
            "writer_final": {
                "path": str(
                    project_dir
                    / "codex_route"
                    / "writer_workspace"
                    / "package"
                    / "codex_route"
                    / "reports"
                    / "paper_codex_route_final.json"
                ),
                "exists": True,
                "size_bytes": 72,
                "payload": {
                    "status": "partial",
                    "summary": "writer final artifact",
                },
                "raw_tail": "",
            },
        },
    }

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(project_dir / "paper_codex.md"),
            "success": False,
            "reason": "codex_route_script_timeout",
            "status_payload": {
                "reason": "codex_route_script_timeout",
                "execution_diagnostics": recovered_timeout_diagnostics,
                "timeout_diagnostics": recovered_timeout_diagnostics,
            },
        },
    )
    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        lambda *, project_dir: (_ for _ in ()).throw(
            AssertionError("compile should not run after writer timeout")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("render should not run after writer timeout")
        ),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: (_ for _ in ()).throw(
            AssertionError("reviewer should not run after writer timeout")
        ),
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-timeout-diagnostics",
        experiment_results={},
        final_objective_summary={},
    )

    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )

    assert result["multimodal_route_writer_timeout_diagnostics"]["recovered_reports"][
        "writer_final"
    ]["payload"]["status"] == "partial"
    assert route_status["writer_timeout_diagnostics"]["recovered_reports"]["writer_stdout"][
        "tail"
    ] == "writer stdout artifact\n"
    assert route_status["writer_timeout_diagnostics"]["recovered_reports"]["writer_status"][
        "payload"
    ]["driver_phase"] == "before_writer_exec"
    assert route_audit["writer_timeout_diagnostics"]["recovered_reports"]["writer_final"][
        "payload"
    ]["summary"] == "writer final artifact"


def test_prepare_and_run_multimodal_pdf_via_codex_route_withholds_publish_on_blocking_review(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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
    reviewer_call_count = {"count": 0}

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        _write_reviewer_success_artifacts(
            paths,
            verdict="revise",
            blocking_issue_ids=["issue_blocking_1"],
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
        _fake_reviewer,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        lambda _project_dir, *, paths, patch_manifest_path: {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        },
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-review-blocked",
        experiment_results={},
        final_objective_summary={},
    )

    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_blocked_by_review"
    assert reviewer_call_count["count"] == 3
    assert result["multimodal_route_review_success"] is True
    assert result["multimodal_route_published"] is False
    assert result["multimodal_route_selected_route_result"] == "review_blocked"
    assert result["multimodal_route_final_artifact_origin"] == ""
    assert result["multimodal_route_publish_blocked_by_review"] is True
    assert result["multimodal_route_publish_blocked_by_page_budget"] is False
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["published"] is False
    assert route_status["review_verdict"] == "revise"
    assert route_status["selected_route_result"] == "review_blocked"
    assert route_status["publish_blocked_by_review"] is True
    assert route_status["publish_blocked_by_page_budget"] is False
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["gate_results"]["review_gate"]["status"] == "fail"
    assert (
        route_audit["final_supervisor_decision"]["decision"]
        == "withhold_publish_review_blocked"
    )
    assert len(route_audit["patch_rounds"]) == 2
    assert route_audit["patch_rounds"][0]["execution_state"] == "applied"
    assert route_audit["patch_rounds"][1]["execution_state"] == "applied"
    assert route_audit["patch_rounds"][0]["trigger_issue_ids"] == ["issue_blocking_1"]
    assert route_audit["patch_rounds"][1]["trigger_issue_ids"] == ["issue_blocking_1"]
    assert _normalize_path_string(
        route_audit["patch_rounds"][0]["patch_manifest_path"]
    ).endswith("codex_route/patch_manifests/patch_round_001.json")
    assert _normalize_path_string(
        route_audit["patch_rounds"][1]["patch_manifest_path"]
    ).endswith("codex_route/patch_manifests/patch_round_002.json")


def test_prepare_and_run_multimodal_pdf_via_codex_route_executes_patch_round_and_rereview(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    def _seed_route_sidecars(*, patched: bool) -> None:
        draft_dir = project_dir / "codex_route" / "draft"
        support_dir = draft_dir / "section_support_maps"
        support_dir.mkdir(parents=True, exist_ok=True)
        suffix = "patched" if patched else "initial"
        (draft_dir / "claim_policy.json").write_text(
            json.dumps({"mode": suffix}, ensure_ascii=False),
            encoding="utf-8",
        )
        (draft_dir / "section_tasks.json").write_text(
            json.dumps({"mode": suffix}, ensure_ascii=False),
            encoding="utf-8",
        )
        (draft_dir / "evidence_priority_map.json").write_text(
            json.dumps({"mode": suffix}, ensure_ascii=False),
            encoding="utf-8",
        )
        (draft_dir / "sentence_manifest.json").write_text(
            json.dumps({"mode": suffix, "sentence_count": 2 if patched else 1}, ensure_ascii=False),
            encoding="utf-8",
        )
        (support_dir / "manifest.json").write_text(
            json.dumps({"mode": suffix}, ensure_ascii=False),
            encoding="utf-8",
        )
        (support_dir / "experiments.json").write_text(
            json.dumps({"mode": suffix}, ensure_ascii=False),
            encoding="utf-8",
        )

    compile_inputs = []
    compile_preserve_flags = []
    reviewer_call_count = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )

    def _fake_initial_route(_project_dir):
        _seed_route_sidecars(patched=False)
        return {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        _fake_initial_route,
    )
    _install_content_reviewer_stub(monkeypatch)

    def _fake_run_multimodal_pdf_generation(*, project_dir):
        compile_preserve_flags.append(
            bool(
                getattr(
                    codex_route_module.PaperConfig,
                    "MULTIMODAL_PRESERVE_EXISTING_MARKDOWN",
                    False,
                )
            )
        )
        current_text = Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
        compile_inputs.append(current_text)
        return {
            "enabled": True,
            "success": True,
            "pdf_path": str(Path(project_dir) / f"final_{len(compile_inputs)}.pdf"),
            "final_pdf_path": str(Path(project_dir) / f"final_{len(compile_inputs)}.pdf"),
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
        }

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_run_multimodal_pdf_generation,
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

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        if reviewer_call_count["count"] == 1:
            _write_reviewer_success_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=["issue_blocking_1"],
            )
        else:
            _write_reviewer_success_artifacts(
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
        _fake_reviewer,
    )

    def _fake_patch_round(_project_dir, *, paths, patch_manifest_path):
        enhanced_paper_path.write_text("# Patched Codex Draft\n", encoding="utf-8")
        _seed_route_sidecars(patched=True)
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        _fake_patch_round,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-patch-round",
        experiment_results={},
        final_objective_summary={},
    )

    assert compile_inputs == ["# Codex Draft\n", "# Patched Codex Draft\n"]
    assert compile_preserve_flags == [True, True]
    assert reviewer_call_count["count"] == 2
    assert result["success"] is True
    assert result["multimodal_route_published"] is True
    assert result["multimodal_route_selected_route_result"] == "succeeded"
    assert result["multimodal_route_final_artifact_origin"] == "codex_skills"

    patch_manifest_path = (
        project_dir / "codex_route" / "patch_manifests" / "patch_round_001.json"
    )
    patch_manifest = json.loads(patch_manifest_path.read_text(encoding="utf-8"))
    assert patch_manifest["execution_state"] == "applied"
    assert patch_manifest["after_hashes"]
    assert patch_manifest["support_maps_regenerated"] is True
    assert patch_manifest["writer_status"]["success"] is True
    assert patch_manifest["render_status"]["compile_success"] is True
    assert patch_manifest["reviewer_status"]["review_verdict"] == "pass"

    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "publish_selected_route"
    assert len(route_audit["patch_rounds"]) == 1
    assert route_audit["patch_rounds"][0]["execution_state"] == "applied"
    assert route_audit["patch_rounds"][0]["writer_success"] is True
    assert route_audit["patch_rounds"][0]["review_verdict"] == "pass"


def test_prepare_and_run_multimodal_pdf_via_codex_route_continues_to_second_patch_round_before_publish(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    def _seed_route_sidecars(*, label: str) -> None:
        draft_dir = project_dir / "codex_route" / "draft"
        support_dir = draft_dir / "section_support_maps"
        support_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"mode": label}, ensure_ascii=False)
        for filename in (
            "claim_policy.json",
            "section_tasks.json",
            "evidence_priority_map.json",
            "sentence_manifest.json",
        ):
            (draft_dir / filename).write_text(payload, encoding="utf-8")
        (support_dir / "manifest.json").write_text(payload, encoding="utf-8")
        (support_dir / "experiments.json").write_text(payload, encoding="utf-8")

    compile_inputs = []
    reviewer_call_count = {"count": 0}
    patch_round_count = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )

    def _fake_initial_route(_project_dir):
        _seed_route_sidecars(label="initial")
        return {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        _fake_initial_route,
    )
    _install_content_reviewer_stub(monkeypatch)

    def _fake_run_multimodal_pdf_generation(*, project_dir):
        current_text = Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
        compile_inputs.append(current_text)
        return {
            "enabled": True,
            "success": True,
            "pdf_path": str(Path(project_dir) / f"final_{len(compile_inputs)}.pdf"),
            "final_pdf_path": str(Path(project_dir) / f"final_{len(compile_inputs)}.pdf"),
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
        }

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_run_multimodal_pdf_generation,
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

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        if reviewer_call_count["count"] < 3:
            _write_reviewer_success_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=["issue_blocking_1"],
            )
        else:
            _write_reviewer_success_artifacts(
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
        _fake_reviewer,
    )

    def _fake_patch_round(_project_dir, *, paths, patch_manifest_path):
        patch_round_count["count"] += 1
        label = f"patched_{patch_round_count['count']}"
        enhanced_paper_path.write_text(f"# {label}\n", encoding="utf-8")
        _seed_route_sidecars(label=label)
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir
                / "codex_route"
                / "reports"
                / f"paper_codex_patch_round_{patch_round_count['count']:03d}_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        _fake_patch_round,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-two-patch-rounds",
        experiment_results={},
        final_objective_summary={},
    )

    assert patch_round_count["count"] == 2
    assert reviewer_call_count["count"] == 3
    assert compile_inputs == ["# Codex Draft\n", "# patched_1\n", "# patched_2\n"]
    assert result["success"] is True
    assert result["multimodal_route_published"] is True
    assert result["multimodal_route_selected_route_result"] == "succeeded"
    assert result["multimodal_route_final_artifact_origin"] == "codex_skills"

    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(route_audit["patch_rounds"]) == 2
    assert route_audit["patch_rounds"][0]["execution_state"] == "applied"
    assert route_audit["patch_rounds"][0]["review_verdict"] == "revise"
    assert route_audit["patch_rounds"][1]["execution_state"] == "applied"
    assert route_audit["patch_rounds"][1]["review_verdict"] == "pass"


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_patch_round_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        lambda _project_dir, *, paths: (
            _write_reviewer_success_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=["issue_blocking_1"],
            ),
            {
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "reviewer_status_path": str(paths["reviewer_status_path"]),
            },
        )[1],
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        lambda _project_dir, *, paths, patch_manifest_path: {
            "success": False,
            "reason": "codex_patch_round_timeout",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        },
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-patch-round-fail-closed",
        experiment_results={},
        final_objective_summary={},
    )

    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_published"] is False
    assert result["multimodal_route_selected_route_result"] == "failed"
    assert result["multimodal_route_final_artifact_origin"] == ""
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert len(route_audit["patch_rounds"]) == 1
    assert route_audit["patch_rounds"][0]["execution_state"] == "failed"
    assert route_audit["patch_rounds"][0]["writer_success"] is False
    patch_manifest = json.loads(
        (
            project_dir / "codex_route" / "patch_manifests" / "patch_round_001.json"
        ).read_text(encoding="utf-8")
    )
    assert patch_manifest["status_reason"] == "codex_patch_round_timeout"
    assert patch_manifest["writer_status"]["success"] is False
    assert patch_manifest["render_status"]["compile_success"] is False


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_patch_round_compile_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    compile_inputs = []

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )

    def _fake_run_multimodal_pdf_generation(*, project_dir):
        current_text = Path(project_dir).joinpath("paper.md").read_text(encoding="utf-8")
        compile_inputs.append(current_text)
        if current_text == "# Patched Codex Draft\n":
            return {
                "enabled": True,
                "success": False,
                "pdf_path": "",
                "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
                "reason": "compile_failed_for_patch_round",
            }
        return {
            "enabled": True,
            "success": True,
            "pdf_path": str(Path(project_dir) / "final.pdf"),
            "final_pdf_path": str(Path(project_dir) / "final.pdf"),
            "status_path": str(Path(project_dir) / "multimodal_pdf_status.json"),
        }

    monkeypatch.setattr(
        codex_route_module,
        "run_multimodal_pdf_generation",
        _fake_run_multimodal_pdf_generation,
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
        lambda _project_dir, *, paths: (
            _write_reviewer_success_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=["issue_blocking_1"],
            ),
            {
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "reviewer_status_path": str(paths["reviewer_status_path"]),
            },
        )[1],
    )

    def _fake_patch_round(_project_dir, *, paths, patch_manifest_path):
        enhanced_paper_path.write_text("# Patched Codex Draft\n", encoding="utf-8")
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
            ),
            "paper_output_path": str(enhanced_paper_path),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        _fake_patch_round,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-patch-round-compile-fail",
        experiment_results={},
        final_objective_summary={},
    )

    assert compile_inputs == ["# Codex Draft\n", "# Patched Codex Draft\n"]
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_selected_route_result"] == "failed"
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert len(route_audit["patch_rounds"]) == 1
    assert route_audit["patch_rounds"][0]["execution_state"] == "failed"
    patch_manifest = json.loads(
        (
            project_dir / "codex_route" / "patch_manifests" / "patch_round_001.json"
        ).read_text(encoding="utf-8")
    )
    assert patch_manifest["status_reason"] == "compile_failed_for_patch_round"
    assert patch_manifest["writer_status"]["success"] is True
    assert patch_manifest["render_status"]["compile_success"] is False


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_initial_render_capture_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    reviewer_call_count = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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
            "success": False,
            "render_pdf_path": "",
            "render_latex_dir": "",
            "page_images_dir": "",
            "page_summaries_path": "",
        },
    )

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        return {
            "success": False,
            "reason": "reviewer_should_not_run_after_render_failure",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_reviewer,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-initial-render-fail-closed",
        experiment_results={},
        final_objective_summary={},
    )

    assert reviewer_call_count["count"] == 0
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_render_success"] is False
    assert result["multimodal_route_review_success"] is False
    assert result["multimodal_route_selected_route_result"] == "failed"
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["render_state"] == "failed"
    assert route_status["execution"]["review_state"] == "not_started"
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["gate_results"]["render_gate"]["status"] == "fail"
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert route_audit["patch_rounds"] == []


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_initial_reviewer_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    reviewer_call_count = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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
    reviewer_dir = project_dir / "codex_route" / "reviewer"
    reviewer_dir.mkdir(parents=True, exist_ok=True)
    (reviewer_dir / "review_verdict.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_verdict_v1",
                "route_name": "codex_skills",
                "review_verdict": "revise",
                "summary": "Stale reviewer output should be ignored after execution failure.",
                "issue_count": 0,
                "blocking_issue_count": 0,
                "blocking_issue_ids": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (reviewer_dir / "review_issue_packet.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_codex_review_issue_packet_v1",
                "route_name": "codex_skills",
                "review_verdict": "revise",
                "summary": "Stale reviewer output should be ignored after execution failure.",
                "issue_count": 0,
                "blocking_issue_count": 0,
                "blocking_issue_ids": [],
                "inspected_artifacts": [],
                "remaining_risks": [],
                "issues": [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        return {
            "success": False,
            "reason": "codex_reviewer_script_timeout",
            "parsed_output": {"status": "failed", "review_verdict": "revise"},
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_reviewer,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-initial-reviewer-fail-closed",
        experiment_results={},
        final_objective_summary={},
    )

    assert reviewer_call_count["count"] == 1
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_render_success"] is True
    assert result["multimodal_route_review_success"] is False
    assert result["multimodal_route_selected_route_result"] == "failed"
    route_status = json.loads(
        (project_dir / "codex_route" / "paper_route_status.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_status["execution"]["render_state"] == "succeeded"
    assert route_status["execution"]["review_state"] == "failed"
    assert route_status["review_verdict"] == ""
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["gate_results"]["review_gate"]["status"] == "fail"
    assert route_audit["gate_results"]["review_gate"]["checks"]["review_verdict"] == ""
    assert (
        route_audit["gate_results"]["review_gate"]["checks"]["reviewer_output_status"]
        == "failed"
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert route_audit["patch_rounds"] == []


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_patch_round_render_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    reviewer_call_count = {"count": 0}
    render_call_count = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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

    def _fake_render_capture(**kwargs):
        render_call_count["count"] += 1
        if render_call_count["count"] == 1:
            return {
                "success": True,
                "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
                "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
                "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
                "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
            }
        return {
            "success": False,
            "render_pdf_path": "",
            "render_latex_dir": "",
            "page_images_dir": "",
            "page_summaries_path": "",
        }

    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        _fake_render_capture,
    )

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        _write_reviewer_success_artifacts(
            paths,
            verdict="revise",
            blocking_issue_ids=["issue_blocking_1"],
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
        _fake_reviewer,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        lambda _project_dir, *, paths, patch_manifest_path: (
            enhanced_paper_path.write_text("# Patched Codex Draft\n", encoding="utf-8"),
            {
                "success": True,
                "reason": "codex_patch_round_completed",
                "patch_manifest_path": str(patch_manifest_path),
                "patch_status_path": str(
                    project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
                ),
                "paper_output_path": str(enhanced_paper_path),
            },
        )[1],
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-patch-round-render-fail-closed",
        experiment_results={},
        final_objective_summary={},
    )

    assert reviewer_call_count["count"] == 1
    assert render_call_count["count"] == 2
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_selected_route_result"] == "failed"
    assert result["multimodal_route_render_success"] is False
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert len(route_audit["patch_rounds"]) == 1
    assert route_audit["patch_rounds"][0]["execution_state"] == "failed"
    assert route_audit["patch_rounds"][0]["render_success"] is False
    patch_manifest = json.loads(
        (
            project_dir / "codex_route" / "patch_manifests" / "patch_round_001.json"
        ).read_text(encoding="utf-8")
    )
    assert patch_manifest["status_reason"] == "patch_round_render_failed"
    assert patch_manifest["writer_status"]["success"] is True
    assert patch_manifest["render_status"]["compile_success"] is True
    assert patch_manifest["render_status"]["render_success"] is False


def test_prepare_and_run_multimodal_pdf_via_codex_route_fail_closes_when_patch_round_reviewer_fails(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    enhanced_paper_path.write_text("# Codex Draft\n", encoding="utf-8")

    reviewer_call_count = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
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

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_call_count["count"] += 1
        if reviewer_call_count["count"] == 1:
            _write_reviewer_success_artifacts(
                paths,
                verdict="revise",
                blocking_issue_ids=["issue_blocking_1"],
            )
            return {
                "success": True,
                "reason": "codex_reviewer_completed",
                "review_verdict_path": str(paths["review_verdict_path"]),
                "review_issue_packet_path": str(paths["review_issue_packet_path"]),
                "reviewer_status_path": str(paths["reviewer_status_path"]),
            }
        return {
            "success": False,
            "reason": "codex_reviewer_script_timeout",
            "review_verdict_path": str(paths["review_verdict_path"]),
            "review_issue_packet_path": str(paths["review_issue_packet_path"]),
            "reviewer_status_path": str(paths["reviewer_status_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_reviewer_script",
        _fake_reviewer,
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        lambda _project_dir, *, paths, patch_manifest_path: (
            enhanced_paper_path.write_text("# Patched Codex Draft\n", encoding="utf-8"),
            {
                "success": True,
                "reason": "codex_patch_round_completed",
                "patch_manifest_path": str(patch_manifest_path),
                "patch_status_path": str(
                    project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
                ),
                "paper_output_path": str(enhanced_paper_path),
            },
        )[1],
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-patch-round-reviewer-fail-closed",
        experiment_results={},
        final_objective_summary={},
    )

    assert reviewer_call_count["count"] == 2
    assert result["success"] is False
    assert result["pdf_path"] == ""
    assert result["reason"] == "publish_gate_failed"
    assert result["multimodal_route_review_success"] is False
    assert result["multimodal_route_selected_route_result"] == "failed"
    route_audit = json.loads(
        (project_dir / "codex_route" / "route_audit.json").read_text(
            encoding="utf-8"
        )
    )
    assert route_audit["final_supervisor_decision"]["decision"] == "fail_closed"
    assert len(route_audit["patch_rounds"]) == 1
    assert route_audit["patch_rounds"][0]["execution_state"] == "failed"
    assert route_audit["patch_rounds"][0]["render_success"] is True
    assert route_audit["patch_rounds"][0]["reviewer_success"] is False
    patch_manifest = json.loads(
        (
            project_dir / "codex_route" / "patch_manifests" / "patch_round_001.json"
        ).read_text(encoding="utf-8")
    )
    assert patch_manifest["status_reason"] == "codex_reviewer_script_timeout"
    assert patch_manifest["writer_status"]["success"] is True
    assert patch_manifest["render_status"]["render_success"] is True
    assert patch_manifest["reviewer_status"]["success"] is False


def test_prepare_and_run_multimodal_pdf_via_codex_route_uses_deterministic_layout_patch_rounds(
    monkeypatch,
):
    tmp_path = _make_workspace_tmp_dir()
    project_dir = tmp_path / "paper_project"
    project_dir.mkdir()
    (project_dir / "writeup_inputs").mkdir()
    (project_dir / "paper.md").write_text("# Native Draft\n", encoding="utf-8")
    enhanced_paper_path = project_dir / "paper_codex.md"
    _write_minimal_content_review_inputs(project_dir)
    enhanced_paper_path.write_text("# Stable Codex Draft\n", encoding="utf-8")

    compile_inputs: list[str] = []
    patch_writer_calls = {"count": 0}
    render_round = {"count": 0}
    reviewer_round = {"count": 0}

    monkeypatch.setattr(
        codex_route_module,
        "prepare_multimodal_project",
        lambda **kwargs: _build_project_info(project_dir),
    )
    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_route_script",
        lambda _project_dir: {
            "route_mode": "codex_skills",
            "route_status_path": str(project_dir / "codex_route" / "paper_route_status.json"),
            "script_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_route_status.json"
            ),
            "route_script_path": str(
                tmp_path / "scripts" / "multimodal_codex_paper_route.py"
            ),
            "paper_output_path": str(enhanced_paper_path),
            "success": True,
            "reason": "codex_route_completed",
        },
    )
    _install_content_reviewer_stub(monkeypatch, verdict="pass", blocking_issue_ids=[])

    def _fake_patch_writer(_project_dir, *, paths, patch_manifest_path):
        del _project_dir
        patch_writer_calls["count"] += 1
        Path(paths["enhanced_paper_path"]).write_text(
            "# Expanded Codex Draft\n",
            encoding="utf-8",
        )
        return {
            "success": True,
            "reason": "codex_patch_round_completed",
            "patch_manifest_path": str(patch_manifest_path),
            "patch_status_path": str(
                project_dir / "codex_route" / "reports" / "paper_codex_patch_round_001_status.json"
            ),
            "paper_output_path": str(paths["enhanced_paper_path"]),
        }

    monkeypatch.setattr(
        codex_route_module,
        "_invoke_codex_patch_round",
        _fake_patch_writer,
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

    def _fake_render_capture(**kwargs):
        render_round["count"] += 1
        base_payload = {
            "success": True,
            "render_pdf_path": str(project_dir / "codex_route" / "render" / "paper_codex_route.pdf"),
            "render_latex_dir": str(project_dir / "codex_route" / "render" / "latex"),
            "page_images_dir": str(project_dir / "codex_route" / "render" / "page_images"),
            "page_summaries_path": str(project_dir / "codex_route" / "render" / "page_summaries.json"),
            "expected_main_page_count": 8,
            "main_page_policy": "exact",
        }
        if render_round["count"] == 1:
            return {
                **base_payload,
                "page_count": 7,
                "main_page_count_estimate": 4,
                "appendix_start_page_estimate": 5,
                "page_target_mismatch": True,
            }
        return {
            **base_payload,
            "page_count": 11,
            "main_page_count_estimate": 8,
            "appendix_start_page_estimate": 9,
            "page_target_mismatch": False,
        }

    monkeypatch.setattr(
        codex_route_module,
        "_capture_route_render_artifacts",
        _fake_render_capture,
    )

    def _fake_reviewer(_project_dir, *, paths):
        reviewer_round["count"] += 1
        if reviewer_round["count"] == 1:
            _write_layout_review_artifacts(
                paths,
                issues=[
                    {
                        "issue_id": "pdf-page-budget-main-underflow",
                        "status": "open",
                        "severity": "blocking",
                        "category": "layout",
                        "title": "Main text ends after 4 pages instead of the required exact 8",
                        "detail": "The rendered PDF misses the main-page budget by 4 pages.",
                        "required_action": "layout_patch",
                        "section_id": "main_text",
                        "sentence_ids": [],
                        "page_numbers": [4, 5],
                        "claim_ids": [],
                        "evidence_ids": [],
                        "figure_ids": [],
                        "citation_ids": [],
                        "verification_result": "pending",
                    }
                ],
                blocking_issue_ids=["pdf-page-budget-main-underflow"],
                page_budget={
                    "constraint": "hard",
                    "policy": "exact",
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 4,
                    "page_budget_mismatch": True,
                },
            )
        elif reviewer_round["count"] == 2:
            _write_layout_review_artifacts(
                paths,
                issues=[
                    {
                        "issue_id": "layout_main_results_visuals_undersized",
                        "status": "open",
                        "severity": "major",
                        "category": "layout",
                        "title": "Main-result visuals remain undersized for the forced 8-page layout",
                        "detail": "The main-result figure sequence should fill pages 5-7 more intentionally.",
                        "required_action": "layout_patch",
                        "section_id": "main_text",
                        "sentence_ids": [],
                        "page_numbers": [5, 6, 7],
                        "claim_ids": [],
                        "evidence_ids": [],
                        "figure_ids": ["main_tm_delta_comparison", "main_result_table"],
                        "citation_ids": [],
                        "verification_result": "pending",
                    },
                    {
                        "issue_id": "appendix-heading-orphaned-final-page",
                        "status": "open",
                        "severity": "major",
                        "category": "appendix_organization",
                        "title": "Appendix subsection heading is stranded across pages 10-11",
                        "detail": "Page 10 ends with the centered subsection heading separated from its content. The associated table begins on page 11.",
                        "required_action": "layout_patch",
                        "section_id": "appendix",
                        "sentence_ids": [],
                        "page_numbers": [10, 11],
                        "claim_ids": [],
                        "evidence_ids": [],
                        "figure_ids": [],
                        "citation_ids": [],
                        "verification_result": "pending",
                    },
                ],
                blocking_issue_ids=[],
                page_budget={
                    "constraint": "hard",
                    "policy": "exact",
                    "expected_main_page_count": 8,
                    "actual_main_page_count": 8,
                    "page_budget_mismatch": False,
                },
            )
        else:
            _write_reviewer_success_artifacts(paths, verdict="pass", blocking_issue_ids=[])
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
        _fake_reviewer,
    )

    result = codex_route_module.prepare_and_run_multimodal_pdf_via_codex_route(
        goal="goal",
        hypothesis="hypothesis",
        domain="protein_structure",
        domain_metadata={},
        experiment_id="exp-codex-route-deterministic-layout-patch",
        experiment_results={},
        final_objective_summary={},
    )

    assert patch_writer_calls["count"] == 1
    assert reviewer_round["count"] == 3
    assert compile_inputs == [
        "# Stable Codex Draft\n",
        "# Expanded Codex Draft\n",
        "# Expanded Codex Draft\n",
    ]
    assert result["success"] is True
    assert result["multimodal_route_published"] is True
    assert result["multimodal_route_selected_route_result"] == "succeeded"
    patch_one = json.loads(
        (
            project_dir / "codex_route" / "patch_manifests" / "patch_round_001.json"
        ).read_text(encoding="utf-8")
    )
    patch_two = json.loads(
        (
            project_dir / "codex_route" / "patch_manifests" / "patch_round_002.json"
        ).read_text(encoding="utf-8")
    )
    assert patch_one["writer_status"]["reason"] == "codex_patch_round_completed"
    assert patch_two["writer_status"]["reason"] == "deterministic_layout_patch_round"
    assert patch_one["render_status"]["main_page_count_estimate"] == 8
    assert patch_two["render_status"]["main_page_count_estimate"] == 8


def test_layout_only_patch_round_accepts_main_figure_caption_and_label_repairs():
    patch_manifest = {
        "trigger_issue_ids": [
            "layout_main_float_pagination",
            "layout_alt_text_captions_main_figures",
            "figure_text_mismatch_figure1_cohort_labels",
        ]
    }
    issue_packet = {
        "issues": [
            {
                "issue_id": "layout_main_float_pagination",
                "category": "layout",
                "required_action": "layout_patch",
                "section_id": "main_text",
            },
            {
                "issue_id": "layout_alt_text_captions_main_figures",
                "category": "layout",
                "required_action": "layout_patch",
                "section_id": "main_text",
            },
            {
                "issue_id": "figure_text_mismatch_figure1_cohort_labels",
                "category": "figure_text_mismatch",
                "required_action": "fix_figure_reference",
                "section_id": "experiments",
                "claim_ids": [],
                "sentence_ids": [],
                "citation_ids": [],
                "figure_ids": ["Figure 1", "Table 1"],
            },
        ],
        "page_budget": {
            "constraint": "hard",
            "policy": "exact",
            "expected_main_page_count": 8,
            "actual_main_page_count": 8,
            "page_budget_mismatch": False,
        },
    }

    assert (
        codex_route_module._is_layout_only_patch_round(
            patch_manifest=patch_manifest,
            issue_packet=issue_packet,
        )
        is True
    )
