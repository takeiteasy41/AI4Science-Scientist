from __future__ import annotations

import json
from pathlib import Path

import eval_compare_paper_routes as compare_module


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def test_build_offline_comparison_summarizes_native_and_codex_routes(tmp_path):
    native_dir = tmp_path / "native_project"
    codex_dir = tmp_path / "codex_project"
    native_dir.mkdir()
    codex_dir.mkdir()

    _write_json(
        native_dir / "multimodal_pdf_status.json",
        {
            "enabled": True,
            "success": True,
            "pdf_path": str(native_dir / "final.pdf"),
            "final_pdf_path": str(native_dir / "final.pdf"),
            "attempt_count": 1,
            "fallback_used": False,
        },
    )
    _write_json(
        native_dir / "review_issue_packet.json",
        {
            "schema_version": "paper_review_issue_packet_v1",
            "top_issues": [],
        },
    )
    _write_json(
        native_dir / "consistency_report.json",
        {
            "schema_version": "paper_consistency_report_v1",
            "issues": [],
        },
    )
    _write_json(
        native_dir / "writeup_subflow_audit.json",
        {
            "schema_version": "writeup_subflow_audit_v1",
            "run_summary": {
                "final_pdf_published": True,
                "failure_reason": "",
            },
        },
    )
    _write_json(
        native_dir / "multimodal_project_manifest.json",
        {
            "schema_version": "multimodal_project_manifest_v1",
        },
    )

    _write_json(
        codex_dir / "codex_route" / "paper_route_status.json",
        {
            "schema_version": "paper_route_status_v2",
            "published": True,
            "selected_route_result": "succeeded",
            "fallback_route": "",
            "fallback_result": "not_attempted",
            "final_artifact_origin": "codex_skills",
            "review_verdict": "pass",
            "execution": {
                "reason": "",
            },
        },
    )
    _write_json(
        codex_dir / "codex_route" / "route_audit.json",
        {
            "schema_version": "paper_route_audit_v1",
            "patch_rounds": [
                {
                    "patch_round_index": 1,
                    "execution_state": "applied",
                }
            ],
            "final_supervisor_decision": {
                "decision": "publish_selected_route",
            },
        },
    )
    _write_json(
        codex_dir / "codex_route" / "render" / "render_manifest.json",
        {
            "schema_version": "paper_codex_route_render_manifest_v1",
            "page_count": 8,
        },
    )
    _write_json(
        codex_dir / "codex_route" / "reviewer" / "review_issue_packet.json",
        {
            "schema_version": "paper_codex_review_issue_packet_v1",
            "blocking_issue_count": 0,
            "issues": [],
        },
    )
    _write_json(
        codex_dir / "codex_route" / "reviewer" / "review_verdict.json",
        {
            "schema_version": "paper_codex_review_verdict_v1",
            "review_verdict": "pass",
        },
    )

    report = compare_module.build_offline_comparison(
        native_project_dir=native_dir,
        codex_project_dir=codex_dir,
    )

    assert report["schema_version"] == "paper_route_offline_comparison_v1"
    assert report["comparison"]["publication_outcome"] == "both_published"
    assert report["comparison"]["blocking_issue_count_delta_codex_minus_native"] == 0
    assert report["native"]["published"] is True
    assert report["native"]["attempt_count"] == 1
    assert report["codex_skills"]["published"] is True
    assert report["codex_skills"]["patch_round_count"] == 1
    assert report["codex_skills"]["final_supervisor_decision"] == "publish_selected_route"
    assert report["codex_skills"]["render_page_count"] == 8


def test_main_writes_output_report(tmp_path, capsys):
    native_dir = tmp_path / "native_project"
    codex_dir = tmp_path / "codex_project"
    output_path = tmp_path / "reports" / "comparison.json"
    native_dir.mkdir()
    codex_dir.mkdir()

    _write_json(
        native_dir / "multimodal_pdf_status.json",
        {
            "enabled": True,
            "success": False,
            "pdf_path": "",
            "attempt_count": 2,
            "reason": "native_compile_failed",
        },
    )
    _write_json(native_dir / "review_issue_packet.json", {"top_issues": [{}]})
    _write_json(native_dir / "consistency_report.json", {"issues": [{}]})
    _write_json(
        native_dir / "writeup_subflow_audit.json",
        {
            "run_summary": {
                "final_pdf_published": False,
                "failure_reason": "native_compile_failed",
            }
        },
    )
    _write_json(native_dir / "multimodal_project_manifest.json", {})

    _write_json(
        codex_dir / "codex_route" / "paper_route_status.json",
        {
            "published": False,
            "selected_route_result": "failed",
            "fallback_route": "native",
            "fallback_result": "failed",
            "final_artifact_origin": "",
            "review_verdict": "revise",
            "execution": {
                "reason": "publish_gate_failed",
            },
        },
    )
    _write_json(
        codex_dir / "codex_route" / "route_audit.json",
        {
            "patch_rounds": [],
            "final_supervisor_decision": {
                "decision": "fail_closed",
            },
        },
    )
    _write_json(
        codex_dir / "codex_route" / "render" / "render_manifest.json",
        {
            "page_count": 0,
        },
    )
    _write_json(
        codex_dir / "codex_route" / "reviewer" / "review_issue_packet.json",
        {
            "blocking_issue_count": 2,
        },
    )
    _write_json(
        codex_dir / "codex_route" / "reviewer" / "review_verdict.json",
        {
            "review_verdict": "revise",
        },
    )

    exit_code = compare_module.main(
        [
            "--native-project-dir",
            str(native_dir),
            "--codex-project-dir",
            str(codex_dir),
            "--output",
            str(output_path),
            "--pretty",
        ]
    )

    assert exit_code == 0
    assert output_path.exists()
    stdout_payload = json.loads(capsys.readouterr().out)
    file_payload = json.loads(output_path.read_text(encoding="utf-8"))

    assert stdout_payload == file_payload
    assert file_payload["comparison"]["publication_outcome"] == "neither_published"
    assert file_payload["comparison"]["codex_final_supervisor_decision"] == "fail_closed"
    assert file_payload["codex_skills"]["blocking_issue_count"] == 2
