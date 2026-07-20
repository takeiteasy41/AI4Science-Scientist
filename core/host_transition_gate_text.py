from __future__ import annotations


def build_host_transition_route_reason_prefix(
    *,
    current_stage: str,
    route_reason: str,
) -> str:
    normalized_stage = str(current_stage or "stage1_basic_validation").strip()
    normalized_route_reason = str(route_reason or "").strip()
    stage_label = normalized_stage.replace("_", " ")

    route_prefix_map = {
        "transition_ready": (
            f"Host transition gate is ready for {stage_label}."
        ),
        "implementation_review_blocked": (
            f"Host transition gate remains blocked on implementation review for {stage_label}."
        ),
        "artifact_contract_incomplete": (
            f"Host transition gate remains blocked on artifact-contract completeness for {stage_label}."
        ),
        "validator_incomplete": (
            f"Host transition gate remains blocked on validator readiness for {stage_label}."
        ),
        "stage_transition_candidate": (
            f"Host transition gate is ready for {stage_label}."
        ),
        "artifact_validation_ready": (
            f"Host transition gate remains blocked on artifact validation for {stage_label}."
        ),
        "technical_ready": (
            f"Host transition gate remains blocked on technical readiness for {stage_label}."
        ),
        "review_gate_ready": (
            f"Host transition gate remains blocked on implementation review for {stage_label}."
        ),
        "phase_sequence_ready": (
            f"Host transition gate remains blocked on hard-phase sequencing for {stage_label}."
        ),
        "validator_ready": (
            f"Host transition gate remains blocked on validator readiness for {stage_label}."
        ),
        "stage_transition_not_authorized": (
            f"Host transition gate is not yet authorized for {stage_label}."
        ),
        "transition_signal_incomplete": (
            f"Host transition gate signals are still incomplete for {stage_label}."
        ),
        "artifact_validation": (
            f"Host transition gate remains blocked on artifact validation for {stage_label}."
        ),
        "implementation_review": (
            f"Host transition gate remains blocked on implementation review for {stage_label}."
        ),
        "stage_transition": (
            f"Host transition gate is waiting on explicit stage-transition approval for {stage_label}."
        ),
    }
    return route_prefix_map.get(
        normalized_route_reason,
        (
            f"Host transition route reason is `{normalized_route_reason}` for {stage_label}."
            if normalized_route_reason
            else f"Host transition route remains active for {stage_label}."
        ),
    )


def build_host_transition_route_instruction_text(
    *,
    current_stage: str,
    next_stage: str,
    next_action: str,
    route_reason: str,
    fallback_text: str,
) -> str:
    normalized_stage = str(current_stage or "stage1_basic_validation").strip()
    normalized_next_stage = str(next_stage or normalized_stage).strip()
    normalized_next_action = str(next_action or "continue_current_stage").strip()
    normalized_route_reason = str(route_reason or "").strip()
    rendered_fallback = str(fallback_text or "").strip()

    route_prefix = build_host_transition_route_reason_prefix(
        current_stage=normalized_stage,
        route_reason=normalized_route_reason,
    )
    if normalized_route_reason == "stage_transition_candidate":
        action_clause = (
            f"Approve `{normalized_next_action}` and continue toward `{normalized_next_stage}`."
        )
    else:
        action_clause = f"Immediate focus remains `{normalized_next_action}`."

    parts = [route_prefix, action_clause]
    if rendered_fallback:
        parts.append(rendered_fallback)
    return " ".join(part for part in parts if part).strip()


def build_host_transition_route_reason_line(
    *,
    current_stage: str,
    route_reason: str,
) -> str:
    normalized_route_reason = str(route_reason or "").strip()
    if not normalized_route_reason:
        return ""
    return build_host_transition_route_reason_prefix(
        current_stage=current_stage,
        route_reason=normalized_route_reason,
    )


__all__ = [
    "build_host_transition_route_instruction_text",
    "build_host_transition_route_reason_line",
    "build_host_transition_route_reason_prefix",
]
