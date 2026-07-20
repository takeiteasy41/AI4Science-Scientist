from __future__ import annotations

from copy import deepcopy
from typing import Any

from core.experiment_schema import (
    normalize_stage_snapshot_payload,
    normalize_supervision_decision_payload,
)
from core.experiment_stage_contracts import (
    build_stage_contracts,
    resolve_stage_name,
)
from core.stage_progression_policy import (
    get_canonical_next_stage,
    get_default_candidate_next_stage,
)


SUPERVISION_DECISION_SCHEMA_VERSION = "supervision_decision_v1"
STAGE_STATE_SCHEMA_VERSION = "stage_state_v1"
EXPERIMENT_STAGE_STATE_MACHINE_VERSION = "experiment_stage_machine_v1"
EXPERIMENT_PAPER_ENTRY_POLICY_VALUES = (
    "stage5_only",
    "stage2_or_stage5",
    "stage2_minimal",
)
DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY = "stage5_only"

EXPERIMENT_SUPERVISION_DECISION_SCHEMA: dict[str, Any] = {
    "decision_types": (
        "continue",
        "repair",
        "switch_dataset",
        "request_artifacts",
        "transition_stage",
        "finalize_stage",
        "complete_run",
    ),
    "fields": {
        "decision_type": "continue|repair|switch_dataset|request_artifacts|transition_stage|finalize_stage|complete_run",
        "current_stage": "string",
        "next_stage": "string",
        "next_action": "string",
        "immediate_priority": "string",
        "requires_artifact_regeneration": "boolean",
        "requires_dataset_switch": "boolean",
        "allow_stage_exit": "boolean",
        "allow_paper_entry": "boolean",
        "missing_artifacts": ["string", "..."],
        "evidence": ["string", "..."],
        "rationale": "short reason",
        "instruction": "the message to send to the experiment executor",
    },
}

FALLBACK_ARTIFACT_REGENERATION_STAGES = {
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
    "completed",
}

FALLBACK_STAGE_EVIDENCE_ACTIONS = {
    "revise_hypothesis_faithful_implementation",
    "generate_missing_stage1_artifacts",
    "generate_missing_stage2_artifacts",
    "document_hypothesis_faithful_validation",
    "generate_missing_stage3_artifacts",
    "generate_missing_stage4_artifacts",
    "generate_missing_stage5_artifacts",
    "record_tuning_history",
    "persist_best_config",
    "repair_stage3_baseline_comparison_shape",
    "finalize_stage3_validation_capture",
    "finalize_stage4_validation_capture",
    "finalize_stage5_validation_capture",
    "compare_against_stage2_baseline",
    "record_exploration_manifest",
    "document_novelty_note",
    "record_multi_dataset_validation",
    "record_ablation_table",
    "compare_component_contributions",
    "record_controlled_fairness_check",
}

FALLBACK_PAPER_ENTRY_BLOCKING_ACTIONS = {
    "generate_missing_stage5_artifacts",
    "record_ablation_table",
    "compare_component_contributions",
    "record_controlled_fairness_check",
}

STAGE_CONTINUE_ACTIONS = {
    "stage1_basic_validation": "obtain_runnable_experiment_signal",
    "stage2_real_dataset_validation": "continue_stage2_real_dataset_validation",
    "stage3_systematic_tuning": "continue_stage3_systematic_tuning",
    "stage4_research_exploration": "continue_stage4_research_exploration",
    "stage5_component_ablation": "continue_stage5_component_ablation",
    "completed": "return_structured_experiment_result",
}

STAGE_COMPLETE_ACTIONS = {
    stage_name: f"complete_{stage_name}"
    for stage_name in (
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    )
}

STAGE_ARTIFACT_REPAIR_ACTIONS = {
    "stage1_basic_validation": "generate_missing_stage1_artifacts",
    "stage2_real_dataset_validation": "generate_missing_stage2_artifacts",
    "stage3_systematic_tuning": "generate_missing_stage3_artifacts",
    "stage4_research_exploration": "generate_missing_stage4_artifacts",
    "stage5_component_ablation": "generate_missing_stage5_artifacts",
}

STAGE_TARGETED_ACTIONS = {
    "stage1_basic_validation": "revise_hypothesis_faithful_implementation",
    "stage2_real_dataset_validation": "document_hypothesis_faithful_validation",
    "stage3_systematic_tuning": "repair_stage3_baseline_comparison_shape",
    "stage4_research_exploration": "document_novelty_note",
    "stage5_component_ablation": "record_controlled_fairness_check",
}

TARGETED_STAGE_ACTIONS = frozenset(
    {
        *STAGE_TARGETED_ACTIONS.values(),
        "finalize_stage3_validation_capture",
        "finalize_stage4_validation_capture",
        "finalize_stage5_validation_capture",
    }
)
ARTIFACT_REPAIR_STAGE_ACTIONS = frozenset(STAGE_ARTIFACT_REPAIR_ACTIONS.values())
DATASET_SWITCH_STAGE_ACTIONS = frozenset(
    {
        "switch_to_real_small_dataset",
        "switch_to_domain_relevant_real_dataset",
        "restore_real_dataset_validation",
    }
)

_TARGETED_ACTION_EVIDENCE_FIELDS = {
    "document_hypothesis_faithful_validation": (
        "stage2_artifact_validation",
        "hypothesis_faithful_validation",
    ),
    "repair_stage3_baseline_comparison_shape": ("baseline_comparison",),
    "finalize_stage3_validation_capture": ("validator_status",),
    "finalize_stage4_validation_capture": ("validator_status",),
    "finalize_stage5_validation_capture": ("validator_status",),
    "compare_against_stage2_baseline": ("baseline_comparison",),
    "document_novelty_note": ("novelty_note",),
    "record_controlled_fairness_check": ("controlled_fairness_check",),
}

_PHASE_REASON_TARGETED_ACTIONS = {
    "implementation_fit_review_failed": "revise_hypothesis_faithful_implementation",
    "stage2_hypothesis_faithful_validation_gap_detected": "document_hypothesis_faithful_validation",
    "stage3_validation_capture_gap_detected": "finalize_stage3_validation_capture",
    "stage3_baseline_comparison_shape_gap_detected": "repair_stage3_baseline_comparison_shape",
    "stage3_baseline_comparison_gap_detected": "compare_against_stage2_baseline",
    "stage4_validation_capture_gap_detected": "finalize_stage4_validation_capture",
    "stage4_novelty_note_gap_detected": "document_novelty_note",
    "stage5_validation_capture_gap_detected": "finalize_stage5_validation_capture",
    "stage5_controlled_fairness_gap_detected": "record_controlled_fairness_check",
}


def _normalize_string_list(value: Any, fallback: list[str]) -> list[str]:
    if not isinstance(value, list):
        return list(fallback)
    normalized = [str(item).strip() for item in value if str(item).strip()]
    return normalized or list(fallback)


def get_stage_continue_action(stage: Any, *, fallback: str = "continue_current_stage") -> str:
    normalized_stage = resolve_stage_name(stage, "")
    return STAGE_CONTINUE_ACTIONS.get(normalized_stage, fallback)


def get_stage_complete_action(stage: Any, *, fallback: str = "") -> str:
    normalized_stage = resolve_stage_name(stage, "")
    return STAGE_COMPLETE_ACTIONS.get(normalized_stage, fallback)


def get_stage_artifact_repair_action(stage: Any, *, fallback: str = "") -> str:
    normalized_stage = resolve_stage_name(stage, "")
    return STAGE_ARTIFACT_REPAIR_ACTIONS.get(normalized_stage, fallback)


def get_stage_targeted_action(stage: Any, *, fallback: str = "") -> str:
    normalized_stage = resolve_stage_name(stage, "")
    return STAGE_TARGETED_ACTIONS.get(normalized_stage, fallback)


def resolve_targeted_stage_action(
    current_stage: Any,
    *,
    next_action: Any = "",
    follow_up_context: dict[str, Any] | None = None,
    run_manifest_missing_fields: list[str] | None = None,
    phase_reason: Any = "",
) -> str:
    normalized_next_action = str(next_action or "").strip()
    if normalized_next_action in TARGETED_STAGE_ACTIONS:
        return normalized_next_action

    follow_up_context = (
        follow_up_context if isinstance(follow_up_context, dict) else {}
    )
    follow_up_action = str(
        follow_up_context.get("recommended_next_action", "") or ""
    ).strip()
    if follow_up_action in TARGETED_STAGE_ACTIONS:
        return follow_up_action

    default_targeted_action = get_stage_targeted_action(current_stage)
    missing_fields = {
        str(item).strip()
        for item in (run_manifest_missing_fields or [])
        if str(item).strip()
    }
    if default_targeted_action and missing_fields.intersection(
        _TARGETED_ACTION_EVIDENCE_FIELDS.get(default_targeted_action, ())
    ):
        return default_targeted_action

    if (
        str(follow_up_context.get("state_aware_route", "") or "").strip()
        == "stage_contract_incomplete"
    ):
        return default_targeted_action

    normalized_phase_reason = str(phase_reason or "").strip()
    if normalized_phase_reason in _PHASE_REASON_TARGETED_ACTIONS:
        return _PHASE_REASON_TARGETED_ACTIONS[normalized_phase_reason]
    if normalized_phase_reason.endswith("_follow_up_stage_contract_retry") or (
        normalized_phase_reason.endswith("_state_aware_artifact_gap_detected")
    ):
        return default_targeted_action
    return ""


def normalize_paper_entry_policy(
    policy: Any,
    *,
    fallback: str = DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
) -> str:
    normalized_fallback = str(
        fallback or DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY
    ).strip().lower()
    if normalized_fallback not in EXPERIMENT_PAPER_ENTRY_POLICY_VALUES:
        normalized_fallback = DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY

    normalized = str(policy or normalized_fallback).strip().lower()
    if normalized not in EXPERIMENT_PAPER_ENTRY_POLICY_VALUES:
        return normalized_fallback
    return normalized


def paper_entry_allowed_for_stage(stage: Any, *, policy: Any) -> bool:
    normalized_stage = resolve_stage_name(stage, "")
    normalized_policy = normalize_paper_entry_policy(policy)
    if normalized_stage == "completed":
        return True
    if normalized_stage == "stage2_real_dataset_validation":
        return normalized_policy in {"stage2_or_stage5", "stage2_minimal"}
    return (
        normalized_stage == "stage5_component_ablation"
        and normalized_policy in {"stage5_only", "stage2_or_stage5"}
    )


def next_experiment_stage(stage: Any, fallback: str = "stage1_basic_validation") -> str:
    return get_canonical_next_stage(stage, fallback)

def default_candidate_next_stage(
    stage: Any,
    fallback: str = "stage1_basic_validation",
) -> str:
    return get_default_candidate_next_stage(stage, fallback)


def _build_stage_status_template() -> dict[str, dict[str, Any]]:
    template: dict[str, dict[str, Any]] = {}
    for stage_name, contract in build_stage_contracts().items():
        template[stage_name] = {
            "status": "pending",
            "exit_criteria": (
                list(contract.get("exit_criteria", []))
                if isinstance(contract, dict)
                else []
            ),
            "evidence": [],
        }
    return template


def build_stage_state(
    *,
    requested_stage: Any = "stage1_basic_validation",
    current_stage: Any | None = None,
    target_domain: str = "unknown",
    completed: bool = False,
    current_stage_exit_ready: bool = False,
    stage_transition_candidate: bool = False,
    candidate_next_stage: Any | None = None,
    completed_stages: list[str] | None = None,
    next_action: str = "obtain_runnable_experiment_signal",
    supervisor_allow_paper_entry: bool = False,
    stage_status: dict[str, Any] | None = None,
    needs_transition_to_stage2: bool = False,
) -> dict[str, Any]:
    normalized_requested = resolve_stage_name(requested_stage, "stage1_basic_validation")
    normalized_current = resolve_stage_name(current_stage, normalized_requested)
    normalized_candidate = resolve_stage_name(
        candidate_next_stage,
        default_candidate_next_stage(normalized_current, normalized_current),
    )
    normalized_completed_stages = [
        resolve_stage_name(item, "")
        for item in (completed_stages or [])
        if resolve_stage_name(item, "")
    ]
    merged_stage_status = _build_stage_status_template()
    if isinstance(stage_status, dict):
        for stage_name, status_payload in stage_status.items():
            normalized_stage_name = resolve_stage_name(stage_name, "")
            if not normalized_stage_name or normalized_stage_name not in merged_stage_status:
                continue
            if not isinstance(status_payload, dict):
                continue
            entry = merged_stage_status[normalized_stage_name]
            raw_status = str(status_payload.get("status", entry["status"]) or entry["status"]).strip()
            entry["status"] = (
                raw_status
                if raw_status in {"pending", "in_progress", "completed"}
                else entry["status"]
            )
            entry["exit_criteria"] = _normalize_string_list(
                status_payload.get("exit_criteria"),
                list(entry.get("exit_criteria", [])),
            )
            entry["evidence"] = _normalize_string_list(
                status_payload.get("evidence"),
                list(entry.get("evidence", [])),
            )

    stage_state = {
        "schema_version": STAGE_STATE_SCHEMA_VERSION,
        "state_machine_version": EXPERIMENT_STAGE_STATE_MACHINE_VERSION,
        "requested_stage": normalized_requested,
        "current_stage": normalized_current,
        "target_domain": str(target_domain or "unknown"),
        "completed": bool(completed),
        "current_stage_exit_ready": bool(current_stage_exit_ready),
        "stage_transition_candidate": bool(stage_transition_candidate),
        "candidate_next_stage": normalized_candidate,
        "completed_stages": normalized_completed_stages,
        "needs_transition_to_stage2": bool(needs_transition_to_stage2),
        "next_action": str(next_action or "continue_current_stage").strip() or "continue_current_stage",
        "supervisor_allow_paper_entry": bool(supervisor_allow_paper_entry),
        "stage_status": merged_stage_status,
    }
    if normalized_current == "completed":
        stage_state["completed"] = True
        stage_state["current_stage_exit_ready"] = True
        stage_state["stage_transition_candidate"] = False
        stage_state["candidate_next_stage"] = "completed"
        if not str(next_action or "").strip():
            stage_state["next_action"] = "return_structured_experiment_result"
    return normalize_stage_snapshot_payload(stage_state)


def normalize_stage_state(
    raw_state: Any,
    *,
    fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged = deepcopy(fallback) if isinstance(fallback, dict) else build_stage_state()
    raw = raw_state if isinstance(raw_state, dict) else {}
    requested_stage = raw.get(
        "requested_stage",
        merged.get("requested_stage", "stage1_basic_validation"),
    )
    current_stage = raw.get("current_stage", merged.get("current_stage", requested_stage))
    candidate_next_stage = raw.get(
        "candidate_next_stage",
        default_candidate_next_stage(
            current_stage,
            str(current_stage or "stage1_basic_validation"),
        ),
    )
    if current_stage == "completed":
        candidate_next_stage = "completed"
    normalized_state = build_stage_state(
        requested_stage=requested_stage,
        current_stage=current_stage,
        target_domain=str(
            raw.get("target_domain", merged.get("target_domain", "unknown"))
            or merged.get("target_domain", "unknown")
        ),
        completed=bool(raw.get("completed", merged.get("completed", False))),
        current_stage_exit_ready=bool(
            raw.get(
                "current_stage_exit_ready",
                merged.get("current_stage_exit_ready", False),
            )
        ),
        stage_transition_candidate=bool(
            raw.get(
                "stage_transition_candidate",
                merged.get("stage_transition_candidate", False),
            )
        ),
        candidate_next_stage=candidate_next_stage,
        completed_stages=(
            raw.get("completed_stages")
            if isinstance(raw.get("completed_stages"), list)
            else merged.get("completed_stages", [])
        ),
        next_action=str(
            raw.get(
                "next_action",
                merged.get("next_action", "obtain_runnable_experiment_signal"),
            )
            or merged.get("next_action", "obtain_runnable_experiment_signal")
        ),
        supervisor_allow_paper_entry=bool(
            raw.get(
                "supervisor_allow_paper_entry",
                merged.get("supervisor_allow_paper_entry", False),
            )
        ),
        stage_status=(
            raw.get("stage_status")
            if isinstance(raw.get("stage_status"), dict)
            else merged.get("stage_status", {})
        ),
        needs_transition_to_stage2=bool(
            raw.get(
                "needs_transition_to_stage2",
                merged.get("needs_transition_to_stage2", False),
            )
        ),
    )
    return normalize_stage_snapshot_payload(normalized_state)


def get_allowed_decision_types() -> tuple[str, ...]:
    return tuple(
        str(item)
        for item in EXPERIMENT_SUPERVISION_DECISION_SCHEMA.get(
            "decision_types",
            (),
        )
    )


def build_supervision_decision(
    *,
    decision_type: str = "continue",
    current_stage: Any = "stage1_basic_validation",
    next_stage: Any | None = None,
    next_action: str = "continue_current_stage",
    immediate_priority: str = "",
    requires_artifact_regeneration: bool = False,
    requires_dataset_switch: bool = False,
    allow_stage_exit: bool = False,
    allow_paper_entry: bool = False,
    missing_artifacts: list[str] | None = None,
    evidence: list[str] | None = None,
    rationale: str = "",
    instruction: str = "",
    source: str = "",
) -> dict[str, Any]:
    allowed_types = set(get_allowed_decision_types())
    normalized_current_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    normalized_next_stage = resolve_stage_name(
        next_stage,
        next_experiment_stage(normalized_current_stage, normalized_current_stage),
    )
    normalized_decision_type = str(decision_type or "continue").strip().lower()
    if normalized_decision_type not in allowed_types:
        normalized_decision_type = "continue"
    normalized_next_action = str(next_action or "continue_current_stage").strip() or "continue_current_stage"
    normalized_immediate_priority = (
        str(immediate_priority or normalized_next_action or normalized_decision_type).strip()
        or normalized_next_action
        or normalized_decision_type
    )
    raw_decision = {
        "schema_version": SUPERVISION_DECISION_SCHEMA_VERSION,
        "decision_type": normalized_decision_type,
        "current_stage": normalized_current_stage,
        "next_stage": normalized_next_stage,
        "next_action": normalized_next_action,
        "immediate_priority": normalized_immediate_priority,
        "requires_artifact_regeneration": bool(requires_artifact_regeneration),
        "requires_dataset_switch": bool(requires_dataset_switch),
        "allow_stage_exit": bool(allow_stage_exit),
        "allow_paper_entry": bool(allow_paper_entry),
        "missing_artifacts": _normalize_string_list(missing_artifacts, []),
        "evidence": _normalize_string_list(evidence, []),
        "rationale": str(rationale or "").strip(),
        "instruction": str(instruction or "").strip(),
        "source": str(source or "").strip(),
    }
    return normalize_supervision_decision_payload(raw_decision)


def normalize_supervision_decision(
    raw_decision: Any,
    *,
    fallback: dict[str, Any] | None = None,
    paper_entry_policy: Any | None = None,
    stage_exit_ready: bool | None = None,
    latest_errors: list[str] | None = None,
) -> dict[str, Any]:
    merged = deepcopy(fallback) if isinstance(fallback, dict) else build_supervision_decision()
    raw = raw_decision if isinstance(raw_decision, dict) else {}
    missing_artifacts = (
        raw.get("missing_artifacts")
        if isinstance(raw.get("missing_artifacts"), list)
        else merged.get("missing_artifacts", [])
    )
    decision = build_supervision_decision(
        decision_type=str(
            raw.get("decision_type", merged.get("decision_type", "continue"))
            or merged.get("decision_type", "continue")
        ),
        current_stage=raw.get("current_stage", merged.get("current_stage", "stage1_basic_validation")),
        next_stage=raw.get("next_stage", merged.get("next_stage")),
        next_action=str(
            raw.get("next_action", merged.get("next_action", "continue_current_stage"))
            or merged.get("next_action", "continue_current_stage")
        ),
        immediate_priority=str(
            raw.get("immediate_priority", merged.get("immediate_priority", ""))
            or merged.get("immediate_priority", "")
        ),
        requires_artifact_regeneration=bool(
            raw.get(
                "requires_artifact_regeneration",
                merged.get("requires_artifact_regeneration", False),
            )
        ),
        requires_dataset_switch=bool(
            raw.get(
                "requires_dataset_switch",
                merged.get("requires_dataset_switch", False),
            )
        ),
        allow_stage_exit=bool(raw.get("allow_stage_exit", merged.get("allow_stage_exit", False))),
        allow_paper_entry=bool(
            raw.get("allow_paper_entry", merged.get("allow_paper_entry", False))
        ),
        missing_artifacts=missing_artifacts,
        evidence=(
            raw.get("evidence")
            if isinstance(raw.get("evidence"), list)
            else merged.get("evidence", [])
        ),
        rationale=str(raw.get("rationale", merged.get("rationale", "")) or merged.get("rationale", "")),
        instruction=str(
            raw.get("instruction", merged.get("instruction", ""))
            or merged.get("instruction", "")
        ),
        source=str(raw.get("source", merged.get("source", "")) or merged.get("source", "")),
    )
    if stage_exit_ready is not None:
        decision["allow_stage_exit"] = bool(
            decision.get("allow_stage_exit", False) and stage_exit_ready
        )
    if paper_entry_policy is not None:
        decision["allow_paper_entry"] = bool(
            decision.get("allow_paper_entry", False)
            and decision.get("allow_stage_exit", False)
            and paper_entry_allowed_for_stage(
                decision.get("current_stage"),
                policy=paper_entry_policy,
            )
            and not decision.get("missing_artifacts", [])
            and not bool(latest_errors)
        )
    return normalize_supervision_decision_payload(decision)


def build_fallback_supervision_decision(
    *,
    intent: Any,
    stage_state: Any,
    artifact_probe: Any,
    fallback_text: str,
    paper_entry_policy: Any = DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
    latest_errors: list[str] | None = None,
    source: str = "fallback_rule",
    request_artifact_instruction: str | None = None,
) -> dict[str, Any]:
    normalized_stage_state = normalize_stage_state(stage_state)
    artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
    normalized_errors = latest_errors if isinstance(latest_errors, list) else []
    normalized_policy = normalize_paper_entry_policy(paper_entry_policy)

    current_stage = str(
        normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    next_stage = str(
        normalized_stage_state.get("candidate_next_stage", current_stage) or current_stage
    ).strip()
    next_action = str(
        normalized_stage_state.get("next_action", "continue_current_stage")
        or "continue_current_stage"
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
    has_errors = bool(normalized_errors)
    stage_completed = bool(
        normalized_stage_state.get(
            "current_stage_exit_ready",
            normalized_stage_state.get("completed", False),
        )
    )
    requires_dataset_switch = next_action in DATASET_SWITCH_STAGE_ACTIONS
    requires_artifact_regeneration = bool(
        missing_artifacts or invalid_artifacts
    ) and current_stage in FALLBACK_ARTIFACT_REGENERATION_STAGES
    requires_stage_evidence_regeneration = next_action in FALLBACK_STAGE_EVIDENCE_ACTIONS
    normalized_intent = str(intent or "").strip().lower()

    if has_errors or normalized_intent == "repair":
        decision_type = "repair"
        rationale = "Runtime or observation errors were detected and must be repaired before advancing."
    elif requires_dataset_switch:
        decision_type = "switch_dataset"
        rationale = (
            "The current stage requires a real, traceable, and domain-appropriate "
            "dataset, so dataset selection should be switched before advancing."
        )
    elif requires_artifact_regeneration or requires_stage_evidence_regeneration:
        decision_type = "request_artifacts"
        rationale = (
            "Structured experiment artifacts or stage-specific evidence are still missing, "
            "invalid, or not yet persisted."
        )
    elif normalized_intent == "stage_transition" and stage_completed:
        decision_type = "transition_stage"
        rationale = (
            "Rule probes indicate the current stage looks exit-ready, "
            "and supervision is deciding whether to transition into the candidate next stage."
        )
    elif stage_completed:
        decision_type = "complete_run"
        rationale = "Current stage contract appears satisfied."
    elif normalized_intent == "finalize":
        decision_type = "finalize_stage"
        rationale = "The run appears close to completion and should now satisfy the stage contract."
    else:
        decision_type = "continue"
        rationale = "Continue the current stage while preserving executor autonomy."

    allow_paper_entry = bool(
        stage_completed
        and paper_entry_allowed_for_stage(current_stage, policy=normalized_policy)
        and not missing_artifacts
        and not has_errors
        and next_action not in FALLBACK_PAPER_ENTRY_BLOCKING_ACTIONS
    )
    evidence = []
    if current_stage:
        evidence.append(f"current_stage={current_stage}")
    if next_stage:
        evidence.append(f"candidate_next_stage={next_stage}")
    if next_action:
        evidence.append(f"next_action={next_action}")
    if missing_artifacts:
        evidence.append(f"missing_artifacts={','.join(str(item) for item in missing_artifacts)}")
    if invalid_artifacts:
        evidence.append(f"invalid_artifacts={','.join(str(item) for item in invalid_artifacts)}")
    if requires_stage_evidence_regeneration:
        evidence.append("stage_evidence_missing_or_invalid=true")
    if has_errors:
        evidence.append("latest_errors_present=true")

    instruction = str(fallback_text or "").strip()
    if decision_type == "request_artifacts" and isinstance(request_artifact_instruction, str):
        request_text = request_artifact_instruction.strip()
        if request_text:
            instruction = request_text

    return normalize_supervision_decision(
        build_supervision_decision(
            decision_type=decision_type,
            current_stage=current_stage,
            next_stage=next_stage,
            next_action=next_action,
            immediate_priority=next_action or decision_type,
            requires_artifact_regeneration=requires_artifact_regeneration,
            requires_dataset_switch=requires_dataset_switch,
            allow_stage_exit=stage_completed,
            allow_paper_entry=allow_paper_entry,
            missing_artifacts=[str(item) for item in missing_artifacts if str(item).strip()],
            evidence=evidence,
            rationale=rationale,
            instruction=instruction,
            source=str(source or "fallback_rule").strip() or "fallback_rule",
        ),
        paper_entry_policy=normalized_policy,
        stage_exit_ready=stage_completed,
        latest_errors=normalized_errors,
    )


def build_supervision_decision_schema_text() -> str:
    fields = EXPERIMENT_SUPERVISION_DECISION_SCHEMA.get("fields", {})
    lines = ["{"]
    for idx, (key, value) in enumerate(fields.items()):
        comma = "," if idx < len(fields) - 1 else ""
        lines.append(f'  "{key}": {value!r}{comma}')
    lines.append("}")
    return "\n".join(lines)


__all__ = [
    "DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY",
    "EXPERIMENT_PAPER_ENTRY_POLICY_VALUES",
    "EXPERIMENT_STAGE_STATE_MACHINE_VERSION",
    "EXPERIMENT_SUPERVISION_DECISION_SCHEMA",
    "STAGE_STATE_SCHEMA_VERSION",
    "SUPERVISION_DECISION_SCHEMA_VERSION",
    "build_fallback_supervision_decision",
    "build_stage_state",
    "default_candidate_next_stage",
    "build_supervision_decision",
    "build_supervision_decision_schema_text",
    "get_allowed_decision_types",
    "next_experiment_stage",
    "normalize_paper_entry_policy",
    "normalize_stage_state",
    "normalize_supervision_decision",
    "paper_entry_allowed_for_stage",
]
