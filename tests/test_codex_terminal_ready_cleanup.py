import json
from pathlib import Path

from core.codex_terminal_ready_cleanup import (
    build_terminal_ready_cleanup_plan_for_run,
    repair_terminal_ready_run,
)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _build_terminal_ready_cleanup_fixture(tmp_path: Path) -> str:
    run_id = "demo_run__abc123"
    artifact_scope_id = "demo_scope__abc123"
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    results_root = tmp_path / "results" / artifact_scope_id

    stage_alias = {
        "stage1_basic_validation": "stage1",
        "stage2_real_dataset_validation": "stage2",
        "stage3_systematic_tuning": "stage3",
        "stage4_research_exploration": "stage4",
        "stage5_component_ablation": "stage5",
    }
    for idx, stage_name in enumerate(stage_alias, start=1):
        stage_dir = results_root / stage_alias[stage_name]
        metrics = {
            "stage_name": stage_name,
            "metrics": {
                "rmsd_mean": float(idx),
                "runtime_seconds": float(idx) / 10.0,
                "top_k_templates": 3,
                "consensus_threshold_angstrom": 2.5,
            },
        }
        run_manifest = {
            "stage_name": stage_name,
            "stage_artifact_dir": f"/workspace/project/results/{artifact_scope_id}/{stage_alias[stage_name]}",
            "canonical_artifact_paths": {},
            "code_entrypoints": [
                f"/workspace/project/results/{artifact_scope_id}/{stage_alias[stage_name]}/generated/run_{stage_alias[stage_name]}.py"
            ],
            "final_status": f"executed_{stage_alias[stage_name]}",
            "execution_context": {
                "gpu_mode": "prefer",
                "resolved_sandbox": "danger-full-access",
                "compute_backend": "cuda",
                "compute_device": "NVIDIA Test GPU",
            },
        }
        if stage_name == "stage4_research_exploration":
            run_manifest["stage_evidence"] = {
                "exploration_manifest": {"summary": "Stage 4 exploration summary."},
                "novelty_note": {
                    "summary": "Stage 4 novelty summary.",
                    "interpretation": "the extension helps on coherent template families.",
                },
                "multi_dataset_validation": [{"dataset_id": "demo::nmr"}],
            }
        if stage_name == "stage5_component_ablation":
            run_manifest["stage_evidence"] = {
                "ablation_table": [{"component": "full_model", "rmsd_mean": 5.0}],
                "component_comparison": {
                    "consensus_branch": {"summary": "branch summary"},
                    "disagreement_gate": {"summary": "gate summary"},
                },
                "controlled_fairness_check": {
                    "same_dataset": True,
                    "same_budget": True,
                    "summary": "Matched dataset and budget.",
                },
            }
        _write_json(stage_dir / "metrics.json", metrics)
        _write_json(stage_dir / "run_manifest.json", run_manifest)
        _write_json(
            stage_dir / "dataset_manifest.json",
            {
                "stage_name": stage_name,
                "data_source": {"source": "ai4s_datasets", "dataset_name": stage_alias[stage_name]},
                "is_real_data": True,
            },
        )
        _write_text(stage_dir / "report.md", f"# {stage_name}\n\nReport for {stage_name}.\n")

    _write_json(
        run_root / "shared" / "artifact_probe_latest.json",
        {"ready": True, "artifact_scope_id": artifact_scope_id, "missing": [], "invalid": []},
    )
    _write_json(
        run_root / "shared" / "artifact_validation_summary.json",
        {"ready": True, "missing": [], "invalid": [], "schema_errors": []},
    )
    _write_json(run_root / "shared" / "current_stage_context.json", {"current_stage": "stage5_component_ablation"})
    _write_json(run_root / "shared" / "input_package.json", {"current_stage": "stage5_component_ablation"})
    _write_json(run_root / "shared" / "resume_policy.json", {"resume_requested": True})

    reviewer_payload = {
        "schema_version": "codex_reviewer_output_v1",
        "stage_name": "stage5_component_ablation",
        "verdict": "pass",
        "summary": "Stage 5 implementation review passed.",
        "reasons": [],
        "blocking_issues": [],
        "required_changes": [],
        "evidence_paths": [],
        "review_attempt": 9,
        "review_limit_reached": False,
    }
    _write_json(run_root / "reviewer" / "round_09" / "output" / "parsed_output.json", reviewer_payload)
    _write_json(run_root / "reviewer" / "round_10" / "output" / "parsed_output.json", {"verdict": "revise"})

    _write_json(run_root / "executor" / "session_05" / "attempt_01" / "output" / "parsed_output.json", {"status": "completed"})
    _write_json(run_root / "executor" / "session_05" / "attempt_02" / "output" / "parsed_output.json", {"status": "failed"})

    stale_run_summary = {
        "hypothesis": "Demo terminal-ready cleanup hypothesis.",
        "experiment_id": "demo_run",
        "artifact_scope_id": artifact_scope_id,
        "final_closure": {"status": "failed", "reason": "stale_retry"},
        "stage_loop": {
            "mode": "host_auto_transition",
            "max_iterations": 12,
            "history": [
                {
                    "iteration": 1,
                    "current_stage": "stage5_component_ablation",
                    "next_stage": "completed",
                    "transition_candidate": False,
                    "host_next_action": "inspect_codex_runtime_failure",
                    "experiment_id": "demo_run",
                    "artifact_scope_id": artifact_scope_id,
                    "executor_session_index": 5,
                    "executor_attempt_index": 2,
                    "executor_session_reused": False,
                }
            ],
            "stop_reason": "terminal_stage_ready_for_completed_packaging",
            "terminal_stage_ready": True,
            "visited_stages": ["stage5_component_ablation"],
        },
        "stage_snapshot": {
            "current_stage": "stage5_component_ablation",
            "candidate_next_stage": "completed",
            "next_action": "inspect_codex_runtime_failure",
            "stage_transition_candidate": False,
        },
        "host_transition_gate": {
            "current_stage": "stage5_component_ablation",
            "candidate_next_stage": "completed",
            "next_action": "inspect_codex_runtime_failure",
            "stage_transition_candidate": False,
            "gate_status": "blocked",
            "route_reason": "technical_ready",
            "missing_required_phase_records": [
                "implementation_review",
                "artifact_validation",
                "stage_transition",
            ],
        },
        "stages": {
            "execution": {
                "run_id": run_id,
                "status": "failed",
                "runtime_status": "failed",
                "artifact_status": "pending",
                "metric_status": "validated",
                "executor_session_index": 5,
                "executor_attempt_index": 2,
                "executor_session_reused": False,
                "reviewer_round_index": 10,
                "executor_session_container_name": "codex-session-executor-demo-stage5-05",
                "artifacts": {
                    "current_stage_context_json": str(run_root / "shared" / "current_stage_context.json"),
                    "input_package_json": str(run_root / "shared" / "input_package.json"),
                    "resume_policy_json": str(run_root / "shared" / "resume_policy.json"),
                    "artifact_probe_latest_json": str(run_root / "shared" / "artifact_probe_latest.json"),
                    "artifact_validation_summary_json": str(run_root / "shared" / "artifact_validation_summary.json"),
                },
                "reviewer": {
                    "status": "failed",
                    "verdict": "",
                    "artifacts": {
                        "parsed_output_json": str(run_root / "reviewer" / "round_10" / "output" / "parsed_output.json")
                    },
                },
                "host_status": {
                    "run_id": run_id,
                    "checkpoint_experiment_id": "demo_run",
                    "artifact_scope_id": artifact_scope_id,
                    "current_stage": "stage5_component_ablation",
                    "status": "failed",
                    "runtime_status": "failed",
                    "artifact_status": "pending",
                    "artifact_probe_status": "ready",
                    "artifact_validation_status": "ready",
                    "metric_status": "validated",
                    "reviewer_status": "failed",
                    "reviewer_verdict": "",
                    "implementation_review_gate_status": "",
                    "implementation_review_verdict": "",
                    "host_next_action": "inspect_codex_runtime_failure",
                    "host_transition_gate_status": "blocked",
                },
            }
        },
    }
    _write_json(run_root / "run_summary.json", stale_run_summary)
    _write_json(
        run_root / "host_run_status.json",
        stale_run_summary["stages"]["execution"]["host_status"],
    )
    return run_id


def test_build_terminal_ready_cleanup_plan_detects_truth_repair_and_stale_attempt_dirs(
    tmp_path,
):
    run_id = _build_terminal_ready_cleanup_fixture(tmp_path)

    plan = build_terminal_ready_cleanup_plan_for_run(
        run_id,
        project_root=tmp_path,
    )

    assert plan["can_repair"] is True
    assert plan["needs_truth_repair"] is True
    assert plan["committed_reviewer_round_index"] == 9
    assert plan["committed_executor_session_index"] == 5
    assert plan["committed_executor_attempt_index"] == 1
    assert [item["name"] for item in plan["stale_executor_attempts"]] == ["session_05/attempt_02"]
    assert [item["name"] for item in plan["stale_reviewer_rounds"]] == ["round_10"]
    assert plan["inferred_prior_completed_stages"] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
    ]


def test_repair_terminal_ready_run_rewrites_host_truth_and_prunes_stale_attempts(
    tmp_path,
):
    run_id = _build_terminal_ready_cleanup_fixture(tmp_path)

    result = repair_terminal_ready_run(
        run_id,
        project_root=tmp_path,
        prune_stale_attempts=True,
    )
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    run_summary = json.loads((run_root / "run_summary.json").read_text(encoding="utf-8"))
    host_status = json.loads((run_root / "host_run_status.json").read_text(encoding="utf-8"))
    cleanup_report = json.loads(
        (run_root / "shared" / "terminal_ready_cleanup_report.json").read_text(encoding="utf-8")
    )

    assert result["applied"] is True
    assert run_summary["stage_snapshot"]["next_action"] == "return_structured_experiment_result"
    assert run_summary["host_transition_gate"]["route_reason"] == "completed_packaging_ready"
    assert run_summary["final_closure"]["schema_version"] == "paper_ready_final_closure_v1"
    assert host_status["host_next_action"] == "return_structured_experiment_result"
    assert not (run_root / "executor" / "session_05" / "attempt_02").exists()
    assert not (run_root / "reviewer" / "round_10").exists()
    assert cleanup_report["applied"] is True
    assert cleanup_report["pruned"]["executor"]
    assert cleanup_report["pruned"]["reviewer"]


def test_non_terminal_run_does_not_report_stale_attempts_from_active_history(
    tmp_path,
):
    run_id = "demo_non_terminal__abc123"
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    _write_json(
        run_root / "run_summary.json",
        {
            "artifact_scope_id": "demo_non_terminal__abc123",
            "stage_snapshot": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "revise_hypothesis_faithful_implementation",
                "stage_transition_candidate": False,
            },
            "host_transition_gate": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "revise_hypothesis_faithful_implementation",
                "stage_transition_candidate": False,
                "gate_status": "blocked",
                "missing_required_phase_records": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ],
            },
        },
    )
    _write_json(
        run_root / "host_run_status.json",
        {
            "current_stage": "stage2_real_dataset_validation",
            "host_next_action": "revise_hypothesis_faithful_implementation",
        },
    )
    _write_json(run_root / "shared" / "artifact_probe_latest.json", {"ready": False})
    _write_json(run_root / "shared" / "artifact_validation_summary.json", {"ready": False})
    _write_json(
        run_root / "reviewer" / "round_01" / "output" / "parsed_output.json",
        {"verdict": "pass"},
    )
    _write_json(
        run_root / "reviewer" / "round_02" / "output" / "parsed_output.json",
        {"verdict": "revise"},
    )
    _write_json(
        run_root / "executor" / "session_02" / "attempt_01" / "output" / "parsed_output.json",
        {"status": "completed"},
    )
    _write_json(
        run_root / "executor" / "session_02" / "attempt_02" / "output" / "parsed_output.json",
        {"status": "failed"},
    )

    plan = build_terminal_ready_cleanup_plan_for_run(
        run_id,
        project_root=tmp_path,
    )

    assert plan["can_repair"] is False
    assert plan["stale_executor_attempts"] == []
    assert plan["stale_reviewer_rounds"] == []


def test_terminal_ready_cleanup_supports_stage_centric_layout_without_legacy_executor_or_reviewer_dirs(
    tmp_path,
):
    run_id = _build_terminal_ready_cleanup_fixture(tmp_path)
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id

    stage_root = run_root / "stages" / "stage5_component_ablation"
    (stage_root / "reviewer" / "review_09" / "output").mkdir(parents=True, exist_ok=True)
    (stage_root / "reviewer" / "review_10" / "output").mkdir(parents=True, exist_ok=True)
    (stage_root / "executor" / "attempt_01" / "output").mkdir(parents=True, exist_ok=True)
    (stage_root / "executor" / "attempt_02" / "output").mkdir(parents=True, exist_ok=True)

    (stage_root / "reviewer" / "review_09" / "output" / "parsed_output.json").write_text(
        json.dumps({"verdict": "pass"}),
        encoding="utf-8",
    )
    (stage_root / "reviewer" / "review_10" / "output" / "parsed_output.json").write_text(
        json.dumps({"verdict": "revise"}),
        encoding="utf-8",
    )
    (stage_root / "executor" / "attempt_01" / "output" / "parsed_output.json").write_text(
        json.dumps({"status": "completed"}),
        encoding="utf-8",
    )
    (stage_root / "executor" / "attempt_02" / "output" / "parsed_output.json").write_text(
        json.dumps({"status": "failed"}),
        encoding="utf-8",
    )

    import shutil

    shutil.rmtree(run_root / "reviewer")
    shutil.rmtree(run_root / "executor")

    plan = build_terminal_ready_cleanup_plan_for_run(
        run_id,
        project_root=tmp_path,
    )

    assert plan["can_repair"] is True
    assert plan["committed_reviewer_round_index"] == 9
    assert plan["committed_executor_attempt_index"] == 1
    assert [item["name"] for item in plan["stale_executor_attempts"]] == ["attempt_02"]
    assert [item["name"] for item in plan["stale_reviewer_rounds"]] == ["review_10"]
