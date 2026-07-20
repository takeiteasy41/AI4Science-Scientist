from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from core.artifact_validator import summarize_artifact_probe
from core.artifact_validation_view import build_artifact_validation_view
from core.experiment_control_contracts import (
    get_stage_continue_action,
    normalize_stage_state,
)
from core.experiment_state_machine import (
    resolve_review_findings_verdict as _resolve_review_findings_verdict_via_state_machine,
    resolve_review_gate_status as _resolve_review_gate_status_via_state_machine,
)
from core.experiment_artifact_contracts import try_extract_artifact_scope_id
from core.stage_runtime_config import (
    STAGE_EXIT_PHASE_SEQUENCE,
    build_stage_runtime_config,
)
from core.stage_progression_policy import (
    build_default_progression_summary,
    get_default_terminal_stage,
)


HOST_EXPERIMENT_STAGE_ORDER = [
    "stage1_basic_validation",
    "stage2_real_dataset_validation",
    "stage3_systematic_tuning",
    "stage4_research_exploration",
    "stage5_component_ablation",
]

_STAGE_EXIT_PHASE_SEQUENCE = STAGE_EXIT_PHASE_SEQUENCE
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

def _validator_exit_code_is_success(value: Any) -> bool:
    if value in {0, "0", None}:
        return True
    try:
        return int(value) == 0
    except Exception:
        return False


def _extract_current_stage_status_entry(
    stage_state: dict[str, Any] | None,
    *,
    current_stage: str | None = None,
) -> dict[str, Any]:
    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    resolved_current_stage = str(
        current_stage
        or normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    stage_status_map = (
        normalized_stage_state.get("stage_status", {})
        if isinstance(normalized_stage_state.get("stage_status", {}), dict)
        else {}
    )
    return (
        stage_status_map.get(resolved_current_stage, {})
        if isinstance(stage_status_map.get(resolved_current_stage, {}), dict)
        else {}
    )

def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


_ARTIFACT_SCOPE_PATH_KEYS = frozenset(
    {
        "path",
        "artifact_root",
        "experiment_results_dir",
        "stage_artifact_dir",
        "stage_generated_dir",
        "validator_script_path",
        "validation_report_path",
        "helper_plan_path",
        "helper_manifest_path",
        "helper_canonical_manifest_path",
        "metrics_json",
        "structured_metrics_json",
        "dataset_manifest_json",
        "run_manifest_json",
        "report_md",
        "figure_png",
    }
)


def _iter_artifact_scope_path_candidates(value: Any, *, depth: int = 0) -> list[str]:
    if depth > 4:
        return []
    if isinstance(value, str):
        normalized = str(value or "").strip()
        return [normalized] if normalized else []
    if isinstance(value, list):
        paths: list[str] = []
        for item in value:
            paths.extend(
                _iter_artifact_scope_path_candidates(item, depth=depth + 1)
            )
        return paths
    if not isinstance(value, dict):
        return []

    paths: list[str] = []
    for key in _ARTIFACT_SCOPE_PATH_KEYS:
        raw_value = value.get(key)
        if isinstance(raw_value, str) and str(raw_value or "").strip():
            paths.append(str(raw_value or "").strip())

    canonical_paths = value.get("canonical_artifact_paths", {})
    if isinstance(canonical_paths, dict):
        paths.extend(
            _iter_artifact_scope_path_candidates(
                canonical_paths,
                depth=depth + 1,
            )
        )

    details = value.get("details", {})
    if isinstance(details, dict):
        for detail in details.values():
            paths.extend(
                _iter_artifact_scope_path_candidates(
                    detail,
                    depth=depth + 1,
                )
            )

    selected_candidate = value.get("selected_candidate", {})
    if isinstance(selected_candidate, dict):
        paths.extend(
            _iter_artifact_scope_path_candidates(
                selected_candidate,
                depth=depth + 1,
            )
        )

    return paths


def _resolve_artifact_scope_id(
    *,
    artifact_scope_id: Any = "",
    stage_snapshot: Any = None,
    artifact_probe_summary: Any = None,
    dataset_selection: Any = None,
    artifacts: Any = None,
) -> str:
    stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
    dataset_selection = (
        dataset_selection if isinstance(dataset_selection, dict) else {}
    )
    artifacts = artifacts if isinstance(artifacts, dict) else {}
    artifact_probe_summary = (
        artifact_probe_summary if isinstance(artifact_probe_summary, dict) else {}
    )

    direct_candidates = (
        artifact_scope_id,
        stage_snapshot.get("artifact_scope_id", ""),
        dataset_selection.get("artifact_scope_id", ""),
        artifacts.get("artifact_scope_id", ""),
        artifact_probe_summary.get("artifact_scope_id", ""),
    )
    for candidate in direct_candidates:
        normalized = str(candidate or "").strip()
        if normalized:
            return normalized

    for source in (
        stage_snapshot,
        dataset_selection,
        artifacts,
        artifact_probe_summary,
    ):
        for path_candidate in _iter_artifact_scope_path_candidates(source):
            resolved_scope = try_extract_artifact_scope_id(path_candidate)
            if resolved_scope:
                return resolved_scope
    return ""


def _parse_stage_evidence_map(evidence_items: Any) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in _normalize_text_list(evidence_items, limit=64):
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = str(key).strip()
        value = str(value).strip()
        if key:
            parsed[key] = value
    return parsed


def _parse_bool_text(value: Any, *, default: bool = False) -> bool:
    normalized = str(value or "").strip().lower()
    if normalized in {"true", "1", "yes", "ready", "passed"}:
        return True
    if normalized in {"false", "0", "no", "blocked", "pending", "failed"}:
        return False
    return bool(default)


def _resolve_validator_ready(
    *,
    current_stage: str,
    run_manifest_info: dict[str, Any],
    current_stage_evidence_map: dict[str, str] | None = None,
) -> bool:
    normalized_stage = str(current_stage or "").strip()
    normalized_evidence_map = (
        current_stage_evidence_map if isinstance(current_stage_evidence_map, dict) else {}
    )
    if "validator_ready" in normalized_evidence_map:
        return _parse_bool_text(
            normalized_evidence_map.get("validator_ready", ""),
            default=normalized_stage in {"stage1_basic_validation", "completed"},
        )

    if normalized_stage in {"stage1_basic_validation", "completed"}:
        return True

    if isinstance(run_manifest_info.get("validation_ready"), bool):
        return bool(run_manifest_info.get("validation_ready", False))

    validation_payload = (
        run_manifest_info.get("validation", {})
        if isinstance(run_manifest_info.get("validation", {}), dict)
        else {}
    )
    validator_status = str(
        validation_payload.get("validator_status", "") or ""
    ).strip().lower()
    validator_exit_code = validation_payload.get("validator_exit_code", None)

    if normalized_stage == "stage2_real_dataset_validation":
        stage_evidence = (
            run_manifest_info.get("stage_evidence", {})
            if isinstance(run_manifest_info.get("stage_evidence", {}), dict)
            else {}
        )
        stage2_artifact_validation = (
            stage_evidence.get("stage2_artifact_validation", {})
            if isinstance(stage_evidence.get("stage2_artifact_validation", {}), dict)
            else {}
        )
        if stage2_artifact_validation:
            return bool(
                str(
                    stage2_artifact_validation.get("validator_status", "") or ""
                ).strip().lower()
                == "passed"
                and _validator_exit_code_is_success(
                    stage2_artifact_validation.get("validator_exit_code", None)
                )
            )

    if validator_status:
        return bool(
            validator_status == "passed"
            and _validator_exit_code_is_success(validator_exit_code)
        )

    return False


def build_artifact_contract_status(
    *,
    stage_state: dict[str, Any] | None = None,
    artifact_probe: dict[str, Any] | None = None,
    current_stage: str | None = None,
    current_stage_status_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    normalized_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
    resolved_current_stage = str(
        current_stage
        or normalized_stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    resolved_stage_status_entry = (
        current_stage_status_entry
        if isinstance(current_stage_status_entry, dict)
        else _extract_current_stage_status_entry(
            normalized_stage_state,
            current_stage=resolved_current_stage,
        )
    )
    current_stage_evidence_map = _parse_stage_evidence_map(
        resolved_stage_status_entry.get("evidence", [])
        if isinstance(resolved_stage_status_entry, dict)
        else []
    )
    details = (
        normalized_probe.get("details", {})
        if isinstance(normalized_probe.get("details", {}), dict)
        else {}
    )
    run_manifest_info = (
        details.get("run_manifest_json", {})
        if isinstance(details.get("run_manifest_json", {}), dict)
        else {}
    )
    evidence_rows_info = (
        details.get("evidence_rows_json", {})
        if isinstance(details.get("evidence_rows_json", {}), dict)
        else {}
    )
    missing_artifacts = _normalize_text_list(
        normalized_probe.get("missing", []),
        limit=12,
    )
    invalid_artifacts = _normalize_text_list(
        normalized_probe.get("invalid", []),
        limit=12,
    )
    stage_evidence_missing_fields = _normalize_text_list(
        run_manifest_info.get("stage_evidence_missing_fields", []),
        limit=16,
    )
    raw_probe_ready = normalized_probe.get("ready", None)
    if isinstance(raw_probe_ready, bool):
        probe_ready = raw_probe_ready
    else:
        probe_ready = bool(details) and not missing_artifacts and not invalid_artifacts
    evidence_rows_present = bool(evidence_rows_info.get("present", False))
    evidence_rows_ready = bool(evidence_rows_info.get("ready", False))
    evidence_rows_promotion_ready = bool(
        evidence_rows_info.get("promotion_ready", False)
    )
    evidence_rows_promotion_blockers = _normalize_text_list(
        evidence_rows_info.get("promotion_blockers", []),
        limit=16,
    )
    stage2_evidence_promotion_blocked = bool(
        resolved_current_stage == "stage2_real_dataset_validation"
        and evidence_rows_present
        and evidence_rows_ready
        and not evidence_rows_promotion_ready
    )
    ready = bool(
        probe_ready
        and not missing_artifacts
        and not invalid_artifacts
        and not stage_evidence_missing_fields
        and not stage2_evidence_promotion_blocked
    )
    validator_ready = _resolve_validator_ready(
        current_stage=resolved_current_stage,
        run_manifest_info=run_manifest_info,
        current_stage_evidence_map=current_stage_evidence_map,
    )
    blocking_reason = ""
    if not ready:
        blocking_reason = "artifact_contract_incomplete"
    elif not validator_ready:
        blocking_reason = "validator_incomplete"

    return {
        "current_stage": resolved_current_stage,
        "probe_ready": probe_ready,
        "ready": ready,
        "missing_artifacts": missing_artifacts,
        "invalid_artifacts": invalid_artifacts,
        "stage_evidence_missing_fields": stage_evidence_missing_fields,
        "evidence_rows_present": evidence_rows_present,
        "evidence_rows_ready": evidence_rows_ready,
        "evidence_rows_promotion_ready": evidence_rows_promotion_ready,
        "evidence_rows_promotion_blockers": evidence_rows_promotion_blockers,
        "stage2_evidence_promotion_blocked": stage2_evidence_promotion_blocked,
        "validator_ready": validator_ready,
        "blocking_reason": blocking_reason,
    }

def _normalize_completed_stage_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        str(stage_name).strip()
        for stage_name in value
        if str(stage_name).strip() in HOST_EXPERIMENT_STAGE_ORDER
    ]


def _normalize_stage_status_map(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _compact_invalid_transition_items(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    compact: list[Any] = []
    for item in value[:4]:
        if isinstance(item, dict):
            compact.append(
                {
                    "from_phase": str(item.get("from_phase", "") or "").strip(),
                    "to_phase": str(item.get("to_phase", "") or "").strip(),
                    "round": int(item.get("round", 0) or 0),
                    "reason": str(item.get("reason", "") or "").strip(),
                }
            )
        else:
            rendered = str(item or "").strip()
            if rendered:
                compact.append(rendered)
    return compact


def _compact_instruction_dispatch(
    instruction_dispatch: Any,
) -> dict[str, Any]:
    dispatch_root = instruction_dispatch if isinstance(instruction_dispatch, dict) else {}
    compact: dict[str, Any] = {}
    for stage_name, stage_dispatch in dispatch_root.items():
        if not isinstance(stage_dispatch, dict):
            continue
        compact_stage: dict[str, Any] = {}
        for phase_name, record in stage_dispatch.items():
            if not isinstance(record, dict):
                continue
            compact_stage[str(phase_name or "").strip()] = {
                "signature": str(record.get("signature", "") or "").strip(),
                "phase_reason": str(record.get("phase_reason", "") or "").strip(),
                "source_label": str(record.get("source_label", "") or "").strip(),
                "round": int(record.get("round", 0) or 0),
            }
        if compact_stage:
            compact[str(stage_name or "").strip()] = compact_stage
    return compact

def _compact_implementation_review_dispatch(value: Any) -> dict[str, Any]:
    dispatch_root = value if isinstance(value, dict) else {}
    compact: dict[str, Any] = {}
    for stage_name, record in dispatch_root.items():
        if not isinstance(record, dict):
            continue
        compact[str(stage_name or "").strip()] = {
            "implementation_digest": str(
                record.get("implementation_digest", "") or ""
            ).strip(),
            "review_attempt": int(record.get("review_attempt", 0) or 0),
            "gate_status": str(record.get("gate_status", "") or "").strip(),
            "review_source": str(record.get("review_source", "") or "").strip(),
            "round": int(record.get("round", 0) or 0),
        }
    return compact


def _compact_review_history_entries(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    compact: list[Any] = []
    for item in value[-6:]:
        if isinstance(item, dict):
            findings_verdict = _resolve_review_findings_verdict(item)
            entry = {
                "attempt": int(item.get("attempt", 0) or 0),
                "findings_verdict": findings_verdict,
                "verdict": findings_verdict,
                "gate_status": str(item.get("gate_status", "") or "").strip(),
                "source": str(
                    item.get("source", item.get("review_source", "")) or ""
                ).strip(),
                "used_cached_result": bool(item.get("used_cached_result", False)),
                "round_limit_reached": bool(
                    item.get("round_limit_reached", False)
                ),
                "digest": str(
                    item.get("digest", item.get("implementation_digest", "")) or ""
                ).strip()[:16],
                "summary": str(item.get("summary", "") or "").strip()[:180],
            }
            compact.append({k: v for k, v in entry.items() if v not in ("", [], {})})
            continue
        rendered = str(item or "").strip()
        if rendered:
            compact.append(rendered[:240])
    return compact


def _compact_review_result(latest_result: Any) -> dict[str, Any]:
    review = latest_result if isinstance(latest_result, dict) else {}
    if not review:
        return {}
    findings_verdict = _resolve_review_findings_verdict(review)
    reasons = _normalize_text_list(
        review.get("reasons", review.get("blocking_issues", [])),
        limit=4,
    )
    return {
        "findings_verdict": findings_verdict,
        "verdict": findings_verdict,
        "gate_status": _resolve_review_gate_status(review),
        "summary": str(review.get("summary", "") or "").strip()[:260],
        "review_source": str(review.get("review_source", "") or "").strip(),
        "origin_review_source": str(
            review.get("origin_review_source", review.get("review_source", "")) or ""
        ).strip(),
        "used_cached_result": bool(review.get("used_cached_result", False)),
        "review_attempt": int(review.get("review_attempt", 0) or 0),
        "max_rounds": int(review.get("max_rounds", 0) or 0),
        "round_limit_reached": bool(review.get("round_limit_reached", False)),
        "review_limit_reached": bool(
            review.get(
                "review_limit_reached",
                review.get("round_limit_reached", False),
            )
        ),
        "policy": str(review.get("policy", "") or "").strip(),
        "implementation_digest": str(
            review.get("implementation_digest", "") or ""
        ).strip(),
        "reasons": reasons,
        "blocking_issues": _normalize_text_list(
            review.get("blocking_issues", reasons),
            limit=4,
        ),
        "required_changes": _normalize_text_list(
            review.get("required_changes", []),
            limit=4,
        ),
        "entrypoints": _normalize_text_list(review.get("entrypoints", []), limit=4),
        "evidence_paths": _normalize_text_list(
            review.get("evidence_paths", []),
            limit=4,
        ),
    }


def _compact_implementation_fit_review(value: Any) -> dict[str, Any]:
    review_root = value if isinstance(value, dict) else {}
    stages = (
        review_root.get("stages", {})
        if isinstance(review_root.get("stages", {}), dict)
        else {}
    )
    compact_stages: dict[str, Any] = {}
    for stage_name, stage_review in stages.items():
        if not isinstance(stage_review, dict):
            continue
        compact_stage = {
            "reviewed_digests": _normalize_text_list(
                stage_review.get("reviewed_digests", []),
                limit=8,
            ),
            "last_digest": str(stage_review.get("last_digest", "") or "").strip(),
            "latest_result": _compact_review_result(
                stage_review.get("latest_result", {})
            ),
            "history": _compact_review_history_entries(
                stage_review.get("history", [])
            ),
        }
        compact_stage = {
            key: value
            for key, value in compact_stage.items()
            if value not in ("", [], {})
        }
        if compact_stage:
            compact_stages[str(stage_name or "").strip()] = compact_stage
    compact = {
        "max_rounds": int(review_root.get("max_rounds", 0) or 0),
        "stages": compact_stages,
    }
    return {key: value for key, value in compact.items() if value not in ("", [], {})}


def _compact_resume_context(value: Any) -> dict[str, Any]:
    context = value if isinstance(value, dict) else {}
    compact = {
        "resume_requested": bool(context.get("resume_requested", False)),
        "requested_stage": str(context.get("requested_stage", "") or "").strip(),
        "follow_up_intent": str(context.get("follow_up_intent", "") or "").strip(),
        "recommended_next_action": str(
            context.get("recommended_next_action", "") or ""
        ).strip(),
        "state_aware_route": str(context.get("state_aware_route", "") or "").strip(),
        "carry_over_notes": _normalize_text_list(
            context.get("carry_over_notes", []),
            limit=4,
        ),
    }
    return {key: value for key, value in compact.items() if value not in ("", [], {})}


def _canonicalize_visible_phase_name(value: Any) -> str:
    normalized = str(value or "").strip()
    if normalized == "artifact_validation":
        return "stage_transition"
    return normalized


def _compact_stage_phase_fsm(value: Any) -> dict[str, Any]:
    phase_fsm = value if isinstance(value, dict) else {}
    stages = (
        phase_fsm.get("stages", {})
        if isinstance(phase_fsm.get("stages", {}), dict)
        else {}
    )
    compact_stages: dict[str, Any] = {}
    for stage_name, stage_entry in stages.items():
        if not isinstance(stage_entry, dict):
            continue
        required_sequence = list(_STAGE_EXIT_PHASE_SEQUENCE)
        recorded_sequence = [
            phase_name
            for phase_name in _normalize_text_list(
                stage_entry.get("recorded_sequence", []),
                limit=8,
            )
            if phase_name in set(required_sequence)
        ]
        current_phase = (
            recorded_sequence[-1]
            if recorded_sequence
            else ""
        )
        next_expected_phase = (
            required_sequence[len(recorded_sequence)]
            if len(recorded_sequence) < len(required_sequence)
            else ""
        )
        compact_entry = {
            "required_sequence": required_sequence,
            "recorded_sequence": recorded_sequence,
            "current_phase": current_phase,
            "next_expected_phase": next_expected_phase,
            "invalid_transitions": _compact_invalid_transition_items(
                stage_entry.get("invalid_transitions", [])
            ),
        }
        compact_entry = {
            key: value
            for key, value in compact_entry.items()
            if value not in ("", [], {})
        }
        if compact_entry:
            compact_stages[str(stage_name or "").strip()] = compact_entry
    compact = {
        "stages": compact_stages,
        "latest_transition": deepcopy(phase_fsm.get("latest_transition", {}))
        if isinstance(phase_fsm.get("latest_transition", {}), dict)
        else {},
    }
    return {key: value for key, value in compact.items() if value not in ("", [], {})}


def build_compact_supervision_state_view(supervision_state: Any) -> dict[str, Any]:
    state = supervision_state if isinstance(supervision_state, dict) else {}
    compact = {
        "requested_stage": str(state.get("requested_stage", "") or "").strip(),
        "current_phase": _canonicalize_visible_phase_name(
            state.get("current_phase", "")
        ),
        "current_phase_stage": str(
            state.get("current_phase_stage", "") or ""
        ).strip(),
        "phase_reason": str(state.get("phase_reason", "") or "").strip(),
        "current_round": int(state.get("current_round", 0) or 0),
        "sent_actions": int(state.get("sent_actions", 0) or 0),
        "idle_rounds": int(state.get("idle_rounds", 0) or 0),
        "finalize_requested": bool(state.get("finalize_requested", False)),
        "converged": bool(state.get("converged", False)),
        "observed_error_signal": bool(state.get("observed_error_signal", False)),
        "observed_repair_signal": bool(state.get("observed_repair_signal", False)),
        "latest_message_excerpt": str(
            state.get("latest_message_excerpt", "") or ""
        ).strip()[:500],
        "latest_errors": _normalize_text_list(state.get("latest_errors", []), limit=3),
        "resume_context": _compact_resume_context(state.get("resume_context", {})),
        "stage_policy": deepcopy(state.get("stage_policy", {}))
        if isinstance(state.get("stage_policy", {}), dict)
        else {},
        "stage_phase_fsm": _compact_stage_phase_fsm(
            state.get("stage_phase_fsm", {})
        ),
        "instruction_dispatch": _compact_instruction_dispatch(
            state.get("instruction_dispatch", {})
        ),
        "implementation_fit_review": _compact_implementation_fit_review(
            state.get("implementation_fit_review", {})
        ),
        "implementation_fit_review_dispatch": _compact_implementation_review_dispatch(
            state.get("implementation_fit_review_dispatch", {})
        ),
    }
    return {key: value for key, value in compact.items() if value not in ("", [], {})}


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


def _implementation_review_feedback_committed(
    *,
    supervision_state: dict[str, Any],
    review_stage: str,
    latest_result: dict[str, Any],
) -> bool:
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
    has_dispatch_tracking = bool(dispatch_root)
    has_phase_tracking = bool(phase_fsm)
    if not has_dispatch_tracking and not has_phase_tracking:
        return True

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
        return False

    current_digest = str(latest_result.get("implementation_digest", "") or "").strip()
    current_review_attempt = int(latest_result.get("review_attempt", 0) or 0)
    current_gate_status = str(latest_result.get("gate_status", "") or "").strip().lower()
    dispatch_digest = str(stage_dispatch.get("implementation_digest", "") or "").strip()
    dispatch_review_attempt = int(stage_dispatch.get("review_attempt", 0) or 0)
    dispatch_gate_status = str(stage_dispatch.get("gate_status", "") or "").strip().lower()
    if current_digest:
        return (
            dispatch_digest == current_digest
            and dispatch_review_attempt == current_review_attempt
        )
    if current_review_attempt > 0:
        return dispatch_review_attempt == current_review_attempt
    return bool(current_gate_status) and bool(
        current_gate_status == dispatch_gate_status
        and int(stage_dispatch.get("round", 0) or 0) > 0
    )


def _extract_implementation_review_summary(
    *,
    supervision_state: dict[str, Any],
    current_stage: str,
    completed_stages: list[str] | None = None,
) -> dict[str, Any]:
    review_root = (
        supervision_state.get("implementation_fit_review", {})
        if isinstance(supervision_state.get("implementation_fit_review", {}), dict)
        else {}
    )
    stages = (
        review_root.get("stages", {})
        if isinstance(review_root.get("stages", {}), dict)
        else {}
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
    if not latest_result and str(current_stage or "").strip() == "completed":
        normalized_completed_stages = _normalize_completed_stage_list(
            completed_stages if isinstance(completed_stages, list) else []
        )
        for stage_name in reversed(HOST_EXPERIMENT_STAGE_ORDER):
            if stage_name not in normalized_completed_stages:
                continue
            candidate_stage_review = (
                stages.get(stage_name, {})
                if isinstance(stages.get(stage_name, {}), dict)
                else {}
            )
            candidate_latest_result = (
                candidate_stage_review.get("latest_result", {})
                if isinstance(candidate_stage_review.get("latest_result", {}), dict)
                else {}
            )
            if candidate_latest_result:
                review_stage = stage_name
                latest_result = candidate_latest_result
                break
    if not latest_result:
        return {}
    if not _implementation_review_feedback_committed(
        supervision_state=supervision_state,
        review_stage=review_stage,
        latest_result=latest_result,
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
        "review_limit_reached": bool(
            latest_result.get(
                "review_limit_reached",
                latest_result.get("round_limit_reached", False),
            )
        ),
        "policy": str(latest_result.get("policy", "") or "").strip(),
        "reasons": _normalize_text_list(
            latest_result.get("reasons", latest_result.get("blocking_issues", [])),
            limit=6,
        ),
        "blocking_issues": _normalize_text_list(
            latest_result.get(
                "blocking_issues",
                latest_result.get("reasons", []),
            ),
            limit=6,
        ),
        "required_changes": _normalize_text_list(
            latest_result.get("required_changes", []),
            limit=6,
        ),
        "entrypoints": _normalize_text_list(
            latest_result.get("entrypoints", []),
            limit=4,
        ),
        "evidence_paths": _normalize_text_list(
            latest_result.get("evidence_paths", []),
            limit=6,
        ),
    }


def extract_stage_phase_sequence_summary(
    *,
    supervision_state: dict[str, Any],
    current_stage: str,
    completed_stages: list[str] | None = None,
) -> dict[str, Any]:
    supervision_state = supervision_state if isinstance(supervision_state, dict) else {}
    effective_stage = _resolve_effective_review_stage(
        current_stage=current_stage,
        completed_stages=completed_stages,
    )
    phase_fsm = (
        supervision_state.get("stage_phase_fsm", {})
        if isinstance(supervision_state.get("stage_phase_fsm", {}), dict)
        else {}
    )
    stages = (
        phase_fsm.get("stages", {})
        if isinstance(phase_fsm.get("stages", {}), dict)
        else {}
    )
    stage_entry = (
        stages.get(effective_stage, {})
        if isinstance(stages.get(effective_stage, {}), dict)
        else {}
    )
    required_sequence = list(_STAGE_EXIT_PHASE_SEQUENCE)
    recorded_sequence = _normalize_text_list(
        stage_entry.get("recorded_sequence", []),
        limit=8,
    )
    recorded_sequence = [
        phase_name
        for phase_name in recorded_sequence
        if phase_name in set(required_sequence)
    ]
    missing_required_phase_records = [
        phase_name
        for phase_name in required_sequence
        if phase_name not in set(recorded_sequence)
    ]
    invalid_transitions = (
        stage_entry.get("invalid_transitions", [])
        if isinstance(stage_entry.get("invalid_transitions", []), list)
        else []
    )
    current_phase_stage = str(
        supervision_state.get("current_phase_stage", "") or ""
    ).strip()
    current_phase = str(
        recorded_sequence[-1] if recorded_sequence else ""
    ).strip()
    next_expected_phase = str(
        required_sequence[len(recorded_sequence)]
        if len(recorded_sequence) < len(required_sequence)
        else ""
    ).strip()
    return {
        "tracked_stage": effective_stage,
        "required_sequence": required_sequence,
        "recorded_sequence": recorded_sequence,
        "missing_required_phase_records": missing_required_phase_records,
        "sequence_ready": bool(
            effective_stage and not missing_required_phase_records
        ),
        "sequence_completed": bool(stage_entry.get("sequence_completed", False)),
        "current_phase": current_phase,
        "current_phase_stage": current_phase_stage,
        "current_phase_matches_tracked_stage": bool(
            effective_stage and current_phase_stage == effective_stage
        ),
        "next_expected_phase": next_expected_phase,
        "invalid_transition_count": len(invalid_transitions),
        "invalid_transitions": [
            {
                "round": int(item.get("round", 0) or 0),
                "phase": str(item.get("phase", "") or "").strip(),
                "expected_phase": str(item.get("expected_phase", "") or "").strip(),
                "reason": str(item.get("reason", "") or "").strip(),
            }
            for item in invalid_transitions
            if isinstance(item, dict)
        ][:6],
    }


def _build_stage_exit_gates_summary(
    *,
    current_stage: str,
    artifact_probe: dict[str, Any],
    implementation_review: dict[str, Any],
    current_stage_status_entry: dict[str, Any],
    stage_phase_sequence: dict[str, Any],
    current_stage_exit_ready: bool,
    stage_transition_candidate: bool,
    candidate_next_stage: str,
    supervisor_allow_paper_entry: bool,
) -> list[dict[str, Any]]:
    evidence_map = _parse_stage_evidence_map(
        current_stage_status_entry.get("evidence", [])
        if isinstance(current_stage_status_entry, dict)
        else []
    )
    artifact_contract_status = build_artifact_contract_status(
        current_stage=current_stage,
        artifact_probe=artifact_probe,
        current_stage_status_entry=current_stage_status_entry,
    )
    technical_ready = str(evidence_map.get("technical_ready", "") or "").strip().lower()
    review_gate_ready = str(evidence_map.get("review_gate_ready", "") or "").strip().lower()
    artifact_validation_ready = str(
        evidence_map.get("artifact_validation_ready", "") or ""
    ).strip().lower()
    validator_ready = str(evidence_map.get("validator_ready", "") or "").strip().lower()
    composed_exit_gate_ready = str(
        evidence_map.get("composed_exit_gate_ready", "") or ""
    ).strip().lower()
    review_gate_status = str(
        evidence_map.get("review_gate_status", "") or ""
    ).strip().lower()

    if any(
        signal
        for signal in (
            technical_ready,
            review_gate_ready,
            artifact_validation_ready,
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

        phase_ready = (
            _parse_bool_text(evidence_map.get("phase_sequence_ready", ""), default=False)
            if "phase_sequence_ready" in evidence_map
            else bool(stage_phase_sequence.get("sequence_ready", False))
        )
        missing_phase_records = _normalize_text_list(
            (
                evidence_map.get("missing_required_phase_records", "").split(",")
                if evidence_map.get("missing_required_phase_records")
                else stage_phase_sequence.get("missing_required_phase_records", [])
            ),
            limit=4,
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
        phase_status = "ready" if phase_ready else ("blocked" if missing_phase_records else "pending")
        validator_gate_status = _status(validator_ready)
        if validator_gate_status == "pending":
            validator_gate_status = (
                "ready"
                if artifact_contract_status.get("validator_ready", False)
                else "blocked"
            )
        return [
            {"order": 1, "gate": "technical_ready", "status": _status(technical_ready)},
            {
                "order": 2,
                "gate": "review_gate_ready",
                "status": _status(review_gate_ready),
                "note": (
                    review_gate_status
                    or _resolve_review_gate_status(implementation_review)
                    or "pending"
                ),
            },
            {
                "order": 3,
                "gate": "artifact_validation_ready",
                "status": artifact_gate_status,
                "note": "compat_alias_for_artifact_contract",
            },
            {
                "order": 4,
                "gate": "phase_sequence_ready",
                "status": phase_status,
                "note": ",".join(missing_phase_records) or "none",
            },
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

    phase_ready = bool(stage_phase_sequence.get("sequence_ready", False))
    missing_phase_records = _normalize_text_list(
        stage_phase_sequence.get("missing_required_phase_records", []),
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
    phase_status = "ready" if phase_ready else ("blocked" if missing_phase_records else "pending")
    composed_status = "ready" if current_stage_exit_ready else "blocked"
    return [
        {"order": 1, "gate": "technical_ready", "status": artifact_status},
        {"order": 2, "gate": "review_gate_ready", "status": review_status},
        {
            "order": 3,
            "gate": "artifact_validation_ready",
            "status": artifact_status,
            "note": "compat_alias_for_artifact_contract",
        },
        {"order": 4, "gate": "phase_sequence_ready", "status": phase_status},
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


def _build_host_transition_gate_summary(
    *,
    current_stage: str,
    normalized_stage_snapshot: dict[str, Any],
    implementation_review: dict[str, Any],
    artifact_contract_status: dict[str, Any],
    stage_phase_sequence: dict[str, Any],
    stage_exit_gates: list[dict[str, Any]],
) -> dict[str, Any]:
    candidate_next_stage = str(
        normalized_stage_snapshot.get("candidate_next_stage", "") or ""
    ).strip()
    next_action = str(
        normalized_stage_snapshot.get("next_action", "") or ""
    ).strip()
    stage_transition_candidate = bool(
        normalized_stage_snapshot.get("stage_transition_candidate", False)
    )
    missing_required_phase_records = _normalize_text_list(
        stage_phase_sequence.get("missing_required_phase_records", []),
        limit=4,
    )
    gate_status_map = {
        str(item.get("gate", "") or "").strip(): str(
            item.get("status", "") or ""
        ).strip()
        for item in stage_exit_gates
        if isinstance(item, dict) and str(item.get("gate", "") or "").strip()
    }
    blocked_gate = next(
        (
            gate_name
            for gate_name in (
                "technical_ready",
                "review_gate_ready",
                "artifact_validation_ready",
                "phase_sequence_ready",
                "validator_ready",
                "composed_exit_gate_ready",
            )
            if gate_status_map.get(gate_name, "") == "blocked"
        ),
        "",
    )
    review_gate_status = _resolve_review_gate_status(implementation_review)
    review_gate_ready = review_gate_status in {"passed", "exhausted", "skipped"}
    same_stage_repair_allowed = bool(
        review_gate_status == "blocked"
        and not bool(
            implementation_review.get(
                "review_limit_reached",
                implementation_review.get("round_limit_reached", False),
            )
        )
    )
    artifact_contract_ready = bool(artifact_contract_status.get("ready", False))
    validator_ready = bool(artifact_contract_status.get("validator_ready", False))
    transition_phase_only_remaining = bool(
        stage_transition_candidate
        and missing_required_phase_records == ["stage_transition"]
    )
    completed_packaging_ready = bool(
        candidate_next_stage == "completed"
        and not stage_transition_candidate
        and not missing_required_phase_records
        and bool(normalized_stage_snapshot.get("current_stage_exit_ready", False))
        and next_action == get_stage_continue_action("completed")
    )
    transition_gate_ready = bool(
        stage_transition_candidate
        and review_gate_ready
        and artifact_contract_ready
        and validator_ready
        and missing_required_phase_records == ["stage_transition"]
    )

    if not review_gate_ready or "implementation_review" in missing_required_phase_records:
        canonical_route_reason = "implementation_review_blocked"
    elif not artifact_contract_ready:
        canonical_route_reason = "artifact_contract_incomplete"
    elif not validator_ready:
        canonical_route_reason = "validator_incomplete"
    else:
        canonical_route_reason = "transition_ready"

    if transition_gate_ready and next_action:
        gate_status = "ready"
        route_reason = "transition_ready"
    elif completed_packaging_ready:
        gate_status = "ready"
        route_reason = "completed_packaging_ready"
    elif blocked_gate or candidate_next_stage or next_action:
        gate_status = "blocked"
        route_reason = canonical_route_reason
    elif candidate_next_stage and next_action:
        gate_status = "blocked"
        route_reason = canonical_route_reason
    else:
        gate_status = "pending"
        route_reason = canonical_route_reason

    return {
        "current_stage": current_stage,
        "candidate_next_stage": candidate_next_stage,
        "next_action": next_action,
        "stage_transition_candidate": stage_transition_candidate,
        "gate_status": gate_status,
        "route_reason": route_reason,
        "transition_phase_only_remaining": transition_phase_only_remaining,
        "transition_gate_ready": transition_gate_ready,
        "implementation_review_gate_status": review_gate_status,
        "same_stage_repair_allowed": same_stage_repair_allowed,
        "artifact_contract_ready": artifact_contract_ready,
        "validator_ready": validator_ready,
        "phase_sequence_ready": bool(stage_phase_sequence.get("sequence_ready", False)),
        "missing_required_phase_records": missing_required_phase_records,
        "gate_status_map": gate_status_map,
    }


def extract_canonical_stage_snapshot(raw_stage_snapshot: Any) -> dict[str, Any]:
    if not isinstance(raw_stage_snapshot, dict) or not raw_stage_snapshot:
        return {}
    return normalize_stage_state(raw_stage_snapshot, fallback=raw_stage_snapshot)


def _resolve_execution_stage_snapshot(execution_stage: Any) -> dict[str, Any]:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    stage_snapshot = extract_canonical_stage_snapshot(execution_stage.get("stage_snapshot"))
    if stage_snapshot:
        return stage_snapshot
    return extract_canonical_stage_snapshot(execution_stage.get("experiment_stage_state"))


def resolve_canonical_stage_view(
    *,
    stage_snapshot: Any,
    experiment_state_summary: Any = None,
) -> dict[str, Any]:
    normalized_stage_snapshot = (
        normalize_stage_state(stage_snapshot, fallback=stage_snapshot)
        if isinstance(stage_snapshot, dict) and stage_snapshot
        else {}
    )
    summary = experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    summary_consistency = (
        summary.get("snapshot_summary_consistency", {})
        if isinstance(summary.get("snapshot_summary_consistency", {}), dict)
        else {}
    )
    prefer_summary = bool(
        summary
        and summary_consistency.get("status", "") == "mismatch_detected"
    )

    if normalized_stage_snapshot and not prefer_summary:
        source = "stage_snapshot"
        stage_status = _normalize_stage_status_map(
            normalized_stage_snapshot.get("stage_status", {})
        )
        current_stage = str(
            normalized_stage_snapshot.get("current_stage", "") or ""
        ).strip()
        completed_stages = _normalize_completed_stage_list(
            normalized_stage_snapshot.get("completed_stages", [])
        )
        candidate_next_stage = str(
            normalized_stage_snapshot.get("candidate_next_stage", "") or ""
        ).strip()
        current_stage_exit_ready = bool(
            normalized_stage_snapshot.get("current_stage_exit_ready", False)
        )
        stage_transition_candidate = bool(
            normalized_stage_snapshot.get("stage_transition_candidate", False)
        )
    else:
        source = "experiment_state_summary"
        stage_status = _normalize_stage_status_map(summary.get("stage_status", {}))
        current_stage = str(summary.get("current_stage", "") or "").strip()
        completed_stages = _normalize_completed_stage_list(
            summary.get("completed_stages", [])
        )
        candidate_next_stage = str(summary.get("candidate_next_stage", "") or "").strip()
        current_stage_exit_ready = bool(summary.get("current_stage_exit_ready", False))
        stage_transition_candidate = bool(
            summary.get("stage_transition_candidate", False)
        )

    stage2_status = (
        stage_status.get("stage2_real_dataset_validation", {})
        if isinstance(stage_status.get("stage2_real_dataset_validation", {}), dict)
        else {}
    )
    stage2_completed = stage2_status.get("status") == "completed"
    if current_stage == "completed":
        stage2_completed = True
    if "stage2_real_dataset_validation" in completed_stages:
        stage2_completed = True
    default_terminal_stage = str(
        summary.get("default_terminal_stage", "") or get_default_terminal_stage()
    ).strip() or get_default_terminal_stage()
    terminal_stage_status = (
        stage_status.get(default_terminal_stage, {})
        if isinstance(stage_status.get(default_terminal_stage, {}), dict)
        else {}
    )
    default_terminal_stage_completed = (
        terminal_stage_status.get("status") == "completed"
    )
    if current_stage == "completed":
        default_terminal_stage_completed = True
    if default_terminal_stage in completed_stages:
        default_terminal_stage_completed = True

    return {
        "source": source,
        "snapshot_available": bool(normalized_stage_snapshot),
        "normalized_stage_snapshot": normalized_stage_snapshot,
        "stage_status": stage_status,
        "current_stage": current_stage or "unknown",
        "completed_stages": completed_stages,
        "candidate_next_stage": candidate_next_stage,
        "current_stage_exit_ready": current_stage_exit_ready,
        "stage_transition_candidate": stage_transition_candidate,
        "stage2_completed": stage2_completed,
        "default_terminal_stage": default_terminal_stage,
        "default_terminal_stage_completed": default_terminal_stage_completed,
    }


def resolve_snapshot_only_stage_view(
    *,
    stage_snapshot: Any,
    experiment_state_summary: Any = None,
) -> dict[str, Any]:
    summary = experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    canonical_stage_view = resolve_canonical_stage_view(
        stage_snapshot=stage_snapshot,
        experiment_state_summary=summary,
    )
    if canonical_stage_view.get("snapshot_available", False):
        resolved = dict(canonical_stage_view)
        resolved["host_summary_available"] = bool(summary)
        resolved["summary_hint_current_stage"] = ""
        resolved["summary_hint_candidate_next_stage"] = ""
        resolved["summary_hint_stage2_completed"] = False
        resolved["summary_hint_default_terminal_stage"] = ""
        resolved["summary_hint_default_terminal_stage_completed"] = False
        return resolved

    summary_hint_view = (
        resolve_canonical_stage_view(
            stage_snapshot={},
            experiment_state_summary=summary,
        )
        if summary
        else {}
    )
    return {
        "source": "snapshot_unavailable",
        "snapshot_available": False,
        "normalized_stage_snapshot": {},
        "stage_status": {},
        "current_stage": "unknown",
        "completed_stages": [],
        "candidate_next_stage": "",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "stage2_completed": False,
        "default_terminal_stage": str(
            summary_hint_view.get("default_terminal_stage", "") or ""
        ).strip(),
        "default_terminal_stage_completed": bool(
            summary_hint_view.get("default_terminal_stage_completed", False)
        ),
        "host_summary_available": bool(summary),
        "summary_hint_current_stage": str(
            summary_hint_view.get("current_stage", "") or ""
        ).strip(),
        "summary_hint_candidate_next_stage": str(
            summary_hint_view.get("candidate_next_stage", "") or ""
        ).strip(),
        "summary_hint_stage2_completed": bool(
            summary_hint_view.get("stage2_completed", False)
        ),
        "summary_hint_default_terminal_stage": str(
            summary_hint_view.get("default_terminal_stage", "") or ""
        ).strip(),
        "summary_hint_default_terminal_stage_completed": bool(
            summary_hint_view.get("default_terminal_stage_completed", False)
        ),
    }


def build_supervision_stage_consistency(
    *,
    stage_snapshot: Any,
    experiment_state_summary: Any = None,
) -> dict[str, Any]:
    summary = experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    canonical_stage_view = resolve_canonical_stage_view(
        stage_snapshot=stage_snapshot,
        experiment_state_summary=summary,
    )
    summary_consistency = (
        summary.get("snapshot_summary_consistency", {})
        if isinstance(summary.get("snapshot_summary_consistency", {}), dict)
        else {}
    )
    consistency_status = str(
        summary_consistency.get("status", "") or ""
    ).strip()
    if not consistency_status:
        consistency_status = (
            "snapshot_only"
            if canonical_stage_view.get("snapshot_available", False)
            else "summary_only"
        )
    mismatches = (
        summary_consistency.get("mismatches", [])
        if isinstance(summary_consistency.get("mismatches", []), list)
        else []
    )
    return {
        "canonical_stage_source": str(
            canonical_stage_view.get("source", "") or ""
        ).strip(),
        "snapshot_available": bool(
            canonical_stage_view.get("snapshot_available", False)
        ),
        "host_summary_available": bool(summary),
        "consistency_status": consistency_status,
        "consistency_ok": bool(summary_consistency.get("ok", not mismatches)),
        "mismatches": [
            str(item).strip() for item in mismatches if str(item).strip()
        ][:5],
        "current_stage": str(
            canonical_stage_view.get("current_stage", "") or ""
        ).strip(),
        "candidate_next_stage": str(
            canonical_stage_view.get("candidate_next_stage", "") or ""
        ).strip(),
        "current_stage_exit_ready": bool(
            canonical_stage_view.get("current_stage_exit_ready", False)
        ),
        "stage_transition_candidate": bool(
            canonical_stage_view.get("stage_transition_candidate", False)
        ),
        "completed_stages": _normalize_completed_stage_list(
            canonical_stage_view.get("completed_stages", [])
        ),
        "stage2_completed": bool(canonical_stage_view.get("stage2_completed", False)),
        "host_next_recommended_action": str(
            summary.get("next_recommended_action", "") or ""
        ).strip(),
    }


def _normalize_artifact_probe_summary(artifact_probe_summary: Any) -> dict[str, Any]:
    summary = artifact_probe_summary if isinstance(artifact_probe_summary, dict) else {}
    details = (
        summary.get("details", {})
        if isinstance(summary.get("details", {}), dict)
        else {}
    )
    normalized_details: dict[str, Any] = {}

    for key, value in details.items():
        if not isinstance(value, dict):
            continue
        item_summary: dict[str, Any] = {
            "present": bool(value.get("present", False)),
            "ready": bool(value.get("ready", False)),
            "error": str(value.get("error", "") or ""),
        }
        if "parsed" in value:
            item_summary["parsed"] = bool(value.get("parsed", False))
        if "has_numeric_metrics" in value:
            item_summary["has_numeric_metrics"] = bool(
                value.get("has_numeric_metrics", False)
            )
        if "is_real_data" in value:
            item_summary["is_real_data"] = bool(value.get("is_real_data", False))
        if "source" in value:
            item_summary["source"] = str(value.get("source", "") or "")
        if "stage_evidence_ready" in value:
            item_summary["stage_evidence_ready"] = bool(
                value.get("stage_evidence_ready", False)
            )
        normalized_details[str(key)] = item_summary

    return {
        "ready": bool(summary.get("ready", False)),
        "missing": [
            str(item).strip()
            for item in summary.get("missing", [])
            if str(item).strip()
        ]
        if isinstance(summary.get("missing", []), list)
        else [],
        "invalid": [
            str(item).strip()
            for item in summary.get("invalid", [])
            if str(item).strip()
        ]
        if isinstance(summary.get("invalid", []), list)
        else [],
        "details": normalized_details,
    }


def _is_real_dataset(data_source: Any) -> bool:
    if not isinstance(data_source, dict):
        return False
    source = str(data_source.get("source", "") or "").strip().lower()
    is_synthetic = data_source.get("is_synthetic")
    if is_synthetic is True:
        return False
    if source in {"", "unknown", "synthetic"}:
        return False
    return True


def _get_explicit_stage_status(
    raw_stage_status: dict[str, Any],
    stage_name: str,
) -> str | None:
    entry = raw_stage_status.get(stage_name, {})
    if not isinstance(entry, dict):
        return None
    status = str(entry.get("status", "") or "").strip()
    if status in {"pending", "in_progress", "completed"}:
        return status
    return None


def _merge_stage_status_entry(
    *,
    stage_name: str,
    orchestrator_stage_status: dict[str, Any],
    fallback_status: str,
    fallback_exit_criteria: list[str],
    fallback_evidence: list[str],
) -> dict[str, Any]:
    entry = (
        orchestrator_stage_status.get(stage_name, {})
        if isinstance(orchestrator_stage_status.get(stage_name), dict)
        else {}
    )
    status = str(entry.get("status", "") or "").strip()
    if status not in {"pending", "in_progress", "completed"}:
        status = fallback_status

    exit_criteria = (
        [
            str(item).strip()
            for item in entry.get("exit_criteria", [])
            if str(item).strip()
        ]
        if isinstance(entry.get("exit_criteria"), list)
        else []
    )
    if not exit_criteria:
        exit_criteria = list(fallback_exit_criteria)

    evidence = (
        [str(item).strip() for item in entry.get("evidence", []) if str(item).strip()]
        if isinstance(entry.get("evidence"), list)
        else []
    )
    existing_evidence_keys = set()
    for item in evidence:
        if "=" not in item:
            continue
        key = str(item.split("=", 1)[0]).strip()
        if key:
            existing_evidence_keys.add(key)
    for item in fallback_evidence:
        text = str(item).strip()
        if not text:
            continue
        evidence_key = ""
        if "=" in text:
            evidence_key = str(text.split("=", 1)[0]).strip()
        if evidence_key and evidence_key in existing_evidence_keys:
            continue
        if text not in evidence:
            evidence.append(text)
            if evidence_key:
                existing_evidence_keys.add(evidence_key)

    return {
        "status": status,
        "exit_criteria": exit_criteria,
        "evidence": evidence,
    }


def _build_snapshot_summary_consistency(
    *,
    normalized_stage_snapshot: dict[str, Any],
    current_stage: str,
    candidate_next_stage: str,
    current_stage_exit_ready: bool,
    stage_transition_candidate: bool,
    completed_stages: list[str],
    stage_status: dict[str, Any],
) -> dict[str, Any]:
    if not normalized_stage_snapshot:
        return {
            "status": "snapshot_unavailable",
            "ok": True,
            "mismatches": [],
            "compared_fields": [],
        }

    mismatches: list[str] = []
    compared_fields: list[str] = []

    def _record(field_name: str, snapshot_value: Any, summary_value: Any) -> None:
        compared_fields.append(field_name)
        if snapshot_value != summary_value:
            mismatches.append(
                f"{field_name}: snapshot={snapshot_value!r} summary={summary_value!r}"
            )

    snapshot_current_stage = str(
        normalized_stage_snapshot.get("current_stage", "") or ""
    ).strip()
    snapshot_candidate_next_stage = str(
        normalized_stage_snapshot.get("candidate_next_stage", "") or ""
    ).strip()
    snapshot_current_stage_exit_ready = bool(
        normalized_stage_snapshot.get("current_stage_exit_ready", False)
    )
    snapshot_stage_transition_candidate = bool(
        normalized_stage_snapshot.get("stage_transition_candidate", False)
    )
    snapshot_completed_stages = (
        normalized_stage_snapshot.get("completed_stages", [])
        if isinstance(normalized_stage_snapshot.get("completed_stages", []), list)
        else []
    )
    snapshot_completed_stages = [
        str(stage_name).strip()
        for stage_name in snapshot_completed_stages
        if str(stage_name).strip() in HOST_EXPERIMENT_STAGE_ORDER
    ]

    _record("current_stage", snapshot_current_stage, current_stage)
    _record(
        "candidate_next_stage",
        snapshot_candidate_next_stage,
        candidate_next_stage,
    )
    _record(
        "current_stage_exit_ready",
        snapshot_current_stage_exit_ready,
        current_stage_exit_ready,
    )
    _record(
        "stage_transition_candidate",
        snapshot_stage_transition_candidate,
        stage_transition_candidate,
    )
    _record("completed_stages", snapshot_completed_stages, completed_stages)

    raw_snapshot_stage_status = (
        normalized_stage_snapshot.get("stage_status", {})
        if isinstance(normalized_stage_snapshot.get("stage_status", {}), dict)
        else {}
    )
    for stage_name, snapshot_entry in raw_snapshot_stage_status.items():
        if stage_name not in HOST_EXPERIMENT_STAGE_ORDER:
            continue
        if not isinstance(snapshot_entry, dict):
            continue
        snapshot_status = str(snapshot_entry.get("status", "") or "").strip()
        if snapshot_status not in {"pending", "in_progress", "completed"}:
            continue
        summary_entry = (
            stage_status.get(stage_name, {})
            if isinstance(stage_status.get(stage_name), dict)
            else {}
        )
        summary_status = str(summary_entry.get("status", "") or "").strip()
        _record(
            f"stage_status.{stage_name}.status",
            snapshot_status,
            summary_status,
        )

    return {
        "status": "aligned" if not mismatches else "mismatch_detected",
        "ok": not mismatches,
        "mismatches": mismatches,
        "compared_fields": compared_fields,
    }


def build_host_experiment_state_summary(
    *,
    stage_snapshot: Any,
    artifact_validation_summary: Any,
    artifact_probe_summary: Any,
    artifact_scope_id: str = "",
    supervision_state: Any = None,
    supervision_decision: Any = None,
    data_source: Any = None,
    dataset_selection: Any = None,
    artifacts: Any = None,
    execution_status: str = "unknown",
    runtime_status: str = "unknown",
    artifact_status: str = "unavailable",
    metric_status: str = "unavailable",
) -> dict[str, Any]:
    raw_stage_snapshot = stage_snapshot if isinstance(stage_snapshot, dict) else {}
    raw_stage_status = (
        raw_stage_snapshot.get("stage_status", {})
        if isinstance(raw_stage_snapshot.get("stage_status", {}), dict)
        else {}
    )
    normalized_orchestrator_stage_state = (
        normalize_stage_state(raw_stage_snapshot, fallback=raw_stage_snapshot)
        if raw_stage_snapshot
        else {}
    )
    canonical_stage_snapshot_available = bool(normalized_orchestrator_stage_state)
    normalized_artifact_probe = _normalize_artifact_probe_summary(artifact_probe_summary)
    supervision_state = build_compact_supervision_state_view(supervision_state)
    supervision_decision = (
        supervision_decision if isinstance(supervision_decision, dict) else {}
    )
    data_source = data_source if isinstance(data_source, dict) else {}
    dataset_selection = (
        dataset_selection if isinstance(dataset_selection, dict) else {}
    )
    artifacts = artifacts if isinstance(artifacts, dict) else {}
    resolved_artifact_scope_id = _resolve_artifact_scope_id(
        artifact_scope_id=artifact_scope_id,
        stage_snapshot=raw_stage_snapshot,
        artifact_probe_summary=artifact_probe_summary,
        dataset_selection=dataset_selection,
        artifacts=artifacts,
    )
    artifact_validation = (
        artifact_validation_summary
        if isinstance(artifact_validation_summary, dict)
        else {}
    )
    artifact_validation_view = build_artifact_validation_view(
        artifact_validation=artifact_validation
    )

    source_name = (
        data_source.get("source")
        or dataset_selection.get("selected_source")
        or dataset_selection.get("current_source")
        or "unknown"
    )
    is_real_data = _is_real_dataset(data_source)
    orchestrator_stage_status = (
        normalized_orchestrator_stage_state.get("stage_status", {})
        if isinstance(normalized_orchestrator_stage_state.get("stage_status", {}), dict)
        else {}
    )
    run_manifest_ready = artifact_validation_view["run_manifest_ready"]
    run_manifest_validation = artifact_validation_view["run_manifest_validation"]
    run_manifest_present = bool(artifacts.get("run_manifest_json"))
    report_present = bool(artifacts.get("report_md"))
    current_stage = str(
        normalized_orchestrator_stage_state.get("current_stage", "") or ""
    ).strip()
    if current_stage not in set(HOST_EXPERIMENT_STAGE_ORDER) | {"completed"}:
        current_stage = "stage1_basic_validation"

    stage1_explicit_status = _get_explicit_stage_status(
        raw_stage_status, "stage1_basic_validation"
    )
    stage2_explicit_status = _get_explicit_stage_status(
        raw_stage_status, "stage2_real_dataset_validation"
    )
    stage3_explicit_status = _get_explicit_stage_status(
        raw_stage_status, "stage3_systematic_tuning"
    )
    stage4_explicit_status = _get_explicit_stage_status(
        raw_stage_status, "stage4_research_exploration"
    )
    stage5_explicit_status = _get_explicit_stage_status(
        raw_stage_status, "stage5_component_ablation"
    )

    stage1_completed = (
        stage1_explicit_status == "completed"
        if stage1_explicit_status is not None
        else (
            bool(
                metric_status == "valid"
                or bool(run_manifest_validation.get("ready", False))
                or artifact_status == "schema_valid"
            )
            if canonical_stage_snapshot_available
            else False
        )
    )
    stage2_completed = (
        stage2_explicit_status == "completed"
        if stage2_explicit_status is not None
        else (
            bool(
                artifact_status == "schema_valid"
                and metric_status == "valid"
                and is_real_data
                and run_manifest_ready
                and artifact_validation_view["run_manifest_stage_evidence_ready"]
            )
            if canonical_stage_snapshot_available
            else False
        )
    )
    stage3_completed = (
        stage3_explicit_status == "completed"
        if stage3_explicit_status is not None
        else (
            bool(
                artifact_status == "schema_valid"
                and metric_status == "valid"
                and is_real_data
                and run_manifest_ready
                and artifact_validation_view["run_manifest_stage_evidence_ready"]
            )
            if canonical_stage_snapshot_available
            else False
        )
    )
    stage4_completed = (
        stage4_explicit_status == "completed"
        if stage4_explicit_status is not None
        else (
            bool(
                artifact_status == "schema_valid"
                and metric_status == "valid"
                and is_real_data
                and run_manifest_ready
                and artifact_validation_view["run_manifest_stage_evidence_ready"]
            )
            if canonical_stage_snapshot_available
            else False
        )
    )
    stage5_completed = (
        stage5_explicit_status == "completed"
        if stage5_explicit_status is not None
        else (
            bool(
                artifact_status == "schema_valid"
                and metric_status == "valid"
                and is_real_data
                and artifact_validation_view["run_manifest_stage_evidence_ready"]
            )
            if canonical_stage_snapshot_available
            else False
        )
    )

    invalid_artifacts = (
        normalized_artifact_probe.get("invalid", [])
        if isinstance(normalized_artifact_probe.get("invalid", []), list)
        else []
    )
    stage3_missing_evidence = artifact_validation_view[
        "run_manifest_stage_evidence_missing_fields"
    ]
    stage3_evidence = artifact_validation_view["run_manifest_stage_evidence"]
    stage4_missing_evidence = stage3_missing_evidence
    stage4_evidence = stage3_evidence
    stage5_missing_evidence = stage3_missing_evidence
    stage5_evidence = stage3_evidence

    stage_status = {
        "stage1_basic_validation": {
            "implemented": True,
            **_merge_stage_status_entry(
                stage_name="stage1_basic_validation",
                orchestrator_stage_status=orchestrator_stage_status,
                fallback_status="completed" if stage1_completed else "in_progress",
                fallback_exit_criteria=[
                    "The experiment executor must produce runnable experiment evidence.",
                    "At minimum, the run should converge or expose measurable metrics.",
                ],
                fallback_evidence=[
                    f"runtime_status={runtime_status or 'unknown'}",
                    f"metric_status={metric_status or 'unavailable'}",
                    f"run_manifest_present={run_manifest_present}",
                    f"report_present={report_present}",
                    f"supervision_phase={supervision_state.get('current_phase', 'unknown')}",
                    f"artifact_probe_ready={normalized_artifact_probe.get('ready', False)}",
                ],
            ),
        },
        "stage2_real_dataset_validation": {
            "implemented": True,
            **_merge_stage_status_entry(
                stage_name="stage2_real_dataset_validation",
                orchestrator_stage_status=orchestrator_stage_status,
                fallback_status=(
                    "completed"
                    if stage2_completed
                    else ("in_progress" if stage1_completed else "pending")
                ),
                fallback_exit_criteria=[
                    "Required artifacts must be written and parse successfully.",
                    "Dataset manifest must indicate a real, traceable data source.",
                    "Metrics artifact must contain numeric metrics.",
                ],
                fallback_evidence=[
                    f"artifact_status={artifact_status or 'unavailable'}",
                    f"data_source={source_name}",
                    f"is_real_data={is_real_data}",
                    "missing_artifacts="
                    f"{','.join(normalized_artifact_probe.get('missing', [])) or 'none'}",
                    f"invalid_artifacts={','.join(invalid_artifacts) or 'none'}",
                ],
            ),
        },
        "stage3_systematic_tuning": {
            "implemented": True,
            **_merge_stage_status_entry(
                stage_name="stage3_systematic_tuning",
                orchestrator_stage_status=orchestrator_stage_status,
                fallback_status=(
                    "completed"
                    if stage3_completed
                    else (
                        "in_progress"
                        if current_stage == "stage3_systematic_tuning" or stage2_completed
                        else "pending"
                    )
                ),
                fallback_exit_criteria=[
                    "Hyperparameter search history must be recorded in run_manifest.json.",
                    "Best config must be persisted and comparable against the Stage 2 baseline.",
                    "Baseline comparison evidence must remain machine-readable.",
                ],
                fallback_evidence=[
                    f"run_manifest_ready={run_manifest_ready}",
                    "run_manifest_stage_evidence_ready="
                    f"{artifact_validation_view['run_manifest_stage_evidence_ready']}",
                    f"stage3_missing_evidence={','.join(stage3_missing_evidence) or 'none'}",
                    f"tuning_history_present={bool(stage3_evidence.get('tuning_history'))}",
                    f"best_config_present={bool(stage3_evidence.get('best_config'))}",
                    "baseline_comparison_present="
                    f"{bool(stage3_evidence.get('baseline_comparison'))}",
                ],
            ),
        },
        "stage4_research_exploration": {
            "implemented": True,
            **_merge_stage_status_entry(
                stage_name="stage4_research_exploration",
                orchestrator_stage_status=orchestrator_stage_status,
                fallback_status=(
                    "completed"
                    if stage4_completed
                    else (
                        "in_progress"
                        if current_stage == "stage4_research_exploration" or stage3_completed
                        else "pending"
                    )
                ),
                fallback_exit_criteria=[
                    "Research exploration evidence must be recorded in run_manifest.json.",
                    "Novelty note must state the new insight or negative result clearly.",
                    "Multi-dataset validation evidence must remain machine-readable.",
                ],
                fallback_evidence=[
                    f"run_manifest_ready={run_manifest_ready}",
                    "run_manifest_stage_evidence_ready="
                    f"{artifact_validation_view['run_manifest_stage_evidence_ready']}",
                    f"stage4_missing_evidence={','.join(stage4_missing_evidence) or 'none'}",
                    "exploration_manifest_present="
                    f"{bool(stage4_evidence.get('exploration_manifest'))}",
                    f"novelty_note_present={bool(stage4_evidence.get('novelty_note'))}",
                    "multi_dataset_validation_present="
                    f"{bool(stage4_evidence.get('multi_dataset_validation'))}",
                ],
            ),
        },
        "stage5_component_ablation": {
            "implemented": True,
            **_merge_stage_status_entry(
                stage_name="stage5_component_ablation",
                orchestrator_stage_status=orchestrator_stage_status,
                fallback_status=(
                    "completed"
                    if stage5_completed
                    else (
                        "in_progress"
                        if current_stage == "stage5_component_ablation" or stage4_completed
                        else "pending"
                    )
                ),
                fallback_exit_criteria=[
                    "Ablation evidence must be recorded in run_manifest.json.",
                    "Component comparison must remain machine-readable and fair.",
                    "Controlled fairness checks must be persisted for later review.",
                ],
                fallback_evidence=[
                    f"run_manifest_ready={run_manifest_ready}",
                    "run_manifest_stage_evidence_ready="
                    f"{artifact_validation_view['run_manifest_stage_evidence_ready']}",
                    f"stage5_missing_evidence={','.join(stage5_missing_evidence) or 'none'}",
                    f"ablation_table_present={bool(stage5_evidence.get('ablation_table'))}",
                    "component_comparison_present="
                    f"{bool(stage5_evidence.get('component_comparison'))}",
                    "controlled_fairness_check_present="
                    f"{bool(stage5_evidence.get('controlled_fairness_check'))}",
                ],
            ),
        },
    }

    explicit_current_stage = str(
        normalized_orchestrator_stage_state.get("current_stage", "") or ""
    ).strip()
    if explicit_current_stage not in set(HOST_EXPERIMENT_STAGE_ORDER) | {"completed"}:
        for stage_name in HOST_EXPERIMENT_STAGE_ORDER:
            if stage_status[stage_name]["status"] != "completed":
                explicit_current_stage = stage_name
                break
        else:
            explicit_current_stage = HOST_EXPERIMENT_STAGE_ORDER[-1]
    current_stage = explicit_current_stage

    candidate_next_stage = str(
        normalized_orchestrator_stage_state.get("candidate_next_stage", "") or ""
    ).strip()
    completed_stages = _normalize_completed_stage_list(
        normalized_orchestrator_stage_state.get("completed_stages", [])
    )
    current_stage_status_entry = (
        stage_status.get(current_stage, {})
        if isinstance(stage_status.get(current_stage, {}), dict)
        else {}
    )
    current_stage_exit_ready = bool(
        normalized_orchestrator_stage_state.get("current_stage_exit_ready", False)
    )
    stage_transition_candidate = bool(
        normalized_orchestrator_stage_state.get("stage_transition_candidate", False)
    )
    implementation_review = _extract_implementation_review_summary(
        supervision_state=supervision_state,
        current_stage=current_stage,
        completed_stages=completed_stages,
    )
    feedback_stage_state = dict(normalized_orchestrator_stage_state)
    feedback_stage_state["current_stage"] = current_stage
    feedback_stage_state["stage_status"] = stage_status
    feedback_artifact_probe = deepcopy(normalized_artifact_probe)
    if isinstance(artifact_validation_summary, dict):
        for key in ("ready", "missing", "invalid"):
            if key in artifact_validation_summary:
                feedback_artifact_probe[key] = artifact_validation_summary.get(key)
        if isinstance(artifact_validation_summary.get("details", {}), dict) and artifact_validation_summary.get("details", {}):
            feedback_artifact_probe["details"] = artifact_validation_summary.get("details", {})
    stage_phase_sequence = extract_stage_phase_sequence_summary(
        supervision_state=supervision_state,
        current_stage=current_stage,
        completed_stages=completed_stages,
    )
    current_stage_evidence_map = _parse_stage_evidence_map(
        current_stage_status_entry.get("evidence", [])
        if isinstance(current_stage_status_entry, dict)
        else []
    )
    if "composed_exit_gate_ready" in current_stage_evidence_map:
        current_stage_exit_ready = _parse_bool_text(
            current_stage_evidence_map.get("composed_exit_gate_ready", ""),
            default=current_stage_exit_ready,
        )
    if current_stage != "completed":
        completed_stages = [
            stage_name
            for stage_name in completed_stages
            if stage_name != current_stage
        ]
        if str(current_stage_status_entry.get("status", "") or "").strip() == "completed":
            completed_stages.append(current_stage)
    supervisor_allow_paper_entry = bool(
        normalized_orchestrator_stage_state.get(
            "supervisor_allow_paper_entry",
            supervision_decision.get("allow_paper_entry", False),
        )
    )
    artifact_contract_status = build_artifact_contract_status(
        stage_state=feedback_stage_state,
        artifact_probe=artifact_validation_summary,
        current_stage=current_stage,
        current_stage_status_entry=current_stage_status_entry,
    )
    stage_exit_gates = _build_stage_exit_gates_summary(
        current_stage=current_stage,
        artifact_probe=artifact_validation_summary,
        implementation_review=implementation_review,
        current_stage_status_entry=current_stage_status_entry,
        stage_phase_sequence=stage_phase_sequence,
        current_stage_exit_ready=current_stage_exit_ready,
        stage_transition_candidate=stage_transition_candidate,
        candidate_next_stage=candidate_next_stage,
        supervisor_allow_paper_entry=supervisor_allow_paper_entry,
    )
    host_transition_gate = _build_host_transition_gate_summary(
        current_stage=current_stage,
        normalized_stage_snapshot=normalized_orchestrator_stage_state,
        implementation_review=implementation_review,
        artifact_contract_status=artifact_contract_status,
        stage_phase_sequence=stage_phase_sequence,
        stage_exit_gates=stage_exit_gates,
    )
    current_stage_runtime_config = build_stage_runtime_config(
        current_stage,
        next_stage=candidate_next_stage or None,
        artifact_scope_id=resolved_artifact_scope_id,
    )
    default_progression = build_default_progression_summary(
        current_stage=current_stage,
        candidate_next_stage=candidate_next_stage,
    )
    recommended_next_action = str(
        host_transition_gate.get("next_action", "") or ""
    ).strip()

    if not completed_stages:
        completed_stages = [
            name
            for name in HOST_EXPERIMENT_STAGE_ORDER
            if stage_status[name]["status"] == "completed"
        ]

    snapshot_summary_consistency = _build_snapshot_summary_consistency(
        normalized_stage_snapshot=normalized_orchestrator_stage_state,
        current_stage=current_stage,
        candidate_next_stage=candidate_next_stage,
        current_stage_exit_ready=current_stage_exit_ready,
        stage_transition_candidate=stage_transition_candidate,
        completed_stages=completed_stages,
        stage_status=stage_status,
    )

    return {
        "state_machine_version": str(
            normalized_orchestrator_stage_state.get(
                "state_machine_version", "experiment_stage_machine_v1"
            )
            or "experiment_stage_machine_v1"
        ),
        "state_machine_status": "snapshot_bridge",
        "scope": "single_experiment_validation_run",
        "artifact_scope_id": resolved_artifact_scope_id,
        "current_stage": current_stage,
        "stage_order": list(HOST_EXPERIMENT_STAGE_ORDER),
        "default_stage_sequence": default_progression["default_stage_sequence"],
        "default_terminal_stage": default_progression["default_terminal_stage"],
        "stage_status": stage_status,
        "completed_stages": completed_stages,
        "next_recommended_action": recommended_next_action,
        "candidate_next_stage": candidate_next_stage,
        "current_stage_exit_ready": current_stage_exit_ready,
        "stage_transition_candidate": bool(
            host_transition_gate.get("stage_transition_candidate", False)
        ),
        "default_progression": default_progression,
        "canonical_stage_source": (
            "orchestrator_stage_snapshot"
            if canonical_stage_snapshot_available
            else ""
        ),
        "canonical_stage_snapshot_available": canonical_stage_snapshot_available,
        "snapshot_summary_consistency": snapshot_summary_consistency,
        "artifact_probe": normalized_artifact_probe,
        "current_stage_runtime_config": current_stage_runtime_config,
        "implementation_review": implementation_review,
        "artifact_contract_status": artifact_contract_status,
        "stage_phase_sequence": stage_phase_sequence,
        "stage_exit_gates": stage_exit_gates,
        "host_transition_gate": host_transition_gate,
        "orchestrator_stage_state": normalized_orchestrator_stage_state,
        "supervision_state": supervision_state,
        "supervision_decision": supervision_decision,
    }


def build_host_experiment_state_from_execution_stage(
    execution_stage: Any,
) -> dict[str, Any]:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    artifacts = (
        execution_stage.get("artifacts", {})
        if isinstance(execution_stage.get("artifacts"), dict)
        else {}
    )
    data_source = (
        artifacts.get("data_source", {})
        if isinstance(artifacts.get("data_source"), dict)
        else {}
    )
    return build_host_experiment_state_summary(
        stage_snapshot=_resolve_execution_stage_snapshot(execution_stage),
        artifact_validation_summary=(
            execution_stage.get("artifact_validation", {})
            if isinstance(execution_stage.get("artifact_validation"), dict)
            else {}
        ),
        artifact_probe_summary=summarize_artifact_probe(
            execution_stage.get("artifact_probe", {}),
            include_parsed=True,
            error_limit=None,
        ),
        artifact_scope_id=str(
            execution_stage.get("artifact_scope_id", "") or ""
        ).strip(),
        supervision_state=(
            execution_stage.get("supervision_state", {})
            if isinstance(execution_stage.get("supervision_state"), dict)
            else {}
        ),
        supervision_decision=(
            execution_stage.get("supervision_decision", {})
            if isinstance(execution_stage.get("supervision_decision"), dict)
            else {}
        ),
        data_source=data_source,
        dataset_selection=(
            execution_stage.get("dataset_selection", {})
            if isinstance(execution_stage.get("dataset_selection"), dict)
            else {}
        ),
        artifacts=artifacts,
        execution_status=str(execution_stage.get("status", "unknown") or "unknown"),
        runtime_status=str(
            execution_stage.get("runtime_status", "unknown") or "unknown"
        ),
        artifact_status=str(
            execution_stage.get("artifact_status", "unavailable") or "unavailable"
        ),
        metric_status=str(
            execution_stage.get("metric_status", "unavailable") or "unavailable"
        ),
    )
