from __future__ import annotations

from typing import Any

from core.artifact_validation_view import build_artifact_validation_view
from core.experiment_schema import normalize_paper_gate_verdict_payload
from core.experiment_state_summary import (
    extract_canonical_stage_snapshot,
    resolve_snapshot_only_stage_view,
)
from core.experiment_state_machine import (
    resolve_review_findings_verdict,
    resolve_review_gate_status,
)
from core.settings import ExperimentConfig
from core.stage_progression_policy import get_default_terminal_stage


def resolve_paper_gate_mode() -> str:
    raw_mode = str(
        getattr(ExperimentConfig, "PAPER_GATE_MODE", "strict") or "strict"
    ).strip().lower()
    if raw_mode in {"loose", "relaxed", "permissive"}:
        return "loose"
    return "strict"


def _normalize_metric_status(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized == "validated":
        return "valid"
    return normalized or "unavailable"


def derive_artifact_status(*, artifact_validation: Any) -> str:
    artifact_view = build_artifact_validation_view(
        artifact_validation=artifact_validation
    )
    if artifact_view["schema_valid"]:
        return "schema_valid"
    if artifact_view["files_present"]:
        return "invalid"
    return "unavailable"


def derive_metric_status(*, execution_stage: Any, artifact_validation: Any) -> str:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    artifact_view = build_artifact_validation_view(
        artifact_validation=artifact_validation
    )
    if artifact_view["has_numeric_metrics"]:
        return "valid"
    if artifact_view["metrics_info"].get("present"):
        return "invalid"
    if execution_stage.get("metrics"):
        return "message_only"
    return "unavailable"


def assess_execution_readiness(
    *,
    execution_stage: Any,
    artifact_validation: Any,
) -> dict[str, Any]:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    artifact_validation = artifact_validation if isinstance(artifact_validation, dict) else {}

    artifact_status = derive_artifact_status(artifact_validation=artifact_validation)
    metric_status = derive_metric_status(
        execution_stage=execution_stage,
        artifact_validation=artifact_validation,
    )
    original_runtime_status = str(
        execution_stage.get("runtime_status", "unknown") or "unknown"
    )
    runtime_status = original_runtime_status
    if runtime_status == "completed" and not (
        artifact_status == "schema_valid" and metric_status == "valid"
    ):
        runtime_status = "incomplete"

    analysis_ready = bool(
        runtime_status == "completed"
        and artifact_status == "schema_valid"
        and metric_status == "valid"
    )

    if runtime_status == "completed":
        status = "completed"
    elif original_runtime_status == "completed" and not analysis_ready:
        status = "failed_validation"
    elif runtime_status == "unknown":
        status = "failed"
    elif runtime_status == "stuck":
        status = "failed"
    elif runtime_status in {"error", "failed"}:
        status = "failed"
    elif runtime_status in {"skipped", "incomplete"}:
        status = runtime_status
    else:
        status = str(execution_stage.get("status", "unknown") or "unknown")

    return {
        "artifact_status": artifact_status,
        "metric_status": metric_status,
        "runtime_status": runtime_status,
        "status": status,
        "analysis_ready": analysis_ready,
        "original_runtime_status": original_runtime_status,
    }


def assess_paper_readiness(
    *,
    execution_stage: Any,
    analysis_stage: Any,
    stage_snapshot: Any,
    experiment_state_summary: Any,
    supervision_decision: Any,
) -> dict[str, Any]:
    execution_stage = execution_stage if isinstance(execution_stage, dict) else {}
    analysis_stage = analysis_stage if isinstance(analysis_stage, dict) else {}
    normalized_stage_snapshot = extract_canonical_stage_snapshot(stage_snapshot)
    experiment_state_summary = (
        experiment_state_summary
        if isinstance(experiment_state_summary, dict)
        else {}
    )
    supervision_decision = (
        supervision_decision if isinstance(supervision_decision, dict) else {}
    )

    runtime_status = str(execution_stage.get("runtime_status", "unknown") or "unknown")
    artifact_status = str(
        execution_stage.get("artifact_status", "unavailable") or "unavailable"
    )
    metric_status = _normalize_metric_status(
        execution_stage.get("metric_status", "unavailable") or "unavailable"
    )
    analysis_status = str(analysis_stage.get("status", "unknown") or "unknown")

    gate_stage_view = resolve_snapshot_only_stage_view(
        stage_snapshot=normalized_stage_snapshot,
        experiment_state_summary=experiment_state_summary,
    )
    stage_completion_source = str(
        gate_stage_view.get("source", "snapshot_unavailable") or "snapshot_unavailable"
    )
    current_stage = str(gate_stage_view.get("current_stage", "") or "unknown")
    stage2_completed = bool(gate_stage_view.get("stage2_completed", False))
    default_terminal_stage = str(
        gate_stage_view.get("default_terminal_stage", "")
        or experiment_state_summary.get("default_terminal_stage", "")
        or get_default_terminal_stage()
    ).strip() or get_default_terminal_stage()
    default_terminal_stage_completed = bool(
        gate_stage_view.get("default_terminal_stage_completed", False)
    )

    supervisor_allow = supervision_decision.get("allow_paper_entry")
    supervisor_explicit = (
        isinstance(supervision_decision, dict)
        and "allow_paper_entry" in supervision_decision
    )
    consistency = (
        experiment_state_summary.get("snapshot_summary_consistency", {})
        if isinstance(
            experiment_state_summary.get("snapshot_summary_consistency", {}), dict
        )
        else {}
    )
    consistency_warnings = (
        consistency.get("mismatches", [])
        if isinstance(consistency.get("mismatches", []), list)
        else []
    )
    objective_assessment = (
        analysis_stage.get("objective_assessment", {})
        if isinstance(analysis_stage.get("objective_assessment", {}), dict)
        else {}
    )
    objective_blockers = (
        objective_assessment.get("blocking_issues", [])
        if isinstance(objective_assessment.get("blocking_issues", []), list)
        else []
    )
    implementation_review = (
        experiment_state_summary.get("implementation_review", {})
        if isinstance(experiment_state_summary.get("implementation_review", {}), dict)
        else {}
    )
    implementation_review_verdict = resolve_review_findings_verdict(
        implementation_review
    )
    implementation_review_gate_status = resolve_review_gate_status(
        implementation_review
    )
    implementation_review_round_limit_reached = bool(
        implementation_review.get("round_limit_reached", False)
    )
    paper_gate_mode = resolve_paper_gate_mode()

    blockers: list[str] = []
    ignored_blockers: list[str] = []
    if runtime_status != "completed":
        blockers.append(f"runtime_not_completed:{runtime_status}")
    if artifact_status != "schema_valid":
        blockers.append(f"artifact_status_not_schema_valid:{artifact_status}")
    if metric_status != "valid":
        blockers.append(f"metric_status_not_valid:{metric_status}")
    if analysis_status != "completed":
        blockers.append(f"analysis_stage_not_completed:{analysis_status}")
    if not bool(gate_stage_view.get("snapshot_available", False)):
        blockers.append("canonical_stage_snapshot_unavailable")
    if not stage2_completed:
        blockers.append("stage2_real_dataset_validation_not_completed")
    if not default_terminal_stage_completed:
        blockers.append(
            f"required_paper_entry_stage_not_completed:{default_terminal_stage}"
        )
    if implementation_review_gate_status == "blocked":
        blocker_suffix = (
            ":round_limit_reached" if implementation_review_round_limit_reached else ""
        )
        blockers.append(
            "implementation_review_gate_blocked:"
            f"{implementation_review_gate_status}:"
            f"{implementation_review_verdict or 'unknown'}{blocker_suffix}"
        )
    if supervisor_explicit and not bool(supervisor_allow):
        supervisor_blocker = "supervisor_has_not_allowed_paper_entry"
        if paper_gate_mode == "loose":
            ignored_blockers.append(supervisor_blocker)
        else:
            blockers.append(supervisor_blocker)
    if paper_gate_mode == "loose":
        relaxed_prefixes = (
            "analysis_stage_not_completed:",
            "required_paper_entry_stage_not_completed:",
            "implementation_review_gate_blocked:",
        )
        retained_blockers: list[str] = []
        for blocker in blockers:
            if str(blocker).startswith(relaxed_prefixes):
                ignored_blockers.append(str(blocker))
                continue
            retained_blockers.append(str(blocker))
        blockers = retained_blockers
    blockers.extend(str(item) for item in objective_blockers if str(item).strip())
    blockers = list(dict.fromkeys(blockers))
    ignored_blockers = list(dict.fromkeys(ignored_blockers))

    return normalize_paper_gate_verdict_payload(
        {
            "ready": len(blockers) == 0,
            "blocking_issues": blockers,
            "ignored_blocking_issues": ignored_blockers,
            "runtime_status": runtime_status,
            "artifact_status": artifact_status,
            "metric_status": metric_status,
            "analysis_status": analysis_status,
            "paper_gate_mode": paper_gate_mode,
            "stage2_completed": stage2_completed,
            "default_terminal_stage": default_terminal_stage,
            "default_terminal_stage_completed": default_terminal_stage_completed,
            "stage_snapshot_available": bool(
                gate_stage_view.get("snapshot_available", False)
            ),
            "supervisor_allow_paper_entry": (
                bool(supervisor_allow) if supervisor_explicit else None
            ),
            "current_stage": current_stage,
            "stage_completion_source": stage_completion_source,
            "summary_stage_hint": {
                "available": bool(gate_stage_view.get("host_summary_available", False)),
                "current_stage": str(
                    gate_stage_view.get("summary_hint_current_stage", "") or ""
                ).strip(),
                "candidate_next_stage": str(
                    gate_stage_view.get("summary_hint_candidate_next_stage", "")
                    or ""
                ).strip(),
                "stage2_completed": bool(
                    gate_stage_view.get("summary_hint_stage2_completed", False)
                ),
                "default_terminal_stage": str(
                    gate_stage_view.get("summary_hint_default_terminal_stage", "")
                    or ""
                ).strip(),
                "default_terminal_stage_completed": bool(
                    gate_stage_view.get(
                        "summary_hint_default_terminal_stage_completed", False
                    )
                ),
            },
            "state_consistency_warnings": [
                str(item) for item in consistency_warnings if str(item).strip()
            ],
        }
    )
