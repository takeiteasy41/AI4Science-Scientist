from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
from typing import Any

from .contracts import (
    A_BLOCK_CANONICAL_REPLACEMENT_FIELDS,
    A_BLOCK_COMPATIBILITY_ALIASES,
    A_BLOCK_EXTERNAL_SUBFLOW_ORDER,
    A_BLOCK_FINAL_LANDING_POLICY,
    BUSINESS_SUBFLOW_SPECS,
    LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_SPECS,
    PAPER_STAGE_V2_A_BLOCK_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_AUDIT_SCHEMA_VERSION,
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_IO_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY,
    PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION,
    PAPER_STAGE_V2_STATUS_SCHEMA_VERSION,
    SYSTEM_SUBFLOW_SPECS,
    build_a_block_compatibility_consumer_audit,
)


LEGACY_A_BLOCK_COMPATIBILITY_SPECS_BY_ID: dict[str, dict[str, Any]] = {
    str(spec["subflow_id"]): dict(spec)
    for spec in LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_SPECS
}
LEGACY_A_BLOCK_COMPATIBILITY_OWNERS_BY_ID: dict[str, str] = {
    str(legacy_subflow_id): str(alias["external_subflow_id"])
    for alias in A_BLOCK_COMPATIBILITY_ALIASES
    for legacy_subflow_id in alias.get("legacy_subflow_ids", [])
    if str(legacy_subflow_id) != str(alias["external_subflow_id"])
}
LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_IDS: frozenset[str] = frozenset(
    LEGACY_A_BLOCK_COMPATIBILITY_SPECS_BY_ID
)


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _string_path(value: Any) -> str:
    return str(value or "")


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text or default


def _read_json_payload(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text:
            normalized.append(text)
    return normalized


def _int_or_zero(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _citation_verification_status_summary(paths: dict[str, Path]) -> dict[str, Any]:
    verdict_path = Path(paths["citation_verification_verdict_path"])
    rebalance_plan_path = Path(paths["citation_rebalance_plan_path"])
    verdict_payload = _read_json_payload(verdict_path) if verdict_path.exists() else {}
    return {
        "citation_verification_verdict_path": str(verdict_path.resolve())
        if verdict_path.exists()
        else "",
        "citation_rebalance_plan_path": str(rebalance_plan_path.resolve())
        if rebalance_plan_path.exists()
        else "",
        "review_verdict": _as_text(verdict_payload.get("review_verdict", "")),
        "issue_count": _int_or_zero(verdict_payload.get("issue_count", 0)),
        "blocking_issue_count": _int_or_zero(
            verdict_payload.get("blocking_issue_count", 0)
        ),
        "issue_ids": _string_list(verdict_payload.get("issue_ids", [])),
        "body_distinct_citation_count": _int_or_zero(
            verdict_payload.get("body_distinct_citation_count", 0)
        ),
        "body_distinct_citation_count_minimum": _int_or_zero(
            verdict_payload.get("body_distinct_citation_count_minimum", 0)
        ),
        "cited_body_sections": _string_list(
            verdict_payload.get("cited_body_sections", [])
        ),
        "mutation_performed": bool(verdict_payload.get("mutation_performed", False))
        if verdict_path.exists()
        else False,
        "summary": _as_text(verdict_payload.get("summary", "")),
    }


def _content_review_status_summary(paths: dict[str, Path]) -> dict[str, Any]:
    verdict_path = Path(paths["content_review_verdict_path"])
    issue_packet_path = Path(paths["content_review_issue_packet_path"])
    verdict_payload = _read_json_payload(verdict_path) if verdict_path.exists() else {}
    issue_packet_payload = (
        _read_json_payload(issue_packet_path) if issue_packet_path.exists() else {}
    )
    issue_rows = issue_packet_payload.get("issues", [])
    issue_ids: list[str] = []
    if isinstance(issue_rows, list):
        issue_ids = _string_list(
            [
                row.get("issue_id", "")
                for row in issue_rows
                if isinstance(row, dict)
            ]
        )
    return {
        "content_review_verdict_path": str(verdict_path.resolve())
        if verdict_path.exists()
        else "",
        "content_review_issue_packet_path": str(issue_packet_path.resolve())
        if issue_packet_path.exists()
        else "",
        "review_verdict": _as_text(verdict_payload.get("review_verdict", "")),
        "issue_count": _int_or_zero(verdict_payload.get("issue_count", 0)),
        "blocking_issue_count": _int_or_zero(
            verdict_payload.get("blocking_issue_count", 0)
        ),
        "issue_ids": issue_ids,
        "summary": _as_text(verdict_payload.get("summary", "")),
    }


def _legacy_a_block_compatibility_row(
    *,
    paths: dict[str, Path] | None,
    subflow_id: str,
) -> dict[str, Any]:
    spec = LEGACY_A_BLOCK_COMPATIBILITY_SPECS_BY_ID.get(str(subflow_id), {})
    if not spec:
        raise KeyError(f"unknown legacy A-block compatibility subflow: {subflow_id}")
    mirror_metadata = _legacy_a_block_mirror_spec_metadata(
        subflow_id=str(subflow_id),
        spec=spec,
    )
    canonical_owner = _as_text(mirror_metadata.get("canonical_owner_subflow_id", ""))
    bundle_key = _as_text(spec.get("bundle_key", ""))
    bundle_file = ""
    status_file = ""
    if paths is not None:
        if bundle_key and bundle_key in paths:
            bundle_file = str(paths[bundle_key])
        if "subflows_path" in paths:
            status_file = str(paths["subflows_path"])
    deprecation_metadata = _legacy_a_block_deprecation_metadata(
        subflow_id=str(subflow_id),
        canonical_owner=canonical_owner,
    )
    return {
        "subflow_id": _as_text(spec["subflow_id"]),
        "display_name": _as_text(spec["display_name"]),
        "phase_kind": "compatibility",
        "status": "not_implemented",
        "started_at": "",
        "finished_at": "",
        "inputs_ready": False,
        "outputs_present": False,
        "implemented": False,
        "compatibility_status": "temporary_legacy_a_block_status_row",
        "compatibility_mirror_only": True,
        "compatibility_mirror_of": canonical_owner,
        "canonical_owner_subflow_id": canonical_owner,
        **mirror_metadata,
        **deprecation_metadata,
        "notes": [
            "Temporary compatibility mirror row for the legacy A-block subflow ledger.",
        ],
        "bundle_file": bundle_file,
        "status_file": status_file,
        "output_files": [],
        **_legacy_a_block_output_metadata([]),
    }


def _legacy_a_block_mirror_spec_metadata(
    *,
    subflow_id: str,
    spec: dict[str, Any],
) -> dict[str, Any]:
    canonical_owner = _as_text(
        spec.get("canonical_owner_subflow_id", ""),
        default=LEGACY_A_BLOCK_COMPATIBILITY_OWNERS_BY_ID.get(str(subflow_id), ""),
    )
    removal_condition = _as_text(
        spec.get("removal_condition", ""),
        default=(
            "Remove after downstream callers consume artifact_preparation "
            "and writeup_input_materialization status rows directly."
        ),
    )
    return {
        "compatibility_mirror_of": canonical_owner,
        "canonical_owner_subflow_id": canonical_owner,
        "canonical_owner_output_key": _as_text(
            spec.get("canonical_owner_output_key", "")
        ),
        "compatibility_output_key": _as_text(
            spec.get("compatibility_output_key", "")
        ),
        "compatibility_status": _as_text(
            spec.get("compatibility_status", ""),
            default="temporary_legacy_a_block_status_row",
        ),
        "legacy_external_visibility": _as_text(
            spec.get("legacy_external_visibility", ""),
            default="deprecated_status_facade",
        ),
        "compatibility_row_scope": _as_text(
            spec.get("status_row_scope", ""),
            default="status_observability_only",
        ),
        "removal_condition": removal_condition,
    }


def _legacy_a_block_deprecation_metadata(
    *,
    subflow_id: str,
    canonical_owner: str,
) -> dict[str, Any]:
    return {
        "legacy_external_visibility": "deprecated_status_facade",
        "canonical_owner_status_row_required": True,
        "legacy_status_row_removal_target": canonical_owner,
        "removal_blocked_by": [
            "downstream_status_consumers",
            "downstream_compatibility_output_consumers",
            f"{canonical_owner}_status_row_adoption",
        ],
        "compatibility_row_scope": "status_observability_only",
        "compatibility_row_owner": "status_compatibility_layer",
        "legacy_subflow_id": _as_text(subflow_id),
    }


def _legacy_a_block_output_metadata(output_files: list[str] | None) -> dict[str, Any]:
    compatibility_output_files = list(output_files or [])
    return {
        "output_file_role": "compatibility_mirror_outputs",
        "compatibility_output_files": compatibility_output_files,
        "canonical_output_files": [],
        "canonical_output_file_owner": "",
        "canonical_output_file_policy": (
            "Use the canonical owner subflow row and canonical bundle paths for "
            "completion contracts; this legacy row only mirrors compatibility "
            "outputs for downstream observability."
        ),
    }


def _business_subflow_state_groups(
    subflow_states: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    business_states = [
        item for item in subflow_states if item.get("phase_kind") == "business"
    ]
    completed_business_states = [
        item for item in business_states if item.get("status") == "completed"
    ]
    implemented_business_states = [
        item for item in business_states if item.get("implemented")
    ]
    return business_states, completed_business_states, implemented_business_states


def is_legacy_a_block_compatibility_state(row: dict[str, Any]) -> bool:
    subflow_id = _as_text(row.get("subflow_id", ""))
    return subflow_id in LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_IDS and (
        row.get("phase_kind") == "compatibility"
        or bool(row.get("compatibility_mirror_only"))
        or _as_text(row.get("compatibility_status", ""))
        == "temporary_legacy_a_block_status_row"
    )


def canonical_subflow_states_for_persistence(
    subflow_states: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return the external subflow ledger without temporary A-block mirror rows."""
    return [
        deepcopy(row)
        for row in subflow_states
        if not is_legacy_a_block_compatibility_state(row)
    ]


def _compatibility_mirror_state_groups(
    subflow_states: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    compatibility_mirror_states = [
        item
        for item in subflow_states
        if item.get("phase_kind") == "compatibility"
        and (
            bool(item.get("compatibility_mirror_only"))
            or _as_text(item.get("compatibility_status", ""))
            == "temporary_legacy_a_block_status_row"
        )
    ]
    completed_compatibility_mirror_states = [
        item
        for item in compatibility_mirror_states
        if item.get("status") == "completed"
    ]
    failed_compatibility_mirror_states = [
        item for item in compatibility_mirror_states if item.get("status") == "failed"
    ]
    return (
        compatibility_mirror_states,
        completed_compatibility_mirror_states,
        failed_compatibility_mirror_states,
    )


def _current_phase(
    *,
    success: bool,
    published: bool,
    gate_decision: str,
    completed_business_states: list[dict[str, Any]],
) -> str:
    if bool(success) and bool(published):
        return "published"
    if str(gate_decision or "").strip() == "upstream_rework_required":
        return "upstream_rework_required"
    if str(gate_decision or "").strip() == "publish_blocked":
        return "publish_blocked"
    return "partial_development" if completed_business_states else "scaffold_only"


def _paper_materialization_summary(
    *,
    paths: dict[str, Path],
    business_states: list[dict[str, Any]],
    completed_business_states: list[dict[str, Any]],
) -> dict[str, Any]:
    has_compiled_paper = any(
        str(item.get("subflow_id", "") or "") == "writeup_compile"
        and str(item.get("status", "") or "") == "completed"
        for item in completed_business_states
    ) and (
        Path(paths["paper_path"]).exists()
        and Path(paths["promote_record_path"]).exists()
        and Path(paths["compile_record_path"]).exists()
        and Path(paths["pdf_path"]).exists()
    )
    has_promoted_canonical_paper = any(
        str(item.get("subflow_id", "") or "") == "promote"
        and str(item.get("status", "") or "") == "completed"
        for item in completed_business_states
    ) and Path(paths["paper_path"]).exists() and Path(paths["promote_record_path"]).exists()
    planner_materialized_states = [
        item
        for item in business_states
        if str(item.get("subflow_id", "") or "") == "codex_planner"
        and str(item.get("status", "") or "") in {"completed", "blocked"}
    ]
    has_planner_plan = bool(planner_materialized_states) and Path(
        paths["paper_plan_path"]
    ).exists()
    has_citation_ready_bundle = any(
        str(item.get("subflow_id", "") or "") == "citation_planning"
        and str(item.get("status", "") or "") == "completed"
        for item in completed_business_states
    ) and Path(paths["citation_candidate_set_path"]).exists()
    has_reviewable_draft = any(
        str(item.get("subflow_id", "") or "") == "writer_normalization_hydration"
        and str(item.get("status", "") or "") == "completed"
        for item in completed_business_states
    ) and (
        Path(paths["paper_codex_v2_path"]).exists()
        and Path(paths["paper_codex_v2_grounding_path"]).exists()
    )
    effective_paper_path = (
        Path(paths["paper_path"])
        if has_compiled_paper or has_promoted_canonical_paper
        else (
            Path(paths["paper_codex_v2_path"])
            if has_reviewable_draft
            else Path(paths["paper_path"])
        )
    )
    paper_source_mode = (
        "v2_compiled"
        if has_compiled_paper
        else (
            "v2_promoted_canonical_paper"
            if has_promoted_canonical_paper
            else (
                "v2_planner_writer_draft"
                if has_reviewable_draft
                else (
                    "v2_planner_citation_ready"
                    if has_citation_ready_bundle
                    else ("v2_planner_only" if has_planner_plan else "v2_scaffold")
                )
            )
        )
    )
    return {
        "has_compiled_paper": has_compiled_paper,
        "has_promoted_canonical_paper": has_promoted_canonical_paper,
        "effective_paper_path": effective_paper_path,
        "paper_source_mode": paper_source_mode,
    }


def _build_a_block_landing_status(
    subflow_states: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    states = list(subflow_states or [])
    business_ids = [
        _as_text(item.get("subflow_id", ""))
        for item in states
        if _as_text(item.get("phase_kind", "")) == "business"
        and _as_text(item.get("subflow_id", ""))
    ]
    completed_business_ids = [
        _as_text(item.get("subflow_id", ""))
        for item in states
        if _as_text(item.get("phase_kind", "")) == "business"
        and _as_text(item.get("status", "")) == "completed"
        and _as_text(item.get("subflow_id", ""))
    ]
    compatibility_mirror_ids = [
        _as_text(item.get("subflow_id", ""))
        for item in states
        if is_legacy_a_block_compatibility_state(item)
        and _as_text(item.get("subflow_id", ""))
    ]
    persisted_external_ids = [
        _as_text(item.get("subflow_id", ""))
        for item in canonical_subflow_states_for_persistence(states)
        if _as_text(item.get("phase_kind", "")) == "business"
        and _as_text(item.get("subflow_id", ""))
    ]
    a_block_positions = [
        persisted_external_ids.index(subflow_id)
        for subflow_id in A_BLOCK_EXTERNAL_SUBFLOW_ORDER
        if subflow_id in persisted_external_ids
    ]
    codex_planner_position = (
        persisted_external_ids.index("codex_planner")
        if "codex_planner" in persisted_external_ids
        else -1
    )
    missing_completed = [
        subflow_id
        for subflow_id in A_BLOCK_EXTERNAL_SUBFLOW_ORDER
        if subflow_id not in completed_business_ids
    ]
    forbidden_external_a_block_subflows = [
        subflow_id
        for subflow_id in LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_IDS
        if subflow_id in persisted_external_ids
    ]
    compatibility_consumer_audit = build_a_block_compatibility_consumer_audit()
    potential_compatibility_removal_candidates = list(
        compatibility_consumer_audit["compatibility_removal_candidates"]
    )
    internal_compatibility_consumers = dict(
        compatibility_consumer_audit["internal_compatibility_consumers"]
    )
    concrete_compatibility_blockers = list(
        compatibility_consumer_audit["active_compatibility_removal_blockers"]
    )
    codex_planner_is_next = (
        len(a_block_positions) == len(A_BLOCK_EXTERNAL_SUBFLOW_ORDER)
        and codex_planner_position == max(a_block_positions) + 1
    )
    completion_gate_satisfied = (
        not missing_completed
        and not forbidden_external_a_block_subflows
        and not concrete_compatibility_blockers
        and codex_planner_is_next
    )
    blockers: list[str] = []
    if missing_completed:
        blockers.append(
            "missing_completed_external_subflows:" + ",".join(missing_completed)
        )
    if forbidden_external_a_block_subflows:
        blockers.append(
            "legacy_a_block_rows_persisted_in_external_ledger:"
            + ",".join(forbidden_external_a_block_subflows)
        )
    if concrete_compatibility_blockers:
        blocked_legacy_dependencies = [
            _as_text(item.get("legacy_dependency", ""))
            for item in concrete_compatibility_blockers
            if _as_text(item.get("legacy_dependency", ""))
        ]
        blockers.append(
            "compatibility_removal_blockers:"
            + ",".join(blocked_legacy_dependencies or ["unknown_legacy_dependency"])
        )
    if not codex_planner_is_next:
        blockers.append("codex_planner_not_next_external_subflow")
    terminal_stop_condition = A_BLOCK_FINAL_LANDING_POLICY[
        "terminal_stop_condition"
    ]
    non_actionable_policy = A_BLOCK_FINAL_LANDING_POLICY[
        "non_actionable_recommendation_policy"
    ]
    completion_gate_evidence = {
        "required_completed_external_subflows": {
            "expected": list(A_BLOCK_EXTERNAL_SUBFLOW_ORDER),
            "actual": [
                subflow_id
                for subflow_id in A_BLOCK_EXTERNAL_SUBFLOW_ORDER
                if subflow_id in completed_business_ids
            ],
            "missing": missing_completed,
            "satisfied": not bool(missing_completed),
        },
        "codex_planner_is_next_external_subflow": {
            "expected": True,
            "actual": bool(codex_planner_is_next),
            "satisfied": bool(codex_planner_is_next),
        },
        "legacy_a_block_rows_not_persisted_in_external_ledger": {
            "expected": True,
            "actual": not bool(forbidden_external_a_block_subflows),
            "forbidden_external_a_block_subflows": (
                forbidden_external_a_block_subflows
            ),
            "satisfied": not bool(forbidden_external_a_block_subflows),
        },
        "active_compatibility_removal_blocker_count_is_zero": {
            "expected": 0,
            "actual": len(concrete_compatibility_blockers),
            "satisfied": not bool(concrete_compatibility_blockers),
        },
        "open_ended_next_optimization_recommendations_allowed": {
            "expected": False,
            "actual": bool(
                A_BLOCK_FINAL_LANDING_POLICY["completion_gate"].get(
                    "open_ended_next_optimization_recommendations_allowed",
                    False,
                )
            ),
            "satisfied": not bool(
                A_BLOCK_FINAL_LANDING_POLICY["completion_gate"].get(
                    "open_ended_next_optimization_recommendations_allowed",
                    False,
                )
            ),
        },
    }
    concrete_failing_gates = [
        gate_name
        for gate_name, gate_evidence in completion_gate_evidence.items()
        if not bool(gate_evidence.get("satisfied", False))
    ]
    current_explicit_next_step = (
        _as_text(
            terminal_stop_condition.get(
                "current_explicit_next_step_when_satisfied", "none"
            ),
            default="none",
        )
        if completion_gate_satisfied
        else "resolve_named_a_block_blockers"
    )
    concrete_followup_items = [] if completion_gate_satisfied else list(blockers)
    return {
        "schema_version": "paper_stage_v2_a_block_landing_status_v1",
        "status_name": A_BLOCK_FINAL_LANDING_POLICY["status_name"],
        "scope": A_BLOCK_FINAL_LANDING_POLICY["scope"],
        "completion_gate_satisfied": completion_gate_satisfied,
        "followup_required": bool(concrete_followup_items),
        "current_explicit_next_step": current_explicit_next_step,
        "concrete_followup_items": concrete_followup_items,
        "concrete_failing_gates": concrete_failing_gates,
        "completion_gate_evidence": completion_gate_evidence,
        "terminal_next_step_policy": {
            "status": _as_text(terminal_stop_condition.get("status", "")),
            "stop_condition_satisfied": bool(completion_gate_satisfied),
            "current_explicit_next_step": current_explicit_next_step,
            "followup_required": bool(concrete_followup_items),
            "allowed_followup_sources": list(
                A_BLOCK_FINAL_LANDING_POLICY["allowed_followup_sources"]
            ),
            "report_only_when_satisfied": list(
                terminal_stop_condition.get("report_only", [])
            ),
            "forbidden_report_items": list(
                terminal_stop_condition.get("forbidden_report_items", [])
            ),
            "generic_next_step_advice_allowed": bool(
                non_actionable_policy.get("generic_next_step_advice_allowed", False)
            ),
            "requires_named_gate_or_blocker": bool(
                non_actionable_policy.get("requires_named_gate_or_blocker", False)
            ),
        },
        "non_actionable_followup_suppressed": (
            bool(completion_gate_satisfied)
            and not bool(
                non_actionable_policy.get("generic_next_step_advice_allowed", False)
            )
        ),
        "external_subflow_order": list(A_BLOCK_EXTERNAL_SUBFLOW_ORDER),
        "completed_external_subflows": [
            subflow_id
            for subflow_id in A_BLOCK_EXTERNAL_SUBFLOW_ORDER
            if subflow_id in completed_business_ids
        ],
        "missing_completed_external_subflows": missing_completed,
        "persisted_external_subflow_order": persisted_external_ids,
        "codex_planner_is_next_external_subflow": codex_planner_is_next,
        "legacy_a_block_rows_persisted_in_external_ledger": bool(
            forbidden_external_a_block_subflows
        ),
        "forbidden_external_a_block_subflows": forbidden_external_a_block_subflows,
        "compatibility_mirror_subflows": compatibility_mirror_ids,
        "compatibility_outputs_allowed_only_as_temporary_shims": True,
        "open_ended_next_optimization_recommendations_allowed": bool(
            A_BLOCK_FINAL_LANDING_POLICY["completion_gate"].get(
                "open_ended_next_optimization_recommendations_allowed",
                False,
            )
        ),
        "generic_next_step_advice_allowed": bool(
            A_BLOCK_FINAL_LANDING_POLICY["non_actionable_recommendation_policy"].get(
                "generic_next_step_advice_allowed",
                False,
            )
        ),
        "allowed_followup_sources": list(
            A_BLOCK_FINAL_LANDING_POLICY["allowed_followup_sources"]
        ),
        "potential_compatibility_removal_candidates": (
            potential_compatibility_removal_candidates
        ),
        "compatibility_consumer_audit_status": (
            compatibility_consumer_audit["consumer_audit_status"]
        ),
        "internal_compatibility_consumers": internal_compatibility_consumers,
        "compatibility_removal_candidate_count": len(
            potential_compatibility_removal_candidates
        ),
        "concrete_compatibility_blockers": concrete_compatibility_blockers,
        "compatibility_removal_blocker_count": len(concrete_compatibility_blockers),
        "canonical_replacement_fields": {
            key: list(value)
            for key, value in A_BLOCK_CANONICAL_REPLACEMENT_FIELDS.items()
        },
        "blockers": blockers,
        "terminal_stop_condition": dict(terminal_stop_condition),
        "non_actionable_recommendation_policy": dict(non_actionable_policy),
        "terminal_response_policy": A_BLOCK_FINAL_LANDING_POLICY[
            "terminal_response_policy"
        ],
    }


def _build_terminal_report(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]] | None = None,
    reason: str,
    success: bool,
    published: bool,
    gate_decision: str,
    publish_blocked_reason: str,
    publish_blocking_issue_count: int,
    paper_source_mode: str,
    effective_paper_path: Path,
    has_promoted_canonical_paper: bool,
    has_compiled_paper: bool,
) -> dict[str, Any]:
    citation_summary = _citation_verification_status_summary(paths)
    page_budget_record_path = Path(paths["page_budget_record_path"])
    figure_inventory_path = Path(paths["writeup_inputs_figure_inventory_path"])
    table_inventory_path = Path(paths["writeup_inputs_table_inventory_path"])
    page_budget_record_payload = (
        _read_json_payload(page_budget_record_path)
        if page_budget_record_path.exists()
        else {}
    )
    figure_inventory_payload = (
        _read_json_payload(figure_inventory_path) if figure_inventory_path.exists() else {}
    )
    table_inventory_payload = (
        _read_json_payload(table_inventory_path) if table_inventory_path.exists() else {}
    )
    approved_main_figure_count = int(
        figure_inventory_payload.get("approved_main_figure_count", 0) or 0
    )
    approved_appendix_figure_count = len(
        _string_list(figure_inventory_payload.get("appendix_figures", []))
    )
    approved_main_table_count = int(
        table_inventory_payload.get("approved_main_table_count", 0) or 0
    )
    approved_appendix_table_count = len(
        _string_list(table_inventory_payload.get("appendix_tables", []))
    )
    active_paper_path = (
        str(effective_paper_path.resolve()) if effective_paper_path.exists() else ""
    )
    canonical_paper_path = (
        str(Path(paths["paper_path"]).resolve())
        if (has_promoted_canonical_paper or has_compiled_paper)
        and Path(paths["paper_path"]).exists()
        else ""
    )
    canonical_pdf_path = (
        str(Path(paths["pdf_path"]).resolve())
        if has_compiled_paper and Path(paths["pdf_path"]).exists()
        else ""
    )
    promote_record_path = (
        str(Path(paths["promote_record_path"]).resolve())
        if Path(paths["promote_record_path"]).exists()
        else ""
    )
    compile_record_path = (
        str(Path(paths["compile_record_path"]).resolve())
        if Path(paths["compile_record_path"]).exists()
        else ""
    )
    resolved_gate_decision = _as_text(
        gate_decision,
        default=("published" if bool(success) and bool(published) else ""),
    )
    resolved_reason = _as_text(reason, default=PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY)
    resolved_publish_blocked_reason = _as_text(publish_blocked_reason)
    resolved_publish_blocking_issue_count = int(publish_blocking_issue_count or 0)
    failed_subflows = [
        _as_text(item.get("subflow_id", ""))
        for item in list(subflow_states or [])
        if _as_text(item.get("status", "")) == "failed"
        and _as_text(item.get("subflow_id", ""))
    ]
    failed_business_subflows = [
        _as_text(item.get("subflow_id", ""))
        for item in list(subflow_states or [])
        if _as_text(item.get("phase_kind", "")) == "business"
        and _as_text(item.get("status", "")) == "failed"
        and _as_text(item.get("subflow_id", ""))
    ]
    failed_compatibility_mirror_subflows = [
        _as_text(item.get("subflow_id", ""))
        for item in list(subflow_states or [])
        if _as_text(item.get("phase_kind", "")) == "compatibility"
        and (
            bool(item.get("compatibility_mirror_only"))
            or _as_text(item.get("compatibility_status", ""))
            == "temporary_legacy_a_block_status_row"
        )
        and _as_text(item.get("status", "")) == "failed"
        and _as_text(item.get("subflow_id", ""))
    ]
    route_audit_expected_but_missing = (
        not bool(success)
        and bool(
            [
                item
                for item in list(subflow_states or [])
                if _as_text(item.get("subflow_id", "")) == "route_audit"
                and bool(item.get("implemented"))
            ]
        )
        and not Path(paths["route_audit_path"]).exists()
    )
    publish_gate_expected_but_missing = (
        not bool(success)
        and bool(
            [
                item
                for item in list(subflow_states or [])
                if _as_text(item.get("subflow_id", "")) == "gate_results_publish_status"
                and bool(item.get("implemented"))
            ]
        )
        and not Path(paths["publish_gate_path"]).exists()
    )
    has_unresolved_issues = (
        not bool(success)
        or bool(resolved_publish_blocked_reason)
        or resolved_publish_blocking_issue_count > 0
        or bool(failed_subflows)
        or route_audit_expected_but_missing
        or publish_gate_expected_but_missing
        or resolved_gate_decision == "upstream_rework_required"
    )
    a_block_landing_status = _build_a_block_landing_status(subflow_states)
    return {
        "final_decision": resolved_gate_decision,
        "final_reason": resolved_reason,
        "a_block_landing_status": a_block_landing_status,
        "active_canonical_version": {
            "paper_source_mode": str(paper_source_mode or "").strip(),
            "active_paper_path": active_paper_path,
            "active_paper_sha256": _sha256_file(Path(active_paper_path))
            if active_paper_path
            else "",
            "canonical_paper_path": canonical_paper_path,
            "canonical_paper_sha256": _sha256_file(Path(canonical_paper_path))
            if canonical_paper_path
            else "",
            "canonical_pdf_path": canonical_pdf_path,
            "canonical_pdf_sha256": _sha256_file(Path(canonical_pdf_path))
            if canonical_pdf_path
            else "",
            "promote_record_path": promote_record_path,
            "promote_record_sha256": _sha256_file(Path(promote_record_path))
            if promote_record_path
            else "",
            "compile_record_path": compile_record_path,
            "compile_record_sha256": _sha256_file(Path(compile_record_path))
            if compile_record_path
            else "",
        },
        "final_body_citation_count": citation_summary[
            "body_distinct_citation_count"
        ],
        "body_citation_summary": {
            "citation_verification_verdict_path": citation_summary[
                "citation_verification_verdict_path"
            ],
            "citation_rebalance_plan_path": citation_summary[
                "citation_rebalance_plan_path"
            ],
            "review_verdict": citation_summary["review_verdict"],
            "issue_count": citation_summary["issue_count"],
            "blocking_issue_count": citation_summary["blocking_issue_count"],
            "issue_ids": list(citation_summary["issue_ids"]),
            "body_distinct_citation_count": citation_summary[
                "body_distinct_citation_count"
            ],
            "body_distinct_citation_count_minimum": citation_summary[
                "body_distinct_citation_count_minimum"
            ],
            "cited_body_sections": list(
                citation_summary["cited_body_sections"]
            ),
            "mutation_performed": bool(citation_summary["mutation_performed"]),
            "summary": citation_summary["summary"],
        },
        "final_page_budget_result": {
            "page_budget_record_path": str(page_budget_record_path.resolve())
            if page_budget_record_path.exists()
            else "",
            "page_budget_status": _as_text(
                page_budget_record_payload.get("page_budget_status", "")
            ),
            "blocked_reason": _as_text(
                page_budget_record_payload.get("blocked_reason", "")
            ),
            "main_text_page_target": int(
                page_budget_record_payload.get("main_text_page_target", 0) or 0
            ),
            "actual_main_page_count": int(
                page_budget_record_payload.get("actual_main_page_count", 0) or 0
            ),
        },
        "final_artifact_coverage_summary": {
            "figure_inventory_path": str(figure_inventory_path.resolve())
            if figure_inventory_path.exists()
            else "",
            "table_inventory_path": str(table_inventory_path.resolve())
            if table_inventory_path.exists()
            else "",
            "approved_main_figure_count": approved_main_figure_count,
            "approved_appendix_figure_count": approved_appendix_figure_count,
            "approved_main_table_count": approved_main_table_count,
            "approved_appendix_table_count": approved_appendix_table_count,
            "main_artifact_count": (
                approved_main_figure_count + approved_main_table_count
            ),
            "appendix_artifact_count": (
                approved_appendix_figure_count + approved_appendix_table_count
            ),
            "artifact_inventory_complete": bool(
                figure_inventory_path.exists() and table_inventory_path.exists()
            ),
        },
        "unresolved_issues": {
            "publish_blocking_issue_count": resolved_publish_blocking_issue_count,
            "publish_blocked_reason": resolved_publish_blocked_reason,
            "failed_subflows": failed_subflows,
            "failed_business_subflows": failed_business_subflows,
            "failed_compatibility_mirror_subflows": (
                failed_compatibility_mirror_subflows
            ),
            "failure_reason": resolved_reason if not bool(success) else "",
            "route_audit_expected_but_missing": route_audit_expected_but_missing,
            "publish_gate_expected_but_missing": publish_gate_expected_but_missing,
            "has_unresolved_issues": has_unresolved_issues,
        },
    }


def _build_route_audit_payload(
    *,
    paths: dict[str, Path],
    route_audit_status: str = "",
    route_audit_path: str = "",
    publish_bundle_path: str = "",
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
) -> dict[str, Any]:
    normalized_route_audit_status = str(route_audit_status or "").strip()
    normalized_route_audit_path = str(route_audit_path or "").strip()
    normalized_publish_bundle_path = str(publish_bundle_path or "").strip()
    normalized_record_path = str(review_blocked_patch_record_path or "").strip()
    normalized_contract_path = str(review_blocked_patch_contract_path or "").strip()

    if not normalized_route_audit_status and normalized_publish_bundle_path:
        normalized_route_audit_status = "completed"

    if normalized_route_audit_path:
        route_audit_payload = _read_json_payload(Path(normalized_route_audit_path))
        if (
            route_audit_payload.get("schema_version")
            == PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION
        ):
            return route_audit_payload

    if not normalized_route_audit_status:
        return {
            "status": "not_run",
            "route_audit_status": "not_run",
            "route_audit_path": "",
            "publish_bundle_path": "",
            "publish_gate_output_path": "",
            "review_blocked_patch_record_path": "",
            "review_blocked_patch_contract_path": "",
            "input_dependencies": [],
            "conditional_input_dependencies": [],
            "visible_input_paths": [],
            "visible_output_paths": [],
            "review_verdict": "",
            "patch_required": False,
            "issue_count": 0,
            "blocking_issue_count": 0,
            "review_blocked_patch_record_sha256": "",
            "review_blocked_patch_contract_sha256": "",
            "pdf_review_bundle_sha256": "",
            "review_verdict_sha256": "",
            "review_issue_packet_sha256": "",
            "compile_record_sha256": "",
            "page_budget_record_sha256": "",
            "reviewed_paper_sha256": "",
            "reviewed_pdf_sha256": "",
            "notes": [
                "Pre-publish route audit was not materialized in this run.",
            ],
        }

    bundle_payload = (
        _read_json_payload(Path(normalized_publish_bundle_path))
        if normalized_publish_bundle_path
        else {}
    )
    record_payload = (
        _read_json_payload(Path(normalized_record_path)) if normalized_record_path else {}
    )
    if not normalized_record_path and Path(paths["review_blocked_patch_record_path"]).exists():
        normalized_record_path = str(paths["review_blocked_patch_record_path"])
        record_payload = _read_json_payload(Path(normalized_record_path))
    if not normalized_contract_path and Path(paths["review_blocked_patch_contract_path"]).exists():
        normalized_contract_path = str(paths["review_blocked_patch_contract_path"])

    return {
        "status": normalized_route_audit_status,
        "route_audit_status": normalized_route_audit_status,
        "route_audit_path": normalized_route_audit_path,
        "publish_bundle_path": normalized_publish_bundle_path,
        "publish_gate_output_path": str(
            bundle_payload.get("publish_gate_output_path", "") or ""
        ),
        "review_blocked_patch_record_path": normalized_record_path,
        "review_blocked_patch_contract_path": normalized_contract_path,
        "input_dependencies": _string_list(bundle_payload.get("input_dependencies", [])),
        "conditional_input_dependencies": _string_list(
            bundle_payload.get("conditional_input_dependencies", [])
        ),
        "visible_input_paths": _string_list(bundle_payload.get("visible_input_paths", [])),
        "visible_output_paths": _string_list(bundle_payload.get("visible_output_paths", [])),
        "review_verdict": str(record_payload.get("review_verdict", "") or ""),
        "patch_required": bool(record_payload.get("patch_required", False)),
        "issue_count": int(record_payload.get("issue_count", 0) or 0),
        "blocking_issue_count": int(
            record_payload.get("blocking_issue_count", 0) or 0
        ),
        "review_blocked_patch_record_sha256": str(
            bundle_payload.get("review_blocked_patch_record_sha256", "") or ""
        ),
        "review_blocked_patch_contract_sha256": str(
            bundle_payload.get("review_blocked_patch_contract_sha256", "") or ""
        ),
        "pdf_review_bundle_sha256": str(bundle_payload.get("pdf_review_bundle_sha256", "") or ""),
        "review_verdict_sha256": str(bundle_payload.get("review_verdict_sha256", "") or ""),
        "review_issue_packet_sha256": str(
            bundle_payload.get("review_issue_packet_sha256", "") or ""
        ),
        "compile_record_sha256": str(bundle_payload.get("compile_record_sha256", "") or ""),
        "page_budget_record_sha256": str(
            bundle_payload.get("page_budget_record_sha256", "") or ""
        ),
        "reviewed_paper_sha256": str(bundle_payload.get("reviewed_paper_sha256", "") or ""),
        "reviewed_pdf_sha256": str(bundle_payload.get("reviewed_pdf_sha256", "") or ""),
        "notes": _string_list(bundle_payload.get("notes", []))
        or [
            "Pre-publish route audit reused the frozen publish bundle boundary.",
        ],
    }


def build_io_contract(
    paths: dict[str, Path],
    *,
    implemented_subflow_ids: set[str] | None = None,
    materialized_output_files: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    implemented_ids = set(implemented_subflow_ids or set())
    output_files = materialized_output_files or {}
    subflows: list[dict[str, Any]] = []
    for index, spec in enumerate(BUSINESS_SUBFLOW_SPECS, start=1):
        entry = {
            "order": index,
            "subflow_id": spec["subflow_id"],
            "display_name": spec["display_name"],
            "input_dependencies": list(spec["input_dependencies"]),
            "expected_outputs": list(spec["expected_outputs"]),
            "status_file": _string_path(paths["subflows_path"]),
            "bundle_file": _string_path(paths[spec["bundle_key"]]),
            "implemented": spec["subflow_id"] in implemented_ids,
        }
        conditional_input_dependencies = spec.get("conditional_input_dependencies", [])
        if conditional_input_dependencies:
            entry["conditional_input_dependencies"] = list(
                conditional_input_dependencies
            )
        compatibility_input_dependencies = spec.get(
            "compatibility_input_dependencies", []
        )
        if compatibility_input_dependencies:
            entry["compatibility_input_dependencies"] = list(
                compatibility_input_dependencies
            )
        conditional_expected_outputs = spec.get("conditional_expected_outputs", [])
        if conditional_expected_outputs:
            entry["conditional_expected_outputs"] = list(conditional_expected_outputs)
        compatibility_expected_outputs = spec.get("compatibility_expected_outputs", [])
        if compatibility_expected_outputs:
            entry["compatibility_expected_outputs"] = list(
                compatibility_expected_outputs
            )
        if spec["subflow_id"] in output_files:
            entry["output_files"] = list(output_files[spec["subflow_id"]])
        auxiliary_bundle_keys = spec.get("auxiliary_bundle_keys", [])
        if auxiliary_bundle_keys:
            entry["auxiliary_bundle_files"] = [
                _string_path(paths[key]) for key in auxiliary_bundle_keys
            ]
        subflows.append(entry)

    return {
        "schema_version": PAPER_STAGE_V2_IO_CONTRACT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "a_block_contract": {
            "schema_version": PAPER_STAGE_V2_A_BLOCK_CONTRACT_SCHEMA_VERSION,
            "external_subflow_order": list(A_BLOCK_EXTERNAL_SUBFLOW_ORDER),
            "final_landing_policy": deepcopy(A_BLOCK_FINAL_LANDING_POLICY),
            "compatibility_aliases": [
                deepcopy(alias) for alias in A_BLOCK_COMPATIBILITY_ALIASES
            ],
        },
        "subflow_count": len(subflows),
        "subflows": subflows,
    }


def build_placeholder_bundle_payload(
    *,
    bundle_path: Path,
    subflow_id: str,
    display_name: str,
    status_file: Path,
    input_dependencies: list[str],
    expected_outputs: list[str],
    conditional_input_dependencies: list[str] | None = None,
    conditional_expected_outputs: list[str] | None = None,
) -> dict[str, Any]:
    payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": subflow_id,
        "display_name": display_name,
        "bundle_path": str(bundle_path),
        "status_file": str(status_file),
        "implemented": False,
        "input_dependencies": list(input_dependencies),
        "expected_outputs": list(expected_outputs),
        "notes": [
            "Scaffold-only placeholder bundle.",
            "This bundle defines the future IO boundary but contains no production logic yet.",
        ],
    }
    if conditional_input_dependencies:
        payload["conditional_input_dependencies"] = list(conditional_input_dependencies)
    if conditional_expected_outputs:
        payload["conditional_expected_outputs"] = list(conditional_expected_outputs)
    return payload

def build_initial_subflow_states(paths: dict[str, Path]) -> list[dict[str, Any]]:
    now = utc_now_iso()
    states: list[dict[str, Any]] = []

    for spec in SYSTEM_SUBFLOW_SPECS:
        states.append(
            {
                "subflow_id": spec["subflow_id"],
                "display_name": spec["display_name"],
                "phase_kind": "system",
                "status": "completed",
                "started_at": now,
                "finished_at": now,
                "inputs_ready": True,
                "outputs_present": True,
                "implemented": True,
                "notes": [
                    "Initialized by the V2 scaffold runner.",
                ],
                "bundle_file": "",
                "status_file": str(paths["subflows_path"]),
                "output_files": [],
            }
        )

    for spec in BUSINESS_SUBFLOW_SPECS:
        states.append(
            {
                "subflow_id": spec["subflow_id"],
                "display_name": spec["display_name"],
                "phase_kind": "business",
                "status": "not_implemented",
                "started_at": "",
                "finished_at": "",
                "inputs_ready": False,
                "outputs_present": False,
                "implemented": False,
                "notes": [
                    "Reserved for later incremental implementation.",
                ],
                "bundle_file": str(paths[spec["bundle_key"]]),
                "status_file": str(paths["subflows_path"]),
                "output_files": [],
            }
        )

    return states


def update_subflow_state(
    subflow_states: list[dict[str, Any]],
    *,
    subflow_id: str,
    status: str,
    inputs_ready: bool,
    outputs_present: bool,
    implemented: bool,
    notes: list[str] | None = None,
    output_files: list[str] | None = None,
    started_at: str | None = None,
    finished_at: str | None = None,
    extra_fields: dict[str, Any] | None = None,
    paths: dict[str, Path] | None = None,
) -> list[dict[str, Any]]:
    updated_states = deepcopy(subflow_states)
    matched = False
    for row in updated_states:
        if row.get("subflow_id") != subflow_id:
            continue
        matched = True
        row["status"] = str(status or row.get("status", ""))
        row["inputs_ready"] = bool(inputs_ready)
        row["outputs_present"] = bool(outputs_present)
        row["implemented"] = bool(implemented)
        row["notes"] = list(notes or row.get("notes", []))
        row["output_files"] = list(output_files or [])
        if started_at is not None:
            row["started_at"] = str(started_at or "")
        if finished_at is not None:
            row["finished_at"] = str(finished_at or "")
        if subflow_id in LEGACY_A_BLOCK_COMPATIBILITY_SPECS_BY_ID:
            spec = LEGACY_A_BLOCK_COMPATIBILITY_SPECS_BY_ID[subflow_id]
            mirror_metadata = _legacy_a_block_mirror_spec_metadata(
                subflow_id=subflow_id,
                spec=spec,
            )
            canonical_owner = _as_text(
                mirror_metadata.get("canonical_owner_subflow_id", "")
            )
            row.setdefault("compatibility_mirror_only", True)
            row.update(mirror_metadata)
            row.update(
                _legacy_a_block_deprecation_metadata(
                    subflow_id=subflow_id,
                    canonical_owner=canonical_owner,
                )
            )
            row.update(_legacy_a_block_output_metadata(row.get("output_files", [])))
        if extra_fields:
            row.update(deepcopy(extra_fields))
        break
    if not matched and subflow_id in LEGACY_A_BLOCK_COMPATIBILITY_SPECS_BY_ID:
        row = _legacy_a_block_compatibility_row(paths=paths, subflow_id=subflow_id)
        row["status"] = str(status or row.get("status", ""))
        row["inputs_ready"] = bool(inputs_ready)
        row["outputs_present"] = bool(outputs_present)
        row["implemented"] = bool(implemented)
        row["notes"] = list(notes or row.get("notes", []))
        row["output_files"] = list(output_files or [])
        row.update(_legacy_a_block_output_metadata(row.get("output_files", [])))
        if started_at is not None:
            row["started_at"] = str(started_at or "")
        if finished_at is not None:
            row["finished_at"] = str(finished_at or "")
        if extra_fields:
            row.update(deepcopy(extra_fields))
        updated_states.append(row)
    return updated_states


def build_status_payload(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    success: bool = False,
    reason: str = PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY,
    published: bool = False,
    promote_status: str = "",
    promote_blocked_reason: str = "",
    page_budget_status: str = "",
    page_budget_blocked_reason: str = "",
    light_content_review_status: str = "",
    light_content_review_blocked_reason: str = "",
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
    route_audit_path: str = "",
    publish_bundle_path: str = "",
    route_audit_status: str = "",
    publish_gate_path: str = "",
    gate_decision: str = "",
    publish_blocked_reason: str = "",
    publish_blocking_issue_count: int = 0,
) -> dict[str, Any]:
    states = deepcopy(subflow_states)
    completed_count = sum(1 for item in states if item.get("status") == "completed")
    not_implemented_count = sum(
        1 for item in states if item.get("status") == "not_implemented"
    )
    business_states, completed_business_states, implemented_business_states = (
        _business_subflow_state_groups(states)
    )
    (
        compatibility_mirror_states,
        completed_compatibility_mirror_states,
        failed_compatibility_mirror_states,
    ) = _compatibility_mirror_state_groups(states)
    paper_materialization = _paper_materialization_summary(
        paths=paths,
        business_states=business_states,
        completed_business_states=completed_business_states,
    )
    promote_row = next(
        (
            item
            for item in business_states
            if str(item.get("subflow_id", "") or "") == "promote"
        ),
        {},
    )
    resolved_promote_status = str(
        promote_status or promote_row.get("status", "") or ""
    ).strip()
    resolved_promote_blocked_reason = str(
        promote_blocked_reason if resolved_promote_status == "blocked" else ""
    ).strip()
    page_budget_row = next(
        (
            item
            for item in business_states
            if str(item.get("subflow_id", "") or "") == "page_budget_adjustment_loop"
        ),
        {},
    )
    resolved_page_budget_status = str(
        page_budget_status or page_budget_row.get("status", "") or ""
    ).strip()
    resolved_page_budget_blocked_reason = str(
        page_budget_blocked_reason if resolved_page_budget_status == "blocked" else ""
    ).strip()
    light_content_review_row = next(
        (
            item
            for item in business_states
            if str(item.get("subflow_id", "") or "") == "light_content_review"
        ),
        {},
    )
    resolved_light_content_review_status = str(
        light_content_review_status
        or light_content_review_row.get("status", "")
        or ""
    ).strip()
    resolved_light_content_review_blocked_reason = str(
        (
            light_content_review_blocked_reason
            if resolved_light_content_review_status == "blocked"
            else ""
        )
    ).strip()
    render_capture_row = next(
        (
            item
            for item in business_states
            if str(item.get("subflow_id", "") or "") == "render_capture"
        ),
        {},
    )
    resolved_render_capture_status = str(
        render_capture_row.get("status", "") or ""
    ).strip()
    pdf_review_row = next(
        (
            item
            for item in business_states
            if str(item.get("subflow_id", "") or "") == "pdf_review"
        ),
        {},
    )
    resolved_pdf_review_status = str(pdf_review_row.get("status", "") or "").strip()
    blocked_business_states = [
        item for item in business_states if item.get("status") == "blocked"
    ]
    not_implemented_business_subflow_count = sum(
        1 for item in business_states if item.get("status") == "not_implemented"
    )
    has_compiled_paper = bool(paper_materialization["has_compiled_paper"])
    has_promoted_canonical_paper = bool(
        paper_materialization["has_promoted_canonical_paper"]
    )
    effective_paper_path = Path(paper_materialization["effective_paper_path"])
    paper_source_mode = str(paper_materialization["paper_source_mode"] or "")
    resolved_review_blocked_patch_record_path = str(
        review_blocked_patch_record_path or ""
    ).strip()
    resolved_review_blocked_patch_contract_path = str(
        review_blocked_patch_contract_path or ""
    ).strip()
    resolved_route_audit_path = str(route_audit_path or "").strip()
    resolved_publish_bundle_path = str(publish_bundle_path or "").strip()
    resolved_route_audit_status = str(route_audit_status or "").strip()
    if not resolved_route_audit_status and resolved_publish_bundle_path:
        resolved_route_audit_status = "completed"
    current_phase = _current_phase(
        success=bool(success),
        published=bool(published),
        gate_decision=str(gate_decision or "").strip(),
        completed_business_states=completed_business_states,
    )
    not_implemented_business_subflow_count = sum(
        1 for item in business_states if item.get("status") == "not_implemented"
    )
    notes = (
        [
            "Implemented business subflows: "
            + ", ".join(
                str(item.get("subflow_id", "") or "")
                for item in implemented_business_states
            )
            + ".",
            (
                "Gate-blocked business subflows: "
                + ", ".join(
                    str(item.get("subflow_id", "") or "")
                    for item in blocked_business_states
                )
                + "."
            )
            if blocked_business_states
            else "No implemented business subflow is currently gate-blocked.",
            (
                "Final publish gate passed and the canonical V2 paper/PDF is release-authorized."
                if bool(success) and bool(published)
                else (
                    "Final publish gate escalated the run to upstream rework before publication."
                    if str(gate_decision or "").strip()
                    == "upstream_rework_required"
                    else (
                    "Final publish gate withheld publication on the canonical V2 paper/PDF."
                    if str(gate_decision or "").strip() == "publish_blocked"
                    else (
                        "Remaining downstream subflows remain scaffold-only."
                        if not_implemented_business_subflow_count > 0
                        else "All currently declared V2 business subflows are implemented."
                    )
                    )
                )
            ),
        ]
        if implemented_business_states
        else [
            "The V2 stage is connected and returns scaffold-only status.",
            "No paper-generation business subflow has been implemented in this round.",
        ]
    )
    terminal_report = _build_terminal_report(
        paths=paths,
        subflow_states=states,
        reason=str(reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY),
        success=bool(success),
        published=bool(published),
        gate_decision=str(gate_decision or "").strip(),
        publish_blocked_reason=str(publish_blocked_reason or "").strip(),
        publish_blocking_issue_count=int(publish_blocking_issue_count or 0),
        paper_source_mode=paper_source_mode,
        effective_paper_path=effective_paper_path,
        has_promoted_canonical_paper=has_promoted_canonical_paper,
        has_compiled_paper=has_compiled_paper,
    )
    citation_summary = _citation_verification_status_summary(paths)
    content_review_summary = _content_review_status_summary(paths)
    return {
        "schema_version": PAPER_STAGE_V2_STATUS_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "success": bool(success),
        "reason": str(reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY),
        "published": bool(published),
        "project_dir": str(paths["project_dir"]),
        "paper_path": str(effective_paper_path),
        "pdf_path": str(paths["pdf_path"]) if has_compiled_paper else "",
        "manifest_path": str(paths["manifest_path"]),
        "subflow_status_path": str(paths["subflows_path"]),
        "io_contract_path": str(paths["io_contract_path"]),
        "paper_source_mode": paper_source_mode,
        "counts": {
            "subflow_count": len(states),
            "completed_count": completed_count,
            "not_implemented_count": not_implemented_count,
            "business_subflow_count": len(business_states),
            "implemented_business_subflow_count": len(implemented_business_states),
            "completed_business_subflow_count": len(completed_business_states),
            "not_implemented_business_subflow_count": (
                not_implemented_business_subflow_count
            ),
            "compatibility_mirror_count": len(compatibility_mirror_states),
            "completed_compatibility_mirror_count": len(
                completed_compatibility_mirror_states
            ),
            "failed_compatibility_mirror_count": len(
                failed_compatibility_mirror_states
            ),
        },
        "current_phase": current_phase,
        "implemented_subflows": [
            str(item.get("subflow_id", "") or "")
            for item in implemented_business_states
        ],
        "paper_stage_v2_citation_verification_verdict": citation_summary[
            "review_verdict"
        ],
        "paper_stage_v2_citation_verification_verdict_path": citation_summary[
            "citation_verification_verdict_path"
        ],
        "paper_stage_v2_citation_rebalance_plan_path": citation_summary[
            "citation_rebalance_plan_path"
        ],
        "paper_stage_v2_citation_verification_issue_count": citation_summary[
            "issue_count"
        ],
        "paper_stage_v2_citation_verification_blocking_issue_count": (
            citation_summary["blocking_issue_count"]
        ),
        "paper_stage_v2_citation_verification_issue_ids": list(
            citation_summary["issue_ids"]
        ),
        "paper_stage_v2_body_distinct_citation_count": citation_summary[
            "body_distinct_citation_count"
        ],
        "paper_stage_v2_body_distinct_citation_count_minimum": citation_summary[
            "body_distinct_citation_count_minimum"
        ],
        "paper_stage_v2_cited_body_sections": list(
            citation_summary["cited_body_sections"]
        ),
        "paper_stage_v2_citation_rebalance_mutation_performed": bool(
            citation_summary["mutation_performed"]
        ),
        "paper_stage_v2_citation_verification_summary": citation_summary["summary"],
        "paper_stage_v2_content_review_verdict": content_review_summary[
            "review_verdict"
        ],
        "paper_stage_v2_content_review_verdict_path": content_review_summary[
            "content_review_verdict_path"
        ],
        "paper_stage_v2_content_review_issue_packet_path": content_review_summary[
            "content_review_issue_packet_path"
        ],
        "paper_stage_v2_content_review_issue_count": content_review_summary[
            "issue_count"
        ],
        "paper_stage_v2_content_review_blocking_issue_count": (
            content_review_summary["blocking_issue_count"]
        ),
        "paper_stage_v2_content_review_issue_ids": list(
            content_review_summary["issue_ids"]
        ),
        "paper_stage_v2_content_review_summary": content_review_summary["summary"],
        "compatibility_mirror_subflows": [
            str(item.get("subflow_id", "") or "")
            for item in compatibility_mirror_states
        ],
        "promote_status": resolved_promote_status,
        "promote_blocked_reason": resolved_promote_blocked_reason,
        "page_budget_status": resolved_page_budget_status,
        "page_budget_blocked_reason": resolved_page_budget_blocked_reason,
        "light_content_review_status": resolved_light_content_review_status,
        "light_content_review_blocked_reason": (
            resolved_light_content_review_blocked_reason
        ),
        "render_capture_status": resolved_render_capture_status,
        "pdf_review_status": resolved_pdf_review_status,
        "review_blocked_patch_record_path": resolved_review_blocked_patch_record_path,
        "review_blocked_patch_contract_path": (
            resolved_review_blocked_patch_contract_path
        ),
        "route_audit_path": resolved_route_audit_path,
        "publish_bundle_path": resolved_publish_bundle_path,
        "route_audit_status": resolved_route_audit_status,
        "publish_gate_path": str(publish_gate_path or ""),
        "gate_decision": str(gate_decision or ""),
        "publish_blocked_reason": str(publish_blocked_reason or ""),
        "publish_blocking_issue_count": int(publish_blocking_issue_count or 0),
        "terminal_report": terminal_report,
        "notes": notes,
    }


def build_audit_payload(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    success: bool = False,
    reason: str = PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY,
    published: bool = False,
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
    route_audit_path: str = "",
    publish_bundle_path: str = "",
    route_audit_status: str = "",
    publish_gate_path: str = "",
    gate_decision: str = "",
    publish_blocked_reason: str = "",
    publish_blocking_issue_count: int = 0,
    status_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    states = deepcopy(subflow_states)
    business_states, completed_business_states, implemented_business_states = (
        _business_subflow_state_groups(states)
    )
    (
        compatibility_mirror_states,
        completed_compatibility_mirror_states,
        failed_compatibility_mirror_states,
    ) = _compatibility_mirror_state_groups(states)
    paper_materialization = _paper_materialization_summary(
        paths=paths,
        business_states=business_states,
        completed_business_states=completed_business_states,
    )
    blocked_business_states = [
        item for item in business_states if item.get("status") == "blocked"
    ]
    not_implemented_business_subflow_count = sum(
        1 for item in business_states if item.get("status") == "not_implemented"
    )
    timeline = []
    for item in states:
        timeline.append(
            {
                "step": str(item.get("subflow_id", "") or ""),
                "phase_kind": str(item.get("phase_kind", "") or ""),
                "status": str(item.get("status", "") or ""),
                "timestamp": str(
                    item.get("finished_at", "") or item.get("started_at", "") or ""
                ),
            }
        )

    resolved_gate_decision = str(gate_decision or "").strip()
    resolved_publish_bundle_path = str(publish_bundle_path or "").strip()
    resolved_route_audit_status = str(route_audit_status or "").strip()
    if not resolved_route_audit_status and resolved_publish_bundle_path:
        resolved_route_audit_status = "completed"
    route_audit_payload = _build_route_audit_payload(
        paths=paths,
        route_audit_status=resolved_route_audit_status,
        route_audit_path=route_audit_path,
        publish_bundle_path=resolved_publish_bundle_path,
        review_blocked_patch_record_path=review_blocked_patch_record_path,
        review_blocked_patch_contract_path=review_blocked_patch_contract_path,
    )
    provided_terminal_report = (
        dict(status_payload.get("terminal_report", {}))
        if isinstance(status_payload, dict)
        and isinstance(status_payload.get("terminal_report", {}), dict)
        else {}
    )
    terminal_report = provided_terminal_report or _build_terminal_report(
        paths=paths,
        subflow_states=states,
        reason=str(reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY),
        success=bool(success),
        published=bool(published),
        gate_decision=resolved_gate_decision,
        publish_blocked_reason=str(publish_blocked_reason or "").strip(),
        publish_blocking_issue_count=int(publish_blocking_issue_count or 0),
        paper_source_mode=str(paper_materialization["paper_source_mode"] or ""),
        effective_paper_path=Path(paper_materialization["effective_paper_path"]),
        has_promoted_canonical_paper=bool(
            paper_materialization["has_promoted_canonical_paper"]
        ),
        has_compiled_paper=bool(paper_materialization["has_compiled_paper"]),
    )

    return {
        "schema_version": PAPER_STAGE_V2_AUDIT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "success": bool(success),
        "reason": str(reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY),
        "published": bool(published),
        "current_phase": _current_phase(
            success=bool(success),
            published=bool(published),
            gate_decision=resolved_gate_decision,
            completed_business_states=completed_business_states,
        ),
        "compatibility_mirror_summary": {
            "compatibility_mirror_count": len(compatibility_mirror_states),
            "completed_compatibility_mirror_count": len(
                completed_compatibility_mirror_states
            ),
            "failed_compatibility_mirror_count": len(
                failed_compatibility_mirror_states
            ),
            "compatibility_mirror_subflows": [
                str(item.get("subflow_id", "") or "")
                for item in compatibility_mirror_states
            ],
        },
        "timeline": timeline,
        "subflow_status_path": str(paths["subflows_path"]),
        "io_contract_path": str(paths["io_contract_path"]),
        "review_blocked_patch_record_path": str(
            review_blocked_patch_record_path or ""
        ).strip(),
        "review_blocked_patch_contract_path": str(
            review_blocked_patch_contract_path or ""
        ).strip(),
        "route_audit_path": str(route_audit_path or "").strip(),
        "publish_bundle_path": resolved_publish_bundle_path,
        "route_audit_status": resolved_route_audit_status,
        "publish_gate_path": str(publish_gate_path or "").strip(),
        "gate_decision": resolved_gate_decision,
        "publish_blocked_reason": str(publish_blocked_reason or "").strip(),
        "publish_blocking_issue_count": int(publish_blocking_issue_count or 0),
        "terminal_report": terminal_report,
        "route_audit": route_audit_payload,
        "notes": (
            [
                "Implemented business subflows: "
                + ", ".join(
                    str(item.get("subflow_id", "") or "")
                    for item in implemented_business_states
                )
                + ".",
                (
                    "Gate-blocked business subflows: "
                    + ", ".join(
                        str(item.get("subflow_id", "") or "")
                        for item in blocked_business_states
                    )
                    + "."
                )
                if blocked_business_states
                else "No implemented business subflow is currently gate-blocked.",
                (
                    "Remaining downstream paper-generation subflows remain scaffold-only."
                    if not_implemented_business_subflow_count > 0
                    else "All currently declared V2 business subflows are implemented."
                ),
            ]
            if implemented_business_states
            else [
                "This audit file records only scaffold initialization events.",
            ]
        ),
    }
