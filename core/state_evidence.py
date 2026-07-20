from __future__ import annotations

from typing import Any

from core.experiment_state_machine import (
    resolve_review_findings_verdict as _resolve_review_findings_verdict_via_state_machine,
    resolve_review_gate_status as _resolve_review_gate_status_via_state_machine,
)
from core.experiment_control_contracts import get_stage_continue_action
from core.experiment_state_summary import (
    build_artifact_contract_status,
    build_compact_supervision_state_view,
    build_supervision_stage_consistency,
    extract_stage_phase_sequence_summary,
)
from core.stage_runtime_config import build_stage_runtime_config


HOST_EXPERIMENT_STAGE_ORDER = [
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
]


def _resolve_review_gate_status(implementation_review: dict[str, Any] | None) -> str:
    return _resolve_review_gate_status_via_state_machine(implementation_review)


def _resolve_review_findings_verdict(
    implementation_review: dict[str, Any] | None,
) -> str:
    review = implementation_review if isinstance(implementation_review, dict) else {}
    findings_verdict = str(
        review.get("findings_verdict", review.get("verdict", "")) or ""
    ).strip()
    if findings_verdict:
        return findings_verdict
    return _resolve_review_findings_verdict_via_state_machine(implementation_review)


def _parse_bool_text(value: Any, *, default: bool = False) -> bool:
    normalized = str(value or "").strip().lower()
    if normalized in {"true", "1", "yes", "ready", "passed"}:
        return True
    if normalized in {"false", "0", "no", "blocked", "pending", "failed"}:
        return False
    return bool(default)


def build_state_evidence(
    *,
    stage_state: dict[str, Any],
    artifact_probe: dict[str, Any],
    latest_errors: list[str],
    experiment_state_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    current_stage = str(
        stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    stage_status_map = (
        stage_state.get("stage_status", {})
        if isinstance(stage_state.get("stage_status", {}), dict)
        else {}
    )
    current_stage_status = (
        stage_status_map.get(current_stage, {})
        if isinstance(stage_status_map.get(current_stage, {}), dict)
        else {}
    )
    current_stage_evidence = _normalize_text_list(
        current_stage_status.get("evidence", []),
        limit=24,
    )
    current_stage_exit_criteria = _normalize_text_list(
        current_stage_status.get("exit_criteria", []),
        limit=6,
    )
    evidence_map = _parse_stage_evidence_map(current_stage_evidence)

    details = (
        artifact_probe.get("details", {})
        if isinstance(artifact_probe.get("details", {}), dict)
        else {}
    )
    metrics_probe = (
        details.get("metrics_json", {})
        if isinstance(details.get("metrics_json", {}), dict)
        else {}
    )
    dataset_probe = (
        details.get("dataset_manifest_json", {})
        if isinstance(details.get("dataset_manifest_json", {}), dict)
        else {}
    )
    run_manifest_probe = (
        details.get("run_manifest_json", {})
        if isinstance(details.get("run_manifest_json", {}), dict)
        else {}
    )
    report_probe = (
        details.get("report_md", {})
        if isinstance(details.get("report_md", {}), dict)
        else {}
    )
    missing_artifacts = _normalize_text_list(artifact_probe.get("missing", []), limit=8)
    invalid_artifacts = _normalize_text_list(artifact_probe.get("invalid", []), limit=8)
    run_manifest_missing_fields = _normalize_text_list(
        run_manifest_probe.get("stage_evidence_missing_fields", []),
        limit=8,
    )
    stage_consistency = build_supervision_stage_consistency(
        stage_snapshot=stage_state,
        experiment_state_summary=(
            experiment_state_summary
            if isinstance(experiment_state_summary, dict)
            else {}
        ),
    )
    follow_up_context = _extract_follow_up_context(experiment_state_summary)
    implementation_review = _extract_implementation_review(
        experiment_state_summary,
        current_stage=current_stage,
    )
    experiment_state_artifact_scope_id = str(
        (
            experiment_state_summary.get("artifact_scope_id", "")
            if isinstance(experiment_state_summary, dict)
            else ""
        )
        or ""
    ).strip()
    summary_supervision_state = build_compact_supervision_state_view(
        experiment_state_summary.get("supervision_state", {})
        if isinstance(experiment_state_summary, dict)
        else {}
    )
    stage_phase_sequence = extract_stage_phase_sequence_summary(
        supervision_state=summary_supervision_state,
        current_stage=current_stage,
        completed_stages=_normalize_completed_stage_list(
            stage_state.get("completed_stages", [])
        ),
    )
    artifact_contract_status = (
        experiment_state_summary.get("artifact_contract_status", {})
        if isinstance(experiment_state_summary, dict)
        and isinstance(experiment_state_summary.get("artifact_contract_status", {}), dict)
        and experiment_state_summary.get("artifact_contract_status", {})
        else build_artifact_contract_status(
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            current_stage=current_stage,
            current_stage_status_entry=current_stage_status,
        )
    )
    stage_exit_gates = _build_stage_exit_gates(
        current_stage=current_stage,
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        implementation_review=implementation_review,
        stage_phase_sequence=stage_phase_sequence,
        evidence_map=evidence_map,
        artifact_contract_status=artifact_contract_status,
    )
    host_transition_gate = _extract_host_transition_gate(
        experiment_state_summary=(
            experiment_state_summary
            if isinstance(experiment_state_summary, dict)
            else {}
        ),
        stage_state=stage_state,
        stage_phase_sequence=stage_phase_sequence,
        artifact_contract_status=artifact_contract_status,
        implementation_review=implementation_review,
    )
    current_stage_runtime_config = (
        experiment_state_summary.get("current_stage_runtime_config", {})
        if isinstance(experiment_state_summary, dict)
        and isinstance(
            experiment_state_summary.get("current_stage_runtime_config", {}), dict
        )
        and experiment_state_summary.get("current_stage_runtime_config", {})
        else build_stage_runtime_config(
            current_stage,
            next_stage=str(stage_state.get("candidate_next_stage", "") or "").strip()
            or None,
            artifact_scope_id=experiment_state_artifact_scope_id,
        )
    )
    key_evidence_summary = _build_key_evidence_summary(
        current_stage=current_stage,
        current_stage_status=str(current_stage_status.get("status", "") or "").strip(),
        next_action=str(stage_state.get("next_action", "") or "").strip(),
        missing_artifacts=missing_artifacts,
        invalid_artifacts=invalid_artifacts,
        run_manifest_missing_fields=run_manifest_missing_fields,
        stage_consistency=stage_consistency,
        follow_up_context=follow_up_context,
        implementation_review=implementation_review,
        stage_phase_sequence=stage_phase_sequence,
    )

    risk_flags: list[str] = []
    if latest_errors:
        risk_flags.append("runtime_or_observation_errors_present")
    if missing_artifacts:
        risk_flags.append("required_artifacts_missing")
    if invalid_artifacts:
        risk_flags.append("artifact_validation_failed")
    if evidence_map.get("is_real_data", "").lower() == "false" or dataset_probe.get(
        "is_real_data"
    ) is False:
        risk_flags.append("synthetic_or_unverified_data_detected")
    if evidence_map.get("domain_relevant_data", "").lower() == "false":
        risk_flags.append("dataset_domain_mismatch_detected")
    if evidence_map.get("fixed_candidate_pool_compliant", "").lower() == "false":
        risk_flags.append("fixed_candidate_pool_violation_detected")
    if run_manifest_missing_fields:
        risk_flags.append("stage_evidence_gap_detected")
    if evidence_map.get("dataset_fallback_in_progress", "").lower() == "true":
        risk_flags.append("dataset_fallback_in_progress")
    if evidence_map.get("dataset_selection_thrash_detected", "").lower() == "true":
        risk_flags.append("dataset_selection_thrash_detected")
    if stage_consistency.get("consistency_status") == "mismatch_detected":
        risk_flags.append("stage_summary_mismatch_detected")
    if (
        not bool(stage_state.get("current_stage_exit_ready", False))
        and str(stage_state.get("next_action", "") or "").strip()
    ):
        risk_flags.append("stage_exit_not_ready")
    if str(follow_up_context.get("state_aware_route", "") or "").strip() == "stage_contract_incomplete":
        risk_flags.append("follow_up_stage_contract_retry")
    review_gate_status = _resolve_review_gate_status(implementation_review)
    if review_gate_status == "blocked":
        risk_flags.append("implementation_fit_review_blocked")
    if (
        review_gate_status == "exhausted"
        or bool(implementation_review.get("round_limit_reached", False))
    ):
        risk_flags.append("implementation_fit_review_round_limit_reached")
    if (
        current_stage in HOST_EXPERIMENT_STAGE_ORDER
        and not bool(stage_phase_sequence.get("sequence_ready", False))
    ):
        risk_flags.append("stage_phase_sequence_incomplete")

    return {
        "current_stage": current_stage,
        "current_stage_status": str(
            current_stage_status.get("status", "") or ""
        ).strip(),
        "current_stage_exit_ready": bool(
            stage_state.get("current_stage_exit_ready", False)
        ),
        "candidate_next_stage": str(
            stage_state.get("candidate_next_stage", "") or ""
        ).strip(),
        "next_action": str(stage_state.get("next_action", "") or "").strip(),
        "completed_stages": _normalize_text_list(
            stage_state.get("completed_stages", []),
            limit=8,
        ),
        "missing_artifacts": missing_artifacts,
        "invalid_artifacts": invalid_artifacts,
        "artifact_readiness": {
            "probe_ready": bool(artifact_probe.get("ready", False)),
            "metrics_ready": bool(metrics_probe.get("ready", False)),
            "dataset_manifest_ready": bool(dataset_probe.get("ready", False)),
            "run_manifest_ready": bool(run_manifest_probe.get("ready", False)),
            "report_ready": bool(report_probe.get("ready", False)),
        },
        "data_signals": {
            "dataset_source": str(dataset_probe.get("source", "") or "").strip(),
            "is_real_data": bool(dataset_probe.get("is_real_data", False)),
            "domain_relevant_data": evidence_map.get("domain_relevant_data", ""),
            "fixed_candidate_pool_compliant": evidence_map.get(
                "fixed_candidate_pool_compliant", ""
            ),
        },
        "stage_evidence_signals": {
            "current_stage_evidence": current_stage_evidence,
            "current_stage_exit_criteria": current_stage_exit_criteria,
            "parsed_evidence": evidence_map,
            "run_manifest_stage_evidence_ready": bool(
                run_manifest_probe.get("stage_evidence_ready", False)
            ),
            "run_manifest_stage_evidence_missing_fields": run_manifest_missing_fields,
        },
        "stage_consistency": stage_consistency,
        "follow_up_context": follow_up_context,
        "current_stage_runtime_config": current_stage_runtime_config,
        "implementation_review": implementation_review,
        "artifact_contract_status": artifact_contract_status,
        "stage_phase_sequence": stage_phase_sequence,
        "stage_exit_gates": stage_exit_gates,
        "host_transition_gate": host_transition_gate,
        "key_evidence_summary": key_evidence_summary,
        "risk_flags": risk_flags[:8],
        "latest_errors": latest_errors,
    }


def _normalize_completed_stage_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        str(stage_name).strip()
        for stage_name in value
        if str(stage_name).strip() in HOST_EXPERIMENT_STAGE_ORDER
    ]


def _resolve_effective_review_stage(
    *,
    current_stage: str,
    completed_stages: list[str] | None = None,
) -> str:
    normalized_current_stage = str(current_stage or "").strip()
    if normalized_current_stage in HOST_EXPERIMENT_STAGE_ORDER:
        return normalized_current_stage

    normalized_completed_stages = _normalize_completed_stage_list(
        completed_stages if isinstance(completed_stages, list) else []
    )
    if normalized_current_stage == "completed":
        for stage_name in reversed(HOST_EXPERIMENT_STAGE_ORDER):
            if stage_name in normalized_completed_stages:
                return stage_name

    return ""


def _get_host_transition_gate_from_state_evidence(
    state_evidence: dict[str, Any] | None,
) -> dict[str, Any]:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    host_transition_gate = (
        normalized_state_evidence.get("host_transition_gate", {})
        if isinstance(normalized_state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    return host_transition_gate if isinstance(host_transition_gate, dict) else {}


def _format_host_transition_gate_compact_text(
    host_transition_gate: dict[str, Any] | None,
) -> str:
    normalized_gate = (
        host_transition_gate if isinstance(host_transition_gate, dict) else {}
    )
    if not normalized_gate:
        return "none"
    missing_required_phase_records = _normalize_text_list(
        normalized_gate.get("missing_required_phase_records", []),
        limit=4,
    )
    return (
        f"status:{str(normalized_gate.get('gate_status', '') or 'unknown').strip() or 'unknown'};"
        f"route:{str(normalized_gate.get('route_reason', '') or 'unknown').strip() or 'unknown'};"
        f"candidate:{bool(normalized_gate.get('stage_transition_candidate', False))};"
        f"missing:{','.join(missing_required_phase_records) or 'none'}"
    )


def build_state_evidence_summary_text(state_evidence: dict[str, Any]) -> str:
    if not isinstance(state_evidence, dict) or not state_evidence:
        return "- No derived state-aware evidence available."

    artifact_readiness = (
        state_evidence.get("artifact_readiness", {})
        if isinstance(state_evidence.get("artifact_readiness", {}), dict)
        else {}
    )
    data_signals = (
        state_evidence.get("data_signals", {})
        if isinstance(state_evidence.get("data_signals", {}), dict)
        else {}
    )
    stage_evidence_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    stage_consistency = (
        state_evidence.get("stage_consistency", {})
        if isinstance(state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    follow_up_context = (
        state_evidence.get("follow_up_context", {})
        if isinstance(state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    implementation_review = (
        state_evidence.get("implementation_review", {})
        if isinstance(state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    stage_phase_sequence = (
        state_evidence.get("stage_phase_sequence", {})
        if isinstance(state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    current_stage_runtime_config = (
        state_evidence.get("current_stage_runtime_config", {})
        if isinstance(state_evidence.get("current_stage_runtime_config", {}), dict)
        else {}
    )
    stage_exit_gates = (
        state_evidence.get("stage_exit_gates", [])
        if isinstance(state_evidence.get("stage_exit_gates", []), list)
        else []
    )
    host_transition_gate = _get_host_transition_gate_from_state_evidence(
        state_evidence
    )
    key_evidence_summary = _normalize_text_list(
        state_evidence.get("key_evidence_summary", []),
        limit=6,
    )

    lines = [
        f"- Current stage status: {state_evidence.get('current_stage_status', 'unknown') or 'unknown'}",
        f"- Stage exit ready: {bool(state_evidence.get('current_stage_exit_ready', False))}",
        f"- Candidate next stage: {state_evidence.get('candidate_next_stage', '') or 'unknown'}",
        f"- Next action: {state_evidence.get('next_action', '') or 'unknown'}",
        (
            "- Stage consistency: "
            f"status={stage_consistency.get('consistency_status', 'unknown') or 'unknown'}, "
            f"source={stage_consistency.get('canonical_stage_source', '') or 'unknown'}, "
            f"host_summary={bool(stage_consistency.get('host_summary_available', False))}"
        ),
        (
            "- Stage consistency mismatches: "
            + (", ".join(stage_consistency.get("mismatches", [])) or "none")
        ),
        f"- Missing artifacts: {', '.join(state_evidence.get('missing_artifacts', [])) or 'none'}",
        f"- Invalid artifacts: {', '.join(state_evidence.get('invalid_artifacts', [])) or 'none'}",
        (
            "- Artifact readiness: "
            f"probe={bool(artifact_readiness.get('probe_ready', False))}, "
            f"metrics={bool(artifact_readiness.get('metrics_ready', False))}, "
            f"dataset_manifest={bool(artifact_readiness.get('dataset_manifest_ready', False))}, "
            f"run_manifest={bool(artifact_readiness.get('run_manifest_ready', False))}, "
            f"report={bool(artifact_readiness.get('report_ready', False))}"
        ),
        (
            "- Data signals: "
            f"source={data_signals.get('dataset_source', '') or 'unknown'}, "
            f"is_real_data={bool(data_signals.get('is_real_data', False))}, "
            f"domain_relevant_data={data_signals.get('domain_relevant_data', '') or 'unknown'}"
        ),
        (
            "- Stage evidence gaps: "
            + (
                ", ".join(
                    stage_evidence_signals.get(
                        "run_manifest_stage_evidence_missing_fields", []
                    )
                )
                or "none"
            )
        ),
        (
            "- Follow-up specialization: "
            f"intent={follow_up_context.get('follow_up_intent', '') or 'none'}, "
            f"route={follow_up_context.get('state_aware_route', '') or 'none'}, "
            "recommended_next_action="
            f"{follow_up_context.get('recommended_next_action', '') or 'none'}"
        ),
        (
            "- Implementation review: "
            f"verdict={implementation_review.get('verdict', '') or 'none'}, "
            f"attempt={implementation_review.get('review_attempt', 0) or 0}/"
            f"{implementation_review.get('max_rounds', 0) or 0}, "
            f"source={implementation_review.get('review_source', '') or 'none'}, "
            f"origin_source={implementation_review.get('origin_review_source', '') or implementation_review.get('review_source', '') or 'none'}, "
            f"used_cached_result={bool(implementation_review.get('used_cached_result', False))}, "
            f"round_limit_reached={bool(implementation_review.get('round_limit_reached', False))}"
        ),
        (
            "- Implementation review summary: "
            + (implementation_review.get("summary", "") or "none")
        ),
        (
            "- Stage phase sequence: "
            f"tracked_stage={stage_phase_sequence.get('tracked_stage', '') or 'none'}, "
            f"recorded={','.join(stage_phase_sequence.get('recorded_sequence', [])) or 'none'}, "
            f"missing={','.join(stage_phase_sequence.get('missing_required_phase_records', [])) or 'none'}, "
            f"ready={bool(stage_phase_sequence.get('sequence_ready', False))}"
        ),
        (
            "- Host transition gate: "
            + _format_host_transition_gate_compact_text(host_transition_gate)
        ),
        (
            "- Current stage runtime config: "
            f"stage={current_stage_runtime_config.get('stage', '') or 'none'}, "
            "next_stage="
            f"{((current_stage_runtime_config.get('transition_contract', {}) if isinstance(current_stage_runtime_config.get('transition_contract', {}), dict) else {}).get('next_stage', '') or 'none')}, "
            "required_exit_sequence="
            f"{'->'.join((current_stage_runtime_config.get('transition_contract', {}) if isinstance(current_stage_runtime_config.get('transition_contract', {}), dict) else {}).get('required_exit_phase_sequence', [])) or 'none'}"
        ),
        (
            "- Stage exit gates: "
            + (
                "; ".join(
                    (
                        f"{str(item.get('gate', '') or 'unknown')}:"
                        f"{str(item.get('status', '') or 'unknown')}"
                    )
                    for item in stage_exit_gates
                    if isinstance(item, dict)
                )
                or "none"
            )
        ),
        f"- Key evidence summary: {'; '.join(key_evidence_summary) or 'none'}",
        f"- Risk flags: {', '.join(state_evidence.get('risk_flags', [])) or 'none'}",
    ]
    return "\n".join(lines)


def build_state_controller_evidence_summary_text(state_evidence: dict[str, Any]) -> str:
    if not isinstance(state_evidence, dict) or not state_evidence:
        return "- No derived state-aware evidence available."

    artifact_readiness = (
        state_evidence.get("artifact_readiness", {})
        if isinstance(state_evidence.get("artifact_readiness", {}), dict)
        else {}
    )
    data_signals = (
        state_evidence.get("data_signals", {})
        if isinstance(state_evidence.get("data_signals", {}), dict)
        else {}
    )
    stage_evidence_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    stage_consistency = (
        state_evidence.get("stage_consistency", {})
        if isinstance(state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    follow_up_context = (
        state_evidence.get("follow_up_context", {})
        if isinstance(state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    implementation_review = (
        state_evidence.get("implementation_review", {})
        if isinstance(state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    stage_phase_sequence = (
        state_evidence.get("stage_phase_sequence", {})
        if isinstance(state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    stage_exit_gates = (
        state_evidence.get("stage_exit_gates", [])
        if isinstance(state_evidence.get("stage_exit_gates", []), list)
        else []
    )
    missing_artifacts = _normalize_text_list(
        state_evidence.get("missing_artifacts", []),
        limit=4,
    )
    invalid_artifacts = _normalize_text_list(
        state_evidence.get("invalid_artifacts", []),
        limit=4,
    )
    missing_fields = _normalize_text_list(
        stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
        limit=4,
    )
    risk_flags = _normalize_text_list(
        state_evidence.get("risk_flags", []),
        limit=5,
    )
    key_evidence_summary = _normalize_text_list(
        state_evidence.get("key_evidence_summary", []),
        limit=4,
    )
    host_transition_gate = _get_host_transition_gate_from_state_evidence(
        state_evidence
    )

    stage_line = (
        "- stage="
        f"{state_evidence.get('current_stage', 'unknown') or 'unknown'};"
        f"status={state_evidence.get('current_stage_status', 'unknown') or 'unknown'};"
        f"exit_ready={bool(state_evidence.get('current_stage_exit_ready', False))};"
        f"next_stage={state_evidence.get('candidate_next_stage', '') or 'unknown'};"
        f"next_action={state_evidence.get('next_action', '') or 'unknown'}"
    )
    artifact_line = (
        "- artifacts="
        f"missing:{','.join(missing_artifacts) or 'none'};"
        f"invalid:{','.join(invalid_artifacts) or 'none'};"
        "ready:"
        f"probe={bool(artifact_readiness.get('probe_ready', False))},"
        f"metrics={bool(artifact_readiness.get('metrics_ready', False))},"
        f"dataset={bool(artifact_readiness.get('dataset_manifest_ready', False))},"
        f"run_manifest={bool(artifact_readiness.get('run_manifest_ready', False))},"
        f"report={bool(artifact_readiness.get('report_ready', False))}"
    )
    data_line = (
        "- data="
        f"source:{data_signals.get('dataset_source', '') or 'unknown'};"
        f"real:{bool(data_signals.get('is_real_data', False))};"
        f"domain:{data_signals.get('domain_relevant_data', '') or 'unknown'}"
    )
    consistency_line = (
        "- consistency="
        f"status:{stage_consistency.get('consistency_status', '') or 'unknown'};"
        f"source:{stage_consistency.get('canonical_stage_source', '') or 'unknown'};"
        f"mismatches:{','.join(_normalize_text_list(stage_consistency.get('mismatches', []), limit=3)) or 'none'}"
    )
    lines = [
        stage_line,
        artifact_line,
        data_line,
        consistency_line,
    ]
    if missing_fields:
        lines.append("- stage_evidence_gaps=" + ",".join(missing_fields))
    if follow_up_context:
        lines.append(
            "- follow_up="
            f"intent:{follow_up_context.get('follow_up_intent', '') or 'none'};"
            f"route:{follow_up_context.get('state_aware_route', '') or 'none'};"
            "action:"
            f"{follow_up_context.get('recommended_next_action', '') or 'none'}"
        )
    if implementation_review:
        lines.append(
            "- implementation_review="
            f"verdict:{implementation_review.get('verdict', '') or 'none'};"
            f"gate:{_resolve_review_gate_status(implementation_review) or 'pending'};"
            f"attempt:{implementation_review.get('review_attempt', 0) or 0}/"
            f"{implementation_review.get('max_rounds', 0) or 0};"
            f"cached:{bool(implementation_review.get('used_cached_result', False))};"
            f"round_limit:{bool(implementation_review.get('round_limit_reached', False))}"
        )
        summary = str(implementation_review.get("summary", "") or "").strip()
        if summary:
            lines.append("- implementation_review_summary=" + summary[:180])
    if stage_phase_sequence:
        lines.append(
            "- stage_phase="
            f"tracked:{stage_phase_sequence.get('tracked_stage', '') or 'none'};"
            f"recorded:{','.join(_normalize_text_list(stage_phase_sequence.get('recorded_sequence', []), limit=6)) or 'none'};"
            f"missing:{','.join(_normalize_text_list(stage_phase_sequence.get('missing_required_phase_records', []), limit=4)) or 'none'};"
            f"ready:{bool(stage_phase_sequence.get('sequence_ready', False))}"
        )
    if host_transition_gate:
        lines.append(
            "- transition_gate="
            + _format_host_transition_gate_compact_text(host_transition_gate)
        )
    if stage_exit_gates:
        compact_gates = [
            (
                f"{str(item.get('gate', '') or 'unknown')}="
                f"{str(item.get('status', '') or 'unknown')}"
            )
            for item in stage_exit_gates[:6]
            if isinstance(item, dict)
        ]
        if compact_gates:
            lines.append("- exit_gates=" + ";".join(compact_gates))
    if key_evidence_summary:
        lines.append("- key_evidence=" + ";".join(key_evidence_summary))
    lines.append("- risk_flags=" + (",".join(risk_flags) or "none"))
    return "\n".join(lines)


def build_state_aware_priority_summary_text(state_evidence: dict[str, Any]) -> str:
    if not isinstance(state_evidence, dict) or not state_evidence:
        return ""

    stage_consistency = (
        state_evidence.get("stage_consistency", {})
        if isinstance(state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    missing_artifacts = _normalize_text_list(
        state_evidence.get("missing_artifacts", []),
        limit=6,
    )
    invalid_artifacts = _normalize_text_list(
        state_evidence.get("invalid_artifacts", []),
        limit=6,
    )
    stage_evidence_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    missing_fields = _normalize_text_list(
        stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
        limit=6,
    )
    risk_flags = _normalize_text_list(
        state_evidence.get("risk_flags", []),
        limit=6,
    )
    follow_up_context = (
        state_evidence.get("follow_up_context", {})
        if isinstance(state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    implementation_review = (
        state_evidence.get("implementation_review", {})
        if isinstance(state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    stage_phase_sequence = (
        state_evidence.get("stage_phase_sequence", {})
        if isinstance(state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    host_transition_gate = _get_host_transition_gate_from_state_evidence(
        state_evidence
    )
    current_stage = str(
        state_evidence.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    current_status = str(
        state_evidence.get("current_stage_status", "") or "unknown"
    ).strip() or "unknown"
    candidate_next_stage = str(
        state_evidence.get("candidate_next_stage", "") or "unknown"
    ).strip() or "unknown"
    next_action = str(state_evidence.get("next_action", "") or "unknown").strip() or "unknown"
    consistency_status = str(
        stage_consistency.get("consistency_status", "") or "unknown"
    ).strip() or "unknown"
    artifact_gap_parts: list[str] = []
    if missing_artifacts:
        artifact_gap_parts.append(f"missing:{','.join(missing_artifacts)}")
    if invalid_artifacts:
        artifact_gap_parts.append(f"invalid:{','.join(invalid_artifacts)}")
    artifact_gap_text = "; ".join(artifact_gap_parts) if artifact_gap_parts else "none"

    lines = [
        "State-aware priority snapshot:",
        f"- current_stage={current_stage}; status={current_status}; exit_ready={bool(state_evidence.get('current_stage_exit_ready', False))}",
        f"- candidate_next_stage={candidate_next_stage}; next_action={next_action}",
        f"- artifact_gaps={artifact_gap_text}",
        f"- stage_evidence_gaps={','.join(missing_fields) or 'none'}",
        f"- stage_consistency={consistency_status}",
    ]
    follow_up_intent = str(
        follow_up_context.get("follow_up_intent", "") or ""
    ).strip()
    follow_up_route = str(
        follow_up_context.get("state_aware_route", "") or ""
    ).strip()
    follow_up_action = str(
        follow_up_context.get("recommended_next_action", "") or ""
    ).strip()
    if follow_up_intent or follow_up_route:
        lines.append(
            "- follow_up_specialization="
            f"intent:{follow_up_intent or 'none'};"
            f"route:{follow_up_route or 'none'}"
        )
    if implementation_review:
        lines.append(
            "- implementation_review="
            f"verdict:{implementation_review.get('verdict', '') or 'none'};"
            f"gate_status:{_resolve_review_gate_status(implementation_review) or 'pending'};"
            f"attempt:{implementation_review.get('review_attempt', 0) or 0}/"
            f"{implementation_review.get('max_rounds', 0) or 0};"
            f"source:{implementation_review.get('review_source', '') or 'none'};"
            f"origin_source:{implementation_review.get('origin_review_source', '') or implementation_review.get('review_source', '') or 'none'};"
            f"cached:{bool(implementation_review.get('used_cached_result', False))};"
            f"round_limit_reached:{bool(implementation_review.get('round_limit_reached', False))}"
        )
    if stage_phase_sequence:
        lines.append(
            "- stage_phase_sequence="
            f"tracked_stage:{stage_phase_sequence.get('tracked_stage', '') or 'none'};"
            f"recorded:{','.join(stage_phase_sequence.get('recorded_sequence', [])) or 'none'};"
            f"missing:{','.join(stage_phase_sequence.get('missing_required_phase_records', [])) or 'none'};"
            f"ready:{bool(stage_phase_sequence.get('sequence_ready', False))}"
        )
    if host_transition_gate:
        lines.append(
            "- host_transition_gate="
            + _format_host_transition_gate_compact_text(host_transition_gate)
        )
    current_stage_runtime_config = (
        state_evidence.get("current_stage_runtime_config", {})
        if isinstance(state_evidence.get("current_stage_runtime_config", {}), dict)
        else {}
    )
    transition_contract = (
        current_stage_runtime_config.get("transition_contract", {})
        if isinstance(current_stage_runtime_config.get("transition_contract", {}), dict)
        else {}
    )
    if current_stage_runtime_config:
        lines.append(
            "- stage_runtime_config="
            f"stage:{current_stage_runtime_config.get('stage', '') or 'none'};"
            f"next_stage:{transition_contract.get('next_stage', '') or 'none'};"
            "required_exit_sequence:"
            f"{'->'.join(transition_contract.get('required_exit_phase_sequence', [])) or 'none'}"
        )
    stage_exit_gates = (
        state_evidence.get("stage_exit_gates", [])
        if isinstance(state_evidence.get("stage_exit_gates", []), list)
        else []
    )
    if stage_exit_gates:
        compact_gates = [
            (
                f"{str(item.get('gate', '') or 'unknown')}:"
                f"{str(item.get('status', '') or 'unknown')}"
            )
            for item in stage_exit_gates
            if isinstance(item, dict)
        ]
        if compact_gates:
            lines.append("- stage_exit_gates=" + ";".join(compact_gates[:6]))
    lines.append(f"- risk_flags={','.join(risk_flags) or 'none'}")
    return "\n".join(lines)


def append_state_aware_priority_summary(
    instruction: str,
    *,
    state_evidence: dict[str, Any],
) -> str:
    base_instruction = str(instruction or "").strip()
    summary = build_state_aware_priority_summary_text(state_evidence)
    if not summary:
        return base_instruction
    if "State-aware priority snapshot:" in base_instruction:
        return base_instruction
    if not base_instruction:
        return summary
    return f"{base_instruction}\n\n{summary}"


def build_state_aware_follow_up_summary_text(state_evidence: dict[str, Any]) -> str:
    if not isinstance(state_evidence, dict) or not state_evidence:
        return ""

    current_stage = str(
        state_evidence.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    next_action = str(state_evidence.get("next_action", "") or "unknown").strip()
    candidate_next_stage = str(
        state_evidence.get("candidate_next_stage", "") or "unknown"
    ).strip()
    missing_artifacts = _normalize_text_list(
        state_evidence.get("missing_artifacts", []),
        limit=4,
    )
    invalid_artifacts = _normalize_text_list(
        state_evidence.get("invalid_artifacts", []),
        limit=4,
    )
    stage_evidence_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    missing_fields = _normalize_text_list(
        stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
        limit=4,
    )
    follow_up_context = (
        state_evidence.get("follow_up_context", {})
        if isinstance(state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    implementation_review = (
        state_evidence.get("implementation_review", {})
        if isinstance(state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    stage_phase_sequence = (
        state_evidence.get("stage_phase_sequence", {})
        if isinstance(state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    host_transition_gate = _get_host_transition_gate_from_state_evidence(
        state_evidence
    )
    risk_flags = _normalize_text_list(
        state_evidence.get("risk_flags", []),
        limit=5,
    )

    artifact_parts: list[str] = []
    if missing_artifacts:
        artifact_parts.append("missing:" + ",".join(missing_artifacts))
    if invalid_artifacts:
        artifact_parts.append("invalid:" + ",".join(invalid_artifacts))
    if missing_fields:
        artifact_parts.append("stage_evidence:" + ",".join(missing_fields))

    compact_context_parts: list[str] = []
    follow_up_route = str(
        follow_up_context.get("state_aware_route", "") or ""
    ).strip()
    follow_up_action = str(
        follow_up_context.get("recommended_next_action", "") or ""
    ).strip()
    if follow_up_route:
        compact_context_parts.append(f"route:{follow_up_route}")
    if follow_up_action and follow_up_action != next_action:
        compact_context_parts.append(f"follow_up_action:{follow_up_action}")
    transition_gate_status = str(
        host_transition_gate.get("gate_status", "") or ""
    ).strip()
    transition_route_reason = str(
        host_transition_gate.get("route_reason", "") or ""
    ).strip()
    if transition_gate_status:
        compact_context_parts.append(f"transition_gate:{transition_gate_status}")
    if transition_route_reason:
        compact_context_parts.append(
            f"transition_route:{transition_route_reason}"
        )

    review_verdict = _resolve_review_findings_verdict(implementation_review)
    review_gate = _resolve_review_gate_status(implementation_review)
    review_attempt = int(implementation_review.get("review_attempt", 0) or 0)
    review_max_rounds = int(implementation_review.get("max_rounds", 0) or 0)
    if review_verdict or review_attempt or review_max_rounds:
        review_text = f"{review_verdict or 'none'}/{review_gate or 'pending'}"
        if review_attempt or review_max_rounds:
            review_text += f"/{review_attempt}/{review_max_rounds}"
        compact_context_parts.append("review:" + review_text)

    missing_required_phases = _normalize_text_list(
        stage_phase_sequence.get("missing_required_phase_records", []),
        limit=2,
    )
    if missing_required_phases:
        compact_context_parts.append(
            "missing_phase:" + ",".join(missing_required_phases)
        )

    redundant_risk_flags = {
        "required_artifacts_missing",
        "artifact_validation_failed",
        "stage_evidence_gap_detected",
        "stage_exit_not_ready",
        "follow_up_stage_contract_retry",
    }
    compact_risk_flags = [
        flag for flag in risk_flags if flag not in redundant_risk_flags
    ][:2]
    if compact_risk_flags:
        compact_context_parts.append("risks:" + ",".join(compact_risk_flags))

    lines = [
        "Follow-up snapshot:",
        (
            f"- stage={current_stage}; next_action={next_action}; "
            f"next_stage={candidate_next_stage}; "
            f"exit_ready={bool(state_evidence.get('current_stage_exit_ready', False))}"
        ),
        "- artifact_gaps=" + ("; ".join(artifact_parts) if artifact_parts else "none"),
    ]
    if compact_context_parts:
        lines.append("- context=" + "; ".join(compact_context_parts))
    return "\n".join(lines)


def append_state_aware_follow_up_summary(
    instruction: str,
    *,
    state_evidence: dict[str, Any],
) -> str:
    base_instruction = str(instruction or "").strip()
    summary = build_state_aware_follow_up_summary_text(state_evidence)
    if not summary:
        return base_instruction
    if "Follow-up snapshot:" in base_instruction:
        return base_instruction
    if not base_instruction:
        return summary
    return f"{base_instruction}\n\n{summary}"


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _extract_host_transition_gate(
    *,
    experiment_state_summary: dict[str, Any] | None,
    stage_state: dict[str, Any] | None,
    stage_phase_sequence: dict[str, Any] | None,
    artifact_contract_status: dict[str, Any] | None = None,
    implementation_review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    summary = experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    candidate = (
        summary.get("host_transition_gate", {})
        if isinstance(summary.get("host_transition_gate", {}), dict)
        else {}
    )
    if candidate:
        return dict(candidate)

    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    normalized_stage_phase_sequence = (
        stage_phase_sequence if isinstance(stage_phase_sequence, dict) else {}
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
    missing_required_phase_records = _normalize_text_list(
        normalized_stage_phase_sequence.get("missing_required_phase_records", []),
        limit=4,
    )
    normalized_artifact_contract_status = (
        artifact_contract_status if isinstance(artifact_contract_status, dict) else {}
    )
    normalized_implementation_review = (
        implementation_review if isinstance(implementation_review, dict) else {}
    )
    review_gate_status = _resolve_review_gate_status(normalized_implementation_review)
    review_gate_ready = review_gate_status in {"passed", "exhausted", "skipped"}
    if normalized_artifact_contract_status:
        artifact_contract_ready = bool(
            normalized_artifact_contract_status.get("ready", False)
        )
        validator_ready = bool(
            normalized_artifact_contract_status.get("validator_ready", False)
        )
    else:
        missing_artifacts = _normalize_text_list(
            normalized_stage_state.get("missing_artifacts", []),
            limit=8,
        )
        invalid_artifacts = _normalize_text_list(
            normalized_stage_state.get("invalid_artifacts", []),
            limit=8,
        )
        artifact_contract_ready = bool(not missing_artifacts and not invalid_artifacts)
        validator_ready = True
    completed_packaging_ready = bool(
        candidate_next_stage == "completed"
        and not stage_transition_candidate
        and not missing_required_phase_records
        and bool(normalized_stage_state.get("current_stage_exit_ready", False))
        and next_action == get_stage_continue_action("completed")
    )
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
    elif completed_packaging_ready:
        gate_status = "ready"
        route_reason = "completed_packaging_ready"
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


def _parse_stage_evidence_map(evidence_items: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in evidence_items:
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = str(key).strip()
        value = str(value).strip()
        if key:
            parsed[key] = value
    return parsed


def _build_key_evidence_summary(
    *,
    current_stage: str,
    current_stage_status: str,
    next_action: str,
    missing_artifacts: list[str],
    invalid_artifacts: list[str],
    run_manifest_missing_fields: list[str],
    stage_consistency: dict[str, Any],
    follow_up_context: dict[str, Any],
    implementation_review: dict[str, Any],
    stage_phase_sequence: dict[str, Any] | None = None,
) -> list[str]:
    summary = [
        f"current_stage={current_stage or 'unknown'}",
        f"current_stage_status={current_stage_status or 'unknown'}",
        f"next_action={next_action or 'unknown'}",
        (
            "consistency_status="
            f"{stage_consistency.get('consistency_status', 'unknown') or 'unknown'}"
        ),
    ]
    if missing_artifacts:
        summary.append(f"missing_artifacts={','.join(missing_artifacts)}")
    if invalid_artifacts:
        summary.append(f"invalid_artifacts={','.join(invalid_artifacts)}")
    if run_manifest_missing_fields:
        summary.append(
            "run_manifest_stage_evidence_missing="
            f"{','.join(run_manifest_missing_fields)}"
        )
    mismatches = (
        stage_consistency.get("mismatches", [])
        if isinstance(stage_consistency.get("mismatches", []), list)
        else []
    )
    if mismatches:
        summary.append(f"stage_consistency_mismatches={len(mismatches)}")
    follow_up_intent = str(
        follow_up_context.get("follow_up_intent", "") or ""
    ).strip()
    state_aware_route = str(
        follow_up_context.get("state_aware_route", "") or ""
    ).strip()
    if follow_up_intent:
        summary.append(f"follow_up_intent={follow_up_intent}")
    if state_aware_route:
        summary.append(f"follow_up_state_aware_route={state_aware_route}")
    review_verdict = _resolve_review_findings_verdict(implementation_review)
    if review_verdict:
        summary.append(f"implementation_review_verdict={review_verdict}")
    review_gate_status = _resolve_review_gate_status(implementation_review)
    if review_gate_status != "pending":
        summary.append(f"implementation_review_gate_status={review_gate_status}")
    review_source = str(implementation_review.get("review_source", "") or "").strip()
    if review_source:
        summary.append(f"implementation_review_source={review_source}")
    origin_review_source = str(
        implementation_review.get("origin_review_source", "") or ""
    ).strip()
    if origin_review_source:
        summary.append(f"implementation_review_origin_source={origin_review_source}")
    if bool(implementation_review.get("used_cached_result", False)):
        summary.append("implementation_review_cached_result=true")
    normalized_stage_phase_sequence = (
        stage_phase_sequence if isinstance(stage_phase_sequence, dict) else {}
    )
    tracked_stage = str(
        normalized_stage_phase_sequence.get("tracked_stage", "") or ""
    ).strip()
    if tracked_stage:
        summary.append(f"stage_phase_tracked_stage={tracked_stage}")
    missing_phase_records = _normalize_text_list(
        normalized_stage_phase_sequence.get("missing_required_phase_records", []),
        limit=3,
    )
    if missing_phase_records:
        summary.append(
            "stage_phase_missing=" + ",".join(missing_phase_records)
        )
    elif normalized_stage_phase_sequence.get("sequence_ready", False):
        summary.append("stage_phase_sequence_ready=true")
    return summary[:8]


def _build_stage_exit_gates(
    *,
    current_stage: str,
    stage_state: dict[str, Any],
    artifact_probe: dict[str, Any],
    implementation_review: dict[str, Any],
    stage_phase_sequence: dict[str, Any] | None = None,
    evidence_map: dict[str, str] | None = None,
    artifact_contract_status: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    evidence_map = evidence_map if isinstance(evidence_map, dict) else {}
    normalized_stage_phase_sequence = (
        stage_phase_sequence if isinstance(stage_phase_sequence, dict) else {}
    )
    artifact_contract_status = (
        artifact_contract_status
        if isinstance(artifact_contract_status, dict) and artifact_contract_status
        else build_artifact_contract_status(
            stage_state=stage_state,
            artifact_probe=artifact_probe,
            current_stage=current_stage,
        )
    )
    technical_ready = str(evidence_map.get("technical_ready", "") or "").strip().lower()
    review_gate_ready = str(evidence_map.get("review_gate_ready", "") or "").strip().lower()
    artifact_validation_ready = str(
        evidence_map.get("artifact_validation_ready", "") or ""
    ).strip().lower()
    phase_sequence_ready = str(
        evidence_map.get("phase_sequence_ready", "") or ""
    ).strip().lower()
    validator_ready = str(evidence_map.get("validator_ready", "") or "").strip().lower()
    composed_exit_gate_ready = str(
        evidence_map.get("composed_exit_gate_ready", "") or ""
    ).strip().lower()
    review_gate_status = str(evidence_map.get("review_gate_status", "") or "").strip().lower()
    missing_required_phase_records = _normalize_text_list(
        evidence_map.get("missing_required_phase_records", "").split(",")
        if evidence_map.get("missing_required_phase_records")
        else normalized_stage_phase_sequence.get("missing_required_phase_records", []),
        limit=4,
    )

    if any(
        signal
        for signal in (
            technical_ready,
            review_gate_ready,
            artifact_validation_ready,
            phase_sequence_ready,
            validator_ready,
            composed_exit_gate_ready,
        )
    ):
        def _status(flag: str) -> str:
            if flag == "true":
                return "ready"
            if flag == "false":
                return "blocked"
            return "pending"

        phase_sequence_ready_flag = (
            _parse_bool_text(phase_sequence_ready, default=False)
            if phase_sequence_ready
            else bool(normalized_stage_phase_sequence.get("sequence_ready", False))
        )
        has_phase_sequence_signal = bool(
            phase_sequence_ready_flag or missing_required_phase_records
        )
        artifact_gate_status = _status(artifact_validation_ready)
        if (
            artifact_gate_status == "ready"
            and not artifact_contract_status.get("ready", False)
            and artifact_contract_status.get("blocking_reason", "")
            == "artifact_contract_incomplete"
        ):
            artifact_gate_status = "blocked"
        if artifact_gate_status == "pending":
            artifact_gate_status = (
                "ready"
                if artifact_contract_status.get("ready", False)
                else (
                    "blocked"
                    if artifact_contract_status.get("blocking_reason", "")
                    == "artifact_contract_incomplete"
                    else "pending"
                )
            )
        review_note = "Reviewer gate status is derived from the current stage snapshot."
        if review_gate_status:
            review_note = f"review_gate_status={review_gate_status}"
        elif _resolve_review_gate_status(implementation_review) != "pending":
            review_note = (
                "review_gate_status="
                + _resolve_review_gate_status(implementation_review)
            )
        phase_note = (
            "All required exit phases were recorded in order."
            if phase_sequence_ready_flag
            else (
                "missing_required_phase_records="
                + (",".join(missing_required_phase_records) or "unknown")
            )
        )
        validator_gate_status = _status(validator_ready)
        if validator_gate_status == "pending":
            validator_gate_status = (
                "ready"
                if artifact_contract_status.get("validator_ready", False)
                else "blocked"
            )
        return [
            {"order": 1, "gate": "technical_ready", "status": _status(technical_ready)},
            {"order": 2, "gate": "review_gate_ready", "status": _status(review_gate_ready), "note": review_note},
            {
                "order": 3,
                "gate": "artifact_validation_ready",
                "status": artifact_gate_status,
                "note": "compat_alias_for_artifact_contract",
            },
            {"order": 4, "gate": "phase_sequence_ready", "status": _status("true" if phase_sequence_ready_flag else "false" if has_phase_sequence_signal else phase_sequence_ready), "note": phase_note},
            {"order": 5, "gate": "validator_ready", "status": validator_gate_status},
            {"order": 6, "gate": "composed_exit_gate_ready", "status": _status(composed_exit_gate_ready)},
        ]

    resolved_review_gate_status = _resolve_review_gate_status(implementation_review)
    if resolved_review_gate_status == "blocked":
        review_status = "blocked"
    elif resolved_review_gate_status in {"exhausted", "passed", "skipped"}:
        review_status = "ready"
    else:
        review_status = "pending"

    phase_ready = bool(normalized_stage_phase_sequence.get("sequence_ready", False))
    missing_required_phase_records = _normalize_text_list(
        normalized_stage_phase_sequence.get("missing_required_phase_records", []),
        limit=4,
    )
    artifact_status = (
        "ready"
        if artifact_contract_status.get("ready", False)
        else (
            "blocked"
            if artifact_contract_status.get("blocking_reason", "")
            == "artifact_contract_incomplete"
            else "pending"
        )
    )
    exit_ready = bool(stage_state.get("current_stage_exit_ready", False))
    composed_status = "ready" if exit_ready else "blocked"

    return [
        {"order": 1, "gate": "technical_ready", "status": artifact_status},
        {"order": 2, "gate": "review_gate_ready", "status": review_status},
        {
            "order": 3,
            "gate": "artifact_validation_ready",
            "status": artifact_status,
            "note": "compat_alias_for_artifact_contract",
        },
        {
            "order": 4,
            "gate": "phase_sequence_ready",
            "status": "ready" if phase_ready else ("blocked" if missing_required_phase_records else "pending"),
        },
        {
            "order": 5,
            "gate": "validator_ready",
            "status": (
                "ready"
                if artifact_contract_status.get("validator_ready", False)
                else "blocked"
            ),
        },
        {"order": 6, "gate": "composed_exit_gate_ready", "status": composed_status},
    ]


def _extract_implementation_review(
    experiment_state_summary: dict[str, Any] | None,
    *,
    current_stage: str,
) -> dict[str, Any]:
    summary = experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    supervision_state = build_compact_supervision_state_view(
        summary.get("supervision_state", {})
        if isinstance(summary.get("supervision_state", {}), dict)
        else {}
    )
    review_root = (
        supervision_state.get("implementation_fit_review", {})
        if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
        else (
            summary.get("implementation_fit_review", {})
            if isinstance(summary.get("implementation_fit_review", {}), dict)
            else {}
        )
    )
    stages = (
        review_root.get("stages", {})
        if isinstance(review_root.get("stages", {}), dict)
        else {}
    )
    completed_stages = _normalize_completed_stage_list(
        summary.get("completed_stages", [])
    )
    review_stage = _resolve_effective_review_stage(
        current_stage=current_stage,
        completed_stages=completed_stages,
    )
    stage_review = (
        stages.get(review_stage, {})
        if isinstance(stages.get(review_stage, {}), dict)
        else {}
    )
    latest_result = (
        stage_review.get("latest_result", {})
        if isinstance(stage_review.get("latest_result", {}), dict)
        else {}
    )
    if not latest_result:
        return {}
    dispatch_root = (
        supervision_state.get("implementation_fit_review_dispatch", {})
        if isinstance(supervision_state.get("implementation_fit_review_dispatch", {}), dict)
        else {}
    )
    phase_fsm = (
        supervision_state.get("stage_phase_fsm", {})
        if isinstance(supervision_state.get("stage_phase_fsm", {}), dict)
        else {}
    )
    if dispatch_root or phase_fsm:
        stage_dispatch = (
            dispatch_root.get(review_stage, {})
            if isinstance(dispatch_root.get(review_stage, {}), dict)
            else {}
        )
        stage_entry = (
            (
                phase_fsm.get("stages", {})
                if isinstance(phase_fsm.get("stages", {}), dict)
                else {}
            ).get(review_stage, {})
            if isinstance(phase_fsm, dict)
            else {}
        )
        recorded_sequence = _normalize_text_list(
            stage_entry.get("recorded_sequence", [])
            if isinstance(stage_entry, dict)
            else [],
            limit=8,
        )
        if "implementation_review" not in set(recorded_sequence):
            return {}
        current_digest = str(latest_result.get("implementation_digest", "") or "").strip()
        current_review_attempt = int(latest_result.get("review_attempt", 0) or 0)
        current_gate_status = str(
            latest_result.get("gate_status", "") or ""
        ).strip().lower()
        dispatch_digest = str(
            stage_dispatch.get("implementation_digest", "") or ""
        ).strip()
        dispatch_review_attempt = int(stage_dispatch.get("review_attempt", 0) or 0)
        dispatch_gate_status = str(
            stage_dispatch.get("gate_status", "") or ""
        ).strip().lower()
        if current_digest:
            if (
                dispatch_digest != current_digest
                or dispatch_review_attempt != current_review_attempt
            ):
                return {}
        elif current_review_attempt > 0:
            if dispatch_review_attempt != current_review_attempt:
                return {}
        elif (
            current_gate_status != dispatch_gate_status
            or int(stage_dispatch.get("round", 0) or 0) <= 0
        ):
            return {}
    findings_verdict = _resolve_review_findings_verdict(latest_result)
    return {
        "findings_verdict": findings_verdict,
        "verdict": findings_verdict,
        "gate_status": _resolve_review_gate_status(latest_result),
        "summary": str(latest_result.get("summary", "") or "").strip(),
        "review_source": str(latest_result.get("review_source", "") or "").strip(),
        "origin_review_source": str(
            latest_result.get(
                "origin_review_source",
                latest_result.get("review_source", ""),
            )
            or ""
        ).strip(),
        "used_cached_result": bool(latest_result.get("used_cached_result", False)),
        "review_attempt": int(latest_result.get("review_attempt", 0) or 0),
        "max_rounds": int(
            latest_result.get("max_rounds", review_root.get("max_rounds", 0)) or 0
        ),
        "round_limit_reached": bool(
            latest_result.get("round_limit_reached", False)
        ),
        "policy": str(latest_result.get("policy", "") or "").strip(),
        "blocking_issues": _normalize_text_list(
            latest_result.get("blocking_issues", []),
            limit=4,
        ),
        "required_changes": _normalize_text_list(
            latest_result.get("required_changes", []),
            limit=4,
        ),
        "entrypoints": _normalize_text_list(
            latest_result.get("entrypoints", []),
            limit=4,
        ),
        "evidence_paths": _normalize_text_list(
            latest_result.get("evidence_paths", []),
            limit=4,
        ),
    }


def _extract_follow_up_context(
    experiment_state_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    summary = experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    supervision_state = build_compact_supervision_state_view(
        summary.get("supervision_state", {})
        if isinstance(summary.get("supervision_state", {}), dict)
        else {}
    )
    resume_context = (
        supervision_state.get("resume_context", {})
        if isinstance(supervision_state.get("resume_context", {}), dict)
        else {}
    )
    synthetic_host_follow_up_context = {
        "requested_stage": str(
            summary.get("current_stage", "") or summary.get("requested_stage", "") or ""
        ).strip(),
        "follow_up_intent": str(summary.get("follow_up_intent", "") or "").strip(),
        "recommended_next_action": str(
            summary.get("recommended_next_action", "")
            or summary.get("next_recommended_action", "")
            or ""
        ).strip(),
        "state_aware_route": str(summary.get("state_aware_route", "") or "").strip(),
    }
    if (
        not synthetic_host_follow_up_context["follow_up_intent"]
        and bool(summary.get("requires_stage_contract_retry", False))
    ):
        synthetic_host_follow_up_context["follow_up_intent"] = (
            "resume_stage_contract_retry"
        )

    for candidate in (
        summary.get("follow_up_experiment_plan", {}),
        summary.get("host_retry_plan_summary", {}),
        summary.get("follow_up_context", {}),
        synthetic_host_follow_up_context,
        (
            resume_context.get("follow_up_context", {})
            if isinstance(resume_context.get("follow_up_context", {}), dict)
            else {}
        ),
        resume_context,
    ):
        normalized = _normalize_follow_up_context_candidate(candidate)
        if normalized:
            return normalized
    return {}


def _normalize_follow_up_context_candidate(value: Any) -> dict[str, Any]:
    context = value if isinstance(value, dict) else {}
    follow_up_intent = str(
        context.get("follow_up_intent", "") or context.get("plan_type", "") or ""
    ).strip()
    recommended_next_action = str(
        context.get("recommended_next_action", "") or context.get("reason", "") or ""
    ).strip()
    state_aware_route = str(context.get("state_aware_route", "") or "").strip()
    if not (follow_up_intent or recommended_next_action or state_aware_route):
        return {}
    compact = {
        "resume_requested": bool(context.get("resume_requested", False)),
        "requested_stage": str(
            context.get("requested_stage", "")
            or context.get("start_stage", "")
            or context.get("current_stage", "")
            or ""
        ).strip(),
        "follow_up_intent": follow_up_intent,
        "recommended_next_action": recommended_next_action,
        "state_aware_route": state_aware_route,
    }
    return {
        key: item
        for key, item in compact.items()
        if item not in ("", [], {}) and item is not False
    }
