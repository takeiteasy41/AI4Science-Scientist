import pytest

from agents.supervision_decision_resolver import SupervisionDecisionResolver
from agents.supervision_engine import SupervisionEngine
from agents.supervision_request_planner import select_request
from agents.result_assessor import ResultAssessor
from core.experiment_artifact_contracts import (
    build_stage_artifact_dir,
    build_stage_validator_script_path,
)
from core.experiment_readiness import assess_paper_readiness
from core.experiment_state_machine import ExperimentStateMachine
from core.experiment_state_summary import build_host_experiment_state_summary
from core.settings import ExperimentConfig
from core.state_evidence import (
    build_state_aware_follow_up_summary_text,
    build_state_evidence,
)


def _base_stage2_artifact_probe() -> dict:
    return {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {
            "metrics_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "has_numeric_metrics": True,
            },
            "dataset_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "is_real_data": True,
                "source": "ai4s_datasets",
                "dataset_name": "protein structure pdb subset",
            },
            "run_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "stage_evidence_ready": True,
                "stage_evidence_missing_fields": [],
                "validation_errors": [],
                "stage_evidence": {
                    "stage2_artifact_validation": {
                        "validator_status": "passed",
                        "validator_exit_code": 0,
                    },
                    "hypothesis_faithful_validation": {
                        "status": "passed",
                    },
                },
            },
        },
    }


def _base_stage3_artifact_probe(*, validator_status: str, validator_exit_code) -> dict:
    return {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {
            "metrics_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "has_numeric_metrics": True,
            },
            "dataset_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "is_real_data": True,
                "source": "ai4s_datasets",
            },
            "run_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "stage_evidence_ready": True,
                "stage_evidence_missing_fields": [],
                "validation_errors": [],
                "validation": {
                    "validator_status": validator_status,
                    "validator_exit_code": validator_exit_code,
                },
                "stage_evidence": {
                    "tuning_history": [{"config_name": "baseline"}],
                    "best_config": {"name": "baseline"},
                    "baseline_comparison": {"metric_name": "rmsd_mean"},
                },
            },
        },
    }


def _base_stage4_artifact_probe(*, validator_status: str, validator_exit_code) -> dict:
    return {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {
            "metrics_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "has_numeric_metrics": True,
            },
            "dataset_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "is_real_data": True,
                "source": "ai4s_datasets",
            },
            "run_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "stage_evidence_ready": True,
                "stage_evidence_missing_fields": [],
                "validation_errors": [],
                "validation": {
                    "validator_status": validator_status,
                    "validator_exit_code": validator_exit_code,
                },
                "stage_evidence": {
                    "exploration_manifest": {"variant_name": "residual_gate"},
                    "novelty_note": {"status": "passed"},
                    "multi_dataset_validation": {"datasets": ["fold_a", "fold_b"]},
                },
            },
        },
    }


def test_host_experiment_state_summary_preserves_scoped_stage3_runtime_config():
    artifact_scope_id = "exp_scope_demo"
    artifact_probe = _base_stage3_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot={
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "stage_status": {
                "stage3_systematic_tuning": {
                    "status": "in_progress",
                    "evidence": ["run_manifest_ready=False"],
                }
            },
        },
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        dataset_selection={
            "artifact_scope_id": artifact_scope_id,
            "selected_source": "ai4s_datasets",
            "helper_plan_path": (
                f"/workspace/project/results/{artifact_scope_id}/stage2/"
                "dataset_selection_plan.json"
            ),
        },
        artifacts={
            "run_manifest_json": (
                f"/workspace/project/results/{artifact_scope_id}/run_manifest.json"
            )
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="invalid",
        metric_status="valid",
    )

    runtime_config = summary["current_stage_runtime_config"]
    assert summary["artifact_scope_id"] == artifact_scope_id
    assert runtime_config["artifact_scope_id"] == artifact_scope_id
    assert runtime_config["artifact_schema"]["stage_artifact_dir"] == (
        build_stage_artifact_dir(
            "stage3_systematic_tuning",
            artifact_scope_id=artifact_scope_id,
        )
    )
    assert runtime_config["artifact_schema"]["validator_script_path"] == (
        build_stage_validator_script_path(
            "stage3_systematic_tuning",
            artifact_scope_id=artifact_scope_id,
        )
    )


def _base_stage5_artifact_probe(*, validator_status: str, validator_exit_code) -> dict:
    return {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {
            "metrics_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "has_numeric_metrics": True,
            },
            "dataset_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "is_real_data": True,
                "source": "ai4s_datasets",
            },
            "run_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "stage_evidence_ready": True,
                "stage_evidence_missing_fields": [],
                "validation_errors": [],
                "validation": {
                    "validator_status": validator_status,
                    "validator_exit_code": validator_exit_code,
                },
                "stage_evidence": {
                    "ablation_table": [{"variant": "full"}],
                    "component_comparison": {"metric_name": "rmsd_mean"},
                    "controlled_fairness_check": {"status": "passed"},
                },
            },
        },
    }


def _base_stage1_artifact_probe() -> dict:
    return {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {
            "metrics_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "has_numeric_metrics": True,
            },
            "dataset_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "is_real_data": True,
                "source": "local_curated_pdb",
            },
            "run_manifest_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "stage_evidence_ready": True,
            },
            "report_md": {
                "present": True,
                "parsed": True,
                "ready": True,
            },
        },
    }


def _validation_design_review_payload(
    stage_name: str,
    *,
    runtime_evidence_required: list[str],
) -> dict:
    return {
        "current_stage": stage_name,
        "method_contract": {
            "runtime_evidence_required": list(runtime_evidence_required),
            "forbidden_substitutions": [
                "proxy backbone on scientific path",
                "artifact-only narrative path",
            ],
            "forbidden_shortcuts": [
                "engineering-preflight-only success promoted as scientific evidence",
            ],
        },
        "engineering_preflight_policy": {
            "non_admissible_for_scientific_transition": True,
        },
    }


def _runtime_fingerprint_payload(
    stage_name: str,
    *,
    entrypoint: str,
    command_line: str,
    verification_status: str = "verified",
    missing_critical_fields: list[str] | None = None,
) -> dict:
    missing_fields = list(missing_critical_fields or [])
    return {
        "stage_name": stage_name,
        "critical_runtime_fields": [
            "dataset_hash",
            "entrypoint",
            "command_line",
            "config_hash",
        ],
        "verification_status": verification_status,
        "missing_critical_fields": missing_fields,
        "host_observed": {
            "entrypoint": "" if "entrypoint" in missing_fields else entrypoint,
            "command_line": "" if "command_line" in missing_fields else command_line,
            "dataset_hash": "" if "dataset_hash" in missing_fields else "dataset-hash-demo",
            "config_hash": "" if "config_hash" in missing_fields else "config-hash-demo",
            "model_class": "FaithfulStageModel",
        },
    }


def test_host_experiment_state_summary_preserves_existing_stage5_true_evidence_without_false_fallback_duplication():
    stage_snapshot = {
        "current_stage": "stage5_component_ablation",
        "candidate_next_stage": "completed",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "completed_stages": [],
        "stage_status": {
            "stage5_component_ablation": {
                "status": "in_progress",
                "evidence": [
                    "ablation_table_present=True",
                    "component_comparison_present=True",
                    "controlled_fairness_check_present=True",
                    "artifact_validation_ready=False",
                    "validator_ready=False",
                ],
            }
        },
    }
    artifact_probe = _base_stage5_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_snapshot,
        artifact_probe_summary=artifact_probe,
        supervision_state={},
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "run_manifest.json", "report_md": "report.md"},
        artifact_validation_summary={"details": artifact_probe["details"]},
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    evidence = summary["stage_status"]["stage5_component_ablation"]["evidence"]
    assert "ablation_table_present=True" in evidence
    assert "component_comparison_present=True" in evidence
    assert "controlled_fairness_check_present=True" in evidence
    assert "ablation_table_present=False" not in evidence
    assert "component_comparison_present=False" not in evidence
    assert "controlled_fairness_check_present=False" not in evidence


@pytest.mark.parametrize(
    ("stage_name", "artifact_probe", "completed_stages", "expected_next_action"),
    [
        (
            "stage2_real_dataset_validation",
            _base_stage2_artifact_probe(),
            ["stage1_basic_validation"],
            "complete_stage2_real_dataset_validation",
        ),
        (
            "stage4_research_exploration",
            _base_stage4_artifact_probe(
                validator_status="passed",
                validator_exit_code=0,
            ),
            [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
            ],
            "complete_stage4_research_exploration",
        ),
        (
            "stage5_component_ablation",
            _base_stage5_artifact_probe(
                validator_status="passed",
                validator_exit_code=0,
            ),
            [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
            ],
            "complete_stage5_component_ablation",
        ),
    ],
)
def test_later_stages_only_missing_stage_transition_request_transition(
    stage_name: str,
    artifact_probe: dict,
    completed_stages: list[str],
    expected_next_action: str,
):
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="stage artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage=stage_name,
        previous_stage_state={
            "current_stage": stage_name,
            "completed_stages": completed_stages,
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    evidence = "\n".join(stage_state["stage_status"][stage_name]["evidence"])

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == expected_next_action
    assert "review_gate_ready=True" in evidence
    assert "artifact_validation_ready=True" in evidence
    assert "phase_sequence_ready=False" in evidence
    assert "missing_required_phase_records=stage_transition" in evidence
    assert "transition_phase_only_remaining=True" in evidence


def test_stage1_only_missing_stage_transition_requests_transition_instead_of_runnable_signal():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage1_artifact_probe(),
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage1_basic_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["needs_transition_to_stage2"] is True
    assert stage_state["next_action"] == "complete_stage1_basic_validation"
    assert "phase_sequence_ready=False" in evidence
    assert "missing_required_phase_records=stage_transition" in evidence
    assert "transition_phase_only_remaining=True" in evidence
    assert "stage1_transition_ready=True" in evidence


def test_stage1_blocks_transition_when_runtime_fingerprint_detects_proxy_backbone():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage1_artifact_probe(),
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
        validation_design_review=_validation_design_review_payload(
            "stage1_basic_validation",
            runtime_evidence_required=[
                "entrypoint",
                "command_line",
                "dataset_hash",
                "config_hash",
            ],
        ),
        runtime_fingerprint=_runtime_fingerprint_payload(
            "stage1_basic_validation",
            entrypoint="/workspace/project/results/stage1/generated/proxy_backbone_stage1.py",
            command_line="python proxy_backbone_stage1.py --proxy-backbone",
        ),
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage1_basic_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert "forbidden_substitution_detected=True" in evidence
    assert "stage1_method_faithfulness_satisfied=False" in evidence


def test_apply_supervision_decision_rewrites_pre_transition_complete_action_to_next_stage_continue_action():
    transitioned = ExperimentStateMachine.apply_supervision_decision(
        {
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "complete_stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": True,
            "completed_stages": ["stage1_basic_validation"],
        },
        {
            "allow_stage_exit": True,
            "allow_paper_entry": False,
            "current_stage": "stage2_real_dataset_validation",
            "next_stage": "stage3_systematic_tuning",
            "next_action": "complete_stage2_real_dataset_validation",
        },
    )

    assert transitioned["current_stage"] == "stage3_systematic_tuning"
    assert transitioned["candidate_next_stage"] == "stage4_research_exploration"
    assert transitioned["completed_stages"] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
    ]
    assert transitioned["next_action"] == "continue_stage3_systematic_tuning"
    assert transitioned["stage_transition_candidate"] is False
    assert transitioned["current_stage_exit_ready"] is False


def test_should_request_stage_transition_uses_stage_complete_action_contract(monkeypatch):
    monkeypatch.setattr(
        "core.experiment_state_machine.get_stage_complete_action",
        lambda stage, fallback="": (
            "host_contract_stage2_complete"
            if str(stage) == "stage2_real_dataset_validation"
            else fallback
        ),
    )

    assert ExperimentStateMachine.should_request_stage_transition(
        {
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "host_contract_stage2_complete",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": True,
        }
    ) is True


def test_assess_stage_state_uses_stage_complete_action_contract_for_transition_ready_stage(
    monkeypatch,
):
    monkeypatch.setattr(
        "core.experiment_state_machine.get_stage_complete_action",
        lambda stage, fallback="": (
            "host_contract_stage2_complete"
            if str(stage) == "stage2_real_dataset_validation"
            else fallback
        ),
    )

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="stage2 metrics saved",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "ai4s_datasets",
        },
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == "host_contract_stage2_complete"


def test_assess_stage_state_uses_stage_continue_action_contract_for_default_continue_path(
    monkeypatch,
):
    monkeypatch.setattr(
        "core.experiment_state_machine.get_stage_continue_action",
        lambda stage, fallback="continue_current_stage": (
            "host_contract_stage2_continue"
            if str(stage) == "stage2_real_dataset_validation"
            else fallback
        ),
    )

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="stage2 metrics saved",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "ai4s_datasets",
        },
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "implementation_review",
                "artifact_validation",
                "stage_transition",
            ],
        },
    )

    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "host_contract_stage2_continue"


def test_stage1_artifact_validation_gate_stays_blocked_until_phase_is_recorded():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage1_artifact_probe(),
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "artifact_validation",
                "stage_transition",
            ],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage1_basic_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert "artifact_validation_ready=True" in evidence
    assert "missing_required_phase_records=stage_transition" in evidence


def test_stage1_invalid_artifact_contract_routes_to_stage1_artifact_repair_action():
    artifact_probe = _base_stage1_artifact_probe()
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["dataset_manifest_json"]
    artifact_probe["details"]["dataset_manifest_json"]["ready"] = False
    artifact_probe["details"]["dataset_manifest_json"]["error"] = (
        "canonical_artifact_paths_missing_or_not_dict"
    )

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
    )

    assert stage_state["next_action"] == "generate_missing_stage1_artifacts"
    assert stage_state["stage_transition_candidate"] is False


def test_stage1_artifact_contract_rule_forces_request_artifacts_before_transition():
    artifact_probe = _base_stage1_artifact_probe()
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["dataset_manifest_json"]
    artifact_probe["details"]["dataset_manifest_json"]["ready"] = False
    artifact_probe["details"]["dataset_manifest_json"]["error"] = (
        "canonical_artifact_paths_missing_or_not_dict"
    )

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
    )

    decision = SupervisionDecisionResolver().decide(
        intent="stage_transition",
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        fallback_text="transition",
    )

    assert decision["decision_type"] == "request_artifacts"
    assert decision["next_action"] == "generate_missing_stage1_artifacts"
    assert decision["source"] in {"fallback_rule", "rule_hard_state_evidence"}
    assert "invalid_artifacts=dataset_manifest_json" in decision["evidence"]


def test_stage1_stage_evidence_gap_rule_forces_request_artifacts_before_finalize():
    artifact_probe = _base_stage1_artifact_probe()
    artifact_probe["details"]["run_manifest_json"]["stage_evidence_ready"] = False
    artifact_probe["details"]["run_manifest_json"]["stage_evidence_missing_fields"] = [
        "validator_status"
    ]

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
    )

    decision = SupervisionDecisionResolver().decide(
        intent="finalize",
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        fallback_text="finalize",
    )

    assert decision["decision_type"] == "request_artifacts"
    assert decision["source"] == "rule_hard_state_evidence"
    assert decision["next_action"] == "generate_missing_stage1_artifacts"
    assert "state_evidence_rule=stage_evidence_gap_detected" in decision["evidence"]


def test_stage3_finalize_validation_capture_rejects_phase_record_writing_instruction_enhancement():
    class _BadStateController:
        def build_instruction(self, **kwargs):
            del kwargs
            return (
                "Finalize Stage 3 by repairing the invalid run_manifest_json and writing the missing "
                "artifact-validation and stage-transition records under /workspace/project/results."
            )

    artifact_probe = {
        "ready": False,
        "missing": [],
        "invalid": ["run_manifest_json"],
        "details": {
            "run_manifest_json": {
                "present": True,
                "ready": False,
                "stage_evidence_ready": True,
                "stage_evidence_missing_fields": [],
                "validation_missing_fields": [
                    "validator_script",
                    "validation_report_path",
                    "validator_status",
                    "validator_exit_code",
                ],
                "validation_errors": [
                    "stage3_systematic_tuning_validation_missing_validator_script",
                    "stage3_systematic_tuning_validation_missing_validation_report_path",
                ],
            }
        },
    }
    fallback_text = (
        "Stage 3 is blocked by missing or invalid top-level run_manifest.validation capture. "
        "Run the checked-in Stage 3 validator, rewrite top-level run_manifest.validation, "
        "and do not leave this capture only under stage_evidence.validation."
    )

    decision = SupervisionDecisionResolver(
        state_controller=_BadStateController()
    ).decide(
        intent="request_artifacts",
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "next_action": "finalize_stage3_validation_capture",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
        artifact_probe=artifact_probe,
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        fallback_text=fallback_text,
    )

    assert decision["source"] == "fallback_rule"
    assert decision["next_action"] == "finalize_stage3_validation_capture"
    assert decision["instruction"] == fallback_text
    assert "stage-transition records" not in decision["instruction"]


def test_stage3_finalize_validation_capture_accepts_instruction_enhancement_when_it_stays_on_top_level_validation():
    class _GoodStateController:
        def build_instruction(self, **kwargs):
            del kwargs
            return (
                "Repair top-level run_manifest.validation for Stage 3, rerun the checked-in Stage 3 validator, "
                "and overwrite the Stage 3 validation report."
            )

    decision = SupervisionDecisionResolver(
        state_controller=_GoodStateController()
    ).decide(
        intent="request_artifacts",
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "next_action": "finalize_stage3_validation_capture",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
        artifact_probe={"ready": False, "missing": [], "invalid": ["run_manifest_json"]},
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        fallback_text="fallback",
    )

    assert decision["source"] == "instruction_enhanced_fallback"
    assert decision["instruction"].startswith(
        "Repair top-level run_manifest.validation"
    )


def test_stage4_finalize_validation_capture_rejects_instruction_enhancement_without_top_level_validation():
    class _BadStateController:
        def build_instruction(self, **kwargs):
            del kwargs
            return (
                "Repair the Stage 4 manifest and refresh the dependent artifacts, then write artifact_validation "
                "and stage_transition records."
            )

    artifact_probe = {
        "ready": False,
        "missing": [],
        "invalid": ["run_manifest_json"],
        "details": {
            "run_manifest_json": {
                "present": True,
                "ready": False,
                "stage_evidence_ready": True,
                "stage_evidence_missing_fields": [],
                "validation_missing_fields": [
                    "validator_script",
                    "validation_report_path",
                    "validator_status",
                    "validator_exit_code",
                ],
                "validation_errors": [
                    "stage4_research_exploration_validation_missing_validator_script",
                    "stage4_research_exploration_validation_missing_validation_report_path",
                ],
            }
        },
    }
    fallback_text = (
        "Stage 4 is blocked by missing or invalid top-level run_manifest.validation capture. "
        "Run the checked-in Stage 4 validator, rewrite top-level run_manifest.validation, "
        "and do not leave this capture only under stage_evidence.validation."
    )

    decision = SupervisionDecisionResolver(
        state_controller=_BadStateController()
    ).decide(
        intent="request_artifacts",
        stage_state={
            "current_stage": "stage4_research_exploration",
            "candidate_next_stage": "stage5_component_ablation",
            "next_action": "finalize_stage4_validation_capture",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
        artifact_probe=artifact_probe,
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        fallback_text=fallback_text,
    )

    assert decision["source"] == "fallback_rule"
    assert decision["next_action"] == "finalize_stage4_validation_capture"
    assert decision["instruction"] == fallback_text
    assert "stage_transition records" not in decision["instruction"]


def test_stage2_cannot_complete_when_reviewer_is_actively_blocking():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="metrics written",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": False,
            "gate_status": "blocked",
        },
        stage_phase_sequence={
            "sequence_ready": True,
            "missing_required_phase_records": [],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert stage_state["stage_status"]["stage2_real_dataset_validation"]["status"] == "in_progress"
    assert "review_gate_ready=False" in evidence
    assert "review_gate_status=blocked" in evidence
    assert "composed_exit_gate_ready=False" in evidence


def test_stage2_ignores_stale_passed_gate_status_when_reviewer_verdict_is_revise():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="metrics written",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": False,
            "gate_status": "passed",
        },
        stage_phase_sequence={
            "sequence_ready": True,
            "missing_required_phase_records": [],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert "review_gate_ready=False" in evidence
    assert "review_gate_status=blocked" in evidence


def test_stage3_reviewer_exhaustion_routes_to_stage_transition_when_that_is_the_only_missing_phase():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
            "gate_status": "exhausted",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage3_systematic_tuning"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == "complete_stage3_systematic_tuning"
    assert "review_gate_ready=True" in evidence
    assert "review_gate_status=exhausted" in evidence
    assert "phase_sequence_ready=False" in evidence
    assert "missing_required_phase_records=stage_transition" in evidence
    assert "transition_phase_only_remaining=True" in evidence
    assert "composed_exit_gate_ready=False" in evidence


def test_stage3_reviewer_exhaustion_uses_findings_verdict_alias_for_gate_control():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={
            "findings_verdict": "revise",
            "round_limit_reached": True,
            "gate_status": "pending",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage3_systematic_tuning"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == "complete_stage3_systematic_tuning"
    assert "review_gate_ready=True" in evidence
    assert "review_gate_status=exhausted" in evidence


def test_stage3_cannot_complete_when_phase_sequence_is_incomplete():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage3_systematic_tuning"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == "complete_stage3_systematic_tuning"
    assert "phase_sequence_ready=False" in evidence
    assert "missing_required_phase_records=stage_transition" in evidence
    assert "transition_phase_only_remaining=True" in evidence


def test_stage3_cannot_complete_when_validator_is_incomplete():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="pending",
            validator_exit_code=None,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": True,
            "missing_required_phase_records": [],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage3_systematic_tuning"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is False
    assert "validator_ready=False" in evidence
    assert "composed_exit_gate_ready=False" in evidence


def test_host_summary_preserves_stage1_transition_candidate_when_only_transition_phase_is_missing():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage1_artifact_probe(),
        latest_message="Stage 1 metrics saved to /workspace/project/results/metrics.json",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "local_curated_pdb",
        },
        domain="protein_structure",
        requested_stage="stage1_basic_validation",
        previous_stage_state={
            "current_stage": "stage1_basic_validation",
            "completed_stages": [],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage1_artifact_probe()["details"]},
        artifact_probe_summary=_base_stage1_artifact_probe(),
        supervision_state={
            "stage_phase_fsm": {
                "stages": {
                    "stage1_basic_validation": {
                        "required_sequence": [
                            "implementation_review",
                            "artifact_validation",
                            "stage_transition",
                        ],
                        "recorded_sequence": [
                            "implementation_review",
                            "artifact_validation",
                        ],
                        "sequence_completed": False,
                    }
                }
            }
        },
        supervision_decision={},
        data_source={"source": "local_curated_pdb", "is_synthetic": False},
        dataset_selection={"selected_source": "local_curated_pdb"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert summary["current_stage_exit_ready"] is False
    assert summary["stage_transition_candidate"] is True


def test_summary_and_state_evidence_keep_artifact_validation_blocked_until_feedback_dispatch():
    artifact_probe = _base_stage2_artifact_probe()
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 artifacts refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "artifact_validation",
                "stage_transition",
            ],
        },
    )
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "verdict": "pass",
                        "round_limit_reached": False,
                        "implementation_digest": "digest-a",
                        "review_attempt": 1,
                    }
                }
            }
        },
        "implementation_fit_review_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_digest": "digest-a",
                "review_attempt": 1,
                "gate_status": "passed",
                "round": 1,
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": [
                        "implementation_review",
                        "artifact_validation",
                        "stage_transition",
                    ],
                    "recorded_sequence": ["implementation_review"],
                }
            }
        },
    }

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )
    summary_gate_status = {
        item["gate"]: item["status"] for item in summary["stage_exit_gates"]
    }

    state_evidence = build_state_evidence(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        experiment_state_summary=summary,
    )
    state_evidence_gate_status = {
        item["gate"]: item["status"] for item in state_evidence["stage_exit_gates"]
    }

    assert "artifact_validation_" + "feedback" not in summary
    assert summary_gate_status["artifact_validation_ready"] == "ready"
    assert state_evidence_gate_status["artifact_validation_ready"] == "ready"


@pytest.mark.parametrize(
    "promotion_blockers",
    [
        ["stage2_real_dataset_validation_evidence_rows_missing_paired_row"],
        ["stage2_real_dataset_validation_evidence_rows_comparison_metadata_incomplete"],
    ],
)
def test_stage2_promotion_blockers_force_host_transition_gate_blocked(
    promotion_blockers: list[str],
):
    artifact_probe = _base_stage2_artifact_probe()
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 artifacts refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )
    artifact_validation_summary = {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {
            **artifact_probe["details"],
            "evidence_rows_json": {
                "present": True,
                "parsed": True,
                "ready": True,
                "promotion_ready": False,
                "promotion_blockers": promotion_blockers,
                "required_row_types": ["cohort_row", "paired_row"],
                "missing_row_types": [],
                "evidence_rows": [
                    {
                        "row_id": "stage2_cohort_1",
                        "row_type": "cohort_row",
                        "promotion_status": "rejected_for_claim",
                    }
                ],
            },
        },
    }
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "verdict": "pass",
                        "round_limit_reached": False,
                        "implementation_digest": "digest-stage2-evidence",
                        "review_attempt": 1,
                    }
                }
            }
        },
        "implementation_fit_review_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_digest": "digest-stage2-evidence",
                "review_attempt": 1,
                "gate_status": "passed",
                "round": 1,
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": [
                        "implementation_review",
                        "artifact_validation",
                        "stage_transition",
                    ],
                    "recorded_sequence": ["implementation_review"],
                }
            }
        },
    }

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary=artifact_validation_summary,
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )
    summary_gate_status = {
        item["gate"]: item["status"] for item in summary["stage_exit_gates"]
    }

    state_evidence = build_state_evidence(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        experiment_state_summary=summary,
    )
    state_evidence_gate_status = {
        item["gate"]: item["status"] for item in state_evidence["stage_exit_gates"]
    }

    assert summary["artifact_contract_status"]["ready"] is False
    assert summary["artifact_contract_status"]["blocking_reason"] == (
        "artifact_contract_incomplete"
    )
    assert summary["artifact_contract_status"]["stage2_evidence_promotion_blocked"] is True
    assert summary["artifact_contract_status"]["evidence_rows_promotion_ready"] is False
    assert summary["artifact_contract_status"]["evidence_rows_promotion_blockers"] == (
        promotion_blockers
    )
    assert summary_gate_status["artifact_validation_ready"] == "blocked"
    assert state_evidence_gate_status["artifact_validation_ready"] == "blocked"
    assert summary["host_transition_gate"]["gate_status"] == "blocked"
    assert summary["host_transition_gate"]["route_reason"] == "artifact_contract_incomplete"


def test_summary_and_state_evidence_hide_uncommitted_implementation_review_result():
    artifact_probe = _base_stage2_artifact_probe()
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 artifacts refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "implementation_review",
                "artifact_validation",
                "stage_transition",
            ],
        },
    )
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "verdict": "revise",
                        "gate_status": "blocked",
                        "round_limit_reached": False,
                        "implementation_digest": "digest-hidden",
                        "review_attempt": 1,
                        "summary": "A hidden reviewer result should not leak before explicit dispatch.",
                    }
                }
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": [
                        "implementation_review",
                        "artifact_validation",
                        "stage_transition",
                    ],
                    "recorded_sequence": [],
                }
            }
        },
    }

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )
    state_evidence = build_state_evidence(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        experiment_state_summary=summary,
    )
    follow_up_summary = build_state_aware_follow_up_summary_text(state_evidence)

    assert summary["implementation_review"] == {}
    assert state_evidence["implementation_review"] == {}
    assert "review:" not in follow_up_summary


def test_stage2_contract_gap_does_not_expose_legacy_artifact_feedback_view():
    artifact_probe = _base_stage2_artifact_probe()
    artifact_probe["details"]["run_manifest_json"]["stage_evidence_missing_fields"] = [
        "stage2_artifact_validation"
    ]
    artifact_probe["details"]["run_manifest_json"]["stage_evidence_ready"] = False
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 artifacts refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "artifact_validation",
                "stage_transition",
            ],
        },
    )
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "verdict": "pass",
                        "round_limit_reached": False,
                        "implementation_digest": "digest-a",
                        "review_attempt": 1,
                    }
                }
            }
        },
        "implementation_fit_review_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_digest": "digest-a",
                "review_attempt": 1,
                "gate_status": "passed",
                "round": 1,
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": [
                        "implementation_review",
                        "artifact_validation",
                        "stage_transition",
                    ],
                    "recorded_sequence": ["implementation_review"],
                }
            }
        },
    }

    assert stage_state["next_action"] == "document_hypothesis_faithful_validation"
    assert stage_state["current_stage_exit_ready"] is False
    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert "artifact_validation_" + "feedback" not in summary


def test_stage2_truthful_failed_method_payload_prefers_implementation_revision_after_contract_closure(
    monkeypatch,
):
    monkeypatch.setattr(
        ExperimentConfig,
        "ENFORCE_STAGE2_HYPOTHESIS_FAITHFULNESS",
        True,
    )
    artifact_probe = _base_stage2_artifact_probe()
    artifact_probe["details"]["run_manifest_json"]["stage_evidence"][
        "hypothesis_faithful_validation"
    ] = {
        "status": "failed_method_faithfulness",
        "core_hypothesis_components": ["conditional_latent_ensemble"],
        "executed_components": ["conditional_latent_ensemble"],
        "missing_critical_components": ["faithful_bioemu_backbone"],
        "proxy_or_placeholder_components": ["toy_coordinate_decoder"],
        "evidence": {
            "entrypoints": [
                "/workspace/project/results/stage2/generated/retrieval_conditioned_two_state_stage2.py"
            ],
            "metrics": {"rmsd_mean": 4.2},
        },
        "summary": "The artifacts are complete, but the runnable path is still a toy implementation.",
    }

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 artifacts refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "artifact_validation",
                "stage_transition",
            ],
        },
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        supervision_state={
            "implementation_fit_review": {
                "stages": {
                    "stage2_real_dataset_validation": {
                        "latest_result": {
                            "verdict": "pass",
                            "gate_status": "passed",
                            "round_limit_reached": False,
                            "implementation_digest": "digest-a",
                            "review_attempt": 1,
                        }
                    }
                }
            },
            "implementation_fit_review_dispatch": {
                "stage2_real_dataset_validation": {
                    "implementation_digest": "digest-a",
                    "review_attempt": 1,
                    "gate_status": "passed",
                    "round": 1,
                }
            },
            "stage_phase_fsm": {
                "stages": {
                    "stage2_real_dataset_validation": {
                        "required_sequence": [
                            "implementation_review",
                            "artifact_validation",
                            "stage_transition",
                        ],
                        "recorded_sequence": ["implementation_review"],
                    }
                }
            },
        },
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )
    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert stage_state["current_stage_exit_ready"] is False
    assert "hypothesis_faithfulness_satisfied=False" in evidence
    assert "hypothesis_faithfulness_failed=True" in evidence
    assert "artifact_validation_" + "feedback" not in summary


def test_stage2_blocks_transition_when_required_runtime_field_is_unverified():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="Stage 2 metrics refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
        validation_design_review=_validation_design_review_payload(
            "stage2_real_dataset_validation",
            runtime_evidence_required=[
                "entrypoint",
                "command_line",
                "dataset_hash",
                "config_hash",
            ],
        ),
        runtime_fingerprint=_runtime_fingerprint_payload(
            "stage2_real_dataset_validation",
            entrypoint="/workspace/project/results/stage2/generated/run_stage2.py",
            command_line="python run_stage2.py --real-data",
            verification_status="partially_verified",
            missing_critical_fields=["command_line"],
        ),
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert "required_runtime_fields_missing=command_line" in evidence
    assert "stage2_host_method_gate_failed=True" in evidence
    assert "stage2_scientific_path_gate_failed=True" in evidence


def test_stage2_blocks_preflight_only_scientific_success_even_when_hypothesis_payload_passes():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="Stage 2 smoke preflight completed with provisional rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
        validation_design_review=_validation_design_review_payload(
            "stage2_real_dataset_validation",
            runtime_evidence_required=[
                "entrypoint",
                "command_line",
                "dataset_hash",
                "config_hash",
            ],
        ),
        runtime_fingerprint=_runtime_fingerprint_payload(
            "stage2_real_dataset_validation",
            entrypoint="/workspace/project/results/stage2/generated/stage2_smoke_preflight.py",
            command_line="python stage2_smoke_preflight.py --smoke-run",
        ),
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert "engineering_preflight_only_detected=True" in evidence
    assert "stage2_scientific_path_gate_failed=True" in evidence


def test_stage2_blocks_artifact_only_narrative_path_even_when_hypothesis_payload_passes():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="Stage 2 report-only packaging completed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
        validation_design_review=_validation_design_review_payload(
            "stage2_real_dataset_validation",
            runtime_evidence_required=[
                "entrypoint",
                "command_line",
                "dataset_hash",
                "config_hash",
            ],
        ),
        runtime_fingerprint=_runtime_fingerprint_payload(
            "stage2_real_dataset_validation",
            entrypoint="/workspace/project/results/stage2/generated/report_only_stage2.py",
            command_line="python report_only_stage2.py --artifact-only --report-only",
        ),
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["stage_transition_candidate"] is False
    assert stage_state["next_action"] == "revise_hypothesis_faithful_implementation"
    assert "forbidden_substitution_detected=True" in evidence
    assert "stage2_scientific_path_gate_failed=True" in evidence


def test_stage2_pass_summary_negated_proxy_phrase_does_not_trigger_false_block():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message=(
            "Pass for Stage 2 implementation review: the inspected runnable path "
            "executes the real-data ESMFold-plus-local-memory experiment on a "
            "traceable time-split low-homology PDB panel, trains the explicit "
            "pair-bias adapter, and reports the resulting signals without falling "
            "back to a proxy-only placeholder path."
        ),
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={
            "verdict": "pass",
            "round_limit_reached": False,
            "gate_status": "passed",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
        validation_design_review=_validation_design_review_payload(
            "stage2_real_dataset_validation",
            runtime_evidence_required=[
                "entrypoint",
                "command_line",
                "dataset_hash",
                "config_hash",
            ],
        ),
        runtime_fingerprint=_runtime_fingerprint_payload(
            "stage2_real_dataset_validation",
            entrypoint="/workspace/project/results/stage2/generated/run_stage2.py",
            command_line="python run_stage2.py --real-data",
        ),
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == "complete_stage2_real_dataset_validation"
    assert "forbidden_substitution_detected=False" in evidence
    assert "stage2_host_method_gate_failed=False" in evidence
    assert "stage2_scientific_path_gate_failed=False" in evidence
    assert "transition_phase_only_remaining=True" in evidence


def test_stage2_can_transition_when_hypothesis_faithfulness_gate_is_disabled(
    monkeypatch,
):
    monkeypatch.setattr(
        ExperimentConfig,
        "ENFORCE_STAGE2_HYPOTHESIS_FAITHFULNESS",
        False,
    )
    artifact_probe = _base_stage2_artifact_probe()
    artifact_probe["details"]["run_manifest_json"]["stage_evidence"][
        "hypothesis_faithful_validation"
    ] = {
        "status": "failed_method_faithfulness",
        "core_hypothesis_components": [
            "time-split local geometric memory",
        ],
        "executed_components": [
            "time-split local geometric memory",
        ],
        "missing_critical_components": [
            "esmfold_pair_bias_injection",
        ],
        "proxy_or_placeholder_components": [
            "surrogate_pair_model",
        ],
        "evidence": {
            "entrypoints": ["/workspace/project/results/stage2/generated/run_stage2.py"],
            "metrics": ["tm_score"],
        },
        "summary": (
            "Runnable path is still not hypothesis-faithful, "
            "but the gate is disabled for this run."
        ),
    }

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 artifacts refreshed with rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
            "gate_status": "exhausted",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )
    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert stage_state["stage_transition_candidate"] is True
    assert stage_state["next_action"] == "complete_stage2_real_dataset_validation"
    assert "hypothesis_faithfulness_gate_enabled=False" in evidence
    assert "hypothesis_faithfulness_satisfied=False" in evidence
    assert "hypothesis_faithfulness_gate_satisfied=True" in evidence
    assert "transition_phase_only_remaining=True" in evidence


def test_stage2_missing_run_manifest_prefers_artifact_generation_before_hypothesis_repair():
    artifact_probe = _base_stage2_artifact_probe()
    artifact_probe["ready"] = False
    artifact_probe["missing"] = ["run_manifest_json", "report_md"]
    artifact_probe["invalid"] = ["dataset_manifest_json"]
    artifact_probe["details"]["dataset_manifest_json"]["ready"] = False
    artifact_probe["details"]["dataset_manifest_json"]["error"] = (
        "stage_name_mismatch:stage1_basic_validation->stage2_real_dataset_validation"
    )
    artifact_probe["details"]["run_manifest_json"] = {
        "present": False,
        "parsed": False,
        "ready": False,
        "stage_evidence_ready": False,
        "stage_evidence_missing_fields": [],
        "validation_errors": [],
    }
    artifact_probe["details"]["report_md"] = {
        "present": False,
        "parsed": False,
        "ready": False,
    }

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 dataset manifest refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "artifact_validation",
                "stage_transition",
            ],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["next_action"] == "generate_missing_stage2_artifacts"
    assert "stage2_manifest_contract_gap=True" in evidence
    assert "stage2_artifact_validation_gap=False" in evidence
    assert "hypothesis_faithful_validation_gap=False" in evidence


def test_stage2_fixed_pool_noncompliance_triggers_dataset_switch_when_id_drifts_but_name_matches():
    artifact_probe = _base_stage2_artifact_probe()
    artifact_probe["details"]["dataset_manifest_json"]["data_source"] = {
        "source": "ai4s_datasets",
        "dataset_name": "protein_structures",
        "dataset_id": "4AKE_1AKE_chain_split",
    }
    artifact_probe["details"]["dataset_manifest_json"]["dataset_name"] = "protein_structures"

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="Stage 2 metrics and manifests refreshed",
        all_errors=[],
        dataset_selection={
            "status": "completed",
            "current_source": "ai4s_datasets",
            "selected_source": "ai4s_datasets",
            "source_order": ["ai4s_datasets", "huggingface", "openml", "uci"],
            "candidate_pool": {
                "ai4s_datasets": [
                    {
                        "source": "ai4s_datasets",
                        "dataset_name": "protein_structures",
                        "dataset_id": "ai4s_datasets::protein_structures",
                    }
                ]
            },
        },
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": [
                "artifact_validation",
                "stage_transition",
            ],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage2_real_dataset_validation"]["evidence"]
    )

    assert stage_state["next_action"] == "switch_to_real_small_dataset"
    assert "fixed_candidate_pool_compliant=False" in evidence


def test_host_summary_prefers_canonical_stage_snapshot_next_action():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        )["details"]},
        artifact_probe_summary=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        supervision_state={},
        supervision_decision={
            "next_action": "force_required_artifact_generation",
        },
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "probe://run_manifest_json", "report_md": "probe://report_md"},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert summary["next_recommended_action"] == "complete_stage3_systematic_tuning"


def test_host_summary_preserves_canonical_transition_candidate_without_exit_ready_fallback():
    artifact_probe = _base_stage3_artifact_probe(
        validator_status="passed",
        validator_exit_code=0,
    )
    summary = build_host_experiment_state_summary(
        stage_snapshot={
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
            "next_action": "continue_stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        supervision_state={},
        supervision_decision={
            "next_action": "complete_stage3_systematic_tuning",
        },
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "probe://run_manifest_json", "report_md": "probe://report_md"},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert summary["stage_transition_candidate"] is False
    assert summary["next_recommended_action"] == "continue_stage3_systematic_tuning"
    assert summary["host_transition_gate"]["stage_transition_candidate"] is False
    assert summary["host_transition_gate"]["next_action"] == "continue_stage3_systematic_tuning"
    assert summary["host_transition_gate"]["gate_status"] == "blocked"


def test_stage3_baseline_shape_gap_routes_to_repair_shape_action():
    artifact_probe = _base_stage3_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["run_manifest_json"]
    run_manifest = artifact_probe["details"]["run_manifest_json"]
    run_manifest["ready"] = False
    run_manifest["stage_evidence_ready"] = False
    run_manifest["stage_evidence_missing_fields"] = ["baseline_comparison"]
    run_manifest["validation_errors"] = [
        "stage3_systematic_tuning_baseline_comparison_candidate_origin_invalid"
    ]
    run_manifest["validation_ready"] = False

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="stage3 artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["artifact_validation", "stage_transition"],
        },
    )

    assert stage_state["next_action"] == "repair_stage3_baseline_comparison_shape"
    assert stage_state["stage_transition_candidate"] is False


def test_stage3_validation_capture_gap_routes_to_finalize_validation_capture_action():
    artifact_probe = _base_stage3_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["run_manifest_json"]
    run_manifest = artifact_probe["details"]["run_manifest_json"]
    run_manifest["ready"] = False
    run_manifest["stage_evidence_ready"] = True
    run_manifest["stage_evidence_missing_fields"] = []
    run_manifest["validation_ready"] = False
    run_manifest["validation_missing_fields"] = [
        "validator_status",
        "validator_exit_code",
    ]
    run_manifest["validation_errors"] = [
        "stage3_systematic_tuning_validation_missing_validator_status",
        "stage3_systematic_tuning_validation_missing_validator_exit_code",
    ]

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="stage3 validator rerun pending",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["artifact_validation", "stage_transition"],
        },
    )

    assert stage_state["next_action"] == "finalize_stage3_validation_capture"
    assert stage_state["stage_transition_candidate"] is False


def test_stage4_validation_capture_gap_routes_to_finalize_validation_capture_action():
    artifact_probe = _base_stage4_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["run_manifest_json"]
    run_manifest = artifact_probe["details"]["run_manifest_json"]
    run_manifest["ready"] = False
    run_manifest["stage_evidence_ready"] = True
    run_manifest["stage_evidence_missing_fields"] = []
    run_manifest["validation_ready"] = False
    run_manifest["validation_missing_fields"] = [
        "validator_status",
        "validator_exit_code",
    ]
    run_manifest["validation_errors"] = [
        "stage4_research_exploration_validation_missing_validator_status",
        "stage4_research_exploration_validation_missing_validator_exit_code",
    ]

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="stage4 validator rerun pending",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage4_research_exploration",
        previous_stage_state={
            "current_stage": "stage4_research_exploration",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["artifact_validation", "stage_transition"],
        },
    )

    assert stage_state["next_action"] == "finalize_stage4_validation_capture"
    assert stage_state["stage_transition_candidate"] is False


def test_stage5_validation_capture_gap_routes_to_finalize_validation_capture_action():
    artifact_probe = _base_stage5_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["run_manifest_json"]
    run_manifest = artifact_probe["details"]["run_manifest_json"]
    run_manifest["ready"] = False
    run_manifest["stage_evidence_ready"] = True
    run_manifest["stage_evidence_missing_fields"] = []
    run_manifest["validation_ready"] = False
    run_manifest["validation_missing_fields"] = [
        "validator_status",
        "validator_exit_code",
    ]
    run_manifest["validation_errors"] = [
        "stage5_component_ablation_validation_missing_validator_status",
        "stage5_component_ablation_validation_missing_validator_exit_code",
    ]

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="stage5 validator rerun pending",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage5_component_ablation",
        previous_stage_state={
            "current_stage": "stage5_component_ablation",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["artifact_validation", "stage_transition"],
        },
    )

    assert stage_state["next_action"] == "finalize_stage5_validation_capture"
    assert stage_state["stage_transition_candidate"] is False


def test_host_summary_does_not_guess_next_action_without_canonical_stage_snapshot():
    summary = build_host_experiment_state_summary(
        stage_snapshot={},
        artifact_validation_summary={"details": {}},
        artifact_probe_summary={
            "ready": False,
            "missing": ["metrics_json"],
            "invalid": ["run_manifest_json"],
            "details": {},
        },
        supervision_state={},
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={},
        execution_status="running",
        runtime_status="failed",
        artifact_status="invalid",
        metric_status="missing",
    )

    assert summary["next_recommended_action"] == ""
    assert summary["canonical_stage_snapshot_available"] is False
    assert summary["current_stage"] == "stage1_basic_validation"
    assert summary["completed_stages"] == []


def test_host_summary_does_not_promote_stage_progress_without_canonical_stage_snapshot():
    summary = build_host_experiment_state_summary(
        stage_snapshot={},
        artifact_validation_summary={
            "details": {
                "run_manifest_json": {
                    "validation": {"ready": True},
                }
            }
        },
        artifact_probe_summary={
            "ready": True,
            "missing": [],
            "invalid": [],
            "details": {
                "run_manifest_json": {
                    "validation": {"ready": True},
                }
            },
        },
        supervision_state={},
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
        },
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert summary["canonical_stage_snapshot_available"] is False
    assert summary["current_stage"] == "stage1_basic_validation"
    assert summary["completed_stages"] == []
    assert summary["stage_status"]["stage1_basic_validation"]["status"] == "in_progress"
    assert summary["stage_status"]["stage2_real_dataset_validation"]["status"] == "pending"


def test_host_summary_stage5_fallback_evidence_surfaces_run_manifest_readiness_when_validation_capture_is_stale():
    artifact_probe = _base_stage5_artifact_probe(
        validator_status="pending",
        validator_exit_code=None,
    )
    artifact_probe["ready"] = False
    artifact_probe["invalid"] = ["run_manifest_json"]
    run_manifest = artifact_probe["details"]["run_manifest_json"]
    run_manifest["ready"] = False
    run_manifest["validation_ready"] = False
    run_manifest["validation_errors"] = [
        "validation_report_stale_against_current_stage_artifacts"
    ]

    summary = build_host_experiment_state_summary(
        stage_snapshot={"current_stage": "stage5_component_ablation"},
        artifact_validation_summary={"details": artifact_probe["details"]},
        artifact_probe_summary=artifact_probe,
        supervision_state={},
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "probe://run_manifest_json", "report_md": "probe://report_md"},
        execution_status="running",
        runtime_status="incomplete",
        artifact_status="invalid",
        metric_status="valid",
    )

    evidence = summary["stage_status"]["stage5_component_ablation"]["evidence"]
    assert "run_manifest_ready=False" in evidence
    assert "run_manifest_stage_evidence_ready=True" in evidence
    assert "ablation_table_present=True" in evidence
    assert summary["stage_status"]["stage5_component_ablation"]["status"] != "completed"


def test_stage3_validator_gate_uses_host_validated_ready_flag_when_present():
    artifact_probe = _base_stage3_artifact_probe(
        validator_status="passed",
        validator_exit_code=0,
    )
    artifact_probe["details"]["run_manifest_json"]["validation"]["ready"] = False

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=artifact_probe,
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": True,
            "missing_required_phase_records": [],
        },
    )

    evidence = "\n".join(
        stage_state["stage_status"]["stage3_systematic_tuning"]["evidence"]
    )

    assert stage_state["current_stage_exit_ready"] is False
    assert "validator_ready=False" in evidence
    assert "composed_exit_gate_ready=False" in evidence


def test_host_summary_uses_composed_exit_gate_from_stage_snapshot_evidence():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="pending",
            validator_exit_code=None,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={"verdict": "pass", "round_limit_reached": False},
        stage_phase_sequence={
            "sequence_ready": True,
            "missing_required_phase_records": [],
        },
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage3_artifact_probe(
            validator_status="pending",
            validator_exit_code=None,
        )["details"]},
        artifact_probe_summary=_base_stage3_artifact_probe(
            validator_status="pending",
            validator_exit_code=None,
        ),
        supervision_state={},
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "probe://run_manifest_json", "report_md": "probe://report_md"},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    gate_status = {
        item["gate"]: item["status"] for item in summary["stage_exit_gates"]
    }

    assert summary["current_stage_exit_ready"] is False
    assert summary["stage_transition_candidate"] is False
    assert gate_status["validator_ready"] == "blocked"
    assert gate_status["composed_exit_gate_ready"] == "blocked"


def test_host_summary_reports_exhausted_reviewer_gate_state():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": True,
            "gate_status": "exhausted",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        )["details"]},
        artifact_probe_summary=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        supervision_state={
            "implementation_fit_review": {
                "stages": {
                    "stage3_systematic_tuning": {
                        "latest_result": {
                            "findings_verdict": "revise",
                            "verdict": "revise",
                            "gate_status": "exhausted",
                            "round_limit_reached": True,
                            "summary": "Stage 3 still tunes the wrong Stage 2 baseline.",
                            "blocking_issues": [
                                "Stage 3 still imports the retrieval-conditioned Stage 2 baseline."
                            ],
                            "required_changes": [
                                "Tune the hypothesis-faithful Stage 2 architecture instead."
                            ],
                        }
                    }
                }
            }
        },
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "probe://run_manifest_json", "report_md": "probe://report_md"},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    review_gate = next(
        item for item in summary["stage_exit_gates"] if item["gate"] == "review_gate_ready"
    )

    assert summary["implementation_review"]["findings_verdict"] == "revise"
    assert summary["implementation_review"]["gate_status"] == "exhausted"
    assert review_gate["status"] == "ready"
    assert review_gate["note"] == "exhausted"


def test_host_summary_ignores_stale_passed_gate_status_when_review_verdict_is_revise():
    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_message="tuning artifacts refreshed",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage3_systematic_tuning",
        previous_stage_state={
            "current_stage": "stage3_systematic_tuning",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
            ],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": False,
            "gate_status": "passed",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["stage_transition"],
        },
    )

    summary = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        )["details"]},
        artifact_probe_summary=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        supervision_state={
            "implementation_fit_review": {
                "stages": {
                    "stage3_systematic_tuning": {
                        "latest_result": {
                            "verdict": "revise",
                            "gate_status": "passed",
                            "round_limit_reached": False,
                            "summary": "Stage 3 still tunes the wrong Stage 2 baseline.",
                            "blocking_issues": [
                                "Stage 3 still imports the retrieval-conditioned Stage 2 baseline."
                            ],
                            "required_changes": [
                                "Tune the hypothesis-faithful Stage 2 architecture instead."
                            ],
                        }
                    }
                }
            }
        },
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={"run_manifest_json": "probe://run_manifest_json", "report_md": "probe://report_md"},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    review_gate = next(
        item for item in summary["stage_exit_gates"] if item["gate"] == "review_gate_ready"
    )

    assert summary["implementation_review"]["gate_status"] == "blocked"
    assert review_gate["status"] == "blocked"
    assert review_gate["note"] == "blocked"


def test_result_assessor_marks_stage2_reviewer_block_as_untruthful_config():
    class _StubResultAnalyzer:
        @staticmethod
        def analyze_experiment_result(result):
            metrics = (
                result.get("metrics", {})
                if isinstance(result.get("metrics", {}), dict)
                else {}
            )
            return {
                "metrics": metrics,
                "metrics_source": "result.metrics",
                "analysis": "stub",
                "result_file": "",
                "artifact_summary": {},
                "scientific_assessment": {
                    "technical_success": True,
                    "authentic_real_data": True,
                    "config_truthful": True,
                    "domain_relevant_data": True,
                    "domain_relevance": {"required": False, "relevant": True},
                    "scientific_useful": True,
                    "verdict": "scientifically_useful",
                    "target_metric": "rmsd_mean",
                    "target_value": 4.2,
                    "metrics": metrics,
                    "issues": [],
                    "recommendations": [],
                },
            }

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={
            "verdict": "revise",
            "round_limit_reached": False,
            "gate_status": "blocked",
        },
        stage_phase_sequence={
            "sequence_ready": False,
            "missing_required_phase_records": ["artifact_validation", "stage_transition"],
        },
    )
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "verdict": "revise",
                        "gate_status": "blocked",
                        "round_limit_reached": False,
                        "summary": "The executed method is still a proxy path.",
                        "blocking_issues": [
                            "The executed path is proxy-only rather than hypothesis-faithful."
                        ],
                        "required_changes": [
                            "Replace the proxy path with the reviewer-required hypothesis-faithful path."
                        ],
                    }
                }
            }
        }
    }
    experiment_state = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage2_artifact_probe()["details"]},
        artifact_probe_summary=_base_stage2_artifact_probe(),
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
            "data_source": {
                "source": "ai4s_datasets",
                "dataset_name": "protein_structures",
                "is_synthetic": False,
            },
        },
        execution_status="completed",
        runtime_status="completed",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    analysis = ResultAssessor(
        result_analyzer=_StubResultAnalyzer(),
    ).assess_execution_stage(
        execution_stage={
            "analysis_ready": True,
            "status": "completed",
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
            "latest_agent_message": "rmsd_mean=4.2",
            "latest_error": "",
            "metrics": {"rmsd_mean": 4.2},
            "artifacts": {
                "data_source": {
                    "source": "ai4s_datasets",
                    "dataset_name": "protein_structures",
                    "is_synthetic": False,
                }
            },
            "artifact_root": "probe://artifact_root",
            "stage_snapshot": stage_state,
            "experiment_state": experiment_state,
        },
        objective_context={},
        domain="protein_structure",
    )

    scientific_assessment = analysis["scientific_assessment"]
    objective_assessment = analysis["objective_assessment"]

    assert scientific_assessment["technical_success"] is True
    assert scientific_assessment["config_truthful"] is False
    assert scientific_assessment["scientific_useful"] is False
    assert scientific_assessment["verdict"] == "untruthful_config_result"
    assert (
        "implementation_review_blocked_hypothesis_faithfulness"
        in scientific_assessment["issues"]
    )
    assert objective_assessment["config_truthful"] is False
    assert "config_not_truthful" in objective_assessment["blocking_issues"]
    assert "stage2_exit_criteria_not_satisfied" in objective_assessment["blocking_issues"]
    assert analysis["scientific_completion_ready"] is False
    assert analysis["status"] == "failed_validation"


def test_result_assessor_allows_stage2_reviewer_exhaustion_release_to_remain_truthful():
    class _StubResultAnalyzer:
        @staticmethod
        def analyze_experiment_result(result):
            metrics = (
                result.get("metrics", {})
                if isinstance(result.get("metrics", {}), dict)
                else {}
            )
            return {
                "metrics": metrics,
                "metrics_source": "result.metrics",
                "analysis": "stub",
                "result_file": "",
                "artifact_summary": {},
                "scientific_assessment": {
                    "technical_success": True,
                    "authentic_real_data": True,
                    "config_truthful": True,
                    "domain_relevant_data": True,
                    "domain_relevance": {"required": False, "relevant": True},
                    "scientific_useful": True,
                    "verdict": "scientifically_useful",
                    "target_metric": "rmsd_mean",
                    "target_value": 4.2,
                    "metrics": metrics,
                    "issues": [],
                    "recommendations": [],
                },
            }

    stage_state = ExperimentStateMachine.assess_stage_state(
        artifact_probe=_base_stage2_artifact_probe(),
        latest_message="rmsd_mean=4.2",
        all_errors=[],
        dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
        domain="protein_structure",
        requested_stage="stage2_real_dataset_validation",
        previous_stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "completed_stages": ["stage1_basic_validation"],
        },
        implementation_review={
            "findings_verdict": "revise",
            "verdict": "revise",
            "round_limit_reached": True,
            "gate_status": "exhausted",
        },
        stage_phase_sequence={
            "sequence_ready": True,
            "recorded_sequence": [
                "implementation_review",
                "artifact_validation",
                "stage_transition",
            ],
            "missing_required_phase_records": [],
        },
    )
    assert stage_state["current_stage_exit_ready"] is False

    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "findings_verdict": "revise",
                        "verdict": "revise",
                        "gate_status": "exhausted",
                        "round_limit_reached": True,
                        "summary": "The executed method still has reviewer findings, but the review gate is exhausted.",
                        "blocking_issues": [
                            "The runnable path still has review findings recorded as non-blocking evidence."
                        ],
                        "required_changes": [
                            "Carry the reviewer findings forward as evidence without re-blocking stage control."
                        ],
                    }
                }
            }
        }
    }
    experiment_state = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": _base_stage2_artifact_probe()["details"]},
        artifact_probe_summary=_base_stage2_artifact_probe(),
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={
            "metrics_json": "probe://metrics_json",
            "dataset_manifest_json": "probe://dataset_manifest_json",
            "run_manifest_json": "probe://run_manifest_json",
            "report_md": "probe://report_md",
            "data_source": {
                "source": "ai4s_datasets",
                "dataset_name": "protein_structures",
                "is_synthetic": False,
            },
        },
        execution_status="completed",
        runtime_status="completed",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    analysis = ResultAssessor(
        result_analyzer=_StubResultAnalyzer(),
    ).assess_execution_stage(
        execution_stage={
            "analysis_ready": True,
            "status": "completed",
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
            "latest_agent_message": "rmsd_mean=4.2",
            "latest_error": "",
            "metrics": {"rmsd_mean": 4.2},
            "artifacts": {
                "data_source": {
                    "source": "ai4s_datasets",
                    "dataset_name": "protein_structures",
                    "is_synthetic": False,
                }
            },
            "artifact_root": "probe://artifact_root",
            "stage_snapshot": stage_state,
            "experiment_state": experiment_state,
        },
        objective_context={},
        domain="protein_structure",
    )

    scientific_assessment = analysis["scientific_assessment"]
    objective_assessment = analysis["objective_assessment"]

    assert scientific_assessment["technical_success"] is True
    assert scientific_assessment["config_truthful"] is True
    assert scientific_assessment["scientific_useful"] is True
    assert scientific_assessment["verdict"] == "scientifically_useful"
    assert (
        "implementation_review_blocked_hypothesis_faithfulness"
        not in scientific_assessment["issues"]
    )
    assert objective_assessment["config_truthful"] is True
    assert "config_not_truthful" not in objective_assessment["blocking_issues"]
    assert "stage2_exit_criteria_not_satisfied" not in objective_assessment["blocking_issues"]
    assert analysis["scientific_completion_ready"] is True
    assert analysis["status"] == "completed"


def test_paper_readiness_ignores_reviewer_findings_after_exhausted_gate_release():
    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
        },
        analysis_stage={"status": "completed"},
        stage_snapshot={
            "current_stage": "completed",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
                "stage5_component_ablation",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={
            "implementation_review": {
                "findings_verdict": "revise",
                "verdict": "revise",
                "gate_status": "exhausted",
                "round_limit_reached": True,
            }
        },
        supervision_decision={"allow_paper_entry": True},
    )

    assert readiness["ready"] is True
    assert not any(
        "implementation_review_gate_blocked" in issue
        for issue in readiness["blocking_issues"]
    )


def test_paper_readiness_blocks_when_implementation_review_gate_is_still_blocked(
    monkeypatch,
):
    monkeypatch.setattr(ExperimentConfig, "PAPER_GATE_MODE", "strict")

    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
        },
        analysis_stage={"status": "completed"},
        stage_snapshot={
            "current_stage": "completed",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
                "stage5_component_ablation",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={
            "implementation_review": {
                "findings_verdict": "revise",
                "verdict": "revise",
                "gate_status": "blocked",
                "round_limit_reached": False,
            }
        },
        supervision_decision={"allow_paper_entry": True},
    )

    assert readiness["ready"] is False
    assert "implementation_review_gate_blocked:blocked:revise" in readiness[
        "blocking_issues"
    ]


def test_paper_readiness_blocks_on_supervisor_gate_in_strict_mode(monkeypatch):
    monkeypatch.setattr(ExperimentConfig, "PAPER_GATE_MODE", "strict")

    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
        },
        analysis_stage={"status": "completed"},
        stage_snapshot={
            "current_stage": "completed",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
                "stage5_component_ablation",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={},
        supervision_decision={"allow_paper_entry": False},
    )

    assert readiness["ready"] is False
    assert readiness["paper_gate_mode"] == "strict"
    assert readiness["ignored_blocking_issues"] == []
    assert "supervisor_has_not_allowed_paper_entry" in readiness["blocking_issues"]


def test_paper_readiness_allows_supervisor_gate_override_in_loose_mode(monkeypatch):
    monkeypatch.setattr(ExperimentConfig, "PAPER_GATE_MODE", "loose")

    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
        },
        analysis_stage={"status": "completed"},
        stage_snapshot={
            "current_stage": "completed",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
                "stage5_component_ablation",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={},
        supervision_decision={"allow_paper_entry": False},
    )

    assert readiness["ready"] is True
    assert readiness["paper_gate_mode"] == "loose"
    assert readiness["blocking_issues"] == []
    assert readiness["ignored_blocking_issues"] == [
        "supervisor_has_not_allowed_paper_entry"
    ]


def test_paper_readiness_loose_mode_ignores_stage5_review_and_analysis_blockers(
    monkeypatch,
):
    monkeypatch.setattr(ExperimentConfig, "PAPER_GATE_MODE", "loose")

    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "valid",
        },
        analysis_stage={"status": "pending"},
        stage_snapshot={
            "current_stage": "stage5_component_ablation",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={
            "implementation_review": {
                "findings_verdict": "revise",
                "verdict": "revise",
                "gate_status": "blocked",
                "round_limit_reached": False,
            }
        },
        supervision_decision={"allow_paper_entry": False},
    )

    assert readiness["ready"] is True
    assert readiness["blocking_issues"] == []
    assert set(readiness["ignored_blocking_issues"]) == {
        "analysis_stage_not_completed:pending",
        "required_paper_entry_stage_not_completed:stage5_component_ablation",
        "implementation_review_gate_blocked:blocked:revise",
        "supervisor_has_not_allowed_paper_entry",
    }


def test_paper_readiness_loose_mode_keeps_runtime_and_artifact_blockers(
    monkeypatch,
):
    monkeypatch.setattr(ExperimentConfig, "PAPER_GATE_MODE", "loose")

    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "failed",
            "artifact_status": "invalid",
            "metric_status": "invalid",
        },
        analysis_stage={"status": "pending"},
        stage_snapshot={
            "current_stage": "stage5_component_ablation",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={
            "implementation_review": {
                "findings_verdict": "revise",
                "verdict": "revise",
                "gate_status": "blocked",
                "round_limit_reached": False,
            }
        },
        supervision_decision={"allow_paper_entry": False},
    )

    assert readiness["ready"] is False
    assert "runtime_not_completed:failed" in readiness["blocking_issues"]
    assert "artifact_status_not_schema_valid:invalid" in readiness["blocking_issues"]
    assert "metric_status_not_valid:invalid" in readiness["blocking_issues"]
    assert "analysis_stage_not_completed:pending" in readiness["ignored_blocking_issues"]
    assert (
        "required_paper_entry_stage_not_completed:stage5_component_ablation"
        in readiness["ignored_blocking_issues"]
    )
    assert (
        "implementation_review_gate_blocked:blocked:revise"
        in readiness["ignored_blocking_issues"]
    )


def test_paper_readiness_accepts_validated_metric_status_alias():
    readiness = assess_paper_readiness(
        execution_stage={
            "runtime_status": "completed",
            "artifact_status": "schema_valid",
            "metric_status": "validated",
        },
        analysis_stage={"status": "completed"},
        stage_snapshot={
            "current_stage": "completed",
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
                "stage5_component_ablation",
            ],
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
        },
        experiment_state_summary={},
        supervision_decision={"allow_paper_entry": True},
    )

    assert readiness["ready"] is True
    assert readiness["metric_status"] == "valid"
    assert not any(
        issue.startswith("metric_status_not_valid:")
        for issue in readiness["blocking_issues"]
    )


def test_select_request_routes_scientific_stage_gap_to_continue_not_finalize():
    stage_state = {
        "current_stage": "stage3_systematic_tuning",
        "candidate_next_stage": "stage4_research_exploration",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "next_action": "persist_best_config",
    }
    artifact_probe = _base_stage3_artifact_probe(
        validator_status="passed",
        validator_exit_code=0,
    )

    request = select_request(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        idle_rounds=10,
        finalize_requested=False,
        idle_rounds_before_finalize=10,
        idle_rounds_before_nudge=5,
        transition_instruction_builder=lambda: "transition stage",
        missing_artifact_instruction_builder=lambda: "write missing artifacts",
        numeric_metrics_instruction_builder=lambda: "write metrics",
        switch_real_dataset_instruction_builder=lambda: "switch dataset",
        switch_domain_relevant_dataset_instruction_builder=lambda: "switch domain dataset",
        restore_real_dataset_instruction_builder=lambda: "restore real dataset validation",
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={},
    )

    assert request is not None
    assert request["intent"] == "continue"
    assert request["work_intent"] == "nudge"
    assert (
        request["phase_reason"]
        == "idle_round_threshold_reached_continue_instruction_sent"
    )
    assert not ExperimentStateMachine.should_request_structured_finalize_now(
        stage_state,
        artifact_probe,
    )


def test_select_request_uses_findings_verdict_only_payload_for_review_blocking():
    stage_state = {
        "current_stage": "stage3_systematic_tuning",
        "candidate_next_stage": "stage4_research_exploration",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "next_action": "persist_best_config",
    }

    request = select_request(
        stage_state=stage_state,
        artifact_probe=_base_stage3_artifact_probe(
            validator_status="passed",
            validator_exit_code=0,
        ),
        latest_errors=[],
        idle_rounds=0,
        finalize_requested=False,
        idle_rounds_before_finalize=10,
        idle_rounds_before_nudge=5,
        transition_instruction_builder=lambda: "transition stage",
        missing_artifact_instruction_builder=lambda: "write missing artifacts",
        numeric_metrics_instruction_builder=lambda: "write metrics",
        switch_real_dataset_instruction_builder=lambda: "switch dataset",
        switch_domain_relevant_dataset_instruction_builder=lambda: "switch domain dataset",
        restore_real_dataset_instruction_builder=lambda: "restore real dataset validation",
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "implementation_review": {
                "findings_verdict": "revise",
                "round_limit_reached": False,
            }
        },
    )

    assert request is not None
    assert request["intent"] == "repair"
    assert request["phase"] == "implementation_review"
    assert request["phase_reason"] == "implementation_fit_review_failed"


def test_select_request_uses_finalize_only_for_completed_run_packaging_boundary():
    stage_state = {
        "current_stage": "stage5_component_ablation",
        "candidate_next_stage": "completed",
        "current_stage_exit_ready": True,
        "stage_transition_candidate": False,
        "next_action": "return_structured_experiment_result",
        "supervisor_allow_paper_entry": True,
    }
    artifact_probe = _base_stage5_artifact_probe(
        validator_status="passed",
        validator_exit_code=0,
    )

    request = select_request(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        idle_rounds=0,
        finalize_requested=False,
        idle_rounds_before_finalize=10,
        idle_rounds_before_nudge=5,
        transition_instruction_builder=lambda: "transition stage",
        missing_artifact_instruction_builder=lambda: "write missing artifacts",
        numeric_metrics_instruction_builder=lambda: "write metrics",
        switch_real_dataset_instruction_builder=lambda: "switch dataset",
        switch_domain_relevant_dataset_instruction_builder=lambda: "switch domain dataset",
        restore_real_dataset_instruction_builder=lambda: "restore real dataset validation",
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={},
    )

    assert ExperimentStateMachine.should_finalize_completed_run(stage_state)
    assert ExperimentStateMachine.should_request_structured_finalize_now(
        stage_state,
        artifact_probe,
    )
    assert request is not None


def test_should_finalize_completed_run_uses_completed_stage_action_contract(monkeypatch):
    monkeypatch.setattr(
        "core.experiment_state_machine.get_stage_continue_action",
        lambda stage, fallback="continue_current_stage": (
            "host_contract_completed_finalize"
            if str(stage) == "completed"
            else fallback
        ),
    )

    assert ExperimentStateMachine.should_finalize_completed_run(
        {
            "current_stage": "stage5_component_ablation",
            "candidate_next_stage": "completed",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
            "next_action": "host_contract_completed_finalize",
            "supervisor_allow_paper_entry": False,
        }
    ) is True


def test_apply_supervision_decision_uses_completed_stage_action_contract_for_terminal_handoff(
    monkeypatch,
):
    monkeypatch.setattr(
        "core.experiment_state_machine.get_stage_continue_action",
        lambda stage, fallback="continue_current_stage": (
            "host_contract_completed_finalize"
            if str(stage) == "completed"
            else fallback
        ),
    )

    transitioned = ExperimentStateMachine.apply_supervision_decision(
        {
            "current_stage": "stage5_component_ablation",
            "candidate_next_stage": "completed",
            "next_action": "complete_stage5_component_ablation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": True,
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
            ],
        },
        {
            "allow_stage_exit": True,
            "allow_paper_entry": False,
            "current_stage": "stage5_component_ablation",
            "next_stage": "completed",
            "next_action": "complete_stage5_component_ablation",
        },
    )

    assert transitioned["current_stage"] == "stage5_component_ablation"
    assert transitioned["candidate_next_stage"] == "completed"
    assert transitioned["current_stage_exit_ready"] is True
    assert transitioned["next_action"] == "host_contract_completed_finalize"
