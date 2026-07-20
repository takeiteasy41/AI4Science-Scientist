from core.experiment_failure_packet import (
    build_failure_packet,
    resolve_failed_run_supervision_decision,
)
from core.experiment_readiness import assess_execution_readiness
from core.experiment_schema import (
    EXPERIMENT_FAILURE_PACKET_PROVIDER,
    EXPERIMENT_FAILURE_PACKET_SCHEMA_VERSION,
)
from core.state_evidence import build_state_evidence


def test_build_failure_packet_tolerates_blank_supervision_decision():
    packet = build_failure_packet(
        execution_stage={
            "status": "failed",
            "runtime_status": "error",
            "artifact_status": "unavailable",
            "metric_status": "unavailable",
            "latest_error": "name '_parse_bool_text' is not defined",
            "artifact_probe": {
                "ready": False,
                "missing": ["metrics_json"],
                "invalid": [],
            },
            "experiment_state": {
                "current_stage": "stage1_basic_validation",
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_recommended_action": "obtain_runnable_experiment_signal",
            },
            "supervision_decision": {
                "decision_type": "",
                "next_action": "",
            },
        },
        analysis_stage={},
    )

    assert packet["failure_type"] == "runtime_failure"
    assert packet["schema_version"] == EXPERIMENT_FAILURE_PACKET_SCHEMA_VERSION
    assert packet["provider"] == EXPERIMENT_FAILURE_PACKET_PROVIDER
    assert packet["supervision_decision"]["decision_type"] == "repair"
    assert (
        packet["supervision_decision"]["next_action"]
        == "obtain_runnable_experiment_signal"
    )


def test_build_state_evidence_handles_phase_sequence_bool_parsing():
    state_evidence = build_state_evidence(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "stage_status": {
                "stage1_basic_validation": {
                    "exit_criteria": ["Runnable experiment path exists."],
                    "evidence": [
                        "technical_ready=true",
                        "review_gate_ready=false",
                        "artifact_validation_ready=false",
                        "phase_sequence_ready=false",
                        "validator_ready=true",
                        "composed_exit_gate_ready=false",
                        "missing_required_phase_records=implementation_review,artifact_validation,stage_transition",
                    ],
                }
            },
        },
        artifact_probe={
            "ready": False,
            "missing": ["metrics_json", "dataset_manifest_json"],
            "invalid": [],
            "details": {
                "run_manifest_json": {
                    "present": True,
                    "stage_evidence_missing_fields": [],
                },
                "report_md": {"present": True},
            },
        },
        latest_errors=["name '_parse_bool_text' is not defined"],
        experiment_state_summary={
            "supervision_state": {},
            "implementation_review": {},
        },
    )

    gate_status = {
        item["gate"]: item["status"] for item in state_evidence["stage_exit_gates"]
    }

    assert gate_status["phase_sequence_ready"] == "blocked"

def test_build_failure_packet_overrides_stale_transition_decision_with_current_failed_stage_action():
    packet = build_failure_packet(
        execution_stage={
            "status": "failed",
            "runtime_status": "error",
            "artifact_status": "unavailable",
            "metric_status": "unavailable",
            "latest_error": "No replacement was performed for root phase truth.",
            "artifact_probe": {
                "ready": False,
                "missing": ["run_manifest_json", "report_md"],
                "invalid": ["dataset_manifest_json"],
            },
            "experiment_state": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_recommended_action": "document_hypothesis_faithful_validation",
            },
            "supervision_decision": {
                "decision_type": "transition_stage",
                "current_stage": "stage1_basic_validation",
                "next_stage": "stage2_real_dataset_validation",
                "next_action": "complete_stage1_basic_validation",
                "allow_stage_exit": True,
                "allow_paper_entry": False,
                "source": "deterministic_transition",
            },
        },
        analysis_stage={},
    )

    assert packet["current_stage"] == "stage2_real_dataset_validation"
    assert packet["next_action"] == "document_hypothesis_faithful_validation"
    assert packet["supervision_decision"]["decision_type"] == "request_artifacts"
    assert (
        packet["supervision_decision"]["next_action"]
        == "document_hypothesis_faithful_validation"
    )
    assert (
        packet["supervision_decision"]["current_stage"]
        == "stage2_real_dataset_validation"
    )
    assert packet["supervision_decision"]["allow_stage_exit"] is False
    assert packet["supervision_decision"]["source"] == "failure_state_recovery"


def test_build_failure_packet_uses_stage_snapshot_when_experiment_state_stage_is_missing():
    packet = build_failure_packet(
        execution_stage={
            "status": "failed",
            "runtime_status": "error",
            "artifact_status": "unavailable",
            "metric_status": "unavailable",
            "latest_error": "runtime exploded",
            "artifact_probe": {
                "ready": False,
                "missing": ["run_manifest_json"],
                "invalid": [],
            },
            "stage_snapshot": {
                "current_stage": "stage2_real_dataset_validation",
            },
            "experiment_state": {
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_recommended_action": "document_hypothesis_faithful_validation",
            },
            "supervision_decision": {},
        },
        analysis_stage={},
    )

    assert packet["current_stage"] == "stage2_real_dataset_validation"


def test_build_failure_packet_falls_back_to_stage_snapshot_transition_action_when_state_summary_is_missing():
    packet = build_failure_packet(
        execution_stage={
            "status": "failed_validation",
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
            "latest_error": "",
            "artifact_probe": {
                "ready": True,
                "missing": [],
                "invalid": [],
            },
            "stage_snapshot": {
                "current_stage": "stage1_basic_validation",
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_action": "complete_stage1_basic_validation",
                "stage_transition_candidate": True,
            },
            "experiment_state": {},
            "supervision_decision": {},
        },
        analysis_stage={
            "objective_assessment": {
                "status": "unmet",
                "blocking_issues": ["real_dataset_stage_not_reached"],
            }
        },
    )

    assert packet["failure_type"] == "stage_contract_incomplete"
    assert packet["current_stage"] == "stage1_basic_validation"
    assert packet["next_action"] == "complete_stage1_basic_validation"
    assert packet["supervision_decision"]["current_stage"] == "stage1_basic_validation"
    assert packet["supervision_decision"]["next_stage"] == "stage2_real_dataset_validation"
    assert (
        packet["supervision_decision"]["next_action"]
        == "complete_stage1_basic_validation"
    )


def test_assess_execution_readiness_treats_unknown_runtime_as_failed():
    readiness = assess_execution_readiness(
        execution_stage={
            "status": "running",
            "runtime_status": "unknown",
            "metrics": {"rmsd_mean": 1.0},
        },
        artifact_validation={
            "ok": True,
            "missing": [],
            "invalid": [],
            "details": {
                "metrics_json": {
                    "present": True,
                    "ready": True,
                    "has_numeric_metrics": True,
                },
                "dataset_manifest_json": {
                    "present": True,
                    "ready": True,
                },
                "run_manifest_json": {
                    "present": True,
                    "ready": True,
                },
                "report_md": {
                    "present": True,
                    "ready": True,
                },
            },
        },
    )

    assert readiness["runtime_status"] == "unknown"
    assert readiness["status"] == "failed"


def test_build_failure_packet_treats_unknown_runtime_as_runtime_failure():
    packet = build_failure_packet(
        execution_stage={
            "status": "failed",
            "runtime_status": "unknown",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
            "latest_error": "",
            "artifact_probe": {
                "ready": True,
                "missing": [],
                "invalid": [],
            },
            "experiment_state": {
                "current_stage": "stage4_research_exploration",
                "candidate_next_stage": "stage5_component_ablation",
                "next_recommended_action": "inspect_experiment_run_state",
            },
            "supervision_decision": {},
        },
        analysis_stage={},
    )

    assert packet["failure_type"] == "runtime_failure"
    assert packet["runtime_status"] == "unknown"
    assert packet["supervision_decision"]["decision_type"] == "repair"
    assert packet["supervision_decision"]["next_action"] == "inspect_experiment_run_state"


def test_resolve_failed_run_supervision_decision_redirects_stale_completed_action_to_stage5_validation_capture():
    decision = resolve_failed_run_supervision_decision(
        execution_stage={
            "status": "failed_validation",
            "runtime_status": "incomplete",
            "artifact_status": "invalid",
            "artifact_probe": {
                "ready": False,
                "missing": [],
                "invalid": ["run_manifest_json"],
                "details": {
                    "run_manifest_json": {
                        "error": "validation_report_stale_against_current_stage_artifacts",
                    }
                },
            },
            "artifact_validation": {
                "ready": False,
                "missing": [],
                "invalid": ["run_manifest_json"],
                "details": {
                    "run_manifest_json": {
                        "validation_ready": False,
                        "validation": {
                            "errors": [
                                "validation_report_stale_against_current_stage_artifacts"
                            ]
                        },
                    }
                },
            },
            "experiment_state": {
                "current_stage": "stage5_component_ablation",
                "candidate_next_stage": "completed",
                "next_recommended_action": "return_structured_experiment_result",
            },
            "supervision_decision": {
                "decision_type": "complete_run",
                "current_stage": "stage5_component_ablation",
                "next_stage": "completed",
                "next_action": "return_structured_experiment_result",
                "allow_stage_exit": True,
                "allow_paper_entry": True,
                "source": "stale_terminal_snapshot",
            },
        }
    )

    assert decision["decision_type"] == "request_artifacts"
    assert decision["current_stage"] == "stage5_component_ablation"
    assert decision["next_stage"] == "completed"
    assert decision["next_action"] == "finalize_stage5_validation_capture"
    assert decision["immediate_priority"] == "finalize_stage5_validation_capture"
    assert decision["requires_artifact_regeneration"] is True
    assert decision["allow_stage_exit"] is False
    assert decision["allow_paper_entry"] is False
    assert decision["source"] == "failure_state_recovery"


def test_build_failure_packet_prefers_stage5_validation_capture_over_stale_completed_action():
    packet = build_failure_packet(
        execution_stage={
            "status": "failed_validation",
            "runtime_status": "incomplete",
            "artifact_status": "invalid",
            "metric_status": "valid",
            "latest_error": "",
            "artifact_probe": {
                "ready": False,
                "missing": [],
                "invalid": ["run_manifest_json"],
                "details": {
                    "run_manifest_json": {
                        "error": "validation_report_stale_against_current_stage_artifacts",
                    }
                },
            },
            "artifact_validation": {
                "ready": False,
                "missing": [],
                "invalid": ["run_manifest_json"],
                "details": {
                    "run_manifest_json": {
                        "validation_ready": False,
                        "validation": {
                            "errors": [
                                "validation_report_stale_against_current_stage_artifacts"
                            ]
                        },
                    }
                },
            },
            "experiment_state": {
                "current_stage": "stage5_component_ablation",
                "candidate_next_stage": "completed",
                "next_recommended_action": "return_structured_experiment_result",
            },
            "supervision_decision": {
                "decision_type": "complete_run",
                "current_stage": "stage5_component_ablation",
                "next_stage": "completed",
                "next_action": "return_structured_experiment_result",
                "allow_stage_exit": True,
                "allow_paper_entry": True,
                "source": "stale_terminal_snapshot",
            },
        },
        analysis_stage={},
    )

    assert packet["failure_type"] == "artifact_validation_failure"
    assert packet["current_stage"] == "stage5_component_ablation"
    assert packet["next_action"] == "finalize_stage5_validation_capture"
    assert packet["supervision_decision"]["decision_type"] == "request_artifacts"
    assert (
        packet["supervision_decision"]["next_action"]
        == "finalize_stage5_validation_capture"
    )
    assert packet["supervision_decision"]["allow_stage_exit"] is False
    assert packet["supervision_decision"]["allow_paper_entry"] is False
