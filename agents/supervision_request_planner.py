from __future__ import annotations

from typing import Any, Callable

from agents.implementation_fit_reviewer import SUPPORTED_REVIEW_STAGES
from agents.supervision_instruction_specializer import (
    specialize_artifact_request_instruction,
    specialize_continue_request_instruction,
    specialize_finalize_request_instruction,
    specialize_implementation_review_instruction,
    specialize_repair_request_instruction,
    specialize_stage_transition_instruction,
)
from core.stage_runtime_config import TRANSITION_APPROVAL_PHASE
from core.experiment_state_machine import (
    ExperimentStateMachine,
    resolve_review_gate_status as resolve_review_gate_status_via_state_machine,
)


InstructionBuilder = Callable[[], str]
REVIEW_BLOCKING_ACTION = "revise_hypothesis_faithful_implementation"


def _resolve_review_gate_status(
    implementation_review: dict[str, Any] | None,
) -> str:
    return resolve_review_gate_status_via_state_machine(implementation_review)


def build_request(
    *,
    intent: str,
    fallback_text: str,
    deferred_reason: str,
    phase: str,
    phase_reason: str,
    work_intent: str = "",
) -> dict[str, Any]:
    return {
        "intent": str(intent or "").strip(),
        "fallback_text": str(fallback_text or "").strip(),
        "deferred_reason": str(deferred_reason or "").strip(),
        "phase": str(phase or "").strip(),
        "phase_reason": str(phase_reason or "").strip(),
        "work_intent": str(work_intent or "").strip(),
    }


def _get_missing_required_phase_records(
    state_evidence: dict[str, Any] | None,
) -> list[str]:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    host_transition_gate = (
        normalized_state_evidence.get("host_transition_gate", {})
        if isinstance(normalized_state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    gate_missing_records = [
        str(item).strip()
        for item in host_transition_gate.get("missing_required_phase_records", [])
        if str(item).strip()
    ] if isinstance(host_transition_gate.get("missing_required_phase_records", []), list) else []
    if gate_missing_records:
        return gate_missing_records
    stage_phase_sequence = (
        normalized_state_evidence.get("stage_phase_sequence", {})
        if isinstance(normalized_state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    return [
        str(item).strip()
        for item in stage_phase_sequence.get("missing_required_phase_records", [])
        if str(item).strip()
    ]


def _extract_host_transition_gate(
    *,
    stage_state: dict[str, Any] | None,
    state_evidence: dict[str, Any] | None,
) -> dict[str, Any]:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    candidate = (
        normalized_state_evidence.get("host_transition_gate", {})
        if isinstance(normalized_state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    if candidate:
        return dict(candidate)

    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    missing_required_phase_records = _get_missing_required_phase_records(
        normalized_state_evidence
    )
    current_stage = str(
        normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    candidate_next_stage = str(
        normalized_stage_state.get("candidate_next_stage", "") or ""
    ).strip()
    next_action = str(normalized_stage_state.get("next_action", "") or "").strip()
    stage_transition_candidate = bool(
        normalized_stage_state.get("stage_transition_candidate", False)
    )
    artifact_contract_status = (
        normalized_state_evidence.get("artifact_contract_status", {})
        if isinstance(normalized_state_evidence.get("artifact_contract_status", {}), dict)
        else {}
    )
    implementation_review = (
        normalized_state_evidence.get("implementation_review", {})
        if isinstance(normalized_state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    review_gate_status = _resolve_review_gate_status(implementation_review)
    review_gate_ready = review_gate_status in {"passed", "exhausted", "skipped"}
    if artifact_contract_status:
        artifact_contract_ready = bool(artifact_contract_status.get("ready", False))
        validator_ready = bool(artifact_contract_status.get("validator_ready", False))
    else:
        missing_artifacts = [
            str(item).strip()
            for item in normalized_state_evidence.get("missing_artifacts", [])
            if str(item).strip()
        ] if isinstance(normalized_state_evidence.get("missing_artifacts", []), list) else []
        invalid_artifacts = [
            str(item).strip()
            for item in normalized_state_evidence.get("invalid_artifacts", [])
            if str(item).strip()
        ] if isinstance(normalized_state_evidence.get("invalid_artifacts", []), list) else []
        stage_evidence_signals = (
            normalized_state_evidence.get("stage_evidence_signals", {})
            if isinstance(normalized_state_evidence.get("stage_evidence_signals", {}), dict)
            else {}
        )
        run_manifest_missing_fields = [
            str(item).strip()
            for item in stage_evidence_signals.get(
                "run_manifest_stage_evidence_missing_fields", []
            )
            if str(item).strip()
        ] if isinstance(stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []), list) else []
        artifact_contract_ready = bool(
            not missing_artifacts
            and not invalid_artifacts
            and not run_manifest_missing_fields
        )
        validator_ready = True
    transition_gate_ready = bool(
        stage_transition_candidate
        and review_gate_ready
        and artifact_contract_ready
        and validator_ready
        and missing_required_phase_records == ["stage_transition"]
    )
    if transition_gate_ready and next_action:
        gate_status = "ready"
        route_reason = "transition_ready"
    elif not review_gate_ready or "implementation_review" in missing_required_phase_records:
        gate_status = "blocked"
        route_reason = "implementation_review_blocked"
    elif not artifact_contract_ready:
        gate_status = "blocked"
        route_reason = "artifact_contract_incomplete"
    elif not validator_ready:
        gate_status = "blocked"
        route_reason = "validator_incomplete"
    else:
        gate_status = "pending"
        route_reason = "transition_ready"
    return {
        "current_stage": current_stage,
        "candidate_next_stage": candidate_next_stage,
        "next_action": next_action,
        "stage_transition_candidate": stage_transition_candidate,
        "gate_status": gate_status,
        "route_reason": route_reason,
        "transition_gate_ready": transition_gate_ready,
        "artifact_contract_ready": artifact_contract_ready,
        "validator_ready": validator_ready,
        "missing_required_phase_records": missing_required_phase_records,
    }


def _artifact_validation_phase_locked_by_review_sequence(
    *,
    current_stage: str,
    state_evidence: dict[str, Any] | None,
) -> bool:
    if current_stage not in SUPPORTED_REVIEW_STAGES:
        return False
    if current_stage == "stage1_basic_validation":
        return False
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    missing_required_phase_records = set(
        _get_missing_required_phase_records(normalized_state_evidence)
    )
    if "implementation_review" not in missing_required_phase_records:
        return False

    missing_artifacts = (
        [
            str(item).strip()
            for item in normalized_state_evidence.get("missing_artifacts", [])
            if str(item).strip()
        ][:8]
        if isinstance(normalized_state_evidence.get("missing_artifacts", []), list)
        else []
    )
    invalid_artifacts = (
        [
            str(item).strip()
            for item in normalized_state_evidence.get("invalid_artifacts", [])
            if str(item).strip()
        ][:8]
        if isinstance(normalized_state_evidence.get("invalid_artifacts", []), list)
        else []
    )
    if missing_artifacts or invalid_artifacts:
        return False

    artifact_readiness = (
        normalized_state_evidence.get("artifact_readiness", {})
        if isinstance(normalized_state_evidence.get("artifact_readiness", {}), dict)
        else {}
    )
    if not bool(artifact_readiness.get("probe_ready", True)):
        return False

    stage_evidence_signals = (
        normalized_state_evidence.get("stage_evidence_signals", {})
        if isinstance(normalized_state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    parsed_evidence = (
        stage_evidence_signals.get("parsed_evidence", {})
        if isinstance(stage_evidence_signals.get("parsed_evidence", {}), dict)
        else {}
    )
    technical_ready = str(parsed_evidence.get("technical_ready", "") or "").strip().lower()
    if technical_ready == "false":
        return False

    return True


def _stage_transition_phase_actionable(
    *,
    stage_state: dict[str, Any],
    state_evidence: dict[str, Any] | None,
) -> bool:
    host_transition_gate = _extract_host_transition_gate(
        stage_state=stage_state,
        state_evidence=state_evidence,
    )
    gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
    if gate_status:
        return bool(
            gate_status == "ready"
            and host_transition_gate.get("stage_transition_candidate", False)
        )
    if not ExperimentStateMachine.should_request_stage_transition(stage_state):
        return False

    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    if risk_flags.intersection(
        {
            "required_artifacts_missing",
            "artifact_validation_failed",
            "stage_evidence_gap_detected",
        }
    ):
        return False
    return True


def build_stage_contract_artifact_request(
    *,
    stage_state: dict[str, Any],
    state_evidence: dict[str, Any] | None = None,
    request_artifact_instruction_builder: InstructionBuilder,
    numeric_metrics_instruction_builder: InstructionBuilder | None = None,
    switch_real_dataset_instruction_builder: InstructionBuilder | None = None,
    switch_domain_relevant_dataset_instruction_builder: InstructionBuilder | None = None,
    restore_real_dataset_instruction_builder: InstructionBuilder | None = None,
) -> dict[str, Any] | None:
    if not isinstance(stage_state, dict):
        return None

    current_stage = str(stage_state.get("current_stage", "") or "").strip()
    next_action = str(stage_state.get("next_action", "") or "").strip()
    if current_stage not in {
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    }:
        return None

    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    implementation_review = (
        normalized_state_evidence.get("implementation_review", {})
        if isinstance(normalized_state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    artifact_validation_locked = _artifact_validation_phase_locked_by_review_sequence(
        current_stage=current_stage,
        state_evidence=normalized_state_evidence,
    )
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    if next_action == REVIEW_BLOCKING_ACTION:
        return None

    if (
        next_action == "write_numeric_metrics_artifact"
        and callable(numeric_metrics_instruction_builder)
    ):
        return build_request(
            intent="request_artifacts",
            fallback_text=numeric_metrics_instruction_builder(),
            deferred_reason="numeric_metrics_request_deferred_until_agent_idle",
            phase="",
            phase_reason=f"{current_stage}_numeric_metrics_missing",
            work_intent="metric_completion",
        )

    if (
        next_action == "switch_to_real_small_dataset"
        and callable(switch_real_dataset_instruction_builder)
    ):
        return build_request(
            intent="dataset_switch",
            fallback_text=switch_real_dataset_instruction_builder(),
            deferred_reason="dataset_switch_deferred_until_agent_idle",
            phase="",
            phase_reason=f"{current_stage}_requires_real_dataset_switch",
            work_intent="dataset_contract_repair",
        )

    if (
        next_action == "switch_to_domain_relevant_real_dataset"
        and callable(switch_domain_relevant_dataset_instruction_builder)
    ):
        return build_request(
            intent="dataset_switch",
            fallback_text=switch_domain_relevant_dataset_instruction_builder(),
            deferred_reason="dataset_switch_deferred_until_agent_idle",
            phase="",
            phase_reason=f"{current_stage}_requires_domain_relevant_real_dataset_switch",
            work_intent="dataset_contract_repair",
        )

    if (
        next_action == "restore_real_dataset_validation"
        and callable(restore_real_dataset_instruction_builder)
    ):
        return build_request(
            intent="dataset_switch",
            fallback_text=restore_real_dataset_instruction_builder(),
            deferred_reason="dataset_switch_deferred_until_agent_idle",
            phase="",
            phase_reason=f"{current_stage}_requires_real_dataset_restore",
            work_intent="dataset_contract_repair",
        )

    targeted_phase_reason_map = {
        "generate_missing_stage1_artifacts": "stage1_missing_required_artifacts_detected",
        "document_hypothesis_faithful_validation": "stage2_hypothesis_faithful_validation_gap_detected",
        "repair_stage3_baseline_comparison_shape": "stage3_baseline_comparison_shape_gap_detected",
        "finalize_stage3_validation_capture": "stage3_validation_capture_gap_detected",
        "finalize_stage4_validation_capture": "stage4_validation_capture_gap_detected",
        "finalize_stage5_validation_capture": "stage5_validation_capture_gap_detected",
        "compare_against_stage2_baseline": "stage3_baseline_comparison_gap_detected",
        "document_novelty_note": "stage4_novelty_note_gap_detected",
        "record_controlled_fairness_check": "stage5_controlled_fairness_gap_detected",
        "generate_missing_stage2_artifacts": "stage2_missing_required_artifacts_detected",
        "generate_missing_stage3_artifacts": "stage3_missing_required_artifacts_detected",
        "generate_missing_stage4_artifacts": "stage4_missing_required_artifacts_detected",
        "generate_missing_stage5_artifacts": "stage5_missing_required_artifacts_detected",
    }
    if next_action in targeted_phase_reason_map:
        if artifact_validation_locked:
            return None
        phase_reason = targeted_phase_reason_map[next_action]
        return build_request(
            intent="request_artifacts",
            fallback_text=specialize_artifact_request_instruction(
                request_artifact_instruction_builder(),
                current_stage=current_stage,
                phase_reason=phase_reason,
                next_action=next_action,
                state_evidence=normalized_state_evidence,
            ),
            deferred_reason="artifact_request_deferred_until_agent_idle",
            phase="",
            phase_reason=phase_reason,
            work_intent="artifact_repair",
        )

    follow_up_route = str(
        follow_up_context.get("state_aware_route", "") or ""
    ).strip()
    follow_up_action = str(
        follow_up_context.get("recommended_next_action", "") or ""
    ).strip()
    if follow_up_route == "stage_contract_incomplete":
        if artifact_validation_locked:
            return None
        follow_up_phase_reason = targeted_phase_reason_map.get(
            follow_up_action,
            f"{current_stage}_follow_up_stage_contract_retry",
        )
        return build_request(
            intent="request_artifacts",
            fallback_text=specialize_artifact_request_instruction(
                request_artifact_instruction_builder(),
                current_stage=current_stage,
                phase_reason=follow_up_phase_reason,
                next_action=follow_up_action or next_action,
                state_evidence=normalized_state_evidence,
            ),
            deferred_reason="artifact_request_deferred_until_agent_idle",
            phase="",
            phase_reason=follow_up_phase_reason,
            work_intent="artifact_repair",
        )

    if risk_flags.intersection(
        {
            "required_artifacts_missing",
            "artifact_validation_failed",
            "stage_evidence_gap_detected",
        }
    ):
        if artifact_validation_locked:
            return None
        phase_reason = f"{current_stage}_state_aware_artifact_gap_detected"
        return build_request(
            intent="request_artifacts",
            fallback_text=specialize_artifact_request_instruction(
                request_artifact_instruction_builder(),
                current_stage=current_stage,
                phase_reason=phase_reason,
                next_action=next_action,
                state_evidence=normalized_state_evidence,
            ),
            deferred_reason="artifact_request_deferred_until_agent_idle",
            phase="",
            phase_reason=phase_reason,
            work_intent="artifact_repair",
        )

    return None


def build_implementation_review_request(
    *,
    stage_state: dict[str, Any],
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(stage_state, dict):
        return None

    current_stage = str(stage_state.get("current_stage", "") or "").strip()
    next_action = str(stage_state.get("next_action", "") or "").strip()
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    implementation_review = (
        normalized_state_evidence.get("implementation_review", {})
        if isinstance(normalized_state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    review_gate_status = _resolve_review_gate_status(implementation_review)
    review_blocked = (
        review_gate_status == "blocked"
        or (
            review_gate_status == "pending"
            and "implementation_fit_review_blocked" in risk_flags
        )
    )

    if current_stage not in SUPPORTED_REVIEW_STAGES:
        return None
    if not review_blocked:
        return None

    return build_request(
        intent="repair",
        fallback_text=specialize_implementation_review_instruction(
            "Project-side reviewer rejected the current executable implementation. Revise the code path to match the hypothesis before doing more artifact-oriented cleanup.",
            current_stage=current_stage,
            next_action=REVIEW_BLOCKING_ACTION,
            state_evidence=normalized_state_evidence,
        ),
        deferred_reason="implementation_review_feedback_deferred_until_agent_idle",
        phase="implementation_review",
        phase_reason="implementation_fit_review_failed",
    )


def build_explicit_phase_sequence_request(
    *,
    stage_state: dict[str, Any],
    state_evidence: dict[str, Any] | None = None,
    transition_instruction_builder: InstructionBuilder,
    request_artifact_instruction_builder: InstructionBuilder,
) -> dict[str, Any] | None:
    if not isinstance(stage_state, dict):
        return None

    current_stage = str(stage_state.get("current_stage", "") or "").strip()
    if current_stage not in SUPPORTED_REVIEW_STAGES:
        return None

    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    stage_phase_sequence = (
        normalized_state_evidence.get("stage_phase_sequence", {})
        if isinstance(normalized_state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    missing_required_phase_records = _get_missing_required_phase_records(
        normalized_state_evidence
    )
    if not missing_required_phase_records:
        return None

    normalized_missing = set(missing_required_phase_records)

    if normalized_missing == {"stage_transition"}:
        gate_pass = _stage_transition_phase_actionable(
            stage_state=stage_state,
            state_evidence=normalized_state_evidence,
        )
        return build_stage_transition_gate_request(
            transition_instruction_builder=transition_instruction_builder,
            stage_state=stage_state,
            state_evidence=normalized_state_evidence,
            gate_pass=gate_pass,
        )

    return None


def build_repair_request(
    *,
    stage_state: dict[str, Any] | None = None,
    latest_errors: list[str],
    repair_instruction_builder: InstructionBuilder,
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(latest_errors, list) or not latest_errors:
        return None
    return build_request(
        intent="repair",
        fallback_text=specialize_repair_request_instruction(
            repair_instruction_builder(),
            current_stage=(
                str(
                    (stage_state or {}).get(
                        "current_stage", "stage1_basic_validation"
                    )
                    or "stage1_basic_validation"
                ).strip()
            ),
            next_action=str((stage_state or {}).get("next_action", "") or "").strip(),
            latest_errors=latest_errors,
            state_evidence=state_evidence,
        ),
        deferred_reason="repair_request_deferred_until_agent_idle",
        phase="",
        phase_reason="runtime_or_observation_error_detected",
        work_intent="repair",
    )


def build_stage_transition_request(
    *,
    transition_instruction_builder: InstructionBuilder,
    stage_state: dict[str, Any] | None = None,
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    host_transition_gate = _extract_host_transition_gate(
        stage_state=stage_state,
        state_evidence=state_evidence,
    )
    request = build_request(
        intent=TRANSITION_APPROVAL_PHASE,
        fallback_text=specialize_stage_transition_instruction(
            transition_instruction_builder(),
            current_stage=str(
                host_transition_gate.get("current_stage", "")
                or (stage_state or {}).get("current_stage", "stage1_basic_validation")
                or "stage1_basic_validation"
            ).strip(),
            next_stage=str(
                host_transition_gate.get("candidate_next_stage", "")
                or (stage_state or {}).get("candidate_next_stage", "completed")
                or "completed"
            ).strip(),
            next_action=str(
                host_transition_gate.get("next_action", "")
                or (stage_state or {}).get("next_action", "")
                or ""
            ).strip(),
            state_evidence=state_evidence,
            transition_mode="boundary_transition",
        ),
        deferred_reason="transition_approval_deferred_until_agent_idle",
        phase=TRANSITION_APPROVAL_PHASE,
        phase_reason="transition_approval_sent_to_supervisor",
    )
    request["source_label"] = TRANSITION_APPROVAL_PHASE
    return request


def build_stage_transition_gate_request(
    *,
    transition_instruction_builder: InstructionBuilder,
    stage_state: dict[str, Any] | None = None,
    state_evidence: dict[str, Any] | None = None,
    gate_pass: bool,
) -> dict[str, Any]:
    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    host_transition_gate = _extract_host_transition_gate(
        stage_state=normalized_stage_state,
        state_evidence=state_evidence,
    )
    current_stage = str(
        host_transition_gate.get("current_stage", "")
        or normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    next_stage = str(
        host_transition_gate.get("candidate_next_stage", "")
        or normalized_stage_state.get("candidate_next_stage", "completed")
        or "completed"
    ).strip()
    next_action = str(
        host_transition_gate.get("next_action", "")
        or normalized_stage_state.get("next_action", "")
        or ""
    ).strip()
    transition_mode = "phase_gate_pass" if gate_pass else "phase_gate_blocked"
    request = build_request(
        intent=TRANSITION_APPROVAL_PHASE if gate_pass else "continue",
        fallback_text=specialize_stage_transition_instruction(
            transition_instruction_builder(),
            current_stage=current_stage,
            next_stage=next_stage,
            next_action=next_action,
            state_evidence=state_evidence,
            transition_mode=transition_mode,
        ),
        deferred_reason=(
            "transition_approval_deferred_until_agent_idle"
            if gate_pass
            else "continue_request_deferred_until_agent_idle"
        ),
        phase=TRANSITION_APPROVAL_PHASE if gate_pass else "",
        phase_reason=(
            f"{current_stage}_transition_approval_gate_passed"
            if gate_pass
            else f"{current_stage}_transition_approval_gate_blocked"
        ),
        work_intent=(
            "transition_approval_gate"
            if gate_pass
            else "transition_approval_gate_blocked"
        ),
    )
    if gate_pass:
        request["source_label"] = TRANSITION_APPROVAL_PHASE
    return request


def build_finalize_request(
    *,
    finalize_instruction_builder: InstructionBuilder,
    deferred_reason: str,
    phase_reason: str,
    stage_state: dict[str, Any] | None = None,
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return build_request(
        intent="finalize",
        fallback_text=specialize_finalize_request_instruction(
            finalize_instruction_builder(),
            current_stage=str(
                (stage_state or {}).get("current_stage", "stage1_basic_validation")
                or "stage1_basic_validation"
            ).strip(),
            phase_reason=phase_reason,
            next_action=str((stage_state or {}).get("next_action", "") or "").strip(),
            state_evidence=state_evidence,
        ),
        deferred_reason=deferred_reason,
        phase="",
        phase_reason=phase_reason,
        work_intent="finalizing",
    )


def build_continue_request(
    *,
    continue_instruction_builder: InstructionBuilder,
    stage_state: dict[str, Any] | None = None,
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return build_request(
        intent="continue",
        fallback_text=specialize_continue_request_instruction(
            continue_instruction_builder(),
            current_stage=(
                str(
                    (stage_state or {}).get(
                        "current_stage", "stage1_basic_validation"
                    )
                    or "stage1_basic_validation"
                ).strip()
            ),
            next_action=str((stage_state or {}).get("next_action", "") or "").strip(),
            state_evidence=state_evidence,
        ),
        deferred_reason="continue_nudge_deferred_until_agent_idle",
        phase="",
        phase_reason="idle_round_threshold_reached_continue_instruction_sent",
        work_intent="nudge",
    )


def should_request_stage_transition(
    stage_state: dict[str, Any],
    *,
    state_evidence: dict[str, Any] | None = None,
    stage_policy: dict[str, Any] | None = None,
) -> bool:
    del stage_policy
    host_transition_gate = _extract_host_transition_gate(
        stage_state=stage_state,
        state_evidence=state_evidence,
    )
    gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
    if gate_status:
        return bool(
            gate_status == "ready"
            and host_transition_gate.get("stage_transition_candidate", False)
        )
    return ExperimentStateMachine.should_request_stage_transition(stage_state)


def should_request_structured_finalize_now(
    stage_state: dict[str, Any],
    artifact_probe: dict[str, Any],
    *,
    required_artifacts: tuple[str, ...] | list[str] | None = None,
    stage_policy: dict[str, Any] | None = None,
) -> bool:
    del stage_policy
    return ExperimentStateMachine.should_request_structured_finalize_now(
        stage_state,
        artifact_probe,
        required_artifacts=required_artifacts,
    )


def select_request(
    *,
    stage_state: dict[str, Any],
    artifact_probe: dict[str, Any],
    latest_errors: list[str],
    idle_rounds: int,
    finalize_requested: bool,
    idle_rounds_before_finalize: int,
    idle_rounds_before_nudge: int,
    transition_instruction_builder: InstructionBuilder,
    missing_artifact_instruction_builder: InstructionBuilder,
    numeric_metrics_instruction_builder: InstructionBuilder,
    switch_real_dataset_instruction_builder: InstructionBuilder,
    switch_domain_relevant_dataset_instruction_builder: InstructionBuilder,
    restore_real_dataset_instruction_builder: InstructionBuilder | None = None,
    request_artifact_instruction_builder: InstructionBuilder | None = None,
    repair_instruction_builder: InstructionBuilder,
    finalize_instruction_builder: InstructionBuilder,
    continue_instruction_builder: InstructionBuilder,
    state_evidence: dict[str, Any] | None = None,
    stage_policy: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    implementation_review_request = build_implementation_review_request(
        stage_state=stage_state,
        state_evidence=state_evidence,
    )
    if implementation_review_request:
        return implementation_review_request

    explicit_phase_sequence_request = build_explicit_phase_sequence_request(
        stage_state=stage_state,
        state_evidence=state_evidence,
        transition_instruction_builder=transition_instruction_builder,
        request_artifact_instruction_builder=(
            request_artifact_instruction_builder
            if callable(request_artifact_instruction_builder)
            else missing_artifact_instruction_builder
        ),
    )
    if explicit_phase_sequence_request:
        return explicit_phase_sequence_request

    if should_request_stage_transition(
        stage_state,
        state_evidence=state_evidence,
        stage_policy=stage_policy,
    ):
        return build_stage_transition_request(
            transition_instruction_builder=transition_instruction_builder,
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    stage_contract_artifact_request = build_stage_contract_artifact_request(
        stage_state=stage_state,
        state_evidence=state_evidence,
        request_artifact_instruction_builder=(
            request_artifact_instruction_builder
            if callable(request_artifact_instruction_builder)
            else missing_artifact_instruction_builder
        ),
        numeric_metrics_instruction_builder=numeric_metrics_instruction_builder,
        switch_real_dataset_instruction_builder=switch_real_dataset_instruction_builder,
        switch_domain_relevant_dataset_instruction_builder=(
            switch_domain_relevant_dataset_instruction_builder
        ),
        restore_real_dataset_instruction_builder=restore_real_dataset_instruction_builder,
    )
    if stage_contract_artifact_request:
        return stage_contract_artifact_request

    repair_request = build_repair_request(
        stage_state=stage_state,
        latest_errors=latest_errors,
        repair_instruction_builder=repair_instruction_builder,
        state_evidence=state_evidence,
    )
    if repair_request:
        return repair_request

    if (
        not finalize_requested
        and should_request_structured_finalize_now(
            stage_state,
            artifact_probe,
            stage_policy=stage_policy,
        )
    ):
        return build_finalize_request(
            finalize_instruction_builder=finalize_instruction_builder,
            deferred_reason="structured_finalize_deferred_until_agent_idle",
            phase_reason="completed_run_packaging_finalize_requested",
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    if (
        idle_rounds >= idle_rounds_before_finalize
        and not finalize_requested
        and ExperimentStateMachine.should_finalize_completed_run(stage_state)
    ):
        return build_finalize_request(
            finalize_instruction_builder=finalize_instruction_builder,
            deferred_reason="finalize_request_deferred_until_agent_idle",
            phase_reason="idle_round_threshold_reached_completed_run_finalize_requested",
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    if idle_rounds >= idle_rounds_before_nudge and not finalize_requested:
        return build_continue_request(
            continue_instruction_builder=continue_instruction_builder,
            stage_state=stage_state,
            state_evidence=state_evidence,
        )

    return None


def derive_post_dispatch_updates(
    *,
    request: dict[str, Any],
    dispatch_result: dict[str, Any],
    finalize_requested: bool,
) -> dict[str, Any]:
    request = request if isinstance(request, dict) else {}
    dispatch_result = dispatch_result if isinstance(dispatch_result, dict) else {}
    request_intent = str(request.get("intent", "") or "").strip()
    dispatched = bool(dispatch_result.get("dispatched", False))
    stage_state = (
        dispatch_result.get("stage_state", {})
        if isinstance(dispatch_result.get("stage_state"), dict)
        else {}
    )
    decision = (
        dispatch_result.get("decision", {})
        if isinstance(dispatch_result.get("decision"), dict)
        else {}
    )

    clear_pending_errors = bool(dispatched and request_intent == "repair")
    decision_applied_stage_state = dict(stage_state)
    if (
        "supervisor_allow_paper_entry" not in decision_applied_stage_state
        and decision
    ):
        decision_applied_stage_state["supervisor_allow_paper_entry"] = bool(
            decision.get("allow_paper_entry", False)
        )
    should_finalize_completed_run = bool(
        dispatched
        and ExperimentStateMachine.should_finalize_completed_run(
            decision_applied_stage_state
        )
    )
    next_finalize_requested = bool(finalize_requested)
    if (
        dispatched
        and (
            request_intent == "finalize"
            or should_finalize_completed_run
        )
    ):
        next_finalize_requested = True

    return {
        "request_intent": request_intent,
        "dispatched": dispatched,
        "clear_pending_errors": clear_pending_errors,
        "finalize_requested": next_finalize_requested,
        "should_finalize_completed_run": should_finalize_completed_run,
    }


def apply_post_dispatch_updates(
    *,
    supervision_state: dict[str, Any],
    post_dispatch_updates: dict[str, Any],
    finalize_requested: bool,
) -> dict[str, Any]:
    supervision_state = supervision_state if isinstance(supervision_state, dict) else {}
    post_dispatch_updates = (
        post_dispatch_updates if isinstance(post_dispatch_updates, dict) else {}
    )
    next_finalize_requested = bool(finalize_requested)
    if post_dispatch_updates.get("clear_pending_errors", False):
        supervision_state["pending_errors"] = []
    if "finalize_requested" in post_dispatch_updates:
        next_finalize_requested = bool(
            post_dispatch_updates.get("finalize_requested", False)
        )
    return {
        "finalize_requested": next_finalize_requested,
        "should_finalize_completed_run": bool(
            post_dispatch_updates.get("should_finalize_completed_run", False)
        ),
    }
