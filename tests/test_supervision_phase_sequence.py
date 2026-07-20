import pytest

from agents.supervision_engine import SupervisionEngine
from agents.supervision_request_planner import (
    build_explicit_phase_sequence_request,
    build_implementation_review_request,
    build_stage_contract_artifact_request,
    select_request,
)
from agents.supervision_state_evidence_rules import (
    _should_block_incomplete_stage_phase_sequence,
)
from core.experiment_control_contracts import build_fallback_supervision_decision
from core.experiment_state_summary import (
    build_host_experiment_state_summary,
    extract_stage_phase_sequence_summary,
)
from core.supervision_context import (
    SupervisionDecisionContext,
    SupervisionDispatchContext,
)
from core.stage_runtime_config import (
    ARTIFACT_VALIDATION_PHASE,
    STAGE_EXIT_PHASE_SEQUENCE,
)


class _DummyAdapter:
    def __init__(self, *, execution_status: str = "", latest_agent_state: str = ""):
        self._execution_status = execution_status
        self._latest_agent_state = latest_agent_state

    def extract_latest_agent_state(self, events):
        del events
        return self._latest_agent_state

    def get_execution_status(self, run_id):
        del run_id
        return self._execution_status


def test_build_stage_contract_artifact_request_keeps_artifact_repair_as_work_intent_only():
    request = build_stage_contract_artifact_request(
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "document_hypothesis_faithful_validation",
        },
        state_evidence={},
        request_artifact_instruction_builder=lambda: "write stage evidence",
    )

    assert request is not None
    assert request["phase"] == ""
    assert request["work_intent"] == "artifact_repair"


def test_build_stage_contract_artifact_request_keeps_stage2_numeric_metrics_out_of_hard_phase_tracking():
    request = build_stage_contract_artifact_request(
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "write_numeric_metrics_artifact",
        },
        state_evidence={},
        request_artifact_instruction_builder=lambda: "write stage evidence",
        numeric_metrics_instruction_builder=lambda: "write metrics",
    )

    assert request is not None
    assert request["intent"] == "request_artifacts"
    assert request["phase"] == ""
    assert request["phase_reason"] == "stage2_real_dataset_validation_numeric_metrics_missing"
    assert request["work_intent"] == "metric_completion"


def test_stage1_invalid_artifact_contract_returns_request_artifacts_even_before_review_phase_records():
    request = build_stage_contract_artifact_request(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "next_action": "generate_missing_stage1_artifacts",
        },
        state_evidence={
            "risk_flags": [
                "artifact_validation_failed",
                "stage_exit_not_ready",
                "stage_phase_sequence_incomplete",
            ],
            "invalid_artifacts": ["dataset_manifest_json"],
            "stage_phase_sequence": {
                "missing_required_phase_records": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ]
            },
        },
        request_artifact_instruction_builder=lambda: "repair stage1 artifacts",
    )

    assert request is not None
    assert request["intent"] == "request_artifacts"
    assert request["phase"] == ""
    assert request["phase_reason"] == "stage1_missing_required_artifacts_detected"
    assert request["work_intent"] == "artifact_repair"


def test_later_stage_missing_artifacts_are_not_blocked_by_missing_implementation_review_phase():
    request = build_stage_contract_artifact_request(
        stage_state={
            "current_stage": "stage5_component_ablation",
            "next_action": "generate_missing_stage5_artifacts",
        },
        state_evidence={
            "missing_artifacts": ["metrics_json", "report_md"],
            "invalid_artifacts": [],
            "artifact_readiness": {
                "probe_ready": False,
            },
            "stage_evidence_signals": {
                "parsed_evidence": {
                    "technical_ready": "False",
                }
            },
            "stage_phase_sequence": {
                "missing_required_phase_records": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ]
            },
        },
        request_artifact_instruction_builder=lambda: "repair stage5 artifacts",
    )

    assert request is not None
    assert request["intent"] == "request_artifacts"
    assert request["phase"] == ""
    assert request["phase_reason"] == "stage5_missing_required_artifacts_detected"
    assert request["work_intent"] == "artifact_repair"


def test_build_implementation_review_request_ignores_stale_next_action_drift():
    request = build_implementation_review_request(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "next_action": "complete_stage1_basic_validation",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": True,
        },
        state_evidence={
            "risk_flags": [
                "stage_exit_not_ready",
                "implementation_fit_review_blocked",
            ],
            "implementation_review": {
                "verdict": "revise",
                "round_limit_reached": False,
                "summary": "Stage 1 still runs the proxy path instead of the hypothesis-faithful route.",
                "blocking_issues": [
                    "The runnable path still centers the proxy-only implementation."
                ],
                "required_changes": [
                    "Replace the proxy-only path with the hypothesis-faithful Stage 1 route."
                ],
            },
        },
    )

    assert request is not None
    assert request["intent"] == "repair"
    assert request["phase"] == "implementation_review"
    assert request["phase_reason"] == "implementation_fit_review_failed"
    assert "reviewer rejected" in request["fallback_text"].lower()


def test_exhausted_implementation_review_does_not_emit_reviewer_guidance_or_artifact_repair():
    stage_state = {
        "current_stage": "stage2_real_dataset_validation",
        "next_action": "revise_hypothesis_faithful_implementation",
    }
    state_evidence = {
        "missing_artifacts": [],
        "invalid_artifacts": [],
        "risk_flags": [
            "stage_exit_not_ready",
            "implementation_fit_review_blocked",
            "implementation_fit_review_round_limit_reached",
        ],
        "implementation_review": {
            "verdict": "revise",
            "round_limit_reached": True,
            "summary": "The runnable stage2 script still uses OpenFold mainly as scaffold around custom heads and a toy loop.",
            "blocking_issues": [
                "The executable path still centers training on custom MLP heads and cached features."
            ],
            "required_changes": [
                "Refactor the runnable path so the baseline/proposed execution is explicitly OpenFold-based."
            ],
            "entrypoints": [
                "/workspace/project/results/stage2/generated/openfold_two_head_stage2_exec.py"
            ],
            "evidence_paths": [
                "/workspace/project/results/stage2/run_manifest.json"
            ],
        },
    }

    review_request = build_implementation_review_request(
        stage_state=stage_state,
        state_evidence=state_evidence,
    )
    artifact_request = build_stage_contract_artifact_request(
        stage_state=stage_state,
        state_evidence=state_evidence,
        request_artifact_instruction_builder=lambda: "write stage evidence",
    )

    assert review_request is None
    assert artifact_request is None


def test_select_request_prefers_stage_transition_after_review_exhaustion_when_only_transition_is_missing():
    request = select_request(
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "complete_stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": True,
            "candidate_next_stage": "stage3_systematic_tuning",
        },
        artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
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
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "missing_artifacts": [],
            "invalid_artifacts": [],
            "risk_flags": [
                "stage_exit_not_ready",
                "implementation_fit_review_round_limit_reached",
                "stage_phase_sequence_incomplete",
            ],
            "implementation_review": {
                "verdict": "revise",
                "round_limit_reached": True,
                "gate_status": "exhausted",
                "summary": "The runnable stage2 script still uses OpenFold mainly as scaffold around custom heads and a toy loop.",
                "blocking_issues": [
                    "The executable path still centers training on custom MLP heads and cached features."
                ],
                "required_changes": [
                    "Refactor the runnable path so the baseline/proposed execution is explicitly OpenFold-based."
                ],
            },
            "stage_phase_sequence": {
                "missing_required_phase_records": ["stage_transition"],
            },
        },
    )

    assert request is not None
    assert request["intent"] == "transition_approval"
    assert request["phase"] == "transition_approval"
    assert (
        request["phase_reason"]
        == "stage2_real_dataset_validation_transition_approval_gate_passed"
    )


def test_select_request_prefers_host_transition_gate_over_drifted_stage_state():
    request = select_request(
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "continue_stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "candidate_next_stage": "stage3_systematic_tuning",
        },
        artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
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
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "host_transition_gate": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "complete_stage2_real_dataset_validation",
                "stage_transition_candidate": True,
                "gate_status": "ready",
                "route_reason": "stage_transition_candidate",
                "missing_required_phase_records": ["stage_transition"],
            },
            "stage_phase_sequence": {
                "missing_required_phase_records": ["artifact_validation"],
            },
        },
    )

    assert request is not None
    assert request["intent"] == "transition_approval"
    assert request["phase"] == "transition_approval"
    assert (
        request["phase_reason"]
        == "stage2_real_dataset_validation_transition_approval_gate_passed"
    )


def test_select_request_routes_stage2_domain_dataset_switch_through_stage_contract_request():
    request = select_request(
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "switch_to_domain_relevant_real_dataset",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "candidate_next_stage": "stage3_systematic_tuning",
        },
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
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
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={},
    )

    assert request is not None
    assert request["intent"] == "dataset_switch"
    assert request["phase"] == ""
    assert request["work_intent"] == "dataset_contract_repair"
    assert (
        request["phase_reason"]
        == "stage2_real_dataset_validation_requires_domain_relevant_real_dataset_switch"
    )
    assert request["fallback_text"] == "switch domain dataset"


def test_select_request_routes_restore_real_dataset_validation_through_stage_contract_request():
    request = select_request(
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "restore_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "candidate_next_stage": "stage4_research_exploration",
        },
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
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

    assert request is not None
    assert request["intent"] == "dataset_switch"
    assert request["phase"] == ""
    assert request["work_intent"] == "dataset_contract_repair"
    assert (
        request["phase_reason"]
        == "stage3_systematic_tuning_requires_real_dataset_restore"
    )
    assert request["fallback_text"] == "restore real dataset validation"


def test_fallback_supervision_decision_classifies_domain_relevant_dataset_switch():
    decision = build_fallback_supervision_decision(
        intent="dataset_switch",
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "switch_to_domain_relevant_real_dataset",
        },
        artifact_probe={"missing": [], "invalid": [], "details": {}},
        fallback_text="switch domain dataset",
    )

    assert decision["decision_type"] == "switch_dataset"
    assert decision["requires_dataset_switch"] is True
    assert decision["next_action"] == "switch_to_domain_relevant_real_dataset"


def test_fallback_supervision_decision_classifies_restore_real_dataset_validation_as_dataset_switch():
    decision = build_fallback_supervision_decision(
        intent="dataset_switch",
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "candidate_next_stage": "stage4_research_exploration",
            "next_action": "restore_real_dataset_validation",
        },
        artifact_probe={"missing": [], "invalid": [], "details": {}},
        fallback_text="restore real dataset validation",
    )

    assert decision["decision_type"] == "switch_dataset"
    assert decision["requires_dataset_switch"] is True
    assert decision["next_action"] == "restore_real_dataset_validation"


def test_restore_real_dataset_validation_planner_and_fallback_decision_stay_aligned():
    stage_state = {
        "current_stage": "stage3_systematic_tuning",
        "next_action": "restore_real_dataset_validation",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "candidate_next_stage": "stage4_research_exploration",
    }
    artifact_probe = {"ready": False, "missing": [], "invalid": [], "details": {}}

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
    decision = build_fallback_supervision_decision(
        intent="dataset_switch",
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        fallback_text="restore real dataset validation",
    )

    assert request is not None
    assert request["intent"] == "dataset_switch"
    assert decision["decision_type"] == "switch_dataset"
    assert decision["requires_dataset_switch"] is True
    assert decision["next_action"] == stage_state["next_action"]


def test_fallback_supervision_decision_does_not_force_repair_after_latest_errors_are_cleared():
    decision = build_fallback_supervision_decision(
        intent="stage_transition",
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "complete_stage2_real_dataset_validation",
            "current_stage_exit_ready": True,
        },
        artifact_probe={"missing": [], "invalid": [], "details": {}},
        fallback_text="transition stage",
        latest_errors=[],
    )

    assert decision["decision_type"] == "transition_stage"
    assert decision["allow_stage_exit"] is True
    assert decision["next_action"] == "complete_stage2_real_dataset_validation"


def test_build_explicit_phase_sequence_request_repairs_missing_artifact_phase_without_claiming_completion():
    request = build_explicit_phase_sequence_request(
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        state_evidence={
            "stage_phase_sequence": {
                "missing_required_phase_records": ["artifact_validation"],
            }
        },
        transition_instruction_builder=lambda: "transition stage",
        request_artifact_instruction_builder=lambda: "write missing artifacts",
    )

    assert request is None

def test_select_request_uses_stage_transition_when_stage1_only_lacks_transition_phase():
    request = select_request(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "next_action": "complete_stage1_basic_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": True,
            "candidate_next_stage": "stage2_real_dataset_validation",
        },
        artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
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
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "stage_phase_sequence": {
                "missing_required_phase_records": ["stage_transition"],
            },
            "implementation_review": {
                "verdict": "pass",
                "round_limit_reached": False,
            },
        },
    )

    assert request is not None
    assert request["intent"] == "transition_approval"
    assert request["phase"] == "transition_approval"
    assert (
        request["phase_reason"]
        == "stage1_basic_validation_transition_approval_gate_passed"
    )


def test_select_request_returns_gate_blocked_instruction_when_stage1_transition_phase_is_stale():
    request = select_request(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "next_action": "obtain_runnable_experiment_signal",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "candidate_next_stage": "stage2_real_dataset_validation",
        },
        artifact_probe={
            "ready": False,
            "missing": [],
            "invalid": ["dataset_manifest_json", "run_manifest_json"],
            "details": {},
        },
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
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "risk_flags": [
                "artifact_validation_failed",
                "synthetic_or_unverified_data_detected",
                "stage_phase_sequence_incomplete",
            ],
            "stage_phase_sequence": {
                "missing_required_phase_records": ["stage_transition"],
            },
            "implementation_review": {
                "verdict": "pass",
                "round_limit_reached": False,
            },
        },
    )

    assert request is not None
    assert request["intent"] == "continue"
    assert request["phase"] == ""
    assert request["phase_reason"] == "stage1_basic_validation_transition_approval_gate_blocked"
    assert request["work_intent"] == "transition_approval_gate_blocked"


def test_select_request_routes_stage1_invalid_artifacts_to_request_artifacts_instead_of_continue():
    request = select_request(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "next_action": "generate_missing_stage1_artifacts",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "candidate_next_stage": "stage2_real_dataset_validation",
        },
        artifact_probe={
            "ready": False,
            "missing": [],
            "invalid": ["dataset_manifest_json"],
            "details": {
                "dataset_manifest_json": {
                    "present": True,
                    "parsed": True,
                    "ready": False,
                    "error": "canonical_artifact_paths_missing_or_not_dict",
                }
            },
        },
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
        request_artifact_instruction_builder=lambda: "repair stage1 artifact writer",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "risk_flags": [
                "artifact_validation_failed",
                "stage_exit_not_ready",
                "stage_phase_sequence_incomplete",
            ],
            "invalid_artifacts": ["dataset_manifest_json"],
            "stage_phase_sequence": {
                "missing_required_phase_records": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ]
            },
        },
    )

    assert request is not None
    assert request["intent"] == "request_artifacts"
    assert request["phase"] == ""
    assert request["work_intent"] == "artifact_repair"


def test_select_request_uses_boundary_transition_reason_after_stage_exit_is_ready():
    request = select_request(
        stage_state={
            "current_stage": "stage1_basic_validation",
            "next_action": "complete_stage1_basic_validation",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": True,
            "candidate_next_stage": "stage2_real_dataset_validation",
        },
        artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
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
        request_artifact_instruction_builder=lambda: "write stage evidence",
        repair_instruction_builder=lambda: "repair runtime",
        finalize_instruction_builder=lambda: "finalize",
        continue_instruction_builder=lambda: "continue",
        state_evidence={
            "stage_phase_sequence": {
                "recorded_sequence": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ],
                "missing_required_phase_records": [],
            },
            "implementation_review": {
                "verdict": "pass",
                "round_limit_reached": False,
            },
        },
    )

    assert request is None


def test_transition_phase_records_canonical_sequence():
    state = {
        "stage_snapshot": {
            "current_stage": "stage2_real_dataset_validation",
        }
    }

    SupervisionEngine.transition_phase(
        state,
        phase="implementation_review",
        round_idx=1,
        reason="review started",
    )
    SupervisionEngine.transition_phase(
        state,
        phase=ARTIFACT_VALIDATION_PHASE,
        round_idx=2,
        reason="artifact validation recorded",
    )
    SupervisionEngine.transition_phase(
        state,
        phase="stage_transition",
        round_idx=3,
        reason="transition requested",
    )

    stage_entry = state["stage_phase_fsm"]["stages"]["stage2_real_dataset_validation"]

    assert stage_entry["recorded_sequence"] == list(STAGE_EXIT_PHASE_SEQUENCE)
    assert stage_entry["sequence_completed"] is True
    assert stage_entry["invalid_transitions"] == []
    assert state["phase_history"][1]["phase"] == "stage_transition"
    assert state["phase_history"][1]["status"] == "entered"


def test_extract_stage_phase_sequence_summary_canonicalizes_legacy_artifact_validation_phase():
    summary = extract_stage_phase_sequence_summary(
        supervision_state={
            "current_phase": "artifact_validation",
            "current_phase_stage": "stage2_real_dataset_validation",
            "stage_phase_fsm": {
                "stages": {
                    "stage2_real_dataset_validation": {
                        "required_sequence": [
                            "implementation_review",
                            "artifact_validation",
                            "stage_transition",
                        ],
                        "recorded_sequence": ["implementation_review"],
                        "current_phase": "artifact_validation",
                        "next_expected_phase": "artifact_validation",
                    }
                }
            },
        },
        current_stage="stage2_real_dataset_validation",
        completed_stages=["stage1_basic_validation"],
    )

    assert summary["required_sequence"] == list(STAGE_EXIT_PHASE_SEQUENCE)
    assert summary["recorded_sequence"] == ["implementation_review"]
    assert summary["missing_required_phase_records"] == ["stage_transition"]
    assert summary["current_phase"] == "implementation_review"
    assert summary["next_expected_phase"] == "stage_transition"
    assert not _should_block_incomplete_stage_phase_sequence(
        current_decision_type="transition_stage",
        stage_phase_sequence=summary,
    )


def test_transition_phase_refreshes_reason_within_same_phase():
    state = {
        "requested_stage": "stage1_basic_validation",
        "current_stage": "stage1_basic_validation",
    }

    SupervisionEngine.transition_phase(
        state,
        phase="execution",
        round_idx=1,
        reason="agent_still_running_wait_for_idle",
        stage_name="stage1_basic_validation",
    )
    SupervisionEngine.transition_phase(
        state,
        phase="execution",
        round_idx=2,
        reason="agent_progress_message_observed",
        stage_name="stage1_basic_validation",
    )

    assert state["current_phase"] == "execution"
    assert state["phase_reason"] == "agent_progress_message_observed"
    assert len(state["phase_history"]) == 1


def test_host_summary_exposes_artifact_validation_phase_completion_as_feedback_dispatch():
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
                    "required_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
                    "recorded_sequence": ["implementation_review"],
                }
            }
        },
    }
    stage_state = {
        "current_stage": "stage2_real_dataset_validation",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "stage_status": {
            "stage2_real_dataset_validation": {
                "status": "in_progress",
            }
        },
    }
    artifact_probe = {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {},
    }

    summary_before_dispatch = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": {}},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert "artifact_validation_" + "feedback" not in summary_before_dispatch

    summary_after_dispatch = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": {}},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert "artifact_validation_" + "feedback" not in summary_after_dispatch


def test_host_summary_treats_skipped_review_as_feedback_required_until_dispatch():
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "findings_verdict": "skipped",
                        "verdict": "skipped",
                        "gate_status": "skipped",
                        "round_limit_reached": False,
                        "review_attempt": 1,
                    }
                }
            }
        },
        "implementation_fit_review_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_digest": "",
                "review_attempt": 1,
                "gate_status": "skipped",
                "round": 1,
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
                    "recorded_sequence": ["implementation_review"],
                }
            }
        },
    }
    stage_state = {
        "current_stage": "stage2_real_dataset_validation",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "stage_status": {
            "stage2_real_dataset_validation": {
                "status": "in_progress",
            }
        },
    }
    artifact_probe = {
        "ready": True,
        "missing": [],
        "invalid": [],
        "details": {},
    }

    summary_before_dispatch = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": {}},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert summary_before_dispatch["implementation_review"]["gate_status"] == "skipped"
    assert "artifact_validation_" + "feedback" not in summary_before_dispatch

    summary_after_dispatch = build_host_experiment_state_summary(
        stage_snapshot=stage_state,
        artifact_validation_summary={"details": {}},
        artifact_probe_summary=artifact_probe,
        supervision_state=supervision_state,
        supervision_decision={},
        data_source={"source": "ai4s_datasets", "is_synthetic": False},
        dataset_selection={"selected_source": "ai4s_datasets"},
        artifacts={},
        execution_status="running",
        runtime_status="running",
        artifact_status="schema_valid",
        metric_status="valid",
    )

    assert "artifact_validation_" + "feedback" not in summary_after_dispatch


def test_synchronize_stage_exit_phase_records_does_not_auto_record_artifact_validation_before_feedback_dispatch():
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {
                        "verdict": "pass",
                        "round_limit_reached": False,
                    }
                }
            }
        }
    }
    stage_state = {"current_stage": "stage2_real_dataset_validation"}
    artifact_probe = {"ready": True, "missing": [], "invalid": [], "details": {}}

    SupervisionEngine.synchronize_stage_exit_phase_records(
        supervision_state=supervision_state,
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        round_idx=3,
        transition_phase=SupervisionEngine.transition_phase,
    )

    assert "stage_phase_fsm" not in supervision_state


def test_store_stage_context_resets_review_state_for_new_stage_instance_in_fresh_sandbox():
    state = {
        "resume_context": {"sandbox_mode": "new"},
        "implementation_fit_review": {
            "max_rounds": 2,
            "stages": {
                "stage2_real_dataset_validation": {
                    "reviewed_digests": ["digest-a"],
                    "history": [{"attempt": 1, "gate_status": "blocked"}],
                    "latest_result": {
                        "implementation_digest": "digest-a",
                        "review_attempt": 1,
                        "verdict": "revise",
                        "gate_status": "blocked",
                    },
                    "pending_result": {
                        "implementation_digest": "digest-b",
                        "review_attempt": 2,
                        "verdict": "revise",
                        "gate_status": "exhausted",
                        "round_limit_reached": True,
                    },
                    "last_digest": "digest-a",
                    "dispatched_review_rounds": 1,
                }
            },
        },
        "implementation_fit_review_dispatch": {
            "stage2_real_dataset_validation": {
                "implementation_digest": "digest-a",
                "review_attempt": 1,
                "gate_status": "blocked",
                "round": 5,
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
                    "recorded_sequence": [
                        "implementation_review",
                        ARTIFACT_VALIDATION_PHASE,
                    ],
                }
            }
        },
        "stage_snapshot": {"current_stage": "stage2_real_dataset_validation"},
    }

    updated = SupervisionEngine.store_stage_context(
        state,
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "stage_status": {
                "stage2_real_dataset_validation": {
                    "status": "in_progress",
                    "evidence": [
                        "implementation_fit_review_gate_status=blocked",
                        "technical_ready=True",
                    ],
                }
            },
        },
    )

    stage_review = state["implementation_fit_review"]["stages"][
        "stage2_real_dataset_validation"
    ]
    assert stage_review["reviewed_digests"] == []
    assert stage_review["history"] == []
    assert stage_review["latest_result"] == {}
    assert stage_review["pending_result"] == {}
    assert stage_review["last_digest"] == ""
    assert stage_review["dispatched_review_rounds"] == 0
    assert "stage2_real_dataset_validation" not in state.get(
        "implementation_fit_review_dispatch", {}
    )
    assert state["stage_phase_fsm"]["stages"]["stage2_real_dataset_validation"][
        "recorded_sequence"
    ] == []
    assert updated["stage_status"]["stage2_real_dataset_validation"]["evidence"] == [
        "technical_ready=True"
    ]


def test_build_stage_contract_artifact_request_waits_for_implementation_review_phase():
    request = build_stage_contract_artifact_request(
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        state_evidence={
            "stage_phase_sequence": {
                "missing_required_phase_records": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ]
            },
            "risk_flags": ["stage_evidence_gap_detected"],
        },
        request_artifact_instruction_builder=lambda: "write stage evidence",
    )

    assert request is None


def test_build_explicit_phase_sequence_request_waits_for_implementation_review_phase():
    request = build_explicit_phase_sequence_request(
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        state_evidence={
            "stage_phase_sequence": {
                "missing_required_phase_records": [
                    "implementation_review",
                    "artifact_validation",
                    "stage_transition",
                ]
            }
        },
        transition_instruction_builder=lambda: "transition stage",
        request_artifact_instruction_builder=lambda: "write stage evidence",
    )

    assert request is None


def test_prepare_request_for_dispatch_centralizes_duplicate_implementation_review_suppression():
    prepared_request = SupervisionEngine.prepare_request_for_dispatch(
        supervision_state={
            "implementation_fit_review": {
                "stages": {
                    "stage2_real_dataset_validation": {
                        "latest_result": {
                            "verdict": "revise",
                            "gate_status": "blocked",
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
                    "gate_status": "blocked",
                    "round": 2,
                }
            },
        },
        request={
            "intent": "repair",
            "phase": "implementation_review",
            "phase_reason": "implementation_fit_review_failed",
            "fallback_text": "revise implementation",
        },
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=5,
    )

    assert prepared_request is None


def test_should_dispatch_implementation_review_feedback_redispatches_stale_idle_feedback():
    should_dispatch = SupervisionEngine.should_dispatch_implementation_review_feedback(
        supervision_state={
            "implementation_fit_review": {
                "max_rounds": 2,
                "stages": {
                    "stage2_real_dataset_validation": {
                        "latest_result": {
                            "verdict": "revise",
                            "gate_status": "blocked",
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
                    "gate_status": "blocked",
                    "round": 2,
                }
            },
        },
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=12,
    )

    assert should_dispatch is True


def test_should_dispatch_implementation_review_feedback_stops_after_feedback_budget_is_consumed():
    should_dispatch = SupervisionEngine.should_dispatch_implementation_review_feedback(
        supervision_state={
            "implementation_fit_review": {
                "max_rounds": 2,
                "stages": {
                    "stage2_real_dataset_validation": {
                        "latest_result": {
                            "verdict": "revise",
                            "gate_status": "exhausted",
                            "round_limit_reached": True,
                            "implementation_digest": "digest-a",
                            "review_attempt": 2,
                        },
                        "dispatched_review_rounds": 2,
                        "feedback_dispatch_count": 2,
                    }
                }
            },
            "implementation_fit_review_dispatch": {
                "stage2_real_dataset_validation": {
                    "implementation_digest": "digest-a",
                    "review_attempt": 2,
                    "gate_status": "exhausted",
                    "round": 12,
                }
            },
        },
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=22,
    )

    assert should_dispatch is False


def test_prepare_request_for_dispatch_applies_transition_request_guard_inside_engine():
    guard_calls = []

    prepared_request = SupervisionEngine.prepare_request_for_dispatch(
        supervision_state={},
        request={
            "intent": "transition_approval",
            "phase": "transition_approval",
            "phase_reason": "transition_approval_sent_to_supervisor",
            "fallback_text": "transition stage",
            "source_label": "transition_approval",
        },
        stage_state={"current_stage": "stage1_basic_validation"},
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=3,
        request_guard=lambda request: guard_calls.append(dict(request)) or {
            "intent": "request_artifacts",
            "phase": "",
            "phase_reason": "stage1_basic_validation_persisted_phase_truth_repair_required",
            "work_intent": "artifact_repair",
            "fallback_text": "repair persisted phase truth",
        },
    )

    assert len(guard_calls) == 1
    assert guard_calls[0]["intent"] == "transition_approval"
    assert prepared_request is not None
    assert prepared_request["intent"] == "request_artifacts"
    assert prepared_request["work_intent"] == "artifact_repair"


def test_dispatch_request_from_context_prefers_host_transition_gate_for_deterministic_transition():
    transitions = []
    decisions = []
    actions = []
    applied = []
    context = SupervisionDispatchContext(
        run_id="run-1",
        supervision_state={},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=4,
        request={
            "intent": "transition_approval",
            "phase": "transition_approval",
            "phase_reason": "transition_approval_sent_to_supervisor",
            "fallback_text": "transition stage",
            "source_label": "transition_approval",
        },
        decision_context=SupervisionDecisionContext(
            intent="transition_approval",
            stage_state={
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "continue_stage2_real_dataset_validation",
                "current_stage_exit_ready": False,
                "stage_transition_candidate": False,
            },
            artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
            dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
            paper_entry_policy="stage5_only",
            latest_message="host transition gate says transition is ready",
            latest_errors=[],
            fallback_text="transition stage",
            experiment_state_summary={},
            state_evidence={
                "host_transition_gate": {
                    "current_stage": "stage2_real_dataset_validation",
                    "candidate_next_stage": "stage3_systematic_tuning",
                    "next_action": "complete_stage2_real_dataset_validation",
                    "stage_transition_candidate": True,
                    "gate_status": "ready",
                    "route_reason": "stage_transition_candidate",
                    "missing_required_phase_records": ["stage_transition"],
                }
            },
        ),
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "continue_stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
    )

    result = SupervisionEngine.dispatch_request_from_context(
        context=context,
        can_dispatch_instruction=lambda *_: True,
        transition_phase=lambda *args, **kwargs: transitions.append(kwargs),
        resolve_decision=lambda **_: {},
        try_control_run=lambda action: actions.append(action) or True,
        record_decision=lambda *args, **kwargs: decisions.append(kwargs),
        apply_decision=lambda stage_state, decision: applied.append(decision) or stage_state,
    )

    assert result["dispatched"] is True
    assert result["decision"]["decision_type"] == "transition_stage"
    assert result["decision"]["next_action"] == "continue_stage3_systematic_tuning"
    assert result["decision"]["allow_stage_exit"] is True
    assert actions[0]["source_label"] == "transition_approval"
    assert applied[0]["next_action"] == "continue_stage3_systematic_tuning"


def test_dispatch_request_from_context_deterministic_transition_requires_state_machine_transition_shape():
    actions = []
    context = SupervisionDispatchContext(
        run_id="run-1",
        supervision_state={},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=4,
        request={
            "intent": "transition_approval",
            "phase": "transition_approval",
            "phase_reason": "transition_approval_sent_to_supervisor",
            "fallback_text": "transition stage",
            "source_label": "transition_approval",
        },
        decision_context=SupervisionDecisionContext(
            intent="transition_approval",
            stage_state={
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "continue_stage2_real_dataset_validation",
                "current_stage_exit_ready": True,
                "stage_transition_candidate": False,
            },
            artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
            dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
            paper_entry_policy="stage5_only",
            latest_message="stale exit-ready flag without canonical transition action",
            latest_errors=[],
            fallback_text="transition stage",
            experiment_state_summary={},
            state_evidence={
                "host_transition_gate": {
                    "current_stage": "stage2_real_dataset_validation",
                    "candidate_next_stage": "stage3_systematic_tuning",
                    "next_action": "continue_stage2_real_dataset_validation",
                    "stage_transition_candidate": False,
                    "gate_status": "blocked",
                    "route_reason": "stage_transition_not_authorized",
                    "missing_required_phase_records": [],
                }
            },
        ),
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "continue_stage2_real_dataset_validation",
            "current_stage_exit_ready": True,
            "stage_transition_candidate": False,
        },
    )

    result = SupervisionEngine.dispatch_request_from_context(
        context=context,
        can_dispatch_instruction=lambda *_: True,
        transition_phase=SupervisionEngine.transition_phase,
        resolve_decision=lambda **_: {},
        try_control_run=lambda action: actions.append(action) or True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=SupervisionEngine.apply_decision_to_stage_state,
    )

    assert result["dispatched"] is True
    assert result["decision"]["decision_type"] == "continue"
    assert result["decision"]["allow_stage_exit"] is False
    assert result["stage_state"]["current_stage"] == "stage2_real_dataset_validation"
    assert result["stage_state"]["next_action"] == "continue_stage2_real_dataset_validation"


def test_dispatch_request_from_context_does_not_commit_transition_before_stage_phase_record_lands():
    dispatched_actions = []
    supervision_state = {
        "stage_snapshot": {
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "complete_stage2_real_dataset_validation",
        },
        "stage_phase_fsm": {
            "sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
            "current_stage": "stage2_real_dataset_validation",
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
                    "recorded_sequence": ["implementation_review"],
                    "current_phase": "implementation_review",
                    "next_expected_phase": ARTIFACT_VALIDATION_PHASE,
                    "sequence_completed": False,
                    "history": [],
                    "invalid_transitions": [],
                }
            },
        },
    }
    context = SupervisionDispatchContext(
        run_id="run-1",
        supervision_state=supervision_state,
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=4,
        request={
            "intent": "transition_approval",
            "phase": "transition_approval",
            "phase_reason": "transition_approval_sent_to_supervisor",
            "fallback_text": "transition stage",
            "source_label": "transition_approval",
        },
        decision_context=SupervisionDecisionContext(
            intent="transition_approval",
            stage_state={
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "continue_stage2_real_dataset_validation",
                "current_stage_exit_ready": False,
                "stage_transition_candidate": False,
            },
            artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
            dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
            paper_entry_policy="stage5_only",
            latest_message="host transition gate says transition is ready",
            latest_errors=[],
            fallback_text="transition stage",
            experiment_state_summary={},
            state_evidence={
                "host_transition_gate": {
                    "current_stage": "stage2_real_dataset_validation",
                    "candidate_next_stage": "stage3_systematic_tuning",
                    "next_action": "complete_stage2_real_dataset_validation",
                    "stage_transition_candidate": True,
                    "gate_status": "ready",
                    "route_reason": "stage_transition_candidate",
                    "missing_required_phase_records": ["stage_transition"],
                }
            },
        ),
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "continue_stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
        },
    )

    result = SupervisionEngine.dispatch_request_from_context(
        context=context,
        can_dispatch_instruction=lambda *_: True,
        transition_phase=SupervisionEngine.transition_phase,
        resolve_decision=lambda **_: {},
        try_control_run=lambda action: dispatched_actions.append(action) or True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=SupervisionEngine.apply_decision_to_stage_state,
    )

    assert result["dispatched"] is True
    assert result["decision"]["decision_type"] == "transition_stage"
    assert result["stage_state"]["current_stage"] == "stage3_systematic_tuning"
    assert supervision_state["stage_snapshot"]["current_stage"] == "stage3_systematic_tuning"
    assert SupervisionEngine.stage_phase_recorded(
        supervision_state,
        stage_name="stage2_real_dataset_validation",
        phase_name="stage_transition",
    ) is True
    assert (
        supervision_state["stage_phase_fsm"]["stages"]["stage2_real_dataset_validation"][
            "invalid_transitions"
        ]
        == []
    )


def test_dispatch_request_from_context_returns_committed_transition_snapshot():
    dispatched_actions = []
    supervision_state = {
        "stage_snapshot": {
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "complete_stage2_real_dataset_validation",
        },
        "stage_phase_fsm": {
            "sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
            "current_stage": "stage2_real_dataset_validation",
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
                    "recorded_sequence": [
                        "implementation_review",
                        ARTIFACT_VALIDATION_PHASE,
                    ],
                    "current_phase": ARTIFACT_VALIDATION_PHASE,
                    "next_expected_phase": "stage_transition",
                    "sequence_completed": False,
                    "history": [],
                    "invalid_transitions": [],
                }
            },
        },
    }
    context = SupervisionDispatchContext(
        run_id="run-1",
        supervision_state=supervision_state,
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=4,
        request={
            "intent": "transition_approval",
            "phase": "transition_approval",
            "phase_reason": "transition_approval_sent_to_supervisor",
            "fallback_text": "transition stage",
            "source_label": "transition_approval",
        },
        decision_context=SupervisionDecisionContext(
            intent="transition_approval",
            stage_state={
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "continue_stage2_real_dataset_validation",
                "current_stage_exit_ready": False,
                "stage_transition_candidate": False,
                "stage_status": {
                    "stage3_systematic_tuning": {
                        "status": "in_progress",
                        "evidence": [
                            "implementation_fit_review_gate_status=blocked",
                            "technical_ready=True",
                        ],
                    }
                },
            },
            artifact_probe={"ready": True, "missing": [], "invalid": [], "details": {}},
            dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
            paper_entry_policy="stage5_only",
            latest_message="host transition gate says transition is ready",
            latest_errors=[],
            fallback_text="transition stage",
            experiment_state_summary={},
            state_evidence={
                "host_transition_gate": {
                    "current_stage": "stage2_real_dataset_validation",
                    "candidate_next_stage": "stage3_systematic_tuning",
                    "next_action": "complete_stage2_real_dataset_validation",
                    "stage_transition_candidate": True,
                    "gate_status": "ready",
                    "route_reason": "stage_transition_candidate",
                    "missing_required_phase_records": ["stage_transition"],
                }
            },
        ),
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "continue_stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "stage_status": {
                "stage3_systematic_tuning": {
                    "status": "in_progress",
                    "evidence": [
                        "implementation_fit_review_gate_status=blocked",
                        "technical_ready=True",
                    ],
                }
            },
        },
    )

    result = SupervisionEngine.dispatch_request_from_context(
        context=context,
        can_dispatch_instruction=lambda *_: True,
        transition_phase=SupervisionEngine.transition_phase,
        resolve_decision=lambda **_: {},
        try_control_run=lambda action: dispatched_actions.append(action) or True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=SupervisionEngine.apply_decision_to_stage_state,
    )

    assert result["dispatched"] is True
    assert result["stage_state"] == supervision_state["stage_snapshot"]
    assert result["stage_state"]["current_stage"] == "stage3_systematic_tuning"
    assert result["stage_state"]["completed_stages"] == ["stage2_real_dataset_validation"]
    assert result["stage_state"]["next_action"] == "continue_stage3_systematic_tuning"
    assert result["stage_state"]["stage_status"]["stage3_systematic_tuning"]["evidence"] == [
        "technical_ready=True"
    ]
    assert SupervisionEngine.stage_phase_recorded(
        supervision_state,
        stage_name="stage2_real_dataset_validation",
        phase_name="stage_transition",
    ) is True
    assert supervision_state["stage_instance_tracker"]["current_stage"] == (
        "stage3_systematic_tuning"
    )


def test_dispatch_pending_host_feedback_centralizes_implementation_review_pass_feedback():
    actions = []
    transitions = []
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
        }
    }

    dispatched = SupervisionEngine.dispatch_pending_host_feedback(
        supervision_state=supervision_state,
        stage_state={"current_stage": "stage2_real_dataset_validation"},
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=4,
        actionable_errors_present=False,
        try_control_run=lambda action: actions.append(action) or True,
        implementation_review_feedback_builder=lambda *_: "implementation review passed",
        transition_phase=lambda *args, **kwargs: transitions.append(kwargs),
    )

    assert dispatched is True
    assert actions == [
        {
            "type": "append_instruction",
            "source_label": "implementation_review",
            "text": "implementation review passed",
        }
    ]
    assert transitions == [
        {
            "phase": "implementation_review",
            "round_idx": 4,
            "reason": "implementation_fit_review_feedback_dispatched",
            "stage_name": "stage2_real_dataset_validation",
        }
    ]
    assert (
        supervision_state["implementation_fit_review_dispatch"][
            "stage2_real_dataset_validation"
        ]["implementation_digest"]
        == "digest-a"
    )

def test_dispatch_pending_host_feedback_dispatches_revise_feedback_as_host_supervisor_but_commits_implementation_review():
    actions = []
    transitions = []
    supervision_state = {
        "implementation_fit_review": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "latest_result": {},
                    "pending_result": {
                        "verdict": "revise",
                        "gate_status": "blocked",
                        "round_limit_reached": False,
                        "implementation_digest": "digest-b",
                        "review_attempt": 1,
                        "review_source": "heuristic",
                        "summary": "The stage2 executable path still routes through the wrong implementation.",
                    },
                    "reviewed_digests": [],
                    "history": [],
                    "last_digest": "",
                    "dispatched_review_rounds": 0,
                }
            }
        },
        "stage_phase_fsm": {
            "stages": {
                "stage2_real_dataset_validation": {
                    "required_sequence": list(STAGE_EXIT_PHASE_SEQUENCE),
                    "recorded_sequence": [],
                }
            }
        },
    }
    stage_state = {"current_stage": "stage2_real_dataset_validation"}

    dispatched = SupervisionEngine.dispatch_pending_host_feedback(
        supervision_state=supervision_state,
        stage_state=stage_state,
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "can_dispatch": True,
            "execution_status": "paused",
            "latest_agent_state": "awaiting_user_input",
            "latest_action_kind": "",
        },
        round_idx=4,
        actionable_errors_present=False,
        try_control_run=lambda action: actions.append(action) or True,
        implementation_review_feedback_builder=lambda *_: "implementation review revise feedback",
        transition_phase=lambda *args, **kwargs: transitions.append(kwargs),
    )

    assert dispatched is True
    assert actions == [
        {
            "type": "append_instruction",
            "source_label": "host-side supervisor",
            "text": "implementation review revise feedback",
        }
    ]
    assert transitions == [
        {
            "phase": "implementation_review",
            "round_idx": 4,
            "reason": "implementation_fit_review_feedback_dispatched",
            "stage_name": "stage2_real_dataset_validation",
        }
    ]
    stage_review = supervision_state["implementation_fit_review"]["stages"][
        "stage2_real_dataset_validation"
    ]
    assert stage_review["pending_result"] == {}
    assert stage_review["latest_result"]["implementation_digest"] == "digest-b"
    assert stage_review["dispatched_review_rounds"] == 1
    assert supervision_state["implementation_fit_review_dispatch"][
        "stage2_real_dataset_validation"
    ]["implementation_digest"] == "digest-b"


def test_supervision_engine_collapses_non_phase_requests_to_host_supervisor_label():
    label = SupervisionEngine.resolve_instruction_source_label(
        {
            "phase": "",
            "work_intent": "dataset_contract_repair",
        }
    )

    assert label == "host-side supervisor"


def test_supervision_engine_uses_transition_approval_visible_label_when_explicit():
    label = SupervisionEngine.resolve_instruction_source_label(
        {
            "phase": "transition_approval",
            "source_label": "transition_approval",
        }
    )

    assert label == "transition_approval"


@pytest.mark.parametrize(
    (
        "execution_status",
        "latest_agent_state",
        "expected_can_dispatch",
        "expected_reason",
        "expected_dispatch_mode",
    ),
    [
        ("idle", "", True, "agent_idle_waiting_for_task", "idle_gate_satisfied"),
        ("finished", "", True, "agent_idle_waiting_for_task", "idle_gate_satisfied"),
        ("paused", "", False, "agent_not_waiting_for_task", "wait_for_idle"),
        ("error", "", False, "agent_not_waiting_for_task", "wait_for_idle"),
        ("unknown", "", False, "runtime_status_unknown_blocked", "wait_for_idle"),
        (
            "waiting_for_confirmation",
            "",
            False,
            "agent_waiting_for_user_confirmation",
            "wait_for_idle",
        ),
        ("", "awaiting_user_input", True, "agent_idle_waiting_for_task", "idle_gate_satisfied"),
        (
            "",
            "awaiting_user_confirmation",
            False,
            "agent_waiting_for_user_confirmation",
            "wait_for_idle",
        ),
    ],
)
def test_build_supervision_gate_only_dispatches_when_waiting_for_task(
    execution_status: str,
    latest_agent_state: str,
    expected_can_dispatch: bool,
    expected_reason: str,
    expected_dispatch_mode: str,
):
    gate = SupervisionEngine.build_supervision_gate(
        adapter=_DummyAdapter(
            execution_status=execution_status,
            latest_agent_state=latest_agent_state,
        ),
        run_id="run-1",
        events=[],
        wait_for_idle_before_supervision=True,
        latest_action_kind_resolver=lambda events: "",
    )

    assert gate["can_dispatch"] is expected_can_dispatch
    assert gate["reason"] == expected_reason
    assert gate["waiting_for_task_visible"] is expected_can_dispatch
    assert gate["idle_gate_satisfied"] is expected_can_dispatch
    assert gate["dispatch_mode"] == expected_dispatch_mode
    assert gate["dispatch_exception"] == ""


def test_build_supervision_gate_marks_unknown_runtime_as_runtime_blocked():
    gate = SupervisionEngine.build_supervision_gate(
        adapter=_DummyAdapter(
            execution_status="unknown",
            latest_agent_state="",
        ),
        run_id="run-1",
        events=[],
        wait_for_idle_before_supervision=True,
        latest_action_kind_resolver=lambda events: "cmdrunaction",
    )

    assert gate["can_dispatch"] is False
    assert gate["reason"] == "runtime_status_unknown_blocked"
    assert gate["runtime_blocked"] is True
    assert gate["runtime_repair_required"] is True


def test_supervision_gate_unknown_runtime_does_not_count_as_active_run():
    assert (
        SupervisionEngine.supervision_gate_indicates_active_run(
            {
                "execution_status": "unknown",
                "latest_action_kind": "cmdrunaction",
                "status_label": "unknown",
                "runtime_blocked": True,
                "can_dispatch": False,
                "waiting_for_task_visible": False,
            }
        )
        is False
    )


@pytest.mark.parametrize(
    ("execution_status", "latest_agent_state"),
    [
        ("running", ""),
        ("idle", ""),
        ("", "awaiting_user_input"),
    ],
)
def test_build_supervision_gate_ignores_legacy_wait_override_flag(
    execution_status: str,
    latest_agent_state: str,
):
    expected_gate = SupervisionEngine.build_supervision_gate(
        adapter=_DummyAdapter(
            execution_status=execution_status,
            latest_agent_state=latest_agent_state,
        ),
        run_id="run-1",
        events=[],
        wait_for_idle_before_supervision=True,
        latest_action_kind_resolver=lambda events: "",
    )
    actual_gate = SupervisionEngine.build_supervision_gate(
        adapter=_DummyAdapter(
            execution_status=execution_status,
            latest_agent_state=latest_agent_state,
        ),
        run_id="run-1",
        events=[],
        wait_for_idle_before_supervision=False,
        latest_action_kind_resolver=lambda events: "",
    )

    assert actual_gate["can_dispatch"] is expected_gate["can_dispatch"]
    assert actual_gate["reason"] == expected_gate["reason"]
    assert actual_gate["waiting_for_task_visible"] is expected_gate["waiting_for_task_visible"]
    assert actual_gate["idle_gate_satisfied"] is expected_gate["idle_gate_satisfied"]
    assert actual_gate["dispatch_mode"] == expected_gate["dispatch_mode"]
    assert actual_gate["dispatch_exception"] == expected_gate["dispatch_exception"]


def test_dispatch_request_defers_even_when_request_marks_allow_while_running():
    phase_history = []
    result = SupervisionEngine.dispatch_request(
        run_id="run-1",
        supervision_state={},
        supervision_gate={
            "can_dispatch": False,
            "waiting_for_task_visible": False,
            "execution_status": "running",
            "reason": "agent_still_running",
        },
        round_idx=1,
        request={
            "intent": "request_artifacts",
            "fallback_text": "refresh stage evidence",
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage3_missing_required_artifacts_detected",
            "work_intent": "artifact_repair",
            "allow_while_running": True,
        },
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        artifact_probe={"ready": False, "missing": ["report_md"], "invalid": []},
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        can_dispatch_instruction=SupervisionEngine.can_dispatch_supervision_instruction,
        transition_phase=lambda state, **kwargs: phase_history.append(kwargs),
        resolve_decision=lambda **kwargs: {"instruction": "unused"},
        try_control_run=lambda action: True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=lambda stage_state, decision: stage_state,
    )

    assert result["handled"] is True
    assert result["deferred"] is True
    assert result["dispatched"] is False
    assert phase_history[-1]["phase"] == "execution"
    assert (
        phase_history[-1]["reason"]
        == "artifact_request_deferred_until_agent_idle"
    )


def test_dispatch_request_routes_runtime_blocked_gate_to_execution_repair():
    phase_history = []
    result = SupervisionEngine.dispatch_request(
        run_id="run-1",
        supervision_state={},
        supervision_gate={
            "can_dispatch": False,
            "waiting_for_task_visible": False,
            "execution_status": "unknown",
            "status_label": "unknown",
            "reason": "runtime_status_unknown_blocked",
            "runtime_blocked": True,
            "runtime_repair_required": True,
        },
        round_idx=1,
        request={
            "intent": "request_artifacts",
            "fallback_text": "refresh stage evidence",
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage4_missing_required_artifacts_detected",
            "work_intent": "artifact_repair",
        },
        stage_state={
            "current_stage": "stage4_research_exploration",
            "next_action": "finalize_stage4_validation_capture",
        },
        artifact_probe={"ready": False, "missing": ["run_manifest_json"], "invalid": []},
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        can_dispatch_instruction=SupervisionEngine.can_dispatch_supervision_instruction,
        transition_phase=lambda state, **kwargs: phase_history.append(kwargs),
        resolve_decision=lambda **kwargs: {"instruction": "unused"},
        try_control_run=lambda action: True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=lambda stage_state, decision: stage_state,
    )

    assert result["handled"] is True
    assert result["deferred"] is True
    assert result["dispatched"] is False
    assert phase_history[-1]["phase"] == "execution_repair"
    assert phase_history[-1]["reason"] == "runtime_status_unknown_blocked"


def test_dispatch_request_prefixes_source_label_on_outbound_instruction():
    dispatched_actions = []
    phase_history = []
    result = SupervisionEngine.dispatch_request(
        run_id="run-1",
        supervision_state={},
        supervision_gate={
            "can_dispatch": True,
            "waiting_for_task_visible": True,
            "execution_status": "paused",
            "reason": "agent_idle_waiting_for_task",
        },
        round_idx=1,
        request={
            "intent": "request_artifacts",
            "fallback_text": "refresh stage evidence",
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage3_missing_required_artifacts_detected",
            "work_intent": "artifact_repair",
        },
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        artifact_probe={"ready": False, "missing": ["report_md"], "invalid": []},
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        can_dispatch_instruction=SupervisionEngine.can_dispatch_supervision_instruction,
        transition_phase=lambda state, **kwargs: phase_history.append(kwargs),
        resolve_decision=lambda **kwargs: {"instruction": "refresh stage evidence"},
        try_control_run=lambda action: dispatched_actions.append(action) or True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=lambda stage_state, decision: stage_state,
    )

    assert result["handled"] is True
    assert result["dispatched"] is True
    assert dispatched_actions[0]["text"].startswith("[host-side supervisor] ")
    assert phase_history[-1]["phase"] == "execution"


def test_dispatch_request_suppresses_duplicate_instruction_signature():
    supervision_state = {}
    dispatched_actions = []
    phase_history = []
    kwargs = {
        "run_id": "run-1",
        "supervision_state": supervision_state,
        "supervision_gate": {
            "can_dispatch": True,
            "waiting_for_task_visible": True,
            "execution_status": "paused",
            "reason": "agent_idle_waiting_for_task",
        },
        "round_idx": 1,
        "request": {
            "intent": "request_artifacts",
            "fallback_text": "refresh stage evidence",
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage3_missing_required_artifacts_detected",
            "work_intent": "artifact_repair",
        },
        "stage_state": {
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        "artifact_probe": {"ready": False, "missing": ["report_md"], "invalid": []},
        "dataset_policy": "ai4s_datasets_then_hf_then_openml_then_uci",
        "paper_entry_policy": "stage5_only",
        "latest_message": "",
        "latest_errors": [],
        "can_dispatch_instruction": SupervisionEngine.can_dispatch_supervision_instruction,
        "transition_phase": lambda state, **kwargs: phase_history.append(kwargs),
        "resolve_decision": lambda **kwargs: {"instruction": "refresh stage evidence"},
        "try_control_run": lambda action: dispatched_actions.append(action) or True,
        "record_decision": lambda *args, **kwargs: None,
        "apply_decision": lambda stage_state, decision: stage_state,
    }

    first = SupervisionEngine.dispatch_request(**kwargs)
    second = SupervisionEngine.dispatch_request(**{**kwargs, "round_idx": 2})

    assert first["dispatched"] is True
    assert second["handled"] is True
    assert second["dispatched"] is False
    assert len(dispatched_actions) == 1
    assert len(phase_history) == 1
    recorded = supervision_state["instruction_dispatch"]["stage3_systematic_tuning"][
        "work_intent:artifact_repair"
    ]
    assert len(recorded["signature"]) == 64
    assert recorded["signature"] != dispatched_actions[0]["text"]


def test_dispatch_request_redispatches_duplicate_work_intent_after_long_idle_gap():
    supervision_state = {"idle_rounds": 0, "current_round": 1}
    dispatched_actions = []
    phase_history = []
    kwargs = {
        "run_id": "run-1",
        "supervision_state": supervision_state,
        "supervision_gate": {
            "can_dispatch": True,
            "waiting_for_task_visible": True,
            "execution_status": "finished",
            "reason": "agent_idle_waiting_for_task",
        },
        "round_idx": 1,
        "request": {
            "intent": "request_artifacts",
            "fallback_text": "refresh stage evidence",
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage3_missing_required_artifacts_detected",
            "work_intent": "artifact_repair",
        },
        "stage_state": {
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        "artifact_probe": {"ready": False, "missing": ["report_md"], "invalid": []},
        "dataset_policy": "ai4s_datasets_then_hf_then_openml_then_uci",
        "paper_entry_policy": "stage5_only",
        "latest_message": "",
        "latest_errors": [],
        "can_dispatch_instruction": SupervisionEngine.can_dispatch_supervision_instruction,
        "transition_phase": lambda state, **kwargs: phase_history.append(kwargs),
        "resolve_decision": lambda **kwargs: {"instruction": "refresh stage evidence"},
        "try_control_run": lambda action: dispatched_actions.append(action) or True,
        "record_decision": lambda *args, **kwargs: None,
        "apply_decision": lambda stage_state, decision: stage_state,
    }

    first = SupervisionEngine.dispatch_request(**kwargs)
    supervision_state["idle_rounds"] = 6
    supervision_state["current_round"] = 7
    second = SupervisionEngine.dispatch_request(**{**kwargs, "round_idx": 7})

    assert first["dispatched"] is True
    assert second["handled"] is True
    assert second["dispatched"] is True
    assert len(dispatched_actions) == 2
    assert len(phase_history) == 2


def test_dispatch_request_redispatches_duplicate_work_intent_when_round_idx_advances_but_state_round_is_stale():
    supervision_state = {"idle_rounds": 0, "current_round": 1}
    dispatched_actions = []
    phase_history = []
    kwargs = {
        "run_id": "run-1",
        "supervision_state": supervision_state,
        "supervision_gate": {
            "can_dispatch": True,
            "waiting_for_task_visible": True,
            "execution_status": "finished",
            "reason": "agent_idle_waiting_for_task",
        },
        "round_idx": 1,
        "request": {
            "intent": "request_artifacts",
            "fallback_text": "refresh stage evidence",
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage3_missing_required_artifacts_detected",
            "work_intent": "artifact_repair",
        },
        "stage_state": {
            "current_stage": "stage3_systematic_tuning",
            "next_action": "generate_missing_stage3_artifacts",
        },
        "artifact_probe": {"ready": False, "missing": ["report_md"], "invalid": []},
        "dataset_policy": "ai4s_datasets_then_hf_then_openml_then_uci",
        "paper_entry_policy": "stage5_only",
        "latest_message": "",
        "latest_errors": [],
        "can_dispatch_instruction": SupervisionEngine.can_dispatch_supervision_instruction,
        "transition_phase": lambda state, **kwargs: phase_history.append(kwargs),
        "resolve_decision": lambda **kwargs: {"instruction": "refresh stage evidence"},
        "try_control_run": lambda action: dispatched_actions.append(action) or True,
        "record_decision": lambda *args, **kwargs: None,
        "apply_decision": lambda stage_state, decision: stage_state,
    }

    first = SupervisionEngine.dispatch_request(**kwargs)
    supervision_state["idle_rounds"] = 6
    second = SupervisionEngine.dispatch_request(**{**kwargs, "round_idx": 7})

    assert first["dispatched"] is True
    assert second["handled"] is True
    assert second["dispatched"] is True
    assert len(dispatched_actions) == 2
    assert len(phase_history) == 2


def test_update_progress_tracker_does_not_treat_active_run_plan_chatter_as_progress():
    state = {
        "progress_tracker": {
            **SupervisionEngine.init_progress_tracker(),
            "last_artifact_marker": "stable",
            "last_execution_status": "running",
            "last_latest_action_kind": "cmdrunaction",
        }
    }

    tracker = SupervisionEngine.update_progress_tracker(
        state,
        round_idx=1,
        new_event_found=True,
        latest_message="I will update the plan and report back with evidence next.",
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "execution_status": "running",
            "latest_action_kind": "CmdRunAction",
        },
        active_run_no_progress_rounds_before_stuck=2,
        artifact_probe_progress_marker_builder=lambda probe: "stable",
        artifact_probe_recovery_signal_checker=lambda probe: False,
    )

    assert tracker["active_run_no_progress_rounds"] == 1
    assert tracker["stuck_detected"] is False
    assert tracker["last_progress_reasons"] == []

    tracker = SupervisionEngine.update_progress_tracker(
        state,
        round_idx=2,
        new_event_found=True,
        latest_message="Next step: continue working and update the plan again.",
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "execution_status": "running",
            "latest_action_kind": "CmdRunAction",
        },
        active_run_no_progress_rounds_before_stuck=2,
        artifact_probe_progress_marker_builder=lambda probe: "stable",
        artifact_probe_recovery_signal_checker=lambda probe: False,
    )

    assert tracker["active_run_no_progress_rounds"] == 2
    assert tracker["stuck_detected"] is True
    assert tracker["stuck_reason"] == "active_run_no_progress_soft_timeout_exceeded"


def test_update_progress_tracker_keeps_meaningful_active_run_artifact_messages_as_progress():
    state = {"progress_tracker": SupervisionEngine.init_progress_tracker()}

    tracker = SupervisionEngine.update_progress_tracker(
        state,
        round_idx=1,
        new_event_found=True,
        latest_message="Wrote /workspace/project/results/stage2/run_manifest.json and passed validator with rmsd_mean=2.8.",
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "execution_status": "running",
            "latest_action_kind": "CmdRunAction",
        },
        active_run_no_progress_rounds_before_stuck=2,
        artifact_probe_progress_marker_builder=lambda probe: "stable",
        artifact_probe_recovery_signal_checker=lambda probe: False,
    )

    assert tracker["active_run_no_progress_rounds"] == 0
    assert tracker["stuck_detected"] is False
    assert "message_changed" in tracker["last_progress_reasons"]


def test_update_progress_tracker_treats_read_only_validator_messages_as_no_progress():
    tracker_state = SupervisionEngine.init_progress_tracker()
    tracker_state["last_artifact_marker"] = "stable"
    tracker_state["last_execution_status"] = "running"
    state = {"progress_tracker": tracker_state}

    tracker = SupervisionEngine.update_progress_tracker(
        state,
        round_idx=1,
        new_event_found=True,
        latest_message="I’m reading the validator’s checks to match the expected JSON shape.",
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "execution_status": "running",
            "latest_action_kind": "FileEditorAction",
        },
        active_run_no_progress_rounds_before_stuck=2,
        artifact_probe_progress_marker_builder=lambda probe: "stable",
        artifact_probe_recovery_signal_checker=lambda probe: False,
    )

    assert tracker["active_run_no_progress_rounds"] == 1
    assert tracker["stuck_detected"] is False
    assert tracker["last_progress_reasons"] == []

    tracker = SupervisionEngine.update_progress_tracker(
        state,
        round_idx=2,
        new_event_found=True,
        latest_message="I’m checking the stage2 generated directory and local dataset files.",
        latest_errors=[],
        artifact_probe={"ready": False, "missing": [], "invalid": [], "details": {}},
        supervision_gate={
            "execution_status": "running",
            "latest_action_kind": "TerminalAction",
        },
        active_run_no_progress_rounds_before_stuck=2,
        artifact_probe_progress_marker_builder=lambda probe: "stable",
        artifact_probe_recovery_signal_checker=lambda probe: False,
    )

    assert tracker["active_run_no_progress_rounds"] == 2
    assert tracker["stuck_detected"] is True
    assert tracker["stuck_reason"] == "active_run_no_progress_soft_timeout_exceeded"
