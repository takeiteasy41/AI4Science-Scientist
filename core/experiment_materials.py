from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.codex_run_layout import (
    build_codex_shared_final_closure_path,
    build_codex_shared_experiment_materials_handoff_path,
    build_codex_stage_record_path,
    build_codex_stages_root_dir,
)
from core.experiment_artifact_contracts import build_canonical_artifact_paths
from core.experiment_manifest_contracts import (
    EVIDENCE_ROW_PROMOTION_STATUS_VALUES,
    EVIDENCE_ROW_RECOMMENDED_USAGE_VALUES,
    HOST_CLAIMABILITY_TIER_VALUES,
)
from core.experiment_stage_contracts import EXPERIMENT_STAGE_ORDER
from core.experiment_final_closure import (
    _build_parameter_summary,
    _build_stage_bundle,
    _collect_entrypoint_entries,
    _extract_markdown_section,
    _select_key_metrics,
)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _stage_names() -> list[str]:
    return [stage for stage in EXPERIMENT_STAGE_ORDER if stage != "completed"]


_HOST_FINAL_EVIDENCE_ROW_SUMMARY_FIELDS = (
    "row_id",
    "row_type",
    "protocol_id",
    "source_stage",
    "source_artifact",
    "dataset_id",
    "metric_name",
    "metric_value",
    "target_count",
    "seed_scope",
    "uncertainty",
    "comparison_group_id",
    "baseline_id",
    "variant_id",
    "fairness_note",
    "name",
    "value",
    "limitation",
    "paper_role_hint",
    "host_claimability_tier",
    "recommended_usage",
    "promotion_status",
    "retain_for_diagnostics",
)

_PROMOTED_EVIDENCE_ROW_STATUSES = {
    "validated_diagnostic",
    "validated_appendix",
    "validated_main_candidate",
}


def _count_labeled_values(
    items: list[dict[str, Any]],
    *,
    field_name: str,
    allowed_values: tuple[str, ...],
) -> dict[str, int]:
    counts = {value: 0 for value in allowed_values}
    for item in items:
        if not isinstance(item, dict):
            continue
        value = _normalize_text(item.get(field_name, ""))
        if not value:
            continue
        counts[value] = counts.get(value, 0) + 1
    return counts


def _row_locator(*, stage_name: str, row_id: str) -> str:
    normalized_stage = _normalize_text(stage_name)
    normalized_row_id = _normalize_text(row_id)
    if normalized_stage and normalized_row_id:
        return f"{normalized_stage}:{normalized_row_id}"
    return normalized_row_id or normalized_stage


def _summarize_host_final_evidence_row(
    row: Any,
    *,
    fallback_stage_name: str,
    fallback_row_index: int,
) -> dict[str, Any]:
    payload = row if isinstance(row, dict) else {}
    if not payload:
        return {}

    source_stage = _normalize_text(
        payload.get("source_stage", "") or fallback_stage_name
    )
    row_id = _normalize_text(payload.get("row_id", "")) or f"row_{fallback_row_index + 1}"
    summary: dict[str, Any] = {
        "row_locator": _row_locator(stage_name=source_stage, row_id=row_id),
        "row_id": row_id,
        "source_stage": source_stage,
    }
    for field_name in _HOST_FINAL_EVIDENCE_ROW_SUMMARY_FIELDS:
        value = payload.get(field_name)
        if value is None:
            continue
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                continue
            summary[field_name] = normalized
            continue
        summary[field_name] = value
    if "row_type" not in summary:
        summary["row_type"] = _normalize_text(payload.get("row_type", ""))
    return summary


def _build_stage_host_final_evidence_rows_summary(
    *,
    stage_name: str,
    artifact_validation: Any,
) -> dict[str, Any]:
    artifact_validation = artifact_validation if isinstance(artifact_validation, dict) else {}
    details = (
        artifact_validation.get("details", {})
        if isinstance(artifact_validation.get("details", {}), dict)
        else {}
    )
    evidence_rows_json = (
        details.get("evidence_rows_json", {})
        if isinstance(details.get("evidence_rows_json", {}), dict)
        else {}
    )
    if not evidence_rows_json:
        return {}

    rows_payload = (
        evidence_rows_json.get("evidence_rows", [])
        if isinstance(evidence_rows_json.get("evidence_rows", []), list)
        else []
    )
    summarized_rows = [
        _summarize_host_final_evidence_row(
            row,
            fallback_stage_name=stage_name,
            fallback_row_index=row_index,
        )
        for row_index, row in enumerate(rows_payload)
        if isinstance(row, dict)
    ]
    summarized_rows = [row for row in summarized_rows if row]
    if not summarized_rows and not bool(evidence_rows_json.get("present", False)):
        return {}

    promoted_rows = [
        row
        for row in summarized_rows
        if _normalize_text(row.get("promotion_status", "")) in _PROMOTED_EVIDENCE_ROW_STATUSES
    ]
    rejected_rows = [
        row
        for row in summarized_rows
        if _normalize_text(row.get("promotion_status", "")) == "rejected_for_claim"
    ]
    return {
        "schema_version": "host_final_evidence_rows_summary_v1",
        "source": "host_artifact_validation_summary",
        "stage_name": _normalize_text(stage_name),
        "present": bool(evidence_rows_json.get("present", False)),
        "ready": bool(evidence_rows_json.get("ready", False)),
        "promotion_ready": bool(evidence_rows_json.get("promotion_ready", False)),
        "required_row_types": list(evidence_rows_json.get("required_row_types", []))
        if isinstance(evidence_rows_json.get("required_row_types", []), list)
        else [],
        "missing_row_types": list(evidence_rows_json.get("missing_row_types", []))
        if isinstance(evidence_rows_json.get("missing_row_types", []), list)
        else [],
        "promotion_blockers": list(evidence_rows_json.get("promotion_blockers", []))
        if isinstance(evidence_rows_json.get("promotion_blockers", []), list)
        else [],
        "row_ids": [row.get("row_locator", "") for row in summarized_rows if row.get("row_locator", "")],
        "row_count": len(summarized_rows),
        "promoted_row_count": len(promoted_rows),
        "rejected_row_count": len(rejected_rows),
        "host_claimability_tier_counts": _count_labeled_values(
            summarized_rows,
            field_name="host_claimability_tier",
            allowed_values=HOST_CLAIMABILITY_TIER_VALUES,
        ),
        "recommended_usage_counts": _count_labeled_values(
            summarized_rows,
            field_name="recommended_usage",
            allowed_values=EVIDENCE_ROW_RECOMMENDED_USAGE_VALUES,
        ),
        "promotion_status_counts": _count_labeled_values(
            summarized_rows,
            field_name="promotion_status",
            allowed_values=EVIDENCE_ROW_PROMOTION_STATUS_VALUES,
        ),
        "rows": summarized_rows,
    }


def _aggregate_host_final_evidence_rows_summary(
    stage_records: list[dict[str, Any]],
) -> dict[str, Any]:
    stage_summaries: list[dict[str, Any]] = []
    aggregated_rows: list[dict[str, Any]] = []
    for record in stage_records:
        if not isinstance(record, dict):
            continue
        summary = (
            record.get("host_final_evidence_rows_summary", {})
            if isinstance(record.get("host_final_evidence_rows_summary", {}), dict)
            else {}
        )
        if not summary:
            continue
        stage_summaries.append(summary)
        rows = summary.get("rows", []) if isinstance(summary.get("rows", []), list) else []
        aggregated_rows.extend([row for row in rows if isinstance(row, dict)])

    if not stage_summaries:
        return {}

    promoted_row_ids = [
        row.get("row_locator", "")
        for row in aggregated_rows
        if _normalize_text(row.get("promotion_status", "")) in _PROMOTED_EVIDENCE_ROW_STATUSES
        and _normalize_text(row.get("row_locator", ""))
    ]
    rejected_row_ids = [
        row.get("row_locator", "")
        for row in aggregated_rows
        if _normalize_text(row.get("promotion_status", "")) == "rejected_for_claim"
        and _normalize_text(row.get("row_locator", ""))
    ]
    return {
        "schema_version": "host_final_evidence_rows_summary_v1",
        "source": "host_terminal_completed_packaging",
        "stages_with_rows": [
            _normalize_text(item.get("stage_name", ""))
            for item in stage_summaries
            if _normalize_text(item.get("stage_name", ""))
        ],
        "stage_summaries": stage_summaries,
        "row_count": len(aggregated_rows),
        "promoted_row_count": len(promoted_row_ids),
        "rejected_row_count": len(rejected_row_ids),
        "promoted_row_ids": promoted_row_ids,
        "rejected_row_ids": rejected_row_ids,
        "host_claimability_tier_counts": _count_labeled_values(
            aggregated_rows,
            field_name="host_claimability_tier",
            allowed_values=HOST_CLAIMABILITY_TIER_VALUES,
        ),
        "recommended_usage_counts": _count_labeled_values(
            aggregated_rows,
            field_name="recommended_usage",
            allowed_values=EVIDENCE_ROW_RECOMMENDED_USAGE_VALUES,
        ),
        "promotion_status_counts": _count_labeled_values(
            aggregated_rows,
            field_name="promotion_status",
            allowed_values=EVIDENCE_ROW_PROMOTION_STATUS_VALUES,
        ),
        "rows": aggregated_rows,
    }


def _build_paper_facing_evidence_overview(
    host_final_evidence_rows_summary: dict[str, Any],
) -> dict[str, Any]:
    summary = (
        host_final_evidence_rows_summary
        if isinstance(host_final_evidence_rows_summary, dict)
        else {}
    )
    rows = summary.get("rows", []) if isinstance(summary.get("rows", []), list) else []
    if not rows:
        return {}

    main_row_ids = [
        row.get("row_locator", "")
        for row in rows
        if _normalize_text(row.get("recommended_usage", "")) == "main"
        and _normalize_text(row.get("promotion_status", "")) == "validated_main_candidate"
        and _normalize_text(row.get("row_locator", ""))
    ]
    appendix_row_ids = [
        row.get("row_locator", "")
        for row in rows
        if _normalize_text(row.get("recommended_usage", "")) == "appendix"
        and _normalize_text(row.get("promotion_status", "")) == "validated_appendix"
        and _normalize_text(row.get("row_locator", ""))
    ]
    diagnostic_row_ids = [
        row.get("row_locator", "")
        for row in rows
        if _normalize_text(row.get("recommended_usage", "")) == "diagnostic_only"
        and _normalize_text(row.get("promotion_status", "")) == "validated_diagnostic"
        and _normalize_text(row.get("row_locator", ""))
    ]
    rejected_row_ids = [
        row.get("row_locator", "")
        for row in rows
        if _normalize_text(row.get("promotion_status", "")) == "rejected_for_claim"
        and _normalize_text(row.get("row_locator", ""))
    ]
    usage_hints: list[dict[str, Any]] = []
    if main_row_ids:
        usage_hints.append(
            {
                "recommended_usage": "main",
                "row_ids": main_row_ids,
                "note": "Use these host-validated rows as main-text candidate evidence.",
            }
        )
    if appendix_row_ids:
        usage_hints.append(
            {
                "recommended_usage": "appendix",
                "row_ids": appendix_row_ids,
                "note": "Use these host-validated rows as appendix-supporting evidence.",
            }
        )
    if diagnostic_row_ids:
        usage_hints.append(
            {
                "recommended_usage": "diagnostic_only",
                "row_ids": diagnostic_row_ids,
                "note": "Keep these rows for diagnostic discussion rather than claim support.",
            }
        )
    if rejected_row_ids:
        usage_hints.append(
            {
                "recommended_usage": "diagnostic_only",
                "row_ids": rejected_row_ids,
                "note": "Do not use rejected rows for claims; retain them only for debugging context.",
            }
        )
    return {
        "schema_version": "paper_facing_evidence_overview_v1",
        "source": "host_terminal_completed_packaging",
        "main_row_ids": main_row_ids,
        "appendix_row_ids": appendix_row_ids,
        "diagnostic_row_ids": diagnostic_row_ids,
        "rejected_row_ids": rejected_row_ids,
        "usage_hints": usage_hints,
    }


def _build_stage_summary_rows(
    *,
    stage_records: list[dict[str, Any]],
    stage_metrics_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    record_by_stage = {
        _normalize_text(record.get("stage_name", "")): record
        for record in stage_records
        if _normalize_text(record.get("stage_name", ""))
    }
    rows: list[dict[str, Any]] = []
    for stage_name in _stage_names():
        record = (
            record_by_stage.get(stage_name, {})
            if isinstance(record_by_stage.get(stage_name, {}), dict)
            else {}
        )
        summary = (
            stage_metrics_summary.get(stage_name, {})
            if isinstance(stage_metrics_summary.get(stage_name, {}), dict)
            else {}
        )
        rows.append(
            {
                "stage_name": stage_name,
                "entry_hypothesis": _normalize_text(
                    record.get("entry_hypothesis", "")
                ),
                "exit_hypothesis": _normalize_text(record.get("exit_hypothesis", "")),
                "faithfulness_status": _normalize_text(
                    record.get("faithfulness_status", "")
                ),
                "final_status": _normalize_text(summary.get("final_status", "")),
                "key_metrics": (
                    record.get("key_metrics", {})
                    if isinstance(record.get("key_metrics", {}), dict)
                    else (
                        summary.get("key_metrics", {})
                        if isinstance(summary.get("key_metrics", {}), dict)
                        else {}
                    )
                ),
                "artifact_paths": (
                    summary.get("artifact_paths", {})
                    if isinstance(summary.get("artifact_paths", {}), dict)
                    else {}
                ),
            }
        )
    return rows


def _build_parameter_rows(
    executed_parameter_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    payload = (
        executed_parameter_summary
        if isinstance(executed_parameter_summary, dict)
        else {}
    )
    parameters = (
        payload.get("parameters", [])
        if isinstance(payload.get("parameters", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(parameters):
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "row_index": index,
                "name": _normalize_text(item.get("name", "")),
                "value": _normalize_text(item.get("value", "")),
                "evidence": _normalize_text(item.get("evidence", "")),
                "notes": _normalize_text(item.get("notes", "")),
            }
        )
    return rows


def _build_ablation_rows(ablation_summary: dict[str, Any]) -> list[dict[str, Any]]:
    payload = ablation_summary if isinstance(ablation_summary, dict) else {}
    ablation_table = (
        payload.get("ablation_table", [])
        if isinstance(payload.get("ablation_table", []), list)
        else []
    )
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(ablation_table):
        if not isinstance(row, dict):
            continue
        normalized = dict(row)
        normalized["row_index"] = index
        normalized["component"] = _normalize_text(normalized.get("component", ""))
        normalized["variant"] = _normalize_text(normalized.get("variant", ""))
        normalized["notes"] = _normalize_text(normalized.get("notes", ""))
        normalized["ablation_name"] = (
            normalized.get("component")
            or normalized.get("variant")
            or _normalize_text(normalized.get("name", ""))
            or f"ablation_{index + 1}"
        )
        rows.append(normalized)
    return rows


def _stage_allows_hypothesis_evolution(stage_name: str) -> bool:
    return _normalize_text(stage_name) in {
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    }


def _build_hypothesis_update_proposal(
    *,
    execution_stage: dict[str, Any],
    stage_bundle: dict[str, Any],
) -> dict[str, Any]:
    executor_output_payload = (
        execution_stage.get("codex_cli_validation", {}).get("parsed_output", {})
        if isinstance(execution_stage.get("codex_cli_validation", {}), dict)
        and isinstance(
            execution_stage.get("codex_cli_validation", {}).get("parsed_output", {}),
            dict,
        )
        else {}
    )
    for container in (
        executor_output_payload,
        stage_bundle.get("run_manifest_payload", {}),
    ):
        if not isinstance(container, dict):
            continue
        proposal = (
            container.get("hypothesis_update_proposal", {})
            if isinstance(container.get("hypothesis_update_proposal", {}), dict)
            else {}
        )
        if proposal:
            return proposal
    return {}


def _resolve_exit_hypothesis(
    *,
    current_stage: str,
    entry_hypothesis: str,
    hypothesis: str,
    hypothesis_update_proposal: dict[str, Any],
) -> tuple[str, str]:
    if _stage_allows_hypothesis_evolution(current_stage):
        proposal_status = _normalize_text(
            hypothesis_update_proposal.get("status", "")
        ).lower()
        proposed_text = _normalize_text(
            hypothesis_update_proposal.get("proposed_text", "")
            or hypothesis_update_proposal.get("text", "")
        )
        if proposal_status == "proposed" and proposed_text:
            return proposed_text, (
                _normalize_text(
                    hypothesis_update_proposal.get("change_summary", "")
                    or hypothesis_update_proposal.get("summary", "")
                )
                or "Host accepted a refined hypothesis for the next stage."
            )
    exit_hypothesis = _normalize_text(hypothesis) or _normalize_text(entry_hypothesis)
    if exit_hypothesis == _normalize_text(entry_hypothesis):
        return exit_hypothesis, "No accepted hypothesis change."
    return exit_hypothesis, "Host committed a clarification-level hypothesis update."


def _resolve_committed_hypothesis_from_stage_record(stage_record: Any) -> str:
    stage_record = stage_record if isinstance(stage_record, dict) else {}
    stage_name = _normalize_text(stage_record.get("stage_name", ""))
    if not _stage_allows_hypothesis_evolution(stage_name):
        return ""

    hypothesis_submission = (
        stage_record.get("hypothesis_submission", {})
        if isinstance(stage_record.get("hypothesis_submission", {}), dict)
        else {}
    )
    submission_status = _normalize_text(hypothesis_submission.get("status", "")).lower()
    committed_hypothesis = _normalize_text(
        hypothesis_submission.get("committed_hypothesis", "")
    )
    exit_hypothesis = _normalize_text(stage_record.get("exit_hypothesis", ""))
    if submission_status == "committed":
        return committed_hypothesis or exit_hypothesis

    carryover_manifest = (
        stage_record.get("carryover_manifest", {})
        if isinstance(stage_record.get("carryover_manifest", {}), dict)
        else {}
    )
    if bool(carryover_manifest.get("stage_transition_committed", False)):
        return exit_hypothesis
    return ""


def build_stage_material_record(
    *,
    stage_name: str,
    entry_hypothesis: str,
    hypothesis: str,
    artifact_scope_id: str,
    project_root: Path,
    experiment_results: dict[str, Any],
) -> dict[str, Any]:
    result_payload = experiment_results if isinstance(experiment_results, dict) else {}
    execution_stage = (
        result_payload.get("stages", {}).get("execution", {})
        if isinstance(result_payload.get("stages", {}), dict)
        and isinstance(result_payload.get("stages", {}).get("execution", {}), dict)
        else {}
    )
    stage_bundle = _build_stage_bundle(
        stage_name,
        artifact_scope_id=artifact_scope_id,
        project_root=project_root,
    )
    current_stage_context = (
        execution_stage.get("current_stage_context", {})
        if isinstance(execution_stage.get("current_stage_context", {}), dict)
        else {}
    )
    implementation_review = (
        execution_stage.get("implementation_review", {})
        if isinstance(execution_stage.get("implementation_review", {}), dict)
        else {}
    )
    host_transition_gate = (
        result_payload.get("host_transition_gate", {})
        if isinstance(result_payload.get("host_transition_gate", {}), dict)
        else {}
    )
    dataset_manifest_payload = (
        stage_bundle.get("dataset_manifest_payload", {})
        if isinstance(stage_bundle.get("dataset_manifest_payload", {}), dict)
        else {}
    )
    run_manifest_payload = (
        stage_bundle.get("run_manifest_payload", {})
        if isinstance(stage_bundle.get("run_manifest_payload", {}), dict)
        else {}
    )
    stage_evidence = (
        run_manifest_payload.get("stage_evidence", {})
        if isinstance(run_manifest_payload.get("stage_evidence", {}), dict)
        else {}
    )
    host_final_evidence_rows_summary = _build_stage_host_final_evidence_rows_summary(
        stage_name=stage_name,
        artifact_validation=(
            execution_stage.get("artifact_validation", {})
            if isinstance(execution_stage.get("artifact_validation", {}), dict)
            else {}
        ),
    )
    hypothesis_update_proposal = _build_hypothesis_update_proposal(
        execution_stage=execution_stage,
        stage_bundle=stage_bundle,
    )
    exit_hypothesis, hypothesis_delta_summary = _resolve_exit_hypothesis(
        current_stage=stage_name,
        entry_hypothesis=entry_hypothesis,
        hypothesis=hypothesis,
        hypothesis_update_proposal=hypothesis_update_proposal,
    )
    review_verdict = _normalize_text(
        implementation_review.get("findings_verdict", "")
        or implementation_review.get("verdict", "")
    )
    review_gate_status = _normalize_text(implementation_review.get("gate_status", ""))
    degraded = review_gate_status == "exhausted"
    key_metrics = (
        stage_bundle.get("key_metrics", {})
        if isinstance(stage_bundle.get("key_metrics", {}), dict)
        else _select_key_metrics(
            stage_bundle.get("metrics", {})
            if isinstance(stage_bundle.get("metrics", {}), dict)
            else {}
        )
    )
    stage_generated_dir = _normalize_text(
        stage_bundle.get("workspace_paths", {}).get("stage_artifact_dir", "")
        if isinstance(stage_bundle.get("workspace_paths", {}), dict)
        else ""
    )
    dataset_source = (
        dataset_manifest_payload.get("data_source", {})
        if isinstance(dataset_manifest_payload.get("data_source", {}), dict)
        else {}
    )
    code_entrypoints = (
        run_manifest_payload.get("code_entrypoints", [])
        if isinstance(run_manifest_payload.get("code_entrypoints", []), list)
        else []
    )
    return {
        "schema_version": "stage_material_record_v1",
        "stage_name": stage_name,
        "entry_hypothesis": _normalize_text(entry_hypothesis) or _normalize_text(hypothesis),
        "exit_hypothesis": exit_hypothesis,
        "hypothesis_delta_summary": hypothesis_delta_summary,
        "dataset_summary": {
            "is_real_data": bool(dataset_manifest_payload.get("is_real_data", False)),
            "source": _normalize_text(dataset_source.get("source", "")),
            "dataset_name": _normalize_text(dataset_source.get("dataset_name", "")),
            "dataset_id": _normalize_text(dataset_source.get("dataset_id", "")),
        },
        "method_summary": {
            "code_entrypoints": [str(item).strip() for item in code_entrypoints if str(item).strip()],
            "stage_generated_dir": stage_generated_dir,
            "report_excerpt": _normalize_text(stage_bundle.get("report_excerpt", "")),
        },
        "key_metrics": key_metrics,
        "canonical_artifact_paths": build_canonical_artifact_paths(
            artifact_scope_id=artifact_scope_id
        ),
        "review_outcome": {
            "verdict": review_verdict,
            "gate_status": review_gate_status,
            "review_attempt": int(implementation_review.get("review_attempt", 0) or 0),
            "review_limit_reached": bool(
                implementation_review.get("review_limit_reached", False)
                or implementation_review.get("round_limit_reached", False)
            ),
            "reasons": list(implementation_review.get("reasons", []))
            if isinstance(implementation_review.get("reasons", []), list)
            else [],
            "required_changes": list(implementation_review.get("required_changes", []))
            if isinstance(implementation_review.get("required_changes", []), list)
            else [],
        },
        "faithfulness_status": "degraded" if degraded else ("passed" if review_verdict == "pass" else "pending"),
        "faithfulness_notes": [
            _normalize_text(implementation_review.get("summary", "")),
            _normalize_text(host_transition_gate.get("route_reason", "")),
        ],
        "carryover_manifest": {
            "stage_handoff_ready": bool(
                host_transition_gate.get("stage_transition_candidate", False)
            ),
            "selected_generated_dirs": [stage_generated_dir] if stage_generated_dir else [],
            "selected_artifact_keys": [
                "metrics_json",
                "dataset_manifest_json",
                "run_manifest_json",
                "report_md",
            ],
        },
        "hypothesis_update_proposal": hypothesis_update_proposal,
        "stage_evidence_summary": {
            "keys": sorted(stage_evidence.keys()),
        },
        "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
        "current_stage_context": {
            "current_stage": _normalize_text(current_stage_context.get("current_stage", stage_name)),
            "artifact_scope_id": _normalize_text(current_stage_context.get("artifact_scope_id", artifact_scope_id)),
        },
    }


def load_stage_material_records(
    *,
    run_id: str,
    project_root: Path,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for stage_name in _stage_names():
        payload = _read_json_dict(
            build_codex_stage_record_path(
                run_id,
                stage_name,
                project_root=project_root,
            )
        )
        if payload:
            records.append(payload)
    return records


def build_experiment_materials_handoff(
    *,
    hypothesis: str,
    experiment_id: str,
    run_id: str,
    artifact_scope_id: str,
    project_root: Path,
    experiment_results: dict[str, Any],
) -> dict[str, Any]:
    result_payload = experiment_results if isinstance(experiment_results, dict) else {}
    execution_stage = (
        result_payload.get("stages", {}).get("execution", {})
        if isinstance(result_payload.get("stages", {}), dict)
        and isinstance(result_payload.get("stages", {}).get("execution", {}), dict)
        else {}
    )
    stage_records = load_stage_material_records(run_id=run_id, project_root=project_root)
    stage_bundles: dict[str, dict[str, Any]] = {}
    for stage_name in _stage_names():
        bundle = _build_stage_bundle(
            stage_name,
            artifact_scope_id=artifact_scope_id,
            project_root=project_root,
        )
        if bundle:
            stage_bundles[stage_name] = bundle
    if not stage_bundles:
        return {}
    current_stage = _normalize_text(
        result_payload.get("stage_snapshot", {}).get("current_stage", "")
        if isinstance(result_payload.get("stage_snapshot", {}), dict)
        else execution_stage.get("current_stage", "")
    ) or "stage5_component_ablation"
    current_stage_bundle = stage_bundles.get(current_stage, next(iter(stage_bundles.values())))
    if not stage_records and current_stage:
        stage_records = [
            build_stage_material_record(
                stage_name=current_stage,
                entry_hypothesis=hypothesis,
                hypothesis=hypothesis,
                artifact_scope_id=artifact_scope_id,
                project_root=project_root,
                experiment_results=result_payload,
            )
        ]
    initial_hypothesis = _normalize_text(
        stage_records[0].get("entry_hypothesis", hypothesis) if stage_records else hypothesis
    )
    final_hypothesis = ""
    for record in stage_records:
        committed_hypothesis = _resolve_committed_hypothesis_from_stage_record(record)
        if committed_hypothesis:
            final_hypothesis = committed_hypothesis
    if not final_hypothesis:
        final_hypothesis = _normalize_text(
            stage_records[-1].get("exit_hypothesis", hypothesis) if stage_records else hypothesis
        )
    stage_metrics_summary = {
        stage_name: {
            "final_status": _normalize_text(bundle.get("final_status", "")),
            "key_metrics": bundle.get("key_metrics", {}),
            "report_excerpt": _normalize_text(bundle.get("report_excerpt", "")),
            "artifact_paths": bundle.get("workspace_paths", {}),
        }
        for stage_name, bundle in stage_bundles.items()
    }
    stage4_bundle = stage_bundles.get("stage4_research_exploration", {})
    stage5_bundle = stage_bundles.get("stage5_component_ablation", current_stage_bundle)
    stage4_evidence = (
        stage4_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(stage4_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(stage4_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}), dict)
        else {}
    )
    stage5_evidence = (
        stage5_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(stage5_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(stage5_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}), dict)
        else {}
    )
    artifact_path_index = {
        "experiment_id": experiment_id,
        "run_id": run_id,
        "artifact_scope_id": artifact_scope_id,
        "host_run": {
            "run_summary_json": str(project_root / "experiment_results" / "codex_runs" / run_id / "run_summary.json"),
            "host_status_json": str(project_root / "experiment_results" / "codex_runs" / run_id / "host_run_status.json"),
            "experiment_materials_handoff_json": str(
                build_codex_shared_experiment_materials_handoff_path(
                    run_id,
                    project_root=project_root,
                )
            ),
            "final_closure_json": str(
                build_codex_shared_final_closure_path(
                    run_id,
                    project_root=project_root,
                )
            ),
        },
        "canonical_artifacts": build_canonical_artifact_paths(
            artifact_scope_id=artifact_scope_id
        ),
        "stages": {
            stage_name: {
                "stage_dir": str(
                    build_codex_stages_root_dir(run_id, project_root=project_root)
                    / stage_name
                ),
                "stage_record_json": str(
                    build_codex_stage_record_path(
                        run_id,
                        stage_name,
                        project_root=project_root,
                    )
                ),
            }
            for stage_name in _stage_names()
        },
    }
    executable_source_index = {
        "bundle_dir": str(
            Path(
                current_stage_bundle.get("host_paths", {}).get("stage_artifact_dir", "")
                or current_stage_bundle.get("host_paths", {}).get("run_manifest_json", "")
            ).parent
            / "generated"
        ),
        "entries": _collect_entrypoint_entries(stage_bundles),
    }
    degradations = [
        {
            "stage_name": _normalize_text(record.get("stage_name", "")),
            "faithfulness_status": _normalize_text(record.get("faithfulness_status", "")),
            "notes": list(record.get("faithfulness_notes", []))
            if isinstance(record.get("faithfulness_notes", []), list)
            else [],
        }
        for record in stage_records
        if _normalize_text(record.get("faithfulness_status", "")) == "degraded"
    ]
    executed_parameter_summary = _build_parameter_summary(
        current_stage_bundle=current_stage_bundle
    )
    ablation_summary = {
        "ablation_table": stage5_evidence.get("ablation_table", []),
        "component_comparison": stage5_evidence.get("component_comparison", {}),
        "controlled_fairness_check": stage5_evidence.get(
            "controlled_fairness_check",
            {},
        ),
        "report_interpretation": _extract_markdown_section(
            stage5_bundle.get("report_text", ""),
            "Interpretation",
        ),
    }
    artifact_path_index["host_run"]["materials_handoff_json"] = str(
        artifact_path_index["host_run"].get(
            "experiment_materials_handoff_json",
            "",
        )
    )
    stage_summary_rows = _build_stage_summary_rows(
        stage_records=stage_records,
        stage_metrics_summary=stage_metrics_summary,
    )
    parameter_rows = _build_parameter_rows(executed_parameter_summary)
    ablation_rows = _build_ablation_rows(ablation_summary)
    host_final_evidence_rows_summary = _aggregate_host_final_evidence_rows_summary(
        stage_records
    )
    return {
        "schema_version": "experiment_materials_handoff_v1",
        "packaging_source": "host_terminal_completed_packaging",
        "experiment_id": experiment_id,
        "run_id": run_id,
        "artifact_scope_id": artifact_scope_id,
        "initial_hypothesis": {
            "text": initial_hypothesis,
            "source": "host_terminal_packaging",
        },
        "final_hypothesis": {
            "text": final_hypothesis,
            "source": "host_terminal_packaging",
            "reconciliation_notes": [
                _normalize_text(record.get("hypothesis_delta_summary", ""))
                for record in stage_records
                if _normalize_text(record.get("hypothesis_delta_summary", ""))
            ],
        },
        "stage_records": stage_records,
        "stage_materials_summary": {
            _normalize_text(record.get("stage_name", "")): {
                "entry_hypothesis": _normalize_text(record.get("entry_hypothesis", "")),
                "exit_hypothesis": _normalize_text(record.get("exit_hypothesis", "")),
                "key_metrics": record.get("key_metrics", {}),
                "faithfulness_status": _normalize_text(record.get("faithfulness_status", "")),
                "canonical_artifact_paths": record.get("canonical_artifact_paths", {}),
            }
            for record in stage_records
            if _normalize_text(record.get("stage_name", ""))
        },
        "faithfulness_degradations": degradations,
        "appendix_hypothesis_diff_summary": [
            {
                "stage_name": _normalize_text(record.get("stage_name", "")),
                "summary": _normalize_text(record.get("hypothesis_delta_summary", "")),
            }
            for record in stage_records
            if _normalize_text(record.get("hypothesis_delta_summary", ""))
        ],
        "executed_parameter_summary": executed_parameter_summary,
        "stage_summary_rows": stage_summary_rows,
        "parameter_rows": parameter_rows,
        "ablation_rows": ablation_rows,
        "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
        "final_result_summary": {
            "stage_name": current_stage,
            "metrics": (
                current_stage_bundle.get("metrics", {})
                if isinstance(current_stage_bundle.get("metrics", {}), dict)
                else {}
            ),
            "reviewer_verdict": _normalize_text(
                execution_stage.get("host_status", {}).get("reviewer_verdict", "")
                if isinstance(execution_stage.get("host_status", {}), dict)
                else ""
            ),
            "implementation_review_gate_status": _normalize_text(
                execution_stage.get("host_status", {}).get(
                    "implementation_review_gate_status",
                    "",
                )
                if isinstance(execution_stage.get("host_status", {}), dict)
                else ""
            ),
            "host_next_action": _normalize_text(
                execution_stage.get("host_status", {}).get("host_next_action", "")
                if isinstance(execution_stage.get("host_status", {}), dict)
                else ""
            ),
        },
        "stage_metrics_summary": stage_metrics_summary,
        "stage4_exploration_summary": {
            "exploration_manifest": stage4_evidence.get("exploration_manifest", {}),
            "novelty_note": stage4_evidence.get("novelty_note", {}),
            "multi_dataset_validation": stage4_evidence.get("multi_dataset_validation", []),
            "report_insight": _extract_markdown_section(
                stage4_bundle.get("report_text", ""),
                "Insight",
            ),
        },
        "ablation_summary": ablation_summary,
        "artifact_path_index": artifact_path_index,
        "executable_source_index": executable_source_index,
    }


def build_final_closure_from_materials_handoff(
    handoff_payload: dict[str, Any] | None,
) -> dict[str, Any]:
    handoff = handoff_payload if isinstance(handoff_payload, dict) else {}
    if not handoff:
        return {}
    host_final_evidence_rows_summary = (
        handoff.get("host_final_evidence_rows_summary", {})
        if isinstance(handoff.get("host_final_evidence_rows_summary", {}), dict)
        else {}
    )
    return {
        "schema_version": "paper_ready_final_closure_v1",
        "packaging_source": _normalize_text(
            handoff.get("packaging_source", "")
        ) or "host_terminal_completed_packaging",
        "paper_facing_final_hypothesis": (
            handoff.get("final_hypothesis", {})
            if isinstance(handoff.get("final_hypothesis", {}), dict)
            else {}
        ),
        "executed_parameter_summary": (
            handoff.get("executed_parameter_summary", {})
            if isinstance(handoff.get("executed_parameter_summary", {}), dict)
            else {}
        ),
        "executable_sources": {
            "bundle_dir": _normalize_text(
                handoff.get("executable_source_index", {}).get("bundle_dir", "")
                if isinstance(handoff.get("executable_source_index", {}), dict)
                else ""
            ),
            "entries": (
                handoff.get("executable_source_index", {}).get("entries", [])
                if isinstance(handoff.get("executable_source_index", {}), dict)
                and isinstance(
                    handoff.get("executable_source_index", {}).get("entries", []),
                    list,
                )
                else []
            ),
        },
        "final_result_summary": (
            handoff.get("final_result_summary", {})
            if isinstance(handoff.get("final_result_summary", {}), dict)
            else {}
        ),
        "stage_metrics_summary": (
            handoff.get("stage_metrics_summary", {})
            if isinstance(handoff.get("stage_metrics_summary", {}), dict)
            else {}
        ),
        "stage4_exploration_summary": (
            handoff.get("stage4_exploration_summary", {})
            if isinstance(handoff.get("stage4_exploration_summary", {}), dict)
            else {}
        ),
        "ablation_summary": (
            handoff.get("ablation_summary", {})
            if isinstance(handoff.get("ablation_summary", {}), dict)
            else {}
        ),
        "host_final_evidence_rows_summary": host_final_evidence_rows_summary,
        "paper_facing_evidence_overview": _build_paper_facing_evidence_overview(
            host_final_evidence_rows_summary
        ),
        "artifact_path_index": (
            handoff.get("artifact_path_index", {})
            if isinstance(handoff.get("artifact_path_index", {}), dict)
            else {}
        ),
    }
