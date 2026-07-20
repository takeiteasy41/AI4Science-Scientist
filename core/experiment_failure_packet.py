from __future__ import annotations

from typing import Any

from core.experiment_control_contracts import (
    ARTIFACT_REPAIR_STAGE_ACTIONS,
    DATASET_SWITCH_STAGE_ACTIONS,
    TARGETED_STAGE_ACTIONS,
    get_stage_artifact_repair_action,
    normalize_supervision_decision,
    resolve_targeted_stage_action,
)
from core.experiment_schema import (
    EXPERIMENT_FAILURE_PACKET_PROVIDER,
    EXPERIMENT_FAILURE_PACKET_SCHEMA_VERSION,
    normalize_failure_packet_payload,
    normalize_objective_evaluation_payload,
    normalize_scientific_assessment_payload,
)

STATE_AWARE_STAGE_CONTRACT_BLOCKERS = {
    "real_dataset_stage_not_reached",
    "stage2_exit_criteria_not_satisfied",
}
_FAILED_RUNTIME_STATUSES = {"error", "failed", "stuck", "incomplete", "unknown"}
_TRANSITION_LIKE_DECISION_TYPES = {
    "transition_stage",
    "finalize_stage",
    "complete_run",
}
_LATER_STAGE_VALIDATION_CAPTURE_PHASE_REASONS = {
    "stage3_systematic_tuning": "stage3_validation_capture_gap_detected",
    "stage4_research_exploration": "stage4_validation_capture_gap_detected",
    "stage5_component_ablation": "stage5_validation_capture_gap_detected",
}


def _normalize_text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _resolve_failed_state_decision_type(
    *,
    next_action: str,
    runtime_status: str,
    missing_artifacts: list[str],
    invalid_artifacts: list[str],
) -> str:
    normalized_next_action = str(next_action or "").strip()
    if normalized_next_action in DATASET_SWITCH_STAGE_ACTIONS:
        return "switch_dataset"
    if normalized_next_action == "revise_hypothesis_faithful_implementation":
        return "repair"
    if normalized_next_action.startswith(("repair_", "obtain_", "inspect_")):
        return "repair"
    if normalized_next_action in TARGETED_STAGE_ACTIONS or normalized_next_action in ARTIFACT_REPAIR_STAGE_ACTIONS:
        return "request_artifacts"
    if normalized_next_action == "write_numeric_metrics_artifact":
        return "request_artifacts"
    if missing_artifacts or invalid_artifacts:
        return "request_artifacts"
    if normalized_next_action.startswith("continue_"):
        return "continue"
    if runtime_status in {"error", "failed", "stuck", "unknown"}:
        return "repair"
    return "continue"


def _extract_run_manifest_validation_problem_signals(
    *,
    artifact_validation: Any,
    artifact_probe: Any,
) -> tuple[list[str], list[str], str]:
    artifact_validation = (
        artifact_validation if isinstance(artifact_validation, dict) else {}
    )
    artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}

    def _extract_detail(source: dict[str, Any]) -> dict[str, Any]:
        details = source.get("details", {})
        if not isinstance(details, dict):
            return {}
        detail = details.get("run_manifest_json", {})
        return detail if isinstance(detail, dict) else {}

    detail = _extract_detail(artifact_validation) or _extract_detail(artifact_probe)
    validation_missing_fields = _normalize_text_list(
        detail.get("validation_missing_fields", [])
    )
    validation_errors = _normalize_text_list(detail.get("validation_errors", []))
    validation = detail.get("validation", {})
    if isinstance(validation, dict):
        validation_errors.extend(_normalize_text_list(validation.get("errors", [])))
    detail_error = str(detail.get("error", "") or "").strip()
    validation_errors = list(
        dict.fromkeys(item for item in validation_errors if str(item).strip())
    )
    return validation_missing_fields, validation_errors, detail_error


def _resolve_failed_recovery_next_action(
    *,
    current_stage: str,
    status: str,
    runtime_status: str,
    artifact_status: str,
    experiment_next_action: str,
    raw_next_action: str,
    missing_artifacts: list[str],
    invalid_artifacts: list[str],
    artifact_validation: Any,
    artifact_probe: Any,
) -> str:
    del runtime_status
    effective_next_action = (
        experiment_next_action
        or raw_next_action
        or "inspect_experiment_run_state"
    )
    normalized_stage = str(current_stage or "").strip()
    normalized_status = str(status or "").strip().lower()
    normalized_artifact_status = str(artifact_status or "").strip().lower()
    invalid_artifact_set = {
        str(item).strip() for item in invalid_artifacts if str(item).strip()
    }

    (
        validation_missing_fields,
        validation_errors,
        detail_error,
    ) = _extract_run_manifest_validation_problem_signals(
        artifact_validation=artifact_validation,
        artifact_probe=artifact_probe,
    )

    if (
        normalized_stage in _LATER_STAGE_VALIDATION_CAPTURE_PHASE_REASONS
        and normalized_artifact_status != "schema_valid"
        and normalized_status == "failed_validation"
        and "run_manifest_json" in invalid_artifact_set
        and (
            validation_missing_fields
            or validation_errors
            or detail_error
        )
    ):
        targeted_next_action = resolve_targeted_stage_action(
            normalized_stage,
            next_action=effective_next_action,
            run_manifest_missing_fields=validation_missing_fields,
            phase_reason=_LATER_STAGE_VALIDATION_CAPTURE_PHASE_REASONS.get(
                normalized_stage,
                "",
            ),
        )
        if targeted_next_action:
            return targeted_next_action

    if (
        normalized_artifact_status != "schema_valid"
        and effective_next_action == "return_structured_experiment_result"
    ):
        return get_stage_artifact_repair_action(
            normalized_stage,
            fallback="inspect_experiment_run_state",
        )

    return effective_next_action


def resolve_failed_run_supervision_decision(
    *,
    execution_stage: Any,
) -> dict[str, Any]:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    experiment_state = (
        execution_stage.get("experiment_state", {})
        if isinstance(execution_stage.get("experiment_state"), dict)
        else {}
    )
    supervision_decision = (
        execution_stage.get("supervision_decision", {})
        if isinstance(execution_stage.get("supervision_decision"), dict)
        else {}
    )
    artifact_probe = (
        execution_stage.get("artifact_probe", {})
        if isinstance(execution_stage.get("artifact_probe"), dict)
        else {}
    )
    artifact_validation = (
        execution_stage.get("artifact_validation", {})
        if isinstance(execution_stage.get("artifact_validation"), dict)
        else {}
    )
    stage_snapshot = (
        execution_stage.get("stage_snapshot", {})
        if isinstance(execution_stage.get("stage_snapshot"), dict)
        else {}
    )
    status = str(execution_stage.get("status", "unknown") or "unknown").strip().lower()
    runtime_status = str(
        execution_stage.get("runtime_status", "unknown") or "unknown"
    ).strip().lower()
    failed_like = status == "failed" or runtime_status in _FAILED_RUNTIME_STATUSES

    current_stage = str(
        experiment_state.get("current_stage")
        or stage_snapshot.get("current_stage")
        or execution_stage.get("current_stage")
        or supervision_decision.get("current_stage")
        or "stage1_basic_validation"
    ).strip() or "stage1_basic_validation"
    next_stage = str(
        experiment_state.get("candidate_next_stage")
        or stage_snapshot.get("candidate_next_stage")
        or supervision_decision.get("next_stage")
        or current_stage
    ).strip() or current_stage
    experiment_next_action = str(
        experiment_state.get("next_recommended_action")
        or stage_snapshot.get("next_action")
        or stage_snapshot.get("next_recommended_action")
        or ""
    ).strip()
    raw_next_action = str(supervision_decision.get("next_action") or "").strip()
    missing_artifacts = _normalize_text_list(artifact_probe.get("missing", []))
    invalid_artifacts = _normalize_text_list(artifact_probe.get("invalid", []))
    if not missing_artifacts:
        missing_artifacts = _normalize_text_list(artifact_validation.get("missing", []))
    if not invalid_artifacts:
        invalid_artifacts = _normalize_text_list(artifact_validation.get("invalid", []))
    effective_next_action = _resolve_failed_recovery_next_action(
        current_stage=current_stage,
        status=status,
        runtime_status=runtime_status,
        artifact_status=str(
            execution_stage.get("artifact_status", "unavailable") or "unavailable"
        ).strip(),
        experiment_next_action=experiment_next_action,
        raw_next_action=raw_next_action,
        missing_artifacts=missing_artifacts,
        invalid_artifacts=invalid_artifacts,
        artifact_validation=artifact_validation,
        artifact_probe=artifact_probe,
    )

    effective_fallback = {
        "decision_type": _resolve_failed_state_decision_type(
            next_action=effective_next_action,
            runtime_status=runtime_status,
            missing_artifacts=missing_artifacts,
            invalid_artifacts=invalid_artifacts,
        ),
        "current_stage": current_stage,
        "next_stage": next_stage,
        "next_action": effective_next_action,
        "immediate_priority": effective_next_action,
        "requires_artifact_regeneration": bool(missing_artifacts or invalid_artifacts)
        or effective_next_action in TARGETED_STAGE_ACTIONS
        or effective_next_action in ARTIFACT_REPAIR_STAGE_ACTIONS
        or effective_next_action == "write_numeric_metrics_artifact",
        "requires_dataset_switch": effective_next_action in DATASET_SWITCH_STAGE_ACTIONS,
        "allow_stage_exit": False,
        "allow_paper_entry": False,
        "missing_artifacts": missing_artifacts,
        "evidence": [],
        "rationale": "Failure-state recovery aligned supervision decision to current experiment-state truth.",
        "source": "failure_state_recovery",
    }
    latest_error = str(execution_stage.get("latest_error", "") or "").strip()
    latest_observation_error = str(
        execution_stage.get("latest_observation_error", "") or ""
    ).strip()
    latest_errors = [
        item for item in [latest_error, latest_observation_error] if item
    ]

    normalized_raw = normalize_supervision_decision(
        supervision_decision,
        fallback={
            **effective_fallback,
            "source": str(supervision_decision.get("source", "") or "").strip(),
        },
        latest_errors=latest_errors,
    )
    should_override = bool(
        failed_like
        and (
            normalized_raw.get("next_action") != experiment_next_action
            or normalized_raw.get("next_action") != effective_next_action
            or str(normalized_raw.get("current_stage", "") or "").strip() != current_stage
            or bool(normalized_raw.get("allow_stage_exit", False))
            or bool(normalized_raw.get("allow_paper_entry", False))
            or str(normalized_raw.get("decision_type", "") or "").strip().lower()
            in _TRANSITION_LIKE_DECISION_TYPES
        )
    )
    if should_override:
        return normalize_supervision_decision(
            {},
            fallback=effective_fallback,
            latest_errors=latest_errors,
        )
    return normalized_raw


def build_failure_packet(
    *,
    execution_stage: Any,
    analysis_stage: Any = None,
) -> dict[str, Any]:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    if not execution_stage:
        return {}

    analysis_stage = analysis_stage if isinstance(analysis_stage, dict) else {}

    status = str(execution_stage.get("status", "unknown") or "unknown").strip()
    runtime_status = str(
        execution_stage.get("runtime_status", "unknown") or "unknown"
    ).strip()
    artifact_status = str(
        execution_stage.get("artifact_status", "unavailable") or "unavailable"
    ).strip()
    metric_status = str(
        execution_stage.get("metric_status", "unavailable") or "unavailable"
    ).strip()
    scientific_completion_ready = bool(
        analysis_stage.get("scientific_completion_ready", False)
    )

    if (
        status == "completed"
        and runtime_status == "completed"
        and artifact_status == "schema_valid"
        and metric_status == "valid"
        and scientific_completion_ready
    ):
        return {}

    experiment_state = (
        execution_stage.get("experiment_state", {})
        if isinstance(execution_stage.get("experiment_state"), dict)
        else {}
    )
    supervision_decision = resolve_failed_run_supervision_decision(
        execution_stage=execution_stage
    )
    objective_assessment = normalize_objective_evaluation_payload(
        analysis_stage.get("objective_assessment", {})
        if isinstance(analysis_stage.get("objective_assessment"), dict)
        else {}
    )
    objective_blockers = (
        objective_assessment.get("blocking_issues", [])
        if isinstance(objective_assessment.get("blocking_issues", []), list)
        else []
    )
    scientific_assessment = normalize_scientific_assessment_payload(
        analysis_stage.get("scientific_assessment", {})
        if isinstance(analysis_stage.get("scientific_assessment"), dict)
        else {}
    )
    artifact_validation = (
        execution_stage.get("artifact_validation", {})
        if isinstance(execution_stage.get("artifact_validation"), dict)
        else {}
    )
    artifact_probe = (
        execution_stage.get("artifact_probe", {})
        if isinstance(execution_stage.get("artifact_probe"), dict)
        else {}
    )
    dataset_selection = (
        execution_stage.get("dataset_selection", {})
        if isinstance(execution_stage.get("dataset_selection"), dict)
        else {}
    )
    data_source = (
        execution_stage.get("artifacts", {}).get("data_source", {})
        if isinstance(execution_stage.get("artifacts", {}).get("data_source"), dict)
        else {}
    )

    stage_snapshot = (
        execution_stage.get("stage_snapshot", {})
        if isinstance(execution_stage.get("stage_snapshot"), dict)
        else {}
    )
    current_stage = str(
        experiment_state.get("current_stage")
        or stage_snapshot.get("current_stage")
        or execution_stage.get("current_stage")
        or "unknown"
    ).strip()
    fallback_stage = current_stage or "stage1_basic_validation"
    fallback_next_stage = str(
        experiment_state.get("candidate_next_stage")
        or stage_snapshot.get("candidate_next_stage")
        or fallback_stage
    ).strip() or fallback_stage
    experiment_next_action = str(
        experiment_state.get("next_recommended_action")
        or stage_snapshot.get("next_action")
        or stage_snapshot.get("next_recommended_action")
        or ""
    ).strip()
    decision_next_action = str(
        supervision_decision.get("next_action") or ""
    ).strip()
    next_action = str(
        decision_next_action
        or experiment_next_action
        or "inspect_experiment_run_state"
    ).strip()
    missing_artifacts = (
        artifact_probe.get("missing", [])
        if isinstance(artifact_probe.get("missing", []), list)
        else []
    )
    invalid_artifacts = (
        artifact_probe.get("invalid", [])
        if isinstance(artifact_probe.get("invalid", []), list)
        else []
    )
    if not missing_artifacts:
        missing_artifacts = (
            artifact_validation.get("missing", [])
            if isinstance(artifact_validation.get("missing", []), list)
            else []
        )
    has_state_aware_stage_contract_blocker = any(
        str(item).strip() in STATE_AWARE_STAGE_CONTRACT_BLOCKERS
        for item in objective_blockers
    )

    if runtime_status in {"error", "failed", "unknown"}:
        failure_type = "runtime_failure"
        failure_stage = "execution_runtime"
        summary = "Experiment runtime did not complete successfully."
    elif artifact_status != "schema_valid":
        failure_type = "artifact_validation_failure"
        failure_stage = "artifact_contract"
        summary = (
            "Experiment run ended without satisfying the structured artifact contract."
        )
    elif metric_status != "valid":
        failure_type = "metric_validation_failure"
        failure_stage = "metrics_contract"
        summary = (
            "Experiment run did not produce valid numeric metrics required by the "
            "experiment contract."
        )
    elif has_state_aware_stage_contract_blocker:
        failure_type = "stage_contract_incomplete"
        failure_stage = current_stage or "analysis_gate"
        summary = (
            "The run satisfied the technical artifact contract but the supervised "
            "stage gate is still incomplete."
        )
    elif not scientific_completion_ready:
        failure_type = "scientific_credibility_failure"
        failure_stage = current_stage or "analysis_gate"
        summary = (
            "The run passed technical validation but did not satisfy scientific "
            "credibility requirements."
        )
    elif current_stage not in {
        "completed",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    }:
        failure_type = "stage_contract_incomplete"
        failure_stage = current_stage
        summary = "The run did not satisfy the current supervised stage contract."
    else:
        failure_type = "objective_or_stage_failure"
        failure_stage = current_stage
        summary = "The run did not reach a paper-ready experiment state."

    blockers: list[str] = []
    if runtime_status != "completed":
        blockers.append(f"runtime_status:{runtime_status}")
    if artifact_status != "schema_valid":
        blockers.append(f"artifact_status:{artifact_status}")
    if metric_status != "valid":
        blockers.append(f"metric_status:{metric_status}")
    if current_stage and current_stage != "completed":
        blockers.append(f"current_stage:{current_stage}")

    scientific_verdict = str(scientific_assessment.get("verdict", "") or "").strip()
    if scientific_verdict and not scientific_completion_ready:
        blockers.append(f"scientific_verdict:{scientific_verdict}")
    blockers.extend(str(item) for item in missing_artifacts if str(item).strip())
    blockers.extend(
        f"invalid_artifact:{str(item)}"
        for item in invalid_artifacts
        if str(item).strip()
    )
    if isinstance(objective_blockers, list):
        blockers.extend(
            str(item)
            for item in objective_blockers
            if str(item).strip()
        )
    blockers = list(dict.fromkeys(blockers))
    latest_error = str(execution_stage.get("latest_error", "") or "")[:1200]
    normalized_supervision_decision = normalize_supervision_decision(
        supervision_decision,
        fallback={
            "decision_type": str(
                supervision_decision.get("decision_type", "") or ""
            ).strip()
            or (
                "repair"
                if runtime_status in {"error", "failed", "unknown"}
                else (
                    "request_artifacts"
                    if missing_artifacts or invalid_artifacts
                    else "continue"
                )
            ),
            "current_stage": fallback_stage,
            "next_stage": fallback_next_stage,
            "next_action": next_action or "inspect_experiment_run_state",
            "immediate_priority": next_action or "inspect_experiment_run_state",
            "requires_artifact_regeneration": bool(
                missing_artifacts or invalid_artifacts
            ),
            "allow_stage_exit": False,
            "allow_paper_entry": False,
            "missing_artifacts": [
                str(item) for item in missing_artifacts if str(item).strip()
            ],
            "evidence": blockers[:6],
            "rationale": (
                "Failure packet fallback normalized an incomplete supervision "
                "decision snapshot."
            ),
            "source": str(
                supervision_decision.get("source", "") or "failure_packet_recovery"
            ).strip()
            or "failure_packet_recovery",
        },
        latest_errors=[latest_error] if latest_error else [],
    )

    return normalize_failure_packet_payload(
        {
            "schema_version": EXPERIMENT_FAILURE_PACKET_SCHEMA_VERSION,
            "provider": EXPERIMENT_FAILURE_PACKET_PROVIDER,
            "failure_type": failure_type,
            "failure_stage": failure_stage,
            "summary": summary,
            "execution_status": status,
            "runtime_status": runtime_status,
            "artifact_status": artifact_status,
            "metric_status": metric_status,
            "current_stage": current_stage,
            "next_action": next_action,
            "blocking_issues": blockers,
            "missing_artifacts": [
                str(item) for item in missing_artifacts if str(item).strip()
            ],
            "invalid_artifacts": [
                str(item) for item in invalid_artifacts if str(item).strip()
            ],
            "latest_error": latest_error,
            "latest_observation_error": str(
                execution_stage.get("latest_observation_error", "") or ""
            )[:1200],
            "latest_message_excerpt": str(
                execution_stage.get("latest_agent_message", "") or ""
            )[:1200],
            "run_id": str(execution_stage.get("run_id", "") or ""),
            "sandbox_id": str(execution_stage.get("sandbox_id", "") or ""),
            "artifact_root": str(execution_stage.get("artifact_root", "") or ""),
            "dataset_selection": dataset_selection,
            "data_source": data_source,
            "supervision_decision": normalized_supervision_decision,
            "objective_assessment": objective_assessment,
            "scientific_assessment": scientific_assessment,
        }
    )
