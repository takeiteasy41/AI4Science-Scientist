from __future__ import annotations

import json
from typing import Any

from core.experiment_control_contracts import normalize_paper_entry_policy
from core.experiment_stage_contracts import build_state_controller_stage_contract_text
from core.state_evidence import (
    build_state_evidence,
    build_state_controller_evidence_summary_text,
)


def build_state_controller_payload(
    *,
    intent: Any,
    stage_state: Any,
    artifact_probe: Any,
    dataset_policy: Any,
    latest_message: Any,
    latest_errors: Any,
    paper_entry_policy: Any = "stage5_only",
    experiment_state_summary: Any = None,
    state_evidence: Any = None,
) -> dict[str, Any]:
    normalized_stage_state = stage_state if isinstance(stage_state, dict) else {}
    normalized_artifact_probe = artifact_probe if isinstance(artifact_probe, dict) else {}
    normalized_experiment_state_summary = (
        experiment_state_summary if isinstance(experiment_state_summary, dict) else {}
    )
    normalized_latest_errors = _normalize_latest_errors(latest_errors)
    derived_state_evidence = (
        state_evidence
        if isinstance(state_evidence, dict)
        else build_state_evidence(
            stage_state=normalized_stage_state,
            artifact_probe=normalized_artifact_probe,
            latest_errors=normalized_latest_errors,
            experiment_state_summary=normalized_experiment_state_summary,
        )
    )
    return {
        "intent": str(intent or "").strip(),
        "stage_state": normalized_stage_state,
        "artifact_probe": normalized_artifact_probe,
        "dataset_policy": str(dataset_policy or "").strip(),
        "paper_entry_policy": normalize_paper_entry_policy(paper_entry_policy),
        "latest_message_excerpt": str(latest_message or "")[:1200],
        "latest_errors": normalized_latest_errors,
        "experiment_state_summary": normalized_experiment_state_summary,
        "state_evidence": derived_state_evidence,
        "stage_consistency": (
            derived_state_evidence.get("stage_consistency", {})
            if isinstance(derived_state_evidence.get("stage_consistency", {}), dict)
            else {}
        ),
        "key_evidence_summary": (
            derived_state_evidence.get("key_evidence_summary", [])
            if isinstance(derived_state_evidence.get("key_evidence_summary", []), list)
            else []
        ),
    }


def normalize_state_controller_payload(payload: Any) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    return build_state_controller_payload(
        intent=payload.get("intent"),
        stage_state=payload.get("stage_state"),
        artifact_probe=payload.get("artifact_probe"),
        dataset_policy=payload.get("dataset_policy"),
        latest_message=payload.get("latest_message_excerpt", ""),
        latest_errors=payload.get("latest_errors", []),
        paper_entry_policy=payload.get("paper_entry_policy", "stage5_only"),
        experiment_state_summary=payload.get("experiment_state_summary"),
        state_evidence=payload.get("state_evidence"),
    )


def build_state_controller_prompt_payload(payload: Any) -> dict[str, Any]:
    normalized_payload = normalize_state_controller_payload(payload)
    return _prune_empty(
        {
            "intent": str(normalized_payload.get("intent", "") or "").strip(),
            "dataset_policy": str(
                normalized_payload.get("dataset_policy", "") or ""
            ).strip(),
            "paper_entry_policy": str(
                normalized_payload.get("paper_entry_policy", "stage5_only")
                or "stage5_only"
            ).strip(),
            "latest_message_excerpt": str(
                normalized_payload.get("latest_message_excerpt", "") or ""
            ).strip()[:400],
            "latest_errors": _normalize_text_list(
                normalized_payload.get("latest_errors", []),
                limit=3,
                item_chars=180,
            ),
            "stage_brief": _build_state_controller_prompt_stage_brief(
                normalized_payload
            ),
            "artifact_brief": _build_state_controller_prompt_artifact_brief(
                normalized_payload
            ),
            "host_summary_brief": _build_state_controller_prompt_host_summary_brief(
                normalized_payload
            ),
            "state_evidence_brief": _build_state_controller_prompt_state_evidence_brief(
                normalized_payload
            ),
        }
    )


def build_state_controller_prompt_context(payload: Any) -> dict[str, str]:
    normalized_payload = normalize_state_controller_payload(payload)
    stage_state = normalized_payload.get("stage_state", {})
    state_evidence = (
        normalized_payload.get("state_evidence", {})
        if isinstance(normalized_payload.get("state_evidence", {}), dict)
        else {}
    )
    current_stage = str(
        stage_state.get("current_stage", "stage1_basic_validation")
        or "stage1_basic_validation"
    ).strip()
    return {
        "current_stage": current_stage,
        "stage_contract_text": build_state_controller_stage_contract_text(
            current_stage
        ),
        "state_evidence_summary_text": build_state_controller_evidence_summary_text(
            state_evidence
        ),
        "follow_up_specialization_text": _build_follow_up_specialization_text(
            state_evidence
        ),
    }


def build_state_controller_prompt_payload_size_summary(payload: Any) -> dict[str, Any]:
    prompt_payload = build_state_controller_prompt_payload(payload)
    section_chars = {
        "intent": len(_serialize_size_json(prompt_payload.get("intent", ""))),
        "dataset_policy": len(
            _serialize_size_json(prompt_payload.get("dataset_policy", ""))
        ),
        "paper_entry_policy": len(
            _serialize_size_json(prompt_payload.get("paper_entry_policy", ""))
        ),
        "latest_message_excerpt": len(
            _serialize_size_json(prompt_payload.get("latest_message_excerpt", ""))
        ),
        "latest_errors": len(
            _serialize_size_json(prompt_payload.get("latest_errors", []))
        ),
        "stage_brief": len(
            _serialize_size_json(prompt_payload.get("stage_brief", {}))
        ),
        "artifact_brief": len(
            _serialize_size_json(prompt_payload.get("artifact_brief", {}))
        ),
        "host_summary_brief": len(
            _serialize_size_json(prompt_payload.get("host_summary_brief", {}))
        ),
        "state_evidence_brief": len(
            _serialize_size_json(prompt_payload.get("state_evidence_brief", {}))
        ),
    }
    return {
        "serializer": "json_compact_sorted_chars",
        "section_chars": section_chars,
        "payload_json_chars": len(_serialize_size_json(prompt_payload)),
    }


def build_state_controller_payload_size_summary(payload: Any) -> dict[str, Any]:
    normalized_payload = normalize_state_controller_payload(payload)
    section_chars = {
        "intent": len(_serialize_size_json(normalized_payload.get("intent", ""))),
        "stage_state": len(
            _serialize_size_json(normalized_payload.get("stage_state", {}))
        ),
        "artifact_probe": len(
            _serialize_size_json(normalized_payload.get("artifact_probe", {}))
        ),
        "dataset_policy": len(
            _serialize_size_json(normalized_payload.get("dataset_policy", ""))
        ),
        "paper_entry_policy": len(
            _serialize_size_json(
                normalized_payload.get("paper_entry_policy", "stage5_only")
            )
        ),
        "latest_message_excerpt": len(
            _serialize_size_json(
                normalized_payload.get("latest_message_excerpt", "")
            )
        ),
        "latest_errors": len(
            _serialize_size_json(normalized_payload.get("latest_errors", []))
        ),
        "experiment_state_summary": len(
            _serialize_size_json(
                normalized_payload.get("experiment_state_summary", {})
            )
        ),
        "state_evidence": len(
            _serialize_size_json(normalized_payload.get("state_evidence", {}))
        ),
        "stage_consistency": len(
            _serialize_size_json(normalized_payload.get("stage_consistency", {}))
        ),
        "key_evidence_summary": len(
            _serialize_size_json(normalized_payload.get("key_evidence_summary", []))
        ),
    }
    return {
        "serializer": "json_compact_sorted_chars",
        "section_chars": section_chars,
        "payload_json_chars": len(_serialize_size_json(normalized_payload)),
    }


def _build_state_controller_prompt_stage_brief(
    normalized_payload: dict[str, Any],
) -> dict[str, Any]:
    stage_state = (
        normalized_payload.get("stage_state", {})
        if isinstance(normalized_payload.get("stage_state", {}), dict)
        else {}
    )
    state_evidence = (
        normalized_payload.get("state_evidence", {})
        if isinstance(normalized_payload.get("state_evidence", {}), dict)
        else {}
    )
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
    return _prune_empty(
        {
            "current_stage": current_stage,
            "current_stage_status": str(
                current_stage_status.get("status", "")
                or state_evidence.get("current_stage_status", "")
                or ""
            ).strip(),
            "current_stage_exit_ready": bool(
                stage_state.get(
                    "current_stage_exit_ready",
                    state_evidence.get("current_stage_exit_ready", False),
                )
            ),
            "candidate_next_stage": str(
                stage_state.get("candidate_next_stage", "")
                or state_evidence.get("candidate_next_stage", "")
                or ""
            ).strip(),
            "next_action": str(
                stage_state.get("next_action", "")
                or state_evidence.get("next_action", "")
                or ""
            ).strip(),
            "stage_transition_candidate": bool(
                stage_state.get("stage_transition_candidate", False)
            ),
            "completed_stages": _normalize_text_list(
                stage_state.get("completed_stages", []),
                limit=5,
                item_chars=64,
            ),
            "current_stage_evidence": _normalize_text_list(
                current_stage_status.get("evidence", []),
                limit=6,
                item_chars=160,
            ),
        }
    )


def _build_state_controller_prompt_artifact_brief(
    normalized_payload: dict[str, Any],
) -> dict[str, Any]:
    artifact_probe = (
        normalized_payload.get("artifact_probe", {})
        if isinstance(normalized_payload.get("artifact_probe", {}), dict)
        else {}
    )
    details = (
        artifact_probe.get("details", {})
        if isinstance(artifact_probe.get("details", {}), dict)
        else {}
    )
    artifact_keys = (
        "metrics_json",
        "dataset_manifest_json",
        "run_manifest_json",
        "report_md",
    )
    artifacts: dict[str, Any] = {}
    for artifact_key in artifact_keys:
        entry = details.get(artifact_key, {})
        if not isinstance(entry, dict):
            continue
        artifacts[artifact_key] = _prune_empty(
            {
                "present": bool(entry.get("present", False)),
                "ready": bool(entry.get("ready", False)),
                "path_present": bool(str(entry.get("path", "") or "").strip()),
            }
        )
    return _prune_empty(
        {
            "probe_ready": bool(artifact_probe.get("ready", False)),
            "missing": _normalize_text_list(
                artifact_probe.get("missing", []),
                limit=6,
                item_chars=80,
            ),
            "invalid": _normalize_text_list(
                artifact_probe.get("invalid", []),
                limit=6,
                item_chars=80,
            ),
            "artifacts": artifacts,
        }
    )


def _build_state_controller_prompt_host_summary_brief(
    normalized_payload: dict[str, Any],
) -> dict[str, Any]:
    summary = (
        normalized_payload.get("experiment_state_summary", {})
        if isinstance(normalized_payload.get("experiment_state_summary", {}), dict)
        else {}
    )
    supervision_state = (
        summary.get("supervision_state", {})
        if isinstance(summary.get("supervision_state", {}), dict)
        else {}
    )
    host_transition_gate = (
        summary.get("host_transition_gate", {})
        if isinstance(summary.get("host_transition_gate", {}), dict)
        else {}
    )
    return _prune_empty(
        {
            "current_stage_exit_ready": bool(
                summary.get("current_stage_exit_ready", False)
            ),
            "next_recommended_action": str(
                summary.get("next_recommended_action", "") or ""
            ).strip(),
            "stage_transition_candidate": bool(
                summary.get("stage_transition_candidate", False)
            ),
            "completed_stages": _normalize_text_list(
                summary.get("completed_stages", []),
                limit=5,
                item_chars=64,
            ),
            "host_transition_gate": _prune_empty(
                {
                    "gate_status": str(
                        host_transition_gate.get("gate_status", "") or ""
                    ).strip(),
                    "route_reason": str(
                        host_transition_gate.get("route_reason", "") or ""
                    ).strip(),
                    "stage_transition_candidate": bool(
                        host_transition_gate.get("stage_transition_candidate", False)
                    ),
                    "next_action": str(
                        host_transition_gate.get("next_action", "") or ""
                    ).strip(),
                }
            ),
            "supervision_state": _prune_empty(
                {
                    "current_phase": str(
                        supervision_state.get("current_phase", "") or ""
                    ).strip(),
                    "current_phase_stage": str(
                        supervision_state.get("current_phase_stage", "") or ""
                    ).strip(),
                    "phase_reason": str(
                        supervision_state.get("phase_reason", "") or ""
                    ).strip()[:180],
                    "current_round": int(
                        supervision_state.get("current_round", 0) or 0
                    ),
                    "sent_actions": int(
                        supervision_state.get("sent_actions", 0) or 0
                    ),
                }
            ),
        }
    )


def _build_state_controller_prompt_state_evidence_brief(
    normalized_payload: dict[str, Any],
) -> dict[str, Any]:
    state_evidence = (
        normalized_payload.get("state_evidence", {})
        if isinstance(normalized_payload.get("state_evidence", {}), dict)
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
    findings_verdict = str(
        implementation_review.get(
            "findings_verdict",
            implementation_review.get("verdict", ""),
        )
        or ""
    ).strip()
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
    host_transition_gate = (
        state_evidence.get("host_transition_gate", {})
        if isinstance(state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    return _prune_empty(
        {
            "stage_consistency": _prune_empty(
                {
                    "consistency_status": str(
                        stage_consistency.get("consistency_status", "") or ""
                    ).strip(),
                    "canonical_stage_source": str(
                        stage_consistency.get("canonical_stage_source", "") or ""
                    ).strip(),
                    "host_summary_available": bool(
                        stage_consistency.get("host_summary_available", False)
                    ),
                    "host_next_recommended_action": str(
                        stage_consistency.get("host_next_recommended_action", "")
                        or ""
                    ).strip(),
                    "mismatches": _normalize_text_list(
                        stage_consistency.get("mismatches", []),
                        limit=3,
                        item_chars=120,
                    ),
                }
            ),
            "follow_up_context": _prune_empty(
                {
                    "requested_stage": str(
                        follow_up_context.get("requested_stage", "") or ""
                    ).strip(),
                    "follow_up_intent": str(
                        follow_up_context.get("follow_up_intent", "") or ""
                    ).strip(),
                    "state_aware_route": str(
                        follow_up_context.get("state_aware_route", "") or ""
                    ).strip(),
                    "recommended_next_action": str(
                        follow_up_context.get("recommended_next_action", "") or ""
                    ).strip(),
                }
            ),
            "host_transition_gate": _prune_empty(
                {
                    "gate_status": str(
                        host_transition_gate.get("gate_status", "") or ""
                    ).strip(),
                    "route_reason": str(
                        host_transition_gate.get("route_reason", "") or ""
                    ).strip(),
                    "stage_transition_candidate": bool(
                        host_transition_gate.get("stage_transition_candidate", False)
                    ),
                    "missing_required_phase_records": _normalize_text_list(
                        host_transition_gate.get(
                            "missing_required_phase_records",
                            [],
                        ),
                        limit=4,
                        item_chars=48,
                    ),
                }
            ),
            "implementation_review": _prune_empty(
                {
                    "findings_verdict": findings_verdict,
                    "verdict": findings_verdict,
                    "gate_status": str(
                        implementation_review.get("gate_status", "") or ""
                    ).strip(),
                    "summary": str(
                        implementation_review.get("summary", "") or ""
                    ).strip()[:220],
                    "review_attempt": int(
                        implementation_review.get("review_attempt", 0) or 0
                    ),
                    "max_rounds": int(
                        implementation_review.get("max_rounds", 0) or 0
                    ),
                    "round_limit_reached": bool(
                        implementation_review.get("round_limit_reached", False)
                    ),
                }
            ),
            "stage_phase_status": _prune_empty(
                {
                    "tracked_stage": str(
                        stage_phase_sequence.get("tracked_stage", "") or ""
                    ).strip(),
                    "recorded_sequence": _normalize_text_list(
                        stage_phase_sequence.get("recorded_sequence", []),
                        limit=6,
                        item_chars=48,
                    ),
                    "missing_required_phase_records": _normalize_text_list(
                        stage_phase_sequence.get(
                            "missing_required_phase_records",
                            [],
                        ),
                        limit=4,
                        item_chars=48,
                    ),
                    "sequence_ready": bool(
                        stage_phase_sequence.get("sequence_ready", False)
                    ),
                }
            ),
            "stage_exit_gates": [
                _prune_empty(
                    {
                        "gate": str(item.get("gate", "") or "").strip(),
                        "status": str(item.get("status", "") or "").strip(),
                    }
                )
                for item in stage_exit_gates[:6]
                if isinstance(item, dict)
            ],
            "key_evidence_summary": _normalize_text_list(
                state_evidence.get("key_evidence_summary", []),
                limit=6,
                item_chars=160,
            ),
            "risk_flags": _normalize_text_list(
                state_evidence.get("risk_flags", []),
                limit=6,
                item_chars=80,
            ),
        }
    )


def _normalize_latest_errors(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    return normalized[-3:]


def _build_follow_up_specialization_text(state_evidence: dict[str, Any]) -> str:
    if not isinstance(state_evidence, dict):
        return "- No follow-up specialization available."
    follow_up_context = (
        state_evidence.get("follow_up_context", {})
        if isinstance(state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    host_transition_gate = (
        state_evidence.get("host_transition_gate", {})
        if isinstance(state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    if not follow_up_context:
        return "- No follow-up specialization available."
    text = (
        "- requested_stage="
        f"{follow_up_context.get('requested_stage', '') or 'none'}; "
        "follow_up_intent="
        f"{follow_up_context.get('follow_up_intent', '') or 'none'}; "
        "state_aware_route="
        f"{follow_up_context.get('state_aware_route', '') or 'none'}; "
        "recommended_next_action="
        f"{follow_up_context.get('recommended_next_action', '') or 'none'}"
    )
    route_reason = str(host_transition_gate.get("route_reason", "") or "").strip()
    if route_reason:
        text += f"; host_transition_route_reason={route_reason}"
    return text


def _serialize_size_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        return json.dumps(str(value or ""), ensure_ascii=False, sort_keys=True)


def _normalize_text_list(
    value: Any,
    *,
    limit: int | None = None,
    item_chars: int | None = None,
) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        rendered = str(item or "").strip()
        if not rendered:
            continue
        if item_chars is not None:
            rendered = rendered[:item_chars]
        normalized.append(rendered)
    if limit is not None:
        return normalized[:limit]
    return normalized


def _prune_empty(value: Any) -> Any:
    if isinstance(value, dict):
        compact: dict[str, Any] = {}
        for key, child in value.items():
            pruned_child = _prune_empty(child)
            if pruned_child in ("", [], {}, None):
                continue
            compact[str(key)] = pruned_child
        return compact
    if isinstance(value, list):
        compact_list = []
        for child in value:
            pruned_child = _prune_empty(child)
            if pruned_child in ("", [], {}, None):
                continue
            compact_list.append(pruned_child)
        return compact_list
    return value
