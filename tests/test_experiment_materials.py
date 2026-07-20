import json
from pathlib import Path

from core.codex_run_layout import build_codex_stage_record_path
from core.experiment_artifact_contracts import build_stage_artifact_dir
from core.experiment_final_closure import build_paper_ready_final_closure
from core.experiment_materials import (
    build_experiment_materials_handoff,
    build_final_closure_from_materials_handoff,
    build_stage_material_record,
)


def _write_stage_artifacts(tmp_path: Path, artifact_scope_id: str, stage_name: str) -> None:
    stage_dir = Path(
        build_stage_artifact_dir(stage_name, artifact_scope_id=artifact_scope_id).replace(
            "/workspace/project",
            str(tmp_path).replace("\\", "/"),
        )
    )
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "metrics.json").write_text(
        json.dumps({"accuracy": 0.91, "runtime_seconds": 12.0}),
        encoding="utf-8",
    )
    (stage_dir / "dataset_manifest.json").write_text(
        json.dumps(
            {
                "stage_name": stage_name,
                "is_real_data": True,
                "data_source": {
                    "source": "ai4s_datasets",
                    "dataset_name": f"{stage_name}_dataset",
                    "dataset_id": f"{stage_name}_dataset_v1",
                },
            }
        ),
        encoding="utf-8",
    )
    stage_evidence = {}
    if stage_name == "stage4_research_exploration":
        stage_evidence = {
            "exploration_manifest": {"variant": "residual_gate"},
            "novelty_note": {"summary": "Stage 4 refined the hypothesis."},
            "multi_dataset_validation": [{"dataset": "fold_a"}],
        }
    if stage_name == "stage5_component_ablation":
        stage_evidence = {
            "ablation_table": [{"variant": "full"}],
            "component_comparison": {"metric_name": "accuracy"},
            "controlled_fairness_check": {"same_dataset": True},
        }
    (stage_dir / "run_manifest.json").write_text(
        json.dumps(
            {
                "stage_name": stage_name,
                "code_entrypoints": [f"/workspace/project/results/{artifact_scope_id}/generated/{stage_name}.py"],
                "stage_evidence": stage_evidence,
                "execution_context": {"compute_device": "cpu"},
            }
        ),
        encoding="utf-8",
    )
    report_lines = ["# Report", "", "## Insight", "Useful exploratory insight."]
    if stage_name == "stage5_component_ablation":
        report_lines += ["", "## Interpretation", "Controlled ablation interpretation."]
    (stage_dir / "report.md").write_text("\n".join(report_lines), encoding="utf-8")


def _host_final_evidence_rows_summary(stage_name: str, rows: list[dict]) -> dict:
    promoted_row_count = sum(
        1
        for row in rows
        if row.get("promotion_status")
        in {
            "validated_diagnostic",
            "validated_appendix",
            "validated_main_candidate",
        }
    )
    rejected_row_count = sum(
        1 for row in rows if row.get("promotion_status") == "rejected_for_claim"
    )
    return {
        "schema_version": "host_final_evidence_rows_summary_v1",
        "source": "host_artifact_validation_summary",
        "stage_name": stage_name,
        "present": True,
        "ready": True,
        "promotion_ready": promoted_row_count > 0,
        "required_row_types": [],
        "missing_row_types": [],
        "promotion_blockers": [],
        "row_ids": [row["row_locator"] for row in rows],
        "row_count": len(rows),
        "promoted_row_count": promoted_row_count,
        "rejected_row_count": rejected_row_count,
        "host_claimability_tier_counts": {},
        "recommended_usage_counts": {},
        "promotion_status_counts": {},
        "rows": rows,
    }


def test_build_stage_material_record_marks_exhausted_review_as_degraded(tmp_path):
    artifact_scope_id = "exp_scope_demo"
    _write_stage_artifacts(tmp_path, artifact_scope_id, "stage3_systematic_tuning")

    record = build_stage_material_record(
        stage_name="stage3_systematic_tuning",
        entry_hypothesis="Initial hypothesis",
        hypothesis="Initial hypothesis",
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results={
            "hypothesis": "Initial hypothesis",
            "artifact_scope_id": artifact_scope_id,
            "stage_snapshot": {"current_stage": "stage3_systematic_tuning"},
            "host_transition_gate": {
                "route_reason": "transition_ready",
                "stage_transition_candidate": True,
            },
            "stages": {
                "execution": {
                    "current_stage_context": {"current_stage": "stage3_systematic_tuning"},
                    "implementation_review": {
                        "verdict": "revise",
                        "gate_status": "exhausted",
                        "review_attempt": 2,
                        "review_limit_reached": True,
                        "summary": "Still not fully hypothesis-faithful.",
                    }
                }
            },
        },
    )

    assert record["stage_name"] == "stage3_systematic_tuning"
    assert record["faithfulness_status"] == "degraded"
    assert record["review_outcome"]["gate_status"] == "exhausted"


def test_build_experiment_materials_handoff_projects_to_final_closure(tmp_path):
    artifact_scope_id = "exp_scope_demo"
    run_id = "run-demo"
    for stage_name in ("stage4_research_exploration", "stage5_component_ablation"):
        _write_stage_artifacts(tmp_path, artifact_scope_id, stage_name)

    for idx, stage_name in enumerate(
        [
            "stage1_basic_validation",
            "stage2_real_dataset_validation",
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        ],
        start=1,
    ):
        stage_record_path = build_codex_stage_record_path(
            run_id,
            stage_name,
            project_root=tmp_path,
        )
        stage_record_path.parent.mkdir(parents=True, exist_ok=True)
        stage_record_path.write_text(
            json.dumps(
                {
                    "schema_version": "stage_material_record_v1",
                    "stage_name": stage_name,
                    "entry_hypothesis": "Initial hypothesis" if idx == 1 else f"Hypothesis {idx-1}",
                    "exit_hypothesis": "Final refined hypothesis" if stage_name == "stage5_component_ablation" else f"Hypothesis {idx}",
                    "hypothesis_delta_summary": "Refined using real evidence." if idx >= 3 else "No accepted hypothesis change.",
                    "key_metrics": {"accuracy": 0.91},
                    "faithfulness_status": "degraded" if stage_name == "stage3_systematic_tuning" else "passed",
                    "canonical_artifact_paths": {},
                }
            ),
            encoding="utf-8",
        )

    handoff = build_experiment_materials_handoff(
        hypothesis="Initial hypothesis",
        experiment_id="exp-1",
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results={
            "experiment_id": "exp-1",
            "artifact_scope_id": artifact_scope_id,
            "stage_snapshot": {"current_stage": "stage5_component_ablation"},
            "stages": {
                "execution": {
                    "run_id": run_id,
                    "current_stage": "stage5_component_ablation",
                    "host_status": {
                        "reviewer_verdict": "pass",
                        "implementation_review_gate_status": "passed",
                        "host_next_action": "return_structured_experiment_result",
                    },
                }
            },
        },
    )
    final_closure = build_final_closure_from_materials_handoff(handoff)

    assert handoff["schema_version"] == "experiment_materials_handoff_v1"
    assert handoff["initial_hypothesis"]["text"] == "Initial hypothesis"
    assert handoff["final_hypothesis"]["text"] == "Final refined hypothesis"
    assert handoff["faithfulness_degradations"][0]["stage_name"] == "stage3_systematic_tuning"
    assert handoff["artifact_path_index"]["host_run"]["experiment_materials_handoff_json"].endswith(
        "experiment_materials_handoff.json"
    )
    assert handoff["artifact_path_index"]["host_run"]["materials_handoff_json"].endswith(
        "experiment_materials_handoff.json"
    )
    assert handoff["stage_summary_rows"][0]["stage_name"] == "stage1_basic_validation"
    assert handoff["stage_summary_rows"][-1]["stage_name"] == "stage5_component_ablation"
    assert handoff["parameter_rows"][0]["name"] == "stage_name"
    assert handoff["ablation_rows"][0]["ablation_name"] == "full"
    assert handoff["host_final_evidence_rows_summary"] == {}
    assert final_closure["schema_version"] == "paper_ready_final_closure_v1"
    assert final_closure["paper_facing_final_hypothesis"]["text"] == "Final refined hypothesis"
    assert final_closure["host_final_evidence_rows_summary"] == {}
    assert final_closure["paper_facing_evidence_overview"] == {}
    assert "artifact_path_index" in final_closure


def test_build_experiment_materials_handoff_prefers_latest_committed_hypothesis_across_stage_records(
    tmp_path,
):
    artifact_scope_id = "exp_scope_committed"
    run_id = "run-committed"
    for stage_name in ("stage4_research_exploration", "stage5_component_ablation"):
        _write_stage_artifacts(tmp_path, artifact_scope_id, stage_name)

    stage4_record_path = build_codex_stage_record_path(
        run_id,
        "stage4_research_exploration",
        project_root=tmp_path,
    )
    stage4_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage4_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage4_research_exploration",
                "entry_hypothesis": "Original hypothesis",
                "exit_hypothesis": "Committed refined hypothesis",
                "hypothesis_delta_summary": "Refined using broader real-data evidence.",
                "hypothesis_submission": {
                    "status": "committed",
                    "committed_hypothesis": "Committed refined hypothesis",
                },
                "carryover_manifest": {
                    "stage_transition_committed": True,
                },
                "key_metrics": {"accuracy": 0.92},
                "faithfulness_status": "passed",
                "canonical_artifact_paths": {},
            }
        ),
        encoding="utf-8",
    )

    stage5_record_path = build_codex_stage_record_path(
        run_id,
        "stage5_component_ablation",
        project_root=tmp_path,
    )
    stage5_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage5_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage5_component_ablation",
                "entry_hypothesis": "Original hypothesis",
                "exit_hypothesis": "Original hypothesis",
                "hypothesis_delta_summary": "No accepted hypothesis change.",
                "key_metrics": {"accuracy": 0.91},
                "faithfulness_status": "pending",
                "canonical_artifact_paths": {},
            }
        ),
        encoding="utf-8",
    )

    handoff = build_experiment_materials_handoff(
        hypothesis="Original hypothesis",
        experiment_id="exp-committed",
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results={
            "experiment_id": "exp-committed",
            "artifact_scope_id": artifact_scope_id,
            "stage_snapshot": {"current_stage": "stage5_component_ablation"},
            "stages": {
                "execution": {
                    "run_id": run_id,
                    "current_stage": "stage5_component_ablation",
                    "host_status": {
                        "reviewer_verdict": "revise",
                        "implementation_review_gate_status": "blocked",
                        "host_next_action": "revise_hypothesis_faithful_implementation",
                    },
                }
            },
        },
    )

    assert handoff["final_hypothesis"]["text"] == "Committed refined hypothesis"


def test_stage_material_record_and_handoff_expose_host_final_evidence_rows_summary(
    tmp_path,
):
    artifact_scope_id = "exp_scope_evidence"
    run_id = "run-evidence"
    _write_stage_artifacts(tmp_path, artifact_scope_id, "stage2_real_dataset_validation")
    _write_stage_artifacts(tmp_path, artifact_scope_id, "stage5_component_ablation")

    record = build_stage_material_record(
        stage_name="stage2_real_dataset_validation",
        entry_hypothesis="Stage 2 entry hypothesis",
        hypothesis="Stage 2 entry hypothesis",
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results={
            "artifact_scope_id": artifact_scope_id,
            "stage_snapshot": {"current_stage": "stage2_real_dataset_validation"},
            "host_transition_gate": {
                "route_reason": "transition_ready",
                "stage_transition_candidate": True,
            },
            "stages": {
                "execution": {
                    "artifact_validation": {
                        "details": {
                            "evidence_rows_json": {
                                "present": True,
                                "ready": True,
                                "promotion_ready": True,
                                "required_row_types": ["cohort_row", "paired_row"],
                                "missing_row_types": [],
                                "promotion_blockers": [],
                                "evidence_rows": [
                                    {
                                        "row_id": "stage2_paired_1",
                                        "row_type": "paired_row",
                                        "protocol_id": "stage2_protocol",
                                        "source_stage": "stage2_real_dataset_validation",
                                        "source_artifact": "/workspace/project/results/stage2/metrics.json",
                                        "dataset_id": "real_dataset",
                                        "metric_name": "rmsd_mean",
                                        "metric_value": 2.8,
                                        "target_count": 24,
                                        "seed_scope": "single_seed",
                                        "uncertainty": "not_estimated",
                                        "comparison_group_id": "main_eval",
                                        "baseline_id": "baseline_a",
                                        "variant_id": "variant_a",
                                        "fairness_note": "Matched dataset and protocol.",
                                        "host_claimability_tier": "main_text_candidate",
                                        "recommended_usage": "main",
                                        "promotion_status": "validated_main_candidate",
                                        "retain_for_diagnostics": True,
                                    }
                                ],
                            }
                        }
                    },
                    "current_stage_context": {
                        "current_stage": "stage2_real_dataset_validation",
                    },
                    "implementation_review": {
                        "verdict": "pass",
                        "gate_status": "passed",
                    },
                }
            },
        },
    )

    summary = record["host_final_evidence_rows_summary"]
    assert summary["stage_name"] == "stage2_real_dataset_validation"
    assert summary["promoted_row_count"] == 1
    assert summary["rows"][0]["row_locator"] == (
        "stage2_real_dataset_validation:stage2_paired_1"
    )
    assert summary["rows"][0]["recommended_usage"] == "main"

    stage1_record_path = build_codex_stage_record_path(
        run_id,
        "stage1_basic_validation",
        project_root=tmp_path,
    )
    stage1_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage1_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage1_basic_validation",
                "entry_hypothesis": "Initial hypothesis",
                "exit_hypothesis": "Stage 1 hypothesis",
                "hypothesis_delta_summary": "No accepted hypothesis change.",
                "key_metrics": {"accuracy": 0.80},
                "faithfulness_status": "passed",
                "canonical_artifact_paths": {},
                "host_final_evidence_rows_summary": _host_final_evidence_rows_summary(
                    "stage1_basic_validation",
                    [
                        {
                            "row_locator": "stage1_basic_validation:stage1_trial_1",
                            "row_id": "stage1_trial_1",
                            "row_type": "trial_row",
                            "source_stage": "stage1_basic_validation",
                            "metric_name": "rmsd_mean",
                            "metric_value": 1.23,
                            "host_claimability_tier": "diagnostic_only",
                            "recommended_usage": "diagnostic_only",
                            "promotion_status": "validated_diagnostic",
                            "retain_for_diagnostics": True,
                        },
                        {
                            "row_locator": "stage1_basic_validation:stage1_limitation_1",
                            "row_id": "stage1_limitation_1",
                            "row_type": "limitation_row",
                            "source_stage": "stage1_basic_validation",
                            "limitation": "Proxy-only limitation.",
                            "host_claimability_tier": "none",
                            "recommended_usage": "diagnostic_only",
                            "promotion_status": "rejected_for_claim",
                            "retain_for_diagnostics": True,
                        },
                    ],
                ),
            }
        ),
        encoding="utf-8",
    )

    stage2_record_path = build_codex_stage_record_path(
        run_id,
        "stage2_real_dataset_validation",
        project_root=tmp_path,
    )
    stage2_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage2_record_path.write_text(json.dumps(record), encoding="utf-8")

    stage5_record_path = build_codex_stage_record_path(
        run_id,
        "stage5_component_ablation",
        project_root=tmp_path,
    )
    stage5_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage5_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage5_component_ablation",
                "entry_hypothesis": "Stage 2 entry hypothesis",
                "exit_hypothesis": "Final refined hypothesis",
                "hypothesis_delta_summary": "No accepted hypothesis change.",
                "key_metrics": {"accuracy": 0.91},
                "faithfulness_status": "passed",
                "canonical_artifact_paths": {},
                "host_final_evidence_rows_summary": _host_final_evidence_rows_summary(
                    "stage5_component_ablation",
                    [
                        {
                            "row_locator": "stage5_component_ablation:stage5_ablation_1",
                            "row_id": "stage5_ablation_1",
                            "row_type": "paired_row",
                            "source_stage": "stage5_component_ablation",
                            "metric_name": "accuracy",
                            "metric_value": 0.91,
                            "host_claimability_tier": "appendix_only",
                            "recommended_usage": "appendix",
                            "promotion_status": "validated_appendix",
                            "retain_for_diagnostics": True,
                        }
                    ],
                ),
            }
        ),
        encoding="utf-8",
    )

    handoff = build_experiment_materials_handoff(
        hypothesis="Initial hypothesis",
        experiment_id="exp-evidence",
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results={
            "experiment_id": "exp-evidence",
            "artifact_scope_id": artifact_scope_id,
            "stage_snapshot": {"current_stage": "stage5_component_ablation"},
            "stages": {
                "execution": {
                    "run_id": run_id,
                    "current_stage": "stage5_component_ablation",
                    "host_status": {
                        "reviewer_verdict": "pass",
                        "implementation_review_gate_status": "passed",
                        "host_next_action": "return_structured_experiment_result",
                    },
                }
            },
        },
    )
    final_closure = build_final_closure_from_materials_handoff(handoff)

    aggregated = handoff["host_final_evidence_rows_summary"]
    assert aggregated["row_count"] == 4
    assert aggregated["promoted_row_count"] == 3
    assert aggregated["rejected_row_count"] == 1
    assert aggregated["recommended_usage_counts"]["main"] == 1
    assert aggregated["recommended_usage_counts"]["appendix"] == 1
    assert aggregated["recommended_usage_counts"]["diagnostic_only"] == 2
    assert aggregated["promoted_row_ids"] == [
        "stage1_basic_validation:stage1_trial_1",
        "stage2_real_dataset_validation:stage2_paired_1",
        "stage5_component_ablation:stage5_ablation_1",
    ]
    assert aggregated["rejected_row_ids"] == [
        "stage1_basic_validation:stage1_limitation_1"
    ]

    overview = final_closure["paper_facing_evidence_overview"]
    assert overview["main_row_ids"] == [
        "stage2_real_dataset_validation:stage2_paired_1"
    ]
    assert overview["appendix_row_ids"] == [
        "stage5_component_ablation:stage5_ablation_1"
    ]
    assert overview["diagnostic_row_ids"] == [
        "stage1_basic_validation:stage1_trial_1"
    ]
    assert overview["rejected_row_ids"] == [
        "stage1_basic_validation:stage1_limitation_1"
    ]
    assert final_closure["host_final_evidence_rows_summary"]["row_count"] == 4
    assert len(overview["usage_hints"]) == 4


def test_build_paper_ready_final_closure_aligns_with_materials_handoff_host_final_surface(
    tmp_path,
):
    artifact_scope_id = "exp_scope_legacy_align"
    run_id = "run-legacy-align"
    _write_stage_artifacts(tmp_path, artifact_scope_id, "stage2_real_dataset_validation")
    _write_stage_artifacts(tmp_path, artifact_scope_id, "stage5_component_ablation")

    stage1_record_path = build_codex_stage_record_path(
        run_id,
        "stage1_basic_validation",
        project_root=tmp_path,
    )
    stage1_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage1_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage1_basic_validation",
                "entry_hypothesis": "Initial hypothesis",
                "exit_hypothesis": "Stage 1 hypothesis",
                "hypothesis_delta_summary": "No accepted hypothesis change.",
                "key_metrics": {"accuracy": 0.80},
                "faithfulness_status": "passed",
                "canonical_artifact_paths": {},
                "host_final_evidence_rows_summary": _host_final_evidence_rows_summary(
                    "stage1_basic_validation",
                    [
                        {
                            "row_locator": "stage1_basic_validation:stage1_trial_1",
                            "row_id": "stage1_trial_1",
                            "row_type": "trial_row",
                            "source_stage": "stage1_basic_validation",
                            "metric_name": "rmsd_mean",
                            "metric_value": 1.23,
                            "host_claimability_tier": "diagnostic_only",
                            "recommended_usage": "diagnostic_only",
                            "promotion_status": "validated_diagnostic",
                            "retain_for_diagnostics": True,
                        }
                    ],
                ),
            }
        ),
        encoding="utf-8",
    )

    stage2_record_path = build_codex_stage_record_path(
        run_id,
        "stage2_real_dataset_validation",
        project_root=tmp_path,
    )
    stage2_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage2_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage2_real_dataset_validation",
                "entry_hypothesis": "Stage 2 entry hypothesis",
                "exit_hypothesis": "Stage 2 entry hypothesis",
                "hypothesis_delta_summary": "No accepted hypothesis change.",
                "key_metrics": {"accuracy": 0.89},
                "faithfulness_status": "passed",
                "canonical_artifact_paths": {},
                "host_final_evidence_rows_summary": _host_final_evidence_rows_summary(
                    "stage2_real_dataset_validation",
                    [
                        {
                            "row_locator": "stage2_real_dataset_validation:stage2_paired_1",
                            "row_id": "stage2_paired_1",
                            "row_type": "paired_row",
                            "source_stage": "stage2_real_dataset_validation",
                            "metric_name": "accuracy",
                            "metric_value": 0.89,
                            "host_claimability_tier": "main_text_candidate",
                            "recommended_usage": "main",
                            "promotion_status": "validated_main_candidate",
                            "retain_for_diagnostics": True,
                        }
                    ],
                ),
            }
        ),
        encoding="utf-8",
    )

    stage5_record_path = build_codex_stage_record_path(
        run_id,
        "stage5_component_ablation",
        project_root=tmp_path,
    )
    stage5_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage5_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage5_component_ablation",
                "entry_hypothesis": "Stage 2 entry hypothesis",
                "exit_hypothesis": "Final refined hypothesis",
                "hypothesis_delta_summary": "No accepted hypothesis change.",
                "key_metrics": {"accuracy": 0.91},
                "faithfulness_status": "passed",
                "canonical_artifact_paths": {},
                "host_final_evidence_rows_summary": _host_final_evidence_rows_summary(
                    "stage5_component_ablation",
                    [
                        {
                            "row_locator": "stage5_component_ablation:stage5_ablation_1",
                            "row_id": "stage5_ablation_1",
                            "row_type": "paired_row",
                            "source_stage": "stage5_component_ablation",
                            "metric_name": "accuracy",
                            "metric_value": 0.91,
                            "host_claimability_tier": "appendix_only",
                            "recommended_usage": "appendix",
                            "promotion_status": "validated_appendix",
                            "retain_for_diagnostics": True,
                        }
                    ],
                ),
            }
        ),
        encoding="utf-8",
    )

    experiment_results = {
        "experiment_id": "exp-legacy-align",
        "artifact_scope_id": artifact_scope_id,
        "stage_snapshot": {"current_stage": "stage5_component_ablation"},
        "stages": {
            "execution": {
                "run_id": run_id,
                "current_stage": "stage5_component_ablation",
                "host_status": {
                    "reviewer_verdict": "pass",
                    "implementation_review_gate_status": "passed",
                    "host_next_action": "return_structured_experiment_result",
                },
            }
        },
    }

    handoff = build_experiment_materials_handoff(
        hypothesis="Initial hypothesis",
        experiment_id="exp-legacy-align",
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results=experiment_results,
    )
    live_final_closure = build_final_closure_from_materials_handoff(handoff)
    legacy_final_closure = build_paper_ready_final_closure(
        hypothesis="Initial hypothesis",
        experiment_id="exp-legacy-align",
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results=experiment_results,
    )

    assert legacy_final_closure["host_final_evidence_rows_summary"] == live_final_closure[
        "host_final_evidence_rows_summary"
    ]
    assert legacy_final_closure["paper_facing_evidence_overview"] == live_final_closure[
        "paper_facing_evidence_overview"
    ]
    assert legacy_final_closure["paper_facing_final_hypothesis"] == live_final_closure[
        "paper_facing_final_hypothesis"
    ]


def test_build_paper_ready_final_closure_fallback_keeps_host_final_surface_shape(
    tmp_path,
    monkeypatch,
):
    import core.experiment_materials as experiment_materials_module

    artifact_scope_id = "exp_scope_legacy_fallback"
    run_id = "run-legacy-fallback"
    _write_stage_artifacts(tmp_path, artifact_scope_id, "stage5_component_ablation")

    def _raise_runtime_error(**kwargs):
        raise RuntimeError("forced fallback path")

    monkeypatch.setattr(
        experiment_materials_module,
        "build_experiment_materials_handoff",
        _raise_runtime_error,
    )

    final_closure = build_paper_ready_final_closure(
        hypothesis="Initial hypothesis",
        experiment_id="exp-legacy-fallback",
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=tmp_path,
        experiment_results={
            "experiment_id": "exp-legacy-fallback",
            "artifact_scope_id": artifact_scope_id,
            "stage_snapshot": {"current_stage": "stage5_component_ablation"},
            "stages": {
                "execution": {
                    "run_id": run_id,
                    "current_stage": "stage5_component_ablation",
                    "host_status": {
                        "reviewer_verdict": "pass",
                        "implementation_review_gate_status": "passed",
                        "host_next_action": "return_structured_experiment_result",
                    },
                }
            },
        },
    )

    assert final_closure["schema_version"] == "paper_ready_final_closure_v1"
    assert final_closure["host_final_evidence_rows_summary"] == {}
    assert final_closure["paper_facing_evidence_overview"] == {}
    assert "artifact_path_index" in final_closure
