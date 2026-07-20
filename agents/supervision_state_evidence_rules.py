from __future__ import annotations

from typing import Any

from agents.implementation_fit_reviewer import (
    REVIEW_BLOCKING_ACTION,
    SUPPORTED_REVIEW_STAGES,
)
from core.experiment_control_contracts import (
    TARGETED_STAGE_ACTIONS,
    get_stage_artifact_repair_action,
    get_stage_continue_action,
    get_stage_targeted_action,
    resolve_targeted_stage_action,
)
from core.supervision_context import SupervisionDecisionContext


RULE_HARD_DECISION_SOURCE = "rule_hard_state_evidence"


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def resolve_state_evidence_rule(
    *,
    context: SupervisionDecisionContext,
    state_evidence: dict[str, Any],
    current_decision_type: str,
) -> dict[str, Any] | None:
    if not isinstance(state_evidence, dict) or not state_evidence:
        return None

    current_stage = str(
        context.stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    risk_flags = {
        str(item).strip()
        for item in state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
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
    review_round_limit_reached = bool(
        implementation_review.get("round_limit_reached", False)
    )
    if not risk_flags:
        return None

    if (
        "runtime_or_observation_errors_present" in risk_flags
        and current_decision_type != "repair"
    ):
        return {
            "name": "runtime_or_observation_errors_present",
            "intent": "repair",
            "fallback_text": _build_runtime_error_rule_text(context),
            "preserve_latest_errors": True,
        }

    if current_stage == "stage2_real_dataset_validation" and (
        "synthetic_or_unverified_data_detected" in risk_flags
        or "dataset_domain_mismatch_detected" in risk_flags
        or "fixed_candidate_pool_violation_detected" in risk_flags
    ):
        if current_decision_type not in {"switch_dataset", "repair"}:
            return {
                "name": "stage2_real_dataset_risk",
                "intent": "dataset_switch",
                "fallback_text": _build_dataset_risk_rule_text(
                    state_evidence=state_evidence
                ),
                "preserve_latest_errors": False,
            }

    if (
        current_stage in SUPPORTED_REVIEW_STAGES
        and "implementation_fit_review_blocked" in risk_flags
        and not review_round_limit_reached
        and current_decision_type not in {"repair"}
    ):
        return {
            "name": "implementation_fit_review_blocked",
            "intent": "repair",
            "fallback_text": _build_implementation_review_rule_text(
                current_stage=current_stage,
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        current_stage
        in {
            "stage1_basic_validation",
            "stage2_real_dataset_validation",
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        }
        and (
            "required_artifacts_missing" in risk_flags
            or "artifact_validation_failed" in risk_flags
        )
        and current_decision_type not in {"request_artifacts", "repair"}
    ):
        return {
            "name": "artifact_contract_not_ready",
            "intent": "request_artifacts",
            "fallback_text": _build_artifact_contract_rule_text(
                current_stage=current_stage,
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        current_stage
        in {
            "stage1_basic_validation",
            "stage2_real_dataset_validation",
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        }
        and "stage_evidence_gap_detected" in risk_flags
        and current_decision_type not in {"request_artifacts", "repair"}
    ):
        return {
            "name": "stage_evidence_gap_detected",
            "intent": "request_artifacts",
            "fallback_text": _build_stage_evidence_rule_text(
                current_stage=current_stage,
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
        }

    if (
        current_stage
        in {
            "stage2_real_dataset_validation",
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        }
        and "follow_up_stage_contract_retry" in risk_flags
        and current_decision_type not in {"request_artifacts", "repair"}
    ):
        return {
            "name": "follow_up_stage_contract_retry",
            "intent": "request_artifacts",
            "fallback_text": _build_follow_up_stage_contract_rule_text(
                current_stage=current_stage,
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        current_stage in SUPPORTED_REVIEW_STAGES
        and "stage_phase_sequence_incomplete" in risk_flags
        and current_decision_type
        in {"transition_stage", "complete_run", "finalize_stage"}
        and _should_block_incomplete_stage_phase_sequence(
            current_decision_type=current_decision_type,
            stage_phase_sequence=stage_phase_sequence,
        )
    ):
        return {
            "name": "stage_phase_sequence_incomplete",
            "intent": "continue",
            "fallback_text": _build_stage_phase_sequence_rule_text(
                current_stage=current_stage,
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "decision_type": "continue",
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        "stage_exit_not_ready" in risk_flags
        and current_decision_type
        in {"transition_stage", "complete_run", "finalize_stage"}
    ):
        return {
            "name": "stage_exit_not_ready",
            "intent": "continue",
            "fallback_text": _build_stage_exit_rule_text(
                current_stage=current_stage,
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "decision_type": "continue",
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        "dataset_fallback_in_progress" in risk_flags
        and current_decision_type
        in {"transition_stage", "complete_run", "finalize_stage"}
    ):
        return {
            "name": "dataset_fallback_in_progress",
            "intent": "continue",
            "fallback_text": _build_dataset_fallback_in_progress_rule_text(
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "decision_type": "continue",
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        "dataset_selection_thrash_detected" in risk_flags
        and current_decision_type
        in {"transition_stage", "complete_run", "finalize_stage"}
    ):
        return {
            "name": "dataset_selection_thrash_detected",
            "intent": "continue",
            "fallback_text": _build_dataset_selection_thrash_rule_text(
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "decision_type": "continue",
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    if (
        "stage_summary_mismatch_detected" in risk_flags
        and current_decision_type
        in {"transition_stage", "complete_run", "finalize_stage"}
    ):
        return {
            "name": "stage_summary_mismatch_detected",
            "intent": "continue",
            "fallback_text": _build_stage_consistency_rule_text(
                state_evidence=state_evidence,
            ),
            "preserve_latest_errors": False,
            "forced_updates": {
                "decision_type": "continue",
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            },
        }

    return None


def build_rule_stage_state(
    *,
    stage_state: dict[str, Any],
    rule_name: str,
    state_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    current_stage = str(
        normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    rule_stage_state = dict(normalized_stage_state)
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    stage_phase_sequence = (
        normalized_state_evidence.get("stage_phase_sequence", {})
        if isinstance(normalized_state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    stage_evidence_signals = (
        normalized_state_evidence.get("stage_evidence_signals", {})
        if isinstance(normalized_state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    missing_fields = _normalize_text_list(
        stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
        limit=6,
    )
    existing_next_action = str(rule_stage_state.get("next_action", "") or "").strip()
    targeted_next_action = resolve_targeted_stage_action(
        current_stage,
        next_action=existing_next_action,
        follow_up_context=follow_up_context,
        run_manifest_missing_fields=missing_fields,
    )

    if rule_name == "stage2_real_dataset_risk":
        rule_stage_state["next_action"] = "switch_to_real_small_dataset"
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        return rule_stage_state

    if rule_name == "implementation_fit_review_blocked":
        rule_stage_state["next_action"] = REVIEW_BLOCKING_ACTION
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        rule_stage_state["current_stage_exit_ready"] = False
        rule_stage_state["stage_transition_candidate"] = False
        return rule_stage_state

    if rule_name == "stage_evidence_gap_detected":
        if current_stage == "stage1_basic_validation":
            rule_stage_state["next_action"] = get_stage_artifact_repair_action(
                current_stage,
                fallback=existing_next_action or get_stage_continue_action(current_stage),
            )
        else:
            rule_stage_state["next_action"] = (
                targeted_next_action
                or get_stage_targeted_action(
                    current_stage,
                    fallback=get_stage_artifact_repair_action(
                        current_stage, fallback=existing_next_action
                    ),
                )
            )
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        return rule_stage_state

    if rule_name == "follow_up_stage_contract_retry":
        rule_stage_state["next_action"] = (
            targeted_next_action
            or existing_next_action
            or get_stage_targeted_action(
                current_stage,
                fallback=get_stage_continue_action(current_stage),
            )
        )
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        rule_stage_state["current_stage_exit_ready"] = False
        rule_stage_state["stage_transition_candidate"] = False
        return rule_stage_state

    if rule_name == "artifact_contract_not_ready":
        if not existing_next_action or existing_next_action.startswith("complete_"):
            rule_stage_state["next_action"] = get_stage_artifact_repair_action(
                current_stage,
                fallback=existing_next_action or get_stage_continue_action(current_stage),
            )
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        rule_stage_state["current_stage_exit_ready"] = False
        rule_stage_state["stage_transition_candidate"] = False
        return rule_stage_state

    if rule_name == "stage_phase_sequence_incomplete":
        missing_required_phase_records = {
            str(item).strip()
            for item in stage_phase_sequence.get("missing_required_phase_records", [])
            if str(item).strip()
        }
        rule_stage_state["next_action"] = (
            existing_next_action or get_stage_continue_action(current_stage)
        )
        rule_stage_state["candidate_next_stage"] = current_stage
        rule_stage_state["current_stage_exit_ready"] = False
        rule_stage_state["stage_transition_candidate"] = False
        return rule_stage_state

    if rule_name == "stage_exit_not_ready":
        rule_stage_state["current_stage_exit_ready"] = False
        rule_stage_state["stage_transition_candidate"] = False
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        rule_stage_state["next_action"] = (
            existing_next_action or get_stage_continue_action(current_stage)
        )
        return rule_stage_state

    if rule_name in {
        "dataset_fallback_in_progress",
        "dataset_selection_thrash_detected",
    }:
        rule_stage_state["current_stage_exit_ready"] = False
        rule_stage_state["stage_transition_candidate"] = False
        rule_stage_state.setdefault("candidate_next_stage", current_stage)
        return rule_stage_state

    return rule_stage_state


def _should_block_incomplete_stage_phase_sequence(
    *,
    current_decision_type: str,
    stage_phase_sequence: dict[str, Any],
) -> bool:
    missing_required_phase_records = {
        str(item).strip()
        for item in stage_phase_sequence.get("missing_required_phase_records", [])
        if str(item).strip()
    }
    if not missing_required_phase_records:
        return False
    if current_decision_type != "transition_stage":
        return True
    return missing_required_phase_records != {"stage_transition"}


def _build_runtime_error_rule_text(context: SupervisionDecisionContext) -> str:
    latest_errors = [
        str(item).strip() for item in context.latest_errors if str(item).strip()
    ]
    error_excerpt = "; ".join(latest_errors[:2]) or "latest runtime/observation error"
    return (
        "Repair the current runtime or observation failure before advancing stages. "
        f"Diagnose and fix: {error_excerpt}. "
        "Rerun the current stage and persist refreshed structured artifacts."
    )


def _build_dataset_risk_rule_text(*, state_evidence: dict[str, Any]) -> str:
    data_signals = (
        state_evidence.get("data_signals", {})
        if isinstance(state_evidence.get("data_signals", {}), dict)
        else {}
    )
    risk_flags = {
        str(item).strip()
        for item in state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    dataset_source = str(data_signals.get("dataset_source", "") or "").strip()
    domain_relevant = data_signals.get("domain_relevant_data")
    fixed_pool_compliant = str(
        data_signals.get("fixed_candidate_pool_compliant", "") or ""
    ).strip()
    domain_fragment = (
        f" Current evidence marks domain_relevant_data={domain_relevant}."
        if domain_relevant is not None
        else ""
    )
    source_fragment = (
        f" Current dataset source is {dataset_source}." if dataset_source else ""
    )
    fixed_pool_fragment = (
        " Current dataset evidence is outside the fixed candidate pool."
        if (
            "fixed_candidate_pool_violation_detected" in risk_flags
            or fixed_pool_compliant.lower() == "false"
        )
        else ""
    )
    return (
        "Stage 2 requires a real, traceable, domain-relevant dataset."
        f"{source_fragment}{domain_fragment}{fixed_pool_fragment} "
        "Switch to a real small dataset, update dataset_manifest.json, rerun, "
        "and persist refreshed artifacts."
    )


def _build_implementation_review_rule_text(
    *,
    current_stage: str,
    state_evidence: dict[str, Any],
) -> str:
    implementation_review = (
        state_evidence.get("implementation_review", {})
        if isinstance(state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    summary = str(implementation_review.get("summary", "") or "").strip()
    blocking_issues = [
        str(item).strip()
        for item in implementation_review.get("blocking_issues", [])
        if str(item).strip()
    ]
    required_changes = [
        str(item).strip()
        for item in implementation_review.get("required_changes", [])
        if str(item).strip()
    ]
    issue_fragment = (
        f" Blocking issues: {' | '.join(blocking_issues[:2])}."
        if blocking_issues
        else ""
    )
    change_fragment = (
        f" Required changes: {' | '.join(required_changes[:2])}."
        if required_changes
        else ""
    )
    summary_fragment = f" Reviewer summary: {summary}." if summary else ""
    return (
        f"{current_stage} is blocked by the project-side implementation reviewer."
        f"{summary_fragment}{issue_fragment}{change_fragment} "
        "Revise the executable method path so it genuinely matches the hypothesis before artifact cleanup, stage transition, or paper-gate work continues."
    )


def _build_stage_evidence_rule_text(
    *,
    current_stage: str,
    state_evidence: dict[str, Any],
) -> str:
    stage_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    missing_fields = [
        str(item).strip()
        for item in stage_signals.get("run_manifest_stage_evidence_missing_fields", [])
        if str(item).strip()
    ]
    missing_fragment = (
        f" Missing stage evidence fields: {', '.join(missing_fields)}."
        if missing_fields
        else ""
    )
    return (
        f"{current_stage} is missing required structured stage evidence."
        f"{missing_fragment} "
        "Regenerate the missing evidence in run_manifest.json and related artifacts, "
        "mirror them to canonical root paths, and rerun validation if needed."
    )


def _build_artifact_contract_rule_text(
    *,
    current_stage: str,
    state_evidence: dict[str, Any],
) -> str:
    stage_label_map = {
        "stage1_basic_validation": "Stage 1",
        "stage2_real_dataset_validation": "Stage 2",
        "stage3_systematic_tuning": "Stage 3",
        "stage4_research_exploration": "Stage 4",
        "stage5_component_ablation": "Stage 5",
    }
    stage_label = stage_label_map.get(current_stage, current_stage)
    missing_artifacts = [
        str(item).strip()
        for item in state_evidence.get("missing_artifacts", [])
        if str(item).strip()
    ]
    invalid_artifacts = [
        str(item).strip()
        for item in state_evidence.get("invalid_artifacts", [])
        if str(item).strip()
    ]
    fragments: list[str] = []
    if missing_artifacts:
        fragments.append(f"Missing artifacts: {', '.join(missing_artifacts)}.")
    if invalid_artifacts:
        fragments.append(f"Invalid artifacts: {', '.join(invalid_artifacts)}.")
    details = f" {' '.join(fragments)}" if fragments else ""
    return (
        f"{stage_label} cannot exit yet because the structured artifact contract is incomplete."
        f"{details} "
        "Regenerate the required artifacts, mirror them to canonical root paths, "
        "and rerun validation before attempting stage completion."
    )


def _build_stage_exit_rule_text(
    *,
    current_stage: str,
    state_evidence: dict[str, Any],
) -> str:
    next_action = str(state_evidence.get("next_action", "") or "").strip()
    next_action_fragment = (
        f" Focus on next_action={next_action}." if next_action else ""
    )
    return (
        f"{current_stage} is not exit-ready yet, so do not transition or finalize."
        f"{next_action_fragment} "
        "Continue the current stage until the structured exit criteria are satisfied."
    )


def _build_stage_phase_sequence_rule_text(
    *,
    current_stage: str,
    state_evidence: dict[str, Any],
) -> str:
    stage_phase_sequence = (
        state_evidence.get("stage_phase_sequence", {})
        if isinstance(state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    tracked_stage = str(
        stage_phase_sequence.get("tracked_stage", "") or current_stage
    ).strip() or current_stage
    recorded_sequence = [
        str(item).strip()
        for item in stage_phase_sequence.get("recorded_sequence", [])
        if str(item).strip()
    ]
    missing_required_phase_records = [
        str(item).strip()
        for item in stage_phase_sequence.get("missing_required_phase_records", [])
        if str(item).strip()
    ]
    next_expected_phase = str(
        stage_phase_sequence.get("next_expected_phase", "") or ""
    ).strip()
    recorded_fragment = (
        f" Recorded phase records: {', '.join(recorded_sequence)}."
        if recorded_sequence
        else " No required stage-exit phase records have been persisted yet."
    )
    missing_fragment = (
        f" Missing phase records: {', '.join(missing_required_phase_records)}."
        if missing_required_phase_records
        else ""
    )
    next_expected_fragment = (
        f" Next expected phase is {next_expected_phase}."
        if next_expected_phase
        else ""
    )
    return (
        f"{tracked_stage} cannot transition or finalize yet because its explicit phase sequence is incomplete."
        f"{recorded_fragment}{missing_fragment}{next_expected_fragment} "
        "Do not skip the required phase order. Persist explicit records for "
        "implementation_review -> stage_transition "
        "before claiming stage completion or completed-run packaging."
    )


def _build_dataset_fallback_in_progress_rule_text(
    *,
    state_evidence: dict[str, Any],
) -> str:
    stage_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    parsed_evidence = (
        stage_signals.get("parsed_evidence", {})
        if isinstance(stage_signals.get("parsed_evidence", {}), dict)
        else {}
    )
    dataset_status = str(
        parsed_evidence.get("dataset_selection_status", "") or "unknown"
    ).strip()
    return (
        "Dataset source fallback is still in progress "
        f"(dataset_selection_status={dataset_status}). "
        "Do not transition stages or finalize this run yet. Let source selection settle, "
        "then refresh the current-stage artifacts against the settled dataset source first."
    )


def _build_dataset_selection_thrash_rule_text(
    *,
    state_evidence: dict[str, Any],
) -> str:
    stage_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    parsed_evidence = (
        stage_signals.get("parsed_evidence", {})
        if isinstance(stage_signals.get("parsed_evidence", {}), dict)
        else {}
    )
    switch_count = str(
        parsed_evidence.get("dataset_selection_switch_count", "") or "unknown"
    ).strip()
    return (
        "Dataset selection appears to be thrashing "
        f"(switch_count={switch_count}). "
        "Treat the run as unstable: block any stage transition or final packaging until "
        "dataset source switching stops and the artifacts are refreshed from the stabilized source."
    )


def _build_follow_up_stage_contract_rule_text(
    *,
    current_stage: str,
    state_evidence: dict[str, Any],
) -> str:
    follow_up_context = (
        state_evidence.get("follow_up_context", {})
        if isinstance(state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    stage_evidence_signals = (
        state_evidence.get("stage_evidence_signals", {})
        if isinstance(state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    current_next_action = str(state_evidence.get("next_action", "") or "").strip()
    recommended_next_action = str(
        resolve_targeted_stage_action(
            current_stage,
            next_action=current_next_action,
            follow_up_context=follow_up_context,
            run_manifest_missing_fields=_normalize_text_list(
                stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
                limit=6,
            ),
        )
        or ""
    ).strip()
    state_aware_route = str(
        follow_up_context.get("state_aware_route", "") or ""
    ).strip()
    if recommended_next_action in TARGETED_STAGE_ACTIONS:
        return (
            f"{current_stage} is on a state-aware follow-up retry path and should close a targeted evidence gap before any stage completion claim. "
            f"Current follow-up route is {state_aware_route or 'stage_contract_incomplete'}. "
            f"Prioritize the targeted evidence action {recommended_next_action}, regenerate the structured evidence, and only then re-evaluate stage exit."
        )
    return (
        f"{current_stage} is on a state-aware follow-up retry path and should repair structured stage evidence before any stage completion claim. "
        f"Current follow-up route is {state_aware_route or 'stage_contract_incomplete'}. "
        "Regenerate the required artifacts and machine-readable evidence, then re-run validation instead of advancing or finalizing."
    )


def _build_stage_consistency_rule_text(
    *,
    state_evidence: dict[str, Any],
) -> str:
    stage_consistency = (
        state_evidence.get("stage_consistency", {})
        if isinstance(state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    mismatch_text = ", ".join(
        str(item).strip()
        for item in stage_consistency.get("mismatches", [])
        if str(item).strip()
    )
    if not mismatch_text:
        mismatch_text = "stage snapshot and host summary disagree"
    return (
        "Do not transition or finalize yet because the structured stage view is inconsistent. "
        f"Reconcile the stage evidence first: {mismatch_text}."
    )
